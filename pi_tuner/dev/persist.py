"""write the target's values into mcf_config.h like the GUI's 'Update firmware source' (backup kept)"""
import sys, os
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pi_tuner_core import *
import fw_source
ELF = os.path.normpath(os.path.join(HERE, "..", "..", "mb_float.X", "dist", "default", "production", "mb_float.X.production.elf"))
be = HardwareBackend("COM22", ELF); be.connect()
t = MotorIdTuner(be, MotorParams(13.8, 8.0, 6000, 7), log=print)
g, gw, ep, cfg = t.read_gains(), t.read_speed_gains(), t.read_est_params(), t.read_motor_config()
be.disconnect()
pp = cfg["polePairs"]
u = fw_source.tuner_updates(kp_d=g["kp_d"], ki_d=g["ki_d"], kp_q=g["kp_q"], ki_q=g["ki_q"], kp_w=gw["kp_w"], ki_w=gw["ki_w"],
                            rs=ep["rs"], l0=ep["l0"], ld=110e-6, lq=160e-6, flux_e=ep["flux"], pole_pairs=pp,
                            k_esdq=ep["k_esdq"], k_vel=ep["k_vel"])
u.update(fw_source.motor_config_updates(cfg))
u["MCF_I_RATED"] = 8.0
src = fw_source.FirmwareSource()
ch = src.changed_only(src.plan(u))
print(src.diff(ch))
print("backup:", src.apply(ch, note="dev persistence test"))
