"""Quadrature-encoder (QEI) rotor position: calibration of zero and direction, closed-loop FOC on the encoder angle.

The firmware side is mcf.qei.* (mb_float.X/mcf/mcf.h, mode MCF_OM_QEI = 6).  QEI1 reads A / B / INDEX on RC6 / RC7 / RC8;
the position counter runs in modulo mode 0 ... cpr - 1.  Calibration: the rotor is aligned with a d current, the field
turns a quarter electrical revolution forward (counting direction and counts per electrical revolution are checked) and
back, and the count at electrical angle 0 is the zero.  Not tested on hardware yet.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from hall_tuner import HallTuner
from mc_tuner_core import (FW, GUARD_KEY, OM_QEI, QEI_MAGIC, TS, Capture, State, TunerAbort, fault_text)

QEI_ERROR_TEXT = {
    0: "none",
    1: "counts per revolution or pole pairs not usable (or the QEI module is not configured yet)",
    2: "calibration: the position count did not change - no encoder signal (wiring, supply, QEI / HALL switch on the board)",
    3: "calibration: counts per electrical revolution do not match cpr / pole pairs (wrong lines per revolution or pole pairs, or the rotor did not follow)",
    4: "no valid zero count (run the calibration first)",
    5: "speed above 1.5 x the speed limit",
}
QEI_STATE_TEXT = ["idle", "aligning", "direction check", "settling", "running", "failed"]
ST_RUN, ST_FAIL = 4, 5


@dataclass
class QeiParams:
    lines: int = 1000                # encoder lines per revolution (the decoder counts 4 x lines)
    control: str = "torque"          # "torque" (iq command) or "speed" (speed loop on the encoder speed)
    iq: float = 1.0                  # A
    speed_rpm: float = 300.0
    max_rpm: float = 1000.0
    i_slew: float = 100.0            # A/s
    cal_current: float = 3.0         # A, d current of the calibration
    cal_rate: float = 4.0            # rad/s el
    calibrate: bool = True           # False: use `zero` / `dir`
    zero: Optional[int] = None
    dir: int = 1
    swap_ab: bool = False
    use_index: bool = False
    speed_cycles: int = 100          # speed measurement window [50 us cycles]
    speed_filt: float = 0.4
    offset_deg: float = 0.0
    pos_loop: bool = False           # position loop on top of the speed loop (implies the speed loop)
    pos_kp: float = 10.0             # 1/s
    pos_ki: float = 0.0              # 1/s^2
    pos_kd: float = 0.0              # derivative on the measured speed
    pos_speed_max: float = 500.0     # rpm mech
    pos_step_deg: float = 90.0       # position step of the test [deg mech]
    t_hold: float = 0.6
    t_run: float = 2.0

    @property
    def cpr(self) -> int:
        return int(4 * self.lines)


@dataclass
class QeiResult:
    cap: Optional[Capture] = None
    state: int = 0
    error: int = 0
    zero: int = 0
    dir: int = 1
    ratio: float = float("nan")
    rpm_end: float = float("nan")
    iq_end: float = float("nan")
    id_rms: float = float("nan")
    speed_ripple_pct: float = float("nan")
    calibrated: bool = False
    pos_final: float = float("nan")
    pos_overshoot_pct: float = float("nan")
    pos_error_deg: float = float("nan")
    notes: List[str] = field(default_factory=list)

    @property
    def error_text(self) -> str:
        return QEI_ERROR_TEXT.get(self.error, f"error {self.error}")


class QeiTuner(HallTuner):
    """FOC on the angle of the quadrature encoder of the connected motor."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._qei_used = False
        self.qei_last: Optional[QeiResult] = None

    def has_qei(self) -> bool:
        try:
            return int(self.be.read(FW.QEI_MAGIC)) == QEI_MAGIC
        except Exception:                                      # noqa: BLE001
            return False

    def qei_monitor(self) -> dict:
        """position counter and index capture (read-only; the firmware refreshes them every millisecond)"""
        r, q = self.be.read, FW.qei
        return dict(pos=int(r(q("pos"))), idx=int(r(q("idxPos"))), cpr=int(r(q("cprApplied"))))

    def write_decoder(self, qp: QeiParams):
        """cpr / swap / index of the decoder (the firmware applies them while no run is active)"""
        w, q = self.be.write, FW.qei
        w(q("cpr"), int(qp.cpr))
        w(q("swapAB"), 1 if qp.swap_ab else 0)
        w(q("useIndex"), 1 if qp.use_index else 0)

    def _qei_write_params(self, qp: QeiParams):
        w, q = self.be.write, FW.qei
        w(q("run"), 0)
        w(q("iqCmd"), 0.0)
        w(q("idCmd"), 0.0)
        w(q("speedCmdRpm"), 0.0)
        w(q("posLoop"), 0)
        w(q("posKp"), float(qp.pos_kp))
        for name, val in (("posKi", qp.pos_ki), ("posKd", qp.pos_kd)):
            try:
                w(q(name), float(val))
            except KeyError:                                   # mb_float.X built before the position PID existed: P only
                if qp.pos_loop and val:
                    raise TunerAbort("the firmware on the chip has no position PID (Kp only) - build and flash the updated "
                                     "mb_float.X, or set Ki and Kd to 0") from None
        w(q("posSpeedMax"), float(qp.pos_speed_max))
        w(q("speedLoop"), 1 if (qp.control == "speed" or qp.pos_loop) else 0)
        self.write_decoder(qp)
        w(q("speedCycles"), int(qp.speed_cycles))
        w(q("speedFilt"), float(qp.speed_filt))
        w(q("maxRpm"), float(qp.max_rpm))
        w(q("iSlew"), float(qp.i_slew))
        w(q("calCurrent"), float(qp.cal_current))
        w(q("calRate"), float(qp.cal_rate))
        w(q("offset"), math.radians(qp.offset_deg))
        use_zero = (not qp.calibrate) and qp.zero is not None
        w(q("calibrate"), 0 if use_zero else 1)
        if use_zero:
            w(q("zero"), int(qp.zero))
            w(q("dir"), 1 if qp.dir >= 0 else -1)
            w(q("zeroOk"), 1)

    def _wait_decoder(self, qp: QeiParams, timeout: float = 2.0):
        """the decoder settings are applied by the 1 kHz task: wait until the modulo range is programmed"""
        t0 = time.time()
        while int(self.be.read(FW.qei("cprApplied"))) != qp.cpr:
            if time.time() - t0 > timeout:
                raise TunerAbort("the QEI module did not take over the counts per revolution")
            time.sleep(0.02)

    def _enter_qei(self, qp: QeiParams):
        self.log("entering the encoder mode (rotor must be free to turn)")
        self._wait_coasted(also=[State.RUNNING])
        self.sync_pole_pairs()
        be = self.be
        if int(be.read(FW.STATE)) == State.RUNNING:
            be.write(FW.RUN, 0)
            self._wait_coasted()
        self._qei_used = True
        be.write(FW.GUARD, GUARD_KEY)
        be.write(FW.SQ_VALUE, 0)
        be.write(FW.SQ_ID, 0)
        be.write(FW.SQ_IQ, 0)
        be.write(FW.OVERRIDES, 0)
        self._qei_write_params(qp)
        self._wait_decoder(qp)
        be.write(FW.OP_MODE, OM_QEI)
        self._wait_state(State.TEST_ENABLE, 3.0, "TEST_ENABLE")
        self.in_test = True

    def _qei_read_result(self, res: QeiResult):
        r, q = self.be.read, FW.qei
        res.state = int(r(q("state")))
        res.error = int(r(q("error")))
        res.zero = int(r(q("zero")))
        res.dir = int(r(q("dir")))
        res.ratio = float(r(q("ratio")))

    def qei_calibration(self) -> Tuple[int, int]:
        r, q = self.be.read, FW.qei
        return int(r(q("zero"))), int(r(q("dir")))

    def _qei_start_loop(self, res: QeiResult, timeout: float = 14.0):
        """run = 1: calibration (about 4 s) or direct start, until the encoder loop runs; raises on a failure"""
        be = self.be
        be.write(FW.qei("run"), 1)
        t0 = time.time()
        last = -1
        while True:
            self._check_cancel()
            st = int(be.read(FW.qei("state")))
            if st != last:
                last = st
                self.log(f"[QEI] {QEI_STATE_TEXT[st] if 0 <= st < len(QEI_STATE_TEXT) else st}")
            if st in (ST_RUN, ST_FAIL):
                break
            if int(be.read(FW.STATE)) == State.FAULT:
                raise TunerAbort(f"firmware fault: {fault_text(int(be.read(FW.FAULTS)))}")
            self._watch()
            if time.time() - t0 > timeout:
                raise TunerAbort("the encoder mode did not start within the time limit")
            time.sleep(0.05)
        self._qei_read_result(res)
        if res.state == ST_FAIL:
            raise TunerAbort(f"encoder mode failed: {res.error_text}")
        res.calibrated = True

    def _qei_notes(self, res: QeiResult):
        res.notes.append(f"zero count {res.zero}, counting direction {'+' if res.dir >= 0 else '-'}, "
                         f"counts per electrical revolution {res.ratio * 100:.0f} % of the expected")

    def _qei_off(self):
        try:
            self._leave_test()
        except Exception as exc:                               # noqa: BLE001
            self.log(f"safe state failed: {exc}")

    def qei_calibrate(self, qp: QeiParams) -> QeiResult:
        """alignment + direction check, no torque; returns zero and direction"""
        res = QeiResult()
        self.qei_last = res
        qp = QeiParams(**{**qp.__dict__, "calibrate": True})
        try:
            self._enter_qei(qp)
            self._qei_start_loop(res)
            self._sleep(0.2)
            self._watch()
            self._qei_notes(res)
            self.log("[QEI] " + "; ".join(res.notes))
        finally:
            self._qei_off()
        return res

    def run_qei(self, qp: QeiParams) -> QeiResult:
        """calibration (or the stored zero), then a torque / speed command on the encoder angle"""
        res = QeiResult()
        self.qei_last = res
        be = self.be
        q = FW.qei
        try:
            self._enter_qei(qp)
            self._qei_start_loop(res)
            self._qei_notes(res)
            self._sleep(0.1)
            self._watch()
            chans = ["mcf.qei.theta", "mcf.qei.rpm", FW.I_Q, FW.I_D]
            if qp.pos_loop:
                chans += ["mcf.qei.posAct", "mcf.qei.posCmd"]
                be.write(q("posLoop"), 1)                       # holds the present position (posCmd = posAct)
            n = 4900 // (4 * len(chans))
            factor = max(1, int(round((qp.t_hold + qp.t_run) / (n * TS))))
            t_span = n * factor * TS
            t_cmd = max(min(qp.t_hold, 0.4 * t_span), 0.05)

            def start_cb():
                time.sleep(t_cmd)
                if qp.pos_loop:
                    be.write(q("posCmd"), float(qp.pos_step_deg))
                elif qp.control == "speed":
                    be.write(q("speedCmdRpm"), float(qp.speed_rpm))
                else:
                    be.write(q("iqCmd"), float(qp.iq))

            what = (f"position step {qp.pos_step_deg:.0f} deg" if qp.pos_loop else f"speed command {qp.speed_rpm:.0f} rpm") if (qp.control == "speed" or qp.pos_loop) else f"torque command iq = {qp.iq:.2f} A"
            self.log(f"[QEI] {what} after {t_cmd:.2f} s, capturing {t_span:.2f} s")
            res.cap = be.capture(chans, None, 0.0, True, factor, 0, t_span + 4.0, start_cb=start_cb, poll_cb=self._watch)
            self._qei_read_result(res)
            d = res.cap.data
            if qp.pos_loop:
                pa = d["mcf.qei.posAct"]
                res.pos_final = float(np.mean(pa[-5:]))
                res.pos_overshoot_pct = float(max(0.0, 100.0 * (np.max(pa) - qp.pos_step_deg) / abs(qp.pos_step_deg))) if qp.pos_step_deg else float("nan")
                res.pos_error_deg = float(qp.pos_step_deg - res.pos_final)
            t = np.arange(len(d["mcf.qei.rpm"])) * res.cap.dt
            run = t >= t_cmd + 0.4 * (t[-1] - t_cmd)
            res.rpm_end = float(np.mean(d["mcf.qei.rpm"][-5:]))
            res.iq_end = float(np.mean(d[FW.I_Q][-5:]))
            if run.any():
                res.id_rms = float(np.sqrt(np.mean(d[FW.I_D][run] ** 2)))
                rpm = d["mcf.qei.rpm"][run]
                if abs(np.mean(rpm)) > 1.0:
                    res.speed_ripple_pct = float(100.0 * np.std(rpm) / abs(np.mean(rpm)))
            res.notes.append(f"iq reached {res.iq_end:.2f} A, speed {res.rpm_end:.0f} rpm, id rms {res.id_rms:.2f} A, "
                             f"speed ripple {res.speed_ripple_pct:.1f} %")
            self.log("[QEI] " + "; ".join(res.notes))
        finally:
            self._qei_off()
        return res
