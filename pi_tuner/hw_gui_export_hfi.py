"""End to end on the board: the GUI's export (HFI tab enabled) -> generated project -> build -> flash -> start from standstill.

    python hw_gui_export_hfi.py [pct=20] [mode=1] [name=hfi_gui] [rpm=1200,-1200,300]
The GUI is created headless (no hardware connection needed for the export); the board is only used by the run.
"""
import os, sys, time, subprocess
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
import fw_export
import hw_hfi_export as hx

kv = dict(a.split("=") for a in sys.argv[1:] if "=" in a)
name = kv.get("name", "hfi_gui")
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
win.n_rated.setValue(3000); win.i_rated.setValue(8.0); win.v_rated.setValue(24.0); win.pp.setValue(4)
win.ld_spin.setValue(121.0); win.lq_spin.setValue(175.0); win.e_rs.setValue(0.204); win.e_l0.setValue(148.0)
win.h_mode.setCurrentIndex(int(kv.get("mode", 1))); win.do_hfi_suggest()
win.h_enable.setChecked(True); win.h_pct.setValue(float(kv.get("pct", 20)))
app.processEvents()
macros, table = win._export_macros()
print("HFI macros:", {k: round(v, 5) for k, v in macros.items() if k.startswith("MCF_HFI_")})
res = fw_export.export_project(hx.OUT, name, macros, rows=table, overwrite=True, oc_peak_a=win.x_oc.value(), log=print)
ok, out = fw_export.build_project(res.project_dir)
print("BUILD", "OK" if ok else "FAILED", [l for l in out.splitlines() if "memory used" in l.lower() or "warning:" in l.lower() or " error" in l.lower()][-6:])
if not ok:
    sys.exit(1)
r = subprocess.run([hx.MPLAB + "/mplab_platform/mplab_ipe/ipecmd.exe", "-P33AK128MC106", "-TPPKOB4", "-F" + res.hex_path, "-M", "-OL",
                    "-OWDdsPIC33AK-MC_DFP,1.6.272,Microchip", "-OWT2.0.1881"], capture_output=True, text=True, cwd=hx.HERE)
print("\n".join([l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-2:]))
x, var = hx.connect(name)
mode = int(kv.get("mode", 1))
good = True
try:
    for rpm in [float(v) for v in kv.get("rpm", "1200,-1200,300").split(",")]:
        res_run = hx.one_run(x, var, mode, rpm)
        hx.describe(f"GUI-generated firmware, cmd {rpm:.0f} rpm", res_run)
        d = res_run.get("data")
        fine = res_run["faults"] == 0 and res_run["fallbacks"] == 0
        if d and abs(rpm) >= float(kv.get("pct", 20)) / 100.0 * 3000.0 * 1.0 + 1:
            fine &= bool((d[hx.M + ".hfi.state"] == 5).any() and (d[hx.M + ".sys.state"] == 3).any())
        good &= fine
        time.sleep(1.5)
finally:
    try:
        var(hx.M + ".cmd.runRemote").set_value(0)
    except Exception:
        pass
    x.disconnect()
print("END TO END:", "PASS" if good else "FAIL")
sys.exit(0 if good else 1)
