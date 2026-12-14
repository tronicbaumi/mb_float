"""patch: next ladder speed = smallest back-EMF target above the present speed; drive-consistent points count as in sync
for the ramp-rate increase"""
p = "mc_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


rep("""                else:
                    n_strong = len([q for q in good if q.amp >= 0.2 * self.vmax()])
                    if n_strong >= len(frac):
                        break
                    target = frac[n_strong] * self.vmax() / lam
                    l0 = self.l_known or 0.0
                    rr = self.r_known or 0.0
                    w_v = (0.8 * self.vmax() - rr * i_drag) / (lam + l0 * i_drag)   # voltage while dragging
                    target = min(target, w_v, w_cap)
                if target <= w * 1.05 and n_strong >= 1:
                    break""", """                else:
                    n_strong = len([q for q in good if q.amp >= 0.2 * self.vmax()])
                    if n_strong >= len(frac):
                        break
                    l0 = self.l_known or 0.0
                    rr = self.r_known or 0.0
                    w_v = (0.8 * self.vmax() - rr * i_drag) / (lam + l0 * i_drag)   # voltage while dragging
                    above = [f * self.vmax() / lam for f in frac if f * self.vmax() / lam > 1.05 * w]
                    target = min(min(above) if above else w, w_v, w_cap)
                if target <= w * 1.05 and n_strong >= 1:
                    break""")
rep("""                if not bp.sync:
                    if alpha > rate * 1.01 and not retried:""", """                # without a coasting result the driven back-EMF shows whether the rotor turns with the field
                lam_ref = flux_from_points([q for q in res.points if q.sync]) if any(q.sync for q in res.points) else lam_drive
                follows = bp.sync or (k > 0 and abs(lam_drive / lam_ref - 1.0) < 0.1 and e_drive > 0.1 * self.vmax())
                if not follows:
                    if alpha > rate * 1.01 and not retried:""")
rep("""                else:
                    res.accel_el = max(res.accel_el, alpha)
                    if math.isfinite(d_iq):""", """                if follows:
                    res.accel_el = max(res.accel_el, alpha)
                    if math.isfinite(d_iq):""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
