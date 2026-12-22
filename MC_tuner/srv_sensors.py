"""
srv_sensors.py -- engine methods of the tab(s) Rotor position > Hall sensors and > Encoder (QEI)
(mixin of mc_tuner_server.Server; PyQt GUI: _build_hall_page / do_hall, _build_qei_page / do_qei).

The calibration (Hall sector table, encoder zero / direction) lives in the GUI, like in the PyQt GUI: it is in the settings
file (keys "hall" and "qei") and comes back with each request that needs it (reuse of the calibration, firmware export).

    hall.pins()                 -> {raw, portc, text} | None   live Hall code (None: busy / no Hall mode)
    hall.run(full, hp)          -> result (sector table, metrics, capture)      full=False: calibration only
    qei.monitor()               -> {pos, idx, cpr, text} | None
    qei.run(full, qp)           -> result (zero, direction, metrics, capture)
    export_rows_hall / export_rows_qei / export_check_hall / export_check_qei   (called by the export tab, ctx of exportCtx())
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from hall_tuner import HallParams, HallResult
from mc_tuner_core import FW, SimBackend
from qei_tuner import QeiParams, QeiResult
from srv_common import RpcError, dataclass_from, fnum

NO_HALL = "The firmware on the chip has no Hall mode - build and flash the updated mb_float.X."
NO_QEI = "The firmware on the chip has no encoder mode - build and flash the updated mb_float.X."


# ------------------------------------------------------------------------------------------------ parameters from the GUI
def hall_params(d: Optional[dict]) -> HallParams:
    hp = dataclass_from(HallParams, d)
    for k in ("pin_a", "pin_b", "pin_c", "invert"):
        setattr(hp, k, int(getattr(hp, k)))
    hp.calibrate = bool(hp.calibrate)
    hp.interp = bool(hp.interp)
    tab = hp.table
    if tab is not None:
        if not (len(tab) == 2 and len(tab[0]) == 6 and len(tab[1]) == 6):
            raise RpcError("Hall sector table: six codes and six edges expected")
        hp.table = ([int(v) for v in tab[0]], [float(v) for v in tab[1]])
    if not hp.calibrate and hp.table is None:
        hp.calibrate = True                                    # "reuse" without a table: calibrate (as hall_params of the Qt GUI)
    return hp


def qei_params(d: Optional[dict]) -> QeiParams:
    qp = dataclass_from(QeiParams, d)
    qp.lines = int(qp.lines)
    qp.speed_cycles = int(qp.speed_cycles)
    qp.dir = -1 if int(qp.dir) < 0 else 1
    qp.zero = None if qp.zero is None else int(qp.zero)
    for k in ("calibrate", "swap_ab", "use_index", "pos_loop"):
        setattr(qp, k, bool(getattr(qp, k)))
    if not qp.calibrate and qp.zero is None:
        qp.calibrate = True
    return qp


# ------------------------------------------------------------------------------------------------ results -> JSON
def _cap_json(cap, prefix: str) -> Optional[dict]:
    """capture of a Hall / encoder test: time [ms], electrical angle [deg, unwrapped], speed [rpm], iq, id (+ position)"""
    if cap is None:
        return None
    d = cap.data
    rpm = np.asarray(d[f"mcf.{prefix}.rpm"], dtype=float)
    out = {"t_ms": np.arange(len(rpm)) * cap.dt * 1000.0,
           "theta_deg": np.degrees(np.unwrap(np.asarray(d[f"mcf.{prefix}.theta"], dtype=float))),
           "rpm": rpm, "iq": np.asarray(d[FW.I_Q], dtype=float), "id": np.asarray(d[FW.I_D], dtype=float)}
    if f"mcf.{prefix}.posAct" in d:
        out["pos_act"] = np.asarray(d[f"mcf.{prefix}.posAct"], dtype=float)
        out["pos_cmd"] = np.asarray(d[f"mcf.{prefix}.posCmd"], dtype=float)
    return out


def hall_result_json(r: HallResult, table) -> dict:
    """the result of the Hall tab (on_hall_result of the Qt GUI); table = tuner.hall_table() (seq, edge rad) or None"""
    return {"seq": [int(c) for c in r.seq], "edge_deg": [float(e) for e in r.edge_deg],
            "span_deg": [float(s) for s in r.span_deg], "state": int(r.state), "error": int(r.error),
            "error_text": r.error_text, "calibrated": bool(r.calibrated),
            "rpm_end": r.rpm_end, "iq_end": r.iq_end, "id_rms": r.id_rms, "speed_ripple_pct": r.speed_ripple_pct,
            "notes": list(r.notes),
            "table": [[int(v) for v in table[0]], [float(v) for v in table[1]]] if table else None,
            "cap": _cap_json(r.cap, "hall")}


def qei_result_json(r: QeiResult) -> dict:
    return {"zero": int(r.zero), "dir": -1 if int(r.dir) < 0 else 1, "ratio": r.ratio, "state": int(r.state),
            "error": int(r.error), "error_text": r.error_text, "calibrated": bool(r.calibrated),
            "rpm_end": r.rpm_end, "iq_end": r.iq_end, "id_rms": r.id_rms, "speed_ripple_pct": r.speed_ripple_pct,
            "pos_final": r.pos_final, "pos_overshoot_pct": r.pos_overshoot_pct, "pos_error_deg": r.pos_error_deg,
            "notes": list(r.notes), "cap": _cap_json(r.cap, "qei")}


# ------------------------------------------------------------------------------------------------ export context helpers
def _sel(ctx: dict) -> str:
    r = (ctx or {}).get("rotor")
    return str(r.get("sel", "") if isinstance(r, dict) else r or "")


def _hall_ctx(ctx: dict) -> dict:
    h = (ctx or {}).get("hall")
    return h if isinstance(h, dict) else {}


def _qei_ctx(ctx: dict) -> dict:
    q = (ctx or {}).get("qei")
    return q if isinstance(q, dict) else {}


def _hall_table(h: dict):
    tab = h.get("table")
    try:
        if tab and len(tab) == 2 and len(tab[0]) == 6 and len(tab[1]) == 6:
            return [int(v) for v in tab[0]], [float(v) for v in tab[1]]
    except (TypeError, ValueError):
        pass
    return None


def _qei_cal(q: dict):
    cal = q.get("cal")
    try:
        if cal and len(cal) == 2:
            return int(cal[0]), int(cal[1])
    except (TypeError, ValueError):
        pass
    return None


class SensorsMixin:
    # ================================================================ Hall sensors
    def m_hall_pins(self):
        """live Hall code / PORT C bits (_hall_pin_poll of the Qt GUI): only while idle, never waits for the line"""
        t = self.tuner
        if not self.connected or t is None or self.busy:
            return None
        if not self.serial_lock.acquire(blocking=False):
            return None
        try:
            if not self._fw_has(t, "hall"):
                return None
            p = t.hall_pins()
        except Exception:                                      # noqa: BLE001
            return None
        finally:
            self.serial_lock.release()
        code, pc = p["raw"], p["portc"]
        bits = "  ".join(f"RC{b}={(pc >> b) & 1}" for b in (6, 7, 8))
        return {"raw": code, "portc": pc,
                "text": f"Hall code C B A = {code >> 2 & 1}{code >> 1 & 1}{code & 1}   |   {bits}   (turn the shaft by hand)"}

    def m_hall_run(self, full: bool, hp: dict):
        """do_hall of the Qt GUI (the confirmation is asked by the GUI): full=False calibration only, True calibration (or the
        table of hp) + torque / speed command. The reply is the result; on a failure the partial sector table is sent as
        event capture {kind: "hall_table"} before the error."""
        t = self._need_tuner()
        if not self._supported(t, "hall"):
            raise RpcError(NO_HALL)
        p = hall_params(hp)
        if isinstance(self.backend, SimBackend):
            self.log("the Hall sensors need the real board (the simulator has none)")
            raise RpcError("the Hall sensors need the real board (the simulator has none)", logged=True)
        self.log("Hall test: " + ("calibration, then closed loop on the Hall angle" if full else "calibration only"))

        def work():
            r = t.run_hall(p) if full else t.hall_calibrate(p)
            try:
                tab = t.hall_table()
            except Exception:                                  # noqa: BLE001
                tab = None
            return r, tab
        try:
            r, tab = self.job(work)
        except RpcError:
            r = getattr(t, "hall_last", None)
            if r is not None and r.seq:
                self.emit("capture", {"kind": "hall_table", "seq": r.seq, "edge_deg": r.edge_deg, "span_deg": r.span_deg})
            raise
        return hall_result_json(r, tab)

    # ================================================================ encoder (QEI)
    def m_qei_monitor(self):
        """live position count / index capture (_qei_poll of the Qt GUI)"""
        t = self.tuner
        if not self.connected or t is None or self.busy:
            return None
        if not self.serial_lock.acquire(blocking=False):
            return None
        try:
            if not self._fw_has(t, "qei"):
                return None
            m = t.qei_monitor()
        except Exception:                                      # noqa: BLE001
            return None
        finally:
            self.serial_lock.release()
        return dict(m, text=f"position {m['pos']:5d} / {m['cpr']}   index capture {m['idx']:5d}   (turn the shaft by hand)")

    def m_qei_run(self, full: bool, qp: dict):
        """do_qei of the Qt GUI: full=False calibration only, True calibration (or the stored zero) + command"""
        t = self._need_tuner()
        if not self._supported(t, "qei"):
            raise RpcError(NO_QEI)
        p = qei_params(qp)
        if p.cpr > 65535:
            self.log("the decoder counts at most 65535 per revolution: reduce the lines per revolution")
            raise RpcError("the decoder counts at most 65535 per revolution: reduce the lines per revolution", logged=True)
        if isinstance(self.backend, SimBackend):
            self.log("the encoder needs the real board (the simulator has none)")
            raise RpcError("the encoder needs the real board (the simulator has none)", logged=True)
        self.log("Encoder test: " + ("calibration, then closed loop on the encoder angle" if full else "calibration only"))
        r = self.job(lambda: t.run_qei(p) if full else t.qei_calibrate(p))
        return qei_result_json(r)

    def _supported(self, t, what: str) -> bool:
        """_fw_has before a job: holds the serial line for the read (refused while a job runs)"""
        if self.busy:
            raise RpcError("busy - wait for the current operation or press STOP")
        with self.serial_lock:
            return self._fw_has(t, what)

    @staticmethod
    def _fw_has(t, what: str) -> bool:
        """the firmware supports the Hall / encoder mode: read once per connection (cached on the tuner); the caller holds
        the serial line or runs before the job"""
        key = f"_srv_has_{what}"
        v = getattr(t, key, None)
        if v is None:
            try:
                v = bool(t.has_hall() if what == "hall" else t.has_qei())
            except Exception:                                  # noqa: BLE001
                v = False
            setattr(t, key, v)
        return v

    # ================================================================ settings ("hall" / "qei" of the Qt GUI, int / float types)
    def settings_fix_sensors(self, values: dict):
        h = values.get("hall")
        if isinstance(h, dict):
            h = dict(h)
            try:
                tab = h.get("table")
                h["table"] = ([[int(v) for v in tab[0]], [float(v) for v in tab[1]]]
                              if tab and len(tab) == 2 else None)
            except (TypeError, ValueError):
                h["table"] = None
            if isinstance(h.get("pins"), (list, tuple)):
                h["pins"] = [int(v) for v in h["pins"]]
            if isinstance(h.get("invert"), (int, float)):
                h["invert"] = int(h["invert"])
            if isinstance(h.get("offset_deg"), (int, float)):
                h["offset_deg"] = float(h["offset_deg"])
            if "interp" in h:
                h["interp"] = bool(h["interp"])
            values["hall"] = h
        q = values.get("qei")
        if isinstance(q, dict):
            q = dict(q)
            cal = q.get("cal")
            try:
                q["cal"] = [int(cal[0]), int(cal[1])] if cal and len(cal) == 2 else None
            except (TypeError, ValueError):
                q["cal"] = None
            for k in ("lines", "win"):
                if isinstance(q.get(k), (int, float)):
                    q[k] = int(q[k])
            for k in ("offset_deg", "filt", "ical", "pos_kp", "pos_ki", "pos_kd", "pos_vmax"):
                if isinstance(q.get(k), (int, float)):
                    q[k] = float(q[k])
            for k in ("swap", "pos_en"):
                if k in q:
                    q[k] = bool(q[k])
            values["qei"] = q

    # ================================================================ firmware export (called by the export tab)
    def export_rows_hall(self, ctx: dict) -> list:
        """hall_export_rows of the Qt GUI: Hall-sensor commutation for the generated firmware (selection + the sector table
        of the Hall tab calibration); empty when not selected or not calibrated"""
        h = _hall_ctx(ctx)
        tab = _hall_table(h)
        if _sel(ctx) != "hall" or not tab:
            return []
        seq, edge = tab
        pins = [int(v) for v in (h.get("pins") or [6, 7, 8])]
        interp = bool(h.get("interp", True))
        off = fnum(h.get("offset_deg"), 0.0)
        inv = int(h.get("invert", 0) or 0)
        src = "Hall tab calibration"
        r = [("Hall sensors: commutation + speed loop, closed loop from standstill", "1", "", "rotor position selection",
              "MCF_HALL_ENABLE", 1.0),
             ("Hall: interpolate between the transitions", f"{int(interp)}", "", "Hall tab", "MCF_HALL_INTERP", float(interp)),
             ("Hall: angle offset", f"{math.radians(off):.5f}", "rad el", f"Hall tab: {off:.1f} deg",
              "MCF_HALL_OFFSET", math.radians(off)),
             ("Hall: input bit A", f"{pins[0]}", "", "Hall tab", "MCF_HALL_BIT_A", float(pins[0])),
             ("Hall: input bit B", f"{pins[1]}", "", "Hall tab", "MCF_HALL_BIT_B", float(pins[1])),
             ("Hall: input bit C", f"{pins[2]}", "", "Hall tab", "MCF_HALL_BIT_C", float(pins[2])),
             ("Hall: inversion mask (bit 0 = A)", f"{inv}", "", "Hall tab", "MCF_HALL_INVERT", float(inv))]
        for k in range(6):
            r.append((f"Hall: code of sector {k}", f"{int(seq[k])} ({int(seq[k]):03b})", "", src, f"MCF_HALL_SEQ{k}", float(seq[k])))
        for k in range(6):
            r.append((f"Hall: sector {k} entered at", f"{float(edge[k]):.5f}", "rad el", f"{src}: {math.degrees(edge[k]):+.1f} deg",
                      f"MCF_HALL_EDGE{k}", float(edge[k])))
        return r

    def export_rows_qei(self, ctx: dict) -> list:
        """qei_export_rows of the Qt GUI: encoder commutation for the generated firmware (selection + lines / direction of the
        encoder tab calibration); empty when not selected or not calibrated"""
        q = _qei_ctx(ctx)
        cal = _qei_cal(q)
        if _sel(ctx) != "qei" or not cal:
            return []
        lines = int(q.get("lines", 1000) or 1000)
        swap = bool(q.get("swap", False))
        off = fnum(q.get("offset_deg"), 0.0)
        win = int(q.get("win", 100) or 100)
        filt = fnum(q.get("filt"), 0.4)
        ical = fnum(q.get("ical"), 3.0)
        cpr = 4 * lines
        d = -1 if int(cal[1]) < 0 else 1
        tab = "encoder tab"
        pos = bool(q.get("pos_en", False))
        rows = [("Encoder: commutation + speed loop, closed loop from standstill", "1", "", "rotor position selection",
                 "MCF_QEI_ENABLE", 1.0),
                ("Encoder: counts per revolution (4 x lines)", f"{cpr}", "", f"{tab}: {lines} lines", "MCF_QEI_CPR", float(cpr)),
                ("Encoder: counting direction (rising electrical angle)", f"{d:+d}", "", f"{tab} calibration", "MCF_QEI_DIR", float(d)),
                ("Encoder: A / B swapped", f"{int(swap)}", "", tab, "MCF_QEI_SWAP_AB", float(swap)),
                ("Encoder: angle offset", f"{math.radians(off):.5f}", "rad el", f"{tab}: {off:.1f} deg",
                 "MCF_QEI_OFFSET", math.radians(off)),
                ("Encoder: speed window", f"{win}", "cycles", f"{tab}: {win * 0.05:.1f} ms", "MCF_QEI_SPEED_CYCLES", float(win)),
                ("Encoder: speed filter", f"{filt:.2f}", "", tab, "MCF_QEI_SPEED_FILT", float(filt)),
                ("Encoder: alignment current after power-up", f"{ical:.2f}", "A", f"{tab}: calibration current",
                 "MCF_QEI_ALIGN_I", float(ical)),
                ("Encoder: alignment time per step (90 deg, then 0 deg)", "0.3", "s", "default", "MCF_QEI_ALIGN_TIME", 0.3),
                ("Position control: PID on top of the speed loop", f"{int(pos)}", "",
                 f"{tab}, position loop: " + ("angle command mcf.motor[0].pos.refDeg [deg]" if pos else "off = speed control"),
                 "MCF_POS_ENABLE", float(pos))]
        if pos:
            kp, ki, kd = (fnum(q.get(k), v) for k, v in (("pos_kp", 10.0), ("pos_ki", 0.0), ("pos_kd", 0.0)))
            vmax = fnum(q.get("pos_vmax"), 500.0)
            src = f"{tab}, position loop"
            rows += [("Position PID: Kp", f"{kp:.4g}", "1/s", src, "MCF_POS_KP", float(kp)),
                     ("Position PID: Ki", f"{ki:.4g}", "1/s^2", src, "MCF_POS_KI", float(ki)),
                     ("Position PID: Kd", f"{kd:.4g}", "", src, "MCF_POS_KD", float(kd)),
                     ("Position control: speed limit", f"{vmax:.0f}", "rpm", src, "MCF_POS_SPEED_MAX", float(vmax))]
        return rows

    def export_check_hall(self, ctx: dict) -> Optional[str]:
        """the warning of _export_prepare (Qt GUI) when 'Hall sensors' is selected without a sector table; None: fine"""
        if _sel(ctx) == "hall" and not _hall_table(_hall_ctx(ctx)):
            return ("The rotor position selection is 'Hall sensors', but there is no Hall sector table yet.\n\n"
                    "Calibrate the Hall sectors first (Hall sensors tab -> Calibrate the Hall sectors), or "
                    "select another rotor position solution.")
        return None

    def export_check_qei(self, ctx: dict) -> Optional[str]:
        if _sel(ctx) == "qei" and not _qei_cal(_qei_ctx(ctx)):
            return ("The rotor position selection is 'Encoder (QEI)', but the encoder has not been calibrated yet "
                    "(counting direction unknown).\n\nCalibrate it first (Encoder tab -> calibration), or select "
                    "another rotor position solution.")
        return None

