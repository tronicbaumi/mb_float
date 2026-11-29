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
import argparse
import json

def fill_bytes_with_zeros(filename, offset, num_bytes):
    """
    Fill a region of a binary file with zeros.

    Args:
        filename (str): Path to the binary file to modify.
        offset (int): Offset in the file where zero filling should begin.
        num_bytes (int): Number of bytes to fill with zeros.

    Behavior:
        Opens the file in read/write binary mode, seeks to the specified offset,
        and writes num_bytes of 0x00 to the file.
    """
    with open(filename, 'r+b') as f:
        f.seek(offset)
        f.write(b'\x00' * num_bytes)

def main():
    """
    Main function to parse arguments and perform zero filling.

    Command-line Arguments:
        --file: Path to the binary file to modify.
        --config: Path to the JSON file containing a 'zero_fill' array.

    Behavior:
        Reads the zero_fill array from the JSON file, and for each entry,
        fills the specified region in the binary file with zeros.
    """
    parser = argparse.ArgumentParser(description="Fill specified bytes in a binary file with 0x00 using zero_fill array from a JSON file.")
    parser.add_argument('--file', required=True, help='Path to the binary file')
    parser.add_argument('--config', required=True, help='Path to the JSON file containing zero_fill array')

    args = parser.parse_args()

    # Read zero_fill array from JSON file
    with open(args.config, 'r') as jf:
        params = json.load(jf)
        zero_fill_list = params.get('zero_fill', [])
        if not isinstance(zero_fill_list, list):
            raise ValueError("zero_fill must be an array of objects with 'offset' and 'length' fields.")

    for entry in zero_fill_list:
        offset = int(entry['offset'], 16)
        length = int(entry['length'], 16)
        fill_bytes_with_zeros(args.file, offset, length)

if __name__ == "__main__":
    main()
