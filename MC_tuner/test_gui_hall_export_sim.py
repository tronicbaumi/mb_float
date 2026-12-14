"""Headless GUI test: rotor position selection 'Hall sensors' -> the export tab writes the Hall commutation (sector table of the
Hall tab, input bits, inversion, offset) into the generated project; without a calibration the export is refused.

    python test_gui_hall_export_sim.py
"""
import math
import os
import sys
import tempfile
import time
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt5 import QtWidgets  # noqa: E402

import MC_tuner as g  # noqa: E402
import fw_source  # noqa: E402

tmp = tempfile.mkdtemp(prefix="hallgui_")
g.SETTINGS_FILE = os.path.join(tmp, "settings.json")                 # keep the user's settings untouched
app = QtWidgets.QApplication([])
seen = []
QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: seen.append(a[2] if len(a) > 2 else ""))
QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents()
        time.sleep(0.01)


def wait_export(timeout=120):
    t0 = time.time()
    drain(0.3)
    while not win.x_flash_btn.isEnabled() and time.time() - t0 < timeout:
        drain(0.1)
    drain(0.3)


drain(0.3)
macros = lambda: win._export_macros()[0]                                  # noqa: E731
check("sensorless selection: no Hall rows", not any(k.startswith("MCF_HALL_") for k in macros()))
win.rs_hall.setChecked(True)
drain(0.1)
check("Hall selected: HFI start off", not win.h_enable.isChecked())
check("Hall selected, not calibrated: no Hall rows", not any(k.startswith("MCF_HALL_") for k in macros()))
win.x_dir.setText(tmp)
win.x_name.setText("hall_gui")
win.hw_board = None                                                        # no board check against the repository project
check("export refused without the Hall calibration", win._export_prepare() is None and seen and "Hall sector table" in seen[-1])

seq = [5, 4, 6, 2, 3, 1]
edge = [math.radians(a) for a in (-150.0, -92.0, -31.0, 29.0, 88.0, 151.0)]
win.hall_table = (seq, edge)
win.hl_inv.setValue(2)
win.hl_off.setValue(5.0)
win.hl_pa.setValue(4); win.hl_pb.setValue(5); win.hl_pc.setValue(6)
win._export_refresh()
m = macros()
check("Hall rows in the export table", m.get("MCF_HALL_ENABLE") == 1.0 and m.get("MCF_HALL_SEQ0") == 5.0
      and abs(m.get("MCF_HALL_EDGE5", 0) - edge[5]) < 1e-9 and m.get("MCF_HALL_INVERT") == 2.0
      and abs(m.get("MCF_HALL_OFFSET", 0) - math.radians(5.0)) < 1e-9 and m.get("MCF_HALL_BIT_A") == 4.0)
win.do_export()
wait_export()
status = win.x_status.text().replace("<br>", " | ")
check("project written", "project written" in status, status[:200])
proj = os.path.join(tmp, "hall_gui.X")
cfg = fw_source.FirmwareSource(os.path.join(proj, "mcf", "mcf_config_m1.h"))
check("mcf_config_m1.h: Hall enabled, table, bits, inversion",
      cfg.value("MCF_HALL_ENABLE") == 1.0 and [cfg.value(f"MCF_HALL_SEQ{k}") for k in range(6)] == [float(v) for v in seq]
      and cfg.value("MCF_HALL_BIT_C") == 6.0 and cfg.value("MCF_HALL_INVERT") == 2.0)
check("MCF_HALL_BUILD 1", "MCF_HALL_BUILD          1u" in open(os.path.join(proj, "mcf", "mcf_app_config.h")).read())

# the selection and the calibration survive a restart
win._save_settings()
win2 = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
drain(0.3)
check("settings: Hall selection and sector table restored", win2.rs_hall.isChecked() and win2.hall_table is not None
      and list(win2.hall_table[0]) == seq and win2.hl_inv.value() == 2)
win2.rs_est.setChecked(True)
drain(0.1)
check("back to the estimator: no Hall rows", not any(k.startswith("MCF_HALL_") for k in win2._export_macros()[0]))
print("GUI HALL EXPORT TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
