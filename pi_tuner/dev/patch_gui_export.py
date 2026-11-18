"""patch the export tab: motors per project, parameter sets"""
p = "pi_tuner_gui.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


rep('''            "All identified and tuned parameters in one place (the current values of the other tabs). The button generates a "
            "standalone MPLAB X project for the dsPIC33AK128MC106 / MCLV-48V-300W: sensorless FOC with X2Cscope, without test "
            "harness, estimator parameters as compile-time constants, optimised build. Nothing is written to the board or to "
            "the harness project.")''',
    '''            "All identified and tuned parameters in one place (the current values of the other tabs). The button generates a "
            "standalone MPLAB X project for the dsPIC33AK128MC106 / MCLV-48V-300W: sensorless FOC with X2Cscope, without test "
            "harness, estimator parameters as compile-time constants, optimised build, structured for up to 4 motors per "
            "core (motor 1 = these values on the board, motors 2-4 from saved parameter sets, with hardware-binding "
            "skeletons). Nothing is written to the board or to the harness project.")''')

rep('''        gl.addWidget(QtWidgets.QLabel("Overcurrent trip"), 3, 0)
        gl.addWidget(self.x_oc, 3, 1)
        col.addWidget(g)

        g = QtWidgets.QGroupBox("Actions")''', '''        gl.addWidget(QtWidgets.QLabel("Overcurrent trip"), 3, 0)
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
        self.x_m1name.setToolTip("Name of motor 1 (comments, README, saved parameter set)")
        gl.addWidget(QtWidgets.QLabel("Number"), 0, 0)
        gl.addWidget(self.x_nmot, 0, 1)
        gl.addWidget(self.x_m1name, 0, 2, 1, 2)
        self.x_sets: dict = {}
        self.x_slot_lbl, self.x_slot_load, self.x_slot_clear = {}, {}, {}
        for k in range(2, fw_export.MAX_MOTORS + 1):
            lbl = QtWidgets.QLabel("same as motor 1")
            lbl.setStyleSheet("color:#9ab")
            ld = QtWidgets.QPushButton("Load...")
            ld.setToolTip(f"Parameter set of motor {k}: a file saved with 'Save parameter set...' (or a generated "
                          f"project's parameters.json)")
            cl = QtWidgets.QPushButton("x")
            cl.setFixedWidth(28)
            cl.setToolTip(f"Motor {k}: same values as motor 1")
            ld.clicked.connect(lambda _c=False, kk=k: self._export_load_set(kk))
            cl.clicked.connect(lambda _c=False, kk=k: self._export_clear_set(kk))
            gl.addWidget(QtWidgets.QLabel(f"Motor {k}"), k - 1, 0)
            gl.addWidget(lbl, k - 1, 1, 1, 2)
            gl.addWidget(ld, k - 1, 3)
            gl.addWidget(cl, k - 1, 4)
            self.x_slot_lbl[k], self.x_slot_load[k], self.x_slot_clear[k] = lbl, ld, cl
        self.x_saveset_btn = QtWidgets.QPushButton("Save parameter set...")
        self.x_saveset_btn.setToolTip("Saves the values of this tab (motor 1) as a parameter set: measure several motors one after "
                                      "the other, save each, then load them as motors 2-4")
        gl.addWidget(self.x_saveset_btn, fw_export.MAX_MOTORS, 0, 1, 5)
        self.x_nmot.valueChanged.connect(self._export_slots)
        self.x_saveset_btn.clicked.connect(self._export_save_set)
        col.addWidget(g)
        self._export_slots()

        g = QtWidgets.QGroupBox("Actions")''')

rep('''    def _export_refresh(self, *_):''', '''    def _export_slots(self, *_):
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

    def _export_save_set(self):
        name = self.x_m1name.text().strip() or "motor"
        default = os.path.join(HERE, "hw_out", f"parameter_set_{re.sub(r'[^A-Za-z0-9_]+', '_', name)}.json")
        os.makedirs(os.path.dirname(default), exist_ok=True)
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save parameter set", default, "Parameter set (*.json)")
        if not fn:
            return
        macros, table = self._export_macros()
        fw_export.save_parameter_set(fn, name, macros, table)
        self.append_log(f"parameter set '{name}' saved: {fn} ({len(macros)} macros)")

    def _export_load_set(self, k: int, path: Optional[str] = None):
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, f"Parameter set of motor {k}", os.path.join(HERE, "hw_out"),
                                                            "Parameter set (*.json)")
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

    def _export_refresh(self, *_):''')

rep('''        rows = self.export_rows()
        updates = {macro: num for (_n, _v, _u, _s, macro, num) in rows if num is not None}
        table = [(n, v, u, macro) for (n, v, u, _s, macro, num) in rows if num is not None]
        proj = self._export_project_dir()''', '''        updates, table = self._export_macros()
        more = self._export_more_motors(updates, table)
        m1name = self.x_m1name.text().strip() or "motor 1"
        proj = self._export_project_dir()''')
rep('''            return fw_export.export_project(out, name, updates, src_project=src_project, opt_level=opt, overwrite=overwrite, oc_peak_a=oc,
                                            rows=table, log=self.bridge.log.emit)''', '''            return fw_export.export_project(out, name, updates, src_project=src_project, opt_level=opt, overwrite=overwrite, oc_peak_a=oc,
                                            rows=table, log=self.bridge.log.emit, more_motors=more, motor1_name=m1name)''')
rep('''            lines = [f"<span style='color:#7d7'>project written:</span> {res.project_dir}",
                     f"{res.files} files, {res.pruned} unused sources left out, -O{opt}",''', '''            lines = [f"<span style='color:#7d7'>project written:</span> {res.project_dir}",
                     f"{res.files} files, {res.pruned} unused sources left out, -O{opt}; "
                     + (f"{res.motors} motors: motor 1 bound to the board, motors 2-{res.motors} with hardware-binding skeletons"
                        if res.motors > 1 else "1 motor (bound to the board)"),''')
open(p, "w", encoding="utf-8").write(s)
print("ok")
