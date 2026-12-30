# MC tuner - motor identification, controller and estimator tuning GUI

*(called "PI tuner" up to December 2026: the folder was `pi_tuner/`, the program `pi_tuner_gui.py` / `pi_tuner_gui.exe`; settings of an earlier installation, `pi_tuner_settings.json`, are taken over automatically)*

A desktop tool (Electron + Svelte GUI in `webgui/`, Python engine with pyX2Cscope) that measures the motor and tunes the **floating-point MCAF firmware**
(`mb_float.X`, dsPIC33AK128MC106 on the **MCLV-48V-300W** board, ACT57BLF02 motor at 24 V) over the X2Cscope UART:

* **motor parameters** - phase resistance, Ld / Lq, BEMF constant, inertia, friction and damping - of **any** motor the
  board can drive: nothing but pole pairs and rated current has to be known, the firmware does not have to be built
  for the motor (on the board: a 3110 900 kV drone motor with 60 mohm / 5 ... 10 uH / 0.88 mV*s and an industrial
  outrunner with 0.1 ohm / 110 ... 160 uH / 6 mV*s; in the simulator up to a servo with 9 mH and 60 mV*s, see
  [wide parameter range](#motor-identification-over-a-wide-parameter-range))
* **current controllers** (Id, Iq PI)
* **speed controller** (speed PI)
* **sensorless estimator** (flux linkage, PLL filter poles, Rs / L0 model)

Everything can be done with **one click** on the *Turnkey* tab, or step by step on the other tabs.
The tuned values are written to the controller RAM; to keep them, the GUI generates a separate firmware project with them
([section 10](#10-keeping-the-results-separate-project)).

![Turnkey tab after a run](docs/img/webgui_turnkey.png)

*The screenshots show the GUI with the built-in simulator (`npm run screenshot` in `webgui/` takes them again).*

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
   (+ [HFI tab (standstill)](#9b-hfi-tab-standstill), with the Hall sensors and encoder (QEI) tabs)
10. [Keeping the results: separate project](#10-keeping-the-results-separate-project)
    (+ [Boot loader tab: firmware update](#10b-boot-loader-tab-firmware-update),
    [pyX2Cscope tab: watch and scope](#10c-pyx2cscope-tab-watch-and-scope),
    [Board editor (menu Options): custom board files](#10d-board-editor-menu-options-custom-board-files))
11. [Safety](#11-safety)
12. [Troubleshooting](#12-troubleshooting)
12b. [Command line (CLI)](#12b-command-line-cli) - every GUI function as an action, scriptable
13. [Files, tests and command line](#13-files-tests-and-command-line)
14. [Technical reference](#technical-reference) (methods, measured results, limits)

**Algorithm documentation with block diagrams and measurement data: [docs/ALGORITHMS.md](docs/ALGORITHMS.md).**

---

## 1. Quick start

1. Program the board once with the boot loader and the harness firmware: GUI menu **Options > First installation** ->
   *Program boot loader + mb_float firmware* (onboard PKoB4, MPLAB X IPE's `ipecmd`; builds `bootloader.X` / `mb_float.X` first
   when they are not built); start the GUI for it as in step 2. Power the board with 24 V, shaft free, no load.
2. Start the GUI: **MC Tuner** in the Start menu when it was installed with the setup, or from the sources `cd MC_tuner/webgui`,
   `npm install` (once), `npm start`.
3. With **Auto** ticked (default) the GUI finds the board (the saved port, else the PKoB4's port) and connects by itself;
   otherwise choose the port and press **Connect**. The status line turns green: `state STOPPED   Vdc 24.0 V`.
4. On the **Turnkey** tab press **Run turnkey tuning**: a **Motor data** popup asks for rated voltage, rated speed, rated peak
   current, pole pairs and (optional) Kv - confirm with OK (Cancel aborts), then wait about 3 minutes.
5. Look at the before / after table. To keep the values after a reset: tab **Parameters / firmware export**,
   **Generate + build + program (boot loader)** - a separate project with the values is generated, built and loaded into the
   board. The values are never written into the self-commissioning project (`mb_float.X`).

No hardware at hand? Start menu *MC Tuner (simulator)*, or `npm start -- --sim`, and everything works against a simulated motor.

## 2. Installation

**With the setup** (no Node.js or Python needed): run `MC_Tuner_Setup.exe`. It installs per user, without administrator rights,
into `%LOCALAPPDATA%\Programs\MC_tuner`: the program, the firmware projects with their built images, motor and board files and
this documentation. It creates Start menu entries (program, simulator, documentation, firmware folder), a desktop shortcut and an
uninstaller (*Apps & features*). Installing a newer setup over it replaces the program and the firmware projects (your own changes in
`mb_float.X` / `bootloader.X`, also a board applied in the *Hardware* tab, are overwritten); settings, reports and generated
projects stay. The setup is not signed: Windows SmartScreen may ask before it starts it.

**From the sources:**

```
pip install -r requirements.txt        # Python 3.10+, pyX2Cscope 0.7, numpy, scipy, pyserial, pymdfu (matplotlib for hw_check.py)
cd webgui
npm install                            # Node.js 20+, once
npm start                              # board;  npm start -- --sim: simulator;  -- --port COM22: port
```

**Building the setup:** `cd webgui`, `npm run installer` writes `MC_tuner/installer/output/MC_Tuner_Setup.exe` (Electron with the
engine frozen by PyInstaller; also needs `pip install pyinstaller`, and XC-DSC to build the firmware). Details:
[webgui/README.md](webgui/README.md#installer).

The GUI (`webgui/`, Electron + Svelte) starts the Python engine `mc_tuner_server.py` (tab modules `srv_*.py`, the tuner
code of `mc_tuner_core.py`) as a child process; `MC_TUNER_PYTHON` selects another interpreter. The command line
`python mc_tuner_webcli.py [options] ACTION ...` runs every function of the tabs without a window (same engine and settings).
Details, tests and the engine protocol: [webgui/README.md](webgui/README.md).

### Also needed

* **Firmware**: the harness build of `mb_float.X` (contains the test harness `mcf.test.*` and the run-time
  estimator parameters `mcf.estPar.*`). The GUI checks this at connect and refuses firmware that does not match the ELF;
  it builds the harness itself when it is needed and not built yet.
* **XC-DSC v4.00 + dsPIC33AK-MC_DFP 1.6.272** for building the firmware projects (they are MPLAB VS Code projects,
  `<project>.X/.vscode/<name>.mplab.json`: VS Code with the MPLAB extensions builds them, the GUI builds them without VS Code with
  `mplab_project.py`; the DFP is searched in `~/.mchp_packs` of VS Code and in the MPLAB X `packs` folders), and **MPLAB X IPE**
  (`ipecmd`) only for programming the boot loader with the PKoB4.
* **Boot loader** (`bootloader.X`) on the board for firmware updates, see section 10b.

## 3. Connecting to the board

![Connection strip with the Hardware tab next to the motor data](docs/img/webgui_hardware.png)

The strip at the top (connection, motor data / hardware, menu **Options**, **Documentation**) is the same on every tab.

| Field | Meaning |
|---|---|
| **Port** | Virtual COM port of the PKoB4 on the MCLV-48V-300W (the list shows all ports found; **Refresh** rescans, e.g. after plugging in the board) |
| **Auto** | COM autoconnect (default on): while not connected, the saved port and every port of a Microchip tool (PKoB4, USB VID 0x04D8) are asked for the running firmware every 5 s, and the GUI connects when one answers - also to a generated project (pyX2Cscope tab). Other serial devices are never probed. **Disconnect** pauses it until the board is unplugged or the box is ticked again; off in the simulation |
| **Baud** | 115200 (as in the firmware) |
| **Connect / Disconnect** | Connects, checks the firmware, reads all gains and estimator parameters into the GUI. Disconnect (and closing the window) applies the safe state first |
| **Status line** | Firmware state, DC bus voltage and the active faults in plain text (overcurrent, overvoltage, undervoltage, hardware fault, calibration, stall, overspeed), refreshed every second; red on a fault |

**Motor data (nameplate)** - rated DC voltage, rated *peak* current, rated speed, pole pairs and (optional) Kv. They size the test
signals (perturbation amplitude, d-axis holding current, drag current), the current abort limit
(`min(9 A, 1.2 x rated + 0.5 A)`) and a first nameplate guess of R, L and safe gains shown in grey below the fields.
The **rated speed is the highest speed** the measurement and the tuning run the motor at (further limited by the bus
voltage - back-EMF at most 75 % of the voltage limit - and by 1 kHz electrical). **Pole pairs** cannot be measured
electrically; they only convert electrical to mechanical speed (rpm, inertia, torque constant). **Kv** is only used for a
plausibility check: the log shows which pole-pair number the measured back-EMF constant corresponds to.

Pressing **Run turnkey tuning** opens the same values (without the derived-value hint) in a **Motor data** popup first, prefilled from these
fields; OK writes them back here and starts the run, Cancel starts nothing.

**Hardware** (small tab next to **Motor data (nameplate)**) - the board the firmware is built for. Its board files use the
motorBench custom board format (`*.yaml`, `../hardware/boards`). Supported:

- MCLV-48V-300W with the **dsPIC33AK128MC106** DIM (reference)
- MCLV-48V-300W with the **dsPIC33AK512MC510** DIM

The list also shows the other files in `../hardware/boards`. *Drone 12S ESC (EV31S56A)* (dsPIC33AK128MC105) is a board file for
motorBench: there is no firmware build for its device, so **Apply to firmware** is disabled for it.

| Control | Meaning |
|---|---|
| **Board** | Selects the board file. The line below shows the device, DC-link range, current and voltage full scale, current rating and dead time, followed by the check result. Errors are red, warnings orange. |
| **Add... / Remove** | Adds a custom file exported from motorBench, or takes it off the list (the file stays on disk). It is checked against the schema of the installed motorBench. A custom file may change the **scaling and the limits only**: its device must be supported and its pins / ADC channels must be those of that device's DIM. Any other file is listed, but cannot be applied. |
| **Apply to firmware** | Rewrites the self-commissioning project `mb_float.X` and the boot loader `bootloader.X` for the board (device files, linker script, current / voltage full scale, current polarity, dead time) and builds both (**Apply and build**). After a device change, program the boot loader + harness once with the programmer (menu *Options > First installation*), then update over the UART as usual. |

The status line says whether `mb_float.X` and `bootloader.X` are built for the selected board. The board also sets:

- the overcurrent trip range on the export tab
- the maximum of the rated voltage and current
- the Hall input defaults (dsPIC33AK512MC510 DIM: PORT D bits 4/5/6, Hall connector J5)

The generated projects take the device and the board values from `mb_float.X`. The export tab refuses to generate a
project while `mb_float.X` is built for another board. Details: `../hardware/README.md`.

The built-in motor simulator replaces the board when the GUI is started with `--sim` (`npm start -- --sim`).

Settings (motor data, targets, port, ELF, the values of every tab) are saved to `mc_tuner_settings.json` one second after a change.

## 4. The main window

| Element | Purpose |
|---|---|
| Top strip | Connection, motor data |
| Tabs | **Turnkey (one click)**; **Identification and Tuning** with the sub-tabs *Motor identification*, *Current loop (Id / Iq)*, *Speed loop*; **Rotor position** with *Selection* (estimator / HFI / Hall sensors / encoder for the generated firmware), *Sensorless estimator*, *HFI (standstill)* (only usable when Ld and Lq differ by at least 10 %), *Hall sensors*, *Encoder (QEI)*; **Parameters / firmware export**; **pyX2Cscope** |
| Tabs (continued) | **Boot loader** (firmware update over the UART) |
| Menu **Options** | **First installation** (boot loader + firmware with the programmer, MPLAB X IPE), **Board editor** (each a window); **Advanced: Identification and Tuning tab** (checkbox, off by default: the tab is greyed out and the tuning is done on the *Turnkey* tab; tick it for the motor identification, current and speed loop step by step) |
| **Documentation** | opens this guide |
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
  (see [section 10](#10-keeping-the-results-separate-project)).
* Fields marked **auto** are computed from the motor data; untick *auto* to enter your own value.

## 5. Turnkey tab - everything with one click

![Turnkey tab](docs/img/webgui_turnkey.png)

**Run turnkey tuning** runs these stages in order:

| # | Stage | What happens | Motor |
|---|---|---|---|
| 1 | **Motor parameter measurement** | R, Ld, Lq (current steps, rotor locked), BEMF constant (3 speeds), friction and damping (5 speeds), inertia (speed steps) | held, then spinning 1000-2000 rpm |
| 2 | **Estimator model from the measurement** | measured Rs, L0 = (Ld+Lq)/2 and flux linkage are written to the estimator | stopped |
| 3 | **Current controller (Id + Iq)** | auto-tune of both current PIs (identify, design, verify, lower the bandwidth until the overshoot target is met); the target is raised to what the measured winding needs (up to 1 kHz for a low-resistance winding, logged) | held (rotor locked) |
| 4 | **Speed controller** | auto-tune of the speed PI with speed steps around the test speed | spinning |
| 5 | **Sensorless estimator** | flux linkage calibration at three speeds, then a scan of the PLL filter poles; the best set is written | spinning |

The stage order matters: the estimator model gets the measured motor values before the motor is run sensorless for
the speed tuning, and the current loop is tuned before the speed loop that sits on top of it.

**Controls**

| Control | Meaning |
|---|---|
| **Sequence** check boxes | Deselect stages you do not want. With stage 1 off, stage 2 uses the result shown on the *Motor identification* tab |
| **Targets** | Current-loop bandwidth and max overshoot, speed-loop bandwidth and max overshoot. These are the *same* settings as on the current-loop and speed-loop tabs (changing one changes the other) |
| **Run turnkey tuning** | Opens the **Motor data** popup (voltage, speed, rated current, pole pairs, Kv), then starts the sequence (green button). **Boot loader missing:** it is read from flash over X2Cscope (whatever firmware runs, connected or not); when it is not on the chip, the boot loader and the harness are programmed with the programmer (MPLAB X IPE, the one chosen in *First installation*, else a PKoB4) **automatically, without a question - this erases the chip**; keep the motor supply current limited. When nothing answers X2Cscope the chip cannot be read and nothing is erased. Not connected: it connects first. If the chip runs a firmware without the tuner harness (a generated project) or no application, it loads the harness `mb_float.X` with the boot loader **automatically** (built first when needed, after a compatibility check of the build), then connects and starts - also when *Auto* had connected to the generated project for the pyX2Cscope tab. The firmware on the chip is identified by its code CRC among the ELF of the connection, the build loaded last, the export project (also an output folder outside the repository, from the settings), the harness and `generated/*.X`. An unknown firmware (no build with its code CRC) gets no boot request: the GUI tries the ELF of the connection bar, and if that is not the harness either, it says how to load the harness (Boot loader tab). Load the generated project again afterwards with the Boot loader tab or *Generate + build + program*. |
| **STOP / SAFE STATE** | Ends the run - see below |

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

Duration: about 2.5-4 minutes on the board (the measurement alone about 1.5-2 minutes), about 70 s in the simulator.
Speeds and repeats of the measurement are taken from the *Motor identification* tab, the test speed and step size of
the speed tuning from the *Speed loop* tab.

## 6. Motor identification tab

*Sections 6 - 8 are the sub-tabs of **Identification and Tuning**. The tab is off by default; enable it with the menu
**Options > Advanced: Identification and Tuning tab** (the Turnkey tab runs the same steps in one go without it).*

![Motor identification tab](docs/img/webgui_ident.png)

Measures the motor with the board itself (wye winding assumed: phase-to-phase = 2 x line-to-neutral). Nothing but pole
pairs and rated current has to be known, and the firmware may be configured for a completely different motor: the
current loops start with gains that are stable for any winding, the back-EMF is measured without the sensorless
estimator, and before anything runs sensorless the firmware is set up for the measured motor (estimator model,
I-f startup, speed range, estimator thresholds, first speed PI - see
[wide parameter range](#motor-identification-over-a-wide-parameter-range)). Afterwards the current PI, speed PI and
estimator in the target are set up for the measured motor (the other tabs show the values).

| Control | Meaning |
|---|---|
| **Repeats per measurement** | Captures per item (mean and spread are reported). Default 3 |
| **Speeds [rpm]** | `auto` (default): chosen from the measured motor - back-EMF at 25 / 40 / 55 % of the voltage limit, friction at 20 ... 80 % of the speed range. Or a list of at least three speeds; the first three are used for the BEMF constant, all for friction |
| **R and L (rotor locked)** | DC current ramp for R (dead-time drop modelled), then d-axis current steps with the rotor held by a d current; Ld from the d axis, Lq from q-axis pulses |
| **BEMF constant** | rotor dragged by a rotating current (I-f), then zero current: the coasting voltage *is* the back-EMF; its rotation rate is the true speed |
| **Friction and damping** | steady unloaded iq at each speed: `Kt*iq = Tf + B*w` (outlier speeds are rejected) |
| **Inertia** | torque gain from speed steps: `J = 1.5 p^2 flux / a` |
| **Cogging test speed / averaging time** | speed (`auto`: 1.5 x the minimum speed, at least 8 % of the speed range) and averaging time (8 s) of the cogging measurement |
| **Cogging torque (about 1 minute)** | speed-synchronous torque ripple (cogging, current-offset ripple) as 12 harmonics of the electrical angle, plus the compensation table (see below) |
| **Compensation: ON / OFF** | live switch of the cogging compensation on the running target (`mcf.cog.gain` = 1 / 0) |
| **Compare with / without compensation** | runs the motor at the cogging speed and measures the speed ripple with the table off and on (the identified table, or the one in the target) |
| **Measure all (about 2 minutes)** | R / L, BEMF constant, inertia, friction (in this order; cogging separately) |
| **Apply to the other tabs** | copies R, Ld, Lq to the current-loop plant model and Rs, L0, flux to the estimator fields (*not* written to the board) |
| **Load motor...** (Parameters / firmware export tab) | reads a motorBench motor file (`*.xml`, e.g. from `../motors` or the `motor_m1.xml` of a generated project): Rs, Ld, Lq, Ke, J, B, Tf into the results, rated current / voltage / speed and pole pairs into the motor data. Units are converted (Ke as `V/rad/s` or `Vppll_per_kRPM` ..., line-to-line values halved); the log lists every conversion. Then **Apply to the other tabs** uses them like measured values, and a later measurement step replaces single values |
| **Clear results** | empties the table |

The results table shows phase-to-phase resistance and inductances (d, q, mean), BEMF constant (line-to-line peak
and RMS), torque constant, inertia, Coulomb friction and viscous damping. The left plot shows the last capture, the right
plot the friction fit (rejected speeds as red crosses). If inertia or friction is measured without the BEMF constant,
the flux value of the estimator tab is used for the torque constant (the log says so).

## 7. Current loop tab (Id / Iq)

![Current loop tab](docs/img/webgui_current_loop.png)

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

![Speed loop tab](docs/img/webgui_speed.png)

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

![Sensorless estimator tab](docs/img/webgui_estimator.png)

| Element | Meaning |
|---|---|
| **Estimator parameters** | Rs, L0 = (Ld+Lq)/2, flux linkage (with Ke), e_dq filter pole, speed filter pole; Read / Write / Revert |
| **Use R and L from the current-loop tab** | copies the plant model into Rs and L0 |
| **Diagnostic speed** | speed for the diagnostics (auto from the motor data) |
| **write the result to the target** | if unticked, flux calibration and PLL scan only measure |
| **Capture diagnostics** | true speed (from the back-EMF rotation), estimated speed, back-EMF amplitude, flux, PLL angle error, speed noise and ripple, DC part of the currents |
| **Live diagnostics** | repeats the diagnostics; parameter edits are written immediately |
| **Calibrate flux linkage** | flux from three speeds, written in small steps, then verified |
| **Auto-tune PLL filters** | scales both filter poles together (x0.5 ... x2), judges angle error and speed noise during speed steps, writes the best; the speed filter pole stays at least 4 x the speed-loop crossover |

A wrong flux parameter shows up as a static PLL angle error of about `(flux_param / flux_true - 1)` rad, not as a speed
error - the metrics line says when a calibration is recommended. Writing needs firmware with run-time estimator
parameters (`mcf.estPar.magic == 0xE57A`); otherwise the tab measures only and says so.

## 9b. HFI tab (standstill)

Rotor position from the **saliency** (Ld != Lq) instead of the back-EMF, so the motor can start **from standstill with full torque**.
The tab is **disabled unless Ld and Lq differ by at least 10 %** (`|Lq - Ld| / max(Ld, Lq)`, either sign); Ld / Lq are those of the
current-loop tab (measured, loaded or typed). The tests need the harness firmware `mb_float.X` built from this repository (the test is
`mcf.test.operatingMode = 4`, `mcf.hfi.*`); with the **Enable** checkbox the *generated production firmware* starts with the same
algorithm (see "Start-up with IPD + HFI" below).

What the test does (details and equations: [docs/ALGORITHMS.md, section 4.6](docs/ALGORITHMS.md)):

1. **Initial position** (a few ms): 12 bipolar voltage pulses 30 deg apart give the d axis (the current rise is largest along the
   axis of the smaller inductance); eight pairs of longer pulses along +d / -d (summed) give the magnet polarity (the +d pulse adds to
   the magnet flux, saturates the iron and draws more current).
2. **HFI loop**: a high-frequency voltage is added to the d axis of the *estimated* frame. The HF current in the estimated q axis
   is proportional to `sin(2 x angle error)`; it is demodulated and drives a PLL that delivers angle and speed. The current loop
   runs in this angle, no back-EMF is used.
3. **Command** from standstill: a torque current `iq` (slewed) or a speed command (speed loop on the HFI speed).

| Control | Meaning |
|---|---|
| **Signal** | *Square wave at half the PWM frequency* (+Vh, -Vh in successive 50 us cycles = 10 kHz; the current is sampled mid-period, so only ~10 % of it is seen: use the largest amplitude, 4.8 V, and a low PLL bandwidth) or *sine wave* of adjustable frequency (default 3 kHz, 100 Hz ... 8 kHz). A generated project at another PWM frequency than the 20 kHz of the harness uses the sine (the square wave works at that timing only; section 10, *PWM frequency*) |
| **Amplitude Vh** | injected voltage in the estimated d axis (both signals). About 5 % of the rated current as HF ripple is a good start (**Suggest settings**) |
| **PLL bandwidth / damping** | square wave: noise limited, 20 Hz works on the board (firmware limit 160 Hz); sine: 40 Hz, the firmware limits it to 3 % of the carrier frequency (the demodulation filters are inside the loop) |
| **Cross-saturation** | the saliency axis moves with the q current; angle offset subtracted per ampere of iq (0 = none; find it by comparing the torque / speed with and without) |
| **Enable: start with IPD + HFI** / **Run with HFI up to ... %** | the checkbox selects initial position detection (IPD) + HFI as the start-up method: the **spin-up test** runs the motor from zero speed to the selected percentage of the **nominal speed** (motor data), and the firmware export builds this start-up into the generated project (handover to the back-EMF estimator at that speed) |
| **Command, torque iq / speed** | torque: slewed iq step from standstill (**Current slew**); speed: speed loop on the HFI speed. The speed limit tapers the torque to zero (fail above 1.5 x) |
| **Detect the start angle with pulses** | off: the observer starts at the **manual start angle** (e.g. after a parking position is known) |
| **Scan / polarity pulse** | pulse voltage and length in control cycles (50 us each); the current limit aborts the pulses. **Suggest settings** aims at 35 % (scan) and 80 % (polarity) of the rated current (the polarity contrast is a saturation effect of only 1 ... 3 %) |
| **Invert polarity decision** | only for a motor whose saturation behaves the other way round (observer starts 180 deg off) |
| **Run spin-up test** | (needs *Enable*) pulses, then the speed loop on the HFI speed from standstill to the selected percentage of the nominal speed; checks that the speed was reached |
| **Initial position only** | pulses and observer start, no torque |
| **Run HFI test** | pulses, hold, command, capture; asks for confirmation on the board (the rotor is pulsed and gets torque) |

The plots show the HFI angle, its own error estimate, iq / id, the speed and the pulse scan (current rise per direction with the fitted
`cos 2 phi` and the detected d axis; triangles = the two polarity pulses). **In the simulation the true angle is drawn as well**; on the
board there is no position sensor, so the checks are the PLL error estimate, the torque current reached and the speed.

**Verified on the board** (ACT57BLF02, Ld 121 uH / Lq 175 uH): initial position within 0.2 ... 11 deg of a known alignment angle, correct magnet polarity, and
closed-loop torque steps (+ and -) and a 200 rpm speed loop from standstill in both signal modes ([details](docs/ALGORITHMS.md#46-high-frequency-injection-hfi-from-standstill)).
The sine wave is the more accurate one; the square wave is noise limited (low bandwidth, gentle torque ramp). A *blocked-rotor* high-torque run has not been done on the board.
The **spin-up** (standstill to 10 ... 40 % of the nominal speed with the speed loop on the HFI speed) and the **generated firmware** (IPD + HFI start, handover, run, stop) were verified on the same motor, both signal forms, both directions.

**Start-up with IPD + HFI (generated firmware).** Tick *Enable* on this tab and choose the speed: the export tab then lists the HFI settings (`MCF_HFI_*`, editable in the table)
and the generated project contains the algorithm (`mcf_motor.c`, compiled in only when a motor has `MCF_HFI_ENABLE = 1`; code about +5 kB flash). A start from standstill is then:
pulses (12 scan + 16 polarity, about 70 ms) - standstill with the observer running (100 ms) - speed loop on the HFI speed, the speed command limited to 1.15 x the handover speed
and the acceleration to what the PLL follows (`0.15 wn^2`) - **handover** when the HFI speed has been above the handover speed and the back-EMF estimator (running in the HFI frame all the time)
agrees with it within 35 % for 20 ms: the injection stops and the state goes STARTING -> RUNNING with the estimator angle. A commanded speed below the handover speed keeps the motor on HFI.
If the pulses fail (no saliency, polarity not detectable, pulse current limit) the **I-f startup is used instead** (`mcf.motor[k].hfi.fallbacks` counts it); loss of the HFI observer while running on it is the fault `MCF_FLT_HFI`
(0x0080). Monitor and tuning variables: `mcf.motor[k].hfi.*` (`state`, `error`, `theta`, `rpm`, `thetaDet`, `enable`, `injMode`, `vh`, `fh`, `pllBw`).

![Rotor position: selection of the solution for the generated firmware](docs/img/webgui_rotor_select.png)

![Hall sensors tab](docs/img/webgui_hall.png)

**Hall sensors (generated firmware).** Rotor position tab -> *Selection* -> **Hall sensors**, after a calibration on the *Hall sensors* tab
(*Calibrate the Hall sectors*; the sector table, the input bits, the inversion mask, the offset and *interpolate* are saved in the settings).
The export tab then lists `MCF_HALL_*` (enable, table `SEQ0..5` / `EDGE0..5` [rad el], bits, inversion, offset, interpolation) and the
generated project commutates on the Hall angle (compiled in only when a motor has `MCF_HALL_ENABLE = 1`). **No speed ramp-up:** a start goes
STOPPED -> RUNNING directly, the speed loop runs on the Hall speed from 0 rpm (no I-f startup, no minimum speed before closed loop; the
speed reference still follows the configured acceleration). Angle: sector centre at standstill, sector boundary at each transition,
boundary + speed x time in between (`hall.interp`); speed = angle / time of the last sectors within 10 ms. Test variables
`mcf.motor[k].hall.*`, updated in every control cycle (also stopped, also as a monitor next to the sensorless estimator): Hall signals
`a`, `b`, `c`, `code`, `sector`, `port`, `edges`, `seqErrors`, `valid`, `error`; angles `thetaStep` (no interpolation), `theta`
(interpolated, used), `errEst` (estimator minus Hall angle); `omega`, `rpm`, `period`. `hall.simRpm` (only while stopped) replaces the
lines by a virtual rotor (`simTheta`, `errSim`): on the board the tracking measured the speed within 0.1 % from 60 to 3000 rpm
(drone motor, 7 pole pairs) with an interpolation error of 0.2 deg at 60 rpm and at most one control cycle (6.3 deg el) at 3000 rpm.
Faults `MCF_FLT_HALL` (0x0100): code 000 / 111, skipped sector, no table, or no transition for 0.5 s at half the current limit or more.
**Unconnected Hall inputs can float to a valid code** (seen on the dsPIC33AK512MC510 DIM: `010`): check `hall.code` while turning the shaft
by hand before the first start.

![Encoder (QEI) tab](docs/img/webgui_qei.png)

**Encoder (generated firmware).** Rotor position tab -> *Selection* -> **Encoder (QEI)**, after a calibration on the encoder tab (it
gives the counting direction; lines, A/B swap, offset, speed window / filter and the calibration current are taken from that tab and
saved in the settings). The export tab then lists `MCF_QEI_*` and the generated project commutates on the encoder angle
`dir * (pos - zero) / cpr * 2 pi * pole pairs + offset` (compiled in only when a motor has `MCF_QEI_ENABLE = 1`). **No forced
start-up:** no I-f startup, no minimum speed - the speed loop runs on the encoder speed from 0 rpm. An incremental encoder does not
know the angle at power-up, so the **first start after power-up** aligns the rotor once with a d current (`MCF_QEI_ALIGN_I`) at
90 deg el and then 0 deg el, 0.3 s each (the rotor moves at most half an electrical revolution, no ramp): the count at 0 deg is the
electrical zero, and the second step must move the rotor by about cpr / (4 pole pairs) counts in the calibrated direction - otherwise
`MCF_FLT_QEI` (0x0200, `qei.error` = no movement / wrong direction / ratio) before any closed loop. All later starts go STOPPED ->
RUNNING directly (the decoder keeps counting while stopped). Test variables `mcf.motor[k].qei.*` (every control cycle, also while
stopped): `pos`, `zero`, `zeroOk`, `state`, `active`, `error`, `alignMove`, `ratio`, `theta`, `omega`, `rpm`, `posDeg` (multi-turn),
`errEst` (estimator minus encoder angle); `realign` = 1 forgets the zero. `qei.simRpm` (only while stopped) replaces the decoder by a
virtual encoder (`simTheta`, `errSim`): on the board the speed was exact from 30 to 3000 rpm in both directions and the angle within
one count; without an encoder the decoder stays at 0 counts (the alignment check then refuses the start). No count for 0.5 s at half
the current limit or more while running: `MCF_FLT_QEI` (`error` 6), the next start aligns again.

**Position control (generated firmware).** Encoder tab -> *Position loop* -> **enable the position loop**: besides the test on that tab
the setting and the gains (saved in the settings) go into the export as `MCF_POS_ENABLE`, `MCF_POS_KP / KI / KD`, `MCF_POS_SPEED_MAX`.
The firmware then runs the cascade position PID (1 kHz) -> speed PI -> current PI. **The angle command is `mcf.motor[k].pos.refDeg`**
[deg mech, multi-turn, sign = direction], on the scale of `pos.actDeg` (0 = the electrical zero of the alignment after power-up; write
1 to `pos.setZero` to make the present position 0). In a watch view the names are `mcf.motor.pos.refDeg[0]` ...

1. start the motor: button 1, or `cmd.remote = 1` and `cmd.runRemote = 1` (the first start after power-up aligns the rotor)
2. wait for `pos.active` = 1: the present position is held (`refDeg` follows `actDeg` until then, so an earlier value is lost)
3. write `pos.refDeg`

The potentiometer and the remote speed have no effect in this mode, and a stopped motor does not hold its position. The law is
`speedRef = kp err + ki integral(err) - kd speed`, limited to `pos.speedMax` and near the target to the speed the ramp
`MCF_SPEED_DECEL_MECH` can stop from (no overshoot after long moves). Start with Ki = Kd = 0: the speed PI already removes the position
error under load; keep Kp below about a quarter of the speed-loop bandwidth in rad/s. Everything in `pos.*` can be changed while running;
`pos.enable` = 0 switches to speed control. Within one encoder count the error counts as 0 (`pos.inPos`). In position control the stall and
encoder faults need a position error and half the current limit, so holding a load is no fault. mb_float.X has the same PID in its encoder
test mode (`mcf.qei.posCmd`, `posKp`, `posKi`, `posKd`). `test_pos_loop.py` runs the firmware's C code against a motor model; position
control has not been run on hardware yet.

**Modulation (generated firmware).** Rotor position tab -> *Selection* -> *Modulation* (settings key `modulation`, macro
`MCF_MODULATION`, `modulation.py`): SVM (default, min/max centring), flat top (DPWMMAX), flat bottom (DPWMMIN), third harmonic
injection (1/6), 60 deg flat (DPWM1: the phase with the largest |voltage| clamped 60 deg around each peak), Schoerner (DPWM0:
the 60 deg clamp shifted 30 deg after each peak). The line-to-line voltages and the voltage range are the same for every
scheme; only the zero-sequence voltage (`mcf.motor[k].ctl.vZero`) differs. A clamped phase is held at the limit of the duty
window (minimum pulse of the upper transistor, sampling window of the low-side shunts), so it keeps switching with that
minimum pulse. `mcf.motor[k].ctl.modulation` (0 ... 5) can be changed over X2Cscope while the motor runs. The harness
firmware always uses SVM.

**Field weakening (generated firmware).** Rotor position tab -> *Selection* -> **Field weakening in the generated project**
(independent of the rotor position solution; settings key `fw_en`). The values are computed from the identified motor - no extra
measurement run (`fieldweak.py`): the export tab lists `MCF_FW_ENABLE`, `MCF_FW_VOLT_RATIO` (0.92: |vdq| / voltage limit held),
`MCF_FW_BW` (25 Hz crossover), `MCF_FW_ID_MAX` (min(50 % of the current limit, 90 % of flux / Ld)) and, as information, the
no-load base speed, the top speed with the d current limit and the safe speed (line-to-line back-EMF peak = 90 % of the 56 V
overvoltage threshold - an inverter trip above it charges the bus too high). The selection tab shows the same and warns when the
maximum speed of the project (rated speed) is above the voltage limit without field weakening, above the reachable top speed, or
above the safe speed. Firmware (compiled in only when a motor has `MCF_FW_ENABLE = 1`, `MCF_FW_BUILD`): voltage feedback - every
speed-loop period an integrator drives `fw.idRef` so that `fw.u` = |vdq| / vLimit stays at the ratio, with a gain scheduled with
the speed and Ld (same crossover at every speed); `-idMax <= id <= 0`, the speed PI keeps `fw.iqLim = sqrt(iqMax^2 - id^2)`; below
30 % of the base speed id returns to 0; it also runs while a stopping motor coasts with the inverter on. X2Cscope:
`mcf.motor[k].fw.*` (`enable`, `voltRatio`, `bw`, `idMax`, `u`, `idRef`, `iqLim`, `active`, `wBase`). Verified with
`test_fieldweak.py` (the control code transcribed on a PMSM model, export, XC-DSC builds); not run on a motor yet.

Notes: with a **free, light rotor** a torque of several amperes accelerates it to the speed limit within milliseconds - for a
high-torque test clamp or load the shaft (or use the speed mode). The sine mode has a lower PLL bandwidth than the square wave and
needs a gentler slew (set by *Suggest settings*); use the square wave when the rotor accelerates fast. HFI is a standstill / low-speed method:
hand over to the sensorless estimator above a few percent of the rated speed.

![HFI tab (simulation: the dashed curves are the true values)](docs/img/webgui_hfi.png)

## 10. Keeping the results: separate project

All values are written to RAM. To make them permanent, use the tab **Parameters / firmware export**. It holds the motorBench
motor files (**Load motor...**) and the generated project; the ELF of the firmware on the chip is that of the connection
(Boot loader tab). The configuration of the self-commissioning project is read (template of the generated project)
but not shown. The tuned values are never written into the self-commissioning project (`mb_float.X`); only the *Hardware*
tab rewrites it, for another board (section 4).

**Generate + build + program (boot loader)** (orange) creates a standalone production project in the output directory with all
identified and tuned values (current PI d/q, speed PI, estimator Rs / L0 / Ke / filter poles, Ld / Lq, motor setup, cogging
table), builds it, runs the boot
loader compatibility check, and loads it into the board over the serial port of the connection (MDFU, about 4 s). The firmware that
runs is identified by the code CRC in its image header and asked to enter the boot loader; a board that waits in the boot loader
already is programmed directly. At the end the GUI reads the code CRC of the new firmware back over X2Cscope (*programmed and running*).
The motor must be stopped. The generated firmware has no test harness: to tune again, load `mb_float.X` on the Boot loader tab (*Harness build* -> *Update firmware*).

**Current measurement** (*Rotor position > Selection*, generated project):

- *Two phases* (default): phase shunts A and B, C is calculated.
- *Three phases*: all three phase shunts; the phase with the largest duty is calculated from the other two.
- *DC link / single shunt*: only the DC-link shunt. The PWM runs dual-edge centre-aligned, the edges are shifted where
  two on-times are too close (average voltage unchanged), the DC link is sampled twice per period and the phase currents
  are rebuilt for the control. A window that can not be opened is bridged with the last dq current. Diagnostics:
  `mcf.motor[0].ss.ia / ib / ic`, `valid`, `both`, `blind`, `shifted`, `periods`; `errA`, `errB`, `errRms`, `errPk`
  compare with the phase shunts where the board has them (not used by the control; write 1 to `ss.reset`).
  `ss.sampleDelayNs`, `ss.minWindowNs` and `ss.sign` can be changed at run time. PWM up to 30 kHz, space vector or third
  harmonic modulation only (a clamped phase can not be shifted), not with HFI, one motor. Identification and tuning still need the harness with its phase shunts. **Not yet run on a board:** start with a
  current-limited supply.

The other two are not available with the test harness, and are bound for motor 1 only.

**Speed controller** (*Speed loop* tab, generated project): *PI* (default) or *AI*.

- *AI* is a small neural network (4-8-8-1) trained on the PC on the measured motor (`ai_speed.py`, numpy, about a minute;
  cached in `ai_speed_cache.json`). It needs the inertia: from the motor identification, or entered on the tab.
- *Train and compare with the PI* shows a simulation from 0.3 to 5 times the inertia. A network that overshoots more,
  dips more on a load step or is unstable is **not exported**.
- On the board it estimates the inertia from the speed ramps. The speed PI stays in the firmware: it takes over, until
  the motor stops, when the network misbehaves (`mcf.motor[0].ai.fallback`, `fallbacks`).
- X2Cscope: `mcf.motor[0].ai.enable` (1 network / 0 PI, while running), `ai.j` (estimated inertia / measured),
  `ai.trim` (1: the last layer adjusts on line; off by default, it made no measurable difference in the simulation).
- Not with the test harness, one motor only. **Not yet run on a board.**

**Test harness** (check box in *Generated project*): the generated project is instead the firmware of `mb_float.X` (with `mcf.test.*`)
with the values of the table written into `mcf/mcf_config.h`. The tuner connects to it and can measure and tune again. It has
one motor, runs at the PWM frequency of the tuning (20 kHz) and has no music player.
Below: *Open folder*, *Refresh values*, *Reset edited values*.

Every generated project also gets, without asking:
- `motor_m1.xml`: motor 1 as a motorBench motor file (handle = name of motor 1) that motorBench Development Suite can import.
  Rs, Ld, Lq, Ke, pole pairs and rated current are the values written into the firmware (including values edited in the table);
  J, B, Tf come from the results (left out when not measured); manufacturer fields of a loaded file are kept. The fan / propeller
  term of the load fit has no field in the format.
- `parameters.json`: the parameter set of every motor in the project (macros + table); load it as motor 2-4 of another project.


### Parameters / firmware export tab

![Parameters / firmware export tab after a turnkey run (simulation)](docs/img/webgui_export.png)

The tab (after *Rotor position*) lists every identified and tuned parameter (Rs, Ld, Lq, L0, flux linkage / Ke, the
three PI controllers, the estimator filter poles, pole pairs, rated current; inertia, friction and damping for information) with
its source (*measured* when it equals the Motor identification result) and the firmware macro it is written to. The BEMF
constant is listed as flux linkage, as `Ke` in V/(rad/s) and in **V/krpm** (line-to-line peak, line-to-line RMS and phase peak); the
estimator tab and the turnkey before / after table show V/krpm as well.

**Changing values by hand**: double-click a value in the table (every row that is written into the firmware) and type the new
value in the unit shown (inductances in uH, the startup ramp in A/s ...). The row turns orange and its source shows
`edited (was ...)`; dependent values follow (overspeed fault = 1.3 x an edited maximum speed, |idq| fault from an edited current
limit, flux linkage and V/krpm from an edited Ke). Each edit is checked like the export itself (finite, positive where required,
|idq| fault between current limit and overcurrent trip, overspeed above maximum speed) and refused with a message otherwise.
Typing the original value back, or **Reset edited values**, returns to the identified / tuned values. Edited values go into the
generated project (`parameters.json`, `motor_m1.xml`); they stay until reset (also when a new measurement changes the others),
but are not kept after the GUI is closed. The overcurrent trip is set with its own field above the table.

**Overcurrent protection of the generated firmware**: the *overcurrent trip* is the software phase-peak fault
`MCF_FAULT_I_PEAK`, checked in every control cycle. In hardware, comparator CMP3 watches the **DC-link current** (OA3OUT,
amplified IBUS) and latches the PWM fault input. It runs with its digital filter (clock 1:8) and 45 mV hysteresis, and its
window stays near the full scale of the IBUS sensing (+-22.0 A on the MCLV-48V-300W): short-circuit / saturation
detection. The DC-link current carries transients of the bootstrap charging and of the switching that reach about
16 ... 21 A equivalent at real currents below 3 A (measured on the board: narrower windows trip at the start of plain FOC
and during the HFI pulses, 400 ns leading-edge blanking of the PWM fault inputs did not help). Before this, an overcurrent
trip below 22 A narrowed the unfiltered window and every HFI start ended in a hardware fault (0x0008) during the polarity
pulses.

**Run-time limits** (rows *Run: ...*): the measurement limits the motor to its test envelope (back-EMF at most 75 % of the voltage
limit, 1 kHz electrical, the abort current); the generated project instead runs the motor in its application, so

| macro | value |
|---|---|
| `MCF_SPEED_MAX_RPM` | the **rated speed** of the motor data - full scale of the pot and limit of the X2Cscope speed command |
| `MCF_FAULT_OVERSPEED_RPM` | 1.3 x the rated speed |
| `MCF_IQ_MAX` | the **rated current** (at most 90 % of the overcurrent trip) |
| `MCF_FAULT_I_MAG` | 1.2 x that current (at least +0.5 A), at most the overcurrent trip - instead of the fixed 11 A of `mcf_config.h` |

**PWM frequency** (row *PWM frequency*, web GUI and command line `export-set:MCF_PWM_FREQ_HZ=<kHz>`): 2 ... 60 kHz for the
generated project, default 20 kHz (the rate of the harness, at which everything is measured and tuned). The frequency is
rounded to whole counts of the 200 MHz PWM clock (60 kHz -> 59.988 kHz). The control (one current sample + one control step =
one ADC interrupt) runs once per PWM period up to 30 kHz and once per 2 PWM periods above (ADC trigger postscaler): the
control step takes up to ~21 us on the dsPIC33AK (speed-loop cycles), so a 60 kHz period (16.7 us) is too short for it -
the peak `cpu_load_max` is 63 % at 30 kHz control. The export adapts the table values to the control rate:

| what | how |
|---|---|
| timing | `MCF_TS` (control period), `MCF_PWM_PERIOD_COUNTS`, `MCF_DUTY_MIN/MAX` and `hal_params.h` (the minimum pulses keep their duration: the duty window, and with it the top speed, shrinks at high frequencies - 80 % of the 20 kHz voltage at 60 kHz), speed loop every round(f / 1 kHz) control cycles, estimator low-speed di/dt over about the same time (`MCF_LS_DECIM`) |
| values in control cycles | QEI speed window, HFI pulse and settle lengths keep their duration (the pulse voltage keeps the volt-seconds when the length is rounded), I-f current ramp per ISR keeps its rate, dead-time compensation scales with the PWM frequency |
| current PI | the 1.5-cycle loop delay grows at a low control rate: the crossover Kp/L is limited to a 30 deg delay lag (or that of the tuned loop) - 1 kHz becomes 556 Hz at 10 kHz, 111 Hz at 2 kHz; Kp and Ki are scaled together (the zero stays at R/L). Higher frequencies keep the tuned gains |
| speed PI | limited to 1/5 of the limited current loop when the inertia is measured |
| HFI | the square-wave injection works at the 20 kHz timing only: at any other control timing the sine injection is used (same HF current); the sine carrier is at most 1/5 of the control rate. Above 40 kHz PWM the control step is longer than the PWM period and the injection becomes unreliable (warning) |
| warnings | fewer than 10 control cycles per electrical revolution at the maximum speed, HFI below 8 kHz control rate, PWM outside the range of the board file |

The warnings before generating list every adaptation; the generated `README.md` repeats them, `mcf_config_m1.h` holds the
adapted values, `parameters.json` the table values (so a parameter set loaded into another project is adapted again).
Verified on the MCLV-48V-300W (dsPIC33AK512MC510, ACT57 motor, `test_hw_pwm_export.py`): 2, 5, 10, 20, 30, 45 and 60 kHz,
closed loop at 1000 rpm, HFI start at 10, 20, 30 and 40 kHz. All motors of a project share the PWM frequency.

Before generating, the GUI warns if the rated speed is above the no-load speed the rated voltage allows (back-EMF = voltage
limit; the firmware has no field weakening, the motor simply stops accelerating there) and if there is no measured motor setup
in the session (the startup and estimator thresholds would then be the ones of the source project's `mcf_config.h`, made for the
ACT57 motor: run the identification or the turnkey tuning first - both provide the setup).

The **generated project** `<output directory>\<name>.X` is a standalone MPLAB VS Code project (`.vscode/<name>.mplab.json`) for the device of the selected board (MCLV-48V-300W) with
X2Cscope and **without** the test harness. Compared with `mb_float.X` the production firmware has no harness code or test states,
the estimator parameters are compile-time constants (no divide in the ISR), sin/cos is a polynomial, and the project is compiled
with -O2 (selectable: -O3, -Os, -O1). The PI gains stay writable over X2Cscope. Unused MCAF sources are left out. The source
project (`mb_float.X`, taken from the `mcf_config.h` path) is not modified; all other settings (ADC scaling, startup, protection
thresholds) are taken over from its `mcf_config.h` - review them for another motor. The build is the headless one (`mplab_project.py`: XC-DSC with the
options of the project file, production build, output `out/<name>/<name>.elf / .hex / .bin`); VS Code builds the same project.
To generate or build without programming, use the command-line actions `export` and `build` (section 12b).

**Multi-motor structure** (up to 4 motors per core). The generated code is organised per motor, so further motors can be added
without touching the control code:

| file (in `mcf/`) | content |
|---|---|
| `mcf_motor.c/.h` | the control of one motor; all state in `MCF_MOTOR`, constants in its `MCF_MOTOR_CFG`, peripherals through its `MCF_MOTOR_HW` - no configuration macro, HAL call or static state, the same code serves every motor |
| `mcf_config_mK.h`, `mcf_cfg_mK.c` | motor K's configuration (same macro names for every motor) and the only file that includes it, turning it into the constant `mcfCfgMK` |
| `mcf_hw_m1.c` | motor 1 bound to the MCLV-48V-300W (PG1-PG3, ADC, CMP3) with its own ADC interrupt |
| `mcf_hw_mK.c` (K > 1) | skeleton binding: the motor stays in INIT until it is ported to its own PWM generators / ADC channels (`#warning` in the build) |
| `mcf_app.c/.h`, `mcf_app_config.h` | start-up of the board and every motor, main loop, 1 ms tick; `MCF_NUM_MOTORS`; the global `mcf` with `mcf.motor[k]` (X2Cscope: `mcf.motor[0].ctl.piD.kp` ...) |

One ISR per motor at the same priority; the generated README explains how to stagger the PWM of the motors and how to read
the CPU load of one motor step (`mcf.motor[k].sys.isrTicks` / `isrPeriodTicks`). Ready-made X2Cscope variables:

| Variable | Meaning |
|---|---|
| `cpu_load` (global, float) | CPU load of the motor-1 control algorithm in %: duration of the ADC interrupt (profiling timer read at its start and end) relative to the control period (time between two interrupts); value of the last interrupt |
| `cpu_load_max` (global, float) | peak of `cpu_load` since power-up; write 0 to restart it |
| `pwm_frequency`, `control_frequency` (global, float) | PWM frequency and control (interrupt, X2Cscope sampling) rate of the build in Hz; the pyX2Cscope tab of the web GUI takes its scope time base from `control_frequency` |
| `mcf.motor[k].meas.pElec` (float) | instantaneous electrical power in W: `1.5 (v_alpha i_alpha + v_beta i_beta)` from the alpha/beta currents and the applied (duty-derived) alpha/beta voltage of the previous cycle; negative when braking, 0 with the inverter off |
| `mcf.motor[k].pwr.pElec` (float) | the same, low-pass filtered with `pwr.tau` (writable, default `MCF_POWER_TAU` = 0.1 s): readable in the watch |
| `mcf.motor[k].pwr.pCu` (float) | copper loss in W: `1.5 Rs (id^2 + iq^2)` |
| `mcf.motor[k].pwr.torque` (float) | electromagnetic torque in N m: `1.5 pp (flux + (Ld - Lq) id) iq` |
| `mcf.motor[k].pwr.pMech` (float) | electromagnetic (air-gap) power in W = torque x mechanical speed; the shaft power is lower by friction and windage |
| `mcf.motor[k].pwr.eff` (float) | `pMech / pElec` while motoring (pElec > 1 W), else 0 |
| `mcf.motor[k].pwr.energyWh` (float) | electrical energy since power-up in Wh, braking subtracts; write 1 to `pwr.resetEnergy` to clear it |

The `pwr` values come from the motor model (Rs, flux, Ld, Lq of the export) and the modulator voltage, which does not include the dead
time and switch drops: at low voltage `pElec` reads high. `torque` / `pMech` are meaningful in RUNNING (not during the I-f startup).

The dsPIC33AK128MC106 has 4 PWM generators, so
on the MCLV-48V-300W only motor 1 drives an inverter; more motors need a device or board with three PWM generators per motor.

On the tab: **Motors in the project** (1-4) and the name of motor 1 (= the values of this tab); motors 2-4 take a parameter set
loaded with **Load...** (a generated project's `parameters.json`, its motor 1; older saved parameter set files work too), otherwise a
copy of motor 1. Measure the motors one after the other, generate a project for each, then combine their `parameters.json`. `parameters.json` of the
generated project lists every motor's macros. Size: 38.4 kB flash / 6.4 kB RAM with one motor (as the single-motor layout before),
about +0.8 kB RAM and +0.7 kB flash per further motor.
The template of the production firmware is in `fw_template/`, the generator is `fw_export.py`, test: `python test_server_export_sim.py`
(generates and builds a project over the engine protocol), `python test_qei_export.py` (also a two-motor project).

### Software bill of materials

Every export writes `sbom.cdx.json` (CycloneDX 1.6) into the project: the components (application, one per peripheral driver,
the Microchip libraries, MDFU client, Monocypher, device pack, compiler runtime) with version, license and every file with its
SHA-256.

    python sbom.py <project.X>            # write it again (after changes, or for a project exported earlier)
    python sbom.py <project.X> --check    # list files added, removed or changed since (exit code 1)

* A version or license the files do not state is written as `unknown`.
* Microchip components have no public package identifier: vulnerability scanners will match little more than Monocypher.
* The boot loader (`bootloader.X`) is a program of its own and not listed; build output and key folders are never read.
* It is an inventory, not a license or Cyber Resilience Act assessment.

## 10b. Boot loader tab: firmware update

![Boot loader tab](docs/img/webgui_boot.png)

Both firmware projects (the harness `mb_float.X` and the projects generated on the export tab) run behind a boot loader
(`../bootloader.X`, Microchip's MDFU boot loader, see its README): the firmware is replaced **over the same USB serial port that X2Cscope
uses**, without a programmer.

**One-time installation** (needs a programmer - the on-board PKoB4 or another Microchip tool, chosen in the *Programmer* list of the window - and MPLAB X IPE): menu *Options > First installation* -> *Program boot loader +
mb_float firmware* (always the boot loader and the harness firmware `mb_float.X`, each built first when needed; other applications
go over the boot loader afterwards). This erases the chip and programs the boot loader together with the harness as one hex. *Do not* program an application hex with a programmer on its own (it would replace the
boot loader's reset vector); `python boot_update.py program <app.hex>` and `hw_hfi_export.py` already do it the right way.

**Self-commissioning firmware ELF** (top of the tab, read only): the ELF of the tuner harness, by default
`mb_float.X/out/mb_float/mb_float.elf`. The GUI connects to the harness with it; a generated project on the chip is
identified by its code CRC and connected with its own ELF (pyX2Cscope tab), which does not replace this one. *...* chooses
another harness ELF (only an `mb_float.elf` is kept for the next start).

**Update**:

1. Select the **application image**: the harness build (`mb_float.X`), the newest build of the generated project, or any `.hex` /
   `.bin`. A `.hex` is turned into the update image here (header + CRC-32Q, the same bytes as the post build step of the projects);
   the line below the file name shows that the image is valid (version, CRC, used size) or why it is not (for example a hex that was
   linked without the boot loader memory map).
2. *Update firmware* (boot loader baud rate 460800, fixed in the boot loader). The running firmware is asked over X2Cscope to restart into the
   boot loader (`mcf.sys.bootRequest = 0xB007`; ignored while a motor runs - the update then ends with *no answer from the boot loader*),
   the image is transferred with the MDFU protocol (about 4 s), the boot loader verifies the CRC and starts the new firmware.
   The connection of the GUI is closed for the update: *Auto* connects again afterwards (or press **Connect**).
   When the GUI is not connected, the running firmware is first identified by the code CRC of its image (read from flash at 0x806018
   over X2Cscope) among the ELF of the connection, the firmware loaded last, the harness build and `generated/*.X`; the request goes to
   *its* `mcf.sys.bootRequest` (the address differs between the projects). Unknown firmware is not written to. After the transfer
   the code CRC of the new firmware is read back.
3. A board that has no valid application stays in the boot loader (LED1 on): untick *Request the boot loader ...* and press *Update firmware*.
4. After loading a **generated project** (*Update firmware* here or *Generate + build + program* on the export tab), the GUI switches to the
   *pyX2Cscope* tab and connects by itself (the firmware is identified and its ELF loaded). After loading the harness, *Auto* connects again (or press *Connect*).

Command line: `python boot_update.py update <app.hex|.bin> --port COM3 [--elf <app.elf>]`, `python boot_update.py program <app.hex>`
(boot loader + application with the programmer), `python boot_update.py image <app.hex> <out.bin>`; or with Microchip's tool
`pymdfu update --tool serial --image <app>.bin --port COM3 --baudrate 460800`.
Test on the board: `python test_hw_boot_negative.py` (a corrupted image is refused, recovery), `python test_hw_pwm_export.py COM3`
(generated projects loaded and checked); no hardware: `python test_boot_image.py` (image builder), `python test_boot_compat.py [--export]`
(boot loader compatibility of `mb_float.X`, `generated/*.X` and fresh exports, `boot_compat.py`), `npm run selftest -- --only boot`.

## 10c. pyX2Cscope tab: watch and scope

![pyX2Cscope tab](docs/img/webgui_x2c.png)

A general X2Cscope front end for **any variable of the firmware**, next to the tuning tabs:

* **Connection**: the one of the connection bar. *Connect* first identifies the firmware on the chip by the code CRC of its image
  (read from flash at 0x806018). It searches the ELF of the connection bar, the firmware loaded last, the export project, the
  harness build and `generated/*.X`, and loads the matching ELF.
  * Harness (`mb_float.X`): the tuner connects as usual and shares the connection with this tab.
  * A firmware without the test harness (a generated project): the connection serves only this tab. The status shows
    *no tuner harness: pyX2Cscope tab only*, the tuning tabs stay off, and the tab opens by itself. *Disconnect* closes it.
  * Unknown firmware (no build with this CRC, for example not rebuilt after flashing): the ELF of the connection bar is used, as before.

  *Load variables from ELF* shows the variable list without a board.
* **Variables**: all variables of the ELF, or the SFRs of the device (*SFRs*), as a tree. Each structure and array is one entry
  with a **+** in front that unfolds it, so 5334 variables of a generated project fit in 18 top entries. Grey entries are only
  containers. Filter by text or with wildcards (`mcf.*.kp*`): the matching variables are shown with the structures above them,
  unfolded. Double click a variable or press *Add to watch* / *Add to scope*. With a structure or array selected, these buttons
  add the (filtered) variables inside it.
* **Watch**: tick the name for live refresh (interval adjustable), or *Read all*. Per row there is a unit, scale / offset (display = raw *
  scale + offset) and a format (auto: enums by name, dec, hex, bin). Type into *Set value* and press Enter to write. The value is in
  display units; enum names and `0x..` / `0b..` raw integers also work. It is range-checked against the C type and read back.
  *Trend* plots the value over time (tab *Watch trend*).
* **Scope**: up to 8 channels. *Sample time factor*: 1 = a sample at every X2Cscope update call (control ISR, *Update period*: 50 us
  for the harness; a generated project reports its control period through `control_frequency`, the tab takes it at connect),
  N = every N-th call. The resulting sample time and record length are shown below it. The target reports the factor it actually uses
  after arming; the time axis, cursors and CSV use that value. Trigger on a channel
  (edge, level in raw units, pre-trigger in % of the record). *Normal* waits for the trigger event. *Auto* takes one free-running
  capture when no event comes within the time-out. *Single*, *Run* (continuous), *Stop*. Gain / offset / color / visibility per
  channel, two cursors (values, difference, dt and 1/dt), CSV / PNG export.
* The set-up (watch rows, channels, trigger) is kept in the settings; *Save... / Load...* store it as JSON.

**Writes from this tab bypass the tuner's safety limits** (`SafetyLimits`): they go to the variable as typed. The serial line has
one user at a time: while a tuner operation runs (measurement, live mode, ...) the tab pauses, and the scope re-arms afterwards
(the tuner's captures reconfigure the scope).

Tests: `python test_server_x2c_sim.py` (engine), `npm run selftest -- --only x2c` (the tab, simulator).

## 10d. Board editor (menu Options): custom board files

Creates and edits motorBench **custom board files** (`*.yaml`, schema of motorBench 2.55) for boards with **any dsPIC33A
device**: all 60 parts of the dsPIC33AK-MC and dsPIC33AK-MP (MPS) device family packs.

![Board editor (reference board of the firmware, dsPIC33AK512MC510 DIM)](docs/img/webgui_board.png)

| Control | Meaning |
|---|---|
| **New** | A new board for the selected device: the required entries, PWM defaults and generators; the scaling of the power stage and the pins are still to be entered. |
| **Load... / Save / Save as...** | Loads and saves YAML board files. The editor starts with a copy of the reference board of the firmware; the two MCLV-48V-300W reference files in `../hardware/boards` are always opened as copies and are not overwritten. Entries the editor has no field for are kept. Comments at the top of the file are kept, comments between the entries are **not**. |
| **Use in Hardware tab** | Adds the saved file to the board list of the *Hardware* tab. |
| **Device** | The target device. Package, number of I/O pins, ADCs, PWM generators, UARTs, QEIs, comparators and op-amps are shown below. |
| Sub tabs | **Board** (identification, clock source, debugger channel), **Power stage** (DC link, phase / DC-link current sensing, gain correction, PWM frequency, dead time, duty cycle), **ADC** (current, voltage, potentiometer, temperature, reference channels, sampling time), **PWM / protection** (generator per phase, gate polarity, fault, comparator, op-amps), **Interfaces** (UART, QEI, smart gate driver), **GPIO / custom ADC** |
| **Checks / YAML / Pin usage** | Errors and warnings, the file as it will be saved, and which signal uses which pin. |
| **Clear impossible selections** | Removes pins, channels and instances the device does not have, e.g. after changing the device. |

**Only possible configurations are offered.** A list contains what the package of the device has *and* what no other signal
uses yet:

- ADC: positive inputs bonded out in the package (the reference and custom channels also offer the internal inputs)
- PWM: generators whose `PWMxH` and `PWMxL` are both on pins
- UART and QEI: the instances of the device, on remappable (`RPn`) pins
- comparator inputs, op-amps (output and both inputs on pins), programming pairs `PGCn` / `PGDn`
- a pin is used once. Analog signals share a pin where the chip connects them (ADC channel and comparator input on an
  op-amp output). An enabled op-amp takes its three pins, an external clock / crystal in the clock source takes OSCI (and OSCO).

A value that is not possible (from a loaded file, or after a device change) is kept, marked red and listed under *Checks*.
Numbers are checked too (required entries, `minimum <= default <= maximum`, duty cycle 0 ... 1) and, with motorBench
installed, the file is checked against its schema. A file with errors can only be saved after confirming it.

Limits: the checks cover pins, instances and ranges, not timing (for example whether a PWM frequency, dead time or sampling
time suits the peripheral clocks). motorBench's own import has not been run against the files. A board file does not make
the firmware of this repository run on a new board: the *Hardware* tab still applies only the two MCLV-48V-300W DIM pin
mappings (section 4).

The device data is in `../hardware/devices_db/dspic33a.json`. After installing a newer or additional dsPIC33A device
family pack, recreate it with `python ../hardware/tools/make_devicedb.py`. Check a file without the GUI:
`python board_model.py check <file.yaml>`.

## 11. Safety

The tool enforces its own limits (`SafetyLimits` in `mc_tuner_core.py`), independent of the firmware protection:

* **Write allow-list with ranges** - e.g. perturbation <= 3 A, d bias <= 4 A, DC resistance ramp <= 8 A, current
  Kp <= 100 V/A, Ki <= 5e5 V/A/s, speed Kp <= 5, forced commutation <= 12000 rad/s el; the ranges cover drone motors as
  well as small high-voltage motors. Anything else is refused.
* **Speed limits follow the motor**: tests stay below the rated speed of the motor data, 75 % back-EMF of the voltage limit
  (from the measured flux), 1 kHz electrical and 30000 rpm; the abort limit is 1.25 x that (firmware without run-time motor
  parameters: test speeds 1000-1500 rpm, abort 2400 rpm as before).
* **Watch during every test** - abort and safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A),
  DC bus outside 8-55 V, speed above the abort limit, or STOP.
* The test-harness key is set only during a test and cleared afterwards.
* Auto-tune and turnkey restore the previous values on any error.
* Disconnecting and closing the window apply the safe state.

These checks run over the UART and react within tens of milliseconds - they catch a wrong direction, not a hardware
short circuit. Keep the board's own protection active and use a current-limited 24 V supply. The motor turns during
the speed, estimator, BEMF, friction and inertia steps (up to the rated speed of the motor data): keep the shaft free and clear.

## 12. Troubleshooting

| Symptom | Cause / remedy |
|---|---|
| *connect failed* / timeout | wrong COM port, port open in another program (MPLAB Data Visualizer, a terminal, a second GUI instance), board not powered |
| *the firmware on the chip does not match this ELF* | program the harness hex that belongs to the selected ELF, or select the right ELF |
| Status line red, `FAULT 0x....` | a firmware protection tripped: check supply and motor, then **Clear fault** |
| *ABORTED: \|I\|=... above the abort limit* | rated current in the motor data too low, or gains too aggressive; lower the bandwidth |
| *DC bus ... outside [8.0, 55.0] V* | supply voltage; the firmware accepts a 9-52 V supply (undervoltage 8 V, overvoltage 56 V) |
| *identification failed* | perturbation too small for the noise (untick *auto* and increase the amplitude) or a loose motor connection |
| R too high / L scattered on a low-inductance motor | the dead-time voltage drop is linear in the phase current up to a knee of up to several amperes (PWM ripple) and looks like extra resistance. *R and L* fits R and the drop from a DC current ramp (log line `DC resistance ramp ... linear below ... A`) and subtracts the drop in every step fit. `the dead-time drop is not yet constant at the top of the ramp` means the ramp could not reach the knee: a larger rated current in the motor data allows a wider ramp |
| *rotor not in sync / capture not usable* (BEMF constant) | the rotor did not follow the rotating drag current, or it stopped within the short zero-current window (heavy, high-friction rotor at low speed). The measurement retries with a slower ramp, goes to a higher speed, and falls back to the back-EMF while dragging (corrected for R, L and the dead time) if no zero-current capture works |
| *back-EMF measurement failed: the rotor did not follow* | shaft blocked or loaded, or the rated current in the motor data is too low (drag current = 30 % of it) |
| Speed values / inertia look wrong by a fixed factor | pole pairs in the motor data: they cannot be measured. With Kv entered the log says which pole-pair number the measured back-EMF constant corresponds to |
| Estimator buttons greyed out / "measure only" | the firmware has no run-time estimator parameters - build and flash the current firmware |
| Values gone after a reset | they were only in RAM - see [section 10](#10-keeping-the-results-separate-project) |
| *auto: COMx is used by another program* | a second MC tuner (also `MC_tuner.exe`), the command line, a terminal or MPLAB Data Visualizer holds the port: close it, *Auto* connects then by itself |
| `MC_tuner.exe`: *the MC_tuner folder (fw_template and ../mb_float.X) was not found* | the program folder `app` must stay inside `MC_tuner` of the installation (it works on the firmware projects next to it): install with `MC_Tuner_Setup.exe`, or set `MC_TUNER_HOME` to the `MC_tuner` folder |
| The GUI window stays empty / *the Python engine stopped* | the engine could not start: run `python mc_tuner_server.py` in `MC_tuner/` to see the error (missing package: `pip install -r requirements.txt`), or set `MC_TUNER_PYTHON` |
| Speed ripple at the electrical frequency | known board effect (current offset / gain mismatch), not a speed-loop problem - see the reference below |

## 12b. Command line (CLI)

Every function of the GUI's tabs also runs from the command line: `mc_tuner_webcli.py` starts the same engine as the GUI and
sends it what the tabs send, with the same field defaults and settings keys. The **actions** run one after the other in one
session (the results of one action are there for the next).

```
python mc_tuner_webcli.py [options] ACTION[:ARG] [ACTION[:ARG] ...]     (or in webgui/: npm run cli -- ...)
python mc_tuner_webcli.py --help                                       options
python mc_tuner_webcli.py actions                                      the actions (about 100: connect, measure, tune-current, turnkey,
                                                                        export, flash, boot-update, boot-program, hw-*, board-*, read, scope ...)
python mc_tuner_webcli.py fields[:FILTER]                              every field that --set can change, with its value
```

The engine's log goes to stdout (`--quiet`: only the action results `== action: ok / FAILED - ...`). The exit code is 0 when every
action succeeded, 1 when one failed (the run stops there unless `--keep-going`) and 2 for a usage error.

**Safety:** actions that turn the motor / hold current, program firmware, overwrite files or write firmware variables are **refused
without `--yes`** (nothing is confirmed without it). Ctrl+C stops the motor (STOP) and ends the run.

**Saved settings:** the session starts from `mc_tuner_settings.json` (port, ELF, motor data, export settings, Hall / encoder
calibration ...) but works on a copy: the file is not changed unless `--save` is given. `--settings FILE` starts from another file.

**Options:** connection (`--sim`, `--port` - `--port auto` finds the board as *Auto* in the GUI: the saved port, then every
Microchip tool port -, `--baud`, `--elf`), motor data (`--pole-pairs`, `--rated-voltage`, `--rated-current`,
`--rated-speed`, `--kv`, `--motor-xml`), hardware (`--board`), generated firmware (`--rotor`, `--fieldweak`, `--modulation`, `--out`,
`--name`, `--opt`, `--oc`, `--motors`), boot loader (`--image`, `--no-request`, `--boot-baud`), pyX2Cscope scope (`--trigger`, `--level`,
`--edge`, `--pre`, `--factor`, `--normal`, `--csv`), `--set FIELD=VALUE` (any field, e.g. `--set cl.bw=500`), session (`--yes`,
`--keep-going`, `--save`, `--settings`, `--timeout`, `--quiet`, `--captures DIR`: every capture as JSON).

**Examples**

```
# turnkey tuning (connects, loads the harness if needed), then the production project: generated, built, loaded with the boot loader
python mc_tuner_webcli.py --port COM22 --yes turnkey flash --out ..\generated --name my_motor

# which port the board is on (Microchip tools marked, busy ports named), then connect there
python mc_tuner_webcli.py ports
python mc_tuner_webcli.py --port auto status connect

# only the motor parameters (R/L and BEMF), everything as JSON
python mc_tuner_webcli.py --port COM22 --yes measure:rl,bemf results:meas.json

# Hall sensors: calibrate, select them for the firmware and export (Hall angle, closed loop from standstill)
python mc_tuner_webcli.py --port COM22 --yes hall-cal rotor:hall export build --name drone_hall

# a generated project at 40 kHz PWM (export table row PWM frequency, in kHz)
python mc_tuner_webcli.py --sim export-set:MCF_PWM_FREQ_HZ=40 export build --name pwm40

# firmware update of a built project over the UART; read variables of whatever firmware runs (ELF found by its code CRC)
python mc_tuner_webcli.py --port COM22 --yes boot-update:..\generated\my_motor.X\out\my_motor\my_motor.bin
python mc_tuner_webcli.py --port COM22 read:mcf.motor.sys.state,mcf.motor.meas.vdc
```

Notes: names of one-element arrays can be given without `[0]` (`mcf.motor.meas.vdc`), as the pyX2Cscope tab shows them. `read` /
`write` use the session's connection; without one they connect first (a firmware without the tuner harness: pyX2Cscope only).
Pictures of the GUI: `npm start -- --sim --screenshot out.png [--demo <tab>]` in `webgui/`.

## 13. Files, tests and command line

| File | Content |
|---|---|
| `webgui/` | the GUI (Electron + Svelte): `npm start`; see [webgui/README.md](webgui/README.md) |
| `mc_tuner_server.py`, `srv_*.py` | the engine of the GUI (JSON lines over stdin / stdout) and its tab modules; `x2c_session.py`: the pyX2Cscope sessions |
| `mc_tuner_webcli.py`, `webcli_*.py` | the command line (section 12b) |
| `mc_tuner_core.py` | backends (hardware / simulator), safety limits, identification, design, auto-tune, turnkey |
| `fw_source.py` | reading and updating `mcf_config.h` (used by the export) |
| `hardware.py` | board files (motorBench custom board YAML, `../hardware/boards`): load, schema check, check against the DIM mapping of the firmware; rewrites `mb_float.X` / `bootloader.X` for a board (device files, linker script, board values) - the only place where the GUI writes into these projects. Command line: `python hardware.py list | check <file> | apply <file> | status` |
| `board_model.py` | the model of the *Board editor*: motorBench custom board files for all dsPIC33A devices (possible configurations, checks, load / save) |
| `fw_export.py`, `fw_template/` | generated production project (export tab), its PWM frequency (`pwm_adapt`) |
| `boot_image.py`, `boot_update.py`, `boot_compat.py` | boot loader support: update image (CRC-32Q) from the application hex, MDFU transfer / boot request (running firmware identified by its code CRC) / programmer, compatibility check of a project |
| `hall_tuner.py`, `qei_tuner.py` | the *Hall sensors* / *Encoder (QEI)* procedures: calibration (sector edges / zero and direction) and closed-loop FOC on the sensor angle |
| `hfi_model.py` | Python mirror of the firmware's HFI (high-frequency injection) with a PMSM plant: algorithm check and the simulated target of the *HFI* tab |
| `fieldweak.py`, `modulation.py` | field weakening values and the modulation schemes of the generated firmware |
| `mchp_license.py` | the standard Microchip source code disclaimer: `python mchp_license.py` lists MCU sources (`mb_float.X`, `bootloader.X`, `generated/`, `hardware/devices`, `fw_template`) without a Microchip license header, `--fix [dir]` inserts it; the export and `hardware/tools/make_adc512.py` add it to the files they write |
| `prune_project.py` | reduces a firmware project to the compiled sources and the headers they include |
| `mplab_project.py` | the MPLAB VS Code projects (`.vscode/<name>.mplab.json`): device, file set, outputs, and the headless production build with XC-DSC (`python mplab_project.py <project.X> ...`, `--debug`, `--clean`, `--print` shows the command lines) |
| `docs/ALGORITHMS.md`, `docs/make_algorithm_figures.py`, `docs/data/` | algorithm documentation, the script that draws its figures from simulator and board data, and that board data |
| `installer/` | the setup: `build_installer.py` (called by `npm run installer`), `install.ps1` / `uninstall.ps1` |
| `motor_xml.py` | reading and writing motorBench motor files (`<pmsm>` format 2.15) |
| `mc_tuner_settings.json` | saved GUI settings |
| `hw_check.py` | command-line checks on the board (`guard`, `capture d`, `autotune dq 400`, `ident rl,bemf,inertia,friction port=COM3 i=8 n=6000 pp=7`, `sweep 1500,3000,4500,5500` = closed-loop run held at each speed: speed estimate, angle error, current tracking, voltage margin) |
| `hw_spin_check.py` | spin check on the board with the gains currently in the firmware (through the tuner's safety layer) |
| `hw_hfi_check.py`, `hw_hfi_export.py` | HFI on the board: `pulses` (initial position against a known aligned angle), `torque square\|sine` ...; an HFI export -> generated project -> build -> flash -> start from standstill |
| `test_*.py` | tests (simulator, headless; `test_hw_*` on the board) |

```
python test_core_sim.py                          # current-loop algorithm against the simulator
python test_server_sim.py ... test_server_*_sim.py   # the engine of the GUI over its protocol (see webgui/README.md, Tests)
python test_webcli_sim.py                        # the command line: every group of actions against the simulator
python test_hardware.py [--build]               # board files, checks, device switch AK128 <-> AK512 of copies of mb_float.X / bootloader.X (with headless builds)
python test_board_model.py                       # board editor model: all dsPIC33A devices, conflicts, load / save
python test_hall_export.py                       # Hall commutation in the generated firmware: table checks, export, build, X2Cscope variables
python test_pos_loop.py                          # position control: the firmware's C code against a motor / encoder model (host gcc)
python test_qei_export.py                        # encoder commutation in the generated firmware: checks, export, build, X2Cscope variables
python test_fieldweak.py                         # field weakening: parameters, the firmware algorithm on a PMSM model, export, builds
python test_modulation.py                        # modulation schemes: zero sequence (line voltages, duty window, clamping), export, build
python test_hfi_model.py                         # HFI algorithm (Python mirror of the firmware) - no hardware
python test_hfi_sim.py                           # HFI: pulses, closed loop from standstill, torque step
python test_power_export.py                      # power measurement mcf.motor[k].pwr in the generated firmware: build, boot loader check, ELF variables, README
python test_cmp3_export.py                       # hardware overcurrent comparator CMP3 of the export: filter, hysteresis, window floor (both DIMs)
python test_pwm_export.py [--nobuild]            # PWM frequency of the generated project: adaptation, control divider, files, builds at 2 / 20 / 45 / 60 kHz, export table row
python test_hw_pwm_export.py COM3 [--khz 20,60,10,2] [--run 1000] [--set MACRO=VALUE ...]   # the same on the board: PWM / control rate, cpu_load, state; --run: closed loop (motor runs!)
python test_speed_sim.py                         # speed loop
python test_est_sim.py                           # estimator
python test_cog_sim.py                           # cogging identification, A/B comparison, live switch
python test_ident_sim.py                         # motor identification
python test_wide_sim.py                          # motor identification of six very different simulated motors (drone ... servo)
python test_fw_source.py                         # mcf_config.h updater
python mchp_license.py                           # every MCU source has a Microchip license header (exit code 1 when one is missing)
python test_boot_image.py                        # boot loader image: CRC-32Q, header, hex round trip, comparison with the post build step
python test_boot_compat.py [--export]            # boot loader compatibility of mb_float.X, generated/*.X and fresh exports
python test_hw_boot_negative.py                  # boot loader on the board: a corrupted image is refused, recovery
python test_motor_xml.py                         # motorBench motor files: every file in ../motors, the engine load
cd webgui && npm run selftest                    # the GUI: clicks the real buttons of every tab against the simulator
```

---

# Technical reference

The full description of every algorithm (models, fits, designs, safety, results) with block diagrams and measured data is in
[docs/ALGORITHMS.md](docs/ALGORITHMS.md); this section is the short form.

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

`MotorIdTuner.turnkey()` in `mc_tuner_core.py` chains the existing routines - each stage keeps its own safety handling:
`measure_all` -> `_apply_model` (Rs, L0, flux to `mcf.estPar`, motor setup to `mcf.mot`; values outside the write limits are skipped) ->
`autotune(["d", "q"])` (rotor locked) -> `autotune_speed` -> `calibrate_flux` + `tune_pll`.
A snapshot of all gains, estimator and motor-setup parameters is taken first; on any exception (including STOP) the motor is stopped
and the snapshot is written back, ignoring the STOP flag for those writes. A stage that cannot run on the target raises
`TurnkeySkip` and is reported as *skipped*. Progress is reported through `on_stage(key, status, seconds, text)`.
## Motor identification - method and results

Measures the motor with the board itself (wye winding assumed: phase-to-phase = 2 x line-to-neutral):

| Result | Method |
|---|---|
| phase-to-phase resistance [ohm] | DC current ramp on the locked d axis, dead-time drop per phase modelled (see below) |
| phase-to-phase inductance [mH] (d, q, mean) | d-axis current steps, rotor locked; closed-loop fit with R and the dead-time drop fixed; q from pulses on the q axis |
| BEMF constant [V/kRPM] (line-to-line peak and RMS) | I-f drag, then zero current: amplitude / rotation rate of the coasting back-EMF at 3-4 speeds |
| inertia [kg*m^2] | torque gain `a` from speed steps (sensorless), `J = 1.5 p^2 flux / a` |
| friction (Coulomb) [mNm] and damping (viscous) [uNm*s/rad] | steady unloaded iq against speed (20 ... 80 % of the speed range): `Kt*iq = Tf + B*w`, median of 3, outlier rejection |

Buttons measure each item separately or all (about 2 minutes); results can be copied to the other tabs and saved as CSV/JSON.
How each step works for an unknown motor is described in the next section.

### Motor identification over a wide parameter range

The measurement needs no prior knowledge of the motor and no firmware built for it. Every step only uses what the
previous steps measured:

1. **Current loops from scratch.** The current PIs start with *bootstrap gains* (`KP_BOOT` = 5.7 mV/A, crossover
   2*pi*300 Hz for a 3 uH winding): stable for every winding above 3 uH, only slow for large ones. Each step capture
   either identifies R and L (closed-loop fit) - then the gains are designed for 300 Hz on the identified plant - or
   shows a response too slow for the step, then the gains are raised by up to 4x as long as the crossover estimated from
   the measured rise time stays below 2*pi*300 Hz (a slow response means a large winding, so raising never destabilises).
   At the gain limit the half period of the steps is lengthened instead.
2. **R from a DC current ramp with a dead-time model.** The dead-time / semiconductor drop acts per phase as
   `Vph*clip(i_phase/k)` - linear while the PWM ripple still crosses zero, constant above the knee k (a triangular ripple
   gives a clipped line; a tanh tail biased R low by 10-15 % on the board). With the current along phase A:
   `v_d = R*i + 2/3*Vph*[clip(i/k) + clip(i/(2k))]`; R, Vph, k are fitted continuously. The ramp goes to
   `min(50 % of the rated current, 8 A, 0.4 x voltage limit / R)`.
3. **Ld, Lq with the dead time known.** The drop computed from the measured currents (per-phase model) is subtracted in
   every step fit, and the holding d current is raised (up to the tool limit) so that no phase current enters the linear
   part of the drop during the steps. On the drone motor of the simulator this changed the Ld error from +26 % to -1 %.
4. **Back-EMF without the estimator.** The rotor is dragged by a rotating d current (I-f; 30 % of the rated current,
   firmware slew `mcf.test.overrideOmegaRate`), then the current is commanded to zero for about one electrical revolution:
   the current loop holds i = 0 while the rotor coasts, so the captured voltage *is* the back-EMF, independent of R and L.
   Its rotation rate is the true electrical speed (and the proof that the rotor followed the field), amplitude over rate
   is the flux linkage (quadratic phase fit, the rotor slows down). The analysis starts where the measured current has
   actually decayed (on a 5 uH winding that takes a few ms), and the dead-time drop of the residual current is
   subtracted. The flux is the *slope* of amplitude over speed, so a constant voltage error (dead time near zero current)
   drops out - on the drone motor the single points read 0.99 / 0.93 / 0.92 mV*s, the slope 0.875 mV*s. The first speed
   is low (5 % of the rated speed, or from Kv); the next ones put the back-EMF at 25 / 40 / 55 % of the voltage limit, at
   most twice the highest speed that worked, and the ladder stops once three points span 2.5x. Each point is a separate
   ramp from standstill (no re-synchronisation after coasting). A rotor that does not follow is retried with a slower ramp
   and then at an intermediate speed; if it slips with a current spike (low-impedance winding: the safety watch or the
   firmware switches off) the ladder ends and the points measured so far are used. If the rotor stops within the window at
   all reachable speeds (heavy, high-friction rotor), the back-EMF while dragging is used, corrected for R, Ld - L0 and the
   dead time. During this step the speed limits do not use a flux parameter left in the target (it may belong to another
   motor), and the firmware overspeed limit is raised to the range of the measurement.
5. **Torque gain seed.** During the ramps the extra torque-producing current (component of i along the back-EMF,
   dead-time corrected) against the steady one gives `a = alpha / delta_iq`; the ramp rate is raised 4x per point
   until the extra current is readable (a lost rotor is detected and the point repeated slower). Friction rises with
   speed, so the seed reads high (+35 % on the board) - good enough for a first speed PI.
6. **Firmware set up for the measured motor** (`mcf.mot.*`, new run-time block, `MotorIdTuner.sensorless_config`):
   estimator model (Rs, L0, flux), pole pairs, speed range (min: back-EMF 4 % of the voltage limit; max: rated speed,
   75 % back-EMF, 1 kHz electrical), I-f startup (current = drag current, acceleration = half the steepest ramp that kept
   the rotor in sync, handover where the back-EMF is 20 % of the voltage limit and >= 3x the R and dead-time drop),
   estimator thresholds (decimated di/dt below 1750 rad/s el, sign selection at 36 % of the handover speed, di/dt clamp
   from voltage limit / L, PLL filter poles back to the firmware defaults), speed-reference slew from the torque gain,
   speed PI for 8 Hz from the seed. The current PIs are designed for 300 Hz, raised up to 1 kHz when the winding corner
   R/L lies above that: with the pole-zero design Ki = wc*R, and on a 60 mohm winding a 300 Hz loop moved id by +-4 A at
   3600 rpm (+-0.8 A with 1 kHz).
7. **Sensorless steps** at speeds from the motor's range: inertia (speed steps, closed-loop fit), then the speed PI is
   redesigned for 10 Hz from the measured inertia, friction (20 ... 80 % of the speed range, no higher speeds once the
   steady current exceeds 45 % of the current limit), cogging (low speed). The load fit `Kt*iq = Tf + B*w (+ C*w^2)` has
   non-negative coefficients; the quadratic fan / propeller term is used when the straight line fits clearly worse.

Firmware changes behind this (`mb_float.X/mcf`): run-time motor block `mcf.mot` (magic 0x307A, initialised from
`mcf_config.h`, at the end of `MCF_DATA`) used instead of the compile-time pole pairs, speed limits, startup and estimator
constants; slew-limited commutation override (`overrideOmegaRate` / `overrideOmegaNow`) with an overspeed check during
forced commutation; the estimator's flux fallback only for flux < 1 uV*s (it was 1 mV*s, which replaced the flux of
low-flux motors such as drone motors by the default). The firmware export writes the measured setup into the
`mcf_config.h` macros (`MCF_POLE_PAIRS`, `MCF_ST_*`, `MCF_PLL_LS_THRESHOLD`, `MCF_SPEED_*`, ...), so the setup also
goes into the exported production project.

**Simulator** (`python test_wide_sim.py`): six motors, each starting with the firmware configured for the ACT57BLF02;
only pole pairs, rated current, voltage and speed are given. Error of the measured values against the true ones:

| motor | true R | true L | true flux | true J | error R | Ld | Lq | flux | J | Tf | B |
|---|---|---|---|---|---|---|---|---|---|---|---|
| drone 3110 (7 pp) | 45 mohm | 11/12 uH | 0.875 mV*s | 6e-6 | +0.6 % | -1.7 % | -2.3 % | -0.4 % | -0.4 % | +0.8 % | -9 % |
| ACT57BLF02 (4 pp) | 0.241 ohm | 102/133 uH | 9.8 mV*s | 3e-5 | +0.3 % | -1.0 % | -0.9 % | -0.2 % | -0.1 % | 0.0 % | -1 % |
| Leadshine 200 W (5 pp) | 0.155 ohm | 166/193 uH | 6.7 mV*s | 1.4e-5 | +0.1 % | -1.6 % | -1.5 % | -0.2 % | +0.1 % | -0.5 % | +2 % |
| Hurst075 (5 pp) | 2.83 ohm | 2.4 mH | 8.3 mV*s | 5.5e-6 | -0.3 % | -0.3 % | -0.5 % | +0.3 % | +0.6 % | -0.5 % | +1 % |
| gimbal (7 pp) | 6 ohm | 1.2 mH | 3.5 mV*s | 2e-6 | +0.1 % | -1.1 % | -3.3 % | 0.0 % | +0.3 % | -1.0 % | +3 % |
| servo, high L / flux (4 pp) | 1.5 ohm | 8/9 mH | 60 mV*s | 4e-4 | +0.2 % | -0.1 % | -0.1 % | +0.3 % | +0.3 % | +0.8 % | -6 % |

The simulator models the dead-time drop per phase (knee growing for small L), I-f pull-out (torque and voltage limit),
coasting with friction, the estimator back-EMF without dead-time model and the speed loop on a free rotor; it is a test
of the procedure (sizing, iterations, fallbacks), not of the analog front end.

**Board** (MCLV-48V-300W, 13.8 V supply, firmware configured for the ACT57BLF02, motor data: rated current 8 A, rated
speed 10000 rpm, 7 pole pairs, Kv 900). Two motors were measured from scratch.

*3110 900 kV drone motor* (a load that rises with the speed squared is on the shaft - fan / propeller): the complete
measurement runs in about 2 minutes; the motor then runs sensorless with the generated setup from 1600 to 6400 rpm.
Five runs (command line and GUI):

| R (line-neutral) | Ld | Lq | flux linkage | Ke | J (7 pp) | load |
|---|---|---|---|---|---|---|
| 0.060 ... 0.064 ohm | 5.1 ... 5.8 uH | 9.4 ... 10.7 uH | 0.875 ... 0.877 mV*s | 1.110 ... 1.122 V/kRPM = 891 ... 901 rpm/V | 2.95 ... 3.12e-5 kg*m^2 | 3.2 ... 3.5 mNm + 1.1 mNm at 1000 rpm (fan term) |

The Kv check in the log reads "Kv 900 rpm/V corresponds to 6.98 ... 7.00 pole pairs". The I-f drag holds this light rotor
up to about 2500 rpm; above it slips (with a current spike up to the 9 A abort limit), so the back-EMF comes from three
speeds below that and the ladder no longer goes higher once three points are there. The inertia includes whatever sits on
the shaft.

*Industrial outrunner* measured before (R 0.101 ... 0.110 ohm, Ld / Lq 110 ... 116 / 156 ... 163 uH, flux 5.988 ...
6.001 mV*s, J 7.4 ... 7.5e-5 kg*m^2, friction 13 ... 15 mNm in six runs): it runs sensorless from 118 to 1000 rpm, and
written into `mcf_config.h` and flashed it also starts and runs from the compiled-in defaults.

Limits: pole pairs cannot be measured electrically. R of a winding whose dead-time knee lies above the possible ramp
current is uncertain (the log says so). The back-EMF needs a free shaft (a fan or propeller is fine). On very low
inductance windings the 6th harmonic of the dead-time voltage remains as current ripple (+-0.8 A at 3600 rpm on the
drone motor) - the firmware has no dead-time compensation. The I-f torque-gain seed can be off by 2x on a fan load; the
speed steps that follow measure the inertia properly. The Iq auto-tune with the rotor locked can stay
above the overshoot target on low-resistance motors (the pulses move the rotor); it then keeps the gains designed from
the measured Lq.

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

The table (macro `MCF_COG_TABLE`) goes into the generated project with the firmware export; the report
(CSV / JSON) contains it. The measurement needs the harness firmware with the `mcf.cog` block (build and flash the current `mb_float.X`).
`test_cog_sim.py` checks the procedure against the simulator.
Limits: the ripple is only visible where the estimator follows the rotor (about 250 rpm and above on this board); at high speed the cogging
frequency is far above the speed-loop and estimator bandwidth, so it is neither measurable nor relevant there.
Results on the board (24 V, ACT57BLF02, unloaded):
R 0.481 ohm (line-to-neutral 0.2405), Ld 0.279 mH / Lq 0.336 mH phase-to-phase (139.5 / 168 uH), BEMF 6.88 V/kRPM line-to-line peak
(4.87 V/kRPM RMS), inertia 5.65e-5 kg*m^2, Coulomb friction 14 mNm, damping 26 uNm*s/rad. The inertia and the inductances are
larger than in the motorBench motor file (J 3.0e-5, Ld/Lq 102/132 uH); the Ld/Lq ratio and R agree. At 1250 rpm the unloaded iq was
reproducibly higher and unsettled (+60 mA, a speed-dependent effect), the fit rejects that speed.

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
  steady angle error, dynamic angle-error peak and speed noise; the best one is written. The speed filter pole is kept at
  least 4 x the speed-loop crossover: the filtered speed is the speed-loop feedback, and its noise always looks lower with
  lower poles, so without the bound the scan trades speed-loop phase margin for a quieter reading.
* **Rs / L0** can be taken from the current-loop tab; all parameters can be edited live while the diagnostics repeat.
* The run-time parameters exist only in firmware built after this feature (`mcf.estPar.magic == 0xE57A`); with older firmware
  the tab measures but refuses to write (the struct sits at the end of `MCF_DATA`, so older flashes stay compatible with the ELF).
* results on the board (read-only diagnostics, 1200 rpm): true speed 1200 rpm = estimate, back-EMF 4.78 V, flux 9.50 mV*s against
  the parameter 9.28 mV*s (+2.4 %), mean angle error -1.3 deg (= the 2.4 %), ripple at the electrical frequency 12 rpm /
  +-1 deg while the DC current offsets are only +52 / -27 mA, so that ripple is not an offset-calibration problem

## Writing the parameters into a firmware project

The GUI does not write tuned values into `mb_float.X`. They go into a separate generated project (tab *Parameters / firmware
export*);
`fw_source.py` can still be used from scripts to edit an `mcf_config.h`. The firmware reads the macros at start-up
(`MCF_KP_ID/KI_ID/KP_IQ/KI_IQ`, `MCF_KP_W/KI_W`, `MCF_RS`, `MCF_L0`, `MCF_KE_MECH`, `MCF_PLL_KFILT_ESDQ/VEL`).

## Safety (enforced by the tool, `SafetyLimits` in `mc_tuner_core.py`)

* writes only to an allow-list with ranges, e.g. perturbation <= 3 A, d bias <= 4 A, DC ramp <= 8 A, Kp <= 100 V/A,
  Ki <= 5e5 V/A/s (current loop), speed step <= 3000 rad/s el, speed Kp <= 5, Ki <= 2000, estimator Rs 0.002-100 ohm,
  L0 1 uH-0.2 H, flux 0.05-1000 mV*s, filter poles 100-5000 / 50-4000 rad/s (written only when the firmware reports the
  run-time parameter struct), motor setup `mcf.mot.*` within its own ranges; anything else raises an error
* test speeds follow the motor (rated speed, 75 % back-EMF, 1 kHz electrical, 30000 rpm), abort at 1.25 x that
* the harness guard key (`0xD1A6`) is set only during a test and cleared afterwards
* the test aborts and applies the safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A), Vdc outside
  8-55 V, speed above the abort limit, or the STOP button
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
* `hw_check.py`, `hw_hfi_check.py` and `test_hw_boot_negative.py` write their captures to `hw_out/` (not in git)

## Limits of this tool

* targets the float firmware (`mcf.*` variables); the fixed-point MCAF build has no test harness and a different data model
* the gains are written to RAM only; a reset restores the compile-time values from `mcf_config.h` (see section 10)
* the Iq result depends on the plant model; the verification step reports the measured overshoot, which at low
  currents is affected by the dead-time voltage (not compensated in this firmware)
* identification assumes a loop delay of about 1.5 control periods as a start value; the closed-loop fit refines it

## Encrypted boot loader (optional)

*Boot loader* tab, group **Security**: signed and encrypted updates, read protected chip, X2Cscope locked until unlocked.
The **?** button explains set up, update, unlock, recovery and the permanent lock; details and command line in
`../bootloader.X/README.md`. Needs the Python package `cryptography` (`requirements.txt`).

Modules: `secure_keys.py` (key file), `secure_image.py` (`.sbin` image, key headers), `secure_link.py` (lock of the running
firmware). Tests: `test_secure_image.py` (no board), `test_hw_secure.py COM3` (board; erases the chip).
