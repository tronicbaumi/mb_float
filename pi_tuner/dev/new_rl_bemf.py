    # ---- R and L (rotor locked) --------------------------------------
    def _measure_r_dc(self, prm: dict, n_avg: int = 24) -> Optional[float]:
        """Winding resistance from a DC current ramp on the aligned d axis (up and down, averaged).

        A step perturbation hardly shows R of a low-resistance motor: R*i is some tens of mV, buried under the
        dead-time drop and the noise.  The steady-state slope of voltage over current across a wide current range
        (dead-time drop modelled, see fit_r_dc) is far better conditioned and fixes R for the dynamic fits.
        The top current follows the rating, the voltage it needs (R*I within 40 % of the voltage limit) and the
        tool limit, so the ramp works from milliohm drone windings to tens of ohms.
        """
        be = self.be
        top = min(self.lim.max_bias_a, max(prm["bias_a"], 0.33 * self.motor.rated_current))
        r0 = self.r_known
        if r0 and r0 > 0:
            top = min(top, 0.4 * self.vmax() / r0)
        top = max(top, 1.2 * prm["bias_a"]) if prm["bias_a"] * 1.2 * (r0 or 0.0) < 0.4 * self.vmax() else top
        lv = top * np.array([0.03, 0.08, 0.15, 0.3, 0.5, 0.7, 0.85, 1.0])
        seq = list(lv) + list(lv[::-1])
        cur = {float(x): [] for x in lv}
        vol = {float(x): [] for x in lv}
        settle = float(np.clip(6.0 * self._tau_cl("d"), 0.25, 3.0))
        for x in seq:
            be.write(FW.IREF_D, float(x))
            self._sleep(settle)
            self._watch()
            ii, vv = [], []
            for _ in range(n_avg):
                ii.append(float(be.read(FW.I_D)))
                vv.append(float(be.read(FW.V_D)))
            cur[float(x)].append(float(np.mean(ii)))
            vol[float(x)].append(float(np.mean(vv)))
        be.write(FW.IREF_D, float(prm["bias_a"]))
        self._sleep(0.5)                                   # rotor re-aligns on the d axis
        xs = np.array([np.mean(cur[k]) for k in cur])
        ys = np.array([np.mean(vol[k]) for k in vol])
        r, err, sc = fit_r_dc(xs, ys)
        if not (math.isfinite(r) and 0.001 <= r <= 200.0):
            self.log(f"[M] DC resistance ramp not usable (fit {r}); R is taken from the step response")
            return None
        self.log(f"[M] DC resistance ramp 0 - {top:.2f} A: R = {r:.4f} ohm (dead-time width {sc:.2f} A, residual {err * 1e3:.0f} mV)")
        return float(r)

    def _tau_cl(self, axis: str) -> float:
        """closed-loop time constant of the current loop with the gains in the target and the known plant"""
        g = self.read_gains()
        kp = g["kp_d"] if axis == "d" else g["kp_q"]
        ki = g["ki_d"] if axis == "d" else g["ki_q"]
        l = self.l_known or 1e-4
        r = self.r_lock or self.r_known or 0.1
        # dominant pole of PI + RL: L s^2 + (R + Kp) s + Ki = 0  -> slowest root
        a, b, c = l, r + kp, ki
        disc = b * b - 4 * a * c
        if disc >= 0:
            s1 = (-b + math.sqrt(disc)) / (2 * a)
            return 1.0 / max(abs(s1), 1e-3)
        return 2 * a / b

    def _bootstrap_loop(self, axis: str, prm: dict, bw_hz: float = 300.0, rounds: int = 9) -> bool:
        """From safe gains to measurement gains for the identified winding.

        The loop starts with gains that are stable for any winding (bootstrap, see KP_BOOT) or with the gains already
        in the target.  Each round captures the step response:
          * no usable response (current too slow for the half period): the gains are raised by up to 4x, as long as
            the crossover estimated from the measured rise time stays below 2*pi*300 Hz - this never destabilises,
            because a slow response means the winding inductance (or resistance) is large;
          * identification succeeded: the gains are designed for bw_hz on the identified R, L (pole-zero
            cancellation) and the capture is repeated until the design no longer changes.
        With low-inductance motors this also slows the stock gains down, so that the step is resolved
        (tau = L / (Kp + R) >= 4 control periods)."""
        d = axis == "d"
        wc_max = 2.0 * math.pi * 300.0
        for rnd in range(rounds):
            g = self.read_gains()
            kp, ki = (g["kp_d"], g["ki_d"]) if d else (g["kp_q"], g["ki_q"])
            self._start_perturbation(axis, prm)
            self._sleep(0.1 + min(4.0 * prm["halfperiod_s"], 1.0))
            res = self._evaluate(axis, self._capture(axis, prm, start=(rnd == 0)))
            m, i = res.metrics, res.ident
            rise = m.rise_time_s if (m is not None and m.ok and math.isfinite(m.rise_time_s)) else float("nan")
            slow = (not math.isfinite(rise)) or rise > 0.35 * prm["halfperiod_s"]
            if i is not None and i.ok and i.refined and not slow:
                r = self.r_lock or i.r
                tau = i.l / max(kp + r, 1e-9)
                kp_n, ki_n = design_pi(r, i.l, bw_hz)
                if (tau >= 4.0 * TS and abs(kp_n - kp) < 0.15 * kp) or abs(kp_n - kp) < 0.1 * kp:
                    if d:
                        self.r_known = self.r_known or r
                        self.l_known = i.l
                    return True
                self.log(f"[M] {axis.upper()}: R = {r:.4g} ohm, L = {i.l * 1e6:.4g} uH identified at Kp = {kp:.4g}: "
                         f"measurement gains Kp = {kp_n:.4g} V/A, Ki = {ki_n:.4g} V/A/s ({bw_hz:.0f} Hz)")
                if d:
                    self.r_known = r
                    self.l_known = i.l
            elif slow:
                wc = 2.2 / rise if math.isfinite(rise) else 0.0
                f = 4.0 if wc <= 0 else float(np.clip(wc_max / wc, 1.0, 4.0))
                if f < 1.3:
                    self.log(f"[M] {axis.upper()}: response too slow at the gain limit (rise {rise * 1e3:.2f} ms)")
                    return False
                kp_n, ki_n = kp * f, ki * f
                self.log(f"[M] {axis.upper()}: current response too slow at Kp = {kp:.4g} V/A "
                         f"({'no usable step' if not math.isfinite(rise) else f'rise {rise * 1e3:.2f} ms'}): gains x{f:.1f}")
            else:
                kp_n, ki_n = 0.3 * kp, 0.3 * ki
                self.log(f"[M] {axis.upper()} identification failed at Kp = {kp:.4g} "
                         f"({i.message if i else 'no data'}), retrying with lower gains")
            kp_n = float(np.clip(kp_n, 1e-4, self.lim.write[FW.KP_D][1]))
            ki_n = float(np.clip(ki_n, 0.05, self.lim.write[FW.KI_D][1]))
            self.write_gains(axis, kp_n, ki_n)
            self._sleep(0.1)
        return False

    def measure_rl(self, tp: TuneParams, repeats: int = 3, bootstrap: bool = True) -> dict:
        """R, Ld, Lq with the rotor held on the d axis.  With bootstrap (default) nothing has to be known about the
        motor: the current loops start with gains that are stable for any winding and are adapted to the measured
        one; afterwards the target keeps current-loop gains designed for the measured winding (300 Hz)."""
        self.loop_delay_s = tp.loop_delay_us * 1e-6
        self.q_mode = "locked"
        self.r_known = None
        self.l_known = None
        self.r_lock = None
        out = dict(r=[], ld=[], lq=[])
        g0 = self.read_gains()
        ok = False
        try:
            if bootstrap:
                self.log(f"[M] bootstrap current-loop gains Kp = {KP_BOOT:.4g} V/A, Ki = {KI_BOOT:.4g} V/A/s "
                         f"(stable for every winding above {L_BOOT_MIN * 1e6:.0f} uH)")
                for ax in ("d", "q"):
                    self.write_gains(ax, KP_BOOT, KI_BOOT)
            for axis in ("d", "q"):
                try:
                    prm = self._params(axis, tp)
                    if not tp.halfperiod_s:
                        prm["halfperiod_s"] = min(prm["halfperiod_s"], 2.5e-3)   # <= 2.5 ms: every control period is captured
                    if axis == "q":
                        gd = self.read_gains()
                        self.write_gains("q", gd["kp_d"], gd["ki_d"])            # Lq ~ Ld: start from the d design
                    self._enter_test(axis, prm)
                    if not self._bootstrap_loop(axis, prm):
                        raise TunerAbort(f"[M] {axis.upper()}: no usable current response - check the motor connection")
                    if axis == "d":
                        self.r_lock = self._measure_r_dc(prm)
                        if self.r_lock:
                            self._bootstrap_loop(axis, prm)                      # redesign with the DC resistance
                    self._start_perturbation(axis, prm)
                    for k in range(repeats):
                        cap = self._capture(axis, prm, start=(k == 0))
                        res = self._evaluate(axis, cap)
                        i = res.ident
                        if i is None or not i.ok:
                            self.log(f"[M] {axis.upper()} capture {k + 1}: identification failed ({i.message if i else 'no data'})")
                            continue
                        self.log(f"[M] {axis.upper()} capture {k + 1}: R = {i.r:.4f} ohm, L = {i.l * 1e6:.2f} uH")
                        if axis == "d":
                            out["r"].append(i.r)
                            out["ld"].append(i.l)
                        else:
                            out["lq"].append(i.l)
                        self._sleep(0.1)
                finally:
                    self._leave_test()
                if axis == "d" and out["r"]:
                    self.r_known = float(np.mean(out["r"]))
                    self.l_known = float(np.mean(out["ld"])) if out["ld"] else None
            ok = bool(out["r"] and out["ld"] and out["lq"])
        finally:
            self.r_lock = None
            if ok:
                r, ld, lq = float(np.mean(out["r"])), float(np.mean(out["ld"])), float(np.mean(out["lq"]))
                for ax, l in (("d", ld), ("q", lq)):
                    kp, ki = design_pi(r, l, 300.0)
                    self.write_gains(ax, float(np.clip(kp, 1e-4, self.lim.write[FW.KP_D][1])),
                                     float(np.clip(ki, 0.05, self.lim.write[FW.KI_D][1])))
                g = self.read_gains()
                self.log(f"[M] current-loop gains for the measured winding (300 Hz): Id Kp {g['kp_d']:.4g} Ki {g['ki_d']:.4g}, "
                         f"Iq Kp {g['kp_q']:.4g} Ki {g['ki_q']:.4g}")
            else:
                for ax, (kp, ki) in (("d", (g0["kp_d"], g0["ki_d"])), ("q", (g0["kp_q"], g0["ki_q"]))):
                    try:
                        self.write_gains(ax, kp, ki)               # failed: leave the controller as it was found
                    except Exception as exc:                        # noqa: BLE001
                        self.log(f"[M] could not restore the {ax} gains: {exc}")
        if not ok:
            raise TunerAbort("[M] R / L measurement failed: not enough valid captures")
        return out

    # ---- back-EMF constant: I-f drag, then zero current ---------------------
    def _wait_forced(self, target: float, timeout: float):
        end = time.time() + timeout
        while True:
            now = float(self.be.read(FW.OVR_NOW))
            if abs(now - target) <= max(0.5, 1e-3 * abs(target)):
                return
            if time.time() > end:
                raise TunerAbort(f"[M] forced speed did not reach {target:.0f} rad/s el (now {now:.0f})")
            self._watch()
            self._sleep(0.05)

    def _bemf_capture(self, w_el: float, i_drag: float) -> Tuple["BemfPoint", Capture]:
        """Drive current to zero (the current loop holds i = 0 while the rotor coasts) and capture the voltage: with
        no current the estimated back-EMF e = v - R*i - L*di/dt is the motor voltage itself, independent of R and L."""
        be = self.be
        chans = [FW.ES_A, FW.ES_B, FW.IAB_A, FW.IAB_B]
        n = scope_samples(len(chans) + 1)
        period = 2.0 * math.pi / max(abs(w_el), 1.0)
        factor = int(np.clip(math.ceil(5.0 * period / (n * TS)), 1, 60))
        pre = 6
        cap = be.capture(chans, FW.IREF_D, 0.5 * i_drag, False, factor, pre, 3.0,
                         start_cb=lambda: be.write(FW.IREF_D, 0.0), poll_cb=self._watch)
        be.write(FW.IREF_D, float(i_drag))
        skip = pre + max(3, int(math.ceil(1.0e-3 / cap.dt)))               # current-loop transient
        d = cap.data
        bp = analyze_bemf(cap.dt, d[FW.ES_A][skip:], d[FW.ES_B][skip:], d[FW.IAB_A][skip:], d[FW.IAB_B][skip:])
        bp.w_forced = float(w_el)
        return bp, cap

    def _torque_capture(self, trigger_level: Optional[float] = None, rising: bool = True, factor: int = 4) -> Tuple[float, float]:
        """mean torque-producing current (component of i along the back-EMF) and |e| during forced commutation"""
        chans = [FW.ES_A, FW.ES_B, FW.IAB_A, FW.IAB_B]
        if trigger_level is None:
            cap = self.be.capture(chans, None, 0.0, True, factor, 0, 4.0, poll_cb=self._watch)
        else:
            cap = self.be.capture(chans, FW.OVR_NOW, trigger_level, rising, factor, 0, 6.0, poll_cb=self._watch)
        d = cap.data
        ea, eb = d[FW.ES_A], d[FW.ES_B]
        amp = np.hypot(ea, eb)
        iq_t = (ea * d[FW.IAB_A] + eb * d[FW.IAB_B]) / np.maximum(amp, 1e-6)
        return float(np.mean(iq_t)), float(np.mean(amp))

    def measure_bemf_if(self, rpms: Optional[Tuple[float, ...]] = None) -> "BemfResult":
        """Back-EMF constant without any prior knowledge of the motor (and without the sensorless estimator).

        The rotor is dragged by a rotating d current (I-f, commutation override with a firmware slew), the current is
        then set to zero for a few electrical periods: the current loop holds i = 0 while the rotor coasts, so the
        captured voltage is the back-EMF itself.  Its rotation rate is the true electrical speed (also the check that the
        rotor followed the field), amplitude / rate is the flux linkage.  The first speed is low; the next ones are
        chosen from the measured flux so that the back-EMF fills 25 ... 55 % of the voltage limit.  During the ramps the
        extra torque current against the steady one gives the torque gain a = p*Kt/J (seed of the speed loop).
        """
        be = self.be
        p = self.motor.pole_pairs
        res = BemfResult()
        i_drag = float(np.clip(0.3 * self.motor.rated_current, 0.1, self.lim.max_bias_a))
        if self.r_known:
            i_drag = min(i_drag, 0.25 * self.vmax() / self.r_known)
        res.i_drag = i_drag
        w_cap = self.rpm_test_max() * MCF_RPM_TO_RADS * p                  # electrical speed limit
        w_cap = min(w_cap, 2 * math.pi * self.lim.f_el_max_hz, self.lim.write[FW.OVR_OMEGA][1])
        if rpms:
            ladder = [min(r * MCF_RPM_TO_RADS * p, w_cap) for r in rpms]
        else:
            ladder = None
        if self.motor.kv_rpm_per_v > 0:
            lam_g = 60.0 / (2 * math.pi * self.motor.kv_rpm_per_v * math.sqrt(3.0)) / p
            w1 = 0.2 * self.vmax() / lam_g
        else:
            w1 = 0.05 * self.motor.rated_speed_rpm * MCF_RPM_TO_RADS * p
        w1 = float(np.clip(w1, 30.0, min(600.0, 0.5 * w_cap)))
        rate = float(np.clip(w1 / 1.5, 20.0, 3000.0))
        res.accel_el = rate
        if self.r_known and self.l_known and self.has_est_params():
            # the estimated back-EMF compensates R*i and L*di/dt: right model -> the torque current is right too
            self.write_est_params(rs=self.r_known, l0=0.5 * (self.l_known + (self.lq_known or self.l_known)), ramp_s=0.0)
        lam = float("nan")
        w = 0.0
        try:
            self._enter_test("d", dict(bias_a=i_drag))
            be.write(FW.OVR_RATE, 0.0)
            be.write(FW.OVR_OMEGA, 0.0)
            be.write(FW.OVR_RATE, rate)
            target = ladder[0] if ladder else w1
            frac = (0.25, 0.4, 0.55)                      # back-EMF targets relative to the voltage limit
            for k in range(len(ladder) if ladder else 6):
                # ramp to the next speed; the torque current during the ramp is captured on the way
                dt_ramp = abs(target - w) / rate
                be.write(FW.OVR_OMEGA, float(target))
                if k > 0 and dt_ramp > 0.4 and self.r_known:
                    try:
                        f_r = int(np.clip(math.ceil(0.4 * dt_ramp / (scope_samples(5) * TS)), 1, 60))
                        iq_r, _ = self._torque_capture(w + 0.35 * (target - w), target > w, f_r)
                        res.iq_ramp.append(iq_r)
                    except TimeoutError:
                        pass
                self._wait_forced(target, dt_ramp + 5.0)
                w = target
                self._sleep(0.6)
                self._watch()
                if self.r_known:
                    res.iq_steady.append(self._torque_capture(None, factor=4)[0])
                bp, cap = self._bemf_capture(w, i_drag)
                bp.sync = bp.ok and abs(bp.w_true / w - 1.0) < 0.08
                res.points.append(bp)
                res.capture = cap
                self.log(f"[M] I-f {w:.0f} rad/s el ({w / (MCF_RPM_TO_RADS * p):.0f} rpm): back-EMF {bp.amp:.3f} V at "
                         f"{bp.w_true:.0f} rad/s el -> flux {bp.flux * 1e3:.4f} mV*s"
                         f"{'' if bp.sync else '  ** rotor NOT following the field **'} (fit {bp.noise_pct:.1f} %, "
                         f"|i| {bp.i_rms * 1e3:.0f} mA)")
                if self.on_capture:
                    self.on_capture(res)
                self._sleep(0.3)
                if not bp.sync:
                    break
                if ladder:
                    if k + 1 >= len(ladder):
                        break
                    target = ladder[k + 1]
                    continue
                good = [q for q in res.points if q.sync and q.amp > 0.04 * self.vmax()]
                lam = flux_from_points(good) if good else float("nan")
                if not math.isfinite(lam):
                    target = min(3.0 * w, w_cap)                  # back-EMF still too small to judge: speed x3
                else:
                    n_strong = len([q for q in good if q.amp >= 0.2 * self.vmax()])
                    if n_strong >= len(frac):
                        break
                    target = frac[n_strong] * self.vmax() / lam
                    l0 = self.l_known or 0.0
                    rr = self.r_known or 0.0
                    w_v = (0.8 * self.vmax() - rr * i_drag) / (lam + l0 * i_drag)   # voltage while dragging
                    target = min(target, w_v, w_cap)
                if target <= w * 1.05:
                    break
            # ramp down with the drag current, rotor ends at standstill
            be.write(FW.OVR_OMEGA, 0.0)
            self._wait_forced(0.0, w / rate + 5.0)
            self._sleep(0.5)
        finally:
            try:
                be.write(FW.OVR_RATE, 0.0)
            except Exception:                                           # noqa: BLE001
                pass
            self._leave_test()
        good = [q for q in res.points if q.sync]
        if not good:
            raise TunerAbort("[M] back-EMF measurement failed: the rotor did not follow the rotating field "
                             "(shaft blocked, or drag current too small)")
        strong = [q for q in good if q.amp > 0.04 * self.vmax()] or good
        res.flux = flux_from_points(strong)
        res.flux_sd = float(np.std([q.flux for q in strong])) if len(strong) > 1 else float("nan")
        res.w_max = max(q.w_true for q in good)
        # torque gain from the extra torque current during the ramps
        if res.iq_ramp and len(res.iq_steady) >= 2:
            d_iq = float(np.mean(res.iq_ramp) - np.mean(res.iq_steady))
            if abs(d_iq) > 0.02 * i_drag:
                res.a_seed = rate / d_iq
        self.log(f"[M] flux linkage {res.flux * 1e3:.4f} mV*s from {len(strong)} speeds"
                 + (f" (spread {res.flux_sd / res.flux * 100:.1f} %)" if math.isfinite(res.flux_sd) else "")
                 + (f"; torque gain seed a = {res.a_seed:.0f} (rad/s el)/s per A (J ~ "
                    f"{1.5 * p ** 2 * res.flux / res.a_seed:.2e} kg*m^2)" if math.isfinite(res.a_seed) else
                    "; ramp torque too small for a torque-gain seed"))
        if self.motor.kv_rpm_per_v > 0:
            p_kv = 60.0 / (2 * math.pi * self.motor.kv_rpm_per_v * math.sqrt(3.0)) / res.flux
            self.log(f"[M] nameplate Kv {self.motor.kv_rpm_per_v:.0f} rpm/V corresponds to {p_kv:.2f} pole pairs "
                     f"for the measured flux (set: {p})")
        self.bemf = res
        return res

    # ---- back-EMF constant ---------------------------------------------
    def measure_bemf(self, sp: SpeedTuneParams, rpms=(1000.0, 1250.0, 1500.0)) -> list:
        res = self.calibrate_flux(sp, apply=False, rpms=rpms)
        return [row["flux"] for row in res.table]

