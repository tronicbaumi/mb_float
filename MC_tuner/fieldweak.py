"""
fieldweak.py -- field weakening of the generated firmware: its parameters from the identified motor (self-commissioning),
the export rows (macros MCF_FW_*) and the plausibility of the speed range.  No GUI code: used by the web GUI engine
(srv_export.py, srv_rotor.py) and by the PyQt GUI (MC_tuner.py).

The firmware (fw_template/mcf_motor.c FwStep) holds |vdq| = MCF_FW_VOLT_RATIO x the voltage limit with a negative d
current; its integrator gain is scheduled with the speed and Ld, so only these values are needed - all follow from the
measured motor (Ld, flux linkage), the bus voltage and the current limit; no extra measurement run:

    base speed (no load)     w_b   = ratio * vlim / flux                     vlim = VLIM_PER_VDC * Vdc
    d current limit          idmax = min(0.5 * iqMax, 0.9 * flux / Ld)       (half the current limit stays torque current;
                                                                              flux / Ld = the characteristic current)
    no-load top speed        w_fw  = vlim / (flux - Ld * idmax)               (d current at its limit, the voltage at the
                                                                              limit; unlimited when Ld * idmax >= flux)
    safe speed               w_s   = 0.9 * Vdc_over / (sqrt(3) * flux)       (line-to-line back-EMF peak of a motor that
                                                                              coasts with the inverter off, e.g. after a fault)
"""
from __future__ import annotations

import math
from typing import Dict, List

from mc_tuner_core import MCF_RPM_TO_RADS, VLIM_PER_VDC

VOLT_RATIO = 0.92                 # |vdq| / voltage limit held (headroom for the current PIs)
BW_HZ = 25.0                      # crossover of the voltage loop (1 kHz speed-loop period; slower than the current loop)
ID_REL = 0.5                      # d current limit: at most this fraction of the current limit
CHAR_REL = 0.9                    # ... and of the characteristic current flux / Ld
SAFE_REL = 0.9                    # back-EMF of the safe speed: this fraction of the overvoltage threshold
VDC_OVERVOLTAGE = 56.0            # MCF_VDC_OVERVOLTAGE of mcf_config.h


def fw_params(v_rated: float, iq_max: float, ld: float, flux: float, pole_pairs: float,
              vdc_over: float = VDC_OVERVOLTAGE) -> Dict[str, float]:
    """the field weakening values of a motor: macros (volt_ratio, bw [rad/s], id_max [A]) and the speeds [rpm mech]
    (n_base no-load base speed, n_fw no-load top speed with field weakening (inf: unlimited), n_safe), i_char [A]"""
    pp = max(1.0, float(pole_pairs))
    vlim = VLIM_PER_VDC * float(v_rated)
    ok = flux > 0 and ld > 0 and vlim > 0
    i_char = flux / ld if ok else float("nan")
    id_max = min(ID_REL * iq_max, CHAR_REL * i_char) if ok else ID_REL * iq_max
    to_rpm = 1.0 / (MCF_RPM_TO_RADS * pp)
    n_base = VOLT_RATIO * vlim / flux * to_rpm if ok else float("nan")
    rest = flux - ld * id_max if ok else float("nan")
    n_fw = (vlim / rest * to_rpm if rest > 1e-12 else float("inf")) if ok else float("nan")
    n_safe = SAFE_REL * vdc_over / (math.sqrt(3.0) * flux) * to_rpm if flux > 0 else float("nan")
    return dict(volt_ratio=VOLT_RATIO, bw=2 * math.pi * BW_HZ, id_max=id_max, i_char=i_char, n_base=n_base, n_fw=n_fw,
                n_safe=n_safe, vlim=vlim)


def _rpm(v: float) -> str:
    return "unlimited" if v == float("inf") else ("n/a" if not math.isfinite(v) else f"{v:.0f}")


def export_rows(enabled: bool, p: Dict[str, float], tab: str = "rotor position selection") -> list:
    """rows (name, value_text, unit, source, macro, number) of the export table; with enabled False only MCF_FW_ENABLE = 0"""
    if not enabled:
        return [("Field weakening", "0", "", f"{tab}: off", "MCF_FW_ENABLE", 0.0)]
    src = "from the identified motor"
    return [("Field weakening: negative d current above the voltage limit", "1", "", f"{tab}: on", "MCF_FW_ENABLE", 1.0),
            ("Field weakening: voltage held (|vdq| / voltage limit)", f"{p['volt_ratio']:.2f}", "", "default", "MCF_FW_VOLT_RATIO",
             p["volt_ratio"]),
            ("Field weakening: voltage loop crossover", f"{p['bw']:.1f}", "rad/s", f"{p['bw'] / (2 * math.pi):.0f} Hz",
             "MCF_FW_BW", p["bw"]),
            ("Field weakening: largest negative d current", f"{p['id_max']:.2f}", "A",
             f"{src}: min(50 % current limit, 90 % of flux / Ld = {p['i_char']:.1f} A)", "MCF_FW_ID_MAX", p["id_max"]),
            ("Field weakening: base speed (no load)", _rpm(p["n_base"]), "rpm", f"{src}, {p['volt_ratio']:.0%} of the voltage limit",
             "- (information)", None),
            ("Field weakening: top speed (no load)", _rpm(p["n_fw"]), "rpm", f"{src}, with the d current limit",
             "- (information)", None),
            ("Field weakening: safe speed (back-EMF with the inverter off)", _rpm(p["n_safe"]), "rpm",
             f"line-to-line back-EMF peak = {SAFE_REL:.0%} of the {VDC_OVERVOLTAGE:.0f} V overvoltage threshold",
             "- (information)", None)]


def warnings(enabled: bool, p: Dict[str, float], speed_max: float, v_rated: float) -> List[str]:
    """the speed range of the generated project against the voltage (without / with field weakening) and the safe speed"""
    w: List[str] = []
    n_base, n_fw, n_safe = p["n_base"], p["n_fw"], p["n_safe"]
    if not enabled:
        if math.isfinite(n_base) and speed_max > n_base / VOLT_RATIO:
            w.append(f"maximum speed {speed_max:.0f} rpm is above the no-load speed {n_base / VOLT_RATIO:.0f} rpm the rated "
                     f"voltage {v_rated:.1f} V allows (back-EMF = voltage limit, no field weakening): the motor stops "
                     "accelerating where the voltage runs out - enable the field weakening (rotor position selection) or "
                     "lower the rated speed")
        return w
    if math.isfinite(n_base) and speed_max <= n_base:
        w.append(f"field weakening enabled, but the maximum speed {speed_max:.0f} rpm is below the base speed {n_base:.0f} rpm "
                 "at no load: it only acts under load (raise the rated speed for more speed range)")
    if math.isfinite(n_fw) and speed_max > n_fw:
        w.append(f"maximum speed {speed_max:.0f} rpm is above the top speed {n_fw:.0f} rpm the field weakening reaches at no "
                 f"load with {p['id_max']:.1f} A of d current: the motor stops accelerating there")
    if math.isfinite(n_safe) and speed_max > n_safe:
        w.append(f"CAUTION: maximum speed {speed_max:.0f} rpm is above the safe speed {n_safe:.0f} rpm - if the inverter is "
                 f"switched off there (fault), the back-EMF charges the bus above the {VDC_OVERVOLTAGE:.0f} V overvoltage "
                 "threshold (board, supply and capacitors at risk); lower the rated speed")
    return w


def info_text(enabled: bool, p: Dict[str, float], speed_max: float) -> str:
    """one line for the rotor position selection tab"""
    s = (f"base speed {_rpm(p['n_base'])} rpm (no load), with field weakening up to {_rpm(p['n_fw'])} rpm "
         f"(d current up to {p['id_max']:.1f} A), safe speed {_rpm(p['n_safe'])} rpm; maximum speed of the project "
         f"{speed_max:.0f} rpm")
    return s if enabled else "off - " + s

