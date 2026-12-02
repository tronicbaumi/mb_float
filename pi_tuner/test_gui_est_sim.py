"""Headless GUI test: estimator tab + firmware source dialog (simulator, temporary copy of mcf_config.h)."""
import os, shutil, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import fw_source as fs
import pi_tuner_gui as g
g.SETTINGS_FILE = __import__("os").path.join(__import__("tempfile").mkdtemp(), "settings.json")   # keep the user's settings untouched
OUT = sys.argv[1] if len(sys.argv) > 1 else None
tmp = tempfile.mkdtemp(); cfg = os.path.join(tmp, "mcf_config.h"); shutil.copy(fs.DEFAULT_CONFIG, cfg)
fs.BACKUP_DIR = os.path.join(tmp, "bk"); fs.LOG_FILE = os.path.join(tmp, "log.txt")
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(1600, 1000); win.show()
win.src_edit.setText(cfg)
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=120):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.5)
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 20: drain(0.05)
wait(); win.tabs.setCurrentWidget(win.rotor_tabs)
print("est supported:", win.est_supported, "| flux", win.e_flux.value())
win.ecap_btn.click(); wait(); print(win.e_metrics_label.text().replace("<br>", " | ").replace("&nbsp;", "")[:300])
win.eflux_btn.click(); wait(); print("flux after calibration:", round(win.e_flux.value(), 4), "mV*s")
win.epll_btn.click(); wait(); print(win.e_metrics_label.text().replace("<br>", " | ").replace("&nbsp;", "")[-380:])
win.live_btn_e.click(); drain(2.0); win.e_flux.setValue(win.e_flux.value() * 1.02); drain(3.0)
win.live_btn_e.click(); wait(30)
if OUT: win.grab().save(OUT)
# the GUI must not offer to write into the self-commissioning project any more
ok = not any(hasattr(win, n) for n in ("src_btn", "build_btn", "tk_src_btn")) and not hasattr(g, "SourceDialog")
print("no firmware-source writing in the GUI:", ok)
state = win.backend.read(g.FW.STATE); guard = win.backend.read(g.FW.GUARD)
ok &= (guard == 0 and state == g.State.STOPPED)
win.close(); shutil.rmtree(tmp, ignore_errors=True)
print("EST GUI SMOKE:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
