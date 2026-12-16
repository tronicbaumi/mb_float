"""
MC_tuner.py -- MC tuner: motor-control commissioning GUI for the floating-point MCAF firmware (mb_float.X) on the
MCLV-48V-300W board - motor identification, current / speed loop and sensorless estimator tuning (also turnkey), rotor
position options (HFI, Hall, encoder), production firmware export, boot loader and pyX2Cscope (formerly "PI tuner").

    python MC_tuner.py                 # connect to the board (COM port / ELF in the GUI)
    python MC_tuner.py --sim           # offline: simulated motor, no hardware
    python MC_tuner.py --port COM3 --elf path\\to\\mb_float.X\\out\\mb_float\\mb_float.elf
    python MC_tuner.py [options] ACTION ...   # command line, e.g.: --port COM22 --yes connect turnkey export build flash
    python MC_tuner.py --help                 # every action and option (mc_tuner_cli.py, README.md "Command line")

See README.md for the method and the safety limits.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
from typing import Callable, List, Optional

import numpy as np
from PyQt5 import QtCore, QtGui, QtWidgets
import pyqtgraph as pg                    # after PyQt5, else pyqtgraph may bind to an installed PySide6 and crash

import mc_tuner_core as core
import fw_source
import fieldweak
import modulation
import fw_export
import hardware
import boot_compat
import boot_image
import boot_update
import motor_xml
import mplab_project
from board_tab import BoardEditorMixin
from boot_tab import BootTabMixin
from x2c_tab import X2cTabMixin
from hall_tuner import HallParams, HallResult
from qei_tuner import QeiParams, QeiResult, QeiTuner
from mc_tuner_core import (CoggingResult, FW, MCF_FLUX_E, MCF_RPM_TO_RADS, VLIM_PER_VDC, ke_text, ke_v_per_krpm, run_bandwidth, AxisResult, EstResult, EstTuner, FrictionResult, HardwareBackend,
                           HfiTuner, MotorIdTuner, MotorMeasurement, MotorParams,
                           SafetyLimits, SimBackend, SpeedResult, SpeedTuneParams, SpeedTuner, State, TuneParams, Tuner, TunerAbort,
                           TURNKEY_STAGES, TurnkeyResult,
                           design_pi, design_speed_pi, nameplate_estimate, suggest_perturbation, suggest_speed_test)

HERE = fw_source.HERE                     # folder of the script, or of the .exe when frozen (PyInstaller)
if getattr(sys, "frozen", False) and sys.stderr is None:
    # windowed exe: no console - keep tracebacks / prints in a log file next to the exe
    sys.stdout = sys.stderr = open(os.path.join(HERE, "MC_tuner.log"), "a", buffering=1, encoding="utf-8")
DEFAULT_ELF = os.path.normpath(os.path.join(HERE, "..", "mb_float.X", "out", "mb_float", "mb_float.elf"))   # MPLAB VS Code project
SETTINGS_FILE = os.path.join(HERE, "mc_tuner_settings.json")
_OLD_SETTINGS = os.path.join(HERE, "pi_tuner_settings.json")           # the tool was called "PI tuner" before
if not os.path.exists(SETTINGS_FILE) and os.path.exists(_OLD_SETTINGS):
    try:
        import shutil as _sh
        _sh.copyfile(_OLD_SETTINGS, SETTINGS_FILE)                     # settings of an earlier installation are kept
    except OSError:
        pass


# ---------------------------------------------------------------------------
# background job: every access to the board happens on this thread
# ---------------------------------------------------------------------------
class Job(QtCore.QThread):
    done = QtCore.pyqtSignal(bool, str, object)

    def __init__(self, fn: Callable[[], object], parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            res = self.fn()
            self.done.emit(True, "", res)
        except TunerAbort as exc:
            self.done.emit(False, str(exc), None)
        except Exception as exc:                                    # noqa: BLE001
            traceback.print_exc()
            self.done.emit(False, f"{type(exc).__name__}: {exc}", None)


class Bridge(QtCore.QObject):
    """Thread-safe signals used by the tuner callbacks."""
    log = QtCore.pyqtSignal(str)
    capture = QtCore.pyqtSignal(object)
    partial = QtCore.pyqtSignal(object)
    stage = QtCore.pyqtSignal(str, str, float, str)      # turnkey: key, status, seconds, text
    boot_progress = QtCore.pyqtSignal(float)             # firmware update: 0 ... 1
    export_step = QtCore.pyqtSignal(str)                 # export tab, generate + build + program: current step


def spin(minimum, maximum, value, decimals=3, step=None, suffix="", width=92):
    w = QtWidgets.QDoubleSpinBox()
    w.setRange(minimum, maximum)
    w.setDecimals(decimals)
    w.setValue(value)
    w.setSuffix(suffix)
    w.setKeyboardTracking(False)
    w.setFixedWidth(width + 18)
    if step:
        w.setSingleStep(step)
    return w


# ---------------------------------------------------------------------------
# main window
# ---------------------------------------------------------------------------
class MainWindow(BoardEditorMixin, BootTabMixin, X2cTabMixin, QtWidgets.QMainWindow):
    def __init__(self, args):
        super().__init__()
        self.setWindowTitle("MC tuner - motor control commissioning (identification, current / speed loop, estimator, "
                            "rotor position, firmware export, boot loader)")
        self.resize(1480, 900)
        self.args = args
        self.limits = SafetyLimits()
        self.backend: Optional[core.Backend] = None
        self.tuner: Optional[Tuner] = None
        self.job: Optional[Job] = None
        self.poll_job: Optional[Job] = None
        self.live_cmds: "queue.Queue" = queue.Queue()
        self.live_active = False
        self.live_kind = "i"                   # "i": current-loop live mode, "w": speed-loop live mode
        self.speed_gains_at_connect: Optional[dict] = None
        self.est_at_connect: Optional[dict] = None
        self.est_supported = False
        self.bridge = Bridge()
        self.bridge.log.connect(self.append_log)
        self.bridge.boot_progress.connect(lambda f: self.b_progress.setValue(int(f * 1000)))
        self.bridge.boot_progress.connect(lambda f: self.x_progress.setValue(int(f * 1000)))
        self.bridge.export_step.connect(lambda s: self.x_status.setText(s))
        self._running_elf = ""                 # ELF of the firmware this GUI loaded last with the boot loader
        self.bridge.capture.connect(self.on_capture)
        self.bridge.partial.connect(self._show_measurement)
        self.meas = MotorMeasurement()
        self.ident_active = False
        self.turnkey_active = False
        self.bridge.stage.connect(self._tk_on_stage)
        self.gains_at_connect: Optional[dict] = None
        self.last_ident = {"d": None, "q": None}
        self.last_result: Optional[AxisResult] = None

        self._build_ui()
        self._load_settings()
        self._hw_fill(self._hw_saved)
        self._update_derived()
        self._set_connected(False)
        self._fit_window()
        self.status_timer = QtCore.QTimer(self)
        self.status_timer.setInterval(1000)
        self.status_timer.timeout.connect(self.poll_status)
        if args.sim:
            self.sim_check.setChecked(True)

    # ------------------------------------------------------------------ UI
    COL_W = 412

    def _two_columns(self, root):
        """Two fixed-width columns without scroll area: every control stays visible (the window minimum follows)."""
        cols = []
        for _ in range(2):
            w = QtWidgets.QWidget()
            w.setFixedWidth(self.COL_W)
            lay = QtWidgets.QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)
            root.addWidget(w, 0)
            cols.append(lay)
        return cols[0], cols[1]

    def _one_column(self, root, width=None):
        w = QtWidgets.QWidget()
        w.setFixedWidth(width or self.COL_W)
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        root.addWidget(w, 0)
        return lay

    def _fit_window(self):
        scr = QtWidgets.QApplication.primaryScreen().availableGeometry()
        self.centralWidget().layout().activate()
        mh = self.centralWidget().minimumSizeHint()
        mh.setHeight(mh.height() + self.menuBar().sizeHint().height())
        self.setMinimumSize(mh)
        w = min(max(mh.width() + 40, 1500), scr.width())
        h = min(max(mh.height() + 40, 900), scr.height())
        self.resize(w, h)

    def _build_ui(self):
        pg.setConfigOptions(antialias=True, background=(24, 26, 30), foreground=(220, 220, 220))
        self.setStyleSheet("QGroupBox{margin-top:11px;padding-top:6px;} QGroupBox::title{subcontrol-origin:margin;left:8px;} "
                           "QPushButton{padding:3px 8px;} QTabBar::tab{padding:5px 12px;}")
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        top = QtWidgets.QHBoxLayout()
        outer.addLayout(top)
        self.tabs = QtWidgets.QTabWidget()
        self.settings_dialogs = {}             # title -> window, opened from the Settings menu
        outer.addWidget(self.tabs, 1)
        # motor identification, current loop and speed loop are sub tabs of one main tab
        self.tune_tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self.tune_tabs, "Identification and Tuning")
        page_i = QtWidgets.QWidget()
        root = QtWidgets.QHBoxLayout(page_i)
        self.tune_tabs.addTab(page_i, "Current loop (Id / Iq)")

        # ---------------- left column ----------------
        colA, colB = self._two_columns(root)

        # connection
        g = QtWidgets.QGroupBox("Connection")
        f = QtWidgets.QGridLayout(g)
        self.port_combo = QtWidgets.QComboBox()
        self.port_combo.setEditable(True)
        self.port_combo.setCurrentText(self.args.port or "COM3")
        self._fill_ports()
        self.refresh_ports_btn = QtWidgets.QPushButton("Refresh")
        self.refresh_ports_btn.setToolTip("rescan for available COM ports")
        self.refresh_ports_btn.clicked.connect(self._fill_ports)
        self.baud_spin = QtWidgets.QSpinBox()
        self.baud_spin.setRange(9600, 3_000_000)
        self.baud_spin.setValue(115200)
        self.elf_edit = QtWidgets.QLineEdit(self.args.elf or DEFAULT_ELF)
        self.elf_browse = QtWidgets.QPushButton("...")                 # placed in the Boot loader window
        self.elf_browse.setFixedWidth(34)
        self.elf_browse.clicked.connect(self.browse_elf)
        self.elf_edit.setReadOnly(True)
        self.elf_edit.setToolTip("ELF of the firmware that is on the chip (read only, only used for the variable addresses)")
        self.sim_check = QtWidgets.QCheckBox("Simulation (no hardware)")
        self.connect_btn = QtWidgets.QPushButton("Connect")
        self.connect_btn.clicked.connect(self.toggle_connect)
        f.addWidget(QtWidgets.QLabel("Port"), 0, 0)
        port_row = QtWidgets.QHBoxLayout()
        port_row.addWidget(self.port_combo, 1)
        port_row.addWidget(self.refresh_ports_btn)
        f.addLayout(port_row, 0, 1)
        f.addWidget(QtWidgets.QLabel("Baud"), 0, 2)
        f.addWidget(self.baud_spin, 0, 3)
        f.addWidget(self.sim_check, 1, 0, 1, 2)
        self.sim_check.setVisible(False)   # hidden in the GUI; still driven by --sim and the tests
        f.addWidget(self.connect_btn, 1, 2, 1, 2)
        self.status_label = QtWidgets.QLabel("not connected")
        self.status_label.setStyleSheet("font-weight:bold")
        self.status_label.setWordWrap(True)
        f.addWidget(self.status_label, 3, 0, 1, 4)
        top.addWidget(g)

        # motor data and hardware: two small tabs next to the connection
        self.top_tabs = QtWidgets.QTabWidget()
        self.top_tabs.setStyleSheet("QTabBar::tab{padding:3px 10px;}")
        g = QtWidgets.QWidget()
        f = QtWidgets.QGridLayout(g)
        f.setContentsMargins(6, 4, 6, 4)
        self.v_rated = spin(1, 100, 24.0, 1, 1, " V")
        self.i_rated = spin(0.1, 50, 9.01, 2, 0.5, " A")
        self.n_rated = spin(100, 30000, 4000, 0, 100, " rpm")
        self.pp = QtWidgets.QSpinBox()
        self.pp.setRange(1, 50)
        self.pp.setValue(4)
        self.pp.setFixedWidth(122)
        self.kv = spin(0, 20000, 0, 0, 10, " rpm/V")
        self.kv.setSpecialValueText("unknown")
        self.kv.setToolTip("optional nameplate Kv: only used to check the pole pairs against the measured back-EMF constant")
        self.n_rated.setToolTip("rated speed = the highest speed the measurement and the tuning run the motor at "
                                "(also limited by the bus voltage and 1 kHz electrical)")
        f.addWidget(QtWidgets.QLabel("Rated voltage (DC)"), 0, 0)
        f.addWidget(self.v_rated, 0, 1)
        f.addWidget(QtWidgets.QLabel("Rated current (peak)"), 0, 2)
        f.addWidget(self.i_rated, 0, 3)
        f.addWidget(QtWidgets.QLabel("Rated speed"), 1, 0)
        f.addWidget(self.n_rated, 1, 1)
        f.addWidget(QtWidgets.QLabel("Pole pairs"), 1, 2)
        f.addWidget(self.pp, 1, 3)
        f.addWidget(QtWidgets.QLabel("Kv (optional)"), 2, 0)
        f.addWidget(self.kv, 2, 1)
        self.derived_label = QtWidgets.QLabel()
        self.derived_label.setWordWrap(True)
        self.derived_label.setStyleSheet("color:#9ab;font-size:11px")
        f.addWidget(self.derived_label, 3, 0, 1, 4)
        for w in (self.v_rated, self.i_rated, self.n_rated):
            w.valueChanged.connect(self._update_derived)
        self.pp.valueChanged.connect(self._update_derived)
        self.top_tabs.addTab(g, "Motor data (nameplate)")
        self.top_tabs.addTab(self._build_hardware_tab(), "Hardware")
        top.addWidget(self.top_tabs)

        # test settings
        g = QtWidgets.QGroupBox("Perturbation / test settings")
        gl = QtWidgets.QGridLayout(g)
        self.axis_combo = QtWidgets.QComboBox()
        self.axis_combo.addItems(["Id (rotor held, d axis)", "Iq (motor spinning, q axis)"])
        self.axis_combo.currentIndexChanged.connect(self._update_derived)
        self.qmode_combo = QtWidgets.QComboBox()
        self.qmode_combo.addItems(["Iq test: rotor locked on d axis (default)", "Iq test: motor spinning (sensorless)"])
        self.qmode_combo.currentIndexChanged.connect(self._update_derived)
        gl.addWidget(QtWidgets.QLabel("Axis"), 0, 0)
        gl.addWidget(self.axis_combo, 0, 1, 1, 3)
        gl.addWidget(self.qmode_combo, 8, 0, 1, 4)
        rows = [("Step amplitude (+-)", "amp", spin(0.05, 2.0, 0.9, 2, 0.1, " A")),
                ("Half period", "half", spin(0.5, 40, 5.0, 1, 0.5, " ms")),
                ("d bias (hold rotor)", "bias", spin(0.2, 3.0, 2.25, 2, 0.25, " A")),
                ("Test speed (q axis)", "rpm", spin(10, 40000, 1000, 0, 100, " rpm"))]
        self.auto_checks = {}
        self.test_spins = {}
        for r, (label, key, w) in enumerate(rows, start=1):
            cb = QtWidgets.QCheckBox("auto")
            cb.setChecked(True)
            cb.toggled.connect(self._update_derived)
            self.auto_checks[key] = cb
            self.test_spins[key] = w
            gl.addWidget(QtWidgets.QLabel(label), r, 0)
            gl.addWidget(w, r, 1)
            gl.addWidget(cb, r, 2)
        self.bw_spin = spin(50, 1000, 400, 0, 25, " Hz")
        self.os_spin = spin(0, 50, 8, 1, 1, " %")
        self.delay_spin = spin(0, 300, 75, 0, 5, " us")
        gl.addWidget(QtWidgets.QLabel("Target bandwidth"), 5, 0)
        gl.addWidget(self.bw_spin, 5, 1)
        gl.addWidget(QtWidgets.QLabel("Max overshoot"), 6, 0)
        gl.addWidget(self.os_spin, 6, 1)
        gl.addWidget(QtWidgets.QLabel("Loop delay (ident.)"), 7, 0)
        gl.addWidget(self.delay_spin, 7, 1)
        colA.addWidget(g)

        # PI parameters
        g = QtWidgets.QGroupBox("PI controller parameters (target firmware)")
        gl = QtWidgets.QGridLayout(g)
        gl.addWidget(QtWidgets.QLabel(""), 0, 0)
        for c, t in enumerate(["Kp [V/A]", "Ki [V/A/s]", "Ti = Kp/Ki"], start=1):
            gl.addWidget(QtWidgets.QLabel(t), 0, c)
        self.kp = {"d": spin(0, 100, 0.2535, 5, 0.01), "q": spin(0, 100, 0.2535, 5, 0.01)}
        self.ki = {"d": spin(0, 5e5, 633.7, 2, 10, width=70), "q": spin(0, 5e5, 633.7, 2, 10, width=70)}
        self.ti = {"d": QtWidgets.QLabel("-"), "q": QtWidgets.QLabel("-")}
        for r, ax in enumerate(("d", "q"), start=1):
            gl.addWidget(QtWidgets.QLabel(f"I{ax}"), r, 0)
            gl.addWidget(self.kp[ax], r, 1)
            gl.addWidget(self.ki[ax], r, 2)
            gl.addWidget(self.ti[ax], r, 3)
            self.kp[ax].valueChanged.connect(self._pi_changed)
            self.ki[ax].valueChanged.connect(self._pi_changed)
        self.read_btn = QtWidgets.QPushButton("Read from target")
        self.write_btn = QtWidgets.QPushButton("Write to target")
        self.revert_btn = QtWidgets.QPushButton("Revert to initial")
        self.read_btn.clicked.connect(self.do_read_gains)
        self.write_btn.clicked.connect(self.do_write_gains)
        self.revert_btn.clicked.connect(self.do_revert_gains)
        gl.addWidget(self.read_btn, 3, 0, 1, 2)
        gl.addWidget(self.write_btn, 3, 2, 1, 2)
        gl.addWidget(self.revert_btn, 4, 0, 1, 2)
        self.auto_apply = QtWidgets.QCheckBox("write immediately while live")
        self.auto_apply.setChecked(True)
        gl.addWidget(self.auto_apply, 4, 2, 1, 2)
        # plant model
        gl.addWidget(QtWidgets.QLabel("Plant model (identified / manual)"), 5, 0, 1, 4)
        self.r_spin = spin(0.001, 200, 0.241, 4, 0.01, " ohm")
        self.ld_spin = spin(0.5, 500000, 102, 2, 5, " uH")
        self.lq_spin = spin(0.5, 500000, 132.5, 2, 5, " uH")
        gl.addWidget(QtWidgets.QLabel("R"), 6, 0)
        gl.addWidget(self.r_spin, 6, 1)
        gl.addWidget(QtWidgets.QLabel("Ld"), 7, 0)
        gl.addWidget(self.ld_spin, 7, 1)
        gl.addWidget(QtWidgets.QLabel("Lq"), 7, 2)
        gl.addWidget(self.lq_spin, 7, 3)
        self.design_btn = QtWidgets.QPushButton("Design PI from R, L @ bandwidth")
        self.design_btn.clicked.connect(self.do_design)
        gl.addWidget(self.design_btn, 8, 0, 1, 4)
        colB.addWidget(g)

        # actions
        g = QtWidgets.QGroupBox("Actions")
        gl = QtWidgets.QGridLayout(g)
        self.cap_btn = QtWidgets.QPushButton("Capture step response")
        self.live_btn = QtWidgets.QPushButton("Live (repeat capture)")
        self.live_btn.setCheckable(True)
        self.tune_sel_btn = QtWidgets.QPushButton("Auto-tune selected axis")
        self.tune_both_btn = QtWidgets.QPushButton("Auto-tune Id + Iq")
        self.stop_btn = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.stop_btn.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.clear_fault_btn = QtWidgets.QPushButton("Clear fault")
        self.cap_btn.clicked.connect(self.do_capture)
        self.live_btn.clicked.connect(self.toggle_live)
        self.tune_sel_btn.clicked.connect(lambda: self.do_autotune(False))
        self.tune_both_btn.clicked.connect(lambda: self.do_autotune(True))
        self.stop_btn.clicked.connect(self.do_stop)
        self.clear_fault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.cap_btn, 0, 0)
        gl.addWidget(self.live_btn, 0, 1)
        gl.addWidget(self.tune_sel_btn, 1, 0)
        gl.addWidget(self.tune_both_btn, 1, 1)
        gl.addWidget(self.stop_btn, 2, 0)
        gl.addWidget(self.clear_fault_btn, 2, 1)
        colA.addWidget(g)
        colA.addStretch(1)
        colB.addStretch(1)

        # ---------------- right column ----------------
        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        self.plot_i = pg.PlotWidget(title="Current step response (triggered on the perturbation edge)")
        self.plot_i.setLabel("left", "Current", "A")
        self.plot_i.setLabel("bottom", "Time", "ms")
        self.plot_i.addLegend(offset=(10, 10))
        self.plot_i.showGrid(x=True, y=True, alpha=0.25)
        self.curve_sp = self.plot_i.plot(pen=pg.mkPen((90, 170, 255), width=2), name="setpoint")
        self.curve_ms = self.plot_i.plot(pen=pg.mkPen((255, 120, 70), width=2), name="measured")
        self.trig_line = pg.InfiniteLine(0, angle=90, pen=pg.mkPen((120, 120, 120), style=QtCore.Qt.DashLine))
        self.plot_i.addItem(self.trig_line)
        self.plot_v = pg.PlotWidget(title="PI output voltage")
        self.plot_v.setLabel("left", "Voltage", "V")
        self.plot_v.setLabel("bottom", "Time", "ms")
        self.plot_v.showGrid(x=True, y=True, alpha=0.25)
        self.plot_v.setXLink(self.plot_i)
        self.curve_v = self.plot_v.plot(pen=pg.mkPen((120, 220, 120), width=2))
        right.addWidget(self.plot_i, 3)
        right.addWidget(self.plot_v, 2)

        self.metrics_label = QtWidgets.QLabel("no capture yet")
        self.metrics_label.setStyleSheet("font-family:Consolas,monospace;font-size:12px;padding:4px")
        self.metrics_label.setTextFormat(QtCore.Qt.RichText)
        right.addWidget(self.metrics_label)
        # the firmware source of the self-commissioning project is never written by this GUI; the path is only read
        # (template for the generated project); not shown in the GUI, kept as a widget so scripts / tests can override it
        self.src_edit = QtWidgets.QLineEdit(fw_source.DEFAULT_CONFIG)
        self.src_edit.setReadOnly(True)
        self.src_edit.setToolTip("mcf_config.h of the self-commissioning project: read only, used as the template of the generated project")
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1000)
        self.log_view.setFixedHeight(92)
        self.log_view.setStyleSheet("font-family:Consolas,monospace;font-size:11px")
        outer.addWidget(self.log_view)
        self._build_speed_page()
        self.rotor_tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self.rotor_tabs, "Rotor position")
        self._build_est_page()
        self._build_hfi_page()
        self._build_hall_page()
        self._build_qei_page()
        self._build_rotor_select_page()
        self._build_export_page()
        self._build_boot_page()
        self._build_x2c_page()
        self._build_board_page()
        self._build_ident_page()
        self._build_turnkey_page()
        self._build_menu()
        self.tabs.setCurrentIndex(0)
        self.tune_tabs.setCurrentIndex(0)

    # ------------------------------------------------------------------ menu, settings windows
    def _build_menu(self):
        """menu bar; the Settings entries open the windows made by _add_settings_page"""
        bar = self.menuBar()
        m = bar.addMenu("&File")
        a = m.addAction("Open firmware &ELF...")
        a.triggered.connect(lambda: self.elf_browse.click())       # does nothing while the button is disabled
        m.addSeparator()
        a = m.addAction("E&xit")
        a.setShortcut("Ctrl+Q")
        a.triggered.connect(self.close)
        m = bar.addMenu("&Settings")
        self.settings_actions = {}
        for title in self.settings_dialogs:
            a = m.addAction(f"{title}...")
            a.triggered.connect(lambda _=False, t=title: self.open_settings_page(t))
            self.settings_actions[title] = a
        m = bar.addMenu("&Help")
        m.addAction("&Documentation").triggered.connect(self.show_documentation)
        m.addAction("&About").triggered.connect(self.show_about)

    def _add_settings_page(self, title: str, page: QtWidgets.QWidget, size=None) -> QtWidgets.QDialog:
        """puts `page` into its own window (not modal: the log and the connection stay usable), opened from the menu"""
        dlg = QtWidgets.QDialog(self, QtCore.Qt.Window)
        dlg.setWindowTitle(f"MC tuner - {title}")
        lay = QtWidgets.QVBoxLayout(dlg)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(page)
        for b in dlg.findChildren(QtWidgets.QPushButton):
            b.setAutoDefault(False)                        # Enter in a text field must not press a button (erase, New ...)
        if size:
            scr = QtWidgets.QApplication.primaryScreen().availableGeometry()
            dlg.resize(min(size[0], scr.width() - 40), min(size[1], scr.height() - 60))
        self.settings_dialogs[title] = dlg
        return dlg

    def open_settings_page(self, title: str):
        dlg = self.settings_dialogs[title]
        dlg.showNormal()
        dlg.raise_()
        dlg.activateWindow()

    def _dialog_parent(self, dlg) -> QtWidgets.QWidget:
        """parent of a message / file box belonging to a settings window"""
        return dlg if dlg.isVisible() else self

    def show_documentation(self):
        path = os.path.join(HERE, "README.md")
        if not (os.path.exists(path) and QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))):
            QtWidgets.QMessageBox.information(self, "Documentation", f"Could not open {path}")

    def show_about(self):
        QtWidgets.QMessageBox.about(self, "About MC tuner",
                                    "MC tuner - motor control commissioning for the floating-point MCAF firmware "
                                    "(mb_float.X) on the MCLV-48V-300W board.")

    def _fill_ports(self):
        current = self.port_combo.currentText()
        self.port_combo.clear()
        found = []
        try:
            from serial.tools import list_ports
            for p in sorted(list_ports.comports(), key=lambda p: p.device):
                found.append(p.device)
                self.port_combo.addItem(p.device)
                self.port_combo.setItemData(self.port_combo.count() - 1, p.description, QtCore.Qt.ToolTipRole)
        except Exception:                                           # noqa: BLE001
            pass
        if current and self.port_combo.findText(current) < 0:
            self.port_combo.addItem(current)
        self.port_combo.setCurrentText(current)
        if hasattr(self, "log_view"):
            self.append_log("COM ports: " + (", ".join(found) if found else "none found"))

    # --------------------------------------------------------- settings
    def _settings(self) -> dict:
        return dict(v=self.v_rated.value(), i=self.i_rated.value(), n=self.n_rated.value(), pp=self.pp.value(), kv=self.kv.value(),
                    bw=self.bw_spin.value(), os=self.os_spin.value(), delay=self.delay_spin.value(),
                    port=self.port_combo.currentText(), elf=self.elf_edit.text(),
                    xdir=self.x_dir.text(), xname=self.x_name.text(), xopt=self.x_opt.currentData(), xoc=self.x_oc.value(),
                    hfi_en=self.h_enable.isChecked(), hfi_pct=self.h_pct.value(),
                    rotor=("hall" if self.rs_hall.isChecked() else "qei" if self.rs_qei.isChecked() else ""),
                    fw_en=self.fw_enabled(), modulation=self.modulation_id(),
                    hall=dict(table=[list(map(int, self.hall_table[0])), list(map(float, self.hall_table[1]))] if self.hall_table else None,
                              pins=[self.hl_pa.value(), self.hl_pb.value(), self.hl_pc.value()], invert=self.hl_inv.value(),
                              offset_deg=self.hl_off.value(), interp=self.hl_interp.isChecked()),
                    qei=dict(cal=[int(self.qei_cal[0]), int(self.qei_cal[1])] if self.qei_cal else None, lines=self.q_lines.value(),
                             swap=self.q_swap.isChecked(), offset_deg=self.q_off.value(), win=self.q_win.value(),
                             filt=self.q_filt.value(), ical=self.q_ical.value()),
                    boot_image=self.b_image.text(), boot_baud=self.b_baud.value(),
                    hw_board=(self.hw_board.path if self.hw_board else ""), hw_custom=list(self.hw_custom), be_dir=getattr(self, "be_dir", ""),
                    x2c=self._x2c_config())

    def _load_settings(self):
        try:
            with open(SETTINGS_FILE) as fh:
                s = json.load(fh)
        except Exception:                                           # noqa: BLE001
            return
        for key, w in (("v", self.v_rated), ("i", self.i_rated), ("n", self.n_rated), ("kv", self.kv), ("bw", self.bw_spin),
                       ("os", self.os_spin), ("delay", self.delay_spin)):
            if key in s:
                w.setValue(s[key])
        if "pp" in s:
            self.pp.setValue(int(s["pp"]))
        if isinstance(s.get("port"), str) and s["port"] and not getattr(self.args, "port", None):
            if self.port_combo.findText(s["port"]) < 0:
                self.port_combo.addItem(s["port"])
            self.port_combo.setCurrentText(s["port"])           # the COM port of the last session (--port overrides it)
        if isinstance(s.get("hfi_pct"), (int, float)):
            self.h_pct.setValue(float(s["hfi_pct"]))
        if "hfi_en" in s:
            self.h_enable.setChecked(bool(s["hfi_en"]))
        hall = s.get("hall") if isinstance(s.get("hall"), dict) else {}
        try:
            tab = hall.get("table")
            if tab and len(tab) == 2 and fw_export.hall_table_ok(tab[0], tab[1])[0]:
                self.hall_table = ([int(v) for v in tab[0]], [float(v) for v in tab[1]])
                self.hl_table_lbl.setText("sector table of an earlier calibration (settings) - calibrate again after a motor change")
            if isinstance(hall.get("invert"), int):
                self.hl_inv.setValue(hall["invert"])
            if isinstance(hall.get("offset_deg"), (int, float)):
                self.hl_off.setValue(float(hall["offset_deg"]))
            if "interp" in hall:
                self.hl_interp.setChecked(bool(hall["interp"]))
        except (TypeError, ValueError):
            pass
        qs = s.get("qei") if isinstance(s.get("qei"), dict) else {}
        try:
            if isinstance(qs.get("lines"), int):
                self.q_lines.setValue(qs["lines"])
            if "swap" in qs:
                self.q_swap.setChecked(bool(qs["swap"]))
            for key, w in (("offset_deg", self.q_off), ("filt", self.q_filt), ("ical", self.q_ical)):
                if isinstance(qs.get(key), (int, float)):
                    w.setValue(float(qs[key]))
            if isinstance(qs.get("win"), int):
                self.q_win.setValue(qs["win"])
            cal = qs.get("cal")
            if cal and len(cal) == 2 and int(cal[1]) in (1, -1):
                self.qei_cal = (int(cal[0]), int(cal[1]))       # the direction stays valid; the zero is found again after power-up
        except (TypeError, ValueError):
            pass
        if "fw_en" in s:
            self.rs_fw.setChecked(bool(s["fw_en"]))
        if s.get("modulation") in modulation.IDS:
            self.rs_mod.setCurrentIndex(modulation.IDS.index(s["modulation"]))
        if s.get("rotor") == "hall":
            self.rs_hall.setChecked(True)
        elif s.get("rotor") == "qei":
            self.rs_qei.setChecked(True)
        if s.get("xdir"):
            self.x_dir.setText(s["xdir"])
        if fw_export.valid_name(s.get("xname", "")):
            self.x_name.setText(s["xname"])
        if isinstance(s.get("xoc"), (int, float)):
            self.x_oc.setValue(float(s["xoc"]))
        if s.get("xopt") in ("1", "2", "3", "s"):
            self.x_opt.setCurrentIndex(self.x_opt.findData(s["xopt"]))
        if s.get("boot_image") and os.path.exists(s["boot_image"]):
            self.b_image.setText(s["boot_image"])
        if isinstance(s.get("boot_baud"), int):
            self.b_baud.setValue(s["boot_baud"])
        if "elf" in s and os.path.exists(s["elf"]) and not self.args.elf:
            self.elf_edit.setText(s["elf"])
        if isinstance(s.get("be_dir"), str) and os.path.isdir(s["be_dir"]):
            self.be_dir = s["be_dir"]
        if isinstance(s.get("hw_custom"), list):
            self.hw_custom = [p for p in s["hw_custom"] if isinstance(p, str) and os.path.exists(p)]
        if isinstance(s.get("hw_board"), str) and os.path.exists(s["hw_board"]):
            self._hw_saved = s["hw_board"]
        self._x2c_apply_config(s.get("x2c"))

    def _save_settings(self):
        try:
            with open(SETTINGS_FILE, "w") as fh:
                json.dump(self._settings(), fh, indent=1)
        except Exception:                                           # noqa: BLE001
            pass

    # --------------------------------------------------------- helpers
    def motor(self) -> MotorParams:
        return MotorParams(self.v_rated.value(), self.i_rated.value(), self.n_rated.value(), self.pp.value(), self.kv.value())

    def q_mode(self) -> str:
        return "locked" if self.qmode_combo.currentIndex() == 0 else "spinning"

    def axis(self) -> str:
        return "d" if self.axis_combo.currentIndex() == 0 else "q"

    def tune_params(self) -> TuneParams:
        auto = {k: c.isChecked() for k, c in self.auto_checks.items()}
        sp = self.test_spins
        return TuneParams(
            bandwidth_hz=self.bw_spin.value(), overshoot_target_pct=self.os_spin.value(),
            amp_a=None if auto["amp"] else sp["amp"].value(),
            halfperiod_s=None if auto["half"] else sp["half"].value() * 1e-3,
            bias_a=None if auto["bias"] else sp["bias"].value(),
            test_rpm=None if auto["rpm"] else sp["rpm"].value(),
            loop_delay_us=self.delay_spin.value(), q_mode=self.q_mode())

    def _update_derived(self, *_):
        m = self.motor()
        sug = suggest_perturbation(m, self.limits, self.axis(), self.q_mode())
        for key, val in (("amp", sug["amp_a"]), ("half", sug["halfperiod_s"] * 1e3),
                         ("bias", sug["bias_a"]), ("rpm", sug["test_rpm"])):
            cb = self.auto_checks[key]
            w = self.test_spins[key]
            needed = not (key == "rpm" and (self.axis() == "d" or self.q_mode() == "locked"))
            w.setEnabled(not cb.isChecked() and needed)
            cb.setEnabled(needed)
            if cb.isChecked():
                w.blockSignals(True)
                w.setValue(val)
                w.blockSignals(False)
        r, l = nameplate_estimate(m)
        f_el = m.rated_speed_rpm / 60.0 * m.pole_pairs
        kp0, ki0 = design_pi(r, l, 200.0)
        self.derived_label.setText(
            f"f_el at rated speed {f_el:.0f} Hz; perturbation +-{sug['amp_a']:.2f} A ({sug['amp_a'] / m.rated_current * 100:.0f} %), "
            f"d bias {sug['bias_a']:.2f} A; nameplate guess R~{r:.2f} ohm, L~{l * 1e6:.0f} uH, seed Kp {kp0:.2f}, Ki {ki0:.0f}")
        self._pi_changed()
        if hasattr(self, "s_auto"):
            self._update_speed_derived()

    def _pi_changed(self, *_):
        for ax in ("d", "q"):
            kp, ki = self.kp[ax].value(), self.ki[ax].value()
            self.ti[ax].setText(f"{kp / ki * 1e3:.3f} ms" if ki > 0 else "-")
        if self.live_active and self.live_kind == "i" and self.auto_apply.isChecked():
            self._live_gain_timer.start() if hasattr(self, "_live_gain_timer") else None

    def append_log(self, text: str):
        self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def browse_elf(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self._dialog_parent(self.boot_dlg), "Firmware ELF", os.path.dirname(self.elf_edit.text()),
                                                      "ELF (*.elf);;All files (*)")
        if fn:
            self.elf_edit.setText(fn)

    # ----------------------------------------------------- busy handling
    def _set_connected(self, on: bool):
        self.connected = on
        self.connect_btn.setText("Disconnect" if on or getattr(self, "_x2c_own", None) is not None else "Connect")
        self._set_busy(False)

    def _set_busy(self, busy: bool):
        self.busy = busy
        c = self.connected
        for w in (self.read_btn, self.write_btn, self.revert_btn, self.cap_btn, self.tune_sel_btn,
                  self.tune_both_btn, self.clear_fault_btn):
            w.setEnabled(c and not busy)
        self.live_btn.setEnabled(c and (not busy or (self.live_active and self.live_kind == "i")))
        for w in self.speed_btns:
            w.setEnabled(c and not busy)
        for w in self.est_btns:
            w.setEnabled(c and not busy)
        for w in self.ident_btns:
            w.setEnabled(c and not busy)
        if hasattr(self, "mxml_load_btn"):
            self.mxml_load_btn.setEnabled(not busy)        # also offline; not while a measurement fills the results
        self.stop_btn_m.setEnabled(c)
        for w in self.tk_btns:
            w.setEnabled(c and not busy)
        # not connected: Run turnkey connects first (and loads the harness with the boot loader when it is missing)
        self.tk_run_btn.setEnabled(not busy and not (getattr(self, "_boot_job", None) is not None and self._boot_job.isRunning()))
        self.tk_stop_btn.setEnabled(c)
        for w in self.est_write_btns:
            w.setEnabled(c and not busy and self.est_supported)
        self.live_btn_e.setEnabled(c and (not busy or (self.live_active and self.live_kind == "e")))
        self.stop_btn_e.setEnabled(c)
        self.live_btn_w.setEnabled(c and (not busy or (self.live_active and self.live_kind == "w")))
        self.stop_btn.setEnabled(c)
        self.stop_btn_w.setEnabled(c)
        self.connect_btn.setEnabled(not busy or self.live_active)
        if hasattr(self, "hfi_btns"):
            self._set_hfi_buttons()
        if hasattr(self, "hall_btns"):
            self._set_hall_buttons()
        if hasattr(self, "qei_btns"):
            self._set_qei_buttons()

    def run_job(self, fn: Callable[[], object], on_done: Optional[Callable[[object], None]] = None,
                what: str = "", on_fail: Optional[Callable[[str], None]] = None):
        if self.job is not None and self.job.isRunning():
            self.append_log("busy - wait for the current operation or press STOP")
            return
        if self.poll_job is not None and self.poll_job.isRunning():
            self.poll_job.wait(3000)                      # never two users of the serial line
        self._x2c_wait()                                  # nor the pyX2Cscope tab
        self.tuner.cancel = False
        self._set_busy(True)
        self.job = Job(fn, self)

        def finished(ok: bool, msg: str, res):
            self.ident_active = False
            self._set_busy(False)
            if ok:
                if on_done:
                    on_done(res)
            else:
                self.append_log(("STOPPED: " if "stopped by user" in msg else "ABORTED: ") + msg)
                if on_fail:
                    on_fail(msg)
            if self.live_active:
                self.live_active = False
                self.live_btn.setChecked(False)
                self.live_btn_w.setChecked(False)
                self.live_btn_e.setChecked(False)
            self.poll_status()
        self.job.done.connect(finished)
        self.job.start()

    # ------------------------------------------------------- connection
    def toggle_connect(self):
        if self.connected:
            self.disconnect_target()
        elif self._x2c_own is not None:                    # firmware without harness, connected for the pyX2Cscope tab
            self._x2c_close_own()
        else:
            self.connect_target()

    def _after_boot_load(self, image_path: str, verified: bool):
        """a firmware was loaded with the boot loader: a generated project (no tuner harness) is connected right away for the
        pyX2Cscope tab (Connect identifies it by its code CRC and loads its ELF)"""
        if not verified or self.sim_check.isChecked() or self.connected or self._x2c_own is not None:
            return
        harness_dir = os.path.normcase(os.path.dirname(os.path.abspath(DEFAULT_ELF)))
        if os.path.normcase(os.path.dirname(os.path.abspath(image_path))) == harness_dir:
            return                                         # the harness: tuning continues with Connect as usual
        self.tabs.setCurrentWidget(self._x2c_page)
        self.append_log(f"generated firmware {os.path.basename(image_path)} loaded: connecting for the pyX2Cscope tab ...")
        QtCore.QTimer.singleShot(300, self.connect_target)

    def _elf_candidates(self) -> list:
        """ELFs the firmware on the chip may belong to: connection bar, firmware loaded last, export project, harness,
        generated/*.X"""
        extra = [self.elf_edit.text(), getattr(self, "_running_elf", "")]
        try:
            extra += sorted(glob.glob(os.path.join(self._export_project_dir(), "out", "*", "*.elf")))
        except Exception:                                  # noqa: BLE001
            pass
        return boot_update.known_elfs(*extra)

    def connect_target(self, then: Optional[Callable[[bool], None]] = None):
        """then(True) once the tuner is connected to the harness; then(False) for a failure or firmware without harness"""
        self._save_settings()
        self._x2c_close_own()                              # the pyX2Cscope tab's own connection holds the port
        if self.sim_check.isChecked():
            be: core.Backend = SimBackend()
        else:
            be = HardwareBackend(self.port_combo.currentText(), self.elf_edit.text(), self.baud_spin.value(),
                                 self.limits)
        candidates = self._elf_candidates()
        self.backend = be
        self.tuner = QeiTuner(be, self.motor(), self.limits, log=self.bridge.log.emit)
        self.tuner.on_capture = self.bridge.capture.emit
        self.append_log(f"connecting to {'simulator' if self.sim_check.isChecked() else self.port_combo.currentText()} ...")
        self._set_busy(True)
        self.connect_btn.setEnabled(False)

        def work():
            ident = None
            if isinstance(be, HardwareBackend):
                # which firmware runs? its code CRC (image header in flash) selects the ELF: harness or a generated project
                crc = boot_update.running_code_crc(be.port, be.baud)
                ident = boot_update.elf_for_code_crc(crc, candidates) if crc is not None else None
                if ident:
                    be.elf = ident
                elif not os.path.exists(be.elf):
                    raise TunerAbort("ELF file not found and the firmware on the chip is none of the known builds - choose its "
                                     "ELF in Settings > Boot loader")
            be.connect()
            try:
                self._check_firmware(be)
            except (TunerAbort, KeyError, TypeError, ValueError):
                if ident:                                  # known build without test harness: pyX2Cscope tab only
                    return ("monitor", ident)
                raise
            ep = self.tuner.read_est_params() if self.tuner.has_est_params() else None
            return (self.tuner.read_gains(), self.tuner.read_speed_gains(), ep, self.tuner.has_hfi(), self.tuner.has_hall(), self.tuner.has_qei())

        def done(res):
            if res[0] == "monitor":
                self.backend = None
                self.tuner = None
                self._set_connected(False)
                self._x2c_attach_monitor(be, res[1])
                if then is not None:
                    then(False)
                return
            if isinstance(be, HardwareBackend) and os.path.normcase(be.elf) != os.path.normcase(self.elf_edit.text()):
                self.append_log(f"firmware on the chip identified: {be.elf}")
                self.elf_edit.setText(be.elf)
            g, gw, ep, hfi, hall, qei = res
            self.est_supported = ep is not None
            self.hfi_supported = bool(hfi)
            self.hall_supported = bool(hall)
            self.qei_supported = bool(qei)
            self._set_qei_buttons()
            self._set_hfi_buttons()
            self._set_hall_buttons()
            self.est_at_connect = dict(ep) if ep else None
            if ep:
                self._show_est_params(ep)
            else:
                self.append_log("note: the firmware on the chip has no run-time estimator parameters - the estimator tab can measure but not write; build and flash the updated firmware to enable writing")
            self.gains_at_connect = dict(g)
            self.speed_gains_at_connect = dict(gw)
            self._show_gains(g)
            self._show_speed_gains(gw)
            self._set_connected(True)
            self.status_timer.start()
            self.append_log("connected, gains read from the target")
            self.poll_status()
            if then is not None:
                then(True)

        job = Job(work, self)
        self.job = job

        def finished(ok, msg, res):
            self.connect_btn.setEnabled(True)
            if ok:
                done(res)
            else:
                self.append_log(f"connect failed: {msg}")
                try:                                       # release the port (e.g. the ELF check failed after X2Cscope opened it)
                    be.disconnect()
                except Exception:                          # noqa: BLE001
                    pass
                self.backend = None
                self.tuner = None
                self._set_connected(False)
                self.backend = None
                if then is not None:
                    then(False)
        job.done.connect(finished)
        job.start()

    def _check_firmware(self, be):
        """Make sure the firmware on the chip is the harness build the ELF belongs to."""
        if isinstance(be, SimBackend):
            return
        mode = be.read(FW.OP_MODE)
        avg = be.read("mcf.test.avg.sampleCount")
        if int(mode) != core.OM_NORMAL or int(avg) != 256:
            raise TunerAbort("the firmware on the chip does not match this ELF (test harness missing - e.g. a generated project "
                             "runs). Load mb_float.X with the boot loader first: Settings > Boot loader -> Harness build -> Update firmware.")

    def disconnect_target(self):
        self.status_timer.stop()
        if self.live_active and self.tuner:
            self.tuner.cancel = True
        be, tuner = self.backend, self.tuner
        if self.poll_job is not None and self.poll_job.isRunning():
            self.poll_job.wait(3000)
        self._x2c_wait()

        def work():
            if tuner:
                tuner.safe_state()
            if be:
                be.disconnect()

        job = Job(work, self)
        self.job = job
        job.done.connect(lambda *_: (self._set_connected(False), self.status_label.setText("not connected"),
                                     self.append_log("disconnected")))
        job.start()
        self.backend = self.tuner = None

    def poll_status(self):
        if not self.connected or self.tuner is None:
            return
        if self.job is not None and self.job.isRunning():
            return                                            # the worker owns the serial line
        if self.poll_job is not None and self.poll_job.isRunning():
            return
        if self._x2c_job is not None and self._x2c_job.isRunning():
            self._x2c_poll_pending = True                 # the pyX2Cscope tab polls after its transfer
            return
        be = self.backend

        def work():
            vals = (be.read(FW.STATE), be.read(FW.VDC), be.read(FW.FAULTS))
            if any(v is None for v in vals):           # no reply (board reset / powered off / port busy)
                return None
            return (int(vals[0]), float(vals[1]), int(vals[2]))

        def show(res):
            if res is None:
                self.status_label.setText("no response from the board - check power and the COM port (Disconnect / Connect)")
                self.status_label.setStyleSheet("font-weight:bold;color:#e66")
                return
            st, vdc, flt = res
            txt = f"state {State.name(st)}   Vdc {vdc:.1f} V"
            if flt:
                txt += f"   FAULT: {core.fault_text(flt)}"
            self.status_label.setText(txt)
            self.status_label.setStyleSheet("font-weight:bold;color:%s" % ("#e66" if st == State.FAULT else "#7d7"))

        job = Job(work, self)
        job.done.connect(lambda ok, msg, res: show(res) if ok else None)
        self.poll_job = job
        job.start()

    # ------------------------------------------------------------ gains
    def _show_gains(self, g: dict):
        for ax in ("d", "q"):
            self.kp[ax].blockSignals(True)
            self.ki[ax].blockSignals(True)
            self.kp[ax].setValue(g[f"kp_{ax}"])
            self.ki[ax].setValue(g[f"ki_{ax}"])
            self.kp[ax].blockSignals(False)
            self.ki[ax].blockSignals(False)
        self._pi_changed()

    def do_read_gains(self):
        t = self.tuner
        self.run_job(lambda: t.read_gains(), self._show_gains)

    def do_write_gains(self):
        t = self.tuner
        vals = {ax: (self.kp[ax].value(), self.ki[ax].value()) for ax in ("d", "q")}

        def work():
            for ax, (kp, ki) in vals.items():
                t.write_gains(ax, kp, ki)
            return t.read_gains()

        def done(g):
            self._show_gains(g)
            self.append_log("gains written: " + ", ".join(
                f"I{ax}: Kp={g['kp_' + ax]:.4f} Ki={g['ki_' + ax]:.1f}" for ax in ("d", "q")))
        self.run_job(work, done)

    def do_revert_gains(self):
        if self.gains_at_connect:
            self._show_gains(self.gains_at_connect)
            self.do_write_gains()

    def do_design(self):
        bw = self.bw_spin.value()
        r = self.r_spin.value()
        for ax, l in (("d", self.ld_spin.value()), ("q", self.lq_spin.value())):
            kp, ki = design_pi(r, l * 1e-6, bw)
            self.kp[ax].setValue(kp)
            self.ki[ax].setValue(ki)
        self.append_log(f"designed PI for {bw:.0f} Hz from R={r:.3f} ohm, Ld={self.ld_spin.value():.0f} uH, "
                        f"Lq={self.lq_spin.value():.0f} uH (not written yet - press 'Write to target')")

    # ---------------------------------------------------------- capture
    def on_capture(self, res):
        if isinstance(res, CoggingResult):
            self._show_cogging(res)
            return
        if self.turnkey_active:
            self._tk_trace(res)
        if self.ident_active:
            self._ident_trace(res)
        if getattr(res, "axis", "") in ("f", "b"):        # friction points / I-f back-EMF: identification plots only
            return
        if getattr(res, "axis", "") == "w":
            self.on_speed_capture(res)
            return
        if getattr(res, "axis", "") == "e":
            self.on_est_capture(res)
            return
        self.last_result = res
        cap = res.capture
        d = res.axis == "d"
        sp = cap.data[FW.ICMD_D if d else FW.ICMD_Q]
        ms = cap.data[FW.I_D if d else FW.I_Q]
        vv = cap.data[FW.V_D if d else FW.V_Q]
        t = cap.t * 1e3
        self.curve_sp.setData(t, sp, stepMode=False)
        self.curve_ms.setData(t, ms)
        self.curve_v.setData(t, vv)
        self.plot_i.setTitle(f"I{res.axis} step response   Kp={res.kp:.4f} V/A   Ki={res.ki:.1f} V/A/s")
        self.plot_v.setTitle(f"PI output voltage V{res.axis}")
        m, i = res.metrics, res.ident
        rows = []
        if m and m.ok:
            rows.append(f"rise 10-90 %: <b>{m.rise_time_s * 1e3:.2f} ms</b> &nbsp; overshoot: <b>{m.overshoot_pct:.1f} %</b>"
                        f" &nbsp; settling 5 %: <b>{m.settling_time_s * 1e3:.2f} ms</b> &nbsp; "
                        f"steady error: <b>{m.steady_error_pct:.1f} %</b> &nbsp; step: {m.step_a:.2f} A &nbsp; "
                        f"edges: {m.n_edges}")
        else:
            rows.append(f"<span style='color:#e88'>step analysis: {m.message if m else 'n/a'}</span>")
        if res.predicted and res.predicted.ok:
            pm = res.predicted
            rows.append(f"<span style='color:#9c9'>design prediction (ideal plant): rise {pm.rise_time_s * 1e3:.2f} ms, "
                        f"overshoot {pm.overshoot_pct:.1f} %, settling {pm.settling_time_s * 1e3:.2f} ms</span>")
        if i and i.ok:
            extra = ""
            if math.isfinite(i.dead_v):
                extra = f" &nbsp; dead-time {i.dead_v:.2f} V"
            if math.isfinite(i.kb):
                extra += f" &nbsp; speed back-EMF kb {i.kb:.0f} V/(A*s)"
            rows.append(f"identified R = <b>{i.r:.4f} ohm</b>{' (from d axis)' if i.r_fixed else ''} &nbsp; "
                        f"L{res.axis} = <b>{i.l * 1e6:.1f} uH</b> &nbsp; delay {i.delay_s * 1e6:.0f} us{extra}")
            self.last_ident[res.axis] = i
            if not i.r_fixed:
                self.r_spin.setValue(i.r)
            (self.ld_spin if d else self.lq_spin).setValue(i.l * 1e6)
        self.metrics_label.setText("<br>".join(rows))

    def do_capture(self):
        t, tp, ax = self.tuner, self.tune_params(), self.axis()
        t.motor = self.motor()
        self.append_log(f"capturing I{ax} step response ...")
        self.run_job(lambda: t.capture_step(ax, tp), lambda r: self.append_log("capture done"))

    def do_autotune(self, both: bool):
        t, tp = self.tuner, self.tune_params()
        t.motor = self.motor()
        axes = ["d", "q"] if both else [self.axis()]
        self.append_log(f"auto-tune {' + '.join('I' + a for a in axes)} at {tp.bandwidth_hz:.0f} Hz target bandwidth ...")

        def done(results):
            g = t.read_gains()
            self._show_gains(g)
            self.append_log("auto-tune finished: " + ", ".join(
                f"I{a}: Kp={r.kp:.4f} V/A Ki={r.ki:.1f} V/A/s" for a, r in results.items()))
        self.run_job(lambda: t.autotune(axes, tp), done)

    # -------------------------------------------------------------- live
    def toggle_live(self, on: bool):
        if on:
            t, tp, ax = self.tuner, self.tune_params(), self.axis()
            t.motor = self.motor()
            self.live_cmds = queue.Queue()
            self._live_gain_timer = QtCore.QTimer(self)
            self._live_gain_timer.setSingleShot(True)
            self._live_gain_timer.setInterval(350)
            self._live_gain_timer.timeout.connect(self._push_live_gains)
            cmds = self.live_cmds

            def drain():
                out = []
                while True:
                    try:
                        out.append(cmds.get_nowait())
                    except queue.Empty:
                        return out

            self.live_active, self.live_kind = True, "i"
            self.append_log(f"live mode on I{ax}: edit Kp/Ki and watch the response. Press the button again to stop.")
            self.run_job(lambda: t.live(ax, tp, drain), lambda r: self.append_log("live mode ended"))
            self.live_btn.setEnabled(True)
        else:
            if self.tuner:
                self.tuner.cancel = True

    def _push_live_gains(self):
        ax = self.axis()
        self.live_cmds.put(("gains", ax, self.kp[ax].value(), self.ki[ax].value()))


    # ================================================================ hardware tab (board file, small tab next to the motor data)
    def _build_hardware_tab(self):
        """motorBench custom board files (../hardware/boards + files added here): the board the firmware projects are built
        for.  Applying rewrites mb_float.X and bootloader.X for the board's device and values (hardware.py)."""
        self.hw_custom: list = []
        self.hw_board: Optional[hardware.Board] = None
        self._hw_saved: Optional[str] = None
        page = QtWidgets.QWidget()
        gl = QtWidgets.QGridLayout(page)
        gl.setContentsMargins(6, 4, 6, 4)
        gl.setVerticalSpacing(3)
        self.hw_combo = QtWidgets.QComboBox()
        self.hw_combo.setToolTip("Hardware file (motorBench custom board format, *.yaml): the board and the DIM the firmware "
                                 "projects are built for. Supported: MCLV-48V-300W with the dsPIC33AK128MC106 or the "
                                 "dsPIC33AK512MC510 DIM; a custom file may change the scaling and the limits only")
        self.hw_combo.setMinimumWidth(260)
        self.hw_add_btn = QtWidgets.QPushButton("Add...")
        self.hw_add_btn.setToolTip("Add a custom board file exported from motorBench (*.yaml)")
        self.hw_remove_btn = QtWidgets.QPushButton("Remove")
        self.hw_remove_btn.setToolTip("Remove the selected custom board file from the list (the file stays on disk)")
        self.hw_info = QtWidgets.QLabel("")
        self.hw_info.setWordWrap(True)
        self.hw_info.setTextFormat(QtCore.Qt.RichText)
        self.hw_info.setStyleSheet("font-size:11px")
        self.hw_status = QtWidgets.QLabel("")
        self.hw_status.setWordWrap(True)
        self.hw_status.setTextFormat(QtCore.Qt.RichText)
        self.hw_status.setStyleSheet("font-size:11px")
        self.hw_apply_btn = QtWidgets.QPushButton("Apply to firmware")
        self.hw_apply_btn.setToolTip("Rewrites the self-commissioning project mb_float.X and the boot loader bootloader.X for "
                                     "this board (device files, linker script, current / voltage scaling, dead time) and "
                                     "builds them. The generated projects take the device files from mb_float.X.")
        gl.addWidget(QtWidgets.QLabel("Board"), 0, 0)
        gl.addWidget(self.hw_combo, 0, 1)
        gl.addWidget(self.hw_add_btn, 0, 2)
        gl.addWidget(self.hw_remove_btn, 0, 3)
        gl.addWidget(self.hw_info, 1, 0, 1, 4)
        gl.addWidget(self.hw_status, 2, 0, 1, 3)
        gl.addWidget(self.hw_apply_btn, 2, 3)
        gl.setColumnStretch(1, 1)
        gl.setRowStretch(3, 1)
        self.hw_combo.currentIndexChanged.connect(self._hw_changed)
        self.hw_add_btn.clicked.connect(lambda: self.do_hw_add())
        self.hw_remove_btn.clicked.connect(self.do_hw_remove)
        self.hw_apply_btn.clicked.connect(lambda: self.do_hw_apply())
        return page

    def _hw_fill(self, select: Optional[str] = None):
        """board list: the supported boards, then the custom files; select a path (default: the board mb_float.X is
        built for, else the file of its device)"""
        if select is None:
            mk = hardware.project_board(hardware.MB_FLOAT)
            select = mk.get("board_file") if mk.get("board_file") and os.path.exists(mk.get("board_file")) else None
        if select is None:
            dev = (hardware.project_device(hardware.MB_FLOAT) or "").lower()
            for p in hardware.builtin_board_paths():
                if dev and dev in os.path.basename(p).lower():
                    select = p
                    break
        self.hw_combo.blockSignals(True)
        self.hw_combo.clear()
        for p in hardware.builtin_board_paths() + [c for c in self.hw_custom if os.path.exists(c)]:
            try:
                b = hardware.load_board(p)
                self.hw_combo.addItem(b.label, p)
            except hardware.BoardError as exc:
                self.hw_combo.addItem(f"{os.path.basename(p)} (unreadable)", p)
                self.hw_combo.setItemData(self.hw_combo.count() - 1, str(exc), QtCore.Qt.ToolTipRole)
        idx = 0
        for i in range(self.hw_combo.count()):
            if select and os.path.normcase(os.path.abspath(self.hw_combo.itemData(i))) == os.path.normcase(os.path.abspath(select)):
                idx = i
        self.hw_combo.setCurrentIndex(idx)
        self.hw_combo.blockSignals(False)
        self._hw_changed()

    def _hw_changed(self, *_):
        path = self.hw_combo.currentData()
        self.hw_board = None
        if not path:
            return
        try:
            b = hardware.load_board(path)
        except hardware.BoardError as exc:
            self.hw_info.setText(f"<span style='color:#e77'>{exc}</span>")
            self.hw_apply_btn.setEnabled(False)
            self.hw_remove_btn.setEnabled(path in self.hw_custom)
            return
        self.hw_board = b
        errors, warnings = hardware.check_board(b)
        fmt = lambda v, d=1: "-" if not math.isfinite(v) else f"{v:.{d}f}"      # noqa: E731
        info = (f"<b>{b.device}</b> &nbsp; DC link {fmt(b.vdc_min, 0)}-{fmt(b.vdc_max, 0)} V, current full scale "
                f"{fmt(b.i_fullscale, 2)} A, voltage full scale {fmt(b.v_fullscale)} V, rating {fmt(b.i_continuous)} A "
                f"continuous / {fmt(b.i_peak)} A peak, dead time {fmt(b.dead_time[2] * 1e9, 0)} ns")
        info += "".join(f"<br><span style='color:#e77'>{e}</span>" for e in errors)
        info += "".join(f"<br><span style='color:#e9a'>{w}</span>" for w in warnings)
        self.hw_info.setText(info)
        self.hw_info.setToolTip(b.description + "\n" + b.path)
        self.hw_apply_btn.setEnabled(not errors)
        self.hw_remove_btn.setEnabled(path in self.hw_custom)
        # limits of the GUI from the board
        if math.isfinite(b.i_fullscale) and hasattr(self, "x_oc"):
            self.x_oc.setMaximum(round(b.i_fullscale, 1))
            self.x_oc.setToolTip(f"Phase peak current trip: software fault and hardware window comparator (CMP3). "
                                 f"{b.i_fullscale:.2f} A = full scale of the current sensing of {b.name}")
        if math.isfinite(b.i_fullscale):
            self.i_rated.setMaximum(round(b.i_fullscale, 2))
            self.i_rated.setToolTip(f"rated (peak) phase current of the motor; at most the board's current full scale "
                                    f"{b.i_fullscale:.2f} A")
        if math.isfinite(b.vdc_max):
            self.v_rated.setMaximum(b.vdc_max)
            self.v_rated.setToolTip(f"DC supply voltage of the test; {b.name}: {fmt(b.vdc_min, 0)} ... {fmt(b.vdc_max, 0)} V")
        try:
            hall = hardware.device_info(b.device)["hall"]
            if hasattr(self, "hl_group"):
                self.hl_group.setTitle(f"Hall inputs (PORT {hall['port']} bit numbers; {hall['note']})")
                for w, v in zip((self.hl_pa, self.hl_pb, self.hl_pc), hall["pins"]):
                    w.setValue(int(v))
        except (hardware.BoardError, KeyError):
            pass
        self._hw_update_status()

    def _hw_update_status(self):
        b = self.hw_board
        if b is None:
            self.hw_status.setText("")
            return
        ok, why = hardware.firmware_matches(b)
        if ok:
            self.hw_status.setText("<span style='color:#7d7'>mb_float.X and bootloader.X are built for this board</span>")
        else:
            self.hw_status.setText(f"<span style='color:#e9a'>{why} - Apply to firmware rewrites them for this board</span>")

    def do_hw_add(self, path: Optional[str] = None):
        if path is None:
            start = os.path.dirname(self.hw_custom[-1]) if self.hw_custom else os.path.expanduser("~")
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Add motorBench board file", start,
                                                            "motorBench board file (*.yaml *.yml)")
            if not path:
                return
        try:
            b = hardware.load_board(path)
        except hardware.BoardError as exc:
            QtWidgets.QMessageBox.warning(self, "Board file", str(exc))
            return
        path = os.path.abspath(path)
        if path not in self.hw_custom and not b.builtin:
            self.hw_custom.append(path)
        self._hw_fill(path)
        errors, _w = hardware.check_board(b)
        self.append_log(f"board file {os.path.basename(path)}: {b.name} ({b.device})"
                        + (f" - not usable: {'; '.join(errors)}" if errors else ""))
        self._save_settings()

    def do_hw_remove(self):
        path = self.hw_combo.currentData()
        if path in self.hw_custom:
            self.hw_custom.remove(path)
            self._hw_fill()
            self._save_settings()

    def do_hw_apply(self, build: Optional[bool] = None, ask: bool = True):
        """rewrite mb_float.X and bootloader.X for the selected board, then (optionally) build both"""
        b = self.hw_board
        if b is None:
            return
        errors, _w = hardware.check_board(b)
        if errors:
            QtWidgets.QMessageBox.warning(self, "Hardware", "\n".join(errors))
            return
        old_dev = hardware.project_device(hardware.MB_FLOAT)
        if ask:
            msg = (f"Rewrite mb_float.X and bootloader.X for\n{b.name} ({b.device})?\n\n"
                   "Device files (MCC drivers, pins, clock, configuration bits), linker script, current / voltage scaling "
                   "and dead time are replaced in the MPLAB VS Code projects.")
            if old_dev and old_dev.lower() != b.device.lower():
                msg += (f"\n\nThe device changes ({old_dev} -> {b.device}): put the {b.device} DIM on the board and program "
                        "the boot loader + harness once with the programmer (Settings > Boot loader -> Program boot loader + "
                        "application). The connection is closed.")
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, "Hardware", msg, parent=self)
            b_build = box.addButton("Apply and build", QtWidgets.QMessageBox.AcceptRole)
            b_only = box.addButton("Apply only", QtWidgets.QMessageBox.AcceptRole)
            box.addButton(QtWidgets.QMessageBox.Cancel)
            box.exec_()
            if box.clickedButton() not in (b_build, b_only):
                return
            build = box.clickedButton() is b_build
        if old_dev and old_dev.lower() != b.device.lower() and self.connected:
            self.toggle_connect()                                       # the firmware on the chip no longer matches
        log = self.bridge.log.emit
        self.hw_apply_btn.setEnabled(False)
        self.hw_status.setText("applying ...")

        def work():
            res = hardware.apply_to_firmware(b, log)
            built = {}
            if build:
                log("building mb_float.X ...")
                built["mb_float.X"] = fw_export.build_project(hardware.MB_FLOAT)
                log("building bootloader.X ...")
                built["bootloader.X"] = boot_update.build_bootloader(log)
            return res, built
        job = Job(work, self)
        self._hw_job = job

        def finished(ok, msg, res):
            self.hw_apply_btn.setEnabled(True)
            if not ok:
                self.append_log(f"hardware: apply FAILED: {msg}")
                self._hw_update_status()
                return
            changed, built = res
            for proj, ch in changed.items():
                self.append_log(f"{proj}: " + (", ".join(ch) if ch else "already built for this board"))
            for proj, (good, out) in built.items():
                mem = [ln.strip() for ln in out.splitlines() if "Total" in ln and "memory used" in ln]
                errs = [ln for ln in out.splitlines() if "error" in ln.lower()][:4] or [out.strip()[-300:]]
                self.append_log(f"{proj} build " + ("OK: " + "; ".join(mem) if good else "FAILED: " + " | ".join(errs)))
            if "mb_float.X" in built and built["mb_float.X"][0]:
                elf = mplab_project.image_path(hardware.MB_FLOAT, ".elf")
                if os.path.exists(elf):
                    self.elf_edit.setText(elf)
            self._hw_update_status()
            self._save_settings()
        job.done.connect(finished)
        job.start()

    # ================================================================ speed loop tab
    def _build_speed_page(self):
        page = QtWidgets.QWidget()
        self.tune_tabs.addTab(page, "Speed loop")
        root = QtWidgets.QHBoxLayout(page)
        colA, colB = self._two_columns(root)

        info = QtWidgets.QLabel(
            "The motor runs sensorless in closed loop at the test speed. A square-wave speed perturbation "
            "(test harness) is added to the speed command; the scope is triggered on its edge and records the "
            "slew-limited reference, the estimated speed and the iq command of the speed PI.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9ab")
        colA.addWidget(info)

        g = QtWidgets.QGroupBox("Speed perturbation / test settings")
        gl = QtWidgets.QGridLayout(g)
        rows = [("Test speed", "base", spin(10, 40000, 1200, 0, 100, " rpm")),
                ("Step amplitude (+-)", "amp", spin(5, 3000, 40, 0, 5, " rad/s el")),
                ("Half period", "half", spin(50, 500, 200, 0, 10, " ms"))]
        self.s_auto, self.s_spins = {}, {}
        for r, (label, key, w) in enumerate(rows):
            cb = QtWidgets.QCheckBox("auto")
            cb.setChecked(True)
            cb.toggled.connect(self._update_speed_derived)
            self.s_auto[key], self.s_spins[key] = cb, w
            gl.addWidget(QtWidgets.QLabel(label), r, 0)
            gl.addWidget(w, r, 1)
            gl.addWidget(cb, r, 2)
        self.amp_rpm_label = QtWidgets.QLabel()
        self.amp_rpm_label.setStyleSheet("color:#9ab")
        self.amp_rpm_label.setWordWrap(True)
        gl.addWidget(self.amp_rpm_label, 3, 0, 1, 3)
        self.sbw_spin = spin(2, 40, 15, 1, 1, " Hz")
        self.sratio_spin = spin(2, 20, 6, 1, 0.5, "")
        self.sos_spin = spin(0, 60, 15, 1, 1, " %")
        gl.addWidget(QtWidgets.QLabel("Target bandwidth"), 4, 0)
        gl.addWidget(self.sbw_spin, 4, 1)
        gl.addWidget(QtWidgets.QLabel("wc / wi (integral ratio)"), 5, 0)
        gl.addWidget(self.sratio_spin, 5, 1)
        gl.addWidget(QtWidgets.QLabel("Max overshoot"), 6, 0)
        gl.addWidget(self.sos_spin, 6, 1)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Speed PI (Kp: A per rad/s el, Ki: per s)")
        gl = QtWidgets.QGridLayout(g)
        for c, t in enumerate(["Kp", "Ki", "Ti = Kp/Ki"], start=1):
            gl.addWidget(QtWidgets.QLabel(t), 0, c)
        self.kp_w = spin(0, 5, 0.0141, 6, 0.001)
        self.ki_w = spin(0, 2000, 0.235, 4, 0.01, width=70)
        self.ti_w = QtWidgets.QLabel("-")
        gl.addWidget(QtWidgets.QLabel("speed"), 1, 0)
        gl.addWidget(self.kp_w, 1, 1)
        gl.addWidget(self.ki_w, 1, 2)
        gl.addWidget(self.ti_w, 1, 3)
        self.kp_w.valueChanged.connect(self._speed_pi_changed)
        self.ki_w.valueChanged.connect(self._speed_pi_changed)
        self.sread_btn = QtWidgets.QPushButton("Read from target")
        self.swrite_btn = QtWidgets.QPushButton("Write to target")
        self.srevert_btn = QtWidgets.QPushButton("Revert to initial")
        self.sread_btn.clicked.connect(self.do_read_speed_gains)
        self.swrite_btn.clicked.connect(self.do_write_speed_gains)
        self.srevert_btn.clicked.connect(self.do_revert_speed_gains)
        gl.addWidget(self.sread_btn, 2, 0, 1, 2)
        gl.addWidget(self.swrite_btn, 2, 2, 1, 2)
        gl.addWidget(self.srevert_btn, 3, 0, 1, 2)
        self.auto_apply_w = QtWidgets.QCheckBox("write immediately while live")
        self.auto_apply_w.setChecked(True)
        gl.addWidget(self.auto_apply_w, 3, 2, 1, 2)
        gl.addWidget(QtWidgets.QLabel("Plant model (identified / manual):  w' = a*iq - b*w"), 4, 0, 1, 4)
        self.a_spin = spin(100, 300000, 7400, 0, 100, "")
        self.b_spin = spin(0, 300, 1.5, 2, 0.5, "")
        gl.addWidget(QtWidgets.QLabel("a (rad/s^2 per A)"), 5, 0)
        gl.addWidget(self.a_spin, 5, 1)
        gl.addWidget(QtWidgets.QLabel("b (1/s)"), 6, 0)
        gl.addWidget(self.b_spin, 6, 1)
        self.j_label = QtWidgets.QLabel("")
        self.j_label.setStyleSheet("color:#9ab")
        self.j_label.setWordWrap(True)
        gl.addWidget(self.j_label, 7, 0, 1, 4)
        self.sdesign_btn = QtWidgets.QPushButton("Design speed PI from a @ bandwidth")
        self.sdesign_btn.clicked.connect(self.do_design_speed)
        gl.addWidget(self.sdesign_btn, 8, 0, 1, 4)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("Actions")
        gl = QtWidgets.QGridLayout(g)
        self.scap_btn = QtWidgets.QPushButton("Capture step response")
        self.live_btn_w = QtWidgets.QPushButton("Live (repeat capture)")
        self.live_btn_w.setCheckable(True)
        self.stune_btn = QtWidgets.QPushButton("Auto-tune speed loop")
        self.stop_btn_w = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.stop_btn_w.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.sfault_btn = QtWidgets.QPushButton("Clear fault")
        self.scap_btn.clicked.connect(self.do_capture_speed)
        self.live_btn_w.clicked.connect(self.toggle_live_speed)
        self.stune_btn.clicked.connect(self.do_autotune_speed)
        self.stop_btn_w.clicked.connect(self.do_stop)
        self.sfault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.scap_btn, 0, 0)
        gl.addWidget(self.live_btn_w, 0, 1)
        gl.addWidget(self.stune_btn, 1, 0, 1, 2)
        gl.addWidget(self.stop_btn_w, 2, 0)
        gl.addWidget(self.sfault_btn, 2, 1)
        colA.addWidget(g)
        colA.addStretch(1)
        colB.addStretch(1)
        self.speed_btns = [self.sread_btn, self.swrite_btn, self.srevert_btn, self.scap_btn, self.stune_btn,
                           self.sfault_btn]

        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        self.plot_w = pg.PlotWidget(title="Speed step response (triggered on the perturbation edge)")
        self.plot_w.setLabel("left", "Speed", "rpm (mechanical)")
        self.plot_w.setLabel("bottom", "Time", "ms")
        self.plot_w.addLegend(offset=(10, 10))
        self.plot_w.showGrid(x=True, y=True, alpha=0.25)
        self.curve_wt = self.plot_w.plot(pen=pg.mkPen((140, 140, 140), width=1, style=QtCore.Qt.DashLine), name="perturbation target")
        self.curve_wr = self.plot_w.plot(pen=pg.mkPen((90, 170, 255), width=2), name="reference (slew limited)")
        self.curve_wm = self.plot_w.plot(pen=pg.mkPen((255, 120, 70), width=2), name="measured (estimated)")
        self.plot_w.addItem(pg.InfiniteLine(0, angle=90, pen=pg.mkPen((120, 120, 120), style=QtCore.Qt.DashLine)))
        self.plot_u = pg.PlotWidget(title="iq command of the speed PI")
        self.plot_u.setLabel("left", "Current", "A")
        self.plot_u.setLabel("bottom", "Time", "ms")
        self.plot_u.showGrid(x=True, y=True, alpha=0.25)
        self.plot_u.setXLink(self.plot_w)
        self.curve_u = self.plot_u.plot(pen=pg.mkPen((120, 220, 120), width=2))
        right.addWidget(self.plot_w, 3)
        right.addWidget(self.plot_u, 2)
        self.s_metrics_label = QtWidgets.QLabel("no capture yet")
        self.s_metrics_label.setStyleSheet("font-family:Consolas,monospace;font-size:12px;padding:4px")
        self.s_metrics_label.setTextFormat(QtCore.Qt.RichText)
        right.addWidget(self.s_metrics_label)
        self._update_speed_derived()
        self._speed_pi_changed()

    def speed_params(self) -> SpeedTuneParams:
        a, sp = self.s_auto, self.s_spins
        return SpeedTuneParams(
            bandwidth_hz=self.sbw_spin.value(), integral_ratio=self.sratio_spin.value(),
            overshoot_target_pct=self.sos_spin.value(),
            base_rpm=None if a["base"].isChecked() else sp["base"].value(),
            amp_el=None if a["amp"].isChecked() else sp["amp"].value(),
            halfperiod_s=None if a["half"].isChecked() else sp["half"].value() * 1e-3)

    @staticmethod
    def _ms(x: float, digits: int = 0) -> str:
        return f"{x * 1e3:.{digits}f} ms" if math.isfinite(x) else "not settled in window"

    def _update_speed_derived(self, *_):
        m = self.motor()
        sug = suggest_speed_test(m, self.limits)
        for key, val in (("base", sug["base_rpm"]), ("amp", sug["amp_el"])):
            cb, w = self.s_auto[key], self.s_spins[key]
            w.setEnabled(not cb.isChecked())
            if cb.isChecked():
                w.blockSignals(True)
                w.setValue(val)
                w.blockSignals(False)
        self.s_spins["half"].setEnabled(not self.s_auto["half"].isChecked())
        amp = self.s_spins["amp"].value()
        rpm = amp / (MCF_RPM_TO_RADS * m.pole_pairs)
        base = self.s_spins["base"].value()
        self.amp_rpm_label.setText(
            f"step +-{amp:.0f} rad/s el = +-{rpm:.0f} rpm mechanical around {base:.0f} rpm "
            f"({base - rpm:.0f} ... {base + rpm:.0f} rpm). Half period: auto = about 5 integral time constants (80-200 ms).")

    def _speed_pi_changed(self, *_):
        kp, ki = self.kp_w.value(), self.ki_w.value()
        self.ti_w.setText(f"{kp / ki * 1e3:.1f} ms" if ki > 0 else "-")
        if self.live_active and self.live_kind == "w" and self.auto_apply_w.isChecked() and hasattr(self, "_live_speed_timer"):
            self._live_speed_timer.start()

    def _show_speed_gains(self, g: dict):
        for w, key in ((self.kp_w, "kp_w"), (self.ki_w, "ki_w")):
            w.blockSignals(True)
            w.setValue(g[key])
            w.blockSignals(False)
        self._speed_pi_changed()

    def do_read_speed_gains(self):
        t = self.tuner
        self.run_job(lambda: t.read_speed_gains(), self._show_speed_gains)

    def do_write_speed_gains(self):
        t = self.tuner
        kp, ki = self.kp_w.value(), self.ki_w.value()

        def work():
            t.write_speed_gains(kp, ki)
            return t.read_speed_gains()

        def done(g):
            self._show_speed_gains(g)
            self.append_log(f"speed gains written: Kp={g['kp_w']:.5f} A/(rad/s), Ki={g['ki_w']:.4f} A/(rad/s)/s")
        self.run_job(work, done)

    def do_revert_speed_gains(self):
        if self.speed_gains_at_connect:
            self._show_speed_gains(self.speed_gains_at_connect)
            self.do_write_speed_gains()

    def do_design_speed(self):
        kp, ki = design_speed_pi(self.a_spin.value(), self.sbw_spin.value(), self.sratio_spin.value())
        self.kp_w.setValue(kp)
        self.ki_w.setValue(ki)
        self.append_log(f"designed speed PI for {self.sbw_spin.value():.1f} Hz from a={self.a_spin.value():.0f}: "
                        f"Kp={kp:.5f}, Ki={ki:.4f} (not written yet - press 'Write to target')")

    def on_speed_capture(self, res: SpeedResult):
        cap = res.capture
        pp = self.pp.value()
        conv = 1.0 / (MCF_RPM_TO_RADS * pp)
        t = cap.t * 1e3
        cmd = cap.data[FW.OMEGA_CMD]
        w = cap.data[FW.OMEGA]
        u = cap.data[FW.IREF_Q]
        sq = cap.data[FW.SQ_VALUE]
        center = 0.5 * (float(cmd.max()) + float(cmd.min()))
        self.curve_wt.setData(t, (center + sq * res.amp_el) * conv)
        self.curve_wr.setData(t, cmd * conv)
        self.curve_wm.setData(t, w * conv)
        self.curve_u.setData(t, u)
        self.plot_w.setTitle(f"Speed step response   Kp={res.kp:.5f} A/(rad/s)   Ki={res.ki:.4f} A/(rad/s)/s   "
                             f"(sample time {cap.dt * 1e3:.1f} ms)")
        m, i = res.metrics, res.ident
        rows = []
        if m and m.ok:
            rows.append(f"rise 10-90 %: <b>{m.rise_time_s * 1e3:.1f} ms</b> (includes the reference slew limit) &nbsp; "
                        f"overshoot: <b>{m.overshoot_pct:.1f} %</b> &nbsp; settling 5 %: <b>{self._ms(m.settling_time_s)}</b> "
                        f"&nbsp; steady error: <b>{m.steady_error_pct:.1f} %</b> &nbsp; step: {m.step_a * conv:.0f} rpm &nbsp; "
                        f"edges: {m.n_edges}")
        else:
            rows.append(f"<span style='color:#e88'>step analysis: {m.message if m else 'n/a'}</span>")
        if res.predicted and res.predicted.ok:
            pm = res.predicted
            rows.append(f"<span style='color:#9c9'>design prediction (ideal plant, no slew): overshoot "
                        f"{pm.overshoot_pct:.1f} %, settling {pm.settling_time_s * 1e3:.0f} ms</span>")
        if i and i.ok:
            flux, src = self._flux_hint()
            j = i.inertia_hint(self.motor(), flux)
            rows.append(f"identified a = <b>{i.a:.0f}</b> (rad/s el)/s per A &nbsp; b = <b>{i.b:.2f}</b> 1/s &nbsp; "
                        f"delay {i.delay_s * 1e3:.1f} ms &nbsp; J ~ {j:.2e} kg*m^2")
            self.a_spin.setValue(i.a)
            self.b_spin.setValue(max(i.b, 0.0))
            self.j_label.setText(f"rotor inertia ~ {j:.2e} kg*m^2 (flux linkage {flux * 1e3:.3f} mV*s, {src})")
        self.s_metrics_label.setText("<br>".join(rows))

    def _flux_hint(self):
        """Flux linkage for derived values (no target access - runs in the GUI thread): measured, else the estimator
        parameter read from the target, else the compiled-in default motor."""
        t = self.tuner
        if t is not None and t.flux_known and t.flux_known > 0:
            return float(t.flux_known), "measured"
        if math.isfinite(self.meas.flux_e) and self.meas.flux_e > 0:
            return float(self.meas.flux_e), "measured"
        if self.est_supported and self.e_flux.value() > 0:
            return self.e_flux.value() * 1e-3, "estimator parameter"
        return MCF_FLUX_E, "compiled-in default"

    def do_capture_speed(self):
        t, sp = self.tuner, self.speed_params()
        t.motor = self.motor()
        self.append_log("capturing speed step response (the motor will run) ...")
        self.run_job(lambda: t.capture_speed(sp), lambda r: self.append_log("capture done, motor stopped"))

    def do_autotune_speed(self):
        t, sp = self.tuner, self.speed_params()
        t.motor = self.motor()
        self.append_log(f"auto-tune speed loop at {sp.bandwidth_hz:.1f} Hz target bandwidth (the motor will run) ...")

        def done(res):
            self._show_speed_gains(t.read_speed_gains())
            self.append_log(f"speed auto-tune finished: Kp={res.kp:.5f} A/(rad/s), Ki={res.ki:.4f} A/(rad/s)/s")
        self.run_job(lambda: t.autotune_speed(sp), done)

    def toggle_live_speed(self, on: bool):
        if on:
            t, sp = self.tuner, self.speed_params()
            t.motor = self.motor()
            self.live_cmds = queue.Queue()
            self._live_speed_timer = QtCore.QTimer(self)
            self._live_speed_timer.setSingleShot(True)
            self._live_speed_timer.setInterval(350)
            self._live_speed_timer.timeout.connect(
                lambda: self.live_cmds.put(("speed_gains", self.kp_w.value(), self.ki_w.value())))
            cmds = self.live_cmds

            def drain():
                out = []
                while True:
                    try:
                        out.append(cmds.get_nowait())
                    except queue.Empty:
                        return out

            self.live_active, self.live_kind = True, "w"
            self.append_log("live speed mode: edit Kp/Ki and watch the response. Press the button again to stop.")
            self.run_job(lambda: t.live_speed(sp, drain), lambda r: self.append_log("live mode ended"))
            self.live_btn_w.setEnabled(True)
        else:
            if self.tuner:
                self.tuner.cancel = True



    # ================================================================ motor identification tab
    def _build_ident_page(self):
        page = QtWidgets.QWidget()
        self.tune_tabs.insertTab(0, page, "Motor identification")
        root = QtWidgets.QHBoxLayout(page)
        col = self._one_column(root)

        info = QtWidgets.QLabel(
            "Measures the motor with the board itself - nothing but pole pairs and rated current has to be known. R and L: "
            "rotor locked, current loops start with gains that are stable for any winding. BEMF constant: rotor dragged by a "
            "rotating current, then zero current: the voltage is the back-EMF. Then the firmware is set up for the measured "
            "motor (estimator, startup, speed range) and inertia (speed steps), friction (steady iq) and cogging are measured "
            "sensorless. Phase-to-phase = 2 x line-to-neutral (wye winding assumed).")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9ab")
        col.addWidget(info)

        g = QtWidgets.QGroupBox("Measurement settings")
        gl = QtWidgets.QGridLayout(g)
        self.m_repeats = QtWidgets.QSpinBox()
        self.m_repeats.setRange(1, 6)
        self.m_repeats.setValue(3)
        self.m_repeats.setFixedWidth(128)
        self.m_speeds = QtWidgets.QLineEdit("auto")
        self.m_speeds.setToolTip("'auto': chosen from the measured motor (back-EMF 25 ... 55 % of the voltage limit, friction at "
                                 "20 ... 80 % of the speed range), or a list of rpm (mechanical); the first three are used "
                                 "for the BEMF constant")
        gl.addWidget(QtWidgets.QLabel("Repeats per measurement"), 0, 0)
        gl.addWidget(self.m_repeats, 0, 1)
        gl.addWidget(QtWidgets.QLabel("Speeds [rpm]"), 1, 0)
        gl.addWidget(self.m_speeds, 1, 1, 1, 2)
        self.m_cog_rpm = QtWidgets.QDoubleSpinBox()
        self.m_cog_rpm.setRange(0, 30000)
        self.m_cog_rpm.setSpecialValueText("auto")
        self.m_cog_rpm.setValue(0)
        self.m_cog_rpm.setDecimals(0)
        self.m_cog_rpm.setSuffix(" rpm")
        self.m_cog_rpm.setFixedWidth(128)
        self.m_cog_rpm.setToolTip("Cogging is identified at one low speed where the estimator still follows the rotor; the lower, the better the signal")
        self.m_cog_time = QtWidgets.QDoubleSpinBox()
        self.m_cog_time.setRange(2, 30)
        self.m_cog_time.setValue(8)
        self.m_cog_time.setDecimals(0)
        self.m_cog_time.setSuffix(" s")
        self.m_cog_time.setFixedWidth(128)
        self.m_cog_time.setToolTip("Averaging time of each of the four cogging measurements")
        gl.addWidget(QtWidgets.QLabel("Cogging test speed / averaging time"), 2, 0)
        gl.addWidget(self.m_cog_rpm, 2, 1)
        gl.addWidget(self.m_cog_time, 2, 2)
        col.addWidget(g)

        g = QtWidgets.QGroupBox("Measure")
        gl = QtWidgets.QGridLayout(g)
        self.mrl_btn = QtWidgets.QPushButton("R and L (rotor locked)")
        self.mbemf_btn = QtWidgets.QPushButton("BEMF constant")
        self.mfric_btn = QtWidgets.QPushButton("Friction and damping")
        self.minert_btn = QtWidgets.QPushButton("Inertia")
        self.mcog_btn = QtWidgets.QPushButton("Cogging torque (about 1 minute)")
        self.mcog_btn.setToolTip("Identifies the speed-synchronous torque ripple (cogging) at a low speed and the compensation table for the firmware")
        self.mcogcmp_btn = QtWidgets.QPushButton("Compare with / without compensation")
        self.mcogcmp_btn.setToolTip("Runs the motor at the cogging speed and measures the speed ripple with the table switched off and on")
        self.mcogsw_btn = QtWidgets.QPushButton("Compensation: ?")
        self.mcogsw_btn.setCheckable(True)
        self.mcogsw_btn.setToolTip("Switches the cogging compensation of the running target on / off (mcf.cog.gain = 1 / 0)")
        self.mall_btn = QtWidgets.QPushButton("Measure all (about 2 minutes)")
        self.mall_btn.setStyleSheet("font-weight:bold")
        self.stop_btn_m = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.stop_btn_m.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.mfault_btn = QtWidgets.QPushButton("Clear fault")
        self.mrl_btn.clicked.connect(lambda: self.do_measure(("rl",)))
        self.mbemf_btn.clicked.connect(lambda: self.do_measure(("bemf",)))
        self.mfric_btn.clicked.connect(lambda: self.do_measure(("friction",)))
        self.minert_btn.clicked.connect(lambda: self.do_measure(("inertia",)))
        self.mcog_btn.clicked.connect(lambda: self.do_measure(("cogging",)))
        self.mcogcmp_btn.clicked.connect(self.do_cog_compare)
        self.mcogsw_btn.clicked.connect(self.do_cog_switch)
        self.mall_btn.clicked.connect(lambda: self.do_measure(("rl", "bemf", "friction", "inertia")))
        self.stop_btn_m.clicked.connect(self.do_stop)
        self.mfault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.mrl_btn, 0, 0)
        gl.addWidget(self.mbemf_btn, 0, 1)
        gl.addWidget(self.mfric_btn, 1, 0)
        gl.addWidget(self.minert_btn, 1, 1)
        gl.addWidget(self.mcog_btn, 2, 0, 1, 2)
        gl.addWidget(self.mcogcmp_btn, 3, 0)
        gl.addWidget(self.mcogsw_btn, 3, 1)
        gl.addWidget(self.mall_btn, 4, 0, 1, 2)
        gl.addWidget(self.stop_btn_m, 5, 0)
        gl.addWidget(self.mfault_btn, 3, 1)
        col.addWidget(g)

        g = QtWidgets.QGroupBox("Results")
        gl = QtWidgets.QGridLayout(g)
        self.mapply_btn = QtWidgets.QPushButton("Apply to the other tabs")
        self.mapply_btn.setToolTip("R, Ld, Lq -> current-loop plant model; Rs, L0, flux -> estimator parameters (not written to the board)")
        self.mclear_btn = QtWidgets.QPushButton("Clear results")
        self.mapply_btn.clicked.connect(self.do_apply_measurement)
        self.mclear_btn.clicked.connect(self.do_clear_measurement)
        gl.addWidget(self.mapply_btn, 0, 0)
        gl.addWidget(self.mclear_btn, 0, 1)
        col.addWidget(g)
        col.addStretch(1)
        self.ident_btns = [self.mrl_btn, self.mbemf_btn, self.mfric_btn, self.minert_btn, self.mall_btn, self.mfault_btn]

        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        plots = QtWidgets.QHBoxLayout()
        right.addLayout(plots, 3)
        self.plot_m1 = pg.PlotWidget(title="Last captured trace")
        self.plot_m1.showGrid(x=True, y=True, alpha=0.25)
        self.plot_m1.setLabel("bottom", "Time", "ms")
        self.plot_m1.addLegend(offset=(10, 10))
        self.curve_m1a = self.plot_m1.plot(pen=pg.mkPen((90, 170, 255), width=2), name="reference / alpha")
        self.curve_m1b = self.plot_m1.plot(pen=pg.mkPen((255, 120, 70), width=2), name="measured / beta")
        self.plot_m2 = pg.PlotWidget(title="Friction: steady iq against speed")
        self.plot_m2.showGrid(x=True, y=True, alpha=0.25)
        self.plot_m2.setLabel("bottom", "Speed", "rpm")
        self.plot_m2.setLabel("left", "iq", "A")
        self.curve_m2 = self.plot_m2.plot(pen=None, symbol="o", symbolSize=9, symbolBrush=(255, 200, 80))
        self.curve_m2fit = self.plot_m2.plot(pen=pg.mkPen((120, 220, 120), width=2))
        plots.addWidget(self.plot_m1)
        plots.addWidget(self.plot_m2)
        cogplots = QtWidgets.QHBoxLayout()
        self.plot_cg1 = pg.PlotWidget(title="Cogging: speed ripple over one electrical revolution")
        self.plot_cg1.showGrid(x=True, y=True, alpha=0.25)
        self.plot_cg1.setLabel("bottom", "Electrical angle", "deg")
        self.plot_cg1.setLabel("left", "Speed ripple", "rpm")
        self.plot_cg1.addLegend(offset=(10, 10))
        self.curve_cg_off = self.plot_cg1.plot(pen=pg.mkPen((255, 120, 70), width=2), name="without compensation")
        self.curve_cg_on = self.plot_cg1.plot(pen=pg.mkPen((120, 220, 120), width=2), name="with compensation")
        self.plot_cg2 = pg.PlotWidget(title="Identified cogging / periodic torque")
        self.plot_cg2.showGrid(x=True, y=True, alpha=0.25)
        self.plot_cg2.setLabel("bottom", "Electrical angle", "deg")
        self.plot_cg2.setLabel("left", "Torque", "mNm")
        self.curve_cg_t = self.plot_cg2.plot(pen=pg.mkPen((90, 170, 255), width=2))
        cogplots.addWidget(self.plot_cg1)
        cogplots.addWidget(self.plot_cg2)
        right.addLayout(cogplots, 2)
        self.m_table = QtWidgets.QTableWidget(0, 4)
        self.m_table.setHorizontalHeaderLabels(["Parameter", "Value", "Unit", "Note"])
        self.m_table.horizontalHeader().setStretchLastSection(True)
        self.m_table.setColumnWidth(0, 340)
        self.m_table.setColumnWidth(1, 90)
        self.m_table.setColumnWidth(2, 130)
        self.m_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.m_table.verticalHeader().setVisible(False)
        self.m_table.setStyleSheet("font-size:12px")
        self.m_table.setWordWrap(False)
        self.m_table.verticalHeader().setDefaultSectionSize(24)
        self.m_table.setMinimumHeight(9 * 24 + 34)
        right.addWidget(self.m_table, 3)
        self._show_measurement(self.meas)

    def _show_measurement(self, m: MotorMeasurement):
        self.meas = m
        if m.cogging is not None:
            self._show_cogging(m.cogging)
        rows = m.rows()
        self.m_table.setRowCount(len(rows))
        for r, (name, val, unit, note) in enumerate(rows):
            for c, text in enumerate((name, val, unit, note)):
                it = QtWidgets.QTableWidgetItem(text)
                if c == 1:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                    if val == "n/a":
                        it.setForeground(QtGui.QBrush(QtGui.QColor(150, 150, 150)))
                it.setToolTip(f"{name}: {val} {unit}  -  {note}")
                self.m_table.setItem(r, c, it)
        fr = m.friction
        if fr:
            self._show_measurement_friction(fr)

    def _ident_trace(self, res):
        ax = getattr(res, "axis", "")
        conv = 1.0 / (MCF_RPM_TO_RADS * self.pp.value())
        if ax in ("d", "q"):
            cap, d = res.capture, ax == "d"
            self.plot_m1.setTitle(f"I{ax} step (R, L{ax} measurement)")
            self.plot_m1.setLabel("left", "Current", "A")
            self.curve_m1a.setData(cap.t * 1e3, cap.data[FW.ICMD_D if d else FW.ICMD_Q])
            self.curve_m1b.setData(cap.t * 1e3, cap.data[FW.I_D if d else FW.I_Q])
        elif ax == "w":
            cap = res.capture
            self.plot_m1.setTitle("speed step (inertia measurement)")
            self.plot_m1.setLabel("left", "Speed", "rpm")
            self.curve_m1a.setData(cap.t * 1e3, cap.data[FW.OMEGA_CMD] * conv)
            self.curve_m1b.setData(cap.t * 1e3, cap.data[FW.OMEGA] * conv)
        elif ax == "b" and res.capture is not None:
            cap = res.capture
            q = res.points[-1] if res.points else None
            self.plot_m1.setTitle("back-EMF with zero current after the I-f drag" +
                                  (f" ({q.w_true:.0f} rad/s el, {q.flux * 1e3:.4f} mV*s = "
                                   f"{ke_v_per_krpm(q.flux, self.pp.value())[0]:.3f} V/krpm L-L peak)" if q is not None and q.sync else ""))
            self.plot_m1.setLabel("left", "Voltage", "V")
            self.curve_m1a.setData(cap.t * 1e3, cap.data[FW.ES_A])
            self.curve_m1b.setData(cap.t * 1e3, cap.data[FW.ES_B])
        elif ax == "e":
            cap = res.capture
            self.plot_m1.setTitle("estimated back-EMF (BEMF constant measurement)")
            self.plot_m1.setLabel("left", "Voltage", "V")
            self.curve_m1a.setData(cap.t * 1e3, cap.data[FW.ES_A])
            self.curve_m1b.setData(cap.t * 1e3, cap.data[FW.ES_B])
        elif ax == "f":
            self._show_measurement_friction(res)

    def _show_measurement_friction(self, fr: FrictionResult):
        rej = set(fr.rejected or [])
        x = [q[0] for i, q in enumerate(fr.points) if i not in rej]
        y = [q[1] for i, q in enumerate(fr.points) if i not in rej]
        self.curve_m2.setData(x, y)
        if not hasattr(self, "curve_m2rej"):
            self.curve_m2rej = self.plot_m2.plot(pen=None, symbol="x", symbolSize=11, symbolBrush=(255, 80, 80), symbolPen=(255, 80, 80))
        self.curve_m2rej.setData([fr.points[i][0] for i in rej], [fr.points[i][1] for i in rej])
        x = [q[0] for q in fr.points]
        xs = np.linspace(min(x) * 0.9, max(x) * 1.05, 20)
        wm = xs * 2 * math.pi / 60.0
        self.curve_m2fit.setData(xs, fr.intercept_a + fr.slope_a_per_rads * wm + getattr(fr, "c2_a", 0.0) * wm * wm)

    def ident_speeds(self):
        """None = automatic (from the measured motor), else the speed list [rpm]"""
        txt = self.m_speeds.text().strip().lower()
        if txt in ("", "auto"):
            return None
        try:
            v = [float(x) for x in txt.replace(";", ",").split(",") if x.strip()]
        except ValueError:
            raise TunerAbort("speed list: 'auto' or numbers separated by commas, please")
        if len(v) < 3 or any(not (10.0 <= x <= 40000.0) for x in v):
            raise TunerAbort("speed list: 'auto' or at least three speeds between 10 and 40000 rpm")
        return tuple(sorted(v))

    def do_measure(self, steps: tuple):
        try:
            rpms = self.ident_speeds()
        except TunerAbort as exc:
            QtWidgets.QMessageBox.warning(self, "Speeds", str(exc))
            return
        t = self.tuner
        t.motor = self.motor()
        tp, sp, reps = self.tune_params(), self.speed_params(), self.m_repeats.value()
        tp.q_mode = "locked"
        m = self.meas
        m.pole_pairs = self.pp.value()
        if ("friction" in steps or "inertia" in steps or "cogging" in steps) and "bemf" not in steps and not math.isfinite(m.flux_e):
            m.flux_e = self.e_flux.value() * 1e-3
            self.append_log(f"BEMF constant not measured yet: using the estimator flux parameter {self.e_flux.value():.3f} mV*s "
                            f"for the torque constant (run 'BEMF constant' for a measured value)")
        self.ident_active = True
        self.append_log(f"motor identification: {', '.join(steps)} (the motor will run / hold current) ...")
        part = self.bridge.partial.emit

        def work():
            res = t.measure_all(tp, sp, reps, rpms, steps, on_partial=part, prior=m, cog_rpm=cog_rpm, cog_time=cog_t)
            ep = t.read_est_params() if t.has_est_params() else None
            return res, t.read_gains(), t.read_speed_gains(), ep       # the measurement sets these up for the motor

        def done(out):
            res, g, gw, ep = out
            self._show_measurement(res)
            if res.config:
                self.motor_cfg = dict(res.config)
            self._show_gains(g)
            self._show_speed_gains(gw)
            if ep:
                self._show_est_params(ep)
            self._bw_from_measurement(res)
            self.append_log("motor identification finished (current / speed PI and estimator in the target are now "
                            "set up for the measured motor; values shown on the other tabs)")
        cog_rpm, cog_t = (self.m_cog_rpm.value() or None), self.m_cog_time.value()
        self.run_job(work, done)

    def _bw_from_measurement(self, m: MotorMeasurement):
        """Raise the current-loop bandwidth target to what the measured winding needs (as the measurement and the
        turnkey run do), so a later auto-tune on the current-loop tab does not slow the loop down again."""
        if not (math.isfinite(m.r_phase) and math.isfinite(m.ld) and math.isfinite(m.lq)):
            return
        bw = run_bandwidth(m.r_phase, 0.5 * (m.ld + m.lq))
        if bw > self.bw_spin.value() + 1.0:
            self.append_log(f"current-loop bandwidth target raised from {self.bw_spin.value():.0f} to {bw:.0f} Hz "
                            f"(winding corner R/L of the measured motor)")
            self.bw_spin.setValue(min(math.ceil(bw / 25.0) * 25.0, self.bw_spin.maximum()))

    def _show_cogging(self, c):
        """curves of an identification / comparison result"""
        if c is None or c.coef is None:
            return
        th, t = c.torque_curve()
        self.curve_cg_t.setData(np.degrees(th), t * 1e3)
        if c.rho_off is not None:
            th, w = c.speed_ripple_curve(c.rho_off)
            self.curve_cg_off.setData(np.degrees(th), w)
        if c.rho_on is not None:
            th, w = c.speed_ripple_curve(c.rho_on)
            self.curve_cg_on.setData(np.degrees(th), w)
        if c.rho_off is not None and c.rho_on is not None:
            self.plot_cg1.setTitle(f"Cogging: speed ripple at {c.speed_rpm:.0f} rpm, {c.ripple_pp_rpm(c.rho_off):.2f} rpm pp without, "
                                   f"{c.ripple_pp_rpm(c.rho_on):.2f} rpm pp with compensation")

    def do_cog_compare(self):
        if not self.connected or self.tuner is None:
            QtWidgets.QMessageBox.information(self, "Cogging", "connect to the board first")
            return
        t = self.tuner
        t.motor = self.motor()
        sp = self.speed_params()
        m = self.meas
        if not math.isfinite(m.flux_e):
            m.flux_e = self.e_flux.value() * 1e-3
        prev = m.cogging
        rpm, tm = (self.m_cog_rpm.value() or None), self.m_cog_time.value()
        self.ident_active = False
        self.append_log("cogging comparison: the motor runs at the cogging speed with the table off and on ...")

        def done(res):
            m.cogging = res
            self._show_measurement(m)
            self._show_cogging(res)

        self.run_job(lambda: t.compare_cogging(sp, m.flux_e, prev if (prev is not None and prev.coef is not None) else None, rpm, tm), done)

    def do_cog_switch(self):
        if not self.connected or self.tuner is None:
            self.mcogsw_btn.setChecked(False)
            QtWidgets.QMessageBox.information(self, "Cogging", "connect to the board first")
            return
        on = self.mcogsw_btn.isChecked()
        try:
            self.tuner.set_cogging_gain(1.0 if on else 0.0)
        except Exception as exc:                                         # noqa: BLE001
            self.mcogsw_btn.setChecked(not on)
            QtWidgets.QMessageBox.warning(self, "Cogging", str(exc))
            return
        self.mcogsw_btn.setText("Compensation: ON" if on else "Compensation: OFF")
        self.append_log(f"cogging compensation {'on' if on else 'off'} (mcf.cog.gain = {1 if on else 0})")

    def do_clear_measurement(self):
        self.motor_xml = None
        self._show_measurement(MotorMeasurement(pole_pairs=self.pp.value()))
        self.curve_m2.setData([], [])
        self.curve_m2fit.setData([], [])

    def do_apply_measurement(self):
        m = self.meas
        n = 0
        if math.isfinite(m.r_phase):
            self.r_spin.setValue(m.r_phase)
            self.e_rs.setValue(m.r_phase)
            n += 1
        if math.isfinite(m.ld) and math.isfinite(m.lq):
            self.ld_spin.setValue(m.ld * 1e6)
            self.lq_spin.setValue(m.lq * 1e6)
            self.e_l0.setValue(0.5 * (m.ld + m.lq) * 1e6)
            n += 1
        if math.isfinite(m.flux_e):
            self.e_flux.setValue(m.flux_e * 1e3)
            n += 1
        self.append_log(f"{n} measured value groups copied to the current-loop plant model and the estimator parameter fields "
                        f"(not written to the board; use 'Write to target' there)")

    # ---- motorBench motor files ----------------------------------------------------------------
    def do_load_motor_xml(self, path: Optional[str] = None):
        if path is None:
            start = getattr(self, "motor_xml_dir", None) or os.path.normpath(os.path.join(HERE, "..", "motors"))
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load motorBench motor file", start, "motorBench motor (*.xml)")
            if not path:
                return
        try:
            mx = motor_xml.load_motor_xml(path)
        except Exception as exc:                                       # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "motorBench motor file", f"{path}:\n{exc}")
            return
        self.motor_xml_dir = os.path.dirname(path)
        self.motor_xml = mx
        # nameplate -> motor data
        if math.isfinite(mx.pole_pairs):
            self.pp.setValue(int(round(mx.pole_pairs)))
        if math.isfinite(mx.i_rated_cont):
            self.i_rated.setValue(mx.i_rated_cont)
        if math.isfinite(mx.v_rated):
            self.v_rated.setValue(mx.v_rated)
        if math.isfinite(mx.rated_speed):
            self.n_rated.setValue(mx.rated_speed / MCF_RPM_TO_RADS)
        m = MotorMeasurement(pole_pairs=self.pp.value(), r_phase=mx.rs, ld=mx.ld, lq=mx.lq, flux_e=mx.flux_e,
                             inertia=mx.j, tf=mx.tf, b=mx.b)
        self._show_measurement(m)
        self.append_log(f"motorBench motor '{mx.handle}' loaded from {path}: Rs {mx.rs:.4g} ohm, Ld / Lq {mx.ld * 1e6:.4g} / "
                        f"{mx.lq * 1e6:.4g} uH, flux {mx.flux_e * 1e3:.4g} mV*s ({ke_text(mx.flux_e, self.pp.value())}), J {mx.j:.3g} kg*m^2; motor data set from the "
                        f"nameplate. 'Apply to the other tabs' copies the values to the controller / estimator tabs")
        for n in mx.notes:
            self.append_log(f"   {n}")

    def motor_xml_from_measurement(self, handle: str) -> "motor_xml.MotorXml":
        """motorBench motor data of the present results + motor data; values not measured are kept from a loaded file"""
        import datetime
        src = getattr(self, "motor_xml", None)
        mx = motor_xml.MotorXml() if src is None else motor_xml.MotorXml(**{k: getattr(src, k) for k in (
            "nickname", "mfr_company", "mfr_motor_name", "mfr_part_number", "mfr_info", "mchp_part_number",
            "i_rated_peak", "base_speed", "fullscale_base_ratio", "rs", "ld", "lq", "ke", "b", "tf", "j", "version")})
        mx.handle = handle
        if src is None or mx.nickname == src.handle:
            mx.nickname = handle
        m = self.meas
        pp = float(self.pp.value())
        mx.pole_pairs = pp
        for attr, val in (("rs", m.r_phase), ("ld", m.ld), ("lq", m.lq), ("ke", m.flux_e * pp), ("j", m.inertia),
                          ("tf", m.tf), ("b", m.b)):
            if math.isfinite(val):
                setattr(mx, attr, float(val))
        mx.i_rated_cont = float(self.i_rated.value())
        if not (math.isfinite(mx.i_rated_peak) and mx.i_rated_peak >= mx.i_rated_cont):
            mx.i_rated_peak = mx.i_rated_cont
        mx.v_rated = float(self.v_rated.value())
        mx.rated_speed = float(self.n_rated.value()) * MCF_RPM_TO_RADS
        if not (math.isfinite(mx.base_speed) and 0 < mx.base_speed <= mx.rated_speed):
            mx.base_speed = mx.rated_speed
        if not mx.mfr_info:
            mx.mfr_info = f"measured with the MC tuner (MCLV-48V-300W) on {datetime.date.today():%Y-%m-%d}"
        return mx

    # motorBench motor file written into every generated project (motor 1)
    EXPORT_MOTOR_XML = "motor_m1.xml"

    def motor_xml_for_export(self, macros: dict, handle: str) -> "motor_xml.MotorXml":
        """motorBench motor data of motor 1 of the generated project: Rs, Ld, Lq, Ke, pole pairs and rated current as written
        into the firmware (including values edited in the table); J, B, Tf from the results; the rest from a loaded file"""
        mx = self.motor_xml_from_measurement(handle)
        for attr, macro in (("rs", "MCF_RS"), ("ld", "MCF_LD"), ("lq", "MCF_LQ"), ("ke", "MCF_KE_MECH"),
                            ("pole_pairs", "MCF_POLE_PAIRS"), ("i_rated_cont", "MCF_I_RATED")):
            v = macros.get(macro)
            if v is not None and math.isfinite(v):
                setattr(mx, attr, float(v))
        if not (math.isfinite(mx.i_rated_peak) and mx.i_rated_peak >= mx.i_rated_cont):
            mx.i_rated_peak = mx.i_rated_cont
        return mx

    # ================================================================ turnkey tab (first tab)
    TK_EXPECTED_S = dict(measure=180.0, model=3.0, current=40.0, speed=60.0, estimator=70.0)   # rough, for the progress bar
    TK_ROWS = [("Current PI d: Kp", "kp_d", 1.0, "V/A", 4), ("Current PI d: Ki", "ki_d", 1.0, "V/A/s", 1),
               ("Current PI q: Kp", "kp_q", 1.0, "V/A", 4), ("Current PI q: Ki", "ki_q", 1.0, "V/A/s", 1),
               ("Speed PI: Kp", "kp_w", 1.0, "A/(rad/s el)", 5), ("Speed PI: Ki", "ki_w", 1.0, "A/(rad/s el)/s", 4),
               ("Estimator: Rs", "est_rs", 1.0, "ohm", 4), ("Estimator: L0", "est_l0", 1e6, "uH", 1),
               ("Estimator: flux linkage", "est_flux", 1e3, "mV*s", 3),
               ("Estimator: e_dq filter pole", "est_k_esdq", 1.0, "rad/s", 0),
               ("Estimator: speed filter pole", "est_k_vel", 1.0, "rad/s", 0)]

    def _build_turnkey_page(self):
        page = QtWidgets.QWidget()
        self.tk_page = page
        self.tabs.insertTab(0, page, "Turnkey (one click)")
        root = QtWidgets.QHBoxLayout(page)
        col = self._one_column(root)

        info = QtWidgets.QLabel(
            "One click runs the whole chain: motor parameter measurement, estimator model from the measured values, "
            "current controller (Id + Iq), speed controller, sensorless estimator (flux + PLL filters). "
            "The motor is held with current and then spins up to the highest identification speed (shaft free, no load). "
            "If a stage fails or STOP is pressed, the motor stops and all controller / estimator values return to the "
            "state before the run. Speeds / repeats: Identification and Tuning > Motor identification; "
            "test speeds: Identification and Tuning > Speed loop.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9ab")
        col.addWidget(info)

        g = QtWidgets.QGroupBox("Sequence")
        gl = QtWidgets.QVBoxLayout(g)
        self.tk_checks = {}
        for n, (key, label) in enumerate(TURNKEY_STAGES, start=1):
            cb = QtWidgets.QCheckBox(f"{n}. {label}")
            cb.setChecked(True)
            self.tk_checks[key] = cb
            gl.addWidget(cb)
        col.addWidget(g)

        g = QtWidgets.QGroupBox("Targets (shared with the other tabs)")
        gl = QtWidgets.QGridLayout(g)
        self.tk_bw = spin(50, 1000, 400, 0, 25, " Hz")
        self.tk_os = spin(0, 50, 8, 1, 1, " %")
        self.tk_sbw = spin(2, 40, 15, 1, 1, " Hz")
        self.tk_sos = spin(0, 60, 15, 1, 1, " %")
        for r, (label, w, other) in enumerate((("Current loop bandwidth", self.tk_bw, self.bw_spin),
                                               ("Current loop max overshoot", self.tk_os, self.os_spin),
                                               ("Speed loop bandwidth", self.tk_sbw, self.sbw_spin),
                                               ("Speed loop max overshoot", self.tk_sos, self.sos_spin))):
            gl.addWidget(QtWidgets.QLabel(label), r, 0)
            gl.addWidget(w, r, 1)
            w.setValue(other.value())
            self._mirror(w, other)
        col.addWidget(g)

        g = QtWidgets.QGroupBox("Run")
        gl = QtWidgets.QGridLayout(g)
        self.tk_run_btn = QtWidgets.QPushButton("Run turnkey tuning")
        self.tk_run_btn.setStyleSheet("background:#2a7a3a;color:white;font-weight:bold;font-size:14px;padding:10px")
        self.tk_run_btn.clicked.connect(self.do_turnkey)
        self.tk_run_btn.setToolTip("not connected: connects first. When the chip runs a generated project (no tuner harness) "
                                   "or no application, the harness mb_float.X is loaded with the boot loader (after a "
                                   "confirmation), then the tuning starts")
        self.tk_stop_btn = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.tk_stop_btn.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.tk_stop_btn.clicked.connect(self.do_stop)
        self.tk_fault_btn = QtWidgets.QPushButton("Clear fault")
        self.tk_fault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.tk_run_btn, 0, 0, 1, 2)
        gl.addWidget(self.tk_stop_btn, 1, 0)
        gl.addWidget(self.tk_fault_btn, 1, 1)
        col.addWidget(g)
        col.addStretch(1)
        self.tk_btns = [self.tk_run_btn, self.tk_fault_btn]

        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        bar = QtWidgets.QHBoxLayout()
        self.tk_progress = QtWidgets.QProgressBar()
        self.tk_progress.setRange(0, 1000)
        self.tk_progress.setValue(0)
        self.tk_progress.setFormat("idle")
        self.tk_elapsed = QtWidgets.QLabel("")
        self.tk_elapsed.setMinimumWidth(130)
        bar.addWidget(self.tk_progress, 1)
        bar.addWidget(self.tk_elapsed)
        right.addLayout(bar)

        self.tk_stage_table = QtWidgets.QTableWidget(len(TURNKEY_STAGES), 4)
        self.tk_stage_table.setHorizontalHeaderLabels(["Stage", "Status", "Time", "Result"])
        self.tk_stage_table.horizontalHeader().setStretchLastSection(True)
        self.tk_stage_table.setColumnWidth(0, 290)
        self.tk_stage_table.setColumnWidth(1, 80)
        self.tk_stage_table.setColumnWidth(2, 60)
        self.tk_stage_table.verticalHeader().setVisible(False)
        self.tk_stage_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tk_stage_table.setWordWrap(False)
        self.tk_stage_table.verticalHeader().setDefaultSectionSize(24)
        self.tk_stage_table.setFixedHeight(len(TURNKEY_STAGES) * 24 + 38)
        self.tk_stage_table.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.tk_stage_row = {}
        for r, (key, label) in enumerate(TURNKEY_STAGES):
            self.tk_stage_row[key] = r
            self.tk_stage_table.setItem(r, 0, QtWidgets.QTableWidgetItem(f"{r + 1}. {label}"))
        right.addWidget(self.tk_stage_table)

        mid = QtWidgets.QHBoxLayout()
        right.addLayout(mid, 1)
        self.plot_tk = pg.PlotWidget(title="Last captured trace")
        self.plot_tk.showGrid(x=True, y=True, alpha=0.25)
        self.plot_tk.setLabel("bottom", "Time", "ms")
        self.plot_tk.addLegend(offset=(10, 10))
        self.curve_tka = self.plot_tk.plot(pen=pg.mkPen((90, 170, 255), width=2), name="reference / alpha")
        self.curve_tkb = self.plot_tk.plot(pen=pg.mkPen((255, 120, 70), width=2), name="measured / beta")
        mid.addWidget(self.plot_tk, 1)
        self.tk_table = QtWidgets.QTableWidget(0, 4)
        self.tk_table.setHorizontalHeaderLabels(["Parameter", "Before", "After", "Unit"])
        self.tk_table.horizontalHeader().setStretchLastSection(True)
        self.tk_table.setColumnWidth(0, 230)
        self.tk_table.setColumnWidth(1, 80)
        self.tk_table.setColumnWidth(2, 80)
        self.tk_table.verticalHeader().setVisible(False)
        self.tk_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tk_table.verticalHeader().setDefaultSectionSize(22)
        self.tk_table.setMinimumWidth(520)
        self.tk_table.setStyleSheet("font-size:12px")
        mid.addWidget(self.tk_table, 0)

        self.tk_timer = QtCore.QTimer(self)
        self.tk_timer.setInterval(500)
        self.tk_timer.timeout.connect(self._tk_tick)
        self._tk_reset()

    @staticmethod
    def _mirror(a, b):
        a.valueChanged.connect(lambda v: b.setValue(v) if abs(b.value() - v) > 1e-12 else None)
        b.valueChanged.connect(lambda v: a.setValue(v) if abs(a.value() - v) > 1e-12 else None)

    def _tk_reset(self):
        self.tk_status = {k: "pending" if self.tk_checks[k].isChecked() else "skipped" for k, _ in TURNKEY_STAGES}
        self.tk_stage_t0 = {}
        for key, r in self.tk_stage_row.items():
            for c, text in ((1, self.tk_status[key] if self.turnkey_active else ""), (2, ""), (3, "")):
                self.tk_stage_table.setItem(r, c, QtWidgets.QTableWidgetItem(text))
        self.tk_table.setRowCount(0)

    def _tk_on_stage(self, key: str, status: str, dt: float, text: str):
        self.tk_status[key] = status
        r = self.tk_stage_row[key]
        colors = dict(running=(240, 200, 80), done=(110, 210, 110), failed=(240, 100, 100), skipped=(150, 150, 150))
        it = QtWidgets.QTableWidgetItem(status)
        it.setForeground(QtGui.QBrush(QtGui.QColor(*colors.get(status, (200, 200, 200)))))
        f = it.font()
        f.setBold(True)
        it.setFont(f)
        self.tk_stage_table.setItem(r, 1, it)
        if status == "running":
            self.tk_stage_t0[key] = time.time()
            self.tk_stage_table.setItem(r, 3, QtWidgets.QTableWidgetItem(""))
        else:
            self.tk_stage_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"{dt:.0f} s" if dt > 0 else ""))
            res = QtWidgets.QTableWidgetItem(text)
            res.setToolTip(text)
            self.tk_stage_table.setItem(r, 3, res)
        self._tk_tick()

    def _tk_tick(self):
        if not self.turnkey_active:
            return
        sel = [k for k, _ in TURNKEY_STAGES if self.tk_checks[k].isChecked()]
        total = sum(self.TK_EXPECTED_S[k] for k in sel) or 1.0
        acc = 0.0
        running = None
        for k in sel:
            st = self.tk_status.get(k)
            if st in ("done", "skipped", "failed"):
                acc += self.TK_EXPECTED_S[k]
            elif st == "running":
                running = k
                acc += min(time.time() - self.tk_stage_t0.get(k, time.time()), 0.95 * self.TK_EXPECTED_S[k])
        self.tk_progress.setValue(int(1000 * acc / total))
        label = dict(TURNKEY_STAGES).get(running, "")
        self.tk_progress.setFormat(f"%p %  -  {label}" if running else "%p %")
        if running:
            r = self.tk_stage_row[running]
            self.tk_stage_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"{time.time() - self.tk_stage_t0[running]:.0f} s"))
        el = time.time() - self.tk_t0
        self.tk_elapsed.setText(f"elapsed {int(el // 60)}:{int(el % 60):02d}")

    def _tk_trace(self, res):
        ax = getattr(res, "axis", "")
        conv = 1.0 / (MCF_RPM_TO_RADS * self.pp.value())
        cap = getattr(res, "capture", None)
        if ax in ("d", "q"):
            d = ax == "d"
            self.plot_tk.setTitle(f"I{ax} current step")
            self.plot_tk.setLabel("left", "Current", "A")
            self.curve_tka.setData(cap.t * 1e3, cap.data[FW.ICMD_D if d else FW.ICMD_Q])
            self.curve_tkb.setData(cap.t * 1e3, cap.data[FW.I_D if d else FW.I_Q])
        elif ax == "w":
            self.plot_tk.setTitle("speed step")
            self.plot_tk.setLabel("left", "Speed", "rpm")
            self.curve_tka.setData(cap.t * 1e3, cap.data[FW.OMEGA_CMD] * conv)
            self.curve_tkb.setData(cap.t * 1e3, cap.data[FW.OMEGA] * conv)
        elif ax in ("e", "b") and cap is not None:
            self.plot_tk.setTitle("estimated back-EMF" if ax == "e" else "back-EMF with zero current after the I-f drag")
            self.plot_tk.setLabel("left", "Voltage", "V")
            self.curve_tka.setData(cap.t * 1e3, cap.data[FW.ES_A])
            self.curve_tkb.setData(cap.t * 1e3, cap.data[FW.ES_B])

    def _tk_fill_table(self, before: dict, after: dict, m: Optional[MotorMeasurement]):
        rows = []
        for label, key, scale, unit, dig in self.TK_ROWS:
            if key not in before and key not in after:
                continue
            b = f"{before[key] * scale:.{dig}f}" if key in before else "-"
            a = f"{after[key] * scale:.{dig}f}" if key in after else "-"
            rows.append((label, b, a, unit, key in before and key in after and abs(after[key] - before[key]) > 1e-12 * max(1, abs(before[key]))))
            if key == "est_flux":
                pp = self.pp.value()
                for k_i, name in ((0, "line-to-line peak"), (1, "line-to-line RMS")):
                    b = f"{ke_v_per_krpm(before[key], pp)[k_i]:.3f}" if key in before else "-"
                    a = f"{ke_v_per_krpm(after[key], pp)[k_i]:.3f}" if key in after else "-"
                    rows.append((f"Estimator: BEMF constant, {name}", b, a, "V/krpm", rows[-1][4]))
        if m is not None:
            for label, val, unit, _ in m.rows():
                rows.append((f"Measured: {label}", "", val, unit, False))
        self.tk_table.setRowCount(len(rows))
        for r, (label, b, a, unit, changed) in enumerate(rows):
            for c, text in enumerate((label, b, a, unit)):
                it = QtWidgets.QTableWidgetItem(text)
                it.setToolTip(text)
                if c in (1, 2):
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if c == 2 and changed:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                    it.setForeground(QtGui.QBrush(QtGui.QColor(110, 210, 110)))
                self.tk_table.setItem(r, c, it)

    def _ask_motor_data(self) -> bool:
        """Popup for the nameplate data before a turnkey run; OK writes the values back to the motor data fields."""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Motor data")
        lay = QtWidgets.QFormLayout(dlg)
        v = spin(1, 100, self.v_rated.value(), 1, 1, " V")
        n = spin(100, 30000, self.n_rated.value(), 0, 100, " rpm")
        i = spin(0.1, 50, self.i_rated.value(), 2, 0.5, " A")
        pp = QtWidgets.QSpinBox()
        pp.setRange(1, 50)
        pp.setValue(self.pp.value())
        kv = spin(0, 20000, self.kv.value(), 0, 10, " rpm/V")
        kv.setSpecialValueText("unknown")
        kv.setToolTip(self.kv.toolTip())
        lay.addRow("Rated voltage (DC)", v)
        lay.addRow("Rated speed", n)
        lay.addRow("Rated current (peak)", i)
        lay.addRow("Pole pairs", pp)
        lay.addRow("Kv (optional)", kv)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addRow(bb)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return False
        self.v_rated.setValue(v.value())
        self.n_rated.setValue(n.value())
        self.i_rated.setValue(i.value())
        self.pp.setValue(pp.value())
        self.kv.setValue(kv.value())
        return True

    def do_turnkey(self):
        if not self._ask_motor_data():
            return
        try:
            rpms = self.ident_speeds()
        except TunerAbort as exc:
            QtWidgets.QMessageBox.warning(self, "Speeds", str(exc))
            return
        stages = [k for k, _ in TURNKEY_STAGES if self.tk_checks[k].isChecked()]
        if not stages:
            self.append_log("turnkey: no stage selected")
            return
        if not self.connected:                            # connect first; without harness on the chip: load it
            self._turnkey_prepare(rpms, stages)
            return
        self._turnkey_go(rpms, stages)

    def _is_harness_path(self, path: str) -> bool:
        """the file (ELF / hex / bin) is a build of the tuner harness mb_float.X"""
        harness_dir = os.path.normcase(os.path.dirname(os.path.abspath(DEFAULT_ELF)))
        return bool(path) and os.path.normcase(os.path.dirname(os.path.abspath(path))) == harness_dir

    def _tk_prep_status(self, text: str):
        self.tk_progress.setValue(0)
        self.tk_progress.setFormat(text)
        self.append_log("turnkey: " + text)

    def _turnkey_prepare(self, rpms, stages):
        """Run turnkey without tuner connection: connect; when the chip runs another firmware (a generated project) or none,
        load the harness mb_float.X with the boot loader first, then connect and start the turnkey run."""
        def connected(ok: bool):
            if ok and self.connected:
                self.tabs.setCurrentIndex(self.tabs.indexOf(self.tk_page))
                self._turnkey_go(rpms, stages)
            else:
                self._tk_prep_status("not started - no connection to the tuner harness")

        if self.sim_check.isChecked():
            self.connect_target(then=connected)
            return
        self._x2c_close_own()                             # firmware without harness connected for the pyX2Cscope tab
        port, xbaud, candidates = self.port_combo.currentText(), self.baud_spin.value(), self._elf_candidates()
        self._tk_prep_status("checking the firmware on the chip ...")

        def work():
            crc = boot_update.running_code_crc(port, xbaud)
            return crc, (boot_update.elf_for_code_crc(crc, candidates) if crc is not None else None)

        def identified(ok, msg, res):
            if not ok:
                self._tk_prep_status(f"not started - {msg}")
                return
            crc, elf = res
            if elf and self._is_harness_path(elf):
                self._tk_prep_status("tuner harness on the chip - connecting ...")
                self.connect_target(then=connected)
                return
            if crc is not None and not elf:               # none of the known builds: no boot request to unknown addresses
                self._tk_prep_status(f"unknown firmware (code CRC 0x{crc:08X}) - connecting with the ELF of the connection bar ...")
                self.connect_target(then=connected)
                return
            image = boot_update.default_application_image()
            errs = (boot_compat.check_project(hardware.MB_FLOAT)[0] if image and os.path.exists(image)
                    else ["the harness mb_float.X is not built"])
            try:
                img = boot_image.load_image(image)[0] if not errs else None
            except Exception as exc:                      # noqa: BLE001
                errs, img = [str(exc)], None
            if errs:
                self._tk_prep_status("not started - the harness can not be loaded")
                QtWidgets.QMessageBox.warning(self, "Turnkey", "The chip does not run the tuner harness mb_float.X, and the "
                                              "harness build can not be loaded with the boot loader:\n\n- " + "\n- ".join(errs)
                                              + "\n\nBuild mb_float.X for this board (Hardware tab: Apply and build).")
                return
            what = ("no application (the boot loader waits for an image)" if crc is None else
                    os.path.splitext(os.path.basename(elf))[0])
            if QtWidgets.QMessageBox.question(
                    self, "Turnkey - load the tuner harness",
                    f"The chip runs {what}, not the tuner harness mb_float.X that the turnkey tuning needs.\n\n"
                    f"Load the harness with the boot loader now and start the turnkey tuning afterwards?\n\n{image}\n\n"
                    "The motor must be stopped (the boot request is ignored while it runs).") != QtWidgets.QMessageBox.Yes:
                self._tk_prep_status("not started")
                return
            self._tk_prep_status("loading the tuner harness with the boot loader ...")

            def loaded(ok2: bool, verified: bool, msg2: str):
                if ok2 and verified:
                    self._tk_prep_status("harness loaded - connecting ...")
                    self.connect_target(then=connected)
                else:
                    self._tk_prep_status("not started - harness not loaded: " + (msg2 or "the new firmware did not answer"))
            self._boot_start(image, img, request=crc is not None, then=loaded)

        self._boot_run(work, identified)

    def _turnkey_go(self, rpms, stages):
        t = self.tuner
        t.motor = self.motor()
        tp, sp, esp, reps = self.tune_params(), self.speed_params(), self.est_tune_params(), self.m_repeats.value()
        tp.q_mode = "locked"
        prior = MotorMeasurement(pole_pairs=self.pp.value())
        if "measure" not in stages:
            prior = self.meas                     # use earlier measurement results (estimator model stage)
        self.turnkey_active = True
        self._tk_reset()
        self.tk_t0 = time.time()
        self.tk_timer.start()
        self.append_log(f"TURNKEY: {len(stages)} stages, roughly {sum(self.TK_EXPECTED_S[k] for k in stages) / 60:.0f} min "
                        f"- the motor will be held and will spin ...")
        stage_cb, part = self.bridge.stage.emit, self.bridge.partial.emit

        def work():
            return t.turnkey(tp, sp, esp, reps, rpms, stages, on_stage=stage_cb, on_partial=part, prior=prior)

        def finish():
            self.turnkey_active = False
            self.tk_timer.stop()

        def done(res: TurnkeyResult):
            self._tk_tick()
            finish()
            self.tk_progress.setValue(1000)
            self.tk_progress.setFormat("finished")
            m = res.measurement
            if "measure" in stages:
                self._show_measurement(m)
                self._bw_from_measurement(m)
                if m.config:                       # motor setup (startup, estimator thresholds) for the export
                    self.motor_cfg = dict(m.config)
                if math.isfinite(m.r_phase):
                    self.r_spin.setValue(m.r_phase)
                if math.isfinite(m.ld) and math.isfinite(m.lq):
                    self.ld_spin.setValue(m.ld * 1e6)
                    self.lq_spin.setValue(m.lq * 1e6)
            a = res.after
            self._show_gains(a)
            self._show_speed_gains(a)
            if "est_rs" in a:
                self._show_est_params({k[4:]: v for k, v in a.items() if k.startswith("est_")})
            self._tk_fill_table(res.before, a, m if "measure" in stages else None)
            self.append_log(f"TURNKEY finished in {(time.time() - self.tk_t0) / 60:.1f} min - values are in the controller RAM; "
                            f"use 'Write results into the firmware source...' to keep them after a reset")

        def failed(msg: str):
            finish()
            self.tk_progress.setFormat("stopped" if "stopped by user" in msg else "aborted")
            if math.isfinite(self.meas.r_phase) or math.isfinite(self.meas.flux_e):
                self._show_measurement(self.meas)
            QtCore.QTimer.singleShot(200, self._tk_refresh_after_fail)

        self.run_job(work, done, on_fail=failed)

    def _tk_refresh_after_fail(self):
        """Read the (restored) values back so the GUI fields match the target again."""
        if not self.connected or self.tuner is None:
            return
        if self.job is not None and self.job.isRunning():
            QtCore.QTimer.singleShot(500, self._tk_refresh_after_fail)
            return
        t = self.tuner

        def work():
            return t.snapshot_params()

        def done(s):
            self._show_gains(s)
            self._show_speed_gains(s)
            if "est_rs" in s:
                self._show_est_params({k[4:]: v for k, v in s.items() if k.startswith("est_")})
            self.append_log("turnkey: values read back from the target (restored to the state before the run)")
        self.run_job(work, done)

    # ================================================================ sensorless estimator tab
    def _build_est_page(self):
        page = QtWidgets.QWidget()
        self.est_page = page
        self.rotor_tabs.addTab(page, "Sensorless estimator")
        root = QtWidgets.QHBoxLayout(page)
        colA, colB = self._two_columns(root)

        info = QtWidgets.QLabel(
            "The motor runs sensorless at the test speed. The true electrical speed is taken from the rotation rate of the "
            "estimated back-EMF vector (independent of the flux parameter); its amplitude gives the flux linkage. A flux "
            "error shows up as a static PLL angle error. The filter scan judges angle error and speed noise during speed steps.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9ab")
        colA.addWidget(info)

        g = QtWidgets.QGroupBox("Estimator parameters (target firmware)")
        gl = QtWidgets.QGridLayout(g)
        self.e_rs = spin(0.002, 100, 0.241, 4, 0.01, " ohm")
        self.e_l0 = spin(1, 200000, 117.25, 2, 5, " uH")
        self.e_flux = spin(0.05, 1000, 9.2823, 4, 0.1, " mV*s")
        self.e_ke = QtWidgets.QLabel("")
        self.e_ke.setStyleSheet("color:#9ab")
        self.e_kesdq = spin(100, 5000, 731.8, 1, 25, " rad/s")
        self.e_kvel = spin(50, 4000, 456.5, 1, 25, " rad/s")
        rows = [("Rs", self.e_rs), ("L0 = (Ld+Lq)/2", self.e_l0), ("Flux linkage", self.e_flux)]
        r = 0
        for label, w in rows:
            gl.addWidget(QtWidgets.QLabel(label), r, 0)
            gl.addWidget(w, r, 1)
            r += 1
        gl.addWidget(self.e_ke, r - 1, 2, 1, 2)
        gl.addWidget(QtWidgets.QLabel("e_dq filter pole"), r, 0)
        gl.addWidget(self.e_kesdq, r, 1)
        gl.addWidget(QtWidgets.QLabel("Speed filter pole"), r + 1, 0)
        gl.addWidget(self.e_kvel, r + 1, 1)
        self.e_flux.valueChanged.connect(self._est_changed)
        self.pp.valueChanged.connect(self._est_changed)
        self.e_status = QtWidgets.QLabel("")
        self.e_status.setWordWrap(True)
        gl.addWidget(self.e_status, r + 2, 0, 1, 4)
        self.eread_btn = QtWidgets.QPushButton("Read from target")
        self.ewrite_btn = QtWidgets.QPushButton("Write to target")
        self.erevert_btn = QtWidgets.QPushButton("Revert to initial")
        self.euse_btn = QtWidgets.QPushButton("Use R and L from the current-loop tab")
        self.eread_btn.clicked.connect(self.do_read_est)
        self.ewrite_btn.clicked.connect(self.do_write_est)
        self.erevert_btn.clicked.connect(self.do_revert_est)
        self.euse_btn.clicked.connect(self.do_use_rl)
        gl.addWidget(self.eread_btn, r + 3, 0, 1, 2)
        gl.addWidget(self.ewrite_btn, r + 3, 2, 1, 2)
        gl.addWidget(self.erevert_btn, r + 4, 0, 1, 2)
        gl.addWidget(self.euse_btn, r + 5, 0, 1, 4)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Test settings (speed steps use the Speed loop tab settings)")
        gl = QtWidgets.QGridLayout(g)
        self.e_base = spin(10, 40000, 1200, 0, 100, " rpm")
        self.e_base_auto = QtWidgets.QCheckBox("auto")
        self.e_base_auto.setChecked(True)
        self.e_base_auto.toggled.connect(self._update_est_derived)
        gl.addWidget(QtWidgets.QLabel("Diagnostic speed"), 0, 0)
        gl.addWidget(self.e_base, 0, 1)
        gl.addWidget(self.e_base_auto, 0, 2)
        self.e_apply = QtWidgets.QCheckBox("write the result to the target")
        self.e_apply.setChecked(True)
        gl.addWidget(self.e_apply, 1, 0, 1, 3)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("Actions")
        gl = QtWidgets.QGridLayout(g)
        self.ecap_btn = QtWidgets.QPushButton("Capture diagnostics")
        self.live_btn_e = QtWidgets.QPushButton("Live diagnostics")
        self.live_btn_e.setCheckable(True)
        self.eflux_btn = QtWidgets.QPushButton("Calibrate flux linkage")
        self.epll_btn = QtWidgets.QPushButton("Auto-tune PLL filters")
        self.stop_btn_e = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.stop_btn_e.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.efault_btn = QtWidgets.QPushButton("Clear fault")
        self.ecap_btn.clicked.connect(self.do_capture_est)
        self.live_btn_e.clicked.connect(self.toggle_live_est)
        self.eflux_btn.clicked.connect(self.do_calibrate_flux)
        self.epll_btn.clicked.connect(self.do_tune_pll)
        self.stop_btn_e.clicked.connect(self.do_stop)
        self.efault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.ecap_btn, 0, 0)
        gl.addWidget(self.live_btn_e, 0, 1)
        gl.addWidget(self.eflux_btn, 1, 0)
        gl.addWidget(self.epll_btn, 1, 1)
        gl.addWidget(self.stop_btn_e, 2, 0)
        gl.addWidget(self.efault_btn, 2, 1)
        colB.addWidget(g)
        colA.addStretch(1)
        colB.addStretch(1)
        self.est_btns = [self.eread_btn, self.euse_btn, self.ecap_btn, self.eflux_btn, self.efault_btn]
        self.est_write_btns = [self.ewrite_btn, self.erevert_btn, self.epll_btn]

        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        self.plot_e1 = pg.PlotWidget(title="Estimated back-EMF (alpha / beta)")
        self.plot_e1.setLabel("left", "Voltage", "V")
        self.plot_e1.addLegend(offset=(10, 10))
        self.plot_e1.showGrid(x=True, y=True, alpha=0.25)
        self.curve_ea = self.plot_e1.plot(pen=pg.mkPen((90, 170, 255), width=2), name="e alpha")
        self.curve_eb = self.plot_e1.plot(pen=pg.mkPen((255, 120, 70), width=2), name="e beta")
        self.plot_e2 = pg.PlotWidget(title="PLL angle error")
        self.plot_e2.setLabel("left", "Angle error", "deg")
        self.plot_e2.showGrid(x=True, y=True, alpha=0.25)
        self.plot_e2.setXLink(self.plot_e1)
        self.curve_eang = self.plot_e2.plot(pen=pg.mkPen((220, 120, 220), width=2))
        self.plot_e3 = pg.PlotWidget(title="Speed: estimator output vs true (back-EMF rotation)")
        self.plot_e3.setLabel("left", "Speed", "rpm (mechanical)")
        self.plot_e3.setLabel("bottom", "Time", "ms")
        self.plot_e3.addLegend(offset=(10, 10))
        self.plot_e3.showGrid(x=True, y=True, alpha=0.25)
        self.plot_e3.setXLink(self.plot_e1)
        self.curve_ew = self.plot_e3.plot(pen=pg.mkPen((120, 220, 120), width=2), name="estimated")
        self.curve_etrue = self.plot_e3.plot(pen=pg.mkPen((230, 230, 230), width=1, style=QtCore.Qt.DashLine), name="true")
        right.addWidget(self.plot_e1, 3)
        right.addWidget(self.plot_e2, 2)
        right.addWidget(self.plot_e3, 3)
        self.e_metrics_label = QtWidgets.QLabel("no capture yet")
        self.e_metrics_label.setStyleSheet("font-family:Consolas,monospace;font-size:12px;padding:4px")
        self.e_metrics_label.setTextFormat(QtCore.Qt.RichText)
        self.e_metrics_label.setWordWrap(True)
        right.addWidget(self.e_metrics_label)
        self._update_est_derived()
        self._est_changed()

    # ================================================================ HFI tab (after the estimator)
    def _build_hfi_page(self):
        page = QtWidgets.QWidget()
        self.hfi_page = page
        self.rotor_tabs.addTab(page, "HFI (standstill)")
        self.hfi_supported = False
        self.hfi_last_result = None
        self.confirm_hfi = True
        root = QtWidgets.QHBoxLayout(page)
        colA, colB = self._two_columns(root)

        info = QtWidgets.QLabel(
            "High-frequency injection finds the rotor position from the saliency (Ld != Lq) - at standstill and at low speed, "
            "without back-EMF. A high-frequency voltage is injected in the estimated d axis (square wave at half the PWM "
            "frequency, or a sine wave); the q-axis HF current is proportional to sin(2 x angle error) and drives a PLL. "
            "Before the loop closes a few voltage pulses (30 deg apart) give the d axis, two longer pulses the magnet polarity. "
            "The test then applies a torque (or speed) command from standstill. HFI needs |Ld - Lq| / max(Ld, Lq) >= "
            f"{core.HFI_MIN_SALIENCY * 100:.0f} %, otherwise this tab stays disabled.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9ab")
        colA.addWidget(info)

        g = QtWidgets.QGroupBox("Saliency (from the current-loop tab)")
        gl = QtWidgets.QGridLayout(g)
        self.h_ld_lbl = QtWidgets.QLabel("")
        self.h_lq_lbl = QtWidgets.QLabel("")
        self.h_sal_lbl = QtWidgets.QLabel("")
        self.h_sal_lbl.setWordWrap(True)
        gl.addWidget(QtWidgets.QLabel("Ld"), 0, 0)
        gl.addWidget(self.h_ld_lbl, 0, 1)
        gl.addWidget(QtWidgets.QLabel("Lq"), 0, 2)
        gl.addWidget(self.h_lq_lbl, 0, 3)
        gl.addWidget(self.h_sal_lbl, 1, 0, 1, 4)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Start-up with initial position detection + HFI")
        gl = QtWidgets.QGridLayout(g)
        self.h_enable = QtWidgets.QCheckBox("Enable: start from zero speed with initial position detection (IPD) + HFI")
        self.h_enable.setToolTip("Checked: the spin-up test below runs the motor from standstill with IPD + HFI up to the selected percentage "
                                 "of the nominal speed, and the generated firmware (Parameters / firmware export tab) starts the motor "
                                 "this way: pulses, HFI to that speed, then the back-EMF estimator takes over. If the pulses fail the "
                                 "generated firmware uses the I-f startup.")
        self.h_pct = spin(2, 60, 20, 0, 1, " %")
        self.h_pct.setToolTip("speed up to which HFI runs the motor, as a percentage of the nominal speed (motor data); "
                              "generated firmware: handover to the back-EMF estimator at this speed")
        self.h_pct_rpm = QtWidgets.QLabel("")
        self.h_pct_rpm.setStyleSheet("color:#9ab")
        gl.addWidget(self.h_enable, 0, 0, 1, 4)
        gl.addWidget(QtWidgets.QLabel("Run with HFI up to"), 1, 0)
        gl.addWidget(self.h_pct, 1, 1)
        gl.addWidget(self.h_pct_rpm, 1, 2, 1, 2)
        self.h_enable.toggled.connect(self._hfi_enable_changed)
        self.h_pct.valueChanged.connect(self._hfi_enable_changed)
        self.n_rated.valueChanged.connect(self._hfi_enable_changed)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Injection and observer")
        gl = QtWidgets.QGridLayout(g)
        self.h_mode = QtWidgets.QComboBox()
        self.h_mode.addItem("Square wave, half the PWM frequency (10 kHz)", 0)
        self.h_mode.addItem("Sine wave, adjustable frequency", 1)
        self.h_vh = spin(0.05, 20, 4.8, 2, 0.1, " V")
        self.h_fh = spin(100, 8000, 3000, 0, 100, " Hz")
        self.h_bw = spin(2, 900, 20, 0, 5, " Hz")
        self.h_zeta = spin(0.3, 3.0, 1.0, 2, 0.1, "")
        self.h_cs = spin(-30, 30, 0.0, 2, 0.1, " deg/A")
        self.h_vh.setToolTip("amplitude of the injected voltage in the estimated d axis (both signal forms)")
        self.h_fh.setToolTip("sine carrier frequency; keep it well above the current-loop bandwidth (the current loop "
                             "would suppress the injected current) and below 40 % of the PWM frequency")
        self.h_bw.setToolTip("PLL natural frequency. Square wave: noise limited on the board, 20 Hz works, up to 160 Hz. Sine: the firmware limits it to 3 % of the carrier "
                             "(the demodulation filters sit inside the loop)")
        self.h_cs.setToolTip("cross-saturation compensation: the saliency axis shifts with the q current; angle offset "
                             "subtracted per ampere of torque current (0 = none)")
        gl.addWidget(QtWidgets.QLabel("Signal"), 0, 0)
        gl.addWidget(self.h_mode, 0, 1, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Amplitude Vh"), 1, 0)
        gl.addWidget(self.h_vh, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Sine frequency"), 1, 2)
        gl.addWidget(self.h_fh, 1, 3)
        gl.addWidget(QtWidgets.QLabel("PLL bandwidth"), 2, 0)
        gl.addWidget(self.h_bw, 2, 1)
        gl.addWidget(QtWidgets.QLabel("PLL damping"), 2, 2)
        gl.addWidget(self.h_zeta, 2, 3)
        gl.addWidget(QtWidgets.QLabel("Cross-saturation"), 3, 0)
        gl.addWidget(self.h_cs, 3, 1)
        self.h_mode.currentIndexChanged.connect(self._hfi_mode_changed)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Test")
        gl = QtWidgets.QGridLayout(g)
        self.h_control = QtWidgets.QComboBox()
        self.h_control.addItem("Torque: iq command from standstill", "torque")
        self.h_control.addItem("Speed: speed loop on the HFI speed", "speed")
        self.h_iq = spin(-9, 9, 1.2, 2, 0.1, " A")
        self.h_speed = spin(-3000, 3000, 200, 0, 50, " rpm")
        self.h_hold = spin(0.1, 3, 0.12, 2, 0.05, " s")
        self.h_hold.setToolTip("standstill with the observer running before the command is applied")
        self.h_run = spin(0.1, 3, 0.13, 2, 0.05, " s")
        self.h_maxrpm = spin(20, 20000, 600, 0, 50, " rpm")
        self.h_slew = spin(10, 20000, 200, 0, 50, " A/s")
        self.h_control.setToolTip("Torque: with a free rotor the torque accelerates it within milliseconds; it is tapered towards "
                                  "the speed limit. For a high-torque test clamp or load the shaft.")
        self.h_maxrpm.setToolTip("HFI is a standstill / low-speed method: torque is tapered to zero towards this speed (fail above 1.5 x)")
        gl.addWidget(QtWidgets.QLabel("Command"), 0, 0)
        gl.addWidget(self.h_control, 0, 1, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Torque iq"), 1, 0)
        gl.addWidget(self.h_iq, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Speed"), 1, 2)
        gl.addWidget(self.h_speed, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Hold time"), 2, 0)
        gl.addWidget(self.h_hold, 2, 1)
        gl.addWidget(QtWidgets.QLabel("Command time"), 2, 2)
        gl.addWidget(self.h_run, 2, 3)
        gl.addWidget(QtWidgets.QLabel("Speed limit"), 3, 0)
        gl.addWidget(self.h_maxrpm, 3, 1)
        gl.addWidget(QtWidgets.QLabel("Current slew"), 3, 2)
        gl.addWidget(self.h_slew, 3, 3)
        self.h_control.currentIndexChanged.connect(self._hfi_mode_changed)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("Initial position (voltage pulses)")
        gl = QtWidgets.QGridLayout(g)
        self.h_init = QtWidgets.QCheckBox("detect the start angle with pulses")
        self.h_init.setChecked(True)
        self.h_theta0 = spin(-180, 180, 0, 1, 5, " deg")
        self.h_pv = spin(0.1, 24, 3.4, 2, 0.1, " V")
        self.h_pn = QtWidgets.QSpinBox()
        self.h_pn.setRange(1, 20)
        self.h_pn.setValue(2)
        self.h_polv = spin(0.1, 24, 5.2, 2, 0.1, " V")
        self.h_poln = QtWidgets.QSpinBox()
        self.h_poln.setRange(1, 20)
        self.h_poln.setValue(5)
        self.h_imax = spin(0.5, 20, 8.0, 1, 0.5, " A")
        self.h_pinv = QtWidgets.QCheckBox("invert polarity decision")
        self.h_pinv.setToolTip("only if the observer starts 180 deg off for this motor (saturation behaves the other way round)")
        self.h_pn.setToolTip("scan pulse: +V for n control cycles (50 us each), then -V for n cycles")
        self.h_init.toggled.connect(self._hfi_mode_changed)
        gl.addWidget(self.h_init, 0, 0, 1, 4)
        gl.addWidget(QtWidgets.QLabel("Start angle (manual)"), 1, 0)
        gl.addWidget(self.h_theta0, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Scan pulse"), 2, 0)
        gl.addWidget(self.h_pv, 2, 1)
        gl.addWidget(self.h_pn, 2, 2)
        gl.addWidget(QtWidgets.QLabel("cycles"), 2, 3)
        gl.addWidget(QtWidgets.QLabel("Polarity pulse"), 3, 0)
        gl.addWidget(self.h_polv, 3, 1)
        gl.addWidget(self.h_poln, 3, 2)
        gl.addWidget(QtWidgets.QLabel("cycles"), 3, 3)
        gl.addWidget(QtWidgets.QLabel("Pulse current limit"), 4, 0)
        gl.addWidget(self.h_imax, 4, 1)
        gl.addWidget(self.h_pinv, 4, 2, 1, 2)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("Actions")
        gl = QtWidgets.QGridLayout(g)
        self.h_suggest_btn = QtWidgets.QPushButton("Suggest settings from the motor data")
        self.h_pulse_btn = QtWidgets.QPushButton("Initial position only")
        self.h_test_btn = QtWidgets.QPushButton("Run HFI test")
        self.h_test_btn.setStyleSheet("font-weight:bold")
        self.h_spin_btn = QtWidgets.QPushButton("Run spin-up test (IPD + HFI, standstill to the selected speed)")
        self.h_spin_btn.setStyleSheet("background:#2a7a3a;color:white;font-weight:bold;padding:5px")
        self.h_spin_btn.setToolTip("Needs 'Enable' above: initial position pulses, then the speed loop on the HFI speed from standstill "
                                   "to the selected percentage of the nominal speed (free rotor)")
        self.h_spin_btn.clicked.connect(self.do_hfi_spinup)
        self.stop_btn_h = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.stop_btn_h.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.h_fault_btn = QtWidgets.QPushButton("Clear fault")
        self.h_suggest_btn.clicked.connect(self.do_hfi_suggest)
        self.h_pulse_btn.clicked.connect(lambda: self.do_hfi(False))
        self.h_test_btn.clicked.connect(lambda: self.do_hfi(True))
        self.stop_btn_h.clicked.connect(self.do_stop)
        self.h_fault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.h_suggest_btn, 0, 0, 1, 2)
        gl.addWidget(self.h_spin_btn, 1, 0, 1, 2)
        gl.addWidget(self.h_pulse_btn, 2, 0)
        gl.addWidget(self.h_test_btn, 2, 1)
        gl.addWidget(self.stop_btn_h, 3, 0)
        gl.addWidget(self.h_fault_btn, 3, 1)
        self.h_status = QtWidgets.QLabel("")
        self.h_status.setWordWrap(True)
        gl.addWidget(self.h_status, 4, 0, 1, 2)
        colB.addWidget(g)
        colA.addStretch(1)
        colB.addStretch(1)
        self.hfi_btns = [self.h_suggest_btn, self.h_pulse_btn, self.h_test_btn, self.h_fault_btn]

        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        self.plot_h1 = pg.PlotWidget(title="Rotor angle (electrical)")
        self.plot_h1.setLabel("left", "Angle", "deg")
        self.plot_h1.addLegend(offset=(10, 10))
        self.plot_h1.showGrid(x=True, y=True, alpha=0.25)
        self.curve_hth = self.plot_h1.plot(pen=pg.mkPen((90, 170, 255), width=2), name="HFI estimate")
        self.curve_htrue = self.plot_h1.plot(pen=pg.mkPen((230, 230, 230), width=1, style=QtCore.Qt.DashLine), name="true (simulation)")
        self.plot_h2 = pg.PlotWidget(title="Angle error")
        self.plot_h2.setLabel("left", "Error", "deg")
        self.plot_h2.addLegend(offset=(10, 10))
        self.plot_h2.showGrid(x=True, y=True, alpha=0.25)
        self.plot_h2.setXLink(self.plot_h1)
        self.curve_herr = self.plot_h2.plot(pen=pg.mkPen((220, 120, 220), width=2), name="PLL error estimate")
        self.curve_herrt = self.plot_h2.plot(pen=pg.mkPen((255, 200, 80), width=2), name="est - true (simulation)")
        self.plot_h3 = pg.PlotWidget(title="Currents")
        self.plot_h3.setLabel("left", "Current", "A")
        self.plot_h3.addLegend(offset=(10, 10))
        self.plot_h3.showGrid(x=True, y=True, alpha=0.25)
        self.plot_h3.setXLink(self.plot_h1)
        self.curve_hiq = self.plot_h3.plot(pen=pg.mkPen((255, 120, 70), width=2), name="iq")
        self.curve_hid = self.plot_h3.plot(pen=pg.mkPen((120, 220, 120), width=2), name="id")
        self.plot_h4 = pg.PlotWidget(title="Speed")
        self.plot_h4.setLabel("left", "Speed", "rpm (mechanical)")
        self.plot_h4.setLabel("bottom", "Time", "ms")
        self.plot_h4.addLegend(offset=(10, 10))
        self.plot_h4.showGrid(x=True, y=True, alpha=0.25)
        self.plot_h4.setXLink(self.plot_h1)
        self.curve_hrpm = self.plot_h4.plot(pen=pg.mkPen((120, 220, 120), width=2), name="HFI speed")
        self.curve_hrpmt = self.plot_h4.plot(pen=pg.mkPen((230, 230, 230), width=1, style=QtCore.Qt.DashLine), name="true (simulation)")
        right.addWidget(self.plot_h1, 3)
        right.addWidget(self.plot_h2, 2)
        right.addWidget(self.plot_h3, 2)
        right.addWidget(self.plot_h4, 2)
        bottom = QtWidgets.QHBoxLayout()
        self.plot_h5 = pg.PlotWidget(title="Initial position: current rise per pulse direction")
        self.plot_h5.setLabel("left", "Current rise", "A")
        self.plot_h5.setLabel("bottom", "Pulse direction", "deg")
        self.plot_h5.showGrid(x=True, y=True, alpha=0.25)
        self.plot_h5.setFixedHeight(190)
        self.curve_hscan = self.plot_h5.plot(pen=None, symbol="o", symbolSize=7, symbolBrush=(90, 170, 255), name="pulses")
        self.curve_hfit = self.plot_h5.plot(pen=pg.mkPen((255, 200, 80), width=2))
        self.curve_hpol = self.plot_h5.plot(pen=None, symbol="t", symbolSize=11, symbolBrush=(255, 120, 70))
        self.line_hdet = pg.InfiniteLine(angle=90, pen=pg.mkPen((120, 220, 120), width=2, style=QtCore.Qt.DashLine))
        self.plot_h5.addItem(self.line_hdet)
        self.h_metrics = QtWidgets.QLabel("no test yet")
        self.h_metrics.setStyleSheet("font-family:Consolas,monospace;font-size:12px;padding:4px")
        self.h_metrics.setTextFormat(QtCore.Qt.RichText)
        self.h_metrics.setWordWrap(True)
        bottom.addWidget(self.plot_h5, 1)
        bottom.addWidget(self.h_metrics, 1)
        right.addLayout(bottom)

        self.ld_spin.valueChanged.connect(self._hfi_update_enabled)
        self.lq_spin.valueChanged.connect(self._hfi_update_enabled)
        self._hfi_spin_target = None
        self._hfi_mode_changed()
        self._hfi_update_enabled()
        self._hfi_enable_changed()

    def _hfi_mode_changed(self, *_):
        sine = self.h_mode.currentData() == 1
        self.h_fh.setEnabled(sine)
        speed = self.h_control.currentData() == "speed"
        self.h_iq.setEnabled(not speed)
        self.h_speed.setEnabled(speed)
        self.h_theta0.setEnabled(not self.h_init.isChecked())
        for w in (self.h_pv, self.h_pn, self.h_polv, self.h_poln, self.h_imax, self.h_pinv):
            w.setEnabled(self.h_init.isChecked())

    def _hfi_update_enabled(self, *_):
        """the tab is usable only for a salient motor: |Ld - Lq| / max(Ld, Lq) >= 10 %"""
        ld, lq = self.ld_spin.value() * 1e-6, self.lq_spin.value() * 1e-6
        sal = core.hfi_saliency(ld, lq)
        ok = core.hfi_usable(ld, lq)
        self.hfi_ok = ok
        self._rotor_select_sync()
        self.h_ld_lbl.setText(f"{ld * 1e6:.1f} uH")
        self.h_lq_lbl.setText(f"{lq * 1e6:.1f} uH")
        if ok:
            self.h_sal_lbl.setText(f"Lq / Ld differ by {sal * 100:.1f} % (>= {core.HFI_MIN_SALIENCY * 100:.0f} %): HFI can be used.")
            self.h_sal_lbl.setStyleSheet("color:#7d7")
        else:
            self.h_sal_lbl.setText(f"Lq / Ld differ by only {sal * 100:.1f} % (< {core.HFI_MIN_SALIENCY * 100:.0f} %): too little saliency "
                                   "for high-frequency injection - the tab is disabled.")
            self.h_sal_lbl.setStyleSheet("color:#e96")
        i = self.rotor_tabs.indexOf(self.hfi_page)
        self.rotor_tabs.setTabEnabled(i, ok)
        self.rotor_tabs.setTabToolTip(i, "" if ok else f"Needs Ld and Lq to differ by at least {core.HFI_MIN_SALIENCY * 100:.0f} % "
                                                        f"(now {sal * 100:.1f} %) - measure the motor or enter Ld / Lq on the current-loop tab")
        if not ok and self.rotor_tabs.currentIndex() == i:
            self.rotor_tabs.setCurrentIndex(self.rotor_tabs.indexOf(self.est_page))
        if hasattr(self, "connect_btn"):
            self._set_hfi_buttons()

    def hfi_target_rpm(self) -> float:
        """speed up to which HFI runs the motor: the selected percentage of the nominal speed"""
        return self.h_pct.value() / 100.0 * self.n_rated.value()

    def hfi_start_enabled(self) -> bool:
        """IPD + HFI start is selected and possible (salient motor): used by the spin-up test and the firmware export"""
        return bool(self.h_enable.isChecked() and getattr(self, "hfi_ok", False))

    # ================================================================ Hall sensor tab (rotor position)
    def _build_hall_page(self):
        page = QtWidgets.QWidget()
        self.hall_page = page
        self.rotor_tabs.addTab(page, "Hall sensors")
        self.hall_supported = False
        self.hall_table = None                      # (seq, edge rad) of the last calibration
        root = QtWidgets.QHBoxLayout(page)
        colA, colB = self._two_columns(root)

        info = QtWidgets.QLabel(
            "FOC on the angle of the three Hall sensors of the connected motor. The Hall lines are read from PORT C "
            "(default A = RC6, B = RC7, C = RC8, the lines of the Hall connector J5 / the QEI pins - check with the live "
            "monitor below by turning the shaft by hand). The calibration aligns the rotor with a d current, turns the "
            "current field forward and backward and records the electrical angle of the six Hall transitions (the mean "
            "of both directions cancels the rotor lag). The loop then runs on the sector boundaries, interpolated with the "
            "speed measured between transitions, and on the sector centre at standstill. The shaft must be free to turn.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9ab")
        colA.addWidget(info)

        self.hl_group = g = QtWidgets.QGroupBox("Hall inputs (PORT C bit numbers)")
        gl = QtWidgets.QGridLayout(g)
        self.hl_pa = QtWidgets.QSpinBox(); self.hl_pb = QtWidgets.QSpinBox(); self.hl_pc = QtWidgets.QSpinBox()
        for w, v in ((self.hl_pa, 6), (self.hl_pb, 7), (self.hl_pc, 8)):
            w.setRange(0, 15)
            w.setValue(v)
        self.hl_inv = QtWidgets.QSpinBox()
        self.hl_inv.setRange(0, 7)
        self.hl_inv.setToolTip("XOR mask on the 3-bit code (bit 0 = A, 1 = B, 2 = C) for inverted sensor outputs")
        self.hl_live = QtWidgets.QLabel("not connected")
        self.hl_live.setStyleSheet("font-family:Consolas,monospace")
        gl.addWidget(QtWidgets.QLabel("Hall A"), 0, 0)
        gl.addWidget(self.hl_pa, 0, 1)
        gl.addWidget(QtWidgets.QLabel("Hall B"), 0, 2)
        gl.addWidget(self.hl_pb, 0, 3)
        gl.addWidget(QtWidgets.QLabel("Hall C"), 1, 0)
        gl.addWidget(self.hl_pc, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Invert mask"), 1, 2)
        gl.addWidget(self.hl_inv, 1, 3)
        gl.addWidget(self.hl_live, 2, 0, 1, 4)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Calibration")
        gl = QtWidgets.QGridLayout(g)
        self.hl_ical = spin(0.3, 5, 3.0, 1, 0.5, " A")
        self.hl_ical.setToolTip("d current that holds the rotor on the turning field; more for a loaded or high-friction shaft")
        self.hl_rate = spin(0.5, 20, 4.0, 1, 0.5, " rad/s")
        self.hl_rate.setToolTip("speed of the turning field (electrical); slow enough that the rotor follows without lag")
        self.hl_reuse = QtWidgets.QCheckBox("reuse the last calibration (no sweep)")
        self.hl_reuse.setToolTip("skips the alignment / sweep: only valid while the rotor and the Hall sensors are unchanged")
        self.hl_table_lbl = QtWidgets.QLabel("no calibration yet")
        self.hl_table_lbl.setWordWrap(True)
        self.hl_table_lbl.setTextFormat(QtCore.Qt.RichText)
        gl.addWidget(QtWidgets.QLabel("Calibration current"), 0, 0)
        gl.addWidget(self.hl_ical, 0, 1)
        gl.addWidget(QtWidgets.QLabel("Field speed"), 0, 2)
        gl.addWidget(self.hl_rate, 0, 3)
        gl.addWidget(self.hl_reuse, 1, 0, 1, 4)
        gl.addWidget(self.hl_table_lbl, 2, 0, 1, 4)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Test")
        gl = QtWidgets.QGridLayout(g)
        self.hl_control = QtWidgets.QComboBox()
        self.hl_control.addItem("Torque: iq command", "torque")
        self.hl_control.addItem("Speed: speed loop on the Hall speed", "speed")
        self.hl_iq = spin(-9, 9, 1.0, 2, 0.1, " A")
        self.hl_speed = spin(-3000, 3000, 300, 0, 50, " rpm")
        self.hl_hold = spin(0.1, 3, 0.5, 2, 0.05, " s")
        self.hl_run = spin(0.1, 3, 1.5, 2, 0.05, " s")
        self.hl_maxrpm = spin(20, 20000, 1000, 0, 50, " rpm")
        self.hl_slew = spin(10, 20000, 100, 0, 50, " A/s")
        self.hl_interp = QtWidgets.QCheckBox("interpolate between the Hall transitions")
        self.hl_interp.setChecked(True)
        self.hl_off = spin(-60, 60, 0.0, 1, 1.0, " deg")
        self.hl_off.setToolTip("manual angle offset added to the Hall angle; with a correct calibration it stays at 0")
        self.hl_maxrpm.setToolTip("torque is tapered to zero towards this speed; the mode fails above 1.5 x")
        gl.addWidget(QtWidgets.QLabel("Command"), 0, 0)
        gl.addWidget(self.hl_control, 0, 1, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Torque iq"), 1, 0)
        gl.addWidget(self.hl_iq, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Speed"), 1, 2)
        gl.addWidget(self.hl_speed, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Hold time"), 2, 0)
        gl.addWidget(self.hl_hold, 2, 1)
        gl.addWidget(QtWidgets.QLabel("Command time"), 2, 2)
        gl.addWidget(self.hl_run, 2, 3)
        gl.addWidget(QtWidgets.QLabel("Speed limit"), 3, 0)
        gl.addWidget(self.hl_maxrpm, 3, 1)
        gl.addWidget(QtWidgets.QLabel("Current slew"), 3, 2)
        gl.addWidget(self.hl_slew, 3, 3)
        gl.addWidget(self.hl_interp, 4, 0, 1, 4)
        gl.addWidget(QtWidgets.QLabel("Angle offset"), 5, 0)
        gl.addWidget(self.hl_off, 5, 1)
        self.hl_control.currentIndexChanged.connect(self._hall_mode_changed)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("Actions")
        gl = QtWidgets.QGridLayout(g)
        self.hl_cal_btn = QtWidgets.QPushButton("Calibrate the Hall sectors")
        self.hl_test_btn = QtWidgets.QPushButton("Run FOC test with Hall sensors")
        self.hl_test_btn.setStyleSheet("background:#2a7a3a;color:white;font-weight:bold;padding:5px")
        self.stop_btn_hl = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.stop_btn_hl.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.hl_fault_btn = QtWidgets.QPushButton("Clear fault")
        self.hl_cal_btn.clicked.connect(lambda: self.do_hall(False))
        self.hl_test_btn.clicked.connect(lambda: self.do_hall(True))
        self.stop_btn_hl.clicked.connect(self.do_stop)
        self.hl_fault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.hl_cal_btn, 0, 0, 1, 2)
        gl.addWidget(self.hl_test_btn, 1, 0, 1, 2)
        gl.addWidget(self.stop_btn_hl, 2, 0)
        gl.addWidget(self.hl_fault_btn, 2, 1)
        self.hl_status = QtWidgets.QLabel("")
        self.hl_status.setWordWrap(True)
        gl.addWidget(self.hl_status, 3, 0, 1, 2)
        colB.addWidget(g)
        colA.addStretch(1)
        colB.addStretch(1)
        self.hall_btns = [self.hl_cal_btn, self.hl_test_btn, self.hl_fault_btn]

        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        self.plot_hl1 = pg.PlotWidget(title="Hall angle (electrical)")
        self.plot_hl1.setLabel("left", "Angle", "deg")
        self.plot_hl1.showGrid(x=True, y=True, alpha=0.25)
        self.curve_hlth = self.plot_hl1.plot(pen=pg.mkPen((90, 170, 255), width=2))
        self.plot_hl2 = pg.PlotWidget(title="Speed from the Hall sensors")
        self.plot_hl2.setLabel("left", "Speed", "rpm (mechanical)")
        self.plot_hl2.showGrid(x=True, y=True, alpha=0.25)
        self.plot_hl2.setXLink(self.plot_hl1)
        self.curve_hlrpm = self.plot_hl2.plot(pen=pg.mkPen((120, 220, 120), width=2))
        self.plot_hl3 = pg.PlotWidget(title="Currents")
        self.plot_hl3.setLabel("left", "Current", "A")
        self.plot_hl3.setLabel("bottom", "Time", "ms")
        self.plot_hl3.addLegend(offset=(10, 10))
        self.plot_hl3.showGrid(x=True, y=True, alpha=0.25)
        self.plot_hl3.setXLink(self.plot_hl1)
        self.curve_hliq = self.plot_hl3.plot(pen=pg.mkPen((255, 120, 70), width=2), name="iq")
        self.curve_hlid = self.plot_hl3.plot(pen=pg.mkPen((120, 220, 120), width=2), name="id")
        right.addWidget(self.plot_hl1, 3)
        right.addWidget(self.plot_hl2, 2)
        right.addWidget(self.plot_hl3, 2)
        self.hl_metrics = QtWidgets.QLabel("no test yet")
        self.hl_metrics.setStyleSheet("font-family:Consolas,monospace;font-size:12px;padding:4px")
        self.hl_metrics.setTextFormat(QtCore.Qt.RichText)
        self.hl_metrics.setWordWrap(True)
        right.addWidget(self.hl_metrics)

        self.hall_pin_timer = QtCore.QTimer(self)
        self.hall_pin_timer.setInterval(300)
        self.hall_pin_timer.timeout.connect(self._hall_pin_poll)
        self.hall_pin_timer.start()
        self._hall_mode_changed()

    def _hall_mode_changed(self, *_):
        speed = self.hl_control.currentData() == "speed"
        self.hl_iq.setEnabled(not speed)
        self.hl_speed.setEnabled(speed)

    def _set_hall_buttons(self):
        c = getattr(self, "connected", False) and not getattr(self, "busy", False)
        ok = c and self.hall_supported
        for w in self.hall_btns:
            w.setEnabled(bool(ok))
        self.stop_btn_hl.setEnabled(getattr(self, "connected", False))
        if getattr(self, "connected", False) and not self.hall_supported:
            self.hl_status.setText("The firmware on the chip has no Hall mode - build and flash the updated mb_float.X.")

    def _hall_pin_poll(self):
        """live Hall code / PORT C bits (the firmware reads them every millisecond when no Hall run is active)"""
        if not (getattr(self, "connected", False) and self.hall_supported) or getattr(self, "busy", False):
            return
        if self.rotor_tabs.currentWidget() is not self.hall_page or self.tabs.currentWidget() is not self.rotor_tabs:
            return
        if (self.job is not None and self.job.isRunning()) or (self.poll_job is not None and self.poll_job.isRunning()):
            return
        try:
            p = self.tuner.hall_pins()
        except Exception:                                      # noqa: BLE001
            return
        code, pc = p["raw"], p["portc"]
        bits = "  ".join(f"RC{b}={(pc >> b) & 1}" for b in (6, 7, 8))
        self.hl_live.setText(f"Hall code C B A = {code >> 2 & 1}{code >> 1 & 1}{code & 1}   |   {bits}   (turn the shaft by hand)")

    def hall_params(self) -> "HallParams":
        reuse = self.hl_reuse.isChecked() and self.hall_table is not None
        return HallParams(
            control=str(self.hl_control.currentData()), iq=self.hl_iq.value(), speed_rpm=self.hl_speed.value(),
            max_rpm=self.hl_maxrpm.value(), i_slew=self.hl_slew.value(), cal_current=self.hl_ical.value(),
            cal_rate=self.hl_rate.value(), calibrate=not reuse, table=self.hall_table if reuse else None,
            interp=self.hl_interp.isChecked(), offset_deg=self.hl_off.value(), pin_a=self.hl_pa.value(),
            pin_b=self.hl_pb.value(), pin_c=self.hl_pc.value(), invert=self.hl_inv.value(),
            t_hold=self.hl_hold.value(), t_run=self.hl_run.value())

    def do_hall(self, full: bool):
        if self.tuner is None or not self.hall_supported:
            return
        hp = self.hall_params()
        if isinstance(self.backend, SimBackend):
            self.append_log("the Hall sensors need the real board (the simulator has none)")
            return
        what = ("then the motor gets " + (f"torque current iq = {hp.iq:.1f} A" if hp.control == "torque"
                                          else f"a speed command of {hp.speed_rpm:.0f} rpm")) if full else "no torque follows"
        if QtWidgets.QMessageBox.question(
                self, "Hall test",
                (f"The rotor is aligned with {hp.cal_current:.1f} A and the field is turned forward and backward by about two "
                 "electrical revolutions (the shaft moves), " if hp.calibrate else "The stored calibration is used, ")
                + f"{what}.\n\nThe shaft must be free to turn. Continue?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
            return
        t = self.tuner
        self.hl_status.setText("running ...")
        self.append_log("Hall test: " + ("calibration, then closed loop on the Hall angle" if full else "calibration only"))

        def fail(msg):
            self.hl_status.setText("<span style='color:#e66'>" + msg + "</span>")
            r = getattr(t, "hall_last", None)
            if r is not None and r.seq:
                self._hall_show_table(r)

        self.run_job(lambda: t.run_hall(hp) if full else t.hall_calibrate(hp), self.on_hall_result, "Hall", on_fail=fail)

    def _hall_show_table(self, r):
        rows = "".join(f"<tr><td>{k}&nbsp;</td><td>{c:03b}&nbsp;</td><td>{e:+.1f}&nbsp;deg&nbsp;</td><td>{s:.1f}&nbsp;deg</td></tr>"
                       for k, (c, e, s) in enumerate(zip(r.seq, r.edge_deg, r.span_deg)))
        self.hl_table_lbl.setText("<table><tr><td>sector&nbsp;</td><td>code C B A&nbsp;</td><td>entered at&nbsp;</td><td>width</td></tr>"
                                  + rows + "</table>")

    def on_hall_result(self, r: "HallResult"):
        try:
            self.hall_table = self.tuner.hall_table()
        except Exception:                                      # noqa: BLE001
            self.hall_table = None
        self._hall_show_table(r)
        cap = r.cap
        if cap is not None:
            d = cap.data
            t = np.arange(len(d["mcf.hall.rpm"])) * cap.dt * 1000.0
            self.curve_hlth.setData(t, np.degrees(np.unwrap(d["mcf.hall.theta"])))
            self.curve_hlrpm.setData(t, d["mcf.hall.rpm"])
            self.curve_hliq.setData(t, d[FW.I_Q])
            self.curve_hlid.setData(t, d[FW.I_D])

        def col(ok):
            return "#7d7" if ok else "#e96"
        worst = max(abs(s - 60.0) for s in r.span_deg) if r.span_deg else float("nan")
        rows = [("Hall sequence (rising angle)", " ".join(f"{c:03b}" for c in r.seq), len(set(r.seq)) == 6),
                ("Sector widths (ideal 60 deg)", ", ".join(f"{s:.0f}" for s in r.span_deg), worst < 15.0),
                ("Worst deviation", f"{worst:.1f} deg", worst < 15.0)]
        ok = worst < 15.0
        if cap is not None:
            rows += [("Torque current reached", f"{r.iq_end:.2f} A", True), ("Speed at the end", f"{r.rpm_end:.0f} rpm", True),
                     ("d current (rms)", f"{r.id_rms:.2f} A", r.id_rms < 1.0),
                     ("Speed ripple", f"{r.speed_ripple_pct:.1f} %", r.speed_ripple_pct < 15.0)]
        self.hl_metrics.setText("<table>" + "".join(f"<tr><td>{a}&nbsp;&nbsp;</td><td style='color:{col(k)}'>{b}</td></tr>"
                                                     for a, b, k in rows) + "</table>")
        self.hl_status.setText("done" if ok else "<span style='color:#e96'>unusual sector widths: check wiring / pins</span>")

    # ================================================================ quadrature encoder (QEI) tab (rotor position)
    def _build_qei_page(self):
        page = QtWidgets.QWidget()
        self.qei_page = page
        self.rotor_tabs.addTab(page, "Encoder (QEI)")
        self.qei_supported = False
        self.qei_cal = None                         # (zero count, direction) of the last calibration
        root = QtWidgets.QHBoxLayout(page)
        colA, colB = self._two_columns(root)

        info = QtWidgets.QLabel(
            "FOC on the angle of an incremental quadrature encoder (A / B / index on RC6 / RC7 / RC8; the QEI / HALL switch "
            "of the inverter board selects which one drives these lines). The position counter runs in modulo mode "
            "0 ... counts per revolution - 1 (4 x lines). The calibration aligns the rotor with a d current at electrical "
            "angle 0, turns the field a quarter electrical revolution forward and back (counting direction and counts per "
            "electrical revolution are checked against lines and pole pairs) and takes the count at angle 0 as the zero. "
            "Firmware and tab are untested on hardware so far. The shaft must be free to turn.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#9ab")
        colA.addWidget(info)

        g = QtWidgets.QGroupBox("Encoder settings")
        gl = QtWidgets.QGridLayout(g)
        self.q_lines = QtWidgets.QSpinBox()
        self.q_lines.setRange(1, 16383)
        self.q_lines.setValue(1000)
        self.q_lines.setToolTip("encoder lines per revolution (PPR); the decoder counts 4 x lines per revolution (max. 65535 counts)")
        self.q_cpr = QtWidgets.QLabel("")
        self.q_swap = QtWidgets.QCheckBox("swap A / B")
        self.q_swap.setToolTip("swaps the decoder inputs: reverses the counting direction (the calibration also detects the direction)")
        self.q_index = QtWidgets.QCheckBox("capture the index pulse")
        self.q_index.setToolTip("latches the position count at every index pulse (monitor value; use it to check lines per revolution)")
        self.q_win = QtWidgets.QSpinBox()
        self.q_win.setRange(4, 2000)
        self.q_win.setValue(100)
        self.q_win.setSuffix(" cycles")
        self.q_win.setToolTip("speed = position change over this many 50 us control cycles; longer = smoother at low speed")
        self.q_filt = spin(0.02, 1.0, 0.4, 2, 0.05, "")
        self.q_filt.setToolTip("speed low-pass coefficient per measurement (1 = none)")
        self.q_live = QtWidgets.QLabel("not connected")
        self.q_live.setStyleSheet("font-family:Consolas,monospace")
        self.q_lines.valueChanged.connect(self._qei_cpr_changed)
        gl.addWidget(QtWidgets.QLabel("Lines per revolution"), 0, 0)
        gl.addWidget(self.q_lines, 0, 1)
        gl.addWidget(QtWidgets.QLabel("Counts per rev."), 0, 2)
        gl.addWidget(self.q_cpr, 0, 3)
        gl.addWidget(self.q_swap, 1, 0, 1, 2)
        gl.addWidget(self.q_index, 1, 2, 1, 2)
        gl.addWidget(QtWidgets.QLabel("Speed window"), 2, 0)
        gl.addWidget(self.q_win, 2, 1)
        gl.addWidget(QtWidgets.QLabel("Speed filter"), 2, 2)
        gl.addWidget(self.q_filt, 2, 3)
        gl.addWidget(self.q_live, 3, 0, 1, 4)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Calibration")
        gl = QtWidgets.QGridLayout(g)
        self.q_ical = spin(0.3, 5, 3.0, 1, 0.5, " A")
        self.q_ical.setToolTip("d current that holds the rotor on the turning field; more for a loaded or high-friction shaft")
        self.q_rate = spin(0.5, 20, 4.0, 1, 0.5, " rad/s")
        self.q_reuse = QtWidgets.QCheckBox("reuse the last calibration (no alignment)")
        self.q_reuse.setToolTip("uses the stored zero count and direction: only valid while the encoder is not re-mounted or slipping")
        self.q_cal_lbl = QtWidgets.QLabel("no calibration yet")
        self.q_cal_lbl.setWordWrap(True)
        gl.addWidget(QtWidgets.QLabel("Calibration current"), 0, 0)
        gl.addWidget(self.q_ical, 0, 1)
        gl.addWidget(QtWidgets.QLabel("Field speed"), 0, 2)
        gl.addWidget(self.q_rate, 0, 3)
        gl.addWidget(self.q_reuse, 1, 0, 1, 4)
        gl.addWidget(self.q_cal_lbl, 2, 0, 1, 4)
        colA.addWidget(g)

        g = QtWidgets.QGroupBox("Test")
        gl = QtWidgets.QGridLayout(g)
        self.q_control = QtWidgets.QComboBox()
        self.q_control.addItem("Torque: iq command", "torque")
        self.q_control.addItem("Speed: speed loop on the encoder speed", "speed")
        self.q_iq = spin(-9, 9, 1.0, 2, 0.1, " A")
        self.q_speed = spin(-3000, 3000, 300, 0, 50, " rpm")
        self.q_hold = spin(0.1, 3, 0.5, 2, 0.05, " s")
        self.q_run = spin(0.1, 3, 1.5, 2, 0.05, " s")
        self.q_maxrpm = spin(20, 20000, 1000, 0, 50, " rpm")
        self.q_slew = spin(10, 20000, 100, 0, 50, " A/s")
        self.q_off = spin(-60, 60, 0.0, 1, 1.0, " deg")
        self.q_off.setToolTip("manual angle offset added to the encoder angle; with a correct calibration it stays at 0")
        self.q_maxrpm.setToolTip("torque is tapered to zero towards this speed; the mode fails above 1.5 x")
        gl.addWidget(QtWidgets.QLabel("Command"), 0, 0)
        gl.addWidget(self.q_control, 0, 1, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Torque iq"), 1, 0)
        gl.addWidget(self.q_iq, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Speed"), 1, 2)
        gl.addWidget(self.q_speed, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Hold time"), 2, 0)
        gl.addWidget(self.q_hold, 2, 1)
        gl.addWidget(QtWidgets.QLabel("Command time"), 2, 2)
        gl.addWidget(self.q_run, 2, 3)
        gl.addWidget(QtWidgets.QLabel("Speed limit"), 3, 0)
        gl.addWidget(self.q_maxrpm, 3, 1)
        gl.addWidget(QtWidgets.QLabel("Current slew"), 3, 2)
        gl.addWidget(self.q_slew, 3, 3)
        gl.addWidget(QtWidgets.QLabel("Angle offset"), 4, 0)
        gl.addWidget(self.q_off, 4, 1)
        self.q_control.currentIndexChanged.connect(self._qei_mode_changed)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("Position loop (on top of the speed loop)")
        gl = QtWidgets.QGridLayout(g)
        self.q_pos_en = QtWidgets.QCheckBox("enable the position loop")
        self.q_pos_en.setToolTip("cascade: position error x gain = speed command (limited) for the speed loop; implies the speed loop. "
                                 "The position is multi-turn and counted from the start of the run (0 = start position).")
        self.q_pos_kp = spin(0.1, 200, 10, 1, 1, " 1/s")
        self.q_pos_kp.setToolTip("speed command per position error: 10 1/s = 600 rpm per revolution of error; the speed loop must be "
                                 "several times faster (position bandwidth ~ Kp / 2 pi)")
        self.q_pos_vmax = spin(1, 20000, 500, 0, 50, " rpm")
        self.q_pos_vmax.setToolTip("speed limit of the position loop (also limited by the speed limit above)")
        self.q_pos_step = spin(-36000, 36000, 90, 0, 10, " deg")
        self.q_pos_step.setToolTip("position step applied in the test (mechanical degrees, relative to the start position)")
        self.q_pos_en.toggled.connect(self._qei_mode_changed)
        gl.addWidget(self.q_pos_en, 0, 0, 1, 4)
        gl.addWidget(QtWidgets.QLabel("Position gain"), 1, 0)
        gl.addWidget(self.q_pos_kp, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Speed limit"), 1, 2)
        gl.addWidget(self.q_pos_vmax, 1, 3)
        gl.addWidget(QtWidgets.QLabel("Test step"), 2, 0)
        gl.addWidget(self.q_pos_step, 2, 1)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("Actions")
        gl = QtWidgets.QGridLayout(g)
        self.q_cal_btn = QtWidgets.QPushButton("Calibrate zero and direction")
        self.q_test_btn = QtWidgets.QPushButton("Run FOC test with the encoder")
        self.q_test_btn.setStyleSheet("background:#2a7a3a;color:white;font-weight:bold;padding:5px")
        self.stop_btn_q = QtWidgets.QPushButton("STOP / SAFE STATE")
        self.stop_btn_q.setStyleSheet("background:#a02020;color:white;font-weight:bold;padding:6px")
        self.q_fault_btn = QtWidgets.QPushButton("Clear fault")
        self.q_cal_btn.clicked.connect(lambda: self.do_qei(False))
        self.q_test_btn.clicked.connect(lambda: self.do_qei(True))
        self.stop_btn_q.clicked.connect(self.do_stop)
        self.q_fault_btn.clicked.connect(self.do_clear_fault)
        gl.addWidget(self.q_cal_btn, 0, 0, 1, 2)
        gl.addWidget(self.q_test_btn, 1, 0, 1, 2)
        gl.addWidget(self.stop_btn_q, 2, 0)
        gl.addWidget(self.q_fault_btn, 2, 1)
        self.q_status = QtWidgets.QLabel("")
        self.q_status.setWordWrap(True)
        gl.addWidget(self.q_status, 3, 0, 1, 2)
        colB.addWidget(g)
        colA.addStretch(1)
        colB.addStretch(1)
        self.qei_btns = [self.q_cal_btn, self.q_test_btn, self.q_fault_btn]

        right = QtWidgets.QVBoxLayout()
        root.addLayout(right, 1)
        self.plot_q1 = pg.PlotWidget(title="Encoder angle (electrical)")
        self.plot_q1.setLabel("left", "Angle", "deg")
        self.plot_q1.showGrid(x=True, y=True, alpha=0.25)
        self.curve_qth = self.plot_q1.plot(pen=pg.mkPen((90, 170, 255), width=2))
        self.plot_q2 = pg.PlotWidget(title="Speed from the encoder")
        self.plot_q2.setLabel("left", "Speed", "rpm (mechanical)")
        self.plot_q2.showGrid(x=True, y=True, alpha=0.25)
        self.plot_q2.setXLink(self.plot_q1)
        self.curve_qrpm = self.plot_q2.plot(pen=pg.mkPen((120, 220, 120), width=2))
        self.plot_q3 = pg.PlotWidget(title="Currents")
        self.plot_q3.setLabel("left", "Current", "A")
        self.plot_q3.setLabel("bottom", "Time", "ms")
        self.plot_q3.addLegend(offset=(10, 10))
        self.plot_q3.showGrid(x=True, y=True, alpha=0.25)
        self.plot_q3.setXLink(self.plot_q1)
        self.curve_qiq = self.plot_q3.plot(pen=pg.mkPen((255, 120, 70), width=2), name="iq")
        self.curve_qid = self.plot_q3.plot(pen=pg.mkPen((120, 220, 120), width=2), name="id")
        right.addWidget(self.plot_q1, 3)
        right.addWidget(self.plot_q2, 2)
        right.addWidget(self.plot_q3, 2)
        self.plot_q4 = pg.PlotWidget(title="Position (position loop)")
        self.plot_q4.setLabel("left", "Position", "deg (mechanical)")
        self.plot_q4.addLegend(offset=(10, 10))
        self.plot_q4.showGrid(x=True, y=True, alpha=0.25)
        self.plot_q4.setXLink(self.plot_q1)
        self.curve_qpa = self.plot_q4.plot(pen=pg.mkPen((90, 170, 255), width=2), name="actual")
        self.curve_qpc = self.plot_q4.plot(pen=pg.mkPen((230, 230, 230), width=1, style=QtCore.Qt.DashLine), name="command")
        right.addWidget(self.plot_q4, 2)
        self.q_metrics = QtWidgets.QLabel("no test yet")
        self.q_metrics.setStyleSheet("font-family:Consolas,monospace;font-size:12px;padding:4px")
        self.q_metrics.setTextFormat(QtCore.Qt.RichText)
        self.q_metrics.setWordWrap(True)
        right.addWidget(self.q_metrics)

        self.qei_pin_timer = QtCore.QTimer(self)
        self.qei_pin_timer.setInterval(300)
        self.qei_pin_timer.timeout.connect(self._qei_poll)
        self.qei_pin_timer.start()
        self._qei_cpr_changed()
        self._qei_mode_changed()

    def _qei_cpr_changed(self, *_):
        cpr = 4 * self.q_lines.value()
        self.q_cpr.setText(f"{cpr}" + ("" if cpr <= 65535 else " (max 65535)"))

    def _qei_mode_changed(self, *_):
        pos = self.q_pos_en.isChecked()
        speed = self.q_control.currentData() == "speed"
        self.q_iq.setEnabled(not speed and not pos)
        self.q_speed.setEnabled(speed and not pos)
        self.q_control.setEnabled(not pos)
        for w in (self.q_pos_kp, self.q_pos_vmax, self.q_pos_step):
            w.setEnabled(pos)

    def _set_qei_buttons(self):
        c = getattr(self, "connected", False) and not getattr(self, "busy", False)
        ok = c and self.qei_supported
        for w in self.qei_btns:
            w.setEnabled(bool(ok))
        self.stop_btn_q.setEnabled(getattr(self, "connected", False))
        if getattr(self, "connected", False) and not self.qei_supported:
            self.q_status.setText("The firmware on the chip has no encoder mode - build and flash the updated mb_float.X.")

    def _qei_poll(self):
        """live position count / index capture (the firmware refreshes them every millisecond)"""
        if not (getattr(self, "connected", False) and self.qei_supported) or getattr(self, "busy", False):
            return
        if self.rotor_tabs.currentWidget() is not self.qei_page or self.tabs.currentWidget() is not self.rotor_tabs:
            return
        if (self.job is not None and self.job.isRunning()) or (self.poll_job is not None and self.poll_job.isRunning()):
            return
        try:
            m = self.tuner.qei_monitor()
        except Exception:                                      # noqa: BLE001
            return
        self.q_live.setText(f"position {m['pos']:5d} / {m['cpr']}   index capture {m['idx']:5d}   (turn the shaft by hand)")

    def qei_params(self) -> "QeiParams":
        reuse = self.q_reuse.isChecked() and self.qei_cal is not None
        return QeiParams(
            lines=self.q_lines.value(), control=str(self.q_control.currentData()), iq=self.q_iq.value(),
            speed_rpm=self.q_speed.value(), max_rpm=self.q_maxrpm.value(), i_slew=self.q_slew.value(),
            cal_current=self.q_ical.value(), cal_rate=self.q_rate.value(), calibrate=not reuse,
            zero=self.qei_cal[0] if reuse else None, dir=self.qei_cal[1] if reuse else 1,
            swap_ab=self.q_swap.isChecked(), use_index=self.q_index.isChecked(), speed_cycles=self.q_win.value(),
            speed_filt=self.q_filt.value(), offset_deg=self.q_off.value(), pos_loop=self.q_pos_en.isChecked(),
            pos_kp=self.q_pos_kp.value(), pos_speed_max=self.q_pos_vmax.value(), pos_step_deg=self.q_pos_step.value(), t_hold=self.q_hold.value(), t_run=self.q_run.value())

    def do_qei(self, full: bool):
        if self.tuner is None or not self.qei_supported:
            return
        qp = self.qei_params()
        if qp.cpr > 65535:
            self.append_log("the decoder counts at most 65535 per revolution: reduce the lines per revolution")
            return
        if isinstance(self.backend, SimBackend):
            self.append_log("the encoder needs the real board (the simulator has none)")
            return
        what = ("then the motor gets " + (f"torque current iq = {qp.iq:.1f} A" if qp.control == "torque"
                                          else f"a speed command of {qp.speed_rpm:.0f} rpm")) if full else "no torque follows"
        if QtWidgets.QMessageBox.question(
                self, "Encoder test",
                (f"The rotor is aligned with {qp.cal_current:.1f} A and the field is turned a quarter electrical revolution "
                 "forward and back (the shaft moves slightly), " if qp.calibrate else "The stored zero is used, ")
                + f"{what}.\n\nThe shaft must be free to turn. Continue?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
            return
        t = self.tuner
        self.q_status.setText("running ...")
        self.append_log("Encoder test: " + ("calibration, then closed loop on the encoder angle" if full else "calibration only"))

        def fail(msg):
            self.q_status.setText("<span style='color:#e66'>" + msg + "</span>")

        self.run_job(lambda: t.run_qei(qp) if full else t.qei_calibrate(qp), self.on_qei_result, "QEI", on_fail=fail)

    def on_qei_result(self, r: "QeiResult"):
        self.qei_cal = (r.zero, r.dir)
        self.q_cal_lbl.setText(f"zero count {r.zero}, direction {'+' if r.dir >= 0 else '-'}, "
                               f"counts per electrical rev. {r.ratio * 100:.0f} % of expected")
        cap = r.cap
        if cap is not None:
            d = cap.data
            t = np.arange(len(d["mcf.qei.rpm"])) * cap.dt * 1000.0
            self.curve_qth.setData(t, np.degrees(np.unwrap(d["mcf.qei.theta"])))
            self.curve_qrpm.setData(t, d["mcf.qei.rpm"])
            self.curve_qiq.setData(t, d[FW.I_Q])
            self.curve_qid.setData(t, d[FW.I_D])
            if "mcf.qei.posAct" in d:
                self.curve_qpa.setData(t, d["mcf.qei.posAct"])
                self.curve_qpc.setData(t, d["mcf.qei.posCmd"])
            else:
                self.curve_qpa.setData([], [])
                self.curve_qpc.setData([], [])

        def col(ok):
            return "#7d7" if ok else "#e96"
        rows = [("Zero count", f"{r.zero}", True), ("Counting direction", "+" if r.dir >= 0 else "-", True),
                ("Counts per electrical rev.", f"{r.ratio * 100:.0f} % of expected", 0.85 <= r.ratio <= 1.15)]
        ok = 0.85 <= r.ratio <= 1.15
        if cap is not None:
            rows += [("Torque current reached", f"{r.iq_end:.2f} A", True), ("Speed at the end", f"{r.rpm_end:.0f} rpm", True),
                     ("d current (rms)", f"{r.id_rms:.2f} A", r.id_rms < 1.0),
                     ("Speed ripple", f"{r.speed_ripple_pct:.1f} %", r.speed_ripple_pct < 15.0)]
            if not math.isnan(r.pos_error_deg):
                rows += [("Position at the end", f"{r.pos_final:.1f} deg (error {r.pos_error_deg:+.1f} deg)", abs(r.pos_error_deg) < 3.0),
                         ("Overshoot", f"{r.pos_overshoot_pct:.1f} %", r.pos_overshoot_pct < 10.0)]
        self.q_metrics.setText("<table>" + "".join(f"<tr><td>{a}&nbsp;&nbsp;</td><td style='color:{col(k)}'>{b}</td></tr>"
                                                    for a, b, k in rows) + "</table>")
        self.q_status.setText("done" if ok else "<span style='color:#e96'>unusual counts per electrical revolution: check lines and pole pairs</span>")

    # ---------------------------------------------------------------- rotor position solution selection
    def _build_rotor_select_page(self):
        page = QtWidgets.QWidget()
        self.rotor_tabs.insertTab(0, page, "Selection")
        lay = QtWidgets.QVBoxLayout(page)
        box = QtWidgets.QGroupBox("Rotor position solution")
        bl = QtWidgets.QVBoxLayout(box)
        self.rs_est = QtWidgets.QRadioButton("Sensorless estimator")
        self.rs_hfi = QtWidgets.QRadioButton("HFI (standstill): initial position detection + high-frequency injection from zero speed")
        self.rs_hall = QtWidgets.QRadioButton("Hall sensors: angle from the three Hall sensors, closed loop from standstill "
                                              "(generated firmware: needs the calibration of the Hall tab)")
        self.rs_qei = QtWidgets.QRadioButton("Encoder (QEI): angle from an incremental quadrature encoder, closed loop from standstill "
                                             "(generated firmware: needs the calibration of the encoder tab; one alignment after power-up)")
        self.rs_group = QtWidgets.QButtonGroup(page)
        for b in (self.rs_est, self.rs_hfi, self.rs_hall, self.rs_qei):
            self.rs_group.addButton(b)
            bl.addWidget(b)
        self.rs_note = QtWidgets.QLabel("")
        self.rs_note.setWordWrap(True)
        bl.addWidget(self.rs_note)
        lay.addWidget(box)
        # modulation scheme of the generated project (modulation.py, MCF_MODULATION)
        box = QtWidgets.QGroupBox("Modulation (generated project)")
        bl = QtWidgets.QVBoxLayout(box)
        self.rs_mod = QtWidgets.QComboBox()
        for sid, _num, lbl, txt in modulation.SCHEMES:
            self.rs_mod.addItem(f"{lbl} - {txt}", sid)
        self.rs_mod.setToolTip("Zero-sequence voltage of the PWM in the generated firmware; the line-to-line voltages are the same "
                               "for every scheme. A clamped phase is held at the limit of the duty window. Can be changed in the "
                               "running firmware: mcf.motor[k].ctl.modulation (0 ... 5).")
        self.rs_mod.currentIndexChanged.connect(lambda *_: self._export_refresh() if hasattr(self, "x_table") else None)
        bl.addWidget(self.rs_mod)
        lay.addWidget(box)
        # field weakening of the generated project (independent of the rotor position solution; fieldweak.py)
        box = QtWidgets.QGroupBox("Field weakening")
        bl = QtWidgets.QVBoxLayout(box)
        self.rs_fw = QtWidgets.QCheckBox("Field weakening in the generated project: negative d current above the voltage limit "
                                         "(works with every rotor position solution)")
        self.rs_fw.setToolTip("Generated project: above the speed where the back-EMF reaches the voltage limit, a negative d "
                              "current lowers the stator flux. The values are computed from the identified motor (Ld, flux "
                              "linkage), the rated voltage and the current limit - see the export table (MCF_FW_*).")
        self.rs_fw_info = QtWidgets.QLabel("")
        self.rs_fw_info.setWordWrap(True)
        self.rs_fw_info.setStyleSheet("color:#9ab")
        bl.addWidget(self.rs_fw)
        bl.addWidget(self.rs_fw_info)
        lay.addWidget(box)
        self.rs_fw.toggled.connect(self._fw_info_update)
        self.rs_fw.toggled.connect(lambda *_: self._export_refresh() if hasattr(self, "x_table") else None)
        self.rotor_tabs.currentChanged.connect(lambda i: self._fw_info_update() if self.rotor_tabs.widget(i) is page else None)
        lay.addStretch(1)
        self.rs_est.setChecked(True)
        self.rs_hfi.toggled.connect(self._rotor_select_changed)
        self.rs_hall.toggled.connect(self._rotor_select_hall)
        self.rs_qei.toggled.connect(self._rotor_select_hall)
        self.rs_hall.toggled.connect(lambda *_: self._export_refresh() if hasattr(self, "x_table") else None)
        self.rs_qei.toggled.connect(lambda *_: self._export_refresh() if hasattr(self, "x_table") else None)
        self._rotor_select_sync()
        self.rotor_tabs.setCurrentIndex(0)

    def fw_params(self) -> dict:
        """field weakening values of the motor (fieldweak.py) with the values of the export table (edits included)"""
        ov = getattr(self, "x_overrides", None) or {}
        pp = ov.get("MCF_POLE_PAIRS", float(self.pp.value()))
        flux = ov["MCF_KE_MECH"] / pp if "MCF_KE_MECH" in ov else self.e_flux.value() * 1e-3
        ld = ov.get("MCF_LD", self.ld_spin.value() * 1e-6)
        return fieldweak.fw_params(self.v_rated.value(), self.run_limits()["iq_max"], ld, flux, pp)

    def modulation_id(self) -> str:
        return str(self.rs_mod.currentData()) if getattr(self, "rs_mod", None) is not None else modulation.DEFAULT

    def fw_enabled(self) -> bool:
        return bool(getattr(self, "rs_fw", None) is not None and self.rs_fw.isChecked())

    def _fw_info_update(self, *_):
        if not hasattr(self, "x_oc"):
            return
        p, lim = self.fw_params(), self.run_limits()
        w = fieldweak.warnings(self.fw_enabled(), p, lim["speed_max"], self.v_rated.value())
        self.rs_fw_info.setText(fieldweak.info_text(self.fw_enabled(), p, lim["speed_max"])
                                + "".join(f"<br><span style='color:#e9a'>{t}</span>" for t in w))

    def _rotor_select_changed(self, hfi_on):
        if self.h_enable.isChecked() != hfi_on:
            self.h_enable.setChecked(hfi_on)

    def _rotor_select_hall(self, on):
        if on and self.h_enable.isChecked():
            self.h_enable.setChecked(False)               # Hall / encoder and HFI exclude each other

    def _rotor_select_sync(self):
        if not hasattr(self, "rs_hfi"):
            return
        ok = getattr(self, "hfi_ok", False)
        self.rs_hfi.setEnabled(ok)
        self.rs_note.setText("" if ok else "HFI is not available: Ld and Lq differ too little (see the HFI tab).")
        want = self.h_enable.isChecked() and ok
        hall = self.rs_hall.isChecked() and not want
        qei = self.rs_qei.isChecked() and not want
        for b in (self.rs_hfi, self.rs_hall, self.rs_qei):
            b.blockSignals(True)
        self.rs_hfi.setChecked(want)
        self.rs_hall.setChecked(hall)
        self.rs_qei.setChecked(qei)
        self.rs_est.setChecked(not want and not hall and not qei)
        for b in (self.rs_hfi, self.rs_hall, self.rs_qei):
            b.blockSignals(False)

    def _hfi_enable_changed(self, *_):
        self._rotor_select_sync()
        on = self.h_enable.isChecked()
        self.h_pct.setEnabled(on)
        self.h_pct_rpm.setText(f"= {self.hfi_target_rpm():.0f} rpm of the nominal {self.n_rated.value():.0f} rpm")
        if hasattr(self, "h_spin_btn"):
            self._set_hfi_buttons()
        if hasattr(self, "x_table") and hasattr(self, "tabs"):
            self._export_refresh()

    def _set_hfi_buttons(self):
        c = getattr(self, "connected", False) and not getattr(self, "busy", False)
        ok = c and self.hfi_ok and self.hfi_supported
        for w in self.hfi_btns:
            w.setEnabled(ok)
        self.h_spin_btn.setEnabled(bool(ok and self.h_enable.isChecked()))
        self.stop_btn_h.setEnabled(getattr(self, "connected", False))
        if getattr(self, "connected", False) and not self.hfi_supported:
            self.h_status.setText("The firmware on the chip has no HFI test - build and flash the updated mb_float.X.")
        elif not self.hfi_ok:
            self.h_status.setText("")

    def hfi_params(self) -> core.HfiParams:
        return core.HfiParams(
            ld=self.ld_spin.value() * 1e-6, lq=self.lq_spin.value() * 1e-6, mode=int(self.h_mode.currentData()),
            vh=self.h_vh.value(), fh=self.h_fh.value(), pll_bw_hz=self.h_bw.value(), zeta=self.h_zeta.value(),
            init_detect=self.h_init.isChecked(), theta_init_deg=self.h_theta0.value(), pulse_v=self.h_pv.value(),
            pulse_cycles=self.h_pn.value(), pol_v=self.h_polv.value(), pol_cycles=self.h_poln.value(),
            pulse_imax=self.h_imax.value(), pol_invert=self.h_pinv.isChecked(), control=str(self.h_control.currentData()),
            iq=self.h_iq.value(), speed_rpm=self.h_speed.value(), t_hold=self.h_hold.value(), t_run=self.h_run.value(),
            cs_deg_per_a=self.h_cs.value(), max_rpm=self.h_maxrpm.value(), i_slew=self.h_slew.value())

    def do_hfi_suggest(self):
        hp = self.hfi_params()
        s = core.suggest_hfi(self.motor(), hp.ld, hp.lq, hp.mode, hp.fh)
        self.h_vh.setValue(s["vh"])
        self.h_pv.setValue(s["pulse_v"])
        self.h_pn.setValue(s["pulse_cycles"])
        self.h_polv.setValue(s["pol_v"])
        self.h_poln.setValue(s["pol_cycles"])
        self.h_imax.setValue(s["pulse_imax"])
        self.h_bw.setValue(s["pll_bw_hz"])
        self.h_slew.setValue(s["i_slew"])
        self.append_log(f"HFI settings suggested from the motor data: Vh {s['vh']:.2f} V, scan pulse {s['pulse_v']:.2f} V x {s['pulse_cycles']}, "
                        f"polarity pulse {s['pol_v']:.2f} V x {s['pol_cycles']}, PLL {s['pll_bw_hz']:.0f} Hz, slew {s['i_slew']:.0f} A/s")

    def do_hfi(self, full: bool):
        if self.tuner is None:
            return
        if not self.hfi_ok:
            self.append_log("HFI needs Ld and Lq to differ by at least 10 %")
            return
        hp = self.hfi_params()
        if full and self.confirm_hfi and not isinstance(self.backend, SimBackend):
            what = (f"torque current iq = {hp.iq:.1f} A" if hp.control == "torque" else f"speed command {hp.speed_rpm:.0f} rpm")
            if QtWidgets.QMessageBox.question(
                    self, "HFI test", f"The rotor is pulsed to find its position, then the motor gets {what} from standstill.\n\n"
                    "The shaft must be free of loads that could be damaged, or clamped / braked for a high-torque test. Continue?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
                return
        t = self.tuner
        self.h_status.setText("running ...")
        self._hfi_spin_target = None
        self.append_log("HFI test: " + ("pulses, then closed loop from standstill" if full else "initial position only"))

        def fail(msg):
            self.h_status.setText("<span style='color:#e66'>" + msg + "</span>")
            r = getattr(t, "hfi_last", None)
            if r is not None and r.scan is not None:
                self._hfi_show_scan(r)

        self.run_job(lambda: t.run_hfi(hp) if full else t.hfi_pulses(hp), self.on_hfi_result, "HFI", on_fail=fail)

    def do_hfi_spinup(self):
        """IPD + HFI from standstill to the selected percentage of the nominal speed (speed loop on the HFI speed)"""
        if self.tuner is None or not self.hfi_start_enabled():
            return
        hp = self.hfi_params()
        target = self.hfi_target_rpm()
        hp.control, hp.speed_rpm = "speed", target
        hp.init_detect = True
        hp.max_rpm = 1.2 * target
        hp.t_hold, hp.t_run = 0.12, 0.6
        if self.confirm_hfi and not isinstance(self.backend, SimBackend):
            if QtWidgets.QMessageBox.question(
                    self, "HFI spin-up", f"The rotor is pulsed to find its position, then the motor is run from standstill to "
                    f"{target:.0f} rpm ({self.h_pct.value():.0f} % of the nominal speed) with the injected signal as the only position "
                    "information.\n\nThe shaft must be free to turn. Continue?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
                return
        t = self.tuner
        self.h_status.setText("running ...")
        self.append_log(f"HFI spin-up: pulses, then HFI from standstill to {target:.0f} rpm")
        self._hfi_spin_target = target

        def fail(msg):
            self.h_status.setText("<span style='color:#e66'>" + msg + "</span>")
            r = getattr(t, "hfi_last", None)
            if r is not None and r.scan is not None:
                self._hfi_show_scan(r)

        self.run_job(lambda: t.run_hfi(hp), self.on_hfi_result, "HFI", on_fail=fail)

    def _hfi_show_scan(self, r):
        if r.scan is None or not np.any(r.scan):
            return
        phi = np.radians(r.scan_deg)
        A = np.column_stack([np.ones_like(phi), np.cos(2 * phi), np.sin(2 * phi)])
        c, *_ = np.linalg.lstsq(A, r.scan, rcond=None)
        x = np.linspace(-180, 180, 361)
        xr = np.radians(x)
        self.curve_hscan.setData(r.scan_deg, r.scan)
        self.curve_hfit.setData(x, c[0] + c[1] * np.cos(2 * xr) + c[2] * np.sin(2 * xr))
        det = ((r.theta_det_deg + 180.0) % 360.0) - 180.0
        self.line_hdet.setValue(det)
        if r.pol is not None and np.any(r.pol):
            self.curve_hpol.setData([det, ((det + 360.0) % 360.0) - 180.0], [r.pol[0], r.pol[1]])

    def on_hfi_result(self, r: "core.HfiResult"):
        self.hfi_last_result = r
        self._hfi_show_scan(r)
        cap = r.cap
        if cap is not None:
            d = cap.data
            t = np.arange(len(d["mcf.hfi.err"])) * cap.dt * 1000.0
            self.curve_hth.setData(t, np.degrees(np.unwrap(d["mcf.hfi.theta"])))
            self.curve_herr.setData(t, np.degrees(d["mcf.hfi.err"]))
            self.curve_hiq.setData(t, d[FW.I_Q])
            self.curve_hid.setData(t, d[FW.I_D])
            self.curve_hrpm.setData(t, d["mcf.hfi.rpm"])
            if "sim.theta_true" in d:
                self.curve_htrue.setData(t, np.degrees(np.unwrap(d["sim.theta_true"])))
                self.curve_herrt.setData(t, core.hfi_model.angle_error_deg(d["mcf.hfi.theta"], d["sim.theta_true"]))
                self.curve_hrpmt.setData(t, d["sim.rpm_true"])
            else:
                for c in (self.curve_htrue, self.curve_herrt, self.curve_hrpmt):
                    c.setData([], [])
        def col(ok):
            return "#7d7" if ok else "#e96"
        rows = [("Start angle (pulses)", f"{r.theta_det_deg:.1f} deg el", True),
                ("Anisotropy measured / expected", f"{r.aniso:.3f} / {r.aniso_exp:.3f}", r.aniso >= 0.3 * r.aniso_exp),
                ("Polarity contrast", f"{r.pol_metric:+.3f}", abs(r.pol_metric) >= 0.02)]
        if cap is not None:
            rows += [("Torque current reached", f"{r.iq_end:.2f} A", True), ("Speed at the end", f"{r.rpm_end:.0f} rpm", True),
                     ("PLL error estimate (rms)", f"{r.err_rms_deg:.1f} deg", r.err_rms_deg < 10.0)]
            if not math.isnan(r.true_err_rms_deg):
                rows.append(("True angle error (simulation)", f"{r.true_err_rms_deg:.2f} deg rms, {r.true_err_max_deg:.1f} max", r.true_err_max_deg < 15.0))
        target = getattr(self, "_hfi_spin_target", None)
        if target and cap is not None:
            reached = abs(r.rpm_end) >= 0.9 * target and r.rpm_end * target > 0
            rows.append(("Spin-up target", f"{target:.0f} rpm: reached {r.rpm_end:.0f} rpm", reached))
            r.locked = bool(r.locked and reached)
        rows.append(("Result", "observer locked" if r.locked else "NOT locked", r.locked))
        self.h_metrics.setText("<table>" + "".join(f"<tr><td>{a}&nbsp;&nbsp;</td><td style='color:{col(ok)}'>{b}</td></tr>"
                                                    for a, b, ok in rows) + "</table>")
        self.h_status.setText("done" if r.locked else "<span style='color:#e96'>observer not locked</span>")

    # ================================================================ firmware export tab (after the estimator)
    def _build_export_page(self):
        page = QtWidgets.QWidget()
        self.tabs.addTab(page, "Parameters / firmware export")
        root = QtWidgets.QHBoxLayout(page)
        col = self._one_column(root, 600)

        g = QtWidgets.QGroupBox("Motor file")
        gl = QtWidgets.QGridLayout(g)
        self.mxml_load_btn = QtWidgets.QPushButton("Load motor...")
        self.mxml_load_btn.setToolTip("Reads a motorBench motor file (*.xml, also the motor_m1.xml of a generated project): Rs, Ld, "
                                      "Lq, Ke, J, B, Tf into the results and the nameplate (rated current, voltage, speed, pole "
                                      "pairs) into the motor data. Each generated project gets its motor as motorBench XML "
                                      "(motor_m1.xml) and its parameters as parameters.json automatically.")
        self.mxml_load_btn.clicked.connect(lambda: self.do_load_motor_xml())
        gl.setColumnStretch(0, 1)
        gl.addWidget(self.mxml_load_btn, 0, 0)
        col.addWidget(g)

        g = QtWidgets.QGroupBox("Generated project")
        gl = QtWidgets.QGridLayout(g)
        self.x_dir = QtWidgets.QLineEdit(os.path.normpath(os.path.join(HERE, "..", "generated")))
        self.x_dir.setToolTip("Output directory; the project folder <name>.X is created inside")
        self.x_browse = QtWidgets.QPushButton("...")
        self.x_browse.setFixedWidth(34)
        self.x_name = QtWidgets.QLineEdit("sensorless_foc")
        self.x_name.setToolTip("Project name (letters, digits, _); the folder is <name>.X")
        self.x_opt = QtWidgets.QComboBox()
        for label, key in (("-O2  speed (default)", "2"), ("-O3  maximum speed", "3"), ("-Os  smallest code", "s"), ("-O1", "1")):
            self.x_opt.addItem(label, key)
        gl.addWidget(QtWidgets.QLabel("Output directory"), 0, 0)
        gl.addWidget(self.x_dir, 0, 1)
        gl.addWidget(self.x_browse, 0, 2)
        gl.addWidget(QtWidgets.QLabel("Project name"), 1, 0)
        gl.addWidget(self.x_name, 1, 1, 1, 2)
        gl.addWidget(QtWidgets.QLabel("Optimisation"), 2, 0)
        gl.addWidget(self.x_opt, 2, 1, 1, 2)
        self.x_oc = spin(1.0, fw_export.I_FULLSCALE_A, fw_export.DEFAULT_OC_PEAK_A, 1, 0.5, " A")
        self.x_oc.setToolTip("Phase peak current trip: software fault and hardware window comparator (CMP3). "
                             "22 A = maximum of the MCLV-48V-300W current sensing (full scale 22.04 A)")
        self.x_oc.valueChanged.connect(self._export_refresh)
        gl.addWidget(QtWidgets.QLabel("Overcurrent trip"), 3, 0)
        gl.addWidget(self.x_oc, 3, 1)
        col.addWidget(g)

        # motors of the project: motor 1 = the values of this tab, motors 2-4 = saved parameter sets
        g = QtWidgets.QGroupBox("Motors in the project")
        gl = QtWidgets.QGridLayout(g)
        self.x_nmot = QtWidgets.QSpinBox()
        self.x_nmot.setRange(1, fw_export.MAX_MOTORS)
        self.x_nmot.setValue(1)
        self.x_nmot.setFixedWidth(60)
        self.x_nmot.setToolTip("Motor instances in the generated project. Motor 1 runs on the MCLV-48V-300W; motors 2-4 get their "
                               "own configuration and a hardware-binding skeleton (mcf/mcf_hw_mK.c) to be ported to their inverter")
        self.x_m1name = QtWidgets.QLineEdit("motor 1")
        self.x_m1name.setToolTip("Name of motor 1 (comments, README, parameters.json, handle in motor_m1.xml)")
        gl.addWidget(QtWidgets.QLabel("Number"), 0, 0)
        gl.addWidget(self.x_nmot, 0, 1)
        gl.addWidget(self.x_m1name, 0, 2, 1, 2)
        self.x_sets: dict = {}
        self.x_slot_lbl, self.x_slot_load, self.x_slot_clear = {}, {}, {}
        for k in range(2, fw_export.MAX_MOTORS + 1):
            lbl = QtWidgets.QLabel("same as motor 1")
            lbl.setStyleSheet("color:#9ab")
            ld = QtWidgets.QPushButton("Load...")
            ld.setToolTip(f"Parameter set of motor {k}: the parameters.json of a generated project (its motor 1; "
                          f"also older saved parameter set files)")
            cl = QtWidgets.QPushButton("x")
            cl.setFixedWidth(40)
            cl.setToolTip(f"Motor {k}: same values as motor 1")
            ld.clicked.connect(lambda _c=False, kk=k: self._export_load_set(kk))
            cl.clicked.connect(lambda _c=False, kk=k: self._export_clear_set(kk))
            gl.addWidget(QtWidgets.QLabel(f"Motor {k}"), k - 1, 0)
            gl.addWidget(lbl, k - 1, 1, 1, 2)
            gl.addWidget(ld, k - 1, 3)
            gl.addWidget(cl, k - 1, 4)
            self.x_slot_lbl[k], self.x_slot_load[k], self.x_slot_clear[k] = lbl, ld, cl
        self.x_nmot.valueChanged.connect(self._export_slots)
        col.addWidget(g)
        self._export_slots()

        g = QtWidgets.QGroupBox("Actions")
        gl = QtWidgets.QGridLayout(g)
        self.x_refresh_btn = QtWidgets.QPushButton("Refresh values")
        self.x_open_btn = QtWidgets.QPushButton("Open folder")
        self.x_reset_edit_btn = QtWidgets.QPushButton("Reset edited values")
        self.x_reset_edit_btn.setToolTip("Back to the identified / tuned values for every value changed by hand in the table")
        self.x_reset_edit_btn.clicked.connect(self._export_reset_edits)
        # main action big on top, helper actions in rows below
        # (do_export / do_build_export remain as methods for scripts and tests; they have no buttons)
        # one click: generate as configured above -> build -> boot loader compatibility check -> program over the UART (boot loader)
        self.x_flash_btn = QtWidgets.QPushButton("Generate + build + program (boot loader)")
        self.x_flash_btn.setStyleSheet("background:#9a5a2a;color:white;font-weight:bold;font-size:13px;padding:8px")
        self.x_flash_btn.setToolTip("Generates the project as configured, builds it, checks that it fits the boot loader and loads it "
                                    "into the board over the serial port (port of the connection, MDFU at the baud rate of the Boot "
                                    "loader tab). The firmware that runs is asked to enter the boot loader (it is identified by its "
                                    "code CRC); a board that already waits in the boot loader is programmed directly. The motor must "
                                    "be stopped. Afterwards the generated firmware runs: it has no test harness, the tuning tabs "
                                    "need mb_float.X again (Settings > Boot loader -> Harness build -> Update firmware).")
        self.x_progress = QtWidgets.QProgressBar()
        self.x_progress.setRange(0, 1000)
        self.x_progress.setValue(0)
        self.x_progress.setTextVisible(False)
        self.x_progress.setFixedHeight(10)
        gl.addWidget(self.x_flash_btn, 0, 0, 1, 2)
        gl.addWidget(self.x_progress, 1, 0, 1, 2)
        gl.addWidget(self.x_open_btn, 2, 0, 1, 2)
        gl.addWidget(self.x_refresh_btn, 3, 0)
        gl.addWidget(self.x_reset_edit_btn, 3, 1)
        gl.setHorizontalSpacing(8)
        gl.setVerticalSpacing(8)
        col.addWidget(g)
        self.x_status = QtWidgets.QLabel("")
        self.x_status.setWordWrap(True)
        self.x_status.setTextFormat(QtCore.Qt.RichText)
        self.x_status.setStyleSheet("font-size:12px")
        col.addWidget(self.x_status)
        col.addStretch(1)

        self.x_table = QtWidgets.QTableWidget(0, 5)
        self.x_table.setHorizontalHeaderLabels(["Parameter", "Value", "Unit", "Source", "Firmware macro"])
        self.x_table.horizontalHeader().setStretchLastSection(True)
        self.x_table.setColumnWidth(0, 300)
        self.x_table.setColumnWidth(1, 110)
        self.x_table.setColumnWidth(2, 130)
        self.x_table.setColumnWidth(3, 130)
        self.x_table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked | QtWidgets.QAbstractItemView.EditKeyPressed
                                     | QtWidgets.QAbstractItemView.AnyKeyPressed)
        self.x_table.setToolTip("Double-click a value to change it by hand, in the unit shown. Edited values are marked in "
                                "the Source column and go into the generated project and the saved parameter set.")
        self.x_overrides: dict = {}                       # macro -> value edited by hand (firmware unit)
        self.x_table.itemChanged.connect(self._export_item_edited)
        self.x_table.verticalHeader().setVisible(False)
        self.x_table.verticalHeader().setDefaultSectionSize(24)
        self.x_table.setStyleSheet("font-size:12px")
        root.addWidget(self.x_table, 1)

        # buttons never shrink below their text (fixed widths of the small "..." / "x" buttons were too narrow)
        self.x_browse.setFixedWidth(44)
        for k in self.x_slot_clear:
            self.x_slot_clear[k].setFixedWidth(44)
        for b in page.findChildren(QtWidgets.QPushButton):
            b.setMinimumHeight(34 if b is self.x_flash_btn else 28)
            b.setMinimumWidth(max(b.minimumWidth(), b.fontMetrics().horizontalAdvance(b.text()) + 28))

        self.x_browse.clicked.connect(self._export_browse)
        self.x_refresh_btn.clicked.connect(self._export_refresh)
        self.x_flash_btn.clicked.connect(self.do_export_build_program)
        self.x_open_btn.clicked.connect(self._export_open)
        self.tabs.currentChanged.connect(lambda i: self._export_refresh() if self.tabs.widget(i) is page else None)
        self._export_refresh()

    def export_rows(self, edited: bool = True) -> list:
        """(parameter, value, unit, source, macro, number) for every identified / tuned parameter.
        number is the value written into the firmware (None: informational only).  With edited, the values changed by
        hand in the table replace the identified / tuned ones."""
        rows = self._export_base_rows()
        return self._apply_export_edits(rows) if edited else rows

    # display unit of a table value -> firmware unit of the macro (number = shown value x scale)
    X_SCALE = {"MCF_LD": 1e-6, "MCF_LQ": 1e-6, "MCF_L0": 1e-6}

    def _export_scale(self, macro: str) -> float:
        if macro in self.X_SCALE:
            return self.X_SCALE[macro]
        for name, fac, _d in fw_source.MOT_MACROS.values():
            if name == macro:
                return fac
        return 1.0

    @staticmethod
    def _export_editable(row) -> bool:
        num = row[5]
        return isinstance(num, (int, float)) and not isinstance(num, bool) and row[4] != "MCF_FAULT_I_PEAK"

    def _apply_export_edits(self, rows: list) -> list:
        ov = getattr(self, "x_overrides", None) or {}
        if not ov:
            return rows
        out = []
        for row in rows:
            name, val, unit, src, macro, num = row
            if macro in ov and self._export_editable(row):
                new = ov[macro]
                row = (name, f"{new / self._export_scale(macro):.6g}", unit, f"edited (was {val})", macro, new)
            out.append(row)
        if "MCF_KE_MECH" in ov:                     # derived displays follow an edited Ke
            pp = ov.get("MCF_POLE_PAIRS", float(self.pp.value()))
            flux = ov["MCF_KE_MECH"] / pp
            ll, rms, ph = ke_v_per_krpm(flux, pp)
            for i, row in enumerate(out):
                if row[0].startswith("Flux linkage"):
                    out[i] = (row[0], f"{flux * 1e3:.4f}", row[2], "from the edited Ke", row[4], row[5])
                elif row[0] == "BEMF constant, line-to-line peak":
                    out[i] = (row[0], f"{ll:.3f}", row[2], f"RMS {rms:.3f} V/krpm, phase peak {ph:.3f} V/krpm (edited Ke)",
                              row[4], row[5])
        return out

    def _export_base_rows(self) -> list:
        m = self.meas

        def src(a, measured):
            return "measured" if (math.isfinite(measured) and abs(a - measured) <= 2e-3 * max(abs(measured), 1e-12)) else "entered / tuned"
        pp = self.pp.value()
        rows = [("Pole pairs", f"{pp}", "", "motor data", "MCF_POLE_PAIRS", float(pp)),
                ("Rated current (peak)", f"{self.i_rated.value():.2f}", "A", "motor data", "MCF_I_RATED", self.i_rated.value()),
                ("Stator resistance Rs (line-neutral)", f"{self.e_rs.value():.4f}", "ohm", src(self.e_rs.value(), m.r_phase), "MCF_RS", self.e_rs.value()),
                ("Inductance Ld", f"{self.ld_spin.value():.1f}", "uH", src(self.ld_spin.value() * 1e-6, m.ld), "MCF_LD", self.ld_spin.value() * 1e-6),
                ("Inductance Lq", f"{self.lq_spin.value():.1f}", "uH", src(self.lq_spin.value() * 1e-6, m.lq), "MCF_LQ", self.lq_spin.value() * 1e-6),
                ("Mean inductance L0 = (Ld+Lq)/2", f"{self.e_l0.value():.1f}", "uH",
                 src(self.e_l0.value() * 1e-6, 0.5 * (m.ld + m.lq)), "MCF_L0", self.e_l0.value() * 1e-6),
                ("Flux linkage (BEMF constant, electrical)", f"{self.e_flux.value():.4f}", "mV*s/rad",
                 src(self.e_flux.value() * 1e-3, m.flux_e), "(derived, see Ke)", None),
                ("BEMF constant Ke (mechanical)", f"{self.e_flux.value() * 1e-3 * pp:.5f}", "V/(rad/s)", "= flux x pole pairs",
                 "MCF_KE_MECH", self.e_flux.value() * 1e-3 * pp),
                ("BEMF constant, line-to-line peak", f"{ke_v_per_krpm(self.e_flux.value() * 1e-3, pp)[0]:.3f}", "V/krpm",
                 f"RMS {ke_v_per_krpm(self.e_flux.value() * 1e-3, pp)[1]:.3f} V/krpm, phase peak "
                 f"{ke_v_per_krpm(self.e_flux.value() * 1e-3, pp)[2]:.3f} V/krpm", "(derived, see Ke)", None),
                ("Overcurrent trip, phase peak (software + CMP3)", f"{self.x_oc.value():.1f}", "A", "board maximum 22 A" if self.x_oc.value() >= 21.95 else "entered",
                 "MCF_FAULT_I_PEAK", self.x_oc.value()),
                ("Current PI d: Kp", f"{self.kp['d'].value():.4f}", "V/A", "tuned", "MCF_KP_ID", self.kp["d"].value()),
                ("Current PI d: Ki", f"{self.ki['d'].value():.1f}", "V/A/s", "tuned", "MCF_KI_ID", self.ki["d"].value()),
                ("Current PI q: Kp", f"{self.kp['q'].value():.4f}", "V/A", "tuned", "MCF_KP_IQ", self.kp["q"].value()),
                ("Current PI q: Ki", f"{self.ki['q'].value():.1f}", "V/A/s", "tuned", "MCF_KI_IQ", self.ki["q"].value()),
                ("Speed PI: Kp", f"{self.kp_w.value():.5f}", "A/(rad/s el)", "tuned", "MCF_KP_W", self.kp_w.value()),
                ("Speed PI: Ki", f"{self.ki_w.value():.4f}", "A/(rad/s el)/s", "tuned", "MCF_KI_W", self.ki_w.value()),
                ("Estimator: e_dq filter pole", f"{self.e_kesdq.value():.0f}", "rad/s", "tuned", "MCF_PLL_KFILT_ESDQ", self.e_kesdq.value()),
                ("Estimator: speed filter pole", f"{self.e_kvel.value():.0f}", "rad/s", "tuned", "MCF_PLL_KFILT_VEL", self.e_kvel.value())]

        def f(v, scale, d):
            return "n/a" if not math.isfinite(v) else f"{v * scale:.{d}f}"
        info = "- (not used by the firmware)"
        rows += [("Inertia", f(m.inertia, 1e6, 2), "x1e-6 kg*m^2", "measured" if math.isfinite(m.inertia) else "-", info, None),
                 ("Coulomb friction", f(m.tf, 1e3, 3), "mNm", "measured" if math.isfinite(m.tf) else "-", info, None),
                 ("Viscous damping", f(m.b, 1e6, 2), "uNm*s/rad", "measured" if math.isfinite(m.b) else "-", info, None),
                 ("Torque constant Kt", f(m.kt, 1e3, 2), "mNm/A", "measured" if math.isfinite(m.kt) else "-", info, None)]
        c = m.cogging
        if c is not None and c.coef is not None:
            h, a = c.dominant()
            rows.append(("Cogging compensation table (12 harmonics)", f"{c.pp_nm * 1e3:.2f} mNm pp", "A pairs", f"measured at {c.speed_rpm:.0f} rpm, "
                         f"dominant harmonic {h}", "MCF_COG_TABLE", c.table()))
        cfg = getattr(self, "motor_cfg", None) or {}
        for k, val in cfg.items():
            if k in fw_source.MOT_MACROS and k not in ("polePairs",) + self.RUN_LIMIT_KEYS:
                name, fac, desc = fw_source.MOT_MACROS[k]
                rows.append((f"Setup: {desc}", f"{val:.5g}", "", "measured motor", name, val * fac))
        rows += self.run_limit_rows()
        rows.append(modulation.export_row(self.modulation_id()))
        rows += fieldweak.export_rows(self.fw_enabled(), self.fw_params())
        rows += self.hfi_export_rows()
        rows += self.hall_export_rows()
        rows += self.qei_export_rows()
        return rows

    def qei_start_selected(self) -> bool:
        """rotor position selection 'Encoder (QEI)' (the generated firmware commutates on the encoder)"""
        return bool(getattr(self, "rs_qei", None) is not None and self.rs_qei.isChecked())

    def qei_export_rows(self) -> list:
        """encoder commutation for the generated firmware (selection + lines / direction of the encoder tab calibration);
        empty when not selected or not calibrated"""
        cal = getattr(self, "qei_cal", None)
        if not self.qei_start_selected() or not cal:
            return []
        cpr = 4 * self.q_lines.value()
        d = -1 if int(cal[1]) < 0 else 1
        tab = "encoder tab"
        return [("Encoder: commutation + speed loop, closed loop from standstill", "1", "", "rotor position selection",
                 "MCF_QEI_ENABLE", 1.0),
                ("Encoder: counts per revolution (4 x lines)", f"{cpr}", "", f"{tab}: {self.q_lines.value()} lines", "MCF_QEI_CPR", float(cpr)),
                ("Encoder: counting direction (rising electrical angle)", f"{d:+d}", "", f"{tab} calibration", "MCF_QEI_DIR", float(d)),
                ("Encoder: A / B swapped", f"{int(self.q_swap.isChecked())}", "", tab, "MCF_QEI_SWAP_AB", float(self.q_swap.isChecked())),
                ("Encoder: angle offset", f"{math.radians(self.q_off.value()):.5f}", "rad el", f"{tab}: {self.q_off.value():.1f} deg",
                 "MCF_QEI_OFFSET", math.radians(self.q_off.value())),
                ("Encoder: speed window", f"{self.q_win.value()}", "cycles", f"{tab}: {self.q_win.value() * 0.05:.1f} ms",
                 "MCF_QEI_SPEED_CYCLES", float(self.q_win.value())),
                ("Encoder: speed filter", f"{self.q_filt.value():.2f}", "", tab, "MCF_QEI_SPEED_FILT", float(self.q_filt.value())),
                ("Encoder: alignment current after power-up", f"{self.q_ical.value():.2f}", "A", f"{tab}: calibration current",
                 "MCF_QEI_ALIGN_I", float(self.q_ical.value())),
                ("Encoder: alignment time per step (90 deg, then 0 deg)", "0.3", "s", "default", "MCF_QEI_ALIGN_TIME", 0.3)]

    def hall_start_selected(self) -> bool:
        """rotor position selection 'Hall sensors' (the generated firmware commutates on the Hall sensors)"""
        return bool(getattr(self, "rs_hall", None) is not None and self.rs_hall.isChecked())

    def hall_export_rows(self) -> list:
        """Hall-sensor commutation for the generated firmware (selection + the sector table of the Hall tab calibration);
        empty when not selected or not calibrated"""
        tab = getattr(self, "hall_table", None)
        if not self.hall_start_selected() or not tab:
            return []
        seq, edge = tab
        src = "Hall tab calibration"
        r = [("Hall sensors: commutation + speed loop, closed loop from standstill", "1", "", "rotor position selection",
              "MCF_HALL_ENABLE", 1.0),
             ("Hall: interpolate between the transitions", f"{int(self.hl_interp.isChecked())}", "", "Hall tab", "MCF_HALL_INTERP",
              float(self.hl_interp.isChecked())),
             ("Hall: angle offset", f"{math.radians(self.hl_off.value()):.5f}", "rad el", f"Hall tab: {self.hl_off.value():.1f} deg",
              "MCF_HALL_OFFSET", math.radians(self.hl_off.value())),
             ("Hall: input bit A", f"{self.hl_pa.value()}", "", "Hall tab", "MCF_HALL_BIT_A", float(self.hl_pa.value())),
             ("Hall: input bit B", f"{self.hl_pb.value()}", "", "Hall tab", "MCF_HALL_BIT_B", float(self.hl_pb.value())),
             ("Hall: input bit C", f"{self.hl_pc.value()}", "", "Hall tab", "MCF_HALL_BIT_C", float(self.hl_pc.value())),
             ("Hall: inversion mask (bit 0 = A)", f"{self.hl_inv.value()}", "", "Hall tab", "MCF_HALL_INVERT", float(self.hl_inv.value()))]
        for k in range(6):
            r.append((f"Hall: code of sector {k}", f"{int(seq[k])} ({int(seq[k]):03b})", "", src, f"MCF_HALL_SEQ{k}", float(seq[k])))
        for k in range(6):
            r.append((f"Hall: sector {k} entered at", f"{float(edge[k]):.5f}", "rad el", f"{src}: {math.degrees(edge[k]):+.1f} deg",
                      f"MCF_HALL_EDGE{k}", float(edge[k])))
        return r

    def hfi_export_rows(self) -> list:
        """settings of the initial position detection + HFI start (HFI tab) for the generated firmware; empty when not enabled"""
        if not self.hfi_start_enabled():
            return []
        hp = self.hfi_params()
        mode = "square wave, half the PWM frequency" if hp.mode == 0 else f"sine, {hp.fh:.0f} Hz"
        tab = "HFI tab"
        r = [("HFI start: initial position detection + HFI", "1", "", f"{tab}: enabled", "MCF_HFI_ENABLE", 1.0),
             ("HFI: injection signal (0 = square wave, 1 = sine)", f"{hp.mode}", "", f"{tab}: {mode}", "MCF_HFI_INJ_MODE", float(hp.mode)),
             ("HFI: injection amplitude Vh", f"{hp.vh:.2f}", "V", tab, "MCF_HFI_VH", hp.vh),
             ("HFI: sine frequency", f"{hp.fh:.0f}", "Hz", tab, "MCF_HFI_FH", hp.fh),
             ("HFI: PLL natural frequency", f"{2 * math.pi * hp.pll_bw_hz:.1f}", "rad/s", f"{tab}: {hp.pll_bw_hz:.0f} Hz",
              "MCF_HFI_PLL_BW", 2 * math.pi * hp.pll_bw_hz),
             ("HFI: PLL damping", f"{hp.zeta:.2f}", "", tab, "MCF_HFI_PLL_ZETA", hp.zeta),
             ("HFI: cross-saturation compensation", f"{math.radians(hp.cs_deg_per_a):.5f}", "rad/A", tab, "MCF_HFI_CS_COMP",
              math.radians(hp.cs_deg_per_a)),
             ("HFI: handover to the back-EMF estimator", f"{self.hfi_target_rpm():.0f}", "rpm", f"{self.h_pct.value():.0f} % of the nominal speed",
              "MCF_HFI_HANDOVER_RPM", self.hfi_target_rpm()),
             ("HFI: scan pulse", f"{hp.pulse_v:.2f}", "V", tab, "MCF_HFI_PULSE_V", hp.pulse_v),
             ("HFI: scan pulse length (cycles of 50 us)", f"{hp.pulse_cycles}", "", tab, "MCF_HFI_PULSE_CYCLES", float(hp.pulse_cycles)),
             ("HFI: polarity pulse", f"{hp.pol_v:.2f}", "V", tab, "MCF_HFI_POL_V", hp.pol_v),
             ("HFI: polarity pulse length (cycles)", f"{hp.pol_cycles}", "", tab, "MCF_HFI_POL_CYCLES", float(hp.pol_cycles)),
             ("HFI: pulse settle time (cycles)", f"{hp.settle_cycles}", "", tab, "MCF_HFI_SETTLE_CYCLES", float(hp.settle_cycles)),
             ("HFI: pulse current limit", f"{hp.pulse_imax:.1f}", "A", tab, "MCF_HFI_PULSE_IMAX", hp.pulse_imax),
             ("HFI: smallest accepted polarity contrast", f"{hp.pol_min:.4f}", "", tab, "MCF_HFI_POL_MIN", hp.pol_min),
             ("HFI: invert the polarity decision", f"{int(hp.pol_invert)}", "", tab, "MCF_HFI_POL_INVERT", float(hp.pol_invert))]
        return r

    # the measurement sets these to its test envelope (75 % back-EMF, 1 kHz electrical, abort current); the generated
    # project runs the motor in its application, so they follow the nameplate instead
    RUN_LIMIT_KEYS = ("speedMaxRpm", "overspeedRpm", "iqMax")
    OVERSPEED_RATIO = 1.3

    def run_limits(self) -> dict:
        """Run-time limits for the generated project: rated speed / current from the motor data, the |idq| fault above
        the current limit and below the overcurrent trip, plus the no-load speed the rated voltage allows.
        *_base: from the motor data; the others include values edited by hand (dependent limits follow them)."""
        ov = getattr(self, "x_overrides", None) or {}
        pp = ov.get("MCF_POLE_PAIRS", float(self.pp.value()))
        oc = self.x_oc.value()
        n0, iq0 = self.n_rated.value(), min(self.i_rated.value(), 0.9 * oc)
        n, iq = ov.get("MCF_SPEED_MAX_RPM", n0), ov.get("MCF_IQ_MAX", iq0)
        flux = ov["MCF_KE_MECH"] / pp if "MCF_KE_MECH" in ov else self.e_flux.value() * 1e-3
        n_v = VLIM_PER_VDC * self.v_rated.value() / flux / (MCF_RPM_TO_RADS * pp) if flux > 0 else float("inf")
        return dict(speed_max_base=n0, iq_max_base=iq0, speed_max=n, overspeed=self.OVERSPEED_RATIO * n, iq_max=iq,
                    i_mag=min(oc, max(1.2 * iq, iq + 0.5)), n_noload=n_v)

    def run_limit_rows(self) -> list:
        lim = self.run_limits()
        hint = (f"rated speed; no-load speed at {self.v_rated.value():.1f} V is {lim['n_noload']:.0f} rpm"
                if math.isfinite(lim["n_noload"]) else "rated speed")
        return [("Run: maximum speed (pot full scale / remote limit)", f"{lim['speed_max_base']:.0f}", "rpm", hint,
                 "MCF_SPEED_MAX_RPM", lim["speed_max_base"]),
                ("Run: overspeed fault", f"{lim['overspeed']:.0f}", "rpm", f"{self.OVERSPEED_RATIO:.1f} x maximum speed",
                 "MCF_FAULT_OVERSPEED_RPM", lim["overspeed"]),
                ("Run: speed-PI current limit", f"{lim['iq_max_base']:.2f}", "A",
                 "rated current" if lim["iq_max_base"] >= self.i_rated.value() - 1e-9 else "90 % of the overcurrent trip",
                 "MCF_IQ_MAX", lim["iq_max_base"]),
                ("Run: |idq| fault (10 ms)", f"{lim['i_mag']:.2f}", "A", "above the current limit, at most the overcurrent trip",
                 "MCF_FAULT_I_MAG", lim["i_mag"])]

    def export_warnings(self) -> list:
        """Plausibility of what the generated project will do with the motor (shown before generating)."""
        w = []
        lim = self.run_limits()
        if not (getattr(self, "motor_cfg", None) or {}):
            w.append("no motor setup from a measurement in this session: startup (I-f current, handover speed) and estimator "
                     "thresholds come from the source project's mcf_config.h - run the motor identification (or turnkey) first")
        w += fieldweak.warnings(self.fw_enabled(), self.fw_params(), lim["speed_max"], self.v_rated.value())
        if self.i_rated.value() > 0.9 * self.x_oc.value() and "MCF_IQ_MAX" not in (getattr(self, "x_overrides", None) or {}):
            w.append(f"speed-PI current limit set to {lim['iq_max']:.1f} A (90 % of the overcurrent trip "
                     f"{self.x_oc.value():.1f} A) instead of the rated {self.i_rated.value():.1f} A")
        return w

    def _export_slots(self, *_):
        n = self.x_nmot.value()
        for k in self.x_slot_lbl:
            on = k <= n
            for w in (self.x_slot_lbl[k], self.x_slot_load[k], self.x_slot_clear[k]):
                w.setEnabled(on)
            st = self.x_sets.get(k)
            self.x_slot_lbl[k].setText(st["label"] if st else "same as motor 1")

    def _export_macros(self):
        rows = self.export_rows()
        macros = {macro: num for (_n, _v, _u, _s, macro, num) in rows if num is not None}
        table = [(n, v, u, macro) for (n, v, u, _s, macro, num) in rows if num is not None]
        return macros, table

    def _export_load_set(self, k: int, path: Optional[str] = None):
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, f"Parameter set of motor {k}", self.x_dir.text().strip(),
                                                            "Parameter set (parameters.json *.json)")
            if not path:
                return
        try:
            sets = fw_export.load_parameter_set(path)
        except Exception as exc:                                       # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "Parameter set", str(exc))
            return
        st = sets[0]
        if len(sets) > 1:                                              # a project's parameters.json: take its motor 1
            self.append_log(f"{os.path.basename(path)} holds {len(sets)} motors: motor 1 of it ('{st['name']}') is used")
        st = dict(st, label=f"{st['name']}  ({os.path.basename(path)})")
        self.x_sets[k] = st
        self._export_slots()
        self.append_log(f"motor {k}: parameter set '{st['name']}' loaded from {path}")

    def _export_clear_set(self, k: int):
        self.x_sets.pop(k, None)
        self._export_slots()

    def _export_more_motors(self, macros: dict, table: list) -> list:
        out = []
        for k in range(2, self.x_nmot.value() + 1):
            st = self.x_sets.get(k)
            if st:
                out.append(dict(name=st["name"], macros=st["macros"], rows=st.get("rows") or []))
            else:
                out.append(dict(name=f"motor {k} (copy of motor 1)", macros=dict(macros), rows=list(table)))
        return out

    def _export_refresh(self, *_):
        self._fw_info_update()
        rows = self.export_rows()
        self.x_rows_shown = rows
        self.x_table.blockSignals(True)
        self.x_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            name, val, unit, source, macro, num = row
            editable = self._export_editable(row)
            for c, text in enumerate((name, val, unit, source, macro)):
                it = QtWidgets.QTableWidgetItem(text)
                flags = it.flags() & ~QtCore.Qt.ItemIsEditable
                if c == 1 and editable:
                    flags |= QtCore.Qt.ItemIsEditable
                    it.setToolTip("double-click to change (unit: " + (unit or "-") + ")")
                elif c == 1 and macro == "MCF_FAULT_I_PEAK":
                    it.setToolTip("set with 'Overcurrent trip' above")
                it.setFlags(flags)
                if c == 1:
                    ft = it.font()
                    ft.setBold(True)
                    it.setFont(ft)
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                if num is None and c != 0:
                    it.setForeground(QtGui.QBrush(QtGui.QColor(150, 150, 150)))
                if c == 3 and source == "measured":
                    it.setForeground(QtGui.QBrush(QtGui.QColor(120, 220, 120)))
                if source.startswith("edited") and c in (1, 3):
                    it.setForeground(QtGui.QBrush(QtGui.QColor(240, 190, 90)))
                self.x_table.setItem(r, c, it)
        self.x_table.blockSignals(False)
        if hasattr(self, "x_reset_edit_btn"):
            self.x_reset_edit_btn.setEnabled(bool(self.x_overrides))

    def set_export_value(self, macro: str, shown: float) -> str:
        """Change one firmware value by hand (in the unit shown in the table). Returns '' or the reason it was refused."""
        base = {r[4]: r for r in self.export_rows(edited=False)}
        if macro not in base or not self._export_editable(base[macro]):
            return f"{macro} cannot be edited here"
        if not math.isfinite(shown):
            return "not a number"
        num = shown * self._export_scale(macro)
        trial = dict(self.x_overrides)
        if abs(num - base[macro][5]) <= 1e-9 * max(abs(base[macro][5]), 1e-12):
            trial.pop(macro, None)                          # back to the identified / tuned value
        else:
            trial[macro] = num
        old = self.x_overrides
        self.x_overrides = trial
        try:
            macros, _t = self._export_macros()
            fw_export.check_updates(dict(macros, MCF_FAULT_I_PEAK=self.x_oc.value()))
        except ValueError as exc:
            self.x_overrides = old
            return str(exc)
        self.append_log(f"export: {macro} = {num:.6g}" +
                        (" (edited by hand)" if macro in trial else " (back to the identified / tuned value)"))
        return ""

    def _export_item_edited(self, it):
        if it.column() != 1:
            return
        rows = getattr(self, "x_rows_shown", None) or []
        if it.row() >= len(rows):
            return
        macro = rows[it.row()][4]
        try:
            v = float(it.text().strip().replace(",", "."))
        except ValueError:
            v = float("nan")
        err = self.set_export_value(macro, v)
        QtCore.QTimer.singleShot(0, self._export_refresh)        # not inside the item's own signal
        if err:
            self.append_log(f"export: {macro} not changed - {err}")
            QtWidgets.QMessageBox.warning(self, "Parameter", f"{macro}: {err}")

    def _export_reset_edits(self):
        if self.x_overrides:
            self.append_log("export: values edited by hand reset (" + ", ".join(self.x_overrides) + ")")
        self.x_overrides = {}
        self._export_refresh()

    def _export_browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Output directory", self.x_dir.text() or HERE)
        if d:
            self.x_dir.setText(os.path.normpath(d))

    def _export_project_dir(self) -> str:
        return os.path.join(self.x_dir.text().strip(), self.x_name.text().strip() + ".X")

    def _export_open(self):
        p = self._export_project_dir()
        d = p if os.path.isdir(p) else self.x_dir.text().strip()
        if os.path.isdir(d) and hasattr(os, "startfile"):
            os.startfile(d)                                                               # noqa: S606
        else:
            QtWidgets.QMessageBox.information(self, "Open folder", f"{d} does not exist yet")

    def _export_prepare(self) -> Optional[dict]:
        """the export as configured on this tab (asks before overwriting); None when cancelled / invalid"""
        out, name = self.x_dir.text().strip(), self.x_name.text().strip()
        if not out:
            QtWidgets.QMessageBox.warning(self, "Firmware export", "Choose an output directory")
            return None
        if not fw_export.valid_name(name):
            QtWidgets.QMessageBox.warning(self, "Firmware export", "Project name: letters, digits and _ only, starting with a letter")
            return None
        if self.hw_board is not None:                  # the generated project takes device and board values from mb_float.X
            match, why = hardware.firmware_matches(self.hw_board)
            if not match:
                QtWidgets.QMessageBox.warning(self, "Firmware export",
                                              f"The selected hardware is {self.hw_board.name}, but {why}.\n\n"
                                              "Apply it first (Hardware tab -> Apply to firmware).")
                return None
        if self.qei_start_selected() and not getattr(self, "qei_cal", None):
            QtWidgets.QMessageBox.warning(self, "Firmware export",
                                          "The rotor position selection is 'Encoder (QEI)', but the encoder has not been calibrated yet "
                                          "(counting direction unknown).\n\nCalibrate it first (Encoder tab -> calibration), or select "
                                          "another rotor position solution.")
            return None
        if self.hall_start_selected() and not getattr(self, "hall_table", None):
            QtWidgets.QMessageBox.warning(self, "Firmware export",
                                          "The rotor position selection is 'Hall sensors', but there is no Hall sector table yet.\n\n"
                                          "Calibrate the Hall sectors first (Hall sensors tab -> Calibrate the Hall sectors), or "
                                          "select another rotor position solution.")
            return None
        updates, table = self._export_macros()
        more = self._export_more_motors(updates, table)
        m1name = self.x_m1name.text().strip() or "motor 1"
        pre_warn = self.export_warnings()
        for w in pre_warn:
            self.append_log(f"firmware export: {w}")
        proj = self._export_project_dir()
        overwrite = False
        if os.path.isdir(proj) and os.listdir(proj):
            ans = QtWidgets.QMessageBox.question(
                self, "Firmware export", f"{proj}\nalready contains files. Overwrite the generated files "
                "(other files in the folder are left alone)?", QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
            if ans != QtWidgets.QMessageBox.Yes:
                return None
            overwrite = True
        src_project = os.path.normpath(os.path.join(os.path.dirname(self.src_edit.text()), ".."))
        return dict(out=out, name=name, updates=updates, table=table, more=more, m1name=m1name, pre_warn=pre_warn, proj=proj,
                    overwrite=overwrite, src_project=src_project, opt=self.x_opt.currentData(), oc=self.x_oc.value(),
                    mx=self.motor_xml_for_export(updates, m1name))

    def _export_run(self, p: dict):
        """worker side of the export (no widgets): the project (with parameters.json) + the motorBench motor file of motor 1"""
        res = fw_export.export_project(p["out"], p["name"], p["updates"], src_project=p["src_project"], opt_level=p["opt"],
                                       overwrite=p["overwrite"], oc_peak_a=p["oc"], rows=p["table"], log=self.bridge.log.emit,
                                       more_motors=p["more"], motor1_name=p["m1name"])
        mx = p["mx"]
        path = os.path.join(res.project_dir, self.EXPORT_MOTOR_XML)
        motor_xml.save_motor_xml(path, mx)
        missing = [n for n, v in (("J", mx.j), ("B", mx.b), ("Tf", mx.tf)) if not math.isfinite(v)]
        self.bridge.log.emit(f"motorBench motor file written: {path}"
                             + (f" (not measured, left out: {', '.join(missing)})" if missing else ""))
        self.bridge.log.emit(f"parameter set (load it as motor 2-4 of another project): {os.path.join(res.project_dir, 'parameters.json')}")
        return res

    def _export_buttons(self, on: bool):
        self.x_flash_btn.setEnabled(on)

    def do_export(self):
        p = self._export_prepare()
        if p is None:
            return
        self._export_buttons(False)
        self.x_status.setText("generating ...")
        job = Job(lambda: self._export_run(p), self)
        self._export_job = job

        def finished(ok, msg, res):
            self._export_buttons(True)
            if not ok:
                self.x_status.setText(f"<span style='color:#e77'>failed: {msg}</span>")
                self.append_log(f"firmware export failed: {msg}")
                return
            lines = [f"<span style='color:#7d7'>project written:</span> {res.project_dir}",
                     f"{res.files} files, {res.pruned} unused sources left out, -O{p['opt']}; "
                     + (f"{res.motors} motors: motor 1 bound to the board, motors 2-{res.motors} with hardware-binding skeletons"
                        if res.motors > 1 else "1 motor (bound to the board)"),
                     f"MPLAB VS Code project {os.path.basename(res.project_file)}: open the folder in VS Code, or build it here"]
            lines += [f"<span style='color:#e9a'>{n}</span>" for n in list(p["pre_warn"]) + list(res.notes)]
            self.x_status.setText("<br>".join(lines))
            self.append_log(f"firmware project exported: {res.project_dir}")
        job.done.connect(finished)
        job.start()

    def do_export_build_program(self):
        """one click: generate as configured -> build -> boot loader compatibility check -> program over the UART -> verify"""
        if self.sim_check.isChecked():
            QtWidgets.QMessageBox.information(self, "Firmware export", "Programming is not available in the simulation.")
            return
        p = self._export_prepare()
        if p is None:
            return
        port, baud, xbaud = self.port_combo.currentText(), self.b_baud.value(), self.baud_spin.value()
        if QtWidgets.QMessageBox.question(
                self, "Generate + build + program",
                f"Generate {p['name']}.X, build it and program it into the board on {port} with the boot loader?\n\n"
                "The motor must be stopped (the boot request is ignored while it runs). The connection to the board is closed. "
                "Afterwards the generated firmware runs (no test harness): to tune again, load mb_float.X with Settings > Boot loader "
                "tab.") != QtWidgets.QMessageBox.Yes:
            return
        be = self.backend if (self.connected and isinstance(self.backend, core.HardwareBackend)) else None
        tuner = self.tuner if be is not None else None
        # ELFs the running firmware may belong to; the previous build of this project is overwritten by the build: keep a copy
        prev = []
        keep = os.path.join(tempfile.gettempdir(), "mc_tuner_prev_build")
        for f in glob.glob(os.path.join(p["proj"], "out", "*", "*.*")):
            if f.endswith((".elf", ".hex", ".bin")):
                os.makedirs(keep, exist_ok=True)
                shutil.copy2(f, os.path.join(keep, os.path.basename(f)))
                if f.endswith(".elf"):
                    prev.append(os.path.join(keep, os.path.basename(f)))
        candidates = [self.elf_edit.text(), getattr(self, "_running_elf", "")] + prev
        self.status_timer.stop()
        if self.poll_job is not None and self.poll_job.isRunning():
            self.poll_job.wait(3000)
        self._x2c_close_own()                              # the port is needed for the boot loader
        self._x2c_wait()
        log, prog = self.bridge.log.emit, self.bridge.boot_progress.emit
        self._export_buttons(False)
        self.connect_btn.setEnabled(False)
        self.x_progress.setValue(0)
        self.x_status.setText("1/4 generating ...")
        step = self.bridge.export_step.emit

        def work():
            if be is not None:                                                 # nobody else may use the serial line
                if tuner is not None:
                    tuner.safe_state()
                be.disconnect()
            res = self._export_run(p)
            step("2/4 building ...")
            ok, out = fw_export.build_project(res.project_dir)
            if not ok:
                errs = [l for l in out.splitlines() if "error" in l.lower()][:6]
                raise RuntimeError("build FAILED: " + (" | ".join(errs) or out.strip()[-400:]))
            step("3/4 boot loader compatibility check ...")
            errs, notes = boot_compat.check_project(res.project_dir, p["src_project"])
            if errs:
                raise RuntimeError("not compatible with the boot loader: " + "; ".join(errs))
            img, info = boot_image.load_image(res.hex_path)
            log(f"image {os.path.basename(res.hex_path)}: {info}")
            step(f"4/4 programming over {port} (boot loader) ...")
            verified = boot_update.program_application(port, img, candidates, request=True, baud=baud, xbaud=xbaud,
                                                       progress=prog, log=log)
            return res, info, verified

        job = Job(work, self)
        self._export_job = job

        def finished(ok, msg, res):
            self._export_buttons(True)
            self.connect_btn.setEnabled(True)
            self.backend = None
            self.tuner = None
            self._set_connected(False)
            if not ok:
                self.x_status.setText(f"<span style='color:#e77'>failed: {msg}</span>")
                self.append_log(f"generate + build + program FAILED: {msg}")
                return
            r, info, verified = res
            self.x_progress.setValue(1000)
            elf = r.hex_path[:-3] + "elf"
            self._running_elf = elf
            head = ("<span style='color:#7d7'>programmed and running</span>" if verified else
                    "<span style='color:#e9a'>programmed, but the new firmware did not answer yet</span>")
            self.x_status.setText(
                f"{head}: {r.project_dir}<br>{info}<br>"
                "the generated firmware has no test harness - to tune again: Settings > Boot loader -> Harness build -> Update firmware")
            self.append_log(f"generated firmware {os.path.basename(r.project_dir)} programmed with the boot loader"
                            + (" and verified" if verified else ""))
            self._after_boot_load(r.hex_path, verified)
        job.done.connect(finished)
        job.start()

    def do_build_export(self):
        proj = self._export_project_dir()
        if not mplab_project.is_project(proj):
            QtWidgets.QMessageBox.warning(self, "Build", f"{proj} has not been generated yet")
            return
        self._export_buttons(False)
        self.x_status.setText("building ...")
        src_project = os.path.normpath(os.path.join(os.path.dirname(self.src_edit.text()), ".."))

        def work():
            good, out = fw_export.build_project(proj)
            compat = boot_compat.check_project(proj, src_project) if good else ([], [])
            return good, out, compat
        job = Job(work, self)
        self._export_build_job = job

        def finished(ok, msg, res):
            self._export_buttons(True)
            if not ok:
                self.x_status.setText(f"<span style='color:#e77'>build did not run: {msg}</span>")
                return
            good, out, (cerr, cnotes) = res
            errs = [l for l in out.splitlines() if "error" in l.lower()][:4]
            mem = [l.strip() for l in out.splitlines() if "Total" in l and "memory used" in l]
            if good:
                boot = ("<span style='color:#7d7'>boot loader: compatible</span> - "
                        + "; ".join(n for n in cnotes if n.startswith("image"))) if not cerr else \
                    ("<span style='color:#e77'>boot loader: NOT compatible</span><br>" + "<br>".join(cerr))
                self.x_status.setText("<span style='color:#7d7'>build OK</span><br>" + "<br>".join(mem) + "<br>" + boot)
                self.append_log("generated project built: " + "; ".join(mem)
                                + (" | boot loader compatible" if not cerr else " | NOT boot loader compatible: " + "; ".join(cerr)))
            else:
                self.x_status.setText("<span style='color:#e77'>build FAILED</span><br>" + "<br>".join(errs))
                self.append_log("generated project build FAILED: " + " | ".join(errs))
        job.done.connect(finished)
        job.start()

    def _est_changed(self, *_):
        flux, pp = self.e_flux.value() * 1e-3, self.pp.value()
        self.e_ke.setText(f"Ke = {flux * pp:.5f} V/(rad/s mech) = {ke_text(flux, pp)}")

    def _update_est_derived(self, *_):
        if self.e_base_auto.isChecked():
            self.e_base.blockSignals(True)
            self.e_base.setValue(suggest_speed_test(self.motor(), self.limits)["base_rpm"])
            self.e_base.blockSignals(False)
        self.e_base.setEnabled(not self.e_base_auto.isChecked())
        self.e_status.setText(
            "Run-time estimator parameters: <b>available</b> (the values below are in the firmware RAM)." if self.est_supported
            else "<span style='color:#e9a'>The firmware on the chip has no run-time estimator parameters: diagnostics "
                 "and the flux measurement work, writing needs the updated firmware (build + flash).</span>")

    def est_tune_params(self) -> SpeedTuneParams:
        sp = self.speed_params()
        if not self.e_base_auto.isChecked():
            sp.base_rpm = self.e_base.value()
        return sp

    def est_values(self) -> dict:
        return dict(rs=self.e_rs.value(), l0=self.e_l0.value() * 1e-6, flux=self.e_flux.value() * 1e-3,
                    k_esdq=self.e_kesdq.value(), k_vel=self.e_kvel.value())

    def _show_est_params(self, ep: dict):
        for w, v in ((self.e_rs, ep["rs"]), (self.e_l0, ep["l0"] * 1e6), (self.e_flux, ep["flux"] * 1e3),
                     (self.e_kesdq, ep["k_esdq"]), (self.e_kvel, ep["k_vel"])):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self._est_changed()
        self._update_est_derived()

    def do_read_est(self):
        t = self.tuner
        self.run_job(lambda: t.read_est_params() if t.has_est_params() else None,
                     lambda ep: self._show_est_params(ep) if ep else self.append_log("no run-time estimator parameters in this firmware"))

    def do_write_est(self):
        t, v = self.tuner, self.est_values()

        def work():
            t.write_est_params(**v)
            return t.read_est_params()

        def done(ep):
            self._show_est_params(ep)
            self.append_log("estimator parameters written: " + ", ".join(f"{k}={x:.6g}" for k, x in ep.items()))
        self.run_job(work, done)

    def do_revert_est(self):
        if self.est_at_connect:
            self._show_est_params(self.est_at_connect)
            self.do_write_est()

    def do_use_rl(self):
        self.e_rs.setValue(self.r_spin.value())
        self.e_l0.setValue(0.5 * (self.ld_spin.value() + self.lq_spin.value()))
        self.append_log(f"estimator Rs = {self.r_spin.value():.4f} ohm, L0 = {self.e_l0.value():.1f} uH taken from the "
                        f"current-loop plant model (not written yet - press 'Write to target')")

    def on_est_capture(self, res: EstResult):
        cap, d = res.capture, res.diag
        t = cap.t * 1e3
        conv = 1.0 / (MCF_RPM_TO_RADS * self.pp.value())
        self.curve_ea.setData(t, cap.data[FW.ES_A])
        self.curve_eb.setData(t, cap.data[FW.ES_B])
        amp = d.emf_amp if (d and d.ok) else 1.0
        ang = np.degrees(np.arcsin(np.clip(-cap.data[FW.ESF_D] / max(amp, 1e-6), -1, 1)))
        self.curve_eang.setData(t, ang)
        self.curve_ew.setData(t, cap.data[FW.OMEGA] * conv)
        if d and d.ok:
            self.curve_etrue.setData([t[0], t[-1]], [abs(d.omega_true) * conv] * 2)
        rows = []
        if d and d.ok:
            flux_p = res.params["flux"] if res.params else float("nan")
            rows.append(f"true speed <b>{abs(d.omega_true) * conv:.0f} rpm</b> &nbsp; estimate {abs(d.omega_est) * conv:.0f} rpm "
                        f"&nbsp; back-EMF <b>{d.emf_amp:.2f} V</b> &nbsp; flux = <b>{d.flux_suggest * 1e3:.3f} mV*s</b> "
                        f"(parameter {flux_p * 1e3:.3f}) &nbsp; Ke = {d.flux_suggest * self.pp.value():.5f} V/(rad/s mech) "
                        f"= <b>{ke_v_per_krpm(d.flux_suggest, self.pp.value())[0]:.3f} V/krpm</b> (line-to-line peak), "
                        f"RMS {ke_v_per_krpm(d.flux_suggest, self.pp.value())[1]:.3f} V/krpm")
            rows.append(f"PLL angle error: mean <b>{d.angle_mean_deg:+.2f} deg</b>, rms {d.angle_rms_deg:.2f} deg &nbsp; "
                        f"speed noise {d.noise_rpm:.1f} rpm, ripple at the electrical frequency {d.ripple_rpm_1x:.1f} rpm")
            rows.append(f"DC component of the measured currents: i_alpha {d.dc_alpha_a * 1e3:+.0f} mA, "
                        f"i_beta {d.dc_beta_a * 1e3:+.0f} mA &nbsp; back-EMF fit residual {d.emf_noise_pct:.1f} %")
            if math.isfinite(flux_p) and abs(d.flux_suggest / flux_p - 1) > 0.01:
                rows.append(f"<span style='color:#fc8'>flux parameter differs by {(flux_p / d.flux_suggest - 1) * 100:+.1f} % - "
                            f"the static angle error is about {math.degrees(flux_p / d.flux_suggest - 1):+.1f} deg; "
                            f"use 'Calibrate flux linkage'.</span>")
        else:
            rows.append(f"<span style='color:#e88'>{d.message if d else 'n/a'}</span>")
        if res.table and "scale" in res.table[0]:
            best = min((r for r in res.table if math.isfinite(r["cost"])), key=lambda r: r["cost"])
            rows.append("PLL filter scan (x scale: steady angle rms / dynamic peak / speed noise / cost):<br>" + " &nbsp;| ".join(
                f"{'<b>' if r is best else ''}x{r['scale']:.2f}: {r['steady']:.2f} / {r['dyn']:.1f} / {r['noise']:.1f} / {r['cost']:.2f}"
                f"{'</b>' if r is best else ''}" for r in res.table))
        self.e_metrics_label.setText("<br>".join(rows))

    def do_capture_est(self):
        t, sp = self.tuner, self.est_tune_params()
        t.motor = self.motor()
        self.append_log("estimator diagnostics: the motor will run ...")
        self.run_job(lambda: t.capture_estimator(sp), lambda r: self.append_log("diagnostics done, motor stopped"))

    def do_calibrate_flux(self):
        t, sp = self.tuner, self.est_tune_params()
        t.motor = self.motor()
        apply = self.e_apply.isChecked() and self.est_supported
        self.append_log("flux calibration at three speeds: the motor will run ..." + ("" if apply else " (measure only)"))

        def done(res):
            if res.params:
                self._show_est_params(res.params)
            self.append_log("flux calibration finished")
        self.run_job(lambda: t.calibrate_flux(sp, apply=apply), done)

    def do_tune_pll(self):
        t, sp = self.tuner, self.est_tune_params()
        t.motor = self.motor()
        apply = self.e_apply.isChecked()
        self.append_log("PLL filter scan with speed steps: the motor will run ...")

        def done(res):
            ep = t.read_est_params()
            self._show_est_params(ep)
            self.append_log("PLL filter scan finished")
        self.run_job(lambda: t.tune_pll(sp, apply=apply), done)

    def toggle_live_est(self, on: bool):
        if on:
            t, sp = self.tuner, self.est_tune_params()
            t.motor = self.motor()
            self.live_cmds = queue.Queue()
            self._live_est_timer = QtCore.QTimer(self)
            self._live_est_timer.setSingleShot(True)
            self._live_est_timer.setInterval(500)
            self._live_est_timer.timeout.connect(lambda: self.live_cmds.put(("est_params", self.est_values())))
            for w in (self.e_rs, self.e_l0, self.e_flux, self.e_kesdq, self.e_kvel):
                w.valueChanged.connect(self._est_live_changed)
            cmds = self.live_cmds

            def drain():
                out = []
                while True:
                    try:
                        out.append(cmds.get_nowait())
                    except queue.Empty:
                        return out

            self.live_active, self.live_kind = True, "e"
            self.append_log("live estimator diagnostics: parameter edits are written immediately. Press the button again to stop.")
            self.run_job(lambda: t.live_est(sp, drain), lambda r: self.append_log("live mode ended"))
            self.live_btn_e.setEnabled(True)
        else:
            if self.tuner:
                self.tuner.cancel = True

    def _est_live_changed(self, *_):
        if self.live_active and self.live_kind == "e" and self.est_supported and hasattr(self, "_live_est_timer"):
            self._live_est_timer.start()

    # ================================================================ firmware source
    def do_stop(self):
        if self.tuner is None:
            return
        self.tuner.cancel = True
        self.append_log("STOP requested - applying the safe state")
        t = self.tuner

        def work():
            t.cancel = False
            t.safe_state()

        if self.job is not None and self.job.isRunning():
            QtCore.QTimer.singleShot(1500, lambda: self._stop_after())
        else:
            self._stop_after()

    def _stop_after(self):
        if self.tuner is None:
            return
        t = self.tuner

        def work():
            t.cancel = False
            t.safe_state()
        if self.job is not None and self.job.isRunning():
            self.job.wait(15000 if self.turnkey_active else 3000)     # turnkey: let the value restore finish
        if self.poll_job is not None and self.poll_job.isRunning():
            self.poll_job.wait(3000)
        self._x2c_wait()
        self.job = Job(work, self)
        self.job.done.connect(lambda *_: (self._set_busy(False), self.append_log("safe state applied"), self.poll_status()))
        self.job.start()

    def do_clear_fault(self):
        be = self.backend

        def work():
            be.write(FW.CLEAR, 1)
            time.sleep(0.6)
        self.run_job(work, lambda r: self.append_log("fault clear requested"))

    def closeEvent(self, ev):
        if self.isVisible() and not self._be_confirm_discard():          # unsaved board file
            ev.ignore()
            return
        self._save_settings()
        if self.tuner:
            self.tuner.cancel = True
        if self.job is not None and self.job.isRunning():
            self.job.wait(4000)
        if self.poll_job is not None and self.poll_job.isRunning():
            self.poll_job.wait(2000)
        self._x2c_shutdown()
        if self.tuner and self.backend:
            try:
                self.tuner.cancel = False
                self.tuner.safe_state()
                self.backend.disconnect()
            except Exception:                                       # noqa: BLE001
                pass
        ev.accept()


def main():
    import mc_tuner_cli
    if mc_tuner_cli.is_cli(sys.argv[1:]) or any(a in ("-h", "--help") for a in sys.argv[1:]):
        sys.exit(mc_tuner_cli.main())                 # command line: actions on the GUI without a window (mc_tuner_cli.py)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sim", action="store_true", help="simulated motor instead of the board")
    ap.add_argument("--port", default=None)
    ap.add_argument("--elf", default=None)
    ap.add_argument("--screenshot", default=None, help="(testing) save a screenshot after the sim demo and exit")
    args = ap.parse_args()
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps, True)
    app = QtWidgets.QApplication(sys.argv)
    # compact UI font: Full HD screens often run at 125-150 % Windows scaling, the default 9 pt then gets too big
    f = app.font()
    f.setFamily("Segoe UI")
    f.setPointSizeF(8.0)
    app.setFont(f)
    win = MainWindow(args)
    # always open on the primary screen, fitted into its usable area (never on an unavailable/secondary screen)
    geo = app.primaryScreen().availableGeometry()
    win.resize(min(win.width(), geo.width() - 40), min(win.height(), geo.height() - 60))
    win.move(geo.x() + (geo.width() - win.width()) // 2, geo.y() + max(0, (geo.height() - win.height()) // 2))
    win.show()
    win.raise_()
    win.activateWindow()
    if args.screenshot:
        QtCore.QTimer.singleShot(300, lambda: win.connect_btn.click())
        QtCore.QTimer.singleShot(2500, lambda: win.tune_both_btn.click() if False else win.cap_btn.click())
        QtCore.QTimer.singleShot(9000, lambda: (win.grab().save(args.screenshot), app.quit()))
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
