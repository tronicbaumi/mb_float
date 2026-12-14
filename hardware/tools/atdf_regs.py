"""print register bitfields (mask, name, caption, value captions) from a dsPIC33A atdf file.
usage: python atdf_regs.py <device> <register regex> [<register regex> ...]
       python atdf_regs.py <device> --value <hex> <register>     decode a register value
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

D = os.path.expanduser("~/.mchp_packs/Microchip/dsPIC33AK-MC_DFP/1.6.272/atdf")


def load(dev):
    root = ET.parse(os.path.join(D, f"dsPIC33{dev}.atdf")).getroot()
    groups = {}
    for vg in root.iter("value-group"):
        groups[vg.get("name")] = [(v.get("value"), v.get("caption") or v.get("name")) for v in vg.iter("value")]
    regs = {}
    for mod in root.iter("module"):
        for rg in mod.iter("register-group"):
            for r in rg.iter("register"):
                regs.setdefault(f"{mod.get('name')}:{r.get('name')}", r)
    return regs, groups


def show(dev, pats):
    regs, groups = load(dev)
    for p in pats:
        for name in sorted(n for n in regs if re.fullmatch(p, n)):
            r = regs[name]
            print(f"== {dev} {name} @ {r.get('offset')}  {r.get('caption', '')}")
            for bf in r.iter("bitfield"):
                vals = groups.get(bf.get("values") or "", [])
                vs = "; ".join(f"{v}={c}" for v, c in vals[:24])
                print(f"   {bf.get('mask'):>12} {bf.get('name'):<12} {bf.get('caption', '')[:70]}" + (f"\n                 [{vs}]" if vs else ""))


def decode(dev, value, name):
    regs, groups = load(dev)
    r = regs[name]
    v = int(value, 16)
    for bf in r.iter("bitfield"):
        m = int(bf.get("mask"), 16)
        sh = (m & -m).bit_length() - 1
        f = (v & m) >> sh
        vals = dict((int(a, 16) if a.startswith("0x") else int(a), c) for a, c in groups.get(bf.get("values") or "", []))
        print(f"   {bf.get('name'):<12} = {f:#x}  {vals.get(f, '')}")


if __name__ == "__main__":
    if len(sys.argv) > 3 and sys.argv[2] == "--value":
        decode(sys.argv[1], sys.argv[3], sys.argv[4])
    else:
        show(sys.argv[1], sys.argv[2:])
