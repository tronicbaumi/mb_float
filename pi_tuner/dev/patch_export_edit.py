"""one-off patch: editable values in the parameters / firmware export tab"""
import os
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi_tuner_gui.py")
s = open(p, encoding="utf-8").read()


def rep(old, new):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)


# 1. export_rows: base rows + values edited by hand
rep('''    def export_rows(self) -> list:
        """(parameter, value, unit, source, macro, number) for every identified / tuned parameter.
        number is the value written into the firmware (None: informational only)."""
        m = self.meas''',
    '''    def export_rows(self, edited: bool = True) -> list:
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
        m = self.meas''')

# 2. dependent run-time limits follow an edited speed / current limit
rep('''        pp = self.pp.value()
        n = self.n_rated.value()
        oc = self.x_oc.value()
        iq = min(self.i_rated.value(), 0.9 * oc)
        flux = self.e_flux.value() * 1e-3
        n_v =''',
    '''        ov = getattr(self, "x_overrides", None) or {}
        pp = ov.get("MCF_POLE_PAIRS", float(self.pp.value()))
        n = ov.get("MCF_SPEED_MAX_RPM", self.n_rated.value())          # dependent limits follow an edited value
        oc = self.x_oc.value()
        iq = ov.get("MCF_IQ_MAX", min(self.i_rated.value(), 0.9 * oc))
        flux = ov["MCF_KE_MECH"] / pp if "MCF_KE_MECH" in ov else self.e_flux.value() * 1e-3
        n_v =''')

# 3. table: value column editable
rep('''        self.x_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.x_table.verticalHeader().setVisible(False)''',
    '''        self.x_table.setEditTriggers(QtWidgets.QAbstractItemView.DoubleClicked | QtWidgets.QAbstractItemView.EditKeyPressed
                                     | QtWidgets.QAbstractItemView.AnyKeyPressed)
        self.x_table.setToolTip("Double-click a value to change it by hand, in the unit shown. Edited values are marked in "
                                "the Source column and go into the generated project and the saved parameter set.")
        self.x_overrides: dict = {}                       # macro -> value edited by hand (firmware unit)
        self.x_table.itemChanged.connect(self._export_item_edited)
        self.x_table.verticalHeader().setVisible(False)''')
rep('''        self.x_csv_btn = QtWidgets.QPushButton("Save table (CSV)...")
        gl.addWidget(self.x_refresh_btn, 0, 0)''',
    '''        self.x_csv_btn = QtWidgets.QPushButton("Save table (CSV)...")
        self.x_reset_edit_btn = QtWidgets.QPushButton("Reset edited values")
        self.x_reset_edit_btn.setToolTip("Back to the identified / tuned values for every value changed by hand in the table")
        self.x_reset_edit_btn.clicked.connect(self._export_reset_edits)
        gl.addWidget(self.x_reset_edit_btn, 3, 0)
        gl.addWidget(self.x_refresh_btn, 0, 0)''')
rep('''    def _export_refresh(self, *_):
        rows = self.export_rows()
        self.x_table.setRowCount(len(rows))
        for r, (name, val, unit, source, macro, num) in enumerate(rows):
            for c, text in enumerate((name, val, unit, source, macro)):
                it = QtWidgets.QTableWidgetItem(text)
                if c == 1:''',
    '''    def _export_refresh(self, *_):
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
                if c == 1:''')
rep('''                if c == 3 and source == "measured":
                    it.setForeground(QtGui.QBrush(QtGui.QColor(120, 220, 120)))
                self.x_table.setItem(r, c, it)
''',
    '''                if c == 3 and source == "measured":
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
''')
open(p, "w", encoding="utf-8").write(s)
print("patched")
