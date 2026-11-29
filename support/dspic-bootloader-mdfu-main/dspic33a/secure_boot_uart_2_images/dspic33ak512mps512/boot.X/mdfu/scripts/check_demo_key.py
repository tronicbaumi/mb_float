#!/bin/python3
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
import os
import sys
import json
import argparse

YELLOW = '\033[43m'
RED = '\033[41m'
RESET = '\033[0m'

DEMO_KEY_WARNING_LINE1 = "WARNING - THE KEYS USED FOR THIS DEMO ARE NOT SECURE AND ARE FOR DEMO PURPOSES ONLY!!"
DEMO_KEY_WARNING_LINE2 = "Do not use in production. Generate secure key pairs using an HSM. See demo documentation."


def file_exists(file_path):
    """
    Check if the provided file exists.

    Parameters:
    file_path (str): Path to the file.

    Returns:
    bool: True if the file exists, False otherwise.
    """
    return os.path.exists(file_path)


def check_for_demo_keys(keystore_path):
    """
    Check if any key in the keystore has demo=true.

    Parameters:
    keystore_path (str): Path to the keystore.json file.

    Returns:
    bool: True if any key has demo=true, False otherwise.
    """
    if not file_exists(keystore_path):
        return False

    try:
        with open(keystore_path, 'r') as f:
            data = json.load(f)
    except (json.JSONDecodeError, IOError, OSError):
        return False

    keys = data.get('keys', [])
    return any(key.get('demo', 'false').lower() == 'true' for key in keys)


def print_demo_warning():
    """
    Print the demo key warning message with yellow background.

    Parameters:
    None

    Returns:
    None
    """
    print(f"{YELLOW}{DEMO_KEY_WARNING_LINE1}{RESET}")
    print(f"{YELLOW}{DEMO_KEY_WARNING_LINE2}{RESET}")


def main():
    """
    Main function to parse arguments and check for demo keys.

    Parameters:
    None

    Returns:
    None
    """
    parser = argparse.ArgumentParser(
        description='Check if keystore contains demo keys and print a warning.'
    )
    parser.add_argument(
        '--keystore',
        required=True,
        help='Path to the keystore.json file'
    )
    args = parser.parse_args()

    if not os.path.exists(args.keystore):
        print(f"Error: Keystore file not found: {args.keystore}")
        sys.exit(1)

    if check_for_demo_keys(args.keystore):
        print_demo_warning()

    sys.exit(0)


if __name__ == "__main__":
    main()
