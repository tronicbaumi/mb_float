"""
test_server_tuning_sim.py -- the engine methods of the tabs Motor identification and Speed loop (srv_tuning.py) against
the simulator, over the JSON-lines protocol: speed gains, design, capture, auto-tune, live; the motor measurement step by
step (partial results), cogging identification / comparison / switch, clear.

    python test_server_tuning_sim.py
"""
import math
import sys
import time

from test_server_sim import MOTOR, TP, Client

SP = dict(bandwidth_hz=15.0, integral_ratio=6.0, overshoot_target_pct=15.0, base_rpm=None, amp_el=None, halfperiod_s=None)


def main():
    c = Client()
    ok = True

    def check(cond, text):
        nonlocal ok
        print(("ok    " if cond else "FAIL  ") + text)
        ok = ok and cond

    d = c.call("speed.derived", motor=MOTOR)
    check(d["base_rpm"] > 0 and d["amp_el"] > 0, f"speed.derived: base {d['base_rpm']:.0f} rpm, amp {d['amp_el']:.0f} rad/s el")
    g = c.call("speed.design", a=7400.0, bw=15.0, ratio=6.0)
    check(abs(g["kp"] - 2 * math.pi * 15 / 7400) < 1e-9, f"speed.design: Kp {g['kp']:.5f} Ki {g['ki']:.4f}")
    try:
        c.call("speed.capture", sp=SP, motor=MOTOR)
        check(False, "speed capture before connect is refused")
    except RuntimeError as exc:
        check("not connected" in str(exc), "speed capture before connect is refused")
    m0 = c.call("ident.get")
    check(isinstance(m0["rows"], list) and m0["friction"] is None and m0["cogging"] is None, "ident.get: empty measurement")

    res = c.call("connect", sim=True, motor=MOTOR)
    sg0 = res["speed_gains"]
    check("kp_w" in sg0, f"connect: speed gains Kp {sg0['kp_w']:.5f} Ki {sg0['ki_w']:.4f}")

    g = c.call("speed.write", kp=0.02, ki=0.3)
    check(abs(g["kp_w"] - 0.02) < 1e-9 and abs(g["ki_w"] - 0.3) < 1e-9, "speed.write -> read back")
    check(abs(c.call("speed.read")["kp_w"] - 0.02) < 1e-9, "speed.read")

    c.drain()
    t0 = time.time()
    c.call("speed.capture", sp=SP, motor=MOTOR, est_flux=9.28)
    caps = [e["data"] for e in c.drain("capture") if e["data"]["kind"] == "speed"]
    check(len(caps) == 1, f"speed capture event ({time.time() - t0:.0f} s)")
    if caps:
        s = caps[0]
        check(len(s["t_ms"]) == len(s["measured"]) == len(s["target"]) == len(s["iq"]) > 50, f"speed trace: {len(s['t_ms'])} samples")
        check(s["metrics"] and s["metrics"]["ok"], f"step metrics: overshoot {s['metrics']['overshoot_pct']}")
        check(s["ident"] and s["ident"]["ok"] and s["ident"]["a"] > 0 and s["ident"]["j"] > 0,
              f"plant identified: a {s['ident']['a']:.0f}, b {s['ident']['b']:.2f}, J {s['ident']['j']:.2e} ({s['ident']['flux_src']})")

    t0 = time.time()
    r = c.call("speed.autotune", sp=SP, motor=MOTOR, timeout=300)
    check(r["gains"]["kp_w"] > 0 and abs(r["gains"]["kp_w"] - 0.02) > 1e-6,
          f"speed.autotune: Kp {r['gains']['kp_w']:.5f} Ki {r['gains']['ki_w']:.4f} ({time.time() - t0:.0f} s)")

    c.drain()
    rid = c.send("speed.live_start", sp=SP, motor=MOTOR)
    time.sleep(1.0)
    lv = [e["data"] for e in c.drain("live")]
    check("w" in lv, f"live events: {lv}")
    time.sleep(5.0)
    c.call("speed.live_gains", kp=0.015, ki=0.25)
    time.sleep(4.0)
    ev = c.drain()
    n_live = len([e for e in ev if e["event"] == "capture" and e["data"]["kind"] == "speed"])
    check(n_live >= 2, f"live speed captures: {n_live}")
    c.call("live.stop")
    c.wait(rid, 60)
    logs = [e["data"] for e in ev + c.drain() if e["event"] == "log"]
    check(any("live: wrote speed" in t for t in logs), "live: the gains were written")
    check(abs(c.call("speed.read")["kp_w"] - 0.015) < 1e-9, "live gains on the target")

    # ---- motor identification step by step
    c.drain()
    t0 = time.time()
    r = c.call("ident.measure", steps=["rl"], tp=TP, sp=SP, motor=MOTOR, repeats=1, est_flux=9.28, timeout=300)
    meas = [e["data"] for e in c.drain("measurement")]
    check(bool(meas) and meas[-1]["r"] and 0.1 < meas[-1]["r"] < 0.5, f"R and L: R {meas[-1]['r']:.4f} ohm, "
          f"Ld {meas[-1]['ld'] * 1e6:.1f} uH ({time.time() - t0:.0f} s)")
    check(r["bw_run"] and r["bw_run"] >= 300 and "kp_d" in r["snapshot"] and "kp_w" in r["snapshot"], f"result: bw_run {r['bw_run']}")
    check(len(meas) >= 2, f"partial + final measurement events: {len(meas)}")
    try:
        c.call("ident.measure", steps=["friction"], tp=TP, sp=SP, motor=MOTOR, speeds="100, x")
        check(False, "bad speed list is refused")
    except RuntimeError as exc:
        check("speed list" in str(exc), "bad speed list is refused")

    t0 = time.time()
    c.call("ident.measure", steps=["bemf"], tp=TP, sp=SP, motor=MOTOR, repeats=1, timeout=300)
    ev = c.drain()
    meas = [e["data"] for e in ev if e["event"] == "measurement"]
    emf = [e["data"] for e in ev if e["event"] == "capture" and e["data"]["kind"] == "emf"]
    check(meas and meas[-1]["flux"] and 5e-3 < meas[-1]["flux"] < 15e-3, f"BEMF: flux {meas[-1]['flux'] * 1e3:.3f} mV*s "
          f"({time.time() - t0:.0f} s)")
    check(bool(emf) and all(e["axis"] in ("b", "e") for e in emf) and len(emf[-1]["alpha"]) > 10,
          f"back-EMF traces: {len(emf)}, {emf[-1].get('title', '') if emf else ''}")

    t0 = time.time()
    c.call("ident.measure", steps=["friction", "inertia"], tp=TP, sp=SP, motor=MOTOR, repeats=1, timeout=400)
    ev = c.drain()
    meas = [e["data"] for e in ev if e["event"] == "measurement"]
    fr = [e["data"] for e in ev if e["event"] == "capture" and e["data"]["kind"] == "friction"]
    sw = [e["data"] for e in ev if e["event"] == "capture" and e["data"]["kind"] == "speed"]
    last = meas[-1] if meas else {}
    check(last.get("inertia") and last["inertia"] > 0 and last.get("friction") and len(last["friction"]["points"]) >= 2,
          f"inertia {last.get('inertia')}, friction points {len(last['friction']['points']) if last.get('friction') else 0} "
          f"({time.time() - t0:.0f} s)")
    check(bool(fr) and len(fr[-1]["fit_rpm"]) == 20, "friction capture event with the fit")
    check(bool(sw), f"inertia speed steps as speed captures: {len(sw)}")
    check(any(r[0] == "Inertia" and r[1] != "n/a" for r in last.get("rows", [])), "rows: inertia")

    t0 = time.time()
    c.call("ident.measure", steps=["cogging"], tp=TP, sp=SP, motor=MOTOR, repeats=1, cog_time=2, timeout=300)
    ev = c.drain()
    cg = [e["data"] for e in ev if e["event"] == "capture" and e["data"]["kind"] == "cogging"]
    meas = [e["data"] for e in ev if e["event"] == "measurement"]
    check(bool(cg) and len(cg[-1]["torque_mnm"]) == 720, f"cogging identified ({time.time() - t0:.0f} s)")
    check(meas and meas[-1]["cogging"] and any(r[0].startswith("Cogging") for r in meas[-1]["rows"]), "cogging in the measurement")
    t0 = time.time()
    c.call("ident.cog_compare", sp=SP, motor=MOTOR, cog_time=2, timeout=300)
    meas = [e["data"] for e in c.drain("measurement")]
    cgm = meas[-1]["cogging"] if meas else None
    check(cgm and cgm["off"] and cgm["on"] and max(cgm["on"]) - min(cgm["on"]) < 0.4 * (max(cgm["off"]) - min(cgm["off"])),
          f"comparison: {cgm['title'] if cgm else ''} ({time.time() - t0:.0f} s)")
    check(c.call("ident.cog_switch", on=False) is False, "compensation off")
    check(c.call("ident.cog_switch", on=True) is True, "compensation on")

    check(c.call("ident.clear", pole_pairs=4) is True, "clear")
    meas = [e["data"] for e in c.drain("measurement")]
    check(meas and meas[-1]["r"] is None and meas[-1]["friction"] is None and meas[-1]["cogging"] is None, "cleared measurement")

    check(c.call("stop") is True, "stop")
    check(c.call("disconnect") is True, "disconnect")
    c.call("shutdown")
    c.p.wait(10)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
