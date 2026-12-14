"""Screenshots for README.md: one simulator turnkey run (+ an HFI test), then every tab / sub-tab with data -> docs/img/*.png

    python make_doc_screenshots.py

The user's settings are not touched (a temporary settings file).  Images:
    tab_0.png  Turnkey                       tab_1.png  Identification and Tuning: motor identification (+ connection strip)
    tab_2.png  current loop                  tab_3.png  speed loop
    tab_4.png  Rotor position: sensorless estimator        tab_hfi.png  HFI (standstill)
    tab_rotor_select.png, tab_hall.png, tab_qei.png       rotor position selection, Hall sensors, encoder
    tab_export.png  Parameters / firmware export          tab_boot.png  Boot loader      tab_x2c.png  pyX2Cscope
    tab_board.png  Board editor
"""
import os
import sys
import tempfile
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from PyQt5 import QtWidgets  # noqa: E402

import MC_tuner as g  # noqa: E402

g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")   # keep the user's settings untouched
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "img")
os.makedirs(OUT, exist_ok=True)
app = QtWidgets.QApplication([])
f = app.font()
f.setFamily("Segoe UI")
f.setPointSizeF(8.0)
app.setFont(f)
QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)     # no modal dialog offscreen
for _n in ("warning", "information", "critical"):
    setattr(QtWidgets.QMessageBox, _n, staticmethod(lambda *a, **k: print("  dialog:", a[2] if len(a) > 2 else a, flush=True)))
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
win._ask_motor_data = lambda: True                 # the turnkey run asks for the nameplate in a modal dialog
win.resize(1500, 920)
win.show()


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents()
        time.sleep(0.01)


def wait(timeout=900):
    t0 = time.time()
    drain(0.3)
    while time.time() - t0 < timeout:
        busy = (win.job and win.job.isRunning()) or win.busy or getattr(win, "turnkey_active", False)
        if not busy:
            break
        drain(0.05)
    drain(0.8)


def shot(name, tab, sub=None, sub_tabs=None):
    win.tabs.setCurrentIndex([win.tabs.tabText(i) for i in range(win.tabs.count())].index(tab))
    if sub is not None:
        tw = sub_tabs
        tw.setCurrentIndex([tw.tabText(i) for i in range(tw.count())].index(sub))
    drain(0.6)
    fn = os.path.join(OUT, name)
    win.grab().save(fn)
    print(f"{name:<22} {tab}" + (f" / {sub}" if sub else ""), flush=True)


def shot_window(name, title):
    """a window of the Settings menu"""
    win.open_settings_page(title)
    drain(0.6)
    win.settings_dialogs[title].grab().save(os.path.join(OUT, name))
    win.settings_dialogs[title].close()
    print(f"{name:<22} {title}", flush=True)


win.connect_btn.click()
t0 = time.time()
while not win.connected and time.time() - t0 < 20:
    drain(0.05)
wait()
print("simulator turnkey run ...", flush=True)
win.tk_run_btn.click()
wait()
win.do_capture_est()
wait()
win.axis_combo.setCurrentIndex(1)
win.do_capture()
wait()
win.tune_tabs.setCurrentIndex(2)
win.do_capture_speed()
wait()
if getattr(win, "hfi_ok", False):
    win.confirm_hfi = False
    win.do_hfi(True)
    wait()
win._export_refresh()

shot("tab_0.png", "Turnkey (one click)")
shot("tab_1.png", "Identification and Tuning", "Motor identification", win.tune_tabs)
shot("tab_2.png", "Identification and Tuning", "Current loop (Id / Iq)", win.tune_tabs)
shot("tab_3.png", "Identification and Tuning", "Speed loop", win.tune_tabs)
shot("tab_4.png", "Rotor position", "Sensorless estimator", win.rotor_tabs)
shot("tab_hfi.png", "Rotor position", "HFI (standstill)", win.rotor_tabs)
shot("tab_rotor_select.png", "Rotor position", "Selection", win.rotor_tabs)
shot("tab_hall.png", "Rotor position", "Hall sensors", win.rotor_tabs)
shot("tab_qei.png", "Rotor position", "Encoder (QEI)", win.rotor_tabs)
shot("tab_export.png", "Parameters / firmware export")
shot_window("tab_boot.png", "Boot loader")
shot("tab_x2c.png", "pyX2Cscope")
shot_window("tab_board.png", "Board editor")
win.close()
sys.exit(0)
