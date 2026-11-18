"""
motor_xml.py -- read and write motorBench(R) Development Suite motor files (*.xml, <pmsm> format, version 2.15)

    <pmsm>
      <pmsmMotorState> handle, nickname, manufacturer data, <nameplate> (A, V, rad/s), <other> polePairs ... </pmsmMotorState>
      <motorParameters> Rs, Ld, Lq, Ke, B, Tf, J  each as <active>value unit</active> </motorParameters>
    </pmsm>

Internal units (SI, as in the PI tuner): Rs [ohm] and Ld / Lq [H] line-to-neutral, Ke [V/(rad/s mech)] phase peak
(= flux linkage * pole pairs, the MCF_KE_MECH of mcf_config.h), B [N*m*s/rad], Tf [N*m], J [kg*m^2], speeds [rad/s mech].
Units found in motorBench files and accepted on import: Ohm / Ohm_line_to_neutral / Ohm_line_to_line, H / mH / uH with
_line_to_neutral / _line_to_line, Ke as V/rad/s, Vppll_per_kRPM, Vpkll_per_kRPM, Vrmsll_per_kRPM; "one" = SI.
Files are written with the units motorBench writes itself (Ohm_line_to_neutral, H_line_to_neutral, V/rad/s, one).
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

HEADER = ("<!--WE DO NOT RECOMMEND MANUAL EDITING OF THIS FILE. THIS IS A GENERATED FILE. EDITING THIS FILE MAY CAUSE ITS "
          "IMPORT INTO motorBench® Development Suite TO FAIL WITHOUT ANY WARNING OR NOTIFICATION.-->")
RPM = 2.0 * math.pi / 60.0


@dataclass
class MotorXml:
    handle: str = "motor"
    nickname: str = ""
    mfr_company: str = ""
    mfr_motor_name: str = ""
    mfr_part_number: str = ""
    mfr_info: str = ""
    mchp_part_number: str = ""
    i_rated_cont: float = float("nan")     # A
    i_rated_peak: float = float("nan")     # A
    v_rated: float = float("nan")          # V
    base_speed: float = float("nan")       # rad/s mech
    rated_speed: float = float("nan")      # rad/s mech
    fullscale_base_ratio: float = 1.5
    pole_pairs: float = float("nan")
    rs: float = float("nan")               # ohm line-to-neutral
    ld: float = float("nan")               # H line-to-neutral
    lq: float = float("nan")
    ke: float = float("nan")               # V/(rad/s mech), phase peak
    b: float = float("nan")                # N*m*s/rad
    tf: float = float("nan")               # N*m
    j: float = float("nan")                # kg*m^2
    version: str = "2.15"
    notes: List[str] = field(default_factory=list)   # conversions / assumptions made on import

    @property
    def flux_e(self) -> float:
        """flux linkage [V*s/rad el] = Ke / pole pairs"""
        return self.ke / self.pole_pairs if (math.isfinite(self.ke) and self.pole_pairs > 0) else float("nan")


# ---------------------------------------------------------------------------------------------------------------
_NUM = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*$")


def _split(text: Optional[str]) -> Tuple[float, str]:
    if text is None:
        return float("nan"), ""
    m = _NUM.match(text)
    if not m:
        raise ValueError(f"not a 'value unit' entry: {text!r}")
    return float(m.group(1)), m.group(2)


def _ll_factor(unit: str, what: str, notes: List[str]) -> float:
    u = unit.lower()
    if "line_to_line" in u:
        notes.append(f"{what}: line-to-line value halved (line-to-neutral, wye)")
        return 0.5
    if "line_to_neutral" not in u:
        notes.append(f"{what}: unit '{unit}' without reference, taken as line-to-neutral (motorBench convention)")
    return 1.0


def _resistance(value: float, unit: str, notes: List[str]) -> float:
    base = unit.split("_")[0].strip().lower()
    scale = {"ω": 1.0, "Ω": 1.0, "ohm": 1.0, "ohms": 1.0, "mω": 1e-3, "mohm": 1e-3, "kω": 1e3, "kohm": 1e3}.get(base)
    if scale is None:
        raise ValueError(f"Rs: unknown unit '{unit}'")
    return value * scale * _ll_factor(unit, "Rs", notes)


def _inductance(value: float, unit: str, what: str, notes: List[str]) -> float:
    base = unit.split("_")[0].strip()
    scale = {"H": 1.0, "mH": 1e-3, "uH": 1e-6, "µH": 1e-6, "μH": 1e-6}.get(base)
    if scale is None:
        raise ValueError(f"{what}: unknown unit '{unit}'")
    return value * scale * _ll_factor(unit, what, notes)


def _ke(value: float, unit: str, notes: List[str]) -> float:
    """-> V/(rad/s mech), phase peak"""
    u = unit.replace(" ", "")
    if u in ("V/rad/s", "V/(rad/s)", "Vs/rad", "V*s/rad"):
        return value
    per_krpm = 1.0 / (1000.0 * RPM)
    conv = {"Vppll_per_kRPM": 0.5 / math.sqrt(3.0), "Vpkll_per_kRPM": 1.0 / math.sqrt(3.0),
            "Vpll_per_kRPM": 1.0 / math.sqrt(3.0), "Vrmsll_per_kRPM": math.sqrt(2.0) / math.sqrt(3.0),
            "Vpkln_per_kRPM": 1.0, "Vrmsln_per_kRPM": math.sqrt(2.0)}
    if u in conv:
        notes.append(f"Ke: {value:g} {unit} converted to {value * conv[u] * per_krpm:.6g} V/(rad/s mech) phase peak")
        return value * conv[u] * per_krpm
    raise ValueError(f"Ke: unknown unit '{unit}'")


def _si(value: float, unit: str, what: str, si: str, notes: List[str]) -> float:
    if unit in ("one", "", si):
        return value
    raise ValueError(f"{what}: unknown unit '{unit}' (expected '{si}' or 'one')")


def load_motor_xml(path: str) -> MotorXml:
    root = ET.parse(path).getroot()
    if root.tag != "pmsm":
        raise ValueError(f"{path}: not a motorBench PMSM motor file (root <{root.tag}>, expected <pmsm>)")
    state = next((ch for ch in root if ch.tag.endswith("MotorState")), None)
    params = root.find("motorParameters")
    if state is None or params is None:
        raise ValueError(f"{path}: <...MotorState> or <motorParameters> missing")
    mx = MotorXml()
    txt = lambda e, k: (e.findtext(k) or "").strip()                       # noqa: E731
    mx.handle = txt(state, "handle") or "motor"
    mx.nickname = txt(state, "nickname")
    mx.mfr_company, mx.mfr_motor_name = txt(state, "mfrCompanyName"), txt(state, "mfrMotorName")
    mx.mfr_part_number, mx.mfr_info = txt(state, "mfrPartNumber"), txt(state, "mfrAdditionalInfo")
    mx.mchp_part_number, mx.version = txt(state, "mchpDirectPartNumber"), txt(state, "version") or "2.15"
    np_ = state.find("nameplate")
    if np_ is not None:
        for key, attr, si in (("namePlateRatedCurrentContinuous", "i_rated_cont", "A"), ("namePlateRatedPeakCurrent", "i_rated_peak", "A"),
                              ("namePlateRatedVoltage", "v_rated", "V"), ("namePlateBaseSpeed", "base_speed", "rad/s"),
                              ("namePlateRatedSpeed", "rated_speed", "rad/s")):
            t = np_.findtext(key)
            if t:
                v, u = _split(t)
                if si == "rad/s" and u.lower() == "rpm":
                    v *= RPM
                elif u not in (si, "one", ""):
                    raise ValueError(f"{key}: unknown unit '{u}'")
                setattr(mx, attr, v)
    other = state.find("other")
    if other is not None:
        if other.findtext("polePairs"):
            mx.pole_pairs = _split(other.findtext("polePairs"))[0]
        if other.findtext("fullscaleBaseRatio"):
            mx.fullscale_base_ratio = _split(other.findtext("fullscaleBaseRatio"))[0]

    def active(tag):
        e = params.find(tag)
        return _split(e.findtext("active")) if e is not None and e.findtext("active") else (float("nan"), "")
    v, u = active("Rs")
    if math.isfinite(v):
        mx.rs = _resistance(v, u, mx.notes)
    for tag, attr in (("Ld", "ld"), ("Lq", "lq")):
        v, u = active(tag)
        if math.isfinite(v):
            setattr(mx, attr, _inductance(v, u, tag, mx.notes))
    v, u = active("Ke")
    if math.isfinite(v):
        mx.ke = _ke(v, u, mx.notes)
    for tag, attr, si in (("B", "b", "N*m*s/rad"), ("Tf", "tf", "N*m"), ("J", "j", "kg*m^2")):
        v, u = active(tag)
        if math.isfinite(v):
            setattr(mx, attr, _si(v, u, tag, si, mx.notes))
    return mx


def _fmt(v: float) -> str:
    return repr(float(v))


def save_motor_xml(path: str, mx: MotorXml):
    """motorBench PMSM motor file; values that are not known (nan) are left out of <motorParameters> / <nameplate>"""
    def esc(s: str) -> str:
        return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    i3, i6 = "   ", "      "
    lines = [HEADER, "<pmsm>", "<pmsmMotorState>"]
    for tag, val in (("handle", mx.handle), ("nickname", mx.nickname or mx.handle), ("mfrCompanyName", mx.mfr_company),
                     ("mfrMotorName", mx.mfr_motor_name or mx.handle), ("mfrPartNumber", mx.mfr_part_number),
                     ("mfrAdditionalInfo", mx.mfr_info), ("mchpDirectPartNumber", mx.mchp_part_number)):
        lines.append(f"{i3}<{tag}>{esc(val)}</{tag}>" if val else f"{i3}<{tag}/>")
    lines.append(f"{i3}<nameplate>")
    for tag, val, unit in (("namePlateRatedCurrentContinuous", mx.i_rated_cont, "A"), ("namePlateRatedPeakCurrent", mx.i_rated_peak, "A"),
                           ("namePlateRatedVoltage", mx.v_rated, "V"), ("namePlateBaseSpeed", mx.base_speed, "rad/s"),
                           ("namePlateRatedSpeed", mx.rated_speed, "rad/s")):
        if math.isfinite(val):
            lines.append(f"{i6}<{tag}>{_fmt(val)} {unit}</{tag}>")
    lines.append(f"{i3}</nameplate>")
    lines.append(f"{i3}<other>")
    lines.append(f"{i6}<fullscaleBaseRatio>{_fmt(mx.fullscale_base_ratio)} one</fullscaleBaseRatio>")
    if math.isfinite(mx.pole_pairs):
        lines.append(f"{i6}<polePairs>{int(round(mx.pole_pairs))} one</polePairs>")
    lines.append(f"{i3}</other>")
    lines.append(f"{i3}<version>{esc(mx.version or '2.15')}</version>")
    lines.append("</pmsmMotorState>")
    lines.append("<motorParameters>")
    for tag, val, unit in (("Rs", mx.rs, "Ω_line_to_neutral"), ("Ld", mx.ld, "H_line_to_neutral"), ("Lq", mx.lq, "H_line_to_neutral"),
                           ("Ke", mx.ke, "V/rad/s"), ("B", mx.b, "one"), ("Tf", mx.tf, "one"), ("J", mx.j, "one")):
        if math.isfinite(val):
            lines += [f"{i3}<{tag}>", f"{i6}<active>{_fmt(val)} {unit}</active>", f"{i3}</{tag}>"]
    lines += ["</motorParameters>", "</pmsm>"]
    with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("\n".join(lines))
