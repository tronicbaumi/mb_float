"""patch: short coasting window, driven back-EMF fallback (R, dead time, Ld corrected), larger steps without coasting"""
p = "mc_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


# coasting window: 0.9 electrical revolution after the current transient (a heavy, high-friction rotor slows down fast)
rep("""        period = 2.0 * math.pi / max(abs(w_el), 1.0)
        factor = int(np.clip(math.ceil(max(2.0 * period, 4e-3) / (n * TS)), 1, 60))
        pre = 6""", """        period = 2.0 * math.pi / max(abs(w_el), 1.0)
        pre = 6
        factor = int(np.clip(math.ceil(max(1.0 * period + 1.5e-3, 4e-3) / ((n - pre) * TS)), 1, 60))""")

# driven estimate: also correct the Ld - L0 error (the drag current lies on the rotor d axis)
rep("""    def _torque_capture(self, trigger_level: Optional[float] = None, rising: bool = True, factor: int = 4) -> Tuple[float, float]:
        \"\"\"mean torque-producing current (component of i along the back-EMF) and |e| during forced commutation\"\"\"""",
    """    def _torque_capture(self, trigger_level: Optional[float] = None, rising: bool = True, factor: int = 4,
                        w_el: float = 0.0) -> Tuple[float, float]:
        \"\"\"mean torque-producing current (component of i along the back-EMF) and |e| during forced commutation;
        e is corrected for the dead-time drop and (at the forced speed w_el) for Ld - L0: the drag current lies on the
        rotor d axis, the firmware model uses L0\"\"\"""")
rep("""        ea, eb = d[FW.ES_A] - dva, d[FW.ES_B] - dvb
        amp = np.hypot(ea, eb)""", """        ea, eb = d[FW.ES_A] - dva, d[FW.ES_B] - dvb
        if w_el and self.l_known and self.lq_known:
            dl = self.l_known - 0.5 * (self.l_known + self.lq_known)
            ea, eb = ea + dl * w_el * ib, eb - dl * w_el * ia
        amp = np.hypot(ea, eb)""")
rep("""                iq_s, e_drive = self._torque_capture(None, factor=f_d)
                lam_drive = e_drive / w                  # includes R / dead-time errors: only a guide for the speeds""",
    """                iq_s, e_drive = self._torque_capture(None, factor=f_d, w_el=w)
                lam_drive = e_drive / w                  # good once R, L and the dead time are known, else only a guide
                res.drive.append((w, e_drive))""")
rep("""    iq_steady: list = field(default_factory=list)
    a_seed: float = float("nan")      # torque gain from the ramps [(rad/s el)/s per A]""", """    iq_steady: list = field(default_factory=list)
    drive: list = field(default_factory=list)   # (forced speed, |e| while dragging) - fallback without coasting points
    from_drive: bool = False          # flux from the driven estimate (no usable coasting capture)
    a_seed: float = float("nan")      # torque gain from the ramps [(rad/s el)/s per A]""")
# ladder: without coasting result step up by 1.6 until the voltage limit
rep("""                good = [q for q in res.points if q.sync and q.amp > 0.04 * self.vmax()]
                lam = flux_from_points(good) if good else (lam_drive if e_drive > 0.04 * self.vmax() else float("nan"))
                if not math.isfinite(lam):
                    target = min(3.0 * w, w_cap)                  # back-EMF still too small to judge: speed x3
                else:""", """                good = [q for q in res.points if q.sync and q.amp > 0.04 * self.vmax()]
                lam = flux_from_points(good) if good else (lam_drive if e_drive > 0.04 * self.vmax() else float("nan"))
                if not math.isfinite(lam):
                    target = min(3.0 * w, w_cap)                  # back-EMF still too small to judge: speed x3
                elif not good:
                    # coasting not usable yet (heavy / high-friction rotor at low speed): higher speed, up to the voltage
                    l0 = self.l_known or 0.0
                    rr = self.r_known or 0.0
                    w_v = (0.8 * self.vmax() - rr * i_drag) / (lam + l0 * i_drag)
                    target = min(1.6 * w, w_v, w_cap)
                    n_strong = 1 if target <= w * 1.05 else 0
                else:""")
rep("""        good = [q for q in res.points if q.sync]
        if not good:
            raise TunerAbort("[M] back-EMF measurement failed: the rotor did not follow the rotating field "
                             "(shaft blocked, or drag current too small)")
        strong = [q for q in good if q.amp > 0.04 * self.vmax()] or good
        res.flux = flux_from_points(strong)""", """        good = [q for q in res.points if q.sync]
        drive_ok = [(w_, e_) for w_, e_ in res.drive if e_ > 0.1 * self.vmax()] if self.r_known else []
        if not good and not drive_ok:
            raise TunerAbort("[M] back-EMF measurement failed: the rotor did not follow the rotating field "
                             "(shaft blocked, or drag current too small)")
        if not good:
            # no coasting capture (the rotor stops within an electrical revolution at the speeds the bus allows):
            # back-EMF while dragging, corrected for R, L and the dead time
            ww = np.array([x[0] for x in drive_ok])
            ee = np.array([x[1] for x in drive_ok])
            res.flux = float(np.sum(ee * ww) / np.sum(ww * ww))
            res.flux_sd = float(np.std(ee / ww)) if len(ww) > 1 else float("nan")
            res.from_drive = True
            res.w_max = float(ww.max())
            self.flux_known = res.flux
            self.log(f"[M] no usable coasting capture: flux linkage {res.flux * 1e3:.4f} mV*s from the back-EMF while "
                     f"dragging ({len(ww)} speeds, corrected for R, L and the dead time)")
            self.bemf = res
            return res
        strong = [q for q in good if q.amp > 0.04 * self.vmax()] or good
        res.flux = flux_from_points(strong)""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
