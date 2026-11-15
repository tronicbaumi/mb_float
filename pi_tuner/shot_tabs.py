import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
W, H = int(sys.argv[1]), int(sys.argv[2]); out = sys.argv[3]
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(W, H); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
drain(0.5)
for i in range(win.tabs.count()):
    win.tabs.setCurrentIndex(i); drain(0.4)
    win.grab().save(f"{out}_{i}.png")
print(win.width(), win.height(), [win.tabs.tabText(i) for i in range(win.tabs.count())])
win.close()
