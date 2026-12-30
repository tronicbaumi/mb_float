"""
webcli_actions_a.py -- actions of the web GUI's command line (mc_tuner_webcli.py): connection, motor identification, turnkey,
current loop, speed loop, sensorless estimator.  Each action does what the tab of the web GUI does (webgui/src/tabs/*.svelte.js)
with the field values of webcli_core.Gui; mixin of mc_tuner_webcli.Cli (self.call, self.gui, self.out, self.args).
"""
from __future__ import annotations

import math
import os
import re
import time

from webcli_core import EngineError, Fail

STEPS_ALL = ["rl", "bemf", "friction", "inertia"]
STEP_NAMES = ["rl", "bemf", "friction", "inertia", "cogging"]
TK_STAGES = ["measure", "model", "current", "speed", "estimator"]


def _f(v, d=3):
    return "n/a" if v is None or (isinstance(v, float) and not math.isfinite(v)) else f"{v:.{d}f}"


def _live_arg(arg: str, what: str):
    """SECONDS[@...]: the duration and the text after @ (the change at half the time)"""
    secs, _, rest = (arg or "").partition("@")
    return _seconds(secs, what), rest.strip()


def _kp_ki(text: str, what: str):
    try:
        kp, ki = (float(x) for x in text.split(","))
    except ValueError:
        raise Fail(f"{what}:SECONDS@KP,KI") from None
    return kp, ki


def _seconds(arg: str, what: str) -> float:
    try:
        s = float(arg)
    except (TypeError, ValueError):
        raise Fail(f"{what}:SECONDS expected") from None
    if not (0 < s <= 3600):
        raise Fail(f"{what}: 0 ... 3600 s")
    return s


def check_speeds(text: str):
    """ident.svelte.js checkSpeeds: None when fine, else the reason"""
    txt = str(text or "").strip().lower()
    if txt in ("", "auto"):
        return None
    try:
        v = [float(x) for x in txt.replace(";", ",").split(",") if x.strip()]
    except ValueError:
        return "speed list: 'auto' or numbers separated by commas, please"
    if len(v) < 3 or any(not (10 <= x <= 40000) for x in v):
        return "speed list: 'auto' or at least three speeds between 10 and 40000 rpm"
    return None


class TuningActions:
    # ================================================================ session
    def a_connect(self, arg):
        if self.connected:
            return "already connected"
        g = self.gui
        c = g.v["conn"]
        res = self.call("connect", timeout=300, port=c["port"], baud=int(c["baud"]), elf=c["elf"] or g.default_elf,
                        sim=bool(self.args.sim), motor=g.motor_params())
        if res.get("elf") and not res.get("sim") and not res.get("monitor"):     # the harness ELF stays (as the GUI)
            c["elf"] = res["elf"]
        if res.get("monitor"):
            self.monitor = res["elf"]
            return f"{os.path.basename(res['elf'])}: no tuner harness - pyX2Cscope only (read / write / watch / scope)"
        self.connected = True
        g.firmware = res
        g.at_connect = dict(gains=dict(res.get("gains") or {}), speed=dict(res.get("speed_gains") or {}),
                            est=dict(res["est_params"]) if res.get("est_params") else None)
        snap = dict(res.get("gains") or {}, **(res.get("speed_gains") or {}))
        snap.update({f"est_{k}": v for k, v in (res.get("est_params") or {}).items()})
        g.show_target_values(snap)
        feats = [n for n in ("hfi", "hall", "qei") if res.get(n)]
        return (f"{'simulator' if res.get('sim') else os.path.basename(res.get('elf') or '')}; Kp_d {_f(g.v['cl']['kp']['d'], 4)}"
                f"{'; ' + ', '.join(feats) if feats else ''}"
                f"{'' if res.get('est_params') else '; no run-time estimator parameters'}")

    def a_disconnect(self, arg):
        if not (self.connected or self.monitor):
            return "not connected"
        self.call("disconnect", timeout=60)
        self.connected, self.monitor = False, ""
        self.gui.firmware = None
        return ""

    def a_status(self, arg):
        if self.monitor:
            return f"{os.path.basename(self.monitor)}: no tuner harness - pyX2Cscope only"
        if not self.connected:
            return "not connected"
        t0 = time.time()
        while time.time() - t0 < 3.0 and (self.status is None or self.status_t < t0 - 0.1):
            time.sleep(0.1)
        s = self.status or {}
        if not s.get("ok"):
            raise Fail(s.get("text") or "no status")
        txt = f"state {s['state_name']}   Vdc {s['vdc']:.1f} V"
        if s.get("faults"):
            txt += f"   FAULT: {s.get('fault_text')}"
        if s.get("fault"):
            raise Fail(txt)
        return txt

    def a_stop(self, arg):
        self.call("stop", timeout=30)
        return "safe state"

    def a_clear_fault(self, arg):
        self.call("clear_fault", timeout=30)
        return ""

    def a_ports(self, arg):
        """the COM ports; not connected (and not --sim): the saved port and every Microchip tool port are asked which firmware
        runs (as the GUI's Auto)"""
        probe = not (self.connected or self.monitor or self.args.sim)
        r = self.call("ports.scan", timeout=120, prefer=self.gui.v["conn"]["port"], baud=int(self.gui.v["conn"]["baud"]),
                      probe=probe)
        for p in r["ports"]:
            tag = "  <- firmware answers" + (f" ({os.path.basename(r['elf'])})" if r.get("elf") else " (unknown build)") \
                if p["device"] == r.get("found") else ""
            tag = tag or ("  <- used by another program" if p["device"] in (r.get("busy") or []) else "")
            self.out(f"  {p['device']:<8} {p['description']}{'  [Microchip tool]' if p.get('microchip') else ''}{tag}")
        found = f", the board on {r['found']}" if r.get("found") else (", no firmware answers" if probe else "")
        return f"{len(r['ports'])} ports{found}"

    def a_wait(self, arg):
        time.sleep(_seconds(arg, "wait"))
        return ""

    # ================================================================ motor identification
    def a_motor_xml(self, arg):
        if not arg:
            raise Fail("motor-xml:FILE")
        r = self.call("motor_xml.load", path=os.path.abspath(arg), pole_pairs=int(self.gui.v["motor"]["pp"]))
        n, m = r.get("nameplate") or {}, self.gui.v["motor"]
        if n.get("pp") is not None:
            m["pp"] = int(n["pp"])
        if n.get("i") is not None:
            m["i"] = round(n["i"], 2)
        if n.get("v") is not None:
            m["v"] = round(n["v"], 1)
        if n.get("n") is not None:
            m["n"] = float(round(n["n"]))
        return f"'{r.get('handle')}': {m['pp']} pole pairs, {m['i']} A, {m['v']} V, {m['n']:.0f} rpm"

    def a_measure(self, arg):
        steps = [s.strip() for s in arg.split(",") if s.strip()] if arg else list(STEPS_ALL)
        bad = [s for s in steps if s not in STEP_NAMES]
        if bad or not steps:
            raise Fail(f"measure:STEPS - steps of {', '.join(STEP_NAMES)} (bad: {', '.join(bad)})")
        g = self.gui
        err = check_speeds(g.v["ident"]["speeds"])
        if err:
            raise Fail(err)
        i = g.v["ident"]
        r = self.call("ident.measure", timeout=self.args.timeout or 3600, steps=steps, tp=dict(g.tune_params(), q_mode="locked"),
                      sp=g.speed_params(), motor=g.motor_params(), repeats=int(i["repeats"]), speeds=i["speeds"],
                      cog_rpm=i["cogRpm"] or None, cog_time=i["cogTime"], est_flux=g.v["est"]["flux"])
        if r:
            g.show_target_values(r.get("snapshot"))
            bw_run, cl = r.get("bw_run"), g.v["cl"]
            if bw_run is not None and bw_run > cl["bw"] + 1.0:                 # _bw_from_measurement
                cl["bw"] = min(math.ceil(bw_run / 25.0) * 25.0, 1000.0)
                self.out(f"          current-loop bandwidth target raised to {cl['bw']:.0f} Hz (winding corner R/L)")
        self.print_measurement()
        return ", ".join(steps)

    def print_measurement(self):
        m = self.gui.meas
        if not m:
            return
        for row in m.get("rows") or []:
            name, val, unit = (list(row) + ["", "", ""])[:3]
            self.out(f"  {name:<56} {val:>12} {unit}")

    def a_measurement(self, arg):
        if self.gui.meas is None:
            self.gui.meas = self.call("ident.get")
        self.print_measurement()
        return ""

    def a_apply_measurement(self, arg):
        """ident.svelte.js applyMeasurement"""
        m = self.gui.meas or self.call("ident.get") or {}
        v = self.gui.v
        ok = lambda x: isinstance(x, (int, float)) and math.isfinite(x)          # noqa: E731
        n = 0
        if ok(m.get("r")):
            v["cl"]["r"] = v["est"]["rs"] = round(m["r"], 4)
            n += 1
        if ok(m.get("ld")) and ok(m.get("lq")):
            v["cl"]["ld"], v["cl"]["lq"] = round(m["ld"] * 1e6, 2), round(m["lq"] * 1e6, 2)
            v["est"]["l0"] = round(0.5 * (m["ld"] + m["lq"]) * 1e6, 2)
            n += 1
        if ok(m.get("flux")):
            v["est"]["flux"] = round(m["flux"] * 1e3, 4)
            n += 1
        return f"{n} value groups copied to the plant model / estimator fields (not written to the board)"

    def a_clear_measurement(self, arg):
        self.call("ident.clear", pole_pairs=int(self.gui.v["motor"]["pp"]))
        return ""

    def a_cog_compare(self, arg):
        g, i = self.gui, self.gui.v["ident"]
        self.call("ident.cog_compare", timeout=900, sp=g.speed_params(), motor=g.motor_params(), cog_rpm=i["cogRpm"] or None,
                  cog_time=i["cogTime"], est_flux=g.v["est"]["flux"])
        c = self.last_capture.get("cogging") or {}
        return c.get("title", "")

    def a_cog(self, arg):
        if arg not in ("on", "off"):
            raise Fail("cog:on|off")
        on = self.call("ident.cog_switch", on=arg == "on")
        return f"compensation {'on' if on else 'off'}"

    # ================================================================ turnkey
    def a_turnkey_check(self, arg):
        if self.connected and self.args.sim:
            return "connected: turnkey runs right away"
        if self.args.sim:
            return "simulator: turnkey connects and runs"
        c = self.gui.v["conn"]
        chk = self.call("turnkey.check", timeout=1800, port=c["port"], baud=int(c["baud"]), elf=c["elf"] or self.gui.default_elf)
        if chk["action"] == "error":
            raise Fail("the harness can not be loaded: " + "; ".join(chk["errors"]))
        if chk["action"] == "program":
            return "the boot loader is not on the chip: turnkey programs boot loader + tuner harness with the programmer first"
        if chk["action"] == "load":
            return f"the chip runs {chk['what']}: turnkey loads the harness {chk['image']} with the boot loader first"
        return "the tuner harness runs: turnkey connects"

    def a_turnkey(self, arg):
        g = self.gui
        stages = [s.strip() for s in (arg or ",".join(TK_STAGES)).split(",") if s.strip()]
        bad = [s for s in stages if s not in TK_STAGES]
        if bad or not stages:
            raise Fail(f"turnkey:STAGES - stages of {', '.join(TK_STAGES)}")
        err = check_speeds(g.v["ident"]["speeds"])
        if err:
            raise Fail(err)
        if self.monitor:
            self.a_disconnect("")
        if not self.connected or not self.args.sim:              # turnkey.svelte.js prepare()
            if not self.args.sim:
                c = g.v["conn"]
                chk = self.call("turnkey.check", timeout=1800, port=c["port"], baud=int(c["baud"]),
                                elf=c["elf"] or g.default_elf)
                if chk["action"] == "error":
                    raise Fail("the turnkey tuning needs the tuner harness mb_float.X, and it can not be loaded with the boot "
                               "loader: " + "; ".join(chk["errors"]))
                if chk["action"] == "program":
                    if self.connected:
                        self.a_disconnect("")
                    self.out("          the boot loader is not on the chip: programming boot loader + tuner harness "
                             "(erases the chip) ...")
                    if not self.call("turnkey.program_bootloader", timeout=1800, port=c["port"], baud=int(c["baud"])):
                        raise Fail("the boot loader could not be programmed")
                if chk["action"] == "load":
                    self.out(f"          the chip runs {chk['what']}: loading the tuner harness with the boot loader ...")
                    ok = self.call("turnkey.load_harness", timeout=900, port=c["port"], image=chk["image"],
                                   request=bool(chk["request"]), baud=int(c["baud"]))
                    if not ok:
                        raise Fail("harness not loaded: the new firmware did not answer")
            if not self.connected:
                self.a_connect("")
            if not self.connected:
                raise Fail("no connection to the tuner harness")
        i = g.v["ident"]
        try:
            r = self.call("turnkey", timeout=self.args.timeout or 7200, stages=stages,
                          tp=dict(g.tune_params(), q_mode="locked"), sp=g.speed_params(), motor=g.motor_params(),
                          repeats=int(i["repeats"]), speeds=i["speeds"], est_base_rpm=g.est_base_rpm())
        except Fail:
            if self.connected:
                time.sleep(0.2)
                try:
                    g.show_target_values(self.eng.call("turnkey.read_back", timeout=60))
                except EngineError:
                    pass
            raise
        g.show_target_values(r.get("after"))
        m = r.get("measured")
        if m:
            if m.get("r") is not None:
                g.v["cl"]["r"] = round(m["r"], 4)
            if m.get("ld") is not None and m.get("lq") is not None:
                g.v["cl"]["ld"], g.v["cl"]["lq"] = round(m["ld"] * 1e6, 2), round(m["lq"] * 1e6, 2)
        for row in r.get("table") or []:
            mark = " *" if row.get("changed") else ""
            self.out(f"  {row['label']:<52} {row['before']:>12} {row['after']:>12} {row['unit']}{mark}")
        return f"{len(stages)} stages"

    # ================================================================ current loop
    def a_design_current(self, arg):
        cl = self.gui.v["cl"]
        g = self.call("design_pi", r=cl["r"], ld_uh=cl["ld"], lq_uh=cl["lq"], bw=cl["bw"])
        for ax in ("d", "q"):
            cl["kp"][ax], cl["ki"][ax] = g[ax]["kp"], g[ax]["ki"]
        return f"Kp_d {cl['kp']['d']:.4f} Ki_d {cl['ki']['d']:.1f}  Kp_q {cl['kp']['q']:.4f} Ki_q {cl['ki']['q']:.1f} (fields only)"

    def _axis(self, arg):
        ax = arg or self.gui.v["cl"]["axis"]
        if ax not in ("d", "q"):
            raise Fail("axis d or q")
        return ax

    def a_capture_current(self, arg):
        ax = self._axis(arg)
        g = self.gui
        self.call("capture", timeout=300, axis=ax, tp=g.tune_params(), motor=g.motor_params())
        c = self.last_capture.get("current") or {}
        m = c.get("metrics") or {}
        txt = (f"rise {_f((m.get('rise_time_s') or 0) * 1e3, 2)} ms, overshoot {_f(m.get('overshoot_pct'), 1)} %, settling "
               f"{_f((m.get('settling_time_s') or 0) * 1e3, 2)} ms" if m.get("ok") else f"step analysis: {m.get('message')}")
        i = c.get("ident") or {}
        if i.get("ok"):
            txt += f"; R {_f(i.get('r'), 4)} ohm, L{ax} {_f((i.get('l') or 0) * 1e6, 1)} uH"
        return f"I{ax}: {txt}"

    def a_tune_current(self, arg):
        axes = ["d", "q"] if arg in ("", "both") else [self._axis(arg)]
        g = self.gui
        r = self.call("autotune", timeout=900, axes=axes, tp=g.tune_params(), motor=g.motor_params())
        g.show_gains(r["gains"])
        cl = g.v["cl"]
        return ", ".join(f"I{a}: Kp {cl['kp'][a]:.4f} Ki {cl['ki'][a]:.1f}" for a in axes)

    def _live(self, method: str, seconds: float, change=None, **params):
        """a live mode for SECONDS; change: (method, params) sent at half the time (the edit of a field while live)"""
        rid = self.eng.send(method, **params)
        t0 = time.time()
        t_end = t0 + seconds
        while time.time() < t_end:
            time.sleep(0.1)
            if rid in self.eng.replies:
                break
            if change and time.time() >= t0 + 0.5 * seconds:
                self.call(change[0], **change[1])
                self.out(f"          live: {change[0]} {change[1]}")
                change = None
                # the live loop takes an edit between two captures: keep it running until the second capture after it
                n_at = self.n_capture
                t_cap = time.time() + 20.0
                while self.n_capture < n_at + 2 and time.time() < t_cap and rid not in self.eng.replies:
                    time.sleep(0.05)
                t_end = max(t_end, time.time())
        self.eng.call("live.stop", timeout=30)
        try:
            self.eng.wait(rid, timeout=60)
        except EngineError as exc:
            raise Fail(str(exc)) from None

    def a_live_current(self, arg):
        s, rest = _live_arg(arg, "live-current")
        g = self.gui
        ax = g.v["cl"]["axis"]
        change = None
        if rest:
            kp, ki = _kp_ki(rest, "live-current")
            change = ("live.gains", dict(axis=ax, kp=kp, ki=ki))
        n0 = self.n_capture
        self._live("live.start", s, change, axis=ax, tp=g.tune_params(), motor=g.motor_params())
        if change:
            g.v["cl"]["kp"][ax], g.v["cl"]["ki"][ax] = change[1]["kp"], change[1]["ki"]
        return f"I{ax}, {s:.0f} s{', gains changed at half the time' if change else ''}"

    def a_read_gains(self, arg):
        self.gui.show_gains(self.call("gains.read"))
        cl = self.gui.v["cl"]
        return f"Kp_d {cl['kp']['d']:.4f} Ki_d {cl['ki']['d']:.1f}  Kp_q {cl['kp']['q']:.4f} Ki_q {cl['ki']['q']:.1f}"

    def a_write_gains(self, arg):
        cl = self.gui.v["cl"]
        self.gui.show_gains(self.call("gains.write", gains=dict(d=[cl["kp"]["d"], cl["ki"]["d"]], q=[cl["kp"]["q"], cl["ki"]["q"]])))
        return f"Kp_d {cl['kp']['d']:.4f} Ki_d {cl['ki']['d']:.1f}  Kp_q {cl['kp']['q']:.4f} Ki_q {cl['ki']['q']:.1f}"

    def a_revert_gains(self, arg):
        g0 = self.gui.at_connect.get("gains")
        if not g0:
            raise Fail("no gains read at connect")
        self.gui.show_gains(g0)
        return self.a_write_gains("")

    # ================================================================ speed loop
    def a_design_speed(self, arg):
        s = self.gui.v["speed"]
        g = self.call("speed.design", a=s["a"], bw=s["bw"], ratio=s["ratio"])
        s["kp"], s["ki"] = round(g["kp"], 6), round(g["ki"], 4)
        return f"Kp {s['kp']:.6f} Ki {s['ki']:.4f} (fields only)"

    def _speed_args(self):
        g = self.gui
        return dict(sp=g.speed_params(), motor=g.motor_params(), est_flux=g.est_flux_hint())

    def a_capture_speed(self, arg):
        self.call("speed.capture", timeout=300, **self._speed_args())
        c = self.last_capture.get("speed") or {}
        m, i = c.get("metrics") or {}, c.get("ident") or {}
        txt = (f"rise {_f((m.get('rise_time_s') or 0) * 1e3, 1)} ms, overshoot {_f(m.get('overshoot_pct'), 1)} %"
               if m.get("ok") else f"step analysis: {m.get('message')}")
        if i.get("ok"):
            txt += f"; plant a {_f(i.get('a'), 0)}, b {_f(i.get('b'), 2)}"
            if i.get("j") is not None:
                txt += f", J ~ {i['j']:.2e} kg*m^2"
        return txt

    def a_tune_speed(self, arg):
        r = self.call("speed.autotune", timeout=900, **self._speed_args())
        self.gui.show_speed_gains(r["gains"])
        s = self.gui.v["speed"]
        return f"Kp {s['kp']:.6f} Ki {s['ki']:.4f}"

    def a_live_speed(self, arg):
        s, rest = _live_arg(arg, "live-speed")
        change = None
        if rest:
            kp, ki = _kp_ki(rest, "live-speed")
            change = ("speed.live_gains", dict(kp=kp, ki=ki))
        self._live("speed.live_start", s, change, **self._speed_args())
        if change:
            self.gui.v["speed"]["kp"], self.gui.v["speed"]["ki"] = change[1]["kp"], change[1]["ki"]
        return f"{s:.0f} s{', gains changed at half the time' if change else ''}"

    def a_read_speed_gains(self, arg):
        self.gui.show_speed_gains(self.call("speed.read"))
        s = self.gui.v["speed"]
        return f"Kp {s['kp']:.6f} Ki {s['ki']:.4f}"

    def a_write_speed_gains(self, arg):
        s = self.gui.v["speed"]
        self.gui.show_speed_gains(self.call("speed.write", kp=s["kp"], ki=s["ki"]))
        return f"Kp {s['kp']:.6f} Ki {s['ki']:.4f}"

    def a_revert_speed_gains(self, arg):
        g0 = self.gui.at_connect.get("speed")
        if not g0:
            raise Fail("no speed gains read at connect")
        self.gui.show_speed_gains(g0)
        return self.a_write_speed_gains("")

    # ================================================================ sensorless estimator
    def _est_text(self):
        e = self.gui.v["est"]
        return (f"Rs {e['rs']:.4f} ohm, L0 {e['l0']:.2f} uH, flux {e['flux']:.4f} mV*s, filters {e['kesdq']:.0f} / "
                f"{e['kvel']:.0f} rad/s")

    def a_use_rl(self, arg):
        cl, e = self.gui.v["cl"], self.gui.v["est"]
        e["rs"], e["l0"] = round(cl["r"], 4), round(0.5 * (cl["ld"] + cl["lq"]), 2)
        return self._est_text() + " (fields only)"

    def _est_supported(self):
        return bool((self.gui.firmware or {}).get("est_params"))

    def a_capture_est(self, arg):
        self.call("est.capture", timeout=300, **self.gui.est_args())
        c = self.last_capture.get("emf") or {}
        html = c.get("html") or ""
        return re.sub(r"<[^>]+>", "", html.replace("<br>", " | ")).replace("&nbsp;", " ")[:300]

    def a_flux_cal(self, arg):
        e = self.gui.v["est"]
        p = self.call("est.calibrate_flux", timeout=900, apply=bool(e["apply"] and self._est_supported()), **self.gui.est_args())
        self.gui.show_est(p)
        return self._est_text()

    def a_tune_pll(self, arg):
        p = self.call("est.tune_pll", timeout=900, apply=bool(self.gui.v["est"]["apply"]), **self.gui.est_args())
        self.gui.show_est(p)
        return self._est_text()

    def a_live_est(self, arg):
        s, rest = _live_arg(arg, "live-est")
        change = None
        if rest:                                   # FIELD=VALUE,... of the estimator fields (est.rs, est.flux [mV*s] ...)
            for item in rest.split(","):
                k, _, v = item.partition("=")
                try:
                    self.gui.set(f"est.{k.strip()}", v)
                except (KeyError, ValueError) as exc:
                    raise Fail(f"live-est:SECONDS@FIELD=VALUE,... - {exc}") from None
            change = ("est.live_params", dict(values=self.gui.est_values()))
        self._live("est.live_start", s, change, **self.gui.est_args())
        return f"{s:.0f} s{', parameters changed at half the time' if change else ''}"

    # ================================================================ derived values (motor data, automatic test settings)
    def a_derived(self, arg):
        g = self.gui
        mp = g.motor_params()
        d = self.call("derived", motor=mp, axis=g.v["cl"]["axis"], q_mode=g.v["cl"]["qmode"])
        self.out(f"  motor data: {d['text']}")
        self.out(f"  current-loop test (auto): step +-{d['amp']:.2f} A, half period {d['half_ms']:.1f} ms, d bias "
                 f"{d['bias']:.2f} A, q test speed {d['rpm']:.0f} rpm")
        sd = self.call("speed.derived", motor=mp)
        self.out(f"  speed-loop test (auto): around {sd['base_rpm']:.0f} rpm, step +-{sd['amp_el']:.0f} rad/s el")
        ed = self.call("est.derived", motor=mp)
        self.out(f"  estimator diagnostics speed (auto): {ed['base_rpm']:.0f} rpm")
        return ""

    def a_read_est(self, arg):
        ep = self.call("est.read")
        if not ep:
            raise Fail("no run-time estimator parameters in this firmware")
        self.gui.show_est(ep)
        return self._est_text()

    def a_write_est(self, arg):
        self.gui.show_est(self.call("est.write", values=self.gui.est_values()))
        return self._est_text()

    def a_revert_est(self, arg):
        ep = self.gui.at_connect.get("est")
        if not ep:
            raise Fail("no estimator parameters read at connect")
        self.gui.show_est(ep)
        return self.a_write_est("")
