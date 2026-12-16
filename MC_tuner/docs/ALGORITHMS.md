# Algorithms: motor parameter measurement and controller tuning

This document explains how the MC tuner finds the parameters of an unknown motor and how it derives the controller and
estimator settings from them. It follows the code in `mc_tuner_core.py` (PC side) and `mb_float.X/mcf` (harness firmware).
Figures marked *real board data* were measured with this tool on the MCLV-48V-300W; figures marked *simulator* come from
`SimBackend`, which reproduces the firmware behaviour closely enough to test the procedures. Re-create all figures with
`python docs/make_algorithm_figures.py`.

Contents

1. [Overview and conventions](#1-overview-and-conventions)
2. [Models behind the algorithms](#2-models-behind-the-algorithms)
3. [Measurement algorithms](#3-measurement-algorithms)
   (resistance, inductance, back-EMF / flux, inertia, friction, cogging, motor setup)
4. [Tuning algorithms](#4-tuning-algorithms)
   (current loop, speed loop, estimator, cogging compensation, turnkey, high-frequency injection, PWM frequency of a generated project)
5. [Safety concept](#5-safety-concept)
6. [Results](#6-results)
7. [Accuracy, limits and failure modes](#7-accuracy-limits-and-failure-modes)
8. [Tests and reproducibility](#8-tests-and-reproducibility)

---

## 1. Overview and conventions

![overview](img/alg_01_overview.png)

**Roles.** The firmware is a floating-point FOC with a *test harness* (`mcf.test.*`): it can add a square-wave perturbation
to the current or speed reference, override the commutation angle (forced rotation, I-f), and hold the rotor. The PC reads
and writes variables and captures scope buffers (up to 4900 bytes per capture, 20 kHz) over X2Cscope. All identification,
design and verification run on the PC; the firmware needs no test-specific code beyond the harness. Every value is SI.

**Conventions**

| Symbol | Meaning |
|---|---|
| `Ts` = 50 us | control period (20 kHz ISR); the velocity loop runs at 1 kHz |
| `p` | pole pairs; `w` electrical speed [rad/s], mechanical = `w / p` |
| `R, Ld, Lq` | phase (line-to-neutral, wye) resistance and inductances; phase-to-phase = 2 x |
| `lambda` (flux) | flux linkage [V s/rad el], peak, back-EMF amplitude = `lambda * w` |
| `Kt = 1.5 p lambda` | torque constant [N m/A] |
| `J, Tf, B` | inertia, Coulomb friction torque, viscous damping |
| `a = p Kt / J` | torque gain of the speed plant [(rad/s el)/s per A] |
| `dq` | rotating frame; for the locked-rotor tests `d` is aligned with phase A |

**Order of the measurements.** Nothing has to be known about the motor except pole pairs, rated current, voltage and speed:

1. current loops get *bootstrap gains* and are raised to a measurement bandwidth while R and L are identified;
2. R from a DC current ramp, Ld / Lq from steps (rotor locked);
3. flux from the coasting back-EMF (rotor dragged by a rotating current, I-f);
4. the firmware is configured for the motor (estimator model, speed range, startup);
5. sensorless steps: inertia, friction, cogging.

Then the controllers are designed from these values ([section 4](#4-tuning-algorithms)).

---

## 2. Models behind the algorithms

![current loop](img/alg_02_current_loop_model.png)

**Winding (per axis, rotor locked)**

```
v(t - Td) = R i + L di/dt + c + dv(i)           v: PI output, i: measured current
```

* `Td` is the delay between the PI output and its effect on the sampled current: the voltage computed in one ISR is
  applied over the *next* PWM period, so `Td` = 1.5 control periods = 75 us (found again by the fit).
* `c` is a constant voltage (alignment offsets, remaining back-EMF).
* `dv(i)` is the dead-time / semiconductor drop. It acts **per phase** as `Vph * clip(i_phase / k)`: it grows linearly while
  the PWM current ripple still crosses zero and is constant above the knee `k`. A triangular ripple gives a clipped line (a
  smooth `tanh` tail biased R low by 10-15 % on the board). With the current along phase A the other two phases carry half:

  ```
  v_d = R i + 2/3 Vph [ clip(i/k) + clip(i/(2k)) ] + c
  ```
* On a rotating rotor `-lambda w` (q axis) and cross terms `w L i` appear; the fit adds a speed-induced term `kb * integral(i - mean)`
  when the speed changes during a capture.

**Mechanics** (sensorless, unloaded)

```
dw/dt = a iq - b w - c          a = p Kt / J,   b = B / J,   c = Tf / J (times p)
Kt iq = Tf + B w_mech           at constant speed
```

**Back-EMF** `e = lambda w` with the rotation of the voltage vector as an independent speed reading.

---

## 3. Measurement algorithms

### 3.1 Phase resistance: DC current ramp with dead-time model

![dc ramp](img/alg_05_dc_ramp_real.png)

*Real board data, outrunner (7 pole pairs), 13.8 V: the up and down ramps agree, the straight-line fit reads 0.141 ohm, the
dead-time model 0.1047 ohm.*

A step perturbation hardly shows R of a low-resistance winding: `R i` is tens of millivolts, below the dead-time drop and the
noise. Instead the rotor is aligned on the d axis (d bias current) and the current is stepped through nine levels
(3, 8, 15, 25, 40, 55, 70, 85, 100 % of the top current) and back down; at every level the loop settles (6 closed-loop time
constants, 0.25 ... 3 s) and 24 readings of `i` and `v` are averaged; the pairs are averaged over up and down (thermal drift
and rotor settling cancel to first order). The top current is
`min(tool limit 8 A, 85 % of the abort current, max(d bias, 50 % of rated), 0.4 x voltage limit / R)`, so the ramp works from
milliohm drone windings to tens of ohms.

`fit_r_dc` fits `v = R i + 2/3 Vph [clip(i/k) + clip(i/2k)] + c` by Levenberg-Marquardt from ten starting knees
(`R, Vph, k, c` free). The dead-time term is only accepted when it clearly lowers the residual; above `2k` the slope is `R`.
The result also reports the knee: if `k` lies above a quarter of the top current the ramp did not reach the constant part of
the drop and R is flagged as uncertain. In the figure: Vph = 142 mV per phase, knee 0.73 A, residual 3 mV.

### 3.2 Inductance Ld, Lq: step response with a two-stage fit

![rl step](img/alg_03_rl_step_real.png)

*Real board data, d-axis current step with the tuned loop (rotor locked, ACT57BLF02, 24 V). Top: reference and measured
current; middle: PI output and the regression model; bottom: residual.*

**Excitation.** The harness adds a square wave to the d (or q) current reference: amplitude 12 % of rated current (d) /
6 % (q), half period 4 ms (d) / 2.5 ms (q). The rotor is held by a commutation override at 0 rad/s and a d-axis bias (25 % of
rated, raised so that no phase current enters the linear part of the dead-time drop). For the q axis the d bias holds the rotor
while `iq` is pulsed with a short half period, so the rotor hardly moves: no estimator, no speed loop, no speed-induced EMF.

**Stage 1, regression.** With the dead-time drop subtracted (computed from the measured currents with the `Vph, k` of the
DC ramp) the delayed voltage is regressed on the winding model:

```
v(t - Td) - dv(i) = R i + L di/dt + c          di/dt by a central difference
```

R can be held fixed from the DC ramp (then only `L, c` are fitted). A central difference is used on purpose: a one-sample
difference carries four times the noise power into the regressor and biases `L` low.

**Stage 2, closed-loop fit.**

![closed loop fit](img/alg_04_closed_loop_fit.png)

*Simulator data: the whole current loop with the known gains is simulated and fitted to the recorded current.*

The regression cannot separate `L` from the loop delay and suffers from noise in `di/dt`. The controller gains are known, so
`refine_closed_loop` simulates the discrete closed loop (PI in firmware form with output limit -> delay `Td` (fractional
samples) -> exact discretisation of `1/(R + sL)` -> dead-time drop) at the control rate and fits `L, Td` (and `R` when it is
free) to the recorded current by least squares (`scipy.optimize.least_squares`, bounded). The fit is rejected when it ends at
a bound, when its residual exceeds 15 % of the step height, or when `L` leaves 1 uH ... 50 mH; the regression result is kept.

**Bootstrap gains.** The loops start with `Kp = 5.7 mV/A`, a crossover of 300 Hz for a 3 uH winding: stable for every winding
above 3 uH, only slow for large ones. If a step response is too slow to evaluate, the gains are raised by up to 4x per capture
as long as the crossover estimated from the measured rise time stays below `2 pi 300 Hz`; the half period is lengthened at the
gain limit. Once `R, L` are known the measurement gains follow the design in [4.1](#41-current-loop-pi-pole-zero-design) at
300 Hz, so that the step resolves `di/dt` (with the stock `Kp = 0.25 V/A` a 30 uH winding answers in about two samples and
`L di/dt` disappears in the noise).

**q axis.** Same procedure with `R` and the dead-time parameters of the d axis fixed and `Lq` bounded to 0.5 ... 2 x `Ld`.

### 3.3 Back-EMF and flux linkage without the estimator

![bemf block](img/alg_07a_bemf_block.png)
![bemf real](img/alg_07b_bemf_real.png)

*Real board data. Left: coasting waveform of the outrunner after the current is commanded to zero (voltage vector rotates,
current decays within 2 ms). Right: amplitude over speed of the 3110 drone motor, the flux is the slope.*

The sensorless estimator needs the flux and the flux needs a speed. To avoid the circle:

1. **I-f drag.** A rotating d current (30 % of rated, firmware slew `mcf.test.overrideOmegaRate`) pulls the rotor along with
   the commanded angle.
2. **Coast.** The current reference is set to zero for about one electrical revolution. The current loop holds `i = 0` while
   the rotor coasts, so the captured voltage is the back-EMF, independent of `R` and `L`. The analysis starts where the
   measured current has actually decayed and subtracts the drop of the residual current.
3. **Speed from the voltage vector.** `analyze_bemf` unwraps the angle of `(u_alpha, u_beta)` and fits it with a quadratic
   (the rotor slows down): `theta(t) = c0 + c1 t + c2 t^2`, `w(t) = c1 + 2 c2 t`. The amplitude follows by projection onto the
   fitted phase, `amp(t) = u_alpha cos(theta) + u_beta sin(theta)`. The measured rotation rate is also the proof that the rotor
   followed the field (a slipping rotor does not rotate at the commanded speed).
4. **Flux = slope.** `flux_from_points` fits `|e|` over `w` from three to four speeds: a constant voltage error (dead time near
   zero current) drops out. On the drone motor the single points read 0.99 / 0.93 / 0.92 mV s, the slope 0.879 mV s.
5. **Speed ladder.** First speed 5 % of rated (or from the nameplate Kv); the next ones put the back-EMF at 25 / 40 / 55 % of
   the voltage limit, at most twice the highest speed that worked; the ladder stops when three points span 2.5x. A rotor that
   does not follow is retried with a slower ramp and at an intermediate speed; a slip with a current spike ends the ladder and
   the points measured so far are used.
6. **Torque-gain seed.** During the ramps the extra torque-producing current (the component of `i` along the back-EMF,
   dead-time corrected) against the steady one gives `a = alpha / delta_iq`. Friction rises with speed, so the seed reads high
   (+35 % on the board) - good enough for a first speed PI.

If the Kv of the motor is known the log checks it: 900 rpm/V with the measured flux corresponds to 6.98 pole pairs (set: 7).
Pole pairs themselves cannot be measured electrically.

### 3.4 Inertia, friction and damping

![friction and speed](img/alg_08_friction_speed.png)

*Left: real board data, steady unloaded `iq` against speed (outrunner): `Tf = 13.8 mNm`, `B = 29 uNm s/rad`. Right: speed step
with the designed speed PI (simulator).*

**Torque gain and inertia.** With the sensorless closed loop running at 20-30 % of the rated speed, the speed reference is
perturbed by a square wave (+-8 % of the speed, at least 10 rad/s). `identify_speed_plant` uses the integral form of the plant
```
w(t) - w(0) = a * I[iq - mean] - b * I[w - mean] + c t
```
(`I` = running integral) in a least-squares regression, with a delay search of 0 ... 2 samples of the capture; integrating
removes the noise of a numerical derivative. `refine_speed_plant` then fits the simulated speed PI plus plant to both the speed
and the `iq` command. The inertia follows from the flux measured before: `J = 1.5 p^2 lambda / a`.

**Friction and damping.** Steady unloaded `iq` is read at five speeds (20-80 % of the speed range; no higher speeds once the
steady current exceeds 45 % of the current limit), each the median of three captures:

```
Kt iq = Tf + B w_mech          (+ C w^2 for a fan / propeller load, used when the straight line fits clearly worse)
```

Outlier speeds are rejected (at most two; > 5 median absolute deviations and > 20 mA). Coefficients are constrained to be
non-negative.

### 3.5 Cogging torque and periodic torque ripple

![cogging block](img/alg_10a_cogging_block.png)
![cogging data](img/alg_10b_cogging_data.png)

*Simulator data (true disturbance 6 / 2 / 1 mNm at harmonics 6 / 12 / 2); the board result is quoted in the footer.*

There is no position sensor, so the harmonic content of the torque is found from the speed ripple at one low steady speed
(118-300 rpm, where the estimator follows the rotor). The firmware accumulates, for the harmonics `h = 1 ... 12` of the
electrical angle,

```
r = w_est - w_slow        (w_slow: first-order low-pass, 0.2 s)
rc_h += r cos(h theta)    rs_h += r sin(h theta)        N += 1
rho_h = 2 (rc_h + j rs_h) / N
```

With a table entry `c_h = a_h + j b_h` fed to the q-current command, the demodulated ripple is linear:

```
rho = rho0 + g* c            rho0: disturbance, g*: plant response to a table entry (complex, per harmonic)
```

1. table = 0 -> `rho0`;
2. table = 0.03 A on every harmonic -> `g* = (rho1 - rho0) / 0.03`;
3. table = `-rho0 / g*`, followed by two residual corrections `c -= rho / g*`.

A wrong `g*` (phase error below 60 degrees, gain within 2x) only slows the convergence, because the same plant carries both the
correction and the disturbance. Table entries are limited to 1 A. The identified disturbance torque is
`T(theta) = -Kt * iq_ff(theta)`; the report gives its peak-to-peak value, the dominant harmonic and the speed ripple at the
harmonics with and without the table (see [4.4](#44-cogging-compensation-at-run-time) for the run-time part).

**Board result** (outrunner, 118 rpm, ripple 6.3 % of the speed): 21.8 mNm peak-to-peak, dominant harmonic 6 (7.0 mNm); with
the identified table the speed ripple drops from 10.5 rpm to 1.4 rpm peak-to-peak.

### 3.6 Setting up the firmware for the measured motor

After the flux is known `configure_sensorless` writes the run-time motor block `mcf.mot` (pole pairs, speed range, I-f startup,
estimator thresholds) and the estimator model `mcf.estPar` (Rs, L0 = (Ld+Lq)/2, flux), so that all later sensorless steps run
with values that belong to the motor:

* speed range: minimum where the back-EMF is 4 % of the voltage limit; maximum from rated speed, 75 % back-EMF, 1 kHz
  electrical;
* I-f startup: current = drag current, acceleration = half the steepest ramp that kept the rotor in sync, handover where the
  back-EMF is 20 % of the voltage limit and at least 3x the R and dead-time drop;
* estimator thresholds: decimated `di/dt` below 1750 rad/s el, sign selection at 36 % of the handover speed, `di/dt` clamp from
  voltage limit / L;
* speed PI for 8 Hz from the seed, then redesigned for 10 Hz from the measured inertia; current PIs for 300 Hz, raised up to
  1 kHz when the winding corner `R / (2 pi L)` lies above that (the pole-zero design has `Ki = wc R`; on a 60 mohm winding a
  300 Hz loop moved `id` by +-4 A at 3600 rpm, +-0.8 A with 1 kHz).

---

## 4. Tuning algorithms

![turnkey](img/alg_11_turnkey.png)

### 4.1 Current loop PI: pole-zero design

![pi design](img/alg_06_pi_design.png)

For the winding `G(s) = 1 / (R + sL)` and the PI `C(s) = Kp + Ki/s`, the choice `Ki / Kp = R / L` cancels the plant pole:

```
C G = Kp / (L s)      closed loop = 1 / (1 + s L / Kp)      wc = Kp / L
Kp = 2 pi BW L        Ki = 2 pi BW R          (separate Ld and Lq for the d and q loop)
```

The bandwidth is limited by the delay and the sampling (the tool caps it at `fs / 20` = 1 kHz) and by the voltage limit. The
loop in the figure is the *predicted* step of the designed gains on the identified plant (`predict_step`), including the delay
and the output limit.

**Verification loop (`autotune`).** The designed gains are applied, the step is captured again, rise time, overshoot and
settling time are evaluated on every edge (median over the edges) and `R, L` are re-identified from the new capture:

1. overshoot above the target (8 %): `BW *= 0.85`, repeat (at most four iterations);
2. model changed by more than 8 % (R or L): redesign at the same bandwidth (at most twice);
3. the result with the highest bandwidth that met the target is left in the controller; on any error or STOP the gains found
   at the start are written back.

For the q axis the default is *locked*: the rotor is held on the d axis and `iq` is pulsed with a short half period. Option
*spinning* runs the motor sensorless at the test speed; the overshoot is then judged on the identified plant (simulation)
because the measured response contains the speed-induced disturbance, and the measurement only confirms the plant model.

### 4.2 Speed loop PI

![speed loop](img/alg_08b_speed_loop.png)

Plant: `w' = a iq - b w - c` behind the (fast) current loop and the estimator. With the identified `a`, the design is

```
Kp = wc / a            Ki = Kp wc / ratio           wc = 2 pi BW,  ratio = 6  (integrator zero a factor 6 below the crossover)
```

BW defaults to 15 Hz (8-10 Hz in the turnkey run, which is estimator-limited); the same iteration as for the current loop is
used with a 15 % overshoot target and a predicted step response (`predict_speed_step`, including the estimator delay) printed
next to the measured one.

### 4.3 Sensorless estimator

![estimator](img/alg_09a_estimator_block.png)
![pll scan](img/alg_09b_pll_scan.png)

The estimator is a back-EMF PLL in the alpha/beta frame:

```
e_ab = u_ab(delayed) - R i_ab - L0 d i_ab/dt              (di/dt over 8 samples at low speed, clamped)
e_dq = rotate(e_ab, theta_est)
w_mr = (e_q +/- e_d) / flux       sign: by e_q above the base speed, by the speed sign below
theta = integral(w_mr),   w = lowpass(w_mr)
```

* **Flux calibration** (`calibrate_flux`): at three speeds the measured back-EMF amplitude (projection onto the fitted rotation
  of the estimated EMF vector) over the independently fitted rotation rate gives a flux; the mean is written to
  `mcf.estPar.flux` and verified (the speed error after the update is reported).
* **Filter poles** (`tune_pll`): the two low-pass poles `kEsdq` (EMF) and `kVel` (speed) are scanned together as a multiple of
  the defaults (0.5 ... 2) during speed steps. For every setting the angle error is read from the filtered d component
  `asin(-e_d / |e|)`, split into the steady part (last 40 % of each half period) and the dynamic peak (first 35 % after an
  edge), together with the speed noise:

  ```
  cost = steady angle error [deg rms] + 0.5 * dynamic peak [deg] + 0.05 * speed noise [rpm]
  ```

  If the minimum lies on the grid edge, the search continues one step further (twice) within the allowed range. Changes above
  4 % are written in small steps so the speed does not jump.

  The speed pole is kept at `kVel >= 4 x` the speed-loop crossover (the target bandwidth, or `Kp_w * a` with the identified
  torque gain if higher): the filtered speed is both what the noise term judges - it always looks quieter with lower poles -
  and the speed-loop feedback, so a pole near the crossover costs phase margin that the scan cannot see. On the 3110 drone
  motor (prop load, 15 Hz speed loop) the unbounded scan walked down to x0.24 (`kVel` 112 rad/s) on an almost flat cost
  (4.00 against 4.01 at x0.35) and the speed-step overshoot rose from 11 % to 16 %.

### 4.4 Cogging compensation at run time

The identified table is applied as a torque-current feedforward while the estimator is in control:

```
iq_ff = sum_h g_h [ a_h cos(h theta + phi_h) + b_h sin(h theta + phi_h) ]
g_h e^{j phi_h} = (1 + j h w / w_bw) e^{j h w 1.5 Ts}      w_bw = Kp / L
```

`g_h e^{j phi_h}` is the inverse of the first-order current loop and of the voltage delay, evaluated at the present speed
every millisecond, so one table is valid for all speeds (`(1 + jx) = sqrt(1 + x^2) e^{j atan x}` avoids trigonometric
functions in the 1 kHz update). The harmonics are generated by the Chebyshev recurrence
`cos((h+1)x) = 2 cos x cos(hx) - cos((h-1)x)` from the sine/cosine the control already computes. The feedforward fades out
between 1000 and 2000 rpm, is off below 120 rpm (estimator) and during coasting; `mcf.cog.gain` switches it on and off live.
The 12 harmonics also cancel other speed-synchronous torque ripple such as the 1st and 2nd harmonic of a current-offset error.

### 4.5 Turnkey sequence

`MotorIdTuner.turnkey()` chains the stages (figure above): measurement -> estimator model -> current PIs (Id, Iq) -> speed PI ->
flux calibration and PLL filters. The current-PI stage uses at least the bandwidth the measured winding needs (`run_bandwidth`,
300 Hz ... 1 kHz from the corner R / L, the same value the measurement designs with) even if the target on the tab is lower -
otherwise the turnkey run would undo the measurement's design: on the 3110 drone motor a 400 Hz loop gave 12 rpm speed noise
and 1.4 deg rms angle error at 1500 rpm, 1 kHz 0.8 rpm and 0.15 deg. A snapshot of all gains, estimator parameters and motor-setup values is taken first; any
error, a safety trip or STOP stops the motor and writes the snapshot back (ignoring the STOP flag for those writes). A stage
that cannot run on the target is reported as *skipped*. The GUI shows before / after values.

### 4.6 High-frequency injection (HFI) from standstill

The back-EMF estimator (4.3) needs speed. HFI gets the angle from the **saliency**, so it works at standstill; it needs
`|Lq - Ld| / max(Ld, Lq) >= 10 %` (the GUI tab is disabled otherwise). It is a test procedure of the harness firmware
(`mcf.test.operatingMode = 4`, state `mcf.hfi.*`, code in `mb_float.X/mcf/mcf.c`, section "High-frequency injection"); the Python mirror
`MC_tuner/hfi_model.py` (same state machine, the measured sampling timing, plus a PMSM) is what the tests and the GUI simulation run.

**Model.** At the carrier frequency the winding is `v = L di/dt`. With the angle error `e = theta_rotor - theta_est`, a voltage `v_h`
along the estimated d axis gives in the estimated frame

```
di_d/dt = (S + D cos 2e) v_h          di_q/dt = D sin 2e * v_h          S = (1/Ld + 1/Lq)/2,  D = (1/Ld - 1/Lq)/2
```

so the HF current in the estimated q axis is `D sin 2e` times the injection - zero at `e = 0` (and at 90 deg: the 180 deg ambiguity), with
the sign of `D` (either `Ld < Lq` or `Ld > Lq`).

**Injection and demodulation** (the current sampled in control cycle k contains the voltage commanded in cycle k-2):

* *Square wave, half the PWM frequency*: `v[k] = s_k Vh`, `s` alternating every 50 us. **Measured on the board:** the current is
  sampled in the middle of the voltage period, so this Nyquist signal reaches the measurement with only about 10 % of the amplitude
  (0.025 A per volt at the ADC instants for Ld = 121 uH) and with a delay and sign that depend on the exact sampling instant (about
  5 % of a period off the middle). An approach that assumes a fixed delay (second difference, as first implemented) ran away on
  the board. The final demodulator is therefore delay-independent: first difference of the current (the slow torque current drops
  out), times `s`, low-passed in the estimated q and d axis, and the *ratio* `r = LP(q) / LP(d) = D sin 2e / (S + D cos 2e)`.
* *Sine of adjustable frequency*: `v = Vh sin(w_h t)`. The q and d HF currents are taken through a second-order high-pass (removes the
  torque current and its ramps) and correlated: `r = LP(i_q,hf i_d,hf) / LP(i_d,hf^2) = D sin 2e / (S + D cos 2e)`. This is independent
  of the carrier phase, amplitude and filter delays; `e ~ r Lq / (Lq - Ld)`.

**Observer.** `err = 0.5 eps - k_cs iq` (k_cs: cross-saturation shift of the saliency axis per ampere) drives a type-2 PLL
(`omega += Ki err Ts`, `theta += (omega + Kp err) Ts`, `Kp = 2 zeta wn`, `Ki = wn^2`); `theta` is the angle of the Park transforms and of the
injection, `omega` replaces the estimator speed. The current loop is unchanged. The PLL natural frequency is limited to 1000 rad/s
(square wave) and to 3 % of the carrier (sine, the demodulation filters are inside the loop).

**Initial position** (`run = 1`, before the loop closes). Bipolar voltage pulses (+V for n cycles, -V for n cycles, then settling at zero
voltage) in 12 directions `phi_k`; the current rise along the pulse `A_k` (largest value in cycles n ... n+2 minus the value before the
pulse) is `u L^-1 u = S + D cos 2(phi - theta_d)`, so the axis of the largest current is `0.5 arg sum A_k e^{j 2 phi_k}` - the d axis if `Ld < Lq`,
the q axis otherwise (-90 deg); `2|sum A_k e^{j 2 phi_k}| / sum A_k` is the measured anisotropy, compared with `|Lq - Ld|/(Lq + Ld)`.
The 180 deg ambiguity is resolved by longer pulses along `+d` and `-d`, eight pairs whose rises are summed (the contrast is only 1 ... 3 % and the current noise
30 mA): the one that adds to the magnet flux saturates the iron (lower inductance) and draws more current (`(A+ - A-)/(A+ + A-)`, must exceed `polMin` = 0.6 %, else the start fails with a message). The pulse current
is limited (`pulseIMax`), the voltage by the modulator.

**Torque from standstill.** After the lock `iq` follows the command with a slew limit (or the speed loop runs on the HFI speed); towards
`maxRpm` the torque in the direction of rotation is tapered to zero, control lost above 1.5 x (fail state, zero current).
A type-2 PLL follows an acceleration `a` with the angle error `a / wn^2`: the speed reference ramp in HFI mode is therefore limited to
`a = 0.15 wn^2 / pole pairs` (rad/s^2 mechanical; the square wave with its 20 Hz PLL lost lock at 600 rpm with the normal 2000 rad/s^2 ramp, with the limit it does not).

**Results on the board** (MCLV-48V-300W, ACT57BLF02, 24 V, measured Rs 0.204 ohm, Ld 121 uH, Lq 175 uH = 31 % saliency, free rotor,
`python MC_tuner/hw_hfi_check.py pulses | eval`; the rotor was aligned at a known electrical angle with a d current and the result compared;
the alignment itself is good to about +-10 deg because of cogging and friction):

| | |
|---|---|
| Axis from the scan | 0.2 ... 11 deg from the aligned angle (12 pulses, scan current rise 1.2 ... 1.7 A; anisotropy 0.13 measured, 0.18 expected from Ld, Lq) |
| Magnet polarity | correct in all runs, from rotor angles all around the circle; contrast only 1.4 % at 3.5 A, 2 % at 6 A (saturation effect): the polarity pulse needs ~80 % of the rated current |
| Closed loop, sine 3 kHz, 2 V, PLL 40 Hz | +iq and -iq steps and a 200 rpm speed loop from standstill: locked, direction correct, 200.9 rpm at iq 0.24 A (friction), 5.7 ... 7.1 deg rms at the PLL input (noise) |
| Closed loop, square wave 10 kHz, 4.8 V, PLL 20 Hz | the same three runs: locked, direction correct, 196.8 rpm at iq 0.24 A, 15.6 ... 18.3 deg rms at the PLL input |
| Consistency (no position sensor) | acceleration is proportional to iq and symmetric: J = Kt iq / a = 5.6e-5 and 5.9e-5 kg m^2 for +1.4 A and -1.4 A (the speed reached is 0.55 ... 0.6 of what the datasheet J predicts, identical for both modes and angles: the torque is produced as expected) |

The PLL input noise is larger than the true angle error (the PLL filters it); the square wave is noise limited on this board: 20 Hz PLL bandwidth
and a gentle torque ramp (200 A/s). Higher bandwidth (40 ... 70 Hz) lost lock with the violent step; with 3 V instead of 4.8 V one of four runs lost lock.
The sine mode is the more accurate one here (the carrier is not at the Nyquist frequency).

**Spin-up from standstill** (`python MC_tuner/hw_hfi_check.py spin pct=10,20,30,40`, GUI: *Enable* + *Run spin-up test*): IPD, then the speed loop on the HFI speed,
speed command = a percentage of the nominal speed (3000 rpm), rotor at a random position, free:

| | |
|---|---|
| Sine 3 kHz, PLL 40 Hz | 10 / 20 / 30 / 40 % (300 ... 1200 rpm): locked, speed within 1 % of the command, 6.6 ... 7.3 deg rms at the PLL input |
| Square wave, PLL 20 Hz | 10 / 20 / 30 % and 20 / 30 % in the negative direction: locked, speed within 1 %, 14 ... 18 deg rms; 6 of 6 starts at 20 % (with 4 pulse pairs one of four failed the polarity check: more pairs and `polMin` 0.6 % fixed it) |

**Start-up with IPD + HFI in the generated firmware** (`mcf_motor.c`, `python MC_tuner/hw_hfi_export.py`, `hw_gui_export_hfi.py`; ACT57BLF02, 24 V, handover at 20 % = 600 rpm):
sequence and timing from the board: scan 10 ... 40 ms, polarity 40 ... 90 ms, HFI run from 90 ms (standstill hold 100 ms, then the speed loop), handover after about 150 ms at
700 ... 850 rpm (HFI and estimator speeds within 10 %), RUNNING on the back-EMF estimator to 1200 / 1500 / 2400 rpm and stop, in both directions and both signal forms (sine, square);
a command of 300 rpm (below the handover speed) stays on HFI at 299 rpm; with the polarity threshold set impossible the I-f startup took over and reached 1200 rpm
(`hfi.fallbacks = 1`). Without the 100 ms standstill hold the square wave lost the rotor at the first torque (the demodulation filters need to settle); the speed command during
the HFI phase is limited to 1.15 x the handover speed, otherwise a free rotor passes the handover window (20 ms of agreement) before it can happen.

**Simulation** (`test_hfi_model.py`; the model reproduces the mid-period sampling, 30 mA noise and the saturation, motor as measured): pulses within 1.3 deg;
sine 1.2 ... 2.5 deg rms (blocked rotor 8 A, speed loop, free rotor to the speed limit), square wave 4 ... 8 deg rms.
With the idealised model first used (2-cycle delay, 6 mA noise) the square wave looked far better - that model did not show the problem the board showed.

### 4.7 PWM frequency of a generated project

Everything above is measured and tuned in the harness at 20 kHz (one current sample and one control step per PWM period).
A generated project can run its PWM at 2 ... 60 kHz (export table row *PWM frequency*); `fw_export.pwm_adapt` converts the
tuned values to its timing:

* **Control rate**: one control step per PWM period up to 30 kHz, above it one per two periods (ADC trigger postscaler
  `ADTR1PS`). The control step takes up to ~21 us on the dsPIC33AK (12.5 us plus ~8 us in speed-loop cycles), longer than
  the 16.7 us period of 60 kHz: without the divider every speed-loop cycle overran (124 % load, a lost control step every
  millisecond); with it the peak load at 30 kHz control is 63 %. `Ts` below is the control period.
* **Timing constants**: `MCF_TS`, the PWM period counts and duty limits (the minimum pulses keep their duration, so the duty
  window shrinks with the period: 80 % of the 20 kHz voltage at 60 kHz), the speed loop every round(f / 1 kHz) cycles, the
  low-speed di/dt of the estimator over a power-of-2 number of samples of about the same duration. Values counted in control
  cycles keep their duration (QEI speed window, HFI pulse / settle lengths; a pulse rounded to whole cycles keeps its
  volt-seconds), the I-f ramp per cycle keeps its rate, the dead-time voltage scales with the PWM frequency.
* **Current PI**: the loop delay is about 1.5 Ts (computation + zero-order hold). Its phase lag at the crossover
  `wc = Kp / L` (pole-zero design, section 4.1) is `1.5 Ts wc`. At a lower control rate wc is limited to
  `max(30 deg / (1.5 Ts), wc_tuned * f / 20 kHz)` - a phase margin of at least 60 deg, or the margin the tuned loop had -
  with Kp and Ki scaled together (the PI zero stays at R/L): a 1 kHz loop becomes 556 Hz at 10 kHz, 278 Hz at 5 kHz,
  111 Hz at 2 kHz. Faster control keeps the tuned gains (more margin).
* **Speed PI** (inertia measured): crossover `Kp_w * 1.5 pp^2 flux / J` at most 1/5 of the limited current loop.
* **HFI**: the sine carrier at most f / 5 (amplitude scaled with it: the same HF current `Vh / (wh L)`). The square-wave
  injection is demodulated from the first difference of the current, which the mid-period sampling attenuates by an amount
  that depends on the PWM timing; on the board it failed at 10 kHz and at 60 kHz, so at any timing other than the harness's
  the sine injection is used (`Vh_sine = Vh_square * pi * fh * Ts_20k`, about the same HF current). Above 40 kHz with the
  divider the control step is longer than the PWM period and the moment a new duty takes effect varies by up to 1.5 PWM
  periods: plain FOC is not affected, the HF injection is (warning).
* **Warnings**: fewer than 10 control cycles per electrical revolution at the maximum speed, HFI below 8 kHz control rate,
  a PWM frequency outside the range of the board file.

**Board** (`test_hw_pwm_export.py`, MCLV-48V-300W, dsPIC33AK512MC510, ACT57-type motor, measured R / L / flux, 1 kHz current
loop design): closed loop at 1000 rpm and stop at 2, 5, 10, 20, 30, 45 and 60 kHz (speed within 1 %), the ISR period follows
the control rate exactly; HFI start (scan, polarity, handover to the estimator) at 10, 20, 30 and 40 kHz.

---

## 5. Safety concept

Every test runs under `_watch()` (called while waiting and between captures):

| Check | Limit |
|---|---|
| firmware state | FAULT aborts with the decoded fault bits |
| phase current magnitude `|idq|` | `min(9 A, 1.2 x rated + 0.5 A)` |
| DC bus | 8 ... 55 V (firmware accepts 9 ... 52 V) |
| speed | 1.25 x the highest speed the test may command (rated speed, electrical-frequency and absolute caps); 2400 rpm without run-time motor parameters |
| writes | only whitelisted variables within ranges (`SafetyLimits.write`): gains, estimator parameters, test amplitudes, cogging table (+-1 A) |
| guard | the harness only accepts override writes with the guard key; on exit `safe_state()` clears all overrides, perturbations and the run command |

The firmware never brakes on a stop (it coasts, with the estimator tracking until the rotor is slow) and blocks braking current
when the bus voltage is high. Generated firmware: software phase-peak fault every control cycle at the export's overcurrent
trip; hardware comparator CMP3 on the DC-link current (filtered, 45 mV hysteresis) with its window near the full scale of the
IBUS sensing - the bootstrap / switching transients of the DC-link current trip any narrower window (user guide, section 10). A rotor that loses synchronism during the I-f drag trips the current limit; the tool then keeps
the points measured so far.

---

## 6. Results

### 6.1 Simulator: six motors, only nameplate data given

Each starts with the firmware configured for the ACT57BLF02; only pole pairs, rated current, voltage and speed are given
(`python test_wide_sim.py`). Errors against the true values:

| motor | R | Ld | Lq | flux | J | Tf | B |
|---|---|---|---|---|---|---|---|
| drone 3110 (7 pp, 45 mohm, 11/12 uH) | +0.6 % | -1.7 % | -2.3 % | -0.4 % | -0.4 % | +0.8 % | -9 % |
| ACT57BLF02 (4 pp, 0.24 ohm, 102/133 uH) | +0.3 % | -1.0 % | -0.9 % | -0.2 % | -0.1 % | 0.0 % | -1 % |
| Leadshine 200 W (5 pp) | +0.1 % | -1.6 % | -1.5 % | -0.2 % | +0.1 % | -0.5 % | +2 % |
| Hurst075 (5 pp, 2.8 ohm, 2.4 mH) | -0.3 % | -0.3 % | -0.5 % | +0.3 % | +0.6 % | -0.5 % | +1 % |
| gimbal (7 pp, 6 ohm, 1.2 mH) | +0.1 % | -1.1 % | -3.3 % | 0.0 % | +0.3 % | -1.0 % | +3 % |
| servo, high L / flux (4 pp, 1.5 ohm, 8/9 mH) | +0.2 % | -0.1 % | -0.1 % | +0.3 % | +0.3 % | +0.8 % | -6 % |

### 6.2 Board: measured from scratch

| | ACT57BLF02 (4 pp) | industrial outrunner (7 pp) | 3110 drone motor (7 pp) |
|---|---|---|---|
| R (line-neutral) | 0.241 ohm (datasheet 0.241) | 0.105 ... 0.110 ohm | 0.060 ... 0.064 ohm |
| Ld / Lq | 130 / 170 uH | 110-116 / 156-163 uH | 5.1-5.8 / 9.4-10.7 uH |
| flux linkage | 9.9 mV s | 5.99 mV s | 0.875-0.877 mV s |
| inertia | - | 7.4e-5 kg m^2 | 3.0e-5 kg m^2 |
| friction | - | Tf 13.8 mNm, B 29 uNm s/rad | 3.2-3.5 mNm + fan term |
| cogging | - | 21.8 mNm pp at 118 rpm, harmonic 6 | - |

The complete measurement takes about 90 s. Repeated runs agree to within a few percent; the spread of the flux over the
speed ladder is 0.2-4 %.

### 6.3 Current-loop tuning on the board (ACT57BLF02, 24 V, unloaded)

The tuned loops reach the 400 Hz target with overshoot below 8 %: the step in the [inductance section](#32-inductance-ld-lq-step-response-with-a-two-stage-fit)
is a real capture with the final gains (rise time about 1 ms).

---

## 7. Accuracy, limits and failure modes

* **Pole pairs** cannot be measured electrically (the Kv check gives a plausibility test only).
* **R** of a winding whose dead-time knee lies above the possible ramp current is uncertain; the log says so.
* **Back-EMF** needs a free shaft (a fan or propeller is fine). A heavy, high-friction rotor that stops within the coasting
  window falls back to the back-EMF *while dragging*, corrected for `R`, `Ld - L0` and the dead time.
* **Very low inductance** windings keep the 6th harmonic of the dead-time voltage as current ripple (+-0.8 A at 3600 rpm on the
  drone motor); the firmware has no dead-time compensation.
* **The I-f torque-gain seed** can be off by 2x on a fan load; the speed steps that follow measure the inertia properly.
* **Iq tuning with the rotor locked** can stay above the overshoot target on low-resistance motors (the pulses move the rotor);
  the gains then stay as designed from the measured `Lq`.
* **Cogging** is visible only where the estimator follows the rotor (about 120-250 rpm and up on this board, depending on the
  motor); at high speed its frequency is far above the speed-loop and estimator bandwidth and it is neither measurable nor
  relevant. The table is valid for the load condition it was measured in.
* The simulator tests the *procedure* (sizing, iterations, fallbacks), not the analogue front end.

---

## 8. Tests and reproducibility

| Command (in `MC_tuner/`) | Checks |
|---|---|
| `python test_ident_sim.py` | R, L, flux, inertia, friction against the simulator truth |
| `python test_core_sim.py` | current-loop autotune (d and q) |
| `python test_speed_sim.py` | speed identification and design |
| `python test_est_sim.py` | flux calibration and PLL filter scan |
| `python test_cog_sim.py` | cogging identification, A/B comparison, live switch |
| `python test_wide_sim.py` | six motors with very different parameters |
| `python test_server_*_sim.py`, `npm run selftest` (in `webgui/`) | the engine of the GUI and its tabs against the simulator |
| `python test_fw_source.py`, `test_server_export_sim.py` | firmware source editing, project export and build |
| `python test_pwm_export.py`, `test_hw_pwm_export.py COM3 [--run 1000]` | PWM frequency of a generated project: adaptation and builds; on the board |
| `python docs/make_algorithm_figures.py` | all figures of this document |

Real data used in the figures: `hw_out/autotune_d_*.csv` (current step), `dev/logs/*turnkey.log` (DC ramp, friction),
`dev/logs/bemf_600.npz` and `dev/logs/135625_caps.pkl` (back-EMF captures).
