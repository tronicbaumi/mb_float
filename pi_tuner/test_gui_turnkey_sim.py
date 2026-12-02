"""Headless GUI test: turnkey tab (simulator).

1. one click runs all stages; every stage must end 'done', the gains must change, the board must end in the safe state
2. second run stopped with STOP during the current-loop stage; every value must be back at the state before that run
"""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
g.SETTINGS_FILE = __import__("os").path.join(__import__("tempfile").mkdtemp(), "settings.json")   # keep the user's settings untouched
OUT = sys.argv[1] if len(sys.argv) > 1 else None
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(1600, 1000); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=900):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.8)
ok = True
assert win.tabs.tabText(0).startswith("Turnkey") and win.tabs.tabText(1) == "Identification and Tuning" and win.tune_tabs.tabText(0) == "Motor identification"
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 20: drain(0.05)
wait()
# mirrored targets
bw0, sbw0 = win.bw_spin.value(), win.sbw_spin.value()
win.tk_bw.setValue(350); ok &= win.bw_spin.value() == 350
win.sbw_spin.setValue(12); ok &= win.tk_sbw.value() == 12
print("mirror ok:", ok)
win.tk_bw.setValue(bw0); win.sbw_spin.setValue(sbw0)          # the settings file is saved on close
before = win.tuner.snapshot_params()
t0 = time.time(); win.tk_run_btn.click(); wait()
after = win.tuner.snapshot_params()
status = {k: win.tk_status[k] for k, _ in g.TURNKEY_STAGES}
print(f"run 1: {time.time() - t0:.0f} s, stages {status}")
for r in range(win.tk_stage_table.rowCount()):
    print("   ", " | ".join((win.tk_stage_table.item(r, c).text() if win.tk_stage_table.item(r, c) else "") for c in range(4)))
changed = [k for k in before if abs(after[k] - before[k]) > 1e-9 * max(1.0, abs(before[k]))]
print("changed:", changed)
ok &= all(s == "done" for s in status.values())
ok &= {"kp_d", "kp_q", "kp_w"} <= set(changed)
ok &= abs(win.kp["d"].value() - after["kp_d"]) < 1e-4 and win.tk_table.rowCount() >= 11
ok &= win.backend.read(g.FW.GUARD) == 0 and win.backend.read(g.FW.STATE) == g.State.STOPPED
if OUT: win.grab().save(OUT)
# run 2: measurement skipped (uses the earlier result), STOP during the current-loop stage -> restore
win.tk_checks["measure"].setChecked(False)
before2 = win.tuner.snapshot_params()
win.tk_run_btn.click(); t0 = time.time()
while win.tk_status.get("current") != "running" and time.time() - t0 < 120: drain(0.05)
drain(1.5); win.tk_stop_btn.click(); wait(120); drain(1.0); wait(60)
after2 = win.tuner.snapshot_params()
diff2 = {k: (before2[k], after2[k]) for k in before2 if abs(after2[k] - before2[k]) > 1e-6 * max(1.0, abs(before2[k]))}
print("run 2 stages:", {k: win.tk_status[k] for k, _ in g.TURNKEY_STAGES}, "| differences after STOP:", diff2)
ok &= win.tk_status["current"] == "failed" and not diff2
ok &= abs(win.kp["q"].value() - before2["kp_q"]) < 1e-4
ok &= win.backend.read(g.FW.GUARD) == 0 and win.backend.read(g.FW.STATE) == g.State.STOPPED and not win.turnkey_active
win.close()
print("TURNKEY GUI SMOKE:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
