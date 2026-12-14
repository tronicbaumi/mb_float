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
# Local Variables
# ====================================
export reset="[0m"
export red="[41m"

# ====================================
# Functions
# ====================================

# ------------------------------------
# Function: MissingPython
# 
# Description: Prints out a message with RED background that python is not installed and exits the script.
# ------------------------------------
MissingPython() 
{
    echo $red Python was not found! Install Python3, add it to the system path, and close/reopen MPLAB X. $reset
    exit 1
}

# ------------------------------------
# Function: MissingOpenSSL
# 
# Description: Prints out a message with RED background that OpenSSL is not installed and exits the script.
# ------------------------------------
MissingOpenSSL() 
{
    echo $red OpenSSL was not found! Install OpenSSL, add it to the system path, and close/reopen MPLAB X. $reset
    echo $red For OpenSSL installs please check https://wiki.openssl.org/index.php/Binaries $reset
    exit 1
}

# ------------------------------------
# Function: Error
# 
# Description: Prints out a message with RED background that an error has occurred while generating the keystore files and exits the script.
# ------------------------------------
Error() 
{
    echo ${red} An error has occurred. The keystore and key creation did not complete. $reset
    exit 1
}

# ====================================
# Script Main
# ====================================
# Check that the required tools are installed
python3 -V || MissingPython
openssl version || MissingOpenSSL

# If all required tools are present, create the required key/keystore files 

# Creates the keystore and demo key pair if not already present 
python3 ../../boot.X/mdfu/scripts/create_demo_key_files.py || Error