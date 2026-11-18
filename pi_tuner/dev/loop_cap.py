import sys, os, time, math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
rpm = float(sys.argv[1]); factor = int(sys.argv[2]) if len(sys.argv) > 2 else 1
if len(sys.argv) > 4: be.write(FW.KP_D, float(sys.argv[3])); be.write(FW.KP_Q, float(sys.argv[3])); be.write(FW.KI_D, float(sys.argv[4])); be.write(FW.KI_Q, float(sys.argv[4]))
try:
    print("gains", be.read(FW.KP_D), be.read(FW.KI_D), be.read(FW.KP_Q), be.read(FW.KI_Q), "est", be.read(FW.EP_RS), be.read(FW.EP_L0), be.read(FW.EP_KESDQ), be.read(FW.EP_KVEL))
    be.write(FW.REMOTE, 1); be.write(FW.SPEED, rpm); be.write(FW.RUN, 1)
    t0 = time.time()
    while int(be.read(FW.STATE)) != State.RUNNING and time.time() - t0 < 10: time.sleep(0.1)
    time.sleep(2.0)
    cap = be.capture([FW.I_D, FW.I_Q, FW.ICMD_Q, FW.V_D, FW.V_Q, FW.OMEGA], None, 0.0, True, factor, 0, 4.0)
    d = cap.data
    for k, v in d.items(): print(f"{k:20s} mean {np.mean(v):8.3f} std {np.std(v):7.3f}")
    # dominant frequency of id
    x = d[FW.I_D] - np.mean(d[FW.I_D]); f = np.fft.rfftfreq(len(x), cap.dt); a = np.abs(np.fft.rfft(x))
    top = np.argsort(a)[-4:][::-1]; print("id spectrum peaks [Hz]:", [(round(f[i]), round(a[i] / len(x) * 2, 2)) for i in top], " f_el", rpm / 60 * 7)
    print("id samples:", np.round(d[FW.I_D][:40], 2))
finally:
    be.write(FW.RUN, 0); time.sleep(0.3)
    t0 = time.time()
    while int(be.read(FW.STATE)) not in (State.STOPPED, State.FAULT) and time.time() - t0 < 30: time.sleep(0.2)
    be.write(FW.REMOTE, 0); print("final", State.name(int(be.read(FW.STATE)))); be.disconnect()
