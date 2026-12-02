#!/bin/sh
# postBuild.sh <compilerDir> <projectDir> <imageDir> <imageName> <isDebug>
# MDFU update image for the boot loader (bootloader.X), see postBuild.bat
compilerDir="$1"; projectDir="$2"; imageDir="$3"; imageName="$4"; isDebug="$5"
case "$imageName" in *.elf) imageName="${imageName%.elf}.hex" ;; esac      # MPLAB VS Code passes <name>.elf
binName="$(echo "$imageName" | sed 's/.\{3\}$//')bin"
if [ "$isDebug" = "true" ]; then
    echo "NOTE: debug build - no MDFU image created, build in production mode."
    exit 0
fi
OBJ_CPY="$compilerDir/xc-dsc-objcopy"
[ -e "$OBJ_CPY" ] || [ -e "$OBJ_CPY.exe" ] || OBJ_CPY="$compilerDir/xc16-objcopy"
HEXMATE=hexmate
if ! command -v hexmate >/dev/null 2>&1; then
    for h in "$HOME"/.mplab/app-finder/apps/hexmate/v*/dist/*/bin/hexmate; do [ -x "$h" ] && HEXMATE="$h"; done
fi
IMG="$projectDir/$imageDir/$imageName"
"$HEXMATE" r0-FFFFFFFF,"$IMG" -O"$IMG" -FILL=w1:0x00@0x806000:0x81FFFF +-CK=806080-81FFFF@806018w-4g5p814141AB || exit 1
"$HEXMATE" r0-FFFFFFFF,"$IMG" -O"$IMG" -FILL=w1:0x00@0x806000:0x81FFFF +-CK=806004-80607F@806000w-4g5p814141AB || exit 1
"$HEXMATE" r806000-81FFFFs-806000,"$IMG" -O"$projectDir/$imageDir/bin.hex" || exit 1
"$OBJ_CPY" -I ihex -O binary "$projectDir/$imageDir/bin.hex" "$projectDir/$imageDir/$binName" || exit 1
