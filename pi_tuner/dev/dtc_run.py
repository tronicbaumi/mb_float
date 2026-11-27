"""sensorless low-speed run with the dead-time compensation off / on / off / on (rotor free, 24 V, <= 2 A supply).
Compares the speed ripple of the estimator and the q current.   usage: python dev/dtc_run.py [port] [rpm] [dead_v] [knee]"""
import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *

ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
port = sys.argv[1] if len(sys.argv) > 1 else "COM3"
rpm = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0
dv = float(sys.argv[3]) if len(sys.argv) > 3 else 0.232
kn = float(sys.argv[4]) if len(sys.argv) > 4 else 0.86
assert rpm <= 1000.0
lim = SafetyLimits(imag_abort_a=5.0, max_test_rpm=1000.0)
be = HardwareBackend(port, ELF, limits=lim); be.connect()
t = MotorIdTuner(be, MotorParams(24.0, 9.01, 3000, 4), log=print)


def sample(sec=3.0):
    r, iq, id_, im, n = [], [], [], [], 0
    t0 = time.time()
    while time.time() - t0 < sec:
        r.append(float(be.read(FW.RPM))); iq.append(float(be.read(FW.I_Q))); id_.append(float(be.read(FW.I_D)))
        im.append(float(be.read(FW.IMAG)))
        if im[-1] > 5.0 or int(be.read(FW.FAULTS)) != 0:
            raise TunerAbort(f"abort: |i| {im[-1]:.2f} A faults {int(be.read(FW.FAULTS))}")
    r, iq, id_, im = map(np.array, (r, iq, id_, im))
    return dict(rpm=r.mean(), rpm_sd=r.std(), iq=iq.mean(), iq_sd=iq.std(), id_sd=id_.std(), imax=im.max(), n=len(r))


try:
    be.write(FW.DTC_VOLT, 0.0); be.write(FW.DTC_KNEE, kn)
    print("state", State.name(int(be.read(FW.STATE))), "vdc", be.read(FW.VDC))
    be.write(FW.REMOTE, 1); be.write(FW.SPEED, rpm); be.write(FW.RUN, 1)
    t0 = time.time()
    while time.time() - t0 < 8.0 and State.name(int(be.read(FW.STATE))) != "RUNNING":
        time.sleep(0.1)
    st = State.name(int(be.read(FW.STATE)))
    print("state after start:", st, "rpm", be.read(FW.RPM))
    if st != "RUNNING":
        raise TunerAbort("did not reach RUNNING, faults " + str(int(be.read(FW.FAULTS))))
    time.sleep(2.0)
    out = []
    for k, on in enumerate((0, 1, 0, 1)):
        be.write(FW.DTC_VOLT, dv if on else 0.0)
        time.sleep(1.5)
        s = sample(3.0); s["comp"] = on; out.append(s)
        print(f"comp {'ON ' if on else 'off'}: rpm {s['rpm']:7.1f} +-{s['rpm_sd']:5.2f}   iq {s['iq']:6.3f} +-{s['iq_sd']:5.3f} A   id sd {s['id_sd']:5.3f} A   imax {s['imax']:.2f} A   ({s['n']} samples)")
finally:
    try: be.write(FW.DTC_VOLT, 0.0)
    except Exception as e: print("dtc off failed", e)
    try: be.write(FW.RUN, 0)
    except Exception as e: print("run=0 failed", e)
    time.sleep(1.5)
    try: print("final state", State.name(int(be.read(FW.STATE))), "faults", int(be.read(FW.FAULTS)))
    except Exception as e: print(e)
    t.cancel = False
    try: t.safe_state()
    except Exception as e: print("safe_state", e)
    be.disconnect()
