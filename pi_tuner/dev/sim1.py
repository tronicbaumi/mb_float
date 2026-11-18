import sys, os
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
sim, motor = sim_motor(sys.argv[1])
t = MotorIdTuner(sim, motor, log=print)
steps = tuple(sys.argv[2].split(",")) if len(sys.argv) > 2 else ("rl", "bemf")
m = t.measure_all(TuneParams(), SpeedTuneParams(), repeats=2, steps=steps)
print(f"true R {sim.R} Ld {sim.Ld*1e6} Lq {sim.Lq*1e6} lam {sim.lam_true*1e3} J {sim.J}  knee {sim.dead_scale:.2f} vdt {sim.dead_v:.3f}")
