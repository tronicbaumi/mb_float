"""
test_single_shunt.py -- current measurement of the generated firmware (single_shunt.py = fw_template/mcf_shunt.c): edge
shifting and reconstruction over all sectors and modulation schemes against a switching-state model of the DC-link
current; export + build of the generated project with two phases, three phases and single shunt.

    python test_single_shunt.py [--nobuild]
"""
import math
import os
import shutil
import sys
import tempfile

import fw_export
import fw_source
import mplab_project
import single_shunt as ss
from test_modulation import DMAX, DMIN, duties

ok = True
PERIOD = 5000
VDC = 24.0


def check(cond, text):
    global ok
    print(("ok    " if cond else "FAIL  ") + text)
    ok = ok and bool(cond)


def main():
    dmin, dmax = int(DMIN * PERIOD), int(DMAX * PERIOD)
    for num in (0, 3):                       # space vector, third harmonic: the schemes allowed with one shunt
        bad_v = bad_i = total = both = blind = 0
        for amp in (0.0, 0.5, 2.0, 6.0, 10.0, 13.0):
            for k in range(720):
                th = 2 * math.pi * k / 720
                counts = [min(dmax, max(dmin, int(d * PERIOD))) for d in duties(num, th, amp, VDC)[0]]
                p = ss.plan(counts, PERIOD, dmin, dmax)
                bad_v += any(r + f != 2 * c or not (dmin <= f <= dmax and dmin <= r <= dmax)
                             for r, f, c in zip(p["rise"], p["fall"], counts))
                i = [7.0 * math.cos(th - 0.4 - q * 2 * math.pi / 3) for q in range(3)]
                smp = (ss.ibus(p["fall"], p["trig"][0], i), ss.ibus(p["fall"], p["trig"][1], i))
                got = ss.rebuild(smp, p["valid"], p["hi"], p["lo"], expected=i)   # expected = true: any error is the samples
                bad_i += max(abs(a - b) for a, b in zip(got, i)) > 1e-9
                total += 1
                both += p["valid"] == 3
                blind += p["valid"] == 0
        check(not bad_v, f"modulation {num}: average voltage unchanged, edges within the duty limits")
        check(not bad_i and not blind,
              f"modulation {num}: currents rebuilt; both windows {100 * both / total:.1f} %, none {100 * blind / total:.1f} %")
    p = ss.plan([2500, 2500, 2500], PERIOD, dmin, dmax)
    check(p["valid"] == 3, f"zero voltage: both windows by shifting (fall {p['fall']})")
    got = ss.rebuild((0.0, 3.0), 1, 0, 1, expected=(2.0, -1.0, -1.0))
    check(got == [3.0, -1.5, -1.5], "one window: measured phase taken, sum stays zero")

    check("third harmonic" in ss.refusal("single", False, modulation="flattop"), "clamped modulation refused")
    check(ss.refusal("two", True) == "" and ss.refusal("three", False) == "" and ss.refusal("single", False) == "",
          "all three generate")
    check("harness" in ss.refusal("single", True) and "HFI" in ss.refusal("single", False, hfi=True)
          and "one motor" in ss.refusal("three", False, n_motors=2), "refusals")
    check([len(ss.export_rows(m)) for m in ss.IDS] == [1, 1, 3], "rows")

    tmp = tempfile.mkdtemp(prefix="ss_")
    try:
        for name, mode in (("two", 0.0), ("three", 1.0), ("single", 2.0)):
            r = fw_export.export_project(tmp, name, {ss.MODE_MACRO: mode}, log=lambda t: None)
            cfg = fw_source.FirmwareSource(os.path.join(r.project_dir, "mcf", "mcf_config_m1.h"))
            with open(os.path.join(r.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8") as fh:
                app = fh.read()
            check(cfg.value(ss.MODE_MACRO) == mode and f"MCF_SS_BUILD            {int(mode == 2)}u" in app,
                  f"{name}: configuration")
            if "--nobuild" not in sys.argv and mplab_project.find_compiler():
                good, out = fw_export.build_project(r.project_dir, log=lambda t: None)
                check(good, f"{name}: build " + " | ".join(ln.strip() for ln in out.splitlines()
                                                           if "error:" in ln or "warning:" in ln and "mcf_" in ln
                                                           or "Total" in ln and "memory used" in ln)[:600])
        for kw, why in (({ss.MODE_MACRO: 3.0}, "mode 3"), ({ss.MODE_MACRO: 2.0, "MCF_PWM_FREQ_HZ": 40000.0}, "40 kHz"),
                        ({ss.MODE_MACRO: 2.0, "MCF_HFI_ENABLE": 1.0}, "HFI"),
                        ({ss.MODE_MACRO: 2.0, "MCF_MODULATION": 1.0}, "flat top")):
            try:
                fw_export.export_project(tmp, "bad", kw, log=lambda t: None)
                check(False, f"{why} refused")
            except ValueError:
                check(True, f"{why} refused")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
