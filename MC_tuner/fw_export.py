"""
fw_export.py -- generate a standalone, size/speed optimised MPLAB VS Code project (MCLV-48V-300W with the dsPIC33AK128MC106 or
dsPIC33AK512MC510 DIM: the device and the board values of the source project, see hardware.py)
for sensorless FOC with X2Cscope from the identified / tuned parameters.

What the generated project contains
  * the MCC generated drivers + motorBench HAL + the X2Cscope and motor-control libraries of the source project
    (only the files that are part of the build, no dead MCAF sources)
  * mcf/  from ./fw_template : the production variant of the firmware (no test harness, estimator constants
    pre-computed, polynomial sin/cos, X2Cscope kept), structured for up to 4 motors per core:
      mcf_motor.c/.h     one motor instance (state in MCF_MOTOR, constants in MCF_MOTOR_CFG, peripherals via MCF_MOTOR_HW)
      mcf_cfg_mK.c       motor K's constant configuration, from mcf_config_mK.h
      mcf_config_mK.h    the source project's configuration with motor K's identified / tuned parameters written in
      mcf_hw_m1.c        motor 1 bound to the MCLV-48V-300W (own ADC interrupt); mcf_hw_mK.c (K > 1): skeletons
      mcf_app.c/.h       start-up, main loop, 1 ms tick, board user interface; mcf_app_config.h: MCF_NUM_MOTORS
  * boot loader support: the linker script of the device (p33AK128MC106.gld / p33AK512MC510.gld) + mdfu/ (executable region 0x806000, header, boot entry request, post build step that
    writes out/<name>/<name>.bin for bootloader.X / the GUI)
  * .vscode/<name>.mplab.json : the project description of the source project (MPLAB Extensions for VS Code) with the
    application files of the multi-motor structure, the compiler optimisation raised and the output out/<name>/<name>.elf.
    VS Code builds it with CMake; build_project() builds it without VS Code (mplab_project.py, XC-DSC).

Nothing is changed in the source project.
"""
from __future__ import annotations

import datetime as _dt
import glob
import json
import math
import os
import re
import copy
import shutil
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import fw_source
import mchp_license
import sbom
import mplab_project
import music as _music
import single_shunt
import ai_speed

HERE = fw_source.HERE
TEMPLATE_DIR = os.path.join(HERE, "fw_template")
if getattr(sys, "frozen", False) and not os.path.isdir(TEMPLATE_DIR):
    TEMPLATE_DIR = os.path.join(getattr(sys, "_MEIPASS", HERE), "fw_template")     # a frozen engine without the repository
DEFAULT_SOURCE_PROJECT = os.path.normpath(os.path.join(HERE, "..", "mb_float.X"))


@dataclass
class ExportResult:
    project_dir: str
    hex_path: str
    bin_path: str = ""            # MDFU update image for the boot loader (written by the post build step)
    files: int = 0
    pruned: int = 0
    project_file: str = ""        # .vscode/<name>.mplab.json
    notes: List[str] = field(default_factory=list)
    motors: int = 1


# MCLV-48V-300W current sensing: shunt 3 mohm, amplifier gain 4990/200 = 24.95, bias 1.65 V, 3.3 V reference (see mcf_config.h)
I_FULLSCALE_A = 1.65 / (0.003 * (4990.0 / 200.0))          # 22.04 A: the amplifier output swings +-1.65 V around the bias
DEFAULT_OC_PEAK_A = 22.0


def hw_comparator_dac(amps: float, i_fullscale: float = I_FULLSCALE_A) -> Tuple[int, int, int]:
    """Window comparator CMP3 (12 bit DAC, bias at mid scale): (DACDAT upper limit, DACLOW lower limit, DAC3DAT register word).
    i_fullscale: current at +-full scale of the board's sensing (the amplifier output swings +-1.65 V = 2047.5 DAC counts)."""
    counts_per_a = 2047.5 / i_fullscale
    hi = int(round(2047.5 + amps * counts_per_a))
    lo = int(round(2047.5 - amps * counts_per_a))
    hi, lo = min(hi, 4095), max(lo, 0)
    return hi, lo, (hi << 16) | lo


HALL_KEYS = (["MCF_HALL_ENABLE", "MCF_HALL_INTERP", "MCF_HALL_OFFSET", "MCF_HALL_BIT_A", "MCF_HALL_BIT_B", "MCF_HALL_BIT_C",
              "MCF_HALL_INVERT"] + [f"MCF_HALL_SEQ{k}" for k in range(6)] + [f"MCF_HALL_EDGE{k}" for k in range(6)])


def hall_table_ok(seq: Sequence[float], edge: Sequence[float]) -> Tuple[bool, str]:
    """the firmware's check of a Hall sector table (mcf_motor.c HallBuildTables): codes a permutation of 1 ... 6, sector
    widths 0.4 ... 1.9 rad (23 ... 109 deg)"""
    codes = [int(round(v)) for v in seq]
    if sorted(codes) != [1, 2, 3, 4, 5, 6]:
        return False, f"the six sector codes {codes} are not a permutation of 1 ... 6"
    for k in range(6):
        w = (edge[(k + 1) % 6] - edge[k]) % (2 * math.pi)
        if not (0.4 <= w <= 1.9):
            return False, f"sector {k} is {math.degrees(w):.0f} deg wide (23 ... 109 deg expected)"
    return True, ""


def check_hall(updates: Dict[str, float]) -> List[str]:
    """Hall-sensor commutation (MCF_HALL_ENABLE = 1): complete, consistent table; raises on nonsense, returns warnings"""
    missing = [k for k in HALL_KEYS if k not in updates]
    if missing:
        raise ValueError("Hall sensors selected, but " + ", ".join(missing) + " missing (calibrate on the Hall tab first)")
    if updates.get("MCF_HFI_ENABLE", 0.0) > 0.5:
        raise ValueError("Hall sensors and the HFI start exclude each other (rotor position selection)")
    ok, why = hall_table_ok([updates[f"MCF_HALL_SEQ{k}"] for k in range(6)], [updates[f"MCF_HALL_EDGE{k}"] for k in range(6)])
    if not ok:
        raise ValueError("Hall sector table: " + why + " - repeat the calibration on the Hall tab")
    for k in ("MCF_HALL_BIT_A", "MCF_HALL_BIT_B", "MCF_HALL_BIT_C"):
        if not (0 <= updates[k] <= 15 and abs(updates[k] - round(updates[k])) < 1e-9):
            raise ValueError(f"{k} = {updates[k]} is not a port bit 0 ... 15")
    if len({int(updates[k]) for k in ("MCF_HALL_BIT_A", "MCF_HALL_BIT_B", "MCF_HALL_BIT_C")}) != 3:
        raise ValueError("the three Hall inputs must be three different port bits")
    if not (0 <= updates["MCF_HALL_INVERT"] <= 7):
        raise ValueError("MCF_HALL_INVERT is a 3-bit mask 0 ... 7")
    warn = []
    if abs(updates["MCF_HALL_OFFSET"]) > math.radians(45):
        warn.append(f"Hall angle offset {math.degrees(updates['MCF_HALL_OFFSET']):.0f} deg is large - check the calibration")
    return warn


QEI_KEYS = ["MCF_QEI_ENABLE", "MCF_QEI_CPR", "MCF_QEI_DIR", "MCF_QEI_SWAP_AB", "MCF_QEI_OFFSET", "MCF_QEI_SPEED_CYCLES",
            "MCF_QEI_SPEED_FILT", "MCF_QEI_ALIGN_I", "MCF_QEI_ALIGN_TIME"]


def check_qei(updates: Dict[str, float]) -> List[str]:
    """encoder commutation (MCF_QEI_ENABLE = 1): complete and plausible settings; raises on nonsense, returns warnings"""
    missing = [k for k in QEI_KEYS if k not in updates]
    if missing:
        raise ValueError("encoder selected, but " + ", ".join(missing) + " missing (calibrate on the encoder tab first)")
    cpr = updates["MCF_QEI_CPR"]
    if not (4 <= cpr <= 65535 and abs(cpr - round(cpr)) < 1e-9):
        raise ValueError(f"MCF_QEI_CPR = {cpr}: counts per revolution 4 ... 65535 (4 x lines)")
    if updates["MCF_QEI_DIR"] not in (1.0, -1.0):
        raise ValueError("MCF_QEI_DIR must be +1 or -1 (calibration result)")
    pp = updates.get("MCF_POLE_PAIRS", 1.0)
    if cpr / pp < 24:
        raise ValueError(f"{cpr:.0f} counts per revolution for {pp:.0f} pole pairs: fewer than 24 counts per electrical revolution")
    if not (4 <= updates["MCF_QEI_SPEED_CYCLES"] <= 2000):
        raise ValueError("MCF_QEI_SPEED_CYCLES: 4 ... 2000 control cycles")
    if not (0.02 <= updates["MCF_QEI_SPEED_FILT"] <= 1.0):
        raise ValueError("MCF_QEI_SPEED_FILT: 0.02 ... 1")
    ia, ta = updates["MCF_QEI_ALIGN_I"], updates["MCF_QEI_ALIGN_TIME"]
    if not (0.1 <= ia) or not (0.05 <= ta <= 3.0):
        raise ValueError("alignment: current >= 0.1 A, 0.05 ... 3 s per step")
    iq = updates.get("MCF_IQ_MAX")
    if iq is not None and ia > iq:
        raise ValueError(f"alignment current {ia:.1f} A above the current limit MCF_IQ_MAX {iq:.1f} A")
    warn = []
    if cpr / pp < 200:
        warn.append(f"only {cpr / pp:.0f} counts per electrical revolution: coarse angle ({360 * pp / cpr:.1f} deg el per count)")
    return warn


POS_KEYS = ["MCF_POS_ENABLE", "MCF_POS_KP", "MCF_POS_KI", "MCF_POS_KD", "MCF_POS_SPEED_MAX"]


def check_pos(updates: Dict[str, float]) -> List[str]:
    """position control (MCF_POS_ENABLE = 1): needs the encoder, complete and plausible PID; raises on nonsense, returns warnings"""
    if not updates.get("MCF_QEI_ENABLE", 0.0) > 0.5:
        raise ValueError("the position control needs the encoder: select the rotor position solution Encoder (QEI)")
    missing = [k for k in POS_KEYS if k not in updates]
    if missing:
        raise ValueError("position control selected, but " + ", ".join(missing) + " missing (position loop of the encoder tab)")
    kp, ki, kd, vmax = (updates[k] for k in POS_KEYS[1:])
    if not (0.1 <= kp <= 200.0):
        raise ValueError(f"MCF_POS_KP = {kp:g}: 0.1 ... 200 1/s")
    if not (0.0 <= ki <= 5000.0) or not (0.0 <= kd <= 5.0):
        raise ValueError("position PID: Ki 0 ... 5000 1/s^2, Kd 0 ... 5")
    if not (vmax >= 1.0):
        raise ValueError("MCF_POS_SPEED_MAX must be at least 1 rpm")
    warn = []
    smax = updates.get("MCF_SPEED_MAX_RPM")
    if smax is not None and vmax > smax:
        warn.append(f"position control: speed limit {vmax:.0f} rpm is above the maximum speed {smax:.0f} rpm - the firmware uses {smax:.0f} rpm")
    if ki > 0.25 * kp * kp:
        warn.append(f"position PID: Ki {ki:g} 1/s^2 is above Kp^2 / 4 = {0.25 * kp * kp:.0f} 1/s^2 - the position overshoots")
    return warn


FW_KEYS = ["MCF_FW_ENABLE", "MCF_FW_VOLT_RATIO", "MCF_FW_BW", "MCF_FW_ID_MAX"]


def check_fw(updates: Dict[str, float]) -> List[str]:
    """field weakening (MCF_FW_ENABLE = 1): complete and plausible settings; raises on nonsense, returns warnings"""
    missing = [k for k in FW_KEYS if k not in updates]
    if missing:
        raise ValueError("field weakening selected, but " + ", ".join(missing) + " missing")
    if not (0.5 <= updates["MCF_FW_VOLT_RATIO"] <= 0.99):
        raise ValueError("MCF_FW_VOLT_RATIO: 0.5 ... 0.99 of the voltage limit")
    if not (6.0 <= updates["MCF_FW_BW"] <= 1500.0):
        raise ValueError("MCF_FW_BW: 6 ... 1500 rad/s (the loop runs in the 1 kHz speed-loop period)")
    idm, iq = updates["MCF_FW_ID_MAX"], updates.get("MCF_IQ_MAX")
    if not (idm > 0.0):
        raise ValueError("MCF_FW_ID_MAX must be > 0 A")
    warn = []
    if iq is not None and idm > 0.95 * iq + 1e-9:
        warn.append(f"field weakening current {idm:.2f} A is above 95 % of the current limit {iq:.2f} A: the firmware uses "
                    f"{0.95 * iq:.2f} A")
    return warn


# ---- PWM frequency of the generated project ----------------------------------------------------------------------------
# The harness (mb_float.X) and the source project run at 20 kHz; everything the tuner measures and tunes refers to that
# rate.  A generated project can run its PWM (= control / ISR rate, one current sample and one control step per PWM period)
# at another frequency: pwm_adapt() turns the values of the export table into the values for that rate.
PWM_MACRO = "MCF_PWM_FREQ_HZ"
PWM_MIN_HZ, PWM_MAX_HZ = 2000.0, 60000.0
CONTROL_MAX_HZ = 30000.0                 # highest control (ISR) rate: above it the control runs every n-th PWM period
SPEED_LOOP_HZ = 1000.0                   # the speed loop runs every round(f_control / 1 kHz) control cycles
CURRENT_DELAY_CYCLES = 1.5               # PI output -> measured current: computation (1) + PWM zero-order hold (0.5) periods
CURRENT_DELAY_PHASE = math.radians(30)   # largest phase lag of that delay at the current-loop crossover (phase margin >= 60 deg)
SPEED_TO_CURRENT_BW = 5.0                # speed-loop crossover at most 1/5 of the current-loop crossover
MIN_CYCLES_PER_EL_REV = 10.0             # control cycles per electrical revolution at the maximum speed (warning below)
HAL_PARAMS_FILE = os.path.join("mcc_generated_files", "motorBench", "parameters", "hal_params.h")
PWM_DRIVER_FILE = os.path.join("mcc_generated_files", "pwm_hs", "src", "pwm.c")
# values counted in control cycles: (macro, min, max) - they scale with the control rate, so that the time stays the same
_CYCLE_MACROS = (("MCF_QEI_SPEED_CYCLES", 4, 2000), ("MCF_HFI_SETTLE_CYCLES", 4, 2000))
_PULSE_MACROS = (("MCF_HFI_PULSE_CYCLES", "MCF_HFI_PULSE_V"), ("MCF_HFI_POL_CYCLES", "MCF_HFI_POL_V"))
HFI_PULSE_CYCLES_MAX = 20                # firmware clamp of the pulse length (mcf_motor.c HfiPulseStep)
HFI_MIN_PWM_PERIOD = 25e-6               # HFI with a control divider: PWM period at least this (longer than the control step)


@dataclass
class PwmHal:
    """PWM timing of a project (motorBench hal_params.h): counts of the PWM clock, centre aligned (period = half the PWM period)"""
    clk_hz: float = 200e6
    period: int = 5000
    min_duty: int = 129
    max_duty: int = 4666
    min_lower: int = 334
    max_lower: int = 4871
    div: int = 1                         # PWM periods per control cycle (ADC trigger postscaler + 1)

    @property
    def freq(self) -> float:
        """PWM frequency [Hz]"""
        return self.clk_hz / (2.0 * self.period)

    @property
    def ctrl_freq(self) -> float:
        """control (ISR, current sampling, X2Cscope sampling) rate [Hz]"""
        return self.freq / self.div


def read_pwm_hal(project: str) -> PwmHal:
    """the PWM timing of the project's hal_params.h"""
    with open(os.path.join(project, HAL_PARAMS_FILE), encoding="utf-8", errors="replace") as fh:
        text = fh.read()

    def num(name):
        m = re.search(rf"^\s*#define\s+{name}\s+([-+0-9.eE]+)", text, re.M)
        if not m:
            raise RuntimeError(f"{HAL_PARAMS_FILE}: {name} not found")
        return float(m.group(1))
    return PwmHal(clk_hz=1.0 / num("HAL_PARAM_PWM_PERIOD_COUNTS_SCALE"), period=int(num("HAL_PARAM_PWM_PERIOD_COUNTS")),
                  min_duty=int(num("HAL_PARAM_MIN_DUTY_COUNTS")), max_duty=int(num("HAL_PARAM_MAX_DUTY_COUNTS")),
                  min_lower=int(num("HAL_PARAM_MIN_LOWER_DUTY_COUNTS")), max_lower=int(num("HAL_PARAM_MAX_LOWER_DUTY_COUNTS")))


def control_divider(f_pwm: float) -> int:
    """PWM periods per control cycle: 1 up to CONTROL_MAX_HZ, above it the smallest n with f_pwm / n <= CONTROL_MAX_HZ
    (the control step must fit into its period with room for X2Cscope)"""
    return max(1, int(math.ceil(f_pwm / CONTROL_MAX_HZ - 0.005)))      # 0.5 %: the period rounding of a requested 30 kHz


def pwm_hal_for(f_hz: float, hal: PwmHal) -> PwmHal:
    """the timing at the PWM frequency f_hz: the period in whole counts (the frequency is rounded to it); the minimum
    pulses (dead time + upper minimum on time, sampling window of the low-side shunts) keep their duration in counts;
    the control runs every control_divider() PWM periods"""
    n = int(round(hal.clk_hz / (2.0 * f_hz)))
    if not (100 <= n <= 65535):
        raise ValueError(f"PWM {f_hz:.0f} Hz: period of {n} counts outside the PWM timer (100 ... 65535)")
    out = PwmHal(clk_hz=hal.clk_hz, period=n, min_duty=hal.min_duty, max_duty=n - (hal.period - hal.max_duty),
                 min_lower=hal.min_lower, max_lower=n - (hal.period - hal.max_lower))
    out.div = control_divider(out.freq)
    if out.max_duty - out.min_duty < 0.6 * n:
        raise ValueError(f"PWM {f_hz / 1e3:.1f} kHz: the minimum pulses ({hal.min_duty} + {hal.period - hal.max_duty} of {n} "
                         "counts) leave less than 60 % of the period for the modulation")
    return out


def _ls_decim(f_hz: float, f_src: float, n_src: int = 8) -> int:
    """samples of the estimator's low-speed di/dt (a power of 2): about the time of n_src samples at the source rate"""
    want = n_src * f_hz / f_src
    return int(min(32, max(2, 2 ** round(math.log2(max(want, 1e-9))))))


def pwm_adapt(macros: Dict[str, float], f_req: float, src: "fw_source.FirmwareSource", hal: PwmHal,
              inertia: float = float("nan")) -> Tuple[Dict[str, float], List[str], PwmHal]:
    """The values of one motor (export table, measured / tuned at the source project's rate) for the PWM frequency f_req
    -> (macros written into its configuration, notes on what was adapted, PWM timing).

    The control (one current sample + one control step = one ISR) runs every PWM period up to CONTROL_MAX_HZ, above it
    every n-th period (control rate f_pwm / n); "the control rate" below is that rate.
      * timing: MCF_TS (control period), MCF_PWM_PERIOD_COUNTS, MCF_DUTY_MIN / MAX (same minimum pulses),
        MCF_VEL_LOOP_DIV (speed loop stays at about 1 kHz), MCF_PLL_LS_DECIM (low-speed di/dt over about the same time)
      * values counted in control cycles keep their duration (QEI speed window, HFI pulses / settle time; the pulse
        voltage keeps the volt-seconds when the length must be rounded), the I-f current ramp per ISR keeps its rate,
        the dead-time voltage scales with the PWM frequency
      * current PI: the 1.5-cycle loop delay grows at a lower frequency; the crossover Kp/L is limited so that its phase
        lag stays at most 30 deg or that of the tuned loop (Kp and Ki scaled together: the zero stays at R/L)
      * speed PI (inertia known): crossover at most 1/5 of the limited current-loop crossover
      * HFI: sine carrier at most 1/5 of the control rate (amplitude scaled with it: same HF current); the square wave
        (half the control rate) works at the source rate only - at another control rate the sine injection is used
    Values the table does not hold are taken from the source configuration (src)."""
    f_src = 1.0 / src.value("MCF_TS")
    new = pwm_hal_for(f_req, hal)
    fp = new.freq                                      # PWM
    f = new.ctrl_freq                                  # control rate
    ts = 1.0 / f
    out = dict(macros)
    out[PWM_MACRO] = fp
    if new.period == hal.period and new.div == 1:      # the source rate: nothing to adapt
        return out, [], new
    r = f / f_src                                      # control rate / source rate

    def get(k):
        v = out.get(k)
        return float(v) if isinstance(v, (int, float)) else src.value(k)
    ctrl = (f"control every PWM period, {ts * 1e6:.2f} us" if new.div == 1 else
            f"control once per {new.div} PWM periods = {f / 1e3:.3f} kHz, {ts * 1e6:.2f} us")
    notes = [f"PWM {fp / 1e3:.3f} kHz (period {new.period} counts, {ctrl}): the values measured / tuned at "
             f"{f_src / 1e3:.0f} kHz are adapted"]
    vdiv = max(1, int(round(f / SPEED_LOOP_HZ)))
    out.update(MCF_TS=ts, MCF_PWM_PERIOD_COUNTS=float(new.period), MCF_DUTY_MIN=new.min_duty / new.period,
               MCF_DUTY_MAX=new.max_duty / new.period, MCF_VEL_LOOP_DIV=float(vdiv),
               MCF_PLL_LS_DECIM=float(_ls_decim(f, f_src, int(src.value("MCF_PLL_LS_DECIM") or 8))))
    win_src = (hal.max_duty - hal.min_duty) / hal.period
    win = (new.max_duty - new.min_duty) / new.period
    if win < win_src - 0.005:
        notes.append(f"duty window {win * 100:.1f} % (at {f_src / 1e3:.0f} kHz {win_src * 100:.1f} %): the minimum pulses take more "
                     f"of the shorter period - {win / win_src * 100:.0f} % of the voltage (top speed) of {f_src / 1e3:.0f} kHz")
    if abs(vdiv * ts - 1.0 / SPEED_LOOP_HZ) > 0.02e-3:
        notes.append(f"speed loop every {vdiv} control cycles = {vdiv * ts * 1e3:.3f} ms")

    # values counted in control cycles: same duration
    for k, lo, hi in _CYCLE_MACROS:
        v = get(k)
        if v is not None and math.isfinite(v):
            out[k] = float(min(hi, max(lo, round(v * r))))
    for kc, kv in _PULSE_MACROS:
        n0, v0 = get(kc), get(kv)
        if n0 is None or v0 is None:
            continue
        n = min(HFI_PULSE_CYCLES_MAX, max(1, round(n0 * r)))
        out[kc] = float(n)
        out[kv] = v0 * (n0 / f_src) / (n * ts)          # same volt-seconds per half pulse
    v = get("MCF_ST_RAMP_A_PER_ISR")
    if v is not None:
        out["MCF_ST_RAMP_A_PER_ISR"] = v / r
    v = get("MCF_DTC_VOLT")
    if v:
        rp = fp / f_src
        out["MCF_DTC_VOLT"] = v * rp
        notes.append(f"dead-time compensation {v:.3f} V -> {v * rp:.3f} V (the dead-time voltage is proportional to the PWM "
                     "frequency)")

    # current PI: crossover wc = Kp / L, limited by the loop delay of the slower control
    wc_new = {}
    cut = []
    for ax, kl in (("d", "MCF_LD"), ("q", "MCF_LQ")):
        kp, ki, ll = get(f"MCF_KP_I{ax.upper()}"), get(f"MCF_KI_I{ax.upper()}"), get(kl)
        if not (kp and ki and ll and kp > 0 and ll > 0):
            continue
        wc = kp / ll
        wc_new[ax] = wc
        if r >= 1.0:
            continue
        cap = max(CURRENT_DELAY_PHASE / (CURRENT_DELAY_CYCLES * ts), wc * r)
        if wc > cap:
            k = cap / wc
            out[f"MCF_KP_I{ax.upper()}"], out[f"MCF_KI_I{ax.upper()}"] = kp * k, ki * k
            wc_new[ax] = cap
            cut.append(f"{ax}: Kp {kp:.4g} -> {kp * k:.4g} V/A, Ki {ki:.4g} -> {ki * k:.4g} V/A/s, bandwidth "
                       f"{wc / (2 * math.pi):.0f} -> {cap / (2 * math.pi):.0f} Hz")
    if cut:
        notes.append(f"current PI limited for the {CURRENT_DELAY_CYCLES:g}-cycle loop delay at {f / 1e3:.3f} kHz control rate "
                     f"(phase lag <= {math.degrees(CURRENT_DELAY_PHASE):.0f} deg at the crossover): " + "; ".join(cut))

    # speed PI: below the (limited) current loop
    if cut and wc_new:
        wci = min(wc_new.values())
        kpw, kiw, ke, pp = get("MCF_KP_W"), get("MCF_KI_W"), get("MCF_KE_MECH"), get("MCF_POLE_PAIRS")
        if math.isfinite(inertia) and inertia > 0 and kpw and kiw and ke and pp:
            a = 1.5 * pp * ke / inertia                  # (rad/s el)/s per A:  1.5 pp^2 flux / J,  flux = Ke / pp
            ws = kpw * a
            if ws > wci / SPEED_TO_CURRENT_BW:
                k = wci / SPEED_TO_CURRENT_BW / ws
                out["MCF_KP_W"], out["MCF_KI_W"] = kpw * k, kiw * k * k
                notes.append(f"speed PI limited to 1/{SPEED_TO_CURRENT_BW:g} of the current loop: bandwidth {ws / (2 * math.pi):.1f} -> "
                             f"{ws * k / (2 * math.pi):.1f} Hz (Kp {kpw:.4g} -> {kpw * k:.4g}, Ki {kiw:.4g} -> {kiw * k * k:.4g})")
        else:
            notes.append("speed PI unchanged (no inertia measured): check that its bandwidth stays well below the limited current loop "
                         f"({wci / (2 * math.pi):.0f} Hz)")

    # estimator filters: the firmware clamps K * Ts to 0.5
    for k in ("MCF_PLL_KFILT_ESDQ", "MCF_PLL_KFILT_VEL"):
        v = get(k)
        if v and v * ts > 0.5:
            notes.append(f"{k} = {v:.0f} rad/s is above the limit 0.5 / Ts = {0.5 / ts:.0f} rad/s of the {f / 1e3:.1f} kHz filter: "
                         "clamped in the firmware")

    # HFI
    if get("MCF_HFI_ENABLE") and get("MCF_HFI_ENABLE") > 0.5:
        bw_i = min(wc_new.values()) / (2 * math.pi) if wc_new else float("nan")
        sine = (get("MCF_HFI_INJ_MODE") or 0.0) > 0.5
        if not sine and (abs(f - f_src) > 1.0 or new.div > 1):
            # the square wave at half the control rate is demodulated from the first difference of the current, which the
            # board's mid-period sampling attenuates by a rate-dependent amount: it is calibrated (and on the board found to
            # work) at the source rate only.  The sine injection (high-pass + correlation) does not depend on it.
            vh_sq, fh = get("MCF_HFI_VH") or 0.0, get("MCF_HFI_FH") or 3000.0
            vh_s = min(20.0, vh_sq * math.pi * fh / f_src)  # square Vh at f_src/2 and sine at fh: about the same HF current
            out["MCF_HFI_INJ_MODE"], out["MCF_HFI_VH"] = 1.0, vh_s
            notes.append(f"HFI: the square-wave injection works at the {f_src / 1e3:.0f} kHz PWM / control rate only - the sine injection "
                         f"at {fh:.0f} Hz is used instead, amplitude {vh_sq:.2f} V square -> {vh_s:.2f} V sine (about the same HF current)")
            sine = True
        if sine:
            fh, vh = get("MCF_HFI_FH"), get("MCF_HFI_VH")
            fmax = min(8000.0, 0.2 * f)
            if fh and fh > fmax:
                out["MCF_HFI_FH"], out["MCF_HFI_VH"] = fmax, vh * fmax / fh
                notes.append(f"HFI sine carrier {fh:.0f} -> {fmax:.0f} Hz (at least 5 control cycles per period), amplitude "
                             f"{vh:.2f} -> {vh * fmax / fh:.2f} V (same HF current)")
                fh = fmax
            if fh and math.isfinite(bw_i) and fh < 2.0 * bw_i:
                notes.append(f"HFI carrier {fh:.0f} Hz is less than 2 x the current-loop bandwidth ({bw_i:.0f} Hz): the current loop "
                             "suppresses the injected current - use a higher PWM frequency for HFI")
        if new.div > 1 and 1.0 / fp < HFI_MIN_PWM_PERIOD:
            notes.append(f"HFI at {fp / 1e3:.1f} kHz PWM: the control step (up to ~21 us) is longer than the PWM period "
                         f"({1e6 / fp:.1f} us), so the moment a new duty takes effect varies - the HF injection becomes unreliable "
                         f"(on the board: {1e-3 / HFI_MIN_PWM_PERIOD:.0f} kHz worked, 60 kHz failed or fell back to the I-f start). "
                         f"Use at most {1e-3 / HFI_MIN_PWM_PERIOD:.0f} kHz with HFI")
        if f < 8000.0:
            notes.append(f"HFI at {f / 1e3:.1f} kHz control rate: the carrier is close to the current and PLL loops - verified at "
                         f"{f_src / 1e3:.0f} kHz only, test the start carefully")

    # sampling of the fastest electrical frequency
    nmax, pp = get("MCF_SPEED_MAX_RPM"), get("MCF_POLE_PAIRS")
    if nmax and pp:
        fe = nmax / 60.0 * pp
        if fe > 0 and f / fe < MIN_CYCLES_PER_EL_REV:
            notes.append(f"only {f / fe:.1f} control cycles per electrical revolution at the maximum speed {nmax:.0f} rpm "
                         f"({fe:.0f} Hz el): current loop and estimator need >= {MIN_CYCLES_PER_EL_REV:.0f} - raise the PWM "
                         "frequency or lower the maximum speed")
    return out, notes, new


def _patch_hal_params(text: str, hal: PwmHal) -> str:
    """hal_params.h of the generated project: the period and duty limits of its PWM frequency"""
    note = f"set by the MC tuner export: PWM {hal.freq / 1e3:.3f} kHz"
    for name, val, frac in (("HAL_PARAM_PWM_PERIOD_COUNTS", hal.period, None),
                            ("HAL_PARAM_MIN_DUTY_COUNTS", hal.min_duty, None), ("HAL_PARAM_MAX_DUTY_COUNTS", hal.max_duty, None),
                            ("HAL_PARAM_MIN_LOWER_DUTY_COUNTS", hal.min_lower, None),
                            ("HAL_PARAM_MAX_LOWER_DUTY_COUNTS", hal.max_lower, None),
                            ("HAL_PARAM_MIN_DUTY_Q15", int(round(hal.min_duty / hal.period * 32768)), hal.min_duty / hal.period),
                            ("HAL_PARAM_MAX_DUTY_Q15", int(round(hal.max_duty / hal.period * 32768)), hal.max_duty / hal.period)):
        pat = re.compile(rf"^(#define\s+{name}\s+)\d+[^\r\n]*", re.M)
        text, n = pat.subn(lambda m, v=val: f"{m.group(1)}{v:<10d}// {note}", text, count=1)
        if n != 1:
            raise RuntimeError(f"hal_params.h: {name} not found")
        for suffix, v in (("_NORM", float(val) if frac is None else frac),
                          ("_ENG", val / hal.clk_hz if name == "HAL_PARAM_PWM_PERIOD_COUNTS" else
                           (float(val) / hal.period if frac is None else frac))):
            pat = re.compile(rf"^(#define\s+{name}{suffix}\s+)\S+", re.M)
            text = pat.sub(lambda m, x=v: f"{m.group(1)}{x:.6e}", text, count=1)
        if frac is None and name != "HAL_PARAM_PWM_PERIOD_COUNTS":     # duty counts: one count = 1 / period
            pat = re.compile(rf"^(#define\s+{name}_SCALE\s+)\S+", re.M)
            text = pat.sub(lambda m: f"{m.group(1)}{1.0 / hal.period:.10f}", text, count=1)
    return text


def _patch_pwm_driver(text: str, hal: PwmHal) -> str:
    """pwm.c of the generated project: the master period of the initialisation (mcf_hw_m1.c Init sets it again)"""
    word = (hal.period - 1) << 4
    pat = re.compile(r"^([ \t]*)MPER = 0x(?!0+UL)[0-9A-Fa-f]+UL;[^\r\n]*", re.M)
    text, n = pat.subn(lambda m: f"{m.group(1)}MPER = 0x{word:X}UL;            /* {word} = {hal.period - 1} counts << 4 "
                                 f"({hal.freq / 1e3:.3f} kHz center-aligned, set by the MC tuner export) */", text, count=1)
    if n != 1:
        raise RuntimeError("pwm.c: MPER initialisation not found")
    return text


# Hardware overcurrent: comparator CMP3 compares OA3OUT - the internally amplified DC-link current IBUS, bipolar around mid
# scale - with the window DACLOW ... DACDAT and drives the fault input of the PWM generators (latched).  The DC-link current
# carries short spikes at the switching edges (diode recovery, charging of the cable / motor capacitances); without a filter
# they trip a window below the rails, e.g. during the +-5 V pulses of the HFI start (seen on the MCLV-48V-300W: every HFI
# start ended in fault 0x0008 with a 21.2 A window, the sampled currents below 8 A).  The export enables the comparator's
# digital filter (an output change must last several filter clocks, filter clock = DAC clock / 8) and 45 mV hysteresis.
# On the MCLV-48V-300W the DC-link current also carries transients of the bootstrap charging and the switching that reach
# about 16 ... 21 A equivalent at real currents below 3 A (measured 2026-12-16 with the filter on: windows of +-8 ... 16 A
# trip at the start of plain FOC, +-18 / 21 A during the HFI pulses; 400 ns leading-edge blanking of the PWM fault inputs did
# not change it).  The window is therefore kept at the full scale of the IBUS sensing (short-circuit / saturation
# detection, the 22 A that always worked); a lower overcurrent trip of the export is the software phase-peak fault
# MCF_FAULT_I_PEAK (every control cycle).
CMP_FILTER_CLKDIV = 7          # DACCTRL1.FCLKDIV: 1:8 (the slowest filter clock)
CMP_HYSSEL = 3                 # 45 mV hysteresis
CMP_WINDOW_FLOOR = 22.0 / 22.0441   # the narrowest window that never tripped, as a fraction of the IBUS full scale


def hw_window_amps(oc_peak_a: float, ibus_fullscale: float) -> float:
    """the CMP3 window [A of IBUS] for the overcurrent trip of the export: at least the floor near full scale"""
    return max(float(oc_peak_a), CMP_WINDOW_FLOOR * float(ibus_fullscale))


def _patch_comparator(cmp3_c: str, amps: float, ibus_fullscale: float = I_FULLSCALE_A) -> str:
    """cmp3.c of a generated project: the window +-amps of the DC-link current (ibus_fullscale: IBUS at +-full scale),
    the digital filter and the hysteresis (both register layouts: dsPIC33AK512MC510 DAC3CMP, dsPIC33AK128MC106 DAC3CON)"""
    hi, lo, word = hw_comparator_dac(amps, ibus_fullscale)
    new_line = (f"    DAC3DAT = 0x{word:07X}UL; //DACLOW {lo}; DACDAT {hi};  hardware overcurrent window +-{amps:.1f} A of the DC-link "
                f"current IBUS (full scale +-{ibus_fullscale:.2f} A; set by the MC tuner export)")
    pattern = re.compile(r"^[ \t]*DAC3DAT = 0x[0-9A-Fa-f]+UL;[^\r\n]*", re.M)
    text, n = pattern.subn(lambda _m: new_line, cmp3_c, count=1)
    if n != 1:
        raise RuntimeError("cmp3.c: DAC3DAT line not found")

    def init_reg(name):
        """the first assignment of the register (CMP3_Initialize; CMP3_Deinitialize writes it again further down)"""
        m = re.search(rf"^([ \t]*){name} = 0x([0-9A-Fa-f]+)UL;[^\r\n]*", text, re.M)
        if not m:
            raise RuntimeError(f"cmp3.c: {name} initialisation not found")
        return m, int(m.group(2), 16)

    def put(m, name, value, comment):
        return text[:m.start()] + f"{m.group(1)}{name} = 0x{value:X}UL; //{comment}" + text[m.end():]
    m, v = init_reg("DACCTRL1")
    text = put(m, "DACCTRL1", (v & ~0x7) | CMP_FILTER_CLKDIV,
               "FCLKDIV 1:8 (comparator filter clock, set by the MC tuner export); DNLADJ 0x0; SIDL disabled; ON disabled; "
               "NEGINLADJ 127; POSINLADJ 63; RREN disabled;")
    if re.search(r"^[ \t]*DAC3CMP = 0x", text, re.M):          # dsPIC33AK512MC510: comparator settings in DAC3CMP
        m, v = init_reg("DAC3CMP")
        text = put(m, "DAC3CMP", (v & ~0x30000) | 0x100 | (CMP_HYSSEL << 16),
                   "INPSEL CMP3A (OA3OUT, internally amplified IBUS); INNSEL DAC3; CMPPOL non inverted; FLTREN digital filter "
                   "enabled; HYSSEL 45 mV (set by the MC tuner export); CBE disabled (dsPIC33AK512MC510 layout)")
    else:                                                         # dsPIC33AK128MC106: in DAC3CON
        m, v = init_reg("DAC3CON")
        text = put(m, "DAC3CON", (v & ~0x3) | 0x100 | CMP_HYSSEL,
                   "HYSSEL 45 mV; FLTREN digital filter enabled (set by the MC tuner export); HYSPOL Rising Edge; INSEL CMP3A; "
                   "CMPPOL Non Inverted; DACOEN disabled; CBE disabled; UPDTMDIS disabled; EXTUPD disabled; IRQM Interrupts are "
                   "disabled; DACEN enabled; TMCB 0;")
    return text


def board_ibus_fullscale(board: dict, default: float) -> float:
    """the DC-link current full scale of the board the source project is built for: hardware.json (ibus_fullscale, written
    by Apply), else its board file (characteristics.current.dcLink.fullscale), else the phase current full scale"""
    v = board.get("ibus_fullscale")
    if isinstance(v, (int, float)) and math.isfinite(v) and v > 0:
        return float(v)
    bf = board.get("board_file")
    if bf:
        try:
            import hardware
            b = hardware.load_board(bf if os.path.isabs(bf) else os.path.join(hardware.REPO, bf))
            if math.isfinite(b.ibus_fullscale) and b.ibus_fullscale > 0:
                return float(b.ibus_fullscale)
        except Exception:                                         # noqa: BLE001
            pass
    return float(default)


def valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}", name))


def check_updates(updates: Dict[str, float]) -> List[str]:
    """Plausibility check of the values that are written into the new firmware; returns the warnings, raises on nonsense."""
    tab = updates.get("MCF_COG_TABLE")
    if tab is not None and not (len(tab) == 24 and all(math.isfinite(v) and abs(v) <= 2.0 for v in tab)):
        raise ValueError("MCF_COG_TABLE needs 24 finite values (a1, b1 ... a12, b12), each within +-2 A")
    ai_w = updates.get(ai_speed.WEIGHTS_MACRO)
    if updates.get(ai_speed.MODE_MACRO, 0.0) > 0.5 and not (ai_w is not None and len(ai_w) == ai_speed.Net.N
                                                           and all(math.isfinite(v) for v in ai_w)):
        raise ValueError(f"the neural speed controller needs {ai_speed.Net.N} trained weights ({ai_speed.WEIGHTS_MACRO})")
    bad = [k for k, v in updates.items() if k not in ("MCF_COG_TABLE", ai_speed.WEIGHTS_MACRO)
           and not (isinstance(v, (int, float)) and math.isfinite(v))]
    if bad:
        raise ValueError("not a finite number: " + ", ".join(bad))
    must_pos = ("MCF_RS", "MCF_L0", "MCF_LD", "MCF_LQ", "MCF_KE_MECH", "MCF_POLE_PAIRS", "MCF_I_RATED",
                "MCF_KP_ID", "MCF_KI_ID", "MCF_KP_IQ", "MCF_KI_IQ", "MCF_KP_W", "MCF_KI_W",
                "MCF_PLL_KFILT_ESDQ", "MCF_PLL_KFILT_VEL")
    neg = [k for k in must_pos if k in updates and updates[k] <= 0.0]
    if neg:
        raise ValueError("must be > 0: " + ", ".join(neg))
    iq, imag, ipk = updates.get("MCF_IQ_MAX"), updates.get("MCF_FAULT_I_MAG"), updates.get("MCF_FAULT_I_PEAK")
    if iq is not None and imag is not None and imag <= iq:
        raise ValueError(f"the |idq| fault MCF_FAULT_I_MAG ({imag:.2f} A) must be above the current limit MCF_IQ_MAX ({iq:.2f} A)")
    if imag is not None and ipk is not None and imag > ipk + 1e-9:
        raise ValueError(f"the |idq| fault MCF_FAULT_I_MAG ({imag:.2f} A) must not exceed the overcurrent trip MCF_FAULT_I_PEAK ({ipk:.2f} A)")
    smax, ovs = updates.get("MCF_SPEED_MAX_RPM"), updates.get("MCF_FAULT_OVERSPEED_RPM")
    if smax is not None and ovs is not None and ovs <= smax:
        raise ValueError(f"the overspeed fault ({ovs:.0f} rpm) must be above the maximum speed ({smax:.0f} rpm)")
    warn: List[str] = []
    sel = [k for k in ("MCF_HFI_ENABLE", "MCF_HALL_ENABLE", "MCF_QEI_ENABLE") if updates.get(k, 0.0) > 0.5]
    if len(sel) > 1:
        raise ValueError("HFI start, Hall sensors and encoder exclude each other (rotor position selection): " + ", ".join(sel))
    if updates.get("MCF_HFI_ENABLE", 0.0) > 0.5:
        ld, lq = updates.get("MCF_LD"), updates.get("MCF_LQ")
        if ld is None or lq is None or max(ld, lq) <= 0 or abs(lq - ld) / max(ld, lq) < 0.10 - 1e-9:
            raise ValueError("initial position detection + HFI needs |Ld - Lq| / max(Ld, Lq) >= 10 % (Ld, Lq of the motor)")
        ho = updates.get("MCF_HFI_HANDOVER_RPM", 0.0)
        if not (ho > 0.0):
            raise ValueError("the HFI handover speed MCF_HFI_HANDOVER_RPM must be > 0")
        ret = updates.get("MCF_HFI_RETURN_RPM")
        if ret is not None and ret != 0.0 and not (0.0 < ret < ho):
            raise ValueError(f"the HFI return speed MCF_HFI_RETURN_RPM ({ret:.0f} rpm) must be above 0 and below the handover speed "
                             f"({ho:.0f} rpm) - the gap is the hysteresis (0 = never return to HFI)")
        smax = updates.get("MCF_SPEED_MAX_RPM")
        if smax is not None and ho > smax:
            warn.append(f"HFI handover speed {ho:.0f} rpm is above the maximum speed {smax:.0f} rpm: the motor stays on HFI")
        vh, f_h = updates.get("MCF_HFI_VH", 0.0), updates.get("MCF_HFI_FH", 0.0)
        if not (0.0 < vh <= 20.0) or not (100.0 <= f_h <= 8000.0):
            raise ValueError("HFI injection: amplitude 0 ... 20 V, sine frequency 100 ... 8000 Hz")
    if updates.get("MCF_HALL_ENABLE", 0.0) > 0.5:
        warn += check_hall(updates)
    if updates.get("MCF_QEI_ENABLE", 0.0) > 0.5:
        warn += check_qei(updates)
    if updates.get("MCF_POS_ENABLE", 0.0) > 0.5:
        warn += check_pos(updates)
    if updates.get("MCF_FW_ENABLE", 0.0) > 0.5:
        warn += check_fw(updates)
    warn += single_shunt.check(updates, CONTROL_MAX_HZ)
    mod = updates.get("MCF_MODULATION")
    if mod is not None and not (0 <= mod <= 5 and abs(mod - round(mod)) < 1e-9):
        raise ValueError(f"MCF_MODULATION = {mod}: a scheme number 0 ... 5 (SVM, flat top, flat bottom, third harmonic, "
                         "60 deg flat, Schoerner)")
    pp = updates.get("MCF_POLE_PAIRS")
    if pp is not None and (abs(pp - round(pp)) > 1e-6 or pp < 1 or pp > 50):
        raise ValueError(f"pole pairs {pp} is not a plausible integer")
    ir = updates.get("MCF_I_RATED")
    if updates.get("MCF_FAULT_I_PEAK", 0.0) <= (ir or 0.0):
        raise ValueError("the overcurrent trip must be above the rated current")
    if ir is not None and ir >= 10.0 and "MCF_FAULT_I_MAG" not in updates:
        warn.append(f"rated current {ir:.1f} A is close to the fixed |idq| fault threshold MCF_FAULT_I_MAG (11 A) / "
                    f"MCF_FAULT_I_PEAK (15 A) in mcf_config.h - review the protection thresholds")
    f_pwm = updates.get(PWM_MACRO)
    if f_pwm is not None and not (PWM_MIN_HZ - 1e-6 <= f_pwm <= PWM_MAX_HZ + 1e-6):
        raise ValueError(f"PWM frequency {f_pwm / 1e3:.3g} kHz: {PWM_MIN_HZ / 1e3:.0f} ... {PWM_MAX_HZ / 1e3:.0f} kHz")
    ts = 1.0 / f_pwm if f_pwm else 5.0e-5
    for k in ("MCF_PLL_KFILT_ESDQ", "MCF_PLL_KFILT_VEL"):
        if k in updates and updates[k] * ts > 0.5:
            warn.append(f"{k} = {updates[k]:.0f} rad/s is above the stability limit of the {1e-3 / ts:.1f} kHz filter; it is "
                        "clamped in the firmware")
    return warn


def project_description(src: dict, name: str, opt_level: str, n_motors: int = 1, music: bool = False) -> dict:
    """the .mplab.json of a generated project from the source project's: the application files of the multi-motor
    structure instead of mb_float's mcf/ (no test harness), the optimisation level, the image out/<name>/<name>.elf;
    music: the note tables of the music player (mcf/mcf_music_songs.h) are part of it"""
    d = copy.deepcopy(src)
    d.pop("importedFrom", None)
    for c in d.get("configurations", []):
        c["imagePath"] = f"./out/{name}/{name}.elf"
        mplab_project.toolchain_properties(d, c["name"])["compiler.optimization-level"] = opt_level
    srcs, hdrs = project_sources(n_motors)
    for c in d.get("configurations", []):                   # plain and secured (encrypted boot loader) file set
        fs = mplab_project.file_set(d, c["name"])
        keep = [f for f in fs.get("files", []) if not (isinstance(f, str) and (f.startswith("mcf/") or f == "Makefile"
                                                                                or "test_harness" in f or f.endswith(".mc3")))]
        fs["files"] = keep + srcs + hdrs + ([f"mcf/{_music.HEADER_NAME}"] if music else [])
    return d


def _config_header(src_cfg: str, updates: Dict[str, float], summary: Sequence[Tuple[str, str, str, str]],
                   motor: int = 1, motor_name: str = "") -> str:
    fs = fw_source.FirmwareSource(src_cfg)
    changes = fs.plan(updates)
    body = fs.render(changes)
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    banner = ["/* ------------------------------------------------------------------------------------",
              f" * MOTOR {motor}{(' - ' + motor_name) if motor_name else ''}: configuration (included only by mcf_cfg_m{motor}.c)",
              f" * GENERATED by the MC tuner GUI ({stamp}) from identified / tuned motor parameters.",
              " * Values below were written into the configuration of the source project:"]
    for c in changes:
        banner.append(f" *   {c.name:<22} {c.new_expr}")
    banner.append(" * ------------------------------------------------------------------------------------ */")
    lic, body = mchp_license.split_license(body)                 # the Microchip disclaimer stays the first block
    return lic.replace("\r\n", "\n") + "\n".join(banner) + "\n" + body


SBOM_README = [
    "## Software bill of materials",
    "",
    f"`{sbom.FILE_NAME}` (CycloneDX 1.6) lists the components of this project, their versions and licenses and every file",
    "with its SHA-256, as exported. After changing files: `python MC_tuner/sbom.py <this folder>` writes it again,",
    "`--check` shows what differs from it. The boot loader is not part of it.",
    ""]


def readme_text(name: str, opt_level: str, updates: Dict[str, float], rows: Sequence[Tuple[str, str, str, str]],
                motors: Optional[Sequence[dict]] = None, device: str = "dsPIC33AK128MC106",
                linker_script: str = "p33AK128MC106.gld", i_fullscale: float = I_FULLSCALE_A,
                pwm: Optional[PwmHal] = None, ibus_fullscale: Optional[float] = None,
                extra: Sequence[str] = ()) -> str:
    """the README.md of a generated project; extra: lines of further sections (before ## Safety)"""
    motors = list(motors) if motors else [dict(name="motor 1", macros=updates, rows=list(rows))]
    n = len(motors)
    pwm = pwm or PwmHal()
    lines = [f"# {name}.X - sensorless FOC, {device} / MCLV-48V-300W, multi-motor structure ({n} motor{'s' if n > 1 else ''})",
             "",
             f"Generated by the MC tuner GUI on {_dt.datetime.now():%Y-%m-%d %H:%M}.",
             "Floating-point (single precision, SI units) sensorless FOC with X2Cscope, **without** test harness.",
             "The code is organised so that up to 4 motors run on one core: one motor instance per motor, one",
             "configuration per motor, one hardware binding and one ADC interrupt per motor.",
             "",
             "## Open, build, program",
             "",
             f"1. VS Code with the MPLAB extensions: *File > Open Folder* -> `{name}.X` (MPLAB VS Code project `.vscode/{name}.mplab.json`;",
             "   XC-DSC v4.00, DFP dsPIC33AK-MC_DFP 1.6.272). Without VS Code: `python MC_tuner/mplab_project.py <path>/" + name + ".X` (what the MC tuner GUI runs).",
             f"2. Build (optimisation level -O{opt_level}; if your XC-DSC licence does not allow it, the compiler falls back to the highest allowed level).",
             f"   The project is an *application for the boot loader* (`bootloader.X` of the repository, programmed once with a programmer): a production build also",
             f"   writes the update image `out/{name}/{name}.bin` (post build step `mdfu/postBuild`; debug builds skip it). Load it into the board with the MC tuner GUI (tab *Boot loader*, or *Generate + build + program* on the export tab) or",
             f"   `pymdfu update --tool serial --image out/{name}/{name}.bin --port COMx --baudrate 460800`. Do **not** program the application hex with a programmer",
             "   (its reset vector at 0x800000 would replace the boot loader's), see *Boot loader* below.",
             "3. Run: button 1 enables/stops the selected motor, the potentiometer sets its speed and direction (centre = 0 rpm)"
             + (", button 2 selects the next motor (while the selected one is stopped)." if n > 1 else "."),
             "   Over X2Cscope, motor k (0 ... " + str(n - 1) + "): `mcf.motor[k].cmd.remote = 1`, `mcf.motor[k].cmd.speedRefRpmRemote`, "
             "`mcf.motor[k].cmd.runRemote = 1`; `mcf.motor[k].cmd.clearFault = 1` acknowledges a fault.",
             "",
             "## Boot loader (firmware update over the X2Cscope UART)",
             "",
             "| | |", "|---|---|",
             "| boot loader | `bootloader.X` of the repository: MDFU boot loader (Microchip dsPIC bootloader MDFU, single image, CRC-32Q), UART1 460800 baud on the pins of X2Cscope (RC10 TX / RC11 RX). Flash 0x800000 - 0x805FFF |",
             f"| application | flash 0x806000 - 0x81FFFF (`{linker_script}`: header at 0x806000, interrupt vector table at 0x806080 by `--ivt=0x806080`; `mdfu/`) |",
             "| entering the boot loader | `mcf.sys.bootRequest = 0xB007` over X2Cscope (the MC tuner GUI does this) - honoured when no motor runs, the device resets into the boot loader (LED1 on); also automatically when no valid application is present |",
             "| update | the GUI or `pymdfu update`, see step 2; the boot loader verifies the CRC and starts the application |",
             "| first installation | program the unified hex (boot loader + this application) once with a programmer: GUI menu *Options > First installation* (image of the Boot loader tab) or `python boot_update.py program <hex>` (`MC_tuner/README.md`) |",
             "| configuration bits | `mcc_generated_files/system/src/config_bits.c` is identical to the boot loader's: flash protection regions (PR0 boot loader, PR1 application) and the watchdog |",
             "",
             "## Structure",
             "",
             "| file | content |", "|---|---|",
             "| `mcf/mcf_motor.c`, `mcf_motor.h` | the control of ONE motor (measurement scaling, estimator, I-f startup, current / speed PI, SVM, supervision, cogging compensation). All state in `MCF_MOTOR`, all constants in its `MCF_MOTOR_CFG`, every peripheral access through its `MCF_MOTOR_HW` - no configuration macro, no HAL call, no static state, so the same code serves every motor |",
             "| `mcf/mcf_config_mK.h` | configuration of motor K (the identified / tuned values, same macro names for every motor) |",
             "| `mcf/mcf_cfg_mK.c` | the only file that includes `mcf_config_mK.h`: turns it into the constant `mcfCfgMK`; reciprocals and products are evaluated by the compiler (no divide in the ISR) |",
             "| `mcf/mcf_motor_cfg.h` | the `MCF_MOTOR_CFG` structure and its initializer from the configuration macros |",
             "| `mcf/mcf_hw.h` | the hardware interface of one motor (ADC samples, PWM duty / off / bootstrap, fault input, init, start) |",
             "| `mcf/mcf_hw_m1.c` | motor 1 bound to the MCLV-48V-300W (PWM generators PG1-PG3, ADC, comparator CMP3) and **its own ADC interrupt** |",
             "| `mcf/mcf_hw_mK.c` (K > 1) | skeleton binding of motor K: motor K stays in INIT until it is bound (the build prints a `#warning` per skeleton) |",
             "| `mcf/mcf_app.c`, `mcf_app.h` | `MCF_Init` (board, then every motor's binding), main loop (X2Cscope), 1 ms tick (buttons, potentiometer, LEDs, remote commands); the global `mcf` with `mcf.motor[k]` |",
             "| `mcf/mcf_app_config.h` | `MCF_NUM_MOTORS` and the system-level settings |",
             "",
             "## PWM frequency",
             "",
             f"PWM **{pwm.freq / 1e3:.3f} kHz** for every motor (centre aligned, period `HAL_PARAM_PWM_PERIOD_COUNTS` = "
             f"{pwm.period} counts of {pwm.clk_hz / 1e6:.0f} MHz). Control (one current sample + one control step = one ADC "
             f"interrupt): **{pwm.ctrl_freq / 1e3:.3f} kHz**, "
             + ("every PWM period" if pwm.div == 1 else f"once per {pwm.div} PWM periods (ADC trigger postscaler `PG1EVT1bits.ADTR1PS`, "
                f"`MCF_APP_CTRL_DIV` in `mcf/mcf_app_config.h`; above {CONTROL_MAX_HZ / 1e3:.0f} kHz the control step does not "
                f"fit into one PWM period)") +
             f"; `MCF_TS` = {1e6 / pwm.ctrl_freq:.2f} us, speed loop every `MCF_VEL_LOOP_DIV` control cycles.",
             "X2Cscope: `pwm_frequency` / `control_frequency` [Hz] of the build; `cpu_load` is the share of the control period the",
             "control step of motor 1 takes (last interrupt), `cpu_load_max` its peak (write 0 to restart it).",
             "The values of the MC tuner are measured / tuned at the 20 kHz of the harness firmware; at another frequency the",
             "export adapts them (the macros in `mcf_config_mK.h` are the adapted values, `parameters.json` keeps the tuned ones):",
             ""]
    adapted = [w for w in (motors[0].get("pwm_notes") or [])]
    lines += [f"* {w}" for w in adapted] if adapted else ["* none - the project runs at the rate of the tuning"]
    lines += ["", "To change the frequency, generate the project again with another *PWM frequency* in the export table: the",
              "period alone (`hal_params.h`) is not enough, the control constants depend on it.", "",
              "## Motors in this project",
              ""]
    for k, mo in enumerate(motors, start=1):
        mac = mo.get("fw_macros") or mo["macros"]
        def val(key, scale=1.0, fmt="{:.4g}"):
            v = mac.get(key)
            return fmt.format(v * scale) if isinstance(v, (int, float)) else "-"
        bound = "bound to the MCLV-48V-300W" if k == 1 else "skeleton binding (to be ported)"
        lines += [f"### Motor {k}: {mo['name']}  -  {bound}", "",
                  f"`mcf/mcf_config_m{k}.h`: pole pairs {val('MCF_POLE_PAIRS', fmt='{:.0f}')}, Rs {val('MCF_RS')} ohm, "
                  f"Ld / Lq {val('MCF_LD', 1e6)} / {val('MCF_LQ', 1e6)} uH, Ke {val('MCF_KE_MECH')} V/(rad/s mech), "
                  f"current PI d {val('MCF_KP_ID')} / {val('MCF_KI_ID')}, speed PI {val('MCF_KP_W')} / {val('MCF_KI_W')}", ""]
        if mo.get("rows"):
            lines += ["| Parameter | Value | Unit | Macro |", "|---|---|---|---|"]
            for r in mo["rows"]:
                nm, v, u, mc = (list(r) + ["", "", "", ""])[:4]
                lines.append(f"| {nm} | {v} | {u} | `{mc}` |")
            lines.append("")
    lines += ["## Adding the hardware of motors 2 ... 4",
              "",
              f"The {device} DIM on the MCLV-48V-300W drives one three-phase inverter (PWM generators PG1-PG3); every further",
              "motor needs three PWM generators, two current channels and a bus-voltage channel of its own (a larger device / board).",
              "",
              "1. Set `MCF_NUM_MOTORS` in `mcf/mcf_app_config.h` (or generate the project with more motors on the export tab).",
              "2. In `mcf/mcf_hw_mK.c` fill the functions (use `mcf_hw_m1.c` as the reference), set `.bound = true`, start the PWM and",
              "   enable the ADC interrupt in `Start()`, and attach `MCF_HwMK_Isr()` to the end-of-conversion vector of the last",
              "   phase-current channel of that inverter.",
              "3. One ISR per motor, all at the same priority (no nesting): phase-shift the PWM periods of the motors (e.g. by 1/N",
              "   period) so their ADC triggers and interrupts are spread over the period. Every ISR step must fit into the gap to",
              "   the next motor's interrupt: `mcf.motor[0].sys.isrTicks` is the duration of motor 1's step, `isrPeriodTicks` the",
              "   ISR period in the same timer ticks (ratio = CPU load of one motor).",
              "   The global `cpu_load` (float, %) is that ratio for motor 1 (ISR duration / PWM period).",
              "4. X2Cscope samples in motor 1's interrupt; the trap handler (`mcf_traps.c`) switches motor 1's outputs off - add the",
              "   other inverters there.",
              "",
              "## Power measurement",
              "",
              "Per motor, from the measured currents, the applied voltage and the motor model of `mcf_config_mK.h` (no extra",
              "hardware). `mcf.motor[k].meas.pElec` is the instantaneous electrical power of every control cycle (with PWM ripple);",
              "the values in `mcf.motor[k].pwr` are low-pass filtered with the time constant `pwr.tau` (writable, 0.001 ... 10 s,",
              "start value `MCF_POWER_TAU`, default 0.1 s - define it in `mcf_config_mK.h` to change it). All are 0 while the",
              "inverter is off.",
              "",
              "| Variable | Unit | Meaning |",
              "|---|---|---|",
              "| `pwr.pElec` | W | electrical power into the motor terminals, 1.5 (v_alpha i_alpha + v_beta i_beta); negative while braking |",
              "| `pwr.pCu` | W | copper loss 1.5 Rs (id^2 + iq^2) |",
              "| `pwr.torque` | N m | electromagnetic torque 1.5 pp (flux + (Ld - Lq) id) iq |",
              "| `pwr.pMech` | W | electromagnetic (air-gap) power = torque x mechanical speed; the shaft power is lower by friction and windage |",
              "| `pwr.eff` | 1 | pMech / pElec while motoring (pElec > 1 W), else 0 |",
              "| `pwr.energyWh` | Wh | electrical energy since power-up; braking subtracts. Write 1 to `pwr.resetEnergy` to clear it |",
              "",
              "The voltage is the one the modulator applied (from the duties and the bus voltage), so dead time and switch drops",
              "are not in it: at low speed / low voltage `pElec` reads high and `eff` low. `torque` and `pMech` need the RUNNING",
              "state (in the I-f startup the current is in the open-loop frame) and are as good as the identified flux, Ld and Lq.",
              "pElec - pCu - pMech is the remainder of iron loss and model errors.",
              "",
              "## What is different from the harness firmware (`mb_float.X`)",
              "",
              "* no `mcf_test.*`, no perturbation / override / guard / timestamp code, no test states in the state machine",
              "* estimator parameters (Rs, L0, flux, filter poles) are **compile-time constants** per motor (`MCF_MOTOR_CFG`, in flash):",
              "  reciprocals and products are folded, no divide in the ISR. Change them in `mcf_config_mK.h` and rebuild. PI gains stay in RAM",
              "  (`mcf.motor[k].ctl.piD/piQ/piW.kp/ki`) and can be changed live.",
              "* sin/cos by a degree-11 polynomial instead of the libm calls (angles are always wrapped to +-pi, error < 2e-7)",
              "* cogging compensation per motor (`mcf.motor[k].cog`, table `MCF_COG_TABLE`): harmonic torque-current feedforward, 0 = off with `.cog.gain`",
              "* X2Cscope is active (UART1, 115200 baud); all state is in the global `mcf` structure",
              "* unused MCAF sources are not part of the project",
             "* **initial position detection + high-frequency injection start** (compiled in when a motor has `MCF_HFI_ENABLE` = 1, see the HFI tab of the MC tuner):",
             "  the motor starts from standstill with 12 + 16 voltage pulses (rotor axis, magnet polarity) and a high-frequency voltage",
             "  injection in the estimated d axis (square wave at half the PWM frequency, or a sine) with the speed loop on the HFI speed;",
             "  at `MCF_HFI_HANDOVER_RPM` the back-EMF estimator (running in the HFI frame all the time) takes over (STARTING -> RUNNING).",
             "  If the pulses fail, the I-f startup is used (`mcf.motor[k].hfi.fallbacks` counts them). Monitor: `mcf.motor[k].hfi.*`",
             "  (`state`, `error`, `theta`, `rpm`, `thetaDet`, ...); `hfi.enable`, `hfi.injMode`, `hfi.vh`, `hfi.fh`, `hfi.pllBw` can be changed while stopped.",
             "  Loss of the HFI observer in the start phase is the fault `MCF_FLT_HFI` (0x0080).",
             "* **Hall sensors** (compiled in when a motor has `MCF_HALL_ENABLE` = 1: rotor position selection *Hall sensors* in the",
             "  MC tuner, with the sector table of its Hall tab calibration): commutation and speed loop on the Hall angle, **closed loop",
             "  from standstill** - no I-f startup, no minimum speed to reach (STOPPED -> RUNNING directly). Angle = sector centre at",
             "  standstill, sector boundary at each transition, interpolated with the speed measured between the transitions",
             "  (`hall.interp` = 1). The back-EMF estimator runs alongside. Test variables `mcf.motor[k].hall.*` (updated in every control",
             "  cycle, also while stopped - turn the shaft by hand): Hall signals `a`, `b`, `c`, `code`, `sector`, `port`, `edges`,",
             "  `seqErrors`, `valid`, `error`; angles `thetaStep` (without interpolation), `theta` (interpolated, used), `errEst`",
             "  (estimator minus Hall angle); speed `omega`, `rpm`, `period`. Table `seq0..5` / `edge0..5`, `offset`, `invert`,",
             "  `bitA/B/C`, `interp`, `enable` are writable while stopped. Test without sensors: `hall.simRpm` != 0 (while stopped)",
             "  replaces the lines by a virtual rotor at that speed (`simTheta`, interpolation error `errSim`). Invalid code 000 / 111,",
             "  a skipped sector, no table, or no transition for 0.5 s while the speed loop asks for half the current limit or more:",
             "  fault `MCF_FLT_HALL` (0x0100, cause in `hall.error`); a start with an invalid code is refused before the inverter is",
             "  switched on. Unconnected Hall inputs may float to a *valid* code: check `hall.code` while turning the shaft by hand",
             "  before the first start (it must step through the six codes of the table).",
             "* **Quadrature encoder** (compiled in when a motor has `MCF_QEI_ENABLE` = 1: rotor position selection *Encoder (QEI)*",
             "  in the MC tuner, with the counting direction of its encoder tab calibration): commutation and speed loop on the encoder",
             "  angle `dir * (pos - zero) / cpr * 2 pi * pole pairs + offset`, **closed loop from standstill** - no I-f startup, no",
             "  minimum speed. An incremental encoder does not know the angle at power-up: the **first start after power-up** aligns",
             "  the rotor with `MCF_QEI_ALIGN_I` at 90 deg el and then 0 deg el (`MCF_QEI_ALIGN_TIME` each, the rotor moves at most",
             "  half an electrical revolution); the second step must move it by about cpr / (4 pole pairs) counts in the calibrated",
             "  direction, otherwise the fault `MCF_FLT_QEI` (0x0200) is set before any closed loop. Every later start (the decoder",
             "  keeps counting while stopped / coasting) goes STOPPED -> RUNNING directly. Test variables `mcf.motor[k].qei.*`",
             "  (every control cycle, also while stopped): `pos`, `zero`, `zeroOk`, `state`, `active`, `error`, `alignMove`,",
             "  `ratio`, `theta`, `omega`, `rpm`, `posDeg` (multi-turn), `errEst` (estimator minus encoder angle); writable while",
             "  stopped: `enable`, `cpr`, `dir`, `swapAB`, `offset`, `speedCycles`, `speedFilt`, `alignI`, `realign` (1 = align",
             "  again at the next start). Test without an encoder: `qei.simRpm` != 0 (while stopped) replaces the decoder by a",
             "  virtual encoder (`simTheta`, `errSim`). No count for 0.5 s while the speed loop asks for half the current limit or",
             "  more: `MCF_FLT_QEI` (`error` 6), the next start aligns again.",
             "* **Position control on the encoder** (`MCF_POS_ENABLE` = 1: *Position loop* of the MC tuner's encoder tab; compiled in",
             "  with the encoder): position PID -> speed PI -> current PI. **The angle command is `mcf.motor[k].pos.refDeg`** -",
             "  mechanical degrees, multi-turn, sign = direction, on the scale of `pos.actDeg` (0 = electrical zero of the alignment",
             "  after power-up; write 1 to `pos.setZero` to make the present position 0). To move: start the motor (button 1, or",
             "  `cmd.remote = 1`, `cmd.runRemote = 1`), wait for `pos.active` = 1, write `pos.refDeg`. A start holds the present",
             "  position: while the loop is not active `refDeg` follows `actDeg`, an earlier value is not kept. The potentiometer and",
             "  `cmd.speedRefRpmRemote` have no effect; a stopped motor does not hold its position. `speedRef = kp err + ki integral(err)",
             "  - kd speed` with `pos.kp` [1/s], `pos.ki` [1/s^2], `pos.kd` [1] (`MCF_POS_KP / KI / KD`), limited to `pos.speedMax`",
             "  (`MCF_POS_SPEED_MAX`) and near the target to the speed the ramp `MCF_SPEED_DECEL_MECH` can stop from. Ki = Kd = 0 is a",
             "  good start: the speed PI already removes the position error under load. Monitor: `pos.errDeg`, `pos.inPos` (within one",
             "  count), `pos.pTerm / iTerm / dTerm`, `pos.speedRef`. All are writable while running; `pos.enable` = 0 switches to",
             "  speed control (set the speed command first). Stall / encoder faults need a position error and half the current limit,",
             "  so holding a load is no fault.",
             "* **modulation scheme** (`MCF_MODULATION`, rotor position selection tab of the MC tuner; `mcf.motor[k].ctl.modulation`",
             "  can be changed over X2Cscope, also while running): 0 SVM (min/max centring), 1 flat top, 2 flat bottom, 3 third",
             "  harmonic injection (1/6), 4 60 deg flat (DPWM1), 5 Schoerner (DPWM0, clamp 30 deg after the peak). The line-to-line",
             "  voltages are the same; only the zero sequence (`ctl.vZero`) differs. A clamped phase is held at the limit of the duty",
             "  window (minimum upper pulse, sampling window of the low-side shunts), so it still switches with that minimum pulse.",
             "* **field weakening** (compiled in when a motor has `MCF_FW_ENABLE` = 1: rotor position selection *Field weakening* in",
             "  the MC tuner, the values computed from the identified motor): above the speed where the back-EMF reaches the voltage",
             "  limit, a negative d current lowers the stator flux. Voltage feedback: every speed-loop period an integrator drives",
             "  `fw.idRef` so that `fw.u` = |vdq| / vLimit stays at `MCF_FW_VOLT_RATIO`, with a gain scheduled with the speed and Ld",
             "  (crossover `MCF_FW_BW` at every speed); `-MCF_FW_ID_MAX <= idRef <= 0`, the speed PI keeps `fw.iqLim` =",
             "  sqrt(iqMax^2 - id^2) of torque current. Below 30 % of the no-load base speed id returns to 0. The weakening also runs",
             "  while a stopping motor coasts with the inverter on. Monitor / tune over X2Cscope: `mcf.motor[k].fw.*` (`enable`,",
             "  `voltRatio`, `bw`, `idMax`, `u`, `idRef`, `iqLim`, `active`, `wBase`). **Caution**: above the no-load speed the",
             "  back-EMF of the motor is higher than the bus can take when the inverter is switched off (fault, trap): the line-to-line",
             "  back-EMF peak at the maximum speed must stay below the overvoltage limit of the board and the supply.",
              ""] + list(extra) + SBOM_README + [
              "## Safety",
              "",
              f"Overcurrent of motor 1: phase-peak fault `MCF_FAULT_I_PEAK` = {updates.get('MCF_FAULT_I_PEAK', 0):.1f} A (software, every control cycle; "
              f"{i_fullscale:.2f} A is the full scale of the board's phase current sensing) and the hardware window comparator CMP3 "
              f"on the DC-link current IBUS (OA3OUT -> latched PWM fault, `mcc_generated_files/cmp/src/cmp3.c`): window "
              f"+-{hw_window_amps(updates.get('MCF_FAULT_I_PEAK', 0), ibus_fullscale or i_fullscale):.1f} A, digital filter (clock 1:8) and 45 mV hysteresis. "
              "The window stays near the full scale of the IBUS sensing (short-circuit / saturation detection): the DC-link current "
              "carries transients of the bootstrap charging and the switching that trip a narrower window (MC tuner README, section 10).",
              "The other protection thresholds (`MCF_FAULT_I_MAG`, `MCF_VDC_*`, stall, overspeed) are those of the source project; review them for your motor and supply.",
              "Every further motor needs its own hardware overcurrent protection (comparator -> fault input of its PWM generators).",
              "First run with the shaft free, current-limited supply.",
              ""]
    return "\n".join(lines)


# ignore file of a generated project: outputs of VS Code (CMake) and of build_project()
GITIGNORE = "_build/\nout/\ncmake/**/.generated/\ncmake/**/CMake*\n*.log\n"


TEMPLATE_STATIC = ("mcf_types.h", "mcf_hw.h", "mcf_motor_cfg.h", "mcf_motor.h", "mcf_motor.c", "mcf_hw_m1.c",
                   "mcf_app.h", "mcf_app.c", "mcf_shunt.h", "mcf_shunt.c", "mcf_ai_speed.h", "mcf_ai_speed.c")
TEMPLATE_GENERATED = ("mcf_cfg_mK.c.in", "mcf_hw_mK.c.in", "mcf_app_config.h.in")
MAX_MOTORS = 4


def project_sources(n_motors: int) -> Tuple[List[str], List[str]]:
    """(source files, header files) of the application in a project with n_motors motors (paths below the project)"""
    src = ["mcf/mcf_motor.c", "mcf/mcf_app.c", "mcf/mcf_hw_m1.c"] + [f"mcf/mcf_cfg_m{k}.c" for k in range(1, n_motors + 1)]
    src += [f"mcf/mcf_hw_m{k}.c" for k in range(2, n_motors + 1)] + ["mcf/mcf_shunt.c", "mcf/mcf_ai_speed.c", "mcf/mcf_traps.c"]
    hdr = ["mcf/mcf_types.h", "mcf/mcf_hw.h", "mcf/mcf_motor_cfg.h", "mcf/mcf_motor.h", "mcf/mcf_app.h", "mcf/mcf_app_config.h",
           "mcf/mcf_shunt.h", "mcf/mcf_ai_speed.h"]
    hdr += [f"mcf/mcf_config_m{k}.h" for k in range(1, n_motors + 1)]
    return src, hdr


def _fill(template: str, **kw) -> str:
    """the template with @KEY@ replaced by the values; a placeholder left over (template newer than this code - restart the
    MC tuner) raises instead of writing a project that does not compile"""
    for k, v in kw.items():
        template = template.replace(f"@{k}@", str(v))
    left = sorted(set(re.findall(r"@([A-Z][A-Z0-9_]*)@", template)))
    if left:
        raise RuntimeError(f"firmware template: no value for {', '.join(left)} - the template is newer than the running MC "
                           "tuner engine: restart the MC tuner")
    return template


# ---- parameter sets: the values of the export tab for one motor, saved so that motors measured one after the other can
#      be combined in one project --------------------------------------------------------------------------------------
def save_parameter_set(path: str, name: str, macros: Dict[str, float], rows: Sequence[Tuple[str, str, str, str]] = ()):
    data = dict(kind="mcf_parameter_set", version=1, name=name, saved=_dt.datetime.now().isoformat(timespec="seconds"),
                macros=macros, rows=[list(r) for r in rows])
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)


def load_parameter_set(path: str) -> List[dict]:
    """parameter set(s) from a file: a saved set (one motor) or a generated project's parameters.json (all its motors,
    also the old single-motor format).  Returns [{"name", "macros", "rows"}]."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: not a parameter set")
    if "motors" in data:
        sets = [dict(name=mo.get("name", f"motor {i + 1}"), macros=mo["macros"], rows=[tuple(r) for r in mo.get("rows", [])])
                for i, mo in enumerate(data["motors"])]
    elif "macros" in data:
        sets = [dict(name=data.get("name", os.path.splitext(os.path.basename(path))[0]), macros=data["macros"],
                     rows=[tuple(r) for r in data.get("rows", [])])]
    else:
        raise ValueError(f"{path}: no 'macros' in the file - save a parameter set on the export tab first")
    for st in sets:
        if not isinstance(st["macros"], dict) or not st["macros"]:
            raise ValueError(f"{path}: empty parameter set")
    return sets


# ---- variant with the test harness: the firmware of mb_float.X (mcf.test.*) with the tuned values -----------------------
HARNESS_FILES = ("mcf.c", "mcf.h", "mcf_test.c", "mcf_test.h")        # + mcf_config.h (written) and mcf_traps.c (both)


def harness_refusal(n_motors: int, f_pwm: float, f_src: float) -> str:
    """'' or why a project with the test harness can not be generated: it is the single-motor firmware of the source project
    and the tuner measures at its PWM rate"""
    if n_motors > 1:
        return "With the test harness the project has one motor only: set 'Motors in the project' to 1"
    if abs(f_pwm - f_src) > 1.0:
        return (f"With the test harness the PWM frequency is {f_src / 1e3:.0f} kHz (the rate of the tuning): set it in the "
                "export table")
    return ""


def harness_readme(name: str, opt_level: str, rows: Sequence[Tuple[str, str, str, str]], motor_name: str, device: str) -> str:
    """the README.md of a generated project with the test harness"""
    lines = [f"# {name}.X - sensorless FOC with test harness, {device} / MCLV-48V-300W ({motor_name})", "",
             f"Generated by the MC tuner GUI on {_dt.datetime.now():%Y-%m-%d %H:%M}.",
             "This is the firmware of `mb_float.X` (with the test harness `mcf.test.*`) with the identified / tuned values",
             "written into `mcf/mcf_config.h`: the MC tuner connects to it and can measure and tune again. One motor, 20 kHz PWM.",
             "", "## Build, program", "",
             f"Open `{name}.X` in VS Code with the MPLAB extensions (optimisation level -O{opt_level}), or run",
             f"`python MC_tuner/mplab_project.py <path>/{name}.X`. It is an application for the boot loader (`bootloader.X`): load",
             f"`out/{name}/{name}.bin` with the MC tuner GUI (tab *Boot loader*, or *Generate + build + program* on the export tab).",
             "Do not program the application hex with a programmer (it would replace the boot loader).",
             "", "## Values", "", "| Parameter | Value | Unit | Macro |", "|---|---|---|---|"]
    lines += [f"| {r[0]} | {r[1]} | {r[2]} | `{r[3]}` |" for r in rows]
    lines += [""] + SBOM_README + ["## Safety", "", "First run with the shaft free, current-limited supply.", ""]
    return "\n".join(lines)


def export_project(out_dir: str, name: str, updates: Dict[str, float], *, src_project: str = DEFAULT_SOURCE_PROJECT,
                   opt_level: str = "2", overwrite: bool = False, oc_peak_a: float = DEFAULT_OC_PEAK_A,
                   rows: Sequence[Tuple[str, str, str, str]] = (), log: Callable[[str], None] = print,
                   more_motors: Sequence[dict] = (),
                   motor1_name: str = "motor 1", i_fullscale: Optional[float] = None,
                   inertia: float = float("nan"), music_cfg: Optional[dict] = None,
                   harness: bool = False) -> ExportResult:
    """harness: the firmware of the source project (with its test harness) instead of the production structure, the values
    written into its mcf_config.h; one motor at the source rate, no music player.
    more_motors: parameter sets of motors 2 ... (each {"name", "macros", "rows"}); up to 4 motors in total.
    Motor 1 is bound to the board, the others get skeleton hardware bindings.
    The device files, the linker script and the board values come from the source project (rewritten for the selected
    hardware by hardware.py); i_fullscale: current full scale of the board (default: the source project's hardware.json,
    else the MCLV-48V-300W 22.04 A).
    PWM frequency: updates[MCF_PWM_FREQ_HZ] (default: the source project's) for the whole project (one PWM time base);
    every motor's values are adapted to it (pwm_adapt; inertia: motor 1's, for the speed PI).  parameters.json keeps the
    values of the table (at the source rate), the configuration headers get the adapted ones.
    music_cfg: {amp [A], song (the song played over and over), gap [s] (silence in between), songs_file (optional)}
    compiles the music player in (menu
    Options > EE: the songs of music.py play through the motor windings); None: not built."""
    if not valid_name(name):
        raise ValueError("project name: letters, digits and _ only, starting with a letter")
    if opt_level not in ("1", "2", "3", "s"):
        raise ValueError("optimisation level must be 1, 2, 3 or s")
    src_project = os.path.abspath(src_project)
    try:
        conf_src = mplab_project.project_file(src_project)
    except mplab_project.ProjectError as exc:
        raise FileNotFoundError(f"source project incomplete: {exc}") from exc
    cfg_src = os.path.join(src_project, "mcf", "mcf_config.h")
    for p in (conf_src, cfg_src, os.path.join(src_project, "mcf", "mcf_traps.c"),
              os.path.join(src_project, "mcc_generated_files")):
        if not os.path.exists(p):
            raise FileNotFoundError(f"source project incomplete, missing {p}")
    for t in TEMPLATE_STATIC + TEMPLATE_GENERATED + ("main.c",):
        if not os.path.exists(os.path.join(TEMPLATE_DIR, t)):
            raise FileNotFoundError(f"firmware template missing: {os.path.join(TEMPLATE_DIR, t)}")
    if len(more_motors) > MAX_MOTORS - 1:
        raise ValueError(f"at most {MAX_MOTORS} motors per project")

    board = {}
    try:
        with open(os.path.join(src_project, "hardware.json"), encoding="utf-8") as fh:
            board = json.load(fh)
    except (OSError, ValueError):
        pass
    if i_fullscale is None:
        i_fullscale = float(board.get("i_fullscale", I_FULLSCALE_A))
    ibus_fullscale = board_ibus_fullscale(board, i_fullscale)
    src_data = mplab_project.load(src_project)
    device = mplab_project.device(src_project) or "dsPIC33AK128MC106"
    linker_script = mplab_project.linker_script(src_project, data=src_data) or "p33AK128MC106.gld"
    if not (1.0 <= oc_peak_a <= i_fullscale + 1e-9):
        raise ValueError(f"overcurrent trip {oc_peak_a} A must be 1 ... {i_fullscale:.2f} A (full scale of the board's current sensing)")
    updates = dict(updates)
    updates["MCF_FAULT_I_PEAK"] = float(oc_peak_a)
    src_cfg = fw_source.FirmwareSource(cfg_src)
    hal = read_pwm_hal(src_project)
    f_req = float(updates.get(PWM_MACRO) or src_cfg.value(PWM_MACRO) or hal.freq)
    updates[PWM_MACRO] = f_req
    warnings = check_updates(updates)
    if harness:
        why = harness_refusal(1 + len(more_motors), f_req, hal.freq)
        if why:
            raise ValueError(why)
        for f in HARNESS_FILES:
            if not os.path.exists(os.path.join(src_project, "mcf", f)):
                raise FileNotFoundError(f"source project incomplete, missing mcf/{f}")
        if music_cfg:
            warnings.append("music (Options > EE): not part of the firmware with test harness")
            music_cfg = None
    motors = [dict(name=motor1_name, macros=updates, rows=list(rows))]
    for k, mo in enumerate(more_motors, start=2):
        mac = dict(mo["macros"])
        mac.setdefault("MCF_FAULT_I_PEAK", float(oc_peak_a))
        f_k = mac.get(PWM_MACRO)
        if f_k is not None and abs(float(f_k) - f_req) > 1.0:
            warnings.append(f"motor {k}: its parameter set has PWM {float(f_k) / 1e3:.1f} kHz - the project runs every motor at "
                            f"{f_req / 1e3:.1f} kHz (one PWM time base)")
        mac[PWM_MACRO] = f_req
        warnings += [f"motor {k}: {w}" for w in check_updates(mac)]
        motors.append(dict(name=mo.get("name") or f"motor {k}", macros=mac, rows=list(mo.get("rows") or [])))
    # the values of every motor at the project's PWM frequency (the table holds them at the source rate)
    for k, mo in enumerate(motors, start=1):
        mo["fw_macros"], notes, pwm_hal = pwm_adapt(mo["macros"], f_req, src_cfg, hal, inertia if k == 1 else float("nan"))
        mo["pwm_notes"] = notes
        warnings += notes if k == 1 else [f"motor {k}: {w}" for w in notes[1:]]
    n_motors = len(motors)
    proj = os.path.abspath(os.path.join(out_dir, name + ".X"))
    if os.path.normcase(proj).startswith(os.path.normcase(src_project) + os.sep) or os.path.normcase(proj) == os.path.normcase(src_project):
        raise ValueError("the output must not be inside the source project")
    if os.path.isdir(proj) and os.listdir(proj) and not overwrite:
        raise FileExistsError(f"{proj} exists and is not empty")
    os.makedirs(proj, exist_ok=True)
    # overwrite: sources are copied with their old time stamps - compile everything (_build/); an export of an earlier
    # version was an MPLAB X project (nbproject/, Makefile, build/, dist/ ...): removed
    for d in ("_build",) + mplab_project.LEGACY_DIRS:
        if os.path.isdir(os.path.join(proj, d)):
            shutil.rmtree(os.path.join(proj, d), ignore_errors=True)
    if os.path.isfile(os.path.join(proj, "Makefile")):
        os.remove(os.path.join(proj, "Makefile"))
    for old in glob.glob(os.path.join(proj, mplab_project.PROJECT_DIR, "*" + mplab_project.PROJECT_SUFFIX)):
        if os.path.basename(old) != name + mplab_project.PROJECT_SUFFIX:
            os.remove(old)

    items = set(mplab_project.files(src_project, data=src_data))
    out_base = os.path.join(proj, "out", name, name)
    res = ExportResult(project_dir=proj, hex_path=out_base + ".hex", bin_path=out_base + ".bin")

    # 1. MCC generated drivers + libraries: everything that is built or a header; unreferenced sources are dropped
    srcroot = os.path.join(src_project, "mcc_generated_files")
    n_copy = n_prune = 0
    for dirpath, dirnames, filenames in os.walk(srcroot):
        rel_dir = os.path.relpath(dirpath, src_project).replace("\\", "/")
        os.makedirs(os.path.join(proj, rel_dir), exist_ok=True)
        for fn in filenames:
            rel = f"{rel_dir}/{fn}"
            ext = os.path.splitext(fn)[1].lower()
            if ext in (".c", ".s") and rel not in items:
                n_prune += 1
                continue
            if fn.startswith("test_harness"):
                n_prune += 1
                continue
            shutil.copy2(os.path.join(dirpath, fn), os.path.join(proj, rel))
            n_copy += 1
    for old in glob.glob(os.path.join(proj, "p33*.gld")):                 # linker script of an earlier export for another device
        if os.path.basename(old) != linker_script:
            os.remove(old)
    shutil.copy2(os.path.join(src_project, linker_script), os.path.join(proj, linker_script))    # boot loader memory map
    n_copy += 1
    # application side of the boot loader (header, IVT remap, boot entry, post build step): mdfu/
    mdfu_src = os.path.join(src_project, "mdfu")
    if not os.path.isdir(mdfu_src):
        raise FileNotFoundError(f"source project incomplete, missing {mdfu_src}")
    shutil.copytree(mdfu_src, os.path.join(proj, "mdfu"), dirs_exist_ok=True)
    n_copy += sum(len(f) for _, _, f in os.walk(mdfu_src))
    # secured (encrypted) boot loader: the lock in front of X2Cscope, its crypto and linker scripts (configuration 'secure')
    secure_src = os.path.join(src_project, "secure")
    if os.path.isdir(secure_src):
        shutil.copytree(secure_src, os.path.join(proj, "secure"), dirs_exist_ok=True)
        n_copy += sum(len(f) for _, _, f in os.walk(secure_src))

    # hardware overcurrent window (comparator CMP3 -> PWM fault) to the same level as the software phase-peak fault
    cmp3 = os.path.join(proj, "mcc_generated_files", "cmp", "src", "cmp3.c")
    with open(cmp3, encoding="utf-8", errors="surrogateescape", newline="") as fh:
        ctext = fh.read()
    with open(cmp3, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        fh.write(_patch_comparator(ctext, hw_window_amps(oc_peak_a, ibus_fullscale), ibus_fullscale))
    if hw_window_amps(oc_peak_a, ibus_fullscale) > oc_peak_a + 0.05:
        warnings.append(f"overcurrent trip {oc_peak_a:.1f} A: the software phase-peak fault (every control cycle); the hardware "
                        f"comparator CMP3 on the DC-link current stays at +-{hw_window_amps(oc_peak_a, ibus_fullscale):.1f} A "
                        "(full scale: short-circuit detection - the switching / bootstrap transients of the DC-link current "
                        "trip a narrower window)")

    # PWM period and duty limits of the project's PWM frequency (motorBench HAL parameters, MCC PWM initialisation)
    if pwm_hal.period != hal.period:
        for rel, patch in ((HAL_PARAMS_FILE, _patch_hal_params), (PWM_DRIVER_FILE, _patch_pwm_driver)):
            p = os.path.join(proj, rel)
            with open(p, encoding="utf-8", errors="surrogateescape", newline="") as fh:
                text = fh.read()
            with open(p, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
                fh.write(patch(text, pwm_hal))
        log(f"PWM {pwm_hal.freq / 1e3:.3f} kHz: period {pwm_hal.period} counts, duty {pwm_hal.min_duty} ... {pwm_hal.max_duty}, "
            f"control {pwm_hal.ctrl_freq / 1e3:.3f} kHz")

    # 2. application: motor-independent code, one configuration + binding per motor, system level
    os.makedirs(os.path.join(proj, "mcf"), exist_ok=True)
    # remove what an earlier export of the other variant (or with more motors) left: the harness project compiles mcf/*.c
    if harness:
        stale = [*TEMPLATE_STATIC, "mcf_app_config.h", _music.HEADER_NAME]
        first = 1
    else:
        stale = [*HARNESS_FILES, "mcf_config.h"]
        first = n_motors + 1
    for k in range(first, MAX_MOTORS + 1):
        stale += [f"mcf_config_m{k}.h", f"mcf_cfg_m{k}.c", f"mcf_hw_m{k}.c"]
    for f in stale:
        if os.path.exists(os.path.join(proj, "mcf", f)):
            os.remove(os.path.join(proj, "mcf", f))
    if harness:
        return _finish_harness(res, proj, name, src_project, src_data, cfg_src, motors[0], opt_level, device,
                               linker_script, board, pwm_hal, n_copy, n_prune, warnings, log)
    for t in TEMPLATE_STATIC:
        shutil.copyfile(os.path.join(TEMPLATE_DIR, t), os.path.join(proj, "mcf", t))
    shutil.copyfile(os.path.join(TEMPLATE_DIR, "main.c"), os.path.join(proj, "main.c"))
    shutil.copyfile(os.path.join(src_project, "mcf", "mcf_traps.c"), os.path.join(proj, "mcf", "mcf_traps.c"))
    n_copy += len(TEMPLATE_STATIC) + 2

    def tpl(fn):
        with open(os.path.join(TEMPLATE_DIR, fn), encoding="utf-8") as fh:
            return fh.read()

    def write(rel, text):
        with open(os.path.join(proj, rel), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    pod = src_cfg.value("MCF_POWER_ON_DELAY_MS")
    hfi_build = int(any(mo["macros"].get("MCF_HFI_ENABLE", 0.0) > 0.5 for mo in motors))
    hall_build = int(any(mo["macros"].get("MCF_HALL_ENABLE", 0.0) > 0.5 for mo in motors))
    qei_build = int(any(mo["macros"].get("MCF_QEI_ENABLE", 0.0) > 0.5 for mo in motors))
    fw_build = int(any(mo["macros"].get("MCF_FW_ENABLE", 0.0) > 0.5 for mo in motors))
    modes = [mo["macros"].get(single_shunt.MODE_MACRO, 0.0) for mo in motors]
    if n_motors > 1 and any(modes):
        raise ValueError("three-phase / single-shunt current measurement: motor 1 of a one-motor project only")
    ss_build = int(any(v > 1.5 for v in modes))
    ai_build = int(any(mo["macros"].get(ai_speed.MODE_MACRO, 0.0) > 0.5 for mo in motors))
    m1 = motors[0]["fw_macros"]
    ls_decim = int(round(m1.get("MCF_PLL_LS_DECIM") or src_cfg.value("MCF_PLL_LS_DECIM") or 8))
    music_hdr = os.path.join(proj, "mcf", _music.HEADER_NAME)
    if music_cfg:                                    # menu Options > EE: the songs as note tables
        songs_file = music_cfg.get("songs_file") or _music.SONGS_FILE
        songs = _music.load_songs(songs_file)
        mus = _music.clean_cfg(dict(music_cfg, en=True), len(songs))
        write(f"mcf/{_music.HEADER_NAME}", _music.songs_header(songs, songs_file))
        n_copy += 1
        log(f"music player: {len(songs)} songs ({', '.join(s.title for s in songs)}), {mus['amp']:.2f} A"
            + f", song {mus['song']} over and over ({mus['gap']:g} s pause), from the motor start / button 2")
    else:
        songs, mus = [], None
        if os.path.exists(music_hdr):                # an earlier export with the music
            os.remove(music_hdr)
    write("mcf/mcf_app_config.h", _fill(tpl("mcf_app_config.h.in"), N=n_motors, POWER_ON_DELAY_MS=int(pod if pod else 50),
                                        HFI_BUILD=hfi_build, SS_BUILD=ss_build, AI_BUILD=ai_build, HALL_BUILD=hall_build, QEI_BUILD=qei_build, FW_BUILD=fw_build,
                                        MUSIC_BUILD=int(mus is not None), MUSIC_AMP=f"{mus['amp'] if mus else 0.0:.3f}",
                                        MUSIC_SONG=mus["song"] if mus else 1, MUSIC_GAP=f"{mus['gap'] if mus else 3.0:.3f}",
                                        MUSIC_RUNNING=1,
                                        PWM_KHZ=f"{pwm_hal.freq / 1e3:.3f}", CTRL_DIV=pwm_hal.div, LS_DECIM=ls_decim))
    for k, mo in enumerate(motors, start=1):
        write(f"mcf/mcf_config_m{k}.h", _config_header(cfg_src, mo["fw_macros"], mo["rows"], motor=k, motor_name=mo["name"]))
        write(f"mcf/mcf_cfg_m{k}.c", _fill(tpl("mcf_cfg_mK.c.in"), K=k, IDX=k - 1))
        n_copy += 2
        if k >= 2:
            write(f"mcf/mcf_hw_m{k}.c", _fill(tpl("mcf_hw_mK.c.in"), K=k, IDX=k - 1))
            n_copy += 1
    n_copy += 1

    # 3. MPLAB VS Code project description
    desc = project_description(src_data, name, opt_level, n_motors, music=mus is not None)
    res.project_file = mplab_project.save(proj, desc, name)
    n_copy += 1

    # 4. documentation + machine readable parameter list
    with open(os.path.join(proj, "README.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(readme_text(name, opt_level, updates, rows, motors, device=device, linker_script=linker_script,
                             i_fullscale=i_fullscale, pwm=pwm_hal, ibus_fullscale=ibus_fullscale,
                             extra=_music.readme_lines(songs, mus) if mus else ()))
    if board:                                                            # the hardware the project is built for
        with open(os.path.join(proj, "hardware.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(board, fh, indent=1)
    with open(os.path.join(proj, "parameters.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(generated=_dt.datetime.now().isoformat(timespec="seconds"), optimisation=opt_level,
                       pwm_hz=pwm_hal.freq, control_hz=pwm_hal.ctrl_freq,
                       motors=[dict(name=mo["name"], macros=mo["macros"], rows=[list(r) for r in mo["rows"]]) for mo in motors]),
                  fh, indent=1)
    with open(os.path.join(proj, ".gitignore"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(GITIGNORE)
    n_copy += 3
    # every MCU source of the project carries the standard Microchip disclaimer
    added = mchp_license.fix([proj])
    if added:
        log(f"Microchip disclaimer added to {len(added)} source files")

    res.files, res.pruned = n_copy, n_prune
    res.notes += warnings
    res.motors = n_motors
    if n_motors > 1:
        res.notes.append(f"motors 2 ... {n_motors}: skeleton hardware bindings (mcf/mcf_hw_m2.c ...) - they stay in INIT until "
                         "bound to their own PWM generators / ADC channels (see README)")

    missing = [f for f in project_sources(n_motors)[0] + ["main.c", linker_script]
               if f not in mplab_project.files(proj, data=desc)]
    if missing:
        raise RuntimeError(f"{res.project_file}: the file set misses {', '.join(missing)}")
    _write_sbom(res, proj, log)
    log(f"project written: {proj}  ({res.files} files, {n_prune} unused sources left out)")
    return res


def _write_sbom(res: ExportResult, proj: str, log: Callable[[str], None]):
    """sbom.cdx.json of the finished project (the last file written: it records the hashes of all others)"""
    path = sbom.write(proj, from_export=True)
    with open(path, encoding="utf-8") as fh:
        unknown = sbom.unclassified(json.load(fh))
    if unknown:
        res.notes.append(f"{sbom.FILE_NAME}: {len(unknown)} files of no known component, e.g. {', '.join(unknown[:3])}")
    res.files += 1
    log(f"software bill of materials written: {path}")


def _finish_harness(res: ExportResult, proj: str, name: str, src_project: str, src_data: dict, cfg_src: str, motor: dict,
                    opt_level: str, device: str, linker_script: str, board: dict, pwm_hal: PwmHal, n_copy: int, n_prune: int,
                    warnings: List[str], log: Callable[[str], None]) -> ExportResult:
    """application, project description and documentation of export_project(harness=True)"""
    shutil.copyfile(os.path.join(src_project, "main.c"), os.path.join(proj, "main.c"))
    for f in HARNESS_FILES + ("mcf_traps.c",):
        shutil.copyfile(os.path.join(src_project, "mcf", f), os.path.join(proj, "mcf", f))
    with open(os.path.join(proj, "mcf", "mcf_config.h"), "w", encoding="utf-8", newline="\n") as fh:
        fs = fw_source.FirmwareSource(cfg_src)
        fh.write(fs.render(fs.plan(motor["fw_macros"])))
    n_copy += len(HARNESS_FILES) + 3

    desc = copy.deepcopy(src_data)
    desc.pop("importedFrom", None)
    for c in desc.get("configurations", []):
        c["imagePath"] = f"./out/{name}/{name}.elf"
        mplab_project.toolchain_properties(desc, c["name"])["compiler.optimization-level"] = opt_level
    res.project_file = mplab_project.save(proj, desc, name)

    with open(os.path.join(proj, "README.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(harness_readme(name, opt_level, motor["rows"], motor["name"], device))
    if board:
        with open(os.path.join(proj, "hardware.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(board, fh, indent=1)
    with open(os.path.join(proj, "parameters.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(generated=_dt.datetime.now().isoformat(timespec="seconds"), optimisation=opt_level, harness=True,
                       pwm_hz=pwm_hal.freq, control_hz=pwm_hal.ctrl_freq,
                       motors=[dict(name=motor["name"], macros=motor["macros"], rows=[list(r) for r in motor["rows"]])]),
                  fh, indent=1)
    with open(os.path.join(proj, ".gitignore"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(GITIGNORE)
    n_copy += 4
    added = mchp_license.fix([proj])
    if added:
        log(f"Microchip disclaimer added to {len(added)} source files")

    res.files, res.pruned, res.motors = n_copy, n_prune, 1
    res.notes += warnings
    built = mplab_project.files(proj, data=desc)
    missing = [f for f in ["mcf/mcf.c", "mcf/mcf_test.c", "mcf/mcf_traps.c", "main.c", linker_script] if f not in built]
    if missing:
        raise RuntimeError(f"{res.project_file}: the file set misses {', '.join(missing)}")
    _write_sbom(res, proj, log)
    log(f"project with test harness written: {proj}  ({res.files} files, {n_prune} unused sources left out)")
    return res


def build_project(proj: str, log: Callable[[str], None] = print, timeout: int = 900) -> Tuple[bool, str]:
    """production build of a generated project (or mb_float.X) without VS Code; returns (ok, output).
    The MDFU image out/<name>/<name>.bin is written as well (post build step, boot_image.py)."""
    return mplab_project.build(proj, log=log, timeout=timeout)
