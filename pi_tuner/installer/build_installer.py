"""
build_installer.py -- builds installer/output/PI_Tuner_Setup.exe (self-extracting setup made with Windows' IExpress).

  python installer/build_installer.py [--no-firmware] [--version 1.1]

What goes into the installation (same folder layout as the repository, so the tool finds ../mb_float.X and ../motors):

  <install dir>\\pi_tuner\\pi_tuner_gui.exe      the GUI (build it first: pi_tuner\\build_exe.ps1)
  <install dir>\\pi_tuner\\README.md, docs\\      user guide, algorithm documentation with figures
  <install dir>\\mb_float.X\\                    harness firmware project (necessary code only) + the built hex / ELF / update image (.bin)
  <install dir>\\bootloader.X\\                  MDFU boot loader project + the built hex (GUI tab 'Boot loader')
  <install dir>\\motors\\                        motorBench motor files
  <install dir>\\hardware\\                      board files (motorBench custom board YAML) + device-specific firmware files
  <install dir>\\README.md

The installer installs per user (no administrator rights): the tool writes settings, logs, reports and generated projects next to
itself.  Start menu + desktop shortcuts, an entry in "Apps & features" and an uninstaller are created by install.ps1.
`PI_Tuner_Setup.exe /Q` installs silently into %LOCALAPPDATA%\\Programs\\PI Tuner.

The firmware is built from the clean source (MPLAB VS Code projects, headless build with XC-DSC: mplab_project.py) unless
--no-firmware is given.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PI = os.path.normpath(os.path.join(HERE, ".."))
ROOT = os.path.normpath(os.path.join(PI, ".."))
sys.path.insert(0, PI)
OUT = os.path.join(HERE, "output")


def build_firmware(stage_proj: str) -> bool:
    import mplab_project
    if not mplab_project.find_compiler():
        print("XC-DSC not found: the installation gets no prebuilt hex / ELF")
        return False
    ok, out = mplab_project.build(stage_proj, log=lambda *a: None, clean=True)
    print("firmware build:", "OK" if ok else "FAILED")
    if not ok:
        print("\n".join(out.splitlines()[-15:]))
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-firmware", action="store_true")
    ap.add_argument("--version", default=dt.date.today().strftime("%Y.%m.%d"))
    args = ap.parse_args()

    exe = os.path.join(PI, "pi_tuner_gui.exe")
    if not os.path.exists(exe):
        print("pi_tuner_gui.exe not found: run pi_tuner\\build_exe.ps1 first")
        return 2
    os.makedirs(OUT, exist_ok=True)
    work = tempfile.mkdtemp(prefix="pituner_setup_")
    stage = os.path.join(work, "stage")
    os.makedirs(os.path.join(stage, "pi_tuner", "docs"))
    shutil.copy2(exe, os.path.join(stage, "pi_tuner", "pi_tuner_gui.exe"))
    for f in ("README.md",):
        shutil.copy2(os.path.join(PI, f), os.path.join(stage, "pi_tuner", f))
    shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(stage, "README.md"))
    shutil.copytree(os.path.join(PI, "docs", "img"), os.path.join(stage, "pi_tuner", "docs", "img"))
    shutil.copy2(os.path.join(PI, "docs", "ALGORITHMS.md"), os.path.join(stage, "pi_tuner", "docs", "ALGORITHMS.md"))
    shutil.copytree(os.path.join(ROOT, "motors"), os.path.join(stage, "motors"))
    shutil.copytree(os.path.join(ROOT, "hardware"), os.path.join(stage, "hardware"))       # board files + device builds (Hardware tab)
    proj = os.path.join(stage, "mb_float.X")
    shutil.copytree(os.path.join(ROOT, "mb_float.X"), proj)
    bproj = os.path.join(stage, "bootloader.X")
    shutil.copytree(os.path.join(ROOT, "bootloader.X"), bproj)
    import mplab_project
    for stage_proj, keep_ext in ((proj, (".hex", ".elf", ".bin")), (bproj, (".hex", ".elf"))):
        for junk in ("_build", "out", "cmake") + mplab_project.LEGACY_DIRS:     # outputs of the developer's builds
            shutil.rmtree(os.path.join(stage_proj, junk), ignore_errors=True)
        if not args.no_firmware:
            if build_firmware(stage_proj):
                keep = mplab_project.output_dir(stage_proj)
                for name in os.listdir(keep):
                    if not name.endswith(keep_ext):
                        p = os.path.join(keep, name)
                        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        shutil.rmtree(os.path.join(stage_proj, "_build"), ignore_errors=True)
    payload = os.path.join(work, "payload.zip")
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for d, _, files in os.walk(stage):
            for f in files:
                full = os.path.join(d, f)
                z.write(full, os.path.relpath(full, stage))
    for f in ("install.ps1", "uninstall.ps1"):
        shutil.copy2(os.path.join(HERE, f), os.path.join(work, f))
    with open(os.path.join(work, "VERSION"), "w") as fh:
        fh.write(args.version + "\n")

    target = os.path.join(OUT, "PI_Tuner_Setup.exe")
    if os.path.exists(target):
        os.remove(target)
    files = ["payload.zip", "install.ps1", "uninstall.ps1", "VERSION"]
    launch = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File install.ps1"
    sed = ["[Version]", "Class=IEXPRESS", "SEDVersion=3", "[Options]", "PackagePurpose=InstallApp", "ShowInstallProgramWindow=0",
           "HideExtractAnimation=0", "UseLongFileName=1", "InsideCompressed=0", "CAB_FixedSize=0", "CAB_ResvCodeSigning=0",
           "RebootMode=N", "InstallPrompt=%InstallPrompt%", "DisplayLicense=%DisplayLicense%", "FinishMessage=%FinishMessage%",
           "TargetName=%TargetName%", "FriendlyName=%FriendlyName%", "AppLaunched=%AppLaunched%", "PostInstallCmd=<None>",
           "AdminQuietInstCmd=%AdminQuietInstCmd%", "UserQuietInstCmd=%UserQuietInstCmd%", "SourceFiles=SourceFiles", "[Strings]",
           "InstallPrompt=", "DisplayLicense=", "FinishMessage=", f"TargetName={target}",
           f"FriendlyName=PI Tuner {args.version} setup", f"AppLaunched={launch}", "AdminQuietInstCmd=" + launch + " -Silent",
           "UserQuietInstCmd=" + launch + " -Silent"]
    sed += [f'FILE{i}="{f}"' for i, f in enumerate(files)]
    sed += ["[SourceFiles]", f"SourceFiles0={work}\\", "[SourceFiles0]"] + [f"%FILE{i}%=" for i in range(len(files))]
    sed_path = os.path.join(work, "pi_tuner.sed")
    with open(sed_path, "w", encoding="ascii", newline="\r\n") as fh:
        fh.write("\r\n".join(sed) + "\r\n")
    print("packaging with IExpress (the payload is large, this takes a minute) ...")
    r = subprocess.run(["iexpress", "/N", "/Q", sed_path], capture_output=True, text=True, timeout=1800)
    if not os.path.exists(target):
        print("IExpress failed:", r.stdout, r.stderr)
        return 1
    print(f"built: {target}  ({os.path.getsize(target) / 1e6:.1f} MB), version {args.version}")
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
