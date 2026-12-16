"""
srv_tuning.py -- engine methods of the tabs Identification and Tuning > Motor identification and > Speed loop
(mixin of mc_tuner_server.Server; MC_tuner.py: _build_ident_page / do_measure ..., _build_speed_page / do_*_speed).

Methods (dots for underscores):
    speed.derived  speed.read  speed.write  speed.design  speed.capture  speed.autotune  speed.live_start  speed.live_gains
    ident.get  ident.measure  ident.cog_compare  ident.cog_switch  ident.clear
Capture events (hooks cap_*): kind "speed" (axis w, with the perturbation target, iq command, metrics, plant
identification), "emf" axis b (I-f back-EMF, with a title), "friction" (axis f), "cogging" (CoggingResult).
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from mc_tuner_core import (FW, MCF_FLUX_E, MCF_RPM_TO_RADS, BemfResult, CoggingResult, FrictionResult, MotorMeasurement,
                           SpeedResult, TunerAbort, design_speed_pi, ke_v_per_krpm, run_bandwidth, suggest_speed_test)
from srv_common import RpcError, fnum, ident_speeds, motor_params, speed_params, tune_params

MEASURE_STEPS = ("rl", "bemf", "friction", "inertia", "cogging")


def _finite(v) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def friction_json(fr: Optional[FrictionResult]) -> Optional[dict]:
    """friction points (used / rejected) and the fitted curve, as _show_measurement_friction of MC_tuner.py draws them"""
    if fr is None or not fr.points:
        return None
    rej = set(fr.rejected or [])
    pts = [(float(q[0]), float(q[1])) for q in fr.points]
    x = [q[0] for q in pts]
    xs = np.linspace(min(x) * 0.9, max(x) * 1.05, 20)
    wm = xs * 2 * math.pi / 60.0
    ys = fr.intercept_a + fr.slope_a_per_rads * wm + getattr(fr, "c2_a", 0.0) * wm * wm
    return {"kind": "friction", "axis": "f",
            "points": [list(q) for i, q in enumerate(pts) if i not in rej],
            "rejected": [list(pts[i]) for i in sorted(rej) if 0 <= i < len(pts)],
            "fit_rpm": xs, "fit_iq": ys}


def cogging_json(c: Optional[CoggingResult]) -> Optional[dict]:
    """the curves of an identification / comparison result (_show_cogging of MC_tuner.py)"""
    if c is None or c.coef is None:
        return None
    th, t = c.torque_curve()
    out = {"kind": "cogging", "deg": np.degrees(th), "torque_mnm": t * 1e3, "off": None, "on": None, "title": ""}
    if c.rho_off is not None:
        out["off"] = c.speed_ripple_curve(c.rho_off)[1]
    if c.rho_on is not None:
        out["on"] = c.speed_ripple_curve(c.rho_on)[1]
    if c.rho_off is not None and c.rho_on is not None:
        out["title"] = (f"Cogging: speed ripple at {c.speed_rpm:.0f} rpm, {c.ripple_pp_rpm(c.rho_off):.2f} rpm pp without, "
                        f"{c.ripple_pp_rpm(c.rho_on):.2f} rpm pp with compensation")
    return out


class TuningMixin:
    def init_tuning(self):
        self.speed_flux_field: Optional[float] = None     # estimator flux field of the GUI [V*s] (for the inertia hint)

    # -------------------------------------------------------------- the motor measurement (shared by several tabs)
    def meas_json(self, m: MotorMeasurement) -> dict:
        """the measurement as the GUI shows it (event "measurement", sent by Server.set_meas)"""
        return {"rows": [list(r) for r in m.rows()], "r": m.r_phase, "ld": m.ld, "lq": m.lq, "flux": m.flux_e,
                "inertia": m.inertia, "tf": m.tf, "b": m.b, "kt": m.kt, "pole_pairs": m.pole_pairs,
                "config": dict(m.config) if m.config else None,
                "friction": friction_json(m.friction), "cogging": cogging_json(m.cogging)}

    def _flux_hint(self):
        """flux linkage for derived values (MC_tuner.py _flux_hint): measured, else the estimator parameter (the GUI field,
        or the target), else the compiled-in default motor"""
        t = self.tuner
        if t is not None and t.flux_known and t.flux_known > 0:
            return float(t.flux_known), "measured"
        if _finite(self.meas.flux_e) and self.meas.flux_e > 0:
            return float(self.meas.flux_e), "measured"
        if self.speed_flux_field and self.speed_flux_field > 0:
            return float(self.speed_flux_field), "estimator parameter"
        if t is not None:
            try:
                return t.flux_hint()
            except Exception:                                  # noqa: BLE001
                pass
        return MCF_FLUX_E, "compiled-in default"

    def _est_flux(self, est_flux_mvs, keep: bool = True) -> Optional[float]:
        """the estimator flux field of the GUI [mV*s] -> V*s; keep: for the inertia hint of the speed captures (the speed
        tab sends it only when the firmware has run-time estimator parameters, as MC_tuner.py)"""
        v = fnum(est_flux_mvs)
        v = v * 1e-3 if math.isfinite(v) and v > 0 else None
        if keep:
            self.speed_flux_field = v
        return v

    # -------------------------------------------------------------- capture events
    def cap_speed(self, res):
        """speed step (SpeedResult, axis w; also the inertia measurement): MC_tuner.py on_speed_capture"""
        if not isinstance(res, SpeedResult) or res.capture is None:
            return None
        cap = res.capture
        pp = max(1, self.tuner.motor.pole_pairs if self.tuner else 1)
        conv = 1.0 / (MCF_RPM_TO_RADS * pp)
        cmd, w, u = cap.data[FW.OMEGA_CMD], cap.data[FW.OMEGA], cap.data[FW.IREF_Q]
        sq = cap.data.get(FW.SQ_VALUE)
        center = 0.5 * (float(np.max(cmd)) + float(np.min(cmd)))
        target = (center + sq * res.amp_el) * conv if sq is not None else None
        ev = {"kind": "speed", "axis": "w", "t_ms": cap.t * 1e3, "reference": cmd * conv, "measured": w * conv,
              "target": target, "iq": u, "kp": res.kp, "ki": res.ki, "dt_ms": cap.dt * 1e3, "metrics": res.metrics,
              "step_rpm": (res.metrics.step_a * conv) if res.metrics else None, "predicted": res.predicted,
              "ident": None}
        i = res.ident
        if i is not None:
            ev["ident"] = {"ok": bool(i.ok), "a": i.a, "b": i.b, "delay_s": i.delay_s, "message": i.message}
            if i.ok:
                flux, src = self._flux_hint()
                ev["ident"].update(j=i.inertia_hint(self.tuner.motor, flux) if self.tuner else None, flux=flux, flux_src=src)
        return ev

    def cap_ident_bemf(self, res):
        """back-EMF after the I-f drag (axis b): kind "emf" as the base handler (turnkey), with the title of _ident_trace"""
        if not isinstance(res, BemfResult) or res.capture is None:
            return None
        cap = res.capture
        q = res.points[-1] if res.points else None
        pp = self.tuner.motor.pole_pairs if self.tuner else 4
        title = "back-EMF with zero current after the I-f drag"
        if q is not None and q.sync:
            title += (f" ({q.w_true:.0f} rad/s el, {q.flux * 1e3:.4f} mV*s = "
                      f"{ke_v_per_krpm(q.flux, pp)[0]:.3f} V/krpm L-L peak)")
        return {"kind": "emf", "axis": "b", "t_ms": cap.t * 1e3, "alpha": cap.data[FW.ES_A], "beta": cap.data[FW.ES_B],
                "title": title}

    def cap_ident_friction(self, res):
        if not isinstance(res, FrictionResult):
            return None
        return friction_json(res) or {"kind": "friction", "axis": "f", "points": [], "rejected": [], "fit_rpm": [], "fit_iq": []}

    def cap_ident_cogging(self, res):
        if not isinstance(res, CoggingResult):
            return None
        return cogging_json(res) or {"kind": "cogging", "deg": [], "torque_mnm": [], "off": None, "on": None, "title": ""}

    # ================================================================ speed loop
    def m_speed_derived(self, motor: dict):
        """suggestions of the auto fields (test speed, step amplitude) for the motor data"""
        m = motor_params(motor)
        sug = suggest_speed_test(m, self.limits)
        return {"base_rpm": sug["base_rpm"], "amp_el": sug["amp_el"], "rpm_to_rads": MCF_RPM_TO_RADS}

    def m_speed_read(self):
        t = self._need_tuner()
        return self.job(t.read_speed_gains)

    def m_speed_write(self, kp: float, ki: float):
        t = self._need_tuner()

        def work():
            t.write_speed_gains(float(kp), float(ki))
            return t.read_speed_gains()
        g = self.job(work)
        self.log(f"speed gains written: Kp={g['kp_w']:.5f} A/(rad/s), Ki={g['ki_w']:.4f} A/(rad/s)/s")
        return g

    def m_speed_design(self, a: float, bw: float, ratio: float):
        kp, ki = design_speed_pi(float(a), float(bw), float(ratio))
        self.log(f"designed speed PI for {bw:.1f} Hz from a={a:.0f}: Kp={kp:.5f}, Ki={ki:.4f} "
                 "(not written yet - press 'Write to target')")
        return {"kp": kp, "ki": ki}

    def m_speed_capture(self, sp: dict, motor: dict, est_flux: Optional[float] = None):
        t = self._need_tuner()
        t.motor = motor_params(motor)
        p = speed_params(sp)
        self._est_flux(est_flux)
        self.log("capturing speed step response (the motor will run) ...")
        self.job(lambda: t.capture_speed(p))
        self.log("capture done, motor stopped")
        return True

    def m_speed_autotune(self, sp: dict, motor: dict, est_flux: Optional[float] = None):
        t = self._need_tuner()
        t.motor = motor_params(motor)
        p = speed_params(sp)
        self._est_flux(est_flux)
        self.log(f"auto-tune speed loop at {p.bandwidth_hz:.1f} Hz target bandwidth (the motor will run) ...")

        def work():
            res = t.autotune_speed(p)
            return res, t.read_speed_gains()
        res, g = self.job(work)
        self.log(f"speed auto-tune finished: Kp={res.kp:.5f} A/(rad/s), Ki={res.ki:.4f} A/(rad/s)/s")
        return {"gains": g}

    def m_speed_live_start(self, sp: dict, motor: dict, est_flux: Optional[float] = None):
        """runs until live.stop / stop; the reply comes when the live mode has ended"""
        t = self._need_tuner()
        t.motor = motor_params(motor)
        p = speed_params(sp)
        self._est_flux(est_flux)
        drain = self.live_drain()
        self.log("live speed mode: edit Kp/Ki and watch the response. Press the button again to stop.")
        self.live_job("w", lambda: t.live_speed(p, drain))
        self.log("live mode ended")
        return True

    def m_speed_live_gains(self, kp: float, ki: float):
        self.live_cmds.put(("speed_gains", float(kp), float(ki)))
        return True

    # ================================================================ motor identification
    def m_ident_get(self):
        """the measurement the engine has (the page shows it at start-up)"""
        return self.meas_json(self.meas)

    def m_ident_measure(self, steps: list, tp: dict, sp: dict, motor: dict, repeats: int = 3, speeds: str = "auto",
                        cog_rpm: Optional[float] = None, cog_time: float = 8.0, est_flux: Optional[float] = None):
        """MC_tuner.py do_measure: steps of rl, bemf, friction, inertia, cogging; partial results -> event measurement.
        Result: the gains / estimator parameters the measurement set up in the target, bw_run (current-loop bandwidth
        the measured winding needs, or null)."""
        steps = tuple(s for s in MEASURE_STEPS if s in set(steps or ()))
        if not steps:
            raise RpcError("motor identification: no measurement selected")
        rpms = ident_speeds(speeds)
        t = self._need_tuner()
        t.motor = motor_params(motor)
        p, s = tune_params(tp), speed_params(sp)
        p.q_mode = "locked"
        reps = int(repeats)
        flux_field = self._est_flux(est_flux, keep=False)
        m = self.meas
        m.pole_pairs = t.motor.pole_pairs
        if (("friction" in steps or "inertia" in steps or "cogging" in steps) and "bemf" not in steps
                and not math.isfinite(m.flux_e)):
            f = flux_field if flux_field else MCF_FLUX_E
            m.flux_e = f
            self.log(f"BEMF constant not measured yet: using the estimator flux parameter {f * 1e3:.3f} mV*s "
                     f"for the torque constant (run 'BEMF constant' for a measured value)")
        c_rpm = fnum(cog_rpm, 0.0)
        c_rpm = c_rpm if math.isfinite(c_rpm) and c_rpm > 0 else None
        c_time = fnum(cog_time, 8.0)
        self.log(f"motor identification: {', '.join(steps)} (the motor will run / hold current) ...")

        def work():
            res = t.measure_all(p, s, reps, rpms, steps, on_partial=self.set_meas, prior=m, cog_rpm=c_rpm, cog_time=c_time)
            ep = t.read_est_params() if t.has_est_params() else None
            return res, t.read_gains(), t.read_speed_gains(), ep       # the measurement sets these up for the motor
        res, g, gw, ep = self.job(work)
        self.set_meas(res)
        if res.config:
            self.motor_cfg = dict(res.config)
        bw = None
        if math.isfinite(res.r_phase) and math.isfinite(res.ld) and math.isfinite(res.lq):
            bw = run_bandwidth(res.r_phase, 0.5 * (res.ld + res.lq))
        self.log("motor identification finished (current / speed PI and estimator in the target are now "
                 "set up for the measured motor; values shown on the other tabs)")
        snap = dict(g, **gw)
        if ep:
            snap.update({f"est_{k}": v for k, v in ep.items()})
        return {"gains": g, "speed_gains": gw, "est_params": ep, "snapshot": snap, "bw_run": bw}

    def m_ident_cog_compare(self, sp: dict, motor: dict, cog_rpm: Optional[float] = None, cog_time: float = 8.0,
                            est_flux: Optional[float] = None):
        t = self._need_tuner()
        t.motor = motor_params(motor)
        s = speed_params(sp)
        m = self.meas
        flux_field = self._est_flux(est_flux, keep=False)
        if not math.isfinite(m.flux_e):
            m.flux_e = flux_field if flux_field else MCF_FLUX_E
        prev = m.cogging
        rpm = fnum(cog_rpm, 0.0)
        rpm = rpm if math.isfinite(rpm) and rpm > 0 else None
        tm = fnum(cog_time, 8.0)
        self.log("cogging comparison: the motor runs at the cogging speed with the table off and on ...")
        res = self.job(lambda: t.compare_cogging(s, m.flux_e, prev if (prev is not None and prev.coef is not None) else None,
                                                 rpm, tm))
        m.cogging = res
        self.set_meas(m)
        return True

    def m_ident_cog_switch(self, on: bool):
        """cogging compensation of the running target on / off (mcf.cog.gain = 1 / 0)"""
        t = self._need_tuner()

        def work():
            try:
                t.set_cogging_gain(1.0 if on else 0.0)
            except TunerAbort as exc:
                raise RpcError(str(exc)) from None             # a message box in the GUI, as the PyQt warning
        self.job(work)
        self.log(f"cogging compensation {'on' if on else 'off'} (mcf.cog.gain = {1 if on else 0})")
        return bool(on)

    def m_ident_clear(self, pole_pairs: int = 4):
        self.motor_xml = None
        self.set_meas(MotorMeasurement(pole_pairs=int(pole_pairs)))
        return True
