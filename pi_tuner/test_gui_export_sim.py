"""Headless GUI test: 'Parameters / firmware export' tab -> standalone MPLAB X project in a temporary directory
(+ real XC-DSC build of it when MPLAB X is installed). The harness project is not touched."""
import os, re, shutil, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import fw_source as fs
import fw_export as fx
import pi_tuner_gui as g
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
i_est, i_exp = names.index("Sensorless estimator"), names.index("Parameters / firmware export")
ok = (i_exp == i_est + 1)
print("tabs:", names, "| export tab right after estimator:", ok)

# parameters as if identified / tuned
win.pp.setValue(4); win.i_rated.setValue(9.01)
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

win.x_dir.setText(tmp); win.x_name.setText("foc_gui_test")
win.x_gen_btn.click(); wait_for(win.x_gen_btn)
proj = os.path.join(tmp, "foc_gui_test.X")
print(win.x_status.text().replace("<br>", " | "))
cfg = fs.FirmwareSource(os.path.join(proj, "mcf", "mcf_config_m1.h"))
chk = {"MCF_RS": 0.2312, "MCF_LD": 98e-6, "MCF_LQ": 131e-6, "MCF_L0": 114.5e-6, "MCF_KE_MECH": 9.21e-3 * 4, "MCF_KP_ID": 0.2711,
       "MCF_KI_ID": 612.5, "MCF_PLL_KFILT_ESDQ": 700.0, "MCF_PLL_KFILT_VEL": 430.0, "MCF_POLE_PAIRS": 4.0}
for k, v in chk.items():
    got = cfg.value(k)
    good = got is not None and abs(got - v) <= 1e-5 * max(abs(v), 1e-9) + 1e-12
    ok &= good
    if not good:
        print("  MISMATCH", k, got, v)
ok &= not os.path.exists(os.path.join(proj, "mcf", "mcf_test.c")) and not os.path.exists(os.path.join(proj, "mcf", "mcf_test.h"))
conf = open(os.path.join(proj, "nbproject", "configurations.xml"), encoding="utf-8").read()
ok &= "mcf_test" not in conf and "mb_float" not in conf and 'key="optimization-level" value="2"' in conf
body = "".join(open(os.path.join(proj, "mcf", f)).read() for f in os.listdir(os.path.join(proj, "mcf")) if f.endswith((".c", ".h")))
ok &= "MCF_NUM_MOTORS          1u" in open(os.path.join(proj, "mcf", "mcf_app_config.h")).read()
ok &= not os.path.exists(os.path.join(proj, "mcf", "mcf_hw_m2.c")) and "mcf/mcf_cfg_m1.c" in conf and "mcf/mcf_motor.c" in conf
ok &= not re.search(r"MCF_TEST|mcf_test|systest|MCF_Test|\.test\.|timestamps\[|estPar\.", body)
ok &= os.path.exists(os.path.join(proj, "mcc_generated_files", "motorBench", "library", "x2cscope", "libx2cscope-dspic-elf.a"))
ok &= os.path.exists(os.path.join(proj, "README.md")) and os.path.exists(os.path.join(proj, "parameters.json"))
ok &= abs(cfg.value("MCF_FAULT_I_PEAK") - 22.0) < 1e-6
cmp3 = open(os.path.join(proj, "mcc_generated_files", "cmp", "src", "cmp3.c"), encoding="utf-8", errors="replace").read()
ok &= cmp3.count("DAC3DAT = 0xFFB0004UL") == 1 and "DAC3DAT = 0xF3300CD" not in cmp3
print("overcurrent: MCF_FAULT_I_PEAK", cfg.value("MCF_FAULT_I_PEAK"), "| CMP3:", re.search(r"DAC3DAT = .*", cmp3).group(0)[:90])
print("project files OK so far:", ok)

# bad name is refused, existing dir -> overwrite path works
win.x_name.setText("1bad"); win.x_gen_btn.click(); drain(0.3)
win.x_name.setText("foc_gui_test"); win.x_gen_btn.click(); wait_for(win.x_gen_btn)
ok &= "project written" in win.x_status.text()

if fx.find_make() and fx.find_prj_makefiles_generator():
    win.x_build_btn.click(); wait_for(win.x_build_btn, 600)
    print(win.x_status.text().replace("<br>", " | "))
    ok &= "build OK" in win.x_status.text() and os.path.exists(os.path.join(proj, "dist", "default", "production", "foc_gui_test.X.production.hex"))
else:
    print("MPLAB X not found: build step skipped")
# ---- multi-motor: motor 2 from a saved parameter set (another motor), motor 3 = copy of motor 1
set_path = os.path.join(tmp, "set_m2.json")
macros, table = win._export_macros()
m2 = dict(macros, MCF_POLE_PAIRS=7.0, MCF_RS=0.0615, MCF_KE_MECH=0.000876 * 7)
fx.save_parameter_set(set_path, "drone 3110", m2, table)
win._export_load_set(2, set_path)
win.x_nmot.setValue(3); drain(0.2)
ok &= "drone 3110" in win.x_slot_lbl[2].text() and win.x_slot_lbl[3].text() == "same as motor 1" and not win.x_slot_load[4].isEnabled()
win.x_name.setText("foc_gui_multi"); win.x_gen_btn.click(); wait_for(win.x_gen_btn)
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
if fx.find_make() and fx.find_prj_makefiles_generator():
    win.x_build_btn.click(); wait_for(win.x_build_btn, 600)
    print(win.x_status.text().replace("<br>", " | ")[:300])
    ok &= "build OK" in win.x_status.text() and os.path.exists(os.path.join(pm, "dist", "default", "production", "foc_gui_multi.X.production.hex"))
if OUT:
    win.grab().save(OUT)
win.close(); shutil.rmtree(tmp, ignore_errors=True)
print("EXPORT GUI TEST:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
