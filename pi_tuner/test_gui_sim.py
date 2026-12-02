"""Headless GUI smoke test against the simulator (no hardware)."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets, QtCore
import pi_tuner_gui as g
g.SETTINGS_FILE = __import__("os").path.join(__import__("tempfile").mkdtemp(), "settings.json")   # keep the user's settings untouched

app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
win.show()

def wait(cond, timeout=60):
    t0 = time.time()
    while not cond():
        app.processEvents(); time.sleep(0.02)
        if time.time() - t0 > timeout: raise TimeoutError
def idle(): return win.job is None or not win.job.isRunning()
def drain(sec=0.4):
    t0=time.time()
    while time.time()-t0<sec: app.processEvents(); time.sleep(0.01)

win.connect_btn.click(); wait(lambda: win.connected and idle() and not (win.poll_job and win.poll_job.isRunning()))
print("connected:", win.status_label.text())
win.tune_both_btn.click(); wait(idle, 120); drain()
print(win.log_view.toPlainText()[-900:])
print("after auto-tune: Id Kp=%.4f Ki=%.1f | Iq Kp=%.4f Ki=%.1f" % (win.kp['d'].value(), win.ki['d'].value(), win.kp['q'].value(), win.ki['q'].value()))
# live mode with a gain edit
win.axis_combo.setCurrentIndex(0)
win.live_btn.click()
t0=time.time()
while time.time()-t0 < 2.0: app.processEvents(); time.sleep(0.02)
win.kp['d'].setValue(win.kp['d'].value()*1.5)
t0=time.time()
while time.time()-t0 < 3.0: app.processEvents(); time.sleep(0.02)
n_live = sum('live:' in l for l in win.log_view.toPlainText().splitlines())
win.live_btn.click()
wait(idle, 20); drain()
print("live gain writes logged:", n_live, "| live active:", win.live_active, "| state:", win.backend.read(g.FW.STATE), "| guard:", win.backend.read(g.FW.GUARD))
print("---- log ----"); print(win.log_view.toPlainText()[-2200:])
ok = n_live >= 1 and win.backend.read(g.FW.GUARD) == 0 and win.backend.read(g.FW.STATE) == g.State.STOPPED
win.close()
print("GUI SMOKE:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
