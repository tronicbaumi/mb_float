import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
t = MotorIdTuner(be, MotorParams(13.8, 8.0, 6000, 7), log=print)
kp, ki = float(sys.argv[1]), float(sys.argv[2])
try:
    t.write_gains("d", kp, ki); t.write_gains("q", kp, ki)
    t._enter_test("d", dict(bias_a=2.0))
    for k in range(int(sys.argv[3]) if len(sys.argv) > 3 else 2):
        t._measure_r_dc(dict(bias_a=2.0))
finally:
    t.cancel = False; t.safe_state(); be.disconnect()
