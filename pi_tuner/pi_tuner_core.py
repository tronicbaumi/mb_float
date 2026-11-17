"""
pi_tuner_core.py -- engine for automated Id / Iq PI current-controller tuning
of the floating-point MCAF firmware (mb_float.X) over pyX2Cscope.

Everything physical is in SI units (A, V, ohm, H, s, rad/s, rpm for mechanical speed).

Method
------
1. A square-wave *current perturbation* is injected by the firmware test harness
   (mcf.test.sqwave.*) on top of the current reference.  The scope is triggered on the
   sign flip of the square wave, so every capture is aligned to a current step.
2. From the captured reference, measured current and the PI output voltage
      * the closed-loop step response is evaluated (rise time, overshoot, settling, error)
      * R and L of the winding are identified:   v = R*i + L*di/dt (+ back-EMF terms)
3. Gains follow from pole-zero cancellation:      Kp = 2*pi*BW*L,   Ki = 2*pi*BW*R
   and are refined iteratively until overshoot / rise-time targets are met.

d axis : rotor held still (commutation override, 0 rad/s) by a d-axis bias current.
q axis : default "locked": rotor held on the d axis by the bias current and iq is pulsed with a small
         amplitude and a short half period, so the rotor hardly moves (no estimator, no speed loop, no
         speed-induced back-EMF).  Option "spinning": motor runs at low speed in closed loop.
"""
from __future__ import annotations

import math
import time
import warnings
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

MCF_RPM_TO_RADS = 2.0 * math.pi / 60.0   # rpm -> rad/s
MCF_FLUX_E = 0.037129 / 4.0               # V*s/rad electrical (ACT57BLF02, mcf_config.h)
ISR_HZ = 20_000.0            # firmware control / X2Cscope sampling rate
TS = 1.0 / ISR_HZ


# ---------------------------------------------------------------------------
# firmware symbols
# ---------------------------------------------------------------------------
class FW:
    GUARD = "mcf.systest.guard.key"
    OP_MODE = "mcf.test.operatingMode"
    OVERRIDES = "mcf.test.overrides"
    OVR_OMEGA = "mcf.test.overrideOmega"
    SQ_VALUE = "mcf.test.sqwave.value"
    SQ_HALF = "mcf.test.sqwave.halfperiod"
    SQ_COUNT = "mcf.test.sqwave.count"
    SQ_ID = "mcf.test.sqwave.idq.d"
    SQ_IQ = "mcf.test.sqwave.idq.q"
    IREF_D = "mcf.ctl.idqRef.d"
    IREF_Q = "mcf.ctl.idqRef.q"
    ICMD_D = "mcf.ctl.idqCmd.d"
    ICMD_Q = "mcf.ctl.idqCmd.q"
    I_D = "mcf.meas.idq.d"
    I_Q = "mcf.meas.idq.q"
    V_D = "mcf.ctl.vdq.d"
    V_Q = "mcf.ctl.vdq.q"
    OMEGA = "mcf.est.omega"
    RPM = "mcf.ctl.rpmEst"
    KP_D = "mcf.ctl.piD.kp"
    KI_D = "mcf.ctl.piD.ki"
    KP_Q = "mcf.ctl.piQ.kp"
    KI_Q = "mcf.ctl.piQ.ki"
    STATE = "mcf.sys.state"
    FAULTS = "mcf.sys.faults"
    VDC = "mcf.meas.vdc"
    IMAG = "mcf.meas.iMag"
    REMOTE = "mcf.cmd.remote"
    RUN = "mcf.cmd.runRemote"
    SPEED = "mcf.cmd.speedRefRpmRemote"
    CLEAR = "mcf.cmd.clearFault"
    OMEGA_CMD = "mcf.ctl.omegaCmd"          # slew-limited speed reference seen by the speed PI [rad/s el]
    SQ_VEL = "mcf.test.sqwave.velocity"      # speed perturbation amplitude [rad/s el]
    KP_W = "mcf.ctl.piW.kp"                  # speed PI, A per (rad/s el)
    KI_W = "mcf.ctl.piW.ki"                  # speed PI, A per (rad/s el) per s
    EP_MAGIC = "mcf.estPar.magic"            # 0xE57A when the firmware has run-time estimator parameters
    EP_RS = "mcf.estPar.rs"                  # ohm
    EP_L0 = "mcf.estPar.l0"                  # H
    EP_FLUX = "mcf.estPar.flux"              # V*s/rad electrical (back-EMF constant)
    EP_KESDQ = "mcf.estPar.kEsdq"            # rad/s  e_dq low-pass pole
    EP_KVEL = "mcf.estPar.kVel"              # rad/s  speed low-pass pole
    ES_A = "mcf.est.es.alpha"                # estimated back-EMF, alpha [V]
    ES_B = "mcf.est.es.beta"                 # estimated back-EMF, beta [V]
    ESF_D = "mcf.est.esdqF.d"                # filtered PLL error signal (d) [V]
    ESF_Q = "mcf.est.esdqF.q"
    IAB_A = "mcf.meas.iab.alpha"             # measured alpha/beta currents [A]
    IAB_B = "mcf.meas.iab.beta"
    COG_MAGIC = "mcf.cog.magic"              # 0xC06A when the firmware has the cogging compensation block
    COG_ACC = "mcf.cog.acc"                  # 1 = accumulate the demodulated speed ripple
    COG_GAIN = "mcf.cog.gain"                # compensation gain 0 ... 1
    COG_MINRPM = "mcf.cog.minRpm"
    COG_N = "mcf.cog.accN"                   # samples accumulated
    COG_FF = "mcf.cog.ff"                    # feedforward torque current [A]

    @staticmethod
    def cog_a(h: int) -> str: return f"mcf.cog.a{h}"
    @staticmethod
    def cog_b(h: int) -> str: return f"mcf.cog.b{h}"
    @staticmethod
    def cog_rc(h: int) -> str: return f"mcf.cog.rc{h}"
    @staticmethod
    def cog_rs(h: int) -> str: return f"mcf.cog.rs{h}"


class State:
    INIT, STOPPED, STARTING, RUNNING, STOPPING, FAULT, TEST_DISABLE, TEST_RESTART, TEST_ENABLE = range(9)

    NAMES = ["INIT", "STOPPED", "STARTING", "RUNNING", "STOPPING", "FAULT",
             "TEST_DISABLE", "TEST_RESTART", "TEST_ENABLE"]

    @classmethod
    def name(cls, v: int) -> str:
        return cls.NAMES[v] if 0 <= v < len(cls.NAMES) else f"?{v}"


# MCF_FLT_* bits from mcf/mcf.h
FAULT_BITS = [
    (0x0001, "overcurrent"),
    (0x0002, "overvoltage"),
    (0x0004, "undervoltage"),
    (0x0008, "hardware fault (comparator / PWM fault input)"),
    (0x0010, "current offset calibration out of range"),
    (0x0020, "stall"),
    (0x0040, "overspeed"),
]


def fault_text(flags: int) -> str:
    names = [n for b, n in FAULT_BITS if flags & b]
    unknown = flags & ~sum(b for b, _ in FAULT_BITS)
    if unknown:
        names.append(f"unknown 0x{unknown:04X}")
    return ", ".join(names) if names else "none"


GUARD_KEY = 0xD1A6
COAST_TIMEOUT_S = 40.0       # firmware coasts (never brakes) up to 30 s + 0.7 s before STOPPED
OM_NORMAL, OM_FORCE_CURRENT = 3, 2
OVR_COMMUTATION = 2


# ---------------------------------------------------------------------------
# safety: what this tool is allowed to write, and what aborts a test
# ---------------------------------------------------------------------------
@dataclass
class SafetyLimits:
    """Write ranges and watch limits enforced by the tool itself (not by the firmware)."""
    write: Dict[str, Tuple[float, float]] = field(default_factory=lambda: {
        FW.GUARD: (0, GUARD_KEY),
        FW.OP_MODE: (0, 3),
        FW.OVERRIDES: (0, 255),
        FW.OVR_OMEGA: (-200.0, 200.0),
        FW.SQ_VALUE: (-1, 1),
        FW.SQ_HALF: (0, 200_000),
        FW.SQ_COUNT: (0, 0),                  # only ever reset to 0
        FW.SQ_ID: (-2.0, 2.0),
        FW.SQ_IQ: (-2.0, 2.0),
        FW.IREF_D: (-3.0, 3.0),
        FW.IREF_Q: (-2.0, 2.0),
        FW.REMOTE: (0, 1),
        FW.RUN: (0, 1),
        FW.SPEED: (-2000.0, 2000.0),
        FW.CLEAR: (0, 1),
        FW.SQ_VEL: (-100.0, 100.0),                          # rad/s electrical
        FW.KP_W: (0.0, 0.5), FW.KI_W: (0.0, 100.0),           # speed PI
        FW.EP_RS: (0.05, 2.0), FW.EP_L0: (2e-5, 1e-3), FW.EP_FLUX: (0.002, 0.03),   # estimator model
        FW.EP_KESDQ: (100.0, 3000.0), FW.EP_KVEL: (50.0, 2000.0),                  # estimator filters [rad/s]
        FW.KP_D: (0.0, 2.0), FW.KP_Q: (0.0, 2.0),            # V/A
        FW.KI_D: (0.0, 20000.0), FW.KI_Q: (0.0, 20000.0),    # V/A/s
    })
    imag_abort_a: float = 9.0          # |idq| above this aborts the test
    vdc_min: float = 8.0           # firmware: supply 9 ... 52 V, undervoltage 8 V
    vdc_max: float = 55.0          # firmware: regen limit <= 54 V, overvoltage 56 V
    rpm_abort: float = 2400.0
    max_perturb_a: float = 2.0
    max_bias_a: float = 3.0
    max_test_rpm: float = 1500.0
    cog_coef_max_a: float = 1.0        # |a_h + j b_h| written to the cogging table [A]

    def __post_init__(self):
        c = self.write
        c.setdefault(FW.COG_ACC, (0, 1))
        c.setdefault(FW.COG_GAIN, (0.0, 1.5))
        c.setdefault(FW.COG_MINRPM, (50.0, 2000.0))
        for h in range(1, 13):
            for nm in (FW.cog_a(h), FW.cog_b(h)):
                c.setdefault(nm, (-self.cog_coef_max_a, self.cog_coef_max_a))
            for nm in (FW.cog_rc(h), FW.cog_rs(h)):
                c.setdefault(nm, (0, 0))              # only ever reset to 0
        c.setdefault(FW.COG_N, (0, 0))
    max_speed_perturb_el: float = 100.0   # rad/s electrical (= 240 rpm mechanical at 4 pole pairs)
    min_test_rpm: float = 120.0        # firmware minimum speed command (3 % of the nominal 4000 rpm)


class TunerAbort(Exception):
    """Raised when a safety limit trips or the user stops the run."""


# ---------------------------------------------------------------------------
# motor / test parameters
# ---------------------------------------------------------------------------
@dataclass
class MotorParams:
    rated_voltage: float = 24.0     # V   DC supply / nameplate voltage
    rated_current: float = 9.01     # A   (peak amplitude, as used by MCAF)
    rated_speed_rpm: float = 4000.0
    pole_pairs: int = 4


@dataclass
class TuneParams:
    bandwidth_hz: float = 400.0       # target closed-loop current-loop bandwidth
    overshoot_target_pct: float = 8.0
    amp_a: Optional[float] = None     # perturbation amplitude (auto if None)
    halfperiod_s: Optional[float] = None
    bias_a: Optional[float] = None    # d-axis alignment current for the stationary test
    test_rpm: Optional[float] = None  # speed for the q-axis test
    max_iterations: int = 4
    q_mode: str = "locked"            # "locked" (rotor held on the d axis) or "spinning"
    loop_delay_us: float = 75.0       # PI output -> measured current delay (1.5 control periods)


def nameplate_estimate(m: MotorParams) -> Tuple[float, float]:
    """Very rough R, L guess from nameplate data: R*I_rated ~ 10 % of the phase voltage, tau = 0.5 ms."""
    r = 0.10 * (m.rated_voltage / math.sqrt(3.0)) / max(m.rated_current, 1e-3)
    return r, r * 0.5e-3


def design_pi(r: float, l: float, bw_hz: float) -> Tuple[float, float]:
    """Pole-zero cancellation design for a first-order RL plant: Kp = wc*L, Ki = wc*R."""
    wc = 2.0 * math.pi * bw_hz
    return wc * l, wc * r


def suggest_perturbation(m: MotorParams, lim: SafetyLimits, axis: str, q_mode: str = "locked") -> dict:
    """Perturbation sizing that follows the motor data (all limited by SafetyLimits)."""
    locked_q = axis == "q" and q_mode == "locked"
    frac = 0.12 if axis == "d" else (0.06 if locked_q else 0.10)
    amp = min(max(frac * m.rated_current, 0.2 if locked_q else 0.3), lim.max_perturb_a)
    bias = min(max(0.25 * m.rated_current, 0.5), lim.max_bias_a)
    rpm = min(max(0.25 * m.rated_speed_rpm, lim.min_test_rpm), lim.max_test_rpm)
    return dict(amp_a=amp, bias_a=bias, test_rpm=rpm, halfperiod_s=2.5e-3 if locked_q else 4e-3)


# ---------------------------------------------------------------------------
# step-response analysis
# ---------------------------------------------------------------------------
@dataclass
class StepMetrics:
    ok: bool = False
    n_edges: int = 0
    step_a: float = 0.0
    delay_s: float = float("nan")
    rise_time_s: float = float("nan")      # 10 % -> 90 %
    overshoot_pct: float = float("nan")
    settling_time_s: float = float("nan")  # to within +-5 % of the step
    steady_error_pct: float = float("nan")
    message: str = ""


def _cumtrapz(y: np.ndarray, dt: float) -> np.ndarray:
    return np.concatenate(([0.0], np.cumsum(0.5 * (y[1:] + y[:-1]) * dt)))


def _first_crossing(y: np.ndarray, t: np.ndarray, level: float) -> float:
    idx = np.nonzero(y >= level)[0]
    if len(idx) == 0:
        return float("nan")
    k = idx[0]
    if k == 0:
        return float(t[0])
    y0, y1 = y[k - 1], y[k]
    f = 0.0 if y1 == y0 else (level - y0) / (y1 - y0)
    return float(t[k - 1] + f * (t[k] - t[k - 1]))


def find_edges(sp: np.ndarray) -> List[int]:
    """Indices where the setpoint square wave jumps."""
    sp = np.asarray(sp, float)
    span = sp.max() - sp.min()
    if len(sp) < 3 or span < 1e-3:
        return []
    ds = np.abs(np.diff(sp))
    edges = [int(i) + 1 for i in np.nonzero(ds > 0.5 * span)[0]]
    merged: List[int] = []
    for e in edges:
        if not merged or e - merged[-1] > 3:
            merged.append(e)
    return merged


def analyze_step(t: np.ndarray, setpoint: np.ndarray, measured: np.ndarray) -> StepMetrics:
    """Evaluate every step edge of the setpoint square wave and return the median metrics."""
    out = StepMetrics()
    sp = np.asarray(setpoint, float)
    ms = np.asarray(measured, float)
    if len(sp) < 20:
        out.message = "capture too short"
        return out
    span = sp.max() - sp.min()
    if span < 1e-3:
        out.message = "no step in the setpoint (perturbation not running?)"
        return out
    ds = np.abs(np.diff(sp))
    edges = [int(i) + 1 for i in np.nonzero(ds > 0.5 * span)[0]]
    # merge edges closer than 3 samples
    merged: List[int] = []
    for e in edges:
        if not merged or e - merged[-1] > 3:
            merged.append(e)
    edges = merged
    rows = []
    for k, e in enumerate(edges):
        prev_e = edges[k - 1] if k > 0 else 0
        next_e = edges[k + 1] if k + 1 < len(edges) else len(sp)
        if e - prev_e < 12 or next_e - e < 12:
            continue
        lo_seg = ms[prev_e + int(0.75 * (e - prev_e)):e]
        hi_seg = ms[e + int(0.75 * (next_e - e)):next_e]
        if len(lo_seg) < 2 or len(hi_seg) < 2:
            continue
        m_lo, m_hi = float(np.mean(lo_seg)), float(np.mean(hi_seg))
        step = m_hi - m_lo
        sp_step = float(np.mean(sp[e + 2:next_e]) - np.mean(sp[prev_e:e - 1]))
        if abs(step) < 0.25 * span:
            continue
        seg_t = t[e - 1:next_e] - t[e]
        y = (ms[e - 1:next_e] - m_lo) / step
        t10 = _first_crossing(y, seg_t, 0.1)
        t90 = _first_crossing(y, seg_t, 0.9)
        overshoot = max(0.0, float(np.max(y)) - 1.0) * 100.0
        outside = np.nonzero(np.abs(y - 1.0) > 0.05)[0]
        settle = float(seg_t[outside[-1]]) if len(outside) else 0.0
        if len(outside) and outside[-1] >= len(y) - 2:
            settle = float("nan")          # never settled inside the capture
        err = (sp_step - step) / sp_step * 100.0 if abs(sp_step) > 1e-6 else float("nan")
        rows.append((abs(step), t10, t90 - t10, overshoot, settle, err))
    if not rows:
        out.message = "no usable step edge in the capture"
        return out
    a = np.array(rows, float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)       # all-NaN columns (e.g. never settled) are legitimate
        med = np.nanmedian(a, axis=0)
    out.ok = True
    out.n_edges = len(rows)
    out.step_a = float(med[0])
    out.delay_s = float(med[1])
    out.rise_time_s = float(med[2])
    out.overshoot_pct = float(med[3])
    out.settling_time_s = float(med[4])
    out.steady_error_pct = float(med[5])
    return out


# ---------------------------------------------------------------------------
# R / L identification
# ---------------------------------------------------------------------------
@dataclass
class IdentResult:
    ok: bool = False
    r: float = float("nan")
    l: float = float("nan")
    lam: float = float("nan")      # back-EMF coefficient [V/(rad/s)] (q axis only)
    delay_s: float = float("nan")  # voltage-to-current delay found by the fit
    dead_v: float = float("nan")   # dead-time voltage amplitude (when the current crosses zero)
    dead_scale: float = 0.2        # current scale [A] over which the dead-time voltage saturates (PWM ripple)
    kb: float = float("nan")       # speed-induced back-EMF per integrated current [V/(A*s)] (q axis)
    rms_error: float = float("nan")
    r_fixed: bool = False
    message: str = ""


def fit_r_dc(i: np.ndarray, v: np.ndarray) -> Tuple[float, float, float]:
    """Winding resistance from steady-state (current, voltage) pairs of a DC current ramp.

        v = R*i + Vdt*tanh(i/s)

    The dead-time / semiconductor drop Vdt is nearly constant at large current, so the slope over a wide current
    range gives R.  With a low-inductance motor the PWM ripple is large and the drop only saturates at several
    amperes, a plain slope would read too high: the width s is searched like in identify_rl.
    Returns (R, rms residual [V], s) ; R is nan if the fit is not usable.
    """
    i = np.asarray(i, float)
    v = np.asarray(v, float)
    if len(i) < 4 or np.ptp(i) < 0.2:
        return float("nan"), float("nan"), float("nan")
    best = None
    for sc in (None, *np.geomspace(0.05, 8.0, 18)):
        cols = [i] + ([np.tanh(i / sc)] if sc else [])
        X = np.vstack(cols).T
        coef, *_ = np.linalg.lstsq(X, v, rcond=None)
        err = float(np.sqrt(np.mean((v - X @ coef) ** 2)))
        if sc and coef[1] < 0:                    # a dead-time drop always opposes the current
            continue
        if best is None or err < best[0] * 0.7:    # simpler model unless the extra term clearly helps
            best = (err, sc, float(coef[0]))
    err, sc, r = best
    return r, err, (sc or 0.0)


def identify_rl(dt: float, i: np.ndarray, v: np.ndarray, omega: Optional[np.ndarray] = None,
                r_fixed: Optional[float] = None, delay_s: float = 1.5 * TS,
                zero_band_a: float = 0.3) -> IdentResult:
    """Point-wise least-squares fit of the winding model

        v(t - Td) = R*i + L*di/dt + c [+ lam*omega] [+ Vdt*sign(i)]

    * Td   : delay from PI output to the measured current (default 1.5 control periods)
    * c    : constant voltage (back-EMF, alignment offsets)
    * lam  : back-EMF coefficient, only fitted when the speed changes during the capture
    * Vdt  : dead-time / semiconductor voltage, only fitted when the current changes sign;
             samples with |i| < zero_band_a are excluded then (where the sign is undefined)

    With r_fixed (R known from the other axis) only L is fitted.
    """
    res = IdentResult(r_fixed=r_fixed is not None)
    i = np.asarray(i, float)
    v = np.asarray(v, float)
    om = None if omega is None else np.asarray(omega, float)
    n = len(i)
    if n < 40:
        res.message = "capture too short for identification"
        return res
    k = np.arange(n, dtype=float)
    vd = np.interp(k - delay_s / dt, k, v)
    # central difference: a one-sample difference would carry 4x the noise power into the regressor and bias L low
    didt = np.zeros(n)
    didt[1:-1] = (i[2:] - i[:-2]) / (2.0 * dt)
    vm, im, omm, m = vd, i, om, n
    mask = np.ones(n, bool)
    mask[0] = mask[-1] = False
    amp = 0.5 * (i.max() - i.min())
    crosses = (i.min() < -0.15 * amp) and (i.max() > 0.15 * amp)
    cols, names = [], []
    if r_fixed is None:
        cols.append(im)
        names.append("r")
    cols.append(didt)
    names.append("l")
    cols.append(np.ones(m))
    names.append("c")
    if omm is not None and np.ptp(om) > 1.0:
        cols.append(omm)
        names.append("lam")
    y = vm - (r_fixed * im if r_fixed is not None else 0.0)
    if mask.sum() < 20:
        res.message = "too few samples for identification"
        return res
    # The dead-time / semiconductor voltage is a smooth function of the current.  Its width is the PWM current
    # ripple, which grows as 1/L: with a low-inductance motor it spans several amperes and the term looks like
    # an extra resistance.  The width is therefore searched, not assumed.
    best = None
    for sc in ((0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4) if crosses else (None,)):
        cc, nn = list(cols), list(names)
        if sc is not None:
            cc.append(np.tanh(im / sc))
            nn.append("dead")
        X = np.vstack(cc).T[mask]
        coef, *_ = np.linalg.lstsq(X, y[mask], rcond=None)
        err = float(np.sqrt(np.mean((y[mask] - X @ coef) ** 2)))
        if best is None or err < best[0] * 0.98:          # prefer the narrower scale unless clearly worse
            best = (err, sc, dict(zip(nn, coef)))
    err, sc, c = best
    res.delay_s = delay_s
    res.r = float(r_fixed) if r_fixed is not None else float(c["r"])
    res.l = float(c["l"])
    res.lam = float(c.get("lam", float("nan")))
    res.dead_v = float(c.get("dead", float("nan")))
    res.dead_scale = float(sc) if sc is not None else 0.2
    res.rms_error = err
    res.ok = 0.002 <= res.r <= 50.0 and 1e-6 <= res.l <= 0.05
    if not res.ok:
        res.message = f"implausible result R={res.r:.3f} ohm, L={res.l * 1e6:.1f} uH"
    return res


def _simulate_loop(sp: np.ndarray, factor: int, kp: float, ki: float, r: float, l: float, m_delay: float,
                   v0: float, i0: float, c_v: float, dead_v: float, vlim: float,
                   eb: Optional[np.ndarray] = None, dead_scale: float = 0.2) -> np.ndarray:
    """Discrete closed loop at the control rate: PI (firmware form) -> delayed voltage -> RL plant.

    sp     : setpoint per captured sample (zero-order held between samples when factor > 1)
    c_v    : constant voltage in the plant (back-EMF, offsets) found from the initial equilibrium
    eb     : optional exogenous voltage per captured sample (speed-induced back-EMF, q axis)
    dead_v : dead-time voltage amplitude, applied as dead_v*sign(i)
    Returns the plant current at every captured sample.
    """
    n = len(sp) * factor
    a = math.exp(-r * TS / l)
    b = (1.0 - a) / r
    nd = int(math.floor(m_delay))
    fr = m_delay - nd
    hist = np.full(n + nd + 2, v0)
    x = i0
    integ = v0
    out = np.empty(n)
    for k in range(n):
        e = sp[k // factor] - x
        integ += ki * TS * e
        v = kp * e + integ
        if v > vlim:
            v = vlim
        elif v < -vlim:
            v = -vlim
        integ = min(max(integ, -vlim), vlim)
        out[k] = x
        hist[k + nd + 1] = v
        v_eff = (1.0 - fr) * hist[k + 1] + fr * hist[k]
        sgn = math.tanh(x / dead_scale)           # dead-time voltage is smoothed by the PWM current ripple
        dist = 0.0 if eb is None else eb[k // factor]
        x = a * x + b * (v_eff - c_v - dead_v * sgn - dist)
    return out[::factor]


def refine_closed_loop(dt: float, pre: int, sp: np.ndarray, ms: np.ndarray, vd: np.ndarray,
                       kp: float, ki: float, first: IdentResult, vlim: float,
                       fit_r: bool, fit_kb: bool = False, l_bounds_uh: Optional[Tuple[float, float]] = None,
                       weight_window_s: Optional[float] = None) -> IdentResult:
    """Refine L, delay (and R) by fitting a simulated closed loop to the captured current.

    The controller gains are known, so the shape of the step response fixes L and the delay
    independently of each other, which the open-form regression cannot do.
    """
    from scipy.optimize import least_squares

    factor = max(1, int(round(dt / TS)))
    sp = np.asarray(sp, float)
    ms = np.asarray(ms, float)
    vd = np.asarray(vd, float)
    n0 = max(pre - 3, 3)
    i0 = float(np.mean(ms[:n0]))
    v0 = float(np.mean(vd[:n0]))
    dead = first.dead_v if math.isfinite(first.dead_v) else 0.0
    lo, hi = max(3, n0), len(ms)

    cum_i = np.concatenate(([0.0], np.cumsum(0.5 * ((ms - ms.mean())[1:] + (ms - ms.mean())[:-1]) * dt)))

    def model(theta):
        l, m_delay = theta[0] * 1e-6, theta[1]
        r = theta[2] if fit_r else first.r
        sgn0 = math.tanh(i0 / first.dead_scale)
        c_v = v0 - r * i0 - dead * sgn0                     # initial equilibrium
        eb = theta[3] * cum_i if fit_kb else None
        return _simulate_loop(sp, factor, kp, ki, r, l, m_delay, v0, i0, c_v, dead, vlim, eb, first.dead_scale)

    wts = np.ones(len(ms))
    if weight_window_s:
        wts[:] = 0.3                        # late parts of a half period carry the speed-induced disturbance
        win = max(int(round(weight_window_s / dt)), 4)
        for e in find_edges(sp):
            wts[e:e + win] = 1.0

    def resid(theta):
        return ((model(theta) - ms) * wts)[lo:hi]

    x0 = [min(max(first.l * 1e6, 3.0), 2000.0), 0.5, first.r]
    lb = [1.0, 0.0, 0.5 * first.r]
    ub = [3000.0, 3.0, 2.0 * first.r]
    xs = [max(0.3 * x0[0], 2.0), 0.5, max(0.1 * first.r, 1e-3)]
    if l_bounds_uh:
        lb[0], ub[0] = l_bounds_uh
        x0[0] = min(max(x0[0], lb[0] * 1.05), ub[0] * 0.95)
    if fit_kb:
        x0.append(30.0)
        lb.append(0.0)
        ub.append(400.0)
        xs.append(30.0)
    try:
        sol = least_squares(resid, x0, bounds=(lb, ub), x_scale=xs, max_nfev=80)
    except Exception as exc:                                  # noqa: BLE001
        first.message = f"closed-loop fit failed: {exc}"
        return first
    rms = float(np.sqrt(np.mean(sol.fun ** 2)))
    span = float(np.ptp(ms))
    out = IdentResult(ok=True, dead_scale=first.dead_scale, r=float(sol.x[2]) if fit_r else first.r, l=float(sol.x[0] * 1e-6),
                      lam=first.lam, delay_s=(float(sol.x[1]) + 1.0) * TS, dead_v=first.dead_v,
                      kb=float(sol.x[3]) if fit_kb else float("nan"), rms_error=rms, r_fixed=not fit_r)
    out.message = f"closed-loop fit rms {rms * 1e3:.0f} mA ({rms / max(span, 1e-9) * 100:.1f} % of span)"
    at_bound = ((not l_bounds_uh) and (sol.x[0] <= lb[0] * 1.01 or sol.x[0] >= ub[0] * 0.99)) or sol.x[1] >= ub[1] - 0.01
    if l_bounds_uh and (sol.x[0] <= lb[0] * 1.01 or sol.x[0] >= ub[0] * 0.99):
        out.message += "  (Lq at the Ld-based plausibility bound)"
    if at_bound or rms > 0.15 * span or not (1e-6 <= out.l <= 0.05):
        first.message = (first.message + " | " if first.message else "") + "closed-loop refinement rejected: " + out.message
        return first
    return out


def predict_step(kp: float, ki: float, r: float, l: float, delay_s: float, step_a: float = 2.0,
                 vlim: float = 12.0) -> StepMetrics:
    """Step response of the designed loop on the identified plant (no disturbances)."""
    n = 400
    sp = np.concatenate((np.zeros(20), np.full(n - 20, step_a)))
    m_delay = max(delay_s / TS - 1.0, 0.0)
    y = _simulate_loop(sp, 1, kp, ki, r, l, m_delay, 0.0, 0.0, 0.0, 0.0, vlim)
    t = (np.arange(n) - 20) * TS
    out = StepMetrics(ok=True, n_edges=1, step_a=step_a)
    yn = y / step_a
    out.delay_s = _first_crossing(yn[19:], t[19:] - t[19], 0.1)
    out.rise_time_s = _first_crossing(yn[19:], t[19:] - t[19], 0.9) - out.delay_s
    out.overshoot_pct = max(0.0, float(yn.max()) - 1.0) * 100.0
    bad = np.nonzero(np.abs(yn[20:] - 1.0) > 0.05)[0]
    out.settling_time_s = float((bad[-1] + 1) * TS) if len(bad) else 0.0
    out.steady_error_pct = float((1.0 - yn[-1]) * 100.0)
    return out


# ---------------------------------------------------------------------------
# backends
# ---------------------------------------------------------------------------
@dataclass
class Capture:
    t: np.ndarray
    data: Dict[str, np.ndarray]
    dt: float
    factor: int
    pre_samples: int


class Backend:
    def connect(self): ...
    def disconnect(self): ...
    def read(self, name: str) -> float: ...
    def write(self, name: str, value: float): ...
    def capture(self, channels: List[str], trigger: str, level: float, rising: bool, factor: int,
                pre: int, timeout: float, start_cb: Optional[Callable[[], None]] = None,
                poll_cb: Optional[Callable[[], None]] = None) -> Capture: ...


class HardwareBackend(Backend):
    """pyX2Cscope connection to the board (serial)."""

    def __init__(self, port: str, elf_file: str, baud: int = 115200, limits: Optional[SafetyLimits] = None):
        self.port, self.elf, self.baud = port, elf_file, baud
        self.limits = limits or SafetyLimits()
        self.x2c = None
        self._vars: Dict[str, object] = {}

    def connect(self):
        from pyx2cscope.x2cscope import X2CScope
        self.x2c = X2CScope(port=self.port, baud_rate=self.baud, elf_file=self.elf)
        self._vars.clear()

    def disconnect(self):
        if self.x2c is not None:
            try:
                self.x2c.disconnect()
            finally:
                self.x2c = None

    def _var(self, name: str):
        v = self._vars.get(name)
        if v is None:
            v = self.x2c.get_variable(name)
            if v is None:
                raise KeyError(f"variable '{name}' not found in the ELF - is the harness firmware built/flashed?")
            self._vars[name] = v
        return v

    def read(self, name: str) -> float:
        return self._var(name).get_value()

    def write(self, name: str, value: float):
        rng = self.limits.write.get(name)
        if rng is None:
            raise TunerAbort(f"write to '{name}' is not allowed by the safety limits")
        lo, hi = rng
        if not (lo <= value <= hi):
            raise TunerAbort(f"{name}={value} outside the allowed range [{lo}, {hi}]")
        self._var(name).set_value(value)

    def capture(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        from pyx2cscope.x2cscope import TriggerConfig
        x = self.x2c
        x.clear_all_scope_channel()
        x.clear_trigger()
        names = list(dict.fromkeys(channels + ([trigger] if trigger else [])))
        for n in names:
            x.add_scope_channel(self._var(n))
        if trigger:
            trig = TriggerConfig(self._var(trigger))
            trig.trigger_level = level
            trig.trigger_delay = pre
            trig.trigger_edge = 1 if rising else 0
            trig.trigger_mode = 1
            x.set_scope_trigger(trig)
        x.set_sample_time(factor)
        x.request_scope_data()
        if start_cb:
            start_cb()
        t0 = time.time()
        while not x.is_scope_data_ready():
            if poll_cb:
                poll_cb()
            if time.time() - t0 > timeout:
                raise TimeoutError("scope trigger did not fire (is the perturbation running?)")
            time.sleep(0.03)
        raw = x.get_scope_channel_data()
        data = {k: np.asarray(raw[k], float) for k in raw}
        n = min(len(a) for a in data.values())
        data = {k: a[:n] for k, a in data.items()}
        dt = factor * TS
        t = (np.arange(n) - pre) * dt
        return Capture(t=t, data=data, dt=dt, factor=factor, pre_samples=pre)


# ---------------------------------------------------------------------------
# simulator (offline GUI / algorithm test): RL plant + firmware-like PI loop
# ---------------------------------------------------------------------------
class SimBackend(Backend):
    """Behaves like the harness firmware closely enough to exercise the whole tuner."""

    def __init__(self, r=0.241, ld=102e-6, lq=132.5e-6, lam=0.00928, pole_pairs=4, vdc=24.0, seed=1):
        self.R, self.Ld, self.Lq, self.lam, self.p = r, ld, lq, lam, pole_pairs
        self.vdc = vdc
        self.dead_v, self.dead_scale = 0.10, 0.05      # dead-time drop [V] and its current width [A]
        self.lam_true = lam * 1.06            # the back-EMF constant is 6 % above the firmware parameter
        self.J, self.B, self.TF = 3.0081e-5, 4.5887e-5, 0.012851     # kg*m^2, N*m*s/rad, N*m
        self.rng = np.random.default_rng(seed)
        self.v: Dict[str, float] = {
            FW.GUARD: 0, FW.OP_MODE: 3, FW.OVERRIDES: 0, FW.OVR_OMEGA: 0, FW.SQ_VALUE: 0, FW.SQ_HALF: 100,
            FW.SQ_COUNT: 0, FW.SQ_ID: 0, FW.SQ_IQ: 0, FW.IREF_D: 0, FW.IREF_Q: 0, FW.REMOTE: 0, FW.RUN: 0,
            FW.SPEED: 1000, FW.CLEAR: 0, FW.KP_D: 0.2535, FW.KI_D: 633.7, FW.KP_Q: 0.2535, FW.KI_Q: 633.7,
            FW.EP_MAGIC: 0xE57A, FW.EP_RS: 0.241, FW.EP_L0: 1.1725e-4, FW.EP_FLUX: 0.0092823, FW.EP_KESDQ: 731.8,
            FW.EP_KVEL: 456.5, FW.OMEGA_CMD: 0.0, FW.KP_W: 0.0141, FW.KI_W: 0.235, FW.SQ_VEL: 0.0,
            FW.STATE: State.STOPPED, FW.FAULTS: 0, FW.VDC: vdc, FW.IMAG: 0.0, FW.RPM: 0.0, FW.OMEGA: 0.0,
        }
        self.state = self.v
        self._cog_init()

    def connect(self): pass
    def disconnect(self): pass

    # ---- cogging block of the harness firmware (analytic: the accumulators of the real firmware are linear in the table) ----
    COG_TRUE = [(6, 0.006, 0.7), (12, 0.002, -0.4), (2, 0.001, 0.0)]       # (harmonic, N*m, phase of the torque)

    def _cog_init(self):
        self._cog_t0 = None
        self._cog_acc = None
        self.v.update({FW.COG_MAGIC: 0xC06A, FW.COG_ACC: 0, FW.COG_GAIN: 1.0, FW.COG_MINRPM: 120.0, FW.COG_N: 0.0, FW.COG_FF: 0.0})
        for h in range(1, 13):
            for nm in (FW.cog_a(h), FW.cog_b(h), FW.cog_rc(h), FW.cog_rs(h)):
                self.v[nm] = 0.0

    def _cog_model(self, rpm: float):
        """(disturbance demodulation rho0_h, plant g*_h) in electrical rad/s; rho = rho0 + g* (a + j b)"""
        kt = 1.5 * self.p * self.lam_true
        w = abs(rpm) * 2 * math.pi / 60 * self.p
        a_gain = self.p * kt / self.J
        rho0 = np.zeros(12, complex)
        gstar = np.zeros(12, complex)
        for h in range(1, 13):
            om = h * w
            gam = -math.pi / 2 - math.atan(om / 456.5) - math.atan(om / 731.8) - om * 1.5 * TS
            gstar[h - 1] = (a_gain / om) * np.exp(-1j * gam)
        for k, amp, ph in self.COG_TRUE:
            ctrue = (-amp / kt) * (math.sin(ph) + 1j * math.cos(ph))           # cancelling table (a + j b)
            rho0[k - 1] += -gstar[k - 1] * ctrue
        return rho0, gstar

    def _cog_finish(self):
        elapsed = max(time.time() - self._cog_t0, 1e-3)
        n = 2.0e4 * elapsed
        rpm = float(self.v[FW.SPEED])
        rho0, gstar = self._cog_model(rpm)
        c = np.array([self.v[FW.cog_a(h)] + 1j * self.v[FW.cog_b(h)] for h in range(1, 13)]) * float(self.v[FW.COG_GAIN])
        rho = rho0 + gstar * c
        sigma = 3.0 * math.sqrt(2.0 / n)                                         # 3 rad/s el speed noise, projected on one harmonic
        rho = rho + sigma * (self.rng.normal(size=12) + 1j * self.rng.normal(size=12))
        self._cog_acc = (n, rho)

    def read(self, name):
        if name in (FW.COG_N,) or name.startswith("mcf.cog.rc") or name.startswith("mcf.cog.rs"):
            if self._cog_acc is None:
                return 0.0
            n, rho = self._cog_acc
            if name == FW.COG_N:
                return n
            h = int(name[len("mcf.cog.rc"):])
            return 0.5 * n * (rho[h - 1].real if name.startswith("mcf.cog.rc") else rho[h - 1].imag)
        if name in (FW.I_D, FW.V_D) and name not in self.v:          # steady state of the d-axis current reference
            i = float(self.v[FW.IREF_D]) + self.rng.normal(0, 0.012)
            if name == FW.I_D:
                return i
            return self.R * i + self.dead_v * math.tanh(i / self.dead_scale) + self.rng.normal(0, 0.003)
        return self.v[name]

    def write(self, name, value):
        self.v[name] = value
        if name == FW.COG_ACC:
            if value:
                self._cog_t0, self._cog_acc = time.time(), None
            elif self._cog_t0 is not None and self._cog_acc is None:
                self._cog_finish()
            return
        guard = self.v[FW.GUARD] == GUARD_KEY
        if name == FW.OP_MODE and guard and value in (1, 2):
            self.v[FW.STATE] = State.TEST_ENABLE
        elif name == FW.OP_MODE and value == 3 and self.v[FW.STATE] in (State.TEST_ENABLE, State.TEST_DISABLE):
            self.v[FW.STATE] = State.STOPPED
            self.v[FW.IREF_D] = 0.0
        elif name == FW.RUN:
            self.v[FW.STATE] = State.RUNNING if value else State.STOPPED
            w = self.v[FW.SPEED] * 2 * math.pi / 60 * self.p if value else 0.0
            self.v[FW.OMEGA] = w
            self.v[FW.RPM] = self.v[FW.SPEED] if value else 0.0

    def _omega(self):
        if self.v[FW.STATE] == State.RUNNING:
            return self.v[FW.OMEGA]
        return 0.0

    def _capture_speed(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        """Velocity loop (1 kHz PI + slew limit) on a free-running rotor: J*dw/dt = Kt*iq - B*w - Tf."""
        if start_cb:
            start_cb()
        p = self.p
        kt = 1.5 * p * self.lam_true
        a_true = p * kt / self.J                     # (rad/s el)/s per A
        b_true = self.B / self.J
        dt = factor * TS
        n_buf = int(4900 // (4 * len(set(channels)) + 2))
        base = self.v[FW.SPEED] * 2 * math.pi / 60 * p
        amp = float(self.v[FW.SQ_VEL])
        kp, ki = self.v[FW.KP_W], self.v[FW.KI_W]
        half = max(int(self.v[FW.SQ_HALF]) // factor, 1)
        sq = int(self.v[FW.SQ_VALUE])
        cnt = 0
        x = base
        cmd = base
        c_fric = p * self.TF / self.J
        u0 = (c_fric + b_true * base) / a_true        # equilibrium iq
        integ = u0
        u_prev = u0
        slew = 8000.0 * dt
        rows = []
        total = n_buf + 400
        for k in range(total):
            if sq != 0:
                cnt += 1
                if cnt >= half:
                    sq, cnt = -sq, 0
            target = base + sq * amp
            cmd += max(-slew, min(slew, target - cmd))
            e = cmd - x
            integ += ki * dt * e
            u = max(-9.0, min(9.0, kp * e + integ))
            integ = max(-9.0, min(9.0, integ))
            if k >= total - n_buf:
                rows.append((cmd, x + self.rng.normal(0, 2.0), u, sq))
            x += dt * (a_true * u_prev - b_true * x - c_fric)       # one-sample current-loop delay
            u_prev = u
        arr = np.array(rows)
        get = {FW.OMEGA_CMD: arr[:, 0], FW.OMEGA: arr[:, 1], FW.IREF_Q: arr[:, 2], FW.SQ_VALUE: arr[:, 3]}
        data = {c: np.asarray(get[c], float) for c in set(channels + [trigger])}
        trg = data[trigger]
        idx = np.nonzero((trg[1:] > level) & (trg[:-1] <= level))[0]
        if len(idx):
            start = max(int(idx[0]) + 1 - pre, 0)
            for c in data:
                data[c] = np.concatenate([data[c][start:], np.full(start, data[c][-1])])
        tt = (np.arange(len(trg)) - pre) * dt
        return Capture(t=tt, data=data, dt=dt, factor=factor, pre_samples=pre)

    def _capture_est(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        """Synthetic estimator signals: back-EMF vector of a rotor whose flux is 6 % above the parameter,
        PLL angle error that grows with the filter bandwidth (noise) and with 1/bandwidth (lag)."""
        if start_cb:
            start_cb()
        p = self.p
        dt = factor * TS
        lam_true = 0.0092823 * 1.06
        flux = self.v[FW.EP_FLUX]
        s = 0.5 * (self.v[FW.EP_KESDQ] / 731.8 + self.v[FW.EP_KVEL] / 456.5)
        w_est0 = self.v[FW.SPEED] * 2 * math.pi / 60 * p
        amp = float(self.v[FW.SQ_VEL])
        n = int(4900 // (4 * len(set(channels)) + (2 if trigger else 0)))
        half = max(int(self.v[FW.SQ_HALF]) // factor, 1)
        sq = int(self.v[FW.SQ_VALUE]) if trigger else 0
        cnt = 0
        w_est = w_est0
        theta = 0.0
        rows = []
        for k in range(n + 400):
            if sq != 0:
                cnt += 1
                if cnt >= half:
                    sq, cnt = -sq, 0
            w_tgt = w_est0 + sq * amp
            dw = (w_tgt - w_est) * min(dt / 0.015, 1.0)
            w_est += dw
            w_true = w_est                       # the PLL locks to the true speed; a flux error appears as angle error
            theta += w_true * dt
            a_e = lam_true * w_true
            noise_deg = 1.2 * s ** 0.8
            lag_deg = math.degrees(0.9 * (dw / dt) / (731.8 * s) / max(w_est, 1.0) * 3.0)
            delta = math.radians(noise_deg) * self.rng.normal() * 0.6 + math.radians(lag_deg) + (flux / lam_true - 1.0)
            esd = -a_e * math.sin(delta)
            ripple = 15 * 2 * math.pi / 60 * p * math.sin(theta) * 0.4 * s
            rows.append((-a_e * math.sin(theta) + self.rng.normal(0, 0.15), a_e * math.cos(theta) + self.rng.normal(0, 0.15),
                         esd, w_est + ripple + self.rng.normal(0, 2.0 * s), w_est, sq,
                         0.05 + 0.6 * math.cos(theta) + self.rng.normal(0, 0.01), -0.03 + 0.6 * math.sin(theta) + self.rng.normal(0, 0.01)))
        arr = np.array(rows)[-n:]
        get = {FW.ES_A: arr[:, 0], FW.ES_B: arr[:, 1], FW.ESF_D: arr[:, 2], FW.OMEGA: arr[:, 3],
               FW.OMEGA_CMD: arr[:, 4], FW.SQ_VALUE: arr[:, 5], FW.ESF_Q: arr[:, 1] * 0,
               FW.IAB_A: arr[:, 6], FW.IAB_B: arr[:, 7]}
        data = {c: np.asarray(get[c], float) for c in set(channels + ([trigger] if trigger else []))}
        if trigger:
            trg = data[trigger]
            idx = np.nonzero((trg[1:] > level) & (trg[:-1] <= level))[0]
            if len(idx):
                start = max(int(idx[0]) + 1 - pre, 0)
                for c in data:
                    data[c] = np.concatenate([data[c][start:], np.full(start, data[c][-1])])
        tt = (np.arange(n) - pre) * dt
        return Capture(t=tt, data=data, dt=dt, factor=factor, pre_samples=pre)

    def _capture_friction(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        """Steady unloaded running: iq = (Tf + B*w_mech) / Kt."""
        p = self.p
        kt = 1.5 * p * self.lam_true
        w_el = self.v[FW.SPEED] * 2 * math.pi / 60 * p
        iq = (self.TF + self.B * w_el / p) / kt
        n = int(4900 // (4 * len(set(channels))))
        k = np.arange(n)
        ripple = 0.03 * np.sin(2 * math.pi * 80.0 * k * factor * TS)
        data = {FW.I_Q: iq + ripple + self.rng.normal(0, 0.02, n), FW.OMEGA: w_el + self.rng.normal(0, 2.0, n),
                FW.V_Q: kt * 0 + self.lam_true * w_el + 0.24 * iq + self.rng.normal(0, 0.05, n)}
        data = {c: np.asarray(data.get(c, np.zeros(n)), float) for c in channels}
        dt = factor * TS
        return Capture(t=np.arange(n) * dt, data=data, dt=dt, factor=factor, pre_samples=0)

    def capture(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        if trigger is None and FW.I_Q in channels and FW.ES_A not in channels:
            return self._capture_friction(channels, trigger, level, rising, factor, pre, timeout, start_cb, poll_cb)
        if FW.ES_A in channels or FW.ESF_D in channels:
            return self._capture_est(channels, trigger, level, rising, factor, pre, timeout, start_cb, poll_cb)
        if FW.OMEGA_CMD in channels:
            return self._capture_speed(channels, trigger, level, rising, factor, pre, timeout, start_cb, poll_cb)
        if start_cb:
            start_cb()
        n_buf = int(4900 // (4 * len(set(channels)) + 2))
        n = n_buf * factor
        w = self._omega()
        w0_m = w / self.p
        ts = TS
        rows = {c: [] for c in set(channels + [trigger])}
        id_, iq_ = float(self.v[FW.IREF_D]), float(self.v[FW.IREF_Q])
        pid = [self.v[FW.KP_D], self.v[FW.KI_D], 0.0]
        piq = [self.v[FW.KP_Q], self.v[FW.KI_Q], 0.0]
        vd_prev = vq_prev = 0.0
        sq = int(self.v[FW.SQ_VALUE])
        cnt = int(self.v[FW.SQ_COUNT])
        half = max(int(self.v[FW.SQ_HALF]), 1)
        # settle to the reference before the captured window
        extra = (2 * half + 8) * factor              # lead-in: the trigger edge is found inside the record
        total = n + extra + 4000
        vlim = 0.5 * self.vdc
        out = []
        for k in range(total):
            if sq != 0:
                cnt += 1
                if cnt >= half:
                    sq = -sq
                    cnt = 0
            ref_d = self.v[FW.IREF_D] + sq * self.v[FW.SQ_ID]
            ref_q = self.v[FW.IREF_Q] + sq * self.v[FW.SQ_IQ]
            # measurement with 1-sample latency & noise
            md = id_ + self.rng.normal(0, 0.012)
            mq = iq_ + self.rng.normal(0, 0.012)
            # PI (firmware form)
            ed, eq = ref_d - md, ref_q - mq
            pid[2] += pid[1] * ts * ed
            piq[2] += piq[1] * ts * eq
            vd = max(-vlim, min(vlim, pid[0] * ed + pid[2]))
            vq = max(-vlim, min(vlim, piq[0] * eq + piq[2]))
            pid[2] = max(-vlim, min(vlim, pid[2]))
            piq[2] = max(-vlim, min(vlim, piq[2]))
            # voltage is applied one sample later; dead-time like offset
            va_d, va_q = vd_prev, vq_prev
            vd_prev, vq_prev = vd, vq
            va_d_eff = va_d - self.dead_v * math.tanh(id_ / self.dead_scale)
            va_q_eff = va_q - self.dead_v * math.tanh(iq_ / self.dead_scale)
            sub = 10
            h = ts / sub
            for _ in range(sub):
                did = (va_d_eff - self.R * id_ + w * self.Lq * iq_) / self.Ld
                diq = (va_q_eff - self.R * iq_ - w * (self.Ld * id_ + self.lam)) / self.Lq
                id_ += did * h
                iq_ += diq * h
            if self.v[FW.STATE] == State.RUNNING:             # rotor mechanics: speed-induced back-EMF
                kt = 1.5 * self.p * self.lam
                w_m = w / self.p
                w_m += ((kt * (iq_ - 0.2) - 4.6e-5 * (w_m - w0_m)) / 3.0e-5) * ts
                w = w_m * self.p
            if k >= total - n - extra:
                out.append((k, vd, vq, ref_d, ref_q, md, mq, sq, w))
        arr = np.array(out)
        sel = slice(0, None, factor)
        get = {
            FW.V_D: arr[sel, 1], FW.V_Q: arr[sel, 2], FW.ICMD_D: arr[sel, 3], FW.ICMD_Q: arr[sel, 4],
            FW.I_D: arr[sel, 5], FW.I_Q: arr[sel, 6], FW.SQ_VALUE: arr[sel, 7], FW.OMEGA: arr[sel, 8],
        }
        data = {c: np.asarray(get[c], float) for c in rows}
        # rotate so that the first rising edge of the trigger sits at index `pre`
        trg = data[trigger]
        idx = np.nonzero((trg[1:] > level) & (trg[:-1] <= level))[0]
        if len(idx):
            start = max(int(idx[0]) + 1 - pre, 0)
        else:
            start = 0
        data = {c: v[start:start + n_buf] for c, v in data.items()}
        trg = data[trigger]
        dt = factor * ts
        t = (np.arange(len(trg)) - pre) * dt
        return Capture(t=t, data=data, dt=dt, factor=factor, pre_samples=pre)


# ---------------------------------------------------------------------------
# the tuner
# ---------------------------------------------------------------------------
@dataclass
class AxisResult:
    axis: str
    capture: Optional[Capture] = None
    metrics: Optional[StepMetrics] = None
    ident: Optional[IdentResult] = None
    predicted: Optional[StepMetrics] = None
    kp: float = float("nan")
    ki: float = float("nan")


class Tuner:
    """Hardware-independent logic; all blocking, intended to run in a worker thread."""

    def __init__(self, backend: Backend, motor: MotorParams, limits: Optional[SafetyLimits] = None,
                 log: Callable[[str], None] = print):
        self.be = backend
        self.motor = motor
        self.lim = limits or SafetyLimits()
        self.log = log
        self.cancel = False
        self.on_capture: Optional[Callable[[AxisResult], None]] = None
        self.in_test = False
        self.r_known: Optional[float] = None     # winding resistance from the d-axis test
        self.l_known: Optional[float] = None     # d-axis inductance [H] from the d-axis test
        self.r_lock: Optional[float] = None      # R from the DC current ramp: fixed in every R/L fit when set
        self.loop_delay_s: float = 75e-6
        self.q_mode = "locked"
        self.refine = True                        # closed-loop refinement of the identification

    # ---- low level -------------------------------------------------
    def _stationary(self, axis: str) -> bool:
        return axis == "d" or self.q_mode == "locked"

    def _check_cancel(self):
        if self.cancel:
            raise TunerAbort("stopped by user")

    def _sleep(self, seconds: float):
        end = time.time() + seconds
        while time.time() < end:
            self._check_cancel()
            time.sleep(min(0.05, max(end - time.time(), 0)))

    def _watch(self):
        """Safety watch, called while a test is active."""
        self._check_cancel()
        st = int(self.be.read(FW.STATE))
        if st == State.FAULT:
            raise TunerAbort(f"firmware fault: {fault_text(int(self.be.read(FW.FAULTS)))}")
        imag = float(self.be.read(FW.IMAG))
        if imag > min(self.lim.imag_abort_a, 1.2 * self.motor.rated_current + 0.5):
            raise TunerAbort(f"|I|={imag:.2f} A above the abort limit")
        vdc = float(self.be.read(FW.VDC))
        if not (self.lim.vdc_min <= vdc <= self.lim.vdc_max):
            raise TunerAbort(f"DC bus {vdc:.1f} V outside [{self.lim.vdc_min}, {self.lim.vdc_max}] V")
        if abs(float(self.be.read(FW.RPM))) > self.lim.rpm_abort:
            raise TunerAbort("speed above the abort limit")

    def _wait_state(self, wanted, timeout: float, what: str):
        wanted = wanted if isinstance(wanted, (list, tuple, set)) else [wanted]
        end = time.time() + timeout
        while time.time() < end:
            st = int(self.be.read(FW.STATE))
            if st in wanted:
                return
            if st == State.FAULT:
                raise TunerAbort(f"firmware fault while waiting for {what}: {fault_text(int(self.be.read(FW.FAULTS)))}")
            self._check_cancel()
            time.sleep(0.05)
        raise TunerAbort(f"timeout waiting for {what} (state={State.name(int(self.be.read(FW.STATE)))})")

    def _wait_coasted(self, also=(), what: str = "STOPPED"):
        """Wait until the firmware reports the rotor has coasted down (it never brakes on a stop)."""
        if int(self.be.read(FW.STATE)) == State.STOPPING:
            self.log("motor is coasting down (no braking) - waiting ...")
        self._wait_state([State.STOPPED, *also], COAST_TIMEOUT_S, what)

    # ---- safe state ------------------------------------------------
    def safe_state(self):
        """Best-effort return to a harmless state; never raises."""
        steps = [(FW.SQ_VALUE, 0), (FW.SQ_ID, 0), (FW.SQ_IQ, 0), (FW.SQ_VEL, 0), (FW.RUN, 0), (FW.IREF_D, 0),
                 (FW.OVERRIDES, 0), (FW.OP_MODE, OM_NORMAL), (FW.RUN, 0)]
        for name, val in steps:
            try:
                self.be.write(name, val)
            except Exception as exc:                      # noqa: BLE001
                self.log(f"safe-state write {name} failed: {exc}")
        try:
            self._wait_state([State.STOPPED, State.INIT, State.STOPPING, State.FAULT], 2.0, "stop")
        except Exception:                                  # noqa: BLE001
            pass
        for name, val in ((FW.REMOTE, 0), (FW.GUARD, 0)):      # hand the board back to pot / buttons
            try:
                self.be.write(name, val)
            except Exception as exc:                      # noqa: BLE001
                self.log(f"safe-state write {name} failed: {exc}")
        self.in_test = False

    # ---- gains -----------------------------------------------------
    def read_gains(self) -> dict:
        return dict(kp_d=self.be.read(FW.KP_D), ki_d=self.be.read(FW.KI_D),
                    kp_q=self.be.read(FW.KP_Q), ki_q=self.be.read(FW.KI_Q))

    def write_gains(self, axis: str, kp: float, ki: float):
        if not (math.isfinite(kp) and math.isfinite(ki)):
            raise TunerAbort("gains must be finite numbers")
        names = (FW.KP_D, FW.KI_D) if axis == "d" else (FW.KP_Q, FW.KI_Q)
        self.be.write(names[0], float(kp))
        self.be.write(names[1], float(ki))

    # ---- test sessions ---------------------------------------------
    def _enter_test(self, axis: str, prm: dict):
        self.log(f"entering {axis.upper()}-axis test ({'rotor locked on d axis' if self._stationary(axis) else 'spinning'})")
        self._wait_coasted(also=[State.RUNNING])
        be = self.be
        if self._stationary(axis):
            if int(be.read(FW.STATE)) == State.RUNNING:
                be.write(FW.RUN, 0)
                self._wait_coasted()
            be.write(FW.GUARD, GUARD_KEY)
            be.write(FW.SQ_VALUE, 0)
            be.write(FW.SQ_ID, 0)
            be.write(FW.SQ_IQ, 0)
            be.write(FW.OVR_OMEGA, 0)
            be.write(FW.OVERRIDES, OVR_COMMUTATION)
            be.write(FW.OP_MODE, OM_FORCE_CURRENT)
            self._wait_state(State.TEST_ENABLE, 3.0, "TEST_ENABLE")
            bias = prm["bias_a"]
            for k in range(1, 4):                         # ramp the alignment current
                be.write(FW.IREF_D, bias * k / 3.0)
                self._sleep(0.1)
                self._watch()
            self._sleep(0.8)                               # rotor aligns with the d axis
            self._watch()
        else:
            be.write(FW.GUARD, GUARD_KEY)
            be.write(FW.SQ_VALUE, 0)
            be.write(FW.SQ_ID, 0)
            be.write(FW.SQ_IQ, 0)
            be.write(FW.REMOTE, 1)
            be.write(FW.SPEED, prm["test_rpm"])
            be.write(FW.RUN, 1)
            self._wait_state(State.RUNNING, 8.0, "RUNNING")
            self._sleep(1.5)
            self._watch()
        self.in_test = True

    def _leave_test(self):
        self.log("leaving test, back to safe state")
        self.safe_state()

    def _capture(self, axis: str, prm: dict, start: bool) -> Capture:
        be = self.be
        d = axis == "d"
        setp, meas, volt = (FW.ICMD_D, FW.I_D, FW.V_D) if d else (FW.ICMD_Q, FW.I_Q, FW.V_Q)
        chans = [setp, meas, volt] + ([FW.OMEGA] if not self._stationary(axis) else [])
        n_ch = len(chans) + 1
        n_samples = 4900 // (4 * len(chans) + 2)
        half_cycles = max(int(round(prm["halfperiod_s"] * ISR_HZ)), 4)
        # at least four half periods inside the buffer, resolution as fine as possible
        factor = max(1, math.ceil(4 * half_cycles / n_samples))
        pre = 20

        def start_cb():
            if start:
                be.write(FW.SQ_COUNT, 0)
                be.write(FW.SQ_VALUE, 1)

        cap = be.capture(chans, FW.SQ_VALUE, 0.0, True, factor, pre, 4.0 + 8 * prm["halfperiod_s"],
                         start_cb=start_cb, poll_cb=self._watch)
        return cap

    def _start_perturbation(self, axis: str, prm: dict):
        be = self.be
        be.write(FW.SQ_ID, prm["amp_a"] if axis == "d" else 0.0)
        be.write(FW.SQ_IQ, prm["amp_a"] if axis == "q" else 0.0)
        be.write(FW.SQ_HALF, max(int(round(prm["halfperiod_s"] * ISR_HZ)), 4))

    def _params(self, axis: str, tp: TuneParams) -> dict:
        s = suggest_perturbation(self.motor, self.lim, axis, self.q_mode)
        prm = dict(
            amp_a=min(tp.amp_a if tp.amp_a else s["amp_a"], self.lim.max_perturb_a),
            bias_a=min(tp.bias_a if tp.bias_a else s["bias_a"], self.lim.max_bias_a),
            test_rpm=min(max(tp.test_rpm if tp.test_rpm else s["test_rpm"], self.lim.min_test_rpm), self.lim.max_test_rpm),
            halfperiod_s=tp.halfperiod_s if tp.halfperiod_s else s["halfperiod_s"],
        )
        # keep the PI output voltage step well inside the bus voltage
        g = self.read_gains()
        kp = g["kp_d"] if axis == "d" else g["kp_q"]
        r_guess, _ = nameplate_estimate(self.motor)
        vstep = 2 * prm["amp_a"] * (kp + r_guess)
        vmax = 0.25 * float(self.be.read(FW.VDC))
        if vstep > vmax:
            prm["amp_a"] = max(0.2, prm["amp_a"] * vmax / vstep)
            self.log(f"perturbation reduced to {prm['amp_a']:.2f} A to keep the voltage step inside the bus")
        if prm["bias_a"] + prm["amp_a"] > self.lim.max_bias_a + self.lim.max_perturb_a:
            prm["bias_a"] = self.lim.max_bias_a
        return prm

    def _evaluate(self, axis: str, cap: Capture) -> AxisResult:
        d = axis == "d"
        setp, meas, volt = (FW.ICMD_D, FW.I_D, FW.V_D) if d else (FW.ICMD_Q, FW.I_Q, FW.V_Q)
        res = AxisResult(axis=axis, capture=cap)
        res.metrics = analyze_step(cap.t, cap.data[setp], cap.data[meas])
        omega = None if self._stationary(axis) else cap.data.get(FW.OMEGA)
        r_fix = self.r_lock if self.r_lock else (None if d else self.r_known)
        res.ident = identify_rl(cap.dt, cap.data[meas], cap.data[volt], omega, r_fixed=r_fix, delay_s=self.loop_delay_s)
        g = self.read_gains()
        res.kp, res.ki = (g["kp_d"], g["ki_d"]) if d else (g["kp_q"], g["ki_q"])
        if res.ident.ok and self.refine:
            res.ident = refine_closed_loop(cap.dt, cap.pre_samples, cap.data[setp], cap.data[meas], cap.data[volt],
                                           res.kp, res.ki, res.ident,
                                           vlim=0.5 * float(self.be.read(FW.VDC)), fit_r=r_fix is None,
                                           fit_kb=not self._stationary(axis),
                                           l_bounds_uh=None if (d or not self.l_known) else (0.5e6 * self.l_known, 2.0e6 * self.l_known),
                                           weight_window_s=None if self._stationary(axis) else 2.0e-3)
        if self.on_capture:
            self.on_capture(res)
        return res

    # ---- public operations -----------------------------------------
    def capture_step(self, axis: str, tp: TuneParams) -> AxisResult:
        """One triggered step-response capture with the gains currently in the firmware."""
        self.loop_delay_s = tp.loop_delay_us * 1e-6
        self.q_mode = tp.q_mode
        try:
            prm = self._params(axis, tp)
            self._enter_test(axis, prm)
            self._start_perturbation(axis, prm)
            cap = self._capture(axis, prm, start=True)
            self.be.write(FW.SQ_VALUE, 0)
            return self._evaluate(axis, cap)
        finally:
            self._leave_test()

    def live(self, axis: str, tp: TuneParams, poll_commands: Callable[[], list], interval: float = 0.15):
        """Keep the perturbation running and re-capture continuously (manual tuning).

        poll_commands() returns queued commands, e.g. ("gains", axis, kp, ki).
        Runs until self.cancel is set; always returns to the safe state.
        """
        self.loop_delay_s = tp.loop_delay_us * 1e-6
        self.q_mode = tp.q_mode
        try:
            prm = self._params(axis, tp)
            self._enter_test(axis, prm)
            self._start_perturbation(axis, prm)
            first = True
            while True:
                self._check_cancel()
                for cmd in poll_commands():
                    if cmd[0] == "gains":
                        self.write_gains(cmd[1], cmd[2], cmd[3])
                        self.log(f"live: wrote I{cmd[1]} Kp={cmd[2]:.4f}, Ki={cmd[3]:.1f}")
                cap = self._capture(axis, prm, start=first)
                first = False
                self._evaluate(axis, cap)
                self._sleep(interval)
        finally:
            self._leave_test()

    def autotune(self, axes: List[str], tp: TuneParams) -> Dict[str, AxisResult]:
        results: Dict[str, AxisResult] = {}
        for axis in axes:
            results[axis] = self._autotune_axis(axis, tp)
        return results

    def _autotune_q(self, tp: TuneParams) -> AxisResult:
        """q axis: the spinning rotor makes the measured response disturbed by speed-induced back-EMF,
        so the overshoot is judged on the identified plant (simulation) and the measurement only
        confirms the plant model after the new gains are applied."""
        axis, label = "q", "Q"
        self.loop_delay_s = tp.loop_delay_us * 1e-6
        self.q_mode = tp.q_mode
        g0 = self.read_gains()
        orig = (g0["kp_q"], g0["ki_q"])
        bw = float(np.clip(tp.bandwidth_hz, 50.0, ISR_HZ / 20.0))
        try:
            prm = self._params(axis, tp)
            self._enter_test(axis, prm)
            self._start_perturbation(axis, prm)
            self.log(f"[{label}] step 1: capture with current gains Kp={orig[0]:.4f} Ki={orig[1]:.1f}")
            res = self._evaluate(axis, self._capture(axis, prm, start=True))
            ident = res.ident
            if ident is None or not ident.ok:
                raise TunerAbort(f"[{label}] identification failed: {ident.message if ident else 'no data'}")
            self._log_ident(label, ident)
            r_id, l_id = ident.r, ident.l
            vlim = 0.5 * float(self.be.read(FW.VDC))
            # design on the identified plant, lower the bandwidth until the predicted overshoot is acceptable
            for _ in range(8):
                kp, ki = design_pi(r_id, l_id, bw)
                kp = float(np.clip(kp, 0.005, self.lim.write[FW.KP_Q][1]))
                ki = float(np.clip(ki, 0.5, self.lim.write[FW.KI_Q][1]))
                pred = predict_step(kp, ki, r_id, l_id, ident.delay_s, vlim=vlim)
                if pred.overshoot_pct <= tp.overshoot_target_pct:
                    break
                bw *= 0.9
            self.log(f"[{label}] design: BW {bw:.0f} Hz -> Kp={kp:.4f} V/A, Ki={ki:.1f} V/A/s; predicted rise "
                     f"{pred.rise_time_s * 1e3:.2f} ms, overshoot {pred.overshoot_pct:.1f} %, "
                     f"settle {pred.settling_time_s * 1e3:.2f} ms")
            self.write_gains(axis, kp, ki)
            if not tp.halfperiod_s:
                prm["halfperiod_s"] = float(np.clip(10.0 / (2 * math.pi * bw), 2e-3, 12e-3))
            self._start_perturbation(axis, prm)
            self._sleep(0.15)
            res = self._evaluate(axis, self._capture(axis, prm, start=False))
            res.predicted = pred
            m = res.metrics
            if m and m.ok:
                self.log(f"[{label}] verification: rise {m.rise_time_s * 1e3:.2f} ms, overshoot {m.overshoot_pct:.1f} %, "
                         f"settle {m.settling_time_s * 1e3:.2f} ms (measured, includes speed-induced disturbance)")
            if res.ident and res.ident.ok:
                self._log_ident(label, res.ident)
                dl = abs(res.ident.l - l_id) / l_id
                if dl > 0.2:
                    self.log(f"[{label}] warning: Lq estimate changed by {dl * 100:.0f} % after the update, "
                             f"repeat the tuning for a consistency check")
            self.log(f"[{label}] result: Kp={kp:.4f} V/A, Ki={ki:.1f} V/A/s")
            return res
        except Exception:
            try:
                self.write_gains(axis, *orig)
                self.log(f"[{label}] aborted, gains restored to Kp={orig[0]:.4f}, Ki={orig[1]:.1f}")
            except Exception as exc:                    # noqa: BLE001
                self.log(f"[{label}] could not restore the gains: {exc}")
            raise
        finally:
            self._leave_test()

    def _autotune_axis(self, axis: str, tp: TuneParams) -> AxisResult:
        if axis == "q" and tp.q_mode == "spinning":
            return self._autotune_q(tp)
        label = axis.upper()
        self.loop_delay_s = tp.loop_delay_us * 1e-6
        self.q_mode = tp.q_mode
        g0 = self.read_gains()
        orig = (g0["kp_d"], g0["ki_d"]) if axis == "d" else (g0["kp_q"], g0["ki_q"])
        bw = float(np.clip(tp.bandwidth_hz, 50.0, ISR_HZ / 20.0))
        try:
            prm = self._params(axis, tp)
            self._enter_test(axis, prm)
            self._start_perturbation(axis, prm)

            # 1. measure with the present gains and identify R, L
            self.log(f"[{label}] step 1: capture with current gains Kp={orig[0]:.4f} Ki={orig[1]:.1f}")
            res = self._evaluate(axis, self._capture(axis, prm, start=True))
            ident = res.ident
            if ident is None or not ident.ok:
                raise TunerAbort(f"[{label}] identification failed: {ident.message if ident else 'no data'}")
            self._log_ident(label, ident)
            r_id, l_id = ident.r, ident.l
            if axis == "d":
                self.r_known = r_id
                self.l_known = l_id
            accepted: List[Tuple[float, AxisResult]] = []
            fallback = (self._cost(res.metrics, tp), res)

            # 2. design, apply, verify; re-identify from every new capture
            redesigns = 0
            for it in range(1, tp.max_iterations + 1):
                kp, ki = design_pi(r_id, l_id, bw)
                kp = float(np.clip(kp, 0.005, self.lim.write[FW.KP_D][1]))
                ki = float(np.clip(ki, 0.5, self.lim.write[FW.KI_D][1]))
                self.write_gains(axis, kp, ki)
                if not tp.halfperiod_s:        # half period follows the closed-loop time constant
                    hi = 6e-3 if (axis == "q" and self._stationary(axis)) else 12e-3
                    prm["halfperiod_s"] = float(np.clip(10.0 / (2 * math.pi * bw), 2e-3, hi))
                self._start_perturbation(axis, prm)
                self._sleep(0.15)
                self.log(f"[{label}] iteration {it}: BW {bw:.0f} Hz -> Kp={kp:.4f} V/A, Ki={ki:.1f} V/A/s")
                res = self._evaluate(axis, self._capture(axis, prm, start=False))
                m = res.metrics
                if m is None or not m.ok:
                    self.log(f"[{label}]   no usable step response: {m.message if m else ''}")
                    break
                self.log(f"[{label}]   rise {m.rise_time_s * 1e3:.2f} ms, overshoot {m.overshoot_pct:.1f} %, "
                         f"settle {m.settling_time_s * 1e3:.2f} ms, error {m.steady_error_pct:.1f} %")
                cost = self._cost(m, tp)
                if cost < fallback[0]:
                    fallback = (cost, res)
                if m.overshoot_pct <= tp.overshoot_target_pct:
                    accepted.append((bw, res))
                model_changed = False
                if res.ident and res.ident.ok:
                    dl = abs(res.ident.l - l_id) / l_id
                    dr = abs(res.ident.r - r_id) / r_id
                    model_changed = (dl > 0.08 or dr > 0.08) and redesigns < 2
                    if dl > 0.02 or dr > 0.02:
                        self._log_ident(label, res.ident)
                    if axis == "d":
                        self.r_known = res.ident.r
                        self.l_known = res.ident.l
                    r_id, l_id = res.ident.r, res.ident.l
                if m.overshoot_pct > tp.overshoot_target_pct:
                    bw *= 0.85                 # too much overshoot: lower the bandwidth
                elif model_changed:
                    redesigns += 1             # model was off: redesign at the same bandwidth
                else:
                    break
            # 3. leave the best gains in the controller: highest bandwidth that met the overshoot target
            final = max(accepted, key=lambda x: x[0])[1] if accepted else fallback[1]
            self.write_gains(axis, final.kp, final.ki)
            self.log(f"[{label}] result: Kp={final.kp:.4f} V/A, Ki={final.ki:.1f} V/A/s")
            return final
        except Exception:
            try:
                self.write_gains(axis, *orig)           # restore the gains found at the start
                self.log(f"[{label}] aborted, gains restored to Kp={orig[0]:.4f}, Ki={orig[1]:.1f}")
            except Exception as exc:                    # noqa: BLE001
                self.log(f"[{label}] could not restore the gains: {exc}")
            raise
        finally:
            self._leave_test()

    def _log_ident(self, label: str, i: IdentResult):
        extra = " (R taken from d axis)" if i.r_fixed else ""
        lam = f", speed back-EMF kb = {i.kb:.1f} V/(A*s)" if math.isfinite(i.kb) else ""
        self.log(f"[{label}] identified R = {i.r:.4f} ohm{extra}, L = {i.l * 1e6:.1f} uH, "
                 f"delay {i.delay_s * 1e6:.0f} us{lam}")

    @staticmethod
    def _cost(m: Optional[StepMetrics], tp: TuneParams) -> float:
        if m is None or not m.ok:
            return 1e9
        rise = m.rise_time_s if math.isfinite(m.rise_time_s) else 1.0
        over = m.overshoot_pct if math.isfinite(m.overshoot_pct) else 100.0
        pen = max(0.0, over - tp.overshoot_target_pct) * 1e-3
        return rise + pen


# ---------------------------------------------------------------------------
# speed loop (velocity PI, 1 kHz) - identification and design
#   plant (electrical rad/s):  d(w)/dt = a*iq - b*w - c      a = p*Kt/J,  b = B/J
# ---------------------------------------------------------------------------
@dataclass
class SpeedTuneParams:
    bandwidth_hz: float = 15.0          # target speed-loop bandwidth
    integral_ratio: float = 6.0         # wc / wi  (Ti = ratio / wc)
    overshoot_target_pct: float = 15.0
    base_rpm: Optional[float] = None    # mechanical speed the motor runs at during the test
    amp_el: Optional[float] = None      # speed step amplitude (+-) [rad/s electrical]
    halfperiod_s: Optional[float] = None
    max_iterations: int = 4


def suggest_speed_test(m: MotorParams, lim: SafetyLimits) -> dict:
    base = min(max(0.3 * m.rated_speed_rpm, lim.min_test_rpm), lim.max_test_rpm)
    base_el = base * MCF_RPM_TO_RADS * m.pole_pairs
    amp = min(max(0.08 * base_el, 10.0), lim.max_speed_perturb_el)
    return dict(base_rpm=base, amp_el=amp, halfperiod_s=0.06)


def design_speed_pi(a: float, bw_hz: float, ratio: float) -> Tuple[float, float]:
    """Kp = wc/a, Ki = Kp*wc/ratio (integrator zero a factor `ratio` below the crossover)."""
    wc = 2.0 * math.pi * bw_hz
    kp = wc / a
    return kp, kp * wc / ratio


@dataclass
class SpeedIdent:
    ok: bool = False
    a: float = float("nan")          # (rad/s el)/s per A
    b: float = float("nan")          # 1/s
    delay_s: float = float("nan")
    rms: float = float("nan")
    message: str = ""

    def inertia_hint(self, m: MotorParams, lam_e: float) -> float:
        """J [kg*m^2] if the flux linkage lam_e [V*s/rad el] is known: a = p*Kt/J, Kt = 1.5*p*lam_e."""
        return 1.5 * m.pole_pairs ** 2 * lam_e / self.a


def _simulate_speed(sp: np.ndarray, dt: float, kp: float, ki: float, a: float, b: float, m_delay: float,
                    w0: float, u0: float, ulim: float = 9.0):
    """Speed PI (firmware form) + one-sample-resolved delay + mechanical plant. Returns (w, u)."""
    n = len(sp)
    nd = int(math.floor(m_delay))
    fr = m_delay - nd
    hist = np.full(n + nd + 2, u0)
    c = a * u0 - b * w0
    x = w0
    integ = u0 - kp * (sp[0] - w0)
    w_out = np.empty(n)
    u_out = np.empty(n)
    for k in range(n):
        e = sp[k] - x
        integ += ki * dt * e
        u = kp * e + integ
        u = min(max(u, -ulim), ulim)
        integ = min(max(integ, -ulim), ulim)
        w_out[k], u_out[k] = x, u
        hist[k + nd + 1] = u
        u_eff = (1.0 - fr) * hist[k + 1] + fr * hist[k]
        x += dt * (a * u_eff - b * x - c)
    return w_out, u_out


def identify_speed_plant(dt: float, omega: np.ndarray, iq: np.ndarray) -> SpeedIdent:
    """Integral-form regression  w(t)-w(0) = a*I[iq-mean] - b*I[w-mean] + c*t  with a small delay search."""
    res = SpeedIdent()
    w = np.asarray(omega, float)
    u = np.asarray(iq, float)
    n = len(w)
    if n < 40:
        res.message = "capture too short"
        return res
    best = None
    k = np.arange(n, dtype=float)
    for s in (0.0, 0.5, 1.0, 1.5, 2.0):
        us = np.interp(k - s, k, u)
        U1 = _cumtrapz(us - us.mean(), dt)
        W1 = _cumtrapz(w - w.mean(), dt)
        X = np.vstack([U1, -W1, k * dt]).T
        y = w - w[0]
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
        rms = float(np.sqrt(np.mean((y - X @ coef) ** 2)))
        if best is None or rms < best[0]:
            best = (rms, s, coef)
    rms, s, coef = best
    res.a, res.b, res.delay_s, res.rms = float(coef[0]), float(coef[1]), s * dt, rms
    res.ok = 200.0 <= res.a <= 5e5
    if not res.ok:
        res.message = f"implausible torque gain a={res.a:.0f} (rad/s)/s per A"
    return res


def refine_speed_plant(dt: float, pre: int, sp: np.ndarray, w: np.ndarray, u: np.ndarray, kp: float, ki: float,
                       first: SpeedIdent) -> SpeedIdent:
    """Closed-loop fit: simulate the speed PI on the plant and match speed and iq command."""
    from scipy.optimize import least_squares
    sp, w, u = np.asarray(sp, float), np.asarray(w, float), np.asarray(u, float)
    n0 = max(pre - 3, 3)
    w0, u0 = float(np.mean(w[:n0])), float(np.mean(u[:n0]))
    scale = float(np.std(w) / max(np.std(u), 1e-6))
    lo = n0

    def resid(th):
        ws, us = _simulate_speed(sp, dt, kp, ki, th[0], th[1], th[2], w0, u0)
        return np.concatenate(((ws - w)[lo:], (us - u)[lo:] * scale * 0.5))

    x0 = [min(max(first.a, 500.0), 1e5), min(max(first.b, 0.0), 50.0), 1.0]
    try:
        sol = least_squares(resid, x0, bounds=([200.0, -5.0, 0.0], [3e5, 300.0, 4.0]),
                            x_scale=[1000.0, 5.0, 0.5], max_nfev=80)
    except Exception as exc:                                      # noqa: BLE001
        first.message = f"closed-loop fit failed: {exc}"
        return first
    rms_w = float(np.sqrt(np.mean((_simulate_speed(sp, dt, kp, ki, *sol.x, w0, u0)[0] - w)[lo:] ** 2)))
    out = SpeedIdent(ok=True, a=float(sol.x[0]), b=float(sol.x[1]), delay_s=float(sol.x[2]) * dt, rms=rms_w)
    out.message = f"closed-loop fit rms {rms_w:.1f} rad/s ({rms_w / max(float(np.ptp(w)), 1e-9) * 100:.1f} % of span)"
    if rms_w > 0.3 * float(np.ptp(w)) or sol.x[0] <= 205.0 or sol.x[0] >= 2.9e5:
        first.message = (first.message + " | " if first.message else "") + "closed-loop refinement rejected: " + out.message
        return first
    return out


def predict_speed_step(kp: float, ki: float, a: float, b: float, delay_s: float, dt: float = 1e-3,
                       step: float = 80.0) -> StepMetrics:
    n = 400
    sp = np.concatenate((np.zeros(20), np.full(n - 20, step)))
    w, _ = _simulate_speed(sp, dt, kp, ki, a, b, max(delay_s / dt, 0.0), 0.0, 0.0)
    yn = w / step
    tt = (np.arange(n) - 20) * dt
    out = StepMetrics(ok=True, n_edges=1, step_a=step)
    out.delay_s = _first_crossing(yn[19:], tt[19:] - tt[19], 0.1)
    out.rise_time_s = _first_crossing(yn[19:], tt[19:] - tt[19], 0.9) - out.delay_s
    out.overshoot_pct = max(0.0, float(yn.max()) - 1.0) * 100.0
    bad = np.nonzero(np.abs(yn[20:] - 1.0) > 0.05)[0]
    out.settling_time_s = float((bad[-1] + 1) * dt) if len(bad) else 0.0
    out.steady_error_pct = float((1.0 - yn[-1]) * 100.0)
    return out


@dataclass
class SpeedResult:
    capture: Optional[Capture] = None
    metrics: Optional[StepMetrics] = None
    ident: Optional[SpeedIdent] = None
    predicted: Optional[StepMetrics] = None
    kp: float = float("nan")
    ki: float = float("nan")
    amp_el: float = 0.0
    axis: str = "w"


class SpeedTuner(Tuner):
    """Speed-loop tuning while the motor runs (sensorless closed loop, NORMAL operating mode)."""

    # ---- gains --------------------------------------------------------
    def read_speed_gains(self) -> dict:
        return dict(kp_w=self.be.read(FW.KP_W), ki_w=self.be.read(FW.KI_W))

    def write_speed_gains(self, kp: float, ki: float):
        if not (math.isfinite(kp) and math.isfinite(ki)):
            raise TunerAbort("gains must be finite numbers")
        self.be.write(FW.KP_W, float(kp))
        self.be.write(FW.KI_W, float(ki))

    # ---- test session -------------------------------------------------
    def _speed_params(self, sp: SpeedTuneParams) -> dict:
        s = suggest_speed_test(self.motor, self.lim)
        prm = dict(
            base_rpm=min(max(sp.base_rpm if sp.base_rpm else s["base_rpm"], self.lim.min_test_rpm), self.lim.max_test_rpm),
            amp_el=min(sp.amp_el if sp.amp_el else s["amp_el"], self.lim.max_speed_perturb_el),
            halfperiod_s=0.0)
        if sp.halfperiod_s:
            prm["halfperiod_s"] = min(sp.halfperiod_s, 0.5)
        else:                                  # about 5 integral time constants of the controller in the firmware
            g = self.read_speed_gains()
            ti = g["kp_w"] / g["ki_w"] if g["ki_w"] > 1e-6 else 0.04
            prm["halfperiod_s"] = float(np.clip(5.0 * ti, 0.08, 0.2))
        base_el = prm["base_rpm"] * MCF_RPM_TO_RADS * self.motor.pole_pairs
        if prm["amp_el"] > 0.45 * base_el:
            prm["amp_el"] = 0.45 * base_el
            self.log(f"speed step reduced to {prm['amp_el']:.0f} rad/s el to stay above the minimum speed")
        return prm

    def _enter_speed_test(self, prm: dict):
        be = self.be
        self.log(f"entering speed test: motor runs at {prm['base_rpm']:.0f} rpm, step +-{prm['amp_el']:.0f} rad/s el "
                 f"(+-{prm['amp_el'] / (MCF_RPM_TO_RADS * self.motor.pole_pairs):.0f} rpm)")
        self._wait_coasted(also=[State.RUNNING], what="STOPPED or RUNNING")
        be.write(FW.GUARD, GUARD_KEY)
        be.write(FW.SQ_VALUE, 0)
        be.write(FW.SQ_VEL, 0)
        be.write(FW.REMOTE, 1)
        be.write(FW.SPEED, prm["base_rpm"])
        be.write(FW.RUN, 1)
        self._wait_state(State.RUNNING, 8.0, "RUNNING")
        self._sleep(2.0)
        self._watch()
        self.in_test = True

    def _start_speed_perturbation(self, prm: dict):
        self.be.write(FW.SQ_VEL, prm["amp_el"])
        self.be.write(FW.SQ_HALF, max(int(round(prm["halfperiod_s"] * ISR_HZ)), 20))

    def _capture_speed(self, prm: dict, start: bool) -> Capture:
        be = self.be
        chans = [FW.OMEGA_CMD, FW.OMEGA, FW.IREF_Q]

        def start_cb():
            if start:
                be.write(FW.SQ_COUNT, 0)
                be.write(FW.SQ_VALUE, 1)

        n_samples = 4900 // (4 * len(chans) + 2)
        half_cycles = max(int(round(prm["halfperiod_s"] * ISR_HZ)), 20)
        factor = max(1, math.ceil(4 * half_cycles / n_samples))
        return be.capture(chans, FW.SQ_VALUE, 0.0, True, factor, 20, 4.0 + 8 * prm["halfperiod_s"],
                          start_cb=start_cb, poll_cb=self._watch)

    def _evaluate_speed(self, cap: Capture, prm: dict) -> SpeedResult:
        t = cap.t
        sq = cap.data[FW.SQ_VALUE]
        w = cap.data[FW.OMEGA]
        u = cap.data[FW.IREF_Q]
        cmd = cap.data[FW.OMEGA_CMD]
        res = SpeedResult(capture=cap, amp_el=prm["amp_el"])
        res.metrics = analyze_step(t, sq * prm["amp_el"], w)
        g = self.read_speed_gains()
        res.kp, res.ki = g["kp_w"], g["ki_w"]
        res.ident = identify_speed_plant(cap.dt, w, u)
        if res.ident.ok:
            res.ident = refine_speed_plant(cap.dt, cap.pre_samples, cmd, w, u, res.kp, res.ki, res.ident)
        if self.on_capture:
            self.on_capture(res)
        return res

    # ---- operations ---------------------------------------------------
    def capture_speed(self, sp: SpeedTuneParams) -> SpeedResult:
        try:
            prm = self._speed_params(sp)
            self._enter_speed_test(prm)
            self._start_speed_perturbation(prm)
            cap = self._capture_speed(prm, start=True)
            self.be.write(FW.SQ_VALUE, 0)
            return self._evaluate_speed(cap, prm)
        finally:
            self._leave_test()

    def live_speed(self, sp: SpeedTuneParams, poll_commands: Callable[[], list], interval: float = 0.2):
        try:
            prm = self._speed_params(sp)
            self._enter_speed_test(prm)
            self._start_speed_perturbation(prm)
            first = True
            while True:
                self._check_cancel()
                for cmd in poll_commands():
                    if cmd[0] == "speed_gains":
                        self.write_speed_gains(cmd[1], cmd[2])
                        self.log(f"live: wrote speed Kp={cmd[1]:.5f}, Ki={cmd[2]:.4f}")
                cap = self._capture_speed(prm, start=first)
                first = False
                self._evaluate_speed(cap, prm)
                self._sleep(interval)
        finally:
            self._leave_test()

    def autotune_speed(self, sp: SpeedTuneParams) -> SpeedResult:
        g0 = self.read_speed_gains()
        orig = (g0["kp_w"], g0["ki_w"])
        bw = float(np.clip(sp.bandwidth_hz, 2.0, 40.0))
        try:
            prm = self._speed_params(sp)
            self._enter_speed_test(prm)
            self._start_speed_perturbation(prm)
            self.log(f"[W] step 1: capture with current gains Kp={orig[0]:.5f} Ki={orig[1]:.4f}")
            res = self._evaluate_speed(self._capture_speed(prm, start=True), prm)
            ident = res.ident
            if ident is None or not ident.ok:
                raise TunerAbort(f"[W] identification failed: {ident.message if ident else 'no data'}")
            self._log_speed_ident(ident)
            a_id, b_id, d_id = ident.a, ident.b, ident.delay_s
            accepted: List[Tuple[float, SpeedResult]] = []
            fallback = (res.metrics.overshoot_pct if res.metrics and res.metrics.ok else 1e9, res)
            redesigns = 0
            for it in range(1, sp.max_iterations + 1):
                kp, ki = design_speed_pi(a_id, bw, sp.integral_ratio)
                kp = float(np.clip(kp, 1e-4, self.lim.write[FW.KP_W][1]))
                ki = float(np.clip(ki, 1e-3, self.lim.write[FW.KI_W][1]))
                pred = predict_speed_step(kp, ki, a_id, b_id, d_id, dt=res.capture.dt)
                self.write_speed_gains(kp, ki)
                if not sp.halfperiod_s:
                    prm["halfperiod_s"] = float(np.clip(5.0 * sp.integral_ratio / (2 * math.pi * bw), 0.08, 0.2))
                self._start_speed_perturbation(prm)
                self._sleep(0.3)
                self.log(f"[W] iteration {it}: BW {bw:.1f} Hz -> Kp={kp:.5f} A/(rad/s), Ki={ki:.4f} A/(rad/s)/s; "
                         f"predicted overshoot {pred.overshoot_pct:.1f} %, settle {pred.settling_time_s * 1e3:.0f} ms")
                res = self._evaluate_speed(self._capture_speed(prm, start=False), prm)
                res.predicted = pred
                m = res.metrics
                if m is None or not m.ok:
                    self.log(f"[W]   no usable step response: {m.message if m else ''}")
                    break
                self.log(f"[W]   rise {m.rise_time_s * 1e3:.1f} ms, overshoot {m.overshoot_pct:.1f} %, "
                         f"settle {m.settling_time_s * 1e3:.0f} ms, error {m.steady_error_pct:.1f} % "
                         f"(rise includes the speed-reference slew limit)")
                if m.overshoot_pct < fallback[0]:
                    fallback = (m.overshoot_pct, res)
                if m.overshoot_pct <= sp.overshoot_target_pct:
                    accepted.append((bw, res))
                model_changed = False
                if res.ident and res.ident.ok:
                    da = abs(res.ident.a - a_id) / a_id
                    model_changed = da > 0.15 and redesigns < 2
                    if da > 0.03:
                        self._log_speed_ident(res.ident)
                    a_id, b_id, d_id = res.ident.a, res.ident.b, res.ident.delay_s
                if m.overshoot_pct > sp.overshoot_target_pct:
                    bw *= 0.85
                elif model_changed:
                    redesigns += 1
                else:
                    break
            final = max(accepted, key=lambda x: x[0])[1] if accepted else fallback[1]
            self.write_speed_gains(final.kp, final.ki)
            self.log(f"[W] result: Kp={final.kp:.5f} A/(rad/s), Ki={final.ki:.4f} A/(rad/s)/s")
            return final
        except Exception:
            try:
                self.write_speed_gains(*orig)
                self.log(f"[W] aborted, gains restored to Kp={orig[0]:.5f}, Ki={orig[1]:.4f}")
            except Exception as exc:                                  # noqa: BLE001
                self.log(f"[W] could not restore the gains: {exc}")
            raise
        finally:
            self._leave_test()

    def _log_speed_ident(self, i: SpeedIdent):
        j = i.inertia_hint(self.motor, MCF_FLUX_E)
        self.log(f"[W] identified torque gain a = {i.a:.0f} (rad/s el)/s per A, friction b = {i.b:.2f} 1/s, "
                 f"delay {i.delay_s * 1e3:.1f} ms  (J ~ {j:.2e} kg*m^2 for lambda_e = {MCF_FLUX_E * 1e3:.2f} mV*s)")


# ---------------------------------------------------------------------------
# sensorless estimator: diagnostics, flux calibration, PLL filter tuning
# ---------------------------------------------------------------------------
@dataclass
class EstDiag:
    ok: bool = False
    message: str = ""
    omega_true: float = float("nan")      # rad/s electrical, from the rotation rate of the back-EMF vector
    omega_est: float = float("nan")       # mean of the estimator output
    speed_err_pct: float = float("nan")   # (est - true) / true
    emf_amp: float = float("nan")         # back-EMF amplitude [V]
    flux_suggest: float = float("nan")    # V*s/rad electrical: emf_amp / omega_true
    angle_mean_deg: float = float("nan")  # PLL angle error from the filtered e_d
    angle_rms_deg: float = float("nan")
    noise_rpm: float = float("nan")       # detrended std of the estimated speed, mechanical rpm
    emf_noise_pct: float = float("nan")   # residual of the back-EMF fit relative to its amplitude
    dc_alpha_a: float = float("nan")      # DC part of the measured alpha current [A] (offset error)
    dc_beta_a: float = float("nan")       # DC part of the measured beta current [A]
    ripple_rpm_1x: float = float("nan")   # speed-estimate ripple at the electrical frequency [rpm mech, amplitude]


def analyze_estimator(dt: float, es_a: np.ndarray, es_b: np.ndarray, esf_d: np.ndarray, omega_est: np.ndarray,
                      pole_pairs: float = 4.0, i_a: Optional[np.ndarray] = None,
                      i_b: Optional[np.ndarray] = None) -> EstDiag:
    """Independent speed from the rotation of the back-EMF vector; amplitude by projection on the fit."""
    r = EstDiag()
    a, b = np.asarray(es_a, float), np.asarray(es_b, float)
    n = len(a)
    if n < 40:
        r.message = "capture too short"
        return r
    amp0 = float(np.mean(np.hypot(a, b)))
    if amp0 < 0.3:
        r.message = f"back-EMF too small ({amp0:.2f} V): is the motor running?"
        return r
    th = np.unwrap(np.arctan2(b, a) - np.pi / 2.0)           # e = A*(-sin th, cos th)
    tt = np.arange(n) * dt
    coef = np.polyfit(tt, th, 1)
    w_true, phi0 = float(coef[0]), float(coef[1])
    thf = phi0 + w_true * tt
    proj = -a * np.sin(thf) + b * np.cos(thf)
    amp = float(np.mean(proj))
    resid = np.hypot(a + amp * np.sin(thf), b - amp * np.cos(thf))
    r.emf_noise_pct = float(np.sqrt(np.mean(resid ** 2)) / max(abs(amp), 1e-9) * 100.0)
    r.omega_true = w_true
    r.omega_est = float(np.mean(omega_est))
    r.emf_amp = abs(amp)
    r.flux_suggest = abs(amp) / max(abs(w_true), 1e-6)
    r.speed_err_pct = (abs(r.omega_est) - abs(w_true)) / max(abs(w_true), 1e-6) * 100.0
    ang = np.degrees(np.arcsin(np.clip(-np.asarray(esf_d, float) / max(abs(amp), 1e-6), -1.0, 1.0)))
    r.angle_mean_deg = float(np.mean(ang))
    r.angle_rms_deg = float(np.std(ang))
    wd = np.asarray(omega_est, float)
    wd = wd - np.polyval(np.polyfit(tt, wd, 1), tt)
    r.noise_rpm = float(np.std(wd)) / (MCF_RPM_TO_RADS * pole_pairs)
    X = np.vstack([np.ones(n), np.sin(thf), np.cos(thf)]).T
    cw, *_ = np.linalg.lstsq(X, wd, rcond=None)
    r.ripple_rpm_1x = float(np.hypot(cw[1], cw[2])) / (MCF_RPM_TO_RADS * pole_pairs)
    if i_a is not None and i_b is not None:
        r.dc_alpha_a = float(np.linalg.lstsq(X, np.asarray(i_a, float), rcond=None)[0][0])
        r.dc_beta_a = float(np.linalg.lstsq(X, np.asarray(i_b, float), rcond=None)[0][0])
    r.ok = True
    return r


@dataclass
class PllMetrics:
    steady_angle_rms_deg: float = float("nan")
    dyn_peak_deg: float = float("nan")
    noise_rpm: float = float("nan")
    cost: float = float("nan")


def analyze_pll_step(dt: float, sq: np.ndarray, esf_d: np.ndarray, omega_est: np.ndarray, emf_amp: float,
                     pole_pairs: float = 4.0) -> PllMetrics:
    """Angle error and speed noise during a speed-step test: steady part (last 40 % of each half period)
    and dynamic peak (first 35 % after each edge)."""
    out = PllMetrics()
    sq = np.asarray(sq, float)
    edges = find_edges(sq)
    ang = np.degrees(np.arcsin(np.clip(-np.asarray(esf_d, float) / max(emf_amp, 1e-6), -1.0, 1.0)))
    w = np.asarray(omega_est, float)
    steady, noise, peaks = [], [], []
    for k, e in enumerate(edges):
        nxt = edges[k + 1] if k + 1 < len(edges) else len(sq)
        L = nxt - e
        if L < 12:
            continue
        s0 = e + int(0.6 * L)
        seg = ang[s0:nxt]
        steady.append(seg - np.mean(seg))
        ws = w[s0:nxt]
        noise.append(ws - np.polyval(np.polyfit(np.arange(len(ws)), ws, 1), np.arange(len(ws))))
        peaks.append(float(np.max(np.abs(ang[e:e + max(int(0.35 * L), 3)]))))
    if not steady:
        return out
    out.steady_angle_rms_deg = float(np.sqrt(np.mean(np.concatenate(steady) ** 2)))
    out.noise_rpm = float(np.std(np.concatenate(noise))) / (MCF_RPM_TO_RADS * pole_pairs)
    out.dyn_peak_deg = float(np.median(peaks))
    out.cost = out.steady_angle_rms_deg + 0.5 * out.dyn_peak_deg + 0.05 * out.noise_rpm
    return out


@dataclass
class EstResult:
    capture: Optional[Capture] = None
    diag: Optional[EstDiag] = None
    params: Optional[dict] = None
    axis: str = "e"
    table: Optional[list] = None          # PLL tuning candidates


class EstTuner(SpeedTuner):
    """Sensorless estimator tools; the motor runs in normal closed-loop mode."""

    def has_est_params(self) -> bool:
        try:
            return int(self.be.read(FW.EP_MAGIC)) == 0xE57A
        except Exception:                                              # noqa: BLE001
            return False

    def read_est_params(self) -> dict:
        return dict(rs=self.be.read(FW.EP_RS), l0=self.be.read(FW.EP_L0), flux=self.be.read(FW.EP_FLUX),
                    k_esdq=self.be.read(FW.EP_KESDQ), k_vel=self.be.read(FW.EP_KVEL))

    def write_est_params(self, rs=None, l0=None, flux=None, k_esdq=None, k_vel=None, ramp_s: float = 1.0):
        """Write estimator parameters; changes above 4 % are applied in small steps so that the speed
        estimate (which scales with the flux and the model) does not jump while the motor runs."""
        if not self.has_est_params():
            raise TunerAbort("the firmware on the chip has no run-time estimator parameters "
                             "(rebuild and flash the updated firmware first)")
        cur = self.read_est_params()
        new = dict(rs=rs, l0=l0, flux=flux, k_esdq=k_esdq, k_vel=k_vel)
        names = dict(rs=FW.EP_RS, l0=FW.EP_L0, flux=FW.EP_FLUX, k_esdq=FW.EP_KESDQ, k_vel=FW.EP_KVEL)
        for k, v in new.items():
            if v is None or not math.isfinite(v):
                new[k] = cur[k]
        steps = 1
        for k in ("rs", "l0", "flux"):
            steps = max(steps, int(math.ceil(abs(new[k] / cur[k] - 1.0) / 0.04)))
        steps = min(steps, 25)
        for i in range(1, steps + 1):
            f = i / steps
            for k in new:
                self.be.write(names[k], float(cur[k] + (new[k] - cur[k]) * f))
            if steps > 1:
                self._sleep(ramp_s / steps)
                self._watch()

    # ---- session helpers ---------------------------------------------------
    def _est_params(self, sp: SpeedTuneParams) -> dict:
        prm = self._speed_params(sp)
        return prm

    def _diag_factor(self, base_rpm: float) -> int:
        fe = base_rpm / 60.0 * self.motor.pole_pairs
        n = 4900 // (4 * 6)
        return int(np.clip(math.ceil(10.0 / max(fe, 1.0) / (n * TS)), 1, 60))

    def _capture_diag(self, prm: dict) -> EstResult:
        factor = self._diag_factor(prm["base_rpm"])
        cap = self.be.capture([FW.ES_A, FW.ES_B, FW.ESF_D, FW.OMEGA, FW.IAB_A, FW.IAB_B], None, 0.0, True, factor, 0, 6.0,
                              poll_cb=self._watch)
        d = analyze_estimator(cap.dt, cap.data[FW.ES_A], cap.data[FW.ES_B], cap.data[FW.ESF_D], cap.data[FW.OMEGA],
                              self.motor.pole_pairs, cap.data[FW.IAB_A], cap.data[FW.IAB_B])
        res = EstResult(capture=cap, diag=d, params=self.read_est_params() if self.has_est_params() else None)
        if self.on_capture:
            self.on_capture(res)
        return res

    def capture_estimator(self, sp: SpeedTuneParams) -> EstResult:
        try:
            prm = self._est_params(sp)
            self._enter_speed_test(prm)
            return self._capture_diag(prm)
        finally:
            self._leave_test()

    def live_est(self, sp: SpeedTuneParams, poll_commands: Callable[[], list], interval: float = 0.3):
        try:
            prm = self._est_params(sp)
            self._enter_speed_test(prm)
            while True:
                self._check_cancel()
                for cmd in poll_commands():
                    if cmd[0] == "est_params":
                        self.write_est_params(**cmd[1])
                        self.log("live: estimator parameters written")
                self._capture_diag(prm)
                self._sleep(interval)
        finally:
            self._leave_test()

    def _log_diag(self, tag: str, d: EstDiag, flux_param: float):
        self.log(f"[E] {tag}: true speed {d.omega_true / (MCF_RPM_TO_RADS * self.motor.pole_pairs):.0f} rpm, estimate "
                 f"{d.omega_est / (MCF_RPM_TO_RADS * self.motor.pole_pairs):.0f} rpm, "
                 f"EMF {d.emf_amp:.2f} V, flux {d.flux_suggest * 1e3:.3f} mV*s (parameter {flux_param * 1e3:.3f}), "
                 f"angle error {d.angle_mean_deg:+.2f} / {d.angle_rms_deg:.2f} deg (mean / rms), "
                 f"speed noise {d.noise_rpm:.1f} rpm, 1x ripple {d.ripple_rpm_1x:.1f} rpm, "
                 f"DC in i_alpha/i_beta {d.dc_alpha_a * 1e3:+.0f} / {d.dc_beta_a * 1e3:+.0f} mA")

    def calibrate_flux(self, sp: SpeedTuneParams, apply: bool = True, rpms=(1000.0, 1250.0, 1500.0)) -> EstResult:
        """Flux linkage from the back-EMF amplitude and the independently measured rotation rate."""
        if apply and not self.has_est_params():
            raise TunerAbort("no run-time estimator parameters in the firmware on the chip: flash the updated firmware, "
                             "or run the calibration with 'apply' off")
        orig = self.read_est_params() if self.has_est_params() else dict(flux=float("nan"))
        try:
            prm = self._est_params(sp)
            self._enter_speed_test(prm)
            vals = []
            last = None
            for rpm in rpms:
                self.be.write(FW.SPEED, float(rpm))
                self._sleep(2.5)
                self._watch()
                last = self._capture_diag(prm)
                d = last.diag
                if not d.ok:
                    raise TunerAbort(f"[E] flux calibration failed at {rpm:.0f} rpm: {d.message}")
                self._log_diag(f"{rpm:.0f} rpm", d, last.params["flux"] if last.params else float("nan"))
                vals.append(d.flux_suggest)
            flux = float(np.mean(vals))
            spread = float(np.std(vals) / flux * 100.0)
            self.log(f"[E] flux linkage from the three speeds: {flux * 1e3:.3f} mV*s (spread {spread:.1f} %), "
                     f"Ke = {flux * self.motor.pole_pairs:.5f} V/(rad/s mech), parameter was {orig['flux'] * 1e3:.3f} mV*s")
            if apply and abs(flux / orig["flux"] - 1.0) > 0.005:
                self.write_est_params(flux=flux)
                self._sleep(2.5)
                self._watch()
                last = self._capture_diag(prm)
                self._log_diag("after the update", last.diag, flux)
            elif apply:
                self.log("[E] parameter already matches (within 0.5 %), nothing written")
            last.params = self.read_est_params() if self.has_est_params() else None
            last.table = [dict(flux=v) for v in vals]
            return last
        except Exception:
            try:
                self.write_est_params(**orig)
                self.log("[E] aborted, estimator parameters restored")
            except Exception as exc:                                  # noqa: BLE001
                self.log(f"[E] could not restore the parameters: {exc}")
            raise
        finally:
            self._leave_test()

    def tune_pll(self, sp: SpeedTuneParams, scales=(0.5, 0.7, 1.0, 1.4, 2.0), apply: bool = True) -> EstResult:
        """Scan the two PLL filter poles together, judge by angle error (steady / dynamic) and speed noise."""
        orig = self.read_est_params()
        try:
            prm = self._est_params(sp)
            self._enter_speed_test(prm)
            ref = self._capture_diag(prm)                        # amplitude of the back-EMF
            if not ref.diag.ok:
                raise TunerAbort(f"[E] {ref.diag.message}")
            amp = ref.diag.emf_amp
            self._log_diag("reference", ref.diag, orig["flux"])
            self._start_speed_perturbation(prm)
            table = []
            for s in scales:
                ke, kv = orig["k_esdq"] * s, orig["k_vel"] * s
                self.write_est_params(k_esdq=ke, k_vel=kv)
                self._sleep(0.6)
                first = len(table) == 0
                cap = self._capture_pll(prm, start=first)
                m = analyze_pll_step(cap.dt, cap.data[FW.SQ_VALUE], cap.data[FW.ESF_D], cap.data[FW.OMEGA], amp,
                                     self.motor.pole_pairs)
                table.append(dict(scale=s, k_esdq=ke, k_vel=kv, steady=m.steady_angle_rms_deg, dyn=m.dyn_peak_deg,
                                  noise=m.noise_rpm, cost=m.cost))
                self.log(f"[E] filters x{s:.2f} (e_dq {ke:.0f}, speed {kv:.0f} rad/s): steady angle error "
                         f"{m.steady_angle_rms_deg:.2f} deg rms, dynamic peak {m.dyn_peak_deg:.1f} deg, "
                         f"speed noise {m.noise_rpm:.1f} rpm, cost {m.cost:.2f}")
            good = [r for r in table if math.isfinite(r["cost"])]
            if not good:
                raise TunerAbort("[E] no usable data in the PLL scan")
            best = min(good, key=lambda r: r["cost"])
            for _round in range(2):                               # the optimum is on the grid edge: look one step further
                lo, hi = min(r["scale"] for r in good), max(r["scale"] for r in good)
                if best["scale"] == lo:
                    s = lo * 0.7
                elif best["scale"] == hi:
                    s = hi * 1.4
                else:
                    break
                ke, kv = orig["k_esdq"] * s, orig["k_vel"] * s
                lim = self.lim.write
                if ke < lim[FW.EP_KESDQ][0] or kv < lim[FW.EP_KVEL][0] or ke > lim[FW.EP_KESDQ][1] or kv > lim[FW.EP_KVEL][1]:
                    self.log("[E] the optimum is at the limit of the allowed filter range")
                    break
                self.write_est_params(k_esdq=ke, k_vel=kv)
                self._sleep(0.6)
                cap = self._capture_pll(prm, start=False)
                m = analyze_pll_step(cap.dt, cap.data[FW.SQ_VALUE], cap.data[FW.ESF_D], cap.data[FW.OMEGA], amp,
                                     self.motor.pole_pairs)
                table.append(dict(scale=s, k_esdq=ke, k_vel=kv, steady=m.steady_angle_rms_deg, dyn=m.dyn_peak_deg,
                                  noise=m.noise_rpm, cost=m.cost))
                self.log(f"[E] extension: filters x{s:.2f} (e_dq {ke:.0f}, speed {kv:.0f} rad/s): steady angle error "
                         f"{m.steady_angle_rms_deg:.2f} deg rms, dynamic peak {m.dyn_peak_deg:.1f} deg, "
                         f"speed noise {m.noise_rpm:.1f} rpm, cost {m.cost:.2f}")
                good = [r for r in table if math.isfinite(r["cost"])]
                best = min(good, key=lambda r: r["cost"])
            self.be.write(FW.SQ_VALUE, 0)
            self.be.write(FW.SQ_VEL, 0)
            if apply:
                self.write_est_params(k_esdq=best["k_esdq"], k_vel=best["k_vel"])
                self.log(f"[E] best: filters x{best['scale']:.2f} -> e_dq pole {best['k_esdq']:.0f} rad/s, "
                         f"speed pole {best['k_vel']:.0f} rad/s")
            else:
                self.write_est_params(k_esdq=orig["k_esdq"], k_vel=orig["k_vel"])
            self._sleep(1.5)
            res = self._capture_diag(prm)
            res.table = table
            return res
        except Exception:
            try:
                self.write_est_params(**orig)
                self.log("[E] aborted, estimator parameters restored")
            except Exception as exc:                                  # noqa: BLE001
                self.log(f"[E] could not restore the parameters: {exc}")
            raise
        finally:
            self._leave_test()

    def _capture_pll(self, prm: dict, start: bool) -> Capture:
        be = self.be
        chans = [FW.ESF_D, FW.OMEGA, FW.OMEGA_CMD]

        def start_cb():
            if start:
                be.write(FW.SQ_COUNT, 0)
                be.write(FW.SQ_VALUE, 1)

        n_samples = 4900 // (4 * len(chans) + 2)
        half_cycles = max(int(round(prm["halfperiod_s"] * ISR_HZ)), 20)
        factor = max(1, math.ceil(4 * half_cycles / n_samples))
        return be.capture(chans, FW.SQ_VALUE, 0.0, True, factor, 20, 4.0 + 8 * prm["halfperiod_s"],
                          start_cb=start_cb, poll_cb=self._watch)


# ---------------------------------------------------------------------------
# complete motor measurement (R, L, back-EMF constant, inertia, friction, damping)
# ---------------------------------------------------------------------------
@dataclass
class FrictionResult:
    points: list                      # [(speed rpm mechanical, mean iq [A], std [A])]
    intercept_a: float                # iq at zero speed [A]
    slope_a_per_rads: float           # d(iq) / d(w_mech) [A per rad/s]
    kt: float
    tf: float                         # Coulomb friction torque [N*m]
    b: float                          # viscous damping [N*m*s/rad]
    resid_a: float
    rejected: Optional[list] = None   # indices of speeds rejected as outliers
    axis: str = "f"


COG_NH = 12


@dataclass
class CoggingResult:
    """Periodic (speed-synchronous) torque disturbance: cogging, current-offset ripple ... as harmonics of the electrical angle.

    coef[h-1] = a_h + j*b_h  [A]   compensation table:  iq_ff = sum_h a_h cos(h*theta) + b_h sin(h*theta)
    The disturbance torque is  T(theta) = -Kt * iq_ff(theta)."""
    speed_rpm: float = float("nan")
    coef: Optional[np.ndarray] = None
    kt: float = float("nan")
    pp_nm: float = float("nan")                  # peak-to-peak torque of the identified disturbance
    ripple_before: float = float("nan")          # speed ripple at the harmonics (sum of amplitudes / speed) without / with
    ripple_after: float = float("nan")
    passes: Optional[list] = None
    clipped: bool = False
    rho_off: Optional[np.ndarray] = None         # demodulated speed ripple per harmonic [rad/s el] without compensation
    rho_on: Optional[np.ndarray] = None          # ... with the table
    w_el: float = float("nan")                   # electrical speed during the measurement [rad/s]
    p: float = 4.0

    def speed_ripple_curve(self, rho: np.ndarray, n: int = 720):
        """speed ripple [rpm mech] over one electrical revolution from the demodulated harmonics"""
        th = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        w = np.zeros(n)
        for h in range(1, COG_NH + 1):
            w += rho[h - 1].real * np.cos(h * th) + rho[h - 1].imag * np.sin(h * th)
        return th, w * 60.0 / (2.0 * math.pi * self.p)

    def ripple_pp_rpm(self, rho: np.ndarray) -> float:
        _, w = self.speed_ripple_curve(rho)
        return float(np.max(w) - np.min(w))

    def harmonics_mnm(self) -> np.ndarray:
        return np.abs(self.coef) * self.kt * 1e3

    def torque_curve(self, n: int = 720):
        th = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        t = np.zeros(n)
        for h in range(1, COG_NH + 1):
            c = self.coef[h - 1]
            t += -self.kt * (c.real * np.cos(h * th) + c.imag * np.sin(h * th))
        return th, t

    def table(self) -> list:
        out = []
        for c in self.coef:
            out += [float(c.real), float(c.imag)]
        return out

    def dominant(self) -> Tuple[int, float]:
        m = self.harmonics_mnm()
        h = int(np.argmax(m))
        return h + 1, float(m[h])


@dataclass
class MotorMeasurement:
    cogging: Optional[CoggingResult] = None
    pole_pairs: float = 4.0
    r_phase: float = float("nan")      # line-to-neutral (wye) [ohm]
    r_phase_sd: float = float("nan")
    ld: float = float("nan")           # line-to-neutral [H]
    ld_sd: float = float("nan")
    lq: float = float("nan")
    lq_sd: float = float("nan")
    flux_e: float = float("nan")       # V*s/rad electrical, phase peak
    flux_sd: float = float("nan")
    inertia: float = float("nan")      # kg*m^2
    inertia_sd: float = float("nan")
    tf: float = float("nan")           # N*m
    b: float = float("nan")            # N*m*s/rad
    friction: Optional[FrictionResult] = None

    # phase-to-phase quantities of a wye connected winding
    @property
    def r_pp(self) -> float: return 2.0 * self.r_phase
    @property
    def l_pp_d_mh(self) -> float: return 2.0 * self.ld * 1e3
    @property
    def l_pp_q_mh(self) -> float: return 2.0 * self.lq * 1e3
    @property
    def l_pp_mean_mh(self) -> float: return (self.ld + self.lq) * 1e3
    @property
    def ke_phase_peak_per_krpm(self) -> float: return self.flux_e * self.pole_pairs * (2.0 * math.pi / 60.0) * 1000.0
    @property
    def ke_ll_peak_per_krpm(self) -> float: return math.sqrt(3.0) * self.ke_phase_peak_per_krpm
    @property
    def ke_ll_rms_per_krpm(self) -> float: return self.ke_ll_peak_per_krpm / math.sqrt(2.0)
    @property
    def kt(self) -> float: return 1.5 * self.pole_pairs * self.flux_e

    def rows(self) -> list:
        """(parameter, value, unit, note) for the GUI table / report."""
        def f(v, d): return "n/a" if not math.isfinite(v) else f"{v:.{d}f}"
        return [
            ("Phase-to-phase resistance", f(self.r_pp, 4), "ohm", f"line-to-neutral {f(self.r_phase, 4)} ohm, spread {f(self.r_phase_sd * 2, 4)}"),
            ("Phase-to-phase inductance, d axis (rotor aligned)", f(self.l_pp_d_mh, 3), "mH", f"line-to-neutral {f(self.ld * 1e6, 1)} uH"),
            ("Phase-to-phase inductance, q axis", f(self.l_pp_q_mh, 3), "mH", f"line-to-neutral {f(self.lq * 1e6, 1)} uH"),
            ("Phase-to-phase inductance, mean (Ld + Lq)", f(self.l_pp_mean_mh, 3), "mH", "what an LCR meter shows on average"),
            ("BEMF constant, line-to-line peak", f(self.ke_ll_peak_per_krpm, 3), "V/kRPM", f"RMS {f(self.ke_ll_rms_per_krpm, 3)} V/kRPM; phase peak {f(self.ke_phase_peak_per_krpm, 3)} V/kRPM"),
            ("Torque constant", f(self.kt * 1e3, 2), "mNm/A", f"flux linkage {f(self.flux_e * 1e3, 3)} mV*s/rad el, spread {f(self.flux_sd * 1e3, 3)}"),
            ("Inertia", f(self.inertia * 1e6, 2), "x1e-6 kg*m^2", f"{f(self.inertia, 7)} kg*m^2 = {f(self.inertia * 1e7, 1)} g*cm^2, spread {f(self.inertia_sd * 1e6, 2)}"),
            ("Friction (Coulomb)", f(self.tf * 1e3, 3), "mNm", "torque at zero speed extrapolated from the unloaded run"),
            ("Damping (viscous)", f(self.b * 1e6, 2), "uNm*s/rad", f"= {f(self.b * 1e3 * (2 * math.pi / 60) * 1000, 3)} mNm/kRPM"),
        ] + self.cogging_rows()

    def cogging_rows(self) -> list:
        c = self.cogging
        if c is None or c.coef is None:
            return []
        h, a = c.dominant()
        rows = [("Cogging / periodic torque, peak-to-peak", f"{c.pp_nm * 1e3:.2f}", "mNm",
                 f"dominant harmonic {h} of the electrical angle ({a:.2f} mNm), identified at {c.speed_rpm:.0f} rpm"
                 + ("; table clipped" if c.clipped else ""))]
        if math.isfinite(c.ripple_before) and math.isfinite(c.ripple_after):
            rows.append(("Speed ripple at the harmonics, without / with compensation", f"{c.ripple_before * 100:.3f}", "% of speed",
                         f"{c.ripple_after * 100:.3f} % with the identified table"))
        if c.rho_off is not None and c.rho_on is not None:
            rows.append(("Speed ripple peak-to-peak, without compensation", f"{c.ripple_pp_rpm(c.rho_off):.2f}", "rpm",
                         f"{c.ripple_pp_rpm(c.rho_on):.2f} rpm with compensation"))
        return rows


class MotorIdTuner(EstTuner):
    """Measures the motor parameters with the same safety envelope as the tuning tools."""

    # ---- R and L (rotor locked) --------------------------------------
    def _measure_r_dc(self, prm: dict, n_avg: int = 24) -> Optional[float]:
        """Winding resistance from a DC current ramp on the aligned d axis (up and down, averaged).

        A step perturbation hardly shows R of a low-resistance motor: R*i is some tens of mV, buried under the
        dead-time drop and the noise.  The steady-state slope of voltage over current across a wide current range
        (dead-time drop modelled, see fit_r_dc) is far better conditioned and fixes R for the dynamic fits.
        """
        be = self.be
        top = min(self.lim.max_bias_a, max(prm["bias_a"], 0.33 * self.motor.rated_current))
        lv = top * np.array([0.03, 0.08, 0.15, 0.3, 0.5, 0.7, 0.85, 1.0])
        seq = list(lv) + list(lv[::-1])
        cur = {float(x): [] for x in lv}
        vol = {float(x): [] for x in lv}
        for x in seq:
            be.write(FW.IREF_D, float(x))
            self._sleep(0.35)
            self._watch()
            ii, vv = [], []
            for _ in range(n_avg):
                ii.append(float(be.read(FW.I_D)))
                vv.append(float(be.read(FW.V_D)))
            cur[float(x)].append(float(np.mean(ii)))
            vol[float(x)].append(float(np.mean(vv)))
        be.write(FW.IREF_D, float(prm["bias_a"]))
        self._sleep(0.5)                                   # rotor re-aligns on the d axis
        xs = np.array([np.mean(cur[k]) for k in cur])
        ys = np.array([np.mean(vol[k]) for k in vol])
        r, err, sc = fit_r_dc(xs, ys)
        if not (math.isfinite(r) and 0.002 <= r <= 50.0):
            self.log(f"[M] DC resistance ramp not usable (fit {r}); R is taken from the step response")
            return None
        self.log(f"[M] DC resistance ramp 0 - {top:.1f} A: R = {r:.4f} ohm (dead-time width {sc:.2f} A, residual {err * 1e3:.0f} mV)")
        return float(r)

    def _condition_loop(self, axis: str, prm: dict, bw_hz: float = 300.0, rounds: int = 3):
        """Make the current loop slow enough to resolve L.

        With the stock gains (Kp = 0.25 V/A) a low-inductance motor answers a step in one or two control periods
        (tau = L / (Kp + R) < 2 samples): di/dt is then a single sample and L*di/dt is invisible next to the noise.
        The gains are set to a bandwidth of bw_hz for the identified plant (pole-zero design) and the capture is
        repeated until the closed-loop time constant spans at least 4 control periods.
        """
        d = axis == "d"
        for rnd in range(rounds):
            g = self.read_gains()
            kp, ki = (g["kp_d"], g["ki_d"]) if d else (g["kp_q"], g["ki_q"])
            self._start_perturbation(axis, prm)
            self._sleep(0.1)
            res = self._evaluate(axis, self._capture(axis, prm, start=(rnd == 0)))
            i = res.ident
            if i is not None and i.ok:
                r = self.r_lock or i.r
                tau = i.l / max(kp + r, 1e-6)
                kp_n, ki_n = design_pi(r, i.l, bw_hz)
                if tau >= 4.0 * TS or abs(kp_n - kp) < 0.1 * kp:
                    return
                self.log(f"[M] {axis.upper()} loop too fast for L = {i.l * 1e6:.1f} uH (tau {tau * 1e6:.0f} us): "
                         f"measurement gains Kp = {kp_n:.4f}, Ki = {ki_n:.1f}")
            else:
                kp_n, ki_n = 0.3 * kp, 0.3 * ki
                self.log(f"[M] {axis.upper()} identification failed at Kp = {kp:.4f}, retrying with lower gains")
            kp_n = float(np.clip(kp_n, 0.005, self.lim.write[FW.KP_D][1]))
            ki_n = float(np.clip(ki_n, 0.5, self.lim.write[FW.KI_D][1]))
            self.write_gains(axis, kp_n, ki_n)
            self._sleep(0.1)

    def measure_rl(self, tp: TuneParams, repeats: int = 3) -> dict:
        self.loop_delay_s = tp.loop_delay_us * 1e-6
        self.q_mode = "locked"
        self.r_known = None
        self.l_known = None
        self.r_lock = None
        out = dict(r=[], ld=[], lq=[])
        g0 = self.read_gains()
        try:
            for axis in ("d", "q"):
                try:
                    prm = self._params(axis, tp)
                    if not tp.halfperiod_s:
                        prm["halfperiod_s"] = min(prm["halfperiod_s"], 2.5e-3)   # <= 2.5 ms: every control period is captured
                    self._enter_test(axis, prm)
                    if axis == "d":
                        self.r_lock = self._measure_r_dc(prm)
                    self._condition_loop(axis, prm)
                    self._start_perturbation(axis, prm)
                    for k in range(repeats):
                        cap = self._capture(axis, prm, start=(k == 0))
                        res = self._evaluate(axis, cap)
                        i = res.ident
                        if i is None or not i.ok:
                            self.log(f"[M] {axis.upper()} capture {k + 1}: identification failed ({i.message if i else 'no data'})")
                            continue
                        self.log(f"[M] {axis.upper()} capture {k + 1}: R = {i.r:.4f} ohm, L = {i.l * 1e6:.1f} uH")
                        if axis == "d":
                            out["r"].append(i.r)
                            out["ld"].append(i.l)
                        else:
                            out["lq"].append(i.l)
                        self._sleep(0.1)
                finally:
                    self._leave_test()
                if axis == "d" and out["r"]:
                    self.r_known = float(np.mean(out["r"]))
                    self.l_known = float(np.mean(out["ld"])) if out["ld"] else None
        finally:
            self.r_lock = None
            for ax, (kp, ki) in (("d", (g0["kp_d"], g0["ki_d"])), ("q", (g0["kp_q"], g0["ki_q"]))):
                try:
                    self.write_gains(ax, kp, ki)               # leave the controller as it was found
                except Exception as exc:                        # noqa: BLE001
                    self.log(f"[M] could not restore the {ax} gains: {exc}")
        if not out["r"] or not out["ld"] or not out["lq"]:
            raise TunerAbort("[M] R / L measurement failed: not enough valid captures")
        return out

    # ---- back-EMF constant ---------------------------------------------
    def measure_bemf(self, sp: SpeedTuneParams, rpms=(1000.0, 1250.0, 1500.0)) -> list:
        res = self.calibrate_flux(sp, apply=False, rpms=rpms)
        return [row["flux"] for row in res.table]

    # ---- friction and damping ------------------------------------------
    def measure_friction(self, sp: SpeedTuneParams, flux_e: float, rpms=(1000.0, 1250.0, 1500.0, 1750.0, 2000.0),
                         reps: int = 3) -> FrictionResult:
        """Steady unloaded iq against speed:  Kt*iq = Tf + B*w_mech  (all mechanical losses lumped)."""
        p = self.motor.pole_pairs
        kt = 1.5 * p * flux_e
        try:
            prm = self._est_params(sp)
            prm["base_rpm"] = float(rpms[0])
            self._enter_speed_test(prm)
            pts = []
            for rpm in rpms:
                self.be.write(FW.SPEED, float(rpm))
                self._sleep(5.0)                                    # the speed loop and the thermal state settle
                self._watch()
                iqs, ws = [], []
                for _ in range(reps):
                    chans = [FW.I_Q, FW.OMEGA, FW.V_Q]
                    cap = self.be.capture(chans, None, 0.0, True, 40, 0, 8.0, poll_cb=self._watch)
                    iqs.append(float(np.mean(cap.data[FW.I_Q])))
                    ws.append(float(np.mean(cap.data[FW.OMEGA])))
                    self._sleep(0.3)
                w_mech = float(np.median(ws)) / p
                pts.append((w_mech * 60.0 / (2.0 * math.pi), float(np.median(iqs)), float(np.max(iqs) - np.min(iqs))))
                self.log(f"[M] {pts[-1][0]:.0f} rpm: iq = {pts[-1][1]:.3f} A (median of {reps}, range {pts[-1][2] * 1e3:.0f} mA)")
            x = np.array([q[0] for q in pts]) * 2.0 * math.pi / 60.0
            y = np.array([q[1] for q in pts])
            keep = np.ones(len(x), bool)
            for _ in range(2):                                        # reject at most two outlying speeds
                if keep.sum() <= 3:
                    break
                slope, icpt = np.polyfit(x[keep], y[keep], 1)
                res = y - (icpt + slope * x)
                mad = max(float(np.median(np.abs(res[keep] - np.median(res[keep])))), 2e-3)
                worst = int(np.argmax(np.where(keep, np.abs(res), 0.0)))
                if abs(res[worst]) > 5.0 * mad and abs(res[worst]) > 0.02:
                    self.log(f"[M] {pts[worst][0]:.0f} rpm rejected as an outlier ({res[worst] * 1e3:+.0f} mA from the fit)")
                    keep[worst] = False
                else:
                    break
            slope, icpt = np.polyfit(x[keep], y[keep], 1)
            resid = float(np.sqrt(np.mean((y[keep] - (icpt + slope * x[keep])) ** 2)))
            fr = FrictionResult(points=pts, intercept_a=float(icpt), slope_a_per_rads=float(slope), kt=kt,
                                tf=float(kt * icpt), b=float(kt * slope), resid_a=resid,
                                rejected=[int(i) for i in np.nonzero(~keep)[0]])
            self.log(f"[M] iq = {icpt:.3f} A + {slope * 1e3:.3f} mA per rad/s  ->  Coulomb friction {fr.tf * 1e3:.2f} mNm, "
                     f"damping {fr.b * 1e6:.1f} uNm*s/rad (fit residual {resid * 1e3:.0f} mA)")
            if self.on_capture:
                self.on_capture(fr)
            return fr
        finally:
            self._leave_test()

    # ---- inertia ---------------------------------------------------------
    def measure_inertia(self, sp: SpeedTuneParams, flux_e: float, repeats: int = 3) -> list:
        """J = p*Kt/a with Kt = 1.5*p*lambda; a = torque gain identified from speed steps (gains unchanged)."""
        p = self.motor.pole_pairs
        try:
            prm = self._speed_params(sp)
            self._enter_speed_test(prm)
            self._start_speed_perturbation(prm)
            js = []
            for k in range(repeats):
                cap = self._capture_speed(prm, start=(k == 0))
                res = self._evaluate_speed(cap, prm)
                i = res.ident
                if i is None or not i.ok:
                    self.log(f"[M] speed step {k + 1}: identification failed ({i.message if i else 'no data'})")
                    continue
                j = 1.5 * p ** 2 * flux_e / i.a
                js.append(j)
                self.log(f"[M] speed step {k + 1}: torque gain a = {i.a:.0f} (rad/s el)/s per A -> J = {j:.3e} kg*m^2")
                self._sleep(0.2)
            if not js:
                raise TunerAbort("[M] inertia measurement failed: no valid speed step")
            return js
        finally:
            self._leave_test()

    # ---- cogging / periodic torque ripple ---------------------------------
    def measure_cogging(self, sp: SpeedTuneParams, flux_e: float, rpm: float = 300.0, t_meas: float = 8.0,
                        a_test: float = 0.03, iters: int = 2) -> CoggingResult:
        """Speed-synchronous torque disturbance, identified at a low speed by demodulating the speed ripple.

        The firmware accumulates  sum(speed ripple * cos / sin(h*theta))  for h = 1 ... 12 (mcf.cog.rc / rs).  With the table
        (a + j b) the demodulated ripple is  rho = rho0 + g* (a + j b):  rho0 = disturbance, g* = plant response to a table entry.
        1. table = 0 -> rho0       2. table = a_test -> g* = (rho1 - rho0) / a_test       3. table = -rho0 / g*, then residual
        corrections  table -= rho / g*  (the same plant for the correction and for the disturbance, so phase and gain errors
        of g* only slow the convergence)."""
        p = self.motor.pole_pairs
        kt = 1.5 * p * flux_e
        be = self.be
        res = CoggingResult(speed_rpm=float(rpm), kt=kt, passes=[])
        try:
            if int(be.read(FW.COG_MAGIC)) != 0xC06A:
                raise TunerAbort("[M] the firmware on the chip has no cogging block (mcf.cog): build and flash the current harness firmware")
        except KeyError:
            raise TunerAbort("[M] the firmware has no cogging block (mcf.cog): build and flash the current harness firmware")
        w_el = rpm * MCF_RPM_TO_RADS * p
        try:
            prm = self._est_params(sp)
            prm["base_rpm"] = float(rpm)
            self._enter_speed_test(prm)
            be.write(FW.COG_GAIN, 1.0)
            be.write(FW.COG_MINRPM, float(min(120.0, 0.5 * rpm)))

            def put(coef):
                for h in range(1, COG_NH + 1):
                    c = coef[h - 1]
                    be.write(FW.cog_a(h), float(c.real))
                    be.write(FW.cog_b(h), float(c.imag))

            def measure(label: str) -> np.ndarray:
                for h in range(1, COG_NH + 1):                          # reset the accumulators
                    be.write(FW.cog_rc(h), 0)
                    be.write(FW.cog_rs(h), 0)
                be.write(FW.COG_N, 0)
                be.write(FW.COG_ACC, 1)
                end = time.time() + t_meas
                while time.time() < end:
                    self._sleep(0.25)
                    self._watch()
                be.write(FW.COG_ACC, 0)
                n = float(be.read(FW.COG_N))
                if n < 1000:
                    raise TunerAbort(f"[M] cogging {label}: no samples accumulated (is the speed above {be.read(FW.COG_MINRPM):.0f} rpm?)")
                rho = np.array([2.0 * (be.read(FW.cog_rc(h)) + 1j * be.read(FW.cog_rs(h))) / n for h in range(1, COG_NH + 1)])
                return rho

            def rel(rho):                                              # sum of the ripple amplitudes relative to the speed
                return float(np.sum(np.abs(rho)) / w_el)

            zero = np.zeros(COG_NH, complex)
            put(zero)
            self._sleep(1.0)
            self.log(f"[M] cogging at {rpm:.0f} rpm: disturbance ({t_meas:.0f} s) ...")
            rho0 = measure("disturbance")
            res.ripple_before = rel(rho0)
            put(np.full(COG_NH, a_test, complex))
            self._sleep(1.0)
            self.log("[M] cogging: response to a test table ...")
            rho1 = measure("test table")
            gstar = (rho1 - rho0) / a_test
            weak = np.abs(gstar) < 1e-3
            if np.all(weak):
                raise TunerAbort("[M] cogging: the speed does not respond to the test table (estimator not following?)")
            gstar = np.where(weak, 1e-3, gstar)
            coef = -rho0 / gstar
            lim = self.lim.cog_coef_max_a
            for it in range(iters):
                big = np.abs(coef) > lim
                if np.any(big):
                    res.clipped = True
                    coef = np.where(big, coef / np.abs(coef) * lim, coef)
                put(coef)
                self._sleep(1.0)
                rho2 = measure(f"pass {it + 1}")
                res.passes.append(rel(rho2))
                self.log(f"[M] cogging pass {it + 1}: speed ripple at the harmonics {rel(rho2) * 100:.3f} % of the speed "
                         f"(without compensation {res.ripple_before * 100:.3f} %)")
                if it < iters - 1:
                    coef = coef - rho2 / gstar
                res.ripple_after = rel(rho2)
            res.coef = coef
            res.rho_off, res.rho_on = rho0, rho2
            res.w_el, res.p = float(w_el), float(p)
            th, t = res.torque_curve()
            res.pp_nm = float(np.max(t) - np.min(t))
            h, a = res.dominant()
            self.log(f"[M] cogging / periodic torque: {res.pp_nm * 1e3:.2f} mNm peak-to-peak, dominant harmonic {h} ({a:.2f} mNm)")
            if self.on_capture:
                self.on_capture(res)
            return res
        finally:
            try:
                be.write(FW.COG_ACC, 0)
            except Exception:                                          # noqa: BLE001
                pass
            self._leave_test()

    def set_cogging_gain(self, gain: float):
        """Compensation on (1) / off (0) on the running target; takes effect within a millisecond."""
        if int(self.be.read(FW.COG_MAGIC)) != 0xC06A:
            raise TunerAbort("the firmware has no cogging block (mcf.cog)")
        self.be.write(FW.COG_GAIN, float(gain))

    def cogging_gain(self) -> float:
        return float(self.be.read(FW.COG_GAIN))

    def compare_cogging(self, sp: SpeedTuneParams, flux_e: float, res: Optional[CoggingResult] = None,
                        rpm: Optional[float] = None, t_meas: float = 8.0) -> CoggingResult:
        """A / B measurement: the speed ripple at the harmonics with the table switched off and on, at the same speed.

        The table of `res` (the last identification) is written to the target first; without `res` the table already in the
        target is used."""
        be = self.be
        p = self.motor.pole_pairs
        if int(be.read(FW.COG_MAGIC)) != 0xC06A:
            raise TunerAbort("[M] the firmware has no cogging block (mcf.cog)")
        rpm = float(rpm if rpm else (res.speed_rpm if res is not None and math.isfinite(res.speed_rpm) else 300.0))
        if res is None:
            res = CoggingResult(speed_rpm=rpm, kt=1.5 * p * flux_e, coef=np.array(
                [be.read(FW.cog_a(h)) + 1j * be.read(FW.cog_b(h)) for h in range(1, COG_NH + 1)]), passes=[])
        g0 = float(be.read(FW.COG_GAIN))
        w_el = rpm * MCF_RPM_TO_RADS * p
        try:
            prm = self._est_params(sp)
            prm["base_rpm"] = rpm
            self._enter_speed_test(prm)
            be.write(FW.COG_MINRPM, float(min(120.0, 0.5 * rpm)))
            for h in range(1, COG_NH + 1):
                be.write(FW.cog_a(h), float(res.coef[h - 1].real))
                be.write(FW.cog_b(h), float(res.coef[h - 1].imag))
            out = {}
            for label, gain in (("without compensation", 0.0), ("with compensation", 1.0)):
                be.write(FW.COG_GAIN, gain)
                self._sleep(1.5)
                for h in range(1, COG_NH + 1):
                    be.write(FW.cog_rc(h), 0)
                    be.write(FW.cog_rs(h), 0)
                be.write(FW.COG_N, 0)
                be.write(FW.COG_ACC, 1)
                end = time.time() + t_meas
                while time.time() < end:
                    self._sleep(0.25)
                    self._watch()
                be.write(FW.COG_ACC, 0)
                n = float(be.read(FW.COG_N))
                if n < 1000:
                    raise TunerAbort("[M] cogging comparison: no samples accumulated")
                out[gain] = np.array([2.0 * (be.read(FW.cog_rc(h)) + 1j * be.read(FW.cog_rs(h))) / n for h in range(1, COG_NH + 1)])
                self.log(f"[M] speed ripple {label}: {float(np.sum(np.abs(out[gain])) / w_el) * 100:.3f} % of the speed")
            res.rho_off, res.rho_on = out[0.0], out[1.0]
            res.ripple_before, res.ripple_after = float(np.sum(np.abs(out[0.0])) / w_el), float(np.sum(np.abs(out[1.0])) / w_el)
            res.w_el, res.p, res.speed_rpm = float(w_el), float(p), rpm
            self.log(f"[M] speed ripple peak-to-peak {res.ripple_pp_rpm(res.rho_off):.2f} rpm -> {res.ripple_pp_rpm(res.rho_on):.2f} rpm "
                     f"with compensation")
            if self.on_capture:
                self.on_capture(res)
            return res
        finally:
            try:
                be.write(FW.COG_ACC, 0)
                be.write(FW.COG_GAIN, g0)
            except Exception:                                          # noqa: BLE001
                pass
            self._leave_test()

    # ---- everything ------------------------------------------------------
    def measure_all(self, tp: TuneParams, sp: SpeedTuneParams, repeats: int = 3,
                    rpms=(1000.0, 1250.0, 1500.0, 1750.0, 2000.0), steps=("rl", "bemf", "friction", "inertia"),
                    on_partial: Optional[Callable[[MotorMeasurement], None]] = None,
                    prior: Optional[MotorMeasurement] = None, cog_rpm: float = 300.0, cog_time: float = 8.0) -> MotorMeasurement:
        m = prior or MotorMeasurement()
        m.pole_pairs = self.motor.pole_pairs

        def emit():
            if on_partial:
                on_partial(m)
        if "rl" in steps:
            self.log("[M] --- phase resistance and inductance (rotor locked) ---")
            r = self.measure_rl(tp, repeats)
            m.r_phase, m.r_phase_sd = float(np.mean(r["r"])), float(np.std(r["r"]))
            m.ld, m.ld_sd = float(np.mean(r["ld"])), float(np.std(r["ld"]))
            m.lq, m.lq_sd = float(np.mean(r["lq"])), float(np.std(r["lq"]))
            emit()
        if "bemf" in steps:
            self.log("[M] --- back-EMF constant ---")
            fl = self.measure_bemf(sp, rpms[:3] if len(rpms) >= 3 else rpms)
            m.flux_e, m.flux_sd = float(np.mean(fl)), float(np.std(fl))
            emit()
        flux = m.flux_e if math.isfinite(m.flux_e) else MCF_FLUX_E
        if "friction" in steps:
            self.log("[M] --- friction and damping ---")
            fr = self.measure_friction(sp, flux, rpms)
            m.friction, m.tf, m.b = fr, fr.tf, fr.b
            emit()
        if "inertia" in steps:
            self.log("[M] --- inertia ---")
            js = self.measure_inertia(sp, flux, repeats)
            m.inertia, m.inertia_sd = float(np.mean(js)), float(np.std(js))
            emit()
        if "cogging" in steps:
            self.log("[M] --- cogging / periodic torque ripple ---")
            m.cogging = self.measure_cogging(sp, flux, cog_rpm, cog_time)
            emit()
        return m

    # ---- turnkey: measure + tune everything with one call -----------------
    def snapshot_params(self) -> dict:
        """Controller and estimator values on the target (used for before/after and for the restore)."""
        snap = dict(self.read_gains())
        snap.update(self.read_speed_gains())
        if self.has_est_params():
            snap.update({f"est_{k}": v for k, v in self.read_est_params().items()})
        return snap

    def _restore_snapshot(self, snap: dict):
        """Write a snapshot back (motor stopped first). Never raises; ignores the STOP flag for the writes."""
        was_cancel, self.cancel = self.cancel, False
        try:
            self.safe_state()
            for name, key in ((FW.KP_D, "kp_d"), (FW.KI_D, "ki_d"), (FW.KP_Q, "kp_q"), (FW.KI_Q, "ki_q"),
                              (FW.KP_W, "kp_w"), (FW.KI_W, "ki_w"), (FW.EP_RS, "est_rs"), (FW.EP_L0, "est_l0"),
                              (FW.EP_FLUX, "est_flux"), (FW.EP_KESDQ, "est_k_esdq"), (FW.EP_KVEL, "est_k_vel")):
                if key in snap:
                    try:
                        self.be.write(name, float(snap[key]))
                    except Exception as exc:                           # noqa: BLE001
                        self.log(f"[T] restore {name} failed: {exc}")
            self.log("[T] controller and estimator values restored to the state before the turnkey run")
        finally:
            self.cancel = was_cancel

    def _apply_model(self, m: MotorMeasurement) -> str:
        """Measured Rs, L0 = (Ld+Lq)/2 and flux -> estimator model (values outside the allowed range are skipped)."""
        if not self.has_est_params():
            raise TurnkeySkip("firmware has no run-time estimator parameters")
        cand = dict(rs=(m.r_phase, FW.EP_RS), l0=(0.5 * (m.ld + m.lq), FW.EP_L0), flux=(m.flux_e, FW.EP_FLUX))
        new = {}
        for k, (v, name) in cand.items():
            lo, hi = self.lim.write[name]
            if math.isfinite(v) and lo <= v <= hi:
                new[k] = float(v)
            else:
                self.log(f"[T] measured {k} = {v:.6g} not used (missing or outside {lo:g} ... {hi:g})")
        if not new:
            raise TurnkeySkip("no measured value usable for the estimator model")
        self.write_est_params(**new)
        self.log("[T] estimator model written: " + ", ".join(f"{k} = {v:.6g}" for k, v in new.items()))
        units = dict(rs=(1.0, "ohm"), l0=(1e6, "uH"), flux=(1e3, "mV*s"))
        return ", ".join(f"{k} {v * units[k][0]:.4g} {units[k][1]}" for k, v in new.items())

    def turnkey(self, tp: TuneParams, sp: SpeedTuneParams, est_sp: Optional[SpeedTuneParams] = None,
                repeats: int = 3, rpms=(1000.0, 1250.0, 1500.0, 1750.0, 2000.0), stages=None,
                on_stage: Optional[Callable[[str, str, float, str], None]] = None,
                on_partial: Optional[Callable[[MotorMeasurement], None]] = None,
                prior: Optional[MotorMeasurement] = None) -> "TurnkeyResult":
        """Motor measurement -> estimator model -> current PI (Id, Iq) -> speed PI -> estimator (flux, PLL filters).

        Each stage uses the same routine (and the same safety envelope) as its own button.  If a stage fails or
        STOP is pressed, the sequence ends, the motor is stopped and every controller / estimator value is put back
        to what it was before the run; measured motor data stays in the result."""
        stages = set(stages if stages is not None else (k for k, _ in TURNKEY_STAGES))
        est_sp = est_sp or sp
        tp.q_mode = "locked"
        res = TurnkeyResult(measurement=prior or MotorMeasurement(pole_pairs=self.motor.pole_pairs))
        res.before = self.snapshot_params()
        self.log("[T] turnkey run: " + " -> ".join(lbl for k, lbl in TURNKEY_STAGES if k in stages))

        def report(key, status, dt, text):
            res.stages.append((key, status, dt, text))
            if on_stage:
                on_stage(key, status, dt, text)

        for key, label in TURNKEY_STAGES:
            if key not in stages:
                report(key, "skipped", 0.0, "not selected")
                continue
            report(key, "running", 0.0, "")
            self.log(f"[T] ===== {label} =====")
            t0 = time.time()
            try:
                if key == "measure":
                    res.measurement = m = self.measure_all(tp, sp, repeats, rpms, on_partial=on_partial,
                                                           prior=res.measurement)
                    text = (f"R {m.r_phase:.4f} ohm, Ld {m.ld * 1e6:.0f} / Lq {m.lq * 1e6:.0f} uH, "
                            f"flux {m.flux_e * 1e3:.3f} mV*s, J {m.inertia:.2e} kg*m^2")
                elif key == "model":
                    text = self._apply_model(res.measurement)
                elif key == "current":
                    res.current = self.autotune(["d", "q"], tp)
                    text = "; ".join(f"I{a}: Kp {r.kp:.4f}, Ki {r.ki:.1f}"
                                     + (f", OS {r.metrics.overshoot_pct:.1f} %" if r.metrics and r.metrics.ok else "")
                                     for a, r in res.current.items())
                elif key == "speed":
                    res.speed = r = self.autotune_speed(sp)
                    text = f"Kp {r.kp:.5f}, Ki {r.ki:.4f}" + (
                        f", OS {r.metrics.overshoot_pct:.1f} %" if r.metrics and r.metrics.ok else "")
                elif key == "estimator":
                    if not self.has_est_params():
                        raise TurnkeySkip("firmware has no run-time estimator parameters")
                    res.flux = self.calibrate_flux(est_sp, apply=True)
                    res.pll = self.tune_pll(est_sp, apply=True)
                    ep = self.read_est_params()
                    text = (f"flux {ep['flux'] * 1e3:.3f} mV*s, poles e_dq {ep['k_esdq']:.0f} / "
                            f"speed {ep['k_vel']:.0f} rad/s")
                else:
                    text = ""
            except TurnkeySkip as exc:
                self.log(f"[T] {label}: skipped - {exc}")
                report(key, "skipped", time.time() - t0, str(exc))
                continue
            except Exception as exc:
                report(key, "failed", time.time() - t0, str(exc))
                self.log(f"[T] {label} failed: {exc}")
                self._restore_snapshot(res.before)
                raise TunerAbort(f"turnkey run ended in '{label}': {exc}") from exc
            report(key, "done", time.time() - t0, text)
        self.safe_state()
        res.after = self.snapshot_params()
        self.log("[T] turnkey run finished")
        return res


class TurnkeySkip(Exception):
    """A turnkey stage that cannot run on this target (not an error)."""


TURNKEY_STAGES = (("measure", "Motor parameter measurement"),
                  ("model", "Estimator model from the measurement"),
                  ("current", "Current controller (Id + Iq)"),
                  ("speed", "Speed controller"),
                  ("estimator", "Sensorless estimator (flux + PLL filters)"))


@dataclass
class TurnkeyResult:
    measurement: MotorMeasurement
    current: Optional[Dict[str, AxisResult]] = None
    speed: Optional[SpeedResult] = None
    flux: Optional[EstResult] = None
    pll: Optional[EstResult] = None
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    stages: list = field(default_factory=list)        # (key, status, seconds, text)
