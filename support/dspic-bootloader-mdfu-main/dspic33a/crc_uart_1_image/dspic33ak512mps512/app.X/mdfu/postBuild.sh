#!/usr/bin/env sh
# Copyright (c) [2026] Microchip Technology Inc.
#
#     All rights reserved.
#
#     You are permitted to use the accompanying software and its derivatives
#     with Microchip products. See the Microchip license agreement accompanying
#     this software, if any, for additional info regarding your rights and
#     obligations.
#
#     MICROCHIP SOFTWARE AND DOCUMENTATION ARE PROVIDED "AS IS" WITHOUT
#     WARRANTY OF ANY KIND, EITHER EXPRESS OR IMPLIED, INCLUDING WITHOUT
#     LIMITATION, ANY WARRANTY OF MERCHANTABILITY, TITLE, NON-INFRINGEMENT
#     AND FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT WILL MICROCHIP OR ITS
#     LICENSORS BE LIABLE OR OBLIGATED UNDER CONTRACT, NEGLIGENCE, STRICT
#     LIABILITY, CONTRIBUTION, BREACH OF WARRANTY, OR OTHER LEGAL EQUITABLE
#     THEORY FOR ANY DIRECT OR INDIRECT DAMAGES OR EXPENSES INCLUDING BUT NOT
#     LIMITED TO ANY INCIDENTAL, SPECIAL, INDIRECT OR CONSEQUENTIAL DAMAGES,
#     OR OTHER SIMILAR COSTS.
#
#     To the fullest extend allowed by law, Microchip and its licensors
#     liability will not exceed the amount of fees, if any, that you paid
#     directly to Microchip to use this software.
#
#     THIRD PARTY SOFTWARE:  Notwithstanding anything to the contrary, any
#     third party software accompanying this software is subject to the terms
#     and conditions of the third party's license agreement.  To the extent
#     required by third party licenses covering such third party software,
#     the terms of such license will apply in lieu of the terms provided in
#     this notice or applicable license.  To the extent the terms of such
#     third party licenses prohibit any of the restrictions described here,
#     such restrictions will not apply to such third party software.
#

# ====================================
# Argument Variables
# ====================================
# ------------------------------------
# Argument(1): compilerDir
# 
# Description:
#   Path to the compiler bin directory (absolute or relative)
#   e.g. - "C:\Program Files\Microchip\xc-dsc\v3.10\bin"
#   NOTE - surround with quotes if there are spaces in the path
# ------------------------------------
export compilerDir="$1"

# ------------------------------------
# Argument(2): projectDir
# 
# Description:
#   Path to the root project folder (absolute or relative)
#   e.g. - "C:\My Projects\app.X"
#   e.g. - ..\..
#   NOTE - surround with quotes if there are spaces in the path
# ------------------------------------
export projectDir="$2"

# ------------------------------------
# Argument(3): imageDir
# 
# Description:
#   Relative path from the project root to the .hex file
#   e.g. - dist\default\production
#   NOTE - surround with quotes if there are spaces in the path
# ------------------------------------
export imageDir="$3"

# ------------------------------------
# Argument(4): imageName
# 
# Description:
#   Name of the .hex file to use
#   e.g. - app.X.production.hex
# ------------------------------------
export imageName="$4"

# ------------------------------------
# Argument(5): isDebug
# 
# Description:
#   String - "true" or "false" string if the project is being build in debug mode
# ------------------------------------
export isDebug="$5"

# ====================================
# Local Variables
# ====================================
export reset="[0m"
export cyan="[46m"
export red="[41m"

# ====================================
# Functions
# ====================================

# ====================================
# Script Main
# ====================================
if [ $isDebug = "true" ]; then
echo -e "$cyan NOTE: You have built in DEBUG mode, therefore a .hex file was not generated. If you would like to generate a .hex file, please build in production mode. For more information, please open MCC and click on the question mark symbol next to the 16-bit Bootloader Library under Resource Management. $reset"
exit 0
fi

# The format of the unified hex file name is imageName.unified.hex when the IDE generated file is imageName.hex
# For the unified hex file name, remove "hex" from the end of the file name and add "unified.hex" to the end
export unifiedImageName=$(echo "$imageName" | sed 's/.\{3\}$//')unified.hex

# Check to see if MPLAB X(R) XC16 or XCDSC is in use.
# Create OBJ_CPY variable to point to whichever compiler is in use.
export OBJ_CPY="$compilerDir/xc16-objcopy"
if [ -e "$compilerDir/xc-dsc-objcopy" ]; then
export OBJ_CPY="$compilerDir/xc-dsc-objcopy"
fi

# Fill in unimplemented memory locations in the application image, calculate the CRC of the application space, and place this value in the header 
hexmate r0-FFFFFFFF,"$projectDir/$imageDir/$imageName" -O"$projectDir/$imageDir/$imageName" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806080-87FFFF@806018w-4g5p814141AB

# Fill in unimplemented memory locations in the application header, calculate the CRC of the application header, and prepend this value to the header
hexmate r0-FFFFFFFF,"$projectDir/$imageDir/$imageName" -O"$projectDir/$imageDir/$imageName" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806004-80607F@806000w-4g5p814141AB

# Shift the image to address 0 and cut only the application portion
hexmate r806000-87FFFFs-806000,"$projectDir/$imageDir/$imageName" -O"$projectDir/$imageDir/bin.hex"

# Create the .bin file for MDFU from the application .hex file 
$OBJ_CPY -I ihex -O binary "$projectDir/$imageDir/bin.hex" "$projectDir/$imageDir/app.X.production.bin"

if [ -f "$projectDir/$imageDir/$unifiedImageName" ]; then
    # Fill in unimplemented memory locations in the application image, calculate the CRC of the application space, and place this value in the header 
    hexmate r0-FFFFFFFF,"$projectDir/$imageDir/$unifiedImageName" -O"$projectDir/$imageDir/$unifiedImageName" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806080-87FFFF@806018w-4g5p814141AB

    # Fill in unimplemented memory locations in the application header, calculate the CRC of the application header, and prepend this value to the header
    hexmate r0-FFFFFFFF,"$projectDir/$imageDir/$unifiedImageName" -O"$projectDir/$imageDir/$unifiedImageName" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806004-80607F@806000w-4g5p814141AB
fi
