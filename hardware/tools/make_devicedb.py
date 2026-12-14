"""
make_devicedb.py -- pin / peripheral database of all dsPIC33A devices for the board editor of the MC tuner

Reads the Microchip device family packs (DFP, installed by MPLAB X / MPLAB VS Code under ~/.mchp_packs; Apache-2.0):
edc/<DEVICE>.PIC (package pins with their functions, remappable functions) and atdf/<device>.atdf (ADC, UART, QEI,
comparator instances).  The newest installed version of every dsPIC33A*_DFP pack is used.

    python make_devicedb.py [--packs DIR] [--out ../devices_db/dspic33a.json]

Run it again after installing a newer or an additional dsPIC33A pack.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "devices_db", "dspic33a.json"))
EDC = "{http://crownking/edc}"
PORT = re.compile(r"^R[A-HJK](1[0-5]|[0-9])$")


def _version(p: str):
    return tuple(int(x) for x in re.findall(r"\d+", os.path.basename(p)))


def pack_dirs(root: str):
    """newest version of every installed dsPIC33A device family pack"""
    out = []
    for fam in sorted(glob.glob(os.path.join(root, "dsPIC33A*_DFP"))):
        versions = [v for v in glob.glob(os.path.join(fam, "*")) if os.path.isdir(os.path.join(v, "edc"))]
        if versions:
            out.append(max(versions, key=_version))
    return out


def read_device(pic: str, atdf: str) -> dict:
    root = ET.parse(pic).getroot()
    pinlist = next(root.iter(EDC + "PinList"))
    pins = {}
    for number, pin in enumerate(pinlist.findall(EDC + "Pin"), start=1):
        funcs = [v.get(EDC + "name") for v in pin.findall(EDC + "VirtualPin")]
        port = next((f for f in funcs if PORT.match(f)), None)
        if port is None:
            if not any(re.match(r"^(AD\d|CMP\d|OA\d|PWM\d)", f) for f in funcs):
                continue                                            # supply, reset
            port = f"pin{number}"
        entry = pins.setdefault(port, {"n": number, "f": []})
        entry["f"] += [f for f in funcs if f != port and f not in entry["f"]]
    remap = {"in": [], "out": []}
    for p in pinlist.findall(EDC + "RemappablePin"):
        d = "in" if p.get(EDC + "direction") == "in" else "out"
        remap[d] += [v.get(EDC + "name") for v in p.findall(EDC + "VirtualPin")]

    tree = ET.parse(atdf).getroot()
    modules = {}
    for m in tree.find("devices/device/peripherals"):
        modules[m.get("name")] = {i.get("name"): {p.get("name"): p.get("value") for p in i.iter("param")}
                                  for i in m.findall("instance")}
    internal = {}
    for params in modules.get("ADC", {}).values():
        for k, v in params.items():
            if re.match(r"^AD\dAN\d+$", k):
                internal[k] = v
    number = lambda names: sorted(int(re.search(r"\d+$", n).group()) for n in names)      # noqa: E731
    return {"name": tree.find("devices/device").get("name"),
            "package": pinlist.get(EDC + "desc", ""),
            "pins": pins,
            "pps_in": sorted(set(remap["in"])),
            "pps_out": sorted(set(remap["out"])),
            "adc": number(modules.get("ADC", {})),
            "adc_internal": internal,
            "uart": number(modules.get("UART", {})),
            "qei": number(modules.get("QEI", {})),
            "cmp": number(modules.get("CMP_DAC", {})),
            "opa": number(modules.get("OPA", {}))}


def build(root: str) -> dict:
    packs, devices = [], {}
    for d in pack_dirs(root):
        pack = f"{os.path.basename(os.path.dirname(d))} {os.path.basename(d)}"
        packs.append(pack)
        for pic in sorted(glob.glob(os.path.join(d, "edc", "*.PIC"))):
            stem = os.path.splitext(os.path.basename(pic))[0].lower()
            atdf = [a for a in glob.glob(os.path.join(d, "atdf", "*.atdf")) if os.path.basename(a)[:-5].lower() == stem]
            if not atdf:
                continue
            info = read_device(pic, atdf[0])
            info["pack"] = pack
            devices[info.pop("name")] = info
    return {"source": "Microchip device family packs: " + ", ".join(packs), "devices": devices}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--packs", default=os.path.expanduser("~/.mchp_packs/Microchip"))
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args(argv)
    db = build(a.packs)
    if not db["devices"]:
        print(f"no dsPIC33A device family pack found in {a.packs}")
        return 1
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    # one line per device: readable diffs without a huge file
    lines = [f' {json.dumps(k)}: {json.dumps(v, separators=(",", ":"))}' for k, v in sorted(db["devices"].items())]
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write('{"source": ' + json.dumps(db["source"]) + ',\n"devices": {\n' + ",\n".join(lines) + "\n}}\n")
    print(f"{len(db['devices'])} devices -> {a.out}")
    print(db["source"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
