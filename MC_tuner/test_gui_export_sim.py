"""Headless GUI test: 'Parameters / firmware export' tab -> standalone MPLAB VS Code project in a temporary directory
(+ real XC-DSC build of it when XC-DSC is installed). The harness project is not touched."""
import os, re, shutil, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import fw_source as fs
import fw_export as fx
import MC_tuner as g
g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")     # keep the user's settings untouched

OUT = sys.argv[1] if len(sys.argv) > 1 else None
tmp = tempfile.mkdtemp()
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(1600, 1000); win.show()
g.QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: g.QtWidgets.QMessageBox.Yes)
g.QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: print("WARNING BOX:", a[1:]))


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents(); time.sleep(0.01)


def wait_for(btn, timeout=300):
    t0 = time.time(); drain(0.3)
    while not btn.isEnabled() and time.time() - t0 < timeout:
        drain(0.1)
    drain(0.3)


names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
i_exp = names.index("Parameters / firmware export")
rnames = [win.rotor_tabs.tabText(i) for i in range(win.rotor_tabs.count())]
# estimator and HFI are sub tabs of "Rotor position" (HFI after the estimator); the export tab comes before pyX2Cscope;
# boot loader and board editor are in the Settings menu
ok = ("Sensorless estimator" in rnames and rnames.index("HFI (standstill)") == rnames.index("Sensorless estimator") + 1
      and names[i_exp - 1] == "Rotor position" and names[i_exp + 1:] == ["pyX2Cscope"]
      and list(win.settings_actions) == ["Boot loader", "Board editor"])
print("tabs:", names, rnames, "| layout:", ok)

# parameters as if identified / tuned
win.pp.setValue(4); win.i_rated.setValue(9.01); win.n_rated.setValue(5000); win.v_rated.setValue(24.0)
win.e_rs.setValue(0.2312); win.ld_spin.setValue(98.0); win.lq_spin.setValue(131.0); win.e_l0.setValue(114.5)
win.e_flux.setValue(9.21); win.kp["d"].setValue(0.2711); win.ki["d"].setValue(612.5)
win.e_kesdq.setValue(700.0); win.e_kvel.setValue(430.0)
win.meas.r_phase = 0.2312; win.meas.ld = 98e-6; win.meas.lq = 131e-6; win.meas.flux_e = 9.21e-3
win.tabs.setCurrentIndex(i_exp); drain(0.3)
rows = win.export_rows()
print("rows:", len(rows), "| table rows:", win.x_table.rowCount())
ok &= win.x_table.rowCount() == len(rows) >= 16
srcs = {r[0]: r[3] for r in rows}
ok &= srcs["Stator resistance Rs (line-neutral)"] == "measured" and srcs["Current PI d: Kp"] == "tuned"
vals = {r[0]: r[1] for r in rows}
ok &= vals["BEMF constant, line-to-line peak"] == f"{9.21e-3 * 4 * 3 ** 0.5 * 2 * 3.141592653589793 / 60 * 1000:.3f}"   # V/krpm
print("V/krpm:", vals["BEMF constant, line-to-line peak"], "| warnings:", win.export_warnings())

win.x_dir.setText(tmp); win.x_name.setText("foc_gui_test")
win.do_export(); wait_for(win.x_flash_btn)
proj = os.path.join(tmp, "foc_gui_test.X")
print(win.x_status.text().replace("<br>", " | "))
cfg = fs.FirmwareSource(os.path.join(proj, "mcf", "mcf_config_m1.h"))
chk = {"MCF_RS": 0.2312, "MCF_LD": 98e-6, "MCF_LQ": 131e-6, "MCF_L0": 114.5e-6, "MCF_KE_MECH": 9.21e-3 * 4, "MCF_KP_ID": 0.2711,
       "MCF_KI_ID": 612.5, "MCF_PLL_KFILT_ESDQ": 700.0, "MCF_PLL_KFILT_VEL": 430.0, "MCF_POLE_PAIRS": 4.0,
       # run-time limits follow the nameplate (rated speed / current), not the measurement's test envelope
       "MCF_SPEED_MAX_RPM": 5000.0, "MCF_FAULT_OVERSPEED_RPM": 6500.0, "MCF_IQ_MAX": 9.01, "MCF_FAULT_I_MAG": 1.2 * 9.01}
for k, v in chk.items():
    got = cfg.value(k)
    good = got is not None and abs(got - v) <= 1e-5 * max(abs(v), 1e-9) + 1e-12
    ok &= good
    if not good:
        print("  MISMATCH", k, got, v)
ok &= not os.path.exists(os.path.join(proj, "mcf", "mcf_test.c")) and not os.path.exists(os.path.join(proj, "mcf", "mcf_test.h"))
import mplab_project  # noqa: E402
conf = open(os.path.join(proj, ".vscode", "foc_gui_test.mplab.json"), encoding="utf-8").read()
pfiles = mplab_project.files(proj)
ok &= ("mcf_test" not in conf and "mb_float" not in conf and not any("mcf_test" in f for f in pfiles)
       and mplab_project.toolchain_properties(mplab_project.load(proj))["compiler.optimization-level"] == "2"
       and mplab_project.image_path(proj, ".hex") == os.path.join(proj, "out", "foc_gui_test", "foc_gui_test.hex")
       and not os.path.exists(os.path.join(proj, "nbproject")) and not os.path.exists(os.path.join(proj, "Makefile")))
body = "".join(open(os.path.join(proj, "mcf", f)).read() for f in os.listdir(os.path.join(proj, "mcf")) if f.endswith((".c", ".h")))
ok &= "MCF_NUM_MOTORS          1u" in open(os.path.join(proj, "mcf", "mcf_app_config.h")).read()
ok &= not os.path.exists(os.path.join(proj, "mcf", "mcf_hw_m2.c")) and "mcf/mcf_cfg_m1.c" in pfiles and "mcf/mcf_motor.c" in pfiles
ok &= not re.search(r"MCF_TEST|mcf_test|systest|MCF_Test|\.test\.|timestamps\[|estPar\.", body)
ok &= os.path.exists(os.path.join(proj, "mcc_generated_files", "motorBench", "library", "x2cscope", "libx2cscope-dspic-elf.a"))
ok &= os.path.exists(os.path.join(proj, "README.md")) and os.path.exists(os.path.join(proj, "parameters.json"))
# standard Microchip disclaimer in every MCU source of the export, first in the generated configuration header
import mchp_license
no_lic = mchp_license.missing([proj])
cfg_text = open(os.path.join(proj, "mcf", "mcf_config_m1.h"), encoding="utf-8").read()
lic_ok = not no_lic and cfg_text.startswith(mchp_license.LICENSE) and cfg_text.count("SOFTWARE LICENSE AGREEMENT") == 1
print("Microchip disclaimer:", "all", len(mchp_license.source_files([proj])), "sources" if lic_ok else f"MISSING {no_lic[:5]}")
ok &= lic_ok
ok &= abs(cfg.value("MCF_FAULT_I_PEAK") - 22.0) < 1e-6
cmp3 = open(os.path.join(proj, "mcc_generated_files", "cmp", "src", "cmp3.c"), encoding="utf-8", errors="replace").read()
ok &= cmp3.count("DAC3DAT = 0xFFB0004UL") == 1 and "DAC3DAT = 0xF3300CD" not in cmp3
print("overcurrent: MCF_FAULT_I_PEAK", cfg.value("MCF_FAULT_I_PEAK"), "| CMP3:", re.search(r"DAC3DAT = .*", cmp3).group(0)[:90])
print("project files OK so far:", ok)

# bad name is refused, existing dir -> overwrite path works
win.x_name.setText("1bad"); win.do_export(); drain(0.3)
win.x_name.setText("foc_gui_test"); win.do_export(); wait_for(win.x_flash_btn)
ok &= "project written" in win.x_status.text()

if mplab_project.find_compiler():
    win.do_build_export(); wait_for(win.x_flash_btn, 600)
    print(win.x_status.text().replace("<br>", " | "))
    ok &= "build OK" in win.x_status.text() and os.path.exists(os.path.join(proj, "out", "foc_gui_test", "foc_gui_test.hex"))
else:
    print("XC-DSC not found: build step skipped")
# ---- multi-motor: motor 2 from a saved parameter set (another motor), motor 3 = copy of motor 1
set_path = os.path.join(tmp, "set_m2.json")
macros, table = win._export_macros()
m2 = dict(macros, MCF_POLE_PAIRS=7.0, MCF_RS=0.0615, MCF_KE_MECH=0.000876 * 7)
fx.save_parameter_set(set_path, "drone 3110", m2, table)
win._export_load_set(2, set_path)
win.x_nmot.setValue(3); drain(0.2)
ok &= "drone 3110" in win.x_slot_lbl[2].text() and win.x_slot_lbl[3].text() == "same as motor 1" and not win.x_slot_load[4].isEnabled()
win.x_name.setText("foc_gui_multi"); win.do_export(); wait_for(win.x_flash_btn)
pm = os.path.join(tmp, "foc_gui_multi.X")
print(win.x_status.text().replace("<br>", " | "))
c1, c2, c3 = (fs.FirmwareSource(os.path.join(pm, "mcf", f"mcf_config_m{k}.h")) for k in (1, 2, 3))
ok &= abs(c2.value("MCF_POLE_PAIRS") - 7.0) < 1e-9 and abs(c2.value("MCF_RS") - 0.0615) < 1e-9
ok &= abs(c1.value("MCF_POLE_PAIRS") - 4.0) < 1e-9 and abs(c3.value("MCF_RS") - c1.value("MCF_RS")) < 1e-12
ok &= all(os.path.exists(os.path.join(pm, "mcf", f)) for f in ("mcf_hw_m2.c", "mcf_hw_m3.c", "mcf_cfg_m3.c")) and not os.path.exists(os.path.join(pm, "mcf", "mcf_hw_m4.c"))
ok &= "MCF_NUM_MOTORS          3u" in open(os.path.join(pm, "mcf", "mcf_app_config.h")).read()
import json
pj = json.load(open(os.path.join(pm, "parameters.json")))
ok &= [m["name"] for m in pj["motors"]] == ["motor 1", "drone 3110", "motor 3 (copy of motor 1)"]
ok &= len(fx.load_parameter_set(os.path.join(pm, "parameters.json"))) == 3
print("multi-motor project OK so far:", ok)
if mplab_project.find_compiler():
    win.do_build_export(); wait_for(win.x_flash_btn, 600)
    print(win.x_status.text().replace("<br>", " | ")[:300])
    ok &= "build OK" in win.x_status.text() and os.path.exists(os.path.join(pm, "out", "foc_gui_multi", "foc_gui_multi.hex"))
    ok &= all(f in mplab_project.files(pm) for f in ("mcf/mcf_hw_m2.c", "mcf/mcf_hw_m3.c", "mcf/mcf_cfg_m3.c"))
# ---- values changed by hand in the table (motor 1 only)
win.x_nmot.setValue(1); win.tabs.setCurrentIndex(i_exp); drain(0.3)


def row_of(macro):
    return next(r for r in range(win.x_table.rowCount()) if win.x_table.item(r, 4).text() == macro)


def edit_cell(macro, text):                 # as the user does: type into the value cell
    it = win.x_table.item(row_of(macro), 1)
    ok_flag = bool(it.flags() & g.QtCore.Qt.ItemIsEditable)
    it.setText(text); drain(0.2)
    return ok_flag


ed = True
ed &= edit_cell("MCF_KP_ID", "0.3125")
ed &= edit_cell("MCF_LD", "101.5")                                 # shown in uH, written in H
ed &= edit_cell("MCF_SPEED_MAX_RPM", "4200")
ed &= edit_cell("MCF_IQ_MAX", "7.5")
ed &= not bool(win.x_table.item(row_of("MCF_FAULT_I_PEAK"), 1).flags() & g.QtCore.Qt.ItemIsEditable)
mac, _ = win._export_macros()
ed &= abs(mac["MCF_KP_ID"] - 0.3125) < 1e-12 and abs(mac["MCF_LD"] - 101.5e-6) < 1e-15
ed &= abs(mac["MCF_FAULT_OVERSPEED_RPM"] - 1.3 * 4200) < 1e-9 and abs(mac["MCF_FAULT_I_MAG"] - 9.0) < 1e-9   # dependents follow
ed &= win.x_table.item(row_of("MCF_KP_ID"), 3).text().startswith("edited")
ed &= edit_cell("MCF_KE_MECH", f"{9.0e-3 * 4:.6g}")
ed &= win.x_table.item(row_of("(derived, see Ke)"), 1).text() == "9.0000"       # flux display follows Ke
before = dict(win.x_overrides)
ed &= win.set_export_value("MCF_IQ_MAX", 30.0) != "" and win.x_overrides == before   # |idq| fault would be below: refused
ed &= win.set_export_value("MCF_KP_IQ", float("nan")) != ""
edit_cell("MCF_KP_ID", win.x_table.item(row_of("MCF_KP_ID"), 3).text().split("was ")[1].rstrip(")"))   # typed back
ed &= "MCF_KP_ID" not in win.x_overrides
print("edits:", {k: round(v, 9) for k, v in win.x_overrides.items()}, "| ok:", ed)
win.x_name.setText("foc_gui_edit"); win.do_export(); wait_for(win.x_flash_btn)
ce = fs.FirmwareSource(os.path.join(tmp, "foc_gui_edit.X", "mcf", "mcf_config_m1.h"))
ed &= abs(ce.value("MCF_LD") - 101.5e-6) < 1e-12 and abs(ce.value("MCF_SPEED_MAX_RPM") - 4200) < 1e-6
ed &= abs(ce.value("MCF_IQ_MAX") - 7.5) < 1e-6 and abs(ce.value("MCF_FAULT_I_MAG") - 9.0) < 1e-6
ed &= abs(ce.value("MCF_KP_ID") - 0.2711) < 1e-9
win.x_reset_edit_btn.click(); drain(0.2)
ed &= not win.x_overrides and not win.x_reset_edit_btn.isEnabled()
print("manual edits in the export table:", ed)
ok &= ed
if OUT:
    win.grab().save(OUT)
win.close(); shutil.rmtree(tmp, ignore_errors=True)
print("EXPORT GUI TEST:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
