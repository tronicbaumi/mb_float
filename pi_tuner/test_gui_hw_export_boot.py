"""GUI test on the real board: export tab "Generate + build + program (boot loader)", then back to the harness with the boot loader tab.

  1. connect to the harness (mb_float.X), export tab: generate + build + program a project into a temp folder in one click
  2. the generated firmware runs: X2Cscope answers with the code CRC of the new image and its main loop counts
  3. boot loader tab: harness build, request box ticked, not connected -> the running (generated) firmware is identified by its
     code CRC and asked to enter the boot loader -> mb_float.X is loaded -> Connect, gains read

    python test_gui_hw_export_boot.py [COM22]
"""
import os, sys, tempfile, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
import boot_image
import boot_update

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM3"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out"); os.makedirs(OUT, exist_ok=True)
app = QtWidgets.QApplication([])
QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)      # no modal dialogs in the test
QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: print("  WARNING DIALOG:", a[2] if len(a) > 2 else a))
win = g.MainWindow(SimpleNamespace(sim=False, port=PORT, elf=g.DEFAULT_ELF, screenshot=None)); win.resize(1500, 1000); win.show()


def drain(s):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents(); time.sleep(0.01)


def idle():
    return (win.job is None or not win.job.isRunning()) and (win.poll_job is None or not win.poll_job.isRunning())


def wait_job(attr, timeout=600):
    t0 = time.time(); drain(0.3)
    while getattr(win, attr, None) is not None and getattr(win, attr).isRunning() and time.time() - t0 < timeout:
        drain(0.05)
    drain(0.5)


def connect():
    win.connect_btn.click(); t0 = time.time()
    while not win.connected and time.time() - t0 < 30:
        drain(0.05)
    t0 = time.time()
    while not idle() and time.time() - t0 < 30:
        drain(0.05)
    drain(1.0)
    return win.connected


results = {}
connect(); print("connected (optional, the one click also works without):", win.connected, "|", win.status_label.text())

# 1. one click on the export tab
tmp = tempfile.mkdtemp(prefix="oneclick_")
win.tabs.setCurrentIndex([win.tabs.tabText(i) for i in range(win.tabs.count())].index("Parameters / firmware export")); drain(0.5)
win.x_dir.setText(tmp); win.x_name.setText("bl_oneclick")
t0 = time.time(); win.x_flash_btn.click(); wait_job("_export_job")
status = win.x_status.text().replace("<br>", " | ")
print("generate + build + program: %.1f s | %s" % (time.time() - t0, status))
win.grab().save(os.path.join(OUT, "gui_hw_export_boot.png"))
results["generate + build + program"] = "programmed and running" in status
hexp = os.path.join(tmp, "bl_oneclick.X", "dist", "default", "production", "bl_oneclick.X.production.hex")

# 2. the generated firmware runs
img, info = boot_image.load_image(hexp)
crc = boot_update.running_code_crc(PORT)
want = boot_image.parse_header(img)[boot_image.T_INTEGRITY]
print("running code CRC 0x%08X, generated image 0x%08X" % (crc or 0, want))
from pyx2cscope.x2cscope import X2CScope
x = X2CScope(port=PORT, elf_file=hexp[:-3] + "elf")
v = x.get_variable("mcf.sys.mainCount"); a = v.get_value(); time.sleep(0.5); b = v.get_value()
st = x.get_variable("mcf.motor.sys.state[0]").get_value()        # pyx2cscope's name of mcf.motor[0].sys.state
x.disconnect()
print(f"generated firmware: mainCount {a} -> {b}, motor 1 state {st}")
results["generated firmware runs (CRC + main loop)"] = crc == want and a != b

# 3. back to the harness with the boot loader tab (request to the identified generated firmware)
win.tabs.setCurrentIndex([win.tabs.tabText(i) for i in range(win.tabs.count())].index("Boot loader")); drain(0.3)
win.b_image.setText(boot_update.default_application_image()); win._boot_check_image(); win.b_request.setChecked(True)
t0 = time.time(); win.b_update_btn.click(); wait_job("_boot_job", 120)
print("harness update: %.1f s | %s" % (time.time() - t0, win.b_status.text()))
results["harness back with the boot loader tab"] = "code CRC read back" in win.b_status.text()
drain(1.0)
results["connect to the harness again"] = connect(); print("reconnected:", win.connected, "|", win.status_label.text())
print("--- log ---"); print(win.log_view.toPlainText()[-2200:])
if win.connected:
    win.connect_btn.click(); drain(1.5)
win.close()
print("=== RESULTS ===")
for k, v in results.items():
    print(("PASS " if v else "FAIL ") + k)
print("EXPORT + BOOT HW TEST:", "PASS" if all(results.values()) else "FAIL")
