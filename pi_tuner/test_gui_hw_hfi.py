"""HFI tab on the real board (COM3, ACT57BLF02 connected, harness firmware mb_float.X flashed): connect, enter the measured
Ld / Lq, tick 'Enable', run the spin-up test from standstill to a percentage of the nominal speed in both signal forms.

    python test_gui_hw_hfi.py [pct=20] [n=3000]
"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g

kv = dict(a.split("=") for a in sys.argv[1:] if "=" in a)
PCT, NOM = float(kv.get("pct", 20)), float(kv.get("n", 3000))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out")
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=False, port="COM3", elf=None)); win.resize(1600, 1000); win.show()
win.confirm_hfi = False


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)


def idle(): return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())


def wait(timeout=120):
    t0 = time.time(); drain(0.3)
    while not idle() and time.time() - t0 < timeout: drain(0.05)
    drain(0.5)


ok = True


def check(name, cond):
    global ok
    print(("PASS  " if cond else "FAIL  ") + name); ok &= bool(cond)


win.n_rated.setValue(NOM); win.i_rated.setValue(8.0); win.v_rated.setValue(24.0); win.pp.setValue(4)
win.ld_spin.setValue(121.0); win.lq_spin.setValue(175.0)
win.connect_btn.click(); t0 = time.time()
while not win.connected and time.time() - t0 < 30: drain(0.05)
wait()
check("connected, HFI supported by the firmware on the chip", win.connected and win.hfi_supported)
i_hfi = [win.tabs.tabText(i) for i in range(win.tabs.count())].index("HFI (standstill)")
win.tabs.setCurrentIndex(i_hfi)
check("HFI tab enabled (Ld 121 uH / Lq 175 uH)", win.tabs.isTabEnabled(i_hfi))
check("spin-up button disabled while 'Enable' is unchecked", not win.h_spin_btn.isEnabled())
win.h_enable.setChecked(True); win.h_pct.setValue(PCT); drain(0.3)
check(f"after checking 'Enable' the spin-up button is enabled, target {win.hfi_target_rpm():.0f} rpm", win.h_spin_btn.isEnabled())
for mode, name in ((1, "sine"), (0, "square wave")):
    win.h_mode.setCurrentIndex(mode); win.do_hfi_suggest(); drain(0.2)
    for k in range(2):
        win.h_spin_btn.click(); wait(180)
        r = win.hfi_last_result
        target = win.hfi_target_rpm()
        print(f"   {name} #{k + 1}: start angle {r.theta_det_deg:.1f} deg, PLL error {r.err_rms_deg:.1f} deg rms, speed {r.rpm_end:.0f} rpm (target {target:.0f}), "
              f"iq {r.iq_end:.2f} A")
        check(f"{name} #{k + 1}: IPD + HFI from standstill reached {target:.0f} rpm", r.locked and abs(r.rpm_end - target) < 0.1 * target)
        drain(1.0)
    win.grab().save(os.path.join(OUT, f"gui_hw_hfi_{'sine' if mode else 'square'}.png"))
st = win.backend.read(g.FW.STATE)
check("board back in the safe state", win.backend.read(g.FW.OP_MODE) == g.core.OM_NORMAL and win.backend.read(g.FW.GUARD) == 0 and st != g.core.State.FAULT)
win.close()
print("GUI HW HFI:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
