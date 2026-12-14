"""
Generates the figures of docs/ALGORITHMS.md into docs/img/ (block diagrams, measurement data, algorithm results).

  python docs/make_algorithm_figures.py

Real board data come from dev/logs and hw_out (ACT57BLF02, industrial outrunner 7 pp and 3110 drone motor measured with the
tool); everything that needs a controlled experiment (closed-loop fits, PLL scan, cogging with / without compensation) is taken
from the simulator of mc_tuner_core.SimBackend and is labelled as such.
"""
from __future__ import annotations

import math
import os
import re
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
import mc_tuner_core as core                                    # noqa: E402
from mc_tuner_core import FW                                    # noqa: E402
sys.modules.setdefault("pi_tuner_core", core)    # logs in dev/logs were pickled when the module was called pi_tuner_core

OUT = os.path.join(HERE, "img")
os.makedirs(OUT, exist_ok=True)
C = dict(blue="#cfe3ff", green="#d5f0d5", orange="#ffe3c2", grey="#e6e6e6", red="#ffd1d1", violet="#e5d8f5", line="#333333")
plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.25, "figure.dpi": 110, "savefig.dpi": 130,
                     "axes.spines.top": False, "axes.spines.right": False})


# --------------------------------------------------------------------------------------------------- block diagram helpers
def canvas(w, h, title=None):
    fig = plt.figure(figsize=(w, h))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis("off")
    if title:
        ax.text(0.15, h - 0.25, title, fontsize=11, fontweight="bold", va="top")
    return fig, ax


def box(ax, x, y, w, h, text, fc="blue", fs=8.5, bold=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08", fc=C[fc], ec=C["line"], lw=1.0))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, fontweight="bold" if bold else "normal")
    return (x, y, w, h)


def arrow(ax, p, q, text=None, dy=0.1, rad=0.0, fs=7.5, ls="-", dx=0.0, ha="center"):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=9, lw=1.0, color=C["line"], ls=ls,
                                 connectionstyle=f"arc3,rad={rad}"))
    if text:
        ax.text((p[0] + q[0]) / 2 + dx, (p[1] + q[1]) / 2 + dy, text, ha=ha, va="bottom", fontsize=fs, color="#222")


def right(b):
    return (b[0] + b[2], b[1] + b[3] / 2)


def left(b):
    return (b[0], b[1] + b[3] / 2)


def top(b):
    return (b[0] + b[2] / 2, b[1] + b[3])


def bottom(b):
    return (b[0] + b[2] / 2, b[1])


def save(fig, name):
    path = os.path.join(OUT, name)
    fig.savefig(path)
    plt.close(fig)
    print("  ", name)


# --------------------------------------------------------------------------------------------------- 1. system overview
def fig_overview():
    fig, ax = canvas(11.5, 5.2, "System: what runs where")
    pc = box(ax, 0.2, 0.6, 3.6, 3.9, "", "grey")
    ax.text(2.0, 4.25, "PC: MC_tuner / mc_tuner_core", ha="center", fontsize=9, fontweight="bold")
    s1 = box(ax, 0.4, 3.2, 3.2, 0.7, "excite: square-wave current / speed\nsteps, DC ramps, I-f drag", "blue")
    s2 = box(ax, 0.4, 2.3, 3.2, 0.7, "capture (scope buffer) and\nread / write variables", "blue")
    s3 = box(ax, 0.4, 1.4, 3.2, 0.7, "identify: regression, closed-loop\nfit, demodulation", "green")
    s4 = box(ax, 0.4, 0.7, 3.2, 0.55, "design: Kp, Ki, filters, tables", "green")
    for a, b in ((s1, s2), (s2, s3), (s3, s4)):
        arrow(ax, bottom(a), top(b))
    ser = box(ax, 4.3, 2.0, 1.5, 1.2, "X2Cscope\nUART 115200\n(no firmware\nchange per test)", "orange")
    arrow(ax, (3.8, 2.6), left(ser), "ELF symbols", dy=0.12, fs=7)
    fw = box(ax, 6.3, 0.6, 3.1, 3.9, "", "grey")
    ax.text(7.85, 4.25, "dsPIC33AK128MC106: harness firmware", ha="center", fontsize=9, fontweight="bold")
    f1 = box(ax, 6.5, 3.2, 2.7, 0.7, "test harness: sqwave perturbation,\ncommutation override, guard key", "orange")
    f2 = box(ax, 6.5, 2.3, 2.7, 0.7, "current PI (20 kHz) + speed PI (1 kHz)", "blue")
    f3 = box(ax, 6.5, 1.4, 2.7, 0.7, "BEMF PLL estimator, I-f startup,\ncogging feedforward", "blue")
    f4 = box(ax, 6.5, 0.7, 2.7, 0.55, "ADC, SVM / PWM, protections", "red")
    for a, b in ((f1, f2), (f2, f3), (f3, f4)):
        arrow(ax, bottom(a), top(b))
    arrow(ax, right(ser), (6.3, 2.6), "read / write /\nscope data", dy=0.1, fs=7)
    mot = box(ax, 9.8, 1.6, 1.5, 1.6, "motor\n(unknown)\n+ MCLV-48V-\n300W", "violet")
    arrow(ax, (9.4, 1.0), (9.8, 2.0), "u, i", dy=-0.05)
    ax.text(5.75, 0.25, "all values are SI; every test has a safety watch (current, bus voltage, speed, fault) and a safe-state exit",
            ha="center", fontsize=8, style="italic")
    save(fig, "alg_01_overview.png")


# --------------------------------------------------------------------------------------------------- 2. current loop model
def fig_current_model():
    fig, ax = canvas(11.5, 4.6, "Current loop and the plant that is identified")
    sp = (0.2, 2.0)
    s = box(ax, 0.9, 1.65, 0.5, 0.7, "+", "grey", fs=11)
    ax.text(0.2, 2.05, "i*", fontsize=9)
    pi = box(ax, 1.9, 1.5, 2.2, 1.0, "PI\nKp + Ki/s", "blue", bold=True)
    dly = box(ax, 4.6, 1.5, 1.7, 1.0, "delay Td\n(PWM, 1.5 Ts)", "orange")
    dt = box(ax, 6.8, 1.5, 1.7, 1.0, "dead-time /\nsemiconductor\ndrop  Vph*clip(i/k)", "red", fs=7.5)
    rl = box(ax, 9.0, 1.5, 2.2, 1.0, "winding\n1/(R + sL)", "violet", bold=True)
    arrow(ax, (0.35, 2.0), left(s))
    arrow(ax, right(s), left(pi), "e", dy=0.05)
    arrow(ax, right(pi), left(dly), "v", dy=0.05)
    arrow(ax, right(dly), left(dt))
    arrow(ax, right(dt), left(rl), "v - dv", dy=0.05, fs=7)
    ax.text(10.1, 3.2, "- e_bemf (omega * flux)", ha="center", fontsize=8)
    arrow(ax, (10.1, 3.15), (10.1, 2.52))
    arrow(ax, (11.25, 2.0), (11.45, 2.0))
    ax.text(11.15, 2.15, "i", fontsize=9)
    ax.plot([11.3, 11.3, 1.15, 1.15], [2.0, 0.7, 0.7, 1.64], color=C["line"], lw=1.0)
    arrow(ax, (1.15, 1.2), (1.15, 1.64))
    ax.text(6.3, 0.45, "ADC, 1 sample", ha="center", fontsize=8)
    ax.text(0.2, 3.95, "design: pole-zero cancellation  Kp = 2 pi BW L,  Ki = 2 pi BW R   ->   closed loop = 1 / (1 + s / (2 pi BW))",
            fontsize=9)
    ax.text(0.2, 0.15, "measured: v (PI output), i (current), i* ; identified: R, L, Td, dead-time knee k and drop Vph, (kb for a moving rotor)",
            fontsize=8, style="italic")
    save(fig, "alg_02_current_loop_model.png")


# --------------------------------------------------------------------------------------------------- 3. R/L step data
def fig_rl_step():
    f = os.path.join(ROOT, "hw_out", "autotune_d_1794642979.csv")
    d = np.genfromtxt(f, delimiter=",", names=True)
    t = d["t_s"] * 1e3
    sp, i, v = d["mcfctlidqCmdd"], d["mcfmeasidqd"], d["mcfctlvdqd"]
    dt = float(np.median(np.diff(d["t_s"])))
    res = core.identify_rl(dt, i, v, delay_s=1.5 * core.TS)
    k = np.arange(len(i), dtype=float)
    vd = np.interp(k - 1.5 * core.TS / dt, k, v)
    didt = np.zeros_like(i)
    didt[1:-1] = (i[2:] - i[:-2]) / (2 * dt)
    model = res.r * i + res.l * didt + (np.mean(vd - res.r * i - res.l * didt))
    fig, ax = plt.subplots(3, 1, figsize=(8.8, 7.0), sharex=True)
    ax[0].plot(t, sp, "--", color="#888", label="reference i*")
    ax[0].plot(t, i, color="#d62728", label="measured i (d axis)")
    ax[0].set_ylabel("A")
    ax[0].legend(loc="lower right")
    ax[0].set_title("Real board data: d-axis current step (rotor locked, ACT57BLF02, 24 V)")
    ax[1].plot(t, v, color="#1f77b4", label="PI output v (measured)")
    ax[1].plot(t, vd * 0 + model, color="#2ca02c", lw=1.2, label=f"model R i + L di/dt + c   (R = {res.r:.3f} ohm, L = {res.l * 1e6:.0f} uH)")
    ax[1].set_ylabel("V")
    ax[1].legend(loc="lower right")
    ax[2].plot(t, v - model, color="#9467bd")
    ax[2].set_ylabel("residual [V]")
    ax[2].set_xlabel("time [ms]")
    ax[2].set_title(f"regression residual (rms {res.rms_error * 1e3:.0f} mV): the voltage must explain R*i + L*di/dt with the delayed v", fontsize=8)
    fig.tight_layout()
    save(fig, "alg_03_rl_step_real.png")


# --------------------------------------------------------------------------------------------------- 4. closed-loop refinement (sim)
def fig_refine():
    sim = core.SimBackend()
    t = core.Tuner(sim, core.MotorParams(), log=lambda *a: None)
    t.loop_delay_s = 75e-6
    t.q_mode = "locked"
    res = t.capture_step("d", core.TuneParams())
    cap = res.capture
    d = cap.data
    sp, ms, vv = d[FW.ICMD_D], d[FW.I_D], d[FW.V_D]
    first = core.identify_rl(cap.dt, ms, vv, delay_s=75e-6)
    ref = core.refine_closed_loop(cap.dt, cap.pre_samples, sp, ms, vv, res.kp, res.ki, first, 12.0, True)
    fcl = max(1, int(round(cap.dt / core.TS)))
    sim_i = core._simulate_loop(np.asarray(sp, float), fcl, res.kp, res.ki, ref.r, ref.l, ref.delay_s / core.TS - 1.0,
                                float(np.mean(vv[:15])), float(np.mean(ms[:15])), 0.0, 0.0, 12.0)
    tt = cap.t * 1e3
    fig, ax = plt.subplots(1, 2, figsize=(10.4, 3.9))
    ax[0].plot(tt, sp, "--", color="#888", label="i*")
    ax[0].plot(tt, ms, color="#d62728", lw=1.0, label="measured")
    ax[0].plot(tt, sim_i, color="#2ca02c", lw=1.4, label="simulated loop with fitted R, L, Td")
    ax[0].set_xlabel("ms")
    ax[0].set_ylabel("A")
    ax[0].set_title("closed-loop fit (simulator data)")
    ax[0].legend()
    ax[1].axis("off")
    ax[1].text(0, 0.95, "Why a second stage?", fontweight="bold", va="top")
    ax[1].text(0, 0.85,
               "The point-wise regression v = R i + L di/dt + c cannot\n"
               "separate L from the loop delay Td and is biased by noise\n"
               "in di/dt.  The loop gains are known, so the whole closed\n"
               "loop (PI in firmware form -> delay -> RL plant) is\n"
               "simulated at the control rate and R, L, Td are fitted to\n"
               "the recorded current (Levenberg-Marquardt).\n\n"
               f"regression:   R = {first.r:.4f} ohm   L = {first.l * 1e6:6.1f} uH\n"
               f"closed-loop:  R = {ref.r:.4f} ohm   L = {ref.l * 1e6:6.1f} uH\n"
               f"true:         R = 0.2410 ohm   L = 102.0 uH\n"
               f"delay found:  {ref.delay_s * 1e6:.0f} us  (1.5 Ts = 75 us)\n\n"
               "(R is free here and picks up the 0.1 V dead-time drop of the\n"
               " simulator; in the real sequence R comes from the DC ramp and\n"
               " is held fixed, so only L and Td are fitted)",
               va="top", family="monospace", fontsize=8.5)
    fig.tight_layout()
    save(fig, "alg_04_closed_loop_fit.png")


# --------------------------------------------------------------------------------------------------- 5. DC ramp
def fig_dc_ramp():
    log = os.path.join(ROOT, "dev", "logs")
    fn = sorted(f for f in os.listdir(log) if f.endswith("turnkey.log"))[0]
    txt = open(os.path.join(log, fn), encoding="utf-8", errors="replace").read()
    m = re.search(r"DC ramp points \(A, V\): (.*?)  up/down V: (.*)", txt)
    pts = [tuple(map(float, p)) for p in re.findall(r"\(([\d.]+), ([\d.]+)\)", m.group(1))]
    ud = [tuple(map(float, p.split("/"))) for p in re.findall(r"[\d.]+/[\d.]+", m.group(2))]
    i = np.array([p[0] for p in pts])
    v = np.array([p[1] for p in pts])
    r, err, k, vph = core.fit_r_dc(i, v)[:4]
    ii = np.linspace(0, i.max() * 1.02, 300)
    fig, ax = plt.subplots(1, 2, figsize=(10.4, 4.0))
    ax[0].plot([x[0] for x in pts], [x[1] for x in pts], "o", color="#1f77b4", label="mean of up and down ramp")
    c0 = float(np.mean(v - r * i - core.dead_d_curve(i, vph, k)))
    ax[0].plot(ii, r * ii + core.dead_d_curve(ii, vph, k) + c0, color="#2ca02c", label=f"R i + dead-time drop\nR = {r:.4f} ohm, Vph = {vph * 1e3:.0f} mV, knee k = {k:.2f} A")
    ax[0].plot(ii, r * ii + c0 + (2.0 / 3.0) * vph * 2, "--", color="#888", label="slope R above the knee")
    ax[0].plot(ii, np.polyval(np.polyfit(i, v, 1), ii), ":", color="#d62728", label=f"plain straight line: {np.polyfit(i, v, 1)[0]:.3f} ohm (biased)")
    ax[0].set_xlabel("d-axis current [A]")
    ax[0].set_ylabel("d-axis voltage [V]")
    ax[0].set_title("Real board data: DC current ramp, rotor locked (outrunner, 13.8 V)")
    ax[0].legend(fontsize=7.5)
    ax[1].plot(i, [u for u, _ in ud], "^", color="#ff7f0e", label="ramp up")
    ax[1].plot(i, [d for _, d in ud], "v", color="#9467bd", label="ramp down")
    ax[1].plot(i, v, "-", color="#bbb", zorder=0)
    ax[1].set_xlabel("current [A]")
    ax[1].set_ylabel("voltage [V]")
    ax[1].set_title("up / down are averaged: thermal drift and\nrotor settling cancel to first order", fontsize=9)
    ax[1].legend()
    fig.tight_layout()
    save(fig, "alg_05_dc_ramp_real.png")


# --------------------------------------------------------------------------------------------------- 6. design
def fig_pi_design():
    r, l = 0.1047, 116e-6
    fig, ax = plt.subplots(1, 2, figsize=(10.4, 3.9))
    for bw, col in ((100, "#1f77b4"), (200, "#2ca02c"), (400, "#ff7f0e"), (800, "#d62728")):
        kp, ki = core.design_pi(r, l, bw)
        sp = np.concatenate((np.zeros(20), np.full(380, 2.0)))
        y = core._simulate_loop(sp, 1, kp, ki, r, l, 0.5, 0.0, 0.0, 0.0, 0.0, 12.0)
        ax[0].plot(np.arange(len(y)) * core.TS * 1e3, y, color=col, label=f"BW {bw} Hz: Kp {kp:.3f}, Ki {ki:.1f}")
    ax[0].set_xlabel("ms")
    ax[0].set_ylabel("current [A]")
    ax[0].set_title("predicted step of the designed loop, R = 0.105 ohm, L = 116 uH,\nvoltage limit 12 V, 1.5 sample delay")
    ax[0].legend(fontsize=7.5)
    ax[1].axis("off")
    ax[1].text(0, 0.98, "Pole-zero cancellation", fontweight="bold", va="top")
    ax[1].text(0, 0.90,
               "plant            G(s) = 1 / (R + s L)\n"
               "controller       C(s) = Kp + Ki/s = Kp (s + Ki/Kp) / s\n\n"
               "choose  Ki/Kp = R/L   ->  zero cancels the plant pole\n"
               "open loop        C G = Kp / (L s)\n"
               "closed loop      1 / (1 + s L / Kp)  -> first order, wc = Kp / L\n\n"
               "Kp = wc L        Ki = wc R\n\n"
               "Bandwidth is chosen by what the delay, the 20 kHz\n"
               "sampling and the voltage limit allow:\n"
               "  * crossover below Ts-limit (fs / 20)\n"
               "  * 300 Hz default, up to 1 kHz when R/L is large\n"
               "  * overshoot after the real step must stay below the\n"
               "    target (8 %), otherwise BW x 0.85 and repeat",
               va="top", family="monospace", fontsize=8.3)
    fig.tight_layout()
    save(fig, "alg_06_pi_design.png")


# --------------------------------------------------------------------------------------------------- 7. back-EMF
def fig_bemf():
    fig, ax = canvas(11.5, 2.9, "Back-EMF / flux measurement without the estimator")
    b1 = box(ax, 0.2, 1.2, 2.0, 1.0, "I-f drag:\nrotating d current\n(forced angle)", "blue")
    b2 = box(ax, 2.7, 1.2, 2.0, 1.0, "i* = 0 for about\none electrical\nrevolution", "orange")
    b3 = box(ax, 5.2, 1.2, 2.0, 1.0, "capture u (applied),\ni at 20 kHz", "blue")
    b4 = box(ax, 7.7, 1.2, 1.7, 1.0, "e = u - dead(i)\n(i ~ 0: R, L drop\nvanishes)", "green", fs=8)
    b5 = box(ax, 9.9, 1.2, 1.4, 1.0, "angle fit\n(quadratic) ->\nw(t), |e|", "green", fs=8)
    for a, b in ((b1, b2), (b2, b3), (b3, b4), (b4, b5)):
        arrow(ax, right(a), left(b))
    ax.text(0.2, 0.7, "flux = slope of |e| over w from 3-4 speeds (a constant voltage error drops out); w comes from the rotation of the voltage vector, not "
            "from any model", fontsize=8.5)
    ax.text(0.2, 0.3, "the speed ladder stops when the rotor loses synchronism (current spike) or three points span 2.5x", fontsize=8.5, style="italic")
    save(fig, "alg_07a_bemf_block.png")
    # data: real captures
    import pickle
    fig, ax = plt.subplots(2, 2, figsize=(10.4, 6.0))
    d = np.load(os.path.join(ROOT, "dev", "logs", "bemf_600.npz"))
    t = d["t"]
    ea, eb = d["mcf_ctl_vabApplied_alpha"], d["mcf_ctl_vabApplied_beta"]
    ia, ib = d["mcf_meas_iab_alpha"], d["mcf_meas_iab_beta"]
    dt = float(np.median(np.diff(t)))
    sel = t >= 0.0                                              # the coasting window starts at the current step to zero
    p = core.analyze_bemf(dt, ea[sel], eb[sel], ia[sel], ib[sel])
    ax[0, 0].plot(t * 1e3, ea, color="#1f77b4", label="u alpha")
    ax[0, 0].plot(t * 1e3, eb, color="#ff7f0e", label="u beta")
    ax[0, 0].axvline(0, color="#888", ls=":")
    ax[0, 0].set_ylabel("V")
    ax[0, 0].set_title(f"real data, outrunner 7 pp, dragged at 600 rad/s el, then i* = 0\n"
                       f"coasting: w = {p.w_true:.0f} rad/s el, |e| = {p.amp:.2f} V, flux {p.flux * 1e3:.2f} mV*s", fontsize=9)
    ax[0, 0].legend(fontsize=7)
    ax[1, 0].plot(t * 1e3, ia, color="#2ca02c", label="i alpha")
    ax[1, 0].plot(t * 1e3, ib, color="#d62728", label="i beta")
    ax[1, 0].axvline(0, color="#888", ls=":")
    ax[1, 0].set_ylabel("A")
    ax[1, 0].set_xlabel("ms")
    ax[1, 0].legend(fontsize=7)
    ax[1, 0].set_title(f"the current loop pulls i to ~0 within 2 ms (residual {p.i_rms * 1e3:.0f} mA rms): u is the back-EMF", fontsize=8)
    res = pickle.load(open(os.path.join(ROOT, "dev", "logs", "135625_caps.pkl"), "rb"))[0]
    w = np.array([abs(q.w_true) for q in res.points])
    e = np.array([q.amp for q in res.points])
    fl = np.array([q.flux for q in res.points])
    slope, icpt = np.polyfit(w, e, 1)
    ws = np.linspace(0, w.max() * 1.05, 20)
    ax[0, 1].plot(w, e, "o", ms=8, color="#1f77b4", label="|e| of each coasting capture")
    ax[0, 1].plot(ws, slope * ws + icpt, color="#2ca02c", label=f"slope fit: flux = {slope * 1e3:.3f} mV*s, offset {icpt * 1e3:.0f} mV")
    ax[0, 1].plot(ws, fl[0] * ws, ":", color="#d62728", label=f"through the first point: {fl[0] * 1e3:.3f} mV*s (biased)")
    ax[0, 1].set_xlabel("electrical speed from the voltage vector [rad/s]")
    ax[0, 1].set_ylabel("back-EMF amplitude [V]")
    ax[0, 1].set_title("real data, 3110 drone motor: flux = slope of |e| over w", fontsize=9)
    ax[0, 1].legend(fontsize=7.5)
    ax[1, 1].axis("off")
    ax[1, 1].text(0, 0.98, "Reading the figure", fontweight="bold", va="top")
    ax[1, 1].text(0, 0.9,
                  "* the speed w is the measured rotation of the voltage\n"
                  "  vector: independent of any estimator or pole-pair\n"
                  "  assumption (it also proves the rotor followed the field)\n"
                  f"* single points read {fl[0] * 1e3:.2f} / {fl[1] * 1e3:.2f} / {fl[2] * 1e3:.2f} mV*s: a constant error\n"
                  "  (dead time near zero current) biases them; the slope\n"
                  f"  gives {slope * 1e3:.3f} mV*s (Kv check: 900 rpm/V -> 6.98 pole pairs)\n"
                  "* the rotor slows down while coasting: the phase is fitted\n"
                  "  with a quadratic, w(t) = c1 + 2 c2 t, amplitude by\n"
                  "  projection onto the fitted phase",
                  va="top", family="monospace", fontsize=8)
    fig.tight_layout()
    save(fig, "alg_07b_bemf_real.png")


# --------------------------------------------------------------------------------------------------- 8. friction / speed
def fig_friction_speed():
    rpm = np.array([237, 414, 591, 769, 946.0])
    iq = np.array([0.228, 0.242, 0.245, 0.246, 0.254])
    w = rpm * 2 * math.pi / 60
    slope, icpt = np.polyfit(w, iq, 1)
    kt = 1.5 * 7 * 6.001e-3 * 1.0                                 # flux 6.001 mV*s, 7 pole pairs (outrunner)
    fig, ax = plt.subplots(1, 2, figsize=(10.4, 3.9))
    ax[0].plot(rpm, iq, "o", color="#1f77b4", label="steady iq, median of 3")
    xs = np.linspace(0, 1000, 50)
    ax[0].plot(xs, icpt + slope * xs * 2 * math.pi / 60, color="#2ca02c",
               label=f"iq = {icpt:.3f} A + {slope * 1e3:.3f} mA per rad/s\nTf = Kt*iq0 = {kt * icpt * 1e3:.1f} mNm, B = Kt*slope = {kt * slope * 1e6:.1f} uNm*s/rad")
    ax[0].set_xlabel("speed [rpm mechanical]")
    ax[0].set_ylabel("iq [A]")
    ax[0].set_xlim(0, 1000)
    ax[0].set_title("Real board data: friction (outrunner 7 pp, unloaded)")
    ax[0].legend(fontsize=7.5)
    # speed loop (simulator)
    sim = core.SimBackend()
    sim.write(FW.RUN, 0)
    t = core.SpeedTuner(sim, core.MotorParams(), log=lambda *a: None)
    res = t.autotune_speed(core.SpeedTuneParams(bandwidth_hz=15))
    cap = res.capture
    tt = cap.t
    ax[1].plot(tt, cap.data[FW.OMEGA_CMD] / (2 * math.pi / 60 * 4), "--", color="#888", label="speed reference")
    ax[1].plot(tt, cap.data[FW.OMEGA] / (2 * math.pi / 60 * 4), color="#d62728", label="estimated speed")
    ax[1].set_xlabel("s")
    ax[1].set_ylabel("rpm mechanical")
    ax[1].set_title(f"speed step with the designed PI (simulator): Kp {res.kp:.4f}, Ki {res.ki:.3f}\n"
                    f"overshoot {res.metrics.overshoot_pct:.1f} %, settling {res.metrics.settling_time_s * 1e3:.0f} ms", fontsize=9)
    ax[1].legend()
    fig.tight_layout()
    save(fig, "alg_08_friction_speed.png")
    fig, ax = canvas(11.5, 4.3, "Speed loop: plant and design")
    s = box(ax, 0.6, 1.5, 0.5, 0.7, "+", "grey", fs=11)
    pi = box(ax, 1.6, 1.4, 2.0, 0.9, "speed PI\nKp, Ki (1 kHz)", "blue", bold=True)
    cl = box(ax, 4.1, 1.4, 2.0, 0.9, "current loop\n(~ 1, BW 300 Hz+)", "green")
    pl = box(ax, 6.6, 1.4, 2.6, 0.9, "a / s\na = p Kt / J\n[(rad/s el)/s per A]", "violet", bold=True)
    fr = box(ax, 6.6, 2.55, 2.6, 0.55, "- b w  (viscous), - c (Coulomb)", "red", fs=8)
    est = box(ax, 4.1, 0.3, 2.6, 0.7, "estimator: BEMF PLL\n(speed LPF kVel)", "orange", fs=8)
    arrow(ax, (0.2, 1.85), left(s), "w*", dy=0.05)
    arrow(ax, right(s), left(pi), "e", dy=0.05)
    arrow(ax, right(pi), left(cl), "iq*", dy=0.05)
    arrow(ax, right(cl), left(pl), "iq", dy=0.05)
    arrow(ax, bottom(fr), top(pl))
    arrow(ax, (9.2, 1.85), (9.7, 1.85), "w", dy=0.05)
    ax.plot([9.45, 9.45, 6.7], [1.85, 0.65, 0.65], color=C["line"], lw=1.0)
    arrow(ax, (4.1, 0.65), (0.85, 0.65))
    ax.plot([0.85, 0.85], [0.65, 1.45], color=C["line"], lw=1.0)
    arrow(ax, (0.85, 1.0), (0.85, 1.48))
    ax.text(0.2, 3.55, "identification:  w(t) - w(0) = a * I[iq - mean] - b * I[w - mean] + c t   (integral form, delay search) + closed-loop fit", fontsize=8.5)
    ax.text(0.2, 3.3, "design:  Kp = wc / a,   Ki = Kp * wc / ratio   (wc = 2 pi BW, ratio 6 = integrator zero a factor below the crossover)", fontsize=8.5)
    save(fig, "alg_08b_speed_loop.png")


# --------------------------------------------------------------------------------------------------- 9. estimator
def fig_estimator():
    fig, ax = canvas(11.5, 4.0, "Sensorless estimator (BEMF PLL) and what is tuned")
    inp = box(ax, 0.2, 1.7, 1.5, 1.0, "u_ab (delayed),\ni_ab", "grey")
    emf = box(ax, 2.2, 1.7, 2.2, 1.0, "e = u - R i - L di/dt\n(di/dt over 8 samples\nbelow 1750 rad/s)", "blue", fs=8)
    rot = box(ax, 4.9, 1.7, 1.5, 1.0, "rotate by\ntheta (est.)\n-> e_d, e_q", "blue", fs=8)
    lp = box(ax, 6.9, 1.7, 1.6, 1.0, "low-pass\nkEsdq", "orange", bold=True)
    sg = box(ax, 8.9, 1.7, 2.3, 1.0, "w_mr = (e_q +/- e_d) / flux\nsign by e_q (fast) or\nby speed (slow)", "green", fs=8)
    for a, b in ((inp, emf), (emf, rot), (rot, lp), (lp, sg)):
        arrow(ax, right(a), left(b))
    itg = box(ax, 8.9, 0.3, 2.3, 0.9, "theta = integral(w_mr)\nw = lowpass(w_mr, kVel)\n-> speed loop", "violet", fs=8)
    arrow(ax, bottom(sg), top(itg), "w_mr", dx=0.3, ha="left", dy=-0.05, fs=7)
    ax.plot([8.9, 5.65], [0.75, 0.75], color=C["line"], lw=1.0)
    arrow(ax, (5.65, 0.75), (5.65, 1.7), "theta", dx=0.25, ha="left", dy=-0.1)
    ax.text(0.2, 3.5, "tuned: Rs, L0, flux (model) by measurement;  kEsdq and kVel (the two poles) by scanning for minimum angle error / speed noise", fontsize=8.5)
    ax.text(0.2, 3.2, "angle error = asin(-e_d,filtered / |e|): the d component of the back-EMF in the estimated frame is zero when theta is right", fontsize=8.5)
    save(fig, "alg_09a_estimator_block.png")
    sim = core.SimBackend()
    t = core.EstTuner(sim, core.MotorParams(), log=lambda *a: None)
    res = t.tune_pll(core.SpeedTuneParams())
    tab = sorted(res.table, key=lambda r: r["scale"])
    sc = [r["scale"] for r in tab]
    fig, ax = plt.subplots(1, 2, figsize=(10.4, 3.7))
    ax[0].plot(sc, [r["steady"] for r in tab], "o-", label="steady angle error [deg rms]")
    ax[0].plot(sc, [r["dyn"] for r in tab], "s-", label="dynamic peak [deg]")
    ax[0].plot(sc, [r["noise"] for r in tab], "^-", label="speed noise [rpm]")
    ax[0].set_xscale("log")
    ax[0].set_xlabel("filter poles x default (kEsdq 732 rad/s, kVel 457 rad/s)")
    ax[0].set_title("PLL scan during speed steps (simulator)")
    ax[0].legend(fontsize=8)
    ax[1].plot(sc, [r["cost"] for r in tab], "o-", color="#d62728")
    best = min(tab, key=lambda r: r["cost"])
    ax[1].plot([best["scale"]], [best["cost"]], "*", ms=14, color="#2ca02c", label=f"minimum at x{best['scale']:.2f}")
    ax[1].set_xscale("log")
    ax[1].set_xlabel("filter poles x default")
    ax[1].set_ylabel("cost = steady + 0.5 dynamic + 0.05 noise")
    ax[1].legend()
    ax[1].set_title("the optimum is searched one step beyond the grid edge")
    fig.tight_layout()
    save(fig, "alg_09b_pll_scan.png")


# --------------------------------------------------------------------------------------------------- 10. cogging
def fig_cogging():
    fig, ax = canvas(11.5, 4.6, "Cogging / periodic torque: identification and compensation")
    a = box(ax, 0.2, 2.9, 2.2, 1.0, "speed loop at a low\nsteady speed (118-300 rpm)", "blue")
    b = box(ax, 2.9, 2.9, 2.6, 1.0, "firmware: r = w - w_slow\nrc_h += r cos(h theta)\nrs_h += r sin(h theta)  h = 1..12", "orange", fs=8)
    c = box(ax, 6.0, 2.9, 2.4, 1.0, "rho = 2 (rc + j rs) / N\n(demodulated ripple)", "green", fs=8)
    d = box(ax, 8.9, 2.9, 2.3, 1.0, "rho = rho0 + g* (a + j b)", "violet", bold=True)
    for p, q in ((a, b), (b, c), (c, d)):
        arrow(ax, right(p), left(q))
    s1 = box(ax, 0.2, 1.4, 2.6, 0.9, "1. table = 0 -> rho0\n(the disturbance)", "grey", fs=8)
    s2 = box(ax, 3.2, 1.4, 2.8, 0.9, "2. table = 0.03 A -> g* =\n(rho1 - rho0) / 0.03", "grey", fs=8)
    s3 = box(ax, 6.4, 1.4, 2.4, 0.9, "3. table = -rho0 / g*\n+ 2 corrections", "grey", fs=8)
    s4 = box(ax, 9.2, 1.4, 2.0, 0.9, "T(theta) = -Kt iq_ff\npeak-to-peak, harmonics", "green", fs=8)
    for p, q in ((s1, s2), (s2, s3), (s3, s4)):
        arrow(ax, right(p), left(q))
    ff = box(ax, 0.2, 0.2, 5.2, 0.8, "runtime: iq_ff = sum_h g_h [a_h cos(h theta + phi_h) + b_h sin(h theta + phi_h)]\ng_h e^{j phi_h} = (1 + j h w / w_bw) e^{j h w 1.5 Ts}   (inverse current loop, w_bw = Kp / L)",
              "blue", fs=7.5)
    ax.text(5.7, 0.8, "added to the q-current command (estimator in control), fades out 1000 -> 2000 rpm", fontsize=8)
    ax.text(5.7, 0.45, "a wrong g* only slows the convergence: the same plant carries the correction and the disturbance", fontsize=8, style="italic")
    save(fig, "alg_10a_cogging_block.png")
    sim = core.SimBackend()
    t = core.MotorIdTuner(sim, core.MotorParams(), log=lambda *a: None)
    res = t.measure_cogging(core.SpeedTuneParams(), 0.0092823 * 1.06, rpm=300.0, t_meas=2.0, a_test=0.03, iters=2)
    th, tq = res.torque_curve()
    fig, ax = plt.subplots(1, 3, figsize=(11.4, 3.7))
    th2, w_off = res.speed_ripple_curve(res.rho_off)
    _, w_on = res.speed_ripple_curve(res.rho_on)
    ax[0].plot(np.degrees(th2), w_off, color="#d62728", label=f"without: {np.ptp(w_off):.1f} rpm pp")
    ax[0].plot(np.degrees(th2), w_on, color="#2ca02c", label=f"with table: {np.ptp(w_on):.1f} rpm pp")
    ax[0].set_xlabel("electrical angle [deg]")
    ax[0].set_ylabel("speed ripple [rpm]")
    ax[0].set_title("speed ripple at 300 rpm (simulator)", fontsize=9)
    ax[0].legend(fontsize=8)
    ax[1].plot(np.degrees(th), tq * 1e3, color="#1f77b4")
    ax[1].set_xlabel("electrical angle [deg]")
    ax[1].set_ylabel("torque [mNm]")
    ax[1].set_title(f"identified torque, {res.pp_nm * 1e3:.1f} mNm pp (true 14.2)", fontsize=9)
    h = np.arange(1, 13)
    true = np.zeros(12)
    for k, amp, _ in core.SimBackend.COG_TRUE:
        true[k - 1] = amp * 1e3
    ax[2].bar(h - 0.2, true, 0.4, label="true", color="#bbb")
    ax[2].bar(h + 0.2, res.harmonics_mnm(), 0.4, label="identified", color="#1f77b4")
    ax[2].set_xlabel("harmonic of the electrical angle")
    ax[2].set_ylabel("mNm")
    ax[2].legend(fontsize=8)
    ax[2].set_title("harmonic content", fontsize=9)
    fig.text(0.5, -0.02, "Board (outrunner 7 pp, 118 rpm): 21.8 mNm pp, dominant harmonic 6 (6.96 mNm); speed ripple 10.5 -> 1.4 rpm pp with the table",
             ha="center", fontsize=8.5, style="italic")
    fig.tight_layout()
    save(fig, "alg_10b_cogging_data.png")


# --------------------------------------------------------------------------------------------------- 11. turnkey flow
def fig_turnkey():
    fig, ax = canvas(11.5, 4.3, "Turnkey sequence: measure, model, tune")
    names = [("1  Measure the motor", "R (DC ramp), Ld, Lq,\nflux (I-f + coast), J,\nfriction, cogging", "blue"),
             ("2  Estimator model", "Rs, L0, flux -> mcf.estPar\nmotor setup -> mcf.mot", "green"),
             ("3  Current PIs", "Id, Iq: step capture,\nidentify, design BW,\nverify overshoot", "blue"),
             ("4  Speed PI", "speed steps -> a, b,\nKp = wc/a, Ki", "green"),
             ("5  Estimator", "flux calibration,\nPLL filter scan", "blue")]
    x = 0.2
    prev = None
    for k, (t, d, col) in enumerate(names):
        b = box(ax, x, 1.7, 2.0, 1.7, "", col)
        ax.text(x + 1.0, 3.2, t, ha="center", fontsize=8.5, fontweight="bold")
        ax.text(x + 1.0, 2.35, d, ha="center", va="center", fontsize=7.8)
        if prev:
            arrow(ax, right(prev), left(b))
        prev = b
        x += 2.25
    box(ax, 0.2, 0.3, 11.0, 0.8, "snapshot of all gains / estimator / motor parameters before the run;  any error or STOP -> motor off,\nsnapshot written back (ignoring the STOP flag) ->  result: before / after table, firmware export in the last tab", "red", fs=8.5)
    save(fig, "alg_11_turnkey.png")


def main():
    print("figures ->", OUT)
    for f in (fig_overview, fig_current_model, fig_rl_step, fig_refine, fig_dc_ramp, fig_pi_design, fig_bemf, fig_friction_speed,
              fig_estimator, fig_cogging, fig_turnkey):
        try:
            f()
        except Exception as exc:                                  # noqa: BLE001
            import traceback
            traceback.print_exc()
            print("FAILED", f.__name__, exc)


if __name__ == "__main__":
    main()
