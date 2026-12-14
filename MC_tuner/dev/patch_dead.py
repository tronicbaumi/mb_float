"""patch: per-phase dead-time model in the DC fit, the dynamic fits and the I-f torque correction"""
p = "mc_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


NEW_FIT = '''def _clip1(x):
    return np.clip(x, -1.0, 1.0)


def dead_ab(ia, ib, vph: float, k: float):
    """Dead-time / semiconductor voltage drop in alpha/beta for the alpha/beta currents (arrays or scalars).

    Per phase the drop is vph * clip(i_phase / k): it grows while the PWM current ripple still crosses zero and is
    constant above that.  Returns (dv_alpha, dv_beta); the voltage at the motor is v_command - dv."""
    ia = np.asarray(ia, float)
    ib = np.asarray(ib, float)
    i_a = ia
    i_b = -0.5 * ia + 0.8660254037844386 * ib
    i_c = -0.5 * ia - 0.8660254037844386 * ib
    da, db, dc = vph * _clip1(i_a / k), vph * _clip1(i_b / k), vph * _clip1(i_c / k)
    return (2.0 * da - db - dc) / 3.0, (db - dc) / math.sqrt(3.0)


def dead_d_curve(i, vph: float, k: float):
    """drop on the d axis of the locked-rotor test (current vector along phase A)"""
    i = np.asarray(i, float)
    return (2.0 / 3.0) * vph * (_clip1(i / k) + _clip1(i / (2.0 * k)))


def fit_r_dc(i: np.ndarray, v: np.ndarray) -> Tuple[float, float, float, float]:
    """Winding resistance from steady-state (current, voltage) pairs of a DC current ramp on the d axis.

        v = R*i + 2/3*Vph*[clip(i/k) + clip(i/(2k))] + c

    The dead-time / semiconductor drop acts per phase: Vph*clip(i_phase/k), linear while the PWM ripple still
    crosses zero, constant above (triangular ripple: a clipped line - a tanh tail biases R low).  With the current
    along phase A the other two phases carry half of it, hence the two knees k and 2k.  k depends on the ripple and
    is fitted (continuous least squares); above 2k the slope is R.
    Returns (R, rms residual [V], k [A], Vph [V]); R is nan if the fit is not usable.  k above about a quarter of the
    top current means the ramp did not reach the constant part of the drop (R uncertain).
    """
    from scipy.optimize import least_squares
    i = np.asarray(i, float)
    v = np.asarray(v, float)
    if len(i) < 4 or np.ptp(i) < 1e-3:
        return float("nan"), float("nan"), float("nan"), float("nan")
    top = float(np.max(np.abs(i)))
    lin = np.polyfit(i, v, 1)
    err_lin = float(np.sqrt(np.mean((np.polyval(lin, i) - v) ** 2)))
    up = np.abs(i) >= 0.45 * top
    r_up = float(np.polyfit(i[up], v[up], 1)[0]) if up.sum() >= 2 else float(lin[0])
    vs = max(float(np.max(np.abs(v))), 1e-6)
    best = None
    for k0 in np.geomspace(0.01 * top, 0.6 * top, 10):
        try:
            sol = least_squares(lambda th: th[0] * i + dead_d_curve(i, th[1], th[2]) + th[3] - v,
                                [max(r_up, 1e-4), 0.3 * vs, k0, 0.0],
                                bounds=([0.0, 0.0, 5e-4 * top, -0.2 * vs], [1e4, 10.0 * vs, 2.0 * top, 0.2 * vs]))
        except Exception:                                    # noqa: BLE001
            continue
        if best is None or sol.cost < best.cost:
            best = sol
    if best is None:
        return float(lin[0]), err_lin, 0.0, 0.0
    err = float(np.sqrt(2.0 * best.cost / len(i)))
    if err < 0.8 * err_lin and best.x[1] > 0:                  # the dead-time term clearly helps
        return float(best.x[0]), err, float(best.x[2]), float(best.x[1])
    return float(lin[0]), err_lin, 0.0, 0.0


'''

a = s.index("def fit_r_dc(i: np.ndarray, v: np.ndarray)")
b = s.index("def identify_rl(")
s = s[:a] + NEW_FIT + s[b:]

# identify_rl: known dead-time voltage
rep("""def identify_rl(dt: float, i: np.ndarray, v: np.ndarray, omega: Optional[np.ndarray] = None,
                r_fixed: Optional[float] = None, delay_s: float = 1.5 * TS,
                zero_band_a: float = 0.3) -> IdentResult:""", """def identify_rl(dt: float, i: np.ndarray, v: np.ndarray, omega: Optional[np.ndarray] = None,
                r_fixed: Optional[float] = None, delay_s: float = 1.5 * TS,
                zero_band_a: float = 0.3, v_dead: Optional[np.ndarray] = None) -> IdentResult:""")
rep("""    With r_fixed (R known from the other axis) only L is fitted.
    \"\"\"
    res = IdentResult(r_fixed=r_fixed is not None)""", """    With r_fixed (R known from the other axis) only L is fitted.  v_dead: dead-time voltage on this axis at every
    sample (known from the DC ramp) - it is subtracted and not fitted.
    \"\"\"
    res = IdentResult(r_fixed=r_fixed is not None)""")
rep("""    y = vm - (r_fixed * im if r_fixed is not None else 0.0)
    if mask.sum() < 20:""", """    y = vm - (r_fixed * im if r_fixed is not None else 0.0)
    if v_dead is not None:
        y = y - np.asarray(v_dead, float)
        crosses = False
    if mask.sum() < 20:""")
rep("""        if sc is not None:
            cc.append(np.tanh(im / sc))
            nn.append("dead")""", """        if sc is not None:
            cc.append(_clip1(im / sc))
            nn.append("dead")""")

# closed-loop simulation with a dead-time function
rep("""def _simulate_loop(sp: np.ndarray, factor: int, kp: float, ki: float, r: float, l: float, m_delay: float,
                   v0: float, i0: float, c_v: float, dead_v: float, vlim: float,
                   eb: Optional[np.ndarray] = None, dead_scale: float = 0.2) -> np.ndarray:""",
    """def _simulate_loop(sp: np.ndarray, factor: int, kp: float, ki: float, r: float, l: float, m_delay: float,
                   v0: float, i0: float, c_v: float, dead_v: float, vlim: float,
                   eb: Optional[np.ndarray] = None, dead_scale: float = 0.2,
                   dead_fn: Optional[Callable[[float], float]] = None) -> np.ndarray:""")
rep("""        sgn = math.tanh(x / dead_scale)           # dead-time voltage is smoothed by the PWM current ripple
        dist = 0.0 if eb is None else eb[k // factor]
        x = a * x + b * (v_eff - c_v - dead_v * sgn - dist)""", """        if dead_fn is not None:
            dv = dead_fn(x)
        else:                                     # dead-time voltage, linear while the PWM ripple crosses zero
            dv = dead_v * min(max(x / dead_scale, -1.0), 1.0)
        dist = 0.0 if eb is None else eb[k // factor]
        x = a * x + b * (v_eff - c_v - dv - dist)""")
rep("""                       weight_window_s: Optional[float] = None) -> IdentResult:""", """                       weight_window_s: Optional[float] = None,
                       dead_fn: Optional[Callable[[float], float]] = None) -> IdentResult:""")
rep("""        sgn0 = math.tanh(i0 / first.dead_scale)
        c_v = v0 - r * i0 - dead * sgn0                     # initial equilibrium
        eb = theta[3] * cum_i if fit_kb else None
        return _simulate_loop(sp, factor, kp, ki, r, l, m_delay, v0, i0, c_v, dead, vlim, eb, first.dead_scale)""",
    """        d0 = dead_fn(i0) if dead_fn is not None else dead * min(max(i0 / first.dead_scale, -1.0), 1.0)
        c_v = v0 - r * i0 - d0                              # initial equilibrium
        eb = theta[3] * cum_i if fit_kb else None
        return _simulate_loop(sp, factor, kp, ki, r, l, m_delay, v0, i0, c_v, dead, vlim, eb, first.dead_scale, dead_fn)""")

# tuner: use the DC-ramp dead-time model in the locked-rotor fits
rep("""        omega = None if self._stationary(axis) else cap.data.get(FW.OMEGA)
        r_fix = self.r_lock if self.r_lock else (None if d else self.r_known)
        res.ident = identify_rl(cap.dt, cap.data[meas], cap.data[volt], omega, r_fixed=r_fix, delay_s=self.loop_delay_s)""",
    """        omega = None if self._stationary(axis) else cap.data.get(FW.OMEGA)
        r_fix = self.r_lock if self.r_lock else (None if d else self.r_known)
        v_dead, dead_fn = None, None
        if self._stationary(axis) and self.dead_v > 0 and self.dead_knee > 0 and r_fix:
            # dead-time drop known from the DC ramp: subtract it (rotor locked, current vector along phase A)
            vph, kk = self.dead_v, self.dead_knee
            if d:
                v_dead = dead_d_curve(cap.data[meas], vph, kk)

                def dead_fn(x, vph=vph, kk=kk):
                    return (2.0 / 3.0) * vph * (min(max(x / kk, -1.0), 1.0) + min(max(x / (2 * kk), -1.0), 1.0))
            else:
                bias = float(self.be.read(FW.IREF_D))
                v_dead = dead_ab(np.full(len(cap.data[meas]), bias), cap.data[meas], vph, kk)[1]

                def dead_fn(x, vph=vph, kk=kk, bias=bias):
                    ib, ic = -0.5 * bias + 0.8660254 * x, -0.5 * bias - 0.8660254 * x
                    return vph * (min(max(ib / kk, -1.0), 1.0) - min(max(ic / kk, -1.0), 1.0)) / 1.7320508
        res.ident = identify_rl(cap.dt, cap.data[meas], cap.data[volt], omega, r_fixed=r_fix, delay_s=self.loop_delay_s,
                                v_dead=v_dead)""")
rep("""                                           weight_window_s=None if self._stationary(axis) else 2.0e-3)""",
    """                                           weight_window_s=None if self._stationary(axis) else 2.0e-3, dead_fn=dead_fn)""")
# the dead-time attributes must exist on every Tuner (not only on MotorIdTuner)
rep("""        self.dead_v: float = 0.0                 # dead-time voltage drop [V] (DC ramp) ...
        self.dead_knee: float = 0.0              # ... reached above this current [A]""",
    """        self.dead_v: float = 0.0                 # dead-time voltage drop per phase [V] (DC ramp) ...
        self.dead_knee: float = 0.0              # ... linear below this phase current [A]""")
# DC ramp bookkeeping
rep("""        self.dead_v, self.dead_knee = float(vdt), float(sc)
        self.log(f"[M] DC resistance ramp 0 - {top:.2f} A: R = {r:.4f} ohm (dead-time drop {vdt * 1e3:.0f} mV above {sc:.2f} A, "
                 f"residual {err * 1e3:.1f} mV)")
        if sc > 0.55 * top:""", """        self.dead_v, self.dead_knee = float(vdt), float(sc)
        self.log(f"[M] DC resistance ramp 0 - {top:.2f} A: R = {r:.4f} ohm (dead-time drop {vdt * 1e3:.0f} mV per phase, "
                 f"linear below {sc:.2f} A; residual {err * 1e3:.1f} mV)")
        if sc > 0.3 * top:""")
# I-f torque capture correction with the per-phase model
rep("""        ia, ib = d[FW.IAB_A], d[FW.IAB_B]
        im = np.maximum(np.hypot(ia, ib), 1e-6)
        # the firmware's back-EMF has no dead-time model: the drop lies along the current and would tilt e at low speed
        vdt = self.dead_v * np.minimum(im / max(self.dead_knee, 1e-3), 1.0)
        ea, eb = d[FW.ES_A] - vdt * ia / im, d[FW.ES_B] - vdt * ib / im""", """        ia, ib = d[FW.IAB_A], d[FW.IAB_B]
        # the firmware back-EMF has no dead-time model: the drop lies along the current and would tilt e at low speed
        if self.dead_v > 0 and self.dead_knee > 0:
            dva, dvb = dead_ab(ia, ib, self.dead_v, self.dead_knee)
        else:
            dva = dvb = 0.0
        ea, eb = d[FW.ES_A] - dva, d[FW.ES_B] - dvb""")
rep("""        drop = r * i_start + self.dead_v""", """        drop = r * i_start + 4.0 / 3.0 * self.dead_v""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
