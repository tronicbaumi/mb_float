"""
test_hw_pwm_export.py -- generated projects at several PWM frequencies ON THE BOARD, motor stopped (nothing turns)

    python test_hw_pwm_export.py COM23 [--khz 20,60,10,2] [--keep] [--set MCF_RS=0.211 ...] [--run RPM]

For every frequency: export (parameters of the source project mb_float.X) + build, load it with the boot loader, then
over X2Cscope:
  * pwm_frequency / control_frequency (the build's own values) = the requested frequency (rounded to whole PWM counts) /
    the control rate (every PWM period up to 30 kHz, every 2nd above)
  * the ISR period in profiling-timer ticks: proportional to 1 / control rate (against the first build) - the PWM / ADC
    trigger (postscaler) / interrupt chain runs at the new rate
  * cpu_load of the stopped motor (offset calibration done) well below 100 %
  * state STOPPED, no fault, DC-link voltage plausible
--run RPM (the MOTOR TURNS): then a closed-loop run over the remote command at RPM for 3 s - state RUNNING, speed
within 10 %, no fault, the peak cpu_load (cpu_load_max) of every control step while running below 85 % - and a stop.  --set: values of the export table (firmware units, e.g. the
measured R / L and gains of the attached motor).
At the end the tuner harness mb_float.X is loaded again (--keep: the last build stays on the board).
"""
from __future__ import annotations

import argparse
import glob
import logging
import os
import sys
import tempfile
import time

import boot_image
import boot_update
import fw_export

MOTOR_STOPPED, MOTOR_RUNNING, MOTOR_FAULT = 1, 3, 5


def _names(path: str) -> list:
    """pyx2cscope flattens arrays of structs: mcf.motor[0].sys.state is mcf.motor.sys.state[0]"""
    if path.startswith("mcf.motor."):
        return [path + "[0]", path.replace("mcf.motor.", "mcf.motor[0].", 1)]
    return [path]


class Target:
    """X2Cscope variables of a generated project by short key"""
    VARS = {"f": "pwm_frequency", "fc": "control_frequency", "load": "cpu_load", "loadmax": "cpu_load_max", "per": "mcf.motor.sys.isrPeriodTicks", "isr": "mcf.motor.sys.isrTicks",
            "state": "mcf.motor.sys.state", "faults": "mcf.motor.sys.faults", "vdc": "mcf.motor.meas.vdc",
            "rpm": "mcf.motor.ctl.rpmEst", "iq": "mcf.motor.meas.idq.q", "remote": "mcf.motor.cmd.remote",
            "run": "mcf.motor.cmd.runRemote", "ref": "mcf.motor.cmd.speedRefRpmRemote", "clear": "mcf.motor.cmd.clearFault",
            "hfifb": "mcf.motor.hfi.fallbacks", "hfierr": "mcf.motor.hfi.error", "hfianiso": "mcf.motor.hfi.aniso"}

    def __init__(self, port: str, elf: str):
        from pyx2cscope.x2cscope import X2CScope
        logging.getLogger().setLevel(logging.ERROR)
        self.x = X2CScope(port=port, elf_file=elf, baud_rate=115200)
        self.v = {}
        for key, path in self.VARS.items():
            for n in _names(path):
                try:
                    var = self.x.get_variable(n)
                except Exception:                                      # noqa: BLE001
                    var = None
                if var is not None:
                    self.v[key] = var
                    break

    def get(self, key):
        return self.v[key].get_value() if key in self.v else None

    def set(self, key, value):
        self.v[key].set_value(value)

    def sample(self, keys, n=5, dt=0.1) -> dict:
        out = {k: [] for k in keys if k in self.v}
        for _ in range(n):
            for k in out:
                out[k].append(self.get(k))
            time.sleep(dt)
        return out

    def close(self):
        try:
            self.x.disconnect()
        except Exception:                                              # noqa: BLE001
            pass


def run_test(tg: Target, khz: float, rpm: float, check, ts_us: float):
    """closed loop at rpm for 3 s over the remote command, then stop"""
    tg.set("loadmax", 0.0)
    tg.set("remote", 1)
    tg.set("ref", float(rpm))
    tg.set("run", 1)
    try:
        t0 = time.time()
        while time.time() - t0 < 6.0 and tg.get("state") != MOTOR_RUNNING and tg.get("state") != MOTOR_FAULT:
            time.sleep(0.1)
        time.sleep(1.5)                             # speed ramp
        v = tg.sample(["state", "rpm", "iq", "load", "isr", "per", "faults"], n=15, dt=0.1)
        peak = tg.get("loadmax")                    # peak of every control step since the start
    finally:
        tg.set("run", 0)
    if "hfifb" in tg.v:                             # HFI build: did the start use HFI (no fallback to I-f)?
        fb = tg.get("hfifb")
        check(fb == 0, f"{khz:g} kHz run: HFI start without fallback (fallbacks {fb}, error {tg.get('hfierr')}, "
                       f"saliency {tg.get('hfianiso'):.3f})")
    st, rp, flt = v["state"], v["rpm"], v["faults"]
    check(all(s_ == MOTOR_RUNNING for s_ in st) and all(f_ == 0 for f_ in flt),
          f"{khz:g} kHz run: state {sorted(set(st))} (3 = RUNNING), faults {sorted(set(flt))}")
    mean = sum(rp) / len(rp)
    ripple = max(rp) - min(rp)
    check(abs(mean - rpm) < 0.1 * abs(rpm), f"{khz:g} kHz run: speed {mean:.0f} rpm (ref {rpm:.0f}), spread {ripple:.0f} rpm, "
                                             f"iq {sum(v['iq']) / len(v['iq']):.2f} A")
    check(peak < 85.0, f"{khz:g} kHz run: cpu_load {sum(v['load']) / len(v['load']):.1f} % while running, peak "
                       f"{peak:.1f} % = {peak / 100 * ts_us:.2f} us of the {ts_us:.2f} us control period")
    t0 = time.time()
    while time.time() - t0 < 35.0 and tg.get("state") not in (MOTOR_STOPPED, MOTOR_FAULT):
        time.sleep(0.2)
    check(tg.get("state") == MOTOR_STOPPED and tg.get("faults") == 0, f"{khz:g} kHz run: stopped again without fault")
    tg.set("remote", 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("--khz", default="20,60,10,2", help="PWM frequencies [kHz], the first is the reference of the tick ratio")
    ap.add_argument("--keep", action="store_true", help="leave the last build on the board")
    ap.add_argument("--set", action="append", default=[], metavar="MACRO=VALUE", help="export table value (firmware unit)")
    ap.add_argument("--run", type=float, default=0.0, metavar="RPM", help="closed-loop run at this speed (the motor turns)")
    a = ap.parse_args()
    table = {}
    for kv in a.set:
        k, v = kv.split("=", 1)
        table[k.strip()] = float(v)
    out_dir = os.path.join(tempfile.gettempdir(), "mc_pwm_hw")
    ok = True

    def check(cond, text):
        nonlocal ok
        ok &= bool(cond)
        print(("ok    " if cond else "FAIL  ") + text, flush=True)

    hal = fw_export.read_pwm_hal(fw_export.DEFAULT_SOURCE_PROJECT)
    ref = None                                      # (frequency, ISR period ticks) of the first build
    elfs = []
    for khz in [float(s) for s in a.khz.split(",") if s.strip()]:
        f_req = khz * 1e3
        name = f"pwm{khz:g}k".replace(".", "_")
        res = fw_export.export_project(out_dir, name, dict(table, **{fw_export.PWM_MACRO: f_req}), overwrite=True,
                                       log=lambda t: None)
        for n in res.notes:
            print("    note: " + n)
        good, outp = fw_export.build_project(res.project_dir, log=lambda t: None)
        check(good and os.path.exists(res.bin_path), f"{khz:g} kHz: export + build ({res.project_dir})")
        if not good:
            print(outp[-1500:])
            continue
        elf = os.path.splitext(res.bin_path)[0] + ".elf"
        elfs.append(elf)
        img, _info = boot_image.load_image(res.bin_path)
        prev = glob.glob(os.path.join(out_dir, "*", "out", "*", "*.elf"))    # whatever an earlier run left on the board
        verified = boot_update.program_application(a.port, img, candidates=elfs + prev, log=lambda t: print("    " + t))
        check(verified, f"{khz:g} kHz: loaded with the boot loader, the new firmware answers")
        if not verified:
            continue
        time.sleep(1.5)                             # offset calibration, bootstrap: INIT -> STOPPED
        tg = Target(a.port, elf)
        try:
            v = tg.sample(["f", "fc", "load", "per", "isr", "state", "faults", "vdc"])
            if a.run:
                run_test(tg, khz, a.run, check, 1e6 / fw_export.pwm_hal_for(f_req, hal).ctrl_freq)
        finally:
            tg.close()
        exp = fw_export.pwm_hal_for(f_req, hal)
        f_exp = exp.ctrl_freq                        # the interrupt rate
        f_fw, fc_fw = v.get("f", [float("nan")])[-1], v.get("fc", [float("nan")])[-1]
        check(abs(f_fw - exp.freq) < 1.0 and abs(fc_fw - f_exp) < 1.0,
              f"{khz:g} kHz: pwm_frequency {f_fw:.1f} Hz, control_frequency {fc_fw:.1f} Hz (expected {exp.freq:.1f} / {f_exp:.1f})")
        per = sorted(v.get("per", [0]))[len(v.get("per", [0])) // 2]
        isr = max(v.get("isr", [0]))
        load = max(v.get("load", [float("nan")]))
        if ref is None:
            ref = (f_exp, per)
            check(per > 0, f"{khz:g} kHz: ISR period {per} profiling ticks (reference), ISR step {isr} ticks")
        else:
            want = ref[1] * ref[0] / f_exp
            if want >= 65536:                       # 16-bit profiling counter: the period wraps
                check(abs(per - want % 65536) <= 0.01 * want, f"{khz:g} kHz: ISR period {per} ticks (= {want:.0f} mod 65536, "
                                                               "16-bit counter wrapped)")
            else:
                check(abs(per - want) <= 0.01 * want, f"{khz:g} kHz: ISR period {per} ticks (expected {want:.0f}: the "
                                                      "interrupt runs at the control rate)")
            t_isr_us = isr / (ref[1] * ref[0]) * 1e6
            print(f"      ISR step {isr} ticks = {t_isr_us:.2f} us of {1e6 / f_exp:.2f} us")
        check(load < 70.0, f"{khz:g} kHz: cpu_load {load:.1f} % (motor stopped)")
        st, flt = v.get("state", [None])[-1], v.get("faults", [None])[-1]
        check(st == MOTOR_STOPPED and flt == 0, f"{khz:g} kHz: state {st} (1 = STOPPED), faults 0x{(flt or 0):04X}")
        vdc = v.get("vdc", [float("nan")])[-1]
        check(5.0 < vdc < 60.0, f"{khz:g} kHz: DC link {vdc:.2f} V")
    if not a.keep:
        h = boot_update.default_application_image()
        img, _info = boot_image.load_image(h)
        check(boot_update.program_application(a.port, img, candidates=elfs + glob.glob(os.path.join(out_dir, "*", "out", "*", "*.elf")),
                                              log=lambda t: None),
              f"harness loaded again: {h}")
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
