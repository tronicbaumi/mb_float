#!/bin/sh
# build mb_float.X (MPLAB VS Code project, headless build with XC-DSC: MC_tuner/mplab_project.py) and program it behind the
# boot loader (bootloader.X) with ipecmd (PKoB4): one hex = boot loader + application image (the application hex alone would
# replace the boot loader's reset vector).
# Use "sh flash.sh mdfu" to update over the UART instead (the running firmware is asked to enter the boot loader).
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PY=${PYTHON:-python}
cd "$ROOT/MC_tuner"
"$PY" mplab_project.py ../mb_float.X | grep -iE " error|warning:|BUILD" || true
APP="$ROOT/mb_float.X/out/mb_float/mb_float"
if [ "$1" = "mdfu" ]; then
    "$PY" boot_update.py update "$(cygpath -w "$APP.hex")" --port COM3 --elf "$(cygpath -w "$APP.elf")"
else
    "$PY" boot_update.py program "$(cygpath -w "$APP.hex")" 2>&1 | grep -vE "^\s*$" | tail -6
fi
