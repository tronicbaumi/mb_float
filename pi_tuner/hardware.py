"""
hardware.py -- hardware (board) files and the device builds of the firmware projects

A hardware file is a motorBench(R) custom board file (YAML, schema of motorBench 2.55): characteristics (device, voltage /
current full scale and ratings, PWM limits) and peripherals (ADC channels, PWM generators, comparator, pins).  The files of
the supported boards are in ../hardware/boards; custom files exported from motorBench can be added in the GUI.

The firmware is built for one device and one DIM pin mapping at a time.  apply_board() rewrites a project for a board:
  * device-specific files from ../hardware/devices/<device>/<mb_float|bootloader>/ (MCC drivers, pins, clock, config bits,
    linker script) are copied into the project, configurations.xml gets the device and the linker script
  * mb_float.X: the board values (MCF_BOARD_I_FULLSCALE, MCF_BOARD_V_FULLSCALE, MCF_BOARD_I_SIGN in mcf/mcf_config.h) and
    the dead time (HAL_PARAM_DEADTIME_COUNTS in hal_params.h)
  * hardware.json in the project root records the board (file, id, device)
  * the makefiles are regenerated (MPLAB X prjMakefilesGenerator)
A custom file may change the scaling and the limits only: its device must be supported and its pins / ADC channels must be
the ones of that device's DIM on the MCLV-48V-300W (check_board).  The generated projects (fw_export) copy the device files
from mb_float.X, so they follow the hardware of the self-commissioning project.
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
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import yaml

# folder of this script, or of the executable when frozen with PyInstaller (keep the .exe inside pi_tuner/)
HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
REPO = os.path.normpath(os.path.join(HERE, ".."))
HW_DIR = os.path.join(REPO, "hardware")
BOARDS_DIR = os.path.join(HW_DIR, "boards")
DEVICES_DIR = os.path.join(HW_DIR, "devices")
MB_FLOAT = os.path.join(REPO, "mb_float.X")
BOOTLOADER = os.path.join(REPO, "bootloader.X")
DEFAULT_BOARD = "mclv-48v-300w_dspic33ak128mc106.yaml"
PWM_FREQUENCY_HZ = 20000.0              # current loop / PWM of mb_float (fixed in the firmware)
PWM_COUNT_S = 5.0e-9                    # HAL_PARAM_DEADTIME_COUNTS unit
MARKER = "hardware.json"


class BoardError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------------------- devices
def devices() -> Dict[str, dict]:
    """supported devices: name (e.g. dsPIC33AK512MC510) -> device.json + 'dir'"""
    out = {}
    for d in sorted(glob.glob(os.path.join(DEVICES_DIR, "*", "device.json"))):
        with open(d, encoding="utf-8") as fh:
            info = json.load(fh)
        info["dir"] = os.path.dirname(d)
        out[info["device"]] = info
    return out


def device_info(device: str) -> dict:
    devs = devices()
    for k, v in devs.items():
        if k.lower() == (device or "").lower():
            return v
    raise BoardError(f"device {device} is not supported (supported: {', '.join(devs)})")


def project_device(proj: str) -> Optional[str]:
    """target device of an MPLAB X project (nbproject/configurations.xml)"""
    try:
        with open(os.path.join(proj, "nbproject", "configurations.xml"), encoding="utf-8") as fh:
            m = re.search(r"<targetDevice>([^<]+)</targetDevice>", fh.read())
        return m.group(1).strip() if m else None
    except OSError:
        return None


def project_linker_script(proj: str) -> Optional[str]:
    try:
        with open(os.path.join(proj, "nbproject", "configurations.xml"), encoding="utf-8") as fh:
            m = re.search(r"<itemPath>([^<]+\.gld)</itemPath>", fh.read())
        return m.group(1).strip() if m else None
    except OSError:
        return None


def project_board(proj: str) -> dict:
    """hardware.json of a project ({} when the project was never rewritten for a board); board_file as absolute path"""
    try:
        with open(os.path.join(proj, MARKER), encoding="utf-8") as fh:
            mk = json.load(fh)
    except (OSError, ValueError):
        return {}
    if mk.get("board_file") and not os.path.isabs(mk["board_file"]):
        mk["board_file"] = os.path.normpath(os.path.join(REPO, mk["board_file"]))
    return mk


# ---------------------------------------------------------------------------------------------------------- board files
@dataclass
class Board:
    path: str
    data: dict
    id: str = ""
    name: str = ""
    description: str = ""
    device: str = ""
    i_fullscale: float = float("nan")          # A, phase current at +-full scale
    i_continuous: float = float("nan")         # A, maximum continuous (as written in the file)
    i_peak: float = float("nan")               # A
    v_fullscale: float = float("nan")          # V, DC link at ADC full scale
    vdc_min: float = float("nan")
    vdc_max: float = float("nan")
    vdc_default: float = float("nan")
    pwm_freq: Tuple[float, float, float] = (float("nan"),) * 3      # min, max, default [Hz]
    dead_time: Tuple[float, float, float] = (float("nan"),) * 3     # min, max, default [s]
    duty: Tuple[float, float] = (float("nan"),) * 2
    current_inverted: Optional[bool] = None
    schema_errors: List[str] = field(default_factory=list)

    @property
    def builtin(self) -> bool:
        return os.path.normcase(os.path.dirname(os.path.abspath(self.path))) == os.path.normcase(BOARDS_DIR)

    @property
    def label(self) -> str:
        return f"{self.name}" + ("" if self.builtin else "  (custom)")

    def rows(self) -> List[Tuple[str, str]]:
        f = lambda v, u, d=2: "-" if not math.isfinite(v) else f"{v:.{d}f} {u}"      # noqa: E731
        return [("Board", self.name), ("Device", self.device),
                ("DC link", f"{f(self.vdc_min, 'V', 0)} ... {f(self.vdc_max, 'V', 0)} (default {f(self.vdc_default, 'V', 0)})"),
                ("Current full scale", f(self.i_fullscale, "A")), ("Voltage full scale", f(self.v_fullscale, "V", 1)),
                ("Current rating", f"{f(self.i_continuous, 'A', 1)} continuous, {f(self.i_peak, 'A', 1)} peak"),
                ("Dead time", f(self.dead_time[2] * 1e9, "ns", 0)), ("PWM", f(self.pwm_freq[2] / 1e3, "kHz", 1)),
                ("File", self.path)]


def _get(d: dict, path: str, default=None):
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def load_board(path: str) -> Board:
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except OSError as exc:
        raise BoardError(f"{path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise BoardError(f"{os.path.basename(path)}: not a valid YAML file ({exc})") from exc
    if not isinstance(data, dict) or "characteristics" not in data or "peripherals" not in data:
        raise BoardError(f"{os.path.basename(path)}: not a motorBench board file (identification / characteristics / "
                         "peripherals missing)")
    b = Board(path=os.path.abspath(path), data=data)
    b.id = str(_get(data, "identification.id", "") or os.path.splitext(os.path.basename(path))[0])
    b.name = str(_get(data, "identification.displayName", "") or b.id)
    b.description = str(_get(data, "identification.description", "") or "")
    b.device = str(_get(data, "characteristics.device", "") or "")
    b.i_fullscale = _num(_get(data, "characteristics.current.phase.fullscale"))
    b.i_continuous = _num(_get(data, "characteristics.current.phase.maximum.continuous"))
    b.i_peak = _num(_get(data, "characteristics.current.phase.maximum.peak"))
    b.v_fullscale = _num(_get(data, "characteristics.voltage.dcLink.fullscale"))
    b.vdc_min = _num(_get(data, "characteristics.voltage.dcLink.minimum"))
    b.vdc_max = _num(_get(data, "characteristics.voltage.dcLink.maximum"))
    b.vdc_default = _num(_get(data, "characteristics.voltage.dcLink.default"))
    b.pwm_freq = tuple(_num(_get(data, f"characteristics.pwm.frequency.{k}")) for k in ("minimum", "maximum", "default"))
    b.dead_time = tuple(_num(_get(data, f"characteristics.pwm.deadTime.{k}")) for k in ("minimum", "maximum", "default"))
    b.duty = tuple(_num(_get(data, f"characteristics.pwm.dutyCycle.{k}")) for k in ("minimum", "maximum"))
    inv = {k: _get(data, f"peripherals.adc.current.{k}.inverted") for k in ("a", "b", "c")}
    vals = {v for v in inv.values() if v is not None}
    b.current_inverted = vals.pop() if len(vals) == 1 else None
    b.schema_errors = validate_schema(data)
    return b


def builtin_board_paths() -> List[str]:
    return sorted(glob.glob(os.path.join(BOARDS_DIR, "*.yaml")) + glob.glob(os.path.join(BOARDS_DIR, "*.yml")))


# ---------------------------------------------------------------------------------------------------------- schema
_SCHEMA_CACHE: Dict[str, Optional[dict]] = {}


def motorbench_schema() -> Optional[dict]:
    """the custom board schema of the installed motorBench (MCC library), None when motorBench is not installed"""
    if "s" not in _SCHEMA_CACHE:
        schema = None
        for jar in sorted(glob.glob(os.path.expanduser("~/.mcc/libraries/motorbench-*/motorbench-*.jar")), reverse=True):
            try:
                with zipfile.ZipFile(jar) as z:
                    schema = yaml.safe_load(z.read("com/microchip/configData/yamlConfigHandlers/schema.yaml"))
                break
            except (OSError, KeyError, zipfile.BadZipFile, yaml.YAMLError):
                continue
        _SCHEMA_CACHE["s"] = schema
    return _SCHEMA_CACHE["s"]


def validate_schema(data: dict) -> List[str]:
    """errors against the motorBench schema (JSON schema subset: type, required, properties, additionalProperties,
    pattern, enum, minimum / maximum, items, $ref); without motorBench only the required top-level parts are checked"""
    schema = motorbench_schema()
    if schema is None:
        errs = [f"'{k}' missing" for k in ("identification", "characteristics", "peripherals") if k not in data]
        errs += [f"characteristics.{k} missing" for k in ("device", "voltage", "current", "pwm")
                 if k not in (data.get("characteristics") or {})]
        return errs
    errors: List[str] = []

    def resolve(s):
        while isinstance(s, dict) and "$ref" in s:
            node = schema
            for part in s["$ref"].lstrip("#/").split("/"):
                node = node[part]
            s = {**node, **{k: v for k, v in s.items() if k != "$ref"}}
        return s

    def check(v, s, where):
        s = resolve(s)
        t = s.get("type")
        types = {"object": dict, "string": str, "array": list, "boolean": bool}
        if t == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errors.append(f"{where}: number expected")
                return
        elif t == "integer":
            if isinstance(v, bool) or not isinstance(v, int):
                errors.append(f"{where}: integer expected")
                return
        elif t in types and not isinstance(v, types[t]):
            errors.append(f"{where}: {t} expected")
            return
        if "enum" in s and v not in s["enum"]:
            errors.append(f"{where}: one of {', '.join(map(str, s['enum']))} expected")
        if "pattern" in s and isinstance(v, str) and not re.search(s["pattern"], v):
            errors.append(f"{where}: '{v}' does not match {s['pattern']}")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in s and v < s["minimum"]:
                errors.append(f"{where}: below {s['minimum']}")
            if "maximum" in s and v > s["maximum"]:
                errors.append(f"{where}: above {s['maximum']}")
        if isinstance(v, dict):
            props = s.get("properties", {})
            for r in s.get("required", []):
                if r not in v:
                    errors.append(f"{where}.{r}: missing")
            for k, sub in v.items():
                if k in props:
                    check(sub, props[k], f"{where}.{k}")
                else:
                    ap = s.get("additionalProperties", True)
                    if ap is False:
                        errors.append(f"{where}.{k}: not allowed here")
                    elif isinstance(ap, dict):
                        check(sub, ap, f"{where}.{k}")
        if isinstance(v, list) and "items" in s:
            for i, sub in enumerate(v):
                check(sub, s["items"], f"{where}[{i}]")

    check(data, schema, "board")
    return [e.replace("board.", "", 1) for e in errors]


# ---------------------------------------------------------------------------------------------------------- check
_MAPPING_KEYS = ["peripherals.adc.current.a.channel", "peripherals.adc.current.b.channel", "peripherals.adc.current.c.channel",
                 "peripherals.adc.current.dcLink.channel", "peripherals.adc.voltage.dcLink.channel",
                 "peripherals.adc.voltage.a.channel", "peripherals.adc.voltage.b.channel", "peripherals.adc.voltage.c.channel",
                 "peripherals.adc.other.potentiometer.channel", "peripherals.adc.other.bridgeTemperature.channel",
                 "peripherals.pwm.generators.a", "peripherals.pwm.generators.b", "peripherals.pwm.generators.c",
                 "peripherals.pwm.polarity.upper", "peripherals.pwm.polarity.lower", "peripherals.comparator.source",
                 "peripherals.gpio.MCAF_LED1.pin", "peripherals.gpio.MCAF_LED2.pin", "peripherals.gpio.MCAF_BUTTON1.pin",
                 "peripherals.gpio.MCAF_BUTTON2.pin", "peripherals.qei.pins.A", "peripherals.qei.pins.B",
                 "peripherals.qei.pins.Z", "peripherals.uart.pins.RX", "peripherals.uart.pins.TX"]


def reference_board(device: str) -> Board:
    return load_board(os.path.join(BOARDS_DIR, device_info(device)["reference_board"]))


def check_board(b: Board) -> Tuple[List[str], List[str]]:
    """(errors, warnings) of a board for the firmware: errors refuse the build / apply"""
    # unknown entries are tolerated (motorBench's own example file has some): warnings only
    errors = [f"schema: {e}" for e in b.schema_errors if not e.endswith("not allowed here")]
    warnings: List[str] = [f"schema: {e.replace('not allowed here', 'unknown entry (ignored)')}"
                           for e in b.schema_errors if e.endswith("not allowed here")]
    try:
        dev = device_info(b.device)
    except BoardError as exc:
        return errors + [str(exc)], warnings
    ref = reference_board(dev["device"])
    diff = []
    for k in _MAPPING_KEYS:
        mine, theirs = _get(b.data, k), _get(ref.data, k)
        if mine is not None and str(mine).upper() != str(theirs).upper():
            diff.append(f"{k.replace('peripherals.', '')} = {mine} (firmware: {theirs})")
    if diff:
        errors.append(f"pins / channels differ from the {dev['device']} DIM mapping the firmware is built for (only "
                      "scaling and limits can be changed): " + "; ".join(diff))
    for name, v in (("current full scale", b.i_fullscale), ("DC-link voltage full scale", b.v_fullscale)):
        if not (math.isfinite(v) and v > 0):
            errors.append(f"{name} missing or not positive")
    if b.current_inverted is None:
        errors.append("the current channels a / b / c must have the same polarity (inverted)")
    lo, hi, dt = b.dead_time
    if not (math.isfinite(dt) and dt > 0):
        errors.append("dead time default missing")
    elif math.isfinite(lo) and math.isfinite(hi) and not (lo <= dt <= hi):
        errors.append(f"dead time default {dt * 1e9:.0f} ns outside {lo * 1e9:.0f} ... {hi * 1e9:.0f} ns")
    elif not (100e-9 <= dt <= 5e-6):
        errors.append(f"dead time {dt * 1e9:.0f} ns implausible (100 ns ... 5 us)")
    f_lo, f_hi, f_def = b.pwm_freq
    if math.isfinite(f_def) and abs(f_def - PWM_FREQUENCY_HZ) > 1.0:
        if math.isfinite(f_lo) and math.isfinite(f_hi) and f_lo <= PWM_FREQUENCY_HZ <= f_hi:
            warnings.append(f"PWM default {f_def / 1e3:.1f} kHz: mb_float runs at {PWM_FREQUENCY_HZ / 1e3:.0f} kHz (within the board range)")
        else:
            errors.append(f"PWM {PWM_FREQUENCY_HZ / 1e3:.0f} kHz of mb_float is outside the board range "
                          f"{f_lo / 1e3:.1f} ... {f_hi / 1e3:.1f} kHz")
    d_lo, d_hi = b.duty
    if math.isfinite(d_lo) and math.isfinite(d_hi) and (abs(d_lo - 0.0258) > 0.002 or abs(d_hi - 0.9332) > 0.002):
        warnings.append(f"duty cycle limits {d_lo:.3f} ... {d_hi:.3f} are not applied (mb_float: 0.026 ... 0.933)")
    if math.isfinite(b.i_peak) and math.isfinite(b.i_fullscale) and b.i_peak > b.i_fullscale + 1e-6:
        warnings.append(f"peak current {b.i_peak:.1f} A above the current full scale {b.i_fullscale:.2f} A: the "
                        "overcurrent trip is limited to the full scale")
    if not (math.isfinite(b.vdc_max) and b.vdc_max > 0):
        warnings.append("DC-link maximum missing")
    elif math.isfinite(b.v_fullscale) and b.vdc_max > 0.95 * b.v_fullscale:
        warnings.append(f"DC-link maximum {b.vdc_max:.0f} V close to the voltage full scale {b.v_fullscale:.1f} V")
    return errors, warnings


# ---------------------------------------------------------------------------------------------------------- apply
def _read(p):
    with open(p, encoding="latin-1", newline="") as fh:
        return fh.read()


def _write(p, s):
    with open(p, "w", encoding="latin-1", newline="") as fh:
        fh.write(s)


def _set_define(text: str, name: str, value: str) -> Tuple[str, bool]:
    """replace the value of a '#define NAME value  /* comment */' line"""
    pat = re.compile(rf"^(?P<h>[ \t]*#define[ \t]+{name}[ \t]+)(?P<v>[^\s/]+)(?P<t>[^\r\n]*)(?=\r?$)", re.M)
    m = pat.search(text)
    if not m:
        raise BoardError(f"#define {name} not found")
    if m.group("v") == value:
        return text, False
    old_len = len(m.group("v"))
    tail = m.group("t")
    if tail.strip() and len(value) != old_len:                   # keep the comment column
        pad = len(tail) - len(tail.lstrip())
        tail = " " * max(pad + old_len - len(value), 1) + tail.lstrip()
    return text[:m.start()] + m.group("h") + value + tail + text[m.end():], True


def _c_float(v: float) -> str:
    s = f"{v:.7g}"
    if "." not in s and "e" not in s:
        s += ".0"
    return s + "f"


def board_macros(b: Board) -> Dict[str, str]:
    return {"MCF_BOARD_I_FULLSCALE": _c_float(b.i_fullscale), "MCF_BOARD_V_FULLSCALE": _c_float(b.v_fullscale),
            "MCF_BOARD_I_SIGN": "-1.0f" if b.current_inverted else "1.0f"}


def deadtime_counts(b: Board) -> int:
    return int(round(b.dead_time[2] / PWM_COUNT_S))


def regenerate_makefiles(proj: str, log: Callable[[str], None] = print) -> bool:
    gen = sorted(glob.glob("C:/Program Files/Microchip/MPLABX/*/mplab_platform/bin/prjMakefilesGenerator.bat"))
    if not gen:
        log("MPLAB X not found: the makefiles are regenerated when the project is opened in MPLAB X")
        return False
    r = subprocess.run(["cmd", "/c", gen[-1], f"{proj}@default"], capture_output=True, text=True, timeout=240)
    ok = r.returncode == 0 and os.path.exists(os.path.join(proj, "nbproject", "Makefile-default.mk"))
    if ok:          # empty make stamps of the build flags (otherwise make wants to rebuild them and fails on a fresh tree)
        mk = _read(os.path.join(proj, "nbproject", "Makefile-default.mk"))
        for stamp in set(re.findall(r"\.generated_files/flags/default/[0-9a-f]+", mk)):
            p = os.path.join(proj, *stamp.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if not os.path.exists(p):
                open(p, "w").close()
    else:
        log("prjMakefilesGenerator failed: " + (r.stdout + r.stderr).strip()[-300:])
    return ok


def remove_objects(proj: str) -> bool:
    """delete the object directories of an MPLAB X project (build/, debug/, .generated_files/); outputs in dist/ stay"""
    removed = False
    for d in ("build", "debug"):
        p = os.path.join(proj, d)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
            removed = True
    return removed


def apply_board(b: Board, proj: str, kind: str, log: Callable[[str], None] = print,
                makefiles: bool = True) -> List[str]:
    """rewrite a project for a board; kind 'mb_float' (self-commissioning project, also generated projects: the device
    files of mb_float.X) or 'bootloader'.  Returns the changed files (relative)."""
    errors, _w = check_board(b)
    if errors:
        raise BoardError("; ".join(errors))
    dev = device_info(b.device)
    src = os.path.join(dev["dir"], kind)
    files = dev["files"][kind]
    changed: List[str] = []
    for rel in files:
        s, d = os.path.join(src, *rel.split("/")), os.path.join(proj, *rel.split("/"))
        if not os.path.exists(s):
            raise BoardError(f"device files incomplete: {s}")
        if not os.path.exists(d) or _read(s).replace("\r\n", "\n") != _read(d).replace("\r\n", "\n"):
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copyfile(s, d)
            changed.append(rel)
    # linker script: the one of the device, the others removed
    gld = dev["linker_script"]
    if not os.path.exists(os.path.join(proj, gld)) or _read(os.path.join(src, gld)) != _read(os.path.join(proj, gld)):
        shutil.copyfile(os.path.join(src, gld), os.path.join(proj, gld))
        changed.append(gld)
    for other in devices().values():
        og = other["linker_script"]
        if og != gld and os.path.exists(os.path.join(proj, og)):
            os.remove(os.path.join(proj, og))
            changed.append(f"{og} (removed)")
    conf_p = os.path.join(proj, "nbproject", "configurations.xml")
    conf = _read(conf_p)
    new = re.sub(r"<targetDevice>[^<]*</targetDevice>", f"<targetDevice>{dev['device']}</targetDevice>", conf)
    new = re.sub(r"<itemPath>[^<]*\.gld</itemPath>", f"<itemPath>{gld}</itemPath>", new)
    if new != conf:
        _write(conf_p, new)
        changed.append("nbproject/configurations.xml")
    if kind == "mb_float":
        cfg_p = os.path.join(proj, "mcf", "mcf_config.h")
        if not os.path.exists(cfg_p):                      # generated projects: one configuration per motor
            cfg_p = os.path.join(proj, "mcf", "mcf_config_m1.h")
        cfgs = sorted(glob.glob(os.path.join(proj, "mcf", "mcf_config*.h")))
        for p in cfgs:
            t = _read(p)
            if "MCF_BOARD_I_FULLSCALE" not in t:
                continue
            any_c = False
            for k, v in board_macros(b).items():
                t, c = _set_define(t, k, v)
                any_c |= c
            if any_c:
                _write(p, t)
                changed.append(os.path.relpath(p, proj).replace("\\", "/"))
        hp = os.path.join(proj, "mcc_generated_files", "motorBench", "parameters", "hal_params.h")
        if os.path.exists(hp):
            t = _read(hp)
            n = deadtime_counts(b)
            t2, c1 = _set_define(t, "HAL_PARAM_DEADTIME_COUNTS", str(n))
            t2, c2 = _set_define(t2, "HAL_PARAM_DEADTIME_COUNTS_NORM", f"{float(n):.10f}")
            t2, c3 = _set_define(t2, "HAL_PARAM_DEADTIME_COUNTS_ENG", f"{n * PWM_COUNT_S:.6e}")
            if c1 or c2 or c3:
                t2 = re.sub(r"(#define[ \t]+HAL_PARAM_DEADTIME_COUNTS[ \t]+\d+[ \t]+// Q0\()[^)]*(\)\s*=\s*\+?)[0-9.]+( ns)",
                            lambda m: f"{m.group(1)}{float(n):.5f}{m.group(2)}{n * 5.0:.5f}{m.group(3)}", t2)
                _write(hp, t2)
                changed.append("mcc_generated_files/motorBench/parameters/hal_params.h")
    rel = os.path.relpath(b.path, REPO).replace("\\", "/")
    board_file = rel if not rel.startswith("..") else b.path            # repository files relative (portable marker)
    marker = dict(board_id=b.id, board_name=b.name, board_file=board_file, device=dev["device"],
                  applied=_dt.datetime.now().isoformat(timespec="seconds"),
                  i_fullscale=b.i_fullscale, v_fullscale=b.v_fullscale, current_inverted=b.current_inverted,
                  dead_time_ns=round(b.dead_time[2] * 1e9, 1))
    try:
        with open(os.path.join(proj, MARKER), encoding="utf-8") as fh:
            old = json.load(fh)                                      # as written (board_file not resolved)
    except (OSError, ValueError):
        old = {}
    if {k: v for k, v in old.items() if k != "applied"} != {k: v for k, v in marker.items() if k != "applied"}:
        with open(os.path.join(proj, MARKER), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(marker, fh, indent=1)
        changed.append(MARKER)
    if changed:
        log(f"{os.path.basename(proj)}: {len(changed)} files for {b.name} ({dev['device']})")
        # full rebuild: MPLAB's make does not recompile unchanged sources when the device changes (the flag hash holds
        # "-mcpu=$(MP_PROCESSOR_OPTION)" literally), and objects of the other device's headers (interrupt bits, SFR bit
        # positions) would be linked - the boot loader's UART then never answers
        if remove_objects(proj):
            log(f"{os.path.basename(proj)}: object files removed (the next build compiles everything)")
        if makefiles and any(c.endswith(("configurations.xml", ".gld")) or c.startswith("mcc_generated_files") for c in changed):
            regenerate_makefiles(proj, log)
    else:
        log(f"{os.path.basename(proj)}: already built for {b.name}")
    return changed


def apply_to_firmware(b: Board, log: Callable[[str], None] = print, makefiles: bool = True) -> Dict[str, List[str]]:
    """mb_float.X and bootloader.X for a board"""
    return {"mb_float.X": apply_board(b, MB_FLOAT, "mb_float", log, makefiles),
            "bootloader.X": apply_board(b, BOOTLOADER, "bootloader", log, makefiles)}


def firmware_matches(b: Board) -> Tuple[bool, str]:
    """does mb_float.X (and bootloader.X) build for this board?"""
    msgs = []
    for proj, name in ((MB_FLOAT, "mb_float.X"), (BOOTLOADER, "bootloader.X")):
        dev = project_device(proj) or "?"
        mk = project_board(proj)
        if dev.lower() != b.device.lower():
            msgs.append(f"{name} is built for {dev}")
        elif name == "mb_float.X" and mk and mk.get("board_id") != b.id:
            msgs.append(f"{name} has the values of {mk.get('board_name', mk.get('board_id'))}")
        elif name == "mb_float.X" and mk:
            for k, v in (("i_fullscale", b.i_fullscale), ("v_fullscale", b.v_fullscale), ("current_inverted", b.current_inverted),
                         ("dead_time_ns", round(b.dead_time[2] * 1e9, 1))):
                if mk.get(k) != v:
                    msgs.append(f"{name}: {k} {mk.get(k)} (file: {v})")
                    break
    return (not msgs), "; ".join(msgs)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="hardware files: list / check / apply to mb_float.X and bootloader.X")
    ap.add_argument("cmd", choices=["list", "check", "apply", "status"])
    ap.add_argument("board", nargs="?", help="board file (default: the MCLV-48V-300W + dsPIC33AK128MC106 file)")
    ap.add_argument("--no-makefiles", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for p in builtin_board_paths():
            b = load_board(p)
            e, w = check_board(b)
            print(f"{os.path.basename(p):45s} {b.device:20s} {'OK' if not e else 'ERROR'}  {b.name}")
        return 0
    if a.cmd == "status":
        for proj in (MB_FLOAT, BOOTLOADER):
            print(f"{os.path.basename(proj):14s} {project_device(proj)}  {project_linker_script(proj)}  {project_board(proj).get('board_id', '-')}")
        return 0
    path = a.board or os.path.join(BOARDS_DIR, DEFAULT_BOARD)
    if not os.path.exists(path) and os.path.exists(os.path.join(BOARDS_DIR, path)):
        path = os.path.join(BOARDS_DIR, path)
    b = load_board(path)
    e, w = check_board(b)
    for r in b.rows():
        print(f"  {r[0]:20s} {r[1]}")
    for x in w:
        print("  warning:", x)
    for x in e:
        print("  ERROR:", x)
    if a.cmd == "apply":
        if e:
            return 1
        for proj, ch in apply_to_firmware(b, makefiles=not a.no_makefiles).items():
            print(f"{proj}: {', '.join(ch) if ch else 'unchanged'}")
    return 1 if e else 0


if __name__ == "__main__":
    raise SystemExit(main())
