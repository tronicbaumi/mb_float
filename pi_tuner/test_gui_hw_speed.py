"""Speed tab on the real board (COM3): connect, capture, manual write/read-back, screenshot."""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out")
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=False, port="COM3", elf=None)); win.resize(1500, 1000); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=120):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.5)
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 30: drain(0.05)
wait(); win.tabs.setCurrentWidget(win.tune_tabs); win.tune_tabs.setCurrentIndex(2)
print("connected:", win.connected, "| speed gains:", round(win.kp_w.value(), 5), round(win.ki_w.value(), 4))
win.scap_btn.click(); wait()
win.grab().save(os.path.join(OUT, "gui_hw_speed.png"))
print(win.s_metrics_label.text().replace("<br>", " | ").replace("&nbsp;", "")[:420])
old = win.kp_w.value(); win.kp_w.setValue(0.016); win.do_write_speed_gains(); wait()
win.do_read_speed_gains(); wait(); print("manual write 0.016 -> read back", round(win.kp_w.value(), 5))
win.do_revert_speed_gains(); wait(); win.do_read_speed_gains(); wait(); print("after revert", round(win.kp_w.value(), 5), "(was", round(old, 5), ")")
print("state", win.backend.read(g.FW.STATE), "guard", win.backend.read(g.FW.GUARD), "remote", win.backend.read(g.FW.REMOTE), "sqvel", win.backend.read(g.FW.SQ_VEL))
win.close(); print("closed")
