"""Hardware GUI test of the pyX2Cscope tab (read only, no writes, no firmware change), with whatever firmware is on the chip:
  * Connect (connection bar) identifies the firmware by its code CRC and loads its ELF.
  * Harness (mb_float.X): the tuner connection is shared with the tab.  Afterwards a firmware without harness is simulated
    (failing harness check): the connection then serves only the pyX2Cscope tab.
  * Generated project: the connection serves only the pyX2Cscope tab (tuner tabs off), with the project's variable names.
  * In each case: watch, scope free running / Normal trigger with pre-trigger / Auto without trigger event, sample time
    factor 1 / 3 / 10 checked with the ISR counter (advances by the factor per sample), Disconnect.

    python test_gui_hw_x2c.py COM22
"""
import logging, os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
logging.getLogger().setLevel(logging.CRITICAL)
from types import SimpleNamespace
from PyQt5 import QtWidgets
import numpy as np
import pi_tuner_gui as g
import boot_update
g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM22"
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=False, port=PORT, elf=None)); win.resize(1600, 1000); win.show()
win.port_combo.setCurrentText(PORT)
ok = True


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + what)


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents(); time.sleep(0.01)


def until(cond, timeout=10):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        drain(0.05)
    return cond()


def capture(timeout=10):
    prev = win._x2c_last
    win.xc_single_btn.click()
    return until(lambda: win._x2c_scope == "idle" and win._x2c_last is not prev, timeout)


def watch_and_scope(names, full=True):
    """names: state, vdc, id variables of the firmware"""
    st, vdc_n, id_n = names
    win._x2c_rows = []; win._x2c_chans = []
    for n in (st, vdc_n, "halData.adcSelect"):
        win._x2c_add_watch(n)
    win._x2c_refresh_chans()
    check("watch read", until(lambda: all(r.get("got") for r in win._x2c_rows), 5))
    for i, r in enumerate(win._x2c_rows):
        print("  ", r["name"], "|", win.xw_table.item(i, 1).text(), "|", win.xw_table.item(i, 2).text())
    vdc = float(win._x2c_rows[1]["value"] or 0)
    check(f"Vdc plausible ({vdc:.2f} V)", 5 < vdc < 60)
    check("enum shown by name", "_" in win.xw_table.item(0, 2).text() and "(" in win.xw_table.item(0, 2).text())
    win._x2c_add_chan(vdc_n)
    win._x2c_add_chan(id_n)
    win.xc_trig.setCurrentIndex(0)
    check("free running capture", capture())
    t, d = win._x2c_last
    check(f"free running data ({len(t)} samples)", len(t) > 100 and abs(d[vdc_n].mean() - vdc) < 1.0 and t[0] == 0)
    if not full:
        return
    # sample time factor really used by the target: the ISR counter advances by the factor between two samples
    isr = ISR_COUNT[harness]
    win._x2c_chans = []; win._x2c_add_chan(isr)
    for f in (1, 3, 10):
        win.xc_factor.setValue(f)
        good = capture()
        t, d = win._x2c_last
        steps = np.diff(d[isr]) % 65536 if d[isr].max() < 65536 else np.diff(d[isr])
        step = float(np.median(steps))
        print(f"   factor {f}: ISR count step {step:g}, dt {np.diff(t).mean() * 1e6:.4g} us | {win.xc_sample.text()}")
        check(f"sample time factor {f} used by the target", good and step == f and np.all(steps == f)
              and abs(np.diff(t).mean() - f * 50e-6) < 1e-9 and win._x2c_armed_factor == f)
    win.xc_factor.setValue(1)
    win._x2c_chans = []; win._x2c_add_chan(vdc_n); win._x2c_add_chan(id_n)
    win.xc_trig.setCurrentIndex(0)
    check("free running capture (Vdc, id)", capture())
    t, d = win._x2c_last
    win.xc_trig.setCurrentIndex(1); win.xc_mode.setCurrentIndex(1); win.xc_edge.setCurrentIndex(0)
    win.xc_level.setValue(float(np.median(d[vdc_n]))); win.xc_pre.setValue(30)
    check("normal trigger capture", capture())
    t, d = win._x2c_last
    check("pre-trigger part on the time axis", t[0] < 0 and abs(-t[0] / (t[-1] - t[0]) - 0.30) < 0.02)
    win.xc_mode.setCurrentIndex(0); win.xc_level.setValue(vdc + 30)
    check("auto without trigger event", capture(15) and win._x2c_auto_forced)
    win.xc_trig.setCurrentIndex(0)


def tab_only_checks():
    check("connected for the pyX2Cscope tab only", until(lambda: win._x2c_own is not None, 25) and not win.connected)
    check("tuner tabs off, button shows Disconnect", not win.read_btn.isEnabled() and win.connect_btn.text() == "Disconnect")
    check("pyX2Cscope tab shown", win.tabs.currentWidget() is win._x2c_page)
    print("  ", win.status_label.text())


ISR_COUNT = {True: "mcf.sys.isrCount", False: "mcf.motor.sys.isrCount[0]"}
HARNESS = ("mcf.sys.state", "mcf.meas.vdc", "mcf.meas.idq.d")
GENERATED = ("mcf.motor.sys.state[0]", "mcf.motor.meas.vdc[0]", "mcf.motor.meas.idq.d[0]")

crc = boot_update.running_code_crc(PORT)
ident = boot_update.elf_for_code_crc(crc, win._elf_candidates()) if crc is not None else None
print(f"   running firmware: code CRC {crc and hex(crc)} -> {ident}")
check("firmware on the chip identified", ident is not None)
harness = ident is not None and "mb_float.X" in ident

win.tabs.setCurrentIndex(0)
win.connect_btn.click()
if harness:
    check("tuner connected", until(lambda: win.connected, 25))
    check("tab shares the tuner connection", until(lambda: win._x2c_cur is not None and not win._x2c_cur.own, 5))
else:
    tab_only_checks()
check("ELF of the identified firmware", win._x2c_cur is not None and os.path.normcase(win._x2c_cur.elf) == os.path.normcase(ident))
print("  ", win.xs_elf.text())
check(f"variable list ({len(win._x2c_names)} variables, {win._x2c_model.rowCount()} top entries)",
      len(win._x2c_names) > 1000 and win._x2c_model.rowCount() < 200)
watch_and_scope(HARNESS if harness else GENERATED)
win.connect_btn.click()
check("Disconnect", until(lambda: not win.connected and win._x2c_cur is None, 10) and win.connect_btn.text() == "Connect")

if harness:                                       # firmware without harness, simulated by a failing harness check
    real_check = win._check_firmware
    win._check_firmware = lambda be: (_ for _ in ()).throw(g.TunerAbort("no harness (test)"))
    win.tabs.setCurrentIndex(0)
    win.connect_btn.click()
    tab_only_checks()
    watch_and_scope(HARNESS, full=False)
    win._check_firmware = real_check
    win.connect_btn.click()
    check("Disconnect closes it", until(lambda: win._x2c_own is None and win._x2c_cur is None, 5)
          and win.connect_btn.text() == "Connect")
# after a boot loader update (the transfer itself is not repeated here): a generated project connects the pyX2Cscope tab
win.tabs.setCurrentIndex(0)
win._after_boot_load(g.DEFAULT_ELF[:-3] + "hex", True)            # the harness: nothing happens
win._after_boot_load(ident[:-3] + "hex", False)                   # not verified: nothing happens
drain(1.0)
check("no auto-connect for the harness / an unverified update", win._x2c_own is None and not win.connected
      and win.tabs.currentIndex() == 0)
if not harness:
    win._after_boot_load(ident[:-3] + "hex", True)
    check("generated project loaded: pyX2Cscope tab shown at once", win.tabs.currentWidget() is win._x2c_page)
    tab_only_checks()
    check("auto-connect: ELF of the loaded project", os.path.normcase(win._x2c_cur.elf) == os.path.normcase(ident))
    win.connect_btn.click()
    until(lambda: win._x2c_own is None, 5)
win.close()
print("RESULT:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
