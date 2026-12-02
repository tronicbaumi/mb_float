"""GUI Hardware tab (offscreen, simulation): board list, check, apply to copies of mb_float.X / bootloader.X, export guard."""
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace  # noqa: E402

import yaml  # noqa: E402
from PyQt5 import QtWidgets  # noqa: E402

import hardware as hw  # noqa: E402
import pi_tuner_gui as g  # noqa: E402

ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


tmp = tempfile.mkdtemp(prefix="hwgui_")
for n in ("mb_float.X", "bootloader.X"):
    shutil.copytree(os.path.join(hw.REPO, n), os.path.join(tmp, n), ignore=shutil.ignore_patterns("_build", "out", "cmake", "build", "dist", "debug", ".generated_files"))
hw.MB_FLOAT, hw.BOOTLOADER = os.path.join(tmp, "mb_float.X"), os.path.join(tmp, "bootloader.X")
g.SETTINGS_FILE = os.path.join(tmp, "settings.json")
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents()
        time.sleep(0.01)


drain(0.3)
names = [win.hw_combo.itemText(i) for i in range(win.hw_combo.count())]
check("two supported boards listed", any("AK128MC106" in n for n in names) and any("AK512MC510" in n for n in names), str(names))
check("Motor data and Hardware are small tabs", [win.top_tabs.tabText(i) for i in range(win.top_tabs.count())] == ["Motor data (nameplate)", "Hardware"])
check("selected: the board the project is built for", "AK128MC106" in win.hw_combo.currentText() and "built for this board" in win.hw_status.text())
i512 = [i for i in range(win.hw_combo.count()) if "AK512MC510" in win.hw_combo.itemText(i)][0]
win.hw_combo.setCurrentIndex(i512)
drain(0.2)
check("AK512 selected: firmware does not match yet", "built for dsPIC33AK128MC106" in win.hw_status.text() and win.hw_apply_btn.isEnabled())
check("Hall defaults of the AK512 DIM (PORT D 4/5/6)", (win.hl_pa.value(), win.hl_pb.value(), win.hl_pc.value()) == (4, 5, 6) and "PORT D" in win.hl_group.title())

# export guard
win.x_dir.setText(tmp)
win.x_name.setText("guard_test")
orig_warn = QtWidgets.QMessageBox.warning
seen = []
QtWidgets.QMessageBox.warning = lambda *a, **k: seen.append(a[2] if len(a) > 2 else "")
check("export refused while mb_float.X is built for another board", win._export_prepare() is None and seen and "Apply it first" in seen[-1])
QtWidgets.QMessageBox.warning = orig_warn

# apply (no build) in the copies
win.do_hw_apply(build=False, ask=False)
t0 = time.time()
while not win.hw_apply_btn.isEnabled() and time.time() - t0 < 300:
    drain(0.1)
drain(0.3)
check("apply: copies rewritten for the dsPIC33AK512MC510", hw.project_device(hw.MB_FLOAT) == "dsPIC33AK512MC510"
      and hw.project_device(hw.BOOTLOADER) == "dsPIC33AK512MC510" and "built for this board" in win.hw_status.text(), win.hw_status.text()[:120])
check("the repository projects are untouched", hw.project_device(os.path.join(hw.REPO, "mb_float.X")) == "dsPIC33AK128MC106")

# custom board file: added, scaling accepted, wrong channel refused
data = yaml.safe_load(open(os.path.join(hw.BOARDS_DIR, "mclv-48v-300w_dspic33ak512mc510.yaml")))
data["identification"]["id"] = "custom-gain"
data["identification"]["displayName"] = "MCLV gain 12.45"
data["characteristics"]["current"]["phase"]["fullscale"] = 44.176
cp = os.path.join(tmp, "custom.yaml")
yaml.safe_dump(data, open(cp, "w"))
win.do_hw_add(cp)
drain(0.2)
check("custom file added and selected", win.hw_combo.currentText().startswith("MCLV gain 12.45") and win.hw_remove_btn.isEnabled()
      and win.hw_apply_btn.isEnabled())
check("overcurrent trip range follows the board (44.2 A)", abs(win.x_oc.maximum() - 44.2) < 0.05, str(win.x_oc.maximum()))
data["peripherals"]["uart"]["pins"]["TX"] = "RC10"
bad = os.path.join(tmp, "bad.yaml")
yaml.safe_dump(data, open(bad, "w"))
win.do_hw_add(bad)
drain(0.2)
check("custom file with other pins listed but not applicable", not win.hw_apply_btn.isEnabled() and "differ" in win.hw_info.text())
win.do_hw_remove()
drain(0.1)
check("custom file removed from the list", all("bad" not in (win.hw_combo.itemData(i) or "") for i in range(win.hw_combo.count())))
win._save_settings()
import json  # noqa: E402
st = json.load(open(g.SETTINGS_FILE))
check("settings keep the custom files and the selection", cp in st.get("hw_custom", []) and st.get("hw_board"))
win.close()
shutil.rmtree(tmp, ignore_errors=True)
print("GUI HARDWARE TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
