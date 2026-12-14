"""Headless GUI test of the pyX2Cscope tab against the simulator: variable list, watch (read / write / formats / trend),
scope (single, continuous, stop), sharing the line with a tuner job, set-up save / restore."""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtCore, QtWidgets
import MC_tuner as g
import x2c_tab
g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")     # keep the user's settings untouched

OUT = sys.argv[1] if len(sys.argv) > 1 else None
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(1600, 1000); win.show()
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


names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
check("pyX2Cscope tab right after the export tab", names[-2:] == ["Parameters / firmware export", "pyX2Cscope"])
win.tabs.setCurrentIndex(names.index("pyX2Cscope"))
check("not connected shown", "not connected" in win.xs_mode.text())

# ---- pure helpers
row = dict(scale=2.0, offset=1.0, fmt="auto", desc=dict(integer=False, enum={}))
check("format scaled", x2c_tab.format_value(1.5, row) == "4")
check("parse scaled -> raw", abs(x2c_tab.parse_value("4", row) - 1.5) < 1e-12)
irow = dict(scale=1.0, offset=0.0, fmt="hex", desc=dict(integer=True, bits=16, enum={"A": 0, "B": 3}, lo=-32768, hi=32767))
check("format hex of a negative int16", x2c_tab.format_value(-1, irow) == "0xFFFF")
irow["fmt"] = "auto"
check("format enum name", x2c_tab.format_value(3, irow) == "B (3)")
check("parse enum name / hex", x2c_tab.parse_value("B", irow) == 3 and x2c_tab.parse_value("0x10", irow) == 16)
try:
    x2c_tab.parse_value("40000", irow); check("range check", False)
except ValueError:
    check("range check", True)

# ---- connect (tuner connection, simulator)
win.connect_btn.click()
check("connected", until(lambda: win.connected, 20))
check("tab uses the tuner connection", until(lambda: isinstance(win._x2c_cur, x2c_tab.SimSession), 5))
check("variable list filled", len(win._x2c_names) > 50)


def tree_rows(parent=QtCore.QModelIndex()):
    """visible (filtered) tree entries below parent: [(text, full name, is variable, children)]"""
    p = win._x2c_proxy
    return [(p.index(r, 0, parent).data(), p.index(r, 0, parent).data(x2c_tab.ROLE_PATH),
             p.index(r, 0, parent).data(x2c_tab.ROLE_VAR), p.rowCount(p.index(r, 0, parent))) for r in range(p.rowCount(parent))]


def find(path):
    p = win._x2c_proxy
    todo = [QtCore.QModelIndex()]
    while todo:
        par = todo.pop()
        for r in range(p.rowCount(par)):
            ix = p.index(r, 0, par)
            if ix.data(x2c_tab.ROLE_PATH) == path:
                return ix
            todo.append(ix)
    return None


top = tree_rows()
check(f"tree: structures compacted to one top entry ({[t[0] for t in top]})", 0 < len(top) < 10 and ("mcf", "mcf", False, top[0][3]) in top)
ix = find("mcf.ctl.piD")
check("structure entry (not a variable, unfoldable)", ix is not None and not ix.data(x2c_tab.ROLE_VAR)
      and {i[0] for i in tree_rows(ix)} >= {"kp", "ki"})
check("folded by default", not win.xs_list.isExpanded(find("mcf")))
win.xs_filter.setText("piD.k")
drain(0.4)
check(f"filter ({win._x2c_nmatch} matches, parents kept)", win._x2c_nmatch == 2 and [t[0] for t in tree_rows()] == ["mcf"]
      and win.xs_list.isExpanded(find("mcf.ctl")))
win.xs_filter.setText("mcf.ctl.pi*.kp")
drain(0.4)
check("wildcard filter", win._x2c_nmatch >= 2)
win.xs_filter.setText("")
drain(0.4)
win.xs_list.selectionModel().select(find("mcf.ctl.piD"), QtCore.QItemSelectionModel.ClearAndSelect | QtCore.QItemSelectionModel.Rows)
check("a selected structure gives its variables", set(win._x2c_selected_names()) >= {g.FW.KP_D, g.FW.KI_D}
      and all(n.startswith("mcf.ctl.piD.") for n in win._x2c_selected_names()))
win.xs_list.selectionModel().clearSelection()

# ---- watch
for n in (g.FW.KP_D, g.FW.STATE, g.FW.VDC, g.FW.I_D):
    win._x2c_add_watch(n)
win._x2c_add_watch(g.FW.KP_D)                              # duplicate ignored
check("watch rows", win.xw_table.rowCount() == 4)
check("values read", until(lambda: all(r.get("got") for r in win._x2c_rows), 5))
vdc_txt = win.xw_table.item(2, x2c_tab.W_VAL).text()
check(f"Vdc shown ({vdc_txt})", abs(float(vdc_txt) - win.backend.read(g.FW.VDC)) < 1e-6)
win.xw_table.item(2, x2c_tab.W_SCALE).setText("1000")      # V -> mV
win.xw_table.item(2, x2c_tab.W_UNIT).setText("mV")
drain(0.6)
check("scale applied", abs(float(win.xw_table.item(2, x2c_tab.W_VAL).text()) - 1000 * win.backend.read(g.FW.VDC)) < 1e-3)
win.xw_table.item(0, x2c_tab.W_SET).setText("0.4321")      # write Kp d
check("write", until(lambda: abs(win.backend.read(g.FW.KP_D) - 0.4321) < 1e-9, 5))
check("written value read back", until(lambda: win.xw_table.item(0, x2c_tab.W_VAL).text() == "0.4321", 5))
win.xw_table.item(3, x2c_tab.W_TREND).setCheckState(QtCore.Qt.Checked)
drain(1.5)
check("trend samples", len(win._x2c_rows[3]["hist"]) >= 3 and 3 in [win._x2c_row_index(k) for k in win._x2c_tcurves])

# ---- scope
win._x2c_add_chan(g.FW.I_D)
win._x2c_add_chan(g.FW.VDC, gain=2.0)
check("channels", win.xc_table.rowCount() == 2 and win.xc_trig.count() == 3)
win.xc_single_btn.click()
check("single capture", until(lambda: win._x2c_scope == "idle" and win._x2c_last is not None, 10))
t, data = win._x2c_last
check(f"capture data ({len(t)} samples)", len(t) > 100 and set(data) == {g.FW.I_D, g.FW.VDC})
vdc_curve = win._x2c_curves[g.FW.VDC].getData()[1]
check("channel gain on the curve", abs(vdc_curve.mean() - 2 * data[g.FW.VDC].mean()) < 1e-6)
check("sample time shown", win.xc_sample.text().startswith("50 us") and "record" in win.xc_sample.text())
win.xc_factor.setValue(4)
check("single capture, sample time factor 4", until(lambda: win._x2c_scope == "idle", 1) and (win.xc_single_btn.click() or True)
      and until(lambda: win._x2c_scope == "idle" and win._x2c_last[0] is not t, 10))
t4 = win._x2c_last[0]
check(f"time axis follows the factor ({(t4[1] - t4[0]) * 1e6:.4g} us)", abs((t4[1] - t4[0]) - 200e-6) < 1e-12
      and win._x2c_armed_factor == 4 and win.xc_sample.text().startswith("200 us"))
win.xc_factor.setValue(1)
win.xc_cursor_chk.setChecked(True)
drain(0.1)
check("cursor read-out", "dt" in win.xc_cursor_lbl.text())
win.xc_trig.setCurrentIndex(1); win.xc_pre.setValue(25)
win.xc_run_btn.click()
t0 = time.time(); last = win._x2c_last; seen = 0
while time.time() - t0 < 6 and seen < 3:
    drain(0.05)
    if win._x2c_last is not last:
        last = win._x2c_last; seen += 1
check(f"continuous captures ({seen})", seen >= 3)
check("pre-trigger on the time axis", win._x2c_last[0][0] < 0)

# a tuner job while the scope runs: the tab pauses, the job gets the line
win.tabs.setCurrentWidget(win.tune_tabs)
win.read_btn.click()
check("tuner job ran (gains read)", until(lambda: win.job is not None and not win.job.isRunning(), 10)
      and abs(win.kp["d"].value() - 0.4321) < 1e-3)
seen = 0; last = win._x2c_last; t0 = time.time()
while time.time() - t0 < 6 and seen < 2:
    drain(0.05)
    if win._x2c_last is not last:
        last = win._x2c_last; seen += 1
check("scope continues after the tuner job", seen >= 2)
win.xc_stop_btn.click()
drain(0.8)
check("stopped", win._x2c_scope == "idle")

# ---- set-up kept in the settings
win._save_settings()
win2 = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
check("set-up restored", [r["name"] for r in win2._x2c_rows] == [r["name"] for r in win._x2c_rows]
      and win2._x2c_rows[2]["scale"] == 1000.0 and win2._x2c_rows[2]["unit"] == "mV"
      and [c["name"] for c in win2._x2c_chans] == [g.FW.I_D, g.FW.VDC] and win2._x2c_chans[1]["gain"] == 2.0
      and win2.xc_trig.currentText() == g.FW.I_D and win2.xc_pre.value() == 25)
win2._x2c_shutdown(); win2.deleteLater()

win.tabs.setCurrentIndex(names.index("pyX2Cscope"))
drain(0.5)
if OUT:
    win.grab().save(OUT)
win.connect_btn.click()
check("disconnected", until(lambda: not win.connected, 10))
check("tab follows the disconnect", until(lambda: win._x2c_cur is None, 3))
win.close()
print("RESULT:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
