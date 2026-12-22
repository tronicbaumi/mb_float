"""
build_installer.py -- builds installer/output/MC_Tuner_Setup.exe (self-extracting setup made with Windows' IExpress).

  cd MC_tuner/webgui && npm run installer [-- --no-firmware] [-- --version 1.1]    (program + setup, the usual way)
  python installer/build_installer.py [--app webgui/build/app] [--no-firmware] [--version 1.1]   (program already built)

The program (Electron + the Python engine frozen with PyInstaller) is made by webgui/scripts/dist.mjs (npm run dist ->
webgui/build/app/).  What goes into the installation (the repository's folder layout, so the program finds the MC_tuner
folder above itself and ../mb_float.X, ../bootloader.X, ../hardware, ../motors):

  <install dir>\\MC_tuner\\app\\MC_tuner.exe     the program (no Node.js or Python needed)
  <install dir>\\MC_tuner\\fw_template\\          template of the generated firmware projects (tab Firmware export)
  <install dir>\\MC_tuner\\README.md, docs\\, webgui\\README.md   user guide, algorithm documentation with figures
  <install dir>\\mb_float.X\\                    harness firmware project + the built hex / ELF / update image (.bin)
  <install dir>\\bootloader.X\\                  MDFU boot loader project + the built hex (menu Options > First installation)
  <install dir>\\motors\\, hardware\\            motor files, board files + device-specific firmware files
  <install dir>\\README.md

Only files tracked by git are copied (no build outputs, settings or logs of the developer).  The installer installs per
user (no administrator rights): the tool writes settings, logs, reports and generated projects next to itself.  Start menu
+ desktop shortcuts, an entry in "Apps & features" and an uninstaller are created by install.ps1.
`MC_Tuner_Setup.exe /Q` installs silently into %LOCALAPPDATA%\\Programs\\MC_tuner.

The firmware is built from the clean source (headless build with XC-DSC: mplab_project.py) unless --no-firmware is given;
without XC-DSC (or with --no-firmware) the images of the repository's own builds are taken when there are any.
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
MCT = os.path.normpath(os.path.join(HERE, ".."))
ROOT = os.path.normpath(os.path.join(MCT, ".."))
sys.path.insert(0, MCT)
import mplab_project  # noqa: E402

OUT = os.path.join(HERE, "output")
DEFAULT_APP = os.path.join(MCT, "webgui", "build", "app")
# repository content of the installation (git-tracked files only)
CONTENT = ["README.md", "MC_tuner/README.md", "MC_tuner/webgui/README.md", "MC_tuner/docs/ALGORITHMS.md", "MC_tuner/docs/img", "MC_tuner/fw_template",
           "mb_float.X", "bootloader.X", "motors", "hardware"]
FIRMWARE = (("mb_float.X", (".hex", ".elf", ".bin")), ("bootloader.X", (".hex", ".elf")))


def tracked_files() -> list:
    r = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--", *CONTENT], capture_output=True, text=True, check=True)
    files = [f for f in r.stdout.split("\0") if f]
    return [f for f in files if os.path.isfile(os.path.join(ROOT, f))]          # deleted in the working copy: skipped


def build_firmware(stage_proj: str) -> bool:
    if not mplab_project.find_compiler():
        print(f"  {os.path.basename(stage_proj)}: XC-DSC not found")
        return False
    ok, out = mplab_project.build(stage_proj, log=lambda *a: None, clean=True)
    print(f"  {os.path.basename(stage_proj)}: build", "OK" if ok else "FAILED")
    if not ok:
        print("\n".join(out.splitlines()[-15:]))
    return ok


def firmware(stage: str, build: bool) -> None:
    for proj, keep_ext in FIRMWARE:
        stage_proj = os.path.join(stage, proj)
        for junk in mplab_project.GENERATED_DIRS + mplab_project.LEGACY_DIRS:       # tracked outputs (bootloader.X/out)
            shutil.rmtree(os.path.join(stage_proj, junk), ignore_errors=True)
        keep = mplab_project.output_dir(stage_proj)
        if build and build_firmware(stage_proj):
            for name in os.listdir(keep):
                if not name.endswith(keep_ext):
                    p = os.path.join(keep, name)
                    shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        else:                                                               # the repository's own build, if there is one
            src = mplab_project.output_dir(os.path.join(ROOT, proj))
            imgs = [n for n in os.listdir(src) if n.endswith(keep_ext)] if os.path.isdir(src) else []
            os.makedirs(keep, exist_ok=True)
            for n in imgs:
                shutil.copy2(os.path.join(src, n), os.path.join(keep, n))
            print(f"  {proj}: " + (f"images of the repository build ({', '.join(imgs)})" if imgs else
                                   "WARNING no firmware image (the installation must build it with XC-DSC)"))
        shutil.rmtree(os.path.join(stage_proj, "_build"), ignore_errors=True)


def iexpress(work: str, files: list, target: str, version: str) -> bool:
    launch = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File install.ps1"
    sed = ["[Version]", "Class=IEXPRESS", "SEDVersion=3", "[Options]", "PackagePurpose=InstallApp", "ShowInstallProgramWindow=0",
           "HideExtractAnimation=0", "UseLongFileName=1", "InsideCompressed=0", "CAB_FixedSize=0", "CAB_ResvCodeSigning=0",
           "RebootMode=N", "InstallPrompt=%InstallPrompt%", "DisplayLicense=%DisplayLicense%", "FinishMessage=%FinishMessage%",
           "TargetName=%TargetName%", "FriendlyName=%FriendlyName%", "AppLaunched=%AppLaunched%", "PostInstallCmd=<None>",
           "AdminQuietInstCmd=%AdminQuietInstCmd%", "UserQuietInstCmd=%UserQuietInstCmd%", "SourceFiles=SourceFiles", "[Strings]",
           "InstallPrompt=", "DisplayLicense=", "FinishMessage=", f"TargetName={target}",
           f"FriendlyName=MC Tuner {version} setup", f"AppLaunched={launch}", "AdminQuietInstCmd=" + launch + " -Silent",
           "UserQuietInstCmd=" + launch + " -Silent"]
    sed += [f'FILE{i}="{f}"' for i, f in enumerate(files)]
    sed += ["[SourceFiles]", f"SourceFiles0={work}\\", "[SourceFiles0]"] + [f"%FILE{i}%=" for i in range(len(files))]
    sed_path = os.path.join(work, "MC_tuner.sed")
    with open(sed_path, "w", encoding="ascii", newline="\r\n") as fh:
        fh.write("\r\n".join(sed) + "\r\n")
    r = subprocess.run(["iexpress", "/N", "/Q", sed_path], capture_output=True, text=True, timeout=3600)
    if not os.path.exists(target):
        print("IExpress failed:", r.stdout, r.stderr)
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default=DEFAULT_APP, help="the packaged program (npm run dist: webgui/build/app)")
    ap.add_argument("--no-firmware", action="store_true", help="do not build the firmware (take the repository's images)")
    ap.add_argument("--version", default=dt.date.today().strftime("%Y.%m.%d"))
    args = ap.parse_args()

    app = os.path.abspath(args.app)
    if not os.path.exists(os.path.join(app, "MC_tuner.exe")):
        print(f"{app}\\MC_tuner.exe not found: build the program first (cd webgui && npm run dist), "
              "or use npm run installer")
        return 2
    os.makedirs(OUT, exist_ok=True)
    work = tempfile.mkdtemp(prefix="mc_tuner_setup_")
    try:
        stage = os.path.join(work, "stage")
        print("staging the repository files ...")
        for f in tracked_files():
            dst = os.path.join(stage, f)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, f), dst)
        print("firmware ...")
        firmware(stage, build=not args.no_firmware)
        shutil.copytree(app, os.path.join(stage, "MC_tuner", "app"))

        print("payload.zip ...")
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

        target = os.path.join(OUT, "MC_Tuner_Setup.exe")
        if os.path.exists(target):
            os.remove(target)
        print("packaging with IExpress (the payload is large, this takes a few minutes) ...")
        if not iexpress(work, ["payload.zip", "install.ps1", "uninstall.ps1", "VERSION"], target, args.version):
            return 1
        print(f"built: {target}  ({os.path.getsize(target) / 1e6:.1f} MB), version {args.version}")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
