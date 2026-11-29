"""GUI test of the boot loader tab on the real board (COM3): connect to the harness, update its own image over MDFU, reconnect."""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out"); os.makedirs(OUT, exist_ok=True)
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=False, port="COM3", elf=None)); win.resize(1500, 1000); win.show()
QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)      # no modal dialogs in the test
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def boot_idle(): return win._boot_job is None or not win._boot_job.isRunning()
def wait_boot(timeout=120):
    t0 = time.time(); drain(0.3)
    while not boot_idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.5)
def connect():
    win.connect_btn.click(); t0 = time.time()
    while not win.connected and time.time() - t0 < 30: drain(0.05)
    t0 = time.time()
    while not idle() and time.time() - t0 < 30: drain(0.05)
    drain(0.5)

connect(); print("connected:", win.connected, "|", win.status_label.text())
tab = [win.tabs.tabText(i) for i in range(win.tabs.count())].index("Boot loader"); win.tabs.setCurrentIndex(tab)
print("image:", win.b_info.text())
t0 = time.time(); win.b_update_btn.click(); wait_boot(); print("update took %.1f s" % (time.time() - t0))
win.grab().save(os.path.join(OUT, "gui_hw_boot.png"))
print("status:", win.b_status.text()); print("connected after update:", win.connected)
time.sleep(1.5); connect(); print("reconnected:", win.connected, "|", win.status_label.text())
print(win.log_view.toPlainText()[-1200:])
win.close(); print("closed")
