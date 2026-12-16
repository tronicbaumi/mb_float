"""
test_server_turnkey_sim.py -- the turnkey run of the web GUI engine (mc_tuner_server.py) against the simulator:
stage events, the before / after table, the restore after STOP.

    python test_server_turnkey_sim.py
"""
import sys
import time

from test_server_sim import MOTOR, TP, Client

SP = dict(bandwidth_hz=15.0, integral_ratio=6.0, overshoot_target_pct=15.0)


def main():
    c = Client()
    ok = True

    def check(cond, text):
        nonlocal ok
        print(("ok    " if cond else "FAIL  ") + text)
        ok = ok and cond

    info = c.call("turnkey.info")
    keys = [s["key"] for s in info["stages"]]
    check(keys == ["measure", "model", "current", "speed", "estimator"], f"stages {keys}")
    try:
        c.call("turnkey", stages=keys, tp=TP, sp=SP, motor=MOTOR)
        check(False, "turnkey before connect is refused")
    except RuntimeError as exc:
        check("not connected" in str(exc), "turnkey before connect is refused")

    c.call("connect", sim=True, motor=MOTOR)
    try:
        c.call("turnkey", stages=keys, tp=TP, sp=SP, motor=MOTOR, speeds="100, x")
        check(False, "bad speed list is refused")
    except RuntimeError as exc:
        check("speed list" in str(exc), "bad speed list is refused")

    c.drain()
    t0 = time.time()
    res = c.call("turnkey", stages=keys, tp=TP, sp=SP, motor=MOTOR, repeats=1, timeout=900)
    dt = time.time() - t0
    ev = [e["data"] for e in c.drain("tk_stage")]
    final = {e["key"]: e["status"] for e in ev}
    check(all(final.get(k) == "done" for k in keys), f"all stages done in {dt:.0f} s: {final}")
    check(any(e["status"] == "running" for e in ev), "running events")
    labels = [r["label"] for r in res["table"]]
    check("Current PI d: Kp" in labels and any(l.startswith("Measured:") for l in labels), f"table: {len(labels)} rows")
    check(any(r["changed"] for r in res["table"]), "changed values are marked")
    m = res["measured"]
    check(m and 0.1 < m["r"] < 0.5 and 50e-6 < m["ld"] < 200e-6, f"measured R {m['r']:.4f} ohm, Ld {m['ld'] * 1e6:.1f} uH")

    # STOP during a run: the stage fails, the values are restored
    before = c.call("turnkey.read_back")
    rid = c.send("turnkey", stages=["current", "speed"], tp=TP, sp=SP, motor=MOTOR)
    time.sleep(1.5)
    c.call("stop")
    try:
        c.wait(rid, 60)
        check(False, "STOP ends the turnkey run")
    except RuntimeError as exc:
        check("stopped" in str(exc) or "turnkey run ended" in str(exc), f"STOP ends the run: {exc}")
    after = c.call("turnkey.read_back")
    check(all(abs(after[k] - before[k]) < 1e-9 for k in ("kp_d", "ki_d", "kp_w")), "values restored after STOP")

    c.call("disconnect")
    c.call("shutdown")
    c.p.wait(10)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
