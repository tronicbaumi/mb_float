"""Headless GUI test of the motor identification tab (simulator)."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
g.SETTINGS_FILE = __import__("os").path.join(__import__("tempfile").mkdtemp(), "settings.json")   # keep the user's settings untouched
OUT = sys.argv[1] if len(sys.argv) > 1 else None
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=400):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.6)
print("first tab:", win.tabs.tabText(0), "| current:", win.tabs.tabText(win.tabs.currentIndex()))
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 20: drain(0.05)
wait()
win.mall_btn.click(); wait()
vals = {}
for r in range(win.m_table.rowCount()):
    vals[win.m_table.item(r, 0).text()] = (win.m_table.item(r, 1).text(), win.m_table.item(r, 2).text())
    print(f"  {win.m_table.item(r,0).text():<52} {win.m_table.item(r,1).text():>9} {win.m_table.item(r,2).text()}")
if OUT: win.grab().save(OUT)
win.do_apply_measurement(); drain(0.3)
print("applied: r_spin", round(win.r_spin.value(), 4), "ld", round(win.ld_spin.value(), 1), "e_flux", round(win.e_flux.value(), 3))
ok = (abs(float(vals["Phase-to-phase resistance"][0]) - 0.4838) < 0.06 and float(vals["Inertia"][0]) > 20 and abs(win.e_flux.value() - 9.84) < 0.4)
ok &= win.backend.read(g.FW.GUARD) == 0 and win.backend.read(g.FW.STATE) == g.State.STOPPED
win.close(); print("IDENT GUI SMOKE:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
