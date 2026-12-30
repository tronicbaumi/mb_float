"""turnkey: the boot loader is detected in flash over X2Cscope and programmed when it is missing (no board needed)
python test_turnkey_boot.py"""
import sys

import boot_image
import boot_update
import mc_tuner_server as srv

failed = []


def check(cond, text):
    print(("ok    " if cond else "FAIL  ") + text)
    if not cond:
        failed.append(text)


class Flash:
    """LNet stand-in: get_ram_array of a flash content, erased bytes 0xFF"""

    def __init__(self, mem):
        self.mem = mem

    def get_ram_array(self, address, n, _size):
        assert n <= 253
        return bytearray(self.mem.get(address + i, 0xFF) for i in range(n))


def main():
    path = boot_update.bootloader_hex()
    mem = boot_image.read_hex(path)
    code = sorted(a for a in mem if boot_image.BOOT_ORIGIN <= a < boot_image.EXEC_ORIGIN)
    check(boot_update.bootloader_match(Flash(mem), path) == 1.0, "the boot loader of the build: full match")
    other = dict(mem)
    for a in code[::200]:                                   # another build of it: a few bytes differ
        other[a] ^= 0x80
    m = boot_update.bootloader_match(Flash(other), path)
    check(m >= boot_update.BOOT_MATCH, f"another build of the boot loader counts as present ({m:.3f})")
    m = boot_update.bootloader_match(Flash({}), path)
    check(m < boot_update.BOOT_MATCH, f"erased chip: missing ({m:.3f})")
    app = {a: (mem[a] + 1 + a % 251) & 0xFF for a in code}
    m = boot_update.bootloader_match(Flash(app), path)
    check(m < boot_update.BOOT_MATCH, f"other code in the region: missing ({m:.3f})")

    # turnkey.check of the engine
    s = srv.Engine.__new__(srv.Engine) if hasattr(srv, "Engine") else None
    cls = type(s) if s is not None else next(c for c in vars(srv).values()
                                             if isinstance(c, type) and "m_turnkey_check" in dir(c))
    s = cls.__new__(cls)
    s.connected = False
    s.log = lambda t: None
    s.job = lambda fn, cancel_reset=True: fn()
    s.ensure_harness = lambda why="": "harness.hex"
    s.x2c_close_own = lambda: None
    s._turnkey_candidates = lambda elf="": []
    keep = boot_update.bootloader_match_on_port
    try:
        boot_update.bootloader_match_on_port = lambda *a: 0.12
        r = s.m_turnkey_check("COMx")
        check(r["action"] == "program", f"missing: {r}")
        check(s._turnkey_no_bootloader(None) is None and s._turnkey_no_bootloader(0.996) is None,
              "nothing answers, or the boot loader is there: nothing is erased")
    finally:
        boot_update.bootloader_match_on_port = keep
    print("FAILED" if failed else "PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
