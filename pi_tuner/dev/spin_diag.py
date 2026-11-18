"""sensorless run with the configuration in the target: speed staircase, log iq / voltage / estimator"""
import sys, os, time, math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
speeds = [float(x) for x in sys.argv[1].split(",")]
try:
    print("config: speedMax", be.read(FW.mot("speedMaxRpm")), "iqMax", be.read(FW.mot("iqMax")), "flux", be.read(FW.EP_FLUX), "vdc", be.read(FW.VDC))
    be.write(FW.REMOTE, 1); be.write(FW.SPEED, speeds[0]); be.write(FW.RUN, 1)
    t0 = time.time()
    while int(be.read(FW.STATE)) != State.RUNNING and time.time() - t0 < 10: time.sleep(0.1)
    for rpm in speeds:
        be.write(FW.SPEED, rpm)
        for _ in range(12):
            time.sleep(0.25)
            st = int(be.read(FW.STATE)); im = be.read(FW.IMAG)
            vq, vd = be.read(FW.V_Q), be.read(FW.V_D)
            print(f"cmd {rpm:5.0f} rpm: {State.name(st):8s} est {be.read(FW.RPM):6.0f} rpm  iq {be.read(FW.I_Q):5.2f} id {be.read(FW.I_D):5.2f} |I| {im:5.2f}  |v| {math.hypot(vd, vq):5.2f} V (limit {be.read('mcf.ctl.vLimit'):.2f})  faults {int(be.read(FW.FAULTS))}")
            if st != State.RUNNING or im > 7.5:
                raise SystemExit("stop")
finally:
    be.write(FW.RUN, 0); time.sleep(0.3)
    t0 = time.time()
    while int(be.read(FW.STATE)) not in (State.STOPPED, State.FAULT) and time.time() - t0 < 30: time.sleep(0.2)
    be.write(FW.REMOTE, 0)
    print("final", State.name(int(be.read(FW.STATE))), int(be.read("mcf.sys.faultsLast"))); be.disconnect()
