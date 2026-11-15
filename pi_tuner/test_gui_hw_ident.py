import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out")
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=False, port="COM3", elf=None)); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=200):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.6)
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 30: drain(0.05)
wait(); print("connected:", win.connected, "| est params:", win.est_supported, "| tab:", win.tabs.tabText(win.tabs.currentIndex()))
win.mrl_btn.click(); wait()
for r in range(4): print("  ", win.m_table.item(r, 0).text(), win.m_table.item(r, 1).text(), win.m_table.item(r, 2).text())
win.grab().save(os.path.join(OUT, "gui_hw_ident.png"))
print("state", win.backend.read(g.FW.STATE), "guard", win.backend.read(g.FW.GUARD))
win.close(); print("closed")
