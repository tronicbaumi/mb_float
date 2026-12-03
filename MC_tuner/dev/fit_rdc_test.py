import numpy as np, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mc_tuner_core import fit_r_dc
from scipy.optimize import least_squares
D = [
 [(0.086, 0.0119), (0.211, 0.0421), (0.394, 0.0978), (0.780, 0.1991), (1.312, 0.2867), (1.859, 0.3559), (2.242, 0.4053), (2.633, 0.4429)],
 [(0.078, 0.0107), (0.208, 0.0460), (0.401, 0.1002), (0.788, 0.2002), (1.328, 0.2862), (1.850, 0.3526), (2.241, 0.3988), (2.636, 0.4446)],
 [(0.083, 0.0050), (0.220, 0.0417), (0.386, 0.0970), (0.792, 0.2007), (1.325, 0.2916), (1.854, 0.3610), (2.246, 0.4001), (2.633, 0.4435)],
 [(0.073, 0.0056), (0.208, 0.0469), (0.397, 0.0988), (0.780, 0.2033), (1.322, 0.2931), (1.861, 0.3546), (2.250, 0.4009), (2.637, 0.4452)]]
def sat(x): return np.clip(x, -1, 1)
for d in D:
    i, v = np.array(d).T
    r0 = fit_r_dc(i, v)[0]
    up = i >= 0.45 * i.max()
    r_up = np.polyfit(i[up], v[up], 1)[0]
    out = []
    for f in (np.tanh, sat):
        best = None
        for s0 in np.geomspace(0.05, 3, 12):
            sol = least_squares(lambda th: th[0] * i + th[1] * f(i / th[2]) + th[3] - v, [r_up, 0.1, s0, 0], bounds=([0, 0, 0.01, -0.05], [10, 5, 20, 0.05]))
            if best is None or sol.cost < best.cost: best = sol
        out.append((best.x[0], best.x[2], np.sqrt(2 * best.cost / len(i)) * 1e3))
    print(f"grid {r0:.4f}  upper-lin {r_up:.4f}  tanh R {out[0][0]:.4f} s {out[0][1]:.2f} rms {out[0][2]:.1f}mV   sat R {out[1][0]:.4f} s {out[1][1]:.2f} rms {out[1][2]:.1f}mV")

print("--- per-phase dead-time model  v = R i + 2/3 Vph [clip(i/k) + clip(i/2k)] + c")
D2 = [[(0.110, 0.0167), (0.283, 0.0672), (0.546, 0.1432), (0.899, 0.2234), (1.439, 0.3072), (1.978, 0.3734), (2.521, 0.4304), (3.055, 0.4858), (3.599, 0.5412)],
      [(0.085, 0.0109), (0.304, 0.0579), (0.542, 0.1357), (0.912, 0.2200), (1.445, 0.3016), (1.981, 0.3714), (2.531, 0.4296), (3.071, 0.4849), (3.599, 0.5386)]]
def ph(i, vph, k): return 2.0 / 3.0 * vph * (np.clip(i / k, -1, 1) + np.clip(i / (2 * k), -1, 1))
for d in D + D2:
    i, v = np.array(d).T
    best = None
    for k0 in np.geomspace(0.02 * i.max(), 0.9 * i.max(), 10):
        sol = least_squares(lambda th: th[0] * i + ph(i, th[1], th[2]) + th[3] - v, [0.1, 0.1, k0, 0], bounds=([0, 0, 1e-3, -0.05], [10, 5, 20, 0.05]))
        if best is None or sol.cost < best.cost: best = sol
    r1 = fit_r_dc(i, v)
    print(f"top {i.max():.2f} A: per-phase R {best.x[0]:.4f} Vph {best.x[1]*1e3:.0f} mV k {best.x[2]:.2f} A rms {np.sqrt(2*best.cost/len(i))*1e3:.1f} mV   | single clip R {r1[0]:.4f} rms {r1[1]*1e3:.1f} mV")
