"""
test_pwm_export.py -- PWM frequency of the generated project (export table row MCF_PWM_FREQ_HZ, fw_export.pwm_adapt),
no board needed:

  * pwm_adapt: control divider (every PWM period up to 30 kHz, every 2nd above), timing macros, values counted in control
    cycles keep their duration, current PI limited at a low control rate (zero at R/L kept), square-wave HFI -> sine
    away from the 20 kHz timing, nothing changes at the source rate
  * check_updates: 2 ... 60 kHz
  * export_project at 2 / 20 / 45 / 60 kHz (HFI compiled in): hal_params.h, pwm.c, mcf_config_m1.h, mcf_app_config.h,
    parameters.json, README, and an XC-DSC build of each (with the boot loader check)
  * the export table of the web GUI engine: the row, the edit in kHz, the range check

    python test_pwm_export.py [--nobuild]
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import sys
import tempfile

import boot_compat
import fw_export
import fw_source

ok = True


def check(cond, text):
    global ok
    ok &= bool(cond)
    print(("ok    " if cond else "FAIL  ") + text, flush=True)


def macro(text: str, name: str) -> str:
    m = re.search(rf"^#define\s+{name}\s+(\S+)", text, re.M)
    return m.group(1) if m else ""


def main() -> int:
    build = "--nobuild" not in sys.argv
    src = fw_source.FirmwareSource()
    hal = fw_export.read_pwm_hal(fw_export.DEFAULT_SOURCE_PROJECT)
    check(abs(hal.freq - 20000.0) < 1e-6 and hal.period == 5000, f"source project: {hal.freq:.0f} Hz, {hal.period} counts")
    check(src.value(fw_export.PWM_MACRO) == 20000.0 and abs(src.value("MCF_VEL_LOOP_DIV") - 20) < 1e-9,
          "mcf_config.h: MCF_PWM_FREQ_HZ 20 kHz, MCF_VEL_LOOP_DIV readable (20u)")

    # ---- divider / timing
    for f, div in ((2000, 1), (20000, 1), (30000, 1), (30500, 2), (45000, 2), (60000, 2)):
        h = fw_export.pwm_hal_for(f, hal)
        check(h.div == div and h.ctrl_freq <= fw_export.CONTROL_MAX_HZ * 1.005,
              f"{f / 1e3:g} kHz: control divider {h.div}, control {h.ctrl_freq:.0f} Hz, duty {h.min_duty} ... {h.max_duty} of {h.period}")
    base = {"MCF_KP_ID": 0.8344, "MCF_KI_ID": 1332.7, "MCF_KP_IQ": 1.1341, "MCF_KI_IQ": 1332.7, "MCF_LD": 132.8e-6,
            "MCF_LQ": 180.5e-6, "MCF_KP_W": 0.0141, "MCF_KI_W": 0.235, "MCF_KE_MECH": 0.0368, "MCF_POLE_PAIRS": 4.0,
            "MCF_HFI_ENABLE": 1.0, "MCF_HFI_INJ_MODE": 0.0, "MCF_HFI_VH": 4.8, "MCF_HFI_FH": 3000.0,
            "MCF_QEI_SPEED_CYCLES": 100.0, "MCF_HFI_PULSE_CYCLES": 2.0, "MCF_HFI_PULSE_V": 3.4}
    m, notes, h = fw_export.pwm_adapt(base, 20000.0, src, hal)
    check(not notes and all(m[k] == v for k, v in base.items()), "20 kHz: nothing adapted")
    m, notes, h = fw_export.pwm_adapt(base, 2000.0, src, hal, inertia=3e-5)
    check(abs(m["MCF_TS"] - 5e-4) < 1e-12 and m["MCF_VEL_LOOP_DIV"] == 2 and m["MCF_PLL_LS_DECIM"] == 2,
          "2 kHz: Ts 500 us, speed loop every 2 cycles, low-speed di/dt over 2 samples")
    wc = m["MCF_KP_IQ"] / base["MCF_LQ"]
    check(abs(wc * 1.5 * 5e-4 - math.radians(30)) < 1e-6, f"2 kHz: current crossover {wc / 2 / math.pi:.0f} Hz (30 deg delay lag)")
    check(abs(m["MCF_KI_IQ"] / m["MCF_KP_IQ"] - base["MCF_KI_IQ"] / base["MCF_KP_IQ"]) < 1e-6, "2 kHz: PI zero R/L kept")
    check(m["MCF_QEI_SPEED_CYCLES"] == 10 and m["MCF_HFI_PULSE_CYCLES"] == 1 and abs(m["MCF_HFI_PULSE_V"] - 3.4 * 2 / 10) < 1e-9,
          "2 kHz: QEI window 10 cycles (5 ms), HFI pulse 1 cycle at the same volt-seconds")
    check(m["MCF_HFI_INJ_MODE"] == 1.0 and m["MCF_HFI_FH"] == 400.0, "2 kHz: square-wave HFI -> sine, carrier 400 Hz (f / 5)")
    m, notes, h = fw_export.pwm_adapt(base, 60000.0, src, hal)
    check(h.div == 2 and abs(m["MCF_TS"] - 2 * (2 * 1667 / 200e6)) < 1e-12 and m["MCF_VEL_LOOP_DIV"] == 30,
          f"60 kHz: Ts {m['MCF_TS'] * 1e6:.2f} us (2 PWM periods), speed loop every 30 cycles")
    check(m["MCF_KP_IQ"] == base["MCF_KP_IQ"], "60 kHz: current PI unchanged (more phase margin)")
    check(any("longer than the PWM period" in n for n in notes), "60 kHz: HFI warning (control step longer than the PWM period)")
    m, notes, h = fw_export.pwm_adapt(base, 40000.0, src, hal)
    check(h.div == 2 and m["MCF_HFI_INJ_MODE"] == 1.0, "40 kHz (20 kHz control, every 2nd period): square wave -> sine")

    # ---- range
    for f, good in ((1999.0, False), (2000.0, True), (60000.0, True), (60001.0, False)):
        try:
            fw_export.check_updates({fw_export.PWM_MACRO: f, "MCF_FAULT_I_PEAK": 22.0})
            res = True
        except ValueError:
            res = False
        check(res == good, f"check_updates {f:.0f} Hz: {'accepted' if res else 'refused'}")

    # ---- generated projects
    tmp = tempfile.mkdtemp(prefix="pwmexp_")
    try:
        for f in (2000.0, 20000.0, 45000.0, 60000.0):
            name = f"p{int(f / 1000)}k"
            upd = dict(base, MCF_PWM_FREQ_HZ=f, MCF_HFI_HANDOVER_RPM=480.0, MCF_HFI_RETURN_RPM=360.0)
            res = fw_export.export_project(tmp, name, upd, log=lambda t: None)
            p = res.project_dir
            h = fw_export.pwm_hal_for(f, hal)
            hp = open(os.path.join(p, fw_export.HAL_PARAMS_FILE), encoding="utf-8").read()
            pw = open(os.path.join(p, fw_export.PWM_DRIVER_FILE), encoding="utf-8").read()
            cfg = open(os.path.join(p, "mcf", "mcf_config_m1.h"), encoding="utf-8").read()
            app = open(os.path.join(p, "mcf", "mcf_app_config.h"), encoding="utf-8").read()
            check(macro(hp, "HAL_PARAM_PWM_PERIOD_COUNTS") == str(h.period) and
                  macro(hp, "HAL_PARAM_MAX_DUTY_COUNTS") == str(h.max_duty), f"{name}: hal_params.h period {h.period}, max duty {h.max_duty}")
            check(f"MPER = 0x{(h.period - 1) << 4:X}UL;" in pw, f"{name}: pwm.c MPER")
            ts = float(macro(cfg, "MCF_TS").rstrip("f"))
            check(abs(ts - h.div / h.freq) < 1e-9 and macro(cfg, "MCF_PWM_PERIOD_COUNTS") == f"{float(h.period)}f",
                  f"{name}: MCF_TS {ts * 1e6:.2f} us, MCF_PWM_PERIOD_COUNTS {h.period}")
            check(macro(cfg, "MCF_VEL_LOOP_DIV").endswith("u") and macro(cfg, "MCF_PLL_LS_DECIM") == macro(app, "MCF_LS_DECIM"),
                  f"{name}: integer macros stay integer, MCF_PLL_LS_DECIM = MCF_LS_DECIM ({macro(app, 'MCF_LS_DECIM')})")
            check(macro(app, "MCF_APP_CTRL_DIV") == f"{h.div}u", f"{name}: MCF_APP_CTRL_DIV {h.div}")
            js = json.load(open(os.path.join(p, "parameters.json"), encoding="utf-8"))
            check(js["motors"][0]["macros"]["MCF_KP_IQ"] == base["MCF_KP_IQ"] and abs(js["pwm_hz"] - h.freq) < 1e-6,
                  f"{name}: parameters.json keeps the table values, pwm_hz {js['pwm_hz']:.0f}")
            check(f"{h.freq / 1e3:.3f} kHz" in open(os.path.join(p, "README.md"), encoding="utf-8").read(), f"{name}: README")
            if build:
                good, out = fw_export.build_project(p, log=lambda t: None)
                mem = [ln.strip() for ln in out.splitlines() if "program" in ln and "memory used" in ln]
                check(good and os.path.exists(res.bin_path), f"{name}: XC-DSC build {'OK' if good else 'FAILED'} {mem[:1]}")
                if not good:
                    print(out[-2000:])
                else:
                    errs, _notes = boot_compat.check_project(p)
                    check(not errs, f"{name}: boot loader compatible {errs or ''}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- the export table of the web GUI engine (protocol, simulator settings file)
    from test_server_sim import Client
    c = Client()
    try:
        ctx = {"motor": {"pole_pairs": 4, "rated_current": 8.0, "rated_voltage": 24.0, "rated_speed_rpm": 3200.0}}
        rows = {r["macro"]: r for r in c.call("export.rows", ctx=ctx)["rows"]}
        r = rows.get(fw_export.PWM_MACRO)
        check(r is not None and r["value"] == "20.0" and r["unit"] == "kHz" and r["editable"],
              f"export table: row '{r and r['name']}' {r and r['value']} {r and r['unit']}, editable")
        t = c.call("export.set_value", ctx=ctx, macro=fw_export.PWM_MACRO, text="60")
        r = {x["macro"]: x for x in t["rows"]}[fw_export.PWM_MACRO]
        check(not t["error"] and r["value"] == "60" and r["edited"], "export table: 60 kHz entered (kHz)")
        check(c.call("export.macros", ctx=ctx)[fw_export.PWM_MACRO] == 60000.0, "export.macros: MCF_PWM_FREQ_HZ 60000")
        w = c.call("export.warnings", ctx=ctx)
        check(any("once per 2 PWM periods" in x for x in w), "export.warnings: what the export adapts (control divider)")
        t = c.call("export.set_value", ctx=ctx, macro=fw_export.PWM_MACRO, text="70")
        check("2 ... 60 kHz" in t["error"], f"export table: 70 kHz refused ({t['error']})")
        t = c.call("export.set_value", ctx=ctx, macro=fw_export.PWM_MACRO, text="20")
        check(not {x["macro"]: x for x in t["rows"]}[fw_export.PWM_MACRO]["edited"], "export table: 20 kHz = back to the default")
    finally:
        c.call("shutdown")
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
