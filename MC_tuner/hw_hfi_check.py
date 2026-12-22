"""Hardware evaluation of the HFI test on the MCLV-48V-300W with a salient motor (same code path as the GUI).

    python hw_hfi_check.py pulses [n]      initial position: rotor aligned at a known electrical angle (d-axis current,
                                           forced commutation), then the pulse scan; compares the result with that angle
    python hw_hfi_check.py torque square|sine [iq]    closed loop from standstill (torque step, + and -)
    python hw_hfi_check.py speed square|sine [rpm]    closed loop with the speed loop on the HFI speed

Ld / Lq are measured first unless given as ld=121 lq=175 (uH).  Options: port=COM3 i=8 pp=4 v=24 n=3000
"""
import math
import sys
import time

import numpy as np

import hfi_model
from mc_tuner_core import (FW, GUARD_KEY, HardwareBackend, HfiParams, HfiTuner, MotorParams, OM_FORCE_CURRENT, OM_HFI,
                           OVR_COMMUTATION, State, TunerAbort, hfi_saliency, suggest_hfi)
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ELF = os.path.normpath(os.path.join(HERE, "..", "mb_float.X", "out", "mb_float", "mb_float.elf"))
THETA = "mcf.ctl.theta"
os.makedirs(os.path.join(HERE, "hw_out"), exist_ok=True)


def wrap(x):
    return (x + math.pi) % (2 * math.pi) - math.pi


def make(args):
    kv = dict(a.split("=") for a in args if "=" in a)
    be = HardwareBackend(kv.get("port", "COM3"), ELF)
    be.connect()
    m = MotorParams(rated_voltage=float(kv.get("v", 24)), rated_current=float(kv.get("i", 8.0)),
                    rated_speed_rpm=float(kv.get("n", 3000)), pole_pairs=int(kv.get("pp", 4)))
    t = HfiTuner(be, m, log=print)
    ld, lq = float(kv.get("ld", 121.0)) * 1e-6, float(kv.get("lq", 175.0)) * 1e-6
    return be, t, m, ld, lq


def params(t, m, ld, lq, mode, **kw):
    hp = HfiParams(ld=ld, lq=lq, mode=mode)
    for k, v in suggest_hfi(m, ld, lq, mode, hp.fh).items():
        setattr(hp, k, v)
    for k, v in kw.items():
        setattr(hp, k, v)
    return hp


def align(t, seconds, w=40.0, bias=3.5):
    """hold the rotor on the d axis of a forced electrical angle (turned with w for `seconds`); returns that angle [rad]"""
    be = t.be
    t.log(f"aligning the rotor: d current {bias} A, turning the field {w * seconds:.0f} rad el")
    t._wait_coasted(also=[State.RUNNING])
    t.sync_pole_pairs()
    be.write(FW.GUARD, GUARD_KEY)
    be.write(FW.SQ_VALUE, 0); be.write(FW.SQ_ID, 0); be.write(FW.SQ_IQ, 0)
    be.write(FW.OVR_OMEGA, 0)
    be.write(FW.OVERRIDES, OVR_COMMUTATION)
    be.write(FW.OP_MODE, OM_FORCE_CURRENT)
    t._wait_state(State.TEST_ENABLE, 3.0, "TEST_ENABLE")
    for k in range(1, 4):
        be.write(FW.IREF_D, bias * k / 3.0)
        t._sleep(0.1); t._watch()
    t._sleep(0.8)
    if seconds > 0:
        be.write(FW.OVR_RATE, 400.0)
        be.write(FW.OVR_OMEGA, w)
        t._sleep(seconds); t._watch()
        be.write(FW.OVR_OMEGA, 0)
        t._sleep(0.3)
        be.write(FW.OVR_RATE, 0.0)
    t._sleep(1.0); t._watch()
    th = float(be.read(THETA))
    t.log(f"rotor aligned at {math.degrees(th):.1f} deg el")
    return th


def to_hfi(t, hp):
    """leave the alignment and enter the HFI mode without touching the rotor"""
    be = t.be
    t._hfi_used = True
    t._hfi_write_params(hp)
    be.write(FW.OVERRIDES, 0)
    be.write(FW.OP_MODE, OM_HFI)
    t._wait_state(State.TEST_ENABLE, 3.0, "TEST_ENABLE")
    t._enter_hfi = lambda hp_: None          # already in the mode


def cmd_pulses(args):
    be, t, m, ld, lq = make(args)
    n = int(next((a for a in args if a.isdigit()), 4))
    print(f"Ld {ld * 1e6:.1f} uH, Lq {lq * 1e6:.1f} uH, saliency {hfi_saliency(ld, lq) * 100:.1f} %")
    errs = []
    try:
        for k, sec in enumerate([0.0, 0.7, 1.4, 2.3, 3.1, 4.0][:n]):
            kvx = dict(a.split("=") for a in args if "=" in a)
            over = {k: type(getattr(HfiParams(), k))(kvx[a]) for a, k in (("pc", "pol_cycles"), ("pv", "pol_v"), ("pm", "pol_min"), ("sc", "pulse_cycles"), ("sv", "pulse_v"), ("im", "pulse_imax")) if a in kvx}
            hp = params(t, m, ld, lq, 0, **over)
            ta = align(t, sec)
            to_hfi(t, hp)
            try:
                r = t.hfi_pulses(hp)
                e = math.degrees(wrap(math.radians(r.theta_det_deg) - ta))
                errs.append(e)
                print(f"### aligned {math.degrees(ta):7.1f} deg | detected {r.theta_det_deg:7.1f} deg | error {e:6.1f} deg | "
                      f"aniso {r.aniso:.3f}/{r.aniso_exp:.3f} | polarity {r.pol_metric:+.3f} | scan {np.round(r.scan, 2)} | pol {np.round(r.pol, 2)}")
            except TunerAbort as exc:
                r = t.hfi_last
                print(f"### aligned {math.degrees(ta):7.1f} deg | FAILED: {exc} | scan {np.round(r.scan, 2) if r.scan is not None else None} | thetaDet {r.theta_det_deg:.1f} | aniso {r.aniso:.3f}/{r.aniso_exp:.3f} | pol {r.pol} metric {r.pol_metric:+.4f}")
                errs.append(float("nan"))
            finally:
                t.safe_state()
                t._enter_hfi = HfiTuner._enter_hfi.__get__(t)
            time.sleep(1.0)
    finally:
        t.safe_state()
        be.disconnect()
    print("errors [deg]:", np.round(errs, 1))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "pulses"
    if cmd == "pulses":
        cmd_pulses(sys.argv[2:])


def cmd_diag(args):
    """scope capture through pulses + observer start with zero current (finds why the observer runs away)"""
    be, t, m, ld, lq = make(args)
    kvx = dict(a.split("=") for a in args if "=" in a)
    mode = int(kvx.get("mode", 0))
    over = {k: type(getattr(HfiParams(), k))(kvx[a]) for a, k in (("pc", "pol_cycles"), ("pv", "pol_v"), ("pm", "pol_min"), ("im", "pulse_imax"),
                                                               ("bw", "pll_bw_hz"), ("vh", "vh")) if a in kvx}
    hp = params(t, m, ld, lq, mode, **over)
    try:
        ta = align(t, float(kvx.get("sec", 0.0)))
        to_hfi(t, hp)
        ch = ["mcf.hfi.theta", "mcf.hfi.omega", "mcf.hfi.err", "mcf.hfi.iqHf", "mcf.hfi.state"]
        cap = be.capture(ch, None, 0.0, True, 20, 0, 6.0, start_cb=lambda: be.write("mcf.hfi.run", 1), poll_cb=None)
        d = cap.data
        np.savez(os.path.join(HERE, "hw_out", "hfi_diag.npz"), **{k.replace(".", "_"): v for k, v in d.items()}, ta=ta)
        print("aligned", math.degrees(ta))
        for i in range(0, len(d["mcf.hfi.state"]), 6):
            print(f"{i:4d} ms  state {int(d['mcf.hfi.state'][i])}  theta {math.degrees(d['mcf.hfi.theta'][i]):7.1f}  omega {d['mcf.hfi.omega'][i]:9.1f}  err {math.degrees(d['mcf.hfi.err'][i]):7.1f}  iqHf {d['mcf.hfi.iqHf'][i]:7.3f}")
        print("final error code", be.read("mcf.hfi.error"))
    finally:
        t.safe_state()
        be.disconnect()


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "diag":
    cmd_diag(sys.argv[2:])


def cmd_delay(args):
    """capture pulseVnow and the alpha/beta current at every control cycle during the first scan pulses"""
    be, t, m, ld, lq = make(args)
    hp = params(t, m, ld, lq, 0)
    try:
        ta = align(t, 0.0)
        to_hfi(t, hp)
        ch = ["mcf.hfi.pulseVnow", "mcf.meas.iab.alpha", "mcf.meas.iab.beta", "mcf.hfi.theta"]
        cap = be.capture(ch, None, 0.0, True, 1, 0, 6.0, start_cb=lambda: be.write("mcf.hfi.run", 1))
        d = cap.data
        np.savez(os.path.join(HERE, "hw_out", "hfi_delay.npz"), **{k.replace(".", "_"): v for k, v in d.items()})
        v = d["mcf.hfi.pulseVnow"]; ia = d["mcf.meas.iab.alpha"]; ib = d["mcf.meas.iab.beta"]; th = d["mcf.hfi.theta"]
        i0 = int(np.argmax(np.abs(v) > 0.1))
        print("first pulse at cycle", i0, "n=", len(v))
        for k in range(max(i0 - 2, 0), i0 + 16):
            print(f"cyc {k - i0:3d}  v {v[k]:6.2f}  theta {math.degrees(th[k]):7.1f}  ia {ia[k]:7.3f}  ib {ib[k]:7.3f}")
    finally:
        t.safe_state()
        be.disconnect()


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "delay":
    cmd_delay(sys.argv[2:])


def cmd_sq(args):
    """open-loop look at the injection response: observer started at the aligned angle with a very slow PLL"""
    be, t, m, ld, lq = make(args)
    kvx = dict(a.split("=") for a in args if "=" in a)
    mode = int(kvx.get("mode", 0))
    hp = params(t, m, ld, lq, mode, init_detect=False, pll_bw_hz=3.5, vh=float(kvx.get("vh", 1.2)))
    try:
        ta = align(t, float(kvx.get("sec", 0.0)))
        hp.theta_init_deg = math.degrees(ta)
        to_hfi(t, hp)
        ch = ["mcf.meas.iab.alpha", "mcf.meas.iab.beta", "mcf.hfi.vInj", "mcf.hfi.theta"]
        cap = be.capture(ch, None, 0.0, True, 1, 0, 6.0, start_cb=lambda: be.write("mcf.hfi.run", 1))
        d = cap.data
        np.savez(os.path.join(HERE, "hw_out", f"hfi_sq{mode}.npz"), **{k.replace(".", "_"): v for k, v in d.items()}, ta=ta)
        ia, ib, v, th = (d[k] for k in ch)
        print("aligned", math.degrees(ta), "theta est", math.degrees(th[-1]), "vInj amplitude", np.abs(v).max())
        # response in the aligned (true) frame, last 200 cycles
        sl = slice(100, None)
        c, s = math.cos(ta), math.sin(ta)
        idd = ia * c + ib * s
        iqq = -ia * s + ib * c
        for name, x in (("d", idd), ("q", iqq)):
            xs = x[sl]; vs = v[sl]
            inc = np.diff(xs)
            # inc[k] = sum_j h_j v[k-j]
            n = len(inc)
            A = np.column_stack([vs[3 - j:3 - j + n - 3 + 1][:n - 3] if False else vs[(3 - j):(3 - j) + (n - 3)] for j in range(4)])
            y = inc[3:]
            h, *_ = np.linalg.lstsq(A[: len(y)], y[: len(A)], rcond=None)
            print(f"{name}: impulse response h_j [A/V] j=0..3:", np.round(h, 4), " Nyquist gain sum(-1)^j h_j =", round(float(h[0] - h[1] + h[2] - h[3]), 4),
                  " expected full Ts/L:", round(50e-6 / (121e-6 if name == 'd' else 175e-6), 3))
        print("first cycles of v, id, iq:")
        for k in range(100, 116):
            print(f"{k:4d} v {v[k]:6.2f}  id {idd[k]:7.3f}  iq {iqq[k]:7.3f}")
    finally:
        t.safe_state()
        be.disconnect()


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "sq":
    cmd_sq(sys.argv[2:])


# ---------------------------------------------------------------------------------------------------------------
KT = 1.5 * 4 * (0.037129 / 4.0)          # N*m/A  (ACT57BLF02: Ke 0.037129 V/(rad/s mech), 4 pole pairs)
J_ROTOR = 3.0e-5                         # kg*m^2
T_FRIC = 0.0129                          # N*m


def predicted_speed(cap):
    """speed [rpm] predicted by integrating the measured torque current: J dw/dt = Kt iq - Tf sign(w)"""
    iq = cap.data["mcf.meas.idq.q"]
    w, out = 0.0, []
    for x in iq:
        tq = KT * x - (math.copysign(T_FRIC, w) if abs(w) > 1e-3 else max(min(KT * x, T_FRIC), -T_FRIC))
        w += tq / J_ROTOR * cap.dt
        out.append(w * 60 / (2 * math.pi))
    return np.array(out)


def one_run(t, m, ld, lq, mode, sec, control, iq, rpm, tag, **over):
    hp = params(t, m, ld, lq, mode, control=control, iq=iq, speed_rpm=rpm, t_hold=0.12, t_run=0.38 if control == "speed" else 0.13,
                max_rpm=600.0, **over)
    ta = align(t, sec)
    to_hfi(t, hp)
    try:
        r = t.run_hfi(hp)
        err_det = math.degrees(wrap(math.radians(r.theta_det_deg) - ta))
        d = r.cap.data
        pred = predicted_speed(r.cap)
        rpm_h = d["mcf.hfi.rpm"]
        end = slice(len(rpm_h) * 3 // 4, None)
        ratio = float(np.mean(rpm_h[end])) / float(np.mean(pred[end])) if abs(np.mean(pred[end])) > 5 else float("nan")
        np.savez(os.path.join(HERE, "hw_out", f"hfi_{tag}.npz"), t=np.arange(len(rpm_h)) * r.cap.dt, rpm=rpm_h, pred=pred,
                 iq=d["mcf.meas.idq.q"], idd=d["mcf.meas.idq.d"], err=d["mcf.hfi.err"], theta=d["mcf.hfi.theta"], ta=ta)
        return dict(ok=True, ta=math.degrees(ta), det=r.theta_det_deg, err_det=err_det, locked=r.locked, pll_err=r.err_rms_deg,
                    rpm_end=float(np.mean(rpm_h[end])), pred_end=float(np.mean(pred[end])), ratio=ratio, iq_end=float(np.mean(d["mcf.meas.idq.q"][end])),
                    id_rms=float(np.sqrt(np.mean(d["mcf.meas.idq.d"][end] ** 2))), rpm_max=float(np.max(np.abs(rpm_h))))
    except TunerAbort as exc:
        r = t.hfi_last
        return dict(ok=False, ta=math.degrees(ta), msg=str(exc), det=getattr(r, "theta_det_deg", float("nan")))
    finally:
        t.safe_state()
        t._enter_hfi = HfiTuner._enter_hfi.__get__(t)
        time.sleep(0.8)


def cmd_eval(args):
    be, t, m, ld, lq = make(args)
    kvx = dict(a.split("=") for a in args if "=" in a)
    modes = [int(x) for x in kvx.get("modes", "0,1").split(",")]
    iqv = float(kvx.get("iq", 1.5))
    secs = [0.0, 0.9, 1.7, 2.6]
    over = {k: float(kvx[a]) for a, k in (("bw", "pll_bw_hz"), ("zeta", "zeta"), ("vh", "vh"), ("slew", "i_slew")) if a in kvx}
    cases = [int(x) for x in kvx.get("cases", "0,1,2").split(",")]
    rows = []
    try:
        for mode in modes:
            name = "square" if mode == 0 else "sine"
            for k, (control, iq, rpm, lab) in enumerate([("torque", iqv, 0, "+iq"), ("torque", -iqv, 0, "-iq"), ("speed", 0, 200.0, "speed 200")]):
                if k not in cases:
                    continue
                res = one_run(t, m, ld, lq, mode, secs[(k + 2 * mode) % len(secs)] + 0.45 * k, control, iq, rpm, f"{name}_{k}", **over)
                res.update(mode=name, case=lab)
                rows.append(res)
                if res["ok"]:
                    print(f"### {name:6s} {lab:10s} aligned {res['ta']:7.1f} det {res['det']:7.1f} (err {res['err_det']:6.1f}) | locked {res['locked']} PLL err {res['pll_err']:5.1f} deg rms | "
                          f"iq {res['iq_end']:5.2f} A id rms {res['id_rms']:4.2f} | speed {res['rpm_end']:7.1f} rpm vs predicted {res['pred_end']:7.1f} (ratio {res['ratio']:.2f}) max {res['rpm_max']:.0f}")
                else:
                    print(f"### {name:6s} {lab:10s} aligned {res['ta']:7.1f} FAILED: {res['msg']}")
    finally:
        t.safe_state()
        be.disconnect()
    return rows


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "eval":
    cmd_eval(sys.argv[2:])


def cmd_spin(args):
    """IPD + HFI from standstill to a percentage of the nominal speed (speed loop on the HFI speed), no alignment:
    python hw_hfi_check.py spin pct=10,20,30 modes=0,1 [bw= vh= slew=]"""
    be, t, m, ld, lq = make(args)
    kvx = dict(a.split("=") for a in args if "=" in a)
    modes = [int(x) for x in kvx.get("modes", "1,0").split(",")]
    pcts = [float(x) for x in kvx.get("pct", "10,20,30").split(",")]
    over = {k: float(kvx[a]) for a, k in (("bw", "pll_bw_hz"), ("zeta", "zeta"), ("vh", "vh"), ("slew", "i_slew")) if a in kvx}
    sign = -1.0 if kvx.get("dir", "+") == "-" else 1.0
    try:
        for mode in modes:
            name = "square" if mode == 0 else "sine"
            for pct in pcts:
                rpm = sign * pct / 100.0 * m.rated_speed_rpm
                hp = params(t, m, ld, lq, mode, control="speed", speed_rpm=rpm, t_hold=0.12, t_run=0.6,
                            max_rpm=1.2 * abs(rpm), **over)
                try:
                    r = t.run_hfi(hp)
                    d = r.cap.data
                    rpm_h = d["mcf.hfi.rpm"]
                    end = slice(len(rpm_h) * 3 // 4, None)
                    pred = predicted_speed(r.cap)
                    print(f"### {name:6s} {pct:4.0f} % = {rpm:6.0f} rpm | start angle {r.theta_det_deg:7.1f} | locked {r.locked} | PLL err {r.err_rms_deg:5.1f} deg rms | "
                          f"speed {np.mean(rpm_h[end]):7.1f} rpm (pred {np.mean(pred[end]):7.1f}) | iq {np.mean(d['mcf.meas.idq.q'][end]):5.2f} A | max {np.max(np.abs(rpm_h)):.0f} rpm")
                    np.savez(os.path.join(HERE, "hw_out", f"hfi_spin_{name}_{int(pct)}.npz"), t=np.arange(len(rpm_h)) * r.cap.dt, rpm=rpm_h,
                             iq=d["mcf.meas.idq.q"], idd=d["mcf.meas.idq.d"], err=d["mcf.hfi.err"])
                except TunerAbort as exc:
                    print(f"### {name:6s} {pct:4.0f} % FAILED: {exc}")
                finally:
                    t.safe_state()
                    time.sleep(1.5)
    finally:
        t.safe_state()
        be.disconnect()


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "spin":
    cmd_spin(sys.argv[2:])
