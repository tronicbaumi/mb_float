"""patch: motorBench motor XML load / save on the motor identification tab"""
p = "pi_tuner_gui.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


rep("""import fw_source
import fw_export""", """import fw_source
import fw_export
import motor_xml""")

rep('''        self.msave_btn = QtWidgets.QPushButton("Save report...")
        self.mclear_btn = QtWidgets.QPushButton("Clear results")
        self.mapply_btn.clicked.connect(self.do_apply_measurement)
        self.msave_btn.clicked.connect(self.do_save_report)
        self.mclear_btn.clicked.connect(self.do_clear_measurement)
        gl.addWidget(self.mapply_btn, 0, 0, 1, 2)
        gl.addWidget(self.msave_btn, 1, 0)
        gl.addWidget(self.mclear_btn, 1, 1)''', '''        self.msave_btn = QtWidgets.QPushButton("Save report...")
        self.mclear_btn = QtWidgets.QPushButton("Clear results")
        self.mxml_load_btn = QtWidgets.QPushButton("Load motorBench XML...")
        self.mxml_load_btn.setToolTip("Reads a motorBench motor file (*.xml): Rs, Ld, Lq, Ke, J, B, Tf into the results and the "
                                      "nameplate (rated current, voltage, speed, pole pairs) into the motor data")
        self.mxml_save_btn = QtWidgets.QPushButton("Save motorBench XML...")
        self.mxml_save_btn.setToolTip("Writes the results and the motor data as a motorBench motor file (*.xml) that motorBench "
                                      "Development Suite can import")
        self.mapply_btn.clicked.connect(self.do_apply_measurement)
        self.msave_btn.clicked.connect(self.do_save_report)
        self.mclear_btn.clicked.connect(self.do_clear_measurement)
        self.mxml_load_btn.clicked.connect(lambda: self.do_load_motor_xml())
        self.mxml_save_btn.clicked.connect(lambda: self.do_save_motor_xml())
        gl.addWidget(self.mapply_btn, 0, 0, 1, 2)
        gl.addWidget(self.msave_btn, 1, 0)
        gl.addWidget(self.mclear_btn, 1, 1)
        gl.addWidget(self.mxml_load_btn, 2, 0)
        gl.addWidget(self.mxml_save_btn, 2, 1)''')

rep('''    def do_save_report(self):''', '''    # ---- motorBench motor files ----------------------------------------------------------------
    def do_load_motor_xml(self, path: Optional[str] = None):
        if path is None:
            start = getattr(self, "motor_xml_dir", None) or os.path.normpath(os.path.join(HERE, "..", "motors"))
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load motorBench motor file", start, "motorBench motor (*.xml)")
            if not path:
                return
        try:
            mx = motor_xml.load_motor_xml(path)
        except Exception as exc:                                       # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "motorBench motor file", f"{path}:\\n{exc}")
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
                        f"{mx.lq * 1e6:.4g} uH, flux {mx.flux_e * 1e3:.4g} mV*s, J {mx.j:.3g} kg*m^2; motor data set from the "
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
            mx.mfr_info = f"measured with the PI tuner (MCLV-48V-300W) on {datetime.date.today():%Y-%m-%d}"
        return mx

    def do_save_motor_xml(self, path: Optional[str] = None, handle: Optional[str] = None):
        m = self.meas
        if not any(math.isfinite(v) for v in (m.r_phase, m.ld, m.lq, m.flux_e)):
            QtWidgets.QMessageBox.information(self, "motorBench motor file", "no motor parameters yet: measure the motor or load a file")
            return
        src = getattr(self, "motor_xml", None)
        if handle is None:
            handle, ok = QtWidgets.QInputDialog.getText(self, "motorBench motor file", "Motor name (handle in motorBench):",
                                                        text=src.handle if src else "measured motor")
            if not ok or not handle.strip():
                return
        handle = handle.strip()
        if path is None:
            start = getattr(self, "motor_xml_dir", None) or os.path.join(HERE, "hw_out")
            os.makedirs(start, exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", handle)
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save motorBench motor file", os.path.join(start, safe + ".xml"),
                                                            "motorBench motor (*.xml)")
            if not path:
                return
        mx = self.motor_xml_from_measurement(handle)
        try:
            motor_xml.save_motor_xml(path, mx)
        except Exception as exc:                                       # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, "motorBench motor file", f"{path}:\\n{exc}")
            return
        self.motor_xml_dir = os.path.dirname(path)
        missing = [n for n, v in (("Rs", mx.rs), ("Ld", mx.ld), ("Lq", mx.lq), ("Ke", mx.ke), ("J", mx.j), ("B", mx.b), ("Tf", mx.tf))
                   if not math.isfinite(v)]
        self.append_log(f"motorBench motor file written: {path}" + (f" (not measured, left out: {', '.join(missing)})" if missing else ""))
        if m.friction is not None and getattr(m.friction, "c2", 0.0) > 0:
            self.append_log("   note: the fan / propeller load term has no field in the motorBench format; only Tf and B are written")

    def do_save_report(self):''')
rep('''    def do_clear_measurement(self):
        self._show_measurement(MotorMeasurement(pole_pairs=self.pp.value()))''', '''    def do_clear_measurement(self):
        self.motor_xml = None
        self._show_measurement(MotorMeasurement(pole_pairs=self.pp.value()))''')
open(p, "w", encoding="utf-8").write(s)
print("ok")
