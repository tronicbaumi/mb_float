"""
fw_export.py -- generate a standalone, size/speed optimised MPLAB X project (dsPIC33AK128MC106, MCLV-48V-300W)
for sensorless FOC with X2Cscope from the identified / tuned parameters.

What the generated project contains
  * the MCC generated drivers + motorBench HAL + the X2Cscope and motor-control libraries of the source project
    (only the files that are part of the build, no dead MCAF sources)
  * mcf/mcf.c, mcf.h  from ./fw_template : the production variant of the firmware (no test harness, estimator
    parameters as compile-time constants, polynomial sin/cos, X2Cscope kept)
  * mcf/mcf_config.h  = the source project's configuration with the identified parameters written in
  * nbproject         : configurations.xml (compiler optimisation raised, test harness file removed) + project.xml
    The makefiles are regenerated with MPLAB X's prjMakefilesGenerator when it is installed; MPLAB X does the same on open.

Nothing is changed in the source project.
"""
from __future__ import annotations

import datetime as _dt
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import fw_source

HERE = fw_source.HERE
TEMPLATE_DIR = os.path.join(HERE, "fw_template")
if getattr(sys, "frozen", False) and not os.path.isdir(TEMPLATE_DIR):
    TEMPLATE_DIR = os.path.join(getattr(sys, "_MEIPASS", HERE), "fw_template")     # bundled by build_exe.ps1
DEFAULT_SOURCE_PROJECT = os.path.normpath(os.path.join(HERE, "..", "mb_float.X"))


@dataclass
class ExportResult:
    project_dir: str
    hex_path: str
    files: int = 0
    pruned: int = 0
    makefiles_generated: bool = False
    notes: List[str] = field(default_factory=list)


# MCLV-48V-300W current sensing: shunt 3 mohm, amplifier gain 4990/200 = 24.95, bias 1.65 V, 3.3 V reference (see mcf_config.h)
I_FULLSCALE_A = 1.65 / (0.003 * (4990.0 / 200.0))          # 22.04 A: the amplifier output swings +-1.65 V around the bias
DEFAULT_OC_PEAK_A = 22.0


def hw_comparator_dac(amps: float) -> Tuple[int, int, int]:
    """Window comparator CMP3 (12 bit DAC, bias at mid scale): (DACDAT upper limit, DACLOW lower limit, DAC3DAT register word)."""
    counts_per_a = (0.003 * (4990.0 / 200.0)) / 3.3 * 4095.0
    hi = int(round(2047.5 + amps * counts_per_a))
    lo = int(round(2047.5 - amps * counts_per_a))
    hi, lo = min(hi, 4095), max(lo, 0)
    return hi, lo, (hi << 16) | lo


def _patch_comparator(cmp3_c: str, amps: float) -> str:
    hi, lo, word = hw_comparator_dac(amps)
    new_line = f"    DAC3DAT = 0x{word:07X}UL; //DACLOW {lo}; DACDAT {hi};  hardware overcurrent window +-{amps:.1f} A (set by the PI tuner export)"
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
    warn: List[str] = []
    pp = updates.get("MCF_POLE_PAIRS")
    if pp is not None and (abs(pp - round(pp)) > 1e-6 or pp < 1 or pp > 50):
        raise ValueError(f"pole pairs {pp} is not a plausible integer")
    ir = updates.get("MCF_I_RATED")
    if updates.get("MCF_FAULT_I_PEAK", 0.0) <= (ir or 0.0):
        raise ValueError("the overcurrent trip must be above the rated current")
    if ir is not None and ir >= 10.0:
        warn.append(f"rated current {ir:.1f} A is close to the fixed |idq| fault threshold MCF_FAULT_I_MAG (11 A) / "
                    f"MCF_FAULT_I_PEAK (15 A) in mcf_config.h - review the protection thresholds")
    for k in ("MCF_PLL_KFILT_ESDQ", "MCF_PLL_KFILT_VEL"):
        if k in updates and updates[k] * 5.0e-5 > 0.5:
            warn.append(f"{k} = {updates[k]:.0f} rad/s is above the stability limit of the 20 kHz filter; it is clamped in the firmware")
    return warn


def _referenced_items(conf_text: str) -> set:
    return set(re.findall(r"<itemPath>([^<]+)</itemPath>", conf_text))


def _edit_configurations(text: str, name: str, opt_level: str) -> str:
    # test harness / MCC project files of the source project are not part of the new project
    text = re.sub(r"[ \t]*<itemPath>mcf/mcf_test\.c</itemPath>\r?\n", "", text)
    text = re.sub(r"[ \t]*<itemPath>mcf/mcf_test\.h</itemPath>\r?\n", "", text)
    text = re.sub(r"[ \t]*<itemPath>mb_float\.mc3</itemPath>\r?\n", "", text)
    text = re.sub(r"[ \t]*<itemPath>mcc_generated_files/motorBench/test_harness(?:_timestamps)?\.h</itemPath>\r?\n", "", text)
    # header files of the application
    hdr = ('      <logicalFolder name="mcf" displayName="mcf" projectFiles="true">\n'
           '        <itemPath>mcf/mcf.h</itemPath>\n'
           '        <itemPath>mcf/mcf_config.h</itemPath>\n'
           '      </logicalFolder>\n')
    text, n = re.subn(r'(\r?\n    </logicalFolder>\r?\n    <logicalFolder name="ExternalFiles")', "\n" + hdr.rstrip("\n") + r"\1", text, count=1)
    if n != 1:
        raise RuntimeError("configurations.xml: header folder anchor not found")
    # optimisation
    text, n = re.subn(r'(<property key="optimization-level" value=")[^"]*(")', r"\g<1>%s\g<2>" % opt_level, text)
    if n != 1:
        raise RuntimeError("configurations.xml: optimization-level not found")
    return text.replace("mb_float", name)


def _config_header(src_cfg: str, updates: Dict[str, float], summary: Sequence[Tuple[str, str, str, str]]) -> str:
    fs = fw_source.FirmwareSource(src_cfg)
    changes = fs.plan(updates)
    body = fs.render(changes)
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    banner = ["/* ------------------------------------------------------------------------------------",
              f" * GENERATED by the PI tuner GUI ({stamp}) from identified / tuned motor parameters.",
              " * Values below were written into the configuration of the source project:"]
    for c in changes:
        banner.append(f" *   {c.name:<22} {c.new_expr}")
    banner.append(" * ------------------------------------------------------------------------------------ */")
    return "\n".join(banner) + "\n" + body


def readme_text(name: str, opt_level: str, updates: Dict[str, float], rows: Sequence[Tuple[str, str, str, str]]) -> str:
    lines = [f"# {name}.X - sensorless FOC, dsPIC33AK128MC106 / MCLV-48V-300W",
             "",
             f"Generated by the PI tuner GUI on {_dt.datetime.now():%Y-%m-%d %H:%M}.",
             "Floating-point (single precision, SI units) sensorless FOC with X2Cscope, **without** test harness.",
             "",
             "## Open, build, program",
             "",
             f"1. MPLAB X: *File > Open Project* -> `{name}.X`  (XC-DSC v4.00, DFP dsPIC33AK-MC_DFP 1.6.272; the makefiles are regenerated on open).",
             f"2. Build (optimisation level -O{opt_level}; if your XC-DSC licence does not allow it, the compiler falls back to the highest allowed level), program the board.",
             "3. Run: button 1 enables/stops, the potentiometer sets the speed and direction (centre = 0 rpm, below / above centre = reverse / forward). Or over X2Cscope set",
             "   `mcf.cmd.remote = 1`, `mcf.cmd.speedRefRpmRemote`, `mcf.cmd.runRemote = 1`; `mcf.cmd.clearFault = 1` acknowledges a fault.",
             "",
             "## Identified / tuned parameters in `mcf/mcf_config.h`",
             "",
             "| Parameter | Value | Unit | Macro |", "|---|---|---|---|"]
    for n, v, u, m in rows:
        lines.append(f"| {n} | {v} | {u} | `{m}` |")
    lines += ["",
              "## What is different from the harness firmware (`mb_float.X`)",
              "",
              "* no `mcf_test.*`, no perturbation / override / guard / timestamp code, no test states in the state machine",
              "* estimator parameters (Rs, L0, flux, filter poles) are **compile-time constants**: reciprocals and products are folded,",
              "  no divide in the ISR. Change them in `mcf_config.h` and rebuild. PI gains stay in RAM (`mcf.ctl.piD/piQ/piW.kp/ki`) and can be changed live.",
              "* sin/cos by a degree-11 polynomial instead of the libm calls (angles are always wrapped to +-pi, error < 2e-7)",
              "* cogging compensation (`mcf.cog`, table `MCF_COG_TABLE` in `mcf_config.h`, identified by the PI tuner): harmonic torque-current feedforward, 0 = off with `mcf.cog.gain`",
              "* X2Cscope is active (UART1, 115200 baud, `MCAF_DiagnosticsStepIsr` in the ADC ISR, `StepMain` in the main loop);",
              "  all state is in the global `mcf` structure (`mcf.meas`, `mcf.ctl`, `mcf.est`, `mcf.start`, `mcf.sys`)",
              "* unused MCAF sources are not part of the project",
              "",
              "## Safety",
              "",
              f"Overcurrent: phase-peak fault `MCF_FAULT_I_PEAK` = {updates.get('MCF_FAULT_I_PEAK', 0):.1f} A (software, every ISR) and the hardware window comparator CMP3 (-> PWM fault, "
              "`mcc_generated_files/cmp/src/cmp3.c`, `DAC3DAT`) are set to the same level; 22.04 A is the full scale of the MCLV-48V-300W current sensing.",
              "The other protection thresholds (`MCF_FAULT_I_MAG`, `MCF_VDC_*`, stall, overspeed) are those of the source project; review them for your motor and supply.",
              "First run with the shaft free, current-limited supply.",
              ""]
    return "\n".join(lines)


def find_prj_makefiles_generator() -> Optional[str]:
    found = sorted(glob.glob("C:/Program Files/Microchip/MPLABX/*/mplab_platform/bin/prjMakefilesGenerator.bat"))
    return found[-1] if found else None


def find_make() -> Optional[str]:
    found = sorted(glob.glob("C:/Program Files/Microchip/MPLABX/*/gnuBins/GnuWin32/bin/make.exe"))
    return found[-1] if found else None


def export_project(out_dir: str, name: str, updates: Dict[str, float], *, src_project: str = DEFAULT_SOURCE_PROJECT,
                   opt_level: str = "2", overwrite: bool = False, oc_peak_a: float = DEFAULT_OC_PEAK_A,
                   rows: Sequence[Tuple[str, str, str, str]] = (), log: Callable[[str], None] = print,
                   generate_makefiles: bool = True) -> ExportResult:
    if not valid_name(name):
        raise ValueError("project name: letters, digits and _ only, starting with a letter")
    if opt_level not in ("1", "2", "3", "s"):
        raise ValueError("optimisation level must be 1, 2, 3 or s")
    src_project = os.path.abspath(src_project)
    conf_src = os.path.join(src_project, "nbproject", "configurations.xml")
    cfg_src = os.path.join(src_project, "mcf", "mcf_config.h")
    for p in (conf_src, cfg_src, os.path.join(src_project, "mcf", "mcf_traps.c"),
              os.path.join(src_project, "mcc_generated_files")):
        if not os.path.exists(p):
            raise FileNotFoundError(f"source project incomplete, missing {p}")
    for t in ("mcf.c", "mcf.h", "main.c"):
        if not os.path.exists(os.path.join(TEMPLATE_DIR, t)):
            raise FileNotFoundError(f"firmware template missing: {os.path.join(TEMPLATE_DIR, t)}")

    if not (1.0 <= oc_peak_a <= I_FULLSCALE_A + 1e-9):
        raise ValueError(f"overcurrent trip {oc_peak_a} A must be 1 ... {I_FULLSCALE_A:.2f} A (full scale of the board's current sensing)")
    updates = dict(updates)
    updates["MCF_FAULT_I_PEAK"] = float(oc_peak_a)
    warnings = check_updates(updates)
    proj = os.path.abspath(os.path.join(out_dir, name + ".X"))
    if os.path.normcase(proj).startswith(os.path.normcase(src_project) + os.sep) or os.path.normcase(proj) == os.path.normcase(src_project):
        raise ValueError("the output must not be inside the source project")
    if os.path.isdir(proj) and os.listdir(proj) and not overwrite:
        raise FileExistsError(f"{proj} exists and is not empty")
    os.makedirs(proj, exist_ok=True)

    with open(conf_src, encoding="utf-8") as fh:
        conf_text = fh.read()
    items = _referenced_items(conf_text)
    res = ExportResult(project_dir=proj, hex_path=os.path.join(proj, "dist", "default", "production", f"{name}.X.production.hex"))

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
    for root_file in ("Makefile",):
        shutil.copy2(os.path.join(src_project, root_file), os.path.join(proj, root_file))
        n_copy += 1

    # hardware overcurrent window (comparator CMP3 -> PWM fault) to the same level as the software phase-peak fault
    cmp3 = os.path.join(proj, "mcc_generated_files", "cmp", "src", "cmp3.c")
    with open(cmp3, encoding="utf-8", errors="surrogateescape", newline="") as fh:
        ctext = fh.read()
    with open(cmp3, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        fh.write(_patch_comparator(ctext, oc_peak_a))

    # 2. application
    os.makedirs(os.path.join(proj, "mcf"), exist_ok=True)
    for t, dst in (("mcf.c", "mcf/mcf.c"), ("mcf.h", "mcf/mcf.h"), ("main.c", "main.c")):
        shutil.copyfile(os.path.join(TEMPLATE_DIR, t), os.path.join(proj, dst))
    shutil.copyfile(os.path.join(src_project, "mcf", "mcf_traps.c"), os.path.join(proj, "mcf", "mcf_traps.c"))
    with open(os.path.join(proj, "mcf", "mcf_config.h"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_config_header(cfg_src, updates, rows))
    n_copy += 4

    # 3. MPLAB X project description
    os.makedirs(os.path.join(proj, "nbproject"), exist_ok=True)
    with open(os.path.join(proj, "nbproject", "configurations.xml"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_edit_configurations(conf_text, name, opt_level))
    with open(os.path.join(src_project, "nbproject", "project.xml"), encoding="utf-8") as fh:
        px = fh.read()
    px = px.replace("<name>mb_float</name>", f"<name>{name}</name>")
    px = re.sub(r"<creation-uuid>[^<]*</creation-uuid>", f"<creation-uuid>{uuid.uuid4()}</creation-uuid>", px)
    with open(os.path.join(proj, "nbproject", "project.xml"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(px)
    n_copy += 2

    # 4. documentation + machine readable parameter list
    with open(os.path.join(proj, "README.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(readme_text(name, opt_level, updates, rows))
    with open(os.path.join(proj, "parameters.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(generated=_dt.datetime.now().isoformat(timespec="seconds"), optimisation=opt_level,
                       macros=updates), fh, indent=1)
    with open(os.path.join(proj, ".gitignore"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("build/\ndist/\ndebug/\n.generated_files/\nnbproject/private/\nnbproject/Makefile-*.mk\nnbproject/Makefile-*.properties\n*.log\n")
    n_copy += 3

    res.files, res.pruned = n_copy, n_prune
    res.notes += warnings

    # 5. makefiles
    gen = find_prj_makefiles_generator() if generate_makefiles else None
    if gen:
        r = subprocess.run(["cmd", "/c", gen, f"{proj}@default"], capture_output=True, text=True, timeout=180)
        res.makefiles_generated = (r.returncode == 0) and os.path.exists(os.path.join(proj, "nbproject", "Makefile-default.mk"))
        if not res.makefiles_generated:
            res.notes.append("prjMakefilesGenerator failed (MPLAB X creates the makefiles when the project is opened): "
                             + (r.stdout + r.stderr).strip()[-300:])
    else:
        res.notes.append("MPLAB X not found: the makefiles are created when the project is opened in MPLAB X")
    log(f"project written: {proj}  ({n_copy} files, {n_prune} unused sources left out)")
    return res


def build_project(proj: str, log: Callable[[str], None] = print, timeout: int = 900) -> Tuple[bool, str]:
    """make the generated project; returns (ok, output)."""
    make = find_make()
    if not make or not os.path.exists(os.path.join(proj, "nbproject", "Makefile-default.mk")):
        return False, "make.exe (MPLAB X) or nbproject/Makefile-default.mk not found - open the project in MPLAB X once"
    r = subprocess.run([make, "-f", "Makefile", "CONF=default", "-j8"], cwd=proj, capture_output=True, text=True, timeout=timeout)
    return r.returncode == 0, r.stdout + r.stderr
