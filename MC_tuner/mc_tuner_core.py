"""
mc_tuner_core.py -- engine for automated Id / Iq PI current-controller tuning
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
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

import hfi_model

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
    BOOT_REQUEST = "mcf.sys.bootRequest"                 # 0xB007: reset into the boot loader (firmware update, boot_update.py)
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

    OVR_RATE = "mcf.test.overrideOmegaRate"  # slew of the forced commutation speed [rad/s^2 el], 0 = immediate
    OVR_NOW = "mcf.test.overrideOmegaNow"    # forced commutation speed applied now [rad/s el]
    VAB_A = "mcf.ctl.vabApplied.alpha"       # voltage produced by the duties [V]
    VAB_B = "mcf.ctl.vabApplied.beta"
    MOT_MAGIC = "mcf.mot.magic"              # 0x307A when the firmware has run-time motor parameters

    DTC_MAGIC = "mcf.dtc.magic"              # 0xD7C1 when the firmware has the dead-time compensation
    DTC_VOLT = "mcf.dtc.volt"                # dead-time voltage drop per phase [V], 0 = compensation off
    DTC_KNEE = "mcf.dtc.knee"                # phase current over which the drop saturates [A]
    DTC_VA = "mcf.dtc.va"                    # compensation added to phase A now [V]

    HFI_MAGIC = "mcf.hfi.magic"              # 0x4F1C when the firmware has the HFI test

    @staticmethod
    def mot(name: str) -> str: return f"mcf.mot.{name}"

    @staticmethod
    def hfi(name: str) -> str: return f"mcf.hfi.{name}"

    HALL_MAGIC = "mcf.hall.magic"            # 0x4A11 when the firmware has the Hall-sensor mode

    @staticmethod
    def hall(name: str) -> str: return f"mcf.hall.{name}"

    QEI_MAGIC = "mcf.qei.magic"              # 0x51E1 when the firmware has the quadrature-encoder mode

    @staticmethod
    def qei(name: str) -> str: return f"mcf.qei.{name}"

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
OM_NORMAL, OM_FORCE_CURRENT, OM_HFI, OM_HALL, OM_QEI = 3, 2, 4, 5, 6
OVR_COMMUTATION = 2
MOT_PAR_MAGIC = 0x307A
HFI_MAGIC = 0x4F1C
HALL_MAGIC = 0x4A11
QEI_MAGIC = 0x51E1
HFI_MIN_SALIENCY = 0.10       # the HFI tab is only usable when Ld and Lq differ by at least this fraction of the larger one
PLL_KESDQ_DEFAULT, PLL_KVEL_DEFAULT = 731.8115, 456.543   # mcf_config.h MCF_PLL_KFILT_ESDQ / _VEL [rad/s]
PLL_KVEL_MIN_RATIO = 4.0     # speed filter pole >= this x speed-loop crossover (the filtered speed is the loop feedback)
VLIM_PER_VDC = 0.95 * (4666.0 - 129.0) / 5000.0 / math.sqrt(3.0)   # firmware MCF_VLIM_PER_VDC: phase-voltage limit / Vdc
SCOPE_BYTES = 4900           # X2Cscope sample buffer of the firmware

# run-time motor parameters of the firmware (mcf.mot.*) and the range the tool may write
MOT_FIELDS = {
    "polePairs": (1.0, 50.0), "iqMax": (0.05, 20.0), "speedMinRpm": (0.0, 60000.0), "speedMaxRpm": (10.0, 60000.0),
    "overspeedRpm": (10.0, 80000.0), "accelMech": (1.0, 1e6), "decelMech": (1.0, 1e6), "stCurrent": (0.0, 12.0),
    "stRamp": (0.1, 1e4), "stAccel0": (1.0, 1e6), "stAccel1": (1.0, 1e6), "stOmega0": (1.0, 2e4), "stOmega1": (1.0, 2e4),
    "stDampThresh": (0.0, 2e4), "stDampGain": (0.0, 1.0), "stDampIqMax": (0.0, 5.0), "stRampdownEndI": (0.0, 5.0),
    "lsThreshold": (0.0, 1e5), "baseSpeed": (0.0, 2e4), "diLimit": (10.0, 1e8), "stopTrackMinRpm": (0.0, 60000.0),
    "cogRpmFull": (0.0, 60000.0), "cogRpmZero": (0.0, 60000.0),
}

# writable fields of the HFI test (mcf.hfi.*) and the range the tool may write
HFI_FIELDS = {
    "run": (0, 1), "initDetect": (0, 1), "injMode": (0, 1), "speedLoop": (0, 1), "polInvert": (0, 1),
    "iqCmd": (-9.0, 9.0), "idCmd": (-8.0, 8.0), "speedCmdRpm": (-30000.0, 30000.0), "iSlew": (1.0, 1e5),
    "thetaInit": (-3.2, 3.2), "vh": (0.0, 20.0), "fh": (100.0, 8000.0), "ld": (1e-7, 0.2), "lq": (1e-7, 0.2),
    "pllBw": (20.0, 6000.0), "pllZeta": (0.3, 3.0), "csComp": (-1.0, 1.0), "maxRpm": (10.0, 60000.0),
    "pulseCycles": (1, 20), "polCycles": (1, 20), "settleCycles": (4, 2000), "pulseV": (0.0, 24.0), "polV": (0.0, 24.0),
    "pulseIMax": (0.1, 20.0), "polMin": (0.0, 1.0),
}

# writable fields of the Hall-sensor mode (mcf.hall.*) and the range the tool may write
HALL_FIELDS = {
    "run": (0, 1), "calibrate": (0, 1), "speedLoop": (0, 1), "interp": (0, 1), "invert": (0, 7),
    "pinA": (0, 15), "pinB": (0, 15), "pinC": (0, 15),
    "iqCmd": (-9.0, 9.0), "idCmd": (-8.0, 8.0), "speedCmdRpm": (-30000.0, 30000.0), "iSlew": (1.0, 1e5),
    "maxRpm": (10.0, 60000.0), "calCurrent": (0.2, 5.0), "calRate": (0.5, 20.0), "offset": (-3.2, 3.2),
}
for _k in range(6):
    HALL_FIELDS[f"seq{_k}"] = (0, 7)
    HALL_FIELDS[f"edge{_k}"] = (-3.2, 3.2)

# writable fields of the quadrature-encoder mode (mcf.qei.*) and the range the tool may write
QEI_FIELDS = {
    "run": (0, 1), "calibrate": (0, 1), "speedLoop": (0, 1), "swapAB": (0, 1), "useIndex": (0, 1),
    "posLoop": (0, 1), "posKp": (0.1, 200.0), "posKi": (0.0, 5000.0), "posKd": (0.0, 5.0), "posSpeedMax": (1.0, 60000.0), "posCmd": (-36000.0, 36000.0),
    "cpr": (4, 65535), "dir": (-1, 1), "speedCycles": (4, 2000), "speedFilt": (0.02, 1.0), "zero": (0, 65534), "zeroOk": (0, 1),
    "iqCmd": (-9.0, 9.0), "idCmd": (-8.0, 8.0), "speedCmdRpm": (-30000.0, 30000.0), "iSlew": (1.0, 1e5),
    "maxRpm": (10.0, 60000.0), "calCurrent": (0.2, 5.0), "calRate": (0.5, 20.0), "offset": (-3.2, 3.2),
}

# bootstrap current-loop gains for a motor nothing is known about: stable for every winding with L >= L_BOOT_MIN
# (crossover Kp/L <= 2*pi*300 Hz), only slow for large inductances - the measurement raises them step by step.
L_BOOT_MIN = 3e-6
KP_BOOT = 2.0 * math.pi * 300.0 * L_BOOT_MIN          # 5.7 mV/A
KI_BOOT = KP_BOOT * 600.0                             # integrator zero at 600 rad/s


def scope_samples(n_channels: int, trigger: bool = True) -> int:
    """samples per channel the scope buffer holds (4 bytes per float channel)"""
    return SCOPE_BYTES // (4 * n_channels + (2 if trigger else 0))


# ---------------------------------------------------------------------------
# safety: what this tool is allowed to write, and what aborts a test
# ---------------------------------------------------------------------------
@dataclass
class SafetyLimits:
    """Write ranges and watch limits enforced by the tool itself (not by the firmware)."""
    write: Dict[str, Tuple[float, float]] = field(default_factory=lambda: {
        FW.GUARD: (0, GUARD_KEY),
        FW.BOOT_REQUEST: (0, 0xB007),
        FW.OP_MODE: (0, 6),
        FW.OVERRIDES: (0, 255),
        FW.OVR_OMEGA: (-12000.0, 12000.0),                   # rad/s el (1.9 kHz electrical)
        FW.OVR_RATE: (0.0, 2e5),                             # rad/s^2 el
        FW.SQ_VALUE: (-1, 1),
        FW.SQ_HALF: (0, 400_000),
        FW.SQ_COUNT: (0, 0),                  # only ever reset to 0
        FW.SQ_ID: (-3.0, 3.0),
        FW.SQ_IQ: (-3.0, 3.0),
        FW.IREF_D: (-8.0, 8.0),
        FW.IREF_Q: (-3.0, 3.0),
        FW.REMOTE: (0, 1),
        FW.RUN: (0, 1),
        FW.SPEED: (-40000.0, 40000.0),                        # rpm mech; the motor-dependent limit is checked by the tuner
        FW.CLEAR: (0, 1),
        FW.SQ_VEL: (-3000.0, 3000.0),                         # rad/s electrical
        FW.KP_W: (0.0, 5.0), FW.KI_W: (0.0, 2000.0),          # speed PI
        # estimator model: from a drone motor (some mohm, a few uH, < 1 mV*s) to small high-voltage motors
        FW.EP_RS: (0.002, 100.0), FW.EP_L0: (1e-6, 0.2), FW.EP_FLUX: (5e-5, 1.0),
        FW.EP_KESDQ: (100.0, 5000.0), FW.EP_KVEL: (50.0, 4000.0),                  # estimator filters [rad/s]
        FW.KP_D: (0.0, 100.0), FW.KP_Q: (0.0, 100.0),          # V/A
        FW.KI_D: (0.0, 5e5), FW.KI_Q: (0.0, 5e5),              # V/A/s
    })
    imag_abort_a: float = 9.0          # |idq| above this aborts the test
    vdc_min: float = 8.0           # firmware: supply 9 ... 52 V, undervoltage 8 V
    vdc_max: float = 55.0          # firmware: regen limit <= 54 V, overvoltage 56 V
    rpm_abort: float = 2400.0      # used when the firmware has no run-time motor parameters; else rated speed * rpm_abort_ratio
    rpm_abort_ratio: float = 1.25
    rpm_abs_max: float = 30000.0   # never test above this mechanical speed
    f_el_max_hz: float = 1000.0    # never test above this electrical frequency (>= 20 samples per period)
    max_perturb_a: float = 3.0
    max_bias_a: float = 4.0        # rotor-holding d current
    max_ramp_a: float = 8.0        # top of the DC resistance ramp (low-resistance motors need current to beat the dead time)
    max_test_rpm: float = 1500.0
    cog_coef_max_a: float = 1.0        # |a_h + j b_h| written to the cogging table [A]

    def __post_init__(self):
        c = self.write
        for k, rng in MOT_FIELDS.items():
            c.setdefault(FW.mot(k), rng)
        c.setdefault(FW.DTC_VOLT, (0.0, 3.0))
        c.setdefault(FW.DTC_KNEE, (0.02, 5.0))
        c.setdefault(FW.COG_ACC, (0, 1))
        c.setdefault(FW.COG_GAIN, (0.0, 1.5))
        c.setdefault(FW.COG_MINRPM, (1.0, 60000.0))
        for h in range(1, 13):
            for nm in (FW.cog_a(h), FW.cog_b(h)):
                c.setdefault(nm, (-self.cog_coef_max_a, self.cog_coef_max_a))
            for nm in (FW.cog_rc(h), FW.cog_rs(h)):
                c.setdefault(nm, (0, 0))              # only ever reset to 0
        c.setdefault(FW.COG_N, (0, 0))
        for k, rng in HFI_FIELDS.items():
            c.setdefault(FW.hfi(k), rng)
        for k, rng in HALL_FIELDS.items():
            c.setdefault(FW.hall(k), rng)
        for k, rng in QEI_FIELDS.items():
            c.setdefault(FW.qei(k), rng)
    max_speed_perturb_el: float = 3000.0  # rad/s electrical; the step is also kept below 45 % of the test speed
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
    rated_speed_rpm: float = 4000.0 # also the highest speed the measurement runs the motor at
    pole_pairs: int = 4
    kv_rpm_per_v: float = 0.0       # optional nameplate Kv [rpm/V] (0 = unknown): only used for a plausibility check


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


def ke_v_per_krpm(flux_e: float, pole_pairs: float) -> Tuple[float, float, float]:
    """BEMF constant from the flux linkage [V*s/rad el]: (line-to-line peak, line-to-line RMS, phase peak) in V/krpm."""
    ph = flux_e * pole_pairs * (2.0 * math.pi / 60.0) * 1000.0
    return math.sqrt(3.0) * ph, math.sqrt(1.5) * ph, ph


def ke_text(flux_e: float, pole_pairs: float) -> str:
    """'1.120 V/krpm (line-to-line peak), RMS 0.792 V/krpm' for labels and logs."""
    if not (math.isfinite(flux_e) and flux_e > 0):
        return "n/a V/krpm"
    ll, rms, _ = ke_v_per_krpm(flux_e, pole_pairs)
    return f"{ll:.3f} V/krpm (line-to-line peak), RMS {rms:.3f} V/krpm"


def run_bandwidth(r: float, l: float) -> float:
    """Current-loop bandwidth [Hz] for running a measured motor: 300 Hz, raised up to 1 kHz when the winding corner R/L
    lies above it.  With the pole-zero design Ki = wc*R; on a low-resistance winding (drone motor, tens of mohm) a
    300 Hz loop then has so little low-frequency gain that a small estimator angle error moves the current by amperes."""
    corner = r / max(l, 1e-9) / (2.0 * math.pi)
    return float(np.clip(corner, 300.0, 1000.0))


def design_pi(r: float, l: float, bw_hz: float) -> Tuple[float, float]:
    """Pole-zero cancellation design for a first-order RL plant: Kp = wc*L, Ki = wc*R."""
    wc = 2.0 * math.pi * bw_hz
    return wc * l, wc * r


def suggest_perturbation(m: MotorParams, lim: SafetyLimits, axis: str, q_mode: str = "locked") -> dict:
    """Perturbation sizing that follows the motor data (all limited by SafetyLimits)."""
    locked_q = axis == "q" and q_mode == "locked"
    frac = 0.12 if axis == "d" else (0.06 if locked_q else 0.10)
    floor = min(0.2 if locked_q else 0.3, 0.15 * m.rated_current)      # small motors: stay relative to the rating
    amp = min(max(frac * m.rated_current, floor), lim.max_perturb_a)
    bias = min(max(0.25 * m.rated_current, min(0.5, 0.4 * m.rated_current)), lim.max_bias_a)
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
    refined: bool = False          # the closed-loop fit was accepted
    message: str = ""


def _clip1(x):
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


def identify_rl(dt: float, i: np.ndarray, v: np.ndarray, omega: Optional[np.ndarray] = None,
                r_fixed: Optional[float] = None, delay_s: float = 1.5 * TS,
                zero_band_a: float = 0.3, v_dead: Optional[np.ndarray] = None) -> IdentResult:
    """Point-wise least-squares fit of the winding model

        v(t - Td) = R*i + L*di/dt + c [+ lam*omega] [+ Vdt*sign(i)]

    * Td   : delay from PI output to the measured current (default 1.5 control periods)
    * c    : constant voltage (back-EMF, alignment offsets)
    * lam  : back-EMF coefficient, only fitted when the speed changes during the capture
    * Vdt  : dead-time / semiconductor voltage, only fitted when the current changes sign;
             samples with |i| < zero_band_a are excluded then (where the sign is undefined)

    With r_fixed (R known from the other axis) only L is fitted.  v_dead: dead-time voltage on this axis at every
    sample (known from the DC ramp) - it is subtracted and not fitted.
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
    if v_dead is not None:
        y = y - np.asarray(v_dead, float)
        crosses = False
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
            cc.append(_clip1(im / sc))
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
    res.ok = 0.001 <= res.r <= 200.0 and 5e-7 <= res.l <= 0.5
    if not res.ok:
        res.message = f"implausible result R={res.r:.3f} ohm, L={res.l * 1e6:.1f} uH"
    return res


def _simulate_loop(sp: np.ndarray, factor: int, kp: float, ki: float, r: float, l: float, m_delay: float,
                   v0: float, i0: float, c_v: float, dead_v: float, vlim: float,
                   eb: Optional[np.ndarray] = None, dead_scale: float = 0.2,
                   dead_fn: Optional[Callable[[float], float]] = None) -> np.ndarray:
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
        if dead_fn is not None:
            dv = dead_fn(x)
        else:                                     # dead-time voltage, linear while the PWM ripple crosses zero
            dv = dead_v * min(max(x / dead_scale, -1.0), 1.0)
        dist = 0.0 if eb is None else eb[k // factor]
        x = a * x + b * (v_eff - c_v - dv - dist)
    return out[::factor]


def refine_closed_loop(dt: float, pre: int, sp: np.ndarray, ms: np.ndarray, vd: np.ndarray,
                       kp: float, ki: float, first: IdentResult, vlim: float,
                       fit_r: bool, fit_kb: bool = False, l_bounds_uh: Optional[Tuple[float, float]] = None,
                       weight_window_s: Optional[float] = None,
                       dead_fn: Optional[Callable[[float], float]] = None) -> IdentResult:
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
        d0 = dead_fn(i0) if dead_fn is not None else dead * min(max(i0 / first.dead_scale, -1.0), 1.0)
        c_v = v0 - r * i0 - d0                              # initial equilibrium
        eb = theta[3] * cum_i if fit_kb else None
        return _simulate_loop(sp, factor, kp, ki, r, l, m_delay, v0, i0, c_v, dead, vlim, eb, first.dead_scale, dead_fn)

    wts = np.ones(len(ms))
    if weight_window_s:
        wts[:] = 0.3                        # late parts of a half period carry the speed-induced disturbance
        win = max(int(round(weight_window_s / dt)), 4)
        for e in find_edges(sp):
            wts[e:e + win] = 1.0

    def resid(theta):
        return ((model(theta) - ms) * wts)[lo:hi]

    x0 = [min(max(first.l * 1e6, 1.0), 2.0e5), 0.5, first.r]
    lb = [0.5, 0.0, 0.5 * first.r]
    ub = [5.0e5, 3.0, 2.0 * first.r]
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
                      kb=float(sol.x[3]) if fit_kb else float("nan"), rms_error=rms, r_fixed=not fit_r, refined=True)
    out.message = f"closed-loop fit rms {rms * 1e3:.0f} mA ({rms / max(span, 1e-9) * 100:.1f} % of span)"
    at_bound = ((not l_bounds_uh) and (sol.x[0] <= lb[0] * 1.01 or sol.x[0] >= ub[0] * 0.99)) or sol.x[1] >= ub[1] - 0.01
    if l_bounds_uh and (sol.x[0] <= lb[0] * 1.01 or sol.x[0] >= ub[0] * 0.99):
        out.message += "  (Lq at the Ld-based plausibility bound)"
    if at_bound or rms > 0.15 * span or not (5e-7 <= out.l <= 0.5):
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
        # handshake first on a link that is always closed again: pyx2cscope's X2CScope keeps the port open when its handshake fails
        # (no answer), and every later attempt of this program (reconnect, boot loader update) then finds the port busy
        from mchplnet.interfaces.uart import LNetSerial
        from mchplnet.lnet import LNet
        probe = LNetSerial(port=self.port, baud_rate=self.baud)
        try:
            LNet(probe)
        except Exception as exc:                                               # noqa: BLE001
            raise ConnectionError(f"no X2Cscope answer on {self.port} at {self.baud} baud ({type(exc).__name__}: {exc})") from exc
        finally:
            try:
                probe.stop()
            except Exception:                                                  # noqa: BLE001
                pass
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
            if trigger:
                # the scope arms its trigger only after the pre-trigger samples are in the buffer: an edge made
                # earlier (e.g. a single current step) would be missed
                time.sleep(1.5 * pre * factor * TS + 0.08)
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
# firmware field name -> hfi_model.HfiPar attribute (parameters and commands), and monitor fields -> HfiFw attribute
HFI_PAR_MAP = {
    "run": "run", "initDetect": "init_detect", "injMode": "inj_mode", "speedLoop": "speed_loop", "polInvert": "pol_invert",
    "iqCmd": "iq_cmd", "idCmd": "id_cmd", "speedCmdRpm": "speed_cmd_rpm", "iSlew": "i_slew", "thetaInit": "theta_init",
    "vh": "vh", "fh": "fh", "ld": "ld", "lq": "lq", "pllBw": "pll_bw", "pllZeta": "pll_zeta", "csComp": "cs_comp",
    "maxRpm": "max_rpm", "pulseCycles": "pulse_cycles", "polCycles": "pol_cycles", "settleCycles": "settle_cycles",
    "pulseV": "pulse_v", "polV": "pol_v", "pulseIMax": "pulse_imax", "polMin": "pol_min",
}
HFI_MON_MAP = {
    "state": "state", "error": "error", "theta": "theta", "omega": "omega", "rpm": "rpm", "err": "err", "errF": "errF",
    "iqHf": "iq_hf", "vInj": "v_inj", "thetaDet": "theta_det", "aniso": "aniso", "anisoExp": "aniso_exp", "polMetric": "pol_metric",
}


class SimBackend(Backend):
    """Behaves like the harness firmware closely enough to exercise the whole tuner.

    The motor is fully parameterised (R, Ld, Lq, flux, pole pairs, inertia, friction, dead time), while the firmware
    starts with the ACT57BLF02 values of mcf_config.h - like a board flashed for another motor.  Modelled: the current
    loops with the gains in the target (locked-rotor tests), the dead-time drop (clipped line in the current, knee
    growing for low-inductance windings), I-f drag with pull-out (torque and voltage limit), the zero-current coasting
    capture, the estimator back-EMF without dead-time model, the speed loop on a free rotor, friction and cogging."""

    def __init__(self, r=0.241, ld=102e-6, lq=132.5e-6, lam=0.00928, pole_pairs=4, vdc=24.0, seed=1,
                 lam_true: Optional[float] = None, J: float = 3.0081e-5, B: float = 4.5887e-5, TF: float = 0.012851,
                 dead_v: Optional[float] = None, dead_knee: Optional[float] = None, noise_a: float = 0.012):
        self.R, self.Ld, self.Lq, self.lam, self.p = r, ld, lq, lam, pole_pairs
        self.vdc = vdc
        # dead-time drop per phase: proportional to the bus voltage, linear below a phase current that grows for small
        # L (PWM ripple); board values: 0.13 V at 13.8 V, knee 0.75 A with 134 uH
        self.dead_v = 0.0094 * vdc if dead_v is None else dead_v
        self.dead_scale = float(np.clip(0.1e-3 / (0.5 * (ld + lq)), 0.02, 3.0)) if dead_knee is None else dead_knee
        self.lam_true = lam * 1.06 if lam_true is None else lam_true    # default: 6 % above the firmware parameter
        self.J, self.B, self.TF = J, B, TF                               # kg*m^2, N*m*s/rad, N*m
        self.noise_a = noise_a
        self.rng = np.random.default_rng(seed)
        self.v: Dict[str, float] = {
            FW.GUARD: 0, FW.OP_MODE: 3, FW.OVERRIDES: 0, FW.OVR_OMEGA: 0, FW.SQ_VALUE: 0, FW.SQ_HALF: 100,
            FW.SQ_COUNT: 0, FW.SQ_ID: 0, FW.SQ_IQ: 0, FW.IREF_D: 0, FW.IREF_Q: 0, FW.REMOTE: 0, FW.RUN: 0,
            FW.SPEED: 1000, FW.CLEAR: 0, FW.KP_D: 0.2535, FW.KI_D: 633.7, FW.KP_Q: 0.2535, FW.KI_Q: 633.7,
            FW.EP_MAGIC: 0xE57A, FW.EP_RS: 0.241, FW.EP_L0: 1.1725e-4, FW.EP_FLUX: 0.0092823, FW.EP_KESDQ: 731.8,
            FW.EP_KVEL: 456.5, FW.OMEGA_CMD: 0.0, FW.KP_W: 0.0141, FW.KI_W: 0.235, FW.SQ_VEL: 0.0,
            FW.STATE: State.STOPPED, FW.FAULTS: 0, FW.VDC: vdc, FW.IMAG: 0.0, FW.RPM: 0.0, FW.OMEGA: 0.0,
            FW.OVR_RATE: 0.0, FW.OVR_NOW: 0.0, FW.MOT_MAGIC: MOT_PAR_MAGIC,
        }
        # firmware defaults of the run-time motor parameters (ACT57BLF02, mcf_config.h)
        self.v.update({FW.mot(k): val for k, val in dict(
            polePairs=4.0, iqMax=9.01, speedMinRpm=120.0, speedMaxRpm=3000.0, overspeedRpm=4500.0, accelMech=2000.0,
            decelMech=2000.0, stCurrent=6.757, stRamp=565.0, stAccel0=1437.3, stAccel1=3780.1, stOmega0=357.95,
            stOmega1=459.73, stDampThresh=183.9, stDampGain=0.030008, stDampIqMax=0.8986, stRampdownEndI=0.3376,
            lsThreshold=1675.5, baseSpeed=167.59, diLimit=2.351e4, stopTrackMinRpm=500.0, cogRpmFull=1000.0,
            cogRpmZero=2000.0).items()})
        self.state = self.v
        self._cog_init()
        self.is_sim = True
        self._hfi: Optional[hfi_model.HfiSim] = None
        hp = hfi_model.HfiPar()
        self.v[FW.HFI_MAGIC] = HFI_MAGIC
        for fwn, attr in HFI_PAR_MAP.items():
            self.v[FW.hfi(fwn)] = getattr(hp, attr)
        for fwn in HFI_MON_MAP:
            self.v[FW.hfi(fwn)] = 0.0
        for i in range(hfi_model.NDIR):
            self.v[FW.hfi(f"scanA{i}")] = 0.0
        self.v[FW.hfi("polA0")] = self.v[FW.hfi("polA1")] = 0.0

    def connect(self): pass
    def disconnect(self): pass

    @property
    def fw_pp(self) -> float:
        return float(self.v[FW.mot("polePairs")])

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
        rpm = float(self.v[FW.SPEED]) * self.fw_pp / self.p
        rho0, gstar = self._cog_model(rpm)
        c = np.array([self.v[FW.cog_a(h)] + 1j * self.v[FW.cog_b(h)] for h in range(1, 13)]) * float(self.v[FW.COG_GAIN])
        rho = rho0 + gstar * c
        sigma = 3.0 * math.sqrt(2.0 / n)                                         # 3 rad/s el speed noise, projected on one harmonic
        rho = rho + sigma * (self.rng.normal(size=12) + 1j * self.rng.normal(size=12))
        self._cog_acc = (n, rho)

    # ---- helpers ---------------------------------------------------------
    def _dead(self, i: float) -> float:
        """dead-time drop [V] on the d axis of the locked test at d current i (per phase: clipped line)"""
        return float(dead_d_curve(i, self.dead_v, self.dead_scale))

    def _dead_dq(self, i_d: float, i_q: float, c: float = 1.0, s_: float = 0.0):
        """dead-time drop in dq at the rotor angle (cos c, sin s_)"""
        ia = i_d * c - i_q * s_
        ib = i_d * s_ + i_q * c
        da, db = dead_ab(ia, ib, self.dead_v, self.dead_scale)
        da, db = float(da), float(db)
        return da * c + db * s_, -da * s_ + db * c

    def _forced(self) -> bool:
        return self.v[FW.STATE] == State.TEST_ENABLE and (int(self.v[FW.OVERRIDES]) & OVR_COMMUTATION) != 0

    def _vmax(self) -> float:
        return VLIM_PER_VDC * self.vdc

    def _if_load(self, w_el: float, alpha_el: float, i_drag: float):
        """I-f drag: (in sync, torque current [A]) - the rotor follows while the torque it needs is below 90 % of
        Kt*I and the voltage fits the modulator"""
        kt = 1.5 * self.p * self.lam_true
        w_m = abs(w_el) / self.p
        t_need = self.J * alpha_el / self.p + (self.TF + self.B * w_m if w_m > 0 else 0.0)
        v_need = abs(w_el) * (self.lam_true + self.Ld * i_drag) + self.R * i_drag
        sync = t_need <= 0.9 * kt * i_drag and v_need <= 0.95 * self._vmax()
        return sync, (t_need / kt if sync else 0.0)

    # ---- variables -------------------------------------------------------
    # ---- HFI test (hfi_model.HfiSim is the plant and a mirror of the firmware code)
    def _hfi_write(self, name: str, value):
        key = name[len("mcf.hfi."):]
        attr = HFI_PAR_MAP.get(key)
        if attr is None or key == "run":
            return
        if self._hfi is not None:
            cur = getattr(self._hfi.par, attr)
            setattr(self._hfi.par, attr, type(cur)(value) if isinstance(cur, (int, float)) else value)
            self._hfi.fw.par_update()

    def _hfi_start(self):
        p = hfi_model.HfiPar()
        for fwn, attr in HFI_PAR_MAP.items():
            cur = getattr(p, attr)
            setattr(p, attr, type(cur)(self.v[FW.hfi(fwn)]))
        p.run = 1
        self._hfi = hfi_model.HfiSim(p, r=self.R, ld=self.Ld, lq=self.Lq, lam=self.lam_true, pole_pairs=self.p, vdc=self.vdc,
                                     J=self.J, B=self.B, t_fric=self.TF, noise_a=0.03, v_gain=0.65, sat_d=0.012,
                                     theta0=float(self.rng.uniform(-math.pi, math.pi)),
                                     seed=int(self.rng.integers(1, 1 << 30)))
        # the pulses take ~35 ms; the firmware needs a little more before the loop runs
        for _ in range(int(0.25 / hfi_model.TS)):
            self._hfi.step()
            if self._hfi.fw.state in (hfi_model.RUN, hfi_model.FAIL):
                break
        for _ in range(int(0.02 / hfi_model.TS)):
            self._hfi.step()

    def _hfi_read(self, name: str):
        key = name[len("mcf.hfi."):]
        h = self._hfi
        if h is None or key not in HFI_MON_MAP and not key.startswith(("scanA", "polA")):
            return self.v[name]
        fw = h.fw
        if key.startswith("scanA"):
            return fw.scan_a[int(key[5:])]
        if key.startswith("polA"):
            return fw.pol_a[int(key[4:])]
        return float(getattr(fw, HFI_MON_MAP[key]))

    def _capture_hfi(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        h = self._hfi
        n_buf = int(4900 // (4 * len(set(channels)) + (2 if trigger else 0)))
        total = n_buf * factor
        rows = {c: [] for c in channels}
        started = False
        for k in range(total):
            if not started and k >= int(0.1 * total):
                started = True
                if start_cb:
                    start_cb()
            o = h.step()
            if k % factor == 0:
                fw = h.fw
                vals = {"mcf.hfi.theta": fw.theta, "mcf.hfi.omega": fw.omega, "mcf.hfi.rpm": fw.rpm, "mcf.hfi.err": fw.err,
                        "mcf.hfi.errF": fw.errF, "mcf.hfi.iqHf": fw.iq_hf, "mcf.hfi.vInj": fw.v_inj, FW.I_Q: o["iq"],
                        FW.I_D: o["id"], "sim.theta_true": h.th, "sim.rpm_true": h.w * 60.0 / (2 * math.pi * h.pp)}
                for c in rows:
                    rows[c].append(vals[c])
        data = {c: np.asarray(v, float) for c, v in rows.items()}
        dt = factor * TS
        return Capture(t=(np.arange(n_buf) - pre) * dt, data=data, dt=dt, factor=factor, pre_samples=pre)

    def read(self, name):
        if name.startswith("mcf.hfi.") and name != FW.HFI_MAGIC:
            return self._hfi_read(name)
        if self._hfi is not None and self.v[FW.OP_MODE] == OM_HFI:
            if name == FW.RPM or name == FW.OMEGA:
                return self._hfi.fw.rpm if name == FW.RPM else self._hfi.fw.omega
            if name == FW.IMAG:
                return 0.0
        if name in (FW.COG_N,) or name.startswith("mcf.cog.rc") or name.startswith("mcf.cog.rs"):
            if self._cog_acc is None:
                return 0.0
            n, rho = self._cog_acc
            if name == FW.COG_N:
                return n
            h = int(name[len("mcf.cog.rc"):])
            return 0.5 * n * (rho[h - 1].real if name.startswith("mcf.cog.rc") else rho[h - 1].imag)
        if name in (FW.I_D, FW.V_D) and name not in self.v:          # steady state of the d-axis current reference
            ref = float(self.v[FW.IREF_D])
            vlim = 0.5 * self.vdc
            i = ref if self.R * abs(ref) + self.dead_v < vlim else math.copysign((vlim - self.dead_v) / self.R, ref)
            i += self.rng.normal(0, self.noise_a)
            if name == FW.I_D:
                return i
            return self.R * i + self._dead(i) + self.rng.normal(0, 0.003)
        if name == FW.RPM:
            if self._forced():
                return float(self.v[FW.OVR_NOW]) * 60.0 / (2 * math.pi * self.fw_pp)
            return float(self.v[FW.SPEED]) if self.v[FW.STATE] == State.RUNNING else 0.0
        return self.v[name]

    def write(self, name, value):
        self.v[name] = value
        if name.startswith("mcf.hfi."):
            if name == FW.hfi("run"):
                if value and self.v[FW.OP_MODE] == OM_HFI and self.v[FW.GUARD] == GUARD_KEY:
                    self._hfi_start()
                elif self._hfi is not None:
                    self._hfi.par.run = 0
                    self._hfi.fw.reset()
                    self._hfi = None
            else:
                self._hfi_write(name, value)
            return
        if name == FW.OP_MODE and value != OM_HFI and self._hfi is not None:
            self._hfi = None
        if name == FW.COG_ACC:
            if value:
                self._cog_t0, self._cog_acc = time.time(), None
            elif self._cog_t0 is not None and self._cog_acc is None:
                self._cog_finish()
            return
        guard = self.v[FW.GUARD] == GUARD_KEY
        if name == FW.OVR_OMEGA:
            self.v[FW.OVR_NOW] = float(value)          # the slew is instantaneous in the simulator
        if name == FW.OP_MODE and guard and value in (1, 2, OM_HFI):
            self.v[FW.STATE] = State.TEST_ENABLE
        elif name == FW.OP_MODE and value == 3 and self.v[FW.STATE] in (State.TEST_ENABLE, State.TEST_DISABLE):
            self.v[FW.STATE] = State.STOPPED
            self.v[FW.IREF_D] = 0.0
            self.v[FW.OVR_NOW] = 0.0
        elif name == FW.RUN:
            self.v[FW.STATE] = State.RUNNING if value else State.STOPPED
            w = self.v[FW.SPEED] * 2 * math.pi / 60 * self.fw_pp if value else 0.0
            self.v[FW.OMEGA] = w
            self.v[FW.RPM] = self.v[FW.SPEED] if value else 0.0

    def _omega(self):
        if self.v[FW.STATE] == State.RUNNING:
            return self.v[FW.OMEGA]
        return 0.0

    def _w_running(self) -> float:
        """electrical speed of the rotor while RUNNING (speed command through the firmware pole pairs)"""
        return float(self.v[FW.SPEED]) * 2 * math.pi / 60 * self.fw_pp

    @staticmethod
    def _align_trigger(data: dict, trigger: Optional[str], level: float, rising: bool, pre: int) -> dict:
        if not trigger:
            return data
        trg = data[trigger]
        if rising:
            idx = np.nonzero((trg[1:] > level) & (trg[:-1] <= level))[0]
        else:
            idx = np.nonzero((trg[1:] < level) & (trg[:-1] >= level))[0]
        if len(idx):
            start = max(int(idx[0]) + 1 - pre, 0)
            for c in data:
                data[c] = np.concatenate([data[c][start:], np.full(start, data[c][-1])])
        return data

    # ---- captures --------------------------------------------------------
    def _capture_if(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        """Forced commutation (I-f drag): the estimator back-EMF of the firmware (no dead-time model, its own R / L) and
        the alpha/beta currents.  Trigger IREF_D falling = zero-current coasting capture, trigger OVR_NOW = during the
        ramp up, no trigger = steady drag."""
        i_drag = float(self.v[FW.IREF_D])
        if start_cb:
            start_cb()
        dt = factor * TS
        names = list(dict.fromkeys(channels + ([trigger] if trigger else [])))
        n = scope_samples(len(names), bool(trigger))
        w_f = float(self.v[FW.OVR_NOW])
        alpha = float(self.v[FW.OVR_RATE]) if trigger == FW.OVR_NOW else 0.0
        coast = trigger == FW.IREF_D
        tt = np.arange(n) * dt
        rs_fw, l0_fw = float(self.v[FW.EP_RS]), float(self.v[FW.EP_L0])
        sync, iq_t = self._if_load(w_f, alpha, i_drag)
        if trigger == FW.OVR_NOW:
            w0 = level
            w = np.minimum(w0 + alpha * (tt - pre * dt), w_f)
            w = np.maximum(w, 0.0)
        else:
            w = np.full(n, w_f)
        kt = 1.5 * self.p * self.lam_true
        if coast and sync:
            # coasting from the trigger on: the rotor slows down by friction
            k0 = pre
            dec = (self.TF + self.B * w_f / self.p) / self.J * self.p
            w = np.where(np.arange(n) < k0, w_f, np.maximum(w_f - dec * (tt - k0 * dt), 0.0))
        th_r = np.cumsum(w) * dt + self.rng.uniform(0, 2 * math.pi)            # rotor d axis
        if not sync:
            w = np.zeros(n)
            th_r = np.full(n, self.rng.uniform(0, 2 * math.pi))
        delta = math.asin(min(iq_t / max(i_drag, 1e-9), 1.0)) if sync else 0.0
        th_f = th_r + delta if sync else np.cumsum(np.full(n, w_f)) * dt     # forced current angle
        i_amp = np.full(n, i_drag)
        if coast:
            i_amp = np.where(np.arange(n) < pre, i_drag, 0.0)
        ia = i_amp * np.cos(th_f) + self.rng.normal(0, max(self.noise_a, 0.04 * i_drag), n) * (i_amp == 0)
        ib = i_amp * np.sin(th_f) + self.rng.normal(0, max(self.noise_a, 0.04 * i_drag), n) * (i_amp == 0)
        ia += self.rng.normal(0, self.noise_a, n)
        ib += self.rng.normal(0, self.noise_a, n)
        e_a = -self.lam_true * w * np.sin(th_r)
        e_b = self.lam_true * w * np.cos(th_r)
        dva, dvb = dead_ab(ia, ib, self.dead_v, self.dead_scale)
        # firmware: e = v - rs*i - l0*di/dt with the applied voltage lacking the dead-time drop
        es_a = e_a + dva + (self.R - rs_fw) * ia - (l0_fw - 0.5 * (self.Ld + self.Lq)) * (-w_f * ib)
        es_b = e_b + dvb + (self.R - rs_fw) * ib - (l0_fw - 0.5 * (self.Ld + self.Lq)) * (w_f * ia)
        sig = 0.004 * self.vdc
        es_a = es_a + self.rng.normal(0, sig, n)
        es_b = es_b + self.rng.normal(0, sig, n)
        get = {FW.ES_A: es_a, FW.ES_B: es_b, FW.IAB_A: ia, FW.IAB_B: ib, FW.IREF_D: i_amp,
               FW.OVR_NOW: w if trigger == FW.OVR_NOW else np.full(n, w_f), FW.VAB_A: es_a, FW.VAB_B: es_b}
        data = {c: np.asarray(get[c], float) for c in names}
        return Capture(t=(np.arange(n) - pre) * dt, data=data, dt=dt, factor=factor, pre_samples=pre)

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
        base = self._w_running()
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
        slew = float(self.v[FW.mot("accelMech")]) * self.fw_pp * dt
        ulim = float(self.v[FW.mot("iqMax")])
        rows = []
        total = n_buf + 400
        w_noise = 0.002 * max(abs(base), 100.0)
        for k in range(total):
            if sq != 0:
                cnt += 1
                if cnt >= half:
                    sq, cnt = -sq, 0
            target = base + sq * amp
            cmd += max(-slew, min(slew, target - cmd))
            e = cmd - x
            integ += ki * dt * e
            u = max(-ulim, min(ulim, kp * e + integ))
            integ = max(-ulim, min(ulim, integ))
            if k >= total - n_buf:
                rows.append((cmd, x + self.rng.normal(0, w_noise), u, sq))
            x += dt * (a_true * u_prev - b_true * x - c_fric)       # one-sample current-loop delay
            u_prev = u
        arr = np.array(rows)
        get = {FW.OMEGA_CMD: arr[:, 0], FW.OMEGA: arr[:, 1], FW.IREF_Q: arr[:, 2], FW.SQ_VALUE: arr[:, 3]}
        data = {c: np.asarray(get[c], float) for c in set(channels + [trigger])}
        data = self._align_trigger(data, trigger, level, True, pre)
        tt = (np.arange(len(data[trigger])) - pre) * dt
        return Capture(t=tt, data=data, dt=dt, factor=factor, pre_samples=pre)

    def _capture_est(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        """Synthetic estimator signals while RUNNING: back-EMF vector of the true flux, PLL angle error that grows with the
        filter bandwidth (noise), with 1/bandwidth (lag) and with the flux parameter error."""
        if start_cb:
            start_cb()
        p = self.p
        dt = factor * TS
        lam_true = self.lam_true
        flux = self.v[FW.EP_FLUX]
        s = 0.5 * (self.v[FW.EP_KESDQ] / 731.8 + self.v[FW.EP_KVEL] / 456.5)
        w_est0 = self._w_running()
        amp = float(self.v[FW.SQ_VEL])
        n = int(4900 // (4 * len(set(channels)) + (2 if trigger else 0)))
        half = max(int(self.v[FW.SQ_HALF]) // factor, 1)
        sq = int(self.v[FW.SQ_VALUE]) if trigger else 0
        cnt = 0
        w_est = w_est0
        theta = 0.0
        rows = []
        e_noise = 0.006 * self.vdc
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
            ripple = 0.005 * w_est0 * math.sin(theta) * s
            rows.append((-a_e * math.sin(theta) + self.rng.normal(0, e_noise), a_e * math.cos(theta) + self.rng.normal(0, e_noise),
                         esd, w_est + ripple + self.rng.normal(0, 0.002 * w_est0 * s), w_est, sq,
                         0.05 + 0.6 * math.cos(theta) + self.rng.normal(0, 0.01), -0.03 + 0.6 * math.sin(theta) + self.rng.normal(0, 0.01)))
        arr = np.array(rows)[-n:]
        get = {FW.ES_A: arr[:, 0], FW.ES_B: arr[:, 1], FW.ESF_D: arr[:, 2], FW.OMEGA: arr[:, 3],
               FW.OMEGA_CMD: arr[:, 4], FW.SQ_VALUE: arr[:, 5], FW.ESF_Q: arr[:, 1] * 0,
               FW.IAB_A: arr[:, 6], FW.IAB_B: arr[:, 7]}
        data = {c: np.asarray(get[c], float) for c in set(channels + ([trigger] if trigger else []))}
        data = self._align_trigger(data, trigger, level, True, pre)
        tt = (np.arange(n) - pre) * dt
        return Capture(t=tt, data=data, dt=dt, factor=factor, pre_samples=pre)

    def _capture_friction(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        """Steady unloaded running: iq = (Tf + B*w_mech) / Kt."""
        p = self.p
        kt = 1.5 * p * self.lam_true
        w_el = self._w_running()
        iq = (self.TF + self.B * w_el / p) / kt
        n = int(4900 // (4 * len(set(channels))))
        k = np.arange(n)
        ripple = 0.03 * iq * np.sin(2 * math.pi * 80.0 * k * factor * TS)
        data = {FW.I_Q: iq + ripple + self.rng.normal(0, self.noise_a * 1.5, n), FW.OMEGA: w_el + self.rng.normal(0, 0.002 * w_el, n),
                FW.V_Q: self.lam_true * w_el + self.R * iq + self.rng.normal(0, 0.05, n)}
        data = {c: np.asarray(data.get(c, np.zeros(n)), float) for c in channels}
        dt = factor * TS
        return Capture(t=np.arange(n) * dt, data=data, dt=dt, factor=factor, pre_samples=0)

    def capture(self, channels, trigger, level, rising, factor, pre, timeout, start_cb=None, poll_cb=None):
        if self._hfi is not None and "mcf.hfi.theta" in channels:
            return self._capture_hfi(channels, trigger, level, rising, factor, pre, timeout, start_cb, poll_cb)
        if FW.ES_A in channels and self._forced():
            return self._capture_if(channels, trigger, level, rising, factor, pre, timeout, start_cb, poll_cb)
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
        vlim = 0.5 * self.vdc
        # start from the steady state of the d bias (integrators hold R*i + dead-time drop)
        dd0, dq0 = self._dead_dq(id_, iq_)
        pid[2] = min(max(self.R * id_ + dd0, -vlim), vlim)
        piq[2] = min(max(self.R * iq_ + dq0, -vlim), vlim)
        vd_prev, vq_prev = pid[2], piq[2]
        sq = int(self.v[FW.SQ_VALUE])
        cnt = int(self.v[FW.SQ_COUNT])
        half = max(int(self.v[FW.SQ_HALF]), 1)
        # settle to the reference before the captured window
        extra = (2 * half + 8) * factor              # lead-in: the trigger edge is found inside the record
        total = n + extra + 4000
        out = []
        sub = 10
        h = ts / sub
        kt = 1.5 * self.p * self.lam_true
        iq0 = float(self.v[FW.IREF_Q])
        th_sim = 0.0
        for k in range(total):
            if sq != 0:
                cnt += 1
                if cnt >= half:
                    sq = -sq
                    cnt = 0
            ref_d = self.v[FW.IREF_D] + sq * self.v[FW.SQ_ID]
            ref_q = self.v[FW.IREF_Q] + sq * self.v[FW.SQ_IQ]
            # measurement with 1-sample latency & noise
            md = id_ + self.rng.normal(0, self.noise_a)
            mq = iq_ + self.rng.normal(0, self.noise_a)
            # PI (firmware form)
            ed, eq = ref_d - md, ref_q - mq
            pid[2] += pid[1] * ts * ed
            piq[2] += piq[1] * ts * eq
            vd = max(-vlim, min(vlim, pid[0] * ed + pid[2]))
            vq = max(-vlim, min(vlim, piq[0] * eq + piq[2]))
            pid[2] = max(-vlim, min(vlim, pid[2]))
            piq[2] = max(-vlim, min(vlim, piq[2]))
            # voltage is applied one sample later; dead-time drop
            va_d, va_q = vd_prev, vq_prev
            vd_prev, vq_prev = vd, vq
            th_sim += w * ts
            ddv, dqv = self._dead_dq(id_, iq_, math.cos(th_sim), math.sin(th_sim)) if w else self._dead_dq(id_, iq_)
            va_d_eff = va_d - ddv
            va_q_eff = va_q - dqv
            for _ in range(sub):
                did = (va_d_eff - self.R * id_ + w * self.Lq * iq_) / self.Ld
                diq = (va_q_eff - self.R * iq_ - w * (self.Ld * id_ + self.lam_true)) / self.Lq
                id_ += did * h
                iq_ += diq * h
            if self.v[FW.STATE] == State.RUNNING:             # rotor mechanics: speed-induced back-EMF
                w_m = w / self.p
                w_m += ((kt * (iq_ - iq0) - self.B * (w_m - w0_m)) / self.J) * ts   # around the operating point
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


# motors for the simulator (true values; the simulated firmware starts with the ACT57BLF02 parameters)
SIM_MOTORS = {
    # name: (SimBackend kwargs, MotorParams kwargs)
    "act57": (dict(r=0.241, ld=102e-6, lq=132.5e-6, lam_true=0.0092823 * 1.06, pole_pairs=4, J=3.0081e-5, B=4.5887e-5,
                   TF=0.012851), dict(rated_voltage=24.0, rated_current=9.01, rated_speed_rpm=4000.0, pole_pairs=4)),
    "drone3110": (dict(r=0.045, ld=11e-6, lq=12e-6, lam_true=0.000875, pole_pairs=7, J=6e-6, B=2e-7, TF=0.0008),
                  dict(rated_voltage=24.0, rated_current=15.0, rated_speed_rpm=12000.0, pole_pairs=7)),
    "hurst075": (dict(r=2.832, ld=2.4235e-3, lq=2.3278e-3, lam_true=0.0417238 / 5, pole_pairs=5, J=5.538e-6, B=1.53e-5,
                      TF=0.0016927, noise_a=0.004), dict(rated_voltage=24.0, rated_current=1.16, rated_speed_rpm=6000.0, pole_pairs=5)),
    "leadshine200": (dict(r=0.155, ld=165.5e-6, lq=193.4e-6, lam_true=0.00672, pole_pairs=5, J=1.404e-5, B=2e-5, TF=0.01),
                     dict(rated_voltage=24.0, rated_current=10.0, rated_speed_rpm=4000.0, pole_pairs=5)),
    "servo_hl": (dict(r=1.5, ld=8e-3, lq=9e-3, lam_true=0.06, pole_pairs=4, J=4e-4, B=1e-4, TF=0.03, noise_a=0.006),
                 dict(rated_voltage=24.0, rated_current=3.0, rated_speed_rpm=1500.0, pole_pairs=4)),
    "gimbal": (dict(r=6.0, ld=1.2e-3, lq=1.2e-3, lam_true=0.0035, pole_pairs=7, J=2e-6, B=1e-6, TF=0.0006, noise_a=0.003),
               dict(rated_voltage=24.0, rated_current=0.6, rated_speed_rpm=3000.0, pole_pairs=7)),
}


def sim_motor(name: str, seed: int = 1) -> Tuple["SimBackend", MotorParams]:
    sk, mk = SIM_MOTORS[name]
    return SimBackend(seed=seed, **sk), MotorParams(**mk)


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
        self.lq_known: Optional[float] = None    # q-axis inductance [H] from the locked q test
        self.r_dc: Optional[float] = None        # R from the last DC ramp (goes with dead_v / dead_knee)
        self.dead_v: float = 0.0                 # dead-time voltage drop per phase [V] (DC ramp) ...
        self.dead_knee: float = 0.0              # ... linear below this phase current [A]
        self.bemf: Optional["BemfResult"] = None # last I-f back-EMF measurement
        self.loop_delay_s: float = 75e-6
        self.q_mode = "locked"
        self.refine = True                        # closed-loop refinement of the identification
        self._mot_par: Optional[bool] = None      # firmware has mcf.mot (checked once)
        self.flux_known: Optional[float] = None   # measured flux linkage [V*s/rad el]: caps the test speeds
        self.speed_a: Optional[float] = None      # identified speed-loop torque gain a [(rad/s el)/s per A]
        self._flux_measuring = False              # back-EMF measurement running: no flux parameter for the limits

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
        if imag > self.i_abort():
            raise TunerAbort(f"|I|={imag:.2f} A above the abort limit")
        vdc = float(self.be.read(FW.VDC))
        if not (self.lim.vdc_min <= vdc <= self.lim.vdc_max):
            raise TunerAbort(f"DC bus {vdc:.1f} V outside [{self.lim.vdc_min}, {self.lim.vdc_max}] V")
        rpm = abs(float(self.be.read(FW.RPM)))
        if rpm > self.rpm_abort_limit():
            raise TunerAbort(f"speed {rpm:.0f} rpm above the abort limit {self.rpm_abort_limit():.0f} rpm")

    # ---- motor-relative limits ----------------------------------------
    def has_mot_par(self) -> bool:
        """firmware with run-time motor parameters (mcf.mot): pole pairs, speed range and startup set by the tool"""
        if self._mot_par is None:
            try:
                self._mot_par = int(self.be.read(FW.MOT_MAGIC)) == MOT_PAR_MAGIC
            except Exception:                                      # noqa: BLE001
                self._mot_par = False
        return self._mot_par

    def rpm_test_max(self, use_param: bool = True) -> float:
        """highest mechanical speed a test may command: rated speed, electrical-frequency and absolute caps, and 75 %
        back-EMF of the voltage limit with the measured flux (or, with use_param, the estimator flux parameter)"""
        m = self.motor
        f_cap = self.lim.f_el_max_hz * 60.0 / max(m.pole_pairs, 1)
        if not self.has_mot_par():
            return self.lim.max_test_rpm
        cap = min(max(m.rated_speed_rpm, 1.0), self.lim.rpm_abs_max, f_cap)
        flux = self.flux_known
        if not flux and use_param:                             # not measured: the estimator parameter
            try:
                if int(self.be.read(FW.EP_MAGIC)) == 0xE57A:
                    flux = float(self.be.read(FW.EP_FLUX))
            except Exception:                                  # noqa: BLE001
                flux = None
        if flux and flux > 0:                                  # back-EMF at most 75 % of the voltage limit
            cap = min(cap, 0.75 * self.vmax() / flux / (MCF_RPM_TO_RADS * max(m.pole_pairs, 1)))
        return float(cap)

    def flux_hint(self):
        """(flux linkage [V*s/rad el], source) for derived quantities such as J from the speed-loop gain a:
        the measured value, else the run-time estimator parameter in the target, else the compiled-in motor."""
        if self.flux_known and self.flux_known > 0:
            return float(self.flux_known), "measured"
        try:
            if int(self.be.read(FW.EP_MAGIC)) == 0xE57A:
                f = float(self.be.read(FW.EP_FLUX))
                if f > 0:
                    return f, "estimator parameter"
        except Exception:                                      # noqa: BLE001
            pass
        return MCF_FLUX_E, "compiled-in default"

    def rpm_abort_limit(self) -> float:
        if not self.has_mot_par():
            return self.lim.rpm_abort
        hi = self.rpm_test_max(use_param=not self._flux_measuring)
        return float(min(self.lim.rpm_abort_ratio * hi, self.lim.rpm_abs_max * 1.1))

    def rpm_test_min(self) -> float:
        """lowest speed a sensorless test may use: 1.5 x the firmware minimum speed"""
        if not self.has_mot_par():
            return self.lim.min_test_rpm
        return float(min(1.5 * float(self.be.read(FW.mot("speedMinRpm"))), 0.5 * self.rpm_test_max()))

    def startup_time(self) -> float:
        """duration of the I-f startup of the firmware [s] (from its run-time parameters)"""
        if not self.has_mot_par():
            return 0.0
        try:
            w0, w1 = float(self.be.read(FW.mot("stOmega0"))), float(self.be.read(FW.mot("stOmega1")))
            a0, a1 = float(self.be.read(FW.mot("stAccel0"))), float(self.be.read(FW.mot("stAccel1")))
            return w0 / max(a0, 1.0) + max(w1 - w0, 0.0) / max(a1, 1.0) + 1.0
        except Exception:                                     # noqa: BLE001
            return 0.0

    def sync_pole_pairs(self):
        """the firmware converts rpm with its run-time pole pairs: make them the ones of the motor data"""
        if self.has_mot_par():
            pp = float(self.motor.pole_pairs)
            if abs(float(self.be.read(FW.mot("polePairs"))) - pp) > 1e-3:
                self.be.write(FW.mot("polePairs"), pp)
                self.log(f"firmware pole pairs set to {pp:.0f}")

    def vmax(self) -> float:
        """largest phase-voltage amplitude the modulator makes at the present bus voltage [V]"""
        return VLIM_PER_VDC * float(self.be.read(FW.VDC))

    def i_abort(self) -> float:
        return min(self.lim.imag_abort_a, 1.2 * self.motor.rated_current + 0.5)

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
        if getattr(self, "_hfi_used", False):                 # first: no torque, no injection, then leave the mode
            steps = [(FW.hfi("iqCmd"), 0), (FW.hfi("idCmd"), 0), (FW.hfi("speedLoop"), 0), (FW.hfi("run"), 0)] + steps
        if getattr(self, "_hall_used", False):
            steps = [(FW.hall("iqCmd"), 0), (FW.hall("idCmd"), 0), (FW.hall("speedLoop"), 0), (FW.hall("run"), 0)] + steps
        if getattr(self, "_qei_used", False):
            steps = [(FW.qei("posLoop"), 0), (FW.qei("iqCmd"), 0), (FW.qei("idCmd"), 0), (FW.qei("speedLoop"), 0), (FW.qei("run"), 0)] + steps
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
        self.sync_pole_pairs()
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
            test_rpm=min(max(tp.test_rpm if tp.test_rpm else s["test_rpm"], self.rpm_test_min()),
                         0.6 * self.rpm_test_max() if self.has_mot_par() else self.lim.max_test_rpm),
            halfperiod_s=tp.halfperiod_s if tp.halfperiod_s else s["halfperiod_s"],
        )
        # keep the PI output voltage step well inside the bus voltage
        g = self.read_gains()
        kp = g["kp_d"] if axis == "d" else g["kp_q"]
        r_guess = self.r_lock or self.r_known or nameplate_estimate(self.motor)[0]
        vstep = 2 * prm["amp_a"] * (kp + r_guess)
        vmax = 0.25 * float(self.be.read(FW.VDC))
        if vstep > vmax:
            prm["amp_a"] = max(min(0.2, 0.05 * self.motor.rated_current), prm["amp_a"] * vmax / vstep)
            self.log(f"perturbation reduced to {prm['amp_a']:.2f} A to keep the voltage step inside the bus")
        self._dead_bias(axis, prm)
        # the bias (R * I) must leave room for the perturbation inside the voltage limit
        vb = r_guess * (prm["bias_a"] + prm["amp_a"])
        if vb > 0.5 * VLIM_PER_VDC * float(self.be.read(FW.VDC)):
            prm["bias_a"] = max(0.05, 0.5 * VLIM_PER_VDC * float(self.be.read(FW.VDC)) / r_guess - prm["amp_a"])
            self.log(f"d bias reduced to {prm['bias_a']:.2f} A (winding resistance {r_guess:.3g} ohm)")
        if prm["bias_a"] + prm["amp_a"] > self.lim.max_bias_a + self.lim.max_perturb_a:
            prm["bias_a"] = self.lim.max_bias_a
        return prm

    def _dead_bias(self, axis: str, prm: dict):
        """With the dead-time knee k known (DC ramp): hold the rotor with enough d current that no phase current enters
        the linear part of the dead-time drop during the steps (phases B, C carry half the bias) - otherwise it acts as
        an extra, current-dependent resistance and the loop shows a slow tail.  Limited by the tool limit."""
        if not (self.dead_knee > 0 and self._stationary(axis)):
            return
        amp = prm["amp_a"]
        need = 1.15 * (2.0 * self.dead_knee + amp if axis == "d" else 2.0 * (self.dead_knee + 0.87 * amp))
        lim = min(self.lim.max_bias_a, 0.6 * self.motor.rated_current + 0.5)
        if need > prm["bias_a"]:
            new = min(need, lim)
            if new > prm["bias_a"] * 1.02:
                self.log(f"d bias raised to {new:.2f} A: phase currents above the dead-time knee {self.dead_knee:.2f} A")
                prm["bias_a"] = new

    def _evaluate(self, axis: str, cap: Capture) -> AxisResult:
        d = axis == "d"
        setp, meas, volt = (FW.ICMD_D, FW.I_D, FW.V_D) if d else (FW.ICMD_Q, FW.I_Q, FW.V_Q)
        res = AxisResult(axis=axis, capture=cap)
        res.metrics = analyze_step(cap.t, cap.data[setp], cap.data[meas])
        omega = None if self._stationary(axis) else cap.data.get(FW.OMEGA)
        r_fix = self.r_lock if self.r_lock else (None if d else self.r_known)
        if not self.r_lock and self.r_dc and self._stationary(axis) and self.dead_v > 0:
            r_fix = self.r_dc          # DC-ramp R belongs to the dead-time model: use the pair (autotune after a measurement)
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
                                v_dead=v_dead)
        g = self.read_gains()
        res.kp, res.ki = (g["kp_d"], g["ki_d"]) if d else (g["kp_q"], g["ki_q"])
        if res.ident.ok and self.refine:
            res.ident = refine_closed_loop(cap.dt, cap.pre_samples, cap.data[setp], cap.data[meas], cap.data[volt],
                                           res.kp, res.ki, res.ident,
                                           vlim=0.5 * float(self.be.read(FW.VDC)), fit_r=r_fix is None,
                                           fit_kb=not self._stationary(axis),
                                           l_bounds_uh=None if (d or not self.l_known) else (0.5e6 * self.l_known, 2.0e6 * self.l_known),
                                           weight_window_s=None if self._stationary(axis) else 2.0e-3, dead_fn=dead_fn)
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
                    hi = 2.5e-3 if (axis == "q" and self._stationary(axis)) else 12e-3   # locked q: short pulses, the rotor must not turn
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


def suggest_speed_test(m: MotorParams, lim: SafetyLimits, rpm_lo: Optional[float] = None,
                       rpm_hi: Optional[float] = None) -> dict:
    lo = lim.min_test_rpm if rpm_lo is None else rpm_lo
    hi = lim.max_test_rpm if rpm_hi is None else rpm_hi
    base = min(max(0.3 * m.rated_speed_rpm, lo), hi)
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
    def speed_crossover(self, sp: Optional[SpeedTuneParams] = None) -> float:
        """Speed-loop crossover [rad/s]: the target bandwidth, or Kp_w * a with the identified torque gain if higher."""
        wc = 2.0 * math.pi * (sp.bandwidth_hz if sp is not None else SpeedTuneParams().bandwidth_hz)
        if self.speed_a:
            try:
                wc = max(wc, float(self.be.read(FW.KP_W)) * self.speed_a)
            except Exception:                                  # noqa: BLE001
                pass
        return wc

    def read_speed_gains(self) -> dict:
        return dict(kp_w=self.be.read(FW.KP_W), ki_w=self.be.read(FW.KI_W))

    def write_speed_gains(self, kp: float, ki: float):
        if not (math.isfinite(kp) and math.isfinite(ki)):
            raise TunerAbort("gains must be finite numbers")
        self.be.write(FW.KP_W, float(kp))
        self.be.write(FW.KI_W, float(ki))

    # ---- test session -------------------------------------------------
    def _speed_params(self, sp: SpeedTuneParams) -> dict:
        lo, hi = self.rpm_test_min(), self.rpm_test_max()
        if self.has_mot_par():
            hi = max(0.6 * hi, lo)                       # speed steps well inside the voltage / speed range
        s = suggest_speed_test(self.motor, self.lim, lo, hi)
        prm = dict(
            base_rpm=min(max(sp.base_rpm if sp.base_rpm else s["base_rpm"], lo), hi),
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
        self.sync_pole_pairs()
        be.write(FW.GUARD, GUARD_KEY)
        be.write(FW.SQ_VALUE, 0)
        be.write(FW.SQ_VEL, 0)
        be.write(FW.REMOTE, 1)
        be.write(FW.SPEED, prm["base_rpm"])
        be.write(FW.RUN, 1)
        self._wait_state(State.RUNNING, 8.0 + self.startup_time(), "RUNNING")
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
        if i.ok and math.isfinite(i.a) and i.a > 0:
            self.speed_a = float(i.a)
        flux, src = self.flux_hint()
        j = i.inertia_hint(self.motor, flux)
        self.log(f"[W] identified torque gain a = {i.a:.0f} (rad/s el)/s per A, friction b = {i.b:.2f} 1/s, "
                 f"delay {i.delay_s * 1e3:.1f} ms  (J ~ {j:.2e} kg*m^2 for lambda_e = {flux * 1e3:.3f} mV*s, {src})")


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

    def auto_rpms(self, fracs=(0.3, 0.45, 0.6)) -> Tuple[float, ...]:
        """test speeds as fractions of the motor's test speed range (firmware with run-time motor parameters), else the
        classic 1000 / 1250 / 1500 rpm"""
        if not self.has_mot_par():
            return tuple(float(x) for x in np.linspace(1000.0, 1500.0, len(fracs)))
        lo, hi = self.rpm_test_min(), self.rpm_test_max()
        return tuple(float(max(f * hi, lo)) for f in fracs)

    def calibrate_flux(self, sp: SpeedTuneParams, apply: bool = True, rpms=None) -> EstResult:
        """Flux linkage from the back-EMF amplitude and the independently measured rotation rate."""
        rpms = rpms or self.auto_rpms()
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
        wc = self.speed_crossover(sp)
        kv_min = PLL_KVEL_MIN_RATIO * wc
        # the scan judges the filtered speed estimate, which always looks quieter with lower poles; the same signal is
        # the speed-loop feedback, so poles near the speed crossover cost phase margin the scan cannot see
        allowed = [s for s in scales if orig["k_vel"] * s >= kv_min * 0.999]
        if len(allowed) < len(scales):
            self.log(f"[E] speed filter pole kept >= {kv_min:.0f} rad/s ({PLL_KVEL_MIN_RATIO:.0f} x the speed-loop "
                     f"crossover {wc:.0f} rad/s): " + (f"scales below x{min(allowed):.2f} skipped" if allowed else
                                                       "all scales raised"))
        if not allowed:
            s0 = kv_min / orig["k_vel"]
            allowed = [s0, 1.4 * s0, 2.0 * s0]
        scales = allowed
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
                if kv < kv_min * 0.999:
                    self.log(f"[E] lower filter poles would slow down the speed loop (speed pole >= {kv_min:.0f} rad/s)")
                    break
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
    c2_a: float = 0.0                 # fan / propeller term d2(iq)/d(w_mech)^2 [A per (rad/s)^2] (0: linear load)
    c2: float = 0.0                   # fan / propeller load torque coefficient [N*m*s^2/rad^2]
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
class BemfPoint:
    """one zero-current (coasting) capture during forced commutation"""
    ok: bool = False
    w_true: float = float("nan")      # electrical speed from the rotation of the voltage vector [rad/s]
    w_forced: float = float("nan")
    w_start: float = float("nan")     # speed at the start of the coasting window [rad/s el]
    amp: float = float("nan")         # back-EMF amplitude [V]
    flux: float = float("nan")        # amp / w [V*s/rad el]
    decel: float = float("nan")       # [rad/s^2 el] during the capture
    noise_pct: float = float("nan")
    i_rms: float = float("nan")       # residual current while coasting [A]
    sync: bool = False


@dataclass
class BemfResult:
    points: list = field(default_factory=list)
    flux: float = float("nan")
    flux_sd: float = float("nan")
    i_drag: float = float("nan")      # drag current that turned the rotor [A]
    accel_el: float = float("nan")    # forced acceleration that worked [rad/s^2 el]
    w_max: float = float("nan")
    iq_ramp: list = field(default_factory=list)
    iq_steady: list = field(default_factory=list)
    drive: list = field(default_factory=list)   # (forced speed, |e| while dragging) - fallback without coasting points
    from_drive: bool = False          # flux from the driven estimate (no usable coasting capture)
    desync_w: float = float("nan")    # forced speed at which the rotor lost synchronism with a current spike
    a_seed: float = float("nan")      # torque gain from the ramps [(rad/s el)/s per A]
    capture: Optional[Capture] = None
    axis: str = "b"


def analyze_bemf(dt: float, ea: np.ndarray, eb: np.ndarray, ia: Optional[np.ndarray] = None,
                 ib: Optional[np.ndarray] = None) -> BemfPoint:
    """Rotating back-EMF vector of a coasting rotor: phase fitted with a quadratic (the rotor slows down), amplitude by
    projection; flux = least squares of amplitude(t) = flux * w(t)."""
    out = BemfPoint()
    a, b = np.asarray(ea, float), np.asarray(eb, float)
    n = len(a)
    if n < 20:
        return out
    tt = np.arange(n) * dt
    th = np.unwrap(np.arctan2(b, a))
    if abs(th[-1] - th[0]) < 1.5 * math.pi:            # less than 3/4 of a revolution: the speed is not defined
        return out
    c2, c1, c0 = np.polyfit(tt, th, 2)
    thf = c0 + c1 * tt + c2 * tt * tt
    w = c1 + 2.0 * c2 * tt
    amp_t = a * np.cos(thf) + b * np.sin(thf)
    ws = np.abs(w)
    out.flux = float(np.sum(amp_t * ws) / max(np.sum(ws * ws), 1e-12))
    out.amp = float(np.mean(amp_t))
    out.w_true = float(np.mean(w))
    out.w_start = float(c1)
    out.decel = float(2.0 * c2)
    res = np.hypot(a - amp_t * np.cos(thf), b - amp_t * np.sin(thf))
    out.noise_pct = float(np.sqrt(np.mean(res ** 2)) / max(abs(out.amp), 1e-9) * 100.0)
    if ia is not None and ib is not None:
        out.i_rms = float(np.sqrt(np.mean(np.asarray(ia, float) ** 2 + np.asarray(ib, float) ** 2)))
    out.ok = out.amp > 0 and math.isfinite(out.flux) and out.flux > 0
    return out


def flux_from_points(pts: list) -> float:
    """flux from several speeds: slope of amplitude over speed (a constant voltage error drops out) when the speeds
    span enough, else the amplitude-weighted ratio"""
    w = np.array([abs(q.w_true) for q in pts])
    e = np.array([q.amp for q in pts])
    if (len(pts) >= 3 and w.max() > 1.8 * w.min()) or (len(pts) == 2 and w.max() > 2.5 * w.min()):
        slope, icpt = np.polyfit(w, e, 1)
        if slope > 0 and abs(icpt) < 0.15 * e.max():
            return float(slope)
    return float(np.sum(e * w) / np.sum(w * w))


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
    a_seed: float = float("nan")       # torque gain from the I-f ramps [(rad/s el)/s per A]
    dead_v: float = float("nan")       # dead-time voltage drop per phase [V] (DC ramp) ...
    dead_knee: float = float("nan")    # ... linear below this phase current [A]
    config: Optional[dict] = None      # firmware run-time motor parameters written for the measured motor
    bemf: Optional["BemfResult"] = None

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
    def ke_phase_peak_per_krpm(self) -> float: return ke_v_per_krpm(self.flux_e, self.pole_pairs)[2]
    @property
    def ke_ll_peak_per_krpm(self) -> float: return ke_v_per_krpm(self.flux_e, self.pole_pairs)[0]
    @property
    def ke_ll_rms_per_krpm(self) -> float: return ke_v_per_krpm(self.flux_e, self.pole_pairs)[1]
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
        ] + self.fan_rows() + self.dead_rows() + self.cogging_rows()

    def fan_rows(self) -> list:
        fr = self.friction
        if fr is None or not fr.c2 > 0:
            return []
        t1k = fr.c2 * (1000 * 2 * math.pi / 60) ** 2
        return [("Load torque rising with speed squared (fan / propeller)", f"{fr.c2 * 1e9:.3f}", "nNm*s^2/rad^2",
                 f"= {t1k * 1e3:.3f} mNm at 1000 rpm; iq rises faster than linearly with the speed")]

    def dead_rows(self) -> list:
        if not (math.isfinite(self.dead_v) and self.dead_v > 0):
            return []
        return [("Inverter dead-time / semiconductor drop (per phase)", f"{self.dead_v * 1e3:.0f}", "mV",
                 f"linear below {self.dead_knee:.2f} A phase current (DC ramp); subtracted in the R / L fits")]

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
        The top current follows the rating, the voltage it needs (R*I within 40 % of the voltage limit) and the
        tool limit, so the ramp works from milliohm drone windings to tens of ohms.
        """
        be = self.be
        top = min(self.lim.max_ramp_a, 0.85 * self.i_abort(), max(prm["bias_a"], 0.5 * self.motor.rated_current))
        r0 = self.r_known
        if r0 and r0 > 0:
            top = min(top, 0.4 * self.vmax() / r0)
        lv = top * np.array([0.03, 0.08, 0.15, 0.25, 0.4, 0.55, 0.7, 0.85, 1.0])
        seq = list(lv) + list(lv[::-1])
        be.write(FW.SQ_VALUE, 0)                           # no perturbation on top of the DC points
        cur = {float(x): [] for x in lv}
        vol = {float(x): [] for x in lv}
        settle = float(np.clip(6.0 * self._tau_cl("d"), 0.25, 3.0))
        for x in seq:
            be.write(FW.IREF_D, float(x))
            self._sleep(settle)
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
        r, err, sc, vdt = fit_r_dc(xs, ys)
        self.log("[M] DC ramp points (A, V): " + ", ".join(f"({x:.3f}, {y:.4f})" for x, y in zip(xs, ys))
                 + "  up/down V: " + ", ".join(f"{vol[k][0]:.4f}/{vol[k][-1]:.4f}" for k in vol))
        if not (math.isfinite(r) and 0.001 <= r <= 200.0):
            self.log(f"[M] DC resistance ramp not usable (fit {r}); R is taken from the step response")
            return None
        self.dead_v, self.dead_knee, self.r_dc = float(vdt), float(sc), float(r)
        self.log(f"[M] DC resistance ramp 0 - {top:.2f} A: R = {r:.4f} ohm (dead-time drop {vdt * 1e3:.0f} mV per phase, "
                 f"linear below {sc:.2f} A; residual {err * 1e3:.1f} mV)")
        if sc > 0.3 * top:
            self.log("[M] the dead-time drop is not yet constant at the top of the ramp: R is uncertain "
                     "(a larger rated current in the motor data allows a wider ramp)")
        return float(r)

    def _tau_cl(self, axis: str) -> float:
        """closed-loop time constant of the current loop with the gains in the target and the known plant"""
        g = self.read_gains()
        kp = g["kp_d"] if axis == "d" else g["kp_q"]
        ki = g["ki_d"] if axis == "d" else g["ki_q"]
        l = self.l_known or 1e-4
        r = self.r_lock or self.r_known or 0.1
        # dominant pole of PI + RL: L s^2 + (R + Kp) s + Ki = 0  -> slowest root
        a, b, c = l, r + kp, ki
        disc = b * b - 4 * a * c
        if disc >= 0:
            s1 = (-b + math.sqrt(disc)) / (2 * a)
            return 1.0 / max(abs(s1), 1e-3)
        return 2 * a / b

    def _bootstrap_loop(self, axis: str, prm: dict, bw_hz: float = 300.0, rounds: int = 9) -> bool:
        """From safe gains to measurement gains for the identified winding.

        The loop starts with gains that are stable for any winding (bootstrap, see KP_BOOT) or with the gains already
        in the target.  Each round captures the step response:
          * no usable response (current too slow for the half period): the gains are raised by up to 4x, as long as
            the crossover estimated from the measured rise time stays below 2*pi*300 Hz - this never destabilises,
            because a slow response means the winding inductance (or resistance) is large;
          * identification succeeded: the gains are designed for bw_hz on the identified R, L (pole-zero
            cancellation) and the capture is repeated until the design no longer changes.
        With low-inductance motors this also slows the stock gains down, so that the step is resolved
        (tau = L / (Kp + R) >= 4 control periods)."""
        d = axis == "d"
        wc_max = 2.0 * math.pi * 300.0
        for rnd in range(rounds):
            g = self.read_gains()
            kp, ki = (g["kp_d"], g["ki_d"]) if d else (g["kp_q"], g["ki_q"])
            self._start_perturbation(axis, prm)
            self._sleep(0.1 + min(4.0 * prm["halfperiod_s"], 1.0))
            res = self._evaluate(axis, self._capture(axis, prm, start=(rnd == 0)))
            m, i = res.metrics, res.ident
            rise = m.rise_time_s if (m is not None and m.ok and math.isfinite(m.rise_time_s)) else float("nan")
            slow = (not math.isfinite(rise)) or rise > 0.35 * prm["halfperiod_s"]
            if i is not None and i.ok and i.refined:
                r = self.r_lock or i.r
                tau = i.l / max(kp + r, 1e-9)
                kp_n, ki_n = design_pi(r, i.l, bw_hz)
                if d:
                    self.r_known = r
                    self.l_known = i.l
                if (not slow and tau >= 4.0 * TS and abs(kp_n - kp) < 0.15 * kp) or abs(kp_n - kp) < 0.1 * kp:
                    return True
                self.log(f"[M] {axis.upper()}: R = {r:.4g} ohm, L = {i.l * 1e6:.4g} uH identified at Kp = {kp:.4g}: "
                         f"measurement gains Kp = {kp_n:.4g} V/A, Ki = {ki_n:.4g} V/A/s ({bw_hz:.0f} Hz)")
            elif slow:
                wc = 2.2 / rise if math.isfinite(rise) else 0.0
                f = 4.0 if wc <= 0 else float(np.clip(wc_max / wc, 1.0, 4.0))
                if f < 1.3:
                    if prm["halfperiod_s"] >= 0.04:
                        self.log(f"[M] {axis.upper()}: no identification at the gain limit (rise {rise * 1e3:.2f} ms)")
                        return False
                    prm["halfperiod_s"] = min(3.0 * prm["halfperiod_s"], 0.04)   # slow winding: longer steps
                    self.log(f"[M] {axis.upper()}: half period of the steps {prm['halfperiod_s'] * 1e3:.1f} ms")
                    continue
                kp_n, ki_n = kp * f, ki * f
                self.log(f"[M] {axis.upper()}: current response too slow at Kp = {kp:.4g} V/A "
                         f"({'no usable step' if not math.isfinite(rise) else f'rise {rise * 1e3:.2f} ms'}): gains x{f:.1f}")
            else:
                kp_n, ki_n = 0.3 * kp, 0.3 * ki
                self.log(f"[M] {axis.upper()} identification failed at Kp = {kp:.4g} "
                         f"({i.message if i else 'no data'}), retrying with lower gains")
            kp_n = float(np.clip(kp_n, 1e-4, self.lim.write[FW.KP_D][1]))
            ki_n = float(np.clip(ki_n, 0.05, self.lim.write[FW.KI_D][1]))
            self.write_gains(axis, kp_n, ki_n)
            self._sleep(0.1)
        return False

    def measure_rl(self, tp: TuneParams, repeats: int = 3, bootstrap: bool = True) -> dict:
        """R, Ld, Lq with the rotor held on the d axis.  With bootstrap (default) nothing has to be known about the
        motor: the current loops start with gains that are stable for any winding and are adapted to the measured
        one; afterwards the target keeps current-loop gains designed for the measured winding (300 Hz)."""
        self.loop_delay_s = tp.loop_delay_us * 1e-6
        self.q_mode = "locked"
        self.r_known = None
        self.l_known = None
        self.r_lock = None
        out = dict(r=[], ld=[], lq=[])
        g0 = self.read_gains()
        ok = False
        try:
            if bootstrap:
                self.log(f"[M] bootstrap current-loop gains Kp = {KP_BOOT:.4g} V/A, Ki = {KI_BOOT:.4g} V/A/s "
                         f"(stable for every winding above {L_BOOT_MIN * 1e6:.0f} uH)")
                for ax in ("d", "q"):
                    self.write_gains(ax, KP_BOOT, KI_BOOT)
            for axis in ("d", "q"):
                try:
                    prm = self._params(axis, tp)
                    if not tp.halfperiod_s:
                        prm["halfperiod_s"] = min(prm["halfperiod_s"], 2.5e-3)   # <= 2.5 ms: every control period is captured
                    if axis == "q":
                        gd = self.read_gains()
                        self.write_gains("q", gd["kp_d"], gd["ki_d"])            # Lq ~ Ld: start from the d design
                    self._enter_test(axis, prm)
                    if not self._bootstrap_loop(axis, prm):
                        raise TunerAbort(f"[M] {axis.upper()}: no usable current response - check the motor connection")
                    if axis == "d":
                        self.r_lock = self._measure_r_dc(prm)
                        b0 = prm["bias_a"]
                        self._dead_bias("d", prm)
                        if prm["bias_a"] != b0:
                            self.be.write(FW.IREF_D, float(prm["bias_a"]))
                            self._sleep(0.3)
                        if self.r_lock:
                            self._bootstrap_loop(axis, prm)                      # redesign with the DC resistance
                    self._start_perturbation(axis, prm)
                    for k in range(repeats):
                        cap = self._capture(axis, prm, start=(k == 0))
                        res = self._evaluate(axis, cap)
                        i = res.ident
                        if i is None or not i.ok:
                            self.log(f"[M] {axis.upper()} capture {k + 1}: identification failed ({i.message if i else 'no data'})")
                            continue
                        self.log(f"[M] {axis.upper()} capture {k + 1}: R = {i.r:.4f} ohm, L = {i.l * 1e6:.2f} uH")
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
                if axis == "q" and out["lq"]:
                    self.lq_known = float(np.mean(out["lq"]))
            ok = bool(out["r"] and out["ld"] and out["lq"])
        finally:
            self.r_lock = None
            if ok:
                r, ld, lq = float(np.mean(out["r"])), float(np.mean(out["ld"])), float(np.mean(out["lq"]))
                bw = run_bandwidth(r, 0.5 * (ld + lq))
                for ax, l in (("d", ld), ("q", lq)):
                    kp, ki = design_pi(r, l, bw)
                    self.write_gains(ax, float(np.clip(kp, 1e-4, self.lim.write[FW.KP_D][1])),
                                     float(np.clip(ki, 0.05, self.lim.write[FW.KI_D][1])))
                g = self.read_gains()
                self.log(f"[M] current-loop gains for the measured winding ({bw:.0f} Hz): Id Kp {g['kp_d']:.4g} Ki {g['ki_d']:.4g}, "
                         f"Iq Kp {g['kp_q']:.4g} Ki {g['ki_q']:.4g}")
            else:
                for ax, (kp, ki) in (("d", (g0["kp_d"], g0["ki_d"])), ("q", (g0["kp_q"], g0["ki_q"]))):
                    try:
                        self.write_gains(ax, kp, ki)               # failed: leave the controller as it was found
                    except Exception as exc:                        # noqa: BLE001
                        self.log(f"[M] could not restore the {ax} gains: {exc}")
        if not ok:
            raise TunerAbort("[M] R / L measurement failed: not enough valid captures")
        return out

    # ---- back-EMF constant: I-f drag, then zero current ---------------------
    def _wait_forced(self, target: float, timeout: float):
        end = time.time() + timeout
        while True:
            now = float(self.be.read(FW.OVR_NOW))
            if abs(now - target) <= max(0.5, 1e-3 * abs(target)):
                return
            if time.time() > end:
                raise TunerAbort(f"[M] forced speed did not reach {target:.0f} rad/s el (now {now:.0f})")
            self._watch()
            self._sleep(0.05)

    def _bemf_capture(self, w_el: float, i_drag: float) -> Tuple["BemfPoint", Capture]:
        """Drive current to zero (the current loop holds i = 0 while the rotor coasts) and capture the voltage: with
        no current the estimated back-EMF e = v - R*i - L*di/dt is the motor voltage itself, independent of R and L."""
        be = self.be
        chans = [FW.ES_A, FW.ES_B, FW.IAB_A, FW.IAB_B]
        n = scope_samples(len(chans) + 1)
        period = 2.0 * math.pi / max(abs(w_el), 1.0)
        pre = 6
        # the current needs a few closed-loop time constants to reach zero (long for a slow loop on a small winding)
        t_decay = 6.0 * self._tau_cl("d") if self.l_known else 1.5e-3
        t_win = max(1.0 * period + t_decay + 1.0e-3, 4e-3)
        factor = int(np.clip(math.ceil(t_win / ((n - pre) * TS)), 1, 60))
        cap = be.capture(chans, FW.IREF_D, 0.5 * i_drag, False, factor, pre, 3.0,
                         start_cb=lambda: be.write(FW.IREF_D, 0.0), poll_cb=self._watch)
        be.write(FW.IREF_D, float(i_drag))
        d = cap.data
        ia, ib = d[FW.IAB_A], d[FW.IAB_B]
        # analysis starts where the measured current has decayed (data driven), at least 1 ms after the step
        im = np.hypot(ia, ib)
        k0 = pre + max(3, int(math.ceil(1.0e-3 / cap.dt)))
        low = im < 0.2 * i_drag
        k = k0
        while k < len(im) - 3 and not low[k:k + 3].all():
            k += 1
        skip = k + max(1, int(math.ceil(0.3e-3 / cap.dt)))
        ea, eb = d[FW.ES_A], d[FW.ES_B]
        if self.dead_v > 0 and self.dead_knee > 0:
            # the residual current lies in the linear part of the dead-time drop: there it acts like a resistance
            dva, dvb = dead_ab(ia, ib, self.dead_v, self.dead_knee)
            ea, eb = ea - dva, eb - dvb
        bp = analyze_bemf(cap.dt, ea[skip:], eb[skip:], ia[skip:], ib[skip:])
        bp.w_forced = float(w_el)
        return bp, cap

    def _torque_capture(self, trigger_level: Optional[float] = None, rising: bool = True, factor: int = 4,
                        w_el: float = 0.0) -> Tuple[float, float]:
        """mean torque-producing current (component of i along the back-EMF) and |e| during forced commutation;
        e is corrected for the dead-time drop and (at the forced speed w_el) for Ld - L0: the drag current lies on the
        rotor d axis, the firmware model uses L0"""
        chans = [FW.ES_A, FW.ES_B, FW.IAB_A, FW.IAB_B]
        if trigger_level is None:
            cap = self.be.capture(chans, None, 0.0, True, factor, 0, 4.0, poll_cb=self._watch)
        else:
            cap = self.be.capture(chans, FW.OVR_NOW, trigger_level, rising, factor, 0, 6.0, poll_cb=self._watch)
        d = cap.data
        ia, ib = d[FW.IAB_A], d[FW.IAB_B]
        # the firmware back-EMF has no dead-time model: the drop lies along the current and would tilt e at low speed
        if self.dead_v > 0 and self.dead_knee > 0:
            dva, dvb = dead_ab(ia, ib, self.dead_v, self.dead_knee)
        else:
            dva = dvb = 0.0
        ea, eb = d[FW.ES_A] - dva, d[FW.ES_B] - dvb
        if w_el and self.l_known and self.lq_known:
            dl = self.l_known - 0.5 * (self.l_known + self.lq_known)
            ea, eb = ea + dl * w_el * ib, eb - dl * w_el * ia
        amp = np.hypot(ea, eb)
        iq_t = (ea * ia + eb * ib) / np.maximum(amp, 1e-6)
        return float(np.mean(iq_t)), float(np.mean(amp))

    def measure_bemf_if(self, rpms: Optional[Tuple[float, ...]] = None) -> "BemfResult":
        """Back-EMF constant without any prior knowledge of the motor (and without the sensorless estimator).

        The rotor is dragged by a rotating d current (I-f, commutation override with a firmware slew), the current is
        then set to zero for a few electrical periods: the current loop holds i = 0 while the rotor coasts, so the
        captured voltage is the back-EMF itself.  Its rotation rate is the true electrical speed (also the check that the
        rotor followed the field), amplitude / rate is the flux linkage.  The first speed is low; the next ones are
        chosen from the measured flux so that the back-EMF fills 25 ... 55 % of the voltage limit.  During the ramps the
        extra torque current against the steady one gives the torque gain a = p*Kt/J (seed of the speed loop).
        """
        be = self.be
        p = self.motor.pole_pairs
        res = BemfResult()
        i_drag = float(np.clip(0.3 * self.motor.rated_current, 0.1, self.lim.max_bias_a))
        if self.r_known:
            i_drag = min(i_drag, 0.25 * self.vmax() / self.r_known)
        res.i_drag = i_drag
        # electrical speed limit; the flux is what is measured here - a parameter left from another motor must not cap it
        # (the ladder below keeps the back-EMF inside the voltage limit from the first measured point on)
        self.flux_known = None
        self._flux_measuring = True
        w_cap = self.rpm_test_max(use_param=False) * MCF_RPM_TO_RADS * p
        if self.has_mot_par():
            # the overspeed fault may still be set for another motor: allow the range of this measurement
            ovs = float(np.clip(1.3 * self.rpm_test_max(use_param=False), *MOT_FIELDS["overspeedRpm"]))
            if float(be.read(FW.mot("overspeedRpm"))) < ovs:
                be.write(FW.mot("overspeedRpm"), ovs)
                self.log(f"[M] firmware overspeed limit set to {ovs:.0f} rpm for the measurement")
        w_cap = min(w_cap, 2 * math.pi * self.lim.f_el_max_hz, self.lim.write[FW.OVR_OMEGA][1])
        if rpms:
            ladder = [min(r * MCF_RPM_TO_RADS * p, w_cap) for r in rpms]
        else:
            ladder = None
        if self.motor.kv_rpm_per_v > 0:
            lam_g = 60.0 / (2 * math.pi * self.motor.kv_rpm_per_v * math.sqrt(3.0)) / p
            w1 = 0.2 * self.vmax() / lam_g
        else:
            w1 = 0.05 * self.motor.rated_speed_rpm * MCF_RPM_TO_RADS * p
        w1 = float(np.clip(w1, 30.0, min(600.0, 0.5 * w_cap)))
        rate = float(np.clip(w1 / 1.5, 20.0, 3000.0))
        res.accel_el = 0.0
        if self.r_known and self.l_known and self.has_est_params():
            # the estimated back-EMF compensates R*i and L*di/dt: right model -> the torque current is right too
            self.write_est_params(rs=self.r_known, l0=0.5 * (self.l_known + (self.lq_known or self.l_known)), ramp_s=0.0)
        lam = float("nan")
        alpha = rate                                     # forced acceleration of the ramp up (raised for the torque seed)
        a_pts = []                                       # (alpha, extra torque current) of ramps with the rotor in sync
        try:
            self._enter_test("d", dict(bias_a=i_drag))
            be.write(FW.OVR_RATE, 0.0)
            be.write(FW.OVR_OMEGA, 0.0)
            target = ladder[0] if ladder else w1
            frac = (0.25, 0.4, 0.55)                      # back-EMF targets relative to the voltage limit
            retried = False
            k = 0
            n_strong = 0
            n_between = 0
            try:
                while k < (len(ladder) if ladder else 6):
                    # every point is a ramp from standstill: after the coasting capture the rotor need not re-synchronise
                    w = target
                    t_ramp = w / alpha
                    be.write(FW.OVR_RATE, float(alpha))
                    be.write(FW.OVR_OMEGA, float(w))
                    iq_r = float("nan")
                    if self.r_known and t_ramp > 0.03:
                        try:                                  # torque current in the upper half of the ramp (large back-EMF)
                            f_r = int(np.clip(math.floor(0.35 * t_ramp / (scope_samples(5) * TS)), 1, 60))
                            iq_r = self._torque_capture(0.55 * w, True, f_r)[0]
                        except TimeoutError:
                            pass
                    self._wait_forced(w, t_ramp + 5.0)
                    self._sleep(0.6)
                    self._watch()
                    f_d = int(np.clip(math.ceil(3.0 * 2 * math.pi / w / (scope_samples(4, False) * TS)), 1, 60))
                    iq_s, e_drive = self._torque_capture(None, factor=f_d, w_el=w)
                    lam_drive = e_drive / w                  # good once R, L and the dead time are known, else only a guide
                    res.drive.append((w, e_drive))
                    bp, cap = self._bemf_capture(w, i_drag)
                    bp.sync = bp.ok and abs(bp.w_start / w - 1.0) < 0.12 and bp.w_true > 0.5 * w
                    res.points.append(bp)
                    res.capture = cap
                    d_iq = iq_r - iq_s
                    txt_ramp = f"; ramp torque current {d_iq * 1e3:+.0f} mA" if math.isfinite(d_iq) else ""
                    txt_sync = "" if bp.sync else "  (rotor not in sync / capture not usable)"
                    self.log(f"[M] I-f {w:.0f} rad/s el ({w / (MCF_RPM_TO_RADS * p):.0f} rpm, ramp {alpha:.0f} rad/s^2): "
                             f"driven |e| {e_drive:.3f} V (~{lam_drive * 1e3:.3f} mV*s); coasting: back-EMF {bp.amp:.3f} V at "
                             f"{bp.w_start:.0f} -> {bp.w_true:.0f} rad/s el, flux {bp.flux * 1e3:.4f} mV*s{txt_sync} "
                             f"(fit {bp.noise_pct:.1f} %, |i| {bp.i_rms * 1e3:.0f} mA){txt_ramp}")
                    if self.on_capture:
                        self.on_capture(res)
                    # back to standstill with the drag current on (the rotor follows, or comes to rest by itself)
                    be.write(FW.OVR_OMEGA, 0.0)
                    self._wait_forced(0.0, w / alpha + 5.0)
                    self._sleep(0.4)
                    # without a coasting result the driven back-EMF shows whether the rotor turns with the field
                    if any(q.sync for q in res.points):
                        lam_ref = flux_from_points([q for q in res.points if q.sync])
                    else:                                     # earlier driven points (not this one)
                        prev = [e_ / w_ for w_, e_ in res.drive[:-1] if e_ > 0.04 * self.vmax()]
                        lam_ref = float(np.mean(prev)) if prev else float("nan")
                    follows = bp.sync or (math.isfinite(lam_ref) and abs(lam_drive / lam_ref - 1.0) < 0.1
                                          and e_drive > 0.1 * self.vmax())
                    if not follows:
                        if alpha > rate * 1.01 and not retried:
                            alpha = max(rate, alpha / 4.0)    # lost at the faster ramp: repeat slower
                            retried = True
                            self.log(f"[M] repeating with the ramp {alpha:.0f} rad/s^2")
                            continue
                        ok_w = [q.w_forced for q in res.points if q.sync]
                        if ok_w and w > 1.3 * max(ok_w) and n_between < 2:
                            # the drag does not hold the rotor up to this speed (I-f loses damping at high speed):
                            # one more point half way (geometric mean) to the last speed that worked
                            target = math.sqrt(w * max(ok_w))
                            n_between += 1
                            retried = False
                            self.log(f"[M] the rotor does not follow at {w:.0f} rad/s el: next point {target:.0f} rad/s el")
                            continue
                        if e_drive < 0.02 * self.vmax():
                            self.log("[M] no back-EMF while dragging: the rotor does not turn")
                            break
                    if follows:
                        res.accel_el = max(res.accel_el, alpha)
                        if math.isfinite(d_iq):
                            a_pts.append((alpha, d_iq))
                            if d_iq < 0.1 * i_drag and alpha < 2e4:   # torque too small to read: steeper ramp next time
                                alpha = min(alpha * 4.0, 2e4)
                    retried = False
                    k += 1
                    if ladder:
                        if k >= len(ladder):
                            break
                        target = ladder[k]
                        continue
                    good = [q for q in res.points if q.sync and q.amp > 0.04 * self.vmax()]
                    lam = flux_from_points(good) if good else (lam_drive if e_drive > 0.04 * self.vmax() else float("nan"))
                    if not math.isfinite(lam):
                        target = min(3.0 * w, w_cap)                  # back-EMF still too small to judge: speed x3
                    elif not good:
                        # coasting not usable yet (heavy / high-friction rotor at low speed): higher speed, up to the voltage
                        l0 = self.l_known or 0.0
                        rr = self.r_known or 0.0
                        w_v = (0.8 * self.vmax() - rr * i_drag) / (lam + l0 * i_drag)
                        target = min(1.6 * w, w_v, w_cap)
                        n_strong = 1 if target <= w * 1.05 else 0
                    else:
                        n_strong = len([q for q in good if q.amp >= 0.2 * self.vmax()])
                        if n_strong >= len(frac):
                            break
                        ws = [abs(q.w_true) for q in good]
                        if len(good) >= 3 and n_strong >= 1 and max(ws) > 2.5 * min(ws):
                            break                         # enough for the offset-free slope: no need to push the drag
                        l0 = self.l_known or 0.0
                        rr = self.r_known or 0.0
                        w_v = (0.8 * self.vmax() - rr * i_drag) / (lam + l0 * i_drag)   # voltage while dragging
                        # next back-EMF fraction in order (a changing flux estimate must not repeat a fraction)
                        above = [f * self.vmax() / lam for f in frac[n_strong:] if f * self.vmax() / lam > 1.05 * w]
                        w_best = max([q.w_forced for q in res.points if q.sync] or [w])
                        target = min(min(above) if above else w, w_v, w_cap, 2.0 * w_best)
                    if target <= w * 1.05 and n_strong >= 1:
                        break
            except TunerAbort as exc:
                # a low-impedance winding (drone motor) makes a current spike when the rotor slips at speed: the
                # safety watch / firmware switched off.  Outputs off, let the rotor coast, keep the points measured.
                txt = str(exc)
                if self.cancel or not (txt.startswith("|I|=") or "overcurrent" in txt) or not any(q.sync for q in res.points):
                    raise
                self.log(f"[M] the rotor lost synchronism on the way to {target:.0f} rad/s el ({txt}): outputs off, "
                         f"the measurement continues with the {sum(q.sync for q in res.points)} speeds measured")
                self.safe_state()
                self._sleep(3.0)                          # the rotor coasts down
                if int(be.read(FW.STATE)) == State.FAULT:
                    be.write(FW.CLEAR, 1)
                    self._wait_state([State.STOPPED, State.INIT], 5.0, "fault cleared")
                    self._wait_state(State.STOPPED, 5.0, "STOPPED")
                res.desync_w = float(target)
        finally:
            self._flux_measuring = False
            self._leave_test()                            # outputs off first: a spinning rotor just coasts
            try:
                be.write(FW.OVR_RATE, 0.0)
                be.write(FW.OVR_OMEGA, 0.0)
            except Exception:                                           # noqa: BLE001
                pass
        good = [q for q in res.points if q.sync]
        drive_ok = [(w_, e_) for w_, e_ in res.drive if e_ > 0.1 * self.vmax()] if self.r_known else []
        if not good and not drive_ok:
            raise TunerAbort("[M] back-EMF measurement failed: the rotor did not follow the rotating field "
                             "(shaft blocked, or drag current too small)")
        if not good:
            # no coasting capture (the rotor stops within an electrical revolution at the speeds the bus allows):
            # back-EMF while dragging, corrected for R, L and the dead time
            ww = np.array([x[0] for x in drive_ok])
            ee = np.array([x[1] for x in drive_ok])
            res.flux = float(np.sum(ee * ww) / np.sum(ww * ww))
            res.flux_sd = float(np.std(ee / ww)) if len(ww) > 1 else float("nan")
            res.from_drive = True
            res.w_max = float(ww.max())
            self.flux_known = res.flux
            self.log(f"[M] no usable coasting capture: flux linkage {res.flux * 1e3:.4f} mV*s from the back-EMF while "
                     f"dragging ({len(ww)} speeds, corrected for R, L and the dead time)")
            self.bemf = res
            return res
        strong = [q for q in good if q.amp > 0.04 * self.vmax()] or good
        res.flux = flux_from_points(strong)
        self.flux_known = res.flux
        res.flux_sd = float(np.std([q.flux for q in strong])) if len(strong) > 1 else float("nan")
        res.w_max = max(q.w_true for q in good)
        # torque gain a = alpha / extra torque current, from the steepest ramps that kept the rotor in sync
        usable = [(al, di) for al, di in a_pts if di > 0.04 * i_drag]
        if usable:
            al = np.array([u[0] for u in usable])
            di = np.array([u[1] for u in usable])
            res.a_seed = float(np.sum(al * di) / np.sum(di * di))
        txt_a = (f"; torque gain seed a = {res.a_seed:.0f} (rad/s el)/s per A (J ~ {1.5 * p ** 2 * res.flux / res.a_seed:.2e} kg*m^2)"
                 if math.isfinite(res.a_seed) else "; ramp torque too small for a torque-gain seed")
        txt_sd = f" (spread {res.flux_sd / res.flux * 100:.1f} %)" if math.isfinite(res.flux_sd) else ""
        self.log(f"[M] flux linkage {res.flux * 1e3:.4f} mV*s from {len(strong)} speeds{txt_sd}{txt_a}")
        if self.motor.kv_rpm_per_v > 0:
            p_kv = 60.0 / (2 * math.pi * self.motor.kv_rpm_per_v * math.sqrt(3.0)) / res.flux
            self.log(f"[M] nameplate Kv {self.motor.kv_rpm_per_v:.0f} rpm/V corresponds to {p_kv:.2f} pole pairs "
                     f"for the measured flux (set: {p})")
        self.bemf = res
        return res

    # ---- back-EMF constant ---------------------------------------------
    def measure_bemf(self, sp: SpeedTuneParams, rpms=(1000.0, 1250.0, 1500.0)) -> list:
        res = self.calibrate_flux(sp, apply=False, rpms=rpms)
        return [row["flux"] for row in res.table]

    # ---- run-time configuration of the firmware for the measured motor ----------
    def sensorless_config(self, r: float, ld: float, lq: float, flux: float, i_start: float, accel_el: float,
                          w_if_max: float, a_seed: float = float("nan")) -> dict:
        """Firmware run-time parameters (mcf.mot.*) for sensorless running of the measured motor.

        Rules (all from measured values, so they scale from drone motors to large servo motors):
          * handover to the estimator where the back-EMF is 20 % of the voltage limit, at least 3x the resistive and
            dead-time drop, at most 40 % of the test speed and at most the highest speed the I-f drag worked at
          * I-f startup current = drag current that turned the rotor, acceleration = half of the steepest forced
            ramp that kept it in sync
          * estimator: decimated di/dt below 1750 rad/s el (lag of the 8-sample difference < 20 deg), sign selection
            at 36 % of the handover speed, di/dt clamp from the voltage limit / L
          * minimum speed where the back-EMF is 4 % of the voltage limit (at least 25 % of the handover speed)
          * speed-reference slew: 25 % of the maximum current through the torque gain (if known)
        """
        p = float(self.motor.pole_pairs)
        vmax = self.vmax()
        rpm_max = self.rpm_test_max()
        w_max = rpm_max * MCF_RPM_TO_RADS * p
        el_per_rpm = MCF_RPM_TO_RADS * p
        iq_max = float(min(self.motor.rated_current, 0.9 * self.i_abort()))
        drop = r * i_start + 4.0 / 3.0 * self.dead_v
        w_h = max(0.2 * vmax / flux, 3.0 * drop / flux)
        w_h = float(min(w_h, 0.4 * w_max, w_if_max if math.isfinite(w_if_max) and w_if_max > 0 else w_h))
        acc = float(max(0.5 * accel_el, 20.0))
        l0 = 0.5 * (ld + lq)
        w_min = max(0.04 * vmax / flux, 0.25 * w_h)
        if math.isfinite(a_seed) and a_seed > 0:
            slew = 0.25 * iq_max * a_seed / p
        else:
            slew = acc / p
        cfg = dict(
            polePairs=p, iqMax=iq_max,
            speedMinRpm=w_min / el_per_rpm, speedMaxRpm=rpm_max, overspeedRpm=1.3 * rpm_max,
            accelMech=slew, decelMech=slew,
            stCurrent=float(i_start), stRamp=float(i_start / 0.25),
            stAccel0=acc, stAccel1=acc, stOmega0=0.6 * w_h, stOmega1=w_h,
            stDampThresh=0.4 * w_h, stDampGain=2.0 * i_start / w_h, stDampIqMax=0.13 * i_start,
            stRampdownEndI=0.05 * i_start,
            lsThreshold=min(1750.0, w_max), baseSpeed=0.36 * w_h,
            diLimit=max(2600.0 * iq_max, 0.3 * vmax / max(l0, 1e-7)),
            stopTrackMinRpm=0.5 * w_h / el_per_rpm,
            cogRpmFull=0.25 * rpm_max, cogRpmZero=0.5 * rpm_max,
        )
        for k, v in cfg.items():                               # stay inside the write ranges
            lo, hi = MOT_FIELDS[k]
            cfg[k] = float(min(max(v, lo), hi))
        return cfg

    def write_motor_config(self, cfg: dict):
        if not self.has_mot_par():
            raise TunerAbort("the firmware on the chip has no run-time motor parameters (mcf.mot): build and flash the "
                             "current mb_float.X")
        for k, v in cfg.items():
            self.be.write(FW.mot(k), float(v))
        self.log("[M] firmware motor parameters: " + ", ".join(f"{k} {v:.4g}" for k, v in cfg.items()))

    def read_motor_config(self) -> dict:
        return {k: float(self.be.read(FW.mot(k))) for k in MOT_FIELDS} if self.has_mot_par() else {}

    def configure_sensorless(self, m: "MotorMeasurement", speed_bw_hz: float = 8.0) -> dict:
        """Estimator model, firmware motor parameters and a first speed PI for the measured motor."""
        if not (math.isfinite(m.r_phase) and math.isfinite(m.ld) and math.isfinite(m.flux_e)):
            raise TunerAbort("[M] R, L and the back-EMF constant must be measured before the motor can run sensorless")
        lq = m.lq if math.isfinite(m.lq) else m.ld
        b = self.bemf
        i_st = b.i_drag if b and math.isfinite(b.i_drag) else float(np.clip(0.3 * self.motor.rated_current, 0.1, self.lim.max_bias_a))
        acc = b.accel_el if b and b.accel_el > 0 else 200.0
        w_if = b.w_max if b else float("nan")
        a_seed = m.a_seed if math.isfinite(m.a_seed) else (b.a_seed if b else float("nan"))
        if self.has_est_params():
            # filter poles: the firmware defaults (a PLL tuning of another motor may have left very different ones)
            self.write_est_params(rs=m.r_phase, l0=0.5 * (m.ld + lq), flux=m.flux_e, k_esdq=PLL_KESDQ_DEFAULT,
                                  k_vel=PLL_KVEL_DEFAULT, ramp_s=0.0)
            self.log(f"[M] estimator model: Rs {m.r_phase:.4g} ohm, L0 {0.5 * (m.ld + lq) * 1e6:.4g} uH, "
                     f"flux {m.flux_e * 1e3:.4g} mV*s")
        cfg = self.sensorless_config(m.r_phase, m.ld, lq, m.flux_e, i_st, acc, w_if, a_seed)
        self.write_motor_config(cfg)
        if math.isfinite(a_seed) and a_seed > 0:
            kp, ki = design_speed_pi(a_seed, speed_bw_hz, 6.0)
            kp = float(np.clip(kp, 1e-5, self.lim.write[FW.KP_W][1]))
            ki = float(np.clip(ki, 1e-4, self.lim.write[FW.KI_W][1]))
            self.write_speed_gains(kp, ki)
            self.log(f"[M] speed PI for the torque gain a = {a_seed:.0f}: Kp {kp:.4g}, Ki {ki:.4g} ({speed_bw_hz:.0f} Hz)")
        else:
            self.log("[M] no torque-gain seed: the speed PI in the target is kept")
        m.config = cfg
        return cfg

    # ---- friction and damping ------------------------------------------
    def measure_friction(self, sp: SpeedTuneParams, flux_e: float, rpms=None, reps: int = 3) -> FrictionResult:
        """Steady unloaded iq against speed:  Kt*iq = Tf + B*w_mech  (all mechanical losses lumped).
        rpms=None: five speeds between 20 and 80 % of the test speed range."""
        p = self.motor.pole_pairs
        rpms = tuple(rpms) if rpms else self.auto_rpms((0.2, 0.35, 0.5, 0.65, 0.8))
        kt = 1.5 * p * flux_e
        try:
            prm = self._est_params(sp)
            prm["base_rpm"] = float(rpms[0])
            self._enter_speed_test(prm)
            pts = []
            i_stop = 0.45 * float(self.be.read(FW.mot("iqMax"))) if self.has_mot_par() else 0.45 * self.motor.rated_current
            for rpm in rpms:
                if pts and abs(pts[-1][1]) > i_stop:
                    self.log(f"[M] steady current {pts[-1][1]:.2f} A above {i_stop:.2f} A: no higher speeds (load on the shaft?)")
                    break
                self.be.write(FW.SPEED, float(rpm))
                self._sleep(3.5)                                    # the speed loop and the thermal state settle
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
            if len(pts) < 2:
                raise TunerAbort("[M] friction: fewer than two speeds below the current limit")
            quad = False
            if len(pts) >= 3:
                from scipy.optimize import nnls
                # load model iq = a + b*w + c*w^2 with a, b, c >= 0 (Coulomb, viscous, fan / propeller)
                c_q, _ = nnls(np.vstack([np.ones_like(x), x, x * x]).T, y)
                c_l, _ = nnls(np.vstack([np.ones_like(x), x]).T, y)
                r2 = float(np.sqrt(np.mean((c_q[0] + c_q[1] * x + c_q[2] * x * x - y) ** 2)))
                r1 = float(np.sqrt(np.mean((c_l[0] + c_l[1] * x - y) ** 2)))
                quad = c_q[2] > 0 and r1 > 3.0 * max(r2, 2e-3)
            if quad:
                icpt, slope, c2a = (float(v) for v in c_q)
                fr = FrictionResult(points=pts, intercept_a=icpt, slope_a_per_rads=slope, kt=kt, tf=kt * icpt, b=kt * slope,
                                    resid_a=r2, rejected=[], c2_a=c2a, c2=kt * c2a)
                self.log(f"[M] the load torque rises with the speed squared (fan / propeller on the shaft?): iq = {icpt:.3f} A + "
                         f"{slope * 1e3:.3f} mA per rad/s + {c2a * 1e6:.3f} uA per (rad/s)^2  ->  Coulomb friction "
                         f"{fr.tf * 1e3:.2f} mNm, damping {fr.b * 1e6:.1f} uNm*s/rad, fan load {fr.c2 * 1e9:.2f} nNm*s^2/rad^2 "
                         f"(fit residual {r2 * 1e3:.0f} mA, linear fit {r1 * 1e3:.0f} mA)")
                if self.on_capture:
                    self.on_capture(fr)
                return fr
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
    def measure_cogging(self, sp: SpeedTuneParams, flux_e: float, rpm: Optional[float] = None, t_meas: float = 8.0,
                        a_test: Optional[float] = None, iters: int = 2) -> CoggingResult:
        """Speed-synchronous torque disturbance, identified at a low speed by demodulating the speed ripple.

        The firmware accumulates  sum(speed ripple * cos / sin(h*theta))  for h = 1 ... 12 (mcf.cog.rc / rs).  With the table
        (a + j b) the demodulated ripple is  rho = rho0 + g* (a + j b):  rho0 = disturbance, g* = plant response to a table entry.
        1. table = 0 -> rho0       2. table = a_test -> g* = (rho1 - rho0) / a_test       3. table = -rho0 / g*, then residual
        corrections  table -= rho / g*  (the same plant for the correction and for the disturbance, so phase and gain errors
        of g* only slow the convergence)."""
        p = self.motor.pole_pairs
        kt = 1.5 * p * flux_e
        be = self.be
        if not rpm:                                   # low speed where the estimator still follows: 1.5 x minimum, >= 8 %
            rpm = max(self.rpm_test_min(), 0.08 * self.rpm_test_max()) if self.has_mot_par() else 300.0
        rpm = max(float(rpm), self.rpm_test_min())
        a_test = a_test or float(np.clip(0.0035 * self.motor.rated_current, 0.003, 0.1))   # 0.03 A at 9 A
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
                    rpms=None, steps=("rl", "bemf", "friction", "inertia"),
                    on_partial: Optional[Callable[[MotorMeasurement], None]] = None,
                    prior: Optional[MotorMeasurement] = None, cog_rpm: Optional[float] = None,
                    cog_time: float = 8.0) -> MotorMeasurement:
        """Complete motor measurement.  With firmware that has run-time motor parameters (mcf.mot) nothing has to be
        known about the motor except pole pairs and rated current: R / L start from bootstrap gains, the back-EMF is
        measured with the I-f drag (no estimator), then the firmware is configured for sensorless running of the
        measured motor and inertia, friction and cogging are measured at speeds derived from the motor's speed range.
        rpms=None: automatic speeds.  Order: rl, bemf, (configuration), inertia, friction, cogging."""
        m = prior or MotorMeasurement()
        m.pole_pairs = self.motor.pole_pairs
        wide = self.has_mot_par()

        def emit():
            if on_partial:
                on_partial(m)
        if "rl" in steps:
            self.log("[M] --- phase resistance and inductance (rotor locked) ---")
            r = self.measure_rl(tp, repeats)
            m.r_phase, m.r_phase_sd = float(np.mean(r["r"])), float(np.std(r["r"]))
            m.ld, m.ld_sd = float(np.mean(r["ld"])), float(np.std(r["ld"]))
            m.lq, m.lq_sd = float(np.mean(r["lq"])), float(np.std(r["lq"]))
            m.dead_v, m.dead_knee = self.dead_v, self.dead_knee
            emit()
        elif math.isfinite(m.r_phase) and math.isfinite(m.ld):
            self.r_known, self.l_known = m.r_phase, m.ld                 # earlier result: the I-f model needs it
            self.lq_known = m.lq if math.isfinite(m.lq) else m.ld
            if math.isfinite(m.dead_v) and math.isfinite(m.dead_knee):
                self.dead_v, self.dead_knee, self.r_dc = m.dead_v, m.dead_knee, m.r_phase
        if "bemf" in steps:
            self.log("[M] --- back-EMF constant ---")
            if wide:
                b = self.measure_bemf_if(rpms[:3] if rpms else None)
                m.bemf, m.a_seed = b, b.a_seed
                m.flux_e, m.flux_sd = b.flux, b.flux_sd
            else:
                fl = self.measure_bemf(sp, (rpms or (1000.0, 1250.0, 1500.0))[:3])
                m.flux_e, m.flux_sd = float(np.mean(fl)), float(np.std(fl))
            emit()
        elif m.bemf is not None and self.bemf is None:
            self.bemf = m.bemf
        flux = m.flux_e if math.isfinite(m.flux_e) else MCF_FLUX_E
        if math.isfinite(m.flux_e):
            self.flux_known = m.flux_e
        spin = [s for s in ("inertia", "friction", "cogging") if s in steps]
        if spin and wide and math.isfinite(m.r_phase) and math.isfinite(m.ld) and math.isfinite(m.flux_e):
            lost = bool(m.config) and any(abs(float(self.be.read(FW.mot(k))) - m.config[k]) > 1e-4 * max(abs(m.config[k]), 1.0)
                                          for k in ("polePairs", "stOmega1", "stCurrent"))
            if "rl" in steps or "bemf" in steps or not m.config or lost:
                self.log("[M] --- configuration for sensorless running of the measured motor ---")
                self.configure_sensorless(m)
        elif spin and wide:
            self.log("[M] R, L or the back-EMF constant not measured: the motor runs with the parameters in the target")
        if "inertia" in steps:
            self.log("[M] --- inertia ---")
            js = self.measure_inertia(sp, flux, repeats)
            m.inertia, m.inertia_sd = float(np.mean(js)), float(np.std(js))
            if wide:
                a = 1.5 * self.motor.pole_pairs ** 2 * flux / m.inertia
                kp, ki = design_speed_pi(a, 10.0, 6.0)
                self.write_speed_gains(float(np.clip(kp, 1e-5, self.lim.write[FW.KP_W][1])),
                                       float(np.clip(ki, 1e-4, self.lim.write[FW.KI_W][1])))
                slew = float(np.clip(0.25 * float(self.be.read(FW.mot("iqMax"))) * a / self.motor.pole_pairs, *MOT_FIELDS["accelMech"]))
                self.be.write(FW.mot("accelMech"), slew)
                self.be.write(FW.mot("decelMech"), slew)
                if m.config is not None:
                    m.config.update(accelMech=slew, decelMech=slew)
                self.log(f"[M] speed PI for the measured inertia (10 Hz): Kp {kp:.4g}, Ki {ki:.4g}; speed slew "
                         f"{slew:.0f} rad/s^2 mech")
            emit()
        if "friction" in steps:
            self.log("[M] --- friction and damping ---")
            fr = self.measure_friction(sp, flux, rpms)
            m.friction, m.tf, m.b = fr, fr.tf, fr.b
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
        snap.update({f"mot_{k}": v for k, v in self.read_motor_config().items()})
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
            for k in MOT_FIELDS:
                if f"mot_{k}" in snap:
                    try:
                        self.be.write(FW.mot(k), float(snap[f"mot_{k}"]))
                    except Exception as exc:                           # noqa: BLE001
                        self.log(f"[T] restore mcf.mot.{k} failed: {exc}")
            self.log("[T] controller, estimator and motor setup restored to the state before the turnkey run")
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
        if m.config and self.has_mot_par():
            self.write_motor_config(m.config)                  # startup / speed range of the measured motor
        units = dict(rs=(1.0, "ohm"), l0=(1e6, "uH"), flux=(1e3, "mV*s"))
        return ", ".join(f"{k} {v * units[k][0]:.4g} {units[k][1]}" for k, v in new.items())

    def turnkey(self, tp: TuneParams, sp: SpeedTuneParams, est_sp: Optional[SpeedTuneParams] = None,
                repeats: int = 3, rpms=None, stages=None,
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
                    tpc, m = tp, res.measurement
                    if math.isfinite(m.r_phase) and math.isfinite(m.ld) and math.isfinite(m.lq):
                        bw_run = run_bandwidth(m.r_phase, 0.5 * (m.ld + m.lq))
                        if bw_run > tp.bandwidth_hz + 1.0:
                            # a slower loop on a low-resistance winding has too little low-frequency gain
                            self.log(f"[T] current-loop target raised from {tp.bandwidth_hz:.0f} to {bw_run:.0f} Hz: "
                                     f"winding corner R/L of the measured motor (see the measurement)")
                            tpc = replace(tp, bandwidth_hz=bw_run)
                    res.current = self.autotune(["d", "q"], tpc)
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


# ---------------------------------------------------------------------------
# High-frequency injection (HFI): closed-loop test from standstill
# ---------------------------------------------------------------------------
def hfi_saliency(ld: float, lq: float) -> float:
    """relative difference of the two inductances, |Lq - Ld| / max(Ld, Lq)"""
    hi = max(ld, lq)
    return abs(lq - ld) / hi if hi > 0 and math.isfinite(hi) else 0.0


def hfi_usable(ld: float, lq: float) -> bool:
    return hfi_saliency(ld, lq) >= HFI_MIN_SALIENCY - 1e-9


@dataclass
class HfiParams:
    ld: float = 102e-6               # H  (from the measurement / current-loop tab)
    lq: float = 132.5e-6
    mode: int = 0                    # 0 = square wave at half the PWM frequency (10 kHz), 1 = sine
    vh: float = 1.0                  # V   injection amplitude (d axis of the estimated frame)
    fh: float = 3000.0               # Hz  sine frequency
    pll_bw_hz: float = 20.0          # Hz  PLL natural frequency
    zeta: float = 1.0
    init_detect: bool = True         # initial position by voltage pulses
    theta_init_deg: float = 0.0      # start angle without pulses [deg el]
    pulse_v: float = 3.0             # V
    pulse_cycles: int = 2
    pol_v: float = 4.0               # V
    pol_cycles: int = 3
    settle_cycles: int = 40
    pulse_imax: float = 8.0          # A
    pol_min: float = 0.006
    pol_invert: bool = False
    control: str = "torque"          # "torque": iq command, "speed": speed loop on the HFI speed
    iq: float = 4.0                  # A
    speed_rpm: float = 200.0
    t_hold: float = 0.4              # s standstill with the loop closed before the command is applied
    t_run: float = 1.0               # s captured with the command applied
    cs_deg_per_a: float = 0.0        # cross-saturation compensation [deg el per A of iq]
    max_rpm: float = 600.0
    i_slew: float = 2000.0           # A/s


def suggest_hfi(m: MotorParams, ld: float, lq: float, mode: int = 0, fh: float = 3000.0, vdc: Optional[float] = None) -> dict:
    """Sensible injection / pulse settings from the motor data.

    Pulses: a bipolar pulse of n cycles at voltage V gives a current of V*n*Ts/Lmin; the scan pulses aim at 35 % and the
    polarity pulses at 80 % of the rated current (see the amplitude notes below)."""
    ts = TS
    lmin, lmean = min(ld, lq), 0.5 * (ld + lq)
    vdc = vdc or m.rated_voltage
    vmax = 0.5 * VLIM_PER_VDC * vdc
    n_s, n_p = 2, 5
    v_scan = 0.35 * m.rated_current * lmin / (n_s * ts)
    # the polarity contrast is a saturation effect: on the ACT57BLF02 about 1.4 % at 3.5 A, 2 % at 6 A -> as much current as is safe
    # (the real peak current is only ~0.6 x V n Ts / L: winding resistance, dead time and the half-cycle timing of the current sample)
    v_pol = 0.80 * m.rated_current * lmin / (n_p * ts) / 0.6
    vh_max = 0.4 * VLIM_PER_VDC * vdc        # firmware clamp
    # Measured on the board: the current is sampled in the middle of the PWM period, so the half-PWM-frequency square
    # wave reaches the measurement with only ~10 % of its amplitude -> the largest amplitude the firmware allows.
    # Sine: 2 V gave a clean lock on the board.
    vh = vh_max if mode == 0 else min(vh_max, 2.0)
    # the square wave is noise limited (small signal): low PLL bandwidth; the sine demodulation sits inside the PLL
    # loop (firmware limit: 0.03 x carrier) and wants a gentler torque ramp
    pll_hz = 20.0 if mode == 0 else min(40.0, 0.03 * fh)
    return dict(pulse_v=min(v_scan, vmax), pulse_cycles=n_s, pol_v=min(v_pol, vmax), pol_cycles=n_p,
                pulse_imax=1.0 * m.rated_current, vh=vh, pll_bw_hz=pll_hz,
                i_slew=200.0 if mode == 0 else 300.0)


@dataclass
class HfiResult:
    cap: Optional[Capture] = None
    scan: Optional[np.ndarray] = None        # current rise along the pulse directions [A]
    scan_deg: Optional[np.ndarray] = None    # their directions [deg]
    pol: Optional[np.ndarray] = None         # current rise along +d, -d [A]
    theta_det_deg: float = float("nan")      # start angle found by the pulses [deg el]
    aniso: float = float("nan")
    aniso_exp: float = float("nan")
    pol_metric: float = float("nan")
    state: int = 0
    error: int = 0
    locked: bool = False
    err_rms_deg: float = float("nan")        # HFI's own angle-error estimate during the capture (quality of the lock)
    true_err_rms_deg: float = float("nan")   # against the simulated true angle (simulation only)
    true_err_max_deg: float = float("nan")
    rpm_end: float = float("nan")
    iq_end: float = float("nan")
    notes: List[str] = field(default_factory=list)

    @property
    def error_text(self) -> str:
        return hfi_model.ERROR_TEXT.get(self.error, f"error {self.error}")


class HfiTuner(MotorIdTuner):
    """Closed-loop test of the high-frequency injection: initial position pulses, then the observer from standstill,
    then a torque (or speed) command while the rotor angle comes only from the injected signal."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._hfi_used = False
        self.hfi_last: Optional[HfiResult] = None

    def has_hfi(self) -> bool:
        try:
            return int(self.be.read(FW.HFI_MAGIC)) == HFI_MAGIC
        except Exception:                                      # noqa: BLE001
            return False

    def _hfi_write_params(self, hp: HfiParams):
        w = self.be.write
        h = FW.hfi
        w(h("run"), 0)
        w(h("iqCmd"), 0.0)
        w(h("idCmd"), 0.0)
        w(h("speedLoop"), 1 if hp.control == "speed" else 0)
        w(h("initDetect"), 1 if hp.init_detect else 0)
        w(h("thetaInit"), math.radians(((hp.theta_init_deg + 180.0) % 360.0) - 180.0))
        w(h("polInvert"), 1 if hp.pol_invert else 0)
        w(h("injMode"), int(hp.mode))
        w(h("vh"), float(hp.vh))
        w(h("fh"), float(hp.fh))
        w(h("ld"), float(hp.ld))
        w(h("lq"), float(hp.lq))
        w(h("pllBw"), 2.0 * math.pi * hp.pll_bw_hz)
        w(h("pllZeta"), float(hp.zeta))
        w(h("csComp"), math.radians(hp.cs_deg_per_a))
        w(h("maxRpm"), float(hp.max_rpm))
        w(h("iSlew"), float(hp.i_slew))
        w(h("pulseV"), float(hp.pulse_v))
        w(h("pulseCycles"), int(hp.pulse_cycles))
        w(h("polV"), float(hp.pol_v))
        w(h("polCycles"), int(hp.pol_cycles))
        w(h("settleCycles"), int(hp.settle_cycles))
        w(h("pulseIMax"), float(hp.pulse_imax))
        w(h("polMin"), float(hp.pol_min))
        w(h("speedCmdRpm"), 0.0)

    def _hfi_read_scan(self, res: HfiResult):
        r, h = self.be.read, FW.hfi
        res.state = int(r(h("state")))
        res.error = int(r(h("error")))
        res.scan = np.array([float(r(h(f"scanA{i}"))) for i in range(hfi_model.NDIR)])
        res.scan_deg = -180.0 + 360.0 / hfi_model.NDIR * np.arange(hfi_model.NDIR)
        res.pol = np.array([float(r(h("polA0"))), float(r(h("polA1")))])
        res.theta_det_deg = math.degrees(float(r(h("thetaDet"))))
        res.aniso, res.aniso_exp = float(r(h("aniso"))), float(r(h("anisoExp")))
        res.pol_metric = float(r(h("polMetric")))

    def _enter_hfi(self, hp: HfiParams):
        self.log("entering the HFI test (rotor must be free to turn but at standstill)")
        self._wait_coasted(also=[State.RUNNING])
        self.sync_pole_pairs()
        be = self.be
        if int(be.read(FW.STATE)) == State.RUNNING:
            be.write(FW.RUN, 0)
            self._wait_coasted()
        self._hfi_used = True
        be.write(FW.GUARD, GUARD_KEY)
        be.write(FW.SQ_VALUE, 0)
        be.write(FW.SQ_ID, 0)
        be.write(FW.SQ_IQ, 0)
        be.write(FW.OVERRIDES, 0)
        self._hfi_write_params(hp)
        be.write(FW.OP_MODE, OM_HFI)
        self._wait_state(State.TEST_ENABLE, 3.0, "TEST_ENABLE")
        self.in_test = True

    def _hfi_start_loop(self, res: HfiResult, timeout: float = 3.0):
        """run = 1: pulses (or the manual start angle), until the observer runs; raises when the pulses fail"""
        be = self.be
        be.write(FW.hfi("run"), 1)
        t0 = time.time()
        while True:
            self._check_cancel()
            st = int(be.read(FW.hfi("state")))
            if st in (hfi_model.RUN, hfi_model.FAIL):
                break
            if int(be.read(FW.STATE)) == State.FAULT:
                raise TunerAbort(f"firmware fault: {fault_text(int(be.read(FW.FAULTS)))}")
            if time.time() - t0 > timeout:
                raise TunerAbort("HFI did not start within the time limit")
            time.sleep(0.04)
        self._hfi_read_scan(res)
        if res.state == hfi_model.FAIL:
            raise TunerAbort(f"HFI initial position failed: {res.error_text}")

    def hfi_pulses(self, hp: HfiParams) -> HfiResult:
        """initial position only: the pulses and the observer start, no torque"""
        res = HfiResult()
        self.hfi_last = res
        try:
            self._enter_hfi(hp)
            self._hfi_start_loop(res)
            res.locked = True
            self._sleep(0.2)
            self._watch()
            res.notes.append(f"initial angle {res.theta_det_deg:.1f} deg el, anisotropy {res.aniso:.3f} "
                             f"(expected {res.aniso_exp:.3f}), polarity contrast {res.pol_metric:+.3f}")
            self.log("[HFI] " + "; ".join(res.notes))
        finally:
            self._hfi_off()
        return res

    def _hfi_off(self):
        try:
            self._leave_test()
        except Exception as exc:                               # noqa: BLE001
            self.log(f"safe state failed: {exc}")

    def run_hfi(self, hp: HfiParams) -> HfiResult:
        res = HfiResult()
        self.hfi_last = res
        be = self.be
        h = FW.hfi
        try:
            self._enter_hfi(hp)
            self._hfi_start_loop(res)
            self.log(f"[HFI] observer running, start angle {res.theta_det_deg:.1f} deg el "
                     f"(anisotropy {res.aniso:.3f} / expected {res.aniso_exp:.3f}, polarity contrast {res.pol_metric:+.3f})")
            self._sleep(0.1)
            self._watch()

            chans = ["mcf.hfi.theta", "mcf.hfi.rpm", FW.I_Q, FW.I_D, "mcf.hfi.err"]
            sim = bool(getattr(be, "is_sim", False))
            if sim:
                chans += ["sim.theta_true", "sim.rpm_true"]
            n = 4900 // (4 * len(chans))
            factor = max(1, int(round((hp.t_hold + hp.t_run) / (n * TS))))
            t_span = n * factor * TS
            t_cmd = max(min(hp.t_hold, 0.4 * t_span), 0.05)         # the command is applied this long after the capture starts

            def start_cb():
                if not sim:
                    time.sleep(t_cmd)
                if hp.control == "speed":
                    be.write(h("speedCmdRpm"), float(hp.speed_rpm))
                else:
                    be.write(h("iqCmd"), float(hp.iq))

            what = f"speed command {hp.speed_rpm:.0f} rpm" if hp.control == "speed" else f"torque command iq = {hp.iq:.2f} A"
            self.log(f"[HFI] {what} after {t_cmd:.2f} s, capturing {t_span:.2f} s")
            res.cap = be.capture(chans, None, 0.0, True, factor, 0, t_span + 4.0, start_cb=start_cb, poll_cb=self._watch)
            self._hfi_read_scan(res)
            self._hfi_evaluate(res, t_cmd)
        finally:
            self._hfi_off()
        return res

    def _hfi_evaluate(self, res: HfiResult, t_cmd: float):
        cap = res.cap
        d = cap.data
        t = np.arange(len(d["mcf.hfi.err"])) * cap.dt
        run = t >= t_cmd + 0.15 * (t[-1] - t_cmd)               # after the command transient
        err = np.degrees(d["mcf.hfi.err"])
        res.err_rms_deg = float(np.sqrt(np.mean(err[run] ** 2))) if run.any() else float("nan")
        res.rpm_end = float(np.mean(d["mcf.hfi.rpm"][-5:]))
        res.iq_end = float(np.mean(d[FW.I_Q][-5:]))
        res.locked = res.state == hfi_model.RUN and res.err_rms_deg < 20.0
        if "sim.theta_true" in d:
            e = hfi_model.angle_error_deg(d["mcf.hfi.theta"], d["sim.theta_true"])
            res.true_err_rms_deg = float(np.sqrt(np.mean(e[run] ** 2))) if run.any() else float("nan")
            after = t >= t_cmd
            res.true_err_max_deg = float(np.max(np.abs(e[after]))) if after.any() else float("nan")
        res.notes.append(f"start angle {res.theta_det_deg:.1f} deg el, iq reached {res.iq_end:.2f} A, speed {res.rpm_end:.0f} rpm, "
                         f"PLL error estimate {res.err_rms_deg:.1f} deg rms")
        if not math.isnan(res.true_err_rms_deg):
            res.notes.append(f"simulation: true angle error {res.true_err_rms_deg:.2f} deg rms, {res.true_err_max_deg:.1f} deg max")
        self.log("[HFI] " + "; ".join(res.notes))


# captures pickled before the rename (docs/data/*.pkl) refer to the module by its old name
import sys as _sys  # noqa: E402
_sys.modules.setdefault("pi_tuner_core", _sys.modules[__name__])
