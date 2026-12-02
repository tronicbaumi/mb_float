"""Headless GUI test: HFI tab (simulator). Enable rule (Ld / Lq differ >= 10 %), pulses, closed loop from standstill in both signal modes."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
g.SETTINGS_FILE = __import__("os").path.join(__import__("tempfile").mkdtemp(), "settings.json")   # keep the user's settings untouched
OUT = sys.argv[1] if len(sys.argv) > 1 else None
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(1600, 1000); win.show()
win.confirm_hfi = False
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())
def wait(timeout=180):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.5)
ok = True
def check(name, cond):
    global ok
    print(("PASS  " if cond else "FAIL  ") + name); ok &= bool(cond)

names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
i_hfi = names.index("HFI (standstill)")
check("HFI tab sits between the estimator and the export tab", names[i_hfi - 1] == "Sensorless estimator" and names[i_hfi + 1].startswith("Parameters"))
check("tab enabled for Ld 102 uH / Lq 132.5 uH (23 %)", win.tabs.isTabEnabled(i_hfi))
win.lq_spin.setValue(win.ld_spin.value() / 0.91)
check("tab disabled at 9 % difference (relative to the larger inductance)", not win.tabs.isTabEnabled(i_hfi))
win.lq_spin.setValue(win.ld_spin.value() / 0.90 + 0.02)
check("tab enabled at 10 % difference", win.tabs.isTabEnabled(i_hfi))
win.ld_spin.setValue(132.5); win.lq_spin.setValue(102.0)
check("tab enabled when Ld > Lq by 23 % (either direction)", win.tabs.isTabEnabled(i_hfi))
win.ld_spin.setValue(102.0); win.lq_spin.setValue(132.5)

win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 20: drain(0.05)
wait()
check("firmware HFI support detected", win.hfi_supported and win.h_test_btn.isEnabled())
win.tabs.setCurrentIndex(i_hfi)
win.do_hfi_suggest(); drain(0.2)
print("suggested: Vh %.2f V, pulse %.2f V, polarity %.2f V, PLL %.0f Hz" % (win.h_vh.value(), win.h_pv.value(), win.h_polv.value(), win.h_bw.value()))

for mode, name in ((0, "square wave"), (1, "sine")):
    win.h_mode.setCurrentIndex(mode); win.do_hfi_suggest()
    win.h_iq.setValue(1.2)
    win.h_pulse_btn.click(); wait()
    r = win.hfi_last_result
    check(f"{name}: initial position only runs, anisotropy found", r is not None and r.aniso > 0.05)
    win.h_test_btn.click(); wait()
    r = win.hfi_last_result
    check(f"{name}: closed-loop test locked, true angle error < {40 if mode == 0 else 15} deg (rms {r.true_err_rms_deg:.2f}, max {r.true_err_max_deg:.1f})",
          r.locked and r.true_err_max_deg < (40.0 if mode == 0 else 15.0))
    check(f"{name}: board returned to the safe state", win.backend.read(g.FW.OP_MODE) == g.core.OM_NORMAL and win.backend.read(g.FW.GUARD) == 0)
# speed loop
win.h_mode.setCurrentIndex(0); win.do_hfi_suggest(); win.h_control.setCurrentIndex(1); win.h_speed.setValue(200)
win.h_test_btn.click(); wait()
r = win.hfi_last_result
check(f"speed loop on the HFI speed reaches ~200 rpm ({r.rpm_end:.0f} rpm)", r.locked and 150 < r.rpm_end < 250)

# enable checkbox: spin-up test from standstill to a percentage of the nominal speed, and the firmware export
check("spin-up controls disabled while 'Enable' is unchecked", not win.h_enable.isChecked() and not win.h_spin_btn.isEnabled() and not win.h_pct.isEnabled())
check("no HFI rows in the export table while unchecked", not [r for r in win.export_rows() if r[4].startswith("MCF_HFI_")])
win.h_mode.setCurrentIndex(1); win.do_hfi_suggest(); win.h_control.setCurrentIndex(0)
win.h_enable.setChecked(True); win.h_pct.setValue(15); drain(0.2)
target = 0.15 * win.n_rated.value()
check(f"checked: spin-up button enabled, target {target:.0f} rpm shown", win.h_spin_btn.isEnabled() and f"{target:.0f} rpm" in win.h_pct_rpm.text())
win.h_spin_btn.click(); wait()
r = win.hfi_last_result
check(f"spin-up: IPD + HFI from standstill reaches {target:.0f} rpm ({r.rpm_end:.0f} rpm), true angle error {r.true_err_max_deg:.1f} deg max",
      r.locked and abs(r.rpm_end - target) < 0.1 * target and r.true_err_max_deg < 20.0)
if OUT:
    win.grab().save(OUT)
check("spin-up: board returned to the safe state", win.backend.read(g.FW.OP_MODE) == g.core.OM_NORMAL and win.backend.read(g.FW.GUARD) == 0)
hrows = {r[4]: r[5] for r in win.export_rows() if r[4].startswith("MCF_HFI_")}
check("export table has the HFI start rows (enable, handover speed = selected percentage, sine mode)",
      hrows.get("MCF_HFI_ENABLE") == 1.0 and abs(hrows.get("MCF_HFI_HANDOVER_RPM", 0) - target) < 1e-6 and hrows.get("MCF_HFI_INJ_MODE") == 1.0)
import tempfile
tmp = tempfile.mkdtemp()
macros, table = win._export_macros()
res = g.fw_export.export_project(tmp, "hfi_gui_test", macros, rows=table, overwrite=True, log=lambda s: None)
cfg_txt = open(os.path.join(res.project_dir, "mcf", "mcf_config_m1.h"), encoding="utf-8").read()
app_txt = open(os.path.join(res.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8").read()
check("generated project: HFI start compiled in and enabled for motor 1", "MCF_HFI_BUILD           1u" in app_txt and "#define MCF_HFI_ENABLE          1.0f" in cfg_txt)
win.h_enable.setChecked(False); drain(0.2)
macros, table = win._export_macros()
res = g.fw_export.export_project(tmp, "hfi_gui_test2", macros, rows=table, overwrite=True, log=lambda s: None)
app_txt = open(os.path.join(res.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8").read()
check("generated project without the checkbox: HFI not compiled in", "MCF_HFI_BUILD           0u" in app_txt)
import shutil
shutil.rmtree(tmp, ignore_errors=True)

# failure: no saliency in the motor but the GUI was told there is (pulses must refuse, safe state restored)
win.backend.Lq = win.backend.Ld
win.h_control.setCurrentIndex(0)
win.h_pulse_btn.click(); wait()
check("no real saliency: the pulse scan is refused", "saliency" in win.h_status.text().lower() or "anisotropy" in win.h_status.text().lower()
      or "failed" in win.log_view.toPlainText().lower())
check("... and the board is back in the safe state", win.backend.read(g.FW.OP_MODE) == g.core.OM_NORMAL)
win.close()
print("HFI GUI SMOKE:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
