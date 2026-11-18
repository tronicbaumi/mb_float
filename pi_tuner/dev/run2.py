"""dev runner for the new chain: python dev/run2.py rl,bemf [i=8 pp=7 n=6000 v=13.8]"""
import sys, os, time, pickle
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
steps = sys.argv[1].split(",")
kw = dict(a.split("=") for a in sys.argv[2:])
stamp = time.strftime("%H%M%S")
logf = open(os.path.join(HERE, "logs", f"{stamp}_{sys.argv[1].replace(',', '_')}.log"), "w")
t0 = time.time()
def log(s):
    line = f"{time.time() - t0:7.2f} {s}"; print(line, flush=True); logf.write(line + "\n"); logf.flush()
motor = MotorParams(rated_voltage=float(kw.get("v", 13.8)), rated_current=float(kw.get("i", 8.0)),
                    rated_speed_rpm=float(kw.get("n", 6000)), pole_pairs=int(kw.get("pp", 7)), kv_rpm_per_v=float(kw.get("kv", 0)))
be = HardwareBackend(kw.get("port", "COM22"), ELF); be.connect()
t = MotorIdTuner(be, motor, log=log)
caps = []
t.on_capture = lambda r: caps.append(r)
try:
    log(f"state {State.name(int(be.read(FW.STATE)))} vdc {be.read(FW.VDC):.2f} gains {t.read_gains()} est {t.read_est_params()}")
    if "rl" in steps:
        r = t.measure_rl(TuneParams(), repeats=int(kw.get("rep", 3)))
        log(f"RL: R {np.mean(r['r']):.4f} Ld {np.mean(r['ld'])*1e6:.2f} uH Lq {np.mean(r['lq'])*1e6:.2f} uH")
    if "bemf" in steps:
        if "rl" not in steps and "r" in kw:
            t.r_known, t.l_known, t.lq_known = float(kw["r"]), float(kw["ld"]) * 1e-6, float(kw["lq"]) * 1e-6
            t.dead_v, t.dead_knee = float(kw.get("vdt", 0)), float(kw.get("knee", 1))
        b = t.measure_bemf_if()
        log(f"BEMF: flux {b.flux*1e3:.4f} mV*s a_seed {b.a_seed}")
except Exception as exc:
    import traceback; log("ABORTED: " + repr(exc)); log(traceback.format_exc())
    try: t.cancel = False; t.safe_state()
    except Exception as e2: log(f"safe_state failed {e2}")
finally:
    log(f"final state {State.name(int(be.read(FW.STATE)))} faults {int(be.read(FW.FAULTS))} last {int(be.read('mcf.sys.faultsLast'))} gains {t.read_gains()}")
    be.disconnect()
    with open(os.path.join(HERE, "logs", f"{stamp}_caps.pkl"), "wb") as fh:
        pickle.dump(caps, fh)
