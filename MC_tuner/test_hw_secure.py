"""Encrypted boot loader on the real board (recoverable lock only, never the permanent one).

ERASES THE CHIP twice: installs the encrypted boot loader with a throw-away key set, tests it, and installs the plain boot
loader + harness again.  Needs the board on a serial port, the programmer, and the motor power off.

    python test_hw_secure.py COM3
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot_image as bi  # noqa: E402
import boot_update as bu  # noqa: E402
import secure_image as si  # noqa: E402
import secure_keys as sk  # noqa: E402
import secure_link as sl  # noqa: E402
import mplab_project  # noqa: E402

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM3"
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)


def refused(sealed):
    """the boot loader must refuse it; returns the message ('' = accepted)"""
    try:
        bu.mdfu_update(PORT, bu.BOOT_BAUD, sealed, log=print)
    except bu.BootError as exc:
        return str(exc)
    return ""


def wait_info(seconds=15.0):
    t_end = time.time() + seconds
    while time.time() < t_end:
        board = bu.secured_info(PORT)
        if board:
            return board
        time.sleep(0.5)
    return None


keys, other = sk.generate(), sk.generate()
device = mplab_project.device(bu.bootloader_project())
good, out, hex_path = bu.build_secure_application(os.path.join(HERE, "..", "mb_float.X"), keys.unlock_public)
assert good, out[-1500:]
image = bi.build_image(hex_path)
crc = bi.parse_header(image)[bi.T_INTEGRITY]

try:
    done, out = bu.program_secure(image, keys, version=5)
    check("first installation", done, out[-200:])
    t0 = time.time()
    board = wait_info()
    check("secured application starts", board and board["code_crc"] == crc, f"{board}")
    check("it is locked", board and board["locked"], f"answer after {time.time() - t0:.1f} s")
    try:
        with bu._X2cLink(PORT, 115200) as link:
            link.read_u32(bu.CODE_CRC_ADDRESS)
        check("X2Cscope gives nothing while locked", False)
    except Exception:                                                   # noqa: BLE001
        check("X2Cscope gives nothing while locked", True)
    try:
        sl.unlock(PORT, other)
        check("unlock with other keys refused", False)
    except sl.LinkError as exc:
        check("unlock with other keys refused", True, str(exc))
    sl.unlock(PORT, keys)
    with bu._X2cLink(PORT, 115200) as link:
        check("X2Cscope works after unlock", link.read_u32(bu.CODE_CRC_ADDRESS) == crc)

    bu.request_boot_identified(PORT, [], 115200, print)
    check("plain image refused before anything is sent", "ENCRYPTED" in refused(bi.build_image(bu.default_application_image())))
    check("other key set refused", refused(si.seal(image, other, device, 6)) != "")
    time.sleep(2.0)
    bu.request_boot_identified(PORT, [], 115200, print)
    check("older security version refused", refused(si.seal(image, keys, device, 4)) != "")
    time.sleep(2.0)
    check("the old application is still there after refused images", wait_info() is not None)

    bu.request_boot_identified(PORT, [], 115200, print)
    sealed = si.seal(image, keys, device, 6)
    bad = bytearray(sealed)
    bad[-100] ^= 1
    check("flipped ciphertext bit refused", refused(bytes(bad)) != "")
    time.sleep(2.0)
    check("no application starts from a damaged transfer", bu.secured_info(PORT) is None)
    t0 = time.time()
    bu.mdfu_update(PORT, bu.BOOT_BAUD, sealed, log=print)
    board = wait_info()
    check("recovery with the good image", board and board["code_crc"] == crc and board["version"] == 6,
          f"update {time.time() - t0:.1f} s")
finally:
    plain = bi.build_image(bu.default_application_image())
    done, out = bu.program_boot_and_app(plain, tempfile.mkdtemp())
    if not done:                                                        # removing the read protection can take two runs
        done, out = bu.program_boot_and_app(plain, tempfile.mkdtemp())
    check("back to the plain boot loader", done, out[-200:])
    time.sleep(3.0)
    check("plain harness runs", bu.running_code_crc(PORT) == bi.parse_header(plain)[bi.T_INTEGRITY])

print("OK" if ok else "FAILED")
print("Not covered here: power cut during an update; reading a protected chip with the programmer (must give no firmware).")
sys.exit(0 if ok else 1)
