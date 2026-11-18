import sys, os, time, math, pickle
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
idrag, w = float(sys.argv[1]), float(sys.argv[2])
be = HardwareBackend("COM22", ELF); be.connect()
t = MotorIdTuner(be, MotorParams(13.8, 8.0, 10000, 7), log=print)
t.r_known, t.l_known, t.lq_known, t.dead_v, t.dead_knee = 0.0619, 5.8e-6, 10.2e-6, 0.156, 0.72
out = {}
try:
    t._enter_test("d", dict(bias_a=idrag))
    be.write(FW.OVR_RATE, 288.0); be.write(FW.OVR_OMEGA, w); t._wait_forced(w, w / 288 + 5); time.sleep(0.6)
    chans = [FW.ES_A, FW.ES_B, FW.IAB_A, FW.IAB_B, FW.VAB_A, FW.VAB_B]
    cap = be.capture(chans, None, 0.0, True, 2, 0, 4.0); out["drive"] = cap.data
    iq_t, e = t._torque_capture(None, factor=2, w_el=w); print(f"torque capture: iq_t {iq_t:.3f} A, |e| corrected {e:.3f} V")
    bp, cap2 = t._bemf_capture(w, idrag); out["coast"] = cap2.data; out["coast_dt"] = cap2.dt
    print("coast:", bp)
    be.write(FW.OVR_OMEGA, 0.0); time.sleep(w / 288 + 0.5)
finally:
    t.cancel = False; t.safe_state(); be.write(FW.OVR_RATE, 0.0); be.disconnect()
pickle.dump(out, open(os.path.join(HERE, "logs", "if_cap.pkl"), "wb"))
d = out["drive"]
for k in chans: print(f"{k:22s} mean {np.mean(d[k]):7.3f} std {np.std(d[k]):6.3f} min {np.min(d[k]):7.3f} max {np.max(d[k]):7.3f}")
print("|v_ab| mean", np.mean(np.hypot(d[FW.VAB_A], d[FW.VAB_B])), " |es| mean", np.mean(np.hypot(d[FW.ES_A], d[FW.ES_B])), " |i| mean", np.mean(np.hypot(d[FW.IAB_A], d[FW.IAB_B])))
c = out["coast"]
print("coast |es| first/last 20:", np.round(np.hypot(c[FW.ES_A], c[FW.ES_B])[:40:2], 3), np.round(np.hypot(c[FW.IAB_A], c[FW.IAB_B])[:40:2], 2))
