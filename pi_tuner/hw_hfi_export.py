"""Generate the production firmware with initial position detection + HFI start for the connected ACT57BLF02, build it, flash
it and verify on the board (X2Cscope, motor 1 of the generated project).

    python hw_hfi_export.py build  [handover=600] [mode=1] [name=hfi_test]   export + build + flash
    python hw_hfi_export.py run    [mode=1] [rpm=1200] [dir=+]               start from standstill, handover, run, stop
    python hw_hfi_export.py ladder [mode=1]                                  several commands from standstill
"""
import math
import os
import subprocess
import sys
import time

import numpy as np

import fw_export

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "generated"))
MPLAB = "C:/Program Files/Microchip/MPLABX/v6.35"
M = "mcf.motor"          # pyX2Cscope writes the array index of motor[0] at the end: mcf.motor.hfi.state[0]


def kv_args(args):
    return dict(a.split("=") for a in args if "=" in a)


def updates_for(kv):
    """macro values of the connected ACT57BLF02 (measured Rs / Ld / Lq, rated 8 A / 3000 rpm, 24 V) + HFI settings"""
    import pi_tuner_core as core
    m = core.MotorParams(rated_voltage=24.0, rated_current=8.0, rated_speed_rpm=3000.0, pole_pairs=4)
    ld, lq = 121e-6, 175e-6
    mode = int(kv.get("mode", 1))
    sg = core.suggest_hfi(m, ld, lq, mode, 3000.0)
    ho = float(kv.get("handover", 600.0))
    u = {"MCF_POLE_PAIRS": 4.0, "MCF_I_RATED": 8.0, "MCF_RS": 0.204, "MCF_LD": ld, "MCF_LQ": lq, "MCF_L0": 0.5 * (ld + lq),
         "MCF_KE_MECH": 0.037129, "MCF_SPEED_MAX_RPM": 3000.0, "MCF_FAULT_OVERSPEED_RPM": 3900.0, "MCF_IQ_MAX": 8.0,
         "MCF_FAULT_I_MAG": 9.6,
         "MCF_HFI_ENABLE": 1.0, "MCF_HFI_INJ_MODE": float(mode), "MCF_HFI_VH": sg["vh"], "MCF_HFI_FH": 3000.0,
         "MCF_HFI_PLL_BW": 2 * math.pi * sg["pll_bw_hz"], "MCF_HFI_PLL_ZETA": 1.0, "MCF_HFI_CS_COMP": 0.0,
         "MCF_HFI_HANDOVER_RPM": ho, "MCF_HFI_RETURN_RPM": float(kv.get("ret", 0.6 * ho)), "MCF_HFI_PULSE_V": sg["pulse_v"], "MCF_HFI_PULSE_CYCLES": float(sg["pulse_cycles"]),
         "MCF_HFI_POL_V": sg["pol_v"], "MCF_HFI_POL_CYCLES": float(sg["pol_cycles"]), "MCF_HFI_SETTLE_CYCLES": 40.0,
         "MCF_HFI_PULSE_IMAX": sg["pulse_imax"], "MCF_HFI_POL_MIN": float(kv.get("polmin", 0.006)), "MCF_HFI_POL_INVERT": 0.0}
    return u


def cmd_build(args):
    kv = kv_args(args)
    name = kv.get("name", "hfi_test")
    res = fw_export.export_project(OUT, name, updates_for(kv), overwrite=True, opt_level="2")
    print("notes:", res.notes)
    ok, out = fw_export.build_project(res.project_dir)
    lines = [l for l in out.splitlines() if "error" in l.lower() or "warning" in l.lower() or "memory used" in l.lower()]
    print("\n".join(lines[-20:]))
    print("BUILD", "OK" if ok else "FAILED")
    if not ok:
        print(out[-3000:])
        return 1
    hexf = res.hex_path
    r = subprocess.run([MPLAB + "/mplab_platform/mplab_ipe/ipecmd.exe", "-P33AK128MC106", "-TPPKOB4", "-F" + hexf, "-M", "-OL",
                        "-OWDdsPIC33AK-MC_DFP,1.6.272,Microchip", "-OWT2.0.1881"], capture_output=True, text=True, cwd=HERE)
    print("\n".join([l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-5:]))
    return 0 if "Succeeded" in r.stdout else 1


def connect(name="hfi_test"):
    from pyx2cscope.x2cscope import X2CScope
    elf = os.path.join(OUT, name + ".X", "dist", "default", "production", f"{name}.X.production.elf")
    x = X2CScope(port="COM3", baud_rate=115200, elf_file=elf)
    cache = {}

    def var(n):
        v = cache.get(n)
        if v is None:
            v = cache[n] = x.get_variable(n + "[0]")
            if v is None:
                raise KeyError(n)
        return v
    return x, var


STATE = {0: "INIT", 1: "STOPPED", 2: "STARTING", 3: "RUNNING", 4: "STOPPING", 5: "FAULT"}
HSTATE = {0: "IDLE", 1: "SCAN", 2: "POLARITY", 3: "RUN", 4: "FAIL", 5: "DONE"}


def wait_state(var, want, timeout=8.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if int(var(M + ".sys.state").get_value()) in want:
            return True
        time.sleep(0.05)
    return False


def one_run(x, var, mode, rpm, hold=1.5, label="", span=None):
    """standstill -> command rpm (signed) -> hold -> stop; scope capture of the whole start"""
    g = lambda n: var(M + "." + n).get_value()
    s = lambda n, v: var(M + "." + n).set_value(v)
    s("hfi.enable", 1)
    s("hfi.injMode", mode)
    s("cmd.remote", 1)
    s("cmd.speedRefRpmRemote", float(rpm))
    chans = [M + ".hfi.state", M + ".hfi.rpm", M + ".ctl.rpmEst", M + ".sys.state", M + ".hfi.theta", M + ".est.theta", M + ".hfi.err", M + ".meas.idq.q"]
    x.clear_all_scope_channel()
    for n in chans:
        x.add_scope_channel(var(n))
    n_samp = 4900 // (4 * len(chans))
    factor = max(1, int(round((span or (hold + 1.5)) / (n_samp * 5e-5))))
    x.set_sample_time(factor)
    x.request_scope_data()
    time.sleep(0.05)
    s("cmd.runRemote", 1)
    t0 = time.time()
    seen = []
    while not x.is_scope_data_ready() and time.time() - t0 < 12.0:
        st = (int(g("sys.state")), int(g("hfi.state")))
        if not seen or seen[-1][1:] != st:
            seen.append((round(time.time() - t0, 2),) + st)
        if time.time() - t0 > 0.15 + hold:
            s("cmd.runRemote", 0)
        time.sleep(0.02)
    data = x.get_scope_channel_data()
    keys = list(data.keys()) if data else []
    s("cmd.runRemote", 0)
    t1 = time.time()
    while time.time() - t1 < 4.0 and int(g("sys.state")) in (2, 3, 4):
        time.sleep(0.1)
    faults = int(g("sys.faults"))
    herr = int(g("hfi.error"))
    fb = int(g("hfi.fallbacks"))
    out = dict(seen=seen, faults=faults, herr=herr, fallbacks=fb, thetaDet=math.degrees(g("hfi.thetaDet")),
               aniso=g("hfi.aniso"), anisoExp=g("hfi.anisoExp"), polMetric=g("hfi.polMetric"))
    if data:
        nmin = min(len(data[k]) for k in keys)
        d = {n: np.array(data[keys[i]][:nmin], float) for i, n in enumerate(chans)}
        out["data"] = d
        out["dt"] = factor * 5e-5
    if faults:
        s("cmd.clearFault", 1)
        time.sleep(0.3)
    return out


def describe(tag, r):
    seen = " -> ".join(f"{t:.2f}s {STATE.get(a, a)}/{HSTATE.get(b, b)}" for t, a, b in r["seen"])
    msg = (f"### {tag} | faults 0x{r['faults']:04X} hfi.error {r['herr']} fallbacks {r['fallbacks']} | start angle {r['thetaDet']:.1f} deg, "
           f"aniso {r['aniso']:.3f}/{r['anisoExp']:.3f}, polarity {r['polMetric']:+.4f}")
    print(msg)
    print("    states:", seen)
    d = r.get("data")
    if d:
        st = d[M + ".sys.state"]
        hs = d[M + ".hfi.state"]
        rpm_h = d[M + ".hfi.rpm"]
        rpm_e = d[M + ".ctl.rpmEst"]
        dt = r["dt"]
        i_run = np.where(st == 3)[0]
        i_ho = np.where((hs == 5))[0]
        t_ho = (i_ho[0] * dt) if len(i_ho) else float("nan")
        i_hr = np.where(hs == 3)[0]
        t_hr = (i_hr[0] * dt) if len(i_hr) else float("nan")
        run_end = i_run[-1] if len(i_run) else 0
        print(f"    HFI run starts {t_hr * 1e3:.0f} ms, handover at {t_ho * 1e3:.0f} ms; speed at the handover "
              f"HFI {rpm_h[i_ho[0] - 1] if len(i_ho) else float('nan'):.0f} / estimator {rpm_e[i_ho[0]] if len(i_ho) else float('nan'):.0f} rpm; "
              f"max estimator speed {np.max(np.abs(rpm_e)):.0f} rpm; RUNNING for {len(i_run) * dt:.2f} s")


def trace(r, step=10):
    d, dt = r["data"], r["dt"]
    n = len(d[M + ".hfi.state"])
    for i in range(0, n, step):
        print(f"  {i * dt * 1e3:7.1f} ms  sys {int(d[M + '.sys.state'][i])} hfi {int(d[M + '.hfi.state'][i])}  hfi.rpm {d[M + '.hfi.rpm'][i]:8.1f}  est.rpm {d[M + '.ctl.rpmEst'][i]:8.1f}  "
              f"theta_hfi {math.degrees(d[M + '.hfi.theta'][i]):7.1f}  err {math.degrees(d[M + '.hfi.err'][i]):7.1f}  iq {d[M + '.meas.idq.q'][i]:6.2f}")


def cmd_run(args):
    kv = kv_args(args)
    x, var = connect(kv.get("name", "hfi_test"))
    mode = int(kv.get("mode", 1))
    rpms = [float(v) for v in kv.get("rpm", "1200").split(",")]
    sign = -1.0 if kv.get("dir", "+") == "-" else 1.0
    try:
        for rpm in rpms:
            r = one_run(x, var, mode, sign * rpm, span=float(kv['span']) if 'span' in kv else None)
            describe(f"{'sine' if mode else 'square'} cmd {sign * rpm:.0f} rpm", r)
            if kv.get("trace") and r.get("data"):
                trace(r, int(kv["trace"]))
            time.sleep(1.5)
    finally:
        try:
            var(M + ".cmd.runRemote").set_value(0)
        except Exception:                                                  # noqa: BLE001
            pass
        x.disconnect()


if __name__ == "__main__":
    c = sys.argv[1] if len(sys.argv) > 1 else "build"
    if c == "build":
        sys.exit(cmd_build(sys.argv[2:]))
    elif c == "run":
        cmd_run(sys.argv[2:])
