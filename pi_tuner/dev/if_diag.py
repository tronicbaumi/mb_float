"""I-f drag diagnostics: python dev/if_diag.py i_drag target rate"""
import sys, os, time, math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
idrag, target, rate = float(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])
be = HardwareBackend("COM22", ELF); be.connect()
t = MotorIdTuner(be, MotorParams(13.8, 8.0, 10000, 7), log=print)
print("gains", {k: round(v, 4) for k, v in t.read_gains().items()}, "est", {k: round(v, 6) for k, v in t.read_est_params().items()})
try:
    t._enter_test("d", dict(bias_a=idrag))
    be.write(FW.OVR_RATE, rate); be.write(FW.OVR_OMEGA, target)
    t0 = time.time()
    while time.time() - t0 < target / rate + 1.5:
        n = be.read(FW.OVR_NOW)
        ea, eb = be.read(FW.ES_A), be.read(FW.ES_B)
        print(f"t {time.time()-t0:4.2f} w_forced {n:6.0f}  id {be.read(FW.I_D):5.2f} iq {be.read(FW.I_Q):5.2f}  vd {be.read(FW.V_D):6.3f} vq {be.read(FW.V_Q):6.3f}  |e| {math.hypot(ea, eb):5.3f}  est_w {be.read(FW.OMEGA):7.0f}")
        t._watch()
    be.write(FW.OVR_OMEGA, 0.0); time.sleep(target / rate + 0.5)
finally:
    t.cancel = False; t.safe_state(); be.write(FW.OVR_RATE, 0.0); be.disconnect()
