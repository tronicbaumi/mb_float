"""patch: current-loop bandwidth for low-L windings, PLL defaults in the setup, friction current limit / load note"""
p = "pi_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


# 1. final current-loop design
rep("""            if ok:
                r, ld, lq = float(np.mean(out["r"])), float(np.mean(out["ld"])), float(np.mean(out["lq"]))
                for ax, l in (("d", ld), ("q", lq)):
                    kp, ki = design_pi(r, l, 300.0)""", """            if ok:
                r, ld, lq = float(np.mean(out["r"])), float(np.mean(out["ld"])), float(np.mean(out["lq"]))
                bw = run_bandwidth(r, 0.5 * (ld + lq))
                for ax, l in (("d", ld), ("q", lq)):
                    kp, ki = design_pi(r, l, bw)""")
rep("""                self.log(f"[M] current-loop gains for the measured winding (300 Hz): Id Kp {g['kp_d']:.4g} Ki {g['ki_d']:.4g}, \"""",
    """                self.log(f"[M] current-loop gains for the measured winding ({bw:.0f} Hz): Id Kp {g['kp_d']:.4g} Ki {g['ki_d']:.4g}, \"""")
rep('''def design_pi(r: float, l: float, bw_hz: float) -> Tuple[float, float]:''', '''def run_bandwidth(r: float, l: float) -> float:
    """Current-loop bandwidth [Hz] for running a measured motor: 300 Hz, raised up to 1 kHz when the winding corner R/L
    lies above it.  With the pole-zero design Ki = wc*R; on a low-resistance winding (drone motor, tens of mohm) a
    300 Hz loop then has so little low-frequency gain that a small estimator angle error moves the current by amperes."""
    corner = r / max(l, 1e-9) / (2.0 * math.pi)
    return float(np.clip(corner, 300.0, 1000.0))


def design_pi(r: float, l: float, bw_hz: float) -> Tuple[float, float]:''')

# 2. PLL filter poles back to the firmware defaults when the setup is written for a new motor
rep("""        if self.has_est_params():
            self.write_est_params(rs=m.r_phase, l0=0.5 * (m.ld + lq), flux=m.flux_e, ramp_s=0.0)""",
    """        if self.has_est_params():
            # filter poles: the firmware defaults (a PLL tuning of another motor may have left very different ones)
            self.write_est_params(rs=m.r_phase, l0=0.5 * (m.ld + lq), flux=m.flux_e, k_esdq=PLL_KESDQ_DEFAULT,
                                  k_vel=PLL_KVEL_DEFAULT, ramp_s=0.0)""")
rep("""MOT_PAR_MAGIC = 0x307A""", """MOT_PAR_MAGIC = 0x307A
PLL_KESDQ_DEFAULT, PLL_KVEL_DEFAULT = 731.8115, 456.543   # mcf_config.h MCF_PLL_KFILT_ESDQ / _VEL [rad/s]""")

# 3. friction: stop below the current limit, note a load growing faster than linear
rep("""            pts = []
            for rpm in rpms:
                self.be.write(FW.SPEED, float(rpm))
                self._sleep(3.5)                                    # the speed loop and the thermal state settle""",
    """            pts = []
            i_stop = 0.45 * float(self.be.read(FW.mot("iqMax"))) if self.has_mot_par() else 0.45 * self.motor.rated_current
            for rpm in rpms:
                if pts and abs(pts[-1][1]) > i_stop:
                    self.log(f"[M] steady current {pts[-1][1]:.2f} A above {i_stop:.2f} A: no higher speeds (load on the shaft?)")
                    break
                self.be.write(FW.SPEED, float(rpm))
                self._sleep(3.5)                                    # the speed loop and the thermal state settle""")
rep("""            x = np.array([q[0] for q in pts]) * 2.0 * math.pi / 60.0
            y = np.array([q[1] for q in pts])
            keep = np.ones(len(x), bool)""", """            x = np.array([q[0] for q in pts]) * 2.0 * math.pi / 60.0
            y = np.array([q[1] for q in pts])
            if len(pts) < 2:
                raise TunerAbort("[M] friction: fewer than two speeds below the current limit")
            if len(pts) >= 3:
                c2 = np.polyfit(x, y, 2)
                lin = np.polyfit(x, y, 1)
                r2 = float(np.sqrt(np.mean((np.polyval(c2, x) - y) ** 2)))
                r1 = float(np.sqrt(np.mean((np.polyval(lin, x) - y) ** 2)))
                if c2[0] > 0 and r1 > 3.0 * max(r2, 2e-3) and np.polyval(c2, x[-1]) - np.polyval(lin, x[-1]) > 0:
                    self.log("[M] the load torque rises faster than linearly with the speed (fan / propeller on the shaft?): "
                             "Coulomb friction and damping are a linear approximation over the measured range")
            keep = np.ones(len(x), bool)""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
