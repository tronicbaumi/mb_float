"""
mc_tuner_webcli.py -- command line of the web GUI (MC_tuner/webgui): every function of its tabs, without a window

    python mc_tuner_webcli.py [options] ACTION[:ARG] [ACTION[:ARG] ...]
    npm run cli -- [options] ACTION ...                                  (in MC_tuner/webgui)

It runs the engine of the web GUI (mc_tuner_server.py, the same Python code) and sends it what the tabs of the web GUI send
- with the same field values, defaults and settings-file keys (webcli_core.Gui).  The actions run one after the other in
ONE session: the results of one are there for the next (e.g. `connect measure tune-current tune-speed flux-cal export`).
The engine's log goes to stdout.  An action that fails stops the run (exit code 1) unless --keep-going is given.

    ACTION         an action name, with an argument after ':' where it takes one: measure:rl,bemf  read:mcf.sys.state
    --yes          confirms what the GUI asks before (the motor turns / holds current, firmware is programmed, files are
                   overwritten): without it these actions are refused - nothing moves without --yes
    --set F=V      any field of the GUI by its name (`fields` lists them), e.g. --set cl.bw=500 --set speed.auto.base=false

`actions` lists the actions, `fields` the fields.  The settings file is read but not written (a copy is used) unless --save.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from typing import Callable, Dict, List, Optional, Tuple

from webcli_core import HERE, Engine, EngineError, Fail, Gui
from webcli_actions_a import TuningActions
from webcli_actions_b import ToolActions

EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2
SETTINGS_FILE = os.path.join(HERE, "mc_tuner_settings.json")


class Act:
    def __init__(self, name: str, fn: str, help: str, arg: str = "", motion: bool = False, firmware: bool = False,
                 needs: str = "", timeout: float = 600.0, confirm: str = ""):
        self.name, self.fn, self.help, self.arg = name, fn, help, arg
        self.motion, self.firmware, self.needs, self.timeout = motion, firmware, needs, timeout
        self.confirm = confirm or ("moves the motor / holds current" if motion else "programs firmware into the board"
                                   if firmware else "")


M, F = dict(motion=True), dict(firmware=True)
C = dict(needs="connected")
ACTIONS: List[Act] = [
    # ---- session
    Act("connect", "a_connect", "connect to the board (or the simulator with --sim); a firmware without the tuner harness: "
        "pyX2Cscope only", timeout=300),
    Act("disconnect", "a_disconnect", "close the connection (the motor goes to the safe state)", timeout=60),
    Act("status", "a_status", "state, DC-link voltage and faults (status poll of the engine)", timeout=10),
    Act("stop", "a_stop", "STOP / SAFE STATE", timeout=30),
    Act("clear-fault", "a_clear_fault", "acknowledge a fault of the firmware", **C, timeout=30),
    Act("ports", "a_ports", "the COM ports (Microchip tools marked); not connected: the port whose firmware answers (as Auto in the GUI)"),
    Act("wait", "a_wait", "pause", arg="SECONDS"),
    # ---- motor data, identification, turnkey
    Act("derived", "a_derived", "values derived from the motor data: nameplate guess, the automatic test settings"),
    Act("motor-xml", "a_motor_xml", "load a motorBench motor file (measured values + nameplate)", arg="FILE"),
    Act("measure", "a_measure", "motor identification: steps rl, bemf, friction, inertia, cogging (default: Measure all = "
        "rl,bemf,friction,inertia)", arg="[STEPS]", **M, **C, timeout=3600),
    Act("measurement", "a_measurement", "the results table of the motor identification"),
    Act("apply-measurement", "a_apply_measurement", "measured R, Ld, Lq, flux -> current-loop plant model and estimator fields"),
    Act("clear-measurement", "a_clear_measurement", "clear the measurement"),
    Act("cog-compare", "a_cog_compare", "cogging: speed ripple without / with the compensation", **M, **C, timeout=900),
    Act("cog", "a_cog", "cogging compensation on / off in the firmware", arg="on|off", **C),
    Act("turnkey", "a_turnkey", "turnkey tuning (stages measure, model, current, speed, estimator; default all); connects "
        "first, builds and loads the tuner harness with the boot loader when needed", arg="[STAGES]", motion=True,
        firmware=True, timeout=7200),
    Act("turnkey-check", "a_turnkey_check", "which firmware runs on the chip / what turnkey would do (not connected)"),
    # ---- current loop
    Act("design-current", "a_design_current", "design the current PI from R, Ld, Lq and the target bandwidth (fields only)"),
    Act("capture-current", "a_capture_current", "current step response (axis d or q, default cl.axis)", arg="[d|q]", **M, **C,
        timeout=300),
    Act("tune-current", "a_tune_current", "auto-tune the current PI (both, or the axis d / q)", arg="[both|d|q]", **M, **C,
        timeout=900),
    Act("live-current", "a_live_current", "live mode of the current loop for SECONDS (repeated captures); @KP,KI: new gains of "
        "the axis at half the time", arg="SECONDS[@KP,KI]", **M, **C, timeout=3600),
    Act("read-gains", "a_read_gains", "read the current PI gains", **C),
    Act("write-gains", "a_write_gains", "write the current PI gains of the fields", **C),
    Act("revert-gains", "a_revert_gains", "the current PI gains read at connect, written back", **C),
    # ---- speed loop
    Act("design-speed", "a_design_speed", "design the speed PI from the plant model a, the bandwidth and the ratio"),
    Act("capture-speed", "a_capture_speed", "speed step response", **M, **C, timeout=300),
    Act("tune-speed", "a_tune_speed", "auto-tune the speed PI", **M, **C, timeout=900),
    Act("live-speed", "a_live_speed", "live mode of the speed loop for SECONDS; @KP,KI: new gains at half the time",
        arg="SECONDS[@KP,KI]", **M, **C, timeout=3600),
    Act("read-speed-gains", "a_read_speed_gains", "read the speed PI gains", **C),
    Act("write-speed-gains", "a_write_speed_gains", "write the speed PI gains of the fields", **C),
    Act("revert-speed-gains", "a_revert_speed_gains", "the speed PI gains read at connect, written back", **C),
    # ---- sensorless estimator
    Act("use-rl", "a_use_rl", "estimator Rs / L0 from the current-loop plant model (fields only)"),
    Act("capture-est", "a_capture_est", "estimator diagnostics capture", **M, **C, timeout=300),
    Act("flux-cal", "a_flux_cal", "flux linkage calibration (written to the target with est.apply)", **M, **C, timeout=900),
    Act("tune-pll", "a_tune_pll", "PLL filter scan (written to the target with est.apply)", **M, **C, timeout=900),
    Act("live-est", "a_live_est", "live mode of the estimator for SECONDS; @FIELD=VALUE,...: estimator fields (rs, l0 [uH], "
        "flux [mV*s], kesdq, kvel) written at half the time", arg="SECONDS[@FIELD=VALUE,...]", **M, **C, timeout=3600),
    Act("read-est", "a_read_est", "read the estimator parameters", **C),
    Act("write-est", "a_write_est", "write the estimator parameters of the fields", **C),
    Act("revert-est", "a_revert_est", "the estimator parameters read at connect, written back", **C),
    # ---- rotor position
    Act("rotor", "a_rotor", "rotor position solution of the generated firmware", arg="est|hfi|hall|qei"),
    Act("fieldweak", "a_fieldweak", "field weakening in the generated firmware", arg="on|off"),
    Act("fw-info", "a_fw_info", "field weakening values of the motor (base / top / safe speed) and the warnings"),
    Act("modulation", "a_modulation", "modulation scheme of the generated firmware (no argument: the list)",
        arg="[svm|flattop|flatbottom|thi|flat60|schoerner]"),
    Act("speed-controller", "a_speedctl", "speed controller of the generated firmware (no argument: the selection)", arg="[pi|ai]"),
    Act("ai-train", "a_ai_train", "train the neural speed controller and compare it with the PI (simulation)", timeout=600),
    Act("shunt", "a_shunt", "current measurement of the generated firmware (two / three phase shunts, single "
        "DC-link shunt)", arg="[two|three|single]"),
    Act("hfi-suggest", "a_hfi_suggest", "HFI injection / pulse settings from the motor data"),
    Act("hfi-pulses", "a_hfi_pulses", "HFI: initial position detection only", **M, **C, timeout=300),
    Act("hfi-test", "a_hfi_test", "HFI: pulses, then closed loop from standstill", **M, **C, timeout=300),
    Act("hfi-spinup", "a_hfi_spinup", "HFI spin-up to hfi.pct % of the nominal speed (needs rotor hfi)", **M, **C, timeout=300),
    Act("hall-pins", "a_hall_pins", "Hall inputs now (turn the shaft by hand)", **C),
    Act("hall-cal", "a_hall_cal", "Hall sensors: calibrate the sector table", **M, **C, timeout=300),
    Act("hall-test", "a_hall_test", "Hall sensors: calibration (or hall.reuse), then FOC on the Hall angle", **M, **C, timeout=300),
    Act("qei-monitor", "a_qei_monitor", "encoder count / index now", **C),
    Act("qei-cal", "a_qei_cal", "encoder: calibrate zero and counting direction", **M, **C, timeout=300),
    Act("qei-test", "a_qei_test", "encoder: calibration (or qei.reuse), then FOC on the encoder angle", **M, **C, timeout=300),
    # ---- hardware, board editor
    Act("hw-list", "a_hw_list", "board files (hardware/boards + custom) and the selected one"),
    Act("hw-select", "a_hw_select", "select a board (file, or part of its file name / label)", arg="BOARD"),
    Act("hw-add", "a_hw_add", "add a custom board file", arg="FILE"),
    Act("hw-remove", "a_hw_remove", "remove a custom board file from the list (the file stays)", arg="FILE"),
    Act("hw-apply", "a_hw_apply", "rewrite mb_float.X / bootloader.X for the selected board, optionally build", arg="[build]",
        confirm="rewrites the firmware projects mb_float.X / bootloader.X", timeout=1800),
    Act("board-new", "a_board_new", "board editor: new board (the required entries of the device)", arg="[DEVICE]"),
    Act("board-load", "a_board_load", "board editor: load a board file", arg="FILE"),
    Act("board-save", "a_board_save", "board editor: save (to FILE, else the loaded file)", arg="[FILE]",
        confirm="writes the board file"),
    Act("board-set", "a_board_set", "board editor: set entries (JSON values; null removes)", arg="PATH=VALUE[;PATH=VALUE...]"),
    Act("board-text", "a_board_text", "board editor: set a number field as typed in the GUI", arg="PATH=TEXT"),
    Act("board-device", "a_board_device", "board editor: device", arg="NAME"),
    Act("board-section", "a_board_section", "board editor: an optional section on / off", arg="PATH=on|off"),
    Act("board-adc", "a_board_adc", "board editor: ADC channel of a signal", arg="BASE=CHANNEL"),
    Act("board-opamp", "a_board_opamp", "board editor: op-amp N on / off", arg="N=on|off"),
    Act("board-gpio", "a_board_gpio", "board editor: add (NAME) / remove (-ROW) a GPIO", arg="NAME|-ROW"),
    Act("board-custom-adc", "a_board_custom_adc", "board editor: add (+) / remove (-ROW) a custom ADC channel", arg="+|-ROW"),
    Act("board-clear", "a_board_clear", "board editor: clear the selections that are not possible on the device"),
    Act("board-check", "a_board_check", "board editor: errors and warnings"),
    Act("board-yaml", "a_board_yaml", "board editor: the YAML of the document (stdout or FILE)", arg="[FILE]"),
    Act("board-pins", "a_board_pins", "board editor: pin usage"),
    # ---- firmware export
    Act("export-table", "a_export_table", "the values of the generated project (export table)"),
    Act("export-set", "a_export_set", "change a value of the table by hand (in the unit shown)", arg="MACRO=VALUE"),
    Act("export-reset", "a_export_reset", "back to the identified / tuned values"),
    Act("export-motor", "a_export_motor", "motor K (2-4) of the project from a parameter set (FILE), or the copy of motor 1 (-)",
        arg="K=FILE|K=-"),
    Act("export-dir", "a_export_dir", "the folder of the generated project (Open folder)"),
    Act("export-warnings", "a_export_warnings", "plausibility warnings of the export"),
    Act("export", "a_export", "generate the project (--out, --name, --opt, --oc ...)", timeout=600),
    Act("build", "a_build", "build the generated project (XC-DSC) and check the boot loader compatibility", timeout=1800),
    Act("flash", "a_flash", "generate + build + program the project with the boot loader", **F, timeout=2400),
    # ---- boot loader
    Act("harness-build", "a_harness_build", "build the tuner harness mb_float.X when it is not built", timeout=1800),
    Act("boot-info", "a_boot_info", "the image of the boot loader tab, its check, the boot loader hex"),
    Act("boot-image", "a_boot_image", "image of the boot loader tab: FILE, harness or generated", arg="FILE|harness|generated",
        timeout=1800),
    Act("boot-update", "a_boot_update", "firmware update over the UART with the boot loader (default: the tab's image)",
        arg="[FILE|harness|generated]", **F, timeout=1800),
    Act("boot-build", "a_boot_build", "build the boot loader bootloader.X", timeout=1800),
    Act("boot-program", "a_boot_program", "first installation: boot loader + application with the programmer, MPLAB X IPE "
        "(erases the chip; default: the mb_float firmware; missing builds are made first)",
        arg="[FILE|harness|generated]", **F, timeout=2400),
    # ---- pyX2Cscope
    Act("x2c-session", "a_x2c_session", "the pyX2Cscope connection (shared / own)"),
    Act("vars", "a_vars", "firmware variables (filter: text or wildcards * ?)", arg="[FILTER]"),
    Act("read", "a_read", "read variables (connects first when needed)", arg="VAR[,VAR...]", timeout=60),
    Act("write", "a_write", "write variables (raw value, enum name or 0x / 0b)", arg="VAR=VALUE[,VAR=VALUE...]", timeout=60,
        confirm="writes into the running firmware (a write can start or change the motor, e.g. cmd.runRemote)"),
    Act("watch", "a_watch", "read the variables every x2c.interval ms for SECONDS (CSV lines)", arg="VAR[,VAR...]@SECONDS",
        timeout=3600),
    Act("scope", "a_scope", "scope capture of up to 8 channels (--trigger, --level, --edge, --pre, --factor; --csv FILE)",
        arg="VAR[,VAR...]", timeout=120),
    Act("x2c-setup-save", "a_x2c_setup_save", "save the pyX2Cscope set-up (watch list, scope channels, trigger) as JSON",
        arg="FILE"),
    Act("x2c-setup-load", "a_x2c_setup_load", "load a pyX2Cscope set-up", arg="FILE"),
    # ---- reports
    Act("results", "a_results", "measurement, gains, estimator parameters, export values as JSON (stdout or FILE)", arg="[FILE]"),
    Act("settings", "a_settings", "the settings of the session (JSON)"),
    Act("fields", "a_fields", "every field (--set NAME=VALUE) with its value", arg="[FILTER]"),
    Act("actions", "a_actions", "this list"),
]
ACT_BY_NAME = {a.name: a for a in ACTIONS}
NO_ENGINE = {"actions"}


def actions_text() -> str:
    lines = ["actions (in the order given; ACTION:ARG for an argument):"]
    for a in ACTIONS:
        flag = (" [--yes: motor]" if a.motion and not a.firmware else " [--yes: firmware]" if a.firmware
                else " [--yes]" if a.confirm else "")
        lines.append(f"  {a.name + (':' + a.arg if a.arg else ''):<44} {a.help}{flag}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mc_tuner_webcli.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=actions_text())
    ap.add_argument("actions", nargs="*", metavar="ACTION")
    g = ap.add_argument_group("connection")
    g.add_argument("--sim", action="store_true", help="simulated motor instead of the board")
    g.add_argument("--port", help="COM port (default: the settings); auto: the port whose firmware answers (the saved port, "
                                  "then every Microchip tool port such as the PKoB4 - as Auto in the GUI)")
    g.add_argument("--baud", type=int, help="X2Cscope baud rate (default 115200)")
    g.add_argument("--elf", help="ELF of the firmware (default: found by the code CRC / the settings)")
    g = ap.add_argument_group("motor data (nameplate)")
    g.add_argument("--pole-pairs", type=int)
    g.add_argument("--rated-voltage", type=float, help="DC supply of the test [V]")
    g.add_argument("--rated-current", type=float, help="rated (peak) phase current [A]")
    g.add_argument("--rated-speed", type=float, help="[rpm]")
    g.add_argument("--kv", type=float, help="[rpm/V], 0 = unknown")
    g.add_argument("--motor-xml", help="motorBench motor file to load before the actions")
    g = ap.add_argument_group("rotor position, export, boot loader")
    g.add_argument("--board", help="board file or part of its name (Hardware tab)")
    g.add_argument("--rotor", choices=["est", "estimator", "hfi", "hall", "qei"])
    g.add_argument("--fieldweak", choices=["on", "off"])
    g.add_argument("--modulation", choices=["svm", "flattop", "flatbottom", "thi", "flat60", "schoerner"])
    g.add_argument("--speed-controller", choices=["pi", "ai"])
    g.add_argument("--inertia", type=float, help="inertia for the neural speed controller [1e-6 kg*m^2] (0: as measured)")
    g.add_argument("--shunt", choices=["two", "three", "single"])
    g.add_argument("--out", help="output directory of the generated project")
    g.add_argument("--name", help="name of the generated project (folder NAME.X)")
    g.add_argument("--opt", choices=["1", "2", "3", "s"])
    g.add_argument("--oc", type=float, help="overcurrent trip of the generated project [A]")
    g.add_argument("--motors", type=int, help="motor instances in the generated project (1 ... 4)")
    g.add_argument("--image", help="application image for boot-update / boot-program")
    g.add_argument("--no-request", action="store_true", help="boot-update: the board already waits in the boot loader")
    g.add_argument("--boot-baud", type=int, help="boot loader (MDFU) baud rate")
    g = ap.add_argument_group("pyX2Cscope scope")
    g.add_argument("--trigger", help="trigger channel (one of the scope channels; default: free running)")
    g.add_argument("--level", type=float, default=0.0, help="trigger level (raw value)")
    g.add_argument("--edge", choices=["rising", "falling"], default="rising")
    g.add_argument("--pre", type=float, default=20.0, help="pre-trigger [%%]")
    g.add_argument("--factor", type=int, default=1, help="sample time factor (1 = every control cycle: 50 us for the harness, "
                                                           "the control period of a generated project)")
    g.add_argument("--normal", action="store_true", help="trigger mode normal (wait for the trigger; default auto)")
    g.add_argument("--csv", help="scope: write the capture to this CSV file")
    g = ap.add_argument_group("session")
    g.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE", help="set a field (repeatable; `fields`)")
    g.add_argument("--yes", action="store_true", help="confirm actions that move the motor, program firmware or write files")
    g.add_argument("--keep-going", action="store_true", help="continue after a failed action (exit code 1 at the end)")
    g.add_argument("--settings", help="settings file to start from (default: the GUI's mc_tuner_settings.json)")
    g.add_argument("--save", action="store_true", help="write the session's settings back to the settings file at the end")
    g.add_argument("--timeout", type=float, help="timeout of every action [s] (default: per action)")
    g.add_argument("--quiet", action="store_true", help="only the action results, not the log of the engine")
    g.add_argument("--captures", metavar="DIR", help="write every capture of the engine (step responses ...) as JSON into DIR")
    return ap


# ---------------------------------------------------------------------------------------------------------- driver
class Cli(TuningActions, ToolActions):
    def __init__(self, args):
        self.args = args
        self.gui = Gui()
        self.eng: Optional[Engine] = None
        self.connected = False
        self.monitor = ""
        self.busy = False
        self.live = False
        self.status: Optional[dict] = None
        self.status_t = 0.0
        self.log_lines: List[str] = []
        self.n_capture = 0
        self.last_capture: Dict[str, dict] = {}
        self._progress = -1
        self.settings_path = ""

    # ---------------------------------------------------------------- output
    def out(self, text: str):
        print(text, flush=True)

    def on_event(self, ev: str, data):
        if ev == "log":
            self.log_lines.append(str(data))
            if not self.args.quiet:
                self.out(str(data))
        elif ev == "status":
            self.status, self.status_t = data, time.time()
        elif ev == "connected":
            self.connected = bool(data)
            if not data:
                self.monitor = ""
        elif ev == "busy":
            self.busy = bool(data)
        elif ev == "live":
            self.live = bool(data)
        elif ev == "measurement":
            self.gui.meas = data
        elif ev == "capture":
            self.on_capture(data or {})
        elif ev in ("boot_progress",):
            pct = int(float(data or 0) * 10) * 10
            if pct != self._progress and not self.args.quiet:
                self._progress = pct
                self.out(f"          ... {pct} %")
        elif ev == "tk_stage" and not self.args.quiet:
            d = data or {}
            if d.get("status") != "running":
                self.out(f"          turnkey stage {d.get('key')}: {d.get('status')} {d.get('text') or ''}")
        elif ev == "export_step" and not self.args.quiet:
            self.out(f"          {data}")

    def on_capture(self, c: dict):
        kind = c.get("kind", "")
        self.last_capture[kind] = c
        if kind == "current" and (c.get("ident") or {}).get("ok"):       # currentLoop.svelte.js: the plant model follows
            i = c["ident"]
            cl = self.gui.v["cl"]
            if not i.get("r_fixed") and i.get("r") is not None:
                cl["r"] = round(i["r"], 4)
            if i.get("l") is not None:
                cl["ld" if c.get("axis") == "d" else "lq"] = round(i["l"] * 1e6, 2)
        if kind == "speed" and (c.get("ident") or {}).get("ok") and c.get("iq"):
            i = c["ident"]
            self.gui.v["speed"]["a"] = min(300000.0, max(100.0, round(i["a"])))
            self.gui.v["speed"]["b"] = min(300.0, round(max(i["b"], 0.0), 2))
        self.n_capture += 1
        if self.args.captures:
            os.makedirs(self.args.captures, exist_ok=True)
            path = os.path.join(self.args.captures, f"{self.n_capture:03d}_{kind or 'capture'}_{c.get('axis', '')}.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(c, fh)

    # ---------------------------------------------------------------- engine calls
    def call(self, method: str, timeout: Optional[float] = None, **params):
        try:
            return self.eng.call(method, timeout=timeout or self.args.timeout or 600.0, **params)
        except EngineError as exc:
            raise Fail(str(exc)) from None

    def need_connected(self):
        if not self.connected:
            raise Fail("not connected - run the action 'connect' first")

    def confirm(self, act: Act):
        if act.confirm and not self.args.yes:
            raise Fail(f"refused: {act.name} {act.confirm} - add --yes to confirm")

    # ---------------------------------------------------------------- session
    def start(self) -> int:
        a = self.args
        src = a.settings or SETTINGS_FILE
        if a.save:
            self.settings_path = src
        else:                                                           # a copy: the user's file stays as it is
            self.settings_path = os.path.join(tempfile.gettempdir(), f"mc_tuner_webcli_{os.getpid()}.json")
            if os.path.exists(src):
                shutil.copyfile(src, self.settings_path)
            elif os.path.exists(self.settings_path):
                os.remove(self.settings_path)
        self.eng = Engine(self.settings_path, self.on_event)
        if not self.eng.ready.wait(60):
            self.out("FAIL  the engine did not start")
            return EXIT_FAIL
        info = self.call("app.info")
        self.gui.default_elf = info.get("default_elf", "")
        self.gui.v["conn"]["elf"] = self.gui.default_elf
        self.gui.load_settings(self.call("settings.load") or {})
        x = self.call("export.info")
        if not self.gui.v["export"]["dir"]:
            self.gui.v["export"]["dir"] = x.get("dir", "")
        self.apply_options()
        if (self.gui.v["conn"]["port"] or "").lower() == "auto":
            self.find_port()
        return EXIT_OK

    def find_port(self):
        """--port auto: the port whose firmware answers (the port of the settings first, then every Microchip tool port)"""
        c = self.gui.v["conn"]
        if self.args.sim:
            c["port"] = "COM3"
            return
        try:
            with open(self.settings_path, encoding="utf-8") as fh:
                prefer = str(json.load(fh).get("port") or "")
        except (OSError, ValueError):
            prefer = ""
        r = self.call("ports.scan", timeout=120, prefer=prefer, baud=int(c["baud"]), probe=True)
        if r.get("found"):
            c["port"] = r["found"]
            self.out(f"  --port auto: {r['found']} answers ({os.path.basename(r['elf']) if r.get('elf') else 'unknown build'})")
        else:
            c["port"] = prefer or "COM3"
            busy = f" ({', '.join(r['busy'])} used by another program, e.g. the GUI)" if r.get("busy") else ""
            self.out(f"  --port auto: no firmware answers on {', '.join(p['device'] for p in r['ports'] if p['microchip']) or 'any Microchip tool port'}"
                     f"{busy} - using {c['port']}")

    def apply_options(self):
        a, v = self.args, self.gui.v
        if a.port:
            v["conn"]["port"] = a.port
        if a.baud:
            v["conn"]["baud"] = a.baud
        if a.elf:
            v["conn"]["elf"] = os.path.abspath(a.elf)
        for opt, key in (("rated_voltage", "v"), ("rated_current", "i"), ("rated_speed", "n"), ("kv", "kv")):
            if getattr(a, opt) is not None:
                v["motor"][key] = float(getattr(a, opt))
        if a.pole_pairs is not None:
            v["motor"]["pp"] = int(a.pole_pairs)
        if a.rotor:
            self.select_rotor("est" if a.rotor == "estimator" else a.rotor)
        if a.fieldweak:
            v["rotor"]["fwEn"] = a.fieldweak == "on"
        if a.modulation:
            v["rotor"]["modulation"] = a.modulation
        if a.speed_controller:
            v["aispeed"]["on"] = a.speed_controller == "ai"
        if a.inertia is not None:
            v["aispeed"]["inertia"] = a.inertia
        if a.shunt:
            v["rotor"]["isense"] = a.shunt
        for opt, key in (("out", "dir"), ("name", "name"), ("opt", "opt"), ("oc", "oc"), ("motors", "nmot")):
            if getattr(a, opt) is not None:
                v["export"][key] = os.path.abspath(a.out) if opt == "out" else getattr(a, opt)
        if a.image:
            v["boot"]["image"] = os.path.abspath(a.image)
        if a.no_request:
            v["boot"]["request"] = False
        if a.boot_baud:
            v["boot"]["baud"] = a.boot_baud

    def apply_sets(self) -> List[str]:
        errs = []
        for item in self.args.set:
            if "=" not in item:
                errs.append(f"--set {item}: FIELD=VALUE expected")
                continue
            k, val = item.split("=", 1)
            try:
                self.gui.set(k.strip(), val)
            except (KeyError, ValueError) as exc:
                errs.append(f"--set {item}: {exc}")
        return errs

    def run(self) -> int:
        a = self.args
        todo = []
        for tok in a.actions:
            name, _, arg = tok.partition(":")
            act = ACT_BY_NAME.get(name)
            if act is None:
                self.out(f"unknown action {name!r} - `actions` lists them")
                return EXIT_USAGE
            todo.append((act, arg))
        if all(act.name in NO_ENGINE for act, _ in todo):
            for act, arg in todo:
                self.a_actions(arg)
            return EXIT_OK
        rc = self.start()
        if rc:
            return rc
        try:
            errs = self.apply_sets()
            if a.board:
                errs += self.pre_board(a.board)
            if a.motor_xml:
                try:
                    self.a_motor_xml(a.motor_xml)
                except Fail as exc:
                    errs.append(f"--motor-xml: {exc}")
            if errs:
                for e in errs:
                    self.out(f"FAIL  {e}")
                return EXIT_USAGE
            failed = False
            for act, arg in todo:
                t0 = time.time()
                try:
                    if act.needs == "connected":
                        self.need_connected()
                    self.confirm(act)
                    text = getattr(self, act.fn)(arg) or ""
                    self.out(f"== {act.name}: ok{(' - ' + text) if text else ''}  ({time.time() - t0:.1f} s)")
                except Fail as exc:
                    failed = True
                    self.out(f"== {act.name}: FAILED - {exc}  ({time.time() - t0:.1f} s)")
                    if not a.keep_going:
                        break
            if a.save:
                self.call("settings.save", values=self.gui.settings())
                self.out(f"settings written: {self.settings_path}")
            return EXIT_FAIL if failed else EXIT_OK
        finally:
            self.finish()

    def finish(self):
        if self.eng is None:
            return
        try:
            if self.connected or self.monitor:
                self.eng.call("disconnect", timeout=30)
        except EngineError:
            pass
        self.eng.close()
        if not self.args.save and self.settings_path and os.path.exists(self.settings_path):
            try:
                os.remove(self.settings_path)
            except OSError:
                pass

    # ---------------------------------------------------------------- reports
    def a_actions(self, arg):
        self.out(actions_text())

    def a_fields(self, arg):
        pat = (arg or "").lower()
        rows = [(n, v) for n, v in self.gui.fields() if pat in n.lower()]
        for n, v in rows:
            self.out(f"  {n:<24} {json.dumps(v)}")
        return f"{len(rows)} fields"

    def a_settings(self, arg):
        self.out(json.dumps(self.gui.settings(), indent=1))

    def a_results(self, arg):
        rows = self.call("export.rows", ctx=self.gui.export_ctx())
        v = self.gui.v
        res = dict(measurement=self.gui.meas, current=dict(kp=v["cl"]["kp"], ki=v["cl"]["ki"], r=v["cl"]["r"], ld_uh=v["cl"]["ld"],
                                                           lq_uh=v["cl"]["lq"]),
                   speed=dict(kp=v["speed"]["kp"], ki=v["speed"]["ki"], a=v["speed"]["a"], b=v["speed"]["b"]),
                   estimator=self.gui.est_values(), export=rows.get("rows", rows), motor=self.gui.motor_params(),
                   firmware=self.gui.firmware)
        text = json.dumps(res, indent=1)
        if arg:
            with open(arg, "w", encoding="utf-8") as fh:
                fh.write(text)
            return f"written to {os.path.abspath(arg)}"
        self.out(text)
        return ""


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_parser()
    args = ap.parse_intermixed_args(argv)          # options may stand between the actions
    if not args.actions:
        ap.print_help()
        return EXIT_USAGE
    return Cli(args).run()


if __name__ == "__main__":
    sys.exit(main())
