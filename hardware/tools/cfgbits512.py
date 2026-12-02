"""configuration bits of the dsPIC33AK128MC106 builds -> dsPIC33AK512MC510: the same settings plus the fuses that only
the 512 KB family has (values as in the Microchip MDFU demo for the dsPIC33AK512MPS512 of the same family).

usage: python cfgbits512.py <AK128 config_bits.c> <output config_bits.c>
"""
import re
import sys


def convert(text: str) -> str:
    out = []
    for ln in text.splitlines(keepends=True):
        out.append(ln)
        m = re.match(r"#pragma config (\w+) = ", ln)
        if not m:
            continue
        key = m.group(1)
        nl = "\r\n" if ln.endswith("\r\n") else "\n"
        if key == "FICD_JTAGEN":
            out.append(f"#pragma config FICD_NOBTSWP = BTSWP_DISABLED    //BOOTSWP instruction disable bit->BOOTSWP instruction is disabled (dsPIC33AK512MC510){nl}")
        elif key == "FDEVOPT_ALTI2C2":
            out.append(f"#pragma config FDEVOPT_ALTI2C3 = OFF    //Alternate I2C3 pins selection bit->Primary I2C3 pins are used (dsPIC33AK512MC510){nl}")
        elif key == "FWDT_WDTRSTEN":
            out.append(f"#pragma config FWDT_WDTNVMSTL = ON    //WDT Stall During NVM Operation->Stall WDT During NVM Operation (dsPIC33AK512MC510){nl}")
        elif re.fullmatch(r"FPR[0-7]CTRL_RDIS", key):
            n = key[3]
            out.append(f"#pragma config FPR{n}CTRL_ERAO = ON    //Error Report Address Only->ECC error reporting restricted to address only (dsPIC33AK512MC510){nl}")
            out.append(f"#pragma config FPR{n}CTRL_PSEL = BOTH    //Partition Select->Both Panels (dsPIC33AK512MC510){nl}")
    s = "".join(out)
    nl = "\r\n" if "\r\n" in s else "\n"
    s = s.rstrip()
    tail = (f"{nl}{nl}// FBOOT (dsPIC33AK512MC510){nl}"
            f"#pragma config FBOOT_BTMODE = SINGLE    //Device Boot Mode Configuration bits->Device is in Single Boot mode{nl}"
            f"#pragma config FBOOT_PROG = OFF    //Boot mode configuration word programmed bit->Boot Mode Configuration Word Not Programmed{nl}")
    return s + tail


if __name__ == "__main__":
    with open(sys.argv[1], encoding="latin-1", newline="") as fh:
        t = fh.read()
    with open(sys.argv[2], "w", encoding="latin-1", newline="") as fh:
        fh.write(convert(t))
