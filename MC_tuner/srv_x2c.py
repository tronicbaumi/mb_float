"""
srv_x2c.py -- engine methods of the tab pyX2Cscope
(mixin of mc_tuner_server.Server; PyQt GUI: x2c_tab.py, the Qt-free part of it: x2c_session.py).

The GUI keeps the state of the tab (watch rows, scope channels, the capture state machine) and calls x2c.tick about every
50 ms when it has something to do: one short batch of transfers (describe / write / read rows, arm / poll the scope) under
the serial lock.  So the line stays fair: the 1 s status poll and the tuner jobs wait for one batch at most, and a tick is
refused while a job runs (the GUI pauses then, like _x2c_wait / _x2c_jobs_busy of the PyQt tab).

Connection: with the tuner harness (or the simulator) the tab shares the tuner connection (self.backend); a known firmware
without the harness (a generated project) is connected for this tab only (x2c_attach_monitor, own session).
"""
from __future__ import annotations

import csv
import json
import math
import os
import tempfile
import threading
import time
from typing import Optional

import numpy as np

import mc_tuner_core as core
from srv_common import RpcError
from x2c_session import MAX_CHANNELS, SimSession, X2cSession, elf_var_lists

TICK_LOCK_S = 2.0                     # a tick waits this long for the serial line, then it is skipped


def _val(v):
    """a read value for JSON: {"v": number / list / None}, NaN / inf as text (JSON has none: null would read 'no reply')"""
    if isinstance(v, (bool, np.bool_)):
        return {"v": int(v)}
    if isinstance(v, (float, np.floating)) and not math.isfinite(float(v)):
        return {"nf": str(float(v))}
    if isinstance(v, np.ndarray):
        v = v.tolist()
    return {"v": v}


class X2cMixin:
    def init_x2c(self):
        self.x2c_own: Optional[X2cSession] = None       # firmware without the tuner harness: this tab's own connection
        self._x2c_shared = None                         # session on the tuner's backend
        self._x2c_shared_be = None
        self._x2c_sess_lock = threading.Lock()

    # ------------------------------------------------------------------------------------------- hooks of mc_tuner_server
    def x2c_attach_monitor(self, be, elf: str) -> dict:
        """connect found a firmware without the tuner's test harness (e.g. a generated project) and loaded its ELF:
        the connection serves the pyX2Cscope tab only (the tuner tabs stay disabled)"""
        self.x2c_own = X2cSession(be.x2c, elf, be, own=True)
        name = os.path.splitext(os.path.basename(elf))[0]
        self.log(f"connected to {name} ({elf}): firmware without the tuner's test harness - the tuning tabs are off, "
                 "use the pyX2Cscope tab")
        return {"port": getattr(be, "port", "")}

    def x2c_close_own(self) -> bool:
        """closes the connection to a firmware without tuner harness (Disconnect, or the port is needed elsewhere);
        True when one was open"""
        sess = self.x2c_own
        if sess is None:
            return False
        with self.serial_lock:                          # the current transfer of this tab finishes first
            self.x2c_own = None
            try:
                sess.close()
            except Exception:                           # noqa: BLE001
                pass
        self.log(f"disconnected ({os.path.basename(sess.elf)})")
        return True

    def settings_fix_x2c(self, values: dict):
        """key x2c of the settings file: JavaScript sends 1 for 1.0 - keep the types of the PyQt GUI"""
        cfg = values.get("x2c")
        if not isinstance(cfg, dict):
            return

        def num(d, keys, typ):
            for k in keys:
                if isinstance(d.get(k), (int, float)) and not isinstance(d[k], bool):
                    d[k] = typ(d[k])
        num(cfg, ("level", "ts_us", "trend_s"), float)
        num(cfg, ("mode", "edge", "pre", "factor", "interval"), int)
        for w in cfg.get("watch") or []:
            if isinstance(w, dict):
                num(w, ("scale", "offset"), float)
        for c in cfg.get("scope") or []:
            if isinstance(c, dict):
                num(c, ("gain", "offset"), float)
                if isinstance(c.get("color"), list):
                    c["color"] = [int(x) for x in c["color"]]

    # ------------------------------------------------------------------------------------------------------- session
    def x2c_session(self):
        """the session of the tab: own (no harness), on the tuner's backend, or None (not connected)"""
        if self.x2c_own is not None:
            return self.x2c_own
        be = self.backend if self.connected else None
        with self._x2c_sess_lock:
            if be is None:
                self._x2c_shared = self._x2c_shared_be = None
                return None
            if self._x2c_shared is None or self._x2c_shared_be is not be:
                if isinstance(be, core.HardwareBackend) and be.x2c is not None:
                    self._x2c_shared = X2cSession(be.x2c, be.elf, be)
                elif isinstance(be, core.SimBackend):
                    self._x2c_shared = SimSession(be)
                else:
                    return None
                self._x2c_shared_be = be
            return self._x2c_shared

    def m_x2c_info(self):
        """paths for the file dialogs (the PyQt tab starts them in the home folder)"""
        return {"home": os.path.expanduser("~"), "tmp": tempfile.gettempdir(), "max_channels": MAX_CHANNELS}

    def m_x2c_session(self):
        """the connection of the tab: {mode: none / shared / own, kind, elf, port, device, vars, sfrs}"""
        sess = self.x2c_session()
        if sess is None:
            return {"mode": "none"}
        out = {"mode": "own" if sess is self.x2c_own else "shared", "kind": sess.kind, "elf": sess.elf,
               "port": getattr(getattr(sess, "backend", None), "port", "")}
        if not self.serial_lock.acquire(timeout=10.0):
            raise RpcError("pyX2Cscope: the serial line is busy - try again")
        try:
            out["device"] = sess.device_text()
            try:
                out["vars"], out["sfrs"] = sess.variables(), sess.sfrs()
            except Exception as exc:                    # noqa: BLE001
                out["vars"], out["sfrs"] = [], []
                self.log(f"pyX2Cscope tab: variable list failed: {exc}")
            # the scope samples once per control cycle: a generated project tells its control rate
            name = next((n for n in ("control_frequency", "pwm_frequency") if n in out["vars"]), None)
            if name:
                try:
                    f = float(sess.read(name, False))
                    if 1000.0 <= f <= 100000.0:
                        out["ts_us"] = 1e6 / f
                except Exception:                       # noqa: BLE001
                    pass
        finally:
            self.serial_lock.release()
        return out

    def m_x2c_elf_list(self, elf: str):
        """'Load variables from ELF': the variable list without a connection (browsing only) -> {vars, sfrs} or
        {missing: true}"""
        if not elf or not os.path.exists(elf):
            return {"missing": True}
        try:
            v, s = elf_var_lists(elf)
        except Exception as exc:                        # noqa: BLE001
            raise RpcError(f"{type(exc).__name__}: {exc}") from None
        return {"vars": v, "sfrs": s}

    # ---------------------------------------------------------------------------------------------------------- tick
    def m_x2c_tick(self, describe=(), writes=(), reads=(), scope=None):
        """one batch of transfers of the tab (the work() of _x2c_tick of the PyQt tab):
             describe [{id, name, sfr}]   writes [{id, name, sfr, value}]   reads [{id, name, sfr}]
             scope {op: "arm", chans: [[name, sfr]], trig: {name, sfr, level, rising, normal, pre_pct} | null, factor}
                   | {op: "poll"} | null
           -> {desc: {id: dict}, writes: [[name, value, error]], reads: {id: {v} | {nf} | {err}},
               scope: ["armed", nbuf, pre, factor] | ["data", {name: []}, pre] | ["waiting"] | ["error", text] | null, t}
           or {skipped: "not connected" / "busy"} (the GUI tries again later; nothing was done)"""
        sess = self.x2c_session()
        if sess is None:
            return {"skipped": "not connected"}
        if self.busy:                                   # a job (tuner, boot loader ...) owns the line
            return {"skipped": "busy"}
        if not self.serial_lock.acquire(timeout=TICK_LOCK_S):
            return {"skipped": "busy"}
        try:
            if self.x2c_session() is not sess:          # disconnected meanwhile
                return {"skipped": "not connected"}
            return self._x2c_work(sess, describe, writes, reads, scope)
        finally:
            self.serial_lock.release()

    @staticmethod
    def _x2c_work(sess, describe, writes, reads, scope) -> dict:
        res = dict(desc={}, writes=[], reads={}, scope=None)
        for r in describe or ():
            try:
                res["desc"][str(r["id"])] = sess.describe(r["name"], bool(r.get("sfr")))
            except Exception as exc:                    # noqa: BLE001
                res["desc"][str(r["id"])] = dict(error=str(exc))
        for w in writes or ():
            name, val = w["name"], w["value"]
            try:
                sess.write(name, bool(w.get("sfr")), val)
                res["writes"].append([name, val, None])
            except Exception as exc:                    # noqa: BLE001
                res["writes"].append([name, val, f"{type(exc).__name__}: {exc}"])
        for r in reads or ():
            rid = str(r["id"])
            if (res["desc"].get(rid) or {}).get("error"):
                continue
            try:
                res["reads"][rid] = _val(sess.read(r["name"], bool(r.get("sfr"))))
            except Exception as exc:                    # noqa: BLE001
                res["reads"][rid] = {"err": str(exc)}
        if scope:
            try:
                if scope.get("op") == "arm":
                    chans = [(str(n), bool(s)) for n, s in scope["chans"]]
                    trig = scope.get("trig")
                    if trig:
                        trig = dict(name=str(trig["name"]), sfr=bool(trig.get("sfr")), level=float(trig["level"]),
                                    rising=bool(trig["rising"]), normal=bool(trig.get("normal")),
                                    pre_pct=float(trig["pre_pct"]))
                    res["scope"] = ["armed"] + list(sess.scope_arm(chans, trig, int(scope["factor"])))
                elif sess.scope_ready():
                    data, pre = sess.scope_fetch()
                    res["scope"] = ["data", data, pre]
                else:
                    res["scope"] = ["waiting"]
            except Exception as exc:                    # noqa: BLE001
                res["scope"] = ["error", f"{type(exc).__name__}: {exc}"]
        res["t"] = time.time()
        return res

    # ------------------------------------------------------------------------------------------------- files
    def m_x2c_export_csv(self, path: str, t_ms: list, names: list, cols: list):
        """the last capture (scaled values) as CSV: t_ms, one column per channel"""
        if not path:
            raise RpcError("no file name")
        nan = float("nan")
        cols = [[nan if v is None else float(v) for v in c] for c in cols]
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["t_ms"] + list(names))
            for k in range(len(t_ms)):
                w.writerow([f"{float(t_ms[k]):.6g}"] + [f"{col[k]:.8g}" for col in cols])
        self.log(f"pyX2Cscope: capture exported to {path}")
        return True

    def m_x2c_save_png(self, path: str, png_base64: str):
        """the plot image (the GUI renders it) into a file"""
        import base64
        if not path:
            raise RpcError("no file name")
        data = png_base64.split(",", 1)[1] if png_base64.startswith("data:") else png_base64
        with open(path, "wb") as fh:
            fh.write(base64.b64decode(data))
        self.log(f"pyX2Cscope: plot saved to {path}")
        return True

    def m_x2c_save_setup(self, path: str, cfg: dict):
        """the set-up (watch list, scope channels, trigger) as JSON - the same as key x2c of the settings file"""
        if not path:
            raise RpcError("no file name")
        values = {"x2c": dict(cfg or {})}
        self.settings_fix_x2c(values)
        with open(path, "w") as fh:
            json.dump(values["x2c"], fh, indent=1)
        self.log(f"pyX2Cscope: set-up saved to {path}")
        return True

    def m_x2c_load_setup(self, path: str):
        """a set-up file -> its content (the GUI applies it)"""
        try:
            with open(path) as fh:
                cfg = json.load(fh)
        except Exception as exc:                        # noqa: BLE001
            raise RpcError(f"not loaded: {exc}") from None
        self.log(f"pyX2Cscope: set-up loaded from {path}")
        return cfg
