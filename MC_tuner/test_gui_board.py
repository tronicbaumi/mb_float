"""GUI Board editor tab (offscreen): choices follow the device and the used pins, edit, save, load, hand-over to Hardware."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace  # noqa: E402

import yaml  # noqa: E402
from PyQt5 import QtCore, QtWidgets  # noqa: E402

import board_model as bm  # noqa: E402
import hardware  # noqa: E402
import MC_tuner as g  # noqa: E402

ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


tmp = tempfile.mkdtemp(prefix="boardgui_")
g.SETTINGS_FILE = os.path.join(tmp, "settings.json")
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
win.show()


def drain(sec=0.2):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents()
        time.sleep(0.01)


def items(path):
    w = win.be_fields[path]
    return [w.itemData(i) for i in range(w.count())]


def pick(path, value):
    w = win.be_fields[path]
    i = next(i for i in range(w.count()) if w.itemData(i) == value)
    w.setCurrentIndex(i)
    drain(0.05)


def type_in(path, text):
    w = win.be_fields[path]
    w.setText(text)
    w.editingFinished.emit()
    drain(0.05)


names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
check("Board editor is in the Settings menu, not a tab", "Board editor" not in names and "Board editor" in win.settings_actions,
      ", ".join(names))
win.settings_actions["Board editor"].trigger()
drain()
check("starts with a valid copy of a reference board", not win.be_errors and not win.be_doc.path, "; ".join(win.be_errors))
check("all dsPIC33A devices selectable", items("characteristics.device") == bm.device_names() and len(bm.device_names()) >= 60,
      f"{len(items('characteristics.device'))}")

win.do_be_load(os.path.join(hardware.BOARDS_DIR, "mclv-48v-300w_dspic33ak128mc106.yaml"), ask=False)
check("reference board is opened as a copy", win.be_doc.path == "")
check("used channel not offered for another signal", "AD1AN0" not in items("peripherals.adc.current.b.channel"))
pick("peripherals.adc.current.a.channel", None)
check("freed channel is offered again", "AD1AN0" in items("peripherals.adc.current.b.channel")
      and win.be_doc.get("peripherals.adc.current.a") is None)
pick("peripherals.adc.current.a.channel", "AD1AN0")
win.be_fields["peripherals.adc.current.a.inverted"].setChecked(True)
check("channel selected again", win.be_doc.get("peripherals.adc.current.a") == {"channel": "AD1AN0", "inverted": True, "signed": False},
      str(win.be_doc.get("peripherals.adc.current.a")))

pick("characteristics.device", "dsPIC33AK512MPS512")
check("device change: choices of the new device", "AD5AN0" in items("peripherals.adc.custom.0.channel") if
      "peripherals.adc.custom.0.channel" in win.be_fields else "AD3AN0" in items("peripherals.adc.current.a.channel"))
pick("characteristics.device", "dsPIC33AK32MC102")
n = len(win.be_errors)
check("device change to 28 pins: impossible selections are errors", n > 0, f"{n} errors")
w = win.be_fields["peripherals.uart.pins.RX"]
check("impossible value kept and marked", "(not possible)" in w.currentText(), w.currentText())
win.do_be_clear()
drain()
check("Clear impossible selections leaves only missing entries", not [e for e in win.be_errors if "does not exist" in e or "also used" in e],
      "; ".join(win.be_errors)[:200])

# a new board, filled with the widgets
win.do_be_new("dsPIC33AK256MC506", ask=False)
check("new board: scaling still to be entered", any("fullscale: missing" in e for e in win.be_errors))
for path, text in (("identification.id", "test-board"), ("identification.displayName", "Test board"),
                   ("characteristics.voltage.dcLink.fullscale", "75.9"), ("characteristics.voltage.dcLink.minimum", "12"),
                   ("characteristics.voltage.dcLink.maximum", "48"), ("characteristics.voltage.dcLink.default", "24"),
                   ("characteristics.voltage.dcLink.timeConstant", "4.7e-6"), ("characteristics.current.phase.fullscale", "22"),
                   ("characteristics.current.phase.maximum.continuous", "10"), ("characteristics.current.phase.timeConstant", "2e-7")):
    type_in(path, text)
type_in("characteristics.voltage.dcLink.default", "abc")
check("text in a number field is refused", win.be_doc.get("characteristics.voltage.dcLink.default") == 24)
for path, adc in (("current.a", "AD1"), ("current.b", "AD2"), ("voltage.dcLink", "AD3")):
    key = f"peripherals.adc.{path}.channel"
    pick(key, next(v for v in items(key) if v and v.startswith(adc)))
win.be_fields["peripherals.uart"].setChecked(True)
drain()
pick("peripherals.uart.pins.RX", items("peripherals.uart.pins.RX")[1])
check("RX pin not offered for TX", win.be_doc.get("peripherals.uart.pins.RX") not in items("peripherals.uart.pins.TX"))
pick("peripherals.uart.pins.TX", items("peripherals.uart.pins.TX")[1])
win.be_fields["peripherals.uart"].setChecked(False)
drain()
check("optional section switched off", win.be_doc.get("peripherals.uart") is None)
win.be_fields["peripherals.uart"].setChecked(True)
drain()
check("and on again with its values", win.be_doc.get("peripherals.uart.pins.TX") is not None)
win.be_fields["peripherals.comparator"].setChecked(True)
drain()
win.be_opamps[1].setChecked(True)
drain()
check("op-amp enabled", win.be_doc.get("peripherals.opamp.enabled") == [1])
win.do_be_gpio_add("MCAF_LED1")
drain()
cell = win.be_gpio.cellWidget(0, 1)
cell.setCurrentIndex(1)
drain()
check("GPIO added with a pin", win.be_doc.get("peripherals.gpio.MCAF_LED1.pin") is not None, str(win.be_doc.get("peripherals.gpio")))
win.do_be_custom_add()
drain()
win.be_custom.cellWidget(0, 1).setCurrentIndex(1)
drain()
check("custom ADC channel added", win.be_doc.get("peripherals.adc.custom.0.channel") is not None)
check("complete new board without errors", not win.be_errors, "; ".join(win.be_errors))

path = os.path.join(tmp, "test-board.yaml")
check("save", win.do_be_save(path, ask=False) and os.path.exists(path) and not win.be_doc.modified)
with open(path) as fh:
    saved = yaml.safe_load(fh)
check("saved file", saved["characteristics"]["device"] == "dsPIC33AK256MC506" and saved["peripherals"]["opamp"]["enabled"] == [1])
check("saved file passes the schema", not hardware.validate_schema(saved), "; ".join(hardware.validate_schema(saved)))
before = win.be_preview.toPlainText()
win.do_be_new("dsPIC33AK128MC106", ask=False)
check("load", win.do_be_load(path, ask=False) and win.be_preview.toPlainText() == before)
check("reference files are not overwritten",
      not win.do_be_save(os.path.join(hardware.BOARDS_DIR, "mclv-48v-300w_dspic33ak128mc106.yaml"), ask=False))
win.do_be_use()
drain()
check("Use in Hardware tab", win.hw_combo.currentData() == os.path.abspath(path), str(win.hw_combo.currentData()))

# layout: every control of every sub tab lies inside its page
win.open_settings_page("Board editor")
win.do_be_load(os.path.join(hardware.BOARDS_DIR, "mclv-48v-300w_dspic33ak512mc510.yaml"), ask=False)
win.be_dlg.resize(1500, 900)
drain(0.5)
shots = os.environ.get("BOARD_SHOTS")
clipped = []
for i in range(win.be_pages.count()):
    win.be_pages.setCurrentIndex(i)
    drain(0.3)
    page = win.be_pages.widget(i)
    for w in page.findChildren(QtWidgets.QWidget):
        if isinstance(w, (QtWidgets.QComboBox, QtWidgets.QLineEdit, QtWidgets.QCheckBox, QtWidgets.QPushButton)) and w.isVisible():
            p = w.parentWidget()
            inside_table = False
            while p is not None and p is not page:
                inside_table |= isinstance(p, (QtWidgets.QTableWidget, QtWidgets.QComboBox))
                p = p.parentWidget()
            if inside_table:
                continue
            r = QtCore.QRect(w.mapTo(page, QtCore.QPoint(0, 0)), w.size())
            parent = w.parentWidget()
            if not page.rect().contains(r) or not parent.rect().contains(w.geometry()) or w.height() < 14:
                clipped.append(f"{win.be_pages.tabText(i)}: {w.property('be_path') or type(w).__name__} {r.getRect()}")
    if shots:
        win.be_dlg.grab().save(os.path.join(shots, f"board_{i}.png"))
size = win.be_dlg.minimumSizeHint()
check("every control visible at 1500 x 900", not clipped, "; ".join(clipped[:6]))
check("window still fits a 1920 x 1080 screen", size.width() <= 1900 and size.height() <= 1000, f"{size.width()} x {size.height()}")
win.be_doc.modified = False
win.close()
print("GUI BOARD EDITOR:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
