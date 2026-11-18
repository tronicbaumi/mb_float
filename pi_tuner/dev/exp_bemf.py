"""experiment: I-f drag with forced commutation, then zero current -> voltage = back-EMF"""
import sys, os, time, math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import numpy as np
from pi_tuner_core import *
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
lim = SafetyLimits(); lim.write[FW.OVR_OMEGA] = (-4000, 4000)
be = HardwareBackend("COM22", ELF, limits=lim); be.connect()
t = Tuner(be, MotorParams(rated_voltage=13.8, rated_current=8, rated_speed_rpm=6000, pole_pairs=7), lim, log=print)
VA, VB, IA, IB = "mcf.ctl.vabApplied.alpha", "mcf.ctl.vabApplied.beta", FW.IAB_A, FW.IAB_B
targets = [float(x) for x in sys.argv[1:]] or [800.0, 1600.0]
idrag = 2.0
try:
    t._enter_test("d", dict(bias_a=idrag))
    w = 0.0
    for wt in targets:
        while w < wt:
            w = min(wt, w + 15.0)           # ~ 15 rad/s per 30 ms = 500 rad/s^2
            be.write(FW.OVR_OMEGA, w); time.sleep(0.03); t._watch()
        time.sleep(0.5); t._watch()
        print(f"at {w:.0f} rad/s el: id {be.read(FW.I_D):.2f} iq {be.read(FW.I_Q):.2f} vd {be.read(FW.V_D):.3f} vq {be.read(FW.V_Q):.3f}")
        def cb(): be.write(FW.IREF_D, 0.0)
        cap = be.capture([VA, VB, IA, IB], FW.IREF_D, 1.0, False, 2, 20, 3.0, start_cb=cb)
        be.write(FW.IREF_D, idrag)
        d = cap.data; k0 = 20 + 10
        a, b = d[VA][k0:], d[VB][k0:]
        dg = analyze_estimator(cap.dt, a, b, np.zeros(len(a)), np.full(len(a), w), 7, d[IA][k0:], d[IB][k0:])
        print(f"   coast: true w {dg.omega_true:.0f} rad/s el, |v| {dg.emf_amp:.3f} V -> flux {dg.flux_suggest*1e3:.4f} mV*s, fit noise {dg.emf_noise_pct:.1f} %, "
              f"|i| rms {np.sqrt(np.mean(d[IA][k0:]**2 + d[IB][k0:]**2)):.3f} A")
        np.savez(os.path.join(HERE, "logs", f"bemf_{int(wt)}.npz"), t=cap.t, **{k.replace('.', '_'): v for k, v in d.items()})
        time.sleep(0.4); t._watch()
    while w > 0:
        w = max(0.0, w - 15.0); be.write(FW.OVR_OMEGA, w); time.sleep(0.03)
    time.sleep(0.3)
except Exception as exc:
    import traceback; traceback.print_exc()
finally:
    t.cancel = False; t.safe_state()
    print("final", State.name(int(be.read(FW.STATE))), int(be.read("mcf.sys.faultsLast")))
    be.disconnect()
