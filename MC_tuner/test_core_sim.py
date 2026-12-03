"""Offline self-test of the tuner against the simulated plant (no hardware needed)."""
import math, sys
from mc_tuner_core import *

def main():
    sim = SimBackend()                       # R=0.241, Ld=102uH, Lq=132.5uH
    motor = MotorParams()
    logs = []
    t = Tuner(sim, motor, log=lambda s: (logs.append(s), print(s)))
    tp = TuneParams(bandwidth_hz=400)
    ok = True
    for axis, L_true, qm in (("d", sim.Ld, "locked"), ("q", sim.Lq, "locked"), ("q", sim.Lq, "spinning")):
        tp.q_mode = qm
        print("=====", axis, qm)
        sim.write(FW.KP_D, 0.2535); sim.write(FW.KI_D, 633.7); sim.write(FW.KP_Q, 0.2535); sim.write(FW.KI_Q, 633.7)
        res = t.autotune([axis], tp)[axis]
        i = res.ident
        print(f"axis {axis}: R={i.r:.4f} (true {sim.R}), L={i.l*1e6:.1f} uH (true {L_true*1e6:.1f}) "
              f"-> Kp={res.kp:.4f} (ideal {2*math.pi*400*L_true:.4f}) Ki={res.ki:.1f} (ideal {2*math.pi*400*sim.R:.1f})")
        m = res.metrics
        print(f"   rise={m.rise_time_s*1e3:.3f} ms overshoot={m.overshoot_pct:.1f}% settle={m.settling_time_s*1e3:.2f} ms err={m.steady_error_pct:.1f}%")
        ok &= abs(i.r-sim.R)/sim.R < 0.15 and abs(i.l-L_true)/L_true < 0.25 and res.metrics.overshoot_pct < 10
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
