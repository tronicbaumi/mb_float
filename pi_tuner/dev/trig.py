import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
t = MotorIdTuner(be, MotorParams(13.8, 8.0, 6000, 7), log=print)
chans = [FW.ES_A, FW.ES_B, FW.IAB_A, FW.IAB_B]
try:
    t._enter_test("d", dict(bias_a=2.4))
    for factor, pre, wait in [(13, 6, 0.0), (13, 6, 0.1), (2, 20, 0.0), (13, 20, 0.0)]:
        be.write(FW.IREF_D, 2.4); time.sleep(0.3)
        def cb():
            time.sleep(wait); be.write(FW.IREF_D, 0.0)
        try:
            t0 = time.time()
            cap = be.capture(chans, FW.IREF_D, 1.2, False, factor, pre, 3.0, start_cb=cb)
            k = int(np.argmax(cap.data[FW.IREF_D] < 1.2))
            print(f"factor {factor} pre {pre} wait {wait}: OK in {time.time()-t0:.2f}s, edge at sample {k}, n {len(cap.t)}")
        except TimeoutError:
            print(f"factor {factor} pre {pre} wait {wait}: TIMEOUT")
finally:
    t.cancel = False; t.safe_state(); be.disconnect()
