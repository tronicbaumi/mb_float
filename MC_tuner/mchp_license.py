"""
mchp_license.py -- the standard Microchip source code disclaimer for the MCU sources of this repository

    python mchp_license.py            # list the MCU source files without a Microchip license header
    python mchp_license.py --fix      # insert the standard disclaimer into them
    python mchp_license.py --fix DIR  # ... only below DIR (e.g. a generated project)

MCU sources: *.c, *.h, *.s, *.S, *.inc and the export templates *.c.in / *.h.in.  A file counts as covered when its
header already holds a Microchip license (the standard text below, or the older motorBench / MDFU disclaimers and
the BSD license of the X2Cscope library, which stay as shipped).  Files are changed only by inserting the block at the top; line endings and the rest
of the file are kept.  The export (fw_export.py) and the ADC driver generator (hardware/tools/make_adc512.py) use
this module, so generated sources carry the disclaimer too.
"""
from __future__ import annotations

import os
import re
import sys
from typing import Iterable, List, Tuple

# the MC_tuner folder: MC_TUNER_HOME (set by the packaged GUI for its frozen engine), else the folder of this script /
# of the executable when frozen with PyInstaller
HERE = os.path.abspath(os.environ.get("MC_TUNER_HOME") or os.path.dirname(os.path.abspath(
    sys.executable if getattr(sys, "frozen", False) else __file__)))
REPO = os.path.normpath(os.path.join(HERE, ".."))
YEAR = "2026"

# the standard disclaimer of Microchip MCC / Melody source code
LICENSE = f"""/*******************************************************************************
* SOFTWARE LICENSE AGREEMENT
*
* (c) [{YEAR}] Microchip Technology Inc. and its subsidiaries
*
* Subject to your compliance with these terms, you may use this Microchip
* software and any derivatives exclusively with Microchip products.
* You are responsible for complying with third party license terms applicable to
* your use of third party software (including open source software) that may
* accompany this Microchip software.
*
* Redistribution of this Microchip software in source or binary form is allowed
* and must include the above terms of use and the following disclaimer with the
* distribution and accompanying materials.
*
* SOFTWARE IS "AS IS." NO WARRANTIES, WHETHER EXPRESS, IMPLIED OR STATUTORY,
* APPLY TO THIS SOFTWARE, INCLUDING ANY IMPLIED WARRANTIES OF NON-INFRINGEMENT,
* MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE. IN NO EVENT WILL
* MICROCHIP BE LIABLE FOR ANY INDIRECT, SPECIAL, PUNITIVE, INCIDENTAL OR
* CONSEQUENTIAL LOSS, DAMAGE, COST OR EXPENSE OF ANY KIND WHATSOEVER RELATED TO
* THE SOFTWARE, HOWEVER CAUSED, EVEN IF MICROCHIP HAS BEEN ADVISED OF THE
* POSSIBILITY OR THE DAMAGES ARE FORESEEABLE. TO THE FULLEST EXTENT ALLOWED BY
* LAW, MICROCHIP'S TOTAL LIABILITY ON ALL CLAIMS RELATED TO THE SOFTWARE WILL
* NOT EXCEED AMOUNT OF FEES, IF ANY, YOU PAID DIRECTLY TO MICROCHIP FOR THIS
* SOFTWARE
*
* You agree that you are solely responsible for testing the code and
* determining its suitability.  Microchip has no obligation to modify, test,
* certify, or support the code.
*
*******************************************************************************/
"""

# third-party sources under their own license: never touched (Monocypher: BSD-2-Clause OR CC0-1.0, secure/LICENCE.md)
THIRD_PARTY = ("monocypher.", "monocypher-ed25519.")
SOURCE_EXT = (".c", ".h", ".s", ".S", ".inc", ".c.in", ".h.in")
# MCU source trees of the repository
SOURCE_DIRS = ("mb_float.X", "bootloader.X", "generated", "hardware/devices", "MC_tuner/fw_template")
SKIP_DIRS = {"build", "dist", "debug", ".generated_files", "nbproject", "__pycache__", ".git", "support", "_build", "out", "cmake", ".vscode"}
_HEAD = 6000                                     # the license is in the first comment block


def is_source(path: str) -> bool:
    """a source that carries the Microchip disclaimer (third-party files are not ours to label)"""
    return path.endswith(SOURCE_EXT) and not os.path.basename(path).startswith(THIRD_PARTY)


def has_license(text: str) -> bool:
    """a Microchip license / disclaimer at the top: the standard text or an older Microchip one"""
    h = text[:_HEAD]
    return "Microchip Technology Inc" in h and bool(re.search(
        r"Subject to your compliance|SUPPLIED BY MICROCHIP|PROVIDED \"AS IS\"|You may use\s+this software|"
        r"permitted to use the accompanying software|PROVIDED BY THE COPYRIGHT HOLDERS", h))   # last: X2Cscope (BSD, LCM + Microchip)


def add_license(text: str) -> str:
    """text with the standard disclaimer in front (unchanged when a Microchip license is there); keeps CRLF / LF"""
    if has_license(text):
        return text
    nl = "\r\n" if "\r\n" in text[:4000] else "\n"
    bom = "﻿" if text.startswith("﻿") else ""
    body = text[len(bom):]
    return bom + LICENSE.replace("\n", nl) + body


def split_license(text: str) -> Tuple[str, str]:
    """(standard disclaimer block at the start incl. its line end, rest) - ('', text) when it does not start with it"""
    for nl in ("\r\n", "\n"):
        lic = LICENSE.replace("\n", nl)
        if text.startswith(lic):
            return lic, text[len(lic):]
    return "", text


def _read(path: str) -> str:
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", errors="surrogateescape")


def _write(path: str, text: str):
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8", errors="surrogateescape"))


def source_files(roots: Iterable[str]) -> List[str]:
    out = []
    for root in roots:
        if os.path.isfile(root):
            out += [root] if is_source(root) else []
            continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            out += [os.path.join(dirpath, f) for f in sorted(files) if is_source(f)]
    return out


def missing(roots: Iterable[str]) -> List[str]:
    return [p for p in source_files(roots) if not has_license(_read(p))]


def fix(roots: Iterable[str]) -> List[str]:
    """inserts the disclaimer where it is missing; returns the files changed"""
    changed = []
    for p in missing(roots):
        _write(p, add_license(_read(p)))
        changed.append(p)
    return changed


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    do_fix = "--fix" in argv
    roots = [a for a in argv if a != "--fix"] or [os.path.join(REPO, d) for d in SOURCE_DIRS]
    if do_fix:
        changed = fix(roots)
        for p in changed:
            print("added:", os.path.relpath(p, REPO))
        print(f"{len(changed)} files changed")
    left = missing(roots)
    for p in left:
        print("missing:", os.path.relpath(p, REPO))
    print(f"{len(source_files(roots))} MCU source files, {len(left)} without a Microchip license header")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
