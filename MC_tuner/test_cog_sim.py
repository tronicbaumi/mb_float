"""Offline test of the cogging identification against the simulator (true disturbance: 6th harmonic 6 mNm, 12th 2 mNm, 2nd 1 mNm)."""
import math, sys
import numpy as np
from mc_tuner_core import *

sim = SimBackend()
t = MotorIdTuner(sim, MotorParams(), log=print)
res = t.measure_cogging(SpeedTuneParams(), 0.0092823 * 1.06, rpm=300.0, t_meas=2.0, a_test=0.03, iters=2)
kt = res.kt
truth = {h: a for h, a, _ in SimBackend.COG_TRUE}
print()
for row in MotorMeasurement(cogging=res).cogging_rows():
    print("  ", row)
errs = []
for h in range(1, 13):
    got = abs(res.coef[h - 1]) * kt
    want = truth.get(h, 0.0)
    errs.append(abs(got - want))
    if want or got > 5e-4:
        print(f"   harmonic {h:2d}: identified {got*1e3:6.2f} mNm, true {want*1e3:5.2f} mNm")
true_pp = None
th = np.linspace(0, 2 * math.pi, 720, endpoint=False)
tt = sum(a * np.sin(h * th + ph) for h, a, ph in SimBackend.COG_TRUE)
true_pp = tt.max() - tt.min()
print(f"   peak-to-peak identified {res.pp_nm*1e3:.2f} mNm, true {true_pp*1e3:.2f} mNm; table {len(res.table())} values")
ok = (max(errs) < 1.0e-3 and abs(res.pp_nm / true_pp - 1) < 0.15 and res.ripple_after < 0.35 * res.ripple_before
      and len(res.table()) == 24)
# A / B comparison on the simulator, and the live switch
cmp = t.compare_cogging(SpeedTuneParams(), 0.0092823 * 1.06, res, 300.0, 2.0)
pp_off, pp_on = cmp.ripple_pp_rpm(cmp.rho_off), cmp.ripple_pp_rpm(cmp.rho_on)
print(f"   comparison: speed ripple {pp_off:.2f} rpm pp without, {pp_on:.2f} rpm pp with compensation")
t.set_cogging_gain(0.0)
assert t.cogging_gain() == 0.0
t.set_cogging_gain(1.0)
ok = ok and pp_on < 0.4 * pp_off and sim.v[FW.COG_GAIN] == 1.0
print("COGGING SIM TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
