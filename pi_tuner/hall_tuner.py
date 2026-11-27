"""Hall-sensor rotor position: calibration of the sector edges and closed-loop FOC on the Hall angle.

The firmware side is mcf.hall.* (mb_float.X/mcf/mcf.h, mode MCF_OM_HALL = 5).  The three Hall lines are read from PORT C
(default A = RC6, B = RC7, C = RC8), the rotor is aligned with a d current, the field is turned forward and backward and
the electrical angle of every Hall transition is recorded; afterwards the loop runs on that angle.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from pi_tuner_core import (FW, GUARD_KEY, HALL_MAGIC, OM_HALL, TS, Capture, HfiTuner, State, TunerAbort, fault_text)

HALL_ERROR_TEXT = {
    0: "none",
    1: "invalid Hall code 000 / 111: sensor supply, wiring or pin selection (pin A / B / C)",
    2: "calibration failed: the rotor did not follow the turning field (more calibration current?) or the Hall lines do not change",
    3: "a Hall sector was skipped while running (glitch, or the rotor lost the field)",
    4: "speed above 1.5 x the speed limit",
    5: "no valid edge table (run the calibration first)",
}
HALL_STATE_TEXT = ["idle", "aligning", "calibration forward", "calibration backward", "running", "failed"]
ST_RUN, ST_FAIL = 4, 5


@dataclass
class HallParams:
    control: str = "torque"          # "torque" (iq command) or "speed" (speed loop on the Hall speed)
    iq: float = 1.0                  # A
    speed_rpm: float = 300.0
    max_rpm: float = 1000.0
    i_slew: float = 100.0            # A/s
    cal_current: float = 3.0         # A, d current of the calibration sweep
    cal_rate: float = 4.0            # rad/s el
    calibrate: bool = True           # False: use the edge table in `table`
    table: Optional[Tuple[List[int], List[float]]] = None   # (seq[6], edge[6] rad) from an earlier calibration
    interp: bool = True
    offset_deg: float = 0.0
    pin_a: int = 6
    pin_b: int = 7
    pin_c: int = 8
    invert: int = 0
    t_hold: float = 0.6
    t_run: float = 2.0


@dataclass
class HallResult:
    cap: Optional[Capture] = None
    seq: List[int] = field(default_factory=list)
    edge_deg: List[float] = field(default_factory=list)       # angle at which sector k is entered [deg el]
    span_deg: List[float] = field(default_factory=list)       # width of sector k [deg el] (ideal 60)
    state: int = 0
    error: int = 0
    rpm_end: float = float("nan")
    iq_end: float = float("nan")
    id_rms: float = float("nan")
    speed_ripple_pct: float = float("nan")
    calibrated: bool = False
    notes: List[str] = field(default_factory=list)

    @property
    def error_text(self) -> str:
        return HALL_ERROR_TEXT.get(self.error, f"error {self.error}")


class HallTuner(HfiTuner):
    """FOC on the angle of the three Hall sensors of the connected motor."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._hall_used = False
        self.hall_last: Optional[HallResult] = None

    def has_hall(self) -> bool:
        try:
            return int(self.be.read(FW.HALL_MAGIC)) == HALL_MAGIC
        except Exception:                                      # noqa: BLE001
            return False

    def hall_pins(self) -> dict:
        """raw Hall code and PORT C bits (read-only; works without any mode)"""
        r, h = self.be.read, FW.hall
        return dict(raw=int(r(h("raw"))), portc=int(r(h("portc"))))

    def _hall_write_params(self, hp: HallParams):
        w, h = self.be.write, FW.hall
        w(h("run"), 0)
        w(h("iqCmd"), 0.0)
        w(h("idCmd"), 0.0)
        w(h("speedCmdRpm"), 0.0)
        w(h("speedLoop"), 1 if hp.control == "speed" else 0)
        w(h("pinA"), int(hp.pin_a))
        w(h("pinB"), int(hp.pin_b))
        w(h("pinC"), int(hp.pin_c))
        w(h("invert"), int(hp.invert))
        w(h("maxRpm"), float(hp.max_rpm))
        w(h("iSlew"), float(hp.i_slew))
        w(h("calCurrent"), float(hp.cal_current))
        w(h("calRate"), float(hp.cal_rate))
        w(h("offset"), math.radians(hp.offset_deg))
        w(h("interp"), 1 if hp.interp else 0)
        use_table = (not hp.calibrate) and hp.table is not None
        w(h("calibrate"), 0 if use_table else 1)
        if use_table:
            seq, edge = hp.table
            for k in range(6):
                w(h(f"seq{k}"), int(seq[k]))
                w(h(f"edge{k}"), float(edge[k]))

    def _enter_hall(self, hp: HallParams):
        self.log("entering the Hall mode (rotor must be free to turn)")
        self._wait_coasted(also=[State.RUNNING])
        self.sync_pole_pairs()
        be = self.be
        if int(be.read(FW.STATE)) == State.RUNNING:
            be.write(FW.RUN, 0)
            self._wait_coasted()
        self._hall_used = True
        be.write(FW.GUARD, GUARD_KEY)
        be.write(FW.SQ_VALUE, 0)
        be.write(FW.SQ_ID, 0)
        be.write(FW.SQ_IQ, 0)
        be.write(FW.OVERRIDES, 0)
        self._hall_write_params(hp)
        be.write(FW.OP_MODE, OM_HALL)
        self._wait_state(State.TEST_ENABLE, 3.0, "TEST_ENABLE")
        self.in_test = True

    def _hall_read_table(self, res: HallResult):
        r, h = self.be.read, FW.hall
        res.state = int(r(h("state")))
        res.error = int(r(h("error")))
        res.seq = [int(r(h(f"seq{k}"))) for k in range(6)]
        res.edge_deg = [math.degrees(float(r(h(f"edge{k}")))) for k in range(6)]
        res.span_deg = [(res.edge_deg[(k + 1) % 6] - res.edge_deg[k]) % 360.0 for k in range(6)]

    def hall_table(self) -> Tuple[List[int], List[float]]:
        r, h = self.be.read, FW.hall
        return [int(r(h(f"seq{k}"))) for k in range(6)], [float(r(h(f"edge{k}"))) for k in range(6)]

    def _hall_start_loop(self, res: HallResult, timeout: float = 16.0):
        """run = 1: calibration (about 8 s) or direct start, until the Hall loop runs; raises on a failure"""
        be = self.be
        be.write(FW.hall("run"), 1)
        t0 = time.time()
        last = -1
        while True:
            self._check_cancel()
            st = int(be.read(FW.hall("state")))
            if st != last:
                last = st
                self.log(f"[Hall] {HALL_STATE_TEXT[st] if 0 <= st < len(HALL_STATE_TEXT) else st}")
            if st in (ST_RUN, ST_FAIL):
                break
            if int(be.read(FW.STATE)) == State.FAULT:
                raise TunerAbort(f"firmware fault: {fault_text(int(be.read(FW.FAULTS)))}")
            self._watch()
            if time.time() - t0 > timeout:
                raise TunerAbort("the Hall mode did not start within the time limit")
            time.sleep(0.05)
        self._hall_read_table(res)
        if res.state == ST_FAIL:
            raise TunerAbort(f"Hall mode failed: {res.error_text}")
        res.calibrated = True

    def _hall_notes(self, res: HallResult):
        bad = max(abs(s - 60.0) for s in res.span_deg) if res.span_deg else float("nan")
        res.notes.append("sequence " + " ".join(f"{c:03b}" for c in res.seq)
                         + f", sector widths {', '.join(f'{s:.0f}' for s in res.span_deg)} deg (ideal 60), worst deviation {bad:.0f} deg")

    def _hall_off(self):
        try:
            self._leave_test()
        except Exception as exc:                               # noqa: BLE001
            self.log(f"safe state failed: {exc}")

    def hall_calibrate(self, hp: HallParams) -> HallResult:
        """alignment + forward / backward sweep, no torque; returns the edge table"""
        res = HallResult()
        self.hall_last = res
        hp = HallParams(**{**hp.__dict__, "calibrate": True})
        try:
            self._enter_hall(hp)
            self._hall_start_loop(res)
            self._sleep(0.2)
            self._watch()
            self._hall_notes(res)
            self.log("[Hall] " + "; ".join(res.notes))
        finally:
            self._hall_off()
        return res

    def run_hall(self, hp: HallParams) -> HallResult:
        """calibration (or the stored table), then a torque / speed command on the Hall angle"""
        res = HallResult()
        self.hall_last = res
        be = self.be
        h = FW.hall
        try:
            self._enter_hall(hp)
            self._hall_start_loop(res)
            self._hall_notes(res)
            self._sleep(0.1)
            self._watch()
            chans = ["mcf.hall.theta", "mcf.hall.rpm", FW.I_Q, FW.I_D]
            n = 4900 // (4 * len(chans))
            factor = max(1, int(round((hp.t_hold + hp.t_run) / (n * TS))))
            t_span = n * factor * TS
            t_cmd = max(min(hp.t_hold, 0.4 * t_span), 0.05)

            def start_cb():
                time.sleep(t_cmd)
                if hp.control == "speed":
                    be.write(h("speedCmdRpm"), float(hp.speed_rpm))
                else:
                    be.write(h("iqCmd"), float(hp.iq))

            what = f"speed command {hp.speed_rpm:.0f} rpm" if hp.control == "speed" else f"torque command iq = {hp.iq:.2f} A"
            self.log(f"[Hall] {what} after {t_cmd:.2f} s, capturing {t_span:.2f} s")
            res.cap = be.capture(chans, None, 0.0, True, factor, 0, t_span + 4.0, start_cb=start_cb, poll_cb=self._watch)
            self._hall_read_table(res)
            d = res.cap.data
            t = np.arange(len(d["mcf.hall.rpm"])) * res.cap.dt
            run = t >= t_cmd + 0.4 * (t[-1] - t_cmd)
            res.rpm_end = float(np.mean(d["mcf.hall.rpm"][-5:]))
            res.iq_end = float(np.mean(d[FW.I_Q][-5:]))
            if run.any():
                res.id_rms = float(np.sqrt(np.mean(d[FW.I_D][run] ** 2)))
                rpm = d["mcf.hall.rpm"][run]
                if abs(np.mean(rpm)) > 1.0:
                    res.speed_ripple_pct = float(100.0 * np.std(rpm) / abs(np.mean(rpm)))
            res.notes.append(f"iq reached {res.iq_end:.2f} A, speed {res.rpm_end:.0f} rpm, id rms {res.id_rms:.2f} A, "
                             f"speed ripple {res.speed_ripple_pct:.1f} %")
            self.log("[Hall] " + "; ".join(res.notes))
        finally:
            self._hall_off()
        return res
