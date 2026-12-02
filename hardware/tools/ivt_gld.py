"""interrupt vector table section (.ivt __IVT_BASE) of the MDFU boot loader linker script, from the device atdf.

usage: python ivt_gld.py <device e.g. dsPIC33AK512MC510>            print the section
       python ivt_gld.py <device> --names                            print the vector names, one per line
"""
import os
import sys
import xml.etree.ElementTree as ET

ATDF = os.path.expanduser("~/.mchp_packs/Microchip/dsPIC33AK-MC_DFP/1.6.272/atdf")
TRAPS = ["ReservedTrap0", "BusErrorTrap", "IllegalInstructionTrap", "AddressErrorTrap", "StackErrorTrap",
         "MathErrorTrap", "GeneralTrap", "ReservedTrap7"]


VECDOC = os.path.expanduser("~/.mchp_packs/Microchip/dsPIC33AK-MC_DFP/1.6.272/xc16/docs/vector_docs")


def names(device):
    """compiler vector names (xc16/docs/vector_docs) by IRQ number; gaps are InterruptN"""
    import html
    import re
    with open(os.path.join(VECDOC, device.replace("dsPIC", "PIC") + ".html"), encoding="latin-1") as fh:
        s = fh.read()
    ints = {}
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S):
        cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", c))).strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)]
        if len(cells) >= 2 and cells[0].isdigit():
            ints[int(cells[0])] = cells[1].lstrip("_")
    return TRAPS + [ints.get(k, f"Interrupt{k}") for k in range(max(ints) + 1)]


def section(device):
    out = ["/*", "** Interrupt Vector Table", "*/", ".ivt __IVT_BASE :", "  {"]
    for n in names(device):
        out.append(f"    LONG( DEFINED(__{n})    ? ABSOLUTE(__{n})    :")
        out.append("         ABSOLUTE(__DefaultInterrupt));")
    out.append("  } >ivt")
    return "\n".join(out)


if __name__ == "__main__":
    if "--names" in sys.argv:
        print("\n".join(names(sys.argv[1])))
    else:
        print(section(sys.argv[1]))
