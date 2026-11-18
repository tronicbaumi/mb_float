"""patch: friction fit with a fan / propeller term, non-negative coefficients"""
p = "pi_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


rep("""            if len(pts) >= 3:
                c2 = np.polyfit(x, y, 2)
                lin = np.polyfit(x, y, 1)
                r2 = float(np.sqrt(np.mean((np.polyval(c2, x) - y) ** 2)))
                r1 = float(np.sqrt(np.mean((np.polyval(lin, x) - y) ** 2)))
                if c2[0] > 0 and r1 > 3.0 * max(r2, 2e-3) and np.polyval(c2, x[-1]) - np.polyval(lin, x[-1]) > 0:
                    self.log("[M] the load torque rises faster than linearly with the speed (fan / propeller on the shaft?): "
                             "Coulomb friction and damping are a linear approximation over the measured range")
            keep = np.ones(len(x), bool)""", """            quad = False
            if len(pts) >= 3:
                from scipy.optimize import nnls
                # load model iq = a + b*w + c*w^2 with a, b, c >= 0 (Coulomb, viscous, fan / propeller)
                c_q, _ = nnls(np.vstack([np.ones_like(x), x, x * x]).T, y)
                c_l, _ = nnls(np.vstack([np.ones_like(x), x]).T, y)
                r2 = float(np.sqrt(np.mean((c_q[0] + c_q[1] * x + c_q[2] * x * x - y) ** 2)))
                r1 = float(np.sqrt(np.mean((c_l[0] + c_l[1] * x - y) ** 2)))
                quad = c_q[2] > 0 and r1 > 3.0 * max(r2, 2e-3)
            if quad:
                icpt, slope, c2a = (float(v) for v in c_q)
                fr = FrictionResult(points=pts, intercept_a=icpt, slope_a_per_rads=slope, kt=kt, tf=kt * icpt, b=kt * slope,
                                    resid_a=r2, rejected=[], c2_a=c2a, c2=kt * c2a)
                self.log(f"[M] the load torque rises with the speed squared (fan / propeller on the shaft?): iq = {icpt:.3f} A + "
                         f"{slope * 1e3:.3f} mA per rad/s + {c2a * 1e6:.3f} uA per (rad/s)^2  ->  Coulomb friction "
                         f"{fr.tf * 1e3:.2f} mNm, damping {fr.b * 1e6:.1f} uNm*s/rad, fan load {fr.c2 * 1e9:.2f} nNm*s^2/rad^2 "
                         f"(fit residual {r2 * 1e3:.0f} mA, linear fit {r1 * 1e3:.0f} mA)")
                if self.on_capture:
                    self.on_capture(fr)
                return fr
            keep = np.ones(len(x), bool)""")
rep("""    resid_a: float
    rejected: Optional[list] = None   # indices of speeds rejected as outliers""", """    resid_a: float
    rejected: Optional[list] = None   # indices of speeds rejected as outliers
    c2_a: float = 0.0                 # fan / propeller term d2(iq)/d(w_mech)^2 [A per (rad/s)^2] (0: linear load)
    c2: float = 0.0                   # fan / propeller load torque coefficient [N*m*s^2/rad^2]""")
rep("""            ("Damping (viscous)", f(self.b * 1e6, 2), "uNm*s/rad", f"= {f(self.b * 1e3 * (2 * math.pi / 60) * 1000, 3)} mNm/kRPM"),
        ] + self.dead_rows() + self.cogging_rows()""", """            ("Damping (viscous)", f(self.b * 1e6, 2), "uNm*s/rad", f"= {f(self.b * 1e3 * (2 * math.pi / 60) * 1000, 3)} mNm/kRPM"),
        ] + self.fan_rows() + self.dead_rows() + self.cogging_rows()

    def fan_rows(self) -> list:
        fr = self.friction
        if fr is None or not fr.c2 > 0:
            return []
        t1k = fr.c2 * (1000 * 2 * math.pi / 60) ** 2
        return [("Load torque rising with speed squared (fan / propeller)", f"{fr.c2 * 1e9:.3f}", "nNm*s^2/rad^2",
                 f"= {t1k * 1e3:.3f} mNm at 1000 rpm; iq rises faster than linearly with the speed")]""")
open(p, "w", encoding="utf-8").write(s)
print("ok")

g = "pi_tuner_gui.py"
s = open(g, encoding="utf-8").read()
rep("""        self.curve_m2fit.setData(xs, fr.intercept_a + fr.slope_a_per_rads * xs * 2 * math.pi / 60.0)""",
    """        wm = xs * 2 * math.pi / 60.0
        self.curve_m2fit.setData(xs, fr.intercept_a + fr.slope_a_per_rads * wm + getattr(fr, "c2_a", 0.0) * wm * wm)""")
open(g, "w", encoding="utf-8").write(s)
print("gui ok")
