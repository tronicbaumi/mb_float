"""Hall-sensor commutation in the generated firmware (fw_export + fw_template, MCF_HALL_BUILD):

  * an export with MCF_HALL_ENABLE = 1 writes the sector table into mcf_config_m1.h and MCF_HALL_BUILD 1 into mcf_app_config.h
  * the project builds (headless XC-DSC build) and is boot-loader compatible; the ELF has the test variables mcf.motor[0].hall.*
  * implausible tables, Hall + HFI and missing values are refused; without Hall the firmware has no Hall code (MCF_HALL_BUILD 0)

    python test_hall_export.py
"""
import glob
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
macros = {k: v for k, v in base["macros"].items() if not k.startswith(("MCF_HFI_", "MCF_HALL_"))}
seq = [5, 4, 6, 2, 3, 1]
edge = [math.radians(a) for a in (-150.0, -92.0, -31.0, 29.0, 88.0, 151.0)]
hall = {"MCF_HALL_ENABLE": 1.0, "MCF_HALL_INTERP": 1.0, "MCF_HALL_OFFSET": 0.0, "MCF_HALL_BIT_A": 4.0, "MCF_HALL_BIT_B": 5.0,
        "MCF_HALL_BIT_C": 6.0, "MCF_HALL_INVERT": 0.0}
hall.update({f"MCF_HALL_SEQ{k}": float(seq[k]) for k in range(6)})
hall.update({f"MCF_HALL_EDGE{k}": edge[k] for k in range(6)})
oc = macros.get("MCF_FAULT_I_PEAK", 20.0)

# ---- refused
for name, bad, what in (("table not a permutation", {"MCF_HALL_SEQ5": 5.0}, "permutation"),
                        ("sector too narrow", {"MCF_HALL_EDGE1": edge[0] + 0.1}, "wide"),
                        ("Hall + HFI", {"MCF_HFI_ENABLE": 1.0}, "exclude"),
                        ("same bit twice", {"MCF_HALL_BIT_B": 4.0}, "different")):
    try:
        fe.check_updates({**macros, **hall, **bad})
        check(f"refused: {name}", False)
    except ValueError as exc:
        check(f"refused: {name}", what in str(exc), str(exc)[:90])
try:
    fe.check_updates(dict(macros, MCF_HALL_ENABLE=1.0))
    check("refused: Hall without the table", False)
except ValueError as exc:
    check("refused: Hall without the table", "missing" in str(exc), str(exc)[:90])

# ---- export + build
tmp = tempfile.mkdtemp(prefix="hallexp_")
r = fe.export_project(tmp, "hall_test", dict(macros, **hall), opt_level="2", oc_peak_a=oc, log=lambda m: None)
cfg = fw_source.FirmwareSource(os.path.join(r.project_dir, "mcf", "mcf_config_m1.h"))
check("table in mcf_config_m1.h", all(abs(cfg.value(f"MCF_HALL_SEQ{k}") - seq[k]) < 1e-9 and abs(cfg.value(f"MCF_HALL_EDGE{k}") - edge[k]) < 1e-5
                                          for k in range(6)) and cfg.value("MCF_HALL_ENABLE") == 1.0 and cfg.value("MCF_HALL_BIT_A") == 4.0)
app = open(os.path.join(r.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8").read()
check("MCF_HALL_BUILD 1", "#define MCF_HALL_BUILD          1u" in app)
check("README describes the Hall operation", "closed loop" in open(os.path.join(r.project_dir, "README.md"), encoding="utf-8").read())
if mplab_project.find_compiler():
    good, out = fe.build_project(r.project_dir, log=lambda m: None)
    check("Hall project builds", good, "" if good else "\n".join(l for l in out.splitlines() if "error" in l.lower())[:600])
    warns = [l for l in out.splitlines() if "warning:" in l and "FIRT" not in l and "mcf_" in l]
    check("no compiler warnings in mcf/", not warns, " | ".join(warns[:3]))
    if good:
        err, notes = boot_compat.check_project(r.project_dir)
        check("boot loader compatible", not err, "; ".join(err))
        import logging
        from pyx2cscope.parser.generic_parser import GenericParser
        logging.getLogger().setLevel(logging.ERROR)
        gp = GenericParser(r.hex_path[:-3] + "elf")
        names = ["a", "b", "c", "code", "sector", "valid", "active", "error", "port", "edges", "seqErrors", "thetaStep", "theta",
                 "omega", "rpm", "period", "errEst", "simRpm", "simTheta", "errSim", "seq0", "edge5", "offset", "interp", "enable"]
        missing = [n for n in names if gp.get_var_info(f"mcf.motor.hall.{n}[0]") is None and gp.get_var_info(f"mcf.motor[0].hall.{n}") is None]
        check("X2Cscope test variables mcf.motor[0].hall.*", not missing, ", ".join(missing))
    # sensorless export of the same motor: no Hall code
    r2 = fe.export_project(tmp, "nohall_test", macros, opt_level="2", oc_peak_a=oc, log=lambda m: None)
    app2 = open(os.path.join(r2.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8").read()
    good2, out2 = fe.build_project(r2.project_dir, log=lambda m: None)
    check("sensorless export: MCF_HALL_BUILD 0 and builds", "#define MCF_HALL_BUILD          0u" in app2 and good2)
else:
    print("XC-DSC not found: builds skipped")
shutil.rmtree(tmp, ignore_errors=True)
print("HALL EXPORT TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
