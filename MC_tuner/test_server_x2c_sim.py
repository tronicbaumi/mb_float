"""
test_server_x2c_sim.py -- the pyX2Cscope methods of the web GUI engine (srv_x2c.py) against the simulator, over the JSON-lines
protocol: session / variable list, describe / read / write, a 2-channel scope capture (free running and triggered), the
tick refused while a job runs, set-up save / load, CSV export, the settings key x2c; and (in-process, no hardware) the own
session of a firmware without the tuner harness (x2c_attach_monitor / x2c_close_own).

    python test_server_x2c_sim.py
"""
import json
import os
import sys
import tempfile
import threading
import time

from test_server_sim import MOTOR, TP, Client

KP_D, VDC, I_D, STATE = "mcf.ctl.piD.kp", "mcf.meas.vdc", "mcf.meas.idq.d", "mcf.sys.state"


def main():
    ok = True

    def check(cond, text):
        nonlocal ok
        print(("ok    " if cond else "FAIL  ") + text)
        ok = ok and bool(cond)

    # ---------------------------------------------------------------- in-process: monitor session (fake pyX2Cscope)
    import srv_x2c
    import x2c_session

    class FakeX2c:
        def __init__(self):
            self.closed = False

        def list_variables(self):
            return ["b.x", "a.y[0]"]

        def list_sfr(self):
            return ["PORTA"]

        def get_device_info(self):
            return {"processor_id": 0x8E, "uc_width": "32 bit", "AppVer": 3}

    class FakeBe:
        port = "COM99"

        def __init__(self):
            self.x2c = FakeX2c()

        def disconnect(self):
            self.x2c.closed = True

    class Srv(srv_x2c.X2cMixin):
        def __init__(self):
            self.serial_lock = threading.Lock()
            self.busy, self.connected, self.backend, self.lines = False, False, None, []
            self.init_x2c()

        def log(self, text):
            self.lines.append(text)

    s = Srv()
    check(s.m_x2c_session() == {"mode": "none"}, "no session before connect")
    be = FakeBe()
    r = s.x2c_attach_monitor(be, r"C:\x\gen.X\out\gen\gen.elf")
    check(r.get("port") == "COM99" and "firmware without the tuner's test harness" in s.lines[-1], "monitor attached")
    info = s.m_x2c_session()
    check(info["mode"] == "own" and info["vars"] == ["a.y[0]", "b.x"] and info["sfrs"] == ["PORTA"]
          and info["device"].startswith("processor 0x008E"), f"own session: {info.get('device')}")
    s.busy = True
    check(s.m_x2c_tick(reads=[{"id": 1, "name": "b.x", "sfr": False}]) == {"skipped": "busy"}, "tick refused while busy")
    s.busy = False
    check(s.x2c_close_own() and be.x2c.closed and s.lines[-1] == "disconnected (gen.elf)" and s.x2c_own is None,
          "x2c_close_own closes the port")
    check(not s.x2c_close_own(), "x2c_close_own: nothing open -> False")
    vals = {"x2c": {"level": 1, "ts_us": 50, "pre": 20.0, "watch": [{"scale": 2}], "scope": [{"gain": 1, "color": [1.0, 2, 3]}]}}
    s.settings_fix_x2c(vals)
    x = vals["x2c"]
    check(isinstance(x["level"], float) and isinstance(x["pre"], int) and isinstance(x["watch"][0]["scale"], float)
          and x["scope"][0]["color"] == [1, 2, 3], "settings_fix_x2c keeps the PyQt types")
    check(x2c_session.format_value(-1, dict(fmt="hex", desc=dict(integer=True, bits=16))) == "0xFFFF", "x2c_session imports")

    # ---------------------------------------------------------------- engine over the protocol (simulator)
    c = Client()
    check(c.call("x2c.session") == {"mode": "none"}, "x2c.session before connect: none")
    check(c.call("x2c.tick", reads=[{"id": 1, "name": VDC, "sfr": False}]) == {"skipped": "not connected"},
          "tick before connect is skipped")
    c.call("connect", sim=True, motor=MOTOR)
    info = c.call("x2c.session")
    check(info["mode"] == "shared" and info["kind"] == "sim" and len(info["vars"]) > 50 and KP_D in info["vars"],
          f"shared session: {len(info['vars'])} variables, device '{info['device']}'")

    res = c.call("x2c.tick", describe=[{"id": 1, "name": KP_D, "sfr": False}, {"id": 2, "name": STATE, "sfr": False},
                                       {"id": 3, "name": "no.such", "sfr": False}],
                 reads=[{"id": 1, "name": KP_D, "sfr": False}, {"id": 2, "name": STATE, "sfr": False},
                        {"id": 3, "name": "no.such", "sfr": False}, {"id": 4, "name": VDC, "sfr": False}])
    d = res["desc"]
    check(d["1"]["type"] == "float (sim)" and d["2"]["integer"] and "error" in d["3"], f"describe: {d['2']['type']}")
    check("3" not in res["reads"] and abs(res["reads"]["4"]["v"] - 24.0) < 1 and isinstance(res["reads"]["2"]["v"], int),
          f"reads: {res['reads']}")
    res = c.call("x2c.tick", writes=[{"id": 1, "name": KP_D, "sfr": False, "value": 0.4321}],
                 reads=[{"id": 1, "name": KP_D, "sfr": False}])
    check(res["writes"] == [[KP_D, 0.4321, None]] and abs(res["reads"]["1"]["v"] - 0.4321) < 1e-12, "write + read back")
    g = c.call("gains.read")
    check(abs(g["kp_d"] - 0.4321) < 1e-9, "the tuner sees the written value")
    a = c.call("x2c.tick", reads=[{"id": 5, "name": I_D, "sfr": False}])["reads"]["5"]["v"]
    b = c.call("x2c.tick", reads=[{"id": 5, "name": I_D, "sfr": False}])["reads"]["5"]["v"]
    check(a != b, f"a live value changes ({a:.5f} -> {b:.5f})")

    def capture(trig, factor=1):
        r = c.call("x2c.tick", scope={"op": "arm", "chans": [[I_D, False], [VDC, False]], "trig": trig, "factor": factor})
        sc = r["scope"]
        if sc[0] != "armed":
            return sc, None
        t0 = time.time()
        while time.time() - t0 < 10:
            time.sleep(0.05)
            sc2 = c.call("x2c.tick", scope={"op": "poll"})["scope"]
            if sc2[0] != "waiting":
                return sc, sc2
        return sc, None
    armed, data = capture(None)
    check(armed[0] == "armed" and armed[1] == 490 and armed[2] == 0 and armed[3] == 1, f"armed: {armed}")
    check(data and data[0] == "data" and set(data[1]) == {I_D, VDC} and len(data[1][VDC]) == 490
          and abs(sum(data[1][VDC]) / 490 - 24) < 1, "2-channel capture data")
    armed, data = capture(dict(name=I_D, sfr=False, level=0.0, rising=True, normal=False, pre_pct=25.0), 4)
    check(armed[2] == round(0.25 * 489) and armed[3] == 4 and data and data[2] == armed[2], f"triggered capture, pre {armed[2]}")

    # a job holds the line: the tick is refused meanwhile
    rid = c.send("live.start", axis="d", tp=TP, motor=MOTOR)
    time.sleep(1.5)
    check(c.call("x2c.tick", reads=[{"id": 4, "name": VDC, "sfr": False}]).get("skipped") == "busy", "tick refused while a job runs")
    c.call("live.stop")
    c.wait(rid, 30)
    check("reads" in c.call("x2c.tick", reads=[{"id": 4, "name": VDC, "sfr": False}]), "tick works again after the job")

    # files
    tmp = tempfile.mkdtemp()
    cfg = {"watch": [{"name": VDC, "sfr": False, "live": True, "scale": 1000, "offset": 0, "unit": "mV", "fmt": "auto",
                      "trend": False}], "scope": [{"name": I_D, "sfr": False, "on": True, "gain": 1, "offset": 0,
                                                    "color": [90, 170, 255]}],
           "trig": I_D, "mode": 0, "edge": 0, "level": 0, "pre": 20, "factor": 1, "ts_us": 50, "live": True, "interval": 250,
           "trend_s": 30}
    p = os.path.join(tmp, "setup.json")
    c.call("x2c.save_setup", path=p, cfg=cfg)
    back = c.call("x2c.load_setup", path=p)
    with open(p) as fh:
        raw = fh.read()
    check(back["watch"][0]["unit"] == "mV" and '"scale": 1000.0' in raw and '"level": 0.0' in raw, "set-up save / load")
    try:
        c.call("x2c.load_setup", path=os.path.join(tmp, "missing.json"))
        check(False, "load of a missing file fails")
    except RuntimeError as exc:
        check(str(exc).startswith("not loaded:"), "load of a missing file fails")
    p = os.path.join(tmp, "scope.csv")
    c.call("x2c.export_csv", path=p, t_ms=[-0.05, 0.0, 0.05], names=[I_D, VDC], cols=[[1, 2, None], [24, 24.5, 24]])
    with open(p) as fh:
        rows = fh.read().splitlines()
    check(rows[0] == f"t_ms,{I_D},{VDC}" and rows[1] == "-0.05,1,24" and rows[3] == "0.05,nan,24", f"CSV: {rows}")
    check(c.call("x2c.elf_list", elf=os.path.join(tmp, "none.elf")) == {"missing": True}, "elf_list: missing ELF")

    # settings key x2c: merged with the PyQt types
    c.call("settings.save", values={"x2c": cfg})
    with open(_settings_file()) as fh:
        s = json.load(fh)
    check(isinstance(s["x2c"]["watch"][0]["scale"], float) and isinstance(s["x2c"]["ts_us"], float), "settings key x2c")

    c.call("disconnect")
    check(c.call("x2c.session") == {"mode": "none"}, "no session after disconnect")
    c.call("shutdown")
    c.p.wait(10)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


def _settings_file():
    """the settings file of the engine Client started (test_server_sim.Client)"""
    return os.environ.get("MC_TUNER_SETTINGS") or os.path.join(tempfile.gettempdir(), f"mc_tuner_test_{os.getpid()}.json")


if __name__ == "__main__":
    sys.exit(main())
