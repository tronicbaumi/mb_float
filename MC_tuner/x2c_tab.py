"""
x2c_tab.py -- GUI tab "pyX2Cscope": generic watch and scope view of any firmware variable over X2Cscope

Mixin of MC_tuner.MainWindow (uses its connection bar, the backend, the job / poll threads and the log).
  * Connection: the connection bar's.  Connect identifies the firmware on the chip by the code CRC of its image and loads
    its ELF: with the tuner harness (mb_float.X) the tab shares the tuner connection; a firmware without it (a generated
    project) is connected for this tab only (the tuner tabs stay off).
  * Variables: every variable of the ELF (or the SFRs of the device), filter by text or wildcards (* ?).
  * Watch: read / write any variable, live refresh, per row scale / offset / unit / number format, trend plot.
  * Scope: up to 8 channels, trigger (source, edge, level, pre-trigger, auto / normal), sample time factor,
    single / continuous capture, two cursors, CSV / PNG export.
  * The set-up (watch list, scope channels, trigger) is kept in the settings and can be saved / loaded as JSON.

The serial line has one user at a time: this tab talks to the board only while no tuner operation, status poll or
firmware update runs (all of them wait for the current transfer of this tab).  Writes from here bypass the tuner's
safety limits (SafetyLimits) - they go to the variable as typed.
"""
from __future__ import annotations

import collections
import csv
import json
import os
import re
import time
from typing import Dict, List, Optional

import numpy as np
from PyQt5 import QtCore, QtGui, QtWidgets
import pyqtgraph as pg

import mc_tuner_core as core

MAX_CHANNELS = 8
COLORS = [(90, 170, 255), (255, 120, 70), (120, 220, 120), (240, 200, 80), (200, 120, 240), (80, 220, 220),
          (240, 110, 170), (200, 200, 200)]
FORMATS = ("auto", "dec", "hex", "bin")
WATCH_COLS = ("Name (live)", "Type", "Value", "Unit", "Scale", "Offset", "Format", "Set value", "Trend")
W_NAME, W_TYPE, W_VAL, W_UNIT, W_SCALE, W_OFS, W_FMT, W_SET, W_TREND = range(9)
CH_COLS = ("On", "Channel", "Gain", "Offset", "Color")
ZWSP = "\u200b"                                          # zero-width space: a line break point in a word-wrapped label
C_ON, C_NAME, C_GAIN, C_OFS, C_COLOR = range(5)


# ---------------------------------------------------------------------------------------------------------- sessions
class X2cSession:
    """Generic access to the target through a pyX2Cscope X2CScope object (shared with the tuner or own)."""
    kind = "x2c"

    def __init__(self, x2c, elf: str, backend=None, own=False):
        self.x2c, self.elf, self.backend, self.own = x2c, elf, backend, own
        self._vars: Dict[tuple, object] = {}
        self._armed: Optional[tuple] = None

    def variables(self) -> List[str]:
        return sorted(self.x2c.list_variables())

    def sfrs(self) -> List[str]:
        try:
            return sorted(self.x2c.list_sfr())
        except Exception:                                                     # noqa: BLE001
            return []

    def _var(self, name: str, sfr: bool = False):
        key = (name, bool(sfr))
        v = self._vars.get(key)
        if v is None:
            v = self.x2c.get_variable(name, sfr=bool(sfr))
            if v is None:
                raise KeyError(f"'{name}' not found in the ELF")
            self._vars[key] = v
        return v

    def describe(self, name: str, sfr: bool) -> dict:
        v = self._var(name, sfr)
        i = v.info
        try:
            lo, hi = v._get_min_max_values()
        except Exception:                                                     # noqa: BLE001
            lo, hi = None, None
        t = str(i.type) + (f"[{i.array_size}]" if i.array_size else "") + (f" :{i.bit_size}" if i.bit_size else "")
        enum = dict(i.valid_values or {})
        return dict(type=t, integer=bool(v.is_integer()), signed=bool(v.is_signed()), array=int(i.array_size or 0),
                    bits=int(i.bit_size or v.get_width() * 8), enum=enum, lo=lo, hi=hi, address=int(i.address))

    def read(self, name: str, sfr: bool):
        return self._var(name, sfr).get_value()

    def write(self, name: str, sfr: bool, value):
        self._var(name, sfr).set_value(value)

    def scope_arm(self, chans: List[tuple], trig: Optional[dict], factor: int):
        from pyx2cscope.x2cscope import TriggerConfig
        x = self.x2c
        x.clear_all_scope_channel()
        x.clear_trigger()
        vs = [self._var(n, s) for n, s in chans]
        for v in vs:
            if x.add_scope_channel(v) < 0:
                raise RuntimeError("too many scope channels")
        x.set_sample_time(int(factor))
        sd = x.lnet.load_parameters()
        nbuf = max(int(sd.data_array_size // x.scope_setup.get_dataset_size()), 1)
        pre = 0
        if trig:
            pre = min(int(round(trig["pre_pct"] / 100.0 * (nbuf - 1))), nbuf - 2)
            tc = TriggerConfig(self._var(trig["name"], trig["sfr"]))
            tc.trigger_level = trig["level"]
            tc.trigger_delay = pre
            tc.trigger_edge = 1 if trig["rising"] else 0
            tc.trigger_mode = 1                               # the target only knows "triggered"; Auto is done by the tab
            x.set_scope_trigger(tc)
        x.request_scope_data()
        # the target reports its 0-based sample time factor: make sure the requested one is in use
        used = int(x.lnet.load_parameters().sample_time_factor) + 1
        if used != int(factor):
            raise RuntimeError(f"the target samples with sample time factor {used}, requested {int(factor)}")
        self._armed = ([(n, v.info.name) for (n, _), v in zip(chans, vs)], pre)
        return nbuf, pre, used

    def scope_ready(self) -> bool:
        return bool(self.x2c.is_scope_data_ready())

    def scope_fetch(self) -> tuple:
        names, pre = self._armed
        raw = self.x2c.get_scope_channel_data()
        data = {n: np.asarray(raw.get(key, []), float) for n, key in names}
        n = min((len(a) for a in data.values()), default=0)
        return {k: a[:n] for k, a in data.items()}, pre

    def device_text(self) -> str:
        try:
            d = self.x2c.get_device_info()
            pid = d.get("processor_id")
            pid = f"0x{pid:04X}" if isinstance(pid, int) else str(pid)
            return f"processor {pid}, {d.get('uc_width', '')}, app version {d.get('AppVer', '')}"
        except Exception as exc:                                              # noqa: BLE001
            return f"(device info not available: {exc})"

    def close(self):
        if self.own and self.backend is not None:
            self.backend.disconnect()


class SimSession:
    """The simulator's variables (offline GUI test): read / write by name, the scope samples the values over time."""
    kind = "sim"

    def __init__(self, backend):
        self.be = backend
        self.elf = "(simulator)"
        self._armed = None

    def variables(self):
        return sorted(str(k) for k in self.be.v)

    def sfrs(self):
        return []

    def describe(self, name, sfr):
        val = self.be.read(name)
        integer = isinstance(val, (int, np.integer)) and not isinstance(val, bool)
        return dict(type="int (sim)" if integer else "float (sim)", integer=integer, signed=True, array=0, bits=32, enum={},
                    lo=None, hi=None, address=0)

    def read(self, name, sfr):
        return self.be.read(name)

    def write(self, name, sfr, value):
        self.be.write(name, value)

    def scope_arm(self, chans, trig, factor):
        nbuf = int(4900 // (4 * len(chans) + 2))
        pre = int(round(trig["pre_pct"] / 100.0 * (nbuf - 1))) if trig else 0
        self._armed = ([n for n, _ in chans], pre, nbuf, time.time() + min(nbuf * factor * core.TS, 2.0))
        return nbuf, pre, int(factor)

    def scope_ready(self):
        return time.time() >= self._armed[3]

    def scope_fetch(self):
        names, pre, nbuf, _ = self._armed
        out = {}
        for n in names:
            vals = []
            for _ in range(nbuf):
                try:
                    vals.append(float(self.be.read(n)))
                except Exception:                                             # noqa: BLE001
                    vals.append(np.nan)
            out[n] = np.asarray(vals)
        return out, pre

    def device_text(self):
        return "simulator (no hardware)"

    def close(self):
        pass


class _X2cJob(QtCore.QThread):
    done = QtCore.pyqtSignal(bool, str, object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(True, "", self.fn())
        except Exception as exc:                                              # noqa: BLE001
            self.done.emit(False, f"{type(exc).__name__}: {exc}", None)


# ------------------------------------------------------------------------------------------------------------ helpers
def _num(v) -> str:
    if isinstance(v, (int, np.integer)) and not isinstance(v, bool):
        return str(int(v))
    try:
        return f"{float(v):.6g}"
    except (TypeError, ValueError):
        return str(v)


def format_value(val, row: dict) -> str:
    """text of a watch value: enum name, hex / bin of the raw integer, or the scaled number"""
    if val is None:
        return "no reply"
    if isinstance(val, Exception):
        return f"error: {val}"
    if isinstance(val, (list, tuple)):
        body = ", ".join(_num(v) for v in val[:8])
        return f"[{body}{', ...' if len(val) > 8 else ''}]  ({len(val)})"
    d = row.get("desc") or {}
    fmt = row.get("fmt", "auto")
    if d.get("integer") and fmt in ("hex", "bin"):
        bits = int(d.get("bits", 32))
        iv = int(val)
        if iv < 0:
            iv &= (1 << bits) - 1
        return f"0x{iv:0{(bits + 3) // 4}X}" if fmt == "hex" else f"0b{iv:0{bits}b}"
    enum = d.get("enum") or {}
    if enum and fmt == "auto":
        inv = {v: k for k, v in enum.items()}
        if int(val) in inv:
            return f"{inv[int(val)]} ({int(val)})"
    scale, ofs = row.get("scale", 1.0), row.get("offset", 0.0)
    if scale == 1.0 and ofs == 0.0:
        return _num(val)
    return f"{float(val) * scale + ofs:.6g}"


def parse_value(text: str, row: dict):
    """raw value to write for the text typed in 'Set value' (scaled units; enum names and 0x / 0b raw integers too)"""
    t = text.strip()
    d = row.get("desc") or {}
    if not t:
        raise ValueError("empty")
    if d.get("array"):
        raise ValueError("arrays: watch and write the single elements (name[i])")
    enum = d.get("enum") or {}
    if t in enum:
        return enum[t]
    tl = t.lower().lstrip("+-")
    if tl.startswith(("0x", "0b", "0o")):
        return int(t, 0)
    scale, ofs = row.get("scale", 1.0), row.get("offset", 0.0)
    if scale == 0:
        raise ValueError("scale is 0")
    raw = (float(t) - ofs) / scale
    if d.get("integer"):
        raw = int(round(raw))
    lo, hi = d.get("lo"), d.get("hi")
    if lo is not None and hi is not None and not (lo <= raw <= hi):
        raise ValueError(f"{raw} outside the range of the type [{lo}, {hi}]")
    return raw


ROLE_PATH = QtCore.Qt.UserRole + 1                     # full variable name of a tree entry
ROLE_VAR = QtCore.Qt.UserRole + 2                      # the entry is a variable (not only a structure / array)
_TOKEN = re.compile(r"\[[^\]]*\]|[^.\[\]]+")


def _split_name(name: str) -> List[str]:
    """'mcf.motor.meas.vdc[0]' -> ['mcf', 'motor', 'meas', 'vdc', '[0]']"""
    return _TOKEN.findall(name) or [name]


def _tree_tokens(names: List[str]) -> Dict[str, List[str]]:
    """tree path of every name: split at '.' and '[i]', but an index of an array that has only that one element (pyX2Cscope
    names arrays of structures 'mcf.motor.hall.theta[0]') stays on the variable: 'theta[0]' instead of 'theta' -> '[0]'"""
    count: Dict[str, int] = {}
    toks = {n: _split_name(n) for n in names}
    for n, t in toks.items():
        if len(t) >= 2 and t[-1].startswith("["):
            base = n[:len(n) - len(t[-1])]
            count[base] = count.get(base, 0) + 1
    for n, t in toks.items():
        if len(t) >= 2 and t[-1].startswith("[") and not t[-2].startswith("[") and count.get(n[:len(n) - len(t[-1])]) == 1:
            toks[n] = t[:-2] + [t[-2] + t[-1]]
    return toks


def _display(name: str, names) -> str:
    """name shown in the tab: without the '[0]' of a one-element array (pyX2Cscope: 'mcf.motor.meas.vdc[0]' -> '...vdc')"""
    if name.endswith("[0]") and (name[:-3] + "[1]") not in names:
        return name[:-3]
    return name


def _natkey(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


class _TreeFilter(QtCore.QSortFilterProxyModel):
    """shows the entries whose full name is in `accept` (None: all)"""

    def __init__(self):
        super().__init__()
        self.accept = None

    def set_accept(self, accept):
        self.accept = accept
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if self.accept is None:
            return True
        idx = self.sourceModel().index(row, 0, parent)
        return idx.data(ROLE_PATH) in self.accept


# -------------------------------------------------------------------------------------------------------------- mixin
class X2cTabMixin:
    # ------------------------------------------------------------------------------------------------------------- UI
    def _build_x2c_page(self):
        page = QtWidgets.QWidget()
        self._x2c_page = page
        self.tabs.addTab(page, "pyX2Cscope")
        root = QtWidgets.QHBoxLayout(page)
        col = self._one_column(root, 540)                     # wider than the tuner tabs: ELF path / device text readable
        self._x2c_job: Optional[_X2cJob] = None
        self._x2c_own: Optional[X2cSession] = None            # Connect found firmware without tuner harness: this tab only
        self._x2c_shared = None                               # session on the tuner's backend
        self._x2c_shared_be = None
        self._x2c_cur = None                                  # session the variable list / rows belong to
        self._x2c_rows: List[dict] = []
        self._x2c_chans: List[dict] = []
        self._x2c_writes: List[tuple] = []
        self._x2c_read_once = False
        self._x2c_next_watch = 0.0
        self._x2c_poll_pending = False
        self._x2c_scope = "idle"                              # idle / arm / wait
        self._x2c_scope_cont = False
        self._x2c_scope_token = 0
        self._x2c_next_scope = 0.0
        self._x2c_armed_job = None
        self._x2c_last = None                                 # last capture: (t, {name: raw array})
        self._x2c_trend_t0 = time.time()
        self._x2c_list_job = None

        # ---- connection
        g = QtWidgets.QGroupBox("Connection")
        gl = QtWidgets.QGridLayout(g)
        self.xs_mode = QtWidgets.QLabel("")
        self.xs_mode.setWordWrap(True)
        self.xs_elf = QtWidgets.QLabel("")
        self.xs_elf.setWordWrap(True)
        self.xs_elf.setStyleSheet("font-size:11px")
        self.xs_elf.setToolTip("Connect (connection bar) identifies the firmware on the chip by the code CRC of its image and "
                               "loads its ELF: the harness (mb_float.X) or a generated project")
        self.xs_list_btn = QtWidgets.QPushButton("Load variables from ELF")
        self.xs_list_btn.setToolTip("reads the variable list from the ELF without a connection (browsing only)")
        self.xs_list_btn.clicked.connect(self._x2c_load_elf_list)
        self.xs_dev = QtWidgets.QLabel("")
        self.xs_dev.setWordWrap(True)
        self.xs_dev.setStyleSheet("color:#9ab;font-size:11px")
        self.xs_mode.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.xs_elf.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.xs_dev.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        gl.addWidget(self.xs_mode, 0, 0, 1, 2)
        gl.addWidget(self.xs_elf, 1, 0, 1, 2)                 # full width: the path is long
        gl.addWidget(self.xs_dev, 2, 0)
        gl.addWidget(self.xs_list_btn, 2, 1, QtCore.Qt.AlignTop)
        gl.setColumnStretch(0, 1)
        col.addWidget(g)

        # ---- variable browser
        g = QtWidgets.QGroupBox("Variables")
        gl = QtWidgets.QVBoxLayout(g)
        row = QtWidgets.QHBoxLayout()
        self.xs_filter = QtWidgets.QLineEdit()
        self.xs_filter.setPlaceholderText("filter, e.g. idq  or  mcf.*.kp*")
        self.xs_filter.setClearButtonEnabled(True)
        self.xs_filter.textChanged.connect(lambda *_: self._x2c_filter_timer.start())
        self.xs_sfr = QtWidgets.QCheckBox("SFRs")
        self.xs_sfr.setToolTip("list the special function registers of the device instead of the firmware variables")
        self.xs_sfr.toggled.connect(lambda *_: self._x2c_fill_list())
        row.addWidget(self.xs_filter, 1)
        row.addWidget(self.xs_sfr)
        gl.addLayout(row)
        self._x2c_model = QtGui.QStandardItemModel()
        self._x2c_proxy = _TreeFilter()
        self._x2c_proxy.setSourceModel(self._x2c_model)
        self._x2c_names: List[str] = []                       # variables (or SFRs) of the list shown
        self._x2c_nmatch = 0
        self.xs_list = QtWidgets.QTreeView()
        self.xs_list.setModel(self._x2c_proxy)
        self.xs_list.setHeaderHidden(True)
        self.xs_list.setUniformRowHeights(True)
        self.xs_list.setIndentation(14)
        self.xs_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.xs_list.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._x2c_tree_style = QtWidgets.QStyleFactory.create("Windows")    # +/- boxes in front of structures / arrays
        if self._x2c_tree_style is not None:
            self.xs_list.setStyle(self._x2c_tree_style)
        self.xs_list.setToolTip("structures and arrays are one entry: + unfolds them. Double click a variable: watch; "
                                "Add to watch / scope with a structure or array selected adds the variables in it")
        self.xs_list.doubleClicked.connect(self._x2c_tree_double)
        gl.addWidget(self.xs_list, 1)
        self._x2c_filter_timer = QtCore.QTimer(self)
        self._x2c_filter_timer.setSingleShot(True)
        self._x2c_filter_timer.setInterval(150)
        self._x2c_filter_timer.timeout.connect(self._x2c_filter)
        self.xs_count = QtWidgets.QLabel("no variable list - connect or load the ELF")
        self.xs_count.setStyleSheet("color:#9ab;font-size:11px")
        gl.addWidget(self.xs_count)
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Add to watch")
        b.setToolTip("adds the selected variables to the watch list (or double click)")
        b.clicked.connect(lambda: self._x2c_add_selected("watch"))
        row.addWidget(b)
        b = QtWidgets.QPushButton("Add to scope")
        b.setToolTip(f"adds the selected variables as scope channels (max. {MAX_CHANNELS})")
        b.clicked.connect(lambda: self._x2c_add_selected("scope"))
        row.addWidget(b)
        gl.addLayout(row)
        col.addWidget(g, 1)

        # ---- configuration
        g = QtWidgets.QGroupBox("Set-up")
        gl = QtWidgets.QHBoxLayout(g)
        b = QtWidgets.QPushButton("Save...")
        b.setToolTip("saves the watch list, the scope channels and the trigger as JSON")
        b.clicked.connect(self._x2c_save_cfg)
        gl.addWidget(b)
        b = QtWidgets.QPushButton("Load...")
        b.clicked.connect(self._x2c_load_cfg)
        gl.addWidget(b)
        gl.addStretch(1)
        note = QtWidgets.QLabel("writes bypass the tuner's safety limits")
        note.setStyleSheet("color:#e9a;font-size:11px")
        gl.addWidget(note)
        col.addWidget(g)

        # ---- right side: watch above, scope below
        split = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        root.addWidget(split, 1)

        g = QtWidgets.QGroupBox("Watch")
        gl = QtWidgets.QVBoxLayout(g)
        row = QtWidgets.QHBoxLayout()
        self.xw_live = QtWidgets.QCheckBox("Live refresh every")
        self.xw_live.setChecked(True)
        self.xw_live.setToolTip("reads the rows with a tick in 'Name (live)' periodically")
        self.xw_interval = QtWidgets.QSpinBox()
        self.xw_interval.setRange(50, 10000)
        self.xw_interval.setSingleStep(50)
        self.xw_interval.setValue(250)
        self.xw_interval.setSuffix(" ms")
        b_read = QtWidgets.QPushButton("Read all")
        b_read.setToolTip("reads every row once")
        b_read.clicked.connect(self._x2c_read_all)
        b_rm = QtWidgets.QPushButton("Remove")
        b_rm.clicked.connect(self._x2c_remove_watch)
        b_clr = QtWidgets.QPushButton("Clear")
        b_clr.clicked.connect(lambda: self._x2c_remove_watch(all_rows=True))
        b_up = QtWidgets.QPushButton("Up")
        b_up.clicked.connect(lambda: self._x2c_move_watch(-1))
        b_dn = QtWidgets.QPushButton("Down")
        b_dn.clicked.connect(lambda: self._x2c_move_watch(1))
        b_sc = QtWidgets.QPushButton("To scope")
        b_sc.setToolTip("adds the selected watch rows as scope channels")
        b_sc.clicked.connect(self._x2c_watch_to_scope)
        for w in (self.xw_live, self.xw_interval):
            row.addWidget(w)
        row.addStretch(1)
        for w in (b_read, b_up, b_dn, b_sc, b_rm, b_clr):
            row.addWidget(w)
        gl.addLayout(row)
        self.xw_table = QtWidgets.QTableWidget(0, len(WATCH_COLS))
        self.xw_table.setHorizontalHeaderLabels(WATCH_COLS)
        self.xw_table.verticalHeader().setVisible(False)
        self.xw_table.verticalHeader().setDefaultSectionSize(22)
        self.xw_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        hh = self.xw_table.horizontalHeader()
        hh.setSectionResizeMode(W_NAME, QtWidgets.QHeaderView.Stretch)
        for c, w in ((W_TYPE, 120), (W_VAL, 150), (W_UNIT, 50), (W_SCALE, 70), (W_OFS, 60), (W_FMT, 66), (W_SET, 100),
                     (W_TREND, 46)):
            self.xw_table.setColumnWidth(c, w)
        self.xw_table.setToolTip("tick the name: live refresh; type into 'Set value' + Enter: write (scaled units; enum names, "
                                 "0x.. / 0b.. raw integers); tick 'Trend': plot over time")
        self.xw_table.itemChanged.connect(self._x2c_watch_edited)
        gl.addWidget(self.xw_table, 1)
        split.addWidget(g)

        g = QtWidgets.QGroupBox("Scope")
        sl = QtWidgets.QHBoxLayout(g)
        ctl = QtWidgets.QWidget()
        ctl.setFixedWidth(330)
        cl = QtWidgets.QVBoxLayout(ctl)
        cl.setContentsMargins(0, 0, 0, 0)
        row = QtWidgets.QHBoxLayout()
        self.xc_run_btn = QtWidgets.QPushButton("Run")
        self.xc_run_btn.setToolTip("captures continuously (re-arms after every capture)")
        self.xc_run_btn.setStyleSheet("background:#2a7a3a;color:white;font-weight:bold")
        self.xc_run_btn.clicked.connect(lambda: self._x2c_scope_start(True))
        self.xc_single_btn = QtWidgets.QPushButton("Single")
        self.xc_single_btn.clicked.connect(lambda: self._x2c_scope_start(False))
        self.xc_stop_btn = QtWidgets.QPushButton("Stop")
        self.xc_stop_btn.clicked.connect(self._x2c_scope_stop)
        for w in (self.xc_run_btn, self.xc_single_btn, self.xc_stop_btn):
            row.addWidget(w)
        cl.addLayout(row)

        tg = QtWidgets.QGroupBox("Sampling and trigger")
        tl = QtWidgets.QGridLayout(tg)
        self.xc_factor = QtWidgets.QSpinBox()
        self.xc_factor.setRange(1, 65536)                 # 16-bit 0-based factor in the X2Cscope protocol
        self.xc_factor.setValue(1)
        self.xc_factor.setToolTip("sample time factor of the X2Cscope scope: 1 = a sample at every X2Cscope update call "
                                  "(control ISR), 2 = every 2nd call, ...\nsample time = factor x update period; longer "
                                  "records at lower resolution (the buffer holds a fixed number of samples)")
        self.xc_ts = QtWidgets.QDoubleSpinBox()
        self.xc_ts.setRange(0.1, 100000)
        self.xc_ts.setDecimals(2)
        self.xc_ts.setValue(core.TS * 1e6)
        self.xc_ts.setSuffix(" us")
        self.xc_ts.setToolTip("period of the X2Cscope update call in the firmware (control ISR, 20 kHz = 50 us)")
        self.xc_sample = QtWidgets.QLabel("")
        self.xc_sample.setStyleSheet("color:#9ab")
        self.xc_sample.setToolTip("resulting sample time; record length = samples per channel x sample time "
                                  "(samples per channel known after the first capture with these channels)")
        self.xc_factor.valueChanged.connect(self._x2c_sample_text)
        self.xc_ts.valueChanged.connect(self._x2c_sample_text)
        self.xc_trig = QtWidgets.QComboBox()
        self.xc_trig.addItem("(none - free running)")
        self.xc_mode = QtWidgets.QComboBox()
        self.xc_mode.addItems(["Auto", "Normal"])
        self.xc_mode.setToolTip("Auto: without trigger event within the time-out, one free-running capture is taken; "
                                "Normal: waits for the trigger event")
        self.xc_edge = QtWidgets.QComboBox()
        self.xc_edge.addItems(["Rising", "Falling"])
        self.xc_level = QtWidgets.QDoubleSpinBox()
        self.xc_level.setRange(-1e9, 1e9)
        self.xc_level.setDecimals(4)
        self.xc_level.setToolTip("trigger level in raw units of the trigger variable (gain / offset of the channel not applied)")
        self.xc_pre = QtWidgets.QSpinBox()
        self.xc_pre.setRange(0, 100)
        self.xc_pre.setValue(20)
        self.xc_pre.setSuffix(" %")
        self.xc_pre.setToolTip("part of the record before the trigger event")
        self.xc_factor.setFixedWidth(76)
        fw = QtWidgets.QWidget()
        fl = QtWidgets.QHBoxLayout(fw)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.xc_factor)
        fl.addWidget(self.xc_sample, 1)
        self.xc_sample.setWordWrap(True)
        self.xc_sample.setStyleSheet("color:#9ab;font-size:11px")
        for r, (lab, w) in enumerate((("Sample time factor", fw), ("Update period", self.xc_ts), ("Trigger", self.xc_trig),
                                      ("Mode", self.xc_mode), ("Edge", self.xc_edge), ("Level", self.xc_level),
                                      ("Pre-trigger", self.xc_pre))):
            tl.addWidget(QtWidgets.QLabel(lab), r, 0)
            tl.addWidget(w, r, 1)
        cl.addWidget(tg)
        self._x2c_nbuf = {}                                   # channel set -> samples per channel (from the target)
        self._x2c_sample_text()

        self.xc_table = QtWidgets.QTableWidget(0, len(CH_COLS))
        self.xc_table.setHorizontalHeaderLabels(CH_COLS)
        self.xc_table.verticalHeader().setVisible(False)
        self.xc_table.verticalHeader().setDefaultSectionSize(22)
        self.xc_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.xc_table.horizontalHeader().setSectionResizeMode(C_NAME, QtWidgets.QHeaderView.Stretch)
        for c, w in ((C_ON, 32), (C_GAIN, 56), (C_OFS, 52), (C_COLOR, 44)):
            self.xc_table.setColumnWidth(c, w)
        self.xc_table.setToolTip("On: shown in the plot (all channels are captured); gain / offset: display scaling; "
                                 "double click the color to change it")
        self.xc_table.itemChanged.connect(self._x2c_chan_edited)
        self.xc_table.cellDoubleClicked.connect(self._x2c_chan_color)
        cl.addWidget(self.xc_table, 1)
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Remove")
        b.clicked.connect(self._x2c_remove_chan)
        row.addWidget(b)
        b = QtWidgets.QPushButton("Clear")
        b.clicked.connect(lambda: self._x2c_remove_chan(all_rows=True))
        row.addWidget(b)
        b = QtWidgets.QPushButton("CSV...")
        b.setToolTip("exports the last capture (scaled values)")
        b.clicked.connect(self._x2c_export_csv)
        row.addWidget(b)
        b = QtWidgets.QPushButton("PNG...")
        b.clicked.connect(self._x2c_export_png)
        row.addWidget(b)
        cl.addLayout(row)
        sl.addWidget(ctl)

        self.xc_plot_tabs = QtWidgets.QTabWidget()
        w = QtWidgets.QWidget()
        pl = QtWidgets.QVBoxLayout(w)
        pl.setContentsMargins(0, 0, 0, 0)
        self.xc_plot = pg.PlotWidget()
        self.xc_plot.addLegend(offset=(10, 10))
        self.xc_plot.showGrid(x=True, y=True, alpha=0.25)
        self.xc_plot.setLabel("bottom", "time", units="ms")
        self.xc_plot.setMinimumHeight(160)
        self._x2c_trig_line = pg.InfiniteLine(0, angle=90, pen=pg.mkPen((120, 120, 120), style=QtCore.Qt.DashLine))
        self.xc_plot.addItem(self._x2c_trig_line)
        self._x2c_cursors = []
        for i, c in enumerate(((255, 255, 120), (120, 255, 255))):
            ln = pg.InfiniteLine(0, angle=90, movable=True, pen=pg.mkPen(c, width=1),
                                 label="AB"[i], labelOpts=dict(position=0.95, color=c))
            ln.setVisible(False)
            ln.sigPositionChanged.connect(self._x2c_cursor_text)
            self.xc_plot.addItem(ln)
            self._x2c_cursors.append(ln)
        self._x2c_curves: Dict[str, pg.PlotDataItem] = {}
        pl.addWidget(self.xc_plot, 1)
        row = QtWidgets.QHBoxLayout()
        self.xc_cursor_chk = QtWidgets.QCheckBox("Cursors")
        self.xc_cursor_chk.toggled.connect(self._x2c_cursor_toggle)
        row.addWidget(self.xc_cursor_chk)
        self.xc_cursor_lbl = QtWidgets.QLabel("")
        self.xc_cursor_lbl.setStyleSheet("font-family:Consolas,monospace;font-size:11px")
        self.xc_cursor_lbl.setWordWrap(True)
        row.addWidget(self.xc_cursor_lbl, 1)
        pl.addLayout(row)
        self.xc_plot_tabs.addTab(w, "Scope")

        w = QtWidgets.QWidget()
        pl = QtWidgets.QVBoxLayout(w)
        pl.setContentsMargins(0, 0, 0, 0)
        self.xt_plot = pg.PlotWidget()
        self.xt_plot.addLegend(offset=(10, 10))
        self.xt_plot.showGrid(x=True, y=True, alpha=0.25)
        self.xt_plot.setLabel("bottom", "time", units="s")
        self._x2c_tcurves: Dict[int, pg.PlotDataItem] = {}
        pl.addWidget(self.xt_plot, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Window"))
        self.xt_window = QtWidgets.QDoubleSpinBox()
        self.xt_window.setRange(1, 3600)
        self.xt_window.setValue(30)
        self.xt_window.setSuffix(" s")
        row.addWidget(self.xt_window)
        b = QtWidgets.QPushButton("Clear trend")
        b.clicked.connect(self._x2c_trend_clear)
        row.addWidget(b)
        lab = QtWidgets.QLabel("values of the watch rows with 'Trend' ticked, sampled at the live refresh rate")
        lab.setStyleSheet("color:#9ab;font-size:11px")
        lab.setWordWrap(True)
        row.addWidget(lab, 1)
        pl.addLayout(row)
        self.xc_plot_tabs.addTab(w, "Watch trend")
        sl.addWidget(self.xc_plot_tabs, 1)
        split.addWidget(g)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        split.setChildrenCollapsible(False)
        split.setSizes([320, 480])
        self.xw_table.setMinimumHeight(110)
        for w in page.findChildren((QtWidgets.QPushButton, QtWidgets.QCheckBox)):
            need = w.fontMetrics().horizontalAdvance(w.text()) + (30 if isinstance(w, QtWidgets.QPushButton) else 28)
            if w.maximumWidth() < need:
                w.setFixedWidth(need)
            else:
                w.setMinimumWidth(need)

        self._x2c_timer = QtCore.QTimer(self)
        self._x2c_timer.setInterval(50)
        self._x2c_timer.timeout.connect(self._x2c_tick)
        self._x2c_timer.start()
        self._x2c_update_conn()

    # ---------------------------------------------------------------------------------------------- connection / line
    def _x2c_jobs_busy(self) -> bool:
        """another user of the serial line is active (tuner job, status poll, firmware update / export programming)"""
        for name in ("poll_job", "_boot_job", "_export_job"):
            j = getattr(self, name, None)
            if j is not None and j.isRunning():
                return True
        if self._x2c_own is None:                             # shared: every tuner job owns the line
            j = getattr(self, "job", None)
            if j is not None and j.isRunning():
                return True
        return False

    def _x2c_wait(self, ms: int = 4000):
        """called before any other user takes the serial line: let the current transfer of this tab finish"""
        j = getattr(self, "_x2c_job", None)
        if j is not None and j.isRunning():
            j.wait(ms)

    def _x2c_close_own(self) -> bool:
        """closes the connection to a firmware without tuner harness (Disconnect, or the port is needed elsewhere);
        True when one was open"""
        if getattr(self, "_x2c_own", None) is None:
            return False
        self._x2c_wait()
        sess, self._x2c_own = self._x2c_own, None
        try:
            sess.close()
        except Exception:                                                     # noqa: BLE001
            pass
        self.append_log(f"disconnected ({os.path.basename(sess.elf)})")
        self.connect_btn.setText("Connect")
        self.status_label.setText("not connected")
        self.status_label.setStyleSheet("font-weight:bold")
        self._x2c_update_conn()
        return True

    def _x2c_attach_monitor(self, be, elf: str):
        """Connect found a firmware without the tuner's test harness (e.g. a generated project) and loaded its ELF:
        the connection serves the pyX2Cscope tab only (the tuner tabs stay disabled)"""
        self._x2c_own = X2cSession(be.x2c, elf, be, own=True)
        self.connect_btn.setText("Disconnect")
        name = os.path.splitext(os.path.basename(elf))[0]
        self.status_label.setText(f"connected to {name} - no tuner harness: pyX2Cscope tab only")
        self.status_label.setStyleSheet("font-weight:bold;color:#da5")
        self.append_log(f"connected to {name} ({elf}): firmware without the tuner's test harness - the tuning tabs are off, "
                        "use the pyX2Cscope tab")
        self._x2c_update_conn()
        self.tabs.setCurrentIndex(self.tabs.indexOf(self._x2c_page))

    def _x2c_shutdown(self):
        if hasattr(self, "_x2c_timer"):
            self._x2c_timer.stop()
        self._x2c_wait()
        self._x2c_close_own()

    def _x2c_session(self):
        if self._x2c_own is not None:
            return self._x2c_own
        be = self.backend if getattr(self, "connected", False) else None
        if be is None:
            self._x2c_shared = self._x2c_shared_be = None
            return None
        if self._x2c_shared is None or self._x2c_shared_be is not be:
            if isinstance(be, core.HardwareBackend) and be.x2c is not None:
                self._x2c_shared = X2cSession(be.x2c, be.elf, be)
            elif isinstance(be, core.SimBackend):
                self._x2c_shared = SimSession(be)
            else:
                return None
            self._x2c_shared_be = be
        return self._x2c_shared

    def _x2c_update_conn(self):
        sess = self._x2c_session()
        main_conn = bool(getattr(self, "connected", False))
        if sess is not self._x2c_cur:
            self._x2c_cur = sess
            self._x2c_new_session(sess)
        key = (id(sess), self._x2c_own is not None, main_conn, self.elf_edit.text())
        if key == getattr(self, "_x2c_conn_key", None):
            return
        self._x2c_conn_key = key
        if self._x2c_own is not None:
            self.xs_mode.setText(f"<b style='color:#da5'>connected</b> on {self._x2c_own.backend.port} - firmware without the "
                                 "tuner's test harness (e.g. a generated project): only this tab")
        elif sess is not None:
            self.xs_mode.setText("<b style='color:#7d7'>connected</b> (tuner firmware) - the tab pauses while a tuner operation "
                                 "runs")
        else:
            self.xs_mode.setText("<b>not connected</b> - press Connect in the connection bar: the firmware on the chip is "
                                 "identified and its ELF loaded (harness or generated project)")
        elf = sess.elf if sess is not None else self.elf_edit.text()
        # a path has no spaces: zero-width spaces after the separators let the label wrap it instead of cutting it off
        wrap = elf.replace("\\", "\\" + ZWSP).replace("/", "/" + ZWSP)
        self.xs_elf.setText("ELF: " + wrap + ("" if sess is not None else "  (connection bar)"))

    def _x2c_new_session(self, sess):
        """the target changed (connect / disconnect / reconnect): new variable list, re-describe the rows"""
        for r in self._x2c_rows:
            r["desc"] = None
            r["value"] = None
            r["got"] = False
        self._x2c_refresh_watch()
        self._x2c_read_once = True
        if sess is None:
            self.xs_dev.setText("")
            self._x2c_scope = "idle"
            return
        self.xs_dev.setText(sess.device_text())
        try:
            self._x2c_lists = (sess.variables(), sess.sfrs())
        except Exception as exc:                                              # noqa: BLE001
            self._x2c_lists = ([], [])
            self.append_log(f"pyX2Cscope tab: variable list failed: {exc}")
        self._x2c_fill_list()
        if self._x2c_scope == "wait":
            self._x2c_scope = "arm"

    def _x2c_elf(self) -> str:
        """ELF of the connected firmware, else the ELF of the connection bar"""
        return self._x2c_cur.elf if self._x2c_cur is not None else self.elf_edit.text()

    # --------------------------------------------------------------------------------------------------- variable list
    def _x2c_load_elf_list(self):
        elf = self._x2c_elf()
        if not os.path.exists(elf):
            QtWidgets.QMessageBox.warning(self, "pyX2Cscope", f"ELF not found:\n{elf}")
            return
        if self._x2c_list_job is not None and self._x2c_list_job.isRunning():
            return
        self.xs_count.setText("reading the ELF ...")
        self.xs_list_btn.setEnabled(False)

        def work():
            import logging
            from pyx2cscope.parser.generic_parser import GenericParser
            root = logging.getLogger()
            level = root.level
            root.setLevel(logging.ERROR)                      # the parser logs a warning per skipped DWARF expression
            try:
                p = GenericParser(elf)
                try:
                    sfr = sorted(p.get_register_list())
                except Exception:                                             # noqa: BLE001
                    sfr = []
                return sorted(p.get_var_list()), sfr
            finally:
                root.setLevel(level)

        def finished(ok, msg, res):
            self.xs_list_btn.setEnabled(True)
            if ok:
                self._x2c_lists = res
                self._x2c_fill_list()
            else:
                self.xs_count.setText(f"<span style='color:#e77'>{msg}</span>")
        self._x2c_list_job = _X2cJob(work, self)
        self._x2c_list_job.done.connect(finished)
        self._x2c_list_job.start()

    def _x2c_fill_list(self):
        """variable tree: names split at '.' and '[i]' - a structure / an array is one entry that unfolds (a one-element
        array index stays on the variable: 'vdc[0]')"""
        vs, sfr = getattr(self, "_x2c_lists", ([], []))
        items = list(sfr if self.xs_sfr.isChecked() else vs)
        self._x2c_names = items
        names = set(items)
        self._x2c_nameset = names
        model = QtGui.QStandardItemModel()
        nodes: Dict[str, QtGui.QStandardItem] = {}
        self._x2c_prefixes: Dict[str, List[str]] = {}
        tree_tokens = _tree_tokens(items)
        for name in sorted(items, key=_natkey):
            parent = model.invisibleRootItem()
            path = ""
            pref = []
            for tok in tree_tokens[name]:
                path = path + tok if (not path or tok.startswith("[")) else path + "." + tok
                pref.append(path)
                it = nodes.get(path)
                if it is None:
                    it = QtGui.QStandardItem(tok[:-3] if (tok.endswith("[0]") and not tok.startswith("[")) else tok)
                    it.setEditable(False)
                    it.setData(path, ROLE_PATH)
                    it.setData(path in names, ROLE_VAR)
                    it.setToolTip(path)
                    parent.appendRow(it)
                    nodes[path] = it
                parent = it
            self._x2c_prefixes[name] = pref
        for path, it in nodes.items():                        # structures / arrays that are not a variable themselves: grey
            if it.hasChildren() and path not in names:
                it.setForeground(QtGui.QBrush(QtGui.QColor("#678")))
        self._x2c_model = model
        self._x2c_proxy.setSourceModel(model)
        self._x2c_filter()

    def _x2c_disp(self, name: str) -> str:
        return _display(name, getattr(self, "_x2c_nameset", ()))

    def _x2c_filter(self, *_):
        t = self.xs_filter.text().strip()
        if not t:
            accept = None
            self._x2c_nmatch = len(self._x2c_names)
        else:
            if "*" in t or "?" in t:                          # wildcards; anything else literal (also [i])
                rx = re.compile(re.escape(t).replace(r"\*", ".*").replace(r"\?", "."), re.IGNORECASE)
                hit = [n for n in self._x2c_names if rx.search(n)]
            else:
                tl = t.lower()
                hit = [n for n in self._x2c_names if tl in n.lower()]
            self._x2c_nmatch = len(hit)
            accept = set()
            for n in hit:                                     # the variable and every structure / array above it
                accept.update(self._x2c_prefixes.get(n, [n]))
        self._x2c_proxy.set_accept(accept)
        if accept is not None and self._x2c_nmatch <= 300:
            self.xs_list.expandAll()
        n_all = len(self._x2c_names)
        what = "SFRs" if self.xs_sfr.isChecked() else "variables"
        self.xs_count.setText(f"{self._x2c_nmatch} of {n_all} {what}" if n_all else
                              "no variable list - connect or load the ELF")

    def _x2c_item_vars(self, it, out: List[str], visible_only: bool):
        """the variables of a tree entry: itself, or everything below a structure / array (the filtered part)"""
        if it.data(ROLE_VAR):
            out.append(it.data(ROLE_PATH))
            return
        acc = self._x2c_proxy.accept
        for k in range(it.rowCount()):
            ch = it.child(k)
            if not visible_only or acc is None or ch.data(ROLE_PATH) in acc:
                self._x2c_item_vars(ch, out, visible_only)

    def _x2c_selected_names(self) -> List[str]:
        out: List[str] = []
        idx = sorted(self.xs_list.selectionModel().selectedRows(), key=lambda i: self.xs_list.visualRect(i).top())
        for pidx in idx:
            it = self._x2c_model.itemFromIndex(self._x2c_proxy.mapToSource(pidx))
            if it is not None:
                self._x2c_item_vars(it, out, True)
        return list(dict.fromkeys(out))

    def _x2c_tree_double(self, pidx):
        it = self._x2c_model.itemFromIndex(self._x2c_proxy.mapToSource(pidx))
        if it is not None and it.data(ROLE_VAR):              # structures / arrays: the double click unfolds them
            self._x2c_add_watch(it.data(ROLE_PATH), self.xs_sfr.isChecked())

    def _x2c_add_selected(self, where: str):
        names = self._x2c_selected_names()
        if not names:
            return
        sfr = self.xs_sfr.isChecked()
        if where == "watch":
            if len(names) > 200:
                self.append_log(f"pyX2Cscope: {len(names)} variables selected - the first 200 are added")
            for n in names[:200]:
                self._x2c_add_watch(n, sfr)
        else:
            for n in names:
                if not self._x2c_add_chan(n, sfr):
                    break

    # ------------------------------------------------------------------------------------------------------ watch list
    def _x2c_add_watch(self, name: str, sfr: bool = False, **cfg):
        if any(r["name"] == name and r["sfr"] == sfr for r in self._x2c_rows):
            return
        rid = max((r["id"] for r in self._x2c_rows), default=0) + 1
        r = dict(id=rid, name=name, sfr=bool(sfr), live=bool(cfg.get("live", True)), scale=float(cfg.get("scale", 1.0)),
                 offset=float(cfg.get("offset", 0.0)), unit=str(cfg.get("unit", "")),
                 fmt=cfg.get("fmt") if cfg.get("fmt") in FORMATS else "auto", trend=bool(cfg.get("trend", False)),
                 desc=None, value=None, hist=collections.deque(maxlen=20000))
        self._x2c_rows.append(r)
        self._x2c_refresh_watch()
        self._x2c_read_once = True

    def _x2c_refresh_watch(self):
        """rebuilds the watch table from the row list"""
        t = self.xw_table
        t.blockSignals(True)
        t.setRowCount(len(self._x2c_rows))
        for i, r in enumerate(self._x2c_rows):
            def item(text, editable=False, check=None):
                it = QtWidgets.QTableWidgetItem(text)
                fl = QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
                if editable:
                    fl |= QtCore.Qt.ItemIsEditable
                if check is not None:
                    fl |= QtCore.Qt.ItemIsUserCheckable
                    it.setCheckState(QtCore.Qt.Checked if check else QtCore.Qt.Unchecked)
                it.setFlags(fl)
                return it
            nm = item(self._x2c_disp(r["name"]) + ("  (SFR)" if r["sfr"] else ""), check=r["live"])
            nm.setToolTip(r["name"])
            nm.setData(QtCore.Qt.UserRole, r["id"])
            t.setItem(i, W_NAME, nm)
            t.setItem(i, W_TYPE, item(""))
            t.setItem(i, W_VAL, item(""))
            t.setItem(i, W_UNIT, item(r["unit"], True))
            t.setItem(i, W_SCALE, item(_num(r["scale"]), True))
            t.setItem(i, W_OFS, item(_num(r["offset"]), True))
            t.setItem(i, W_SET, item("", True))
            tr = item("", check=r["trend"])
            t.setItem(i, W_TREND, tr)
            cb = QtWidgets.QComboBox()
            cb.addItems(FORMATS)
            cb.setCurrentText(r["fmt"])
            cb.currentTextChanged.connect(lambda txt, rid=r["id"]: self._x2c_set_fmt(rid, txt))
            t.setCellWidget(i, W_FMT, cb)
            self._x2c_show_row(i, r)
        t.blockSignals(False)
        self._x2c_update_trend_curves()

    def _x2c_show_row(self, i: int, r: dict):
        t = self.xw_table
        d = r.get("desc")
        it = t.item(i, W_TYPE)
        if it is not None:
            it.setText("" if d is None else d.get("error", d.get("type", "")))
            if d and "address" in d:
                it.setToolTip(f"address 0x{d['address']:X}" + (f"\nenum: {d['enum']}" if d.get("enum") else ""))
        it = t.item(i, W_VAL)
        if it is not None:
            v = r.get("value")
            got = r.get("got", False)
            it.setText(format_value(v, r) if got else "")
            bad = got and (v is None or isinstance(v, Exception))
            it.setData(QtCore.Qt.ForegroundRole, QtGui.QBrush(QtGui.QColor("#d33")) if bad else None)
            if v is not None and not isinstance(v, (Exception, list)):
                it.setToolTip(f"raw {v!r}")

    def _x2c_row_index(self, rid: int) -> int:
        for i, r in enumerate(self._x2c_rows):
            if r["id"] == rid:
                return i
        return -1

    def _x2c_set_fmt(self, rid: int, fmt: str):
        i = self._x2c_row_index(rid)
        if i >= 0:
            self._x2c_rows[i]["fmt"] = fmt
            self.xw_table.blockSignals(True)
            self._x2c_show_row(i, self._x2c_rows[i])
            self.xw_table.blockSignals(False)

    def _x2c_watch_edited(self, it: QtWidgets.QTableWidgetItem):
        i, c = it.row(), it.column()
        if not (0 <= i < len(self._x2c_rows)):
            return
        r = self._x2c_rows[i]
        if c == W_NAME:
            r["live"] = it.checkState() == QtCore.Qt.Checked
        elif c == W_TREND:
            r["trend"] = it.checkState() == QtCore.Qt.Checked
            self._x2c_update_trend_curves()
        elif c == W_UNIT:
            r["unit"] = it.text().strip()
        elif c in (W_SCALE, W_OFS):
            key = "scale" if c == W_SCALE else "offset"
            try:
                r[key] = float(it.text())
            except ValueError:
                pass
            self.xw_table.blockSignals(True)
            it.setText(_num(r[key]))
            self._x2c_show_row(i, r)
            self.xw_table.blockSignals(False)
        elif c == W_SET:
            txt = it.text().strip()
            if not txt:
                return
            if r.get("desc") is None:
                self.append_log(f"pyX2Cscope: {r['name']} - not connected / type not known yet, not written")
                return
            try:
                raw = parse_value(txt, r)
            except ValueError as exc:
                self.append_log(f"pyX2Cscope: {r['name']} = '{txt}' not written: {exc}")
                return
            self._x2c_writes.append((r["id"], r["name"], r["sfr"], raw))

    def _x2c_selected_watch(self) -> List[int]:
        return sorted({ix.row() for ix in self.xw_table.selectionModel().selectedRows()})

    def _x2c_remove_watch(self, all_rows=False):
        if all_rows:
            self._x2c_rows.clear()
        else:
            sel = set(self._x2c_selected_watch())
            self._x2c_rows = [r for i, r in enumerate(self._x2c_rows) if i not in sel]
        self._x2c_refresh_watch()

    def _x2c_move_watch(self, d: int):
        sel = self._x2c_selected_watch()
        if len(sel) != 1:
            return
        i, j = sel[0], sel[0] + d
        if 0 <= j < len(self._x2c_rows):
            rows = self._x2c_rows
            rows[i], rows[j] = rows[j], rows[i]
            self._x2c_refresh_watch()
            self.xw_table.selectRow(j)

    def _x2c_watch_to_scope(self):
        for i in self._x2c_selected_watch():
            r = self._x2c_rows[i]
            if not self._x2c_add_chan(r["name"], r["sfr"], gain=r["scale"], offset=r["offset"]):
                break

    def _x2c_read_all(self):
        self._x2c_read_once = True

    # -------------------------------------------------------------------------------------------------- scope channels
    def _x2c_add_chan(self, name: str, sfr: bool = False, **cfg) -> bool:
        if any(c["name"] == name and c["sfr"] == sfr for c in self._x2c_chans):
            return True
        if len(self._x2c_chans) >= MAX_CHANNELS:
            self.append_log(f"pyX2Cscope: the scope has max. {MAX_CHANNELS} channels")
            return False
        used = {tuple(c["color"]) for c in self._x2c_chans}
        color = cfg.get("color") or next((c for c in COLORS if c not in used), COLORS[len(self._x2c_chans) % len(COLORS)])
        self._x2c_chans.append(dict(name=name, sfr=bool(sfr), on=bool(cfg.get("on", True)), gain=float(cfg.get("gain", 1.0)),
                                    offset=float(cfg.get("offset", 0.0)), color=tuple(int(x) for x in color)))
        self._x2c_refresh_chans()
        return True

    def _x2c_refresh_chans(self):
        t = self.xc_table
        t.blockSignals(True)
        t.setRowCount(len(self._x2c_chans))
        for i, c in enumerate(self._x2c_chans):
            on = QtWidgets.QTableWidgetItem("")
            on.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable | QtCore.Qt.ItemIsUserCheckable)
            on.setCheckState(QtCore.Qt.Checked if c["on"] else QtCore.Qt.Unchecked)
            t.setItem(i, C_ON, on)
            nm = QtWidgets.QTableWidgetItem(self._x2c_disp(c["name"]) + ("  (SFR)" if c["sfr"] else ""))
            nm.setToolTip(c["name"])
            nm.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
            t.setItem(i, C_NAME, nm)
            t.setItem(i, C_GAIN, QtWidgets.QTableWidgetItem(_num(c["gain"])))
            t.setItem(i, C_OFS, QtWidgets.QTableWidgetItem(_num(c["offset"])))
            col = QtWidgets.QTableWidgetItem("")
            col.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
            col.setBackground(QtGui.QBrush(QtGui.QColor(*c["color"])))
            t.setItem(i, C_COLOR, col)
        t.blockSignals(False)
        # trigger source list follows the channels (selection kept by name)
        cur = self.xc_trig.currentText()
        self.xc_trig.blockSignals(True)
        self.xc_trig.clear()
        self.xc_trig.addItem("(none - free running)")
        for c in self._x2c_chans:
            self.xc_trig.addItem(self._x2c_disp(c["name"]), (c["name"], c["sfr"]))
        k = self.xc_trig.findText(cur)
        self.xc_trig.setCurrentIndex(k if k >= 0 else 0)
        self.xc_trig.blockSignals(False)
        self._x2c_rebuild_curves()
        self._x2c_sample_text()

    def _x2c_chan_edited(self, it: QtWidgets.QTableWidgetItem):
        i, col = it.row(), it.column()
        if not (0 <= i < len(self._x2c_chans)):
            return
        c = self._x2c_chans[i]
        if col == C_ON:
            c["on"] = it.checkState() == QtCore.Qt.Checked
        elif col in (C_GAIN, C_OFS):
            key = "gain" if col == C_GAIN else "offset"
            try:
                c[key] = float(it.text())
            except ValueError:
                pass
            self.xc_table.blockSignals(True)
            it.setText(_num(c[key]))
            self.xc_table.blockSignals(False)
        self._x2c_rebuild_curves()

    def _x2c_chan_color(self, i: int, col: int):
        if col != C_COLOR or not (0 <= i < len(self._x2c_chans)):
            return
        q = QtWidgets.QColorDialog.getColor(QtGui.QColor(*self._x2c_chans[i]["color"]), self, "Channel color")
        if q.isValid():
            self._x2c_chans[i]["color"] = (q.red(), q.green(), q.blue())
            self._x2c_refresh_chans()

    def _x2c_remove_chan(self, all_rows=False):
        if all_rows:
            self._x2c_chans.clear()
        else:
            sel = {ix.row() for ix in self.xc_table.selectionModel().selectedRows()}
            self._x2c_chans = [c for i, c in enumerate(self._x2c_chans) if i not in sel]
        self._x2c_refresh_chans()

    # ----------------------------------------------------------------------------------------------------------- plots
    def _x2c_rebuild_curves(self):
        p = self.xc_plot
        for cv in self._x2c_curves.values():
            p.removeItem(cv)
        self._x2c_curves.clear()
        if p.plotItem.legend is not None:
            p.plotItem.legend.clear()
        last = self._x2c_last
        for c in self._x2c_chans:
            if not c["on"]:
                continue
            cv = p.plot(pen=pg.mkPen(c["color"], width=2), name=self._x2c_disp(c["name"]))
            self._x2c_curves[c["name"]] = cv
            if last is not None and c["name"] in last[1]:
                cv.setData(last[0] * 1e3, last[1][c["name"]] * c["gain"] + c["offset"])
        self._x2c_cursor_text()

    def _x2c_sample_text(self, *_):
        dt = self.xc_factor.value() * self.xc_ts.value()
        txt = f"{dt:.4g} us ({1e3 / dt:.4g} kHz)" if dt else ""
        n = self._x2c_nbuf.get(tuple((c["name"], c["sfr"]) for c in getattr(self, "_x2c_chans", [])))
        if n:
            txt += f", record {n * dt * 1e-3:.4g} ms"
        self.xc_sample.setText(txt)

    def _x2c_show_capture(self, data: dict, pre: int, trig: bool, factor: int):
        if not data:
            return
        n = min(len(a) for a in data.values())
        dt = factor * self.xc_ts.value() * 1e-6
        t = (np.arange(n) - (pre if trig else 0)) * dt
        self._x2c_last = (t, data)
        self._x2c_trig_line.setVisible(trig)
        self._x2c_rebuild_curves()
        if self.xc_cursor_chk.isChecked() and n:
            for ln in self._x2c_cursors:                     # keep the cursors inside the record
                if not (t[0] <= ln.value() * 1e-3 <= t[-1]):
                    ln.setValue(t[0] * 1e3 + (t[-1] - t[0]) * 1e3 * (0.25 if ln is self._x2c_cursors[0] else 0.75))

    def _x2c_cursor_toggle(self, on: bool):
        last = self._x2c_last
        for k, ln in enumerate(self._x2c_cursors):
            if on and last is not None and len(last[0]):
                t = last[0] * 1e3
                ln.setValue(t[0] + (t[-1] - t[0]) * (0.25 if k == 0 else 0.75))
            ln.setVisible(on)
        self._x2c_cursor_text()

    def _x2c_cursor_text(self, *_):
        if not self.xc_cursor_chk.isChecked() or self._x2c_last is None:
            self.xc_cursor_lbl.setText("")
            return
        t, data = self._x2c_last
        if not len(t):
            return
        a, b = (ln.value() for ln in self._x2c_cursors)
        parts = []
        for c in self._x2c_chans:
            if not c["on"] or c["name"] not in data:
                continue
            y = data[c["name"]] * c["gain"] + c["offset"]
            ia = int(np.clip(np.searchsorted(t * 1e3, a), 0, len(t) - 1))
            ib = int(np.clip(np.searchsorted(t * 1e3, b), 0, len(t) - 1))
            parts.append(f"{'.'.join(self._x2c_disp(c['name']).split('.')[-2:])}: A {y[ia]:.5g}  B {y[ib]:.5g}  B-A {y[ib] - y[ia]:.5g}")
        dt = b - a
        head = f"A {a:.4g} ms  B {b:.4g} ms  dt {dt:.4g} ms" + (f" ({1e3 / abs(dt):.4g} Hz)" if dt else "")
        self.xc_cursor_lbl.setText(head + "\n" + "\n".join(parts))

    def _x2c_update_trend_curves(self):
        p = self.xt_plot
        want = {r["id"]: r for r in self._x2c_rows if r["trend"]}
        for rid in list(self._x2c_tcurves):
            if rid not in want:
                p.removeItem(self._x2c_tcurves.pop(rid))
        if p.plotItem.legend is not None:
            p.plotItem.legend.clear()
        for k, (rid, r) in enumerate(want.items()):
            cv = self._x2c_tcurves.get(rid)
            if cv is None:
                cv = p.plot(pen=pg.mkPen(COLORS[k % len(COLORS)], width=2))
                self._x2c_tcurves[rid] = cv
            cv.setPen(pg.mkPen(COLORS[k % len(COLORS)], width=2))
            if p.plotItem.legend is not None:
                p.plotItem.legend.addItem(cv, self._x2c_disp(r["name"]) + (f" [{r['unit']}]" if r["unit"] else ""))
        self._x2c_draw_trend()

    def _x2c_draw_trend(self):
        now = time.time() - self._x2c_trend_t0
        win = self.xt_window.value()
        for rid, cv in self._x2c_tcurves.items():
            i = self._x2c_row_index(rid)
            if i < 0:
                continue
            r = self._x2c_rows[i]
            h = [(t, v) for t, v in r["hist"] if t >= now - win]
            if h:
                ts, vs = zip(*h)
                cv.setData(np.asarray(ts), np.asarray(vs) * r["scale"] + r["offset"])
            else:
                cv.setData([], [])

    def _x2c_trend_clear(self):
        for r in self._x2c_rows:
            r["hist"].clear()
        self._x2c_trend_t0 = time.time()
        self._x2c_draw_trend()

    def _x2c_export_csv(self):
        if self._x2c_last is None:
            QtWidgets.QMessageBox.information(self, "pyX2Cscope", "No capture yet.")
            return
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export capture", os.path.expanduser("~/scope.csv"), "CSV (*.csv)")
        if not fn:
            return
        t, data = self._x2c_last
        chans = [c for c in self._x2c_chans if c["name"] in data]
        with open(fn, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["t_ms"] + [c["name"] for c in chans])
            cols = [data[c["name"]] * c["gain"] + c["offset"] for c in chans]
            for k in range(len(t)):
                w.writerow([f"{t[k] * 1e3:.6g}"] + [f"{col[k]:.8g}" for col in cols])
        self.append_log(f"pyX2Cscope: capture exported to {fn}")

    def _x2c_export_png(self):
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save plot", os.path.expanduser("~/scope.png"), "PNG (*.png)")
        if fn:
            self.xc_plot_tabs.currentWidget().grab().save(fn)
            self.append_log(f"pyX2Cscope: plot saved to {fn}")

    # ----------------------------------------------------------------------------------------------------------- scope
    def _x2c_scope_start(self, continuous: bool):
        if not self._x2c_chans:
            QtWidgets.QMessageBox.information(self, "pyX2Cscope", "Add scope channels first (variable list -> Add to scope).")
            return
        arrays = [r["name"] for r in self._x2c_rows if (r.get("desc") or {}).get("array")]
        if any(c["name"] in arrays for c in self._x2c_chans):
            QtWidgets.QMessageBox.warning(self, "pyX2Cscope", "Arrays can not be scope channels - use the elements (name[i]).")
            return
        self._x2c_scope_cont = continuous
        self._x2c_scope_token += 1
        self._x2c_scope = "arm"

    def _x2c_scope_stop(self):
        self._x2c_scope_token += 1
        self._x2c_scope = "idle"

    def _x2c_trig_cfg(self) -> Optional[dict]:
        src = self.xc_trig.currentData()
        if not src:
            return None
        return dict(name=src[0], sfr=src[1], level=self.xc_level.value(), rising=self.xc_edge.currentIndex() == 0,
                    normal=self.xc_mode.currentIndex() == 1, pre_pct=float(self.xc_pre.value()))

    # ------------------------------------------------------------------------------------------------------ worker tick
    def _x2c_tick(self):
        self._x2c_update_conn()
        sess = self._x2c_cur
        if sess is None or (self._x2c_job is not None and self._x2c_job.isRunning()):
            return
        if self._x2c_jobs_busy():
            return
        now = time.time()
        writes, self._x2c_writes = self._x2c_writes, []
        describe = [(r["id"], r["name"], r["sfr"]) for r in self._x2c_rows if r.get("desc") is None]
        reads = []
        if self._x2c_read_once or (self.xw_live.isChecked() and now >= self._x2c_next_watch):
            reads = [(r["id"], r["name"], r["sfr"]) for r in self._x2c_rows
                     if (self._x2c_read_once or r["live"]) and not (r.get("desc") or {}).get("error")]
            self._x2c_next_watch = now + self.xw_interval.value() * 1e-3
            self._x2c_read_once = False
        wrote = {w[0] for w in writes}
        reads += [(r["id"], r["name"], r["sfr"]) for r in self._x2c_rows if r["id"] in wrote and
                  not any(r["id"] == x[0] for x in reads)]
        scope_op, token = None, self._x2c_scope_token
        if self._x2c_scope == "wait" and self._x2c_own is None and getattr(self, "job", None) is not self._x2c_armed_job:
            self._x2c_scope = "arm"                         # a tuner job ran since arming: it re-configured the scope
        if self._x2c_scope == "arm":
            self._x2c_auto_forced = False
            trig = self._x2c_trig_cfg()
            scope_op = ("arm", [(c["name"], c["sfr"]) for c in self._x2c_chans], trig, self.xc_factor.value())
            self._x2c_armed_job = getattr(self, "job", None)
        elif self._x2c_scope == "wait" and now >= self._x2c_next_scope:
            if getattr(self, "_x2c_auto_deadline", None) and now >= self._x2c_auto_deadline:
                # Auto: no trigger event in time - one capture without trigger
                scope_op = ("arm", [(c["name"], c["sfr"]) for c in self._x2c_chans], None, self.xc_factor.value())
                self._x2c_auto_forced = True
            else:
                scope_op = ("poll",)
        if not (writes or describe or reads or scope_op):
            return

        def work():
            res = dict(desc={}, writes=[], reads={}, scope=None)
            for rid, name, sfr in describe:
                try:
                    res["desc"][rid] = sess.describe(name, sfr)
                except Exception as exc:                                     # noqa: BLE001
                    res["desc"][rid] = dict(error=str(exc))
            for rid, name, sfr, val in writes:
                try:
                    sess.write(name, sfr, val)
                    res["writes"].append((name, val, None))
                except Exception as exc:                                     # noqa: BLE001
                    res["writes"].append((name, val, f"{type(exc).__name__}: {exc}"))
            for rid, name, sfr in reads:
                if (res["desc"].get(rid) or {}).get("error"):
                    continue
                try:
                    res["reads"][rid] = sess.read(name, sfr)
                except Exception as exc:                                     # noqa: BLE001
                    res["reads"][rid] = exc
            if scope_op:
                try:
                    if scope_op[0] == "arm":
                        res["scope"] = ("armed",) + tuple(sess.scope_arm(*scope_op[1:]))
                    elif sess.scope_ready():
                        res["scope"] = ("data",) + tuple(sess.scope_fetch())
                    else:
                        res["scope"] = ("waiting",)
                except Exception as exc:                                     # noqa: BLE001
                    res["scope"] = ("error", f"{type(exc).__name__}: {exc}")
            res["t"] = time.time()
            return res

        trig_on = bool(scope_op and scope_op[0] == "arm" and scope_op[2])
        arm_key = tuple(scope_op[1]) if scope_op and scope_op[0] == "arm" else None

        def finished(ok, msg, res):
            if not ok:
                self.append_log(f"pyX2Cscope: {msg}")
            else:
                self._x2c_done(res, token, trig_on, arm_key)
            if self._x2c_poll_pending:
                self._x2c_poll_pending = False
                self.poll_status()
        self._x2c_job = _X2cJob(work, self)
        self._x2c_job.done.connect(finished)
        self._x2c_job.start()

    def _x2c_done(self, res: dict, token: int, trig_on: bool, arm_key=None):
        by_id = {r["id"]: r for r in self._x2c_rows}
        for rid, d in res["desc"].items():
            if rid in by_id:
                by_id[rid]["desc"] = d
        for name, val, err in res["writes"]:
            self.append_log(f"pyX2Cscope: {name} = {val}" + (f" FAILED: {err}" if err else ""))
        tt = res["t"] - self._x2c_trend_t0
        for rid, v in res["reads"].items():
            r = by_id.get(rid)
            if r is None:
                continue
            r["value"] = v
            r["got"] = True
            if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool):
                r["hist"].append((tt, float(v)))
        self.xw_table.blockSignals(True)
        for i, r in enumerate(self._x2c_rows):
            if r["id"] in res["reads"] or r["id"] in res["desc"]:
                self._x2c_show_row(i, r)
        self.xw_table.blockSignals(False)
        if self._x2c_tcurves and res["reads"]:
            self._x2c_draw_trend()
        sc = res.get("scope")
        if sc is None or token != self._x2c_scope_token:
            return                                            # stopped / restarted meanwhile
        if sc[0] == "armed":
            self._x2c_scope = "wait"
            self._x2c_armed_trig = trig_on
            self._x2c_armed_pre = sc[2]
            self._x2c_armed_factor = sc[3]                    # read back from the target
            if arm_key is not None:
                self._x2c_nbuf[arm_key] = sc[1]
                self._x2c_sample_text()
            self._x2c_next_scope = time.time() + 0.05
            record = sc[1] * sc[3] * self.xc_ts.value() * 1e-6
            self._x2c_auto_deadline = (time.time() + max(0.5, 3.0 * record)
                                       if trig_on and self.xc_mode.currentIndex() == 0 else None)
        elif sc[0] == "waiting":
            self._x2c_next_scope = time.time() + 0.1
        elif sc[0] == "data":
            data, pre = sc[1], sc[2]
            factor = getattr(self, "_x2c_armed_factor", self.xc_factor.value())
            self._x2c_show_capture(data, pre, getattr(self, "_x2c_armed_trig", False), factor)
            self._x2c_scope = "arm" if self._x2c_scope_cont else "idle"
        elif sc[0] == "error":
            self._x2c_scope = "idle"
            self.append_log(f"pyX2Cscope scope: {sc[1]}")

    # ------------------------------------------------------------------------------------------------- configuration
    def _x2c_config(self) -> dict:
        if not hasattr(self, "xw_table"):
            return {}
        return dict(
            watch=[{k: r[k] for k in ("name", "sfr", "live", "scale", "offset", "unit", "fmt", "trend")} for r in self._x2c_rows],
            scope=[{k: (list(c[k]) if k == "color" else c[k]) for k in ("name", "sfr", "on", "gain", "offset", "color")}
                   for c in self._x2c_chans],
            trig=self.xc_trig.currentText(), mode=self.xc_mode.currentIndex(), edge=self.xc_edge.currentIndex(),
            level=self.xc_level.value(), pre=self.xc_pre.value(), factor=self.xc_factor.value(), ts_us=self.xc_ts.value(),
            live=self.xw_live.isChecked(), interval=self.xw_interval.value(), trend_s=self.xt_window.value())

    def _x2c_apply_config(self, cfg):
        if not isinstance(cfg, dict):
            return
        try:
            self._x2c_rows = []
            for w in cfg.get("watch") or []:
                if isinstance(w, dict) and isinstance(w.get("name"), str):
                    self._x2c_add_watch(w["name"], bool(w.get("sfr")), **{k: v for k, v in w.items() if k not in ("name", "sfr")})
            self._x2c_chans = []
            for c in (cfg.get("scope") or [])[:MAX_CHANNELS]:
                if isinstance(c, dict) and isinstance(c.get("name"), str):
                    self._x2c_add_chan(c["name"], bool(c.get("sfr")), **{k: v for k, v in c.items() if k not in ("name", "sfr")})
            self._x2c_refresh_watch()
            self._x2c_refresh_chans()
            k = self.xc_trig.findText(str(cfg.get("trig", "")))
            self.xc_trig.setCurrentIndex(max(k, 0))
            for key, w in (("mode", self.xc_mode), ("edge", self.xc_edge)):
                if isinstance(cfg.get(key), int):
                    w.setCurrentIndex(cfg[key])
            for key, w in (("level", self.xc_level), ("ts_us", self.xc_ts), ("trend_s", self.xt_window)):
                if isinstance(cfg.get(key), (int, float)):
                    w.setValue(float(cfg[key]))
            for key, w in (("pre", self.xc_pre), ("factor", self.xc_factor), ("interval", self.xw_interval)):
                if isinstance(cfg.get(key), (int, float)):
                    w.setValue(int(cfg[key]))
            if "live" in cfg:
                self.xw_live.setChecked(bool(cfg["live"]))
        except Exception as exc:                                              # noqa: BLE001
            self.append_log(f"pyX2Cscope: set-up not restored: {exc}")

    def _x2c_save_cfg(self):
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save pyX2Cscope set-up", os.path.expanduser("~/x2c_setup.json"),
                                                      "JSON (*.json)")
        if fn:
            with open(fn, "w") as fh:
                json.dump(self._x2c_config(), fh, indent=1)
            self.append_log(f"pyX2Cscope: set-up saved to {fn}")

    def _x2c_load_cfg(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load pyX2Cscope set-up", os.path.expanduser("~"),
                                                      "JSON (*.json);;All files (*)")
        if not fn:
            return
        try:
            with open(fn) as fh:
                cfg = json.load(fh)
        except Exception as exc:                                              # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "pyX2Cscope", f"not loaded: {exc}")
            return
        self._x2c_apply_config(cfg)
        self.append_log(f"pyX2Cscope: set-up loaded from {fn}")
