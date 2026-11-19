import os
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi_tuner_gui.py")
s = open(p, encoding="utf-8").read()
old = s[s.index("    def run_limits(self) -> dict:"):s.index("    def export_warnings(self) -> list:")]
new = '''    def run_limits(self) -> dict:
        """Run-time limits for the generated project: rated speed / current from the motor data, the |idq| fault above
        the current limit and below the overcurrent trip, plus the no-load speed the rated voltage allows.
        *_base: from the motor data; the others include values edited by hand (dependent limits follow them)."""
        ov = getattr(self, "x_overrides", None) or {}
        pp = ov.get("MCF_POLE_PAIRS", float(self.pp.value()))
        oc = self.x_oc.value()
        n0, iq0 = self.n_rated.value(), min(self.i_rated.value(), 0.9 * oc)
        n, iq = ov.get("MCF_SPEED_MAX_RPM", n0), ov.get("MCF_IQ_MAX", iq0)
        flux = ov["MCF_KE_MECH"] / pp if "MCF_KE_MECH" in ov else self.e_flux.value() * 1e-3
        n_v = VLIM_PER_VDC * self.v_rated.value() / flux / (MCF_RPM_TO_RADS * pp) if flux > 0 else float("inf")
        return dict(speed_max_base=n0, iq_max_base=iq0, speed_max=n, overspeed=self.OVERSPEED_RATIO * n, iq_max=iq,
                    i_mag=min(oc, max(1.2 * iq, iq + 0.5)), n_noload=n_v)

    def run_limit_rows(self) -> list:
        lim = self.run_limits()
        hint = (f"rated speed; no-load speed at {self.v_rated.value():.1f} V is {lim['n_noload']:.0f} rpm"
                if math.isfinite(lim["n_noload"]) else "rated speed")
        return [("Run: maximum speed (pot full scale / remote limit)", f"{lim['speed_max_base']:.0f}", "rpm", hint,
                 "MCF_SPEED_MAX_RPM", lim["speed_max_base"]),
                ("Run: overspeed fault", f"{lim['overspeed']:.0f}", "rpm", f"{self.OVERSPEED_RATIO:.1f} x maximum speed",
                 "MCF_FAULT_OVERSPEED_RPM", lim["overspeed"]),
                ("Run: speed-PI current limit", f"{lim['iq_max_base']:.2f}", "A",
                 "rated current" if lim["iq_max_base"] >= self.i_rated.value() - 1e-9 else "90 % of the overcurrent trip",
                 "MCF_IQ_MAX", lim["iq_max_base"]),
                ("Run: |idq| fault (10 ms)", f"{lim['i_mag']:.2f}", "A", "above the current limit, at most the overcurrent trip",
                 "MCF_FAULT_I_MAG", lim["i_mag"])]

'''
s = s.replace(old, new, 1)
s = s.replace('''            w.append(f"rated speed {lim['speed_max']:.0f} rpm is above''', '''            w.append(f"maximum speed {lim['speed_max']:.0f} rpm is above''', 1)
s = s.replace('''        if self.i_rated.value() > 0.9 * self.x_oc.value():''', '''        if self.i_rated.value() > 0.9 * self.x_oc.value() and "MCF_IQ_MAX" not in (getattr(self, "x_overrides", None) or {}):''', 1)
open(p, "w", encoding="utf-8").write(s)
print("patched")
