"""
hfi_model.py -- Python mirror of the high-frequency-injection (HFI) test of the firmware (mb_float.X/mcf/mcf.c,
section "High-frequency injection") together with a PMSM plant.

It serves two purposes:
  * numerical check of the algorithm (signs, delays, tracking at standstill and under torque) without hardware,
  * the simulated target of the MC tuner GUI (SimBackend) for the HFI tab.

The firmware part (HfiFw) follows the C code statement by statement: same state machine, same parameters, same
measurement delay (the current sampled in control cycle k contains the voltage commanded in cycle k-2).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

TS = 50e-6
TWO_PI = 2.0 * math.pi
NDIR = 12
SQ_K_LP = 0.08                    # square-wave demodulation low-pass coefficient per control cycle (corner 1.6 krad/s)
SQ_K_DEN = 0.01                   # square wave: low-pass of the d-axis amplitude (slow: it only normalises)
SQ_DEN_MIN = 0.003                # smallest usable d-axis HF current [A] (first difference x injection sign)
VLIM_PER_VDC = 0.95 * (4666.0 - 129.0) / 5000.0 / math.sqrt(3.0)

# MCF_HFI_STATE
POL_REPEAT = 8                   # (+d, -d) polarity pulse pairs that are summed
IDLE, SCAN, POLARITY, RUN, FAIL = range(5)
STATE_NAMES = ["IDLE", "SCAN (pulses)", "POLARITY (pulses)", "RUN (HFI)", "FAIL"]
# MCF_HFI_ERR_*
ERR_NONE, ERR_PULSE_CURRENT, ERR_NO_SALIENCY, ERR_POLARITY, ERR_SPEED, ERR_PARAM = range(6)
ERROR_TEXT = {
    ERR_NONE: "none",
    ERR_PULSE_CURRENT: "pulse current above the limit (reduce pulse voltage / length)",
    ERR_NO_SALIENCY: "the pulse scan shows less saliency than Ld / Lq predict",
    ERR_POLARITY: "magnet polarity not detectable (+d / -d pulses give the same current): larger polarity pulse, or set the angle by hand",
    ERR_SPEED: "speed above the HFI limit",
    ERR_PARAM: "Ld / Lq / injection amplitude not usable",
}


def wrap_pi(x: float) -> float:
    if x > math.pi:
        x -= TWO_PI
    elif x < -math.pi:
        x += TWO_PI
    return x


def clampf(x, lo, hi):
    return lo if x < lo else (hi if x > hi else x)


@dataclass
class HfiPar:
    """mcf.hfi parameters (defaults = HfiInit() of the firmware)"""
    run: int = 0
    init_detect: int = 1
    inj_mode: int = 0                 # 0 square wave at half the PWM frequency, 1 sine
    speed_loop: int = 0
    pol_invert: int = 0
    iq_cmd: float = 0.0
    id_cmd: float = 0.0
    speed_cmd_rpm: float = 0.0
    i_slew: float = 2000.0
    theta_init: float = 0.0
    vh: float = 2.0
    fh: float = 3000.0
    ld: float = 1.02e-4
    lq: float = 1.325e-4
    pll_bw: float = 125.0
    pll_zeta: float = 1.0
    cs_comp: float = 0.0
    max_rpm: float = 1000.0
    pulse_cycles: int = 2
    pol_cycles: int = 3
    settle_cycles: int = 40
    pulse_v: float = 3.0
    pol_v: float = 4.0
    pulse_imax: float = 8.0
    pol_min: float = 0.006
    pole_pairs: float = 4.0
    iq_max: float = 9.01


class HfiFw:
    """firmware side: pulses, demodulation, PLL"""

    def __init__(self, par: HfiPar):
        self.p = par
        # outputs / monitor (mcf.hfi.*)
        self.state = IDLE
        self.error = ERR_NONE
        self.theta = 0.0
        self.omega = 0.0
        self.rpm = 0.0
        self.err = 0.0
        self.errF = 0.0
        self.iq_hf = 0.0
        self.v_inj = 0.0
        self.theta_det = 0.0
        self.aniso = 0.0
        self.aniso_exp = 0.0
        self.pol_metric = 0.0
        self.scan_a = [0.0] * NDIR
        self.pol_a = [0.0, 0.0]
        self.pulse_on = 0
        self.pulse_v_now = 0.0
        # internal
        self.k = 0
        self.c = 0
        self.i0 = (0.0, 0.0)
        self.peak = 0.0
        self.zr = self.zi = self.sum_a = 0.0
        self.i1 = (0.0, 0.0)
        self.i2 = (0.0, 0.0)
        self.sc_old = (0.0, 1.0)       # (sin, cos)
        self.sc_prev = (0.0, 1.0)
        self.ph = 0.0
        self.iq_lp = self.id_lp = self.iq_lp2 = self.id_lp2 = 0.0
        self.num = self.den = 0.0
        self.sq = 1
        self.iq_ramp = 0.0
        self.id_ramp = 0.0
        self.reset_pi = False
        self.par_update()

    # ---- 1 kHz parameter update (HfiParUpdate)
    def par_update(self):
        p = self.p
        self.delta = 0.5 * (1.0 / p.ld - 1.0 / p.lq) if (p.ld > 1e-7 and p.lq > 1e-7) else 0.0
        self.aniso_exp = abs(p.lq - p.ld) / (p.lq + p.ld) if (p.ld > 1e-7 and p.lq > 1e-7) else 0.0
        fs = 1.0 / TS
        fh = clampf(p.fh, 100.0, 0.4 * fs)
        self.wh = TWO_PI * fh
        a = 0.2                                    # high-pass corner (each of two sections) = carrier / 5
        self.k_hp = self.wh * a * TS
        self.k_lp = min(0.25 * self.wh * TS, 0.5)  # demodulation low-pass = carrier / 4
        self.k_den = SQ_K_DEN
        self.k_sq = SQ_K_LP                        # square wave: demodulation low-pass per cycle
        # small-angle conversion of the current ratio  r = Delta sin2e / (Sigma + Delta cos2e)  to the angle: Lq / (Lq - Ld)
        self.k_inv = 1.0 / (2.0 * self.delta * p.ld) if abs(self.delta) > 1e-3 else 0.0
        wn = clampf(p.pll_bw, 20.0, 0.03 * self.wh if p.inj_mode == 1 else 1000.0)
        z = clampf(p.pll_zeta, 0.3, 3.0)
        self.kp = 2.0 * z * wn
        self.ki = wn * wn

    def reset(self):
        self.state, self.error = IDLE, ERR_NONE
        self.theta = self.omega = self.rpm = 0.0
        self.err = self.errF = self.iq_hf = 0.0
        self.pulse_on, self.pulse_v_now, self.v_inj = 0, 0.0, 0.0
        self.iq_ramp = self.id_ramp = 0.0

    def _idle_outputs(self):
        self.pulse_on, self.pulse_v_now, self.v_inj = 0, 0.0, 0.0

    def _fail(self, code):
        self.error, self.state = code, FAIL
        self._idle_outputs()

    def _pulse_begin(self, state):
        self.state = state
        self.k = self.c = 0
        self.peak = 0.0
        self.zr = self.zi = self.sum_a = 0.0

    # ---- HfiPulseStep
    def _pulse_step(self, polarity, i_ab, vdc, out):
        p = self.p
        n = p.pol_cycles if polarity else p.pulse_cycles
        n = max(1, min(20, int(n)))
        settle = max(4, min(2000, int(p.settle_cycles)))
        vmax_p = 0.5 * VLIM_PER_VDC * vdc
        v = clampf(p.pol_v if polarity else p.pulse_v, 0.0, vmax_p)
        if polarity:
            phi = wrap_pi(self.theta_det + (math.pi if (self.k & 1) else 0.0))
        else:
            phi = -math.pi + self.k * (TWO_PI / NDIR)
        us, uc = math.sin(phi), math.cos(phi)

        if abs(i_ab[0]) > p.pulse_imax or abs(i_ab[1]) > p.pulse_imax:
            self._fail(ERR_PULSE_CURRENT)
            return
        if self.c == 0:
            self.i0 = i_ab
            self.peak = 0.0
        if n <= self.c <= n + 2:
            a = (i_ab[0] - self.i0[0]) * uc + (i_ab[1] - self.i0[1]) * us
            if a > self.peak:
                self.peak = a
        self.pulse_on = 1
        self.pulse_v_now = v if self.c < n else (-v if self.c < 2 * n else 0.0)
        out["theta"] = phi
        self.c += 1
        if self.c < 2 * n + settle:
            return
        self.c = 0
        if not polarity:
            self.scan_a[self.k] = self.peak
            self.zr += self.peak * math.cos(2.0 * phi)
            self.zi += self.peak * math.sin(2.0 * phi)
            self.sum_a += self.peak
            self.k += 1
            if self.k < NDIR:
                return
            axis = 0.5 * math.atan2(self.zi, self.zr)
            zabs = math.hypot(self.zr, self.zi)
            self.aniso = 2.0 * zabs / self.sum_a if self.sum_a > 1e-6 else 0.0
            need = 0.3 * self.aniso_exp if self.aniso_exp > 0.0 else 0.02
            if not (self.aniso >= need):
                self._fail(ERR_NO_SALIENCY)
                return
            self.theta_det = wrap_pi(axis if self.delta >= 0.0 else axis - 0.5 * math.pi)
            self.pol_a = [0.0, 0.0]
            self._pulse_begin(POLARITY)
        else:
            self.pol_a[self.k & 1] += self.peak
            self.k += 1
            if self.k < 2 * POL_REPEAT:
                return
            s = self.pol_a[0] + self.pol_a[1]
            self.pol_metric = (self.pol_a[0] - self.pol_a[1]) / s if s > 1e-6 else 0.0
            if not (abs(self.pol_metric) >= p.pol_min):
                self._fail(ERR_POLARITY)
                return
            flip = self.pol_metric < 0.0
            if p.pol_invert:
                flip = not flip
            if flip:
                self.theta_det = wrap_pi(self.theta_det + math.pi)
            self.theta = self.theta_det
            self._start_run(i_ab)
            out["theta"] = self.theta

    def _start_run(self, i_ab):
        self.pulse_on, self.pulse_v_now = 0, 0.0
        self.reset_pi = True
        self.i1 = self.i2 = i_ab
        self.ph = self.iq_lp = self.id_lp = self.iq_lp2 = self.id_lp2 = self.num = self.den = 0.0
        self.sq = 1
        self.iq_ramp = self.id_ramp = 0.0
        self.omega = 0.0
        self.state = RUN

    # ---- HfiTrack
    def _track(self, i_ab, vdc, iq_ref_now, out):
        p = self.p
        ts = TS
        i0 = i_ab
        vh = clampf(p.vh, 0.0, 0.4 * VLIM_PER_VDC * vdc)
        dv = self.delta * vh
        if abs(self.delta) < 1e-3:
            self._fail(ERR_PARAM)
            return
        so, co = self.sc_old
        if p.inj_mode == 0:
            # The current is sampled in the middle of the voltage period, so the Nyquist square wave reaches it with an
            # attenuation and a delay that depend on the board.  Therefore: first difference of the current (slow torque
            # current removed) times the injection sign, low-passed in the estimated q and d axis, and the RATIO of the two,
            # r = Delta sin 2e / (Sigma + Delta cos 2e): independent of amplitude, delay and sign of the response.
            self.sq = -self.sq
            s = float(self.sq)
            da = i0[0] - self.i1[0]
            db = i0[1] - self.i1[1]
            yd = (da * co + db * so) * s
            yq = (-da * so + db * co) * s
            self.num += self.k_sq * (yq - self.num)
            self.den += self.k_den * (yd - self.den)
            self.iq_hf = self.num
            eps = 2.0 * self.num / self.den * self.k_inv if abs(self.den) > SQ_DEN_MIN else 0.0
            self.v_inj = s * vh
        else:
            # sine: q and d HF currents (high-passed: torque current removed), the correlation of the two normalised by the
            # d power gives r = Delta sin 2e / (Sigma + Delta cos 2e) - independent of the carrier phase, amplitude and delays
            self.ph += self.wh * ts
            if self.ph > TWO_PI:
                self.ph -= TWO_PI
            iq = -i0[0] * so + i0[1] * co
            idd = i0[0] * co + i0[1] * so
            h1 = iq - self.iq_lp                       # second-order high-pass (two identical one-pole sections):
            self.iq_lp += self.k_hp * h1               # a current ramp is removed, not turned into an offset
            hpq = h1 - self.iq_lp2
            self.iq_lp2 += self.k_hp * hpq
            h1 = idd - self.id_lp
            self.id_lp += self.k_hp * h1
            hpd = h1 - self.id_lp2
            self.id_lp2 += self.k_hp * hpd
            self.num += self.k_lp * (hpq * hpd - self.num)
            self.den += self.k_lp * (hpd * hpd - self.den)
            self.iq_hf = hpq
            eps = 2.0 * self.num / self.den * self.k_inv if self.den > 1e-5 else 0.0
            self.v_inj = vh * math.sin(self.ph)
        eps = clampf(eps, -1.0, 1.0)
        err = 0.5 * eps - p.cs_comp * iq_ref_now
        self.err = err
        self.errF += (TS * 200.0) * (abs(err) - self.errF)
        self.omega += self.ki * err * ts
        self.theta = wrap_pi(self.theta + (self.omega + self.kp * err) * ts)
        self.rpm = self.omega * 60.0 / (TWO_PI * p.pole_pairs)
        if abs(self.rpm) > 1.5 * p.max_rpm:        # the torque is tapered at max_rpm: this is lost control
            self._fail(ERR_SPEED)
            return
        out["theta"] = self.theta
        imax = p.iq_max
        step = p.i_slew * ts
        if not p.speed_loop:
            iq_t = clampf(p.iq_cmd, -imax, imax)
            if self.rpm * iq_t > 0.0:                 # speed limit: no more torque in the direction of rotation
                iq_t *= clampf((1.0 - abs(self.rpm) / p.max_rpm) * 5.0, 0.0, 1.0)
            self.iq_ramp += clampf(iq_t - self.iq_ramp, -step, step)
            self.id_ramp += clampf(clampf(p.id_cmd, -imax, imax) - self.id_ramp, -step, step)
            out["idq_ref"] = (self.id_ramp, self.iq_ramp)
        else:
            out["direction"] = -1 if p.speed_cmd_rpm < 0.0 else 1
        self.i2, self.i1 = self.i1, i0

    # ---- HfiStep
    def step(self, i_ab, vdc, iq_ref_now, sc_prev):
        """one control cycle; returns dict with theta, idq_ref (or None: speed loop), pulse / injection state"""
        p = self.p
        out = {"theta": self.theta, "idq_ref": (0.0, 0.0), "direction": None}
        self.reset_pi = False
        if not p.run:
            if self.state != IDLE:
                self._idle_outputs()
                self.state, self.error = IDLE, ERR_NONE
            self.omega = self.rpm = 0.0
            self.iq_ramp = self.id_ramp = 0.0
        else:
            st = self.state
            if st == IDLE:
                if p.init_detect:
                    if vdc > 8.0:
                        self._pulse_begin(SCAN)
                else:
                    self.theta = wrap_pi(p.theta_init)
                    self.theta_det = self.theta
                    self._start_run(i_ab)
                    out["theta"] = self.theta
            elif st == SCAN:
                self._pulse_step(False, i_ab, vdc, out)
            elif st == POLARITY:
                self._pulse_step(True, i_ab, vdc, out)
            elif st == RUN:
                self._track(i_ab, vdc, iq_ref_now, out)
            else:
                self.omega = self.rpm = 0.0
                out["theta"] = self.theta
        if self.state in (IDLE, FAIL, SCAN, POLARITY):
            out["idq_ref"] = (0.0, 0.0)
        self.sc_old = sc_prev
        return out


# ---------------------------------------------------------------------------
# plant + surrounding control (current PI, speed PI, voltage output with the 2-cycle delay)
# ---------------------------------------------------------------------------
class HfiSim:
    def __init__(self, par: Optional[HfiPar] = None, r=0.241, ld=102e-6, lq=132.5e-6, lam=0.0098, pole_pairs=4,
                 vdc=24.0, J=3.0e-5, B=4.6e-5, t_fric=0.0129, t_load=0.0, noise_a=0.03, theta0=1.0, sat_cs=0.0, sat_d=0.03, sample_offset=0.053, v_gain=1.0,
                 kp_i=0.2535, ki_i=633.7, kp_w=0.0141, ki_w=0.235, seed=3):
        self.par = par or HfiPar()
        self.par.pole_pairs = pole_pairs
        self.R, self.Ld, self.Lq, self.lam, self.pp, self.vdc = r, ld, lq, lam, pole_pairs, vdc
        self.J, self.B, self.Tf, self.Tl = J, B, t_fric, t_load
        self.noise = noise_a
        self.sample_offset = sample_offset         # ADC sample position relative to the middle of the voltage period [periods]
        self.v_gain = v_gain                       # effective voltage at the winding / commanded (dead time, inverter drops: ~0.65 measured with the pulses)
        self.sat_d = sat_d                         # d inductance falls by this fraction per A of +id (magnet saturation)
        self.sat_cs = sat_cs                       # saliency axis shift per q current [rad/A] (cross saturation)
        self.rng = np.random.default_rng(seed)
        self.fw = HfiFw(self.par)
        # plant state
        self.th = theta0                           # true rotor angle [rad el]
        self.w = 0.0                               # [rad/s el]
        self.id = self.iq = 0.0                    # rotor-frame currents
        self.vq_pend = (0.0, 0.0)                  # alpha/beta commanded in the previous cycle, applied now
        # controller state
        self.pid = [kp_i, ki_i, 0.0]
        self.piq = [kp_i, ki_i, 0.0]
        self.piw = [kp_w, ki_w, 0.0]
        self.sc = (0.0, 1.0)
        self.omega_cmd = 0.0
        self.vel_div = 0
        self.iq_ref_vel = 0.0
        self.k = 0
        self.fw.reset()

    # ----- plant
    def _iab(self):
        c, s = math.cos(self.th), math.sin(self.th)
        return (self.id * c - self.iq * s, self.id * s + self.iq * c)

    def _advance(self, v_ab, dur=TS):
        sub = 5
        h = dur / sub
        for _ in range(sub):
            c, s = math.cos(self.th), math.sin(self.th)
            vd = v_ab[0] * c + v_ab[1] * s
            vq = -v_ab[0] * s + v_ab[1] * c
            # saliency axis shift by cross saturation: inductances are those of an axis rotated by shift * iq
            # (modelled by rotating the applied voltage / measured current into the shifted frame)
            sh = self.sat_cs * self.iq
            if sh:
                cs_, ss_ = math.cos(sh), math.sin(sh)
                # rotor frame -> saliency frame
                vd, vq = vd * cs_ + vq * ss_, -vd * ss_ + vq * cs_
                idd, iqq = self.id * cs_ + self.iq * ss_, -self.id * ss_ + self.iq * cs_
            else:
                idd, iqq = self.id, self.iq
            ld_eff = self.Ld / max(1.0 + self.sat_d * idd, 0.3)
            did = (vd - self.R * idd + self.w * self.Lq * iqq) / ld_eff
            diq = (vq - self.R * iqq - self.w * (self.Ld * idd + self.lam)) / self.Lq
            idd += did * h
            iqq += diq * h
            if sh:
                self.id, self.iq = idd * cs_ - iqq * ss_, idd * ss_ + iqq * cs_
            else:
                self.id, self.iq = idd, iqq
            te = 1.5 * self.pp * (self.lam * self.iq + (self.Ld - self.Lq) * self.id * self.iq)
            wm = self.w / self.pp
            drive = te - self.B * wm
            tload = self.Tf + self.Tl
            if abs(wm) < 1e-3 and abs(drive) <= tload:
                wm = 0.0
            else:
                wm += (drive - math.copysign(tload, wm if abs(wm) > 1e-3 else drive)) / self.J * h
            self.w = wm * self.pp
            self.th = wrap_pi(self.th + self.w * h)

    # ----- one control cycle
    def step(self):
        fw, par = self.fw, self.par
        i_ab = self._iab()
        i_ab = (i_ab[0] + self.rng.normal(0, self.noise), i_ab[1] + self.rng.normal(0, self.noise))
        sc_prev = self.sc
        # Park with the previous cycle's angle
        idm = i_ab[0] * sc_prev[1] + i_ab[1] * sc_prev[0]
        iqm = -i_ab[0] * sc_prev[0] + i_ab[1] * sc_prev[1]
        in_hfi = bool(par.run) or fw.state != IDLE
        out = fw.step(i_ab, self.vdc, self.iq_ref_vel if par.speed_loop else fw.iq_ramp, sc_prev)
        theta = out["theta"]
        self.sc = (math.sin(theta), math.cos(theta))
        if fw.reset_pi:
            self.pid[2] = self.piq[2] = self.piw[2] = 0.0
            self.omega_cmd = fw.omega
        vlim = VLIM_PER_VDC * self.vdc
        idq_ref = out["idq_ref"]
        iq_ref = idq_ref[1]
        id_ref = idq_ref[0]
        # speed loop at 1 kHz on the HFI speed
        if fw.state == RUN and par.speed_loop:
            self.vel_div += 1
            if self.vel_div >= 20:
                self.vel_div = 0
                tgt = clampf(par.speed_cmd_rpm, -par.max_rpm, par.max_rpm) * TWO_PI / 60.0 * self.pp
                delta = tgt - self.omega_cmd
                lim = min(2000.0, 0.15 * fw.ki / self.pp) * self.pp * 1e-3      # the PLL follows a ~ 0.15 wn^2 (wn^2 = ki)
                self.omega_cmd += clampf(delta, -lim, lim)
                e = self.omega_cmd - fw.omega
                kp, ki, integ = self.piw
                i_new = integ + ki * 1e-3 * e
                o = kp * e + i_new
                lo, hi = -par.iq_max, par.iq_max
                if o > hi:
                    o = hi
                    if e < 0:
                        integ = i_new
                elif o < lo:
                    o = lo
                    if e > 0:
                        integ = i_new
                else:
                    integ = i_new
                self.piw[2] = clampf(integ, lo, hi)
                self.iq_ref_vel = o
            iq_ref = self.iq_ref_vel
            id_ref = 0.0
        # current loop
        if fw.pulse_on:
            vdq = (fw.pulse_v_now, 0.0)
        else:
            ed = id_ref - idm
            i_new = self.pid[2] + self.pid[1] * TS * ed
            vd = self.pid[0] * ed + i_new
            if vd > vlim:
                vd = vlim
                if ed < 0:
                    self.pid[2] = i_new
            elif vd < -vlim:
                vd = -vlim
                if ed > 0:
                    self.pid[2] = i_new
            else:
                self.pid[2] = i_new
            self.pid[2] = clampf(self.pid[2], -vlim, vlim)
            vq_max = math.sqrt(max(vlim * vlim - vd * vd, 0.0))
            eq = iq_ref - iqm
            i_new = self.piq[2] + self.piq[1] * TS * eq
            vq = self.piq[0] * eq + i_new
            if vq > vq_max:
                vq = vq_max
                if eq < 0:
                    self.piq[2] = i_new
            elif vq < -vq_max:
                vq = -vq_max
                if eq > 0:
                    self.piq[2] = i_new
            else:
                self.piq[2] = i_new
            self.piq[2] = clampf(self.piq[2], -vq_max, vq_max)
            vdq = (vd, vq)
        vd_tot = vdq[0] + fw.v_inj
        vab = (vd_tot * self.sc[1] - vdq[1] * self.sc[0], vd_tot * self.sc[0] + vdq[1] * self.sc[1])
        vab = (vab[0] * self.v_gain, vab[1] * self.v_gain)
        # Timing measured on the board: the current is sampled in the middle of a voltage period, the voltage commanded in
        # cycle k acts from half a cycle later for one cycle.  Until the next sample: half a cycle with the voltage of cycle
        # k-1, half a cycle with that of cycle k  ->  i[k] - i[k-1] = Ts L^-1 (v[k-2] + v[k-1]) / 2
        # (a sample offset of SAMPLE_OFFSET periods from the middle gives the measured Nyquist gain of about 10 %)
        self._advance(self.vq_pend, TS * (0.5 - self.sample_offset))
        self._advance(vab, TS * (0.5 + self.sample_offset))
        self.vq_pend = vab
        self.k += 1
        return dict(th=self.th, w=self.w, th_est=fw.theta, w_est=fw.omega, id=idm, iq=iqm, err=fw.err, state=fw.state,
                    v_inj=fw.v_inj, iq_hf=fw.iq_hf, iq_ref=iq_ref)

    def run(self, seconds: float, stride: int = 10) -> Dict[str, np.ndarray]:
        n = int(round(seconds / TS))
        keys = None
        rows: List[list] = []
        for k in range(n):
            o = self.step()
            if keys is None:
                keys = list(o.keys())
            if k % stride == 0:
                rows.append([o[kk] for kk in keys])
        arr = np.array(rows)
        d = {kk: arr[:, j] for j, kk in enumerate(keys)}
        d["t"] = np.arange(len(arr)) * stride * TS + 0.0
        return d


def angle_error_deg(est: np.ndarray, true: np.ndarray) -> np.ndarray:
    """electrical angle difference est - true in degrees, wrapped to +-180"""
    d = np.asarray(est) - np.asarray(true)
    return np.degrees((d + np.pi) % (2 * np.pi) - np.pi)
