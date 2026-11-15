"""Spin check with the gains currently in the firmware (guarded by the tuner's safety layer)."""
import os, time
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM3", ELF); be.connect()
t = Tuner(be, MotorParams(), log=print)
try:
    print("state", State.name(int(be.read(FW.STATE))), "gains", {k: round(v, 4) for k, v in t.read_gains().items()})
    be.write(FW.REMOTE, 1); be.write(FW.SPEED, 1000); be.write(FW.RUN, 1)
    t._wait_state(State.RUNNING, 8.0, "RUNNING")
    for rpm in (1000, 1500, 1000):
        be.write(FW.SPEED, rpm); t._sleep(2.5); t._watch()
        rows = []
        for _ in range(3):
            rows.append([be.read(n) for n in (FW.RPM, FW.I_D, FW.I_Q, FW.V_Q, FW.IMAG)]); time.sleep(0.3)
        a = np.array(rows).mean(axis=0)
        print(f"cmd {rpm:5d} rpm | rpmEst {a[0]:8.1f} id {a[1]:6.3f} A iq {a[2]:6.3f} A vq {a[3]:6.3f} V |i| {a[4]:6.3f} A | state {State.name(int(be.read(FW.STATE)))} faults {int(be.read(FW.FAULTS))}")
except Exception as exc:
    print("ABORTED:", type(exc).__name__, exc)
finally:
    t.cancel = False; t.safe_state()
    print("final: state", State.name(int(be.read(FW.STATE))), "faults", int(be.read(FW.FAULTS)), "remote", int(be.read(FW.REMOTE)), "run", int(be.read(FW.RUN)), "guard", int(be.read(FW.GUARD)))
    be.disconnect()
