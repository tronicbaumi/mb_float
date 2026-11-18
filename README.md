# mb_float - floating-point MCAF firmware and tuning GUI for the MCLV-48V-300W

| Folder | Content |
|---|---|
| [`mb_float.X/`](mb_float.X) | MPLAB X project: floating-point motor-control firmware for the dsPIC33AK128MC106 on the MCLV-48V-300W inverter board (defaults for the ACT57BLF02 motor, 24 V), with test harness and run-time estimator and motor parameters (pole pairs, speed range, startup) for the tuner - one build measures and runs very different motors |
| [`pi_tuner/`](pi_tuner) | **Tuning GUI**: motor parameter measurement, current / speed controller and sensorless estimator tuning over X2Cscope - also as a one-click *turnkey* run. Windows executable: `pi_tuner/pi_tuner_gui.exe` |
| [`baseline_fixedpoint/`](baseline_fixedpoint) | the original fixed-point motorBench / MCAF reference |

**Start here: [pi_tuner/README.md](pi_tuner/README.md)** - user guide with screenshots (quick start, every tab, safety, troubleshooting).

Short version:

1. Build `mb_float.X` (MPLAB X, XC-DSC) and program `mb_float.X/dist/default/production/mb_float.X.production.hex`.
2. Run `pi_tuner/pi_tuner_gui.exe` (or `python pi_tuner/pi_tuner_gui.py`), enter pole pairs and rated current of the
   motor, press **Connect** (COM3), then **Run turnkey tuning** on the first tab. Any motor the board can drive is
   measured from scratch (drone motors to small servo motors).
3. Write the results into `mcf_config.h` with **Write results into the firmware source...**, rebuild and program.

![Turnkey tab](pi_tuner/docs/img/tab_0.png)
