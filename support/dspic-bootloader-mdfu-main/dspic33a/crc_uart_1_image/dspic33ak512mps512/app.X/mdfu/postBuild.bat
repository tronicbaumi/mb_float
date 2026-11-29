@echo off
REM Copyright (c) [2026] Microchip Technology Inc.
REM
REM     All rights reserved.
REM
REM     You are permitted to use the accompanying software and its derivatives
REM     with Microchip products. See the Microchip license agreement accompanying
REM     this software, if any, for additional info regarding your rights and
REM     obligations.
REM
REM     MICROCHIP SOFTWARE AND DOCUMENTATION ARE PROVIDED "AS IS" WITHOUT
REM     WARRANTY OF ANY KIND, EITHER EXPRESS OR IMPLIED, INCLUDING WITHOUT
REM     LIMITATION, ANY WARRANTY OF MERCHANTABILITY, TITLE, NON-INFRINGEMENT
REM     AND FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT WILL MICROCHIP OR ITS
REM     LICENSORS BE LIABLE OR OBLIGATED UNDER CONTRACT, NEGLIGENCE, STRICT
REM     LIABILITY, CONTRIBUTION, BREACH OF WARRANTY, OR OTHER LEGAL EQUITABLE
REM     THEORY FOR ANY DIRECT OR INDIRECT DAMAGES OR EXPENSES INCLUDING BUT NOT
REM     LIMITED TO ANY INCIDENTAL, SPECIAL, INDIRECT OR CONSEQUENTIAL DAMAGES,
REM     OR OTHER SIMILAR COSTS.
REM
REM     To the fullest extend allowed by law, Microchip and its licensors
REM     liability will not exceed the amount of fees, if any, that you paid
REM     directly to Microchip to use this software.
REM
REM     THIRD PARTY SOFTWARE:  Notwithstanding anything to the contrary, any
REM     third party software accompanying this software is subject to the terms
REM     and conditions of the third party's license agreement.  To the extent
REM     required by third party licenses covering such third party software,
REM     the terms of such license will apply in lieu of the terms provided in
REM     this notice or applicable license.  To the extent the terms of such
REM     third party licenses prohibit any of the restrictions described here,
REM     such restrictions will not apply to such third party software.
REM

Set reset=[0m
Set cyan=[46m
Set compilerDir=%1
Set projectDir=%~2
Set imageDir=%~3
Set imageName=%~4
Set isDebug=%5

REM The format of the unified hex file name is imageName.unified.hex when the IDE generated file is imageName.hex
REM For the unified hex file name, remove "hex" from the end of the file name and add "unified.hex" to the end
Set unifiedImageName=%imageName:~0,-3%unified.hex

if %isDebug%=="true" (
echo %cyan% NOTE: You have built in DEBUG mode, therefore a .hex file was not generated. If you would like to generate a .hex file, please build in production mode. For more information, please open MCC and click on the question mark symbol next to the 16-bit Bootloader Library under Resource Management. %reset%
exit 0
)

Set OBJ_CPY=%compilerDir%\xc16-objcopy.exe
if EXIST %compilerDir%\xc-dsc-objcopy.exe (
    Set OBJ_CPY=%compilerDir%\xc-dsc-objcopy.exe
)

REM Fill in unimplemented memory locations in the executable image, calculate the CRC of the executable space, and place this value in the header 
hexmate r0-FFFFFFFF,"%projectDir%\%imageDir%\%imageName%" -O"%projectDir%\%imageDir%\%imageName%" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806080-87FFFF@806018w-4g5p814141AB

REM Fill in unimplemented memory locations in the executable header, calculate the CRC of the executable header, and prepend this value to the header
hexmate r0-FFFFFFFF,"%projectDir%\%imageDir%\%imageName%" -O"%projectDir%\%imageDir%\%imageName%" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806004-80607F@806000w-4g5p814141AB

REM Shift the image to address 0 and cut only the executable portion
hexmate r806000-87FFFFs-806000,"%projectDir%\%imageDir%\%imageName%" -O"%projectDir%\%imageDir%\bin.hex"

REM Create the .bin file for MDFU from the executable .hex file 
%OBJ_CPY% -I ihex -O binary "%projectDir%\%imageDir%\bin.hex" "%projectDir%\%imageDir%\app.X.production.bin"

if exist "%projectDir%\%imageDir%\%unifiedImageName%" (
    REM Fill in unimplemented memory locations in the executable image, calculate the CRC of the executable space, and place this value in the header 
    hexmate r0-FFFFFFFF,"%projectDir%\%imageDir%\%unifiedImageName%" -O"%projectDir%\%imageDir%\%unifiedImageName%" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806080-87FFFF@806018w-4g5p814141AB

    REM Fill in unimplemented memory locations in the executable header, calculate the CRC of the executable header, and prepend this value to the header
    hexmate r0-FFFFFFFF,"%projectDir%\%imageDir%\%unifiedImageName%" -O"%projectDir%\%imageDir%\%unifiedImageName%" -FILL=w1:0x00@0x806000:0x87FFFF +-CK=806004-80607F@806000w-4g5p814141AB
)
