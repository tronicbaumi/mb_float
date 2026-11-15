"""Offline self-test of the speed-loop tuner against the simulated rotor."""
import sys
from pi_tuner_core import *

sim = SimBackend()
sim.write(FW.RUN, 0)
t = SpeedTuner(sim, MotorParams(), log=print)
a_true = 4 * 1.5 * 4 * sim.lam / 3.0e-5
res = t.autotune_speed(SpeedTuneParams(bandwidth_hz=15))
i = res.ident; m = res.metrics
print(f"\nidentified a={i.a:.0f} (true {a_true:.0f}), b={i.b:.2f} (true 1.53)")
print(f"gains Kp={res.kp:.5f} Ki={res.ki:.4f}; measured overshoot {m.overshoot_pct:.1f}% settle {m.settling_time_s*1e3:.0f} ms err {m.steady_error_pct:.1f}%")
ok = abs(i.a - a_true) / a_true < 0.2 and m.overshoot_pct < 20
print("PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
