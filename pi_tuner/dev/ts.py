import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
mx = [0]*8
for _ in range(40):
    v = [int(be.read(f"mcf.test.timestamps[{k}]")) for k in range(8)]
    mx = [max(a, b) for a, b in zip(mx, v)]
print("max timestamps", mx)
be.disconnect()
