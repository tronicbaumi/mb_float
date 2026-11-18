"""dev runner: python dev/run3.py rl,bemf,inertia,friction [i=8 pp=7 n=6000]  (measure_all, auto speeds)"""
import sys, os, time, pickle
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
steps = tuple(sys.argv[1].split(","))
kw = dict(a.split("=") for a in sys.argv[2:])
stamp = time.strftime("%H%M%S")
logf = open(os.path.join(HERE, "logs", f"{stamp}_all_{sys.argv[1].replace(',', '_')}.log"), "w")
t0 = time.time()
def log(s):
    line = f"{time.time() - t0:7.2f} {s}"; print(line, flush=True); logf.write(line + "\n"); logf.flush()
motor = MotorParams(rated_voltage=float(kw.get("v", 13.8)), rated_current=float(kw.get("i", 8.0)),
                    rated_speed_rpm=float(kw.get("n", 6000)), pole_pairs=int(kw.get("pp", 7)), kv_rpm_per_v=float(kw.get("kv", 0)))
be = HardwareBackend(kw.get("port", "COM22"), ELF); be.connect()
t = MotorIdTuner(be, motor, log=log)
prior = None
if "prior" in kw:
    prior = pickle.load(open(kw["prior"], "rb"))
try:
    log(f"state {State.name(int(be.read(FW.STATE)))} vdc {be.read(FW.VDC):.2f}")
    m = t.measure_all(TuneParams(), SpeedTuneParams(), repeats=3, steps=steps, prior=prior)
    for row in m.rows(): log(f"  {row[0]:<52} {row[1]:>10} {row[2]:<16} {row[3]}")
    m.bemf = None
    pickle.dump(m, open(os.path.join(HERE, "logs", f"{stamp}_meas.pkl"), "wb"))
except Exception as exc:
    import traceback; log("ABORTED: " + repr(exc)); log(traceback.format_exc())
    try: t.cancel = False; t.safe_state()
    except Exception as e2: log(f"safe_state failed {e2}")
finally:
    log(f"final state {State.name(int(be.read(FW.STATE)))} faults {int(be.read(FW.FAULTS))} last {int(be.read('mcf.sys.faultsLast'))}")
    be.disconnect()
