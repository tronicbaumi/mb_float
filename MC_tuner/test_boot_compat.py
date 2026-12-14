"""Boot loader compatibility of the application projects (boot_compat.check_project): mb_float.X, the projects in generated/,
and (--export) fresh exports.

    python test_boot_compat.py                    mb_float.X + generated/*.X
    python test_boot_compat.py --export           + three fresh exports (1 motor, 1 motor with HFI, 2 motors) built into a temp folder
    python test_boot_compat.py <project.X> ...    only these
"""
import glob
import os
import sys
import tempfile

import boot_compat
import boot_update

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
HARNESS = os.path.join(ROOT, "mb_float.X")


def fresh_exports(out_dir):
    """three exports like the GUI's export tab, built; returns the project folders"""
    import fw_export as fe
    sets = {os.path.basename(os.path.dirname(p)): fe.load_parameter_set(p)[0]
            for p in sorted(glob.glob(os.path.join(ROOT, "generated", "*.X", "parameters.json")))}
    plain = next(s for s in sets.values() if s["macros"].get("MCF_HFI_ENABLE", 0) < 0.5)
    hfi = next((s for s in sets.values() if s["macros"].get("MCF_HFI_ENABLE", 0) > 0.5), plain)
    projs = []
    for name, s, more in (("bc_one", plain, ()), ("bc_hfi", hfi, ()), ("bc_two", plain, (hfi,))):
        r = fe.export_project(out_dir, name, s["macros"], opt_level="2", overwrite=True, oc_peak_a=s["macros"].get("MCF_FAULT_I_PEAK", 22.0),
                              rows=s["rows"], motor1_name=s["name"], more_motors=list(more), log=lambda m: None)
        ok, out = fe.build_project(r.project_dir)
        if not ok:
            raise SystemExit(f"fresh export {name} does not build:\n" + "\n".join(l for l in out.splitlines() if "error" in l.lower())[-1500:])
        projs.append(r.project_dir)
    return projs


def main(argv):
    assert boot_compat.boot_key_address() == boot_compat.KEY_ADDRESS, \
        "MDFU_BOOT_ENTRY_KEY_ADDRESS of the boot loader changed: update boot_compat.KEY_ADDRESS"
    if not os.path.exists(boot_update.bootloader_hex()):
        raise SystemExit("build bootloader.X first")
    args = [a for a in argv if not a.startswith("--")]
    projs = [os.path.abspath(a) for a in args] or [HARNESS] + sorted(glob.glob(os.path.join(ROOT, "generated", "*.X")))
    if "--export" in argv:
        projs += fresh_exports(os.path.join(tempfile.gettempdir(), "mc_tuner_boot_compat"))
    bad = 0
    for p in projs:
        err, notes = boot_compat.check_project(p)
        print(f"{'OK  ' if not err else 'FAIL'} {os.path.basename(p)}" + (f"  ({'; '.join(notes)})" if notes else ""))
        for e in err:
            print(f"       - {e}")
        bad += bool(err)
    print(f"{len(projs) - bad} of {len(projs)} projects compatible with the boot loader")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
