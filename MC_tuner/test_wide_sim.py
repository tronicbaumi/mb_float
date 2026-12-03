"""Motor measurement over a wide parameter range against the simulator.

Every simulated motor starts with the firmware configured for the ACT57BLF02 (gains, estimator, pole pairs, startup),
like a board flashed for another motor; only pole pairs, rated current, voltage and speed are given.  The measurement
must find R, Ld, Lq, flux linkage, inertia, Coulomb friction and damping of each one.

    python test_wide_sim.py                      # all motors (one process per motor, in parallel)
    python test_wide_sim.py drone3110 hurst075   # selected motors
"""
import math
import subprocess
import sys
import time

from mc_tuner_core import SIM_MOTORS, MotorIdTuner, SpeedTuneParams, TuneParams, sim_motor

# tolerances (relative): the dead-time drop limits R for low-resistance windings, friction / damping share one fit
TOL = dict(r=0.12, ld=0.2, lq=0.25, flux=0.03, J=0.2, tf=0.25, b=0.6)


def run_one(name: str) -> bool:
    sim, motor = sim_motor(name)
    t = MotorIdTuner(sim, motor, log=lambda s: None)
    t0 = time.time()
    try:
        m = t.measure_all(TuneParams(), SpeedTuneParams(), repeats=2, steps=("rl", "bemf", "inertia", "friction"))
    except Exception as exc:                                     # noqa: BLE001
        print(f"{name:13s} FAILED: {exc}")
        return False
    sk = SIM_MOTORS[name][0]
    truth = dict(r=sim.R, ld=sim.Ld, lq=sim.Lq, flux=sim.lam_true, J=sim.J, tf=sim.TF, b=sim.B)
    got = dict(r=m.r_phase, ld=m.ld, lq=m.lq, flux=m.flux_e, J=m.inertia, tf=m.tf, b=m.b)
    ok = True
    cells = []
    for k in ("r", "ld", "lq", "flux", "J", "tf", "b"):
        err = got[k] / truth[k] - 1.0 if math.isfinite(got[k]) else float("nan")
        good = math.isfinite(err) and abs(err) <= TOL[k]
        ok &= good
        cells.append(f"{k} {err * 100:+6.1f}%{'' if good else '!'}")
    print(f"{name:13s} {'PASS' if ok else 'FAIL'}  " + "  ".join(cells) + f"   ({time.time() - t0:.0f} s)", flush=True)
    return ok


def main():
    names = sys.argv[1:] or list(SIM_MOTORS)
    if len(names) == 1:
        return 0 if run_one(names[0]) else 1
    procs = [subprocess.Popen([sys.executable, __file__, n], stdout=subprocess.PIPE, text=True) for n in names]
    ok = True
    for p in procs:
        out, _ = p.communicate()
        print(out.strip())
        ok &= p.returncode == 0
    print("WIDE RANGE SIM TEST:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
