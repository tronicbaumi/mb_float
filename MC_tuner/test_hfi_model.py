"""Algorithm check of the HFI (hfi_model.py = Python mirror of the firmware code) - no hardware needed.

The model reproduces what was measured on the MCLV-48V-300W: the current is sampled in the middle of the voltage period
(the Nyquist square wave reaches it with ~10 % amplitude), ~30 mA current noise, d-axis saturation; motor ACT57BLF02
(Ld 121 uH, Lq 175 uH measured, J 5.7e-5)."""
import math
import sys

import numpy as np

import hfi_model as hm

MOTOR = dict(r=0.2, ld=121e-6, lq=175e-6, J=5.7e-5, sat_d=0.012)


def make(theta0, mode, **kw):
    par = hm.HfiPar(run=1, inj_mode=mode, ld=121e-6, lq=175e-6, vh=4.8 if mode == 0 else 2.0, fh=3000.0,
                    pll_bw=kw.pop("pll_bw", 125.0 if mode == 0 else 250.0), pulse_v=2.0, pol_v=3.2, pol_cycles=5,
                    pulse_imax=8.0, max_rpm=600.0, i_slew=kw.pop("i_slew", 200.0))
    return hm.HfiSim(par, theta0=theta0, **MOTOR, **kw), par


def check_detection():
    worst = 0.0
    for mode in (0, 1):
        for th0 in np.linspace(-3.0, 3.0, 9):
            s, par = make(th0, mode)
            s.run(0.12)
            fw = s.fw
            assert fw.state == hm.RUN, (th0, mode, hm.STATE_NAMES[fw.state], hm.ERROR_TEXT[fw.error])
            e = float(np.degrees(hm.wrap_pi(fw.theta_det - th0)))
            worst = max(worst, abs(e))
            assert abs(e) < 15.0, f"initial angle error {e:.1f} deg at {th0:.2f} rad (mode {mode})"
    print(f"initial position from pulses: worst error {worst:.1f} deg (9 angles, both modes)")


def check_tracking(mode, label, max_err_deg, iq=0.0, t_load=0.0, speed_rpm=None, t_run=0.5, **kw):
    s, par = make(2.2, mode, t_load=t_load, **kw)
    s.run(0.15)
    assert s.fw.state == hm.RUN, hm.ERROR_TEXT[s.fw.error]
    if speed_rpm is None:
        par.iq_cmd = iq
    else:
        par.speed_loop, par.speed_cmd_rpm = 1, speed_rpm
    d = s.run(t_run)
    err = hm.angle_error_deg(d["th_est"], d["th"])
    tail = err[len(err) // 4:]
    rms, pk = float(np.sqrt(np.mean(tail ** 2))), float(np.max(np.abs(tail)))
    rpm = d["w"] / (2 * math.pi * s.pp) * 60.0
    print(f"{label:52s} angle error rms {rms:5.2f} deg, peak {pk:5.1f} deg, final speed {rpm[-1]:7.1f} rpm, {hm.STATE_NAMES[s.fw.state]}")
    assert s.fw.state == hm.RUN, hm.ERROR_TEXT[s.fw.error]
    assert pk < max_err_deg, f"{label}: peak angle error {pk:.1f} deg"


def main():
    check_detection()
    for mode, name in ((0, "square wave 10 kHz"), (1, "sine 3 kHz")):
        check_tracking(mode, f"{name}: standstill, iq = 0", 40.0)
        check_tracking(mode, f"{name}: blocked rotor, iq = 8 A", 40.0, iq=8.0, t_load=1.0, i_slew=2000.0)
        check_tracking(mode, f"{name}: free rotor, speed loop 200 rpm", 40.0, speed_rpm=200.0, t_run=1.0)
        check_tracking(mode, f"{name}: free rotor, iq = 1.2 A up to the speed limit", 40.0, iq=1.2, t_run=0.5)
    print("OK")


if __name__ == "__main__":
    sys.exit(main())
