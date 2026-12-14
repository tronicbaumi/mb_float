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

REM ====================================
REM Local Variables
REM ====================================
Set reset=[0m
Set red=[41m

REM Jump to start of the script logic
goto scriptStart

REM ====================================
REM Functions
REM ====================================

REM ------------------------------------
REM Function: MissingPython
REM 
REM Description: Prints out a message with RED background that python is not installed and exits the script.
REM ------------------------------------
:MissingPython
echo %red% Python was not found! Install Python3, add it to the system path, and close/reopen MPLAB X. %reset%
exit /b -1

REM ------------------------------------
REM Function: MissingOpenSSL
REM 
REM Description: Prints out a message with RED background that OpenSSL is not installed and exits the script.
REM ------------------------------------
:MissingOpenSSL
echo %red% OpenSSL was not found! Install OpenSSL, add it to the system path, and close/reopen MPLAB X. %reset%
echo %red% For OpenSSL installs please check https://wiki.openssl.org/index.php/Binaries %reset%
exit /b -1

REM ------------------------------------
REM Function: Error
REM 
REM Description: Prints out a message with RED background that an error has occurred while generating the keystore files and exits the script.
REM ------------------------------------
:Error
echo %red% An error has occurred. The keystore and key creation did not complete. %reset%
exit /b -1

REM ====================================
REM Script Main
REM ====================================
:scriptStart

REM Check that the required tools are installed
call python -V || goto MissingPython
openssl version || goto MissingOpenSSL

REM If all required tools are present, create the required key/keystore files 

REM Creates the keystore and demo key pair if not already present 
call python ..\..\boot.X\mdfu\scripts\create_demo_key_files.py || goto Error