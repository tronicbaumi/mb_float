"""GUI test on the real board (COM3): connect, capture Id and Iq, manual write/read-back, screenshots."""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out"); os.makedirs(OUT, exist_ok=True)
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=False, port="COM3", elf=None)); win.resize(1500, 1000); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=90):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.5)

win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 30: drain(0.05)
wait(); print("connected:", win.connected, "|", win.status_label.text())
print("gains in GUI:", win.kp['d'].value(), win.ki['d'].value(), win.kp['q'].value(), win.ki['q'].value())

win.axis_combo.setCurrentIndex(0); win.cap_btn.click(); wait()
win.grab().save(os.path.join(OUT, "gui_hw_id.png")); print("Id capture:", win.metrics_label.text().replace("<br>", " | ")[:300])
win.axis_combo.setCurrentIndex(1); win.cap_btn.click(); wait()
win.grab().save(os.path.join(OUT, "gui_hw_iq.png")); print("Iq capture:", win.metrics_label.text().replace("<br>", " | ")[:300])

# manual tuning path: edit, write, read back
old = win.kp['d'].value(); win.kp['d'].setValue(0.30); win.do_write_gains(); wait()
win.do_read_gains(); wait(); print("manual write Kp_d 0.30 -> read back", round(win.kp['d'].value(), 4))
win.do_revert_gains(); wait(); win.do_read_gains(); wait(); print("after revert Kp_d", round(win.kp['d'].value(), 4), "(was", round(old, 4), ")")
print(win.log_view.toPlainText()[-900:])
win.close(); print("closed")
