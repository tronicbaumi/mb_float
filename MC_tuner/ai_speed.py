"""
ai_speed.py -- neural speed controller of the generated firmware (fw_template/mcf_ai_speed.c): plant model, training on
the PC, comparison with the PI, the values for the export.

    iq[k] = clamp( j * g(d, j) * out_A  +  I[k] )          I += j * KI_FACTOR * ki * ts * (model - speed)   (conditional)

    model = the wanted response: the speed command through a lag at the speed bandwidth

    d = [speed error, change of the measured speed, change of the reference]   (each limited to +-CLIP)
    j = inertia estimate / measured inertia                                    (the on-line estimator)
    g(d, j) = (N(d, log j) - N(-d, log j)) / 2        accelerating and braking are mirror images, g(0, j) = 0

N is a small network (4-8-8-1, no bias, tanh as the rational function the firmware uses).  The factor j in front is plain
physics (more inertia, more current for the same speed change), so the network only shapes the response.  The integrator
is separate: no speed error remains, noise can not accumulate, and because it works against the model it does not
fill up while the speed is still following a command (load rejection is not affected).  All speeds are electrical rad/s.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import asdict, dataclass
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

HIDDEN = 8
E_SCALE, D_SCALE = 50.0, 10.0           # rad/s of the error and of the changes per step
J_RANGE = (0.2, 6.0)                    # inertia / measured inertia the network is trained for
CLIP = 3.0                              # limit of the inputs (a saturated neuron would stop seeing the damping)
OUT_FRACTION = 0.2                      # network output 1 = this fraction of the current limit (x j)
KI_FACTOR = 4.0                         # integrator gain over the PI's Ki
# supervision (mcf_ai_speed.c)
ERR_ABS, ERR_REL, ERR_STEPS = 100.0, 0.25, 200
FLIP_LEVEL, FLIP_WINDOW, FLIP_MAX = 0.15, 100, 20
VERSION = 3                             # of the structure / training: cached weights of another one are not used
SOFT, SOFT_EPS = 0.3, 1.0e-3            # weight of |error| in the training cost
LAMBDA_DU = 15.0                        # weight of the current changes: lower = stiffer, more noise on iq
LAMBDA_DU_SLOW = 60.0                   # ... for slow speed feedback (tau_w > 4 ms: Hall, HFI): less gain


@dataclass
class Plant:
    """motor and speed loop as measured (defaults: the simulator's motor, ACT57BLF02 with its mechanics)"""
    pole_pairs: int = 4
    flux: float = 0.00928               # V*s/rad electrical
    inertia: float = 3.0081e-5          # kg*m^2
    b: float = 4.5887e-5                # N*m*s/rad
    tf: float = 0.012851                # N*m
    iq_max: float = 9.01                # A
    bandwidth_hz: float = 15.0          # speed loop (Speed tab)
    ratio: float = 6.0                  # crossover / integrator zero
    accel: float = 2000.0               # rad/s^2 mechanical: slew of the speed command
    ts: float = 1.0e-3                  # speed-loop period
    tau_i: float = 0.3e-3               # current loop
    tau_w: float = 2.2e-3               # speed feedback filter (estimator)
    noise: float = 1.5                  # speed feedback noise, rms

    def __post_init__(self):
        for n in ("flux", "inertia", "iq_max", "bandwidth_hz", "ratio", "ts"):
            v = getattr(self, n)
            if not (math.isfinite(v) and v > 0.0):
                raise ValueError(f"AI speed controller: {n} = {v} - run the motor identification first")

    @property
    def a(self) -> float:               # (rad/s el)/s per A
        return 1.5 * self.pole_pairs ** 2 * self.flux / self.inertia

    @property
    def b_el(self) -> float:            # 1/s
        return self.b / self.inertia

    @property
    def load_friction(self) -> float:   # Coulomb friction as q current
        return self.tf / (1.5 * self.pole_pairs * self.flux)

    def pi_gains(self):
        wc = 2.0 * math.pi * self.bandwidth_hz
        kp = wc / self.a
        return kp, kp * wc / self.ratio


# ------------------------------------------------------------------------------------------------ network
def act(x):
    """tanh as the firmware computes it: x (27 + x^2) / (27 + 9 x^2), limited to +-3 (where it is +-1)"""
    c = np.clip(x, -3.0, 3.0)
    s = c * c
    return c * (27.0 + s) / (27.0 + 9.0 * s)


def act_d(x):
    s = np.clip(x, -3.0, 3.0) ** 2
    return np.where(np.abs(x) < 3.0, 9.0 * (s - 9.0) ** 2 / (27.0 + 9.0 * s) ** 2, 0.0)


class Net:
    """4-8-8-1, no bias; weights in one vector = the firmware's MCF_AI_WEIGHTS: W1 (8x4), W2 (8x8), W3 (8), row by row"""
    SHAPES = ((HIDDEN, 4), (HIDDEN, HIDDEN), (1, HIDDEN))
    N = sum(r * c for r, c in SHAPES)
    MIRROR = np.array([-1.0, -1.0, -1.0, 1.0])          # d flips, log j does not

    def __init__(self, w: Optional[np.ndarray] = None, seed: int = 1):
        if w is None:
            rng = np.random.default_rng(seed)
            w = np.concatenate([(rng.standard_normal((r, c)) / math.sqrt(c)).ravel() for r, c in self.SHAPES])
            w[-HIDDEN:] *= 0.1
        self.w = np.array(w, dtype=float)

    def layers(self):
        out, k = [], 0
        for r, c in self.SHAPES:
            out.append(self.w[k:k + r * c].reshape(r, c))
            k += r * c
        return out

    def forward(self, x: np.ndarray):
        w1, w2, w3 = self.layers()
        z1 = x @ w1.T
        h1 = act(z1)
        z2 = h1 @ w2.T
        h2 = act(z2)
        return h2 @ w3[0], (x, z1, h1, z2, h2)

    def backward(self, cache, dy: np.ndarray, grad: np.ndarray) -> np.ndarray:
        """adds dL/dw to grad, returns dL/dx"""
        x, z1, h1, z2, h2 = cache
        w1, w2, w3 = self.layers()
        n1, n2 = w1.size, w2.size
        grad[n1 + n2:] += dy @ h2
        g2 = np.outer(dy, w3[0]) * act_d(z2)
        grad[n1:n1 + n2] += (g2.T @ h1).ravel()
        g1 = (g2 @ w2) * act_d(z1)
        grad[:n1] += (g1.T @ x).ravel()
        return g1 @ w1

    def step(self, x: np.ndarray):
        """g(d, log j) for x = (batch, [d0, d1, d2, log j]) and the caches"""
        y1, c1 = self.forward(x)
        y2, c2 = self.forward(x * self.MIRROR)
        return 0.5 * (y1 - y2), (c1, c2)

    def step_back(self, caches, dy: np.ndarray, grad: np.ndarray) -> np.ndarray:
        g1 = self.backward(caches[0], 0.5 * dy, grad)
        g2 = self.backward(caches[1], -0.5 * dy, grad)
        return g1 + g2 * self.MIRROR

    def features(self, x: np.ndarray) -> np.ndarray:
        """d g / d W3 (what the on-line trim of the last layer multiplies)"""
        _y, (c1, c2) = self.step(x)
        return 0.5 * (c1[4] - c2[4])


class Adam:
    def __init__(self, n: int, lr: float):
        self.lr, self.m, self.v, self.t = lr, np.zeros(n), np.zeros(n), 0

    def __call__(self, w: np.ndarray, g: np.ndarray, lr_scale: float = 1.0):
        self.t += 1
        self.m = 0.9 * self.m + 0.1 * g
        self.v = 0.99 * self.v + 0.01 * g * g
        mh, vh = self.m / (1.0 - 0.9 ** self.t), self.v / (1.0 - 0.99 ** self.t)
        w -= self.lr * lr_scale * mh / (np.sqrt(vh) + 1e-8)


def out_amps(p: Plant) -> float:
    return OUT_FRACTION * p.iq_max


# ------------------------------------------------------------------------------------------------ training
def _imitate(net: Net, p: Plant, rng, iters: int = 1500):
    """start from the P part of the PI (the integrator and the inertia factor are outside the network)"""
    kp = p.pi_gains()[0]
    opt = Adam(net.N, 0.01)
    for it in range(iters):
        n = 256
        x = np.empty((n, 4))
        x[:, 0] = rng.standard_normal(n) * rng.choice([0.1, 0.5, 2.0], n)
        x[:, 1:3] = rng.standard_normal((n, 2)) * rng.choice([0.1, 0.5, 1.0], (n, 1))
        x[:, :3] = np.clip(x[:, :3], -CLIP, CLIP)
        x[:, 3] = rng.uniform(math.log(J_RANGE[0]), math.log(J_RANGE[1]), n)
        want = np.clip(kp * E_SCALE * x[:, 0] / out_amps(p), -1.5, 1.5)
        y, caches = net.step(x)
        g = np.zeros(net.N)
        net.step_back(caches, 2.0 * (y - want) / n, g)
        opt(net.w, g, 1.0 - 0.9 * it / iters)


def _episodes(p: Plant, rng, batch: int, steps: int) -> dict:
    """random mechanics, references and load steps of one training batch"""
    t = np.arange(steps)[:, None]
    j = np.exp(rng.uniform(math.log(J_RANGE[0]), math.log(J_RANGE[1]), batch))
    ramp = p.accel * p.pole_pairs * p.ts * rng.uniform(0.3, 1.0, batch)
    size = rng.standard_normal((2, batch)) * rng.choice([15.0, 60.0, 200.0, 600.0], (2, batch))
    at = np.stack([rng.integers(5, 30, batch), rng.integers(steps // 2, steps - 80, batch)])
    r = sum(np.sign(size[k]) * np.minimum(np.maximum(t - at[k], 0) * ramp, np.abs(size[k])) for k in range(2))
    load = rng.uniform(-0.05, 0.05, batch) * p.iq_max + 0.0 * t
    t_l = rng.integers(steps // 5, steps - 60, batch)
    load = load + (t >= t_l) * rng.uniform(-0.3, 0.3, batch) * p.iq_max * (rng.random(batch) < 0.7)
    return dict(j=j, a=p.a / j, b=p.b_el / j, r=r, load=load,
                lim=p.iq_max * rng.uniform(0.2, 1.0, batch),
                beta=1.0 - np.exp(-p.ts / rng.uniform(0.5 * p.tau_w, min(3.0 * p.tau_w, p.tau_w + 4.5e-3), batch)),
                alpha=p.ts / (p.ts + p.tau_i),
                noise=rng.standard_normal((steps, batch)) * p.noise * rng.uniform(0.0, 4.0, batch),
                jerr=rng.standard_normal(batch) * 0.15)


def _reference_model(p: Plant, r: np.ndarray) -> np.ndarray:
    """wanted response: a first-order lag at the speed bandwidth (no overshoot)"""
    k = 1.0 - math.exp(-2.0 * math.pi * p.bandwidth_hz * p.ts)
    out = np.empty_like(r)
    y = np.zeros(r.shape[1])
    for i in range(r.shape[0]):
        out[i] = y
        y = y + k * (r[i] - y)
    return out


def smoothing(p: Plant) -> float:
    return LAMBDA_DU_SLOW if p.tau_w > 4.0e-3 else LAMBDA_DU


def _lagged(x: np.ndarray, k: float) -> np.ndarray:
    out = np.empty_like(x)
    y = np.zeros(x.shape[1])
    for i in range(x.shape[0]):
        y = y + k * (x[i] - y)
        out[i] = y
    return out


def rollout_grad(net: Net, p: Plant, ep: dict, lam_du: Optional[float] = None):
    """cost of one batch through the simulated loop and its gradient (backpropagation through time)"""
    lam_du = smoothing(p) if lam_du is None else lam_du
    steps, batch = ep["r"].shape
    a, b, beta, alpha, lim, ts = ep["a"], ep["b"], ep["beta"], ep["alpha"], ep["lim"], p.ts
    imax, om = p.iq_max, out_amps(p)
    target = _reference_model(p, ep["r"])
    seen = _lagged(target, 1.0 - math.exp(-p.ts / p.tau_w))    # the model as the speed feedback would report it
    lj = np.log(ep["j"]) + ep["jerr"]                  # what the estimator will give
    jh = np.exp(lj)
    kit = KI_FACTOR * p.pi_gains()[1] * ts * jh
    w, wm = np.zeros(batch), np.zeros(batch)
    i, u, integ = (ep["load"][0].copy() for _ in range(3))
    y_prev, r_prev = ep["noise"][0].copy(), np.zeros(batch)
    tape = []
    cost, norm, scale = 0.0, 1.0 / (steps * batch), 30.0     # scale: rad/s of one cost unit
    for k in range(steps):
        y = wm + ep["noise"][k]
        r = ep["r"][k]
        raw_d = np.stack([(r - y) / E_SCALE, (y - y_prev) / D_SCALE, (r - r_prev) / D_SCALE], axis=1)
        x = np.concatenate([np.clip(raw_d, -CLIP, CLIP), lj[:, None]], axis=1)
        o, caches = net.step(x)
        e = seen[k] - y
        i_try = integ + kit * e
        raw = jh * om * o + i_try
        un = np.clip(raw, -lim, lim)
        # conditional integration (anti-windup), as PiStep
        take = ~(((raw > lim) & (e > 0)) | ((raw < -lim) & (e < 0)))
        i_new = np.where(take, i_try, integ)
        integ_next = np.clip(i_new, -lim, lim)
        i = i + alpha * (un - i)
        w = w + ts * (a * (i - ep["load"][k]) - b * w)
        wm = wm + beta * (w - wm)
        err = (w - target[k]) / scale
        du = (un - u) / (imax * jh)                    # current change per inertia: the same speed effect
        soft = np.sqrt(err * err + SOFT_EPS)           # keeps small left-over errors expensive: fast settling
        cost += float(np.sum(err * err + SOFT * soft) + lam_du * np.sum(du * du) * 100.0) * norm
        tape.append((caches, np.abs(raw) < lim, take, np.abs(i_new) < lim, np.abs(raw_d) < CLIP,
                     err * (2.0 + SOFT / soft), du))
        u, integ, y_prev, r_prev = un, integ_next, y, r

    g = np.zeros(net.N)
    g_w, g_wm, g_i, g_u, g_int, g_yp = (np.zeros(batch) for _ in range(6))     # dL / d(state after step k)
    for k in range(steps - 1, -1, -1):
        caches, free, take, int_free, inside, gerr, du = tape[k]
        d_du = 2.0 * lam_du * 100.0 * du * norm / (imax * jh)
        g_w = g_w + gerr * norm / scale
        g_w = g_w + beta * g_wm                        # wm_new = wm + beta (w_new - wm)
        g_wm = (1.0 - beta) * g_wm
        g_i = g_i + ts * a * g_w                       # w_new = w + ts (a (i_new - load) - b w)
        g_w = (1.0 - ts * b) * g_w
        g_un = g_u + alpha * g_i + d_du                # i_new = i + alpha (un - i)
        g_i = (1.0 - alpha) * g_i
        g_u = -d_du                                    # the previous iq only appears in the cost
        g_raw = g_un * free
        g_inew = g_int * int_free                      # integ_next = clip(i_new)
        g_itry = g_raw + g_inew * take                 # raw = .. + i_try ; i_new = i_try or integ
        g_int = g_inew * ~take + g_itry                # i_try = integ + kit e
        gx = net.step_back(caches, jh * om * g_raw, g)[:, :3] * inside
        g_e = kit * g_itry                             # e = r - y
        g_y = -g_e - gx[:, 0] / E_SCALE + gx[:, 1] / D_SCALE + g_yp
        g_yp = -gx[:, 1] / D_SCALE
        g_wm = g_wm + g_y                              # y = wm + noise
    return cost, g


def train(p: Plant, seed: int = 1, iters: int = 900, batch: int = 128, steps: int = 300,
          log: Callable[[str], None] = lambda s: None) -> Net:
    """deterministic for a given plant and seed"""
    rng = np.random.default_rng(seed)
    net = Net(seed=seed)
    log("AI speed controller: start from the PI law ...")
    _imitate(net, p, rng)
    opt = Adam(net.N, 0.006)
    best, best_w = math.inf, net.w.copy()
    check = _episodes(p, np.random.default_rng(seed + 100), 256, steps)
    for it in range(iters):
        _c, g = rollout_grad(net, p, _episodes(p, rng, batch, steps))
        n = float(np.linalg.norm(g))
        if not math.isfinite(n):
            net.w[:] = best_w
            continue
        if n > 1.0:
            g /= n
        opt(net.w, g, 0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * it / iters)))
        if it % 50 == 0 or it == iters - 1:
            cost = rollout_grad(net, p, check)[0]
            if cost < best:
                best, best_w = cost, net.w.copy()
            if it % 150 == 0 or it == iters - 1:
                log(f"  iteration {it:4d}: cost {cost:.4f} (best {best:.4f})")
    net.w[:] = best_w
    return net


# ------------------------------------------------------------------------------------------------ on-line estimator
class Estimator:
    """inertia from the speed changes and iq (the firmware runs the same arithmetic).

    The controller reacts to the speed noise, so iq and the speed are correlated even without any real acceleration.
    The inertia is therefore found with the COMMANDED speed ramps as the instrument: a = E[z acc] / E[z iq], z = the
    change of the command, filtered like the two signals.  No ramp, no update."""

    def __init__(self, p: Plant):
        self.p = p
        self.a_hat = p.a
        self.y_prev = self.r_prev = None
        self.u_prev = 0.0
        self.i_lag = 0.0
        self.f = [[0.0, 0.0] for _ in range(3)]          # (low-pass, high-pass state) of acc, iq, command change
        self.s_zi = self.s_za = 0.0

    def _band(self, n: int, v: float) -> float:
        s = self.f[n]
        s[0] += 0.08 * (v - s[0])
        s[1] += 0.02 * (s[0] - s[1])
        return s[0] - s[1]                               # a constant load drops out

    def step(self, r: float, y: float, u: float):
        """u: the iq command of THIS step (it acts on the speed measured at the next one)"""
        p = self.p
        if self.y_prev is None:
            self.y_prev, self.r_prev = y, r
        acc = (y - self.y_prev) / p.ts
        dr = (r - self.r_prev) / p.ts
        self.y_prev, self.r_prev = y, r
        lag = 1.0 - math.exp(-p.ts / p.tau_w)            # iq and command through the lag of the speed feedback
        self.i_lag += lag * (self.u_prev - self.i_lag)
        self.u_prev = u
        ab, ib, zb = self._band(0, acc), self._band(1, self.i_lag), self._band(2, dr)
        if abs(zb) > 0.02 * p.accel * p.pole_pairs:
            self.s_zi = 0.998 * self.s_zi + zb * ib
            self.s_za = 0.998 * self.s_za + zb * ab
            if self.s_zi > 0.02 * p.accel * p.pole_pairs * 0.02 * p.iq_max * 20.0:
                a = self.s_za / self.s_zi
                a = min(max(a, p.a / J_RANGE[1]), p.a / J_RANGE[0])
                self.a_hat += 0.03 * (a - self.a_hat)

    @property
    def log_j(self) -> float:
        return math.log(self.p.a / self.a_hat)


# ------------------------------------------------------------------------------------------------ controllers, validation
class PiController:
    def __init__(self, p: Plant, schedule: bool = False):
        self.p, self.schedule, self.integ = p, schedule, 0.0
        self.est = Estimator(p)

    def step(self, r: float, y: float, lim: float) -> float:
        kp, ki = self.p.pi_gains()
        if self.schedule:
            k = self.p.a / self.est.a_hat
            kp, ki = kp * k, ki * k
        e = r - y
        i = self.integ + ki * self.p.ts * e
        out = kp * e + i
        if out > lim:
            out, i = lim, (i if e < 0 else self.integ)
        elif out < -lim:
            out, i = -lim, (i if e > 0 else self.integ)
        self.integ = min(max(i, -lim), lim)
        self.est.step(r, y, out)
        return out


class AiController:
    """the controller as the firmware runs it (mcf_ai_speed.c); trim = on-line adjustment of the last layer"""
    TRIM_GAIN, TRIM_LEAK, TRIM_LIMIT = 4.0e-3, 5.0e-4, 0.3

    def __init__(self, p: Plant, net: Net, trim: bool = False):
        self.p, self.net, self.trim = p, Net(net.w), trim
        self.w3_0 = self.net.w[-HIDDEN:].copy()
        self.integ = self.ym = self.yml = 0.0
        self.y_prev = self.r_prev = None
        self.est = Estimator(p)
        self.fallback = False
        self.u_prev = 0.0
        self.err_count = self.flips = self.window = self.du_sign = 0
        self.pi_integ = 0.0

    def _supervise(self, y: float, u: float, limited: bool):
        """mcf_ai_speed.c Supervise"""
        band = max(ERR_REL * abs(self.yml), ERR_ABS)
        err = self.yml - y
        excused = limited and u * err >= 0.0       # at the current limit and pushing the right way
        self.err_count = self.err_count + 1 if (not excused and abs(err) > band) else 0
        du = u - self.u_prev
        if abs(du) > FLIP_LEVEL * self.p.iq_max:
            s = 1 if du > 0 else -1
            self.flips += s != self.du_sign
            self.du_sign = s
        self.window += 1
        if self.window >= FLIP_WINDOW:
            self.window = self.flips = 0
        if self.err_count >= ERR_STEPS or self.flips > FLIP_MAX or not math.isfinite(u):
            self.fallback = True

    def _pi(self, r: float, y: float, lim: float) -> float:
        kp, ki = self.p.pi_gains()
        e = r - y
        i = self.pi_integ + ki * self.p.ts * e
        u = kp * e + i
        if u > lim:
            u, i = lim, (i if e < 0 else self.pi_integ)
        elif u < -lim:
            u, i = -lim, (i if e > 0 else self.pi_integ)
        self.pi_integ = min(max(i, -lim), lim)
        return u

    def step(self, r: float, y: float, lim: float) -> float:
        p = self.p
        if self.y_prev is None:
            self.y_prev, self.r_prev, self.ym, self.yml = y, r, y, y
        if self.fallback:
            u = self._pi(r, y, lim)
            self.integ = u
            self.ym += (1.0 - math.exp(-2.0 * math.pi * p.bandwidth_hz * p.ts)) * (r - self.ym)
            self.y_prev, self.r_prev, self.u_prev = y, r, u
            self.est.step(r, y, u)
            return u
        d = np.clip([(r - y) / E_SCALE, (y - self.y_prev) / D_SCALE, (r - self.r_prev) / D_SCALE], -CLIP, CLIP)
        x = np.array([[*d, self.est.log_j]])
        j = math.exp(self.est.log_j)
        self.yml += (1.0 - math.exp(-p.ts / p.tau_w)) * (self.ym - self.yml)
        e = self.yml - y
        i_try = self.integ + j * KI_FACTOR * p.pi_gains()[1] * p.ts * e
        raw = j * out_amps(p) * float(self.net.step(x)[0][0]) + i_try
        u = min(max(raw, -lim), lim)
        if (raw > lim and e > 0) or (raw < -lim and e < 0):
            i_try = self.integ
        self.integ = min(max(i_try, -lim), lim)
        if self.trim:
            # reference model on the command; more current gives more speed, so (model - speed) is the direction
            w3 = self.net.w[-HIDDEN:]
            if abs(raw) < lim and abs(r - self.r_prev) + abs(self.ym - r) > 0.5:       # excited, not at the limit
                em = min(max((self.ym - y) / E_SCALE, -1.0), 1.0)
                w3 += self.TRIM_GAIN * em * self.net.features(x)[0] - self.TRIM_LEAK * (w3 - self.w3_0)
                span = self.TRIM_LIMIT * max(float(np.max(np.abs(self.w3_0))), 0.1)
                np.clip(w3, self.w3_0 - span, self.w3_0 + span, out=w3)
        self._supervise(y, u, raw <= -lim or raw >= lim)
        self.pi_integ = min(max(u - p.pi_gains()[0] * (r - y), -lim), lim)
        self.ym += (1.0 - math.exp(-2.0 * math.pi * p.bandwidth_hz * p.ts)) * (r - self.ym)
        self.y_prev, self.r_prev, self.u_prev = y, r, u
        self.est.step(r, y, u)
        return u


def simulate(p: Plant, ctl, j: float, r_cmd: np.ndarray, load: np.ndarray, lim: Optional[float] = None, seed: int = 5):
    """closed loop with inertia j x measured; r_cmd is slewed like the firmware does.  Returns ref, speed, iq"""
    rng = np.random.default_rng(seed)
    a, b = p.a / j, p.b_el / j
    beta, alpha = 1.0 - math.exp(-p.ts / p.tau_w), p.ts / (p.ts + p.tau_i)
    lim = p.iq_max if lim is None else lim
    step = p.accel * p.pole_pairs * p.ts
    w = wm = 0.0
    i = float(load[0])
    r = 0.0
    n = len(r_cmd)
    out_r, out_w, out_u = np.empty(n), np.empty(n), np.empty(n)
    for k in range(n):
        r += min(max(r_cmd[k] - r, -step), step)
        y = wm + p.noise * rng.standard_normal()
        u = ctl.step(r, y, lim)
        i += alpha * (u - i)
        w += p.ts * (a * (i - load[k]) - b * w)
        wm += beta * (w - wm)
        out_r[k], out_w[k], out_u[k] = r, w, u
    return out_r, out_w, out_u


def evaluate(p: Plant, make: Callable[[], object], j: float, seed: int = 5) -> Dict[str, float]:
    """one controller at inertia j: after some excitation, a speed step, a load step and a large step at the limit"""
    ts = p.ts
    base = 300.0

    def seg(seconds, value):
        return np.full(int(seconds / ts), float(value))

    warm = np.concatenate([seg(0.4, base)] + [seg(0.25, base + s) for s in (60, -60, 60, -60, 0)] + [seg(0.4, base)])
    up, down = seg(0.8, base + 100.0), seg(0.8, base)
    loaded = seg(0.8, base)
    big = np.concatenate([seg(1.2, base + 700.0), seg(1.2, base)])
    r_cmd = np.concatenate([warm, up, down, loaded, loaded, big])
    load = np.full(len(r_cmd), p.load_friction)
    k_up = len(warm)
    k_load = k_up + len(up) + len(down)
    k_off = k_load + len(loaded)
    k_big = k_off + len(loaded)
    load[k_load:k_off] += 0.2 * p.iq_max
    ctl = make()
    r, w, u = simulate(p, ctl, j, r_cmd, load, seed=seed)

    def overshoot(k0, k1, size):
        s = w[k0:k1]
        t = r_cmd[k0]
        peak = (s.max() - t) if size > 0 else (t - s.min())
        return max(0.0, 100.0 * peak / abs(size))

    def settle(k0, k1, band):
        bad = np.nonzero(np.abs(w[k0:k1] - r_cmd[k0:k1]) > band)[0]
        return 0.0 if len(bad) == 0 else (bad[-1] + 1) * ts

    tail = w[k_up - 200:k_up] - r[k_up - 200:k_up]
    return dict(overshoot=max(overshoot(k_up, k_up + len(up), 100.0), overshoot(k_up + len(up), k_load, -100.0)),
                settle=settle(k_up, k_up + len(up), 5.0),
                dip=float(np.max(np.abs(w[k_load:k_big] - base))),
                recover=settle(k_load, k_off, 5.0),
                big_overshoot=overshoot(k_big, k_big + len(big) // 2, 700.0),
                ripple=float(np.std(tail)), iq_noise=float(np.std(u[k_up - 200:k_up])), offset=float(abs(np.mean(tail))),
                max_err=float(np.max(np.abs(w - r))),
                j_est=float(math.exp(ctl.est.log_j)))


def compare(p: Plant, net: Net, inertias=(0.3, 1.0, 3.0, 5.0)) -> List[dict]:
    makers = (("PI", lambda: PiController(p)), ("PI scheduled", lambda: PiController(p, schedule=True)),
              ("AI", lambda: AiController(p, net)))
    return [dict(j=j, name=name, **evaluate(p, make, j)) for j in inertias for name, make in makers]


def report(rows: List[dict]) -> str:
    head = (f"{'inertia':>7}  {'controller':<13}{'overshoot':>10}{'settle':>8}{'load dip':>10}{'recover':>9}"
            f"{'offset':>8}{'at limit':>10}{'ripple':>8}{'iq noise':>9}{'J est':>7}")
    units = f"{'x meas.':>7}  {'':<13}{'%':>10}{'ms':>8}{'rad/s':>10}{'ms':>9}{'rad/s':>8}{'%':>10}{'rad/s':>8}{'A rms':>9}{'x':>7}"
    out = [head, units]
    for n, r in enumerate(rows):
        if n and r["j"] != rows[n - 1]["j"]:
            out.append("")
        out.append(f"{r['j']:>7g}  {r['name']:<13}{r['overshoot']:>10.1f}{1e3 * r['settle']:>8.0f}{r['dip']:>10.1f}"
                   f"{1e3 * r['recover']:>9.0f}{r['offset']:>8.2f}{r['big_overshoot']:>10.1f}{r['ripple']:>8.2f}{r['iq_noise']:>9.3f}{r['j_est']:>7.2f}")
    return "\n".join(out)


def stable(row: dict) -> bool:
    return row["ripple"] < 8.0 and row["offset"] < 3.0 and row["max_err"] < 500.0 and math.isfinite(row["max_err"])


def traces(p: Plant, weights: Sequence[float], j: float = 1.0) -> dict:
    """PI and network at inertia j x measured for the plot: speed step up / down, then a load step"""
    def seg(seconds, value):
        return np.full(int(seconds / p.ts), float(value))

    r_cmd = np.concatenate([seg(0.5, 300), seg(0.25, 360), seg(0.25, 240), seg(0.25, 300), seg(0.5, 300), seg(0.5, 400),
                            seg(0.6, 400)])
    load = np.full(len(r_cmd), p.load_friction)
    load[-len(seg(0.6, 0)) + 100:] += 0.2 * p.iq_max
    r, w_pi, u_pi = simulate(p, PiController(p), j, r_cmd, load)
    _r, w_ai, u_ai = simulate(p, AiController(p, Net(np.array(weights))), j, r_cmd, load)
    start = int(0.45 / p.ts)                                 # after the start of the simulation
    cut = lambda a: [round(float(v), 3) for v in a[start:]]
    return dict(j=j, t_ms=[round(1e3 * p.ts * k, 1) for k in range(len(r_cmd) - start)], ref=cut(r), pi=cut(w_pi),
                ai=cut(w_ai), iq_pi=cut(u_pi), iq_ai=cut(u_ai))


# ------------------------------------------------------------------------------------------------ export
MODE_MACRO = "MCF_AI_ENABLE"
WEIGHTS_MACRO = "MCF_AI_WEIGHTS"
TAU_W_SENSOR = 6.0e-3                   # s: speed feedback of the Hall sensors / HFI (the estimator: its filter pole)
CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai_speed_cache.json")
GATE_INERTIAS = (0.3, 1.0, 3.0, 5.0)


def cache_key(p: Plant) -> str:
    data = {k: float(f"{v:.4g}") for k, v in asdict(p).items()}
    data.update(version=VERSION, lam=smoothing(p))
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:20]


def gate(rows: List[dict]) -> List[str]:
    """why this network must not be exported (empty: it is at least as good as the PI in every case)"""
    pi = {r["j"]: r for r in rows if r["name"] == "PI"}
    bad = []
    for r in (r for r in rows if r["name"] == "AI"):
        ref, at = pi[r["j"]], f"inertia {r['j']:g} x"
        if not stable(r):
            bad.append(f"{at}: not stable")
        if r["overshoot"] > ref["overshoot"] + 2.0:
            bad.append(f"{at}: overshoot {r['overshoot']:.0f} % (PI {ref['overshoot']:.0f} %)")
        if r["dip"] > 1.05 * ref["dip"]:
            bad.append(f"{at}: load dip {r['dip']:.0f} rad/s (PI {ref['dip']:.0f})")
    return bad


def train_cached(p: Plant, log: Callable[[str], None] = lambda s: None, cache: Optional[str] = CACHE_FILE) -> dict:
    """{weights, rows, problems, key, cached}: trained now, or taken from the cache"""
    key = cache_key(p)
    store = {}
    if cache and os.path.isfile(cache):
        try:
            with open(cache, encoding="utf-8") as fh:
                store = json.load(fh)
        except (OSError, ValueError):
            store = {}
    hit = store.get(key)
    if hit and len(hit.get("weights", ())) == Net.N:
        log("AI speed controller: trained weights of these values taken from the cache")
        return dict(hit, key=key, cached=True)
    log(f"AI speed controller: training for inertia {p.inertia * 1e6:.2f}e-6 kg*m^2, {p.bandwidth_hz:g} Hz, "
        f"current limit {p.iq_max:.2f} A (about a minute) ...")
    net = train(p, log=log)
    rows = compare(p, net, GATE_INERTIAS)
    result = dict(weights=[float(v) for v in net.w], rows=rows, problems=gate(rows))
    log(report(rows))
    if cache:
        store[key] = result
        while len(store) > 12:
            store.pop(next(iter(store)))
        with open(cache, "w", encoding="utf-8") as fh:
            json.dump(store, fh)
    return dict(result, key=key, cached=False)


def firmware_values(p: Plant, weights: Sequence[float]) -> Dict[str, object]:
    """the macros of mcf_config_mK.h"""
    return {MODE_MACRO: 1.0, WEIGHTS_MACRO: [float(v) for v in weights], "MCF_AI_A": p.a,
            "MCF_AI_KI": KI_FACTOR * p.pi_gains()[1], "MCF_AI_OUT_A": out_amps(p),
            "MCF_AI_KMODEL": 1.0 - math.exp(-2.0 * math.pi * p.bandwidth_hz * p.ts),
            "MCF_AI_KLAG": 1.0 - math.exp(-p.ts / p.tau_w), "MCF_AI_TRIM": 0.0}


def export_rows(on: bool, tab: str = "Speed loop tab") -> List[tuple]:
    """(name, value_text, unit, source, macro, number) rows of the export table; the weights come at the generation"""
    return [("Speed controller", "1" if on else "0", "", f"{tab}: {'AI (trained when generating)' if on else 'PI'}",
             MODE_MACRO, 1.0 if on else 0.0)]


if __name__ == "__main__":
    import time
    plant = Plant()
    t0 = time.time()
    trained = train(plant, log=print)
    print(f"trained in {time.time() - t0:.0f} s\n")
    print(report(compare(plant, trained)))
