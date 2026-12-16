"""
mc_tuner_cli.py -- command line interface of the MC tuner GUI

    python MC_tuner.py [options] ACTION [ACTION ...]        (MC_tuner.exe the same; without an action the GUI opens)

The actions run one after the other in ONE session, on the real GUI running without a window (Qt offscreen): every action is
the button / the code path of the GUI, so a measurement, a tuning, an export or a firmware update behaves exactly as in the
GUI and the results of one action are there for the next (e.g. `connect turnkey export build flash`).  The log of the GUI is
written to stdout.  An action that fails stops the run (exit code 1) unless --keep-going is given.

    ACTION        an action name, with an argument after ':' where it takes one, e.g.  measure:rl,bemf   read:mcf.sys.state
    --yes         confirms what the GUI would ask (the motor turns / holds current, firmware is programmed): without it these
                  actions are refused - nothing moves without --yes
    --set F=V     any field of the GUI by its name (`fields` lists them with value and tooltip), e.g. --set m_repeats=3

`python MC_tuner.py actions` lists the actions, `... fields` the settable fields; see README.md, section "Command line".
The settings file of the GUI is read but not written (a copy is used) unless --save is given.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from typing import Callable, Dict, List, Optional, Tuple

EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2
_FAIL_RE = re.compile(r"\bABORTED:|\bFAILED\b|\bfailed:|NOT compatible|not confirmed")


# ---------------------------------------------------------------------------------------------------------- actions
class Action:
    def __init__(self, name: str, fn: str, help: str, arg: str = "", motion: bool = False, firmware: bool = False,
                 needs: str = "", timeout: float = 600.0, quiet: float = 0.6, confirm: str = ""):
        self.name, self.fn, self.help, self.arg = name, fn, help, arg
        self.motion, self.firmware = motion, firmware   # needs --yes
        self.confirm = confirm or ("moves the motor / holds current" if motion else "programs firmware into the board" if firmware else "")
        self.needs = needs                              # "connected": a harness connection first
        self.timeout, self.quiet = timeout, quiet


ACTIONS: List[Action] = [
    # session
    Action("connect", "a_connect", "connect to the board (or the simulator with --sim); identifies the firmware by its code CRC",
           timeout=60),
    Action("disconnect", "a_disconnect", "close the connection", timeout=30),
    Action("status", "a_status", "state, DC-link voltage and faults of the connected firmware"),
    Action("stop", "a_stop", "STOP: safe state (zero current, motor off)", timeout=30, quiet=2.0),
    Action("clear-fault", "a_clear_fault", "acknowledge a fault of the firmware", needs="connected", timeout=30),
    Action("wait", "a_wait", "pause", arg="SECONDS"),
    # motor data
    Action("motor-xml", "a_motor_xml", "load a motorBench motor file (nameplate and measured values)", arg="FILE"),
    Action("measure", "a_measure", "motor parameter measurement (steps rl, bemf, friction, inertia, cogging; default the "
           "'all' button: rl,bemf,friction,inertia)", arg="[STEPS]", motion=True, needs="connected", timeout=1800),
    Action("apply-measurement", "a_apply_measurement", "copy the measured R, L, flux into the plant model and estimator fields"),
    Action("cog-compare", "a_cog_compare", "cogging comparison: table off / on at the cogging speed", motion=True,
           needs="connected", timeout=900),
    Action("cog", "a_cog", "cogging compensation on / off in the firmware", arg="on|off", needs="connected"),
    Action("turnkey", "a_turnkey", "turnkey tuning (stages measure, model, current, speed, estimator; default the ticked ones); "
           "connects and loads the harness with the boot loader first when needed", arg="[STAGES]", motion=True,
           firmware=True, timeout=7200, quiet=3.0),
    # current loop
    Action("design-current", "a_design_current", "design the current PI from R, Ld, Lq and the target bandwidth (fields only)"),
    Action("tune-current", "a_tune_current", "auto-tune the current PI (both axes, or d / q)", arg="[both|d|q]", motion=True,
           needs="connected", timeout=900),
    Action("capture-current", "a_capture_current", "step response of the selected current axis", motion=True,
           needs="connected", timeout=300),
    Action("read-gains", "a_read_gains", "read the current PI gains from the firmware", needs="connected"),
    Action("write-gains", "a_write_gains", "write the current PI gains of the fields to the firmware", needs="connected"),
    Action("revert-gains", "a_revert_gains", "back to the current PI gains read at connect", needs="connected"),
    # speed loop
    Action("design-speed", "a_design_speed", "design the speed PI (fields only)"),
    Action("tune-speed", "a_tune_speed", "auto-tune the speed PI", motion=True, needs="connected", timeout=900),
    Action("capture-speed", "a_capture_speed", "speed step response", motion=True, needs="connected", timeout=300),
    Action("read-speed-gains", "a_read_speed_gains", "read the speed PI gains", needs="connected"),
    Action("write-speed-gains", "a_write_speed_gains", "write the speed PI gains of the fields", needs="connected"),
    Action("revert-speed-gains", "a_revert_speed_gains", "back to the speed PI gains read at connect", needs="connected"),
    # estimator
    Action("use-rl", "a_use_rl", "estimator Rs / L0 from the current-loop plant model (fields only)"),
    Action("flux-cal", "a_flux_cal", "flux calibration at three speeds", motion=True, needs="connected", timeout=900),
    Action("tune-pll", "a_tune_pll", "PLL filter scan with speed steps", motion=True, needs="connected", timeout=900),
    Action("capture-est", "a_capture_est", "estimator capture", motion=True, needs="connected", timeout=300),
    Action("read-est", "a_read_est", "read the estimator parameters", needs="connected"),
    Action("write-est", "a_write_est", "write the estimator parameters of the fields", needs="connected"),
    Action("revert-est", "a_revert_est", "back to the estimator parameters read at connect", needs="connected"),
    # rotor position
    Action("rotor", "a_rotor", "rotor position solution of the generated firmware", arg="estimator|hfi|hall|qei"),
    Action("hfi-suggest", "a_hfi_suggest", "suggest the HFI settings from the motor data"),
    Action("hfi-pulses", "a_hfi_pulses", "HFI: initial position detection only", motion=True, needs="connected", timeout=300),
    Action("hfi-test", "a_hfi_test", "HFI: pulses, then closed loop from standstill", motion=True, needs="connected", timeout=300),
    Action("hfi-spinup", "a_hfi_spinup", "HFI spin-up to the selected percentage of the nominal speed", motion=True,
           needs="connected", timeout=300),
    Action("hall-cal", "a_hall_cal", "Hall sensors: calibrate the sector table", motion=True, needs="connected", timeout=300),
    Action("hall-test", "a_hall_test", "Hall sensors: calibration, then FOC on the Hall angle", motion=True, needs="connected",
           timeout=300),
    Action("qei-cal", "a_qei_cal", "encoder: calibrate zero and counting direction", motion=True, needs="connected", timeout=300),
    Action("qei-test", "a_qei_test", "encoder: calibration, then FOC on the encoder angle", motion=True, needs="connected",
           timeout=300),
    # hardware
    Action("hw-list", "a_hw_list", "board files (built-in and custom) and their check"),
    Action("hw-apply", "a_hw_apply", "rewrite mb_float.X / bootloader.X for the selected board (--board), optionally build",
           arg="[build]", timeout=1200),
    # firmware export / boot loader
    Action("export-table", "a_export_table", "the values the generated project gets (export tab table)"),
    Action("export", "a_export", "generate the production project (--out, --name, --opt, --oc, --rotor ...)", timeout=300),
    Action("build", "a_build", "build the generated project and check the boot loader compatibility", timeout=1200),
    Action("flash", "a_flash", "generate + build + program the generated project with the boot loader", firmware=True,
           timeout=1800),
    Action("boot-build", "a_boot_build", "build the boot loader bootloader.X", timeout=1200),
    Action("boot-update", "a_boot_update", "firmware update over the UART with the boot loader (image: argument, --image or "
           "the boot loader tab's)", arg="[IMAGE]", firmware=True, timeout=600),
    Action("boot-program", "a_boot_program", "first installation: boot loader + application with the PKoB4 programmer",
           arg="[IMAGE]", firmware=True, timeout=600),
    # X2Cscope
    Action("read", "a_read", "read firmware variables (connection of the session, else an own X2Cscope connection with the ELF "
           "found by the code CRC)", arg="VAR[,VAR...]", timeout=60),
    Action("write", "a_write", "write firmware variables", arg="VAR=VALUE[,VAR=VALUE...]", timeout=60,
           confirm="writes into the running firmware (a write can start or change the motor, e.g. cmd.runRemote)"),
    # reports
    Action("results", "a_results", "measurement, gains, estimator parameters and export values as JSON (stdout or FILE)",
           arg="[FILE]"),
    Action("screenshot", "a_screenshot", "picture of the GUI (optionally of a tab or a Settings window: FILE@TAB, TAB = part of its title)",
           arg="FILE[@TAB]"),
    Action("settings", "a_settings", "the settings the session uses (JSON)"),
    Action("fields", "a_fields", "every settable field (--set NAME=VALUE) with type, value and tooltip", arg="[FILTER]"),
    Action("actions", "a_actions", "this list"),
]
ACTION_BY_NAME: Dict[str, Action] = {a.name: a for a in ACTIONS}


def actions_text() -> str:
    lines = ["actions (in the order given; ACTION:ARG for an argument):"]
    for a in ACTIONS:
        flags = (" [--yes: motor]" if a.motion else " [--yes: firmware]" if a.firmware else " [--yes]" if a.confirm else "")
        name = a.name + (f":{a.arg}" if a.arg else "")
        lines.append(f"  {name:<34} {a.help}{flags}")
    return "\n".join(lines)


def is_cli(argv: List[str]) -> bool:
    """an action (or an unknown word - reported as a usage error) on the command line; the options alone open the window"""
    try:
        args, _rest = build_parser().parse_known_args(argv)
    except SystemExit:
        return True                                             # usage error: the CLI reports it
    return bool(args.actions)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="MC_tuner.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=actions_text())
    ap.add_argument("actions", nargs="*", metavar="ACTION", help="see the list below")
    g = ap.add_argument_group("connection")
    g.add_argument("--sim", action="store_true", help="simulated motor instead of the board")
    g.add_argument("--port", help="COM port of the board (default: the GUI settings)")
    g.add_argument("--elf", help="ELF of the firmware (default: found by the code CRC / the GUI settings)")
    g = ap.add_argument_group("motor data (nameplate)")
    g.add_argument("--pole-pairs", type=int)
    g.add_argument("--rated-voltage", type=float, help="DC supply of the test [V]")
    g.add_argument("--rated-current", type=float, help="rated (peak) phase current [A]")
    g.add_argument("--rated-speed", type=float, help="[rpm]")
    g.add_argument("--kv", type=float, help="[rpm/V], 0 = unknown")
    g.add_argument("--motor-xml", help="motorBench motor file to load before the actions")
    g = ap.add_argument_group("hardware, export, boot loader")
    g.add_argument("--board", help="board file or name (Hardware tab), e.g. dspic33ak512mc510")
    g.add_argument("--rotor", choices=["estimator", "hfi", "hall", "qei"], help="rotor position solution of the generated firmware")
    g.add_argument("--fieldweak", choices=["on", "off"], help="field weakening in the generated firmware (Rotor position -> Selection)")
    g.add_argument("--modulation", choices=["svm", "flattop", "flatbottom", "thi", "flat60", "schoerner"],
                   help="modulation scheme of the generated firmware (Rotor position -> Selection)")
    g.add_argument("--out", help="output directory of the generated project")
    g.add_argument("--name", help="name of the generated project (folder NAME.X)")
    g.add_argument("--opt", choices=["1", "2", "3", "s"], help="optimisation level of the generated project")
    g.add_argument("--oc", type=float, help="overcurrent trip of the generated project [A]")
    g.add_argument("--motors", type=int, help="number of motor instances in the generated project")
    g.add_argument("--image", help="application image (.hex / .bin) for boot-update / boot-program")
    g.add_argument("--no-request", action="store_true", help="boot-update: the board already runs the boot loader")
    g = ap.add_argument_group("session")
    g.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE", help="set a GUI field (repeatable; `fields` lists them)")
    g.add_argument("--yes", action="store_true", help="confirm actions that move the motor or program firmware")
    g.add_argument("--keep-going", action="store_true", help="continue after a failed action (exit code 1 at the end)")
    g.add_argument("--settings", help="settings file to start from (default: the GUI's mc_tuner_settings.json)")
    g.add_argument("--save", action="store_true", help="write the session's settings back to the settings file at the end")
    g.add_argument("--timeout", type=float, help="timeout of every action [s] (default: per action)")
    g.add_argument("--quiet", action="store_true", help="only the action results, not the log of the GUI")
    g.add_argument("--screenshot", help=argparse.SUPPRESS)
    return ap


# ---------------------------------------------------------------------------------------------------------- driver
class Cli:
    def __init__(self, args, g, app):
        self.args, self.g, self.app = args, g, app
        self.win = None
        self.log_lines: List[str] = []
        self.dialog_errors: List[str] = []
        self.unconfirmed: List[str] = []
        self.out = sys.stdout

    # ---- output
    def say(self, text: str):
        print(text, file=self.out, flush=True)

    def on_log(self, text: str):
        self.log_lines.append(text)
        if not self.args.quiet:
            self.say("  " + text)

    # ---- dialogs: never modal in the CLI
    def install_dialogs(self):
        from PyQt5 import QtWidgets
        cli = self
        MB = QtWidgets.QMessageBox

        def text_of(a):
            return " ".join(str(x) for x in a[1:3] if isinstance(x, str)).replace("\n", " ")

        def question(*a, **k):
            msg = text_of(a)
            if cli.args.yes or cli.args.sim:
                cli.on_log(f"[confirmed --yes] {msg}")
                return MB.Yes
            cli.unconfirmed.append(msg)
            cli.on_log(f"[not confirmed: add --yes] {msg}")
            return MB.No

        def warning(*a, **k):
            msg = text_of(a)
            cli.dialog_errors.append(msg)
            cli.on_log(f"[warning] {msg}")
            return MB.Ok

        def information(*a, **k):
            cli.on_log(f"[info] {text_of(a)}")
            return MB.Ok

        MB.question = staticmethod(question)
        MB.warning = staticmethod(warning)
        MB.critical = staticmethod(warning)
        MB.information = staticmethod(information)
        QtWidgets.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))
        QtWidgets.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
        QtWidgets.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")

    # ---- session
    def start(self) -> None:
        from types import SimpleNamespace
        g = self.g
        real = self.args.settings or g.SETTINGS_FILE
        self.settings_real = real
        tmp = os.path.join(tempfile.mkdtemp(prefix="mc_tuner_cli_"), "settings.json")
        if os.path.exists(real):
            shutil.copyfile(real, tmp)
        g.SETTINGS_FILE = tmp                                        # the GUI writes its settings here, not into the user's file
        self.install_dialogs()
        self.win = g.MainWindow(SimpleNamespace(sim=self.args.sim, port=self.args.port, elf=self.args.elf, screenshot=None))
        w = self.win
        w._ask_motor_data = lambda: True                             # the nameplate comes from the settings / options
        orig = w.log_view.appendPlainText

        def tee(text, _orig=orig):
            _orig(text)
            self.on_log(text)
        w.log_view.appendPlainText = tee
        self.drain(0.3)

    def drain(self, s: float):
        t0 = time.time()
        while time.time() - t0 < s:
            self.app.processEvents()
            time.sleep(0.01)

    def busy(self) -> bool:
        w = self.win
        jobs = [w.job] + [getattr(w, n, None) for n in ("_export_job", "_export_build_job", "_hw_job", "_boot_job", "_x2c_job",
                                                        "_x2c_list_job")]
        if any(j is not None and j.isRunning() for j in jobs):
            return True
        return bool(w.busy or getattr(w, "turnkey_active", False) or getattr(w, "ident_active", False))

    def wait_idle(self, timeout: float, quiet: float = 0.6) -> bool:
        t0 = time.time()
        idle_since: Optional[float] = None
        self.drain(0.15)
        while time.time() - t0 < timeout:
            self.app.processEvents()
            time.sleep(0.02)
            if self.busy():
                idle_since = None
            elif idle_since is None:
                idle_since = time.time()
            elif time.time() - idle_since >= quiet:
                return True
        return False

    def apply_options(self) -> List[str]:
        """options -> GUI fields; returns errors"""
        from PyQt5 import QtWidgets
        a, w, err = self.args, self.win, []
        if a.sim:
            w.sim_check.setChecked(True)
        if a.port:
            w.port_combo.setCurrentText(a.port)
        if a.elf:
            w.elf_edit.setText(a.elf)
        for val, widget in ((a.pole_pairs, w.pp), (a.rated_voltage, w.v_rated), (a.rated_current, w.i_rated),
                            (a.rated_speed, w.n_rated), (a.kv, w.kv)):
            if val is not None:
                widget.setValue(val)
        if a.motor_xml:
            w.do_load_motor_xml(a.motor_xml)
        if a.board:
            e = self.select_board(a.board)
            if e:
                err.append(e)
        if a.out:
            w.x_dir.setText(os.path.abspath(a.out))
        if a.name:
            w.x_name.setText(a.name)
        if a.opt:
            w.x_opt.setCurrentIndex(w.x_opt.findData(a.opt))
        if a.oc is not None:
            w.x_oc.setValue(a.oc)
        if a.motors is not None:
            w.x_nmot.setValue(a.motors)
        if a.image:
            w.b_image.setText(os.path.abspath(a.image))
        if a.no_request:
            w.b_request.setChecked(False)
        if a.rotor:
            e = self.select_rotor(a.rotor)
            if e:
                err.append(e)
        if a.fieldweak:
            w.rs_fw.setChecked(a.fieldweak == "on")
        if a.modulation:
            w.rs_mod.setCurrentIndex(w.rs_mod.findData(a.modulation))
        for item in a.set:
            if "=" not in item:
                err.append(f"--set {item}: FIELD=VALUE expected")
                continue
            k, v = item.split("=", 1)
            e = set_field(w, k.strip(), v.strip())
            if e:
                err.append(e)
        self.drain(0.2)
        return err

    def select_board(self, spec: str) -> str:
        w = self.win
        if os.path.isfile(spec):
            p = os.path.abspath(spec)
            for i in range(w.hw_combo.count()):
                if os.path.normcase(str(w.hw_combo.itemData(i))) == os.path.normcase(p):
                    w.hw_combo.setCurrentIndex(i)
                    return ""
            w.do_hw_add(p)
            return ""
        s = spec.lower()
        hits = [i for i in range(w.hw_combo.count())
                if s in w.hw_combo.itemText(i).lower() or s in os.path.basename(str(w.hw_combo.itemData(i))).lower()]
        if len(hits) != 1:
            names = [w.hw_combo.itemText(i) for i in range(w.hw_combo.count())]
            return f"--board {spec}: {'no' if not hits else 'more than one'} board matches ({'; '.join(names)})"
        w.hw_combo.setCurrentIndex(hits[0])
        return ""

    def select_rotor(self, which: str) -> str:
        w = self.win
        if which == "hfi":
            if not getattr(w, "hfi_ok", False):
                return "rotor hfi: HFI needs Ld and Lq to differ by at least 10 % (measure the motor first)"
            w.rs_hfi.setChecked(True)
            w.h_enable.setChecked(True)
        else:
            {"estimator": w.rs_est, "hall": w.rs_hall, "qei": w.rs_qei}[which].setChecked(True)
            if w.h_enable.isChecked():
                w.h_enable.setChecked(False)
        self.drain(0.1)
        return ""

    # ---- one action
    def run_action(self, token: str) -> Tuple[bool, str]:
        name, _, arg = token.partition(":")
        act = ACTION_BY_NAME[name]
        if act.confirm and not self.args.yes and not self.args.sim:
            return False, f"{name} {act.confirm}: confirm with --yes"
        if act.needs == "connected" and not self.win.connected:
            ok, msg = self.run_action("connect")
            if not ok:
                return False, f"{name}: not connected ({msg})"
        n0, d0, u0 = len(self.log_lines), len(self.dialog_errors), len(self.unconfirmed)
        res = getattr(self, act.fn)(arg)
        if isinstance(res, tuple):                                  # immediate result
            return res
        timeout = self.args.timeout or act.timeout
        if not self.wait_idle(timeout, act.quiet):
            return False, f"{name}: no end after {timeout:.0f} s (STOP requested)"
        new_log = self.log_lines[n0:]
        if len(self.unconfirmed) > u0:
            return False, f"{name}: not confirmed ({self.unconfirmed[-1][:120]}) - add --yes"
        if len(self.dialog_errors) > d0:
            return False, f"{name}: {self.dialog_errors[-1][:300]}"
        bad = [l for l in new_log if _FAIL_RE.search(l)]
        if bad:
            return False, f"{name}: {bad[-1][:300]}"
        check = getattr(self, "c_" + act.fn[2:], None)
        if check is not None:
            r = check(arg)
            if r is not None:
                return r
        return True, ""

    # ---- helpers for the action implementations
    def _status_text(self, label) -> str:
        return html_text(label.text())

    def _need_yes_or_sim(self) -> bool:
        return self.args.yes or self.args.sim

    # ================================================================== action implementations
    # Each returns None (asynchronous: run_action waits until the GUI is idle and evaluates the log) or (ok, message).
    def a_connect(self, arg):
        w = self.win
        if w.connected:
            return True, "already connected"
        w.connect_target()

    def c_connect(self, arg):
        w = self.win
        if w.connected:
            return True, html_text(w.status_label.text())
        if getattr(w, "_x2c_own", None) is not None:
            return True, "firmware without tuner harness: connected for X2Cscope only (read / write work, tuning does not)"
        return False, "connect failed"

    def a_disconnect(self, arg):
        w = self.win
        if w.connected:
            w.disconnect_target()
        elif getattr(w, "_x2c_own", None) is not None:
            w._x2c_close_own()
        else:
            return True, "not connected"

    def a_status(self, arg):
        w = self.win
        if not w.connected:
            return True, "not connected" + (" (X2Cscope-only connection)" if getattr(w, "_x2c_own", None) is not None else "")
        w.poll_status()
        self.wait_idle(10)
        self.drain(1.2)
        return True, html_text(w.status_label.text())

    def a_stop(self, arg):
        self.win.do_stop()

    def a_clear_fault(self, arg):
        self.win.do_clear_fault()

    def a_wait(self, arg):
        try:
            s = float(arg)
        except ValueError:
            return False, "wait:SECONDS"
        self.drain(s)
        return True, f"{s:g} s"

    def a_motor_xml(self, arg):
        if not arg:
            return False, "motor-xml:FILE"
        self.win.do_load_motor_xml(arg)

    def a_measure(self, arg):
        steps = tuple(s.strip() for s in arg.split(",") if s.strip()) if arg else ("rl", "bemf", "friction", "inertia")
        bad = [s for s in steps if s not in ("rl", "bemf", "friction", "inertia", "cogging")]
        if bad:
            return False, f"measure: unknown step(s) {', '.join(bad)} (rl, bemf, friction, inertia, cogging)"
        self.win.do_measure(steps)

    def c_measure(self, arg):
        return True, "\n" + table_text(self.win.m_table)

    def a_apply_measurement(self, arg):
        self.win.do_apply_measurement()
        return True, ""

    def a_cog_compare(self, arg):
        self.win.do_cog_compare()

    def a_cog(self, arg):
        if arg not in ("on", "off"):
            return False, "cog:on|off"
        b = self.win.mcogsw_btn
        b.setChecked(arg == "on")
        self.win.do_cog_switch()
        return True, f"cogging compensation {arg}"

    def a_turnkey(self, arg):
        w = self.win
        if arg:
            keys = [k.strip() for k in arg.split(",") if k.strip()]
            bad = [k for k in keys if k not in w.tk_checks]
            if bad:
                return False, f"turnkey: unknown stage(s) {', '.join(bad)} ({', '.join(w.tk_checks)})"
            for k, cb in w.tk_checks.items():
                cb.setChecked(k in keys)
        w.do_turnkey()

    def c_turnkey(self, arg):
        w = self.win
        st = getattr(w, "tk_status", {})
        failed = [k for k, v in st.items() if v not in ("done", "skipped")]
        txt = "\n" + table_text(w.tk_stage_table) + "\n" + table_text(w.tk_table)
        return (not failed), (txt if not failed else f"stages not done: {', '.join(failed)}{txt}")

    def a_design_current(self, arg):
        self.win.do_design()
        return True, ""

    def a_tune_current(self, arg):
        w = self.win
        if arg in ("d", "q"):
            w.axis_combo.setCurrentIndex(0 if arg == "d" else 1)
            w.do_autotune(False)
        elif arg in ("", "both"):
            w.do_autotune(True)
        else:
            return False, "tune-current[:both|d|q]"

    def a_capture_current(self, arg):
        self.win.do_capture()

    def a_read_gains(self, arg):
        self.win.do_read_gains()

    def a_write_gains(self, arg):
        self.win.do_write_gains()

    def a_revert_gains(self, arg):
        self.win.do_revert_gains()

    def a_design_speed(self, arg):
        self.win.do_design_speed()
        return True, ""

    def a_tune_speed(self, arg):
        self.win.do_autotune_speed()

    def a_capture_speed(self, arg):
        self.win.do_capture_speed()

    def a_read_speed_gains(self, arg):
        self.win.do_read_speed_gains()

    def a_write_speed_gains(self, arg):
        self.win.do_write_speed_gains()

    def a_revert_speed_gains(self, arg):
        self.win.do_revert_speed_gains()

    def a_use_rl(self, arg):
        self.win.do_use_rl()
        return True, ""

    def a_flux_cal(self, arg):
        self.win.do_calibrate_flux()

    def a_tune_pll(self, arg):
        self.win.do_tune_pll()

    def a_capture_est(self, arg):
        self.win.do_capture_est()

    def a_read_est(self, arg):
        self.win.do_read_est()

    def a_write_est(self, arg):
        self.win.do_write_est()

    def a_revert_est(self, arg):
        self.win.do_revert_est()

    def a_rotor(self, arg):
        if arg not in ("estimator", "hfi", "hall", "qei"):
            return False, "rotor:estimator|hfi|hall|qei"
        e = self.select_rotor(arg)
        return (not e), (e or f"rotor position solution: {arg}")

    def a_hfi_suggest(self, arg):
        self.win.do_hfi_suggest()
        return True, ""

    def _rotor_test(self, fn, *a):
        w = self.win
        if hasattr(w, "confirm_hfi"):
            w.confirm_hfi = True                                     # the question is answered by --yes
        fn(*a)

    def a_hfi_pulses(self, arg):
        self._rotor_test(self.win.do_hfi, False)

    def a_hfi_test(self, arg):
        self._rotor_test(self.win.do_hfi, True)

    def a_hfi_spinup(self, arg):
        self._rotor_test(self.win.do_hfi_spinup)

    def c_hfi_test(self, arg):
        return True, html_text(self.win.h_status.text()) + " | " + html_text(self.win.h_metrics.text())

    c_hfi_pulses = c_hfi_spinup = c_hfi_test

    def a_hall_cal(self, arg):
        self._rotor_test(self.win.do_hall, False)

    def a_hall_test(self, arg):
        self._rotor_test(self.win.do_hall, True)

    def c_hall_test(self, arg):
        w = self.win
        ok = getattr(w, "hall_table", None) is not None
        return ok, (html_text(w.hl_status.text()) + " | " + html_text(w.hl_table_lbl.text()) + " | " + html_text(w.hl_metrics.text()))

    c_hall_cal = c_hall_test

    def a_qei_cal(self, arg):
        self._rotor_test(self.win.do_qei, False)

    def a_qei_test(self, arg):
        self._rotor_test(self.win.do_qei, True)

    def c_qei_test(self, arg):
        w = self.win
        ok = getattr(w, "qei_cal", None) is not None
        return ok, html_text(w.q_status.text()) + " | " + html_text(w.q_metrics.text())

    c_qei_cal = c_qei_test

    def a_hw_list(self, arg):
        import hardware
        rows = []
        for i in range(self.win.hw_combo.count()):
            p = str(self.win.hw_combo.itemData(i))
            try:
                b = hardware.load_board(p)
                e, wn = hardware.check_board(b)
                rows.append(f"{'*' if i == self.win.hw_combo.currentIndex() else ' '} {b.name:<45} {b.device:<20} "
                            f"{'OK' if not e else 'ERROR: ' + '; '.join(e)[:80]}  {p}")
            except Exception as exc:                                 # noqa: BLE001
                rows.append(f"  {os.path.basename(p)}: {exc}")
        ok, why = hardware.firmware_matches(self.win.hw_board) if self.win.hw_board else (True, "")
        rows.append(f"firmware (mb_float.X / bootloader.X): {'built for the selected board' if ok else why}")
        return True, "\n" + "\n".join(rows)

    def a_hw_apply(self, arg):
        if arg not in ("", "build"):
            return False, "hw-apply[:build]"
        self.win.do_hw_apply(build=(arg == "build"), ask=False)

    def c_hw_apply(self, arg):
        return True, html_text(self.win.hw_status.text())

    def a_export_table(self, arg):
        w = self.win
        w._export_refresh()
        return True, "\n" + table_text(w.x_table)

    def a_export(self, arg):
        self.win.do_export()

    def c_export(self, arg):
        t = html_text(self.win.x_status.text())
        return ("project written" in t), t

    def a_build(self, arg):
        self.win.do_build_export()

    def c_build(self, arg):
        t = html_text(self.win.x_status.text())
        return ("build OK" in t and "NOT compatible" not in t), t

    def a_flash(self, arg):
        self.win.do_export_build_program()

    def c_flash(self, arg):
        t = html_text(self.win.x_status.text())
        return ("programmed and running" in t), t

    def a_boot_build(self, arg):
        self.win.do_boot_build()

    def c_boot_build(self, arg):
        t = html_text(self.win.b_prog_status.text()) or html_text(self.win.b_status.text())
        return (not re.search(r"fail", t, re.I)), t

    def a_boot_update(self, arg):
        w = self.win
        if arg:
            w.b_image.setText(os.path.abspath(arg))
        w.do_boot_update()

    def c_boot_update(self, arg):
        t = html_text(self.win.b_status.text())
        return (bool(re.search(r"verified|runs|done|finished", t, re.I)) and not re.search(r"fail", t, re.I)), t

    def a_boot_program(self, arg):
        w = self.win
        if arg:
            w.b_image.setText(os.path.abspath(arg))
        w.do_boot_program()

    def c_boot_program(self, arg):
        t = html_text(self.win.b_prog_status.text())
        return (not re.search(r"fail|not found", t, re.I)) and bool(t), t

    # ---- X2Cscope
    def _x2c_rw(self, reads: List[str], writes: List[Tuple[str, float]]) -> Tuple[bool, str]:
        w = self.win
        out = []
        if w.connected and w.backend is not None:
            be = w.backend
            if w.poll_job is not None and w.poll_job.isRunning():
                w.poll_job.wait(3000)
            for n, v in writes:
                be.write(n, v)
                out.append(f"{n} = {v:g} written")
            for n in reads:
                val = be.read(n)
                out.append(f"{n} = {val}")
            return True, "\n" + "\n".join(out)
        if self.args.sim:
            return False, "not connected (connect first)"
        # an own connection: the ELF of the running firmware by its code CRC
        import boot_update
        from pyx2cscope.x2cscope import X2CScope
        import logging
        logging.getLogger().setLevel(logging.ERROR)
        port = w.port_combo.currentText()
        if getattr(w, "_x2c_own", None) is not None:
            w._x2c_close_own()
        crc = boot_update.running_code_crc(port, w.baud_spin.value())
        if crc is None:
            return False, f"no firmware answers X2Cscope on {port}"
        elf = self.args.elf or boot_update.elf_for_code_crc(crc, w._elf_candidates())
        if not elf:
            return False, f"the firmware on the board (code CRC 0x{crc:08X}) is none of the known builds: give --elf"
        x = X2CScope(port=port, baud_rate=w.baud_spin.value(), elf_file=elf)

        def var(name):
            # the pyX2Cscope tab shows one-element arrays without '[0]' (mcf.motor.meas.vdc = mcf.motor.meas.vdc[0])
            v = x.get_variable(name)
            if v is None and not name.endswith("]"):
                v = x.get_variable(name + "[0]")
            if v is None:
                raise KeyError(f"{name} is not a variable of {os.path.basename(elf)}")
            return v
        try:
            for n, v in writes:
                var(n).set_value(v)
                out.append(f"{n} = {v:g} written")
            for n in reads:
                out.append(f"{n} = {var(n).get_value()}")
        finally:
            try:
                x.disconnect()
            except Exception:                                        # noqa: BLE001
                pass
        return True, f"(firmware {os.path.basename(elf)})\n" + "\n".join(out)

    def a_read(self, arg):
        names = [n.strip() for n in arg.split(",") if n.strip()]
        if not names:
            return False, "read:VAR[,VAR...]"
        try:
            return self._x2c_rw(names, [])
        except Exception as exc:                                     # noqa: BLE001
            return False, f"read: {type(exc).__name__}: {exc}"

    def a_write(self, arg):
        writes = []
        for item in (s.strip() for s in arg.split(",") if s.strip()):
            if "=" not in item:
                return False, "write:VAR=VALUE[,VAR=VALUE...]"
            k, v = item.split("=", 1)
            try:
                writes.append((k.strip(), float(v)))
            except ValueError:
                return False, f"write: {v!r} is not a number"
        if not writes:
            return False, "write:VAR=VALUE[,VAR=VALUE...]"
        try:
            return self._x2c_rw([], writes)
        except Exception as exc:                                     # noqa: BLE001
            return False, f"write: {type(exc).__name__}: {exc}"

    # ---- reports
    def a_results(self, arg):
        w = self.win
        m = w.meas
        meas = {k: (v if isinstance(v, (int, float)) and math.isfinite(v) else None)
                for k, v in vars(m).items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        w._export_refresh()
        macros, table = w._export_macros()
        data = dict(measurement=meas, measurement_table=table_rows(w.m_table), motor_setup=getattr(w, "motor_cfg", None) or {},
                    current_gains={ax: dict(kp=w.kp[ax].value(), ki=w.ki[ax].value()) for ax in ("d", "q")},
                    speed_gains=dict(kp=w.kp_w.value(), ki=w.ki_w.value()),
                    hall_table=getattr(w, "hall_table", None), qei_calibration=getattr(w, "qei_cal", None),
                    export=dict(macros={k: v for k, v in macros.items()}, project=w._export_project_dir()))
        txt = json.dumps(data, indent=1, default=str)
        if arg:
            with open(arg, "w", encoding="utf-8") as fh:
                fh.write(txt)
            return True, f"written: {os.path.abspath(arg)}"
        return True, "\n" + txt

    def a_screenshot(self, arg):
        if not arg:
            return False, "screenshot:FILE[@TAB]"
        fn, _, tab = arg.partition("@")
        w = self.win
        if tab:
            for title, dlg in w.settings_dialogs.items():          # Boot loader / Board editor: own windows
                if tab.lower() in title.lower():
                    w.open_settings_page(title)
                    self.drain(0.3)
                    ok = dlg.grab().save(fn)
                    dlg.close()
                    return ok, os.path.abspath(fn)
            for tw in [w.tabs] + [getattr(w, n) for n in ("rotor_tabs", "top_tabs") if hasattr(w, n)]:
                for i in range(tw.count()):
                    if tab.lower() in tw.tabText(i).lower():
                        tw.setCurrentIndex(i)
            self.drain(0.3)
        w.resize(1500, 1000)
        self.drain(0.3)
        ok = w.grab().save(fn)
        return ok, os.path.abspath(fn)

    def a_settings(self, arg):
        return True, "\n" + json.dumps(self.win._settings(), indent=1, default=str)

    def a_fields(self, arg):
        return True, "\n" + fields_text(self.win, arg)

    def a_actions(self, arg):
        return True, "\n" + actions_text()

    # ---- end of the session
    def finish(self):
        w = self.win
        if w is None:
            return
        if self.args.save:
            w._save_settings()
            shutil.copyfile(self.g.SETTINGS_FILE, self.settings_real)
            self.say(f"settings saved: {self.settings_real}")
        try:
            if w.connected:
                w.tuner.cancel = False
                w.tuner.safe_state()
                w.backend.disconnect()
            w._x2c_shutdown()
        except Exception:                                            # noqa: BLE001
            pass


# ---------------------------------------------------------------------------------------------------------- fields
def _widget_types():
    from PyQt5 import QtWidgets
    return (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox, QtWidgets.QCheckBox, QtWidgets.QRadioButton, QtWidgets.QLineEdit,
            QtWidgets.QComboBox)


def _field_value(w):
    from PyQt5 import QtWidgets
    if isinstance(w, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox)):
        return w.value()
    if isinstance(w, (QtWidgets.QCheckBox, QtWidgets.QRadioButton)):
        return w.isChecked()
    if isinstance(w, QtWidgets.QLineEdit):
        return w.text()
    if isinstance(w, QtWidgets.QComboBox):
        d = w.currentData()
        return d if d is not None else w.currentText()
    return None


def set_field(win, name: str, value: str) -> str:
    """--set NAME=VALUE: a field of the GUI by its attribute name; returns an error text or ''"""
    from PyQt5 import QtWidgets
    w = getattr(win, name, None)
    if not isinstance(w, _widget_types()):
        return f"--set {name}: no such field (the `fields` action lists them)"
    try:
        if isinstance(w, QtWidgets.QSpinBox):
            v = int(round(float(value)))
            if not (w.minimum() <= v <= w.maximum()):
                return f"--set {name}={value}: outside {w.minimum()} ... {w.maximum()}"
            w.setValue(v)
        elif isinstance(w, QtWidgets.QDoubleSpinBox):
            v = float(value)
            if not (w.minimum() - 1e-12 <= v <= w.maximum() + 1e-12):
                return f"--set {name}={value}: outside {w.minimum():g} ... {w.maximum():g}"
            w.setValue(v)
        elif isinstance(w, (QtWidgets.QCheckBox, QtWidgets.QRadioButton)):
            if value.lower() not in ("1", "0", "true", "false", "yes", "no", "on", "off"):
                return f"--set {name}={value}: 1 / 0 expected"
            w.setChecked(value.lower() in ("1", "true", "yes", "on"))
        elif isinstance(w, QtWidgets.QLineEdit):
            w.setText(value)
        elif isinstance(w, QtWidgets.QComboBox):
            k = w.findData(value)
            if k < 0:
                k = w.findText(value)
            if k < 0:
                try:
                    k = w.findData(type(w.itemData(0))(value)) if w.count() and w.itemData(0) is not None else -1
                except (TypeError, ValueError):
                    k = -1
            if k < 0:
                opts = [str(w.itemData(i) if w.itemData(i) is not None else w.itemText(i)) for i in range(w.count())]
                return f"--set {name}={value}: one of {', '.join(opts)}"
            w.setCurrentIndex(k)
    except ValueError:
        return f"--set {name}={value}: not a number"
    return ""


def fields_text(win, filt: str = "") -> str:
    rows = []
    for name in sorted(vars(win)):
        w = getattr(win, name, None)
        if not isinstance(w, _widget_types()) or name.startswith("_"):
            continue
        tip = (w.toolTip() or "").split("\n")[0]
        label = w.text() if hasattr(w, "text") and not hasattr(w, "setValue") and not hasattr(w, "currentText") else ""
        desc = html_text(tip or label)[:110]
        line = f"{name:<22} {type(w).__name__[1:]:<14} {str(_field_value(w))[:28]:<28} {desc}"
        if not filt or filt.lower() in line.lower():
            rows.append(line)
    return "\n".join(rows)


# ---------------------------------------------------------------------------------------------------------- text
def html_text(s: str) -> str:
    s = re.sub(r"<br\s*/?>", " | ", s or "")
    s = re.sub(r"</t[dh]>", "  ", s)
    s = re.sub(r"</tr>", " | ", s)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"[ \t]+", " ", s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")).strip()


def table_rows(t) -> List[List[str]]:
    rows = []
    for r in range(t.rowCount()):
        rows.append([(t.item(r, c).text() if t.item(r, c) is not None else "") for c in range(t.columnCount())])
    return rows


def table_text(t) -> str:
    hdr = [(t.horizontalHeaderItem(c).text() if t.horizontalHeaderItem(c) is not None else "") for c in range(t.columnCount())]
    rows = [hdr] + table_rows(t)
    width = [min(72, max(len(r[c]) for r in rows)) for c in range(len(hdr))]
    return "\n".join("  " + "  ".join(r[c][:72].ljust(width[c]) for c in range(len(hdr))).rstrip() for r in rows)


# ---------------------------------------------------------------------------------------------------------- main
def _attach_console():
    """the windowed exe has no console: write to the redirected stdout / stderr of the caller (MC_tuner.exe ... > out.txt, a
    pipe), else to the console it was started from (Windows)"""
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return
    try:
        import ctypes
        import msvcrt
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = ctypes.c_void_p
        streams = []
        for std, name in ((-11, "stdout"), (-12, "stderr")):
            h = k32.GetStdHandle(std)
            if h not in (None, 0, ctypes.c_void_p(-1).value):
                try:
                    fd = msvcrt.open_osfhandle(h, os.O_WRONLY)
                    streams.append((name, open(fd, "w", buffering=1, encoding="utf-8", errors="replace")))
                except OSError:
                    pass
        if streams:
            for name, f in streams:
                setattr(sys, name, f)
            if len(streams) == 1:
                sys.stderr = sys.stdout = streams[0][1]
        elif k32.AttachConsole(-1):
            sys.stdout = open("CONOUT$", "w", buffering=1, encoding="utf-8", errors="replace")
            sys.stderr = sys.stdout
    except Exception:                                                # noqa: BLE001
        pass


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _attach_console()
    args = build_parser().parse_args(argv)
    unknown = [t for t in args.actions if t.split(":", 1)[0] not in ACTION_BY_NAME]
    if unknown:
        print(f"unknown action(s): {', '.join(unknown)}\n\n{actions_text()}", file=sys.stderr)
        return EXIT_USAGE
    if [t.split(":", 1)[0] for t in args.actions] == ["actions"]:
        print(actions_text())
        return EXIT_OK
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    from PyQt5 import QtWidgets
    import MC_tuner as g
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["MC_tuner"])
    cli = Cli(args, g, app)
    t_start = time.time()
    cli.start()
    errs = cli.apply_options()
    if errs:
        for e in errs:
            print("ERROR:", e, file=sys.stderr)
        cli.finish()
        return EXIT_USAGE
    failed = 0
    try:
        for tok in args.actions:
            t0 = time.time()
            cli.say(f"== {tok}")
            try:
                ok, msg = cli.run_action(tok)
            except Exception as exc:                                 # noqa: BLE001
                ok, msg = False, f"{type(exc).__name__}: {exc}"
            cli.say(f"{'OK  ' if ok else 'FAIL'} {tok} ({time.time() - t0:.1f} s){(': ' + msg) if msg else ''}")
            if not ok:
                failed += 1
                if cli.win.connected and cli.win.tuner is not None and ACTION_BY_NAME[tok.split(':', 1)[0]].motion:
                    cli.win.do_stop()                                # never leave a failed motion action running
                    cli.wait_idle(30, 1.5)
                if not args.keep_going:
                    break
    except KeyboardInterrupt:
        cli.say("interrupted: STOP")
        if cli.win.connected:
            cli.win.do_stop()
            cli.wait_idle(30, 1.5)
        failed += 1
    finally:
        cli.finish()
    cli.say(f"{'all actions OK' if not failed else f'{failed} action(s) failed'} ({time.time() - t_start:.1f} s)")
    return EXIT_OK if not failed else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
