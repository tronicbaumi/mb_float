"""patch: GUI integration of the wide-range measurement"""
p = "pi_tuner_gui.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


# ---- motor data: optional Kv, rated speed = highest test speed
rep("""        self.pp = QtWidgets.QSpinBox()
        self.pp.setRange(1, 50)
        self.pp.setValue(4)
        self.pp.setFixedWidth(122)
        f.addWidget(QtWidgets.QLabel("Rated voltage (DC)"), 0, 0)""", """        self.pp = QtWidgets.QSpinBox()
        self.pp.setRange(1, 50)
        self.pp.setValue(4)
        self.pp.setFixedWidth(122)
        self.kv = spin(0, 20000, 0, 0, 10, " rpm/V")
        self.kv.setSpecialValueText("unknown")
        self.kv.setToolTip("optional nameplate Kv: only used to check the pole pairs against the measured back-EMF constant")
        self.n_rated.setToolTip("rated speed = the highest speed the measurement and the tuning run the motor at "
                                "(also limited by the bus voltage and 1 kHz electrical)")
        f.addWidget(QtWidgets.QLabel("Rated voltage (DC)"), 0, 0)""")
rep("""        f.addWidget(QtWidgets.QLabel("Pole pairs"), 1, 2)
        f.addWidget(self.pp, 1, 3)
        self.derived_label = QtWidgets.QLabel()
        self.derived_label.setWordWrap(True)
        self.derived_label.setStyleSheet("color:#9ab;font-size:11px")
        f.addWidget(self.derived_label, 2, 0, 1, 4)""", """        f.addWidget(QtWidgets.QLabel("Pole pairs"), 1, 2)
        f.addWidget(self.pp, 1, 3)
        f.addWidget(QtWidgets.QLabel("Kv (optional)"), 2, 0)
        f.addWidget(self.kv, 2, 1)
        self.derived_label = QtWidgets.QLabel()
        self.derived_label.setWordWrap(True)
        self.derived_label.setStyleSheet("color:#9ab;font-size:11px")
        f.addWidget(self.derived_label, 3, 0, 1, 4)""")
rep("""    def motor(self) -> MotorParams:
        return MotorParams(self.v_rated.value(), self.i_rated.value(), self.n_rated.value(), self.pp.value())""",
    """    def motor(self) -> MotorParams:
        return MotorParams(self.v_rated.value(), self.i_rated.value(), self.n_rated.value(), self.pp.value(), self.kv.value())""")
rep("""        return dict(v=self.v_rated.value(), i=self.i_rated.value(), n=self.n_rated.value(), pp=self.pp.value(),""",
    """        return dict(v=self.v_rated.value(), i=self.i_rated.value(), n=self.n_rated.value(), pp=self.pp.value(), kv=self.kv.value(),""")
rep("""        for key, w in (("v", self.v_rated), ("i", self.i_rated), ("n", self.n_rated), ("bw", self.bw_spin),""",
    """        for key, w in (("v", self.v_rated), ("i", self.i_rated), ("n", self.n_rated), ("kv", self.kv), ("bw", self.bw_spin),""")

# ---- identification tab
rep("""        info = QtWidgets.QLabel(
            "Measures the motor with the board itself. R and L: rotor locked on the d axis, current steps. BEMF constant: "
            "back-EMF amplitude and its independently measured rotation rate. Friction and damping: steady unloaded iq "
            "against speed. Inertia: torque gain from speed steps. Phase-to-phase = 2 x line-to-neutral (wye winding assumed).")""",
    """        info = QtWidgets.QLabel(
            "Measures the motor with the board itself - nothing but pole pairs and rated current has to be known. R and L: "
            "rotor locked, current loops start with gains that are stable for any winding. BEMF constant: rotor dragged by a "
            "rotating current, then zero current: the voltage is the back-EMF. Then the firmware is set up for the measured "
            "motor (estimator, startup, speed range) and inertia (speed steps), friction (steady iq) and cogging are measured "
            "sensorless. Phase-to-phase = 2 x line-to-neutral (wye winding assumed).")""")
rep("""        self.m_speeds = QtWidgets.QLineEdit("1000, 1250, 1500, 1750, 2000")
        self.m_speeds.setToolTip("rpm (mechanical), 120 ... 2000; the first three are used for the BEMF constant")""",
    """        self.m_speeds = QtWidgets.QLineEdit("auto")
        self.m_speeds.setToolTip("'auto': chosen from the measured motor (back-EMF 25 ... 55 % of the voltage limit, friction at "
                                 "20 ... 80 % of the speed range), or a list of rpm (mechanical); the first three are used "
                                 "for the BEMF constant")""")
rep("""        self.m_cog_rpm = QtWidgets.QDoubleSpinBox()
        self.m_cog_rpm.setRange(120, 1500)
        self.m_cog_rpm.setValue(300)""", """        self.m_cog_rpm = QtWidgets.QDoubleSpinBox()
        self.m_cog_rpm.setRange(0, 30000)
        self.m_cog_rpm.setSpecialValueText("auto")
        self.m_cog_rpm.setValue(0)""")
rep("""        self.mall_btn = QtWidgets.QPushButton("Measure all (about 3 minutes)")""", """        self.mall_btn = QtWidgets.QPushButton("Measure all (about 2 minutes)")""")
rep("""        elif ax == "e":
            cap = res.capture
            self.plot_m1.setTitle("estimated back-EMF (BEMF constant measurement)")""", """        elif ax == "b" and res.capture is not None:
            cap = res.capture
            q = res.points[-1] if res.points else None
            self.plot_m1.setTitle("back-EMF with zero current after the I-f drag" +
                                  (f" ({q.w_true:.0f} rad/s el, {q.flux * 1e3:.4f} mV*s)" if q is not None and q.sync else ""))
            self.plot_m1.setLabel("left", "Voltage", "V")
            self.curve_m1a.setData(cap.t * 1e3, cap.data[FW.ES_A])
            self.curve_m1b.setData(cap.t * 1e3, cap.data[FW.ES_B])
        elif ax == "e":
            cap = res.capture
            self.plot_m1.setTitle("estimated back-EMF (BEMF constant measurement)")""")
rep("""    def ident_speeds(self):
        try:
            v = [float(x) for x in self.m_speeds.text().replace(";", ",").split(",") if x.strip()]
        except ValueError:
            raise TunerAbort("speed list: numbers separated by commas, please")
        if len(v) < 3 or any(not (120.0 <= x <= 2000.0) for x in v):
            raise TunerAbort("speed list: at least three speeds between 120 and 2000 rpm")
        return tuple(sorted(v))""", """    def ident_speeds(self):
        \"\"\"None = automatic (from the measured motor), else the speed list [rpm]\"\"\"
        txt = self.m_speeds.text().strip().lower()
        if txt in ("", "auto"):
            return None
        try:
            v = [float(x) for x in txt.replace(";", ",").split(",") if x.strip()]
        except ValueError:
            raise TunerAbort("speed list: 'auto' or numbers separated by commas, please")
        if len(v) < 3 or any(not (10.0 <= x <= 40000.0) for x in v):
            raise TunerAbort("speed list: 'auto' or at least three speeds between 10 and 40000 rpm")
        return tuple(sorted(v))""")
rep("""            rpms = self.ident_speeds() if any(s in steps for s in ("bemf", "friction", "inertia", "rl")) or steps == ("rl",) else (1000.0, 1250.0, 1500.0)""",
    """            rpms = self.ident_speeds()""")
rep("""        def done(res):
            self._show_measurement(res)
            self.append_log("motor identification finished")
        cog_rpm, cog_t = self.m_cog_rpm.value(), self.m_cog_time.value()""", """        def done(res):
            self._show_measurement(res)
            if res.config:
                self.motor_cfg = dict(res.config)
            self.append_log("motor identification finished")
            self._refresh_after_measurement()
        cog_rpm, cog_t = (self.m_cog_rpm.value() or None), self.m_cog_time.value()""")
rep("""        prev = m.cogging
        rpm, tm = self.m_cog_rpm.value(), self.m_cog_time.value()""", """        prev = m.cogging
        rpm, tm = (self.m_cog_rpm.value() or None), self.m_cog_time.value()""")

# ---- firmware source and export: measured motor configuration
rep("""        c = self.meas.cogging
        if c is not None and c.coef is not None:
            out.append(("MCF_COG_TABLE", f"cogging compensation table, {c.pp_nm * 1e3:.2f} mNm pp at {c.speed_rpm:.0f} rpm [A]", c.table()))
        return out""", """        c = self.meas.cogging
        if c is not None and c.coef is not None:
            out.append(("MCF_COG_TABLE", f"cogging compensation table, {c.pp_nm * 1e3:.2f} mNm pp at {c.speed_rpm:.0f} rpm [A]", c.table()))
        cfg = getattr(self, "motor_cfg", None) or {}
        if not cfg:
            out.append(("MCF_POLE_PAIRS", "motor: pole pairs", float(pp)))
        for name, val in fw_source.motor_config_updates(cfg).items():
            desc = next(d for k, (n, _, d) in fw_source.MOT_MACROS.items() if n == name)
            out.append((name, f"motor (measured setup): {desc}", val))
        return out""")
rep("""            def work():
                g, gw = t.read_gains(), t.read_speed_gains()
                ep = t.read_est_params() if t.has_est_params() else None
                return g, gw, ep

            def done(res):
                g, gw, ep = res""", """            def work():
                g, gw = t.read_gains(), t.read_speed_gains()
                ep = t.read_est_params() if t.has_est_params() else None
                return g, gw, ep, t.read_motor_config()

            def done(res):
                g, gw, ep, cfg = res
                if cfg:
                    self.motor_cfg = cfg""")
rep("""        c = m.cogging
        if c is not None and c.coef is not None:
            h, a = c.dominant()
            rows.append(("Cogging compensation table (12 harmonics)", f"{c.pp_nm * 1e3:.2f} mNm pp", "A pairs", f"measured at {c.speed_rpm:.0f} rpm, "
                         f"dominant harmonic {h}", "MCF_COG_TABLE", c.table()))
        return rows""", """        c = m.cogging
        if c is not None and c.coef is not None:
            h, a = c.dominant()
            rows.append(("Cogging compensation table (12 harmonics)", f"{c.pp_nm * 1e3:.2f} mNm pp", "A pairs", f"measured at {c.speed_rpm:.0f} rpm, "
                         f"dominant harmonic {h}", "MCF_COG_TABLE", c.table()))
        cfg = getattr(self, "motor_cfg", None) or {}
        for k, val in cfg.items():
            if k in fw_source.MOT_MACROS and k != "polePairs":
                name, fac, desc = fw_source.MOT_MACROS[k]
                rows.append((f"Setup: {desc}", f"{val:.5g}", "", "measured motor", name, val * fac))
        return rows""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
