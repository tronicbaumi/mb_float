#!/bin/sh
# build mb_float.X with MPLAB X make and program it behind the boot loader (bootloader.X) with ipecmd (PKoB4):
# one hex = boot loader + application image (the application hex alone would replace the boot loader's reset vector).
# Use "sh flash.sh mdfu" to update over the UART instead (the running firmware is asked to enter the boot loader).
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
MPLAB="/c/Program Files/Microchip/MPLABX/v6.35"
export PATH="$MPLAB/gnuBins/GnuWin32/bin:$PATH"
PY=${PYTHON:-/c/Users/Chris/AppData/Local/Python/pythoncore-3.14-64/python.exe}
cd "$ROOT/mb_float.X"
make -f nbproject/Makefile-default.mk CONF=default build 2>&1 | grep -iE " error|warning:" || true
APP="$ROOT/mb_float.X/dist/default/production/mb_float.X.production"
cd "$ROOT/pi_tuner"
if [ "$1" = "mdfu" ]; then
    "$PY" boot_update.py update "$(cygpath -w "$APP.hex")" --port COM3 --elf "$(cygpath -w "$APP.elf")"
else
    "$PY" boot_update.py program "$(cygpath -w "$APP.hex")" 2>&1 | grep -vE "^\s*$" | tail -6
fi
