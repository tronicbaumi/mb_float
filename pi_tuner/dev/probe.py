import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
try:
    for n in [FW.STATE, FW.FAULTS, "mcf.sys.faultsLast", FW.VDC, FW.IMAG, FW.EP_MAGIC, FW.EP_RS, FW.EP_L0, FW.EP_FLUX, FW.COG_MAGIC,
              FW.KP_D, FW.KI_D, "mcf.mot.magic", "mcf.mot.polePairs", "mcf.mot.stCurrent", "mcf.test.overrideOmegaNow", "mcf.sys.isrCount", "mcf.cal.offsetA", "mcf.cal.offsetB", FW.REMOTE, FW.RUN, FW.GUARD, "mcf.meas.potNorm"]:
        print(f"{n:30s} {be.read(n)}")
    a = be.read("mcf.sys.isrCount"); time.sleep(0.5); print("isr advance", be.read("mcf.sys.isrCount") - a)
finally:
    be.disconnect()
