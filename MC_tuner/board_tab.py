"""
board_tab.py -- GUI window "Board editor" (menu Settings): motorBench(R) custom board files (YAML) for any dsPIC33A device

Mixin of MC_tuner.MainWindow.  The model (device database, possible configurations, checks, files) is board_model.py.
Every selection list offers only what the selected device (its package) has and what is not used by another signal yet;
a value of a loaded file (or left over after a device change) that is not possible is kept, marked red and reported.
"""
from __future__ import annotations

import copy
import os
import re
from typing import Callable, List, Optional

from PyQt5 import QtCore, QtGui, QtWidgets

import board_model as bm
import hardware

NONE_TEXT = "- not used -"
BAD = "#e77"


def _parse_number(text: str, integer: bool):
    t = text.strip().replace(",", ".")
    if not t:
        return None
    if integer:
        return int(t)
    if re.match(r"^[+-]?\d+$", t):
        return int(t)
    v = float(t)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(t)
    return v


class BoardEditorMixin:
    # ------------------------------------------------------------------------------------------------------- widgets
    def _be_commit(self, path: str, value):
        self.be_doc.set(path, value)
        self._be_refresh()

    def _be_line(self, path: str, number: bool = False, integer: bool = False, tip: str = "") -> QtWidgets.QLineEdit:
        w = QtWidgets.QLineEdit()
        w.setToolTip(tip)
        w.setMinimumWidth(80)
        w.setProperty("be_path", path)

        def commit():
            text = w.text()
            if text == w.property("be_shown"):
                return
            if number:
                try:
                    value = _parse_number(text, integer)
                except ValueError:
                    w.setStyleSheet(f"color:{BAD}")
                    w.setToolTip(f"'{text}' is not a {'whole ' if integer else ''}number (value unchanged)")
                    return
            else:
                value = text.strip() or None
            w.setProperty("be_shown", None)
            self._be_commit(path, value)

        def refresh():
            v = self.be_doc.get(path)
            s = "" if v is None else (repr(v) if isinstance(v, float) else str(v))
            w.setText(s)
            w.setCursorPosition(0)
            w.setProperty("be_shown", s)
            w.setStyleSheet("")
            w.setToolTip(tip)
        w.editingFinished.connect(commit)
        self._be_refreshers.append(refresh)
        self.be_fields[path] = w
        return w

    def _be_fill_combo(self, w: QtWidgets.QComboBox, path: str, items, none_text: Optional[str], problem: str):
        value = self.be_doc.get(path)
        w.blockSignals(True)
        w.clear()
        if none_text is not None:
            w.addItem(none_text, None)
        index = 0 if value is None else -1
        for v, text in items:
            w.addItem(text, v)
            if value is not None and v == value and type(v) is type(value):
                index = w.count() - 1
        if value is not None and index < 0:                          # not possible: kept, shown and marked
            w.addItem(f"{value}  (not possible)", value)
            index = w.count() - 1
            w.setItemData(index, QtGui.QColor(BAD), QtCore.Qt.ForegroundRole)
        if index < 0:
            w.addItem("- select -", None)
            index = w.count() - 1
        w.setCurrentIndex(index)
        w.setStyleSheet(f"QComboBox{{color:{BAD}}}" if problem else "")
        w.setToolTip(problem or w.currentText())
        w.blockSignals(False)

    def _be_combo(self, path: str, items: Optional[Callable] = None, none_text: Optional[str] = NONE_TEXT,
                  commit: Optional[Callable] = None) -> QtWidgets.QComboBox:
        """items(): [(value, text)]; default: what is possible for this resource field"""
        w = QtWidgets.QComboBox()
        w.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        w.setMinimumContentsLength(14)
        w.view().setMinimumWidth(330)
        w.setMaxVisibleItems(24)
        w.setProperty("be_path", path)

        def changed(i):
            if commit:
                commit(w.itemData(i))
            else:
                self._be_commit(path, w.itemData(i))

        def refresh():
            if items:
                self._be_fill_combo(w, path, items(), none_text, "")
            else:
                self._be_fill_combo(w, path, self.be_doc.choices(path), none_text, self.be_doc.problem(path))
        w.currentIndexChanged.connect(changed)
        self._be_refreshers.append(refresh)
        self.be_fields[path] = w
        return w

    def _be_enum(self, path: str, values, none_text: Optional[str] = None) -> QtWidgets.QComboBox:
        return self._be_combo(path, lambda: [(v, v) for v in values], none_text)

    def _be_free(self, path: str, items: Callable) -> QtWidgets.QComboBox:
        """text with suggestions"""
        w = QtWidgets.QComboBox()
        w.setEditable(True)
        w.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        w.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        w.setMinimumContentsLength(24)
        w.setProperty("be_path", path)

        def commit(*_):
            self._be_commit(path, w.currentText().strip() or None)

        def refresh():
            w.blockSignals(True)
            w.clear()
            w.addItems(list(items()))
            w.setEditText(str(self.be_doc.get(path, "") or ""))
            w.lineEdit().setCursorPosition(0)
            w.blockSignals(False)
        w.activated.connect(commit)
        w.lineEdit().editingFinished.connect(lambda: commit() if w.currentText().strip() != str(self.be_doc.get(path, "") or "") else None)
        self._be_refreshers.append(refresh)
        self.be_fields[path] = w
        return w

    def _be_flag(self, path: str, parent: str = "", text: str = "") -> QtWidgets.QCheckBox:
        w = QtWidgets.QCheckBox(text)

        def refresh():
            w.blockSignals(True)
            w.setChecked(bool(self.be_doc.get(path, False)))
            w.setEnabled(not parent or self.be_doc.get(parent) is not None)
            w.blockSignals(False)
        w.toggled.connect(lambda on: self._be_commit(path, bool(on)))
        self._be_refreshers.append(refresh)
        self.be_fields[path] = w
        return w

    def _be_section(self, path: str, title: str, defaults: Callable[[], object]) -> QtWidgets.QGroupBox:
        """optional part of the file: a checkable group box"""
        g = QtWidgets.QGroupBox(title)
        g.setCheckable(True)
        stash = {}

        def toggled(on):
            if on:
                self.be_doc.set(path, stash.pop(path, None) or defaults())
            else:
                if self.be_doc.get(path) is not None:
                    stash[path] = copy.deepcopy(self.be_doc.get(path))    # switching it on again restores the values
                self.be_doc.set(path, None)
            self._be_refresh()

        def refresh():
            g.blockSignals(True)
            g.setChecked(self.be_doc.get(path) is not None)
            g.blockSignals(False)
        g.toggled.connect(toggled)
        self._be_refreshers.append(refresh)
        self._be_stashes.append(stash)
        self.be_fields[path] = g
        return g

    @staticmethod
    def _be_grid(box) -> QtWidgets.QGridLayout:
        gl = QtWidgets.QGridLayout(box)
        gl.setVerticalSpacing(3)
        gl.setContentsMargins(8, 10, 8, 6)
        return gl

    def _be_rows(self, gl: QtWidgets.QGridLayout, rows, start: int = 0):
        for r, (text, w) in enumerate(rows, start=start):
            gl.addWidget(QtWidgets.QLabel(text), r, 0)
            gl.addWidget(w, r, 1)
        gl.setColumnStretch(1, 1)

    def _be_group(self, title: str, rows) -> QtWidgets.QGroupBox:
        g = QtWidgets.QGroupBox(title)
        self._be_rows(self._be_grid(g), rows)
        return g

    def _be_columns(self, name: str, columns):
        page = QtWidgets.QWidget()
        root = QtWidgets.QHBoxLayout(page)
        root.setContentsMargins(4, 4, 4, 4)
        for boxes in columns:
            lay = QtWidgets.QVBoxLayout()
            for b in boxes:
                lay.addWidget(b)
            lay.addStretch(1)
            root.addLayout(lay, 1)
        self.be_pages.addTab(page, name)

    # ------------------------------------------------------------------------------------------------------------- UI
    def _build_board_page(self):
        self._be_refreshers: List[Callable] = []
        self._be_stashes: List[dict] = []
        self.be_fields: dict = {}
        self._be_busy = False
        self.be_dir = ""
        try:
            self.be_doc = self._be_initial_doc()
        except bm.BoardModelError as exc:                              # no device database: the other tabs still work
            self.be_doc = None
            page = QtWidgets.QLabel(f"Board editor not available: {exc}")
            page.setWordWrap(True)
            self.be_dlg = self._add_settings_page("Board editor", page, (600, 200))
            return
        page = QtWidgets.QWidget()
        self.be_page = page
        outer = QtWidgets.QVBoxLayout(page)
        outer.setContentsMargins(6, 6, 6, 6)

        bar = QtWidgets.QHBoxLayout()
        self.be_new_btn = QtWidgets.QPushButton("New")
        self.be_new_btn.setToolTip("New board for the selected device: the required entries, the scaling still to be filled in")
        self.be_load_btn = QtWidgets.QPushButton("Load...")
        self.be_load_btn.setToolTip("Load a motorBench custom board file (*.yaml) of a dsPIC33A board")
        self.be_save_btn = QtWidgets.QPushButton("Save")
        self.be_saveas_btn = QtWidgets.QPushButton("Save as...")
        self.be_hw_btn = QtWidgets.QPushButton("Use in Hardware tab")
        self.be_hw_btn.setToolTip("Adds the saved file to the board list of the Hardware tab. The firmware of this repository "
                                  "can only be built for the MCLV-48V-300W DIM pin mappings; the Hardware tab says so for "
                                  "other boards.")
        self.be_new_btn.clicked.connect(lambda: self.do_be_new())
        self.be_load_btn.clicked.connect(lambda: self.do_be_load())
        self.be_save_btn.clicked.connect(lambda: self.do_be_save())
        self.be_saveas_btn.clicked.connect(lambda: self.do_be_save(save_as=True))
        self.be_hw_btn.clicked.connect(self.do_be_use)
        for b in (self.be_new_btn, self.be_load_btn, self.be_save_btn, self.be_saveas_btn, self.be_hw_btn):
            bar.addWidget(b)
        bar.addSpacing(12)
        bar.addWidget(QtWidgets.QLabel("Device"))
        self.be_device = self._be_combo("characteristics.device", lambda: [(d, d) for d in bm.device_names()], None,
                                        commit=self.do_be_device)
        self.be_device.setMinimumContentsLength(20)
        bar.addWidget(self.be_device)
        self.be_file = QtWidgets.QLabel("")
        self.be_file.setStyleSheet("color:#9ab")
        self.be_file.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        bar.addWidget(self.be_file, 1)
        outer.addLayout(bar)
        self.be_summary = QtWidgets.QLabel("")
        self.be_summary.setWordWrap(True)
        self.be_summary.setStyleSheet("color:#9ab;font-size:11px")
        outer.addWidget(self.be_summary)

        body = QtWidgets.QHBoxLayout()
        outer.addLayout(body, 1)
        self.be_pages = QtWidgets.QTabWidget()
        body.addWidget(self.be_pages, 5)
        self._be_page_general()
        self._be_page_power()
        self._be_page_adc()
        self._be_page_pwm()
        self._be_page_interfaces()
        self._be_page_gpio()

        side = QtWidgets.QVBoxLayout()
        self.be_status = QtWidgets.QLabel("")
        self.be_status.setWordWrap(True)
        side.addWidget(self.be_status)
        self.be_side = QtWidgets.QTabWidget()
        self.be_checks = QtWidgets.QListWidget()
        self.be_checks.setWordWrap(True)
        self.be_checks.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.be_preview = QtWidgets.QPlainTextEdit()
        self.be_preview.setReadOnly(True)
        self.be_preview.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        self.be_preview.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont))
        self.be_usage = QtWidgets.QTableWidget(0, 3)
        self.be_usage.setHorizontalHeaderLabels(["Pin", "Used by", "Device functions"])
        self.be_usage.verticalHeader().setVisible(False)
        self.be_usage.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.be_usage.horizontalHeader().setStretchLastSection(True)
        self.be_side.addTab(self.be_checks, "Checks")
        self.be_side.addTab(self.be_preview, "YAML")
        self.be_side.addTab(self.be_usage, "Pin usage")
        side.addWidget(self.be_side, 1)
        self.be_clear_btn = QtWidgets.QPushButton("Clear impossible selections")
        self.be_clear_btn.setToolTip("removes every pin, channel and instance the selected device does not have (after a "
                                     "device change)")
        self.be_clear_btn.clicked.connect(self.do_be_clear)
        side.addWidget(self.be_clear_btn)
        body.addLayout(side, 3)
        self.be_dlg = self._add_settings_page("Board editor", page, (1500, 900))
        self._be_refresh()

    def _be_initial_doc(self) -> bm.BoardDoc:
        """a copy of the reference board of the self-commissioning project, as a starting point"""
        dev = (hardware.project_device(hardware.MB_FLOAT) or "").lower()
        paths = hardware.builtin_board_paths()
        for p in sorted(paths, key=lambda p: not (dev and dev in os.path.basename(p).lower())):
            try:
                doc = bm.BoardDoc.load(p)
            except bm.BoardModelError:
                continue
            doc.path = ""                                              # a copy: the reference files are not overwritten
            return doc
        return bm.BoardDoc.new("dsPIC33AK128MC106")

    def _be_page_general(self):
        pims = QtWidgets.QLineEdit()
        pims.setToolTip("supported plug-in modules, separated by commas (optional)")
        self.be_fields["identification.supportedPims"] = pims

        def commit():
            self._be_commit("identification.supportedPims", [s.strip() for s in pims.text().split(",") if s.strip()] or None)
        pims.editingFinished.connect(lambda: commit() if pims.isModified() else None)

        def refresh():
            pims.setText(", ".join(map(str, self.be_doc.get("identification.supportedPims", []) or [])))
        self._be_refreshers.append(refresh)
        ident = self._be_group("Identification", [
            ("ID", self._be_line("identification.id", tip="identifier of the board (printable ASCII)")),
            ("Board name", self._be_line("identification.displayName")),
            ("Description", self._be_line("identification.description")),
            ("Supported PIMs", pims)])
        osc = self._be_group("Oscillator and debugger", [
            ("Clock source", self._be_free("peripherals.oscillator.clockSource", lambda: bm.CLOCK_SOURCES)),
            ("Debugger channel", self._be_combo("peripherals.debugger.channel", none_text=None))])
        note = QtWidgets.QLabel("A clock source containing \"external\" occupies OSCI / CLKI, \"crystal\" also OSCO.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#9ab;font-size:11px")
        self._be_columns("Board", [[ident, osc, note]])

    def _be_page_power(self):
        n = lambda p, tip="": self._be_line(p, number=True, tip=tip)              # noqa: E731
        c = "characteristics"
        vdc = self._be_group("DC-link voltage", [
            ("Full scale [V]", n(f"{c}.voltage.dcLink.fullscale", "DC-link voltage at ADC full scale")),
            ("Minimum [V]", n(f"{c}.voltage.dcLink.minimum")), ("Maximum [V]", n(f"{c}.voltage.dcLink.maximum")),
            ("Default [V]", n(f"{c}.voltage.dcLink.default")),
            ("Time constant [s]", n(f"{c}.voltage.dcLink.timeConstant", "of the measurement filter, e.g. 4.7e-6"))])
        vph = self._be_section(f"{c}.voltage.phase", "Phase voltage", dict)
        self._be_rows(self._be_grid(vph), [("Full scale [V]", n(f"{c}.voltage.phase.fullscale")),
                                           ("Time constant [s]", n(f"{c}.voltage.phase.timeConstant"))])
        iph = self._be_section(f"{c}.current.phase", "Phase current", lambda: {"maximum": {}})
        self._be_rows(self._be_grid(iph), [
            ("Full scale [A]", n(f"{c}.current.phase.fullscale", "phase current at +- ADC full scale (peak)")),
            ("Max. continuous [A]", n(f"{c}.current.phase.maximum.continuous")),
            ("Max. peak [A]", n(f"{c}.current.phase.maximum.peak", "optional")),
            ("Time constant [s]", n(f"{c}.current.phase.timeConstant"))])
        idc = self._be_section(f"{c}.current.dcLink", "DC-link current", dict)
        self._be_rows(self._be_grid(idc), [("Full scale [A]", n(f"{c}.current.dcLink.fullscale")),
                                           ("Time constant [s]", n(f"{c}.current.dcLink.timeConstant"))])
        g = f"{c}.current.phase.gainCorrectionFactors"
        gain = self._be_section(g, "Current gain correction", lambda: dict(Kaa=1.0, Kab=0.0, Kba=0.0, Kbb=1.0, Kcc=1.0))
        self._be_rows(self._be_grid(gain), [(k, n(f"{g}.{k}")) for k in ("Kaa", "Kab", "Kba", "Kbb", "Kcc")])
        pwm = []
        for key, title, unit in (("frequency", "PWM frequency", "Hz"), ("deadTime", "Dead time", "s")):
            pwm.append(self._be_group(f"{title} [{unit}]", [(k.capitalize(), n(f"{c}.pwm.{key}.{k}"))
                                                            for k in ("minimum", "maximum", "default")]))
        pwm.append(self._be_group("Duty cycle (0 ... 1)", [(k.capitalize(), n(f"{c}.pwm.dutyCycle.{k}"))
                                                           for k in ("minimum", "maximum")]))
        self._be_columns("Power stage", [[vdc, vph], [iph, idc, gain], pwm])

    def _be_adc_entry(self, base: str, defaults: dict):
        """channel combo of one measurement: selecting creates the entry, 'not used' removes it"""
        def commit(value):
            if value is None:
                self.be_doc.set(base, None)
            else:
                if self.be_doc.get(base) is None:
                    self.be_doc.set(base, dict(channel=value, **defaults))
                self.be_doc.set(f"{base}.channel", value)
            self._be_refresh()
        return self._be_combo(f"{base}.channel", commit=commit)

    def _be_page_adc(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(4, 4, 4, 4)
        g = QtWidgets.QGroupBox("ADC channels (only inputs of this package that are still free are offered)")
        gl = self._be_grid(g)
        gl.setVerticalSpacing(2)
        for col, text in enumerate(("Signal", "ADC channel", "Signed", "Inverted", "", "")):
            gl.addWidget(QtWidgets.QLabel(f"<b>{text}</b>"), 0, col)
        p = "peripherals.adc"
        rows = [("Phase current A", f"{p}.current.a", True), ("Phase current B", f"{p}.current.b", True),
                ("Phase current C", f"{p}.current.c", True), ("DC-link current", f"{p}.current.dcLink", True),
                ("DC-link voltage", f"{p}.voltage.dcLink", False), ("Phase voltage A", f"{p}.voltage.a", False),
                ("Phase voltage B", f"{p}.voltage.b", False), ("Phase voltage C", f"{p}.voltage.c", False),
                ("Potentiometer", f"{p}.other.potentiometer", True),
                ("Bridge temperature", f"{p}.other.bridgeTemperature", False),
                ("Absolute reference", f"{p}.voltage.absoluteReference", False)]
        extras = {"Potentiometer": [("min", "minimum"), ("max", "maximum")],
                  "Bridge temperature": [("offset", "offset"), ("gain", "gain")],
                  "Absolute reference": [("nominal V", "nominal")]}
        for r, (text, base, has_inv) in enumerate(rows, start=1):
            defaults = {"signed": False}
            if base.startswith(f"{p}.current"):
                defaults["inverted"] = False
            gl.addWidget(QtWidgets.QLabel(text), r, 0)
            gl.addWidget(self._be_adc_entry(base, defaults), r, 1)
            gl.addWidget(self._be_flag(f"{base}.signed", base), r, 2)
            if has_inv:
                gl.addWidget(self._be_flag(f"{base}.inverted", base), r, 3)
            for i, (name, key) in enumerate(extras.get(text, [])):
                cell = QtWidgets.QHBoxLayout()
                cell.addWidget(QtWidgets.QLabel(name))
                w = self._be_line(f"{base}.{key}", number=True)
                w.setMinimumWidth(50)
                w.setMaximumWidth(80)
                self._be_refreshers.append(lambda w=w, base=base: w.setEnabled(self.be_doc.get(base) is not None))
                cell.addWidget(w)
                cell.addStretch(1)
                gl.addLayout(cell, r, 4 + i)
        gl.setColumnStretch(1, 1)
        lay.addWidget(g)
        st = QtWidgets.QGroupBox("Sampling time [s]")
        h = QtWidgets.QHBoxLayout(st)
        h.setContentsMargins(8, 10, 8, 4)
        for k in ("minimum", "maximum", "default"):
            h.addWidget(QtWidgets.QLabel(k.capitalize()))
            h.addWidget(self._be_line(f"{p}.samplingTime.{k}", number=True))
        lay.addWidget(st)
        lay.addStretch(1)
        self.be_pages.addTab(page, "ADC")

    def _be_page_pwm(self):
        p = "peripherals"
        gens = self._be_group("PWM generator of each motor phase", [
            (f"Phase {k.upper()}", self._be_combo(f"{p}.pwm.generators.{k}", none_text="- select -")) for k in bm.PHASES])
        pol = self._be_group("Gate signal polarity", [(k.capitalize(), self._be_enum(f"{p}.pwm.polarity.{k}", bm.POLARITIES))
                                                      for k in ("upper", "lower")])

        def sources():
            dev = self.be_doc.device()
            return dev.fault_sources() if dev else []
        fault = self._be_group("PWM fault", [
            ("Polarity", self._be_enum(f"{p}.pwm.fault.polarity", bm.POLARITIES)),
            ("Source", self._be_free(f"{p}.pwm.fault.source", sources))])
        fault.setToolTip("CMPn: comparator of the chip; PCIn: PWM fault input on a remappable pin. Text after it is allowed.")

        def comparator_defaults():
            dev = self.be_doc.device()
            free = self.be_doc.choices("peripherals.comparator.source") if dev else []
            return dict(source=free[0][0] if free else "CMP1A", inverted=False, threshold=0.5)
        cmp_ = self._be_section(f"{p}.comparator", "Comparator (overcurrent)", comparator_defaults)
        self._be_rows(self._be_grid(cmp_), [
            ("Input", self._be_combo(f"{p}.comparator.source", none_text=None)),
            ("Output inverted", self._be_flag(f"{p}.comparator.inverted")),
            ("Threshold (of AVDD)", self._be_line(f"{p}.comparator.threshold", number=True, tip="0 ... 1"))])
        op = QtWidgets.QGroupBox("Op-amps enabled")
        v = QtWidgets.QVBoxLayout(op)
        v.setContentsMargins(8, 10, 8, 6)
        self.be_opamps = {}
        for k in (1, 2, 3):
            w = QtWidgets.QCheckBox(f"OA{k}")
            w.toggled.connect(lambda on, k=k: self.do_be_opamp(k, on))
            v.addWidget(w)
            self.be_opamps[k] = w
        self._be_refreshers.append(self._be_refresh_opamps)
        self._be_columns("PWM / protection", [[gens, pol, fault], [cmp_, op]])

    def _be_page_interfaces(self):
        p = "peripherals"
        boxes = []
        for sect, title, pins in (("uart", "UART (X2Cscope, boot loader)", (("RX pin", "RX"), ("TX pin", "TX"))),
                                  ("qei", "Quadrature encoder (QEI)", (("A pin", "A"), ("B pin", "B"), ("Index pin", "Z")))):
            def defaults(sect=sect):
                dev = self.be_doc.device()
                inst = (dev.uarts() if sect == "uart" else dev.qeis()) if dev else []
                return {"instance": inst[0] if inst else 1, "pins": {}}
            g = self._be_section(f"{p}.{sect}", title, defaults)
            rows = [("Instance", self._be_combo(f"{p}.{sect}.instance", none_text="- not given -"))]
            rows += [(t, self._be_combo(f"{p}.{sect}.pins.{k}")) for t, k in pins]
            self._be_rows(self._be_grid(g), rows)
            boxes.append(g)
        d = "characteristics.gateDriver"
        gd = self._be_section(d, "Smart gate driver", lambda: {"device": "MCP8021", "pins": {}})
        rows = [("Device", self._be_line(f"{d}.device"))]
        rows += [(t, self._be_combo(f"{d}.pins.{k}")) for t, k in
                 (("RX pin", "RX"), ("TX pin", "TX"), ("Fault pin", "fault"), ("Output enable pin", "outputEnable"))]
        cfg = f"{d}.configuration"
        rows += [("Dead time [ns]", self._be_line(f"{cfg}.deadTime", number=True, integer=True, tip="optional")),
                 ("Blanking time [ns]", self._be_line(f"{cfg}.blankingTime", number=True, integer=True, tip="optional")),
                 ("Overcurrent thr. [V]", self._be_line(f"{cfg}.overcurrentThreshold", number=True, tip="optional")),
                 ("Short circuit detect", self._be_flag(f"{cfg}.shortCircuitDetect")),
                 ("Under-voltage lockout", self._be_flag(f"{cfg}.underVoltageLockout"))]
        self._be_rows(self._be_grid(gd), rows)
        self._be_columns("Interfaces", [boxes, [gd]])

    @staticmethod
    def _be_table(headers, stretch: int) -> QtWidgets.QTableWidget:
        t = QtWidgets.QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        t.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        h = t.horizontalHeader()
        h.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        h.setSectionResizeMode(stretch, QtWidgets.QHeaderView.Stretch)
        t.setMinimumHeight(80)
        return t

    def _be_page_gpio(self):
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(4, 4, 4, 4)
        v.addWidget(QtWidgets.QLabel("<b>GPIO pins</b>"))
        self.be_gpio = self._be_table(["Name", "Pin", "Direction", "Polarity", "Open\ndrain", "Start\nhigh", "Pull\nup",
                                       "Pull\ndown"], stretch=1)
        v.addWidget(self.be_gpio, 2)
        h = QtWidgets.QHBoxLayout()
        self.be_gpio_name = QtWidgets.QComboBox()
        self.be_gpio_name.setEditable(True)
        self.be_gpio_name.setMinimumWidth(190)
        self.be_gpio_add = QtWidgets.QPushButton("Add GPIO")
        self.be_gpio_del = QtWidgets.QPushButton("Remove GPIO")
        self.be_gpio_add.clicked.connect(lambda: self.do_be_gpio_add())
        self.be_gpio_del.clicked.connect(self.do_be_gpio_remove)
        h.addWidget(QtWidgets.QLabel("Name"))
        h.addWidget(self.be_gpio_name)
        h.addWidget(self.be_gpio_add)
        h.addStretch(1)
        h.addWidget(self.be_gpio_del)
        v.addLayout(h)
        v_page = v
        cu = QtWidgets.QGroupBox("Custom ADC channels")
        v = QtWidgets.QVBoxLayout(cu)
        v.setContentsMargins(8, 10, 8, 4)
        self.be_custom = self._be_table(["Name", "ADC channel", "Signed"], stretch=1)
        v.addWidget(self.be_custom)
        h = QtWidgets.QHBoxLayout()
        self.be_custom_add = QtWidgets.QPushButton("Add channel")
        self.be_custom_del = QtWidgets.QPushButton("Remove channel")
        self.be_custom_add.clicked.connect(self.do_be_custom_add)
        self.be_custom_del.clicked.connect(self.do_be_custom_remove)
        h.addWidget(self.be_custom_add)
        h.addWidget(self.be_custom_del)
        h.addStretch(1)
        v.addLayout(h)
        v_page.addWidget(cu, 1)
        self.be_pages.addTab(page, "GPIO / custom ADC")

    # --------------------------------------------------------------------------------------------------- refreshing
    def _be_cell_combo(self, path: str, items, problem: str = "", none_text: Optional[str] = None) -> QtWidgets.QComboBox:
        w = QtWidgets.QComboBox()
        w.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        w.setMinimumContentsLength(8)
        w.view().setMinimumWidth(300)
        self._be_fill_combo(w, path, items, none_text, problem)
        w.currentIndexChanged.connect(lambda i: self._be_later(path, w.itemData(i)))
        return w

    def _be_cell_check(self, path: str) -> QtWidgets.QWidget:
        box = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        w = QtWidgets.QCheckBox()
        w.setChecked(bool(self.be_doc.get(path, False)))
        w.toggled.connect(lambda on: self._be_later(path, bool(on) if on else None if path.startswith("peripherals.gpio") else False))
        h.addWidget(w, 0, QtCore.Qt.AlignCenter)
        return box

    def _be_later(self, path: str, value):
        """commit from a widget inside a table: the table is rebuilt by the refresh, so not from within its signal"""
        doc = self.be_doc

        def run():
            if doc is self.be_doc:
                self._be_commit(path, value)
        QtCore.QTimer.singleShot(0, run)

    def _be_refresh_tables(self):
        doc = self.be_doc
        row = self.be_custom.currentRow()
        custom = doc.get("peripherals.adc.custom", []) or []
        self.be_custom.setRowCount(0)
        self.be_custom.setRowCount(len(custom))
        for i, entry in enumerate(custom):
            base = f"peripherals.adc.custom.{i}"
            name = QtWidgets.QLineEdit(str(entry.get("name", "")))
            name.editingFinished.connect(lambda w=name, p=f"{base}.name", old=str(entry.get("name", "")):
                                         self._be_later(p, w.text().strip()) if w.text().strip() != old else None)
            self.be_custom.setCellWidget(i, 0, name)
            self.be_custom.setCellWidget(i, 1, self._be_cell_combo(f"{base}.channel", doc.choices(f"{base}.channel"),
                                                                   doc.problem(f"{base}.channel"), "- select -"))
            self.be_custom.setCellWidget(i, 2, self._be_cell_check(f"{base}.signed"))
        if 0 <= row < len(custom):
            self.be_custom.selectRow(row)
        row = self.be_gpio.currentRow()
        gpio = doc.get("peripherals.gpio", {}) or {}
        self.be_gpio.setRowCount(0)
        self.be_gpio.setRowCount(len(gpio))
        for i, name in enumerate(gpio):
            base = f"peripherals.gpio.{name}"
            item = QtWidgets.QTableWidgetItem(str(name))
            item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
            self.be_gpio.setItem(i, 0, item)
            self.be_gpio.setCellWidget(i, 1, self._be_cell_combo(f"{base}.pin", doc.choices(f"{base}.pin"),
                                                                 doc.problem(f"{base}.pin"), "- select -"))
            self.be_gpio.setCellWidget(i, 2, self._be_cell_combo(f"{base}.direction", [(v, v) for v in ("input", "output")]))
            self.be_gpio.setCellWidget(i, 3, self._be_cell_combo(f"{base}.polarity", [(v, v) for v in bm.POLARITIES]))
            for c, key in enumerate(bm.GPIO_FLAGS, start=4):
                self.be_gpio.setCellWidget(i, c, self._be_cell_check(f"{base}.{key}"))
        if 0 <= row < len(gpio):
            self.be_gpio.selectRow(row)
        typed = self.be_gpio_name.currentText()
        free = [n for n in bm.GPIO_NAMES if n not in gpio]
        self.be_gpio_name.clear()
        self.be_gpio_name.addItems(free)
        self.be_gpio_name.setEditText(typed if typed and typed not in gpio else (free[0] if free else ""))

    def _be_refresh_opamps(self):
        dev = self.be_doc.device()
        enabled = self.be_doc.get("peripherals.opamp.enabled", []) or []
        for k, w in self.be_opamps.items():
            on = k in enabled
            exists = bool(dev) and k in dev.opamps()
            if not exists:
                why = "not available on this device / package"
            else:
                b = self.be_doc.blockers(dev, f"peripherals.opamp.{k}", "opamp", k)
                why = "; ".join(dict.fromkeys(f"{pin} is used by {bm.label(o, self.be_doc.data)}" for pin, o in b))
            text = dict(self.be_doc.possible(dev, "opamp")).get(k, f"OA{k}") if dev else f"OA{k}"
            w.blockSignals(True)
            w.setText(text)
            w.setChecked(on)
            w.setEnabled(on or (exists and not why))
            w.setStyleSheet(f"color:{BAD}" if on and why else "")
            w.setToolTip(why)
            w.blockSignals(False)

    def _be_refresh(self):
        if self._be_busy or self.be_doc is None:
            return
        self._be_busy = True
        try:
            for f in self._be_refreshers:
                f()
            self._be_refresh_tables()
            doc, dev = self.be_doc, self.be_doc.device()
            self.be_summary.setText(f"{dev.name} - {dev.summary()}" if dev else "")
            errors, warnings = doc.check()
            self.be_errors, self.be_warnings = errors, warnings
            self.be_checks.clear()
            for kind, color, items in (("error", BAD, errors), ("warning", "#e9a23b", warnings)):
                for text in items:
                    it = QtWidgets.QListWidgetItem(f"{kind}: {text}")
                    it.setForeground(QtGui.QColor(color))
                    it.setToolTip(text)
                    self.be_checks.addItem(it)
            if errors:
                self.be_status.setText(f"<b style='color:{BAD}'>{len(errors)} error(s)</b>, {len(warnings)} warning(s)")
            else:
                self.be_status.setText(f"<b style='color:#7d7'>configuration possible on this device</b>, "
                                       f"{len(warnings)} warning(s)")
            bar = self.be_preview.verticalScrollBar().value()
            self.be_preview.setPlainText(doc.to_yaml())
            self.be_preview.verticalScrollBar().setValue(bar)
            used = {}
            if dev:
                for c in doc.claims(dev):
                    used.setdefault(c.pin, []).append(bm.label(c.key, doc.data))
            self.be_usage.setRowCount(len(used))
            for i, pin in enumerate(sorted(used, key=bm._natural)):
                for c, text in enumerate((pin, ", ".join(dict.fromkeys(used[pin])), ", ".join(dev.pins.get(pin, ["internal"])))):
                    it = QtWidgets.QTableWidgetItem(text)
                    it.setToolTip(text)
                    self.be_usage.setItem(i, c, it)
            self.be_usage.resizeColumnToContents(0)
            self.be_usage.setColumnWidth(1, 170)
            name = doc.path or "(not saved yet)"
            self.be_file.setText(("* " if doc.modified else "") + name)
            self.be_file.setToolTip(name)
            self.be_hw_btn.setEnabled(bool(doc.path) and not doc.modified)
        finally:
            self._be_busy = False

    # ------------------------------------------------------------------------------------------------------- actions
    def _be_set_doc(self, doc: bm.BoardDoc):
        self.be_doc = doc
        for s in self._be_stashes:
            s.clear()
        self._be_refresh()

    def _be_confirm_discard(self) -> bool:
        if getattr(self, "be_doc", None) is None or not self.be_doc.modified:
            return True
        return QtWidgets.QMessageBox.question(
            self._dialog_parent(self.be_dlg), "Board editor", "Discard the unsaved changes of the board file?",
            QtWidgets.QMessageBox.Discard | QtWidgets.QMessageBox.Cancel, QtWidgets.QMessageBox.Cancel) \
            == QtWidgets.QMessageBox.Discard

    def do_be_new(self, device: Optional[str] = None, ask: bool = True):
        if ask and not self._be_confirm_discard():
            return
        device = device or self.be_doc.device_name
        self._be_set_doc(bm.BoardDoc.new(bm.find_device(device) or "dsPIC33AK128MC106"))

    def do_be_load(self, path: Optional[str] = None, ask: bool = True) -> bool:
        if ask and not self._be_confirm_discard():
            return False
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self._dialog_parent(self.be_dlg), "Load motorBench board file", self.be_dir or hardware.BOARDS_DIR,
                                                            "motorBench board file (*.yaml *.yml)")
            if not path:
                return False
        try:
            doc = bm.BoardDoc.load(path)
        except bm.BoardModelError as exc:
            self.append_log(f"board editor: {exc}")
            if ask:
                QtWidgets.QMessageBox.warning(self._dialog_parent(self.be_dlg), "Board editor", str(exc))
            return False
        self.be_dir = os.path.dirname(doc.path)
        if self._be_is_reference(doc.path):
            doc.path = ""                                              # reference boards are edited as copies
        self._be_set_doc(doc)
        self.append_log(f"board editor: loaded {os.path.basename(path)} ({doc.device_name}), "
                        f"{len(self.be_errors)} errors, {len(self.be_warnings)} warnings")
        return True

    @staticmethod
    def _be_is_reference(path: str) -> bool:
        """one of the board files the device builds of the repository are checked against"""
        refs = {str(d.get("reference_board", "")).lower() for d in hardware.devices().values()}
        return os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(hardware.BOARDS_DIR) \
            and os.path.basename(path).lower() in refs

    def do_be_save(self, path: Optional[str] = None, save_as: bool = False, ask: bool = True) -> bool:
        doc = self.be_doc
        if ask and self.be_errors:
            text = "\n".join(self.be_errors[:12]) + ("\n..." if len(self.be_errors) > 12 else "")
            if QtWidgets.QMessageBox.warning(self._dialog_parent(self.be_dlg), "Board editor",
                                             f"The board file has {len(self.be_errors)} error(s); motorBench will not accept "
                                             f"it:\n\n{text}\n\nSave it anyway?",
                                             QtWidgets.QMessageBox.Save | QtWidgets.QMessageBox.Cancel,
                                             QtWidgets.QMessageBox.Cancel) != QtWidgets.QMessageBox.Save:
                return False
        if path is None:
            path = "" if save_as else doc.path
        if not path:
            name = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(doc.get("identification.id", "") or "board")).strip("-") or "board"
            start = os.path.join(self.be_dir if self.be_dir and not self.be_dir.startswith(hardware.BOARDS_DIR)
                                 else os.path.expanduser("~"), f"{name}.yaml")
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self._dialog_parent(self.be_dlg), "Save motorBench board file", start,
                                                            "motorBench board file (*.yaml *.yml)")
            if not path:
                return False
        if not os.path.splitext(path)[1]:
            path += ".yaml"
        if self._be_is_reference(path):
            msg = "The reference board files of the firmware are not overwritten: choose another name."
            self.append_log(f"board editor: {msg}")
            if ask:
                QtWidgets.QMessageBox.warning(self._dialog_parent(self.be_dlg), "Board editor", msg)
            return False
        try:
            doc.save(path)
        except OSError as exc:
            self.append_log(f"board editor: save FAILED: {exc}")
            if ask:
                QtWidgets.QMessageBox.warning(self._dialog_parent(self.be_dlg), "Board editor", str(exc))
            return False
        self.be_dir = os.path.dirname(doc.path)
        self.append_log(f"board editor: saved {doc.path}" + (f" ({len(self.be_errors)} errors)" if self.be_errors else ""))
        if doc.path in self.hw_custom:                                  # the Hardware tab shows the new content
            self._hw_fill(self.hw_combo.currentData())
        self._be_refresh()
        self._save_settings()
        return True

    def do_be_use(self):
        if self.be_doc.path and not self.be_doc.modified:
            self.do_hw_add(self.be_doc.path)
            self.top_tabs.setCurrentIndex(1)
            self.activateWindow()                       # show it there

    def do_be_device(self, name: Optional[str]):
        if name and name != self.be_doc.device_name:
            self._be_commit("characteristics.device", name)

    def do_be_clear(self):
        doc, dev = self.be_doc, self.be_doc.device()
        if dev is None:
            return
        removed = []
        # one at a time: removing one of two signals on the same pin makes the other one possible
        while True:
            bad = next((p for p, v in reversed(list(bm._walk(doc.data))) if bm.field_kind(p) and doc.problem(p)), None)
            if bad is None:
                n = next((n for n in reversed(doc.get("peripherals.opamp.enabled", []) or [])
                          if doc.problem(f"peripherals.opamp.{n}", "opamp", n)), None)
                if n is None:
                    break
                self._be_opamp_list([x for x in doc.get("peripherals.opamp.enabled") if x != n])
                removed.append(f"op-amp {n}")
                continue
            removed.append(f"{bm.label(bad, doc.data)} = {doc.get(bad)}")
            m = re.match(r"^(peripherals\.adc\.(current|voltage|other)\.\w+)\.channel$", bad)
            doc.set(m.group(1) if m else bad, None)
        self.append_log("board editor: removed " + (", ".join(removed) if removed else "nothing (every selection is possible)"))
        self._be_refresh()

    def _be_opamp_list(self, enabled: list):
        if enabled:
            self.be_doc.set("peripherals.opamp.enabled", sorted(enabled))
        else:
            self.be_doc.set("peripherals.opamp", None)

    def do_be_opamp(self, n: int, on: bool):
        enabled = [x for x in (self.be_doc.get("peripherals.opamp.enabled", []) or []) if x != n]
        self._be_opamp_list(enabled + [n] if on else enabled)
        self._be_refresh()

    def do_be_custom_add(self):
        custom = list(self.be_doc.get("peripherals.adc.custom", []) or [])
        names = {c.get("name") for c in custom}
        k = next(k for k in range(1, 1000) if f"custom{k}" not in names)
        self._be_commit("peripherals.adc.custom", custom + [{"name": f"custom{k}", "signed": False}])
        self.be_custom.selectRow(len(custom))

    def do_be_custom_remove(self):
        custom = list(self.be_doc.get("peripherals.adc.custom", []) or [])
        row = self.be_custom.currentRow()
        if 0 <= row < len(custom):
            del custom[row]
            self._be_commit("peripherals.adc.custom", custom or None)

    def do_be_gpio_add(self, name: Optional[str] = None):
        name = (name or self.be_gpio_name.currentText()).strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name) or self.be_doc.get(f"peripherals.gpio.{name}") is not None:
            self.append_log(f"board editor: GPIO name '{name}' is not an identifier or exists already")
            return
        out = not re.search(r"BUTTON|FAULT|INPUT", name, re.I)
        self.be_gpio_name.setEditText("")
        self._be_commit(f"peripherals.gpio.{name}", {"direction": "output" if out else "input", "polarity": "active-high"})
        self.be_gpio.selectRow(self.be_gpio.rowCount() - 1)

    def do_be_gpio_remove(self):
        names = list(self.be_doc.get("peripherals.gpio", {}) or {})
        row = self.be_gpio.currentRow()
        if 0 <= row < len(names):
            self.be_doc.set(f"peripherals.gpio.{names[row]}", None)
            if len(names) == 1:
                self.be_doc.set("peripherals.gpio", None)
            self._be_refresh()
