"""
sbom.py -- software bill of materials (CycloneDX 1.6, JSON) of a generated firmware project

    python sbom.py <project.X>             # write <project.X>/sbom.cdx.json
    python sbom.py <project.X> --check     # compare the files with the recorded ones (exit code 1: they differ)

The export (fw_export.py) writes it into every project.  It is read from the project itself: every file (except build
output and key folders) belongs to one component and is listed with its SHA-256.  Versions and licenses come from the files;
what they do not state is written as unknown.  The boot loader (bootloader.X) is a program of its own and not listed.

It is an inventory, not a license or Cyber Resilience Act assessment.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from typing import Dict, List, Optional

import mplab_project

FILE_NAME = "sbom.cdx.json"
# build output and key material: never read (_secure holds the generated key headers)
SKIP_DIRS = {"out", "_build", "cmake", "_secure", "build", "debug", "dist", "__pycache__", ".generated_files", ".git"}
MCHP = {"license": {"name": "Microchip Software License Agreement (use with Microchip products only)"}}
MOTORBENCH = {"license": {"name": "Microchip motorBench software license agreement (motorBench/LICENSE.txt)"}}
UNKNOWN = "unknown"
# Monocypher 4.0.2 as shipped: SHA-256 of the files with LF line ends
MONOCYPHER_VERSION = "4.0.2"
MONOCYPHER_SHA256: Dict[str, str] = {
    "monocypher.c": "02174117935699d418443c75a558a287deb06ef8cf7c1adced61d9047d2f323d",
    "monocypher.h": "fcaf6ed771358bb4f40fba016f6518ae86ec02b1b877d2cc35ad92d3a26fd7b3",
    "monocypher-ed25519.c": "97d581639dfa72be08a6d57deb7d79b736be001cb416819cab196d22559d242b",
    "monocypher-ed25519.h": "3a3035181f991a158d0e1c7567258f0bae8ba0f1f23c5512b4a1db1b3c9730ce",
}
DRIVERS = {"adc": "ADC", "cmp": "comparator", "opa": "operational amplifier", "pwm_hs": "high-speed PWM",
           "qei": "quadrature encoder interface", "system": "system, clock, pins, interrupts", "timer": "timer",
           "uart": "UART", "flash": "flash"}


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _text(path: str, limit: int = 8000) -> str:
    with open(path, "rb") as fh:
        return fh.read(limit).decode("utf-8", errors="replace")


def project_files(proj: str) -> List[str]:
    """every file of the project, relative with '/'"""
    out = []
    for dirpath, dirs, files in os.walk(proj):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), proj).replace("\\", "/")
            if rel != FILE_NAME and not f.endswith((".log", ".pyc")):
                out.append(rel)
    return sorted(out)


def classify(rel: str) -> str:
    """the key of the component a file belongs to"""
    parts = rel.split("/")
    name = parts[-1]
    if rel == "main.c" or parts[0] == "mcf":
        return "application"
    if parts[0] == "mcc_generated_files" and len(parts) > 2:
        if parts[1] == "motorBench":
            if "mc-library" in parts:
                return "mc-library"
            return "x2cscope" if "x2cscope" in parts else "motorbench"
        if parts[1] in DRIVERS:
            return "mcc-" + parts[1]
    if rel.startswith("mcc_generated_files/motorBench/"):
        return "motorbench"
    if parts[0] == "mdfu":
        return "mdfu"
    if parts[0] == "secure":
        return "monocypher" if name.startswith("monocypher") or name == "LICENCE.md" else "secure-gate"
    if len(parts) == 1 and name.endswith(".gld"):
        return "linker-script"
    if parts[0] in (".vscode", "nbproject") or (len(parts) == 1 and (name in (".gitignore", "Makefile", "hardware.json", "parameters.json")
                                                                      or name.endswith((".md", ".xml")))):
        return "project-files"
    return "unclassified"


def _license_of(path: str) -> Optional[dict]:
    """the license a file states in its header, None when it states none"""
    head = _text(path, 6000)
    if "Licensed under the Apache License, Version 2.0" in head:
        return {"license": {"id": "Apache-2.0"}}
    if re.search(r"exclusively with Microchip|SUPPLIED BY MICROCHIP", head):
        return MCHP
    if "PROVIDED BY THE COPYRIGHT HOLDERS" in head:
        return {"license": {"name": "BSD-style license in the file header"}}
    return None


def _licenses(proj: str, key: str, files: List[str]) -> List[dict]:
    if key == "monocypher":
        return [{"expression": "BSD-2-Clause OR CC0-1.0"}]
    if key in ("motorbench", "mc-library") and os.path.isfile(os.path.join(proj, "mcc_generated_files/motorBench/LICENSE.txt")):
        return [MOTORBENCH]
    found: List[dict] = []
    for rel in files:
        if rel.endswith((".c", ".h", ".s", ".gld")):
            lic = _license_of(os.path.join(proj, rel))
            if lic and lic not in found:
                found.append(lic)
    return found


def _tag_versions(proj: str, files: List[str]) -> List[str]:
    found = set()
    for rel in files:
        if rel.endswith((".c", ".h", ".s")):
            found.update(re.findall(r"@version\s+[\w ]*?Version\s+(\d+(?:\.\d+)+)", _text(os.path.join(proj, rel))))
    return sorted(found, key=lambda v: [int(x) for x in v.split(".")])


def _monocypher_modified(proj: str, files: List[str]) -> List[str]:
    out = []
    for rel in files:
        want = MONOCYPHER_SHA256.get(rel.split("/")[-1])
        if want:
            with open(os.path.join(proj, rel), "rb") as fh:
                if hashlib.sha256(fh.read().replace(b"\r\n", b"\n")).hexdigest() != want:
                    out.append(rel)
    return out


def _build_info(proj: str) -> dict:
    """device, DFP, compiler and which configuration builds which file (MPLAB VS Code project; {} for other projects)"""
    info: dict = {"device": None, "dfp": None, "compiler": None, "built": {}}
    try:
        data = mplab_project.load(proj)
    except (mplab_project.ProjectError, OSError, ValueError):
        return info
    for conf in [c.get("name") for c in data.get("configurations", [])]:
        try:
            for rel in mplab_project.files(proj, conf, data):
                info["built"].setdefault(rel.replace("\\", "/"), []).append(conf)
            info["device"] = info["device"] or mplab_project.device(proj, conf)
        except (mplab_project.ProjectError, KeyError, ValueError):
            continue
    packs = [p for c in data.get("configurations", []) for p in c.get("packs", []) if str(p.get("name", "")).endswith("_DFP")]
    info["dfp"] = (packs[0]["name"], packs[0].get("version") or UNKNOWN) if packs else None
    m = re.search(r"xc-dsc@([\d.]+)", json.dumps(data))
    info["compiler"] = m.group(1) if m else None
    return info


def _commit() -> Optional[str]:
    """the repository commit of the exporter ('-dirty': with local changes); None outside a git checkout"""
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.run(["git", "describe", "--always", "--dirty", "--abbrev=12"], cwd=here, capture_output=True,
                             text=True, timeout=10, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _image_version(proj: str) -> Optional[str]:
    path = os.path.join(proj, "mdfu", "mdfu_config.h")
    if not os.path.isfile(path):
        return None
    m = re.search(r"#define\s+MDFU_CONFIG_EXECUTABLE_VERSION_NUMBER\s+\(0x([0-9A-Fa-f]+)UL\)", _text(path, 100000))
    if not m:
        return None
    v = int(m.group(1), 16)
    return f"{(v >> 16) & 0xFF}.{(v >> 8) & 0xFF}.{v & 0xFF}"


def _describe(proj: str, key: str, files: List[str]) -> dict:
    """name, type, version, ... of a component"""
    d: dict = {"type": "library", "name": key, "version": UNKNOWN}
    versions = _tag_versions(proj, files)
    if versions:
        d["version"] = versions[-1]
    if key == "application":
        d.update(type="application", name="motor control application (mcf, main.c)", version=_image_version(proj) or UNKNOWN)
    elif key.startswith("mcc-"):
        d.update(name=f"peripheral driver: {DRIVERS[key[4:]]}", supplier={"name": "Microchip Technology Inc."})
        props = []
        if len(versions) > 1:                  # the files of one driver carry their own versions
            props.append({"name": "mc:file-versions", "value": ", ".join(versions)})
        made = {m.group(1) for r in files if r.endswith((".c", ".h"))
                for m in re.finditer(r"Generated by (\S+\.py)", _text(os.path.join(proj, r)))}
        if made:                               # not MCC: a generator of this repository (ADC of the dsPIC33AK512)
            props.append({"name": "mc:generator", "value": ", ".join(sorted(made))})
        if props:
            d["properties"] = props
    elif key == "motorbench":
        d.update(name="motorBench generated HAL, parameters and diagnostics", supplier={"name": "Microchip Technology Inc."})
    elif key == "mc-library":
        readme = [r for r in files if r.endswith("README.md")]
        m = re.search(r"Motor Control Library\s+v([\w.]+)", _text(os.path.join(proj, readme[0]))) if readme else None
        d.update(name="Microchip Motor Control Library (prebuilt)", version=m.group(1) if m else UNKNOWN,
                 supplier={"name": "Microchip Technology Inc."})
    elif key == "x2cscope":
        d.update(name="X2Cscope library (prebuilt)", version=UNKNOWN, supplier={"name": "Microchip Technology Inc."})
    elif key == "mdfu":
        d.update(name="MDFU boot loader client (application side)", supplier={"name": "Microchip Technology Inc."})
    elif key == "monocypher":
        changed = _monocypher_modified(proj, files)
        d.update(name="Monocypher", scope="optional", supplier={"name": "Loup Vaillant"},
                 version=UNKNOWN if changed else MONOCYPHER_VERSION)
        if changed:
            d["properties"] = [{"name": "mc:modified", "value": ", ".join(changed)}]
        else:
            d["purl"] = f"pkg:github/LoupVaillant/Monocypher@{MONOCYPHER_VERSION}"
    elif key == "secure-gate":
        d.update(name="secured-build X2Cscope lock and linker scripts", scope="optional", version=_image_version(proj) or UNKNOWN)
    elif key == "linker-script":
        d.update(type="data", name="linker script", supplier={"name": "Microchip Technology Inc."})
    elif key == "project-files":
        d.update(type="data", name="project description and documentation (not part of the firmware)", scope="excluded")
    else:
        d.update(name="unclassified files")
    return d


def build(proj: str, exporter_commit: Optional[str] = None, timestamp: Optional[str] = None) -> dict:
    proj = os.path.abspath(proj)
    if not os.path.isdir(proj):
        raise FileNotFoundError(f"no project folder: {proj}")
    name = os.path.basename(proj)[:-2] if proj.endswith(".X") else os.path.basename(proj)
    info = _build_info(proj)
    groups: Dict[str, List[str]] = {}
    for rel in project_files(proj):
        groups.setdefault(classify(rel), []).append(rel)

    components = []
    for key in sorted(groups):
        comp = _describe(proj, key, groups[key])
        comp["bom-ref"] = key
        lic = _licenses(proj, key, groups[key]) if key != "project-files" else []
        if lic:
            comp["licenses"] = lic
        entries = []
        for rel in groups[key]:
            entry = {"type": "file", "bom-ref": "file:" + rel, "name": rel,
                     "hashes": [{"alg": "SHA-256", "content": _sha256(os.path.join(proj, rel))}]}
            if rel in info["built"]:
                entry["properties"] = [{"name": "mc:configurations", "value": ",".join(info["built"][rel])}]
            entries.append(entry)
        comp["components"] = entries
        components.append(comp)

    mchp = {"name": "Microchip Technology Inc."}
    if info["dfp"]:
        components.append({"type": "library", "bom-ref": "dfp", "name": info["dfp"][0], "version": info["dfp"][1],
                           "supplier": mchp, "description": "device family pack: register definitions, start-up files"})
    if info["compiler"]:
        components.append({"type": "library", "bom-ref": "xc-dsc-runtime", "name": "XC-DSC runtime libraries (libc, libm, libgcc)",
                           "version": info["compiler"], "supplier": mchp,
                           "description": "linked into the firmware; license: the XC-DSC compiler license agreement"})

    app: dict = {"type": "firmware", "bom-ref": "firmware", "name": name, "version": _image_version(proj) or UNKNOWN,
                 "properties": [{"name": "mc:device", "value": info["device"] or UNKNOWN},
                                {"name": "mc:boot-loader", "value": "separate program (bootloader.X), not listed"}]}
    if exporter_commit:
        app["properties"].append({"name": "mc:exporter-commit", "value": exporter_commit})
    try:
        hex_path = mplab_project.image_path(proj, ".hex")
    except (mplab_project.ProjectError, OSError, KeyError, ValueError):
        hex_path = ""
    # only a build of these files: a hex older than one of them is left over from before
    if hex_path and os.path.isfile(hex_path) and all(os.path.getmtime(os.path.join(proj, r)) <= os.path.getmtime(hex_path)
                                                     for g, rels in groups.items() if g != "project-files" for r in rels):
        app["hashes"] = [{"alg": "SHA-256", "content": _sha256(hex_path)}]

    tools = [{"type": "application", "name": "MC tuner sbom.py", "version": "1.0"}]
    if info["compiler"]:
        tools.append({"type": "application", "name": "XC-DSC", "version": info["compiler"], "supplier": mchp})
    doc = {
        "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
        "metadata": {"timestamp": timestamp or _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                     "tools": {"components": tools}, "component": app},
        "components": components,
        "dependencies": [{"ref": "firmware", "dependsOn": [c["bom-ref"] for c in components if c.get("scope") != "excluded"]}],
    }
    # the same content gives the same serial number (the time stamp does not count)
    digest = json.dumps([app, components], sort_keys=True)
    doc["serialNumber"] = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, digest)}"
    return doc


def unclassified(doc: dict) -> List[str]:
    return [f["name"] for c in doc["components"] if c["bom-ref"] == "unclassified" for f in c["components"]]


def write(proj: str, from_export: bool = False) -> str:
    """writes <proj>/sbom.cdx.json; from_export: records the commit of the exporter"""
    doc = build(proj, exporter_commit=_commit() if from_export else None)
    path = os.path.join(proj, FILE_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, indent=1)
    return path


def check(proj: str) -> List[str]:
    """differences between the files of the project and the recorded ones ('' list: none)"""
    with open(os.path.join(proj, FILE_NAME), encoding="utf-8") as fh:
        doc = json.load(fh)
    recorded = {f["name"]: f["hashes"][0]["content"] for c in doc["components"] for f in c.get("components", [])}
    now = project_files(proj)
    out = [f"added: {r}" for r in now if r not in recorded]
    out += [f"removed: {r}" for r in sorted(recorded) if r not in now]
    out += [f"changed: {r}" for r in now if r in recorded and _sha256(os.path.join(proj, r)) != recorded[r]]
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    roots = [a for a in argv if a != "--check"]
    if len(roots) != 1:
        print(__doc__)
        return 2
    proj = os.path.abspath(roots[0])
    try:
        if "--check" in argv:
            diff = check(proj)
            print("\n".join(diff) if diff else "the project matches its SBOM")
            return 1 if diff else 0
        path = write(proj)
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}")
        return 1
    print(f"{path}: {len(doc['components'])} components")
    for rel in unclassified(doc):
        print("unclassified:", rel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
