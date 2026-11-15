"""Offline self-test of the motor measurement against the simulator (true: R 0.241, Ld 102 uH, Lq 132.5 uH,
flux 9.84 mV*s, J 3.008e-5, B 4.589e-5, Tf 0.01285)."""
import sys
from pi_tuner_core import *
sim = SimBackend(); t = MotorIdTuner(sim, MotorParams(), log=print)
m = t.measure_all(TuneParams(), SpeedTuneParams(), repeats=3)
print()
for row in m.rows(): print(f"  {row[0]:<52} {row[1]:>10} {row[2]:<16} {row[3]}")
def within(v, ref, tol): return abs(v / ref - 1) < tol
ok = (within(m.r_phase, 0.241, 0.1) and within(m.ld, 102e-6, 0.15) and within(m.lq, 132.5e-6, 0.25)
      and within(m.flux_e, 0.0092823 * 1.06, 0.03) and within(m.tf, 0.012851, 0.15) and within(m.b, 4.5887e-5, 0.3)
      and within(m.inertia, 3.0081e-5, 0.15))
print("MOTOR ID SIM TEST:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
