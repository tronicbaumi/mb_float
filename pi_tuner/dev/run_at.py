import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
t = MotorIdTuner(be, MotorParams(13.8, 8.0, 6000, 7), log=print)
try:
    t.measure_rl(TuneParams(), repeats=2)
    res = t.autotune(["d", "q"], TuneParams(bandwidth_hz=400))
finally:
    t.cancel = False; t.safe_state(); be.disconnect()
