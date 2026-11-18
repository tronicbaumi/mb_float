"""dev runner: python dev/run.py <step[,step]> [key=val ...]  -- logs to dev/logs/"""
import sys, os, time, json, pickle
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
steps = tuple(sys.argv[1].split(","))
kw = dict(a.split("=") for a in sys.argv[2:])
stamp = time.strftime("%H%M%S")
logf = open(os.path.join(HERE, "logs", f"{stamp}_{sys.argv[1].replace(',', '_')}.log"), "w")
t0 = time.time()
def log(s):
    line = f"{time.time() - t0:7.2f} {s}"
    print(line, flush=True); logf.write(line + "\n"); logf.flush()
motor = MotorParams(rated_voltage=float(kw.get("v", 13.8)), rated_current=float(kw.get("i", 8.0)),
                    rated_speed_rpm=float(kw.get("n", 6000)), pole_pairs=int(kw.get("pp", 7)))
be = HardwareBackend(kw.get("port", "COM22"), ELF); be.connect()
t = MotorIdTuner(be, motor, log=log)
caps = []
t.on_capture = lambda r: caps.append(r)
try:
    log(f"state {State.name(int(be.read(FW.STATE)))} vdc {be.read(FW.VDC):.2f} gains {t.read_gains()}")
    m = t.measure_all(TuneParams(), SpeedTuneParams(), repeats=int(kw.get("rep", 3)), steps=steps)
    for row in m.rows(): log(f"  {row[0]:<52} {row[1]:>10} {row[2]:<16} {row[3]}")
except Exception as exc:
    import traceback; log("ABORTED: " + repr(exc)); log(traceback.format_exc())
    try: t.cancel = False; t.safe_state()
    except Exception as e2: log(f"safe_state failed {e2}")
finally:
    log(f"final state {State.name(int(be.read(FW.STATE)))} faults {int(be.read(FW.FAULTS))} last {int(be.read('mcf.sys.faultsLast'))} gains {t.read_gains()}")
    be.disconnect()
    try:
        with open(os.path.join(HERE, "logs", f"{stamp}_caps.pkl"), "wb") as fh:
            pickle.dump([getattr(c, "capture", None) for c in caps], fh)
    except Exception as e: log(f"pickle failed {e}")
