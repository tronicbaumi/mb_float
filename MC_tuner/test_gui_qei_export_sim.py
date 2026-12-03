"""Headless GUI test: rotor position selection 'Encoder (QEI)' -> the export tab writes the encoder commutation (lines,
calibrated direction, swap, offset, speed measurement, alignment current) into the generated project; without a calibration
the export is refused.

    python test_gui_qei_export_sim.py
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

tmp = tempfile.mkdtemp(prefix="qeigui_")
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
check("sensorless selection: no encoder rows", not any(k.startswith("MCF_QEI_") for k in macros()))
win.rs_qei.setChecked(True)
drain(0.1)
check("encoder selected: HFI start off", not win.h_enable.isChecked())
check("encoder selected, not calibrated: no encoder rows", not any(k.startswith("MCF_QEI_") for k in macros()))
win.x_dir.setText(tmp)
win.x_name.setText("qei_gui")
win.hw_board = None
check("export refused without the encoder calibration", win._export_prepare() is None and seen and "Encoder (QEI)" in seen[-1])

win.qei_cal = (1234, -1)
win.q_lines.setValue(500)
win.q_swap.setChecked(True)
win.q_off.setValue(-4.0)
win.q_ical.setValue(1.5)
win._export_refresh()
m = macros()
check("encoder rows in the export table", m.get("MCF_QEI_ENABLE") == 1.0 and m.get("MCF_QEI_CPR") == 2000.0 and m.get("MCF_QEI_DIR") == -1.0
      and m.get("MCF_QEI_SWAP_AB") == 1.0 and abs(m.get("MCF_QEI_OFFSET", 0) - math.radians(-4.0)) < 1e-9
      and abs(m.get("MCF_QEI_ALIGN_I", 0) - 1.5) < 1e-9 and not any(k.startswith("MCF_HALL_") for k in m))
win.do_export()
wait_export()
status = win.x_status.text().replace("<br>", " | ")
check("project written", "project written" in status, status[:200])
proj = os.path.join(tmp, "qei_gui.X")
cfg = fw_source.FirmwareSource(os.path.join(proj, "mcf", "mcf_config_m1.h"))
check("mcf_config_m1.h: encoder enabled, cpr, direction, swap",
      cfg.value("MCF_QEI_ENABLE") == 1.0 and cfg.value("MCF_QEI_CPR") == 2000.0 and cfg.value("MCF_QEI_DIR") == -1.0
      and cfg.value("MCF_QEI_SWAP_AB") == 1.0)
check("MCF_QEI_BUILD 1", "MCF_QEI_BUILD           1u" in open(os.path.join(proj, "mcf", "mcf_app_config.h")).read())

win._save_settings()
win2 = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
drain(0.3)
check("settings: encoder selection, calibration and lines restored", win2.rs_qei.isChecked() and win2.qei_cal == (1234, -1)
      and win2.q_lines.value() == 500 and win2.q_swap.isChecked())
win2.rs_est.setChecked(True)
drain(0.1)
check("back to the estimator: no encoder rows", not any(k.startswith("MCF_QEI_") for k in win2._export_macros()[0]))
print("GUI QEI EXPORT TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
