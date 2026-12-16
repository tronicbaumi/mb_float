"""
test_fieldweak.py -- field weakening of the generated firmware, without hardware:

  1. fieldweak.py: the parameters from the motor (base / top / safe speed, d current limit) and the export rows
  2. the control algorithm of fw_template/mcf_motor.c (PiStep, CurrentLoop with the d-priority voltage circle, VelocityLoop,
     FwMeasure / FwStep - transcribed 1:1) on a PMSM model (dq, Ld / Lq, inertia, viscous load): without field weakening the
     motor stops at the base speed, with it it reaches the command above the base speed with id < 0, |idq| within the
     limit, no oscillation, and id returns to 0 when it slows down
  3. the generated project with MCF_FW_ENABLE = 1: macros, MCF_FW_BUILD; built with XC-DSC (both with and without the
     field weakening) when the compiler is installed (--nobuild skips the builds)

    python test_fieldweak.py [--nobuild]
"""
import math
import os
import re
import sys
import tempfile

import fieldweak
import fw_export
from mc_tuner_core import MCF_RPM_TO_RADS, VLIM_PER_VDC, design_pi, design_speed_pi

OK = True


def check(cond, text):
    global OK
    print(("ok    " if cond else "FAIL  ") + text)
    OK = OK and bool(cond)


# --------------------------------------------------------------------------------------------- the firmware, in Python
class PI:
    def __init__(self, kp, ki, lo=-1e9, hi=1e9):
        self.kp, self.ki, self.integ, self.lo, self.hi = kp, ki, 0.0, lo, hi

    def step(self, ref, meas, ts):                    # mcf_motor.c PiStep
        e = ref - meas
        i = self.integ + self.ki * ts * e
        out = self.kp * e + i
        if out > self.hi:
            out = self.hi
            if e < 0:
                self.integ = i
        elif out < self.lo:
            out = self.lo
            if e > 0:
                self.integ = i
        else:
            self.integ = i
        self.integ = min(max(self.integ, self.lo), self.hi)
        return out


def simulate(motor, fw_on, cmd_profile, t_end, iq_max=9.0, vdc=24.0, load_b=2e-5, j=5e-5, fw_overrides=None):
    """runs the generated firmware's control on a PMSM; returns the trace (every 1 ms) as dict of lists"""
    R, Ld, Lq, psi, pp = motor["r"], motor["ld"], motor["lq"], motor["flux"], motor["pp"]
    ts, vel_div = 50e-6, 20
    vel_ts = ts * vel_div
    p = fieldweak.fw_params(vdc, iq_max, Ld, psi, pp)
    if fw_overrides:
        p.update(fw_overrides)
    kpd, kid = design_pi(R, Ld, 400.0)
    kpq, kiq = design_pi(R, Lq, 400.0)
    pid, piq = PI(kpd, kid), PI(kpq, kiq)
    a = 1.5 * pp * psi * pp / j                      # speed plant: (rad/s el) / s per A
    piw = PI(*design_speed_pi(a, 15.0, 6.0), -iq_max, iq_max)           # speed PI [A per rad/s el], 15 Hz
    vlim = VLIM_PER_VDC * vdc
    inv_flux = 1.0 / psi
    fw = dict(idRef=0.0, u=0.0, iqLim=iq_max)
    id_ = iq = 0.0                                   # plant currents
    wm = 0.0                                         # mech speed [rad/s]
    vd_app = vq_app = 0.0                            # voltage applied (one control cycle delay)
    omega_cmd = 0.0
    idq_ref = [0.0, 0.0]
    accel_el = 2000.0 * pp * vel_ts                  # speed reference slew per speed-loop period
    sub = 5
    dt = ts / sub
    out = {k: [] for k in ("t", "rpm", "cmd", "id", "iq", "u", "imag")}
    n = int(t_end / ts)
    for k in range(n):
        t = k * ts
        we = wm * pp
        # ---- speed loop + field weakening (every 20th cycle) ----
        if k % vel_div == 0:
            # FwStep
            w = abs(we)
            idv = fw["idRef"]
            if fw_on:
                wbase = vlim * inv_flux
                idmax = min(max(p["id_max"], 0.0), 0.95 * iq_max)
                ratio = min(max(p["volt_ratio"], 0.5), 0.99)
                err = 1.0 if w < 0.3 * wbase else ratio - fw["u"]
                wsched = w if w > 0.5 * wbase else 0.5 * wbase
                gain = p["bw"] * vlim / (wsched * Ld) * vel_ts
                idv = min(max(idv + gain * err, -idmax), 0.0)
            else:
                idv = 0.0
            fw["idRef"] = idv
            fw["iqLim"] = math.sqrt(max(iq_max * iq_max - idv * idv, 0.0))
            # VelocityLoop
            target = cmd_profile(t) * MCF_RPM_TO_RADS * pp
            omega_cmd += min(max(target - omega_cmd, -accel_el), accel_el)
            piw.lo, piw.hi = -fw["iqLim"], fw["iqLim"]
            idq_ref = [fw["idRef"], piw.step(omega_cmd, we, vel_ts)]
        # ---- current loop (measured currents of this cycle) ----
        pid.lo, pid.hi = -vlim, vlim
        vd = pid.step(idq_ref[0], id_, ts)
        vqmax = math.sqrt(max(vlim * vlim - vd * vd, 0.0))
        piq.lo, piq.hi = -vqmax, vqmax
        vq = piq.step(idq_ref[1], iq, ts)
        u = math.hypot(vd, vq) / vlim                # FwMeasure
        fw["u"] += 0.1 * (u - fw["u"])
        # ---- plant: the voltage of the previous cycle acts during this one ----
        for _ in range(sub):
            we = wm * pp
            did = (vd_app - R * id_ + we * Lq * iq) / Ld
            diq = (vq_app - R * iq - we * (Ld * id_ + psi)) / Lq
            id_ += did * dt
            iq += diq * dt
            torque = 1.5 * pp * (psi * iq + (Ld - Lq) * id_ * iq)
            wm += (torque - load_b * wm) / j * dt
        vd_app, vq_app = vd, vq
        if k % vel_div == 0:
            out["t"].append(t)
            out["rpm"].append(wm / MCF_RPM_TO_RADS)
            out["cmd"].append(cmd_profile(t))
            out["id"].append(id_)
            out["iq"].append(iq)
            out["u"].append(fw["u"])
            out["imag"].append(math.hypot(id_, iq))
    return out, p


def window(tr, key, t0, t1):
    return [v for t, v in zip(tr["t"], tr[key]) if t0 <= t <= t1]


def main():
    build = "--nobuild" not in sys.argv
    # ------------------------------------------------------------------ 1. parameters
    act57 = dict(r=0.241, ld=102e-6, lq=132.5e-6, flux=9.2823e-3, pp=4)
    p = fieldweak.fw_params(24.0, 9.01, act57["ld"], act57["flux"], 4)
    vlim = VLIM_PER_VDC * 24.0
    check(abs(p["n_base"] - 0.92 * vlim / act57["flux"] / (MCF_RPM_TO_RADS * 4)) < 1e-6,
          f"ACT57BLF02 at 24 V: base speed {p['n_base']:.0f} rpm, top speed {p['n_fw']:.0f} rpm, safe {p['n_safe']:.0f} rpm, "
          f"id max {p['id_max']:.2f} A, flux/Ld {p['i_char']:.0f} A")
    check(abs(p["id_max"] - 0.5 * 9.01) < 1e-9 and p["n_fw"] > p["n_base"], "d current limit = 50 % of the current limit")
    drone = fieldweak.fw_params(24.0, 9.0, 5.5e-6, 0.876e-3, 7)
    check(drone["id_max"] == 4.5 and math.isfinite(drone["n_fw"]), f"drone motor: top speed {drone['n_fw']:.0f} rpm")
    big = fieldweak.fw_params(24.0, 9.0, 2e-3, 9.28e-3, 4)
    check(abs(big["id_max"] - 0.9 * 9.28e-3 / 2e-3) < 1e-9 and big["n_fw"] > 5 * big["n_base"],
          f"large Ld: d current limited by 90 % of flux / Ld ({big['id_max']:.2f} A), top speed {big['n_fw']:.0f} rpm")
    rows = fieldweak.export_rows(True, p)
    macros = {r[4]: r[5] for r in rows if r[5] is not None}
    check(set(macros) == set(fw_export.FW_KEYS), f"export rows: {sorted(macros)}")
    check(fieldweak.export_rows(False, p) == [("Field weakening", "0", "", "rotor position selection: off", "MCF_FW_ENABLE", 0.0)],
          "off: only MCF_FW_ENABLE = 0")
    w = fieldweak.warnings(False, p, 4000.0, 24.0)
    check(len(w) == 1 and "enable the field weakening" in w[0], "off, rated speed above the no-load speed: warning")
    w = fieldweak.warnings(True, p, p["n_safe"] + 100, 24.0)
    check(any(x.startswith("CAUTION") for x in w), "above the safe speed: CAUTION")
    try:
        fw_export.check_fw(dict(macros, MCF_FW_VOLT_RATIO=1.2))
        check(False, "a voltage ratio of 1.2 is refused")
    except ValueError:
        check(True, "a voltage ratio of 1.2 is refused")

    # ------------------------------------------------------------------ 2. the algorithm on a motor model
    # a motor with a useful field weakening range at 24 V (Ld large enough): base ~2830 rpm, top ~3500 rpm
    mot = dict(r=0.24, ld=400e-6, lq=400e-6, flux=9.28e-3, pp=4)
    pm = fieldweak.fw_params(24.0, 9.0, mot["ld"], mot["flux"], 4)
    n_cmd = pm["n_base"] + 0.35 * (pm["n_fw"] - pm["n_base"])      # in the range where the d current regulates
    print(f"model motor: base {pm['n_base']:.0f} rpm, top {pm['n_fw']:.0f} rpm, command {n_cmd:.0f} rpm")

    def profile(t):
        return n_cmd if t < 1.6 else 1200.0
    tr_off, _ = simulate(mot, False, profile, 1.5)
    top_off = max(window(tr_off, "rpm", 1.2, 1.5))
    check(top_off < pm["n_base"] / 0.92 * 1.01, f"without field weakening the speed stops at {top_off:.0f} rpm "
                                               f"(no-load voltage limit {pm['n_base'] / 0.92:.0f} rpm)")
    tr, _ = simulate(mot, True, profile, 2.6)
    rpm_end = window(tr, "rpm", 1.3, 1.55)
    id_end = window(tr, "id", 1.3, 1.55)
    mean = sum(rpm_end) / len(rpm_end)
    check(abs(mean - n_cmd) < 0.01 * n_cmd, f"with field weakening: {mean:.0f} rpm of the {n_cmd:.0f} rpm command")
    check(max(id_end) < -0.2 and min(id_end) > -pm["id_max"] + 0.2,
          f"id {min(id_end):.2f} ... {max(id_end):.2f} A (limit -{pm['id_max']:.2f} A)")
    check(max(tr["imag"]) < 9.0 * 1.08, f"|idq| at most {max(tr['imag']):.2f} A (current limit 9 A)")
    ripple = max(rpm_end) - min(rpm_end)
    u_end = window(tr, 'u', 1.3, 1.55)
    check(ripple < 0.01 * n_cmd and abs(sum(u_end) / len(u_end) - pm["volt_ratio"]) < 0.005,
          f"steady: speed ripple {ripple:.1f} rpm, u {min(u_end):.3f} ... {max(u_end):.3f} (held at {pm['volt_ratio']:.2f})")
    id_slow = window(tr, "id", 2.4, 2.6)
    check(max(abs(v) for v in id_slow) < 0.05, f"slowed down to 1200 rpm: id back to {max(abs(v) for v in id_slow):.3f} A")
    # a salient motor (Lq > Ld) with a stronger load: reaches the command, stays steady
    sal = dict(r=0.3, ld=300e-6, lq=500e-6, flux=9.28e-3, pp=4)
    ps = fieldweak.fw_params(24.0, 9.0, sal["ld"], sal["flux"], 4)
    n_s = ps["n_base"] + 0.6 * (ps["n_fw"] - ps["n_base"])
    trs, _ = simulate(sal, True, lambda t: n_s, 1.6, load_b=6e-5)
    rs = window(trs, "rpm", 1.35, 1.6)
    check(abs(sum(rs) / len(rs) - n_s) < 0.01 * n_s and max(rs) - min(rs) < 0.01 * n_s,
          f"salient motor (Ld 300 / Lq 500 uH), loaded: {sum(rs) / len(rs):.0f} of {n_s:.0f} rpm, ripple {max(rs) - min(rs):.1f} rpm, "
          f"id {window(trs, 'id', 1.35, 1.6)[-1]:.2f} A")
    # the ACT57BLF02 (small Ld: little range) - must not destabilise anything
    tr57, _ = simulate(act57, True, lambda t: 4000.0, 1.5, iq_max=9.01)
    r57 = window(tr57, "rpm", 1.2, 1.5)
    check(max(r57) - min(r57) < 30 and max(r57) > p["n_base"] and abs(max(r57) - p["n_fw"]) < 0.03 * p["n_fw"],
          f"ACT57BLF02, 4000 rpm commanded: steady at {sum(r57) / len(r57):.0f} rpm (top speed {p['n_fw']:.0f} rpm)")

    # ------------------------------------------------------------------ 3. the generated project
    base_updates = dict(MCF_IQ_MAX=9.01, MCF_FAULT_I_MAG=10.8, MCF_FAULT_I_PEAK=22.0)
    tmp = tempfile.mkdtemp(prefix="mc_fw_")
    for on in (True, False):
        name = "fw_on" if on else "fw_off"
        upd = dict(base_updates, **{r[4]: r[5] for r in fieldweak.export_rows(on, p) if r[5] is not None})
        res = fw_export.export_project(tmp, name, upd, log=lambda *_: None)
        with open(os.path.join(res.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8") as fh:
            app = fh.read()
        with open(os.path.join(res.project_dir, "mcf", "mcf_config_m1.h"), encoding="utf-8") as fh:
            cfg = fh.read()
        check(re.search(r"#define MCF_FW_BUILD\s+%du" % int(on), app) is not None, f"{name}: MCF_FW_BUILD {int(on)}")
        m = re.search(r"#define MCF_FW_ENABLE\s+([0-9.]+)f", cfg)
        check(m is not None and float(m.group(1)) == float(on), f"{name}: MCF_FW_ENABLE {m.group(1) if m else '?'}")
        if on:
            m = re.search(r"#define MCF_FW_ID_MAX\s+([0-9.e+-]+)f", cfg)
            check(m is not None and abs(float(m.group(1)) - p["id_max"]) < 1e-4, f"{name}: MCF_FW_ID_MAX {m.group(1) if m else '?'}")
        if build:
            good, outp = fw_export.build_project(res.project_dir, log=lambda *_: None)
            errs = [ln for ln in outp.splitlines() if "error" in ln.lower() or "warning" in ln.lower()][:6]
            mem = [ln.strip() for ln in outp.splitlines() if "Total" in ln and "program memory" in ln.lower()]
            check(good and not [e for e in errs if "error" in e.lower()],
                  f"{name}: XC-DSC build {'OK' if good else 'FAILED'} {mem[:1]} {errs}")
            if good:
                warn = [e for e in errs if "mcf_motor" in e]
                check(not warn, f"{name}: no compiler warning in mcf_motor.c {warn}")
    print("PASS" if OK else "FAILED")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
