p = "README.md"
s = open(p, encoding="utf-8").read()


def rep(old, new):
    global s
    assert s.count(old) == 1, old[:70]
    s = s.replace(old, new)


rep("""   is the flux linkage (quadratic phase fit, the rotor slows down). The first speed is low (5 % of the rated speed, or from
   Kv); the next ones put the back-EMF at 25 / 40 / 55 % of the voltage limit. Each point is a separate ramp from
   standstill (no re-synchronisation after coasting). If the rotor stops within the window at all reachable speeds
   (heavy, high-friction rotor), the back-EMF while dragging is used, corrected for R, Ld - L0 and the dead time.""",
    """   is the flux linkage (quadratic phase fit, the rotor slows down). The analysis starts where the measured current has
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
   motor), and the firmware overspeed limit is raised to the range of the measurement.""")
rep("""   from voltage limit / L), speed-reference slew from the torque gain, speed PI for 8 Hz from the seed.""",
    """   from voltage limit / L, PLL filter poles back to the firmware defaults), speed-reference slew from the torque gain,
   speed PI for 8 Hz from the seed. The current PIs are designed for 300 Hz, raised up to 1 kHz when the winding corner
   R/L lies above that: with the pole-zero design Ki = wc*R, and on a 60 mohm winding a 300 Hz loop moved id by +-4 A at
   3600 rpm (+-0.8 A with 1 kHz).""")
rep("""   redesigned for 10 Hz from the measured inertia, friction (20 ... 80 % of the speed range), cogging (low speed).""",
    """   redesigned for 10 Hz from the measured inertia, friction (20 ... 80 % of the speed range, no higher speeds once the
   steady current exceeds 45 % of the current limit), cogging (low speed). The load fit `Kt*iq = Tf + B*w (+ C*w^2)` has
   non-negative coefficients; the quadratic fan / propeller term is used when the straight line fits clearly worse.""")
rep("""**Board** (MCLV-48V-300W, 13.8 V supply, outrunner motor sold as "3110 900 kV", 7 pole pairs entered, firmware
configured for the ACT57BLF02): the complete measurement runs in about 2 minutes (the turnkey run including the tuning in
2.5 minutes), then the motor runs sensorless with the generated setup (tested 118 ... 1000 rpm); written into
`mcf_config.h` and flashed, it also starts and runs from the compiled-in defaults (300 / 600 / 1000 rpm and -600 rpm).
Results of six runs (command line and GUI):

| R (line-neutral) | Ld | Lq | flux linkage | J (7 pp) | Coulomb friction | viscous damping |
|---|---|---|---|---|---|---|
| 0.101 ... 0.110 ohm | 110 ... 116 uH | 156 ... 163 uH | 5.988 ... 6.001 mV*s (spread 0.3 %) | 7.39 ... 7.51e-5 kg*m^2 | 13.2 ... 14.7 mNm | 8 ... 38 uNm*s/rad |

The measured flux linkage of 6.0 mV*s (Ke = 7.6 V/kRPM line-to-line peak with 7 pole pairs) is about 7 times that of a
900 kV motor (0.88 mV*s for 7 pole pairs); the back-EMF was confirmed by the voltage of the coasting rotor at four speeds.
Either the motor is not a 900 kV winding or the pole-pair number differs - J, Kt and all rpm values scale with the pole
pairs entered (J with p^2). The viscous damping is the weakest result: it is the slope of five iq values that differ by
only 30 ... 40 mA.""", """**Board** (MCLV-48V-300W, 13.8 V supply, firmware configured for the ACT57BLF02, motor data: rated current 8 A, rated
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
written into `mcf_config.h` and flashed it also starts and runs from the compiled-in defaults.""")
rep("""current is uncertain (the log says so). The back-EMF needs a free shaft. The Iq auto-tune with the rotor locked can stay""",
    """current is uncertain (the log says so). The back-EMF needs a free shaft (a fan or propeller is fine). On very low
inductance windings the 6th harmonic of the dead-time voltage remains as current ripple (+-0.8 A at 3600 rpm on the
drone motor) - the firmware has no dead-time compensation. The I-f torque-gain seed can be off by 2x on a fan load; the
speed steps that follow measure the inertia properly. The Iq auto-tune with the rotor locked can stay""")
rep("""* writes only to an allow-list with ranges, e.g. perturbation <= 2 A, d bias <= 3 A, test speed 1000-1500 rpm (friction map up to 2000 rpm, abort above 2400 rpm),
  Kp <= 2 V/A, Ki <= 20000 V/A/s (current loop), speed step <= 100 rad/s el, speed Kp <= 0.5, Ki <= 100, estimator Rs 0.05-2 ohm, L0 20-1000 uH, flux 2-30 mV*s, filter poles 100-3000 / 50-2000 rad/s (written only when the firmware reports the run-time parameter struct); anything else raises an error""",
    """* writes only to an allow-list with ranges, e.g. perturbation <= 3 A, d bias <= 4 A, DC ramp <= 8 A, Kp <= 100 V/A,
  Ki <= 5e5 V/A/s (current loop), speed step <= 3000 rad/s el, speed Kp <= 5, Ki <= 2000, estimator Rs 0.002-100 ohm,
  L0 1 uH-0.2 H, flux 0.05-1000 mV*s, filter poles 100-5000 / 50-4000 rad/s (written only when the firmware reports the
  run-time parameter struct), motor setup `mcf.mot.*` within its own ranges; anything else raises an error
* test speeds follow the motor (rated speed, 75 % back-EMF, 1 kHz electrical, 30000 rpm), abort at 1.25 x that""")
rep("""* the test aborts and applies the safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A), Vdc outside
  8-55 V, |speed| > 2400 rpm, or the STOP button""", """* the test aborts and applies the safe state on: firmware fault, |I| > min(9 A, 1.2 x rated + 0.5 A), Vdc outside
  8-55 V, speed above the abort limit, or the STOP button""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
