# MCAF float tuner - motor identification, controller and estimator tuning GUI

A desktop tool (PyQt5 + pyX2Cscope) that measures the motor and tunes the **floating-point MCAF firmware**
(`mb_float.X`, dsPIC33AK128MC106 on the **MCLV-48V-300W** board, ACT57BLF02 motor at 24 V) over the X2Cscope UART:

* **motor parameters** - phase resistance, Ld / Lq, BEMF constant, inertia, friction and damping
* **current controllers** (Id, Iq PI)
* **speed controller** (speed PI)
* **sensorless estimator** (flux linkage, PLL filter poles, Rs / L0 model)

Everything can be done with **one click** on the *Turnkey* tab, or step by step on the other tabs.
The tuned values are written to the controller RAM and can be transferred into the firmware source (`mcf_config.h`).

![Turnkey tab after a run](docs/img/tab_0.png)

---

## Contents

1. [Quick start](#1-quick-start)
2. [Installation](#2-installation)
3. [Connecting to the board](#3-connecting-to-the-board)
4. [The main window](#4-the-main-window)
5. [Turnkey tab - everything with one click](#5-turnkey-tab---everything-with-one-click)
6. [Motor identification tab](#6-motor-identification-tab)
7. [Current loop tab](#7-current-loop-tab-id--iq)
8. [Speed loop tab](#8-speed-loop-tab)
9. [Sensorless estimator tab](#9-sensorless-estimator-tab)
10. [Keeping the results: firmware source and build](#10-keeping-the-results-firmware-source-and-build)
11. [Safety](#11-safety)
12. [Troubleshooting](#12-troubleshooting)
13. [Files, tests and command line](#13-files-tests-and-command-line)
14. [Technical reference](#technical-reference) (methods, measured results, limits)

---

## 1. Quick start

1. Program the board with the harness firmware `mb_float.X/dist/default/production/mb_float.X.production.hex`
   (MPLAB X / IPE, onboard PKoB4). Power the board with 24 V, shaft free, no load.
2. Start **`pi_tuner/pi_tuner_gui.exe`** (no Python needed) - or `python pi_tuner_gui.py`.
3. Port `COM3` (the PKoB4 virtual COM port) and the ELF are preset; leave *Simulation* unchecked and press **Connect**.
   The status line turns green: `state STOPPED   Vdc 24.0 V`.
4. Check the **Motor data** (rated voltage, rated peak current, rated speed, pole pairs).
5. On the **Turnkey** tab press **Run turnkey tuning** and wait about 5-6 minutes.
6. Look at the before / after table. To keep the values after a reset: **Write results into the firmware source...**,
   then **Build firmware** and program the new hex.

No hardware at hand? Tick **Simulation (no hardware)** (or start with `--sim`) and everything works against a simulated motor.

## 2. Installation

### Executable (recommended for users)

`pi_tuner/pi_tuner_gui.exe` is a single Windows executable that contains Python and all libraries.

* Keep it **inside the `pi_tuner` folder** of this repository: it finds the firmware ELF
  (`../mb_float.X/dist/default/production/mb_float.X.production.elf`), `mcf_config.h`, its settings file and the
  backup folder relative to its own location. Elsewhere it still runs, but you have to choose the ELF and
  `mcf_config.h` paths by hand.
* The first start takes a few seconds (the exe unpacks itself to a temporary folder).
* There is no console window; error tracebacks go to `pi_tuner_gui.log` next to the exe.
* Command-line options work as for the script: `pi_tuner_gui.exe --sim`, `--port COM5`, `--elf path\to\file.elf`.
* Rebuild it after code changes: `powershell -ExecutionPolicy Bypass -File build_exe.ps1` (needs `pip install pyinstaller`).

### From source (for development)

```
pip install -r requirements.txt        # Python 3.10+, pyX2Cscope 0.7, PyQt5, pyqtgraph, numpy, scipy, pyserial
python pi_tuner_gui.py                 # board
python pi_tuner_gui.py --sim           # simulator
```

### Also needed

* **Firmware**: the harness build of `mb_float.X` (contains the test harness `mcf.test.*` and the run-time
  estimator parameters `mcf.estPar.*`). The GUI checks this at connect and refuses firmware that does not match the ELF.
* **MPLAB X** (only for *Build firmware* and for programming the hex).

## 3. Connecting to the board

![Connection, motor data and firmware source strip](docs/img/tab_1.png)

The strip at the top of the window is the same on every tab.

| Field | Meaning |
|---|---|
| **Port** | Virtual COM port of the PKoB4 on the MCLV-48V-300W (usually `COM3`; the list shows all ports found; **Refresh** rescans, e.g. after plugging in the board) |
| **Baud** | 115200 (as in the firmware) |
| **ELF** | ELF file of the firmware that is **on the chip** - variable addresses are taken from it. `...` opens a file dialog |
| **Simulation (no hardware)** | Use the built-in motor simulator instead of the board |
| **Connect / Disconnect** | Connects, checks the firmware, reads all gains and estimator parameters into the GUI. Disconnect (and closing the window) applies the safe state first |
| **Status line** | Firmware state, DC bus voltage and the active faults in plain text (overcurrent, overvoltage, undervoltage, hardware fault, calibration, stall, overspeed), refreshed every second; red on a fault |

**Motor data (nameplate)** - rated DC voltage, rated *peak* current, rated speed and pole pairs. They size the test
signals (perturbation amplitude, d-axis holding current, test speeds), the current abort limit
(`min(9 A, 1.2 x rated + 0.5 A)`) and a first nameplate guess of R, L and safe gains shown in grey below the fields.

Settings (motor data, targets, port, ELF) are saved to `pi_tuner_settings.json` when you connect and when you close the window.

## 4. The main window

| Element | Purpose |
|---|---|
| Top strip | Connection, motor data, firmware source (`mcf_config.h` path, **Update firmware source...**, **Build firmware**) |
| Tabs | **Turnkey**, **Motor identification**, **Current loop (Id / Iq)**, **Speed loop**, **Sensorless estimator** |
| Log (bottom) | Every step, measured value and decision with a time stamp - read it when something is unclear |

Common rules on all tabs:

* Only one operation runs at a time; while it runs the other buttons are disabled.
* **STOP / SAFE STATE** (red, on every tab) is always enabled while connected. It ends the running operation and puts
  the board into the safe state (perturbation off, motor off, overrides off, remote control off, harness key cleared).
* The motor is **never braked to a stop**: on STOP, at the end of a test or on any stop request the firmware holds
  zero current while the estimator follows the coasting rotor, releases the inverter below 500 rpm and reports
  `STOPPED` 0.7 s later (state `STOPPING` meanwhile, up to ~30 s). Tests that need a standstill wait for this. While
  running, braking current is cut to zero whenever the DC bus rises 2 V above the supply voltage (at most 54 V), so slowing down never trips overvoltage
  (`MCF_VDC_REGEN_*`, `MCF_STOP_TRACK_*` in `mcf_config.h`).
* **Clear fault** clears a latched firmware fault (e.g. after an overcurrent trip).
* Every value the GUI writes goes to the controller **RAM**. A reset of the board restores the compiled-in values
  (see [section 10](#10-keeping-the-results-firmware-source-and-build)).
* Fields marked **auto** are computed from the motor data; untick *auto* to enter your own value.

## 5. Turnkey tab - everything with one click

![Turnkey tab](docs/img/tab_0.png)

**Run turnkey tuning** runs these stages in order:

| # | Stage | What happens | Motor |
|---|---|---|---|
| 1 | **Motor parameter measurement** | R, Ld, Lq (current steps, rotor locked), BEMF constant (3 speeds), friction and damping (5 speeds), inertia (speed steps) | held, then spinning 1000-2000 rpm |
| 2 | **Estimator model from the measurement** | measured Rs, L0 = (Ld+Lq)/2 and flux linkage are written to the estimator | stopped |
| 3 | **Current controller (Id + Iq)** | auto-tune of both current PIs (identify, design, verify, lower the bandwidth until the overshoot target is met) | held (rotor locked) |
| 4 | **Speed controller** | auto-tune of the speed PI with speed steps around the test speed | spinning |
| 5 | **Sensorless estimator** | flux linkage calibration at three speeds, then a scan of the PLL filter poles; the best set is written | spinning |

The stage order matters: the estimator model gets the measured motor values before the motor is run sensorless for
the speed tuning, and the current loop is tuned before the speed loop that sits on top of it.

**Controls**

| Control | Meaning |
|---|---|
| **Sequence** check boxes | Deselect stages you do not want. With stage 1 off, stage 2 uses the result shown on the *Motor identification* tab |
| **Targets** | Current-loop bandwidth and max overshoot, speed-loop bandwidth and max overshoot. These are the *same* settings as on the current-loop and speed-loop tabs (changing one changes the other) |
| **Run turnkey tuning** | Starts the sequence (green button) |
| **STOP / SAFE STATE** | Ends the run - see below |
| **Write results into the firmware source...** | Opens the `mcf_config.h` dialog with all tuned values ([section 10](#10-keeping-the-results-firmware-source-and-build)) |

**Display**

* **Progress bar** with the running stage and the elapsed time (the percentage is an estimate based on typical stage durations).
* **Stage table** - status (*pending, running, done, skipped, failed*), time and a one-line result per stage.
* **Last captured trace** - the newest scope capture of any stage (current steps, speed steps, back-EMF).
* **Before / After table** - every controller and estimator value before and after the run (changed values in green),
  followed by the measured motor parameters.

**When something goes wrong** - if a stage fails (fault, limit exceeded, identification without a result) or you press
STOP, the run ends, the motor is stopped and **all controller and estimator values are written back to the state before
the run**. The measured motor data stays on the screen. Stages 2 and 5 are *skipped* (not failed) on firmware without
run-time estimator parameters.

Duration: about 5-6 minutes on the board (the measurement alone about 3 minutes), about 70 s in the simulator.
Speeds and repeats of the measurement are taken from the *Motor identification* tab, the test speed and step size of
the speed tuning from the *Speed loop* tab.

## 6. Motor identification tab

![Motor identification tab](docs/img/tab_1.png)

Measures the motor with the board itself (wye winding assumed: phase-to-phase = 2 x line-to-neutral).

| Control | Meaning |
|---|---|
| **Repeats per measurement** | Captures per item (mean and spread are reported). Default 3 |
| **Speeds [rpm]** | 3-5 speeds between 120 (3 % of nominal) and 2000 rpm; the first three are used for the BEMF constant, all for friction |
| **R and L (rotor locked)** | d-axis current steps with the rotor held by a d current; R and Ld from the d axis, Lq from q-axis pulses |
| **BEMF constant** | back-EMF amplitude divided by its independently measured rotation rate at three speeds |
| **Friction and damping** | steady unloaded iq at each speed: `Kt*iq = Tf + B*w` (outlier speeds are rejected) |
| **Inertia** | torque gain from speed steps: `J = 1.5 p^2 flux / a` |
| **Cogging test speed / averaging time** | speed (default 300 rpm) and averaging time (8 s) of the cogging measurement |
| **Cogging torque (about 1 minute)** | speed-synchronous torque ripple (cogging, current-offset ripple) as 12 harmonics of the electrical angle, plus the compensation table (see below) |
| **Compensation: ON / OFF** | live switch of the cogging compensation on the running target (`mcf.cog.gain` = 1 / 0) |
| **Compare with / without compensation** | runs the motor at the cogging speed and measures the speed ripple with the table off and on (the identified table, or the one in the target) |
| **Measure all (about 3 minutes)** | all of the above |
| **Apply to the other tabs** | copies R, Ld, Lq to the current-loop plant model and Rs, L0, flux to the estimator fields (*not* written to the board) |
| **Save report...** | CSV table plus a JSON file with the raw SI values |
| **Clear results** | empties the table |

The results table shows phase-to-phase resistance and inductances (d, q, mean), BEMF constant (line-to-line peak
and RMS), torque constant, inertia, Coulomb friction and viscous damping. The left plot shows the last capture, the right
plot the friction fit (rejected speeds as red crosses). If inertia or friction is measured without the BEMF constant,
the flux value of the estimator tab is used for the torque constant (the log says so).

## 7. Current loop tab (Id / Iq)

![Current loop tab](docs/img/tab_2.png)

**Perturbation / test settings**

| Field | Meaning |
|---|---|
| **Axis** | Id (rotor held on the d axis) or Iq |
| **Step amplitude**, **Half period**, **d bias**, **Test speed** | square-wave perturbation added to the current reference; *auto* sizes them from the motor data |
| **Target bandwidth** | closed-loop bandwidth for the design (default 400 Hz) |
| **Max overshoot** | auto-tune lowers the bandwidth until the measured overshoot is below this (default 8 %) |
| **Loop delay (ident.)** | start value of the loop delay for the identification (the fit refines it) |
| **Iq test mode** | *rotor locked* (default: rotor held, iq pulsed briefly) or *motor spinning* (sensorless at the test speed) |

**PI controller parameters** - Kp [V/A] and Ki [V/A/s] for Id and Iq, with Ti = Kp/Ki.
**Read from target** / **Write to target** / **Revert to initial** (values found at connect).
**Plant model** R, Ld, Lq is filled by every capture and can be edited; **Design PI from R, L @ bandwidth** computes
`Kp = 2*pi*BW*L`, `Ki = 2*pi*BW*R` (press *Write to target* afterwards).

**Actions**

| Button | Meaning |
|---|---|
| **Capture step response** | one capture with the current gains: plots and metrics, identifies R and L |
| **Live (repeat capture)** | captures continuously; with *write immediately while live* every Kp / Ki edit is applied at once - tune by hand and watch the response. Press again to stop |
| **Auto-tune selected axis** / **Auto-tune Id + Iq** | identify, design, verify, lower the bandwidth if needed; the best result stays in the controller, on error the start gains are restored |

The plots show setpoint and measured current, and the PI output voltage, triggered on the perturbation edge (t = 0).
Below: rise time 10-90 %, overshoot, settling time 5 %, steady-state error, the design prediction and the identified R / L / delay.

## 8. Speed loop tab

![Speed loop tab](docs/img/tab_3.png)

The motor runs sensorless at the test speed; a square-wave speed perturbation is added to the speed command.

| Field | Meaning |
|---|---|
| **Test speed** | default 30 % of rated speed, limited to 1000-1500 rpm |
| **Step amplitude (+-)** | in rad/s electrical; the label below converts it to rpm |
| **Half period** | auto = about 5 integral time constants (80-200 ms) |
| **Target bandwidth** / **wc / wi** / **Max overshoot** | design targets (defaults 15 Hz, ratio 6, 15 %) |
| **Speed PI** | Kp [A per rad/s el], Ki [A per rad/s el per s]; Read / Write / Revert like on the current tab |
| **Plant model** `w' = a*iq - b*w` | a (torque gain) and b (friction) from the identification; the inertia estimate is shown |
| **Design speed PI from a @ bandwidth** | `Kp = wc/a`, `Ki = Kp*wc/ratio` |

Actions: **Capture step response**, **Live**, **Auto-tune speed loop** (same behaviour as on the current tab).
Plots: perturbation target, slew-limited reference and estimated speed; below, the iq command of the speed PI.
The rise time includes the speed-reference slew limit of the firmware.

## 9. Sensorless estimator tab

![Sensorless estimator tab](docs/img/tab_4.png)

| Element | Meaning |
|---|---|
| **Estimator parameters** | Rs, L0 = (Ld+Lq)/2, flux linkage (with Ke), e_dq filter pole, speed filter pole; Read / Write / Revert |
| **Use R and L from the current-loop tab** | copies the plant model into Rs and L0 |
| **Diagnostic speed** | speed for the diagnostics (auto from the motor data) |
| **write the result to the target** | if unticked, flux calibration and PLL scan only measure |
| **Capture diagnostics** | true speed (from the back-EMF rotation), estimated speed, back-EMF amplitude, flux, PLL angle error, speed noise and ripple, DC part of the currents |
| **Live diagnostics** | repeats the diagnostics; parameter edits are written immediately |
| **Calibrate flux linkage** | flux from three speeds, written in small steps, then verified |
| **Auto-tune PLL filters** | scales both filter poles together (x0.5 ... x2), judges angle error and speed noise during speed steps, writes the best |

A wrong flux parameter shows up as a static PLL angle error of about `(flux_param / flux_true - 1)` rad, not as a speed
error - the metrics line says when a calibration is recommended. Writing needs firmware with run-time estimator
parameters (`mcf.estPar.magic == 0xE57A`); otherwise the tab measures only and says so.

## 10. Keeping the results: firmware source and build

All values are written to RAM. To make them permanent:

1. **Update firmware source...** (top strip) or **Write results into the firmware source...** (turnkey tab).
   The GUI reads the current values back from the board and shows a table of all macros (current PI d/q, speed PI,
   estimator Rs / L0 / Ke / filter poles, Ld / Lq) with the old value in `mcf_config.h`, the new value and a diff preview.
   Tick the ones you want and apply. Only the value of the existing `#define` changes; a timestamped backup goes to
   `pi_tuner/backups/`, every change is logged in `pi_tuner/firmware_updates.log`.
2. **Build firmware** runs the MPLAB X `make` for `mb_float.X` (log line *build OK* or the first errors).
3. Program `mb_float.X/dist/default/production/mb_float.X.production.hex` (MPLAB X / IPE), reconnect the GUI.


### Parameters / firmware export tab

The last tab (after *Sensorless estimator*) lists every identified and tuned parameter (Rs, Ld, Lq, L0, flux linkage / Ke, the
three PI controllers, the estimator filter poles, pole pairs, rated current; inertia, friction and damping for information) with
its source (*measured* when it equals the Motor identification result) and the firmware macro it is written to.

**Generate MPLAB X project** creates `<output directory>\<name>.X`: a standalone project for dsPIC33AK128MC106 / MCLV-48V-300W with
X2Cscope and **without** the test harness. Compared with `mb_float.X` the production firmware has no harness code or test states,
the estimator parameters are compile-time constants (no divide in the ISR), sin/cos is a polynomial, and the project is compiled
with -O2 (selectable: -O3, -Os, -O1). The PI gains stay writable over X2Cscope. Unused MCAF sources are left out. The source
project (`mb_float.X`, taken from the `mcf_config.h` path) is not modified; all other settings (ADC scaling, startup, protection
thresholds) are taken over from its `mcf_config.h` - review them for another motor. *Build generated project* runs MPLAB X's make.
The template of the production firmware is in `fw_template/` (`mcf.c`, `mcf.h`, `main.c`), the generator is `fw_export.py`,
test: `python test_gui_export_sim.py`.

## 11. Safety

The tool enforces its own limits (`SafetyLimits` in `pi_tuner_core.py`), independent of the firmware protection:

* **Write allow-list with ranges** - e.g. perturbation <= 2 A, d bias <= 3 A, current Kp <= 2 V/A, Ki <= 20000 V/A/s,
  speed Kp <= 0.5, test speeds 1000-1500 rpm (friction map up to 2000 rpm). Anything else is refused.
* **Watch during every test** - abort and safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A),
  DC bus outside 8-55 V, |speed| > 2400 rpm, or STOP.
* The test-harness key is set only during a test and cleared afterwards.
* Auto-tune and turnkey restore the previous values on any error.
* Disconnecting and closing the window apply the safe state.

These checks run over the UART and react within tens of milliseconds - they catch a wrong direction, not a hardware
short circuit. Keep the board's own protection active and use a current-limited 24 V supply. The motor turns during
the speed, estimator, BEMF, friction and inertia steps (up to 2000 rpm): keep the shaft free and clear.

## 12. Troubleshooting

| Symptom | Cause / remedy |
|---|---|
| *connect failed* / timeout | wrong COM port, port open in another program (MPLAB Data Visualizer, a terminal, a second GUI instance), board not powered |
| *the firmware on the chip does not match this ELF* | program the harness hex that belongs to the selected ELF, or select the right ELF |
| Status line red, `FAULT 0x....` | a firmware protection tripped: check supply and motor, then **Clear fault** |
| *ABORTED: \|I\|=... above the abort limit* | rated current in the motor data too low, or gains too aggressive; lower the bandwidth |
| *DC bus ... outside [8.0, 55.0] V* | supply voltage; the firmware accepts a 9-52 V supply (undervoltage 8 V, overvoltage 56 V) |
| *identification failed* | perturbation too small for the noise (untick *auto* and increase the amplitude) or a loose motor connection |
| R too high / L scattered on a low-inductance motor | the dead-time voltage drop is smoothed over several amperes by the large PWM ripple and looks like extra resistance, and the stock gains make the current loop answer within 1-2 samples. *Measure motor* therefore fits R from a DC current ramp first (log line `DC resistance ramp ...`), temporarily lowers the current-loop gains so the step is resolved (`loop too fast for L ...`), and restores the original gains afterwards |
| Estimator buttons greyed out / "measure only" | the firmware has no run-time estimator parameters - build and flash the current firmware |
| Values gone after a reset | they were only in RAM - see [section 10](#10-keeping-the-results-firmware-source-and-build) |
| The exe shows nothing / closes | look into `pi_tuner_gui.log` next to the exe |
| Speed ripple at the electrical frequency | known board effect (current offset / gain mismatch), not a speed-loop problem - see the reference below |

## 13. Files, tests and command line

| File | Content |
|---|---|
| `pi_tuner_gui.exe` | the GUI as a single executable (built with `build_exe.ps1`) |
| `pi_tuner_gui.py` | the GUI |
| `pi_tuner_core.py` | engine: backends (hardware / simulator), safety limits, identification, design, auto-tune, turnkey |
| `fw_source.py` | reading and updating `mcf_config.h` |
| `pi_tuner_settings.json` | saved GUI settings |
| `hw_check.py` | command-line checks on the board (`guard`, `capture d`, `autotune dq 400`) |
| `make_doc_screenshots.py` | regenerates the screenshots in `docs/img/` from a simulator run |
| `test_*.py`, `check_visibility.py` | tests (simulator, headless) |

```
python test_core_sim.py                          # current-loop algorithm against the simulator
python test_speed_sim.py / test_gui_speed_sim.py # speed loop
python test_est_sim.py / test_gui_est_sim.py     # estimator tab, firmware source dialog
python test_ident_sim.py / test_gui_ident_sim.py # motor identification
python test_gui_turnkey_sim.py                   # turnkey: full run, then a run stopped mid-way (values must be restored)
python test_gui_sim.py                           # current-loop GUI smoke test
python test_fw_source.py                         # mcf_config.h updater
python check_visibility.py 1480 900              # every control visible and not truncated on every tab
python test_gui_hw.py / test_gui_hw_speed.py / test_gui_hw_ident.py   # the same on the board (motor runs!)
```

---

# Technical reference

## Current loop - method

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

## Turnkey sequence (implementation)

`MotorIdTuner.turnkey()` in `pi_tuner_core.py` chains the existing routines - each stage keeps its own safety handling:
`measure_all` -> `_apply_model` (Rs, L0, flux to `mcf.estPar`; values outside the write limits are skipped) ->
`autotune(["d", "q"])` (rotor locked) -> `autotune_speed` -> `calibrate_flux` + `tune_pll`.
A snapshot of all gains and estimator parameters is taken first; on any exception (including STOP) the motor is stopped
and the snapshot is written back, ignoring the STOP flag for those writes. A stage that cannot run on the target raises
`TurnkeySkip` and is reported as *skipped*. Progress is reported through `on_stage(key, status, seconds, text)`.
## Motor identification - method and results

Measures the motor with the board itself (wye winding assumed: phase-to-phase = 2 x line-to-neutral):

| Result | Method |
|---|---|
| phase-to-phase resistance [ohm] | d-axis current steps, rotor locked; closed-loop fit; repeated 3x |
| phase-to-phase inductance [mH] (d, q, mean) | same, q with R fixed from the d axis |
| BEMF constant [V/kRPM] (line-to-line peak and RMS) | back-EMF amplitude / its measured rotation rate at three speeds |
| inertia [kg*m^2] | torque gain `a` from speed steps, `J = 1.5 p^2 flux / a` |
| friction (Coulomb) [mNm] and damping (viscous) [uNm*s/rad] | steady unloaded iq against speed (1000-2000 rpm): `Kt*iq = Tf + B*w`, median of 3, outlier rejection |

Buttons measure each item separately or all (about 3 minutes); results can be copied to the other tabs and saved as CSV/JSON.

### Cogging torque: identification and compensation

Cogging and other speed-synchronous torque ripple (ADC offset ripple, 1st / 2nd electrical harmonic) disturb the speed at low speed.
There is no position sensor, so the harmonic content is found from the speed ripple at one low speed (default 300 rpm, where the
estimator still follows the rotor):

1. The firmware (`mcf.cog`, harness and production) demodulates the speed ripple against `cos / sin(h*theta)`, h = 1 ... 12
   (`rc1, rs1 ... rc12, rs12`, `accN`).
2. With the table at zero the demodulated ripple is the disturbance `rho0`; with a small test table `a_h = 0.03 A` the response
   `g* = (rho1 - rho0) / 0.03` of the plant (current loop, inertia, estimator filters) is measured for every harmonic.
3. Table `= -rho0 / g*`, then two residual corrections `table -= rho / g*` (a wrong `g*` only slows the convergence).
4. Result: peak-to-peak torque, dominant harmonic and the table `a1, b1 ... a12, b12` [A] (`T(theta) = -Kt * iq_ff(theta)`).

**Compensation:** `iq_ff = sum_h g_h (a_h cos(h*theta + phi_h) + b_h sin(h*theta + phi_h))` is added to the q-current command while the
estimator is in control (RUNNING). `g_h, phi_h` are the inverse of the first-order current loop (`Kp/L`) and the voltage delay at the present
speed, so one table is valid for all speeds; it is faded out between `MCF_COG_RPM_FULL` (1000 rpm) and `MCF_COG_RPM_ZERO` (2000 rpm) and
below `MCF_COG_RPM_MIN` (120 rpm, estimator). `mcf.cog.gain` (0 ... 1) can be changed live over X2Cscope.

**Visualisation:** two plots under the traces show the speed ripple over one electrical revolution without (orange) and with (green)
compensation, and the identified cogging torque curve in mNm; the table lists the peak-to-peak speed ripple of both. The identification
fills them from its last pass, *Compare* re-measures both states at the same speed.

The table is part of the firmware source: *Update firmware source...* (macro `MCF_COG_TABLE`) and the firmware export write it, the report
(CSV / JSON) contains it. The measurement needs the harness firmware with the `mcf.cog` block (build and flash the current `mb_float.X`).
`test_cog_sim.py` checks the procedure against the simulator.
Limits: the ripple is only visible where the estimator follows the rotor (about 250 rpm and above on this board); at high speed the cogging
frequency is far above the speed-loop and estimator bandwidth, so it is neither measurable nor relevant there.
Results on the board (24 V, ACT57BLF02, unloaded):
R 0.481 ohm (line-to-neutral 0.2405), Ld 0.279 mH / Lq 0.336 mH phase-to-phase (139.5 / 168 uH), BEMF 6.88 V/kRPM line-to-line peak
(4.87 V/kRPM RMS), inertia 5.65e-5 kg*m^2, Coulomb friction 14 mNm, damping 26 uNm*s/rad. The inertia and the inductances are
larger than in the motorBench motor file (J 3.0e-5, Ld/Lq 102/132 uH); the Ld/Lq ratio and R agree. At 1250 rpm the unloaded iq was
reproducibly higher and unsettled (+60 mA, a speed-dependent effect), the fit rejects that speed.

## Window layout

All tabs use two fixed-width columns without scroll areas; the window minimum follows the content so that every button
and input stays fully visible (`python check_visibility.py 1480 900` verifies this for all tabs: visible, inside every
parent container, no truncated text).

## Speed loop - method and results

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

## Sensorless estimator - method and results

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
  8-55 V, |speed| > 2400 rpm, or the STOP button
* safe state = perturbation off, run off, overrides off, normal mode, remote off, guard cleared
* closing the window / disconnecting applies the safe state

## Current loop - results on the board (24 V, ACT57BLF02, unloaded)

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
* the gains are written to RAM only; a reset restores the compile-time values from `mcf_config.h` (see section 10)
* the Iq result depends on the plant model; the verification step reports the measured overshoot, which at low
  currents is affected by the dead-time voltage (not compensated in this firmware)
* identification assumes a loop delay of about 1.5 control periods as a start value; the closed-loop fit refines it
