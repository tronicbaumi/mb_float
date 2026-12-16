"""
test_modulation.py -- the modulation schemes of the generated firmware (MCF_MODULATION, mcf_motor.c ZeroSequence, transcribed in
modulation.zero_sequence), without hardware:

  * every scheme over one electrical revolution at the largest linear voltage (vLimit of the firmware) and at 30 %: the
    duties stay in the duty window, the line-to-line voltages are those of the reference (only the zero sequence differs)
  * the shape of each scheme: flat top / bottom always one phase at the upper / lower duty limit; third harmonic = V (cos x
    - cos 3x / 6); 60 deg flat clamps each phase 60 deg around its peak; Schoerner 60 deg from the peak on
  * the export: MCF_MODULATION in mcf_config_m1.h, a wrong number refused, and (unless --nobuild) the XC-DSC build of a
    project with the Schoerner scheme + field weakening

    python test_modulation.py [--nobuild]
"""
import math
import os
import re
import sys
import tempfile

import fw_export
import modulation
from mc_tuner_core import VLIM_PER_VDC

OK = True
DMIN, DMAX = 129 / 5000.0, 4666 / 5000.0


def check(cond, text):
    global OK
    print(("ok    " if cond else "FAIL  ") + text)
    OK = OK and bool(cond)


def duties(num, theta, amp, vdc):
    al, be = amp * math.cos(theta), amp * math.sin(theta)
    v = [al, -0.5 * al + math.sqrt(3) / 2 * be, -0.5 * al - math.sqrt(3) / 2 * be]
    vcm = modulation.zero_sequence(num, al, be, vdc, DMIN, DMAX)
    return [0.5 + (x - vcm) / vdc for x in v], v, vcm


def main():
    build = "--nobuild" not in sys.argv
    vdc = 24.0
    vlim = VLIM_PER_VDC * vdc
    n = 3600
    eps = 1e-9
    for sid, num, label, _t in modulation.SCHEMES:
        worst_win, worst_ll = 0.0, 0.0
        for amp in (vlim, 0.3 * vlim):
            for k in range(n):
                th = 2 * math.pi * k / n
                d, v, _ = duties(num, th, amp, vdc)
                worst_win = max(worst_win, DMIN - min(d), max(d) - DMAX)
                for i, j in ((0, 1), (1, 2), (2, 0)):
                    worst_ll = max(worst_ll, abs((d[i] - d[j]) * vdc - (v[i] - v[j])))
        check(worst_win <= eps and worst_ll < 1e-9,
              f"{label:<26} duties within {DMIN:.4f} ... {DMAX:.4f} (excess {max(worst_win, 0):.1e}), line voltages exact "
              f"(error {worst_ll:.1e} V)")

    def phase_a_clamped(num, amp=vlim):
        """angles [deg] at which phase a sits at the upper (+1) / lower (-1) duty limit"""
        out = {}
        for k in range(360):
            d, _, _ = duties(num, math.radians(k + 0.5), amp, vdc)
            out[k] = 1 if abs(d[0] - DMAX) < 1e-9 else (-1 if abs(d[0] - DMIN) < 1e-9 else 0)
        return out

    # flat top / bottom: one phase always at the limit
    ok_t = all(abs(max(duties(1, math.radians(k), 0.6 * vlim, vdc)[0]) - DMAX) < 1e-12 for k in range(360))
    ok_b = all(abs(min(duties(2, math.radians(k), 0.6 * vlim, vdc)[0]) - DMIN) < 1e-12 for k in range(360))
    check(ok_t and ok_b, "flat top: the largest duty is always the upper limit; flat bottom: the smallest the lower limit")
    ca = phase_a_clamped(1)
    check([k for k, s in ca.items() if s == 1] == list(range(-60 % 360, 360)) + list(range(0, 60)) or
          sorted(k for k, s in ca.items() if s == 1) == sorted(list(range(300, 360)) + list(range(0, 60))),
          "flat top: phase a clamped 120 deg around its positive peak (-60 ... 60 deg)")
    # third harmonic
    err = 0.0
    for k in range(720):
        th = math.radians(k / 2)
        d, v, vcm = duties(3, th, 0.8 * vlim, vdc)
        err = max(err, abs((v[0] - vcm) - 0.8 * vlim * (math.cos(th) - math.cos(3 * th) / 6)))
    check(err < 1e-9, f"third harmonic: phase a = V (cos x - cos 3x / 6) (error {err:.1e} V)")
    # 60 deg flat (DPWM1)
    ca = phase_a_clamped(4)
    top = sorted(k for k, s in ca.items() if s == 1)
    bot = sorted(k for k, s in ca.items() if s == -1)
    check(top == sorted(list(range(330, 360)) + list(range(0, 30))) and bot == list(range(150, 210)),
          "60 deg flat: phase a at the upper limit -30 ... 30 deg, at the lower limit 150 ... 210 deg")
    # Schoerner (DPWM0): 30 deg later
    ca = phase_a_clamped(5)
    top = sorted(k for k, s in ca.items() if s == 1)
    bot = sorted(k for k, s in ca.items() if s == -1)
    check(top == list(range(0, 60)) and bot == list(range(180, 240)),
          f"Schoerner: phase a at the upper limit 0 ... 60 deg, at the lower limit 180 ... 240 deg "
          f"(got {top[:1]}...{top[-1:]}, {bot[:1]}...{bot[-1:]})")
    # every phase clamped 1/3 of the time in the discontinuous schemes
    for num, name in ((1, "flat top"), (2, "flat bottom"), (4, "60 deg flat"), (5, "Schoerner")):
        n_cl = sum(1 for s in phase_a_clamped(num).values() if s != 0)
        check(n_cl == 120, f"{name}: phase a clamped {n_cl} of 360 deg")

    # export
    row = modulation.export_row("schoerner")
    check(row[4] == "MCF_MODULATION" and row[5] == 5.0, f"export row: {row[0]} = {row[1]} ({row[3]})")
    check(modulation.export_row("bogus")[5] == 0.0, "unknown id: SVM")
    base = dict(MCF_IQ_MAX=9.01, MCF_FAULT_I_MAG=10.8, MCF_FAULT_I_PEAK=22.0)
    try:
        fw_export.check_updates(dict(base, MCF_MODULATION=7.0))
        check(False, "MCF_MODULATION = 7 refused")
    except ValueError:
        check(True, "MCF_MODULATION = 7 refused")
    tmp = tempfile.mkdtemp(prefix="mc_mod_")
    upd = dict(base, MCF_MODULATION=5.0, MCF_FW_ENABLE=1.0, MCF_FW_VOLT_RATIO=0.92, MCF_FW_BW=157.08, MCF_FW_ID_MAX=4.5)
    res = fw_export.export_project(tmp, "mod_schoerner", upd, log=lambda *_: None)
    with open(os.path.join(res.project_dir, "mcf", "mcf_config_m1.h"), encoding="utf-8") as fh:
        m = re.search(r"#define MCF_MODULATION\s+([0-9.]+)f", fh.read())
    check(m is not None and float(m.group(1)) == 5.0, f"mcf_config_m1.h: MCF_MODULATION {m.group(1) if m else '?'}")
    if build:
        good, out = fw_export.build_project(res.project_dir, log=lambda *_: None)
        warn = [ln for ln in out.splitlines() if "mcf_motor" in ln and ("warning" in ln or "error" in ln)]
        check(good and not warn, f"XC-DSC build (Schoerner + field weakening) {'OK' if good else 'FAILED'} {warn[:3]}")
    print("PASS" if OK else "FAILED")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
