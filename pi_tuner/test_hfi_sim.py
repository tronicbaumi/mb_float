"""HFI procedure of the tuner against the simulated target (no hardware): pulses, closed loop from standstill, torque step."""
import sys

import pi_tuner_core as core
from pi_tuner_core import HfiParams, HfiTuner, MotorParams, SimBackend, suggest_hfi


def run(mode, control="torque", iq=1.2, rpm=200.0, seed=1):
    be = SimBackend(seed=seed, r=0.2, ld=121e-6, lq=175e-6, J=5.7e-5)       # ACT57BLF02 as measured on the board
    m = MotorParams(rated_current=8.0)
    t = HfiTuner(be, m, log=lambda s: None)
    hp = HfiParams(ld=be.Ld, lq=be.Lq, mode=mode, control=control, iq=iq, speed_rpm=rpm, t_hold=0.12, t_run=0.15)
    for k, v in suggest_hfi(m, be.Ld, be.Lq, mode, hp.fh).items():
        setattr(hp, k, v)
    r = t.run_hfi(hp)
    print(f"mode {mode} {control}: locked={r.locked} start {r.theta_det_deg:.1f} deg, aniso {r.aniso:.3f}/{r.aniso_exp:.3f}, "
          f"pol {r.pol_metric:+.3f}, true error {r.true_err_rms_deg:.2f} rms / {r.true_err_max_deg:.1f} max deg, iq {r.iq_end:.2f} A, {r.rpm_end:.0f} rpm")
    assert r.locked and r.true_err_max_deg < 30.0
    assert be.v[core.FW.OP_MODE] == core.OM_NORMAL                    # safe state restored
    return r


def main():
    assert core.hfi_usable(102e-6, 132.5e-6) and not core.hfi_usable(100e-6, 105e-6)
    for seed in (1, 2, 3):
        run(0, seed=seed)
        run(1, seed=seed)
    run(0, "speed", rpm=200.0)
    print("OK")


if __name__ == "__main__":
    sys.exit(main())
