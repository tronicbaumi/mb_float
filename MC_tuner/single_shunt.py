"""
single_shunt.py -- current measurement of the generated firmware: two phase shunts (default), three phase shunts, or the
single DC-link shunt (fw_template/mcf_shunt.c).

This module holds the export values and a transcription of the firmware's single-shunt rules (test_single_shunt.py).
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

MODE_MACRO = "MCF_SHUNT_MODE"
# (id, MCF_SHUNT_MODE, label)
MODES = [("two", 0, "two phase shunts"), ("three", 1, "three phase shunts"), ("single", 2, "single shunt (DC link)")]
IDS = tuple(m[0] for m in MODES)
DEFAULT = "two"

MIN_WINDOW_NS = 2000.0                    # estimate: dead time 590 ns + settling of IBUS; to be checked on the board
SAMPLE_DELAY_NS = 1500.0
MARGIN_NS = 100.0                         # mcf_shunt.c MCF_SS_MARGIN_NS
COUNT_NS = 5.0                            # one PWM timer count
# single shunt: schemes that keep every phase away from the duty limits at low voltage (the edges must be free to shift)
MODULATIONS = ("svm", "thi")
MODULATION_NUMBERS = (0.0, 3.0)


def refusal(mode: str, harness: bool, n_motors: int = 1, hfi: bool = False, modulation: str = "svm") -> str:
    """'' or why a project with this current measurement can not be generated"""
    if mode == DEFAULT:
        return ""
    where = "(Rotor position > Selection)"
    if mode not in IDS:
        return f"Unknown current measurement '{mode}': select one {where}"
    if harness:
        return f"The firmware with test harness measures with two phase shunts only: select 'Two phases' {where} or untick 'Test harness'"
    if n_motors > 1:
        return f"Three-phase and single-shunt measurement are bound for motor 1 only: select 'Two phases' {where} or generate one motor"
    if mode == "single" and hfi:
        return f"HFI does not work with the single shunt yet: select another rotor position solution or current measurement {where}"
    if mode == "single" and modulation not in MODULATIONS:
        return f"Single shunt needs space vector or third harmonic modulation: select one of them {where}"
    return ""


def export_rows(mode: str, tab: str = "rotor position selection") -> List[tuple]:
    """(name, value_text, unit, source, macro, number) rows of the export table"""
    mid, num, label = next((m for m in MODES if m[0] == mode), MODES[0])
    rows = [("Current measurement", f"{num}", "", f"{tab}: {label}", MODE_MACRO, float(num))]
    if mid == "single":
        rows += [("Single shunt: shortest DC-link window", f"{MIN_WINDOW_NS:.0f}", "ns", "estimate, check on the board",
                  "MCF_SS_MIN_WINDOW_NS", MIN_WINDOW_NS),
                 ("Single shunt: sample after the switching edge", f"{SAMPLE_DELAY_NS:.0f}", "ns", "estimate, check on the board",
                  "MCF_SS_SAMPLE_DELAY_NS", SAMPLE_DELAY_NS)]
    return rows


def check(updates: Dict[str, float], f_control_max: float) -> List[str]:
    """plausibility of the values written into the firmware; raises on nonsense, returns warnings"""
    num = updates.get(MODE_MACRO, 0.0)
    if num not in (0.0, 1.0, 2.0):
        raise ValueError(f"{MODE_MACRO} = {num:g}: 0 (two phases), 1 (three phases) or 2 (single shunt)")
    if num != 2.0:
        return []
    f = updates.get("MCF_PWM_FREQ_HZ")
    if f is not None and f > f_control_max * 1.005:
        raise ValueError(f"single shunt: PWM up to {f_control_max / 1e3:.0f} kHz (one control step per PWM period)")
    if updates.get("MCF_HFI_ENABLE", 0.0) > 0.5:
        raise ValueError("single shunt: HFI does not work with it yet")
    if updates.get("MCF_MODULATION", 0.0) not in MODULATION_NUMBERS:
        raise ValueError("single shunt: space vector or third harmonic modulation only")
    win, delay = updates.get("MCF_SS_MIN_WINDOW_NS", MIN_WINDOW_NS), updates.get("MCF_SS_SAMPLE_DELAY_NS", SAMPLE_DELAY_NS)
    if not (300.0 <= delay <= 10000.0) or not (300.0 <= win <= 10000.0):
        raise ValueError("single shunt: window and sample delay 300 ... 10000 ns")
    return ["single shunt: not yet run on a board - first start with a current-limited supply"]


# ------------------------------------------------------------------------------------------- the firmware, in Python
def plan(counts: Sequence[int], period: int, d_min: int, d_max: int, min_window_ns: float = MIN_WINDOW_NS,
         delay_ns: float = SAMPLE_DELAY_NS) -> dict:
    """mcf_shunt.c MCF_ShuntOutput: fall / rise times, the two sample triggers, usable windows, phases of them"""
    lo, mid, hi = sorted(range(3), key=lambda k: counts[k])
    delay = int(delay_ns / COUNT_NS)
    need = max(int(min_window_ns / COUNT_NS), delay + int(MARGIN_NS / COUNT_NS))

    def limit(x, a, b):
        return min(max(x, a), b)

    low = [max(2 * c - d_max, d_min) for c in counts]
    up = [min(2 * c - d_min, d_max) for c in counts]
    lb = max(low[mid], low[lo] + need)
    ub = min(up[mid], up[hi] - need)
    e = [0, 0, 0]
    e[mid] = limit(counts[mid], lb, ub) if lb <= ub else limit(lb, low[mid], up[mid])
    e[hi] = limit(max(counts[hi], e[mid] + need), low[hi], up[hi])
    e[lo] = limit(min(counts[lo], e[mid] - need), low[lo], up[lo])
    rise = [2 * c - f for c, f in zip(counts, e)]
    trig = (limit(e[lo] + delay, 0, period - 1), limit(e[mid] + delay, 0, period - 1))
    valid = (1 if e[hi] - e[mid] >= need else 0) | (2 if e[mid] - e[lo] >= need else 0)
    return dict(fall=e, rise=rise, trig=trig, valid=valid, hi=hi, lo=lo, need=need)


def ibus(fall: Sequence[int], t: int, i_abc: Sequence[float]) -> float:
    """DC-link current t counts into the second half of the period: the sum of the phases whose upper switch is on"""
    return sum(i for d, i in zip(fall, i_abc) if t < d)


def rebuild(samples: Tuple[float, float], valid: int, hi: int, lo: int,
            expected: Sequence[float] = (0.0, 0.0, 0.0)) -> List[float]:
    """phase currents from the DC-link samples at the two triggers; a missing window is bridged with the expected ones"""
    i_min, i_max = -samples[0], samples[1]
    out = list(expected)
    if valid == 3:
        out[hi], out[lo], out[3 - hi - lo] = i_max, i_min, -(i_max + i_min)
    elif valid:
        ph, meas = (hi, i_max) if valid & 1 else (lo, i_min)
        d = meas - out[ph]
        out = [x - 0.5 * d for x in out]
        out[ph] += 1.5 * d
    return out
