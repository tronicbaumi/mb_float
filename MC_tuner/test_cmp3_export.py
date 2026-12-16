"""
test_cmp3_export.py -- the hardware overcurrent comparator CMP3 of a generated project (no board needed)

  * both register layouts (dsPIC33AK512MC510: DAC3CMP, dsPIC33AK128MC106: DAC3CON): digital filter on, filter clock 1:8,
    45 mV hysteresis, the de-initialisation untouched
  * the window on the DC-link current: never narrower than the floor near full scale (a lower overcurrent trip is the
    software phase-peak fault, with a note), the window of a trip above the floor
  * an export: cmp3.c, the note, README

    python test_cmp3_export.py
"""
import os
import re
import sys
import tempfile

import fw_export

ok = True


def check(cond, text):
    global ok
    ok &= bool(cond)
    print(("ok    " if cond else "FAIL  ") + text)


HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUTS = (("dsPIC33AK512MC510", os.path.join(HERE, "..", "hardware", "devices", "dspic33ak512mc510", "mb_float")),
           ("dsPIC33AK128MC106", os.path.join(HERE, "..", "hardware", "devices", "dspic33ak128mc106", "mb_float")))
for dev, root in LAYOUTS:
    p = os.path.join(root, "mcc_generated_files", "cmp", "src", "cmp3.c")
    t = open(p, encoding="utf-8", errors="surrogateescape", newline="").read()
    n = fw_export._patch_comparator(t, 21.2, 22.0441)
    init = n[n.index("void CMP3_Initialize"):n.index("void CMP3_Deinitialize")]
    reg = lambda name: int(re.search(rf"{name} = 0x([0-9A-Fa-f]+)UL;", init).group(1), 16)   # noqa: E731
    check(reg("DACCTRL1") & 0x7 == 7, f"{dev}: DACCTRL1.FCLKDIV 1:8")
    if dev.endswith("510"):
        v = reg("DAC3CMP")
        check(v & 0x100 and (v >> 16) & 3 == 3 and v & 0x3F == 0, f"{dev}: DAC3CMP FLTREN, HYSSEL 45 mV, INPSEL / INNSEL kept (0x{v:X})")
    else:
        v = reg("DAC3CON")
        check(v & 0x100 and v & 3 == 3 and v & 0x8000, f"{dev}: DAC3CON FLTREN, HYSSEL 45 mV, DACEN kept (0x{v:X})")
    check(n[n.index("void CMP3_Deinitialize"):] == t[t.index("void CMP3_Deinitialize"):], f"{dev}: CMP3_Deinitialize untouched")
    hi, lo, word = fw_export.hw_comparator_dac(21.2, 22.0441)
    check(f"DAC3DAT = 0x{word:07X}UL;" in init, f"{dev}: window DACLOW {lo} / DACDAT {hi}")

check(abs(fw_export.hw_window_amps(12.0, 22.0441) - 22.0) < 1e-6, "trip 12 A: hardware window at the floor 22.0 A")
check(abs(fw_export.hw_window_amps(21.2, 22.0441) - 22.0) < 1e-6, "trip 21.2 A: hardware window 22.0 A (HFI pulses trip 21.0 A)")
check(fw_export.hw_window_amps(22.0, 22.0441) == 22.0, "trip 22 A: 22 A")
check(fw_export.board_ibus_fullscale({"board_file": "hardware/boards/mclv-48v-300w_dspic33ak512mc510.yaml"}, 1.0) == 22.0441,
      "IBUS full scale from the board file (characteristics.current.dcLink.fullscale)")

d = tempfile.mkdtemp(prefix="cmp3exp_")
r = fw_export.export_project(d, "cmp3", {}, oc_peak_a=12.0, log=lambda t: None)
c = open(os.path.join(r.project_dir, "mcc_generated_files", "cmp", "src", "cmp3.c"), encoding="utf-8", errors="replace").read()
check("DAC3DAT = 0xFFB0004UL;" in c and "FLTREN digital filter enabled" in c, "export, trip 12 A: cmp3.c window 4 / 4091, filter on")
check(any("software phase-peak fault" in x and "22.0 A" in x for x in r.notes), "export: note on the software trip / hardware window")
check("digital filter (clock 1:8)" in open(os.path.join(r.project_dir, "README.md"), encoding="utf-8").read(), "README: CMP3 described")
print("PASS" if ok else "FAILED")
sys.exit(0 if ok else 1)
