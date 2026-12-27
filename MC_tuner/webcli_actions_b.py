"""
webcli_actions_b.py -- actions of the web GUI's command line (mc_tuner_webcli.py): rotor position (selection, field weakening,
modulation, HFI, Hall, QEI), hardware and board editor, firmware export, boot loader, pyX2Cscope.  Each action does what the
tab of the web GUI does (webgui/src/tabs/*.svelte.js); mixin of mc_tuner_webcli.Cli.
"""
from __future__ import annotations

import fnmatch
import json
import math
import os
import time

from webcli_core import EngineError, Fail, MODULATIONS
from x2c_session import format_value, parse_value

TS_US = 50.0                       # X2Cscope sample period of the harness (20 kHz ISR); a generated project tells its own


def _onoff(arg, what):
    if arg not in ("on", "off"):
        raise Fail(f"{what}:on|off")
    return arg == "on"


def _pairs(arg, what, sep=","):
    out = []
    for item in [x for x in (arg or "").split(sep) if x.strip()]:
        if "=" not in item:
            raise Fail(f"{what}: NAME=VALUE expected ({item})")
        k, v = item.split("=", 1)
        out.append((k.strip(), v.strip()))
    if not out:
        raise Fail(f"{what}: NAME=VALUE expected")
    return out


class ToolActions:
    # ================================================================ rotor position: selection
    def select_rotor(self, sel):
        """rotor.svelte.js selectRotor"""
        r = self.gui.v["rotor"]
        if sel not in ("est", "hfi", "hall", "qei"):
            raise Fail("rotor:est|hfi|hall|qei")
        if sel == "hfi":
            if not self.gui.hfi_ok():
                raise Fail("HFI needs Ld and Lq to differ by at least 10 % (cl.ld / cl.lq)")
            r["hfiEn"] = True
        else:
            r["hfiEn"] = False
        r["sel"] = sel if sel in ("hall", "qei") else "est"

    def a_rotor(self, arg):
        self.select_rotor(arg)
        return f"rotor position solution: {self.gui.rotor_sel()}"

    def a_fieldweak(self, arg):
        self.gui.v["rotor"]["fwEn"] = _onoff(arg, "fieldweak")
        return self.a_fw_info("")

    def a_fw_info(self, arg):
        r = self.call("fw.info", ctx=self.gui.export_ctx())
        for w in r.get("warnings") or []:
            self.out(f"  warning: {w}")
        return r.get("text", "")

    def a_modulation(self, arg):
        lst = self.call("modulation.list")
        if not arg:
            cur = self.gui.v["rotor"]["modulation"]
            for m in lst:
                self.out(f"  {'*' if m['id'] == cur else ' '} {m['id']:<11} {m['num']}  {m['label']} - {m['text']}")
            return f"selected: {cur}"
        if arg not in MODULATIONS:
            raise Fail("modulation:" + "|".join(MODULATIONS))
        self.gui.v["rotor"]["modulation"] = arg
        return next((f"{m['label']} (MCF_MODULATION {m['num']})" for m in lst if m["id"] == arg), arg)

    def a_speedctl(self, arg):
        if arg:
            if arg not in ("pi", "ai"):
                raise Fail("speed-controller: pi|ai")
            self.gui.v["aispeed"]["on"] = arg == "ai"
        return f"speed controller of the generated project: {'AI' if self.gui.v['aispeed']['on'] else 'PI'}"

    def a_ai_train(self, arg):
        r = self.call("ai.train", ctx=self.gui.export_ctx())
        self.out(r["report"])
        return ("AI speed controller: at least as good as the PI" if r["ok"]
                else "AI speed controller NOT exported: " + "; ".join(r["problems"]))

    def a_shunt(self, arg):
        if arg:
            if arg not in ("two", "three", "single"):
                raise Fail("shunt: two|three|single")
            self.gui.v["rotor"]["isense"] = arg
        return f"current measurement: {self.gui.v['rotor']['isense']}"

    # ================================================================ HFI
    def a_hfi_suggest(self, arg):
        s = self.call("hfi.suggest", motor=self.gui.motor_params(), hp=self.gui.hfi_params())
        h = self.gui.v["hfi"]
        for key, k in (("vh", "vh"), ("pv", "pulse_v"), ("pn", "pulse_cycles"), ("polv", "pol_v"), ("poln", "pol_cycles"),
                       ("imax", "pulse_imax"), ("bw", "pll_bw_hz"), ("slew", "i_slew")):
            if s.get(k) is not None:
                h[key] = int(round(s[k])) if key in ("pn", "poln") else float(s[k])
        return f"vh {h['vh']:.2f} V, pulses {h['pv']:.2f} V x {h['pn']}, polarity {h['polv']:.2f} V x {h['poln']}, PLL {h['bw']:.0f} Hz"

    def _hfi_result(self, r):
        rows = r.get("rows") or (self.last_capture.get("hfi") or {}).get("rows") or []
        for row in rows:
            self.out(f"  {row[0]:<34} {row[1]}")
        if not r.get("locked", True):
            raise Fail("HFI observer not locked")
        return "observer locked" if r.get("locked") else ""

    def a_hfi_pulses(self, arg):
        if not self.gui.hfi_ok():
            raise Fail("HFI needs Ld and Lq to differ by at least 10 %")
        return self._hfi_result(self.call("hfi.run", timeout=300, hp=self.gui.hfi_params(), full=False,
                                          motor=self.gui.motor_params()) or {})

    def a_hfi_test(self, arg):
        if not self.gui.hfi_ok():
            raise Fail("HFI needs Ld and Lq to differ by at least 10 %")
        return self._hfi_result(self.call("hfi.run", timeout=300, hp=self.gui.hfi_params(), full=True,
                                          motor=self.gui.motor_params()) or {})

    def a_hfi_spinup(self, arg):
        if self.gui.rotor_sel() != "hfi":
            raise Fail("the spin-up needs the rotor position solution hfi (rotor:hfi)")
        return self._hfi_result(self.call("hfi.spinup", timeout=300, hp=self.gui.hfi_params(),
                                          target_rpm=self.gui.hfi_target_rpm(), motor=self.gui.motor_params()) or {})

    # ================================================================ Hall / QEI
    def a_hall_pins(self, arg):
        p = self.call("hall.pins")
        if not p:
            raise Fail("no Hall reading (no Hall mode in the firmware, or busy)")
        return p.get("text", "")

    def _hall(self, full):
        if not (self.gui.firmware or {}).get("hall"):
            raise Fail("the firmware on the chip has no Hall mode")
        r = self.call("hall.run", timeout=300, full=full, hp=self.gui.hall_params())
        self.gui.v["hall"]["table"] = r.get("table")
        self.out("  sector  code  entered at [deg]  width [deg]")
        for k, (c, e, w) in enumerate(zip(r.get("seq") or [], r.get("edge_deg") or [], r.get("span_deg") or [])):
            self.out(f"  {k:>6}   {int(c):03b}  {e:>16.1f}  {w:>11.1f}")
        txt = f"rpm at the end {r.get('rpm_end')}" if r.get("cap") else "sector table calibrated"
        return txt

    def a_hall_cal(self, arg):
        return self._hall(False)

    def a_hall_test(self, arg):
        return self._hall(True)

    def a_qei_monitor(self, arg):
        m = self.call("qei.monitor")
        if not m:
            raise Fail("no encoder reading (no encoder mode in the firmware, or busy)")
        return m.get("text", "")

    def _qei(self, full):
        if not (self.gui.firmware or {}).get("qei"):
            raise Fail("the firmware on the chip has no encoder mode")
        qp = self.gui.qei_params()
        if 4 * qp["lines"] > 65535:
            raise Fail("the decoder counts at most 65535 per revolution: reduce qei.lines")
        r = self.call("qei.run", timeout=300, full=full, qp=qp)
        self.gui.v["qei"]["cal"] = [r["zero"], r["dir"]]
        txt = f"zero {r['zero']}, direction {'+' if r['dir'] >= 0 else '-'}, ratio {r.get('ratio')}"
        if r.get("cap"):
            txt += f"; rpm at the end {r.get('rpm_end')}"
        return txt

    def a_qei_cal(self, arg):
        return self._qei(False)

    def a_qei_test(self, arg):
        return self._qei(True)

    # ================================================================ hardware
    def _hw_show(self, r):
        hw = self.gui.v["hw"]
        hw["custom"] = list(r.get("custom") or [])
        info = r.get("info") or {}
        hw["board"] = info.get("path", "") if info.get("ok") else ""
        return info

    def _hw_list(self, select=None):
        hw = self.gui.v["hw"]
        return self.call("hw.list", custom=list(hw["custom"]), select=select or hw["board"] or None)

    def pre_board(self, spec):
        try:
            self.a_hw_select(spec)
            return []
        except Fail as exc:
            return [f"--board: {exc}"]

    def a_hw_list(self, arg):
        r = self._hw_list()
        info = self._hw_show(r)
        for b in r["boards"]:
            mark = "*" if b["path"] == r.get("selected") else " "
            custom = " (custom)" if b["path"] in self.gui.v["hw"]["custom"] else ""
            self.out(f"  {mark} {b['label']}{custom}  {b['path']}{('  ' + b['error']) if b.get('error') else ''}")
        return info.get("status", "") if info else "no board"

    def a_hw_select(self, arg):
        if not arg:
            raise Fail("hw-select:BOARD")
        r = self._hw_list()
        path = os.path.abspath(arg) if os.path.exists(arg) else None
        if path is None:
            hits = [b for b in r["boards"] if arg.lower() in os.path.basename(b["path"]).lower() or arg.lower() in b["label"].lower()]
            if len(hits) != 1:
                raise Fail(f"{arg!r} matches {len(hits)} boards (hw-list shows them)")
            path = hits[0]["path"]
        elif path not in [b["path"] for b in r["boards"]]:
            r = self.call("hw.add", path=path, custom=list(self.gui.v["hw"]["custom"]))
        info = self.call("hw.select", path=path)
        if not info.get("ok"):
            raise Fail(info.get("error", "board file not usable"))
        self.gui.v["hw"]["board"] = path
        for e in info.get("errors") or []:
            self.out(f"  error: {e}")
        for w in info.get("warnings") or []:
            self.out(f"  warning: {w}")
        return f"{info['name']} ({info['device']}): {info.get('status', '')}"

    def a_hw_add(self, arg):
        if not arg:
            raise Fail("hw-add:FILE")
        r = self.call("hw.add", path=os.path.abspath(arg), custom=list(self.gui.v["hw"]["custom"]))
        info = self._hw_show(r)
        return info.get("name", "") if info else ""

    def a_hw_remove(self, arg):
        hw = self.gui.v["hw"]
        p = os.path.normcase(os.path.abspath(arg)) if arg else ""
        before = len(hw["custom"])
        hw["custom"] = [c for c in hw["custom"] if os.path.normcase(os.path.abspath(c)) != p]
        if len(hw["custom"]) == before:
            raise Fail(f"{arg} is not a custom board file of the list")
        if os.path.normcase(os.path.abspath(hw["board"] or ".")) == p:
            hw["board"] = ""
        self._hw_show(self._hw_list())
        return f"{len(hw['custom'])} custom board files"

    def a_hw_apply(self, arg):
        path = self.gui.v["hw"]["board"]
        if not path:
            raise Fail("no board selected (hw-select)")
        a = self.call("hw.apply_info", path=path)
        if a.get("errors"):
            raise Fail("; ".join(a["errors"]))
        if a.get("old_dev") and a["old_dev"].lower() != a["device"].lower() and (self.connected or self.monitor):
            self.a_disconnect("")                                     # the firmware on the chip no longer matches
        r = self.call("hw.apply", timeout=1800, path=path, build=(arg == "build"))
        if r.get("elf"):
            self.gui.v["conn"]["elf"] = r["elf"]
        return (r.get("info") or {}).get("status", "")

    # ================================================================ board editor
    def _bv(self, v):
        if v.get("unavailable"):
            raise Fail(v["unavailable"])
        if v.get("field_error"):
            raise Fail(f"{v['field_error']['path']}: {v['field_error']['text']}")
        self.gui.v["board"]["dir"] = v.get("be_dir") or self.gui.v["board"]["dir"]
        self._board = v
        return v

    def _board_view(self):
        v = getattr(self, "_board", None)
        if v is None:
            v = self._bv(self.call("board.init", be_dir=self.gui.v["board"]["dir"]))
        return v

    def _board_summary(self, v):
        return (f"{v.get('device')}: {len(v.get('errors') or [])} errors, {len(v.get('warnings') or [])} warnings"
                f"{', modified' if v.get('modified') else ''}{(' - ' + v['path']) if v.get('path') else ''}")

    def a_board_new(self, arg):
        self._board_view()
        return self._board_summary(self._bv(self.call("board.new", device=arg or None)))

    def a_board_load(self, arg):
        if not arg:
            raise Fail("board-load:FILE")
        self._board_view()
        return self._board_summary(self._bv(self.call("board.load", path=os.path.abspath(arg))))

    def a_board_save(self, arg):
        v = self._board_view()
        path = os.path.abspath(arg) if arg else v.get("path")
        if not path:
            raise Fail("board-save:FILE (the document has no file yet)")
        if v.get("errors"):
            self.out(f"  note: saved with {len(v['errors'])} errors (motorBench will not accept it)")
        v = self._bv(self.call("board.save", path=path))
        return f"saved {v.get('path')}"

    def a_board_set(self, arg):
        self._board_view()
        v = None
        for path, txt in _pairs(arg, "board-set", sep=";"):
            try:
                val = json.loads(txt)
            except ValueError:
                val = txt                                              # plain text: a string
            v = self._bv(self.call("board.set", path=path, value=val))
        return self._board_summary(v)

    def a_board_text(self, arg):
        self._board_view()
        (path, txt), = _pairs(arg, "board-text")
        return self._board_summary(self._bv(self.call("board.set_text", path=path, text=txt, number=True,
                                                      integer=txt.strip().lstrip("+-").isdigit())))

    def a_board_device(self, arg):
        self._board_view()
        return self._board_summary(self._bv(self.call("board.device", name=arg)))

    def a_board_section(self, arg):
        self._board_view()
        (path, on), = _pairs(arg, "board-section")
        return self._board_summary(self._bv(self.call("board.section", path=path, on=_onoff(on, "board-section"))))

    def a_board_adc(self, arg):
        self._board_view()
        (base, ch), = _pairs(arg, "board-adc")
        return self._board_summary(self._bv(self.call("board.adc", base=base, value=ch or None)))

    def a_board_opamp(self, arg):
        self._board_view()
        (n, on), = _pairs(arg, "board-opamp")
        return self._board_summary(self._bv(self.call("board.opamp", n=int(n), on=_onoff(on, "board-opamp"))))

    def a_board_gpio(self, arg):
        self._board_view()
        if arg.startswith("-"):
            v = self._bv(self.call("board.gpio_remove", row=int(arg[1:])))
        else:
            v = self._bv(self.call("board.gpio_add", name=arg))
            if v.get("gpio_refused"):
                raise Fail(f"GPIO {arg}: {v['gpio_refused']}")
        return f"GPIO: {', '.join(v.get('gpio') or []) or 'none'}"

    def a_board_custom_adc(self, arg):
        self._board_view()
        v = self._bv(self.call("board.custom_add") if arg == "+" else self.call("board.custom_remove", row=int(arg.lstrip("-"))))
        return self._board_summary(v)

    def a_board_clear(self, arg):
        self._board_view()
        return self._board_summary(self._bv(self.call("board.clear")))

    def a_board_check(self, arg):
        v = self._board_view()
        for e in v.get("errors") or []:
            self.out(f"  error: {e}")
        for w in v.get("warnings") or []:
            self.out(f"  warning: {w}")
        if v.get("errors"):
            raise Fail(self._board_summary(v))
        return self._board_summary(v)

    def a_board_yaml(self, arg):
        v = self._board_view()
        if arg:
            with open(arg, "w", encoding="utf-8") as fh:
                fh.write(v.get("yaml", ""))
            return f"written to {os.path.abspath(arg)}"
        self.out(v.get("yaml", ""))
        return ""

    def a_board_pins(self, arg):
        v = self._board_view()
        for pin, use, fn in v.get("usage") or []:
            self.out(f"  {pin:<8} {use:<40} {fn}")
        return f"{len(v.get('usage') or [])} pins used"

    # ================================================================ firmware export
    def _table(self, t):
        for r in t.get("rows") or []:
            mark = " (edited)" if r.get("edited") else ""
            self.out(f"  {r['name']:<62} {r['value']:>14} {r['unit']:<14} {r['macro']}{mark}")

    def a_export_table(self, arg):
        t = self.call("export.rows", ctx=self.gui.export_ctx())
        self._table(t)
        return f"{len(t.get('rows') or [])} rows"

    def a_export_set(self, arg):
        (macro, val), = _pairs(arg, "export-set")
        r = self.call("export.set_value", ctx=self.gui.export_ctx(), macro=macro, text=val)
        if r.get("error"):
            raise Fail(f"{macro}: {r['error']}")
        row = next((x for x in r.get("rows") or [] if x["macro"] == macro), None)
        return f"{macro} = {row['value'] if row else val}"

    def a_export_reset(self, arg):
        self.call("export.reset_edits", ctx=self.gui.export_ctx())
        return ""

    def a_export_motor(self, arg):
        (k, path), = _pairs(arg, "export-motor")
        k = int(k)
        if not 2 <= k <= 4:
            raise Fail("export-motor: K = 2 ... 4")
        if path in ("-", ""):
            r = self.call("export.clear_set", k=k)
        else:
            r = self.call("export.load_set", k=k, path=os.path.abspath(path))
        if int(self.gui.v["export"]["nmot"]) < k:
            self.gui.v["export"]["nmot"] = k
        return f"motor {k}: {(r.get('sets') or {}).get(str(k), '')}"

    def a_export_dir(self, arg):
        """Open folder: the project folder (or the output directory) - printed, not opened"""
        return self.call("export.open", ctx=self.gui.export_ctx())

    def a_export_warnings(self, arg):
        w = self.call("export.warnings", ctx=self.gui.export_ctx())
        for x in w:
            self.out(f"  warning: {x}")
        return f"{len(w)} warnings"

    def _export_check(self):
        c = self.call("export.check", ctx=self.gui.export_ctx())
        if c.get("error"):
            raise Fail(c["error"])
        if c.get("exists") and not self.args.yes:
            raise Fail(f"{c['proj']} already contains files - add --yes to overwrite the generated files")
        return c

    def _status(self, r):
        for s in r.get("status") or []:
            self.out(f"  {s.get('text', '') if isinstance(s, dict) else s}")

    def a_export(self, arg):
        c = self._export_check()
        r = self.call("export.generate", timeout=600, ctx=self.gui.export_ctx(), overwrite=bool(c.get("exists")))
        self._status(r)
        return c["proj"]

    def a_build(self, arg):
        r = self.call("export.build", timeout=1800, ctx=self.gui.export_ctx())
        self._status(r)
        if not r.get("ok"):
            raise Fail("build FAILED")
        return ""

    def a_flash(self, arg):
        if self.args.sim:
            raise Fail("programming is not available in the simulation")
        c = self._export_check()
        cn = self.gui.v["conn"]
        r = self.call("export.build_program", timeout=2400, ctx=self.gui.export_ctx(), overwrite=bool(c.get("exists")),
                      port=cn["port"], xbaud=int(cn["baud"]), elf=cn["elf"] or self.gui.default_elf)
        self.connected = False
        self._status(r)
        return "programmed and running" if r.get("verified") else "programmed, the new firmware did not answer yet"

    # ================================================================ boot loader
    def a_harness_build(self, arg):
        r = self.call("harness.ensure", timeout=1800)
        return ("built: " if r.get("built") else "already built: ") + r.get("image", "")

    def _image(self, spec):
        if spec == "harness":
            p = self.call("boot.harness_image") or self.call("harness.ensure", timeout=1800).get("image", "")
        elif spec == "generated":
            x = self.gui.v["export"]
            p = self.call("boot.generated_image", project_dir=os.path.join(x["dir"], x["name"] + ".X"))
            if not p:
                raise Fail("the generated project is not built yet (export, build)")
        else:
            p = os.path.abspath(spec)
        return p

    def a_boot_info(self, arg):
        b = self.gui.v["boot"]
        r = self.call("boot.info", image=b["image"] or None)
        b["image"] = r.get("image") or b["image"]
        self.out(f"  image: {b['image']}  -  {(r.get('check') or {}).get('text', '')}")
        hx = r.get("hex") or {}
        self.out(f"  boot loader hex: {hx.get('path', '')} ({'built' if hx.get('built') else 'not built'})")
        return f"MDFU {b['baud']} baud"

    def a_boot_image(self, arg):
        if not arg:
            raise Fail("boot-image:FILE|harness|generated")
        self.gui.v["boot"]["image"] = self._image(arg)
        chk = self.call("boot.check_image", image=self.gui.v["boot"]["image"])
        if chk.get("tone") != "good":
            raise Fail(chk.get("text", "image not valid"))
        return chk.get("text", "")

    def a_boot_update(self, arg):
        if self.args.sim:
            raise Fail("not available in the simulation")
        b, cn, x = self.gui.v["boot"], self.gui.v["conn"], self.gui.v["export"]
        image = self._image(arg) if arg else b["image"]
        r = self.call("boot.update", timeout=1800, port=cn["port"], image=image, request=bool(b["request"]), baud=int(b["baud"]),
                      xbaud=int(cn["baud"]), elf=cn["elf"] or self.gui.default_elf,
                      project_dir=os.path.join(x["dir"], x["name"] + ".X") if x["dir"] and x["name"] else "", sim=False)
        self.connected = False
        b["image"] = r.get("image") or image
        return "new firmware verified" if r.get("verified") else "loaded, the new firmware did not answer yet"

    def a_boot_build(self, arg):
        r = self.call("boot.build", timeout=1800)
        for ln in r.get("lines") or []:
            self.out(f"  {ln}")
        if not r.get("ok"):
            raise Fail("boot loader build FAILED")
        return (r.get("hex") or {}).get("path", "")

    def a_boot_program(self, arg):
        # default (no argument): boot loader + the mb_float firmware, each built first when it is missing (GUI: Options menu)
        image = self._image(arg) if arg else ""
        r = self.call("boot.program", timeout=2400, image=image)
        for ln in r.get("lines") or []:
            self.out(f"  {ln}")
        if not r.get("ok"):
            raise Fail("programming FAILED")
        return f"boot loader + {os.path.basename(r.get('image') or image or 'application')} programmed"

    # ================================================================ pyX2Cscope
    def _x2c(self):
        """the session of the pyX2Cscope tab; connects first when there is none (as the read action of the old CLI)"""
        s = self.call("x2c.session")
        if s.get("mode") == "none":
            self.a_connect("")
            s = self.call("x2c.session")
            if s.get("mode") == "none":
                raise Fail("no pyX2Cscope connection")
        return s

    def _tick(self, timeout=30.0, **req):
        t_end = time.time() + timeout
        while True:
            r = self.call("x2c.tick", **req)
            if not r.get("skipped"):
                return r
            if time.time() > t_end:
                raise Fail(f"pyX2Cscope: {r['skipped']}")
            time.sleep(0.1)

    def _describe(self, names):
        refs = [dict(id=i, name=n, sfr=False) for i, n in enumerate(names)]
        r = self._tick(describe=refs)
        out = {}
        for i, n in enumerate(names):
            d = r["desc"].get(str(i)) or {}
            if d.get("error"):
                raise Fail(f"{n}: {d['error']}")
            out[n] = d
        return out

    @staticmethod
    def _val(v):
        if "err" in v:
            return Exception(v["err"])
        if "nf" in v:
            return float(v["nf"])
        return v.get("v")

    def a_x2c_session(self, arg):
        s = self._x2c()
        return f"{s['mode']} ({s.get('kind')}): {s.get('elf')}, {s.get('device', '')}, {len(s.get('vars') or [])} variables"

    def a_vars(self, arg):
        s = self._x2c()
        names = s.get("vars") or []
        if arg:
            pat = arg if any(c in arg for c in "*?") else f"*{arg}*"
            names = [n for n in names if fnmatch.fnmatch(n.lower(), pat.lower())]
        for n in names:
            self.out(f"  {n}")
        return f"{len(names)} of {len(s.get('vars') or [])} variables"

    def a_read(self, arg):
        names = [x.strip() for x in (arg or "").split(",") if x.strip()]
        if not names:
            raise Fail("read:VAR[,VAR...]")
        self._x2c()
        desc = self._describe(names)
        r = self._tick(reads=[dict(id=i, name=n, sfr=False) for i, n in enumerate(names)])
        vals = []
        for i, n in enumerate(names):
            v = self._val(r["reads"].get(str(i), {"err": "no reply"}))
            self.out(f"  {n} = {format_value(v, dict(desc=desc[n]))}")
            vals.append(v)
        bad = [n for n, v in zip(names, vals) if isinstance(v, Exception)]
        if bad:
            raise Fail("read failed: " + ", ".join(bad))
        return ""

    def a_write(self, arg):
        pairs = _pairs(arg, "write")
        self._x2c()
        desc = self._describe([n for n, _ in pairs])
        writes = []
        for i, (n, t) in enumerate(pairs):
            try:
                writes.append(dict(id=i, name=n, sfr=False, value=parse_value(t, dict(desc=desc[n]))))
            except ValueError as exc:
                raise Fail(f"{n}: {exc}") from None
        r = self._tick(writes=writes, reads=[dict(id=w["id"], name=w["name"], sfr=False) for w in writes])
        errs = [f"{n}: {e}" for n, _v, e in r["writes"] if e]
        if errs:
            raise Fail("; ".join(errs))
        for w in writes:
            v = self._val(r["reads"].get(str(w["id"]), {"err": "no reply"}))
            self.out(f"  {w['name']} = {format_value(v, dict(desc=desc[w['name']]))}")
        return ""

    def a_watch(self, arg):
        names_s, _, secs = (arg or "").partition("@")
        names = [x.strip() for x in names_s.split(",") if x.strip()]
        try:
            seconds = float(secs)
        except ValueError:
            raise Fail("watch:VAR[,VAR...]@SECONDS") from None
        if not names:
            raise Fail("watch:VAR[,VAR...]@SECONDS")
        self._x2c()
        desc = self._describe(names)
        cfg = self.gui.v["x2c"]["cfg"] or {}
        interval = max(0.05, float(cfg.get("interval", 250)) / 1000.0)
        self.out("t_s," + ",".join(names))
        t0 = time.time()
        n = 0
        while time.time() - t0 < seconds:
            r = self._tick(reads=[dict(id=i, name=nm, sfr=False) for i, nm in enumerate(names)])
            vals = [self._val(r["reads"].get(str(i), {"err": "-"})) for i in range(len(names))]
            self.out(f"{time.time() - t0:.3f}," + ",".join(format_value(v, dict(desc=desc[nm])) for v, nm in zip(vals, names)))
            n += 1
            time.sleep(max(0.0, interval - 0.01))
        return f"{n} samples"

    def a_scope(self, arg):
        a = self.args
        names = [x.strip() for x in (arg or "").split(",") if x.strip()]
        if not names or len(names) > 8:
            raise Fail("scope:VAR[,VAR...] (1 ... 8 channels)")
        ts_us = float(self._x2c().get("ts_us") or TS_US)         # control period of the firmware (control_frequency)
        desc = self._describe(names)
        if any(d.get("array") for d in desc.values()):
            raise Fail("arrays can not be scope channels - use the elements (name[i])")
        trig = None
        if a.trigger:
            if a.trigger not in names:
                raise Fail(f"--trigger {a.trigger}: must be one of the scope channels")
            trig = dict(name=a.trigger, sfr=False, level=a.level, rising=a.edge == "rising", normal=bool(a.normal),
                        pre_pct=a.pre)
        chans = [[n, False] for n in names]
        r = self._tick(scope=dict(op="arm", chans=chans, trig=trig, factor=int(a.factor)))
        sc = r.get("scope") or ["error", "no reply"]
        if sc[0] == "error":
            raise Fail(f"scope: {sc[1]}")
        nbuf, pre, factor = sc[1], sc[2], sc[3]
        record = nbuf * factor * ts_us * 1e-6
        deadline = time.time() + (max(0.5, 3.0 * record) if trig and not a.normal else (self.args.timeout or 60.0))
        forced = False
        while True:
            time.sleep(0.05)
            if trig and not a.normal and not forced and time.time() > deadline:      # Auto: no trigger event in time
                self._tick(scope=dict(op="arm", chans=chans, trig=None, factor=int(a.factor)))
                forced = True
                continue
            if time.time() > deadline + 60:
                raise Fail("scope: no data (trigger did not come; --normal waits for it)")
            sc = self._tick(scope=dict(op="poll")).get("scope") or ["waiting"]
            if sc[0] == "data":
                break
            if sc[0] == "error":
                raise Fail(f"scope: {sc[1]}")
        data, pre = sc[1], sc[2] if (trig and not forced) else 0
        n = min(len(v) for v in data.values())
        dt = factor * ts_us * 1e-6
        t_ms = [(i - pre) * dt * 1e3 for i in range(n)]
        cols = [[(x if x is not None else math.nan) for x in data[nm][:n]] for nm in names]
        if a.csv:
            self.call("x2c.export_csv", path=os.path.abspath(a.csv), t_ms=t_ms, names=names,
                      cols=[[None if (isinstance(x, float) and not math.isfinite(x)) else x for x in c] for c in cols])
        for nm, c in zip(names, cols):
            fin = [x for x in c if isinstance(x, (int, float)) and math.isfinite(x)]
            if fin:
                self.out(f"  {nm:<36} min {min(fin):.6g}  max {max(fin):.6g}  mean {sum(fin) / len(fin):.6g}")
        return (f"{n} samples x {len(names)} channels, {dt * 1e6:.0f} us, record {n * dt * 1e3:.1f} ms"
                f"{' (auto: no trigger event)' if forced else ''}{(' -> ' + os.path.abspath(a.csv)) if a.csv else ''}")

    def a_x2c_setup_save(self, arg):
        if not arg:
            raise Fail("x2c-setup-save:FILE")
        cfg = self.gui.v["x2c"]["cfg"] or dict(watch=[], scope=[])
        self.call("x2c.save_setup", path=os.path.abspath(arg), cfg=cfg)
        return f"{len(cfg.get('watch') or [])} watch rows, {len(cfg.get('scope') or [])} scope channels"

    def a_x2c_setup_load(self, arg):
        if not arg:
            raise Fail("x2c-setup-load:FILE")
        cfg = self.call("x2c.load_setup", path=os.path.abspath(arg))
        self.gui.v["x2c"]["cfg"] = cfg
        return (f"{len(cfg.get('watch') or [])} watch rows ({', '.join(w['name'] for w in cfg.get('watch') or [])}), "
                f"{len(cfg.get('scope') or [])} scope channels")
