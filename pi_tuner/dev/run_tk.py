"""dev: turnkey on the board.  python dev/run_tk.py [i=8 pp=7 n=6000]"""
import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
kw = dict(a.split("=") for a in sys.argv[1:])
logf = open(os.path.join(HERE, "logs", f"{time.strftime('%H%M%S')}_turnkey.log"), "w")
t0 = time.time()
def log(s):
    line = f"{time.time() - t0:7.2f} {s}"; print(line, flush=True); logf.write(line + "\n"); logf.flush()
motor = MotorParams(rated_voltage=float(kw.get("v", 13.8)), rated_current=float(kw.get("i", 8.0)),
                    rated_speed_rpm=float(kw.get("n", 6000)), pole_pairs=int(kw.get("pp", 7)))
be = HardwareBackend("COM22", ELF); be.connect()
t = MotorIdTuner(be, motor, log=log)
try:
    r = t.turnkey(TuneParams(), SpeedTuneParams(), on_stage=lambda k, st, dt, tx: log(f"### STAGE {k}: {st} ({dt:.0f} s) {tx}"))
    for k in sorted(set(r.before) | set(r.after)):
        b, a = r.before.get(k), r.after.get(k)
        if b is not None and a is not None and abs(a - b) > 1e-9 * max(abs(b), 1):
            log(f"   {k:22s} {b:12.6g} -> {a:12.6g}")
except Exception as exc:
    import traceback; log("ABORTED: " + repr(exc)); log(traceback.format_exc())
    try: t.cancel = False; t.safe_state()
    except Exception as e2: log(f"safe_state failed {e2}")
finally:
    log(f"final state {State.name(int(be.read(FW.STATE)))} faults {int(be.read(FW.FAULTS))} last {int(be.read('mcf.sys.faultsLast'))}")
    be.disconnect()
