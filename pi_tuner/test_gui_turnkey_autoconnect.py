"""Headless test: 'Run turnkey tuning' without a connection.
  * simulator: connects first, then starts the run (stopped again right away).
  * board (optional, `python test_gui_turnkey_autoconnect.py COM22`): the firmware on the chip is identified. Harness: it
    connects. Generated project: the question to load the harness with the boot loader comes up - answered NO here, so
    nothing is written to the chip."""
import logging, os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
logging.getLogger().setLevel(logging.CRITICAL)
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")

PORT = sys.argv[1] if len(sys.argv) > 1 else None
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=PORT is None, port=PORT, elf=None)); win.resize(1600, 1000); win.show()
if PORT:
    win.port_combo.setCurrentText(PORT)
win._ask_motor_data = lambda: True
asked = []
g.QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), g.QtWidgets.QMessageBox.No)[1])
g.QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: asked.append("WARNING: " + a[2]))
ok = True


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + what)


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents(); time.sleep(0.01)


def until(cond, timeout=10):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        drain(0.05)
    return cond()


check("Run turnkey enabled without a connection", win.tk_run_btn.isEnabled() and not win.connected)
win.tk_run_btn.click()
if PORT is None:
    check("connected by Run turnkey", until(lambda: win.connected, 20))
    check("turnkey started after the connect", until(lambda: win.turnkey_active, 10))
    win.tk_stop_btn.click()
    check("stopped", until(lambda: not win.turnkey_active and not win.job.isRunning(), 60))
    win.connect_btn.click(); until(lambda: not win.connected, 10)
else:
    until(lambda: win.connected or asked or "not started" in win.tk_progress.format(), 30)
    drain(0.5)
    print("   status:", win.tk_progress.format())
    for a in asked:
        print("   asked:", a.replace("\n", " | ")[:300])
    if win.connected:
        check("harness on the chip: connected, turnkey started", until(lambda: win.turnkey_active, 10))
        win.tk_stop_btn.click(); until(lambda: not win.turnkey_active, 60)
        win.connect_btn.click(); until(lambda: not win.connected, 10)
    else:
        check("generated project on the chip: loading the harness offered (answered no)",
              len(asked) == 1 and "not the tuner harness" in asked[0] and "Load the harness" in asked[0])
        check("nothing loaded, nothing connected", not win.connected and win._x2c_own is None
              and win.tk_progress.format() == "not started" and win.tk_run_btn.isEnabled())
win.close()
print("RESULT:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
