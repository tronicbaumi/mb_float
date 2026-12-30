"""
mc_tuner_server.py -- headless engine of the MC tuner for the Electron / Svelte GUI (webgui/).

    python mc_tuner_server.py          # started by webgui/electron/main.cjs; speaks JSON lines on stdin / stdout

The tuner objects of mc_tuner_core run here, without any GUI code (the GUI is webgui/, the command line mc_tuner_webcli.py).  Protocol, one JSON object per line:

    request   {"id": 7, "method": "capture", "params": {...}}
    reply     {"id": 7, "result": ...}            or   {"id": 7, "error": "text", "logged": true / false}
    event     {"event": "log", "data": "text"}    (log, status, busy, capture, connected, live, measurement, ...)

The methods of the tabs are in mixins, one module per group of tabs: srv_tuning (motor identification, speed loop),
srv_rotor (rotor selection, estimator, HFI), srv_sensors (Hall, QEI), srv_export, srv_x2c, srv_boot, srv_board (board
editor, hardware).  Hooks the mixins can define (all optional):

    cap_<name>(res) -> dict | None      tuner capture (on_capture): the first dict returned is sent as event "capture"
    settings_fix_<name>(values)         adjusts the values of settings.save before they are merged into the file
    x2c_attach_monitor(be, elf) -> dict connect found a known firmware without the tuner harness (pyX2Cscope only)
    x2c_close_own()                     disconnect: close that connection

Every board access runs under one lock (a job or the 1 s status poll, never both), like the Job threads of the Qt GUI.
Only one job (connect, capture, auto-tune, live ...) runs at a time; STOP works while a job runs.  When stdin closes (the
window was closed or Electron died) the motor is put into the safe state and the port released.
"""
from __future__ import annotations

import os
import sys

# The protocol owns private copies of the stdin / stdout pipes; fd 0 becomes NUL and fd 1 stderr.  Everything else that
# prints (tuners, pyx2cscope, native code) goes to stderr.  fd 0 must not stay the pipe: on Windows a native library that
# initialises later (scipy's Fortran runtime queries stdin) blocks on the handle as long as the reader thread waits in
# its synchronous ReadFile - a capture then hung until the next request arrived.
_IN = os.fdopen(os.dup(0), "r", encoding="utf-8", newline="\n")
_PROTO = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1, newline="\n")
_nul = os.open(os.devnull, os.O_RDONLY)
os.dup2(_nul, 0)
os.close(_nul)
os.dup2(2, 1)
sys.stdin = open(os.devnull)
sys.stdout = sys.stderr

import json  # noqa: E402
import queue  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
from typing import Callable, Optional  # noqa: E402

import boot_compat  # noqa: E402
import boot_image  # noqa: E402
import boot_update  # noqa: E402
import fw_export  # noqa: E402
import hardware  # noqa: E402
import mc_tuner_core as core  # noqa: E402
from mc_tuner_core import (FW, MCF_RPM_TO_RADS, TURNKEY_STAGES, AxisResult, HardwareBackend, MotorMeasurement,  # noqa: E402
                           SafetyLimits, SimBackend, State, TunerAbort, design_pi, ke_v_per_krpm, nameplate_estimate,
                           suggest_perturbation)
from qei_tuner import QeiTuner  # noqa: E402
from srv_common import (DEFAULT_ELF, HERE, SETTINGS_FILE, RpcError, ident_speeds, is_harness_elf, jsonable,  # noqa: E402,F401
                        motor_params, speed_params, tune_params)
# the tabs: one mixin per group of tabs (see webgui/README.md "Porting a tab")
from srv_board import BoardMixin  # noqa: E402
from srv_boot import BootMixin  # noqa: E402
from srv_export import ExportMixin  # noqa: E402
from srv_rotor import RotorMixin  # noqa: E402
from srv_sensors import SensorsMixin  # noqa: E402
from srv_tuning import TuningMixin  # noqa: E402
from srv_x2c import X2cMixin  # noqa: E402

VERSION = "webgui-0.2"


# turnkey: rows of the before / after table (label, key, scale, unit, digits) - as TK_ROWS of MC_tuner.py
TK_ROWS = [("Current PI d: Kp", "kp_d", 1.0, "V/A", 4), ("Current PI d: Ki", "ki_d", 1.0, "V/A/s", 1),
           ("Current PI q: Kp", "kp_q", 1.0, "V/A", 4), ("Current PI q: Ki", "ki_q", 1.0, "V/A/s", 1),
           ("Speed PI: Kp", "kp_w", 1.0, "A/(rad/s el)", 5), ("Speed PI: Ki", "ki_w", 1.0, "A/(rad/s el)/s", 4),
           ("Estimator: Rs", "est_rs", 1.0, "ohm", 4), ("Estimator: L0", "est_l0", 1e6, "uH", 1),
           ("Estimator: flux linkage", "est_flux", 1e3, "mV*s", 3),
           ("Estimator: e_dq filter pole", "est_k_esdq", 1.0, "rad/s", 0),
           ("Estimator: speed filter pole", "est_k_vel", 1.0, "rad/s", 0)]
TK_EXPECTED_S = dict(measure=180.0, model=3.0, current=40.0, speed=60.0, estimator=70.0)   # rough, for the progress bar


def turnkey_table(before: dict, after: dict, m: Optional[MotorMeasurement], pp: float) -> list:
    """[{label, before, after, unit, changed}] for the turnkey result table"""
    rows = []
    for label, key, scale, unit, dig in TK_ROWS:
        if key not in before and key not in after:
            continue
        b = f"{before[key] * scale:.{dig}f}" if key in before else "-"
        a = f"{after[key] * scale:.{dig}f}" if key in after else "-"
        changed = key in before and key in after and abs(after[key] - before[key]) > 1e-12 * max(1, abs(before[key]))
        rows.append(dict(label=label, before=b, after=a, unit=unit, changed=changed))
        if key == "est_flux":
            for k_i, name in ((0, "line-to-line peak"), (1, "line-to-line RMS")):
                b = f"{ke_v_per_krpm(before[key], pp)[k_i]:.3f}" if key in before else "-"
                a = f"{ke_v_per_krpm(after[key], pp)[k_i]:.3f}" if key in after else "-"
                rows.append(dict(label=f"Estimator: BEMF constant, {name}", before=b, after=a, unit="V/krpm", changed=changed))
    if m is not None:
        for label, val, unit, _ in m.rows():
            rows.append(dict(label=f"Measured: {label}", before="", after=val, unit=unit, changed=False))
    return rows


# ------------------------------------------------------------------------------------------------ server
class Server(TuningMixin, RotorMixin, SensorsMixin, ExportMixin, X2cMixin, BootMixin, BoardMixin):
    def __init__(self):
        self.out_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.serial_lock = threading.Lock()        # one user of the serial line: a job or the status poll
        self.limits = SafetyLimits()
        self.backend: Optional[core.Backend] = None
        self.tuner: Optional[QeiTuner] = None
        self.connected = False
        self.busy = False
        self.live_cmds: "queue.Queue" = queue.Queue()
        self.gains_at_connect: Optional[dict] = None
        self.meas = MotorMeasurement()                 # last motor measurement (identification, turnkey, motor file)
        self.motor_cfg: Optional[dict] = None          # motor setup of the measurement (for the firmware export)
        self.motor_xml = None                          # motorBench motor file loaded last (motor_xml.MotorXml; export tab)
        self.running_elf = ""                          # ELF of the firmware this GUI loaded last with the boot loader
        self.secured_board = False                     # the connected board runs behind the encrypted boot loader
        self.live_kind = ""                            # the live mode that runs: "i" current, "w" speed, "e" estimator ...
        self.harness_lock = threading.Lock()           # one build of the tuner harness at a time
        self.quit = threading.Event()
        for name in sorted(dir(self)):                 # the tab mixins set up their own state
            if name.startswith("init_") and callable(getattr(self, name)):
                getattr(self, name)()
        threading.Thread(target=self._poll_loop, daemon=True, name="status-poll").start()

    # -------------------------------------------------------------- output
    def send(self, obj: dict):
        line = json.dumps(jsonable(obj), separators=(",", ":"), allow_nan=False)
        with self.out_lock:
            _PROTO.write(line + "\n")
            _PROTO.flush()

    def emit(self, event: str, data=None):
        self.send({"event": event, "data": data})

    def log(self, text: str):
        self.emit("log", f"{time.strftime('%H:%M:%S')}  {text}")

    # -------------------------------------------------------------- jobs
    def job(self, fn: Callable[[], object], cancel_reset: bool = True):
        """runs fn() as THE job (raises RpcError when another job runs); holds the serial line meanwhile"""
        with self.state_lock:
            if self.busy:
                raise RpcError("busy - wait for the current operation or press STOP")
            self.busy = True
        self.emit("busy", True)
        try:
            with self.serial_lock:
                if cancel_reset and self.tuner is not None:
                    self.tuner.cancel = False
                return fn()
        except TunerAbort as exc:
            msg = str(exc)
            self.log(("STOPPED: " if "stopped by user" in msg else "ABORTED: ") + msg)
            raise RpcError(msg, logged=True) from None
        finally:
            with self.state_lock:
                self.busy = False
            self.emit("busy", False)
            self._poll_now()

    def _need_tuner(self) -> QeiTuner:
        if not self.connected or self.tuner is None:
            raise RpcError("not connected")
        return self.tuner

    def live_job(self, kind: str, fn: Callable[[], object]):
        """runs a live mode (fn returns when tuner.cancel is set: live.stop / stop) as the job; events live <kind> / false.
        The reply comes when the live mode has ended; a stop by the user is not an error."""
        self.live_kind = kind
        self.emit("live", kind)
        try:
            return self.job(fn)
        except RpcError as exc:
            if "stopped by user" not in str(exc):
                raise
        finally:
            self.live_kind = ""
            self.emit("live", False)

    def live_drain(self) -> Callable[[], list]:
        """a new command queue for a live mode (self.live_cmds) and the function the tuner calls to empty it"""
        cmds = self.live_cmds = queue.Queue()

        def drain():
            out = []
            while True:
                try:
                    out.append(cmds.get_nowait())
                except queue.Empty:
                    return out
        return drain

    def set_meas(self, m: MotorMeasurement):
        """the motor measurement changed (identification, turnkey, motor file): keep it and tell the GUI"""
        self.meas = m
        self.emit("measurement", self.meas_json(m))

    # -------------------------------------------------------------- status poll (every second while idle)
    def _poll_loop(self):
        while not self.quit.wait(1.0):
            self._poll_now()

    def _poll_now(self):
        if not self.connected or self.backend is None or self.busy:
            return
        if not self.serial_lock.acquire(blocking=False):
            return                                             # a job owns the line
        try:
            be = self.backend
            if be is None:
                return
            vals = (be.read(FW.STATE), be.read(FW.VDC), be.read(FW.FAULTS))
        except Exception as exc:                               # noqa: BLE001
            vals = (None,)
            print(f"status poll: {exc}", file=sys.stderr)
        finally:
            self.serial_lock.release()
        if any(v is None for v in vals):                       # no reply (board reset / powered off / port busy)
            self.emit("status", {"ok": False,
                                 "text": "no response from the board - check power and the COM port (Disconnect / Connect)"})
            return
        st, vdc, flt = int(vals[0]), float(vals[1]), int(vals[2])
        self.emit("status", {"ok": True, "state": st, "state_name": State.name(st), "vdc": vdc, "faults": flt,
                             "fault_text": core.fault_text(flt) if flt else "", "fault": st == State.FAULT})

    # -------------------------------------------------------------- captures (tuner callback, worker thread)
    def on_capture(self, res):
        for name in sorted(dir(self)):                         # the tab mixins first (cap_<name>)
            if name.startswith("cap_"):
                try:
                    ev = getattr(self, name)(res)
                except Exception:                              # noqa: BLE001
                    traceback.print_exc()
                    ev = None
                if ev is not None:
                    self.emit("capture", ev)
                    return
        if isinstance(res, AxisResult) and res.axis in ("d", "q") and res.capture is not None:
            cap, d = res.capture, res.axis == "d"
            self.emit("capture", {
                "kind": "current", "axis": res.axis, "kp": res.kp, "ki": res.ki,
                "t_ms": cap.t * 1e3,
                "setpoint": cap.data[FW.ICMD_D if d else FW.ICMD_Q],
                "measured": cap.data[FW.I_D if d else FW.I_Q],
                "voltage": cap.data[FW.V_D if d else FW.V_Q],
                "metrics": res.metrics, "predicted": res.predicted, "ident": res.ident})
            return
        ax, cap = getattr(res, "axis", ""), getattr(res, "capture", None)
        try:
            if ax == "w" and cap is not None:                  # speed step [rpm mechanical]
                conv = 1.0 / (MCF_RPM_TO_RADS * max(1, self.tuner.motor.pole_pairs if self.tuner else 1))
                self.emit("capture", {"kind": "speed", "axis": ax, "t_ms": cap.t * 1e3,
                                      "reference": cap.data[FW.OMEGA_CMD] * conv, "measured": cap.data[FW.OMEGA] * conv})
                return
            if ax in ("e", "b") and cap is not None:           # estimated back-EMF / back-EMF after the I-f drag
                self.emit("capture", {"kind": "emf", "axis": ax, "t_ms": cap.t * 1e3,
                                      "alpha": cap.data[FW.ES_A], "beta": cap.data[FW.ES_B]})
                return
        except (KeyError, AttributeError, TypeError):
            pass
        self.emit("capture", {"kind": type(res).__name__, "axis": ax})     # a result no tab shows

    # ================================================================ RPC methods (m_<name>, dots -> underscores)
    def m_app_info(self):
        return {"version": VERSION, "default_elf": DEFAULT_ELF, "here": HERE, "settings_file": SETTINGS_FILE,
                "connected": self.connected, "busy": self.busy}

    def m_ports_list(self):
        out = []
        try:
            from serial.tools import list_ports
            for p in sorted(list_ports.comports(), key=lambda p: p.device):
                out.append({"device": p.device, "description": p.description})
        except Exception:                                      # noqa: BLE001
            pass
        self.log("COM ports: " + (", ".join(p["device"] for p in out) if out else "none found"))
        return out

    MICROCHIP_VID = 0x04D8                                 # PKoB4 / MPLAB tools: the X2Cscope UART of the board

    def m_ports_scan(self, prefer: str = "", baud: int = 115200, probe: bool = False):
        """COM autoconnect of the GUI (quiet: no log line per call) -> {ports, found, elf, crc}.
        ports: as ports.list (+ microchip: a Microchip tool).  probe (not connected only): ask the preferred port, then the
        Microchip ports, for the code CRC of the running application (X2Cscope, a few ms; ~1 s for a silent port); found:
        the first port that answers ('' = none - no board, or the boot loader waits), elf: its build if it is a known one.
        busy: probed ports another program holds open.  Other ports are never probed (nothing is sent to unrelated serial
        devices)."""
        ports = []
        try:
            from serial.tools import list_ports
            for p in sorted(list_ports.comports(), key=lambda p: p.device):
                ports.append({"device": p.device, "description": p.description, "microchip": p.vid == self.MICROCHIP_VID})
        except Exception:                                      # noqa: BLE001
            pass
        out = {"ports": ports, "found": "", "elf": "", "crc": None, "busy": []}
        if not probe or self.connected or self.busy:
            return out
        names = [p["device"] for p in ports]
        order = ([prefer] if prefer in names else []) + [p["device"] for p in ports if p["microchip"] and p["device"] != prefer]
        own = getattr(getattr(getattr(self, "x2c_own", None), "backend", None), "port", "")   # held by the pyX2Cscope tab
        for dev in order:
            if dev == own or not self.serial_lock.acquire(timeout=0.5):
                continue
            try:
                crc = boot_update.running_code_crc(dev, int(baud))
            except boot_update.PortBusy:                       # another program (a second GUI, a terminal ...) has it open
                out["busy"].append(dev)
                crc = None
            except Exception:                                  # noqa: BLE001
                crc = None
            finally:
                self.serial_lock.release()
            if crc is not None:
                elf = boot_update.elf_for_code_crc(crc, self._boot_candidates())   # harness, export project, generated/*.X
                out.update(found=dev, elf=elf or "", crc=crc)
                break
        return out

    # ---------------------------------------------------------- settings (the file of the PyQt GUI, merged)
    def m_settings_load(self):
        try:
            with open(SETTINGS_FILE) as fh:
                s = json.load(fh)
        except Exception:                                      # noqa: BLE001
            return {}
        if not (isinstance(s.get("elf"), str) and os.path.exists(s["elf"])):
            s.pop("elf", None)
        return s

    def m_settings_save(self, values: dict):
        """merges `values` into the settings file: keys of the tabs that the web GUI does not have yet stay as they are"""
        try:
            with open(SETTINGS_FILE) as fh:
                s = json.load(fh)
        except Exception:                                      # noqa: BLE001
            s = {}
        values = dict(values or {})
        for name in sorted(dir(self)):                         # the tab mixins (settings_fix_<name>)
            if name.startswith("settings_fix_"):
                getattr(self, name)(values)
        for k in ("v", "i", "n", "kv", "bw", "os", "delay"):          # JavaScript sends 24 for 24.0: keep the Qt GUI's types
            if isinstance(values.get(k), (int, float)) and not isinstance(values[k], bool):
                values[k] = float(values[k])
        if isinstance(values.get("pp"), (int, float)):
            values["pp"] = int(values["pp"])
        s.update(values)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(s, fh, indent=1)
        os.replace(tmp, SETTINGS_FILE)
        return True

    # ---------------------------------------------------------- pure calculations (no board access)
    def m_derived(self, motor: dict, axis: str = "d", q_mode: str = "locked"):
        m = motor_params(motor)
        sug = suggest_perturbation(m, self.limits, axis, q_mode)
        r, l = nameplate_estimate(m)
        f_el = m.rated_speed_rpm / 60.0 * m.pole_pairs
        kp0, ki0 = design_pi(r, l, 200.0)
        text = (f"f_el at rated speed {f_el:.0f} Hz; perturbation +-{sug['amp_a']:.2f} A "
                f"({sug['amp_a'] / m.rated_current * 100:.0f} %), d bias {sug['bias_a']:.2f} A; nameplate guess "
                f"R~{r:.2f} ohm, L~{l * 1e6:.0f} uH, seed Kp {kp0:.2f}, Ki {ki0:.0f}")
        return {"amp": sug["amp_a"], "half_ms": sug["halfperiod_s"] * 1e3, "bias": sug["bias_a"], "rpm": sug["test_rpm"],
                "text": text}

    def m_design_pi(self, r: float, ld_uh: float, lq_uh: float, bw: float):
        out = {}
        for ax, l_uh in (("d", ld_uh), ("q", lq_uh)):
            kp, ki = design_pi(float(r), float(l_uh) * 1e-6, float(bw))
            out[ax] = {"kp": kp, "ki": ki}
        self.log(f"designed PI for {bw:.0f} Hz from R={r:.3f} ohm, Ld={ld_uh:.0f} uH, Lq={lq_uh:.0f} uH "
                 "(not written yet - press 'Write to target')")
        return out

    # ---------------------------------------------------------- connection
    def m_connect(self, port: str = "", baud: int = 115200, elf: str = "", sim: bool = False, motor: Optional[dict] = None):
        if self.connected:
            raise RpcError("already connected")
        if hasattr(self, "x2c_close_own"):
            self.x2c_close_own()                               # a monitor session (pyX2Cscope tab) holds the port
        elf = elf or DEFAULT_ELF
        if not sim and not self.harness_image():               # its ELF identifies a harness on the chip
            try:
                self.ensure_harness("connect identifies the firmware on the chip with it")
            except RpcError:
                if not os.path.exists(elf):
                    raise
                self.log("connecting without the harness build (the ELF of the connection exists)")
        be: core.Backend = SimBackend() if sim else HardwareBackend(port, elf, int(baud), self.limits)
        # ELFs the firmware on the chip may belong to: connection, loaded last, the export project's build (PyQt _elf_candidates)
        candidates = boot_update.known_elfs(elf, self.running_elf, *(self.export_elf_candidates()
                                                                     if hasattr(self, "export_elf_candidates") else []))
        if hasattr(self, "_boot_candidates"):          # + the export project of the settings file (before the tab sent it)
            candidates += [e for e in self._boot_candidates(elf) if e not in candidates]
        tuner = QeiTuner(be, motor_params(motor), self.limits, log=self.log)
        tuner.on_capture = self.on_capture
        self.backend, self.tuner = be, tuner
        self.log(f"connecting to {'simulator' if sim else port} ...")

        def work():
            ident = None
            self.secured_board = False
            if isinstance(be, HardwareBackend):
                board = boot_update.secured_info(be.port, be.baud)        # encrypted boot loader: X2Cscope is locked
                self.secured_board = board is not None
                if board is not None and board["locked"]:
                    raise TunerAbort("SECURED-LOCKED: the board runs the encrypted boot loader and is locked - unlock it "
                                     "with its key file first")
                # which firmware runs? its code CRC (image header in flash) selects the ELF: harness or a generated project
                crc = boot_update.running_code_crc(be.port, be.baud)
                ident = boot_update.elf_for_code_crc(crc, candidates) if crc is not None else None
                if ident:
                    be.elf = ident
                elif not os.path.exists(be.elf):
                    raise TunerAbort("ELF file not found and the firmware on the chip is none of the known builds - choose its "
                                     "ELF (boot loader settings)")
            be.connect()
            try:
                self._check_firmware(be)
            except (TunerAbort, KeyError, TypeError, ValueError):
                if ident and hasattr(self, "x2c_attach_monitor"):
                    return {"monitor": ident}                  # known build without the harness: pyX2Cscope tab only
                if ident:
                    raise TunerAbort(f"the firmware on the chip is {ident} without the tuner harness - load the harness "
                                     "with the boot loader to tune")
                raise
            ep = tuner.read_est_params() if tuner.has_est_params() else None
            return dict(gains=tuner.read_gains(), speed_gains=tuner.read_speed_gains(), est_params=ep,
                        hfi=bool(tuner.has_hfi()), hall=bool(tuner.has_hall()), qei=bool(tuner.has_qei()),
                        elf=getattr(be, "elf", ""), sim=bool(sim))

        try:
            res = self.job(work, cancel_reset=False)
        except Exception as exc:
            if not isinstance(exc, RpcError):
                traceback.print_exc()
            self.log(f"connect failed: {exc}")
            try:                                               # release the port
                be.disconnect()
            except Exception:                                  # noqa: BLE001
                pass
            self.backend = self.tuner = None
            raise RpcError(str(exc), logged=True) from None
        if "monitor" in res:                                   # the tuner tabs stay off, the pyX2Cscope tab has its own
            self.backend = self.tuner = None                   # connection (x2c_attach_monitor takes over the backend)
            self.log(f"firmware on the chip: {res['monitor']} (no tuner harness) - connected for the pyX2Cscope tab only")
            out = self.x2c_attach_monitor(be, res["monitor"]) or {}
            return dict(out, monitor=True, elf=res["monitor"], sim=False)
        if res["elf"] and os.path.normcase(res["elf"]) != os.path.normcase(elf):
            self.log(f"firmware on the chip identified: {res['elf']}")
        if res["est_params"] is None:
            self.log("note: the firmware on the chip has no run-time estimator parameters - the estimator can measure but "
                     "not write; build and flash the updated firmware to enable writing")
        self.gains_at_connect = dict(res["gains"])
        self.connected = True
        self.emit("connected", True)
        self.log("connected, gains read from the target")
        self._poll_now()
        return res

    @staticmethod
    def _check_firmware(be):
        """the firmware on the chip must be the harness build the ELF belongs to"""
        if isinstance(be, SimBackend):
            return
        mode = be.read(FW.OP_MODE)
        avg = be.read("mcf.test.avg.sampleCount")
        if int(mode) != core.OM_NORMAL or int(avg) != 256:
            raise TunerAbort("the firmware on the chip does not match this ELF (test harness missing - e.g. a generated project "
                             "runs). Load mb_float.X with the boot loader first (Boot loader -> Harness build -> Update firmware).")

    def m_disconnect(self):
        if hasattr(self, "x2c_close_own"):
            self.x2c_close_own()                               # the pyX2Cscope tab's own connection (no harness)
        tuner, be = self.tuner, self.backend
        if tuner is not None:
            tuner.cancel = True                                # ends a live mode
        self.connected = False
        with self.serial_lock:                                 # waits for a running job / poll
            try:
                if tuner is not None:
                    tuner.cancel = False
                    tuner.safe_state()
            finally:
                if be is not None:
                    be.disconnect()
        self.backend = self.tuner = None
        self.emit("connected", False)
        self.log("disconnected")
        return True

    # ---------------------------------------------------------- safety
    def m_stop(self):
        t = self.tuner
        if t is None:
            return False
        t.cancel = True
        self.log("STOP requested - applying the safe state")
        if self.busy:
            time.sleep(1.5)
        with self.serial_lock:                                 # the job sees cancel and returns to the safe state itself
            t.cancel = False
            t.safe_state()
        self.log("safe state applied")
        self._poll_now()
        return True

    def m_clear_fault(self):
        be = self._need_tuner().be

        def work():
            be.write(FW.CLEAR, 1)
            time.sleep(0.6)
        self.job(work)
        self.log("fault clear requested")
        return True

    # ---------------------------------------------------------- current loop (Id / Iq)
    def m_gains_read(self):
        t = self._need_tuner()
        return self.job(t.read_gains)

    def m_gains_write(self, gains: dict):
        """gains = {"d": [kp, ki], "q": [kp, ki]}"""
        t = self._need_tuner()

        def work():
            for ax in ("d", "q"):
                if ax in gains:
                    t.write_gains(ax, float(gains[ax][0]), float(gains[ax][1]))
            return t.read_gains()
        g = self.job(work)
        self.log("gains written: " + ", ".join(f"I{ax}: Kp={g['kp_' + ax]:.4f} Ki={g['ki_' + ax]:.1f}" for ax in ("d", "q")))
        return g

    def m_gains_at_connect(self):
        return self.gains_at_connect

    def m_capture(self, axis: str, tp: dict, motor: dict):
        t = self._need_tuner()
        t.motor = motor_params(motor)
        p = tune_params(tp)
        self.log(f"capturing I{axis} step response ...")
        self.job(lambda: t.capture_step(axis, p))
        self.log("capture done")
        return True

    def m_autotune(self, axes: list, tp: dict, motor: dict):
        t = self._need_tuner()
        t.motor = motor_params(motor)
        p = tune_params(tp)
        self.log(f"auto-tune {' + '.join('I' + a for a in axes)} at {p.bandwidth_hz:.0f} Hz target bandwidth ...")

        def work():
            results = t.autotune(list(axes), p)
            return results, t.read_gains()
        results, g = self.job(work)
        self.log("auto-tune finished: " + ", ".join(f"I{a}: Kp={r.kp:.4f} V/A Ki={r.ki:.1f} V/A/s" for a, r in results.items()))
        return {"gains": g}

    def m_live_start(self, axis: str, tp: dict, motor: dict):
        """runs until live.stop / stop; the reply comes when the live mode has ended"""
        t = self._need_tuner()
        t.motor = motor_params(motor)
        p = tune_params(tp)
        drain = self.live_drain()
        self.log(f"live mode on I{axis}: edit Kp/Ki and watch the response. Press the button again to stop.")
        self.live_job("i", lambda: t.live(axis, p, drain))
        self.log("live mode ended")
        return True

    def m_live_gains(self, axis: str, kp: float, ki: float):
        self.live_cmds.put(("gains", axis, float(kp), float(ki)))
        return True

    # ---------------------------------------------------------- the tuner harness build (mb_float.X)
    @staticmethod
    def harness_image() -> str:
        """the newest image (hex / bin) of the harness build with its ELF next to it, '' when it is not built"""
        img = boot_update.default_application_image()
        if img and os.path.exists(img) and os.path.exists(os.path.splitext(img)[0] + ".elf"):
            return img
        return ""

    def ensure_harness(self, why: str = "") -> str:
        """the image of the tuner harness mb_float.X; when it is not built, builds it first (XC-DSC, a minute or two; no
        board access).  Raises RpcError (logged) when the build fails."""
        img = self.harness_image()
        if img:
            return img
        with self.harness_lock:                                # a second caller waits for the first build
            img = self.harness_image()
            if img:
                return img
            self.log(f"the tuner harness mb_float.X is not built{' (' + why + ')' if why else ''} - building it now "
                     "(XC-DSC, a minute or two) ...")
            self.emit("harness_build", True)
            t0 = time.time()
            try:
                good, out = fw_export.build_project(hardware.MB_FLOAT, log=lambda t: print(t, file=sys.stderr))
            except Exception as exc:                           # noqa: BLE001
                good, out = False, f"{type(exc).__name__}: {exc}"
            finally:
                self.emit("harness_build", False)
            img = self.harness_image()
            if not good or not img:
                errs = [ln.strip() for ln in out.splitlines() if "error" in ln.lower()][:6] or [out.strip()[-400:]]
                self.log("tuner harness build FAILED: " + " | ".join(errs))
                raise RpcError("the tuner harness mb_float.X could not be built: " + " | ".join(errs), logged=True)
            mem = [ln.strip() for ln in out.splitlines() if "Total" in ln and "memory used" in ln]
            self.log(f"tuner harness built in {time.time() - t0:.0f} s: {img}" + (f" ({'; '.join(mem)})" if mem else ""))
            return img

    def m_harness_ensure(self):
        """-> {image, built}: the harness image, built first when it is missing"""
        had = bool(self.harness_image())
        img = self.ensure_harness()
        return {"image": img, "built": not had}

    # ---------------------------------------------------------- turnkey (one click)
    def m_turnkey_info(self):
        return {"stages": [{"key": k, "label": lbl, "expected_s": TK_EXPECTED_S[k]} for k, lbl in TURNKEY_STAGES]}

    def _turnkey_refuse_secured(self):
        """reading the boot loader region of a secured board (IRT) would trap, and turnkey knows plain firmware only"""
        raise RpcError("turnkey is not available with the encrypted boot loader: commission the motor with the plain boot "
                       "loader, then install the encrypted one (Boot loader tab)")

    def m_turnkey_check(self, port: str, baud: int = 115200, elf: str = ""):
        """before a turnkey run: is the boot loader on the chip, and which firmware runs?
        -> {"action": "connect"} | {"action": "program", "match"} (the boot loader is missing: turnkey.program_bootloader)
        | {"action": "load", "what", "image", "request"} | {"action": "error", "errors"}"""
        if self.connected and self.secured_board:
            self._turnkey_refuse_secured()
        if self.connected:                                     # read the boot loader over the open connection
            if not isinstance(self.backend, HardwareBackend):
                return {"action": "connect"}
            boot_hex = self._turnkey_boot_hex()
            be = self.backend
            match = self.job(lambda: boot_update.bootloader_match(be.x2c.lnet, boot_hex), cancel_reset=False)
            return self._turnkey_no_bootloader(match) or {"action": "connect"}
        if hasattr(self, "x2c_close_own"):
            self.x2c_close_own()                               # a generated project connected for the pyX2Cscope tab
        try:                                                   # a secured board must not get near bootloader_match
            secured = bool(port) and boot_update.secured_info(port, int(baud)) is not None
        except boot_update.PortBusy:
            secured = False                                    # reported below
        if secured:
            self._turnkey_refuse_secured()
        try:                                                   # the turnkey run needs the harness: build it when missing
            self.ensure_harness("the turnkey tuning needs it")
        except RpcError as exc:
            self.log("turnkey: not started - the harness can not be loaded with the boot loader")
            return {"action": "error", "errors": [str(exc)]}
        candidates = self._turnkey_candidates(elf)
        boot_hex = self._turnkey_boot_hex()
        self.log("turnkey: checking the boot loader and the firmware on the chip ...")
        try:                                                   # any firmware that answers X2Cscope, known or not
            match = self.job(lambda: boot_update.bootloader_match_on_port(port, boot_hex, int(baud)))
        except boot_update.PortBusy as exc:
            raise RpcError(f"port {port} is busy: {exc}") from None
        missing = self._turnkey_no_bootloader(match)
        if missing:
            return missing

        def work():
            crc = boot_update.running_code_crc(port, int(baud))
            return crc, (boot_update.elf_for_code_crc(crc, candidates) if crc is not None else None)
        try:
            crc, ident = self.job(work)
        except boot_update.PortBusy as exc:
            raise RpcError(f"port {port} is busy: {exc}") from None
        if ident and is_harness_elf(ident):
            self.log("turnkey: tuner harness on the chip - connecting ...")
            return {"action": "connect"}
        if crc is not None and not ident:                      # none of the known builds: no boot request to unknown addresses
            self.log(f"turnkey: unknown firmware (code CRC 0x{crc:08X}) - connecting with the ELF of the connection ...")
            return {"action": "connect"}
        image, errs = self._turnkey_harness()
        if not errs:
            try:
                boot_image.load_image(image)
            except Exception as exc:                           # noqa: BLE001
                errs = [str(exc)]
        if errs:
            self.log("turnkey: not started - the harness can not be loaded with the boot loader")
            return {"action": "error", "errors": errs}
        what = ("no application (the boot loader waits for an image)" if crc is None
                else os.path.splitext(os.path.basename(ident))[0])
        return {"action": "load", "what": what, "image": image, "request": crc is not None}

    def _turnkey_candidates(self, elf: str = "") -> list:
        """ELFs the firmware on the chip may belong to - the same as connect and the Boot loader tab: the ELF of the
        connection, the build loaded last, the export project (the tab's, else the settings file's), the harness and
        generated/*.X"""
        out = boot_update.known_elfs(elf or DEFAULT_ELF, self.running_elf,
                                     *(self.export_elf_candidates() if hasattr(self, "export_elf_candidates") else []))
        if hasattr(self, "_boot_candidates"):
            out += [e for e in self._boot_candidates(elf or DEFAULT_ELF) if e not in out]
        return out

    def _turnkey_harness(self):
        """(harness image, errors against the boot loader).  A build that does not fit (made without the post build step,
        outdated) is rebuilt once."""
        def state():
            img = self.harness_image()
            return img, (boot_compat.check_project(hardware.MB_FLOAT)[0] if img else ["the harness mb_float.X is not built"])

        image, errs = state()
        if errs and all(e.startswith("build:") for e in errs):
            self.log("turnkey: the harness build does not fit the boot loader (" + "; ".join(errs) + ") - building it again ...")
            good, out = self.job(lambda: fw_export.build_project(hardware.MB_FLOAT, log=lambda t: print(t, file=sys.stderr)))
            if not good:
                return image, errs + [ln.strip() for ln in out.splitlines() if "error" in ln.lower()][:4]
            image, errs = state()
        return image, errs

    def _turnkey_boot_hex(self) -> str:
        """the boot loader build, the reference for the check and for programming; built when it is missing"""
        path = boot_update.bootloader_hex()
        if not os.path.exists(path):
            self.log("turnkey: the boot loader bootloader.X is not built - building it ...")
            good, out = boot_update.build_bootloader(self.log)
            path = boot_update.bootloader_hex()
            if not good or not os.path.exists(path):
                errs = [ln.strip() for ln in out.splitlines() if "error" in ln.lower()][:4] or [out.strip()[-300:]]
                raise RpcError("the boot loader bootloader.X could not be built: " + " | ".join(errs))
        return path

    def _turnkey_no_bootloader(self, match: Optional[float]) -> Optional[dict]:
        if match is None or match >= boot_update.BOOT_MATCH:   # None: nothing answers, the chip cannot be read
            return None
        self.log(f"turnkey: the boot loader is not on the chip ({match * 100:.0f} % of it matches)")
        return {"action": "program", "match": round(match, 3)}

    def m_turnkey_program_bootloader(self, port: str, programmer: str = "", baud: int = 115200):
        """erases the chip and programs boot loader + tuner harness with the programmer, then waits for the harness to
        answer on `port` -> True when it does"""
        if self.connected:
            raise RpcError("disconnect first")
        if hasattr(self, "x2c_close_own"):
            self.x2c_close_own()
        if not boot_update.list_programmers():
            raise RpcError("the boot loader has to be programmed, and no Microchip programmer is connected (on the MCLV "
                           "board: the USB connector of the on-board PKoB4)")
        _image, errs = self._turnkey_harness()                 # before the chip is erased
        if errs:
            raise RpcError("the tuner harness can not be used with the boot loader: " + "; ".join(errs))
        self.log("turnkey: programming boot loader + tuner harness (this erases the chip) ...")
        res = self.job(lambda: self.m_boot_program(image="", programmer=programmer))
        if not res["ok"]:
            raise RpcError("programming the boot loader failed: " + " | ".join(res["lines"]))
        img = boot_image.load_image(res["image"])[0]
        ok = self.job(lambda: boot_update.verify_running(port, img, int(baud), wait_s=8.0))
        stem = os.path.splitext(res["image"])[0]
        self.running_elf = stem + ".elf" if os.path.exists(stem + ".elf") else ""
        self.log("turnkey: boot loader and tuner harness programmed" + (", the harness answers" if ok else
                 " - but the harness does not answer on " + port))
        return bool(ok)

    def m_turnkey_load_harness(self, port: str, image: str, request: bool, baud: int = 115200):
        """loads the harness image with the boot loader (MDFU), then checks that it runs; returns that check"""
        if self.connected:
            raise RpcError("disconnect first")
        img = boot_image.load_image(image)[0]
        candidates = self._turnkey_candidates("")
        self.log("turnkey: loading the tuner harness with the boot loader ...")

        def work():
            return boot_update.program_application(port, img, candidates, request=bool(request), xbaud=int(baud),
                                                   progress=lambda f: self.emit("boot_progress", f), log=self.log)
        try:
            ok = self.job(work)
        except Exception as exc:                               # BootError, PortBusy ...
            if isinstance(exc, RpcError):
                raise
            self.log(f"firmware update FAILED: {exc}")
            raise RpcError(str(exc), logged=True) from None
        stem = os.path.splitext(image)[0]
        self.running_elf = stem + ".elf" if os.path.exists(stem + ".elf") else ""
        self.log("firmware update finished" + (", new firmware verified" if ok else ""))
        return bool(ok)

    def m_turnkey(self, stages: list, tp: dict, sp: dict, motor: dict, repeats: int = 3, speeds: str = "auto",
                  est_base_rpm: Optional[float] = None):
        """the turnkey run; events tk_stage {key, status, dt, text}; result: table, gains, measurement summary"""
        t = self._need_tuner()
        rpms = ident_speeds(speeds)
        stages = [k for k, _ in TURNKEY_STAGES if k in set(stages)]
        if not stages:
            raise RpcError("turnkey: no stage selected")
        t.motor = motor_params(motor)
        p, s = tune_params(tp), speed_params(sp)
        p.q_mode = "locked"
        es = speed_params(sp)
        if est_base_rpm:
            es.base_rpm = float(est_base_rpm)
        prior = MotorMeasurement(pole_pairs=t.motor.pole_pairs) if "measure" in stages else self.meas
        self.log(f"TURNKEY: {len(stages)} stages, roughly {sum(TK_EXPECTED_S[k] for k in stages) / 60:.0f} min "
                 "- the motor will be held and will spin ...")
        t0 = time.time()

        def partial(m):
            self.set_meas(m)
        res = self.job(lambda: t.turnkey(p, s, es, int(repeats), rpms, stages,
                                         on_stage=lambda k, st, dt, txt: self.emit("tk_stage", dict(key=k, status=st, dt=dt, text=txt)),
                                         on_partial=partial, prior=prior))
        m = res.measurement
        self.set_meas(m)
        if "measure" in stages and m.config:
            self.motor_cfg = dict(m.config)
        self.log(f"TURNKEY finished in {(time.time() - t0) / 60:.1f} min - values are in the controller RAM; "
                 "use 'Write results into the firmware source...' (Parameters / firmware export) to keep them after a reset")
        return {"after": res.after, "before": res.before,
                "table": turnkey_table(res.before, res.after, m if "measure" in stages else None, t.motor.pole_pairs),
                "measured": {"r": m.r_phase, "ld": m.ld, "lq": m.lq, "flux": m.flux_e} if "measure" in stages else None}

    def m_turnkey_read_back(self):
        """after a failed / stopped run: the restored values, so the GUI shows what the target has"""
        t = self._need_tuner()
        s = self.job(t.snapshot_params)
        self.log("turnkey: values read back from the target (restored to the state before the run)")
        return s

    def m_live_stop(self):
        if self.tuner is not None:
            self.tuner.cancel = True
        return True

    # ---------------------------------------------------------- shutdown
    def m_shutdown(self):
        self.shutdown()
        return True

    def shutdown(self):
        if self.quit.is_set():
            return
        self.quit.set()
        if self.tuner is not None:
            self.tuner.cancel = True
        try:
            if self.tuner is not None and self.backend is not None:
                with self.serial_lock:
                    self.tuner.cancel = False
                    self.tuner.safe_state()
                    self.backend.disconnect()
        except Exception:                                      # noqa: BLE001
            traceback.print_exc()
        self.backend = self.tuner = None
        self.connected = False

    # ---------------------------------------------------------- dispatch
    def handle(self, msg: dict):
        rid = msg.get("id")
        name = "m_" + str(msg.get("method", "")).replace(".", "_")
        fn = getattr(self, name, None)
        try:
            if fn is None:
                raise RpcError(f"unknown method {msg.get('method')!r}")
            params = msg.get("params") or {}
            result = fn(**params) if isinstance(params, dict) else fn(*params)
            if rid is not None:
                self.send({"id": rid, "result": result})
        except Exception as exc:                               # noqa: BLE001
            if not isinstance(exc, (RpcError, TunerAbort)):
                traceback.print_exc()
            text = str(exc) if isinstance(exc, (RpcError, TunerAbort)) else f"{type(exc).__name__}: {exc}"
            if rid is not None:
                self.send({"id": rid, "error": text, "logged": bool(getattr(exc, "logged", False))})

    def serve(self, stream=None):
        stream = stream or _IN
        try:
            import scipy.optimize  # noqa: F401  (the tuners import it lazily; load it once before the first capture)
        except ImportError:
            pass
        self.emit("ready", {"version": VERSION})
        for line in stream:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                print(f"bad request: {line[:200]}", file=sys.stderr)
                continue
            if msg.get("method") == "shutdown":
                self.handle(msg)                               # here, not in a daemon thread: the safe state must finish
                break
            # every request in its own thread: STOP and live.gains must get through while a job runs
            threading.Thread(target=self.handle, args=(msg,), daemon=True).start()
        self.shutdown()                                        # stdin closed: the window is gone - leave the motor safe


def main():
    Server().serve()


if __name__ == "__main__":
    main()
