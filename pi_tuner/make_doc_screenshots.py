"""Screenshots for README.md: one simulator turnkey run, then every tab with data -> docs/img/tab_<n>.png

    python make_doc_screenshots.py
"""
import os, sys, time
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "img")
os.makedirs(OUT, exist_ok=True)
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
win.resize(1500, 920); win.move(-4000, -4000); win.show()          # rendered off-screen


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents(); time.sleep(0.01)


def wait(timeout=600):
    t0 = time.time(); drain(0.3)
    while ((win.job and win.job.isRunning()) or (win.poll_job and win.poll_job.isRunning())) and time.time() - t0 < timeout:
        drain(0.05)
    drain(0.8)


win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 20:
    drain(0.05)
wait()
win.tk_run_btn.click(); wait()
win.do_capture_est(); wait()                       # estimator tab: diagnostics view after tuning
win.axis_combo.setCurrentIndex(1); win.do_capture(); wait()
names = []
for i in range(win.tabs.count()):
    win.tabs.setCurrentIndex(i); drain(0.5)
    fn = os.path.join(OUT, f"tab_{i}.png")
    win.grab().save(fn); names.append((win.tabs.tabText(i), fn))
for n, fn in names:
    print(f"{n:<28} {fn}")
win.close()
