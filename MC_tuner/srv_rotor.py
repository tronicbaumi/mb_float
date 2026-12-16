"""
srv_rotor.py -- engine methods of the tab(s) Rotor position > Selection, > Sensorless estimator and > HFI (standstill)
(mixin of mc_tuner_server.Server; PyQt GUI: _build_rotor_select_page, _build_est_page / do_*_est ..., _build_hfi_page / do_hfi*).

The selection itself (estimator / HFI / Hall / QEI) is front-end state (webgui/src/tabs/rotor.svelte.js) - no engine
method.  Estimator: est.read / est.write / est.capture / est.calibrate_flux / est.tune_pll / est.live_start /
est.live_params / est.derived; HFI: hfi.suggest / hfi.run / hfi.spinup.  Captures: cap_est (event capture kind "emf",
axis "e", with the diagnostics), HFI results: event capture kind "hfi" (hfi_event).  Firmware export: export_rows_hfi(ctx).
"""
from __future__ import annotations

import html
import math
from typing import Optional

import numpy as np

import hfi_model
from mc_tuner_core import (FW, MCF_RPM_TO_RADS, EstResult, HfiParams, HfiResult, hfi_usable, ke_v_per_krpm, suggest_hfi,
                           suggest_speed_test)
from srv_common import RpcError, dataclass_from, fnum, motor_params, speed_params

EST_KEYS = ("rs", "l0", "flux", "k_esdq", "k_vel")


def est_values(d: Optional[dict]) -> dict:
    """estimator parameters from the GUI (SI units: ohm, H, V*s, rad/s, rad/s); missing / null -> None (not written)"""
    d = d or {}
    out = {}
    for k in EST_KEYS:
        v = fnum(d.get(k))
        out[k] = v if math.isfinite(v) else None
    return out


def hfi_params(d: Optional[dict]) -> HfiParams:
    """HfiParams from the GUI (the field names of the dataclass; ld / lq in H)"""
    hp = dataclass_from(HfiParams, d)
    for k in ("mode", "pulse_cycles", "pol_cycles", "settle_cycles"):
        setattr(hp, k, int(round(float(getattr(hp, k)))))
    for k in ("init_detect", "pol_invert"):
        setattr(hp, k, bool(getattr(hp, k)))
    hp.control = "speed" if str(hp.control) == "speed" else "torque"
    return hp


def _wrap_deg(x: float) -> float:
    return ((x + 180.0) % 360.0) - 180.0


class RotorMixin:
    # ================================================================== sensorless estimator
    def _est_sp(self, sp: Optional[dict], base_rpm):
        """est_tune_params of the PyQt GUI: the speed-loop settings, the diagnostic speed when it is not on auto"""
        p = speed_params(sp)
        b = fnum(base_rpm)
        if math.isfinite(b) and b > 0:
            p.base_rpm = b
        return p

    def m_est_derived(self, motor: dict):
        """suggested diagnostic speed (the 'auto' value of the field), no board access"""
        return {"base_rpm": suggest_speed_test(motor_params(motor), self.limits)["base_rpm"]}

    def m_est_read(self):
        t = self._need_tuner()
        ep = self.job(lambda: t.read_est_params() if t.has_est_params() else None)
        if not ep:
            self.log("no run-time estimator parameters in this firmware")
        return ep

    def m_est_write(self, values: dict):
        t = self._need_tuner()
        v = est_values(values)

        def work():
            t.write_est_params(**v)
            return t.read_est_params()
        ep = self.job(work)
        self.log("estimator parameters written: " + ", ".join(f"{k}={x:.6g}" for k, x in ep.items()))
        return ep

    def m_est_capture(self, sp: Optional[dict] = None, motor: Optional[dict] = None, base_rpm=None):
        t = self._need_tuner()
        p = self._est_sp(sp, base_rpm)
        if motor:
            t.motor = motor_params(motor)
        self.log("estimator diagnostics: the motor will run ...")
        self.job(lambda: t.capture_estimator(p))
        self.log("diagnostics done, motor stopped")
        return True

    def m_est_calibrate_flux(self, sp: Optional[dict] = None, motor: Optional[dict] = None, base_rpm=None,
                             apply: bool = True):
        """apply: 'write the result to the target' and the firmware has run-time estimator parameters (the GUI knows)"""
        t = self._need_tuner()
        p = self._est_sp(sp, base_rpm)
        if motor:
            t.motor = motor_params(motor)
        apply = bool(apply)
        self.log("flux calibration at three speeds: the motor will run ..." + ("" if apply else " (measure only)"))
        res = self.job(lambda: t.calibrate_flux(p, apply=apply))
        self._est_final(res)
        self.log("flux calibration finished")
        return res.params

    def m_est_tune_pll(self, sp: Optional[dict] = None, motor: Optional[dict] = None, base_rpm=None, apply: bool = True):
        t = self._need_tuner()
        p = self._est_sp(sp, base_rpm)
        if motor:
            t.motor = motor_params(motor)
        self.log("PLL filter scan with speed steps: the motor will run ...")

        def work():
            res = t.tune_pll(p, apply=bool(apply))
            return res, t.read_est_params()
        res, ep = self.job(work)
        self._est_final(res)
        self.log("PLL filter scan finished")
        return ep

    def _est_final(self, res):
        """the tuner sets table / params of its last result after the capture callback: show the result once more (the
        Qt GUI got it through a queued signal, i.e. complete)"""
        ev = self.cap_est(res)
        if ev is not None:
            self.emit("capture", ev)

    def m_est_live_start(self, sp: Optional[dict] = None, motor: Optional[dict] = None, base_rpm=None):
        """runs until live.stop / stop; the reply comes when the live mode has ended"""
        t = self._need_tuner()
        p = self._est_sp(sp, base_rpm)
        if motor:
            t.motor = motor_params(motor)
        drain = self.live_drain()
        self.log("live estimator diagnostics: parameter edits are written immediately. Press the button again to stop.")
        self.live_job("e", lambda: t.live_est(p, drain))
        self.log("live mode ended")
        return True

    def m_est_live_params(self, values: dict):
        """while the estimator live mode runs: the parameters to write (the GUI sends them 500 ms after the last edit)"""
        self.live_cmds.put(("est_params", est_values(values)))
        return True

    def cap_est(self, res):
        """an estimator capture (estimator tab, live mode, flux / PLL tuning, turnkey): kind "emf" axis "e" - alpha / beta
        as the base event (the turnkey trace uses them) plus angle error, speeds and the diagnostics text (on_est_capture)"""
        if not isinstance(res, EstResult) or res.capture is None:
            return None
        cap, d = res.capture, res.diag
        pp = float(getattr(getattr(self.tuner, "motor", None), "pole_pairs", 4) or 4)
        conv = 1.0 / (MCF_RPM_TO_RADS * pp)
        ok = bool(d and d.ok)
        amp = d.emf_amp if ok else 1.0
        ang = np.degrees(np.arcsin(np.clip(-np.asarray(cap.data[FW.ESF_D], float) / max(amp, 1e-6), -1, 1)))
        rows = []
        if ok:
            flux_p = res.params["flux"] if res.params else float("nan")
            ke = ke_v_per_krpm(d.flux_suggest, pp)
            rows.append(f"true speed <b>{abs(d.omega_true) * conv:.0f} rpm</b> &nbsp; estimate {abs(d.omega_est) * conv:.0f} rpm "
                        f"&nbsp; back-EMF <b>{d.emf_amp:.2f} V</b> &nbsp; flux = <b>{d.flux_suggest * 1e3:.3f} mV*s</b> "
                        f"(parameter {flux_p * 1e3:.3f}) &nbsp; Ke = {d.flux_suggest * pp:.5f} V/(rad/s mech) "
                        f"= <b>{ke[0]:.3f} V/krpm</b> (line-to-line peak), RMS {ke[1]:.3f} V/krpm")
            rows.append(f"PLL angle error: mean <b>{d.angle_mean_deg:+.2f} deg</b>, rms {d.angle_rms_deg:.2f} deg &nbsp; "
                        f"speed noise {d.noise_rpm:.1f} rpm, ripple at the electrical frequency {d.ripple_rpm_1x:.1f} rpm")
            rows.append(f"DC component of the measured currents: i_alpha {d.dc_alpha_a * 1e3:+.0f} mA, "
                        f"i_beta {d.dc_beta_a * 1e3:+.0f} mA &nbsp; back-EMF fit residual {d.emf_noise_pct:.1f} %")
            if math.isfinite(flux_p) and abs(d.flux_suggest / flux_p - 1) > 0.01:
                rows.append(f"<span class='warn'>flux parameter differs by {(flux_p / d.flux_suggest - 1) * 100:+.1f} % - "
                            f"the static angle error is about {math.degrees(flux_p / d.flux_suggest - 1):+.1f} deg; "
                            f"use 'Calibrate flux linkage'.</span>")
        else:
            rows.append(f"<span class='err'>{html.escape(d.message if d else 'n/a')}</span>")
        if res.table and "scale" in res.table[0]:
            good = [r for r in res.table if math.isfinite(r["cost"])]
            best = min(good, key=lambda r: r["cost"]) if good else None
            rows.append("PLL filter scan (x scale: steady angle rms / dynamic peak / speed noise / cost):<br>" + " &nbsp;| ".join(
                f"{'<b>' if r is best else ''}x{r['scale']:.2f}: {r['steady']:.2f} / {r['dyn']:.1f} / {r['noise']:.1f} / {r['cost']:.2f}"
                f"{'</b>' if r is best else ''}" for r in res.table))
        return {"kind": "emf", "axis": "e", "t_ms": cap.t * 1e3, "alpha": cap.data[FW.ES_A], "beta": cap.data[FW.ES_B],
                "angle": ang, "speed": np.asarray(cap.data[FW.OMEGA], float) * conv,
                "true_rpm": abs(d.omega_true) * conv if ok else None,
                "diag": d, "params": res.params, "table": res.table, "html": "<br>".join(rows)}

    # ================================================================== HFI (standstill)
    def m_hfi_suggest(self, motor: dict, hp: dict):
        """do_hfi_suggest: injection / pulse settings from the motor data (no board access)"""
        p = hfi_params(hp)
        s = suggest_hfi(motor_params(motor), p.ld, p.lq, p.mode, p.fh)
        self.log(f"HFI settings suggested from the motor data: Vh {s['vh']:.2f} V, scan pulse {s['pulse_v']:.2f} V x {s['pulse_cycles']}, "
                 f"polarity pulse {s['pol_v']:.2f} V x {s['pol_cycles']}, PLL {s['pll_bw_hz']:.0f} Hz, slew {s['i_slew']:.0f} A/s")
        return s

    def _hfi_job(self, t, fn, target: Optional[float]):
        """runs the HFI test; result -> event capture kind "hfi"; on a failure the pulse scan (if any) is shown too"""
        try:
            res = self.job(fn)
        except Exception:
            r = getattr(t, "hfi_last", None)
            if r is not None and r.scan is not None:
                self.emit("capture", self.hfi_event(r, None, failed=True))
            raise
        ev = self.hfi_event(res, target)
        self.emit("capture", ev)
        return {"locked": ev["locked"], "theta_det_deg": res.theta_det_deg, "rpm_end": res.rpm_end}

    def m_hfi_run(self, hp: dict, full: bool = True, motor: Optional[dict] = None):
        """do_hfi: full = pulses then closed loop from standstill (Run HFI test); False: initial position only"""
        t = self._need_tuner()
        p = hfi_params(hp)
        if not hfi_usable(p.ld, p.lq):
            self.log("HFI needs Ld and Lq to differ by at least 10 %")
            raise RpcError("HFI needs Ld and Lq to differ by at least 10 %", logged=True)
        if motor:
            t.motor = motor_params(motor)
        self.log("HFI test: " + ("pulses, then closed loop from standstill" if full else "initial position only"))
        return self._hfi_job(t, (lambda: t.run_hfi(p)) if full else (lambda: t.hfi_pulses(p)), None)

    def m_hfi_spinup(self, hp: dict, target_rpm: float, motor: Optional[dict] = None):
        """do_hfi_spinup: IPD + HFI from standstill to target_rpm (the selected percentage of the nominal speed)"""
        t = self._need_tuner()
        p = hfi_params(hp)
        target = float(target_rpm)
        if not hfi_usable(p.ld, p.lq):
            raise RpcError("HFI needs Ld and Lq to differ by at least 10 %")
        if motor:
            t.motor = motor_params(motor)
        p.control, p.speed_rpm = "speed", target
        p.init_detect = True
        p.max_rpm = 1.2 * target
        p.t_hold, p.t_run = 0.12, 0.6
        self.log(f"HFI spin-up: pulses, then HFI from standstill to {target:.0f} rpm")
        return self._hfi_job(t, lambda: t.run_hfi(p), target)

    @staticmethod
    def hfi_event(r: HfiResult, target: Optional[float] = None, failed: bool = False) -> dict:
        """the HFI result as on_hfi_result / _hfi_show_scan of the PyQt GUI shows it (angles in deg, time in ms)"""
        ev: dict = {"kind": "hfi", "failed": bool(failed), "scan": None, "cap": None, "rows": [], "locked": False}
        if r.scan is not None and np.any(r.scan):
            phi = np.radians(r.scan_deg)
            a = np.column_stack([np.ones_like(phi), np.cos(2 * phi), np.sin(2 * phi)])
            c, *_ = np.linalg.lstsq(a, r.scan, rcond=None)
            x = np.linspace(-180, 180, 361)
            xr = np.radians(x)
            det = _wrap_deg(r.theta_det_deg)
            scan = {"deg": r.scan_deg, "rise": r.scan, "fit_x": x, "fit_y": c[0] + c[1] * np.cos(2 * xr) + c[2] * np.sin(2 * xr),
                    "det": det, "pol_x": None, "pol_y": None}
            if r.pol is not None and np.any(r.pol):
                scan["pol_x"] = [det, ((det + 360.0) % 360.0) - 180.0]     # +d and -d (det - 180 deg)
                scan["pol_y"] = [float(r.pol[0]), float(r.pol[1])]
            ev["scan"] = scan
        if failed:
            return ev
        cap = r.cap
        if cap is not None:
            d = cap.data
            t = np.arange(len(d["mcf.hfi.err"])) * cap.dt * 1000.0
            sim = "sim.theta_true" in d
            ev["cap"] = {"t_ms": t, "theta": np.degrees(np.unwrap(d["mcf.hfi.theta"])), "err": np.degrees(d["mcf.hfi.err"]),
                         "iq": d[FW.I_Q], "id": d[FW.I_D], "rpm": d["mcf.hfi.rpm"],
                         "theta_true": np.degrees(np.unwrap(d["sim.theta_true"])) if sim else None,
                         "err_true": hfi_model.angle_error_deg(d["mcf.hfi.theta"], d["sim.theta_true"]) if sim else None,
                         "rpm_true": d["sim.rpm_true"] if sim else None}
        rows = [("Start angle (pulses)", f"{r.theta_det_deg:.1f} deg el", True),
                ("Anisotropy measured / expected", f"{r.aniso:.3f} / {r.aniso_exp:.3f}", bool(r.aniso >= 0.3 * r.aniso_exp)),
                ("Polarity contrast", f"{r.pol_metric:+.3f}", bool(abs(r.pol_metric) >= 0.02))]
        if cap is not None:
            rows += [("Torque current reached", f"{r.iq_end:.2f} A", True), ("Speed at the end", f"{r.rpm_end:.0f} rpm", True),
                     ("PLL error estimate (rms)", f"{r.err_rms_deg:.1f} deg", bool(r.err_rms_deg < 10.0))]
            if not math.isnan(r.true_err_rms_deg):
                rows.append(("True angle error (simulation)", f"{r.true_err_rms_deg:.2f} deg rms, {r.true_err_max_deg:.1f} max",
                             bool(r.true_err_max_deg < 15.0)))
        locked = bool(r.locked)
        if target and cap is not None:
            reached = bool(abs(r.rpm_end) >= 0.9 * target and r.rpm_end * target > 0)
            rows.append(("Spin-up target", f"{target:.0f} rpm: reached {r.rpm_end:.0f} rpm", reached))
            locked = bool(locked and reached)
        rows.append(("Result", "observer locked" if locked else "NOT locked", locked))
        ev["rows"] = [list(x) for x in rows]
        ev["locked"] = locked
        ev["target"] = target
        return ev

    def cap_hfi(self, res):
        """an HfiResult passed to on_capture (the tuner does not do this today): the same event as hfi.run"""
        return self.hfi_event(res) if isinstance(res, HfiResult) else None

    # ------------------------------------------------------------------ firmware export (Parameters / firmware export tab)
    def export_rows_hfi(self, ctx: dict) -> list:
        """hfi_export_rows of the PyQt GUI: the IPD + HFI start settings for the generated firmware; [] when the start is
        not selected (or not possible: too little saliency).  ctx = exportCtx() of the GUI: ctx["hfi"] = {en, pct,
        params: HfiParams fields (ld / lq in H)}, ctx["motor"] = MotorParams fields, ctx["current"] (ld_uh / lq_uh) as
        the fallback for Ld / Lq."""
        h = (ctx or {}).get("hfi") or {}
        prm = dict(h.get("params") or {})
        cur = (ctx or {}).get("current") or {}
        for k in ("ld", "lq"):
            if prm.get(k) is None and cur.get(f"{k}_uh") is not None:
                prm[k] = float(cur[f"{k}_uh"]) * 1e-6
        hp = hfi_params(prm)
        if not (h.get("en") and hfi_usable(hp.ld, hp.lq)):
            return []
        pct = fnum(h.get("pct"), 20.0)
        n_rated = fnum(((ctx or {}).get("motor") or {}).get("rated_speed_rpm"), float("nan"))
        target = pct / 100.0 * n_rated
        mode = "square wave, half the PWM frequency" if hp.mode == 0 else f"sine, {hp.fh:.0f} Hz"
        tab = "HFI tab"
        return [("HFI start: initial position detection + HFI", "1", "", f"{tab}: enabled", "MCF_HFI_ENABLE", 1.0),
                ("HFI: injection signal (0 = square wave, 1 = sine)", f"{hp.mode}", "", f"{tab}: {mode}", "MCF_HFI_INJ_MODE", float(hp.mode)),
                ("HFI: injection amplitude Vh", f"{hp.vh:.2f}", "V", tab, "MCF_HFI_VH", hp.vh),
                ("HFI: sine frequency", f"{hp.fh:.0f}", "Hz", tab, "MCF_HFI_FH", hp.fh),
                ("HFI: PLL natural frequency", f"{2 * math.pi * hp.pll_bw_hz:.1f}", "rad/s", f"{tab}: {hp.pll_bw_hz:.0f} Hz",
                 "MCF_HFI_PLL_BW", 2 * math.pi * hp.pll_bw_hz),
                ("HFI: PLL damping", f"{hp.zeta:.2f}", "", tab, "MCF_HFI_PLL_ZETA", hp.zeta),
                ("HFI: cross-saturation compensation", f"{math.radians(hp.cs_deg_per_a):.5f}", "rad/A", tab, "MCF_HFI_CS_COMP",
                 math.radians(hp.cs_deg_per_a)),
                ("HFI: handover to the back-EMF estimator", f"{target:.0f}", "rpm", f"{pct:.0f} % of the nominal speed",
                 "MCF_HFI_HANDOVER_RPM", target),
                ("HFI: scan pulse", f"{hp.pulse_v:.2f}", "V", tab, "MCF_HFI_PULSE_V", hp.pulse_v),
                ("HFI: scan pulse length (cycles of 50 us)", f"{hp.pulse_cycles}", "", tab, "MCF_HFI_PULSE_CYCLES", float(hp.pulse_cycles)),
                ("HFI: polarity pulse", f"{hp.pol_v:.2f}", "V", tab, "MCF_HFI_POL_V", hp.pol_v),
                ("HFI: polarity pulse length (cycles)", f"{hp.pol_cycles}", "", tab, "MCF_HFI_POL_CYCLES", float(hp.pol_cycles)),
                ("HFI: pulse settle time (cycles)", f"{hp.settle_cycles}", "", tab, "MCF_HFI_SETTLE_CYCLES", float(hp.settle_cycles)),
                ("HFI: pulse current limit", f"{hp.pulse_imax:.1f}", "A", tab, "MCF_HFI_PULSE_IMAX", hp.pulse_imax),
                ("HFI: smallest accepted polarity contrast", f"{hp.pol_min:.4f}", "", tab, "MCF_HFI_POL_MIN", hp.pol_min),
                ("HFI: invert the polarity decision", f"{int(hp.pol_invert)}", "", tab, "MCF_HFI_POL_INVERT", float(hp.pol_invert))]

