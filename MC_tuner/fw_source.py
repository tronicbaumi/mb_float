"""
fw_source.py -- write tuned parameters back into the firmware source (mcf_config.h).

Only the *value* of existing  `#define NAME value  /* comment */`  lines is rewritten; names, alignment and
comments are kept.  Every apply makes a timestamped backup in ./backups and appends to ./firmware_updates.log.
The firmware has to be rebuilt and flashed afterwards for the new values to take effect.
"""
from __future__ import annotations

import datetime as _dt
import difflib
import os
import re
import shutil
from dataclasses import dataclass
from typing import Dict, List, Optional

import sys

# the MC_tuner folder: MC_TUNER_HOME (set by the packaged GUI for its frozen engine), else the folder of this script /
# of the executable when frozen with PyInstaller
HERE = os.path.abspath(os.environ.get("MC_TUNER_HOME") or os.path.dirname(os.path.abspath(
    sys.executable if getattr(sys, "frozen", False) else __file__)))
DEFAULT_CONFIG = os.path.normpath(os.path.join(HERE, "..", "mb_float.X", "mcf", "mcf_config.h"))
BACKUP_DIR = os.path.join(HERE, "backups")
LOG_FILE = os.path.join(HERE, "firmware_updates.log")

_DEFINE = re.compile(r"^(?P<head>\s*#define\s+(?P<name>[A-Za-z_]\w*)(?P<gap>\s+))(?P<expr>.*?)(?P<tail>\s*(?:/\*.*\*/)?\s*)$")
_NUM_F = re.compile(r"(?<![\w.])(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)[fF]\b")
_NUM_U = re.compile(r"(?<![\w.])(\d+)[uU]\b")
_IDENT = re.compile(r"\b[A-Za-z_]\w*\b")


@dataclass
class Change:
    name: str
    old_expr: str
    old_value: Optional[float]
    new_value: float
    new_expr: str
    line: int
    comment: str = ""


def fmt_c_float(v: float) -> str:
    """C float literal that survives a round trip, e.g. 0.3256f, 587.0f, 1.2e-05f."""
    s = f"{v:.7g}"
    if "." not in s and "e" not in s and "E" not in s:
        s += ".0"
    return s + "f"


class FirmwareSource:
    def __init__(self, path: str = DEFAULT_CONFIG):
        self.path = path
        self.reload()

    def reload(self):
        with open(self.path, encoding="utf-8") as fh:
            self.text = fh.read()
        self.lines = self.text.split("\n")
        self.defs: Dict[str, dict] = {}
        for i, line in enumerate(self.lines):
            m = _DEFINE.match(line)
            if m and m.group("expr").strip():
                self.defs[m.group("name")] = dict(line=i, expr=m.group("expr").strip(), match=m)

    # ---- evaluation of macro expressions ----
    def value(self, name: str, _depth: int = 0) -> Optional[float]:
        d = self.defs.get(name)
        if d is None or _depth > 8:
            return None
        expr = _NUM_U.sub(r"\1", _NUM_F.sub(r"\1", d["expr"]))

        def sub(m):
            ident = m.group(0)
            if ident in self.defs and ident != name:
                v = self.value(ident, _depth + 1)
                return "(%r)" % v if v is not None else "nan"
            return ident
        expr = _IDENT.sub(sub, expr)
        try:
            return float(eval(expr, {"__builtins__": {}}, {"nan": float("nan")}))     # noqa: S307 (own source, numeric only)
        except Exception:                                                              # noqa: BLE001
            return None

    # ---- planning / applying ----
    def plan(self, updates: Dict[str, float]) -> List[Change]:
        out: List[Change] = []
        for name, new in updates.items():
            d = self.defs.get(name)
            if d is None:
                raise KeyError(f"{name} is not defined in {self.path}")
            m = d["match"]
            old = self.value(name)
            if isinstance(new, (list, tuple)):                            # table macro, e.g. MCF_COG_TABLE {a1, b1, ...}
                vals = [float(v) for v in new]
                new_expr = "{" + ", ".join(fmt_c_float(v) for v in vals) + "}"
                cm = re.search(r"/\*(.*)\*/", m.group("tail") or "")
                out.append(Change(name, d["expr"], None, float(sum(abs(v) for v in vals)), new_expr, d["line"] + 1,
                                  cm.group(1).strip() if cm else ""))
                continue
            if re.fullmatch(r"\d+[uU]", d["expr"]):                       # unsigned integer macro (e.g. MCF_VEL_LOOP_DIV 20u)
                if abs(float(new) - round(float(new))) > 1e-9 or float(new) < 0:
                    raise ValueError(f"{name} is an unsigned integer, not {new}")
                new_expr = f"{int(round(float(new)))}u"
            else:
                new_expr = fmt_c_float(float(new))
            cm = re.search(r"/\*(.*)\*/", m.group("tail") or "")
            out.append(Change(name, d["expr"], old, float(new), new_expr, d["line"] + 1, cm.group(1).strip() if cm else ""))
        return out

    def changed_only(self, changes: List[Change], rel_tol: float = 1e-4) -> List[Change]:
        res = []
        for c in changes:
            if c.old_value is None or abs(c.new_value - c.old_value) > rel_tol * max(abs(c.old_value), 1e-12):
                res.append(c)
        return res

    def render(self, changes: List[Change]) -> str:
        lines = list(self.lines)
        for c in changes:
            d = self.defs[c.name]
            m = d["match"]
            tail = m.group("tail") or ""
            lines[d["line"]] = f"{m.group('head')}{c.new_expr}{tail if tail.strip() else ''}"
            if tail.strip():
                # keep the original comment column as far as possible
                width = len(m.group("head")) + len(c.new_expr)
                orig_col = len(m.group("head")) + len(m.group("expr")) + (len(tail) - len(tail.lstrip()))
                pad = max(orig_col - width, 2)
                lines[d["line"]] = f"{m.group('head')}{c.new_expr}{' ' * pad}{tail.lstrip()}"
        return "\n".join(lines)

    def diff(self, changes: List[Change]) -> str:
        new = self.render(changes)
        return "".join(difflib.unified_diff(self.text.splitlines(True), new.splitlines(True),
                                            fromfile="mcf_config.h (current)", tofile="mcf_config.h (updated)", n=0))

    def apply(self, changes: List[Change], note: str = "") -> str:
        """Backup, write, log. Returns the backup path."""
        if not changes:
            raise ValueError("nothing to apply")
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = os.path.join(BACKUP_DIR, f"mcf_config.h.{stamp}.bak")
        shutil.copy2(self.path, backup)
        new = self.render(changes)
        with open(self.path, "w", encoding="utf-8", newline="") as fh:
            fh.write(new)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"{stamp}  {self.path}  backup={os.path.basename(backup)}  {note}\n")
            for c in changes:
                old = "?" if c.old_value is None else f"{c.old_value:.6g}"
                fh.write(f"    {c.name}: {old} -> {c.new_expr}\n")
        self.reload()
        return backup


# run-time motor parameters of the harness firmware (mcf.mot.*) -> mcf_config.h macro, factor (macro = factor * value)
MOT_MACROS = {
    "polePairs": ("MCF_POLE_PAIRS", 1.0, "pole pairs"),
    "iqMax": ("MCF_IQ_MAX", 1.0, "speed-PI current limit [A]"),
    "speedMinRpm": ("MCF_SPEED_MIN_RPM", 1.0, "minimum speed [rpm]"),
    "speedMaxRpm": ("MCF_SPEED_MAX_RPM", 1.0, "maximum speed [rpm]"),
    "overspeedRpm": ("MCF_FAULT_OVERSPEED_RPM", 1.0, "overspeed fault [rpm]"),
    "accelMech": ("MCF_SPEED_ACCEL_MECH", 1.0, "speed slew, accelerating [rad/s^2 mech]"),
    "decelMech": ("MCF_SPEED_DECEL_MECH", 1.0, "speed slew, decelerating [rad/s^2 mech]"),
    "stCurrent": ("MCF_ST_CURRENT", 1.0, "I-f startup current [A]"),
    "stRamp": ("MCF_ST_RAMP_A_PER_ISR", 5.0e-5, "startup current ramp [A per ISR]"),
    "stAccel0": ("MCF_ST_ACCEL0", 1.0, "I-f acceleration 0 [rad/s^2 el]"),
    "stAccel1": ("MCF_ST_ACCEL1", 1.0, "I-f acceleration 1 [rad/s^2 el]"),
    "stOmega0": ("MCF_ST_VEL_THRESH0", 1.0, "end of acceleration 0 [rad/s el]"),
    "stOmega1": ("MCF_ST_VEL_THRESH1", 1.0, "handover speed [rad/s el]"),
    "stDampThresh": ("MCF_ST_DAMP_THRESH", 1.0, "startup damping threshold [rad/s el]"),
    "stDampGain": ("MCF_ST_DAMP_GAIN", 1.0, "startup damping gain [A/(rad/s el)]"),
    "stDampIqMax": ("MCF_ST_DAMP_IQMAX", 1.0, "startup damping limit [A]"),
    "stRampdownEndI": ("MCF_ST_RAMPDOWN_END_I", 1.0, "handover end current [A]"),
    "lsThreshold": ("MCF_PLL_LS_THRESHOLD", 1.0, "estimator low-speed threshold [rad/s el]"),
    "baseSpeed": ("MCF_PLL_BASE_SPEED", 1.0, "estimator sign-selection speed [rad/s el]"),
    "diLimit": ("MCF_PLL_DI_LIMIT", 1.0, "estimator di/dt clamp [A/s]"),
    "stopTrackMinRpm": ("MCF_STOP_TRACK_MIN_RPM", 1.0, "stop: inverter released below [rpm]"),
    "cogRpmFull": ("MCF_COG_RPM_FULL", 1.0, "cogging compensation full up to [rpm]"),
    "cogRpmZero": ("MCF_COG_RPM_ZERO", 1.0, "cogging compensation off above [rpm]"),
}


def motor_config_updates(cfg: Dict[str, float]) -> Dict[str, float]:
    """firmware run-time motor parameters (as read from mcf.mot or written by the measurement) -> macro values.
    The startup / estimator macros of mcf_config.h are written as plain electrical values, so they no longer depend on
    MCF_POLE_PAIRS."""
    u: Dict[str, float] = {}
    for k, v in cfg.items():
        if k in MOT_MACROS and v is not None:
            name, f, _ = MOT_MACROS[k]
            u[name] = float(v) * f
    return u


def tuner_updates(*, kp_d=None, ki_d=None, kp_q=None, ki_q=None, kp_w=None, ki_w=None,
                  rs=None, l0=None, ld=None, lq=None, flux_e=None, pole_pairs=4.0,
                  k_esdq=None, k_vel=None, cog_table=None) -> Dict[str, float]:
    """Map GUI values (None = not selected) to the macro names in mcf_config.h."""
    u: Dict[str, float] = {}
    for name, v in (("MCF_KP_ID", kp_d), ("MCF_KI_ID", ki_d), ("MCF_KP_IQ", kp_q), ("MCF_KI_IQ", ki_q),
                    ("MCF_KP_W", kp_w), ("MCF_KI_W", ki_w), ("MCF_RS", rs), ("MCF_L0", l0), ("MCF_LD", ld),
                    ("MCF_LQ", lq), ("MCF_PLL_KFILT_ESDQ", k_esdq), ("MCF_PLL_KFILT_VEL", k_vel)):
        if v is not None:
            u[name] = float(v)
    if cog_table is not None:
        u["MCF_COG_TABLE"] = [float(v) for v in cog_table]
    if flux_e is not None:
        u["MCF_KE_MECH"] = float(flux_e) * float(pole_pairs)       # MCF_FLUX_E = MCF_KE_MECH / MCF_POLE_PAIRS
    return u
