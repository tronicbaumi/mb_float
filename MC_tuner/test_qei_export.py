"""Encoder (QEI) commutation in the generated firmware (fw_export + fw_template, MCF_QEI_BUILD):

  * an export with MCF_QEI_ENABLE = 1 writes the encoder settings into mcf_config_m1.h and MCF_QEI_BUILD 1 into mcf_app_config.h
  * the project builds (headless XC-DSC build) and is boot-loader compatible; the ELF has the test variables mcf.motor[0].qei.*
  * implausible settings, encoder + Hall / HFI and missing values are refused; without the encoder: MCF_QEI_BUILD 0

    python test_qei_export.py
"""
import glob
import logging
import math
import os
import shutil
import sys
import tempfile

import boot_compat
import fw_export as fe
import fw_source
import mplab_project

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


# a parameter set of an earlier export (generated/*.X), else plain motor values: the test needs no measurement
sets = sorted(glob.glob(os.path.join(ROOT, "generated", "*.X", "parameters.json")))
base = fe.load_parameter_set(sets[0])[0] if sets else dict(macros={"MCF_POLE_PAIRS": 7.0, "MCF_I_RATED": 8.0, "MCF_IQ_MAX": 8.0,
                                                                   "MCF_FAULT_I_PEAK": 20.0})
macros = {k: v for k, v in base["macros"].items() if not k.startswith(("MCF_HFI_", "MCF_HALL_", "MCF_QEI_", "MCF_POS_"))}
qei = {"MCF_QEI_ENABLE": 1.0, "MCF_QEI_CPR": 4000.0, "MCF_QEI_DIR": -1.0, "MCF_QEI_SWAP_AB": 0.0, "MCF_QEI_OFFSET": 0.0,
       "MCF_QEI_SPEED_CYCLES": 100.0, "MCF_QEI_SPEED_FILT": 0.4, "MCF_QEI_ALIGN_I": 2.0, "MCF_QEI_ALIGN_TIME": 0.3}
oc = macros.get("MCF_FAULT_I_PEAK", 20.0)

for name, bad, what in (("cpr out of range", {"MCF_QEI_CPR": 70000.0}, "4 ... 65535"),
                        ("direction not +-1", {"MCF_QEI_DIR": 0.0}, "+1 or -1"),
                        ("encoder + HFI", {"MCF_HFI_ENABLE": 1.0}, "exclude"),
                        ("encoder + Hall", {"MCF_HALL_ENABLE": 1.0}, "exclude"),
                        ("alignment current above the limit", {"MCF_QEI_ALIGN_I": 500.0}, "above the current limit")):
    try:
        fe.check_updates({**macros, **qei, **bad})
        check(f"refused: {name}", False)
    except ValueError as exc:
        check(f"refused: {name}", what in str(exc), str(exc)[:90])
try:
    fe.check_updates({**macros, "MCF_QEI_ENABLE": 1.0})
    check("refused: encoder without the settings", False)
except ValueError as exc:
    check("refused: encoder without the settings", "missing" in str(exc), str(exc)[:90])

tmp = tempfile.mkdtemp(prefix="qeiexp_")
pos = {"MCF_POS_ENABLE": 1.0, "MCF_POS_KP": 12.0, "MCF_POS_KI": 3.0, "MCF_POS_KD": 0.1, "MCF_POS_SPEED_MAX": 400.0}
r = fe.export_project(tmp, "qei_test", {**macros, **qei, **pos}, opt_level="2", oc_peak_a=oc, log=lambda m: None)
cfg = fw_source.FirmwareSource(os.path.join(r.project_dir, "mcf", "mcf_config_m1.h"))
check("settings in mcf_config_m1.h", cfg.value("MCF_QEI_ENABLE") == 1.0 and cfg.value("MCF_QEI_CPR") == 4000.0
      and cfg.value("MCF_QEI_DIR") == -1.0 and abs(cfg.value("MCF_QEI_ALIGN_I") - 2.0) < 1e-9)
check("position PID in mcf_config_m1.h", all(abs(cfg.value(k) - v) < 1e-6 for k, v in pos.items()))
app = open(os.path.join(r.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8").read()
check("MCF_QEI_BUILD 1, MCF_HALL_BUILD 0", "#define MCF_QEI_BUILD           1u" in app and "#define MCF_HALL_BUILD          0u" in app)
check("README describes the encoder operation", "Quadrature encoder" in open(os.path.join(r.project_dir, "README.md"), encoding="utf-8").read())
if mplab_project.find_compiler():
    good, out = fe.build_project(r.project_dir, log=lambda m: None)
    check("encoder project builds", good, "" if good else "\n".join(l for l in out.splitlines() if "error" in l.lower())[:600])
    warns = [l for l in out.splitlines() if "warning:" in l and "FIRT" not in l and "mcf_" in l]
    check("no compiler warnings in mcf/", not warns, " | ".join(warns[:3]))
    if good:
        err, notes = boot_compat.check_project(r.project_dir)
        check("boot loader compatible", not err, "; ".join(err))
        from pyx2cscope.parser.generic_parser import GenericParser
        logging.getLogger().setLevel(logging.ERROR)
        gp = GenericParser(r.hex_path[:-3] + "elf")
        names = ["enable", "cpr", "dir", "swapAB", "offset", "speedCycles", "speedFilt", "alignI", "simRpm", "realign", "state",
                 "error", "zeroOk", "active", "pos", "zero", "alignMove", "ratio", "theta", "omega", "rpm", "posDeg", "errEst",
                 "simTheta", "errSim"]
        missing = [n for n in names if gp.get_var_info(f"mcf.motor.qei.{n}[0]") is None]
        check("X2Cscope test variables mcf.motor[0].qei.*", not missing, ", ".join(missing))
        names = ["refDeg", "setZero", "enable", "kp", "ki", "kd", "speedMax", "active", "inPos", "actDeg", "errDeg", "pTerm", "iTerm",
                 "dTerm", "speedRef"]
        missing = [n for n in names if gp.get_var_info(f"mcf.motor.pos.{n}[0]") is None]
        check("X2Cscope variables mcf.motor[0].pos.* (angle command refDeg, PID)", not missing, ", ".join(missing))
    # Hall + encoder in one build (two motors, one each) compiles as well
    hall = {"MCF_HALL_ENABLE": 1.0, "MCF_HALL_INTERP": 1.0, "MCF_HALL_OFFSET": 0.0, "MCF_HALL_BIT_A": 4.0, "MCF_HALL_BIT_B": 5.0,
            "MCF_HALL_BIT_C": 6.0, "MCF_HALL_INVERT": 0.0}
    edge = [math.radians(a) for a in (-150.0, -90.0, -30.0, 30.0, 90.0, 150.0)]
    hall.update({f"MCF_HALL_SEQ{k}": float(v) for k, v in enumerate((5, 4, 6, 2, 3, 1))})
    hall.update({f"MCF_HALL_EDGE{k}": edge[k] for k in range(6)})
    r3 = fe.export_project(tmp, "qei_hall_test", {**macros, **qei}, opt_level="2", oc_peak_a=oc, log=lambda m: None,
                           more_motors=[dict(name="hall motor", macros={**macros, **hall}, rows=[])])
    good3, out3 = fe.build_project(r3.project_dir, log=lambda m: None)
    check("two motors (encoder + Hall) build", good3, "" if good3 else "\n".join(l for l in out3.splitlines() if "error" in l.lower())[:600])
else:
    print("XC-DSC not found: builds skipped")
shutil.rmtree(tmp, ignore_errors=True)
print("QEI EXPORT TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
