"""Builds MC_tuner.exe (one file, no console window) with PyInstaller and puts it next to the scripts - the same as
build_exe.ps1, for shells without PowerShell.  The exe must stay in this folder: it finds ../mb_float.X (ELF, mcf_config.h)
and its settings relative to itself.

    python build_exe.py

Needs: pip install -r requirements.txt pyinstaller   (requirements.txt includes pymdfu: boot loader tab)
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXCLUDE = ["matplotlib", "tkinter", "PyQt6", "PySide6", "PySide2", "IPython", "pandas", "pytest", "_pytest", "flask", "werkzeug",
           "pyx2cscope.gui", "setuptools", "PIL"]
HIDDEN = ["pyx2cscope.x2cscope", "pymdfu.mdfu", "pymdfu.transport.uart_transport", "pymdfu.mac.serial_mac", "pymdfu.mac.exceptions",
          "mc_tuner_cli"]


def main() -> int:
    tmp = os.path.join(tempfile.gettempdir(), "mc_tuner_pyinstaller")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed", "--name", "MC_tuner",
           "--workpath", os.path.join(tmp, "build"), "--distpath", os.path.join(tmp, "dist"), "--specpath", tmp,
           "--add-data", os.path.join(HERE, "fw_template") + os.pathsep + "fw_template"]
    for h in HIDDEN:
        cmd += ["--hidden-import", h]
    for e in EXCLUDE:
        cmd += ["--exclude-module", e]
    cmd.append(os.path.join(HERE, "MC_tuner.py"))
    r = subprocess.run(cmd, cwd=HERE)
    if r.returncode != 0:
        print(f"PyInstaller failed ({r.returncode})")
        return r.returncode
    dst = os.path.join(HERE, "MC_tuner.exe")
    shutil.copy2(os.path.join(tmp, "dist", "MC_tuner.exe"), dst)
    print(f"built: {dst}  ({os.path.getsize(dst) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
