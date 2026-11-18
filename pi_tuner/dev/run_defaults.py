"""run the motor with the compiled-in defaults only: remote speed command, no tuner configuration"""
import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
try:
    print("pp", be.read(FW.mot("polePairs")), "flux", be.read(FW.EP_FLUX), "stCurrent", be.read(FW.mot("stCurrent")), "state", State.name(int(be.read(FW.STATE))))
    be.write(FW.REMOTE, 1); be.write(FW.SPEED, 600.0); be.write(FW.RUN, 1)
    t0 = time.time()
    while time.time() - t0 < 10:
        st = int(be.read(FW.STATE))
        if st == State.FAULT: print("FAULT", int(be.read(FW.FAULTS))); break
        if st == State.RUNNING and time.time() - t0 > 3: break
        time.sleep(0.1)
    for rpm in (600.0, 1000.0, 300.0, -600.0):
        if rpm < 0:
            be.write(FW.RUN, 0); time.sleep(0.2)
            while int(be.read(FW.STATE)) not in (State.STOPPED, State.FAULT): time.sleep(0.1)
            be.write(FW.SPEED, rpm); be.write(FW.RUN, 1)
        else:
            be.write(FW.SPEED, rpm)
        time.sleep(2.5)
        rr = [be.read(FW.RPM) for _ in range(10)]
        print(f"cmd {rpm:6.0f} rpm: state {State.name(int(be.read(FW.STATE)))}, rpm {np.mean(rr):7.1f} (+-{np.std(rr):.1f}), iq {be.read(FW.I_Q):.3f} A, faults {int(be.read(FW.FAULTS))}")
finally:
    be.write(FW.RUN, 0); time.sleep(0.3); be.write(FW.REMOTE, 0)
    t0 = time.time()
    while int(be.read(FW.STATE)) not in (State.STOPPED, State.FAULT) and time.time() - t0 < 30: time.sleep(0.2)
    print("final", State.name(int(be.read(FW.STATE))), int(be.read("mcf.sys.faultsLast")))
    be.disconnect()
