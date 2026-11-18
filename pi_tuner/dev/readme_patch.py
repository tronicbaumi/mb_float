p = "README.md"; s = open(p, encoding="utf-8").read()
def rep(old, new):
    global s
    assert s.count(old) == 1, old[:70]; s = s.replace(old, new)
rep("""   estimator Rs / L0 / Ke / filter poles, Ld / Lq) with the old value in `mcf_config.h`, the new value and a diff preview.""",
    """   estimator Rs / L0 / Ke / filter poles, Ld / Lq, and the motor setup of a measured motor: pole pairs, speed range,
   I-f startup, estimator thresholds - see [wide parameter range](#motor-identification-over-a-wide-parameter-range))
   with the old value in `mcf_config.h`, the new value and a diff preview.""")
rep("""* **Write allow-list with ranges** - e.g. perturbation <= 2 A, d bias <= 3 A, current Kp <= 2 V/A, Ki <= 20000 V/A/s,
  speed Kp <= 0.5, test speeds 1000-1500 rpm (friction map up to 2000 rpm). Anything else is refused.
* **Watch during every test** - abort and safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A),
  DC bus outside 8-55 V, |speed| > 2400 rpm, or STOP.""", """* **Write allow-list with ranges** - e.g. perturbation <= 3 A, d bias <= 4 A, DC resistance ramp <= 8 A, current
  Kp <= 100 V/A, Ki <= 5e5 V/A/s, speed Kp <= 5, forced commutation <= 12000 rad/s el; the ranges cover drone motors as
  well as small high-voltage motors. Anything else is refused.
* **Speed limits follow the motor**: tests stay below the rated speed of the motor data, 75 % back-EMF of the voltage limit
  (from the measured flux), 1 kHz electrical and 30000 rpm; the abort limit is 1.25 x that (firmware without run-time motor
  parameters: test speeds 1000-1500 rpm, abort 2400 rpm as before).
* **Watch during every test** - abort and safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A),
  DC bus outside 8-55 V, speed above the abort limit, or STOP.""")
rep("""short circuit. Keep the board's own protection active and use a current-limited 24 V supply. The motor turns during
the speed, estimator, BEMF, friction and inertia steps (up to 2000 rpm): keep the shaft free and clear.""",
    """short circuit. Keep the board's own protection active and use a current-limited 24 V supply. The motor turns during
the speed, estimator, BEMF, friction and inertia steps (up to the rated speed of the motor data): keep the shaft free and clear.""")
rep("""| R too high / L scattered on a low-inductance motor | the dead-time voltage drop is smoothed over several amperes by the large PWM ripple and looks like extra resistance, and the stock gains make the current loop answer within 1-2 samples. *Measure motor* therefore fits R from a DC current ramp first (log line `DC resistance ramp ...`), temporarily lowers the current-loop gains so the step is resolved (`loop too fast for L ...`), and restores the original gains afterwards |""",
    """| R too high / L scattered on a low-inductance motor | the dead-time voltage drop is linear in the phase current up to a knee of up to several amperes (PWM ripple) and looks like extra resistance. *R and L* fits R and the drop from a DC current ramp (log line `DC resistance ramp ... linear below ... A`) and subtracts the drop in every step fit. `the dead-time drop is not yet constant at the top of the ramp` means the ramp could not reach the knee: a larger rated current in the motor data allows a wider ramp |
| *rotor not in sync / capture not usable* (BEMF constant) | the rotor did not follow the rotating drag current, or it stopped within the short zero-current window (heavy, high-friction rotor at low speed). The measurement retries with a slower ramp, goes to a higher speed, and falls back to the back-EMF while dragging (corrected for R, L and the dead time) if no zero-current capture works |
| *back-EMF measurement failed: the rotor did not follow* | shaft blocked or loaded, or the rated current in the motor data is too low (drag current = 30 % of it) |
| Speed values / inertia look wrong by a fixed factor | pole pairs in the motor data: they cannot be measured. With Kv entered the log says which pole-pair number the measured back-EMF constant corresponds to |""")
rep("""python test_ident_sim.py / test_gui_ident_sim.py # motor identification""", """python test_ident_sim.py / test_gui_ident_sim.py # motor identification
python test_wide_sim.py                          # motor identification of six very different simulated motors (drone ... servo)""")
rep("""python test_gui_hw.py / test_gui_hw_speed.py / test_gui_hw_ident.py   # the same on the board (motor runs!)""",
    """python test_gui_hw.py / test_gui_hw_speed.py   # the same on the board (motor runs!)
python test_gui_hw_ident.py COM3 all i=8 n=6000 pp=7 v=24   # complete motor identification on the board from the GUI""")
rep("""`measure_all` -> `_apply_model` (Rs, L0, flux to `mcf.estPar`; values outside the write limits are skipped) ->""",
    """`measure_all` -> `_apply_model` (Rs, L0, flux to `mcf.estPar`, motor setup to `mcf.mot`; values outside the write limits are skipped) ->""")
rep("""A snapshot of all gains and estimator parameters is taken first;""", """A snapshot of all gains, estimator and motor-setup parameters is taken first;""")
rep("""| Result | Method |
|---|---|
| phase-to-phase resistance [ohm] | d-axis current steps, rotor locked; closed-loop fit; repeated 3x |
| phase-to-phase inductance [mH] (d, q, mean) | same, q with R fixed from the d axis |
| BEMF constant [V/kRPM] (line-to-line peak and RMS) | back-EMF amplitude / its measured rotation rate at three speeds |
| inertia [kg*m^2] | torque gain `a` from speed steps, `J = 1.5 p^2 flux / a` |
| friction (Coulomb) [mNm] and damping (viscous) [uNm*s/rad] | steady unloaded iq against speed (1000-2000 rpm): `Kt*iq = Tf + B*w`, median of 3, outlier rejection |

Buttons measure each item separately or all (about 3 minutes); results can be copied to the other tabs and saved as CSV/JSON.""",
"""| Result | Method |
|---|---|
| phase-to-phase resistance [ohm] | DC current ramp on the locked d axis, dead-time drop per phase modelled (see below) |
| phase-to-phase inductance [mH] (d, q, mean) | d-axis current steps, rotor locked; closed-loop fit with R and the dead-time drop fixed; q from pulses on the q axis |
| BEMF constant [V/kRPM] (line-to-line peak and RMS) | I-f drag, then zero current: amplitude / rotation rate of the coasting back-EMF at 3-4 speeds |
| inertia [kg*m^2] | torque gain `a` from speed steps (sensorless), `J = 1.5 p^2 flux / a` |
| friction (Coulomb) [mNm] and damping (viscous) [uNm*s/rad] | steady unloaded iq against speed (20 ... 80 % of the speed range): `Kt*iq = Tf + B*w`, median of 3, outlier rejection |

Buttons measure each item separately or all (about 2 minutes); results can be copied to the other tabs and saved as CSV/JSON.
How each step works for an unknown motor is described in the next section.""")
open(p, "w", encoding="utf-8").write(s); print("ok")
