# Builds MC_tuner.exe (one file, no console) with PyInstaller and puts it next to the scripts (same as build_exe.py).
# The exe must stay in this folder: it finds ../mb_float.X (ELF, mcf_config.h) and its settings relative to itself.
#
#   powershell -ExecutionPolicy Bypass -File build_exe.ps1
#
# Needs: pip install -r requirements.txt pyinstaller   (requirements.txt includes pymdfu: boot loader tab)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tmp = Join-Path $env:TEMP "mc_tuner_pyinstaller"
$exclude = "matplotlib", "tkinter", "PyQt6", "PySide6", "PySide2", "IPython", "pandas", "pytest", "_pytest",
           "flask", "werkzeug", "pyx2cscope.gui", "setuptools", "PIL"
$exArgs = $exclude | ForEach-Object { "--exclude-module"; $_ }
Push-Location $here
try {
    python -m PyInstaller --noconfirm --clean --onefile --windowed --name MC_tuner `
        --workpath "$tmp\build" --distpath "$tmp\dist" --specpath "$tmp" `
        --hidden-import pyx2cscope.x2cscope --hidden-import pymdfu.mdfu --hidden-import pymdfu.transport.uart_transport `
        --hidden-import pymdfu.mac.serial_mac --hidden-import pymdfu.mac.exceptions --hidden-import mc_tuner_cli --add-data "$here\fw_template;fw_template" @exArgs MC_tuner.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }
    Copy-Item "$tmp\dist\MC_tuner.exe" (Join-Path $here "MC_tuner.exe") -Force
    Write-Host ("built: " + (Join-Path $here "MC_tuner.exe"))
} finally {
    Pop-Location
}
