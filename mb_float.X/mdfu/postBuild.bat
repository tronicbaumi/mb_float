@echo off
rem postBuild.bat <compilerDir> <projectDir> <imageDir> <imageName> <isDebug>
rem Turns the application hex into the MDFU update image <image>.bin for the boot loader (bootloader.X):
rem   1. fills the executable region 0x806000-0x81FFFF with 0x00 and writes the CRC-32Q of the executable
rem      space 0x806080-0x81FFFF into the header (0x806018)
rem   2. writes the CRC-32Q of the header 0x806004-0x80607F to 0x806000
rem   3. shifts the region to address 0 and converts it to a binary (the file the MDFU host transfers)
rem The same image is built by MC_tuner/boot_image.py (used by the GUI and by MC_tuner/mplab_project.py), see bootloader.X/README.md.
rem MPLAB VS Code passes the image of the configuration (out\<name>\<name>.elf): the step works on the hex next to it.
setlocal
set compilerDir=%~1
set projectDir=%~2
set imageDir=%~3
set imageName=%~4
set isDebug=%~5
if /i "%imageName:~-4%"==".elf" set imageName=%imageName:~0,-4%.hex
set binName=%imageName:~0,-3%bin

if "%isDebug%"=="true" (
    echo NOTE: debug build - no MDFU image created, build in production mode.
    exit /b 0
)

set OBJ_CPY=%compilerDir%\xc-dsc-objcopy.exe
if not exist "%OBJ_CPY%" set OBJ_CPY=%compilerDir%\xc16-objcopy.exe

set HEXMATE=
where hexmate >nul 2>nul && set HEXMATE=hexmate
if not defined HEXMATE (
    for /d %%d in ("%USERPROFILE%\.mplab\app-finder\apps\hexmate\v*") do if exist "%%~d\dist\win\bin\hexmate.exe" set HEXMATE=%%~d\dist\win\bin\hexmate.exe
)
if not defined HEXMATE (
    for /d %%d in ("%ProgramFiles%\Microchip\MPLABX\v*") do if exist "%%~d\mplab_platform\bin\hexmate.exe" set HEXMATE=%%~d\mplab_platform\bin\hexmate.exe
)
if not defined HEXMATE (
    echo ERROR: hexmate not found - install the MPLAB extensions for VS Code or add hexmate to PATH
    exit /b 1
)

set IMG=%projectDir%\%imageDir%\%imageName%
"%HEXMATE%" r0-FFFFFFFF,"%IMG%" -O"%IMG%" -FILL=w1:0x00@0x806000:0x81FFFF +-CK=806080-81FFFF@806018w-4g5p814141AB || exit /b 1
"%HEXMATE%" r0-FFFFFFFF,"%IMG%" -O"%IMG%" -FILL=w1:0x00@0x806000:0x81FFFF +-CK=806004-80607F@806000w-4g5p814141AB || exit /b 1
"%HEXMATE%" r806000-81FFFFs-806000,"%IMG%" -O"%projectDir%\%imageDir%\bin.hex" || exit /b 1
"%OBJ_CPY%" -I ihex -O binary "%projectDir%\%imageDir%\bin.hex" "%projectDir%\%imageDir%\%binName%" || exit /b 1
exit /b 0
