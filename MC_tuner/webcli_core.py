"""
webcli_core.py -- the engine client and the GUI state of the web GUI's command line (mc_tuner_webcli.py).

Engine: mc_tuner_server.py as a child process with its JSON-lines protocol, exactly as webgui/electron/main.cjs runs it.
Gui:    the values of the tabs of the web GUI (webgui/src/tabs/*.svelte.js) with their defaults, the same settings-file keys
        (mc_tuner_settings.json) and the same parameter sets sent to the engine (tuneParams, speedParams, estValues,
        hfiParams, hallParams, qeiParams, exportCtx ...).  Field names: <group>.<key>, e.g. cl.bw, speed.auto.base, hfi.vh.
"""
from __future__ import annotations

import copy
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
from typing import Callable, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "mc_tuner_server.py")


class Fail(Exception):
    """an action of the command line failed (the text is the reason)"""


class EngineError(Exception):
    def __init__(self, text: str, logged: bool = False):
        super().__init__(text)
        self.logged = logged


# ------------------------------------------------------------------------------------------------------------ engine
class Engine:
    """mc_tuner_server.py as a child process; call() waits for the reply, events go to the handlers (reader thread)"""

    def __init__(self, settings_file: str, on_event: Callable[[str, object], None], python: Optional[str] = None):
        env = dict(os.environ, MC_TUNER_SETTINGS=settings_file)
        self.p = subprocess.Popen([python or sys.executable, "-u", SERVER], cwd=HERE, env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        self.on_event = on_event
        self.replies: Dict[int, dict] = {}
        self.cv = threading.Condition()
        self.next_id = 1
        self.ready = threading.Event()
        self.stderr: "queue.Queue[str]" = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "id" in msg and msg["id"] is not None:
                with self.cv:
                    self.replies[msg["id"]] = msg
                    self.cv.notify_all()
            elif msg.get("event") == "ready":
                self.ready.set()
            elif "event" in msg:
                try:
                    self.on_event(msg["event"], msg.get("data"))
                except Exception as exc:                               # noqa: BLE001
                    print(f"(event {msg['event']}: {exc})", file=sys.stderr)
        with self.cv:
            self.cv.notify_all()

    def _read_err(self):
        for line in self.p.stderr:
            self.stderr.put(line.rstrip("\n"))

    def send(self, method: str, **params) -> int:
        with self.cv:
            rid, self.next_id = self.next_id, self.next_id + 1
        self.p.stdin.write(json.dumps({"id": rid, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        return rid

    def wait(self, rid: int, timeout: float = 600.0):
        t_end = time.time() + timeout
        with self.cv:
            while rid not in self.replies:
                if self.p.poll() is not None:
                    raise EngineError("the engine stopped")
                left = t_end - time.time()
                if left <= 0:
                    raise EngineError(f"no reply within {timeout:.0f} s")
                self.cv.wait(min(left, 0.5))
            msg = self.replies.pop(rid)
        if "error" in msg:
            raise EngineError(msg["error"], bool(msg.get("logged")))
        return msg.get("result")

    def call(self, method: str, timeout: float = 600.0, **params):
        return self.wait(self.send(method, **params), timeout)

    def close(self):
        if self.p.poll() is None:
            try:
                self.p.stdin.write(json.dumps({"id": None, "method": "shutdown"}) + "\n")
                self.p.stdin.flush()
                self.p.stdin.close()
                self.p.wait(10)
            except Exception:                                          # noqa: BLE001
                self.p.kill()


# ------------------------------------------------------------------------------------------------------------ state
def _defaults() -> dict:
    """the start values of the fields of every tab (the $state objects of webgui/src/tabs/*.svelte.js)"""
    return {
        "motor": dict(v=24.0, i=9.01, n=4000.0, pp=4, kv=0.0),
        "conn": dict(port="COM3", baud=115200, elf=""),
        "cl": dict(axis="d", qmode="locked", auto=dict(amp=True, half=True, bias=True, rpm=True),
                   amp=0.9, half=5.0, bias=2.25, rpm=1000.0, bw=400.0, os=8.0, delay=75.0,
                   kp=dict(d=0.2535, q=0.2535), ki=dict(d=633.7, q=633.7), r=0.241, ld=102.0, lq=132.5),
        "speed": dict(bw=15.0, ratio=6.0, os=15.0, auto=dict(base=True, amp=True, half=True), base=1200.0, amp=40.0,
                      half=200.0, kp=0.0141, ki=0.235, a=7400.0, b=1.5),
        "ident": dict(repeats=3, speeds="auto", cogRpm=0.0, cogTime=8.0),
        "est": dict(rs=0.241, l0=117.25, flux=9.2823, kesdq=731.8, kvel=456.5, baseAuto=True, base=1200.0, apply=True),
        "rotor": dict(sel="est", hfiEn=False, fwEn=False, modulation="svm", isense="two"),
        "aispeed": dict(on=False, inertia=0.0),
        "hfi": dict(pct=20.0, mode=0, vh=4.8, fh=3000.0, bw=20.0, zeta=1.0, cs=0.0, control="torque", iq=1.2, speed=200.0,
                    hold=0.12, run=0.13, maxrpm=600.0, slew=200.0, init=True, theta0=0.0, pv=3.4, pn=2, polv=5.2, poln=5,
                    imax=8.0, pinv=False),
        "hall": dict(pa=6, pb=7, pc=8, inv=0, ical=3.0, rate=4.0, reuse=False, table=None, control="torque", iq=1.0,
                     speed=300.0, hold=0.5, run=1.5, maxrpm=1000.0, slew=100.0, interp=True, off=0.0),
        "qei": dict(lines=1000, swap=False, index=False, win=100, filt=0.4, ical=3.0, rate=4.0, reuse=False, cal=None,
                    control="torque", iq=1.0, speed=300.0, hold=0.5, run=1.5, maxrpm=1000.0, slew=100.0, off=0.0,
                    posEn=False, posKp=10.0, posKi=0.0, posKd=0.0, posVmax=500.0, posStep=90.0),
        "export": dict(dir="", name="sensorless_foc", opt="2", oc=22.0, nmot=1, m1name="motor 1", harness=False),
        "boot": dict(image="", baud=460800, request=True),
        "hw": dict(custom=[], board=""),
        "board": dict(dir=""),
        "x2c": dict(cfg=None),
        "turnkey": dict(stages="measure,model,current,speed,estimator"),
    }


HFI_MIN_SALIENCY = 0.10
MODULATIONS = ["svm", "flattop", "flatbottom", "thi", "flat60", "schoerner"]


class Gui:
    """the values of the web GUI's tabs; get / set by dotted field name"""

    def __init__(self):
        self.v = _defaults()
        self.firmware: Optional[dict] = None          # reply of connect
        self.at_connect: dict = {}                    # gains / speed gains / est params read at connect
        self.meas: Optional[dict] = None              # measurement event
        self.default_elf = ""

    # ---------------------------------------------------------------- fields
    def fields(self) -> List[tuple]:
        out = []

        def walk(prefix, node):
            for k, val in node.items():
                name = f"{prefix}.{k}" if prefix else k
                if isinstance(val, dict) and name not in ("x2c.cfg",):
                    walk(name, val)
                else:
                    out.append((name, val))
        walk("", self.v)
        return out

    def get(self, name: str):
        node = self.v
        for k in name.split("."):
            if not isinstance(node, dict) or k not in node:
                raise KeyError(f"no field {name!r} (see the action 'fields')")
            node = node[k]
        return node

    def set(self, name: str, text):
        """set a field from a text (--set NAME=VALUE): the type of the present value decides the conversion"""
        parts = name.split(".")
        node = self.v
        for k in parts[:-1]:
            if not isinstance(node, dict) or k not in node:
                raise KeyError(f"no field {name!r} (see the action 'fields')")
            node = node[k]
        key = parts[-1]
        if not isinstance(node, dict) or key not in node:
            raise KeyError(f"no field {name!r} (see the action 'fields')")
        old = node[key]
        if not isinstance(text, str):
            node[key] = text
            return
        t = text.strip()
        if isinstance(old, bool):
            if t.lower() not in ("1", "0", "true", "false", "on", "off", "yes", "no"):
                raise ValueError(f"{name}: true / false expected")
            node[key] = t.lower() in ("1", "true", "on", "yes")
        elif isinstance(old, int):
            node[key] = int(float(t))
        elif isinstance(old, float):
            node[key] = float(t)
        elif old is None or isinstance(old, (list, dict)):
            node[key] = json.loads(t) if t else None
        else:
            node[key] = t

    # ---------------------------------------------------------------- settings file (the keys of the web / PyQt GUI)
    def is_harness_elf(self, path: str) -> bool:
        """an ELF of the self-commissioning firmware: mb_float.elf, or in the folder of the default harness build"""
        d = lambda p: os.path.normcase(os.path.dirname(os.path.abspath(p)))      # noqa: E731
        return os.path.basename(path).lower() == "mb_float.elf" or bool(self.default_elf and d(path) == d(self.default_elf))

    def load_settings(self, s: dict):
        v = self.v
        m = v["motor"]
        for k in ("v", "i", "n", "kv"):
            if isinstance(s.get(k), (int, float)):
                m[k] = float(s[k])
        if isinstance(s.get("pp"), (int, float)):
            m["pp"] = int(round(s["pp"]))
        if isinstance(s.get("port"), str) and s["port"]:
            v["conn"]["port"] = s["port"]
        # the self-commissioning ELF (harness) only - as the web GUI (state.svelte.js isHarnessElf)
        if isinstance(s.get("elf"), str) and s["elf"] and self.is_harness_elf(s["elf"]):
            v["conn"]["elf"] = s["elf"]
        for k in ("bw", "os", "delay"):
            if isinstance(s.get(k), (int, float)):
                v["cl"][k] = float(s[k])
        r = v["rotor"]
        if "hfi_en" in s:
            r["hfiEn"] = bool(s["hfi_en"])
        if s.get("rotor") in ("hall", "qei"):
            r["sel"] = s["rotor"]
        if "fw_en" in s:
            r["fwEn"] = bool(s["fw_en"])
        if s.get("modulation") in MODULATIONS:
            r["modulation"] = s["modulation"]
        if isinstance(s.get("aispeed"), dict):
            v["aispeed"].update({k: s["aispeed"][k] for k in ("on", "inertia") if k in s["aispeed"]})
        if s.get("isense") in ("two", "three", "single"):
            r["isense"] = s["isense"]
        if isinstance(s.get("hfi_pct"), (int, float)):
            v["hfi"]["pct"] = min(60.0, max(2.0, float(s["hfi_pct"])))
        h = s.get("hall") if isinstance(s.get("hall"), dict) else {}
        tab = h.get("table")
        if isinstance(tab, list) and len(tab) == 2:
            v["hall"]["table"] = [[int(round(x)) for x in tab[0]], [float(x) for x in tab[1]]]
        if isinstance(h.get("pins"), list) and len(h["pins"]) == 3:
            v["hall"]["pa"], v["hall"]["pb"], v["hall"]["pc"] = (int(x) for x in h["pins"])
        if isinstance(h.get("invert"), int):
            v["hall"]["inv"] = h["invert"]
        if isinstance(h.get("offset_deg"), (int, float)):
            v["hall"]["off"] = float(h["offset_deg"])
        if "interp" in h:
            v["hall"]["interp"] = bool(h["interp"])
        q = s.get("qei") if isinstance(s.get("qei"), dict) else {}
        for k, key, typ in (("lines", "lines", int), ("win", "win", int), ("offset_deg", "off", float), ("filt", "filt", float),
                            ("ical", "ical", float), ("pos_kp", "posKp", float), ("pos_ki", "posKi", float),
                            ("pos_kd", "posKd", float), ("pos_vmax", "posVmax", float)):
            if isinstance(q.get(k), (int, float)):
                v["qei"][key] = typ(q[k])
        if "pos_en" in q:
            v["qei"]["posEn"] = bool(q["pos_en"])
        if "swap" in q:
            v["qei"]["swap"] = bool(q["swap"])
        cal = q.get("cal")
        if isinstance(cal, list) and len(cal) == 2 and int(cal[1]) in (1, -1):
            v["qei"]["cal"] = [int(cal[0]), int(cal[1])]
        x = v["export"]
        if s.get("xdir"):
            x["dir"] = str(s["xdir"])
        if isinstance(s.get("xname"), str) and s["xname"]:
            x["name"] = s["xname"]
        if s.get("xopt") in ("1", "2", "3", "s"):
            x["opt"] = s["xopt"]
        if isinstance(s.get("xoc"), (int, float)):
            x["oc"] = float(s["xoc"])
        if isinstance(s.get("xharness"), bool):
            x["harness"] = s["xharness"]
        if isinstance(s.get("boot_image"), str) and s["boot_image"]:
            v["boot"]["image"] = s["boot_image"]
        if isinstance(s.get("boot_baud"), int):
            v["boot"]["baud"] = s["boot_baud"]
        if isinstance(s.get("hw_custom"), list):
            v["hw"]["custom"] = [p for p in s["hw_custom"] if isinstance(p, str) and p]
        if isinstance(s.get("hw_board"), str):
            v["hw"]["board"] = s["hw_board"]
        if isinstance(s.get("be_dir"), str):
            v["board"]["dir"] = s["be_dir"]
        if isinstance(s.get("x2c"), dict):
            v["x2c"]["cfg"] = copy.deepcopy(s["x2c"])

    def settings(self) -> dict:
        """the settings-file values of the session (collectSettings of the web GUI)"""
        v = self.v
        m, cl, r, h, q, x = v["motor"], v["cl"], v["rotor"], v["hall"], v["qei"], v["export"]
        out = dict(v=m["v"], i=m["i"], n=m["n"], pp=m["pp"], kv=m["kv"], port=v["conn"]["port"],
                   bw=cl["bw"], os=cl["os"], delay=cl["delay"],
                   rotor=r["sel"] if r["sel"] in ("hall", "qei") else "", hfi_en=r["hfiEn"], fw_en=r["fwEn"],
                   modulation=r["modulation"], isense=r["isense"], aispeed=dict(v["aispeed"]), hfi_pct=v["hfi"]["pct"],
                   hall=self.hall_settings(), qei=self.qei_settings(),
                   xname=x["name"], xopt=x["opt"], xoc=x["oc"], xharness=x["harness"],
                   boot_image=v["boot"]["image"], boot_baud=int(v["boot"]["baud"]),
                   hw_board=v["hw"]["board"], hw_custom=list(v["hw"]["custom"]), be_dir=v["board"]["dir"])
        if v["conn"]["elf"]:
            out["elf"] = v["conn"]["elf"]
        if x["dir"]:
            out["xdir"] = x["dir"]
        if v["x2c"]["cfg"] is not None:
            out["x2c"] = v["x2c"]["cfg"]
        return out

    # ---------------------------------------------------------------- what the tabs send to the engine
    def motor_params(self) -> dict:
        m = self.v["motor"]
        return dict(rated_voltage=m["v"], rated_current=m["i"], rated_speed_rpm=m["n"], pole_pairs=int(m["pp"]),
                    kv_rpm_per_v=m["kv"])

    def tune_params(self) -> dict:
        c = self.v["cl"]
        a = c["auto"]
        return dict(bandwidth_hz=c["bw"], overshoot_target_pct=c["os"], loop_delay_us=c["delay"], q_mode=c["qmode"],
                    amp_a=None if a["amp"] else c["amp"], halfperiod_s=None if a["half"] else c["half"] * 1e-3,
                    bias_a=None if a["bias"] else c["bias"], test_rpm=None if a["rpm"] else c["rpm"])

    def speed_params(self) -> dict:
        s = self.v["speed"]
        a = s["auto"]
        return dict(bandwidth_hz=s["bw"], integral_ratio=s["ratio"], overshoot_target_pct=s["os"],
                    base_rpm=None if a["base"] else s["base"], amp_el=None if a["amp"] else s["amp"],
                    halfperiod_s=None if a["half"] else s["half"] * 1e-3)

    def est_values(self) -> dict:
        e = self.v["est"]
        return dict(rs=e["rs"], l0=e["l0"] * 1e-6, flux=e["flux"] * 1e-3, k_esdq=e["kesdq"], k_vel=e["kvel"])

    def est_base_rpm(self):
        e = self.v["est"]
        return None if e["baseAuto"] else e["base"]

    def est_args(self) -> dict:
        return dict(sp=self.speed_params(), motor=self.motor_params(), base_rpm=self.est_base_rpm())

    def est_flux_hint(self):
        """the estimator flux field for the speed tab's inertia hint: only with run-time estimator parameters"""
        return self.v["est"]["flux"] if (self.firmware or {}).get("est_params") else None

    def hfi_ok(self) -> bool:
        cl = self.v["cl"]
        hi = max(cl["ld"], cl["lq"])
        return hi > 0 and abs(cl["lq"] - cl["ld"]) / hi >= HFI_MIN_SALIENCY - 1e-9

    def rotor_sel(self) -> str:
        """syncRotor: HFI wins when enabled and usable, else Hall / QEI as chosen, else the estimator"""
        r = self.v["rotor"]
        if r["hfiEn"] and self.hfi_ok():
            return "hfi"
        return r["sel"] if r["sel"] in ("hall", "qei") else "est"

    def hfi_target_rpm(self) -> float:
        return self.v["hfi"]["pct"] / 100.0 * self.v["motor"]["n"]

    def hfi_params(self) -> dict:
        h, cl = self.v["hfi"], self.v["cl"]
        return dict(ld=cl["ld"] * 1e-6, lq=cl["lq"] * 1e-6, mode=int(h["mode"]), vh=h["vh"], fh=h["fh"], pll_bw_hz=h["bw"],
                    zeta=h["zeta"], init_detect=bool(h["init"]), theta_init_deg=h["theta0"], pulse_v=h["pv"],
                    pulse_cycles=int(h["pn"]), pol_v=h["polv"], pol_cycles=int(h["poln"]), pulse_imax=h["imax"],
                    pol_invert=bool(h["pinv"]), control=h["control"], iq=h["iq"], speed_rpm=h["speed"], t_hold=h["hold"],
                    t_run=h["run"], cs_deg_per_a=h["cs"], max_rpm=h["maxrpm"], i_slew=h["slew"])

    def hall_params(self) -> dict:
        h = self.v["hall"]
        reuse = h["reuse"] and h["table"] is not None
        return dict(control=h["control"], iq=h["iq"], speed_rpm=h["speed"], max_rpm=h["maxrpm"], i_slew=h["slew"],
                    cal_current=h["ical"], cal_rate=h["rate"], calibrate=not reuse, table=h["table"] if reuse else None,
                    interp=bool(h["interp"]), offset_deg=h["off"], pin_a=int(h["pa"]), pin_b=int(h["pb"]),
                    pin_c=int(h["pc"]), invert=int(h["inv"]), t_hold=h["hold"], t_run=h["run"])

    def hall_settings(self) -> dict:
        h = self.v["hall"]
        return dict(table=h["table"], pins=[int(h["pa"]), int(h["pb"]), int(h["pc"])], invert=int(h["inv"]),
                    offset_deg=float(h["off"]), interp=bool(h["interp"]))

    def qei_params(self) -> dict:
        q = self.v["qei"]
        reuse = q["reuse"] and q["cal"] is not None
        return dict(lines=int(q["lines"]), control=q["control"], iq=q["iq"], speed_rpm=q["speed"], max_rpm=q["maxrpm"],
                    i_slew=q["slew"], cal_current=q["ical"], cal_rate=q["rate"], calibrate=not reuse,
                    zero=q["cal"][0] if reuse else None, dir=q["cal"][1] if reuse else 1, swap_ab=bool(q["swap"]),
                    use_index=bool(q["index"]), speed_cycles=int(q["win"]), speed_filt=q["filt"], offset_deg=q["off"],
                    pos_loop=bool(q["posEn"]), pos_kp=q["posKp"], pos_ki=q["posKi"], pos_kd=q["posKd"],
                    pos_speed_max=q["posVmax"], pos_step_deg=q["posStep"],
                    t_hold=q["hold"], t_run=q["run"])

    def qei_settings(self) -> dict:
        q = self.v["qei"]
        return dict(cal=q["cal"], lines=int(q["lines"]), swap=bool(q["swap"]), offset_deg=float(q["off"]), win=int(q["win"]),
                    filt=float(q["filt"]), ical=float(q["ical"]), pos_en=bool(q["posEn"]), pos_kp=float(q["posKp"]),
                    pos_ki=float(q["posKi"]), pos_kd=float(q["posKd"]), pos_vmax=float(q["posVmax"]))

    def export_ctx(self) -> dict:
        """exportCtx() of the web GUI: the values of every tab the firmware export needs"""
        v = self.v
        cl, x = v["cl"], v["export"]
        return dict(
            motor=self.motor_params(),
            current=dict(kp_d=cl["kp"]["d"], ki_d=cl["ki"]["d"], kp_q=cl["kp"]["q"], ki_q=cl["ki"]["q"], r=cl["r"],
                         ld_uh=cl["ld"], lq_uh=cl["lq"]),
            speed=dict(kp_w=v["speed"]["kp"], ki_w=v["speed"]["ki"], bw=v["speed"]["bw"]),
            aispeed=dict(v["aispeed"]),
            est=self.est_values(),
            rotor=dict(sel=self.rotor_sel()), fw=dict(en=bool(v["rotor"]["fwEn"])),
            modulation=dict(id=v["rotor"]["modulation"]), shunt=dict(mode=v["rotor"]["isense"]),
            hfi=dict(en=bool(v["rotor"]["hfiEn"]), ok=self.hfi_ok(), pct=v["hfi"]["pct"], target_rpm=self.hfi_target_rpm(),
                     params=self.hfi_params()),
            hall=self.hall_settings(), qei=self.qei_settings(),
            hardware=dict(board=v["hw"]["board"]), boot=dict(baud=int(v["boot"]["baud"]), image=v["boot"]["image"]),
            export=dict(dir=x["dir"], name=x["name"], opt=x["opt"], oc=x["oc"], nmot=int(x["nmot"]), m1name=x["m1name"], harness=bool(x["harness"])))

    # ---------------------------------------------------------------- results from the engine
    def show_gains(self, g: dict):
        cl = self.v["cl"]
        for ax in ("d", "q"):
            if f"kp_{ax}" in g:
                cl["kp"][ax], cl["ki"][ax] = g[f"kp_{ax}"], g[f"ki_{ax}"]

    def show_speed_gains(self, g: dict):
        if "kp_w" in g:
            self.v["speed"]["kp"], self.v["speed"]["ki"] = g["kp_w"], g["ki_w"]

    def show_est(self, ep: Optional[dict]):
        if not ep:
            return
        e = self.v["est"]
        for k, key, scale in (("rs", "rs", 1.0), ("l0", "l0", 1e6), ("flux", "flux", 1e3), ("kesdq", "k_esdq", 1.0),
                              ("kvel", "k_vel", 1.0)):
            val = ep.get(key)
            if isinstance(val, (int, float)) and math.isfinite(val):
                e[k] = val * scale

    def show_target_values(self, snap: Optional[dict]):
        """showTargetValues: a snapshot of the target (kp_d ... kp_w, est_*) into the fields of every tab"""
        if not snap:
            return
        self.show_gains(snap)
        self.show_speed_gains(snap)
        self.show_est({k[4:]: v for k, v in snap.items() if k.startswith("est_")})
