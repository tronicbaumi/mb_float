"""patch: review fixes"""
p = "mc_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


# 1. abort during the I-f drag: switch off first (rotor coasts), never freeze the field under a spinning rotor
rep("""        finally:
            try:
                be.write(FW.OVR_OMEGA, 0.0)
                be.write(FW.OVR_RATE, 0.0)
            except Exception:                                           # noqa: BLE001
                pass
            self._leave_test()
        good = [q for q in res.points if q.sync]""", """        finally:
            self._leave_test()                            # outputs off first: a spinning rotor just coasts
            try:
                be.write(FW.OVR_RATE, 0.0)
                be.write(FW.OVR_OMEGA, 0.0)
            except Exception:                                           # noqa: BLE001
                pass
        good = [q for q in res.points if q.sync]""")

# 2. reconfigure when the target lost the measured setup (reset) before a sensorless step on its own
rep("""        if spin and wide and math.isfinite(m.r_phase) and math.isfinite(m.ld) and math.isfinite(m.flux_e):
            if "rl" in steps or "bemf" in steps or not m.config:""", """        if spin and wide and math.isfinite(m.r_phase) and math.isfinite(m.ld) and math.isfinite(m.flux_e):
            lost = bool(m.config) and any(abs(float(self.be.read(FW.mot(k))) - m.config[k]) > 1e-4 * max(abs(m.config[k]), 1.0)
                                          for k in ("polePairs", "stOmega1", "stCurrent"))
            if "rl" in steps or "bemf" in steps or not m.config or lost:""")

# 3. voltage cap of the test speeds also from the estimator flux parameter when nothing was measured
rep("""        if self.flux_known and self.flux_known > 0:           # back-EMF at most 75 % of the voltage limit
            cap = min(cap, 0.75 * self.vmax() / self.flux_known / (MCF_RPM_TO_RADS * max(m.pole_pairs, 1)))""",
    """        flux = self.flux_known
        if not flux and self.has_est_params():
            flux = float(self.be.read(FW.EP_FLUX))            # not measured: the estimator parameter
        if flux and flux > 0:                                  # back-EMF at most 75 % of the voltage limit
            cap = min(cap, 0.75 * self.vmax() / flux / (MCF_RPM_TO_RADS * max(m.pole_pairs, 1)))""")

# 4. dead-time drop in the result table
rep("""            ("Friction (Coulomb)", f(self.tf * 1e3, 3), "mNm", "torque at zero speed extrapolated from the unloaded run"),""",
    """            ("Friction (Coulomb)", f(self.tf * 1e3, 3), "mNm", "torque at zero speed extrapolated from the unloaded run"),""")
rep("""        ] + self.cogging_rows()""", """        ] + self.dead_rows() + self.cogging_rows()

    def dead_rows(self) -> list:
        if not (math.isfinite(self.dead_v) and self.dead_v > 0):
            return []
        return [("Inverter dead-time / semiconductor drop (per phase)", f"{self.dead_v * 1e3:.0f}", "mV",
                 f"linear below {self.dead_knee:.2f} A phase current (DC ramp); subtracted in the R / L fits")]""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
