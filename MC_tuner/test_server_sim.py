"""
test_server_sim.py -- the headless engine of the web GUI (mc_tuner_server.py) against the simulator, over its JSON-lines
protocol exactly as webgui/electron/main.cjs uses it: connect, read / write gains, capture, auto-tune, live, STOP.

    python test_server_sim.py
"""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))


class Client:
    def __init__(self):
        # a settings file of its own: a test must not change the user's mc_tuner_settings.json
        env = dict(os.environ)
        env.setdefault("MC_TUNER_SETTINGS", os.path.join(tempfile.gettempdir(), f"mc_tuner_test_{os.getpid()}.json"))
        self.p = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "mc_tuner_server.py")], cwd=HERE, env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, encoding="utf-8", bufsize=1)
        self.replies, self.events, self.next_id = {}, queue.Queue(), 1
        self.cv = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            msg = json.loads(line)                       # must always be valid JSON (no NaN)
            if "id" in msg:
                with self.cv:
                    self.replies[msg["id"]] = msg
                    self.cv.notify_all()
            else:
                self.events.put(msg)

    def send(self, method, **params):
        rid, self.next_id = self.next_id, self.next_id + 1
        self.p.stdin.write(json.dumps({"id": rid, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        return rid

    def wait(self, rid, timeout=120):
        with self.cv:
            if not self.cv.wait_for(lambda: rid in self.replies, timeout):
                raise TimeoutError(f"no reply to request {rid}")
            msg = self.replies.pop(rid)
        if "error" in msg:
            raise RuntimeError(msg["error"])
        return msg["result"]

    def call(self, method, timeout=120, **params):
        return self.wait(self.send(method, **params), timeout)

    def drain(self, kind=None):
        out = []
        while True:
            try:
                ev = self.events.get_nowait()
            except queue.Empty:
                return out
            if kind is None or ev["event"] == kind:
                out.append(ev)


MOTOR = dict(rated_voltage=24.0, rated_current=9.01, rated_speed_rpm=4000, pole_pairs=4, kv_rpm_per_v=0)
TP = dict(bandwidth_hz=400, overshoot_target_pct=8, loop_delay_us=75, q_mode="locked")


def main():
    c = Client()
    ok = True

    def check(cond, text):
        nonlocal ok
        print(("ok    " if cond else "FAIL  ") + text)
        ok = ok and cond

    d = c.call("derived", motor=MOTOR, axis="d", q_mode="locked")
    check(d["amp"] > 0 and "f_el" in d["text"], f"derived: amp {d['amp']:.2f} A, half {d['half_ms']:.1f} ms")
    try:
        c.call("capture", axis="d", tp=TP, motor=MOTOR)
        check(False, "capture before connect is refused")
    except RuntimeError as exc:
        check("not connected" in str(exc), "capture before connect is refused")

    res = c.call("connect", sim=True, motor=MOTOR)
    check(res["sim"] and "kp_d" in res["gains"], f"connect (sim): Kp_d {res['gains']['kp_d']:.4f}")
    time.sleep(1.5)
    st = c.drain("status")
    check(bool(st) and st[-1]["data"]["ok"], f"status events: {st[-1]['data'] if st else None}")

    g = c.call("gains.write", gains={"d": [0.3, 700.0], "q": [0.3, 700.0]})
    check(abs(g["kp_d"] - 0.3) < 1e-6 and abs(g["ki_q"] - 700.0) < 1e-3, "gains.write -> read back")

    c.drain()
    c.call("capture", axis="d", tp=TP, motor=MOTOR)
    caps = [e["data"] for e in c.drain("capture") if e["data"]["kind"] == "current"]
    check(len(caps) == 1 and len(caps[0]["t_ms"]) == len(caps[0]["measured"]) > 100,
          f"capture event: {len(caps[0]['t_ms']) if caps else 0} samples")
    if caps:
        check(caps[0]["ident"] and caps[0]["ident"]["ok"], f"identified R={caps[0]['ident']['r']:.4f} ohm "
                                                           f"L={caps[0]['ident']['l'] * 1e6:.1f} uH")

    # a second job while one runs is refused; STOP ends a live mode
    rid = c.send("live.start", axis="d", tp=TP, motor=MOTOR)
    time.sleep(2.0)
    try:
        c.call("gains.read")
        check(False, "job while live is refused")
    except RuntimeError as exc:
        check("busy" in str(exc), "job while live is refused")
    c.call("live.gains", axis="d", kp=0.25, ki=650.0)
    time.sleep(1.5)
    n_live = len([e for e in c.drain("capture") if e["data"]["kind"] == "current"])
    check(n_live >= 2, f"live captures: {n_live}")
    c.call("live.stop")
    c.wait(rid, 30)
    g = c.call("gains.read")
    check(abs(g["kp_d"] - 0.25) < 1e-6, "live.gains was written")

    res = c.call("autotune", axes=["d"], tp=TP, motor=MOTOR, timeout=300)
    check(res["gains"]["kp_d"] > 0, f"autotune Id: Kp {res['gains']['kp_d']:.4f} Ki {res['gains']['ki_d']:.1f}")

    check(c.call("stop") is True, "stop")
    check(c.call("disconnect") is True, "disconnect")
    c.call("shutdown")
    c.p.wait(10)
    check(c.p.returncode == 0, "server exits after shutdown")
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
