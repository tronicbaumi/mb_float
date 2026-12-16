"""
test_server_sensors_sim.py -- the Hall sensors / Encoder (QEI) part of the web GUI engine (srv_sensors.py):

  1. over the protocol against the simulator (it has no Hall sensors / encoder): the requests are refused, the settings keys
     "hall" / "qei" get the types of the PyQt GUI;
  2. in-process with a fake tuner that returns Hall / encoder results: the result JSON, the partial sector table of a failure;
  3. the export rows and the export warnings against the PyQt GUI (MC_tuner.py hall_export_rows / qei_export_rows /
     _export_prepare) with the same values.

    python test_server_sensors_sim.py
"""
import json
import math
import os
import sys
import tempfile
import threading

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="sensors_srv_")
os.environ["MC_TUNER_SETTINGS"] = os.path.join(TMP, "settings.json")
sys.path.insert(0, HERE)

from test_server_sim import MOTOR, Client  # noqa: E402

ok = True


def check(cond, text):
    global ok
    print(("ok    " if cond else "FAIL  ") + text)
    ok = ok and bool(cond)


def refused(c, method, words, **params):
    try:
        c.call(method, **params)
    except RuntimeError as exc:
        return words in str(exc), str(exc)
    return False, "accepted"


SEQ = [5, 4, 6, 2, 3, 1]
EDGE = [math.radians(a) for a in (-150.0, -92.0, -31.0, 29.0, 88.0, 151.0)]
HP = dict(control="torque", iq=1.0, speed_rpm=300, max_rpm=1000, i_slew=100, cal_current=3.0, cal_rate=4.0, calibrate=True,
          table=None, interp=True, offset_deg=0, pin_a=6, pin_b=7, pin_c=8, invert=0, t_hold=0.5, t_run=1.5)
QP = dict(lines=1000, control="torque", iq=1.0, speed_rpm=300, max_rpm=1000, i_slew=100, cal_current=3.0, cal_rate=4.0,
          calibrate=True, zero=None, dir=1, swap_ab=False, use_index=False, speed_cycles=100, speed_filt=0.4, offset_deg=0,
          pos_loop=False, pos_kp=10, pos_speed_max=500, pos_step_deg=90, t_hold=0.5, t_run=1.5)


# ------------------------------------------------------------------------------------------------ 1. protocol, simulator
def part_protocol():
    c = Client()
    check(refused(c, "hall.run", "not connected", full=False, hp=HP)[0], "hall.run before connect is refused")
    check(c.call("hall.pins") is None and c.call("qei.monitor") is None, "live monitors: nothing before connect")
    res = c.call("connect", sim=True, motor=MOTOR)
    check(res["hall"] is False and res["qei"] is False, "simulator: no Hall / encoder mode")
    r, txt = refused(c, "hall.run", "no Hall mode", full=True, hp=HP)
    check(r, f"hall.run refused: {txt}")
    r, txt = refused(c, "qei.run", "no encoder mode", full=False, qp=QP)
    check(r, f"qei.run refused: {txt}")
    check(c.call("hall.pins") is None and c.call("qei.monitor") is None, "live monitors: nothing without the modes")

    # JavaScript numbers: 6 for 6.0, 1234.0 for 1234 ... -> the types the PyQt loader checks (isinstance int / float)
    with open(os.environ["MC_TUNER_SETTINGS"], "w") as fh:
        json.dump({"x2c": {"keep": 1}, "hall": {"old": 1}}, fh)
    c.call("settings.save", values={
        "hall": {"table": [[5.0, 4, 6, 2, 3, 1], EDGE], "pins": [4.0, 5, 6], "invert": 2.0, "offset_deg": 5, "interp": 1},
        "qei": {"cal": [1234.0, -1.0], "lines": 500.0, "swap": 1, "offset_deg": -4, "win": 200.0, "filt": 1, "ical": 2}})
    with open(os.environ["MC_TUNER_SETTINGS"]) as fh:
        s = json.load(fh)
    h, q = s["hall"], s["qei"]
    check(s.get("x2c") == {"keep": 1} and "old" not in h, "settings merged: other keys kept, hall replaced as a whole")
    check(all(isinstance(v, int) for v in h["table"][0]) and all(isinstance(v, float) for v in h["table"][1])
          and h["pins"] == [4, 5, 6] and all(isinstance(v, int) for v in h["pins"]) and isinstance(h["invert"], int)
          and isinstance(h["offset_deg"], float) and h["interp"] is True, f"hall types: {h['pins']} {h['invert']!r} {h['offset_deg']!r}")
    check(q["cal"] == [1234, -1] and isinstance(q["cal"][0], int) and isinstance(q["lines"], int) and isinstance(q["win"], int)
          and isinstance(q["offset_deg"], float) and isinstance(q["filt"], float) and isinstance(q["ical"], float)
          and q["swap"] is True, f"qei types: {q}")
    c.call("settings.save", values={"hall": {"table": None, "pins": [6, 7, 8], "invert": 0, "offset_deg": 0.0, "interp": True},
                                    "qei": {"cal": None, "lines": 1000, "swap": False, "offset_deg": 0.0, "win": 100,
                                            "filt": 0.4, "ical": 3.0}})
    s = c.call("settings.load")
    check(s["hall"]["table"] is None and s["qei"]["cal"] is None, "no calibration -> null (as the PyQt GUI)")
    c.call("disconnect")
    c.p.stdin.close()
    c.p.wait(20)


# ------------------------------------------------------------------------------------------------ 2. in-process, fake tuner
def part_fake_tuner():
    from hall_tuner import HallResult
    from mc_tuner_core import FW, Capture, TunerAbort
    from qei_tuner import QeiResult
    from srv_common import RpcError, jsonable
    import srv_sensors

    n, dt = 200, 1e-3
    tt = np.arange(n) * dt

    class FakeTuner:
        def __init__(self):
            self.calls = []
            self.fail = False
            self.hall_last = None

        def has_hall(self): return True
        def has_qei(self): return True
        def hall_pins(self): return dict(raw=0b101, portc=(1 << 6) | (1 << 8))
        def qei_monitor(self): return dict(pos=321, idx=7, cpr=4000)
        def hall_table(self): return SEQ, EDGE

        def _hall_res(self, cap):
            r = HallResult(seq=SEQ, edge_deg=[math.degrees(e) for e in EDGE], state=4, calibrated=True, rpm_end=600.0,
                           iq_end=1.0, id_rms=0.05, speed_ripple_pct=float("nan"))
            r.span_deg = [(r.edge_deg[(k + 1) % 6] - r.edge_deg[k]) % 360.0 for k in range(6)]
            if cap:
                r.cap = Capture(t=tt, data={"mcf.hall.theta": (tt * 50) % (2 * math.pi) - math.pi, "mcf.hall.rpm": tt * 1000,
                                            FW.I_Q: np.ones(n), FW.I_D: np.zeros(n)}, dt=dt, factor=1, pre_samples=0)
            return r

        def hall_calibrate(self, hp):
            self.calls.append(("hall_calibrate", hp))
            self.hall_last = r = self._hall_res(False)
            if self.fail:
                raise TunerAbort("Hall mode failed: a Hall sector was skipped")
            return r

        def run_hall(self, hp):
            self.calls.append(("run_hall", hp))
            return self._hall_res(True)

        def qei_calibrate(self, qp):
            self.calls.append(("qei_calibrate", qp))
            return QeiResult(zero=1234, dir=-1, ratio=0.98, state=4, calibrated=True)

        def run_qei(self, qp):
            self.calls.append(("run_qei", qp))
            d = {"mcf.qei.theta": tt, "mcf.qei.rpm": tt, FW.I_Q: tt, FW.I_D: tt, "mcf.qei.posAct": tt * 90, "mcf.qei.posCmd": tt * 0 + 90}
            return QeiResult(zero=10, dir=1, ratio=1.0, cap=Capture(t=tt, data=d, dt=dt, factor=1, pre_samples=0),
                             pos_final=89.0, pos_error_deg=1.0, pos_overshoot_pct=2.0)

    class Srv(srv_sensors.SensorsMixin):
        def __init__(self):
            self.connected, self.busy, self.backend = True, False, object()
            self.serial_lock = threading.Lock()
            self.tuner = FakeTuner()
            self.logs, self.events = [], []

        def log(self, text): self.logs.append(text)
        def emit(self, ev, data=None): self.events.append((ev, data))

        def _need_tuner(self):
            return self.tuner

        def job(self, fn):
            with self.serial_lock:
                try:
                    return fn()
                except TunerAbort as exc:
                    self.log("ABORTED: " + str(exc))
                    raise RpcError(str(exc), logged=True) from None

    s = Srv()
    p = s.m_hall_pins()
    check(p and p["text"].startswith("Hall code C B A = 101   |   RC6=1  RC7=0  RC8=1"), f"hall.pins: {p and p['text']}")
    m = s.m_qei_monitor()
    check(m and m["text"].startswith("position   321 / 4000   index capture     7"), f"qei.monitor: {m and m['text']}")
    r = s.m_hall_run(False, dict(HP, pin_a=4.0, invert=1.0))
    hp = s.tuner.calls[-1][1]
    check(s.tuner.calls[-1][0] == "hall_calibrate" and hp.pin_a == 4 and isinstance(hp.pin_a, int) and hp.invert == 1,
          "hall.run(full=False): calibration with the parameters of the GUI")
    check(r["seq"] == SEQ and r["table"] == [SEQ, EDGE] and r["cap"] is None and len(r["span_deg"]) == 6,
          "calibration result: sequence, table, no capture")
    check("Hall test: calibration only" in s.logs, "log: Hall test: calibration only")
    r = s.m_hall_run(True, dict(HP, calibrate=False, table=[SEQ, EDGE]))
    hp = s.tuner.calls[-1][1]
    check(s.tuner.calls[-1][0] == "run_hall" and not hp.calibrate and hp.table == (SEQ, EDGE), "hall.run(full=True) reuses the table")
    cap = r["cap"]
    check(cap and len(cap["t_ms"]) == n and abs(cap["t_ms"][1] - 1.0) < 1e-9 and np.all(np.diff(cap["theta_deg"]) > 0)
          and cap["iq"][0] == 1.0 and "pos_act" not in cap, "FOC test result: capture (time ms, unwrapped angle deg, iq)")
    js = json.loads(json.dumps(jsonable(r), allow_nan=False))
    check(js["speed_ripple_pct"] is None and js["rpm_end"] == 600.0, "result is JSON (NaN -> null)")
    r = s.m_hall_run(False, dict(HP, calibrate=False, table=None))
    check(s.tuner.calls[-1][1].calibrate, "reuse without a table: calibrate")
    s.tuner.fail = True
    s.events.clear()
    try:
        s.m_hall_run(False, HP)
        check(False, "a failed calibration raises")
    except RpcError as exc:
        check(exc.logged and "skipped" in str(exc), f"a failed calibration raises: {exc}")
    ev = [d for e, d in s.events if e == "capture"]
    check(ev and ev[0]["kind"] == "hall_table" and ev[0]["seq"] == SEQ, "failure: the partial sector table is sent (event capture)")

    r = s.m_qei_run(False, dict(QP, lines=500.0, speed_cycles=50.0))
    qp = s.tuner.calls[-1][1]
    check(s.tuner.calls[-1][0] == "qei_calibrate" and qp.lines == 500 and isinstance(qp.speed_cycles, int)
          and r["zero"] == 1234 and r["dir"] == -1 and r["cap"] is None, "qei.run(full=False): zero / direction")
    r = s.m_qei_run(True, dict(QP, calibrate=False, zero=1234, dir=-1, pos_loop=True))
    qp = s.tuner.calls[-1][1]
    check(not qp.calibrate and qp.zero == 1234 and qp.dir == -1 and qp.pos_loop, "qei.run(full=True) reuses zero / direction")
    check(r["cap"] and len(r["cap"]["pos_act"]) == n and r["cap"]["pos_cmd"][0] == 90 and r["pos_error_deg"] == 1.0,
          "encoder result: capture with the position")
    k = len(s.tuner.calls)
    try:
        s.m_qei_run(False, dict(QP, lines=17000))
        check(False, "cpr > 65535 refused")
    except RpcError as exc:
        check("65535" in str(exc) and len(s.tuner.calls) == k, f"cpr > 65535 refused: {exc}")
    s.busy = True
    try:
        s.m_hall_run(False, HP)
        check(False, "refused while busy")
    except RpcError as exc:
        check("busy" in str(exc), "refused while a job runs")


# ------------------------------------------------------------------------------------------------ 3. export rows vs PyQt
def part_export_vs_pyqt():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from types import SimpleNamespace

    from PyQt5 import QtWidgets
    import MC_tuner as g
    import srv_sensors

    g.SETTINGS_FILE = os.path.join(TMP, "pyqt_settings.json")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    seen = []
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: seen.append(a[2] if len(a) > 2 else ""))
    win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
    app.processEvents()
    s = srv_sensors.SensorsMixin()

    def ctx():
        sel = "hall" if win.rs_hall.isChecked() else "qei" if win.rs_qei.isChecked() else "est"
        st = win._settings()                   # the settings keys = the export context of the web GUI
        return {"rotor": {"sel": sel}, "hall": st["hall"], "qei": st["qei"]}

    check(s.export_rows_hall(ctx()) == win.hall_export_rows() == [], "estimator selected: no Hall rows")
    check(s.export_check_hall(ctx()) is None and s.export_check_qei(ctx()) is None, "estimator selected: no export warning")
    win.rs_hall.setChecked(True)
    app.processEvents()
    win.x_dir.setText(TMP)
    win.x_name.setText("sens")
    win.hw_board = None
    seen.clear()
    win._export_prepare()
    check(seen and s.export_check_hall(ctx()) == seen[-1], "Hall without a table: the warning of _export_prepare")
    check(s.export_rows_hall(ctx()) == [], "Hall without a table: no rows")
    win.hall_table = (SEQ, EDGE)
    win.hl_inv.setValue(2)
    win.hl_off.setValue(5.0)
    win.hl_pa.setValue(4)
    win.hl_pb.setValue(5)
    win.hl_pc.setValue(6)
    win.hl_interp.setChecked(False)
    rows = s.export_rows_hall(json.loads(json.dumps(ctx())))
    check(rows == win.hall_export_rows() and len(rows) == 19, f"Hall rows equal to the PyQt GUI ({len(rows)})")
    check(s.export_check_hall(ctx()) is None and s.export_rows_qei(ctx()) == [], "Hall with a table: no warning, no encoder rows")

    win.rs_qei.setChecked(True)
    app.processEvents()
    seen.clear()
    win._export_prepare()
    check(seen and s.export_check_qei(ctx()) == seen[-1], "encoder without a calibration: the warning of _export_prepare")
    win.qei_cal = (1234, -1)
    win.q_lines.setValue(500)
    win.q_swap.setChecked(True)
    win.q_off.setValue(-4.0)
    win.q_ical.setValue(1.5)
    win.q_win.setValue(250)
    win.q_filt.setValue(0.3)
    rows = s.export_rows_qei(json.loads(json.dumps(ctx())))
    check(rows == win.qei_export_rows() and len(rows) == 9, f"encoder rows equal to the PyQt GUI ({len(rows)})")
    check(s.export_rows_hall(ctx()) == [] and s.export_check_qei(ctx()) is None, "encoder calibrated: no Hall rows, no warning")
    check(s.export_rows_qei({"rotor": "qei", "qei": ctx()["qei"]}) == rows, "rotor selection also as a plain string")

    # a settings file written by the web GUI engine is read by the PyQt GUI
    vals = {"hall": {"table": [[5.0, 4, 6, 2, 3, 1], EDGE], "pins": [4, 5, 6], "invert": 2.0, "offset_deg": 5, "interp": False},
            "qei": {"cal": [1234.0, -1], "lines": 500.0, "swap": True, "offset_deg": -4, "win": 250.0, "filt": 0.3, "ical": 1.5},
            "rotor": "qei"}
    s.settings_fix_sensors(vals)
    with open(g.SETTINGS_FILE, "w") as fh:
        json.dump(vals, fh)
    win2 = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
    app.processEvents()
    check(win2.hall_table is not None and list(win2.hall_table[0]) == SEQ and win2.hl_inv.value() == 2
          and abs(win2.hl_off.value() - 5.0) < 1e-9 and not win2.hl_interp.isChecked(), "PyQt GUI reads the hall key of the engine")
    check(win2.qei_cal == (1234, -1) and win2.q_lines.value() == 500 and win2.q_win.value() == 250 and win2.q_swap.isChecked(),
          "PyQt GUI reads the qei key of the engine")


part_protocol()
part_fake_tuner()
part_export_vs_pyqt()
print("SENSORS SERVER TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
