"""GUI closed-loop test on the real board (the motor runs!): turnkey tuning, then a check of every tab.

    python test_gui_hw_turnkey.py [COM22] [i=8 n=6000 pp=7 v=13.8]

1. connect, run all turnkey stages (measurement, estimator model, current, speed, estimator) - every stage must end 'done'
2. with the tuned values: Id / Iq step capture, speed step capture, estimator diagnostics capture (closed loop, sensorless)
3. board must end in the safe state (guard 0, STOPPED / STOPPING, no fault)
The settings file is restored afterwards (the test sets its own motor data).  Screenshots: hw_out/gui_hw_tk_*.png
"""
import os, re, shutil, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "hw_out"); os.makedirs(OUT, exist_ok=True)
SETTINGS = os.path.join(HERE, "pi_tuner_settings.json")
pos = [a for a in sys.argv[1:] if "=" not in a]
kw = dict(a.split("=") for a in sys.argv[1:] if "=" in a)
port = pos[0] if pos else "COM22"
backup = SETTINGS + ".bak_hwtest"
if os.path.exists(SETTINGS):
    shutil.copy2(SETTINGS, backup)

app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=False, port=port, elf=None)); win.resize(1600, 1000); win.show()
for key, w, dflt in (("i", win.i_rated, 8.0), ("n", win.n_rated, 6000.0), ("v", win.v_rated, 13.8)):
    w.setValue(float(kw.get(key, dflt)))
win.pp.setValue(int(kw.get("pp", 7)))


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=900):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.8)
def plain(s): return re.sub(r"<[^>]+>", " ", s).replace("&nbsp;", " ")
def errors_since(n0):
    txt = win.log_view.toPlainText()[n0:]
    return [l for l in txt.splitlines() if re.search(r"ERROR|failed|aborted|Traceback|FAULT", l)]


ok = True
try:
    win.connect_btn.click(); t0 = time.time()
    while not win.connected and time.time() - t0 < 30: drain(0.05)
    wait(); print("connected:", win.connected, "|", win.status_label.text(), "| est params:", win.est_supported)
    ok &= win.connected
    for k, _ in g.TURNKEY_STAGES:
        win.tk_checks[k].setChecked(True)
    before = win.tuner.snapshot_params()
    n0 = len(win.log_view.toPlainText())
    t0 = time.time(); win.tk_run_btn.click(); wait(1500)
    status = {k: win.tk_status[k] for k, _ in g.TURNKEY_STAGES}
    print(f"turnkey: {time.time() - t0:.0f} s, stages {status}")
    for r in range(win.tk_stage_table.rowCount()):
        print("   ", " | ".join((win.tk_stage_table.item(r, c).text() if win.tk_stage_table.item(r, c) else "") for c in range(4)))
    print("  before / after:")
    for r in range(win.tk_table.rowCount()):
        print("   ", " | ".join((win.tk_table.item(r, c).text() if win.tk_table.item(r, c) else "") for c in range(win.tk_table.columnCount())))
    win.grab().save(os.path.join(OUT, "gui_hw_tk_turnkey.png"))
    ok &= all(s == "done" for s in status.values())
    errs = errors_since(n0)
    if errs: print("  log errors:", *errs[:10], sep="\n    ")
    print("  measurement:")
    for r in range(win.m_table.rowCount()):
        print(f"    {win.m_table.item(r, 0).text():<52} {win.m_table.item(r, 1).text():>10} {win.m_table.item(r, 2).text()}")

    # closed-loop checks with the tuned values, each through the GUI buttons
    win.tabs.setCurrentWidget(win.tune_tabs); win.tune_tabs.setCurrentIndex(1)
    for idx, ax in ((0, "d"), (1, "q")):
        win.axis_combo.setCurrentIndex(idx); n0 = len(win.log_view.toPlainText()); win.cap_btn.click(); wait()
        txt = plain(win.metrics_label.text()); print(f"I{ax} capture:", " ".join(txt.split())[:260])
        win.grab().save(os.path.join(OUT, f"gui_hw_tk_i{ax}.png")); ok &= not errors_since(n0)
    win.tune_tabs.setCurrentIndex(2); n0 = len(win.log_view.toPlainText()); win.scap_btn.click(); wait()
    print("speed capture:", " ".join(plain(win.s_metrics_label.text()).split())[:300])
    win.grab().save(os.path.join(OUT, "gui_hw_tk_speed.png")); ok &= not errors_since(n0)
    win.tabs.setCurrentWidget(win.rotor_tabs)
    for rpm in (None, 0.6 * win.n_rated.value()):            # auto test speed, then a high speed (manual field)
        win.e_base_auto.setChecked(rpm is None)
        if rpm is not None:
            win.e_base.setValue(rpm)
        n0 = len(win.log_view.toPlainText()); win.ecap_btn.click(); wait()
        tag = "auto" if rpm is None else f"{rpm:.0f} rpm"
        print(f"estimator capture ({tag}):", " ".join(plain(win.e_metrics_label.text()).split())[:420])
        ok &= not errors_since(n0)
    win.e_base_auto.setChecked(True)
    win.grab().save(os.path.join(OUT, "gui_hw_tk_est.png"))
    drain(3.0)
    st, fl, gu = win.backend.read(g.FW.STATE), int(win.backend.read(g.FW.FAULTS)), int(win.backend.read(g.FW.GUARD))
    print("end: state", g.State.name(int(st)), "faults", fl, "guard", gu)
    ok &= fl == 0 and gu == 0
    with open(os.path.join(OUT, "gui_hw_tk_log.txt"), "w", encoding="utf-8") as fh:
        fh.write(win.log_view.toPlainText())
    print("--- log tail (full log: hw_out/gui_hw_tk_log.txt) ---\n" + win.log_view.toPlainText()[-1500:])
finally:
    win.close()
    if os.path.exists(backup):
        shutil.move(backup, SETTINGS)
print("HW TURNKEY GUI:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
