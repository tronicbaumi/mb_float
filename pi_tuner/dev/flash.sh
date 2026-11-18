#!/bin/sh
# build + program mb_float.X with MPLAB X make and ipecmd (PKoB4)
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
MPLAB="/c/Program Files/Microchip/MPLABX/v6.35"
export PATH="$MPLAB/gnuBins/GnuWin32/bin:$PATH"
cd "$ROOT/mb_float.X"
make -f nbproject/Makefile-default.mk CONF=default build 2>&1 | grep -iE " error|warning:" || true
HEX="$ROOT/mb_float.X/dist/default/production/mb_float.X.production.hex"
cd "$ROOT/pi_tuner/dev"
"$MPLAB/mplab_platform/mplab_ipe/ipecmd.exe" -P33AK128MC106 -TPPKOB4 -F"$(cygpath -w "$HEX")" -M -OL -OWDdsPIC33AK-MC_DFP,1.6.272,Microchip -OWT2.0.1881 2>&1 | grep -vE "^\s*$" | tail -6
