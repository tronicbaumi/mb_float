"""
srv_export.py -- engine methods of the tab(s) Parameters / firmware export (and loading a motorBench motor file)
(mixin of mc_tuner_server.Server; PyQt GUI: _build_export_page / export_rows / do_export*, do_load_motor_xml).

The PyQt export reads the widgets of every tab. Here the GUI sends its export context (state.svelte.js exportCtx(); each
tab adds its part with onExportCtx) with every call that needs it; the rows are built from it and the engine's own state
(self.meas incl. cogging, self.motor_cfg, self.motor_xml). Keys of ctx (all optional; missing values = the defaults of the
PyQt spin boxes):

    motor     {rated_voltage, rated_current, rated_speed_rpm, pole_pairs, kv_rpm_per_v}
    current   {kp_d, ki_d, kp_q, ki_q, r, ld_uh, lq_uh}
    speed     {kp_w, ki_w}
    est       {rs [ohm], l0 [H], flux [V*s], k_esdq, k_vel}
    export    {dir, name, opt, oc, nmot, m1name, harness}   (this tab)
    hardware  {board}, boot {baud, image}, rotor {sel}, hfi, hall, qei (the other tabs; their mixins add rows / checks:
              export_rows_hfi / _hall / _qei(ctx), export_check_hall / _qei / _hardware(ctx))
    ee        {en, amp, song, gap}                          (menu Options > EE: music through the motor, music.py)

The values edited by hand in the table (x_overrides) and the parameter sets of motors 2-4 (x_sets) are kept here.
"""
from __future__ import annotations

import datetime
import glob
import math
import os
import shutil
import tempfile
import threading
import traceback
from types import SimpleNamespace
from typing import Optional

import boot_compat
import boot_image
import boot_update
import fieldweak
import fw_export
import fw_source
import hardware
import modulation
import motor_xml
import mplab_project
import music
import single_shunt
import ai_speed
import sbom
from mc_tuner_core import (MCF_RPM_TO_RADS, VLIM_PER_VDC, HardwareBackend, MotorMeasurement, SimBackend, ke_text,
                           ke_v_per_krpm)
from srv_common import HERE, RpcError, fnum

DEFAULT_XDIR = os.path.normpath(os.path.join(HERE, "..", "generated"))
MOTORS_DIR = os.path.normpath(os.path.join(HERE, "..", "motors"))
SRC_PROJECT = os.path.normpath(os.path.join(os.path.dirname(fw_source.DEFAULT_CONFIG), ".."))
OPT_LEVELS = (("-O2  speed (default)", "2"), ("-O3  maximum speed", "3"), ("-Os  smallest code", "s"), ("-O1", "1"))


class ExportMixin:
    # motorBench motor file written into every generated project (motor 1)
    EXPORT_MOTOR_XML = "motor_m1.xml"
    # display unit of a table value -> firmware unit of the macro (number = shown value x scale)
    X_SCALE = {"MCF_LD": 1e-6, "MCF_LQ": 1e-6, "MCF_L0": 1e-6, fw_export.PWM_MACRO: 1e3}
    # the measurement sets these to its test envelope (75 % back-EMF, 1 kHz electrical, abort current); the generated
    # project runs the motor in its application, so they follow the nameplate instead
    RUN_LIMIT_KEYS = ("speedMaxRpm", "overspeedRpm", "iqMax")
    OVERSPEED_RATIO = 1.3

    def init_export(self):
        self.x_overrides: dict = {}                    # macro -> value edited by hand (firmware unit)
        self.x_sets: dict = {}                         # motor k (2..4) -> parameter set {name, macros, rows, label}
        self.x_lock = threading.Lock()
        self.x_running = False                         # an export (generate / build / program) runs
        self.x_project_dir = ""                        # project folder of the last ctx (connect: its ELF is a candidate)

    # -------------------------------------------------------------- the context of the GUI
    @staticmethod
    def _xctx(ctx: Optional[dict]) -> SimpleNamespace:
        """the values of the tabs (ctx of exportCtx()) with the defaults of the PyQt spin boxes"""
        ctx = ctx or {}

        def g(part, key, default):
            v = fnum((ctx.get(part) or {}).get(key), default)
            return v if math.isfinite(v) else default
        x = ctx.get("export") or {}
        opt = str(x.get("opt") or "2")
        try:
            nmot = int(x.get("nmot") or 1)
        except (TypeError, ValueError):
            nmot = 1
        return SimpleNamespace(
            ctx=ctx,
            pp=int(round(g("motor", "pole_pairs", 4))), i_rated=g("motor", "rated_current", 9.01),
            v_rated=g("motor", "rated_voltage", 24.0), n_rated=g("motor", "rated_speed_rpm", 4000.0),
            kp_d=g("current", "kp_d", 0.2535), ki_d=g("current", "ki_d", 633.7),
            kp_q=g("current", "kp_q", 0.2535), ki_q=g("current", "ki_q", 633.7),
            ld_uh=g("current", "ld_uh", 102.0), lq_uh=g("current", "lq_uh", 132.5),
            kp_w=g("speed", "kp_w", 0.0141), ki_w=g("speed", "ki_w", 0.235),
            rs=g("est", "rs", 0.241), l0=g("est", "l0", 117.25e-6), flux=g("est", "flux", 9.2823e-3),
            k_esdq=g("est", "k_esdq", 731.8), k_vel=g("est", "k_vel", 456.5),
            dir=str(x.get("dir") if x.get("dir") is not None else DEFAULT_XDIR).strip(),
            name=str(x.get("name") if x.get("name") is not None else "sensorless_foc").strip(),
            opt=opt if opt in ("1", "2", "3", "s") else "2",
            oc=min(fw_export.I_FULLSCALE_A, max(1.0, g("export", "oc", fw_export.DEFAULT_OC_PEAK_A))),
            nmot=min(fw_export.MAX_MOTORS, max(1, nmot)),
            harness=bool(x.get("harness")),
            m1name=str(x.get("m1name") or "").strip() or "motor 1",
            fw_en=bool((ctx.get("fw") or {}).get("en")),
            modulation=str((ctx.get("modulation") or {}).get("id") or modulation.DEFAULT),
            shunt=str((ctx.get("shunt") or {}).get("mode") or single_shunt.DEFAULT),
            ai=bool((ctx.get("aispeed") or {}).get("on")), ai_j=g("aispeed", "inertia", 0.0), ai_bw=g("speed", "bw", 15.0),
            ee=ctx.get("ee") if isinstance(ctx.get("ee"), dict) and ctx["ee"].get("en") else None)

    def export_project_dir(self, ctx: Optional[dict]) -> str:
        c = self._xctx(ctx)
        return os.path.join(c.dir, c.name + ".X")

    def export_elf_candidates(self) -> list:
        """ELFs of the export project (connect: the firmware on the chip may be this build)"""
        try:
            return sorted(glob.glob(os.path.join(self.x_project_dir, "out", "*", "*.elf"))) if self.x_project_dir else []
        except Exception:                                      # noqa: BLE001
            return []

    # -------------------------------------------------------------- the rows (export_rows of MC_tuner.py)
    def export_rows(self, ctx: Optional[dict], edited: bool = True, strict: bool = False) -> list:
        """(parameter, value, unit, source, macro, number) for every identified / tuned parameter.
        number is the value written into the firmware (None: informational only).  With edited, the values changed by
        hand in the table replace the identified / tuned ones.  strict: a failing row provider of another tab raises
        (generate) instead of leaving its rows out (table)."""
        c = self._xctx(ctx)
        rows = self._export_base_rows(c, strict)
        return self._apply_export_edits(rows, c) if edited else rows

    def _export_scale(self, macro: str) -> float:
        if macro in self.X_SCALE:
            return self.X_SCALE[macro]
        for name, fac, _d in fw_source.MOT_MACROS.values():
            if name == macro:
                return fac
        return 1.0

    @staticmethod
    def _export_editable(row) -> bool:
        num = row[5]
        return isinstance(num, (int, float)) and not isinstance(num, bool) and row[4] != "MCF_FAULT_I_PEAK"

    def _apply_export_edits(self, rows: list, c: SimpleNamespace) -> list:
        ov = self.x_overrides
        if not ov:
            return rows
        out = []
        for row in rows:
            name, val, unit, src, macro, num = row
            if macro in ov and self._export_editable(row):
                new = ov[macro]
                row = (name, f"{new / self._export_scale(macro):.6g}", unit, f"edited (was {val})", macro, new)
            out.append(row)
        if "MCF_KE_MECH" in ov:                     # derived displays follow an edited Ke
            pp = ov.get("MCF_POLE_PAIRS", float(c.pp))
            flux = ov["MCF_KE_MECH"] / pp
            ll, rms, ph = ke_v_per_krpm(flux, pp)
            for i, row in enumerate(out):
                if row[0].startswith("Flux linkage"):
                    out[i] = (row[0], f"{flux * 1e3:.4f}", row[2], "from the edited Ke", row[4], row[5])
                elif row[0] == "BEMF constant, line-to-line peak":
                    out[i] = (row[0], f"{ll:.3f}", row[2], f"RMS {rms:.3f} V/krpm, phase peak {ph:.3f} V/krpm (edited Ke)",
                              row[4], row[5])
        return out

    def _export_base_rows(self, c: SimpleNamespace, strict: bool = False) -> list:
        m = self.meas

        def src(a, measured):
            return "measured" if (math.isfinite(measured) and abs(a - measured) <= 2e-3 * max(abs(measured), 1e-12)) else "entered / tuned"
        pp = c.pp
        l0_uh, flux_mvs = c.l0 * 1e6, c.flux * 1e3
        ke = ke_v_per_krpm(c.flux, pp)
        rows = [("Pole pairs", f"{pp}", "", "motor data", "MCF_POLE_PAIRS", float(pp)),
                ("Rated current (peak)", f"{c.i_rated:.2f}", "A", "motor data", "MCF_I_RATED", c.i_rated),
                ("Stator resistance Rs (line-neutral)", f"{c.rs:.4f}", "ohm", src(c.rs, m.r_phase), "MCF_RS", c.rs),
                ("Inductance Ld", f"{c.ld_uh:.1f}", "uH", src(c.ld_uh * 1e-6, m.ld), "MCF_LD", c.ld_uh * 1e-6),
                ("Inductance Lq", f"{c.lq_uh:.1f}", "uH", src(c.lq_uh * 1e-6, m.lq), "MCF_LQ", c.lq_uh * 1e-6),
                ("Mean inductance L0 = (Ld+Lq)/2", f"{l0_uh:.1f}", "uH", src(c.l0, 0.5 * (m.ld + m.lq)), "MCF_L0", c.l0),
                ("Flux linkage (BEMF constant, electrical)", f"{flux_mvs:.4f}", "mV*s/rad", src(c.flux, m.flux_e),
                 "(derived, see Ke)", None),
                ("BEMF constant Ke (mechanical)", f"{c.flux * pp:.5f}", "V/(rad/s)", "= flux x pole pairs",
                 "MCF_KE_MECH", c.flux * pp),
                ("BEMF constant, line-to-line peak", f"{ke[0]:.3f}", "V/krpm",
                 f"RMS {ke[1]:.3f} V/krpm, phase peak {ke[2]:.3f} V/krpm", "(derived, see Ke)", None),
                ("Overcurrent trip, phase peak (software; CMP3 short-circuit window at full scale)", f"{c.oc:.1f}", "A",
                 "board maximum 22 A" if c.oc >= 21.95 else "entered", "MCF_FAULT_I_PEAK", c.oc),
                ("Current PI d: Kp", f"{c.kp_d:.4f}", "V/A", "tuned", "MCF_KP_ID", c.kp_d),
                ("Current PI d: Ki", f"{c.ki_d:.1f}", "V/A/s", "tuned", "MCF_KI_ID", c.ki_d),
                ("Current PI q: Kp", f"{c.kp_q:.4f}", "V/A", "tuned", "MCF_KP_IQ", c.kp_q),
                ("Current PI q: Ki", f"{c.ki_q:.1f}", "V/A/s", "tuned", "MCF_KI_IQ", c.ki_q),
                ("Speed PI: Kp", f"{c.kp_w:.5f}", "A/(rad/s el)", "tuned", "MCF_KP_W", c.kp_w),
                ("Speed PI: Ki", f"{c.ki_w:.4f}", "A/(rad/s el)/s", "tuned", "MCF_KI_W", c.ki_w),
                ("Estimator: e_dq filter pole", f"{c.k_esdq:.0f}", "rad/s", "tuned", "MCF_PLL_KFILT_ESDQ", c.k_esdq),
                ("Estimator: speed filter pole", f"{c.k_vel:.0f}", "rad/s", "tuned", "MCF_PLL_KFILT_VEL", c.k_vel)]

        def f(v, scale, d):
            return "n/a" if not math.isfinite(v) else f"{v * scale:.{d}f}"
        info = "- (not used by the firmware)"
        rows += [("Inertia", f(m.inertia, 1e6, 2), "x1e-6 kg*m^2", "measured" if math.isfinite(m.inertia) else "-", info, None),
                 ("Coulomb friction", f(m.tf, 1e3, 3), "mNm", "measured" if math.isfinite(m.tf) else "-", info, None),
                 ("Viscous damping", f(m.b, 1e6, 2), "uNm*s/rad", "measured" if math.isfinite(m.b) else "-", info, None),
                 ("Torque constant Kt", f(m.kt, 1e3, 2), "mNm/A", "measured" if math.isfinite(m.kt) else "-", info, None)]
        cg = m.cogging
        if cg is not None and cg.coef is not None:
            h, _a = cg.dominant()
            rows.append(("Cogging compensation table (12 harmonics)", f"{cg.pp_nm * 1e3:.2f} mNm pp", "A pairs",
                         f"measured at {cg.speed_rpm:.0f} rpm, dominant harmonic {h}", "MCF_COG_TABLE", cg.table()))
        cfg = self.motor_cfg or {}
        for k, val in cfg.items():
            if k in fw_source.MOT_MACROS and k not in ("polePairs",) + self.RUN_LIMIT_KEYS:
                name, fac, desc = fw_source.MOT_MACROS[k]
                rows.append((f"Setup: {desc}", f"{val:.5g}", "", "measured motor", name, val * fac))
        rows += self.run_limit_rows(c)
        rows.append(self.pwm_row(c))
        rows.append(modulation.export_row(c.modulation))
        rows += single_shunt.export_rows(c.shunt)
        rows += ai_speed.export_rows(c.ai)
        rows += fieldweak.export_rows(c.fw_en, self.fw_params(c))
        rows += music.export_rows(c.ee)
        for part in ("hfi", "hall", "qei"):              # rows of the rotor position tabs (their mixins)
            fn = getattr(self, f"export_rows_{part}", None)
            if fn is None:
                continue
            try:
                rows += [tuple(r) for r in (fn(c.ctx) or [])]
            except Exception:                            # noqa: BLE001
                if strict:
                    raise
                traceback.print_exc()
        return rows

    def pwm_row(self, c: SimpleNamespace) -> tuple:
        """PWM frequency of the generated project (the control rate follows it, the values are adapted: fw_export.pwm_adapt)"""
        f0 = fw_export.read_pwm_hal(SRC_PROJECT).freq
        hint = (f"{fw_export.PWM_MIN_HZ / 1e3:.0f} ... {fw_export.PWM_MAX_HZ / 1e3:.0f} kHz, control every PWM period up to "
                f"{fw_export.CONTROL_MAX_HZ / 1e3:.0f} kHz (above: once per 2 periods); tuned at {f0 / 1e3:.0f} kHz (harness) - other "
                "values are adapted on export")
        b = self._export_board(c)
        if b is not None:
            lo, hi, _d = b.pwm_freq
            if math.isfinite(lo) and math.isfinite(hi):
                hint += f"; board {lo / 1e3:.0f} ... {hi / 1e3:.0f} kHz"
        return ("PWM frequency", f"{f0 / 1e3:.1f}", "kHz", hint, fw_export.PWM_MACRO, f0)

    @staticmethod
    def _export_board(c: SimpleNamespace):
        """the board file selected on the Hardware tab (None: none / unreadable)"""
        path = str((c.ctx.get("hardware") or {}).get("board") or "")
        if not path:
            return None
        try:
            return hardware.load_board(path)
        except Exception:                                  # noqa: BLE001
            return None

    def pwm_preview(self, c: SimpleNamespace, macros: dict) -> list:
        """what the export adapts for the PWM frequency of the table (motor 1) - shown before generating"""
        f = macros.get(fw_export.PWM_MACRO)
        if not f:
            return []
        try:
            src = fw_source.FirmwareSource(os.path.join(SRC_PROJECT, "mcf", "mcf_config.h"))
            _m, notes, hal = fw_export.pwm_adapt(macros, f, src, fw_export.read_pwm_hal(SRC_PROJECT), self.meas.inertia)
        except (OSError, ValueError, RuntimeError) as exc:
            return [f"PWM frequency: {exc}"]
        b = self._export_board(c)
        if b is not None:
            lo, hi, _d = b.pwm_freq
            if math.isfinite(lo) and math.isfinite(hi) and not (lo - 1 <= hal.freq <= hi + 1):
                notes.append(f"PWM {hal.freq / 1e3:.1f} kHz is outside the range of the board file {b.name} "
                             f"({lo / 1e3:.0f} ... {hi / 1e3:.0f} kHz)")
        return notes

    def run_limits(self, c: SimpleNamespace) -> dict:
        """Run-time limits for the generated project: rated speed / current from the motor data, the |idq| fault above
        the current limit and below the overcurrent trip, plus the no-load speed the rated voltage allows.
        *_base: from the motor data; the others include values edited by hand (dependent limits follow them)."""
        ov = self.x_overrides
        pp = ov.get("MCF_POLE_PAIRS", float(c.pp))
        oc = c.oc
        n0, iq0 = c.n_rated, min(c.i_rated, 0.9 * oc)
        n, iq = ov.get("MCF_SPEED_MAX_RPM", n0), ov.get("MCF_IQ_MAX", iq0)
        flux = ov["MCF_KE_MECH"] / pp if "MCF_KE_MECH" in ov else c.flux
        n_v = VLIM_PER_VDC * c.v_rated / flux / (MCF_RPM_TO_RADS * pp) if flux > 0 else float("inf")
        return dict(speed_max_base=n0, iq_max_base=iq0, speed_max=n, overspeed=self.OVERSPEED_RATIO * n, iq_max=iq,
                    i_mag=min(oc, max(1.2 * iq, iq + 0.5)), n_noload=n_v)

    def fw_params(self, c: SimpleNamespace) -> dict:
        """field weakening values of the motor (fieldweak.py) with the current limit / Ld / flux of the export (edits included)"""
        ov, lim = self.x_overrides, self.run_limits(c)
        pp = ov.get("MCF_POLE_PAIRS", float(c.pp))
        flux = ov["MCF_KE_MECH"] / pp if "MCF_KE_MECH" in ov else c.flux
        ld = ov.get("MCF_LD", c.ld_uh * 1e-6)
        return fieldweak.fw_params(c.v_rated, lim["iq_max"], ld, flux, pp)

    @staticmethod
    def m_modulation_list():
        """the modulation schemes of the generated firmware -> [{id, num, label, text}] (modulation.py)"""
        return [dict(id=i, num=n, label=lbl, text=t) for i, n, lbl, t in modulation.SCHEMES]

    def m_fw_info(self, ctx: Optional[dict] = None):
        """the field weakening of the generated project for the rotor position selection tab -> {text, warnings, ...}"""
        c = self._xctx(ctx)
        p, lim = self.fw_params(c), self.run_limits(c)
        return dict(p, text=fieldweak.info_text(c.fw_en, p, lim["speed_max"]),
                    warnings=fieldweak.warnings(c.fw_en, p, lim["speed_max"], c.v_rated))

    def run_limit_rows(self, c: SimpleNamespace) -> list:
        lim = self.run_limits(c)
        hint = (f"rated speed; no-load speed at {c.v_rated:.1f} V is {lim['n_noload']:.0f} rpm"
                if math.isfinite(lim["n_noload"]) else "rated speed")
        return [("Run: maximum speed (pot full scale / remote limit)", f"{lim['speed_max_base']:.0f}", "rpm", hint,
                 "MCF_SPEED_MAX_RPM", lim["speed_max_base"]),
                ("Run: overspeed fault", f"{lim['overspeed']:.0f}", "rpm", f"{self.OVERSPEED_RATIO:.1f} x maximum speed",
                 "MCF_FAULT_OVERSPEED_RPM", lim["overspeed"]),
                ("Run: speed-PI current limit", f"{lim['iq_max_base']:.2f}", "A",
                 "rated current" if lim["iq_max_base"] >= c.i_rated - 1e-9 else "90 % of the overcurrent trip",
                 "MCF_IQ_MAX", lim["iq_max_base"]),
                ("Run: |idq| fault (10 ms)", f"{lim['i_mag']:.2f}", "A", "above the current limit, at most the overcurrent trip",
                 "MCF_FAULT_I_MAG", lim["i_mag"])]

    def export_warnings(self, ctx: Optional[dict]) -> list:
        """Plausibility of what the generated project will do with the motor (shown before generating)."""
        c = self._xctx(ctx)
        w = []
        lim = self.run_limits(c)
        if not (self.motor_cfg or {}):
            w.append("no motor setup from a measurement in this session: startup (I-f current, handover speed) and estimator "
                     "thresholds come from the source project's mcf_config.h - run the motor identification (or turnkey) first")
        w += fieldweak.warnings(c.fw_en, self.fw_params(c), lim["speed_max"], c.v_rated)     # speed range vs. voltage
        if c.i_rated > 0.9 * c.oc and "MCF_IQ_MAX" not in self.x_overrides:
            w.append(f"speed-PI current limit set to {lim['iq_max']:.1f} A (90 % of the overcurrent trip "
                     f"{c.oc:.1f} A) instead of the rated {c.i_rated:.1f} A")
        if c.ee and c.harness:
            w.append("music (Options > EE): not part of the firmware with test harness")
        elif c.ee:
            try:
                music.load_songs()
            except (OSError, ValueError) as exc:
                w.append(f"music (Options > EE): {exc}")
        try:
            w += self.pwm_preview(c, self._export_macros(ctx)[0])
        except Exception:                                  # noqa: BLE001
            traceback.print_exc()
        return w

    def _export_macros(self, ctx: Optional[dict], strict: bool = False):
        rows = self.export_rows(ctx, strict=strict)
        macros = {macro: num for (_n, _v, _u, _s, macro, num) in rows if num is not None}
        table = [(n, v, u, macro) for (n, v, u, _s, macro, num) in rows if num is not None]
        return macros, table

    def _export_more_motors(self, c: SimpleNamespace, macros: dict, table: list) -> list:
        out = []
        for k in range(2, c.nmot + 1):
            st = self.x_sets.get(k)
            if st:
                out.append(dict(name=st["name"], macros=st["macros"], rows=st.get("rows") or []))
            else:
                out.append(dict(name=f"motor {k} (copy of motor 1)", macros=dict(macros), rows=list(table)))
        return out

    def _export_slots(self) -> dict:
        """label of the parameter set of motors 2-4 ('same as motor 1' when none is loaded)"""
        return {str(k): (self.x_sets[k]["label"] if k in self.x_sets else "same as motor 1")
                for k in range(2, fw_export.MAX_MOTORS + 1)}

    def _export_table(self, ctx: Optional[dict]) -> dict:
        """the table of the tab (_export_refresh): rows + whether values are edited + the motor slots"""
        self.x_project_dir = self.export_project_dir(ctx)
        out = []
        for row in self.export_rows(ctx):
            name, val, unit, source, macro, num = row
            editable = self._export_editable(row)
            tip = ("double-click to change (unit: " + (unit or "-") + ")" if editable
                   else "set with 'Overcurrent trip' above" if macro == "MCF_FAULT_I_PEAK" else "")
            out.append(dict(name=name, value=val, unit=unit, source=source, macro=macro, editable=editable,
                            info=num is None, edited=source.startswith("edited"), measured=source == "measured", tip=tip))
        return {"rows": out, "edited": bool(self.x_overrides), "sets": self._export_slots()}

    # -------------------------------------------------------------- motor file (do_load_motor_xml)
    def motor_xml_from_measurement(self, c: SimpleNamespace, handle: str) -> "motor_xml.MotorXml":
        """motorBench motor data of the present results + motor data; values not measured are kept from a loaded file"""
        src = self.motor_xml
        mx = motor_xml.MotorXml() if src is None else motor_xml.MotorXml(**{k: getattr(src, k) for k in (
            "nickname", "mfr_company", "mfr_motor_name", "mfr_part_number", "mfr_info", "mchp_part_number",
            "i_rated_peak", "base_speed", "fullscale_base_ratio", "rs", "ld", "lq", "ke", "b", "tf", "j", "version")})
        mx.handle = handle
        if src is None or mx.nickname == src.handle:
            mx.nickname = handle
        m = self.meas
        pp = float(c.pp)
        mx.pole_pairs = pp
        for attr, val in (("rs", m.r_phase), ("ld", m.ld), ("lq", m.lq), ("ke", m.flux_e * pp), ("j", m.inertia),
                          ("tf", m.tf), ("b", m.b)):
            if math.isfinite(val):
                setattr(mx, attr, float(val))
        mx.i_rated_cont = float(c.i_rated)
        if not (math.isfinite(mx.i_rated_peak) and mx.i_rated_peak >= mx.i_rated_cont):
            mx.i_rated_peak = mx.i_rated_cont
        mx.v_rated = float(c.v_rated)
        mx.rated_speed = float(c.n_rated) * MCF_RPM_TO_RADS
        if not (math.isfinite(mx.base_speed) and 0 < mx.base_speed <= mx.rated_speed):
            mx.base_speed = mx.rated_speed
        if not mx.mfr_info:
            mx.mfr_info = f"measured with the MC tuner (MCLV-48V-300W) on {datetime.date.today():%Y-%m-%d}"
        return mx

    def motor_xml_for_export(self, c: SimpleNamespace, macros: dict, handle: str) -> "motor_xml.MotorXml":
        """motorBench motor data of motor 1 of the generated project: Rs, Ld, Lq, Ke, pole pairs and rated current as written
        into the firmware (including values edited in the table); J, B, Tf from the results; the rest from a loaded file"""
        mx = self.motor_xml_from_measurement(c, handle)
        for attr, macro in (("rs", "MCF_RS"), ("ld", "MCF_LD"), ("lq", "MCF_LQ"), ("ke", "MCF_KE_MECH"),
                            ("pole_pairs", "MCF_POLE_PAIRS"), ("i_rated_cont", "MCF_I_RATED")):
            v = macros.get(macro)
            if v is not None and math.isfinite(v):
                setattr(mx, attr, float(v))
        if not (math.isfinite(mx.i_rated_peak) and mx.i_rated_peak >= mx.i_rated_cont):
            mx.i_rated_peak = mx.i_rated_cont
        return mx

    def m_motor_xml_load(self, path: str, pole_pairs: float = 4):
        """loads a motorBench motor file: results (event measurement) + the nameplate the GUI puts into the motor data
        -> {v, i, n, pp} (only the values in the file), handle, dir"""
        try:
            mx = motor_xml.load_motor_xml(path)
        except Exception as exc:                                       # noqa: BLE001
            raise RpcError(f"{path}:\n{exc}") from None
        self.motor_xml = mx
        nameplate = {}
        pp = int(round(fnum(pole_pairs, 4.0)))
        if math.isfinite(mx.pole_pairs):
            pp = nameplate["pp"] = int(round(mx.pole_pairs))
        if math.isfinite(mx.i_rated_cont):
            nameplate["i"] = float(mx.i_rated_cont)
        if math.isfinite(mx.v_rated):
            nameplate["v"] = float(mx.v_rated)
        if math.isfinite(mx.rated_speed):
            nameplate["n"] = float(mx.rated_speed / MCF_RPM_TO_RADS)
        m = MotorMeasurement(pole_pairs=pp, r_phase=mx.rs, ld=mx.ld, lq=mx.lq, flux_e=mx.flux_e,
                             inertia=mx.j, tf=mx.tf, b=mx.b)
        self.set_meas(m)
        self.log(f"motorBench motor '{mx.handle}' loaded from {path}: Rs {mx.rs:.4g} ohm, Ld / Lq {mx.ld * 1e6:.4g} / "
                 f"{mx.lq * 1e6:.4g} uH, flux {mx.flux_e * 1e3:.4g} mV*s ({ke_text(mx.flux_e, pp)}), J {mx.j:.3g} kg*m^2; motor data set from the "
                 f"nameplate. 'Apply to the other tabs' copies the values to the controller / estimator tabs")
        for n in mx.notes:
            self.log(f"   {n}")
        return {"nameplate": nameplate, "handle": mx.handle, "dir": os.path.dirname(path)}

    # -------------------------------------------------------------- table
    def m_export_info(self):
        """defaults of the tab: output directory, motor files, optimisation levels, overcurrent range, motors"""
        return {"dir": DEFAULT_XDIR, "motors_dir": MOTORS_DIR, "here": HERE, "opt_levels": [list(o) for o in OPT_LEVELS],
                "oc_default": fw_export.DEFAULT_OC_PEAK_A, "oc_max": fw_export.I_FULLSCALE_A, "max_motors": fw_export.MAX_MOTORS,
                "boot_baud": boot_update.BOOT_BAUD, "tmp": tempfile.gettempdir()}

    def m_export_rows(self, ctx: Optional[dict] = None):
        """the table (Refresh values): {rows: [{name, value, unit, source, macro, editable, info, edited, measured, tip}],
        edited, sets}"""
        return self._export_table(ctx)

    def m_export_macros(self, ctx: Optional[dict] = None):
        """macro -> value as written into the firmware (scripts / tests)"""
        return self._export_macros(ctx)[0]

    def m_export_warnings(self, ctx: Optional[dict] = None):
        return self.export_warnings(ctx)

    def m_export_set_value(self, ctx: Optional[dict], macro: str, text):
        """Change one firmware value by hand (text in the unit shown in the table) -> {error: '' or the reason, + the table}"""
        err = self.set_export_value(ctx, macro, text)
        if err:
            self.log(f"export: {macro} not changed - {err}")
        return dict(self._export_table(ctx), error=err)

    def set_export_value(self, ctx: Optional[dict], macro: str, shown) -> str:
        """'' or the reason the value was refused (set_export_value of MC_tuner.py)"""
        c = self._xctx(ctx)
        try:
            shown = float(str(shown).strip().replace(",", "."))
        except (TypeError, ValueError):
            shown = float("nan")
        base = {r[4]: r for r in self.export_rows(ctx, edited=False)}
        if macro not in base or not self._export_editable(base[macro]):
            return f"{macro} cannot be edited here"
        if not math.isfinite(shown):
            return "not a number"
        num = shown * self._export_scale(macro)
        trial = dict(self.x_overrides)
        if abs(num - base[macro][5]) <= 1e-9 * max(abs(base[macro][5]), 1e-12):
            trial.pop(macro, None)                          # back to the identified / tuned value
        else:
            trial[macro] = num
        old = self.x_overrides
        self.x_overrides = trial
        try:
            macros, _t = self._export_macros(ctx)
            fw_export.check_updates(dict(macros, MCF_FAULT_I_PEAK=c.oc))
        except ValueError as exc:
            self.x_overrides = old
            return str(exc)
        self.log(f"export: {macro} = {num:.6g}" +
                 (" (edited by hand)" if macro in trial else " (back to the identified / tuned value)"))
        return ""

    def m_export_reset_edits(self, ctx: Optional[dict] = None):
        if self.x_overrides:
            self.log("export: values edited by hand reset (" + ", ".join(self.x_overrides) + ")")
        self.x_overrides = {}
        return self._export_table(ctx)

    def m_export_load_set(self, k: int, path: str):
        """parameter set of motor k (2-4): a parameters.json of a generated project (its motor 1) or a saved set"""
        k = int(k)
        if not 2 <= k <= fw_export.MAX_MOTORS:
            raise RpcError(f"motor {k}: only motors 2 ... {fw_export.MAX_MOTORS} take a parameter set")
        try:
            sets = fw_export.load_parameter_set(path)
        except Exception as exc:                                       # noqa: BLE001
            raise RpcError(str(exc)) from None
        st = sets[0]
        if len(sets) > 1:                                              # a project's parameters.json: take its motor 1
            self.log(f"{os.path.basename(path)} holds {len(sets)} motors: motor 1 of it ('{st['name']}') is used")
        st = dict(st, label=f"{st['name']}  ({os.path.basename(path)})")
        self.x_sets[k] = st
        self.log(f"motor {k}: parameter set '{st['name']}' loaded from {path}")
        return {"sets": self._export_slots()}

    def m_export_clear_set(self, k: int):
        self.x_sets.pop(int(k), None)
        return {"sets": self._export_slots()}

    def m_export_open(self, ctx: Optional[dict] = None):
        """the folder 'Open folder' shows: the project, else the output directory (an error when neither exists)"""
        c = self._xctx(ctx)
        p = self.export_project_dir(ctx)
        d = p if os.path.isdir(p) else c.dir
        if not os.path.isdir(d):
            raise RpcError(f"{d} does not exist yet")
        return d

    def m_export_project_info(self, ctx: Optional[dict] = None):
        """what is in the project folder (tests): project file, motor_m1.xml, parameters.json, README.md, hex / ELF"""
        p = self.export_project_dir(ctx)
        has = lambda *f: os.path.exists(os.path.join(p, *f))   # noqa: E731
        hexp = mplab_project.image_path(p, ".hex") if mplab_project.is_project(p) else ""
        return {"proj": p, "exists": os.path.isdir(p), "is_project": mplab_project.is_project(p),
                "motor_xml": has(self.EXPORT_MOTOR_XML), "parameters": has("parameters.json"), "readme": has("README.md"),
                "config_m1": has("mcf", "mcf_config_m1.h"), "hex": hexp if hexp and os.path.exists(hexp) else ""}

    # -------------------------------------------------------------- generate / build / program
    def _export_check_errors(self, ctx: Optional[dict]) -> Optional[str]:
        """the refusals of _export_prepare (text of the PyQt warning box) or None"""
        c = self._xctx(ctx)
        if not c.dir:
            return "Choose an output directory"
        if not fw_export.valid_name(c.name):
            return "Project name: letters, digits and _ only, starting with a letter"
        # the generated project takes device and board values from mb_float.X (Hardware tab)
        fn = getattr(self, "export_check_hardware", None)
        if fn is not None:
            err = fn(c.ctx)
            if err:
                return err
        else:
            path = str((c.ctx.get("hardware") or {}).get("board") or "")
            if path:
                try:
                    b = hardware.load_board(path)
                except Exception:                              # noqa: BLE001
                    b = None
                if b is not None:
                    match, why = hardware.firmware_matches(b)
                    if not match:
                        return f"The selected hardware is {b.name}, but {why}.\n\nApply it first (Hardware tab -> Apply to firmware)."
        why = single_shunt.refusal(c.shunt, c.harness, c.nmot, bool((c.ctx.get("hfi") or {}).get("en")),
                                   c.modulation)
        if why:
            return why
        if c.ai:
            if c.harness:
                return "The firmware with test harness keeps the speed PI: select the PI (Speed loop tab) or untick 'Test harness'"
            if c.nmot > 1:
                return "The neural speed controller is trained for motor 1 only: select the PI (Speed loop tab) or generate one motor"
        if c.harness:
            f0 = fw_export.read_pwm_hal(SRC_PROJECT).freq
            f_req = self.x_overrides.get(fw_export.PWM_MACRO, f0)
            why = fw_export.harness_refusal(c.nmot, f_req, f0)
            if why:
                return why
        for part in ("qei", "hall"):                      # rotor position selection without its calibration
            fn = getattr(self, f"export_check_{part}", None)
            if fn is not None:
                err = fn(c.ctx)
                if err:
                    return err
        return None

    def m_export_check(self, ctx: Optional[dict] = None):
        """before generating: {error: text of the refusal or None, proj, exists: the folder already contains files,
        warnings} (the warnings are logged)"""
        err = self._export_check_errors(ctx)
        proj = self.export_project_dir(ctx)
        if err:
            return {"error": err, "proj": proj, "exists": False, "warnings": []}
        warn = self.export_warnings(ctx)
        for w in warn:
            self.log(f"firmware export: {w}")
        return {"error": None, "proj": proj, "exists": bool(os.path.isdir(proj) and os.listdir(proj)), "warnings": warn}

    def _export_prepare(self, ctx: Optional[dict], overwrite: bool) -> dict:
        """the export as configured on the tab (_export_prepare of MC_tuner.py, without the questions: the GUI asked)"""
        err = self._export_check_errors(ctx)
        if err:
            raise RpcError(err)
        c = self._xctx(ctx)
        updates, table = self._export_macros(ctx, strict=True)
        more = self._export_more_motors(c, updates, table)
        plant = None
        if updates.get(ai_speed.MODE_MACRO, 0.0) > 0.5:
            try:
                plant = self._ai_plant(c, updates)
            except ValueError as exc:
                raise RpcError(str(exc)) from None
        proj = self.export_project_dir(ctx)
        self.x_project_dir = proj
        return dict(out=c.dir, name=c.name, updates=updates, table=table, more=more, m1name=c.m1name,
                    pre_warn=self.export_warnings(ctx), proj=proj, overwrite=bool(overwrite), src_project=SRC_PROJECT,
                    opt=c.opt, oc=c.oc, harness=c.harness, mx=self.motor_xml_for_export(c, updates, c.m1name), inertia=float(self.meas.inertia),
                    music=None if c.harness else self._export_music(c), ai_plant=plant)

    # -------------------------------------------------------------- neural speed controller (ai_speed.py)
    def _ai_plant(self, c: SimpleNamespace, updates: dict) -> "ai_speed.Plant":
        """the motor and speed loop the network is trained on; ValueError when the mechanics are not known"""
        def known(v, default):
            return v if v is not None and math.isfinite(v) else default

        m = self.meas
        inertia = c.ai_j * 1e-6 if c.ai_j > 0.0 else known(m.inertia, float("nan"))
        if not math.isfinite(inertia):
            raise ValueError("Neural speed controller: the inertia is not known. Run the motor identification (Turnkey or "
                             "Identification tab), or enter it on the Speed loop tab.")
        src = fw_source.FirmwareSource(os.path.join(SRC_PROJECT, "mcf", "mcf_config.h"))
        accel = updates.get("MCF_SPEED_ACCEL_MECH") or src.value("MCF_SPEED_ACCEL_MECH") or 2000.0
        sensor = any(updates.get(k, 0.0) > 0.5 for k in ("MCF_HALL_ENABLE", "MCF_QEI_ENABLE", "MCF_HFI_ENABLE"))
        return ai_speed.Plant(
            pole_pairs=c.pp, flux=c.flux, inertia=inertia, b=max(known(m.b, 0.0), 0.0), tf=max(known(m.tf, 0.0), 0.0),
            iq_max=updates.get("MCF_IQ_MAX") or c.i_rated, bandwidth_hz=c.ai_bw, accel=accel,
            tau_w=ai_speed.TAU_W_SENSOR if sensor else 1.0 / max(c.k_vel, 50.0))

    def _ai_train(self, plant: "ai_speed.Plant") -> dict:
        res = ai_speed.train_cached(plant, log=self.log)
        if res["problems"]:
            self.log("AI speed controller: not as good as the PI - " + "; ".join(res["problems"]))
        return res

    def m_ai_train(self, ctx: Optional[dict] = None):
        """trains (or takes from the cache) and compares with the PI: {ok, problems, report, traces}"""
        c = self._xctx(ctx)
        updates, _table = self._export_macros(ctx, strict=True)
        try:
            plant = self._ai_plant(c, updates)
        except ValueError as exc:
            raise RpcError(str(exc)) from None

        def work():
            res = self._ai_train(plant)
            return res, ai_speed.traces(plant, res["weights"])
        res, tr = self.job(work, cancel_reset=False)
        return {"ok": not res["problems"], "problems": res["problems"], "report": ai_speed.report(res["rows"]),
                "inertia": plant.inertia * 1e6, "traces": tr}

    def _export_run(self, p: dict):
        """worker side of the export: the project (with parameters.json) + the motorBench motor file of motor 1"""
        if p.get("ai_plant") is not None:
            trained = self._ai_train(p["ai_plant"])
            if trained["problems"]:
                raise ValueError("The neural speed controller is not as good as the PI and is not exported: "
                                 + "; ".join(trained["problems"]) + ". Select the PI (Speed loop tab).")
            p["updates"].update(ai_speed.firmware_values(p["ai_plant"], trained["weights"]))
        res = fw_export.export_project(p["out"], p["name"], p["updates"], src_project=p["src_project"], opt_level=p["opt"],
                                       overwrite=p["overwrite"], oc_peak_a=p["oc"], rows=p["table"], log=self.log,
                                       more_motors=p["more"], motor1_name=p["m1name"], inertia=p.get("inertia", float("nan")),
                                       music_cfg=p.get("music"), harness=p["harness"])
        mx = p["mx"]
        path = os.path.join(res.project_dir, self.EXPORT_MOTOR_XML)
        motor_xml.save_motor_xml(path, mx)
        sbom.write(res.project_dir, from_export=True)         # again: with the motor file
        missing = [n for n, v in (("J", mx.j), ("B", mx.b), ("Tf", mx.tf)) if not math.isfinite(v)]
        self.log(f"motorBench motor file written: {path}"
                 + (f" (not measured, left out: {', '.join(missing)})" if missing else ""))
        self.log(f"parameter set (load it as motor 2-4 of another project): {os.path.join(res.project_dir, 'parameters.json')}")
        return res

    # -------------------------------------------------------------- menu Options > EE: music through the motor
    def _export_music(self, c: SimpleNamespace) -> Optional[dict]:
        """music_cfg of fw_export.export_project (None: off); a songs file that does not load refuses the export"""
        if not c.ee:
            return None
        try:
            songs = music.load_songs()
        except (OSError, ValueError) as exc:
            raise RpcError(f"music (Options > EE): {exc}") from None
        return music.clean_cfg(c.ee, len(songs))

    def m_ee_unlock(self, password: str = ""):
        """the password of the menu Options > EE -> {ok}"""
        ok = music.check_password(password)
        self.log("Options > EE unlocked" if ok else "Options > EE: wrong password")
        return {"ok": ok}

    def m_music_songs(self, ctx: Optional[dict] = None):
        """the songs of the music player -> {file, songs: [{k, title, notes, seconds, lo_hz, hi_hz, ...}], error,
        default_amp (a quarter of the speed-PI current limit of the export), amp_min, amp_max}"""
        c = self._xctx(ctx)
        out = {"file": music.SONGS_FILE, "songs": [], "error": "", "default_amp": music.default_amp(self.run_limits(c)["iq_max"]),
               "amp_min": music.AMP_MIN, "amp_max": music.AMP_MAX}
        try:
            out["songs"] = music.summary(music.load_songs())
        except (OSError, ValueError) as exc:
            out["error"] = str(exc)
        return out

    def _export_exclusive(self, fn):
        """one export at a time (no board access: not THE job, the tuner tabs keep working)"""
        with self.x_lock:
            if self.x_running:
                raise RpcError("an export is running - wait for it")
            self.x_running = True
        self.emit("export_busy", True)
        try:
            return fn()
        finally:
            with self.x_lock:
                self.x_running = False
            self.emit("export_busy", False)

    def m_export_generate(self, ctx: Optional[dict] = None, overwrite: bool = False):
        """do_export: generate the project -> {ok, proj, status: [{text, tone}]}; tone '' / good / warn / bad"""
        p = self._export_prepare(ctx, overwrite)

        def work():
            return self._export_run(p)
        try:
            res = self._export_exclusive(work)
        except RpcError:
            raise
        except Exception as exc:                                       # noqa: BLE001
            if not isinstance(exc, (ValueError, FileNotFoundError, FileExistsError, OSError)):
                traceback.print_exc()
            self.log(f"firmware export failed: {exc}")
            raise RpcError(str(exc), logged=True) from None
        status = [{"text": "project written:", "tone": "good", "more": res.project_dir},
                  {"text": f"{res.files} files, {res.pruned} unused sources left out, -O{p['opt']}; "
                           + (f"{res.motors} motors: motor 1 bound to the board, motors 2-{res.motors} with hardware-binding skeletons"
                              if res.motors > 1 else "1 motor (bound to the board)"), "tone": ""},
                  {"text": "with test harness: the tuner can connect to it" if p["harness"] else "without test harness",
                   "tone": ""},
                  {"text": f"MPLAB VS Code project {os.path.basename(res.project_file)}: open the folder in VS Code, or build it here",
                   "tone": ""}]
        status += [{"text": n, "tone": "warn"} for n in dict.fromkeys(list(p["pre_warn"]) + list(res.notes))]   # once each
        self.log(f"firmware project exported: {res.project_dir}")
        return {"ok": True, "proj": res.project_dir, "files": res.files, "motors": res.motors, "status": status}

    def m_export_build(self, ctx: Optional[dict] = None):
        """do_build_export: builds the generated project (XC-DSC) + boot loader check -> {ok, status}"""
        proj = self.export_project_dir(ctx)
        if not mplab_project.is_project(proj):
            raise RpcError(f"{proj} has not been generated yet")

        def work():
            good, out = fw_export.build_project(proj)
            compat = boot_compat.check_project(proj, SRC_PROJECT) if good else ([], [])
            return good, out, compat
        try:
            good, out, (cerr, cnotes) = self._export_exclusive(work)
        except RpcError:
            raise
        except Exception as exc:                                       # noqa: BLE001
            self.log(f"build did not run: {exc}")
            raise RpcError(f"build did not run: {exc}", logged=True) from None
        errs = [ln for ln in out.splitlines() if "error" in ln.lower()][:4]
        mem = [ln.strip() for ln in out.splitlines() if "Total" in ln and "memory used" in ln]
        if good:
            status = [{"text": "build OK", "tone": "good"}] + [{"text": t, "tone": ""} for t in mem]
            if not cerr:
                status.append({"text": "boot loader: compatible", "tone": "good",
                               "more": "- " + "; ".join(n for n in cnotes if n.startswith("image"))})
            else:
                status += [{"text": "boot loader: NOT compatible", "tone": "bad"}] + [{"text": e, "tone": ""} for e in cerr]
            self.log("generated project built: " + "; ".join(mem)
                     + (" | boot loader compatible" if not cerr else " | NOT boot loader compatible: " + "; ".join(cerr)))
        else:
            status = [{"text": "build FAILED", "tone": "bad"}] + [{"text": e, "tone": ""} for e in errs]
            self.log("generated project build FAILED: " + " | ".join(errs))
        hexp = mplab_project.image_path(proj, ".hex")
        return {"ok": bool(good), "compatible": good and not cerr, "status": status,
                "hex": hexp if os.path.exists(hexp) else ""}

    def m_export_build_program(self, ctx: Optional[dict] = None, port: str = "", xbaud: int = 115200, elf: str = "",
                               overwrite: bool = False, sim: bool = False):
        """do_export_build_program: generate -> build -> boot loader compatibility check -> program over the UART -> verify.
        Releases the port first (safe state + disconnect). Events export_step (text), boot_progress (0..1).
        -> {verified, proj, hex, status}"""
        if sim or isinstance(self.backend, SimBackend):
            raise RpcError("Programming is not available in the simulation.")
        if not port:
            raise RpcError("no COM port selected")
        if self.busy:
            raise RpcError("busy - wait for the current operation or press STOP")
        p = self._export_prepare(ctx, overwrite)
        c = self._xctx(ctx)
        baud = int(fnum((c.ctx.get("boot") or {}).get("baud"), boot_update.BOOT_BAUD))
        # ELFs the running firmware may belong to; the previous build of this project is overwritten by the build: keep a copy
        prev = []
        keep = os.path.join(tempfile.gettempdir(), "mc_tuner_prev_build")
        for f in glob.glob(os.path.join(p["proj"], "out", "*", "*.*")):
            if f.endswith((".elf", ".hex", ".bin")):
                os.makedirs(keep, exist_ok=True)
                shutil.copy2(f, os.path.join(keep, os.path.basename(f)))
                if f.endswith(".elf"):
                    prev.append(os.path.join(keep, os.path.basename(f)))
        candidates = [elf, self.running_elf] + prev
        if hasattr(self, "x2c_close_own"):
            self.x2c_close_own()                               # the port is needed for the boot loader
        be = self.backend if (self.connected and isinstance(self.backend, HardwareBackend)) else None
        tuner = self.tuner if be is not None else None
        step = lambda s: self.emit("export_step", s)            # noqa: E731

        def work():
            try:
                if be is not None:                             # nobody else may use the serial line
                    if tuner is not None:
                        tuner.cancel = False
                        tuner.safe_state()
                    be.disconnect()
            finally:
                self.connected = False
                self.backend = self.tuner = None
                self.emit("connected", False)
            res = self._export_run(p)
            step("2/4 building ...")
            ok, out = fw_export.build_project(res.project_dir)
            if not ok:
                errs = [ln for ln in out.splitlines() if "error" in ln.lower()][:6]
                raise RuntimeError("build FAILED: " + (" | ".join(errs) or out.strip()[-400:]))
            step("3/4 boot loader compatibility check ...")
            errs, _notes = boot_compat.check_project(res.project_dir, p["src_project"])
            if errs:
                raise RuntimeError("not compatible with the boot loader: " + "; ".join(errs))
            img, info = boot_image.load_image(res.hex_path)
            self.log(f"image {os.path.basename(res.hex_path)}: {info}")
            step(f"4/4 programming over {port} (boot loader) ...")
            verified = boot_update.program_application(port, img, candidates, request=True, baud=baud, xbaud=int(xbaud),
                                                       progress=lambda f: self.emit("boot_progress", f), log=self.log)
            return res, info, verified

        def exclusive():
            return self.job(work, cancel_reset=False)
        try:
            r, info, verified = self._export_exclusive(exclusive)
        except RpcError as exc:
            if not exc.logged:
                self.log(f"generate + build + program FAILED: {exc}")
            raise RpcError(str(exc), logged=True) from None
        except Exception as exc:                                       # noqa: BLE001
            if not isinstance(exc, (RuntimeError, ValueError, OSError)):
                traceback.print_exc()
            self.log(f"generate + build + program FAILED: {exc}")
            raise RpcError(str(exc), logged=True) from None
        elf_new = r.hex_path[:-3] + "elf"
        self.running_elf = elf_new
        head = ({"text": "programmed and running", "tone": "good", "more": f": {r.project_dir}"} if verified else
                {"text": "programmed, but the new firmware did not answer yet", "tone": "warn", "more": f": {r.project_dir}"})
        status = [head, {"text": str(info), "tone": ""},
                  {"text": "the generated firmware has the test harness: connect to tune again" if p["harness"] else
                           "the generated firmware has no test harness - to tune again: Boot loader tab -> Harness build -> "
                           "Update firmware", "tone": ""}]
        self.log(f"generated firmware {os.path.basename(r.project_dir)} programmed with the boot loader"
                 + (" and verified" if verified else ""))
        return {"verified": bool(verified), "proj": r.project_dir, "hex": r.hex_path, "elf": elf_new, "status": status,
                "harness": p["harness"]}
