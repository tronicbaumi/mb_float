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
import mplab_project

HERE = fw_source.HERE
TEMPLATE_DIR = os.path.join(HERE, "fw_template")
if getattr(sys, "frozen", False) and not os.path.isdir(TEMPLATE_DIR):
    TEMPLATE_DIR = os.path.join(getattr(sys, "_MEIPASS", HERE), "fw_template")     # bundled by build_exe.ps1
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


def _patch_comparator(cmp3_c: str, amps: float, i_fullscale: float = I_FULLSCALE_A) -> str:
    hi, lo, word = hw_comparator_dac(amps, i_fullscale)
    new_line = f"    DAC3DAT = 0x{word:07X}UL; //DACLOW {lo}; DACDAT {hi};  hardware overcurrent window +-{amps:.1f} A (set by the MC tuner export)"
    pattern = re.compile(r"^[ \t]*DAC3DAT = 0x[0-9A-Fa-f]+UL;[^\r\n]*", re.M)
    text, n = pattern.subn(lambda _m: new_line, cmp3_c, count=1)
    if n != 1:
        raise RuntimeError("cmp3.c: DAC3DAT line not found")
    return text


def valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}", name))


def check_updates(updates: Dict[str, float]) -> List[str]:
    """Plausibility check of the values that are written into the new firmware; returns the warnings, raises on nonsense."""
    tab = updates.get("MCF_COG_TABLE")
    if tab is not None and not (len(tab) == 24 and all(math.isfinite(v) and abs(v) <= 2.0 for v in tab)):
        raise ValueError("MCF_COG_TABLE needs 24 finite values (a1, b1 ... a12, b12), each within +-2 A")
    bad = [k for k, v in updates.items() if k != "MCF_COG_TABLE" and not (isinstance(v, (int, float)) and math.isfinite(v))]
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
    if updates.get("MCF_FW_ENABLE", 0.0) > 0.5:
        warn += check_fw(updates)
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
    for k in ("MCF_PLL_KFILT_ESDQ", "MCF_PLL_KFILT_VEL"):
        if k in updates and updates[k] * 5.0e-5 > 0.5:
            warn.append(f"{k} = {updates[k]:.0f} rad/s is above the stability limit of the 20 kHz filter; it is clamped in the firmware")
    return warn


def project_description(src: dict, name: str, opt_level: str, n_motors: int = 1) -> dict:
    """the .mplab.json of a generated project from the source project's: the application files of the multi-motor
    structure instead of mb_float's mcf/ (no test harness), the optimisation level, the image out/<name>/<name>.elf"""
    d = copy.deepcopy(src)
    d.pop("importedFrom", None)
    for c in d.get("configurations", []):
        c["imagePath"] = f"./out/{name}/{name}.elf"
        mplab_project.toolchain_properties(d, c["name"])["compiler.optimization-level"] = opt_level
    srcs, hdrs = project_sources(n_motors)
    fs = mplab_project.file_set(d)
    keep = [f for f in fs.get("files", []) if not (isinstance(f, str) and (f.startswith("mcf/") or f == "Makefile"
                                                                            or "test_harness" in f or f.endswith(".mc3")))]
    fs["files"] = keep + srcs + hdrs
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


def readme_text(name: str, opt_level: str, updates: Dict[str, float], rows: Sequence[Tuple[str, str, str, str]],
                motors: Optional[Sequence[dict]] = None, device: str = "dsPIC33AK128MC106",
                linker_script: str = "p33AK128MC106.gld", i_fullscale: float = I_FULLSCALE_A) -> str:
    motors = list(motors) if motors else [dict(name="motor 1", macros=updates, rows=list(rows))]
    n = len(motors)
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
             f"   writes the update image `out/{name}/{name}.bin` (post build step `mdfu/postBuild`; debug builds skip it). Load it into the board with the MC tuner GUI (menu *Settings > Boot loader*) or",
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
             "| first installation | program the unified hex (boot loader + this application) once with a programmer: GUI menu *Settings > Boot loader* or `python boot_image.py` + ipecmd (`MC_tuner/README.md`) |",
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
             "## Motors in this project",
             ""]
    for k, mo in enumerate(motors, start=1):
        mac = mo["macros"]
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
              "",
              "## Safety",
              "",
              f"Overcurrent of motor 1: phase-peak fault `MCF_FAULT_I_PEAK` = {updates.get('MCF_FAULT_I_PEAK', 0):.1f} A (software, every ISR) and the hardware window comparator CMP3 (-> PWM fault, "
              f"`mcc_generated_files/cmp/src/cmp3.c`, `DAC3DAT`) are set to the same level; {i_fullscale:.2f} A is the full scale of the board's current sensing.",
              "The other protection thresholds (`MCF_FAULT_I_MAG`, `MCF_VDC_*`, stall, overspeed) are those of the source project; review them for your motor and supply.",
              "Every further motor needs its own hardware overcurrent protection (comparator -> fault input of its PWM generators).",
              "First run with the shaft free, current-limited supply.",
              ""]
    return "\n".join(lines)


# ignore file of a generated project: outputs of VS Code (CMake) and of build_project()
GITIGNORE = "_build/\nout/\ncmake/**/.generated/\ncmake/**/CMake*\n*.log\n"


TEMPLATE_STATIC = ("mcf_types.h", "mcf_hw.h", "mcf_motor_cfg.h", "mcf_motor.h", "mcf_motor.c", "mcf_hw_m1.c",
                   "mcf_app.h", "mcf_app.c")
TEMPLATE_GENERATED = ("mcf_cfg_mK.c.in", "mcf_hw_mK.c.in", "mcf_app_config.h.in")
MAX_MOTORS = 4


def project_sources(n_motors: int) -> Tuple[List[str], List[str]]:
    """(source files, header files) of the application in a project with n_motors motors (paths below the project)"""
    src = ["mcf/mcf_motor.c", "mcf/mcf_app.c", "mcf/mcf_hw_m1.c"] + [f"mcf/mcf_cfg_m{k}.c" for k in range(1, n_motors + 1)]
    src += [f"mcf/mcf_hw_m{k}.c" for k in range(2, n_motors + 1)] + ["mcf/mcf_traps.c"]
    hdr = ["mcf/mcf_types.h", "mcf/mcf_hw.h", "mcf/mcf_motor_cfg.h", "mcf/mcf_motor.h", "mcf/mcf_app.h", "mcf/mcf_app_config.h"]
    hdr += [f"mcf/mcf_config_m{k}.h" for k in range(1, n_motors + 1)]
    return src, hdr


def _fill(template: str, **kw) -> str:
    for k, v in kw.items():
        template = template.replace(f"@{k}@", str(v))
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


def export_project(out_dir: str, name: str, updates: Dict[str, float], *, src_project: str = DEFAULT_SOURCE_PROJECT,
                   opt_level: str = "2", overwrite: bool = False, oc_peak_a: float = DEFAULT_OC_PEAK_A,
                   rows: Sequence[Tuple[str, str, str, str]] = (), log: Callable[[str], None] = print,
                   more_motors: Sequence[dict] = (),
                   motor1_name: str = "motor 1", i_fullscale: Optional[float] = None) -> ExportResult:
    """more_motors: parameter sets of motors 2 ... (each {"name", "macros", "rows"}); up to 4 motors in total.
    Motor 1 is bound to the board, the others get skeleton hardware bindings.
    The device files, the linker script and the board values come from the source project (rewritten for the selected
    hardware by hardware.py); i_fullscale: current full scale of the board (default: the source project's hardware.json,
    else the MCLV-48V-300W 22.04 A)."""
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
    src_data = mplab_project.load(src_project)
    device = mplab_project.device(src_project) or "dsPIC33AK128MC106"
    linker_script = mplab_project.linker_script(src_project, data=src_data) or "p33AK128MC106.gld"
    if not (1.0 <= oc_peak_a <= i_fullscale + 1e-9):
        raise ValueError(f"overcurrent trip {oc_peak_a} A must be 1 ... {i_fullscale:.2f} A (full scale of the board's current sensing)")
    updates = dict(updates)
    updates["MCF_FAULT_I_PEAK"] = float(oc_peak_a)
    warnings = check_updates(updates)
    motors = [dict(name=motor1_name, macros=updates, rows=list(rows))]
    for k, mo in enumerate(more_motors, start=2):
        mac = dict(mo["macros"])
        mac.setdefault("MCF_FAULT_I_PEAK", float(oc_peak_a))
        warnings += [f"motor {k}: {w}" for w in check_updates(mac)]
        motors.append(dict(name=mo.get("name") or f"motor {k}", macros=mac, rows=list(mo.get("rows") or [])))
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

    # hardware overcurrent window (comparator CMP3 -> PWM fault) to the same level as the software phase-peak fault
    cmp3 = os.path.join(proj, "mcc_generated_files", "cmp", "src", "cmp3.c")
    with open(cmp3, encoding="utf-8", errors="surrogateescape", newline="") as fh:
        ctext = fh.read()
    with open(cmp3, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        fh.write(_patch_comparator(ctext, oc_peak_a, i_fullscale))

    # 2. application: motor-independent code, one configuration + binding per motor, system level
    os.makedirs(os.path.join(proj, "mcf"), exist_ok=True)
    for stale in ("mcf.c", "mcf.h", "mcf_config.h"):                     # single-motor layout of earlier exports
        if os.path.exists(os.path.join(proj, "mcf", stale)):
            os.remove(os.path.join(proj, "mcf", stale))
    for k in range(n_motors + 1, MAX_MOTORS + 1):                          # fewer motors than in an earlier export
        for stale in (f"mcf_config_m{k}.h", f"mcf_cfg_m{k}.c", f"mcf_hw_m{k}.c"):
            if os.path.exists(os.path.join(proj, "mcf", stale)):
                os.remove(os.path.join(proj, "mcf", stale))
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
    src_cfg = fw_source.FirmwareSource(cfg_src)
    pod = src_cfg.value("MCF_POWER_ON_DELAY_MS")
    hfi_build = int(any(mo["macros"].get("MCF_HFI_ENABLE", 0.0) > 0.5 for mo in motors))
    hall_build = int(any(mo["macros"].get("MCF_HALL_ENABLE", 0.0) > 0.5 for mo in motors))
    qei_build = int(any(mo["macros"].get("MCF_QEI_ENABLE", 0.0) > 0.5 for mo in motors))
    fw_build = int(any(mo["macros"].get("MCF_FW_ENABLE", 0.0) > 0.5 for mo in motors))
    write("mcf/mcf_app_config.h", _fill(tpl("mcf_app_config.h.in"), N=n_motors, POWER_ON_DELAY_MS=int(pod if pod else 50),
                                        HFI_BUILD=hfi_build, HALL_BUILD=hall_build, QEI_BUILD=qei_build, FW_BUILD=fw_build))
    for k, mo in enumerate(motors, start=1):
        write(f"mcf/mcf_config_m{k}.h", _config_header(cfg_src, mo["macros"], mo["rows"], motor=k, motor_name=mo["name"]))
        write(f"mcf/mcf_cfg_m{k}.c", _fill(tpl("mcf_cfg_mK.c.in"), K=k, IDX=k - 1))
        n_copy += 2
        if k >= 2:
            write(f"mcf/mcf_hw_m{k}.c", _fill(tpl("mcf_hw_mK.c.in"), K=k, IDX=k - 1))
            n_copy += 1
    n_copy += 1

    # 3. MPLAB VS Code project description
    desc = project_description(src_data, name, opt_level, n_motors)
    res.project_file = mplab_project.save(proj, desc, name)
    n_copy += 1

    # 4. documentation + machine readable parameter list
    with open(os.path.join(proj, "README.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(readme_text(name, opt_level, updates, rows, motors, device=device, linker_script=linker_script,
                             i_fullscale=i_fullscale))
    if board:                                                            # the hardware the project is built for
        with open(os.path.join(proj, "hardware.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(board, fh, indent=1)
    with open(os.path.join(proj, "parameters.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(generated=_dt.datetime.now().isoformat(timespec="seconds"), optimisation=opt_level,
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
    log(f"project written: {proj}  ({n_copy} files, {n_prune} unused sources left out)")
    return res


def build_project(proj: str, log: Callable[[str], None] = print, timeout: int = 900) -> Tuple[bool, str]:
    """production build of a generated project (or mb_float.X) without VS Code; returns (ok, output).
    The MDFU image out/<name>/<name>.bin is written as well (post build step, boot_image.py)."""
    return mplab_project.build(proj, log=log, timeout=timeout)
