"""GUI motor identification on the board (the motor runs!).

    python test_gui_hw_ident.py [COM3] [rl|all] [i=8 n=6000 pp=7 v=24]

rl  : R and L only (default);  all : the complete measurement (R, L, back-EMF, inertia, friction) - about 2 minutes.
Motor data not given are taken from the saved GUI settings.  Screenshot: hw_out/gui_hw_ident.png
"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out")
pos = [a for a in sys.argv[1:] if "=" not in a]
kw = dict(a.split("=") for a in sys.argv[1:] if "=" in a)
port = pos[0] if pos else "COM3"
mode = pos[1] if len(pos) > 1 else "rl"
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=False, port=port, elf=None)); win.show()
for key, w in (("i", win.i_rated), ("n", win.n_rated), ("v", win.v_rated)):
    if key in kw:
        w.setValue(float(kw[key]))
if "pp" in kw:
    win.pp.setValue(int(kw["pp"]))
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=400):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.6)
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 30: drain(0.05)
wait(); print("connected:", win.connected, "| est params:", win.est_supported, "| tab:", win.tabs.tabText(win.tabs.currentIndex()))
(win.mall_btn if mode == "all" else win.mrl_btn).click(); wait()
for r in range(win.m_table.rowCount()):
    print(f"   {win.m_table.item(r, 0).text():<52} {win.m_table.item(r, 1).text():>10} {win.m_table.item(r, 2).text()}")
os.makedirs(OUT, exist_ok=True)
win.grab().save(os.path.join(OUT, "gui_hw_ident.png"))
print("gains now:", {k: round(v, 4) for k, v in (("kp_d", win.kp["d"].value()), ("kp_q", win.kp["q"].value()), ("kp_w", win.kp_w.value()))},
      "| est flux", round(win.e_flux.value(), 4), "mV*s")
print("state", win.backend.read(g.FW.STATE), "guard", win.backend.read(g.FW.GUARD))
win.close(); print("closed")
