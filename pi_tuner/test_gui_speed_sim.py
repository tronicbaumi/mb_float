"""Headless GUI test of the speed tab against the simulator."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
g.SETTINGS_FILE = __import__("os").path.join(__import__("tempfile").mkdtemp(), "settings.json")   # keep the user's settings untouched
OUT = sys.argv[1] if len(sys.argv) > 1 else None
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(1500, 1000); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=120):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.5)
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 20: drain(0.05)
wait(); win.tabs.setCurrentWidget(win.tune_tabs); win.tune_tabs.setCurrentIndex(2)
print("speed gains in GUI after connect:", win.kp_w.value(), win.ki_w.value())
win.stune_btn.click(); wait()
print("after speed auto-tune: Kp_w=%.5f Ki_w=%.4f" % (win.kp_w.value(), win.ki_w.value()))
print(win.s_metrics_label.text().replace("<br>", " | ")[:400])
win.scap_btn.click(); wait()
win.live_btn_w.click(); drain(2.0)
win.kp_w.setValue(win.kp_w.value() * 1.3); drain(3.0)
nlive = sum('live: wrote speed' in l for l in win.log_view.toPlainText().splitlines())
win.live_btn_w.click(); wait(30)
print("live speed writes:", nlive, "| state", win.backend.read(g.FW.STATE), "guard", win.backend.read(g.FW.GUARD), "sqvel", win.backend.read(g.FW.SQ_VEL))
if OUT: win.grab().save(OUT)
ok = nlive >= 1 and win.backend.read(g.FW.GUARD) == 0 and win.backend.read(g.FW.SQ_VEL) == 0
win.close(); print("SPEED GUI SMOKE:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
