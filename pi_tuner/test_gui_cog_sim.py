"""Headless GUI test of the cogging buttons (simulator): identify, compare with / without compensation, live switch."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import numpy as np
import pi_tuner_gui as g
g.SETTINGS_FILE = __import__("os").path.join(__import__("tempfile").mkdtemp(), "settings.json")   # keep the user's settings untouched
from pi_tuner_core import FW
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=400):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.6)
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 20: drain(0.05)
wait()
win.m_cog_time.setValue(2)
win.mcog_btn.click(); wait()
c = win.meas.cogging
ok = c is not None and c.coef is not None
print("identified:", ok and f"{c.pp_nm*1e3:.2f} mNm pp")
x, y = win.curve_cg_t.getData()
ok = ok and x is not None and len(x) == 720 and np.ptp(y) > 5
xo, yo = win.curve_cg_off.getData(); xn, yn = win.curve_cg_on.getData()
ok = ok and yo is not None and yn is not None and np.ptp(yn) < 0.4 * np.ptp(yo)
print("curves: torque", len(x), "pp %.1f mNm" % np.ptp(y), "| speed ripple without %.2f rpm pp, with %.2f" % (np.ptp(yo), np.ptp(yn)))
win.mcogcmp_btn.click(); wait()
c = win.meas.cogging
print("comparison:", f"{c.ripple_pp_rpm(c.rho_off):.2f} -> {c.ripple_pp_rpm(c.rho_on):.2f} rpm pp")
ok = ok and c.ripple_pp_rpm(c.rho_on) < 0.4 * c.ripple_pp_rpm(c.rho_off)
win.mcogsw_btn.setChecked(False); win.do_cog_switch()
ok = ok and win.tuner.be.read(FW.COG_GAIN) == 0.0 and win.mcogsw_btn.text().endswith("OFF")
win.mcogsw_btn.setChecked(True); win.do_cog_switch()
ok = ok and win.tuner.be.read(FW.COG_GAIN) == 1.0 and win.mcogsw_btn.text().endswith("ON")
print("switch:", win.mcogsw_btn.text())
print("COGGING GUI TEST:", "PASS" if ok else "FAIL"); sys.stdout.flush(); os._exit(0 if ok else 1)
