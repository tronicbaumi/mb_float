"""Power measurement in the generated firmware (fw_export + fw_template, mcf.motor[k].pwr):

  * the exported project builds (headless XC-DSC build) without warnings in mcf/ and is boot-loader compatible
  * the ELF has the X2Cscope variables mcf.motor[0].pwr.* (+ meas.pElec)
  * the generated README documents the power variables

    python test_power_export.py
"""
import glob
import os
import shutil
import sys
import tempfile

import boot_compat
import fw_export as fe
import mplab_project

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


sets = sorted(glob.glob(os.path.join(ROOT, "generated", "*.X", "parameters.json")))
base = fe.load_parameter_set(sets[0])[0] if sets else dict(macros={"MCF_POLE_PAIRS": 7.0, "MCF_I_RATED": 8.0, "MCF_IQ_MAX": 8.0,
                                                                   "MCF_FAULT_I_PEAK": 20.0})
macros = {k: v for k, v in base["macros"].items() if not k.startswith(("MCF_HALL_", "MCF_QEI_"))}
oc = macros.get("MCF_FAULT_I_PEAK", 20.0)

tmp = tempfile.mkdtemp(prefix="pwrexp_")
r = fe.export_project(tmp, "power_test", macros, opt_level="2", oc_peak_a=oc, log=lambda m: None)
readme = open(os.path.join(r.project_dir, "README.md"), encoding="utf-8").read()
check("README documents the power variables", "## Power measurement" in readme and "pwr.energyWh" in readme)
if not mplab_project.find_compiler():
    print("XC-DSC not found: builds skipped")
else:
    good, out = fe.build_project(r.project_dir, log=lambda m: None)
    check("project builds", good, "" if good else "\n".join(l for l in out.splitlines() if "error" in l.lower())[:600])
    warns = [l for l in out.splitlines() if "warning:" in l and "FIRT" not in l and "mcf_" in l]
    check("no compiler warnings in mcf/", not warns, " | ".join(warns[:3]))
    if good:
        err, _ = boot_compat.check_project(r.project_dir)
        check("boot loader compatible", not err, "; ".join(err))
        import logging
        from pyx2cscope.parser.generic_parser import GenericParser
        logging.getLogger().setLevel(logging.ERROR)
        elf = r.hex_path[:-3] + "elf"
        gp = GenericParser(elf)

        def has(path):
            return gp.get_var_info(f"mcf.motor[0].{path}") is not None or gp.get_var_info(f"mcf.motor.{path}[0]") is not None

        names = ["pwr.tau", "pwr.pElec", "pwr.pCu", "pwr.torque", "pwr.pMech", "pwr.eff", "pwr.energyWh", "pwr.resetEnergy",
                 "meas.pElec"]
        missing = [n for n in names if not has(n)]
        check("X2Cscope variables mcf.motor[0].pwr.*", not missing, ", ".join(missing))

shutil.rmtree(tmp, ignore_errors=True)
print("POWER EXPORT TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
