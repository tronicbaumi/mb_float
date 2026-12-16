"""
modulation.py -- the modulation schemes of the generated firmware (fw_template/mcf_motor.c ZeroSequence, MCF_MODULATION)
for the rotor position selection tab and the export.  No GUI code (web GUI engine and PyQt GUI).

Every scheme gives the same line-to-line voltages; they differ in the zero-sequence voltage vcm subtracted from the
three phase voltages (duty = 0.5 + (v - vcm) / Vdc).  zero_sequence() is the firmware's function in Python (tests).
"""
from __future__ import annotations

import math
from typing import List, Optional, Tuple

# (settings id, MCF_MODULATION number, label, description)
SCHEMES: List[Tuple[str, int, str, str]] = [
    ("svm", 0, "SVM (default)", "space vector modulation: min/max centring, symmetrical zero vectors"),
    ("flattop", 1, "Flat top", "the most positive phase at the upper duty limit (DPWMMAX, 120 deg per phase)"),
    ("flatbottom", 2, "Flat bottom", "the most negative phase at the lower duty limit (DPWMMIN, 120 deg per phase)"),
    ("thi", 3, "Third harmonic injection", "sine + 1/6 third harmonic (same voltage range as SVM, continuous)"),
    ("flat60", 4, "60 deg flat", "DPWM1: the phase with the largest |voltage| clamped 60 deg around each peak"),
    ("schoerner", 5, "Schoerner", "DPWM0: 60 deg clamp, shifted 30 deg after each peak"),
]
IDS = [s[0] for s in SCHEMES]
DEFAULT = "svm"


def scheme(sid: Optional[str]) -> Tuple[str, int, str, str]:
    for s in SCHEMES:
        if s[0] == sid:
            return s
    return SCHEMES[0]


def export_row(sid: Optional[str], tab: str = "rotor position selection") -> tuple:
    """(name, value_text, unit, source, macro, number) of the export table"""
    s = scheme(sid)
    return ("Modulation (zero-sequence voltage of the PWM)", f"{s[1]}", "", f"{tab}: {s[2]} - {s[3]}", "MCF_MODULATION",
            float(s[1]))


# ------------------------------------------------------------------------------------------- the firmware, in Python
def zero_sequence(num: int, alpha: float, beta: float, vdc: float, duty_min: float = 129 / 5000.0,
                  duty_max: float = 4666 / 5000.0) -> float:
    """mcf_motor.c ZeroSequence for the voltage vector (alpha, beta)"""
    va = alpha
    vb = -0.5 * alpha + math.sqrt(3) / 2 * beta
    vc = -0.5 * alpha - math.sqrt(3) / 2 * beta
    vmax, vmin = max(va, vb, vc), min(va, vb, vc)
    v_top, v_bot = (duty_max - 0.5) * vdc, (duty_min - 0.5) * vdc
    if num == 1:
        return vmax - v_top
    if num == 2:
        return vmin - v_bot
    if num == 3:
        v2 = alpha * alpha + beta * beta
        return 2.0 / 3.0 * va * vb * vc / v2 if v2 > 1e-6 else 0.0
    if num == 4:
        return vmax - v_top if vmax >= -vmin else vmin - v_bot
    if num == 5:
        k = math.sqrt(3) / 2
        a2, b2 = k * alpha + 0.5 * beta, k * beta - 0.5 * alpha
        xs = [a2, -0.5 * a2 + k * b2, -0.5 * a2 - k * b2]
        vs = [va, vb, vc]
        i = max(range(3), key=lambda j: (abs(xs[j]), -j))            # first of equal magnitudes, as the C code
        return vs[i] - v_top if xs[i] >= 0 else vs[i] - v_bot
    return 0.5 * (vmax + vmin)
