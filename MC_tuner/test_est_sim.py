"""Offline self-test of the estimator tools (flux calibration, PLL filter scan) against the simulator."""
import sys
from mc_tuner_core import *
sim = SimBackend(); t = EstTuner(sim, MotorParams(), log=print)
print("has est params:", t.has_est_params())
res = t.calibrate_flux(SpeedTuneParams())
true = 0.0092823 * 1.06
new = sim.v[FW.EP_FLUX]
print(f"\nflux parameter after calibration {new*1e3:.4f} mV*s (true {true*1e3:.4f}); speed error after: {res.diag.speed_err_pct:+.2f} %")
ok1 = abs(new / true - 1) < 0.02 and abs(res.diag.speed_err_pct) < 2.0
res2 = t.tune_pll(SpeedTuneParams())
best = min(res2.table, key=lambda r: r["cost"])
print("scan:", [(r["scale"], round(r["cost"], 2)) for r in res2.table], "best", best["scale"])
ok2 = res2.table is not None and best["scale"] in (0.7, 1.0, 1.4) and abs(sim.v[FW.EP_KESDQ] - 731.8 * best["scale"]) < 1
print("EST SIM TEST:", "PASS" if (ok1 and ok2) else "FAIL"); sys.exit(0 if (ok1 and ok2) else 1)
