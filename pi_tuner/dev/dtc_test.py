"""dead-time compensation check on the MCLV-48V-300W + ACT57BLF02 (rotor free, 24 V, supply limited to 2 A).

DC ramp on the aligned d axis: with the compensation off the fit gives R and the dead-time drop (dead_v, knee);
with the measured values written to mcf.dtc.* the same ramp must show (almost) no dead-time drop any more
and the same R.   usage: python dev/dtc_test.py [port]
"""
import sys, os
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *

ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
port = sys.argv[1] if len(sys.argv) > 1 else "COM3"
lim = SafetyLimits(imag_abort_a=5.0, max_ramp_a=4.0, max_bias_a=2.5, max_test_rpm=1000.0)
be = HardwareBackend(port, ELF, limits=lim); be.connect()
motor = MotorParams(rated_voltage=24.0, rated_current=9.01, rated_speed_rpm=3000, pole_pairs=4)
t = MotorIdTuner(be, motor, log=print)
t.lim = lim
res = {}
try:
    print("dtc magic", hex(int(be.read(FW.DTC_MAGIC))), "vdc", be.read(FW.VDC), "state", State.name(int(be.read(FW.STATE))))
    be.write(FW.DTC_VOLT, 0.0)
    prm = dict(bias_a=2.0)
    t._enter_test("d", prm)
    for k in range(3):
        r = t._measure_r_dc(prm)
        res.setdefault("off", []).append((r, t.dead_v, t.dead_knee))
    v, kn = float(np.median([x[1] for x in res["off"]])), float(np.median([x[2] for x in res["off"]]))
    print(f"\n==== compensation OFF: dead_v {v*1e3:.0f} mV, knee {kn:.3f} A")
    be.write(FW.DTC_KNEE, kn); be.write(FW.DTC_VOLT, v)
    for k in range(3):
        r = t._measure_r_dc(prm)
        res.setdefault("on", []).append((r, t.dead_v, t.dead_knee))
    print("\n==== summary (R ohm, dead_v V, knee A)")
    for key in ("off", "on"):
        for x in res[key]:
            print(f"  comp {key:<3}: R {x[0]:.4f}  dead_v {x[1]*1e3:6.1f} mV  knee {x[2]:.3f}")
    print("dtc.va now", be.read(FW.DTC_VA), "vdc", be.read(FW.VDC))
finally:
    try: be.write(FW.DTC_VOLT, 0.0)
    except Exception as e: print("dtc off failed", e)
    t.cancel = False; t.safe_state(); be.disconnect()
