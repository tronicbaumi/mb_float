"""
mc_tuner_server.py -- headless engine of the MC tuner for the Electron / Svelte GUI (webgui/).

    python mc_tuner_server.py          # started by webgui/electron/main.cjs; speaks JSON lines on stdin / stdout

The same tuner objects as the PyQt GUI (MC_tuner.py) run here, without any GUI code.  Protocol, one JSON object per line:

    request   {"id": 7, "method": "capture", "params": {...}}
    reply     {"id": 7, "result": ...}            or   {"id": 7, "error": "text", "logged": true / false}
    event     {"event": "log", "data": "text"}    (log, status, busy, capture, connected)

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

import dataclasses  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import queue  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
from typing import Callable, Optional  # noqa: E402

import numpy as np  # noqa: E402

import boot_update  # noqa: E402
import fw_source  # noqa: E402
import mc_tuner_core as core  # noqa: E402
from mc_tuner_core import (FW, AxisResult, HardwareBackend, MotorParams, SafetyLimits, SimBackend, State,  # noqa: E402
                           TuneParams, TunerAbort, design_pi, nameplate_estimate, suggest_perturbation)
from qei_tuner import QeiTuner  # noqa: E402

HERE = fw_source.HERE
DEFAULT_ELF = os.path.normpath(os.path.join(HERE, "..", "mb_float.X", "out", "mb_float", "mb_float.elf"))
SETTINGS_FILE = os.path.join(HERE, "mc_tuner_settings.json")       # shared with the PyQt GUI
VERSION = "webgui-0.1"


class RpcError(Exception):
    """Error returned to the GUI as plain text (no traceback); logged=True: the engine has written it to the log already"""

    def __init__(self, text: str, logged: bool = False):
        super().__init__(text)
        self.logged = logged


# ------------------------------------------------------------------------------------------------ JSON conversion
def jsonable(o):
    """numpy / dataclasses -> plain JSON; NaN and inf become null (JSON has no NaN)."""
    if o is None or isinstance(o, (bool, str, int)):
        return o
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, np.ndarray):
        a = np.asarray(o, dtype=float)
        if np.all(np.isfinite(a)):
            return a.tolist()
        return [v if math.isfinite(v) else None for v in a.tolist()]
    if isinstance(o, np.generic):
        return jsonable(o.item())
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if dataclasses.is_dataclass(o):
        return {f.name: jsonable(getattr(o, f.name)) for f in dataclasses.fields(o)}
    return str(o)


def _fields(cls, d: Optional[dict]) -> dict:
    """the keys of `d` that are fields of the dataclass `cls` (the GUI may send more)"""
    names = {f.name for f in dataclasses.fields(cls)}
    return {k: v for k, v in (d or {}).items() if k in names}


def motor_params(d: Optional[dict]) -> MotorParams:
    m = MotorParams(**_fields(MotorParams, d))
    m.pole_pairs = int(m.pole_pairs)
    return m


def tune_params(d: Optional[dict]) -> TuneParams:
    return TuneParams(**_fields(TuneParams, d))


# ------------------------------------------------------------------------------------------------ server
class Server:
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
        self.quit = threading.Event()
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
        if isinstance(res, AxisResult) and res.axis in ("d", "q") and res.capture is not None:
            cap, d = res.capture, res.axis == "d"
            self.emit("capture", {
                "kind": "current", "axis": res.axis, "kp": res.kp, "ki": res.ki,
                "t_ms": cap.t * 1e3,
                "setpoint": cap.data[FW.ICMD_D if d else FW.ICMD_Q],
                "measured": cap.data[FW.I_D if d else FW.I_Q],
                "voltage": cap.data[FW.V_D if d else FW.V_Q],
                "metrics": res.metrics, "predicted": res.predicted, "ident": res.ident})
        else:                                                  # results of tabs that are not ported yet
            self.emit("capture", {"kind": type(res).__name__, "axis": getattr(res, "axis", "")})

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
        elf = elf or DEFAULT_ELF
        be: core.Backend = SimBackend() if sim else HardwareBackend(port, elf, int(baud), self.limits)
        candidates = boot_update.known_elfs(elf)
        tuner = QeiTuner(be, motor_params(motor), self.limits, log=self.log)
        tuner.on_capture = self.on_capture
        self.backend, self.tuner = be, tuner
        self.log(f"connecting to {'simulator' if sim else port} ...")

        def work():
            ident = None
            if isinstance(be, HardwareBackend):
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
                if ident:
                    raise TunerAbort(f"the firmware on the chip is {ident} without the tuner harness - its pyX2Cscope view is "
                                     "not in the web GUI yet (use MC_tuner.py), or load the harness with the boot loader")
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
        cmds = self.live_cmds = queue.Queue()

        def drain():
            out = []
            while True:
                try:
                    out.append(cmds.get_nowait())
                except queue.Empty:
                    return out
        self.log(f"live mode on I{axis}: edit Kp/Ki and watch the response. Press the button again to stop.")
        self.emit("live", True)
        try:
            self.job(lambda: t.live(axis, p, drain))
        except RpcError as exc:
            if "stopped by user" not in str(exc):
                raise
        finally:
            self.emit("live", False)
        self.log("live mode ended")
        return True

    def m_live_gains(self, axis: str, kp: float, ki: float):
        self.live_cmds.put(("gains", axis, float(kp), float(ki)))
        return True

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
