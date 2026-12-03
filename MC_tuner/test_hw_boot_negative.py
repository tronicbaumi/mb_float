"""Boot loader test on the real board: a corrupted image (one code byte changed, header CRC kept) must be refused by the boot
loader, no application may start (also not after a reset by the programmer), and the correct harness image must be accepted
and started afterwards.  Needs the harness (mb_float.X build) running and the PKoB4 (ipecmd) for the reset / read-back.

    python test_hw_boot_negative.py [COM22]
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot_image as bi  # noqa: E402
import boot_update as bu  # noqa: E402

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM22"
HARNESS = bu.default_application_image()
OUT = os.path.join(HERE, "hw_out")
os.makedirs(OUT, exist_ok=True)
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)


good, info = bi.load_image(HARNESS)
want = bi.parse_header(good)[bi.T_INTEGRITY]
print("harness image:", info)
check("harness runs before the test", bu.running_code_crc(PORT) == want)

# 1. corrupted code byte (header CRC no longer matches) - the host-side check refuses it, so it is bypassed for the transfer
bad = bytearray(good)
bad[0x2000] ^= 0x5A
bad = bytes(bad)
try:
    bi.check_image(bad)
    check("host-side image check refuses the corrupted image", False)
except bi.ImageError as exc:
    check("host-side image check refuses the corrupted image", True, str(exc)[:80])
real_check = bi.check_image
bi.check_image = lambda img: "unchecked (test)"
bu.request_boot_identified(PORT, bu.known_elfs(), 115200, print)
err = None
try:
    bu.mdfu_update(PORT, bu.BOOT_BAUD, bad, log=print)
except bu.BootError as exc:
    err = str(exc)
bi.check_image = real_check
check("boot loader refuses the corrupted image (MDFU error at the end of the transfer)", err is not None, (err or "accepted!")[:160])
time.sleep(2.0)
check("no application starts afterwards (X2Cscope silent)", bu.running_code_crc(PORT) is None)

# 2. reset (a programmer read resets the device): the boot loader must keep waiting, the image on the chip is invalid
rb_path = os.path.join(OUT, "read_after_bad.hex")
r = subprocess.run([bu.find_ipecmd(), f"-P{bu.icsp_device()}", "-TPPKOB4", f"-GF{rb_path}", "-OL",
                    f"-OWDdsPIC33AK-MC_DFP,{bu.DFP_VERSION},Microchip", "-OWT2.0.1881"], capture_output=True, text=True, timeout=240)
check("programmer read (device reset)", "Operation Succeeded" in r.stdout, (r.stdout.strip().splitlines() or [r.stderr])[-1][:120])
rb = bi.read_hex(rb_path)
img = bytes(rb.get(a, 0x00) for a in range(bi.EXEC_ORIGIN, bi.EXEC_END))
try:
    bi.check_image(img)
    valid = True
except bi.ImageError:
    valid = False
check("the executable region on the chip is not a valid image (the boot loader does not start it)", not valid)
time.sleep(3.0)
check("after the reset still no application (the boot loader waits)", bu.running_code_crc(PORT) is None)

# 3. recovery with the correct image, no boot request (the boot loader already waits)
t0 = time.time()
vok = bu.program_application(PORT, good, request=False, log=print)
check("correct image accepted and started, code CRC read back", vok, f"{time.time() - t0:.1f} s")
print("BOOT LOADER NEGATIVE TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
