# PI current controller tuner (Id / Iq) - pyX2Cscope custom GUI

Automated and manual tuning of the d/q current PI controllers of the **floating-point MCAF firmware**
(`mb_float.X`, dsPIC33AK128MC106 on the MCLV-48V-300W board, ACT57BLF02 motor at 24 V).
It uses the ported **test harness** (`mcf/mcf_test.*`) to inject a current perturbation and the X2Cscope
scope with a trigger on the perturbation edge.

```
python pi_tuner_gui.py                  # board: set port / ELF in the GUI (defaults COM3, mb_float.X ELF)
python pi_tuner_gui.py --sim            # offline demo with a simulated motor, no hardware
python test_core_sim.py                 # algorithm self-test against the simulator
python test_gui_sim.py                  # headless GUI smoke test (simulator)
python test_speed_sim.py / test_gui_speed_sim.py       # speed-loop tests (simulator)
python test_est_sim.py / test_gui_est_sim.py / test_fw_source.py   # estimator tab, firmware source updater
python test_ident_sim.py / test_gui_ident_sim.py                  # motor identification
python check_visibility.py 1480 900                                # every control visible in every tab
python hw_check.py guard|capture d|autotune dq 400     # command-line checks on the board
```
Requirements: `pip install -r requirements.txt` (Python 3.10+, pyX2Cscope 0.7, PyQt5, pyqtgraph, scipy).
The firmware on the chip **must be the harness build** (`dist/default/production/mb_float.X.production.hex`);
the GUI refuses to connect to firmware that does not match the ELF.

## GUI

| Area | Content |
|---|---|
| Connection | COM port, baud, ELF, simulation switch, live state / Vdc / fault flags |
| Motor data | rated voltage, rated current (peak), rated speed, pole pairs. Used to size the perturbation, the q test speed, the voltage-step check and a nameplate seed (R, L, safe Kp/Ki) |
| Perturbation / test settings | axis, Iq test mode, step amplitude, half period, d bias, test speed (each *auto* or manual), target bandwidth, max overshoot, loop delay |
| PI parameters | Kp [V/A] and Ki [V/A/s] for Id and Iq; **Read / Write / Revert**; plant model R, Ld, Lq (filled by identification, editable) and **Design PI from R, L @ bandwidth** |
| Actions | **Capture step response**, **Live** (repeat captures; with *write immediately* each edit of Kp/Ki is applied to the running controller), **Auto-tune selected axis / Id + Iq**, **STOP / SAFE STATE**, Clear fault |
| Plots | setpoint (`idqCmd`) vs measured current, and the PI output voltage, triggered on the perturbation edge (t = 0) |
| Metrics | rise time 10-90 %, overshoot, settling 5 %, steady-state error, identified R / L / delay |

## Method

1. **Perturbation** - the harness adds a square wave to the current reference (`mcf.test.sqwave.*`).
   Amplitude and half period follow the motor data: 12 % of rated current (d), 6 % (q locked), 10 % (q spinning);
   half period 4 ms (d), 2.5 ms (q locked), later 10 x the closed-loop time constant.
2. **Rotor handling** - Id test: commutation override at 0 rad/s and a d-axis bias (25 % of rated) hold the rotor,
   so the plant is the pure winding.  Iq test (default **locked**): same holding, iq pulsed with a small amplitude
   and a short half period, so the rotor hardly moves (no angle estimator, no speed loop, no speed-induced back-EMF).
   Option **spinning**: motor runs sensorless at the test speed; the fit then includes a speed-induced back-EMF
   term `kb * integral(i - mean)`.
3. **Identification** - point-wise regression `v(t-Td) = R i + L di/dt + c (+ dead-time term)` gives a first estimate, then a
   **closed-loop fit** (a simulation of the real PI loop + RL plant with the known gains is fitted to the recorded
   current) refines L, delay and R.  This is what separates L from the loop delay.
4. **Design** - pole-zero cancellation: `Kp = 2*pi*BW*L`, `Ki = 2*pi*BW*R` (separate Ld / Lq).
5. **Verification** - the new gains are applied, the step is captured again and the overshoot is checked;
   if it exceeds the target the bandwidth is lowered (x0.85) and the loop repeats (max 4 iterations).
   The result with the highest bandwidth that met the target is left in the controller.
   On any error the gains found at the start are restored.

## Motor identification tab (first tab)

Measures the motor with the board itself (wye winding assumed: phase-to-phase = 2 x line-to-neutral):

| Result | Method |
|---|---|
| phase-to-phase resistance [ohm] | d-axis current steps, rotor locked; closed-loop fit; repeated 3x |
| phase-to-phase inductance [mH] (d, q, mean) | same, q with R fixed from the d axis |
| BEMF constant [V/kRPM] (line-to-line peak and RMS) | back-EMF amplitude / its measured rotation rate at three speeds |
| inertia [kg*m^2] | torque gain `a` from speed steps, `J = 1.5 p^2 flux / a` |
| friction (Coulomb) [mNm] and damping (viscous) [uNm*s/rad] | steady unloaded iq against speed (1000-2000 rpm): `Kt*iq = Tf + B*w`, median of 3, outlier rejection |

Buttons measure each item separately or all (about 3 minutes); results can be copied to the other tabs and saved as CSV/JSON.
Results on the board (24 V, ACT57BLF02, unloaded):
R 0.481 ohm (line-to-neutral 0.2405), Ld 0.279 mH / Lq 0.336 mH phase-to-phase (139.5 / 168 uH), BEMF 6.88 V/kRPM line-to-line peak
(4.87 V/kRPM RMS), inertia 5.65e-5 kg*m^2, Coulomb friction 14 mNm, damping 26 uNm*s/rad. The inertia and the inductances are
larger than in the motorBench motor file (J 3.0e-5, Ld/Lq 102/132 uH); the Ld/Lq ratio and R agree. At 1250 rpm the unloaded iq was
reproducibly higher and unsettled (+60 mA, a speed-dependent effect), the fit rejects that speed.

## Window layout

All tabs use two fixed-width columns without scroll areas; the window minimum follows the content so that every button
and input stays fully visible (`python check_visibility.py 1480 900` verifies this for all tabs: visible, inside every
parent container, no truncated text).

## Speed loop tab

Same workflow for the speed PI (`mcf.ctl.piW.kp/ki`, units A per rad/s electrical and A per rad/s electrical per s)
while the motor **runs sensorless** at the test speed (default 30 % of rated speed, limited to 1000-1500 rpm).

* perturbation: square wave on the speed command (`mcf.test.sqwave.velocity`), default +-8 % of the test speed
  (+-40 rad/s el = +-96 rpm), half period about 5 integral time constants (80-200 ms)
* scope: slew-limited reference (`omegaCmd`), estimated speed, iq command of the speed PI, triggered on the edge
* plant model `w' = a*iq - b*w` (a = p*Kt/J, b = B/J): integral regression, then a closed-loop fit of the speed PI
  on the plant; the inertia follows from a (J = 1.5 p^2 lambda / a)
* design `Kp = wc/a`, `Ki = Kp*wc/ratio` (ratio 6 by default), then verified by measurement; the bandwidth is lowered
  until the measured overshoot is below the target (default 15 %)
* the measured rise time includes the speed-reference slew limit (2000 rad/s^2 mechanical in the firmware)
* results on the board (stock gains Kp 0.0141 / Ki 0.235: overshoot 20 %): a = 4025-4039 (rad/s el)/s per A (J ~ 5.5e-5 kg*m^2),
  tuned Kp 0.0171 / Ki 0.194 with 14.2 % overshoot, settling 190 ms
* the estimated speed carries a +-15 rpm ripple at the electrical frequency (80 Hz at 1200 rpm); it is present with
  the stock gains too and points to the residual phase-current offset / gain mismatch of the board, not to the speed loop

## Sensorless estimator tab

Tools for the PLL back-EMF estimator (`mcf.est.*`, parameters `mcf.estPar.*`).

* **Diagnostics** (motor runs at the test speed): the estimated back-EMF vector (`mcf.est.es`) is fitted with a rotating
  vector. Its rotation rate is the *true* electrical speed (independent of the flux parameter), its amplitude divided by
  that speed is the flux linkage. Also reported: PLL angle error (from the filtered e_d), speed noise, the ripple at the
  electrical frequency and the DC part of the measured alpha/beta currents.
* **Calibrate flux linkage**: three speeds, mean flux, ramped write (<= 4 % per step), verification. A flux error shows up as a
  static angle error of about `(flux_param / flux_true - 1)` rad, not as a speed error (the PLL locks to the true speed).
* **Auto-tune PLL filters**: both filter poles are scaled together (x0.5 ... x2); each candidate is judged during speed steps by
  steady angle error, dynamic angle-error peak and speed noise; the best one is written.
* **Rs / L0** can be taken from the current-loop tab; all parameters can be edited live while the diagnostics repeat.
* The run-time parameters exist only in firmware built after this feature (`mcf.estPar.magic == 0xE57A`); with older firmware
  the tab measures but refuses to write (the struct sits at the end of `MCF_DATA`, so older flashes stay compatible with the ELF).
* results on the board (read-only diagnostics, 1200 rpm): true speed 1200 rpm = estimate, back-EMF 4.78 V, flux 9.50 mV*s against
  the parameter 9.28 mV*s (+2.4 %), mean angle error -1.3 deg (= the 2.4 %), ripple at the electrical frequency 12 rpm /
  +-1 deg while the DC current offsets are only +52 / -27 mA, so that ripple is not an offset-calibration problem

## Writing the parameters into the firmware source

Button **Update firmware source...** (top right): shows a table of all tuned values (current PI d/q, speed PI, estimator
Rs / L0 / Ke / filter poles, identified Ld / Lq) with the value in `mcf_config.h`, a unified diff preview, and writes the
checked macros after confirmation. Only the value of the existing `#define` is replaced; a timestamped backup goes to
`backups/`, every change is logged in `firmware_updates.log`. **Build firmware** runs the MPLAB X `make`; programming the
hex is still done with MPLAB X. `fw_source.py` can also be used from scripts. The firmware reads the macros at start-up
(`MCF_KP_ID/KI_ID/KP_IQ/KI_IQ`, `MCF_KP_W/KI_W`, `MCF_RS`, `MCF_L0`, `MCF_KE_MECH`, `MCF_PLL_KFILT_ESDQ/VEL`).

## Safety (enforced by the tool, `SafetyLimits` in `pi_tuner_core.py`)

* writes only to an allow-list with ranges, e.g. perturbation <= 2 A, d bias <= 3 A, test speed 1000-1500 rpm (friction map up to 2000 rpm, abort above 2400 rpm),
  Kp <= 2 V/A, Ki <= 20000 V/A/s (current loop), speed step <= 100 rad/s el, speed Kp <= 0.5, Ki <= 100, estimator Rs 0.05-2 ohm, L0 20-1000 uH, flux 2-30 mV*s, filter poles 100-3000 / 50-2000 rad/s (written only when the firmware reports the run-time parameter struct); anything else raises an error
* the harness guard key (`0xD1A6`) is set only during a test and cleared afterwards
* the test aborts and applies the safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A), Vdc outside
  14-26 V, |speed| > 2000 rpm, or the STOP button
* safe state = perturbation off, run off, overrides off, normal mode, remote off, guard cleared
* closing the window / disconnecting applies the safe state

## Results on the board (24 V, ACT57BLF02, unloaded)

* guard key: overrides ignored without the key, accepted with it, cleared afterwards
* identified: R = 0.233 - 0.238 ohm (datasheet 0.241), Ld = 130 uH, Lq = 165 - 175 uH
  (Ld/Lq = 0.77, same ratio as the motorBench data 102 / 132.5 uH; absolute values about 28 % higher)
* the PI voltage step gives dV/dI = 0.238 ohm, which confirms the current and voltage scaling of the float firmware
* auto-tune at 400 Hz: Id Kp 0.326 V/A, Ki 587 V/A/s (rise 0.75 ms, overshoot 3.6 %);
  Iq Kp 0.359 V/A, Ki 502 V/A/s (overshoot 7.6 %, bandwidth reduced to 340 Hz to meet the 8 % target)
* tuned gains run the motor at 1000 / 1500 / 1000 rpm without faults (estimate 1003 / 1503 / 999 rpm)
* captures and screenshots: `hw_out/`

## Limits of this tool

* targets the float firmware (`mcf.*` variables); the fixed-point MCAF build has no test harness and a different data model
* the gains are written to RAM only; a reset restores the compile-time motorBench values (`KIP`/`KII` in `foc_params.h`)
* the Iq result depends on the plant model; the verification step reports the measured overshoot, which at low
  currents is affected by the dead-time voltage (not compensated in this firmware)
* identification assumes a loop delay of about 1.5 control periods as a start value; the closed-loop fit refines it
