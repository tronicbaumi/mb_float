"""
test_server_rotor_sim.py -- the rotor position tabs of the web GUI engine (srv_rotor.py) against the simulator:
estimator read / write / capture / live / flux calibration / PLL tune, HFI suggest / pulses / closed loop / spin-up,
the firmware export rows of the HFI start (compared with the PyQt GUI when PyQt5 is installed).

    python test_server_rotor_sim.py          (about 2 min)
"""
import math
import os
import sys
import time

from test_server_sim import MOTOR, Client

SP = dict(bandwidth_hz=15.0, integral_ratio=6.0, overshoot_target_pct=15.0)
HP = dict(ld=102e-6, lq=132.5e-6, mode=0, vh=4.8, fh=3000.0, pll_bw_hz=20.0, zeta=1.0, init_detect=True, theta_init_deg=0.0,
          pulse_v=3.4, pulse_cycles=2, pol_v=5.2, pol_cycles=5, pulse_imax=8.0, pol_invert=False, control="torque", iq=1.2,
          speed_rpm=200.0, t_hold=0.12, t_run=0.13, cs_deg_per_a=0.0, max_rpm=600.0, i_slew=200.0)


def export_rows_check(check):
    """export_rows_hfi of the mixin (in-process) and, if PyQt5 is there, the same rows as hfi_export_rows of MC_tuner.py"""
    from srv_rotor import RotorMixin
    ctx = dict(motor=MOTOR, current=dict(ld_uh=102.0, lq_uh=132.5), hfi=dict(en=False, pct=15, params=dict(HP, mode=1)))
    m = RotorMixin()
    check(m.export_rows_hfi(ctx) == [], "export rows: none while HFI start is not selected")
    ctx["hfi"]["en"] = True
    rows = m.export_rows_hfi(ctx)
    d = {r[4]: r[5] for r in rows}
    check(d.get("MCF_HFI_ENABLE") == 1.0 and abs(d.get("MCF_HFI_HANDOVER_RPM", 0) - 600.0) < 1e-9 and d.get("MCF_HFI_INJ_MODE") == 1.0,
          f"export rows: {len(rows)} rows, handover {d.get('MCF_HFI_HANDOVER_RPM')} rpm, sine mode")
    low = dict(ctx, hfi=dict(ctx["hfi"], params=dict(HP, ld=100e-6, lq=105e-6)))
    check(m.export_rows_hfi(low) == [], "export rows: none for a motor without saliency")
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import tempfile
        from types import SimpleNamespace
        from PyQt5 import QtWidgets
        import MC_tuner as g
    except Exception as exc:                                   # noqa: BLE001
        print(f"(PyQt comparison skipped: {exc})")
        return
    g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
    win.n_rated.setValue(MOTOR["rated_speed_rpm"])
    win.ld_spin.setValue(102.0)
    win.lq_spin.setValue(132.5)
    win.h_mode.setCurrentIndex(1)
    for w, v in ((win.h_vh, HP["vh"]), (win.h_fh, HP["fh"]), (win.h_bw, HP["pll_bw_hz"]), (win.h_zeta, HP["zeta"]),
                 (win.h_cs, HP["cs_deg_per_a"]), (win.h_pv, HP["pulse_v"]), (win.h_polv, HP["pol_v"]), (win.h_imax, HP["pulse_imax"])):
        w.setValue(v)
    win.h_pn.setValue(HP["pulse_cycles"])
    win.h_poln.setValue(HP["pol_cycles"])
    win.h_enable.setChecked(True)
    win.h_pct.setValue(15)
    app.processEvents()
    ref = win.hfi_export_rows()
    win.close()
    check([tuple(r) for r in rows] == [tuple(r) for r in ref], f"export rows equal to the PyQt GUI ({len(ref)} rows)")


def main():
    c = Client()
    ok = True

    def check(cond, text):
        nonlocal ok
        print(("ok    " if cond else "FAIL  ") + text)
        ok = ok and bool(cond)

    d = c.call("est.derived", motor=MOTOR)
    check(d["base_rpm"] == 1200.0, f"est.derived: diagnostic speed {d['base_rpm']} rpm")
    s = c.call("hfi.suggest", motor=MOTOR, hp=HP)
    check(s["vh"] > 0 and isinstance(s["pulse_cycles"], int), f"hfi.suggest (offline): Vh {s['vh']:.2f} V, pulse {s['pulse_v']:.2f} V")
    try:
        c.call("est.read")
        check(False, "est.read before connect is refused")
    except RuntimeError as exc:
        check("not connected" in str(exc), "est.read before connect is refused")

    res = c.call("connect", sim=True, motor=MOTOR)
    ep0 = res["est_params"]
    check(ep0 and res["hfi"], f"connect (sim): est params {ep0}, HFI {res['hfi']}")
    ep = c.call("est.read")
    check(ep and abs(ep["flux"] - ep0["flux"]) < 1e-12, "est.read")
    ep = c.call("est.write", values=dict(ep0, k_vel=500.0))
    check(abs(ep["k_vel"] - 500.0) < 1e-6 and abs(ep["rs"] - ep0["rs"]) < 1e-9, f"est.write -> read back: k_vel {ep['k_vel']}")
    ep = c.call("est.write", values=ep0)
    check(abs(ep["k_vel"] - ep0["k_vel"]) < 1e-6, "est.write: revert")

    c.drain()
    c.call("est.capture", sp=SP, motor=MOTOR, base_rpm=None)
    caps = [e["data"] for e in c.drain("capture") if e["data"]["kind"] == "emf"]
    cp = caps[-1] if caps else {}
    check(len(caps) == 1 and cp["axis"] == "e" and len(cp["t_ms"]) == len(cp["alpha"]) == len(cp["angle"]) == len(cp["speed"]) > 100,
          f"est.capture: emf event with {len(cp.get('t_ms', []))} samples")
    check(cp.get("diag", {}).get("ok") and "true speed" in cp.get("html", "") and cp.get("true_rpm"),
          f"diagnostics: true speed {cp.get('true_rpm') or 0:.0f} rpm, flux {cp.get('diag', {}).get('flux_suggest', 0) * 1e3:.3f} mV*s")

    # live: the parameters reach the target, STOP-free end with live.stop
    rid = c.send("est.live_start", sp=SP, motor=MOTOR)
    time.sleep(3.0)
    c.call("est.live_params", values=dict(ep0, k_esdq=800.0))
    time.sleep(3.0)
    n_live = len([e for e in c.drain("capture") if e["data"]["kind"] == "emf"])
    lv = [e["data"] for e in c.drain("live")]
    c.call("live.stop")
    c.wait(rid, 30)
    check(n_live >= 2, f"live estimator diagnostics: {n_live} captures")
    ep = c.call("est.read")
    check(abs(ep["k_esdq"] - 800.0) < 1e-6, f"live: parameters written (k_esdq {ep['k_esdq']})")
    c.call("est.write", values=ep0)
    del lv

    t0 = time.time()
    p = c.call("est.calibrate_flux", sp=SP, motor=MOTOR, apply=True, timeout=300)
    check(p and math.isfinite(p["flux"]) and p["flux"] > 0, f"flux calibration ({time.time() - t0:.0f} s): {p['flux'] * 1e3:.4f} mV*s")
    t0 = time.time()
    c.drain()
    p = c.call("est.tune_pll", sp=SP, motor=MOTOR, apply=True, timeout=300)
    caps = [e["data"] for e in c.drain("capture") if e["data"]["kind"] == "emf"]
    check(p and p["k_vel"] > 0 and caps and "PLL filter scan" in caps[-1]["html"] and "<b>x" in caps[-1]["html"],
          f"PLL tune ({time.time() - t0:.0f} s): e_dq {p['k_esdq']:.0f}, speed {p['k_vel']:.0f} rad/s")

    # HFI
    c.drain()
    r = c.call("hfi.run", hp=HP, full=False, motor=MOTOR, timeout=60)
    ev = [e["data"] for e in c.drain("capture") if e["data"]["kind"] == "hfi"]
    check(r["locked"] and ev and ev[-1]["scan"] and len(ev[-1]["scan"]["deg"]) == 12 and ev[-1]["cap"] is None,
          f"HFI initial position only: start angle {r['theta_det_deg']:.1f} deg")
    r = c.call("hfi.run", hp=HP, full=True, motor=MOTOR, timeout=60)
    ev = [e["data"] for e in c.drain("capture") if e["data"]["kind"] == "hfi"]
    e = ev[-1] if ev else {}
    check(r["locked"] and e.get("cap") and e["cap"]["theta_true"] and e["rows"][-1][1] == "observer locked",
          f"HFI test (torque): locked, {len(e.get('cap', {}).get('t_ms', []))} samples")
    r = c.call("hfi.spinup", hp=dict(HP, mode=1, pll_bw_hz=40.0, vh=2.0, i_slew=300.0), target_rpm=600.0, motor=MOTOR, timeout=60)
    ev = [e["data"] for e in c.drain("capture") if e["data"]["kind"] == "hfi"]
    check(r["locked"] and abs(r["rpm_end"] - 600) < 60 and ev and any(row[0] == "Spin-up target" for row in ev[-1]["rows"]),
          f"HFI spin-up to 600 rpm: {r['rpm_end']:.0f} rpm")
    try:
        c.call("hfi.run", hp=dict(HP, lq=105e-6, ld=100e-6), full=False)
        check(False, "HFI without saliency is refused")
    except RuntimeError as exc:
        check("10 %" in str(exc), "HFI without saliency is refused")

    check(c.call("stop") is True, "stop")
    c.call("disconnect")
    c.call("shutdown")
    c.p.wait(10)
    export_rows_check(check)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
