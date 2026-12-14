"""Boot loader image: CRC-32Q, header, hex round trip, and (when a build exists) identity with the image of the post build step (hexmate)."""
import os
import struct
import sys
import tempfile

import boot_image as bi

# 1. CRC-32Q (poly 0x814141AB, init 0, no reflection, no xor out): standard check value of CRC-32/AIXM
assert bi.crc32q(b"123456789") == 0x3010BF7F, hex(bi.crc32q(b"123456789"))

# 2. synthetic application: header (version, integrity, data size, end) at 0x806004, vector table at 0x806080, some code
mem = {}
hdr = struct.pack("<IIIIIIIIIII", 2, 4, 0x00010203, 3, 4, 0, 1, 4, bi.EXEC_LENGTH - bi.CODE_OFFSET, 0, 0)
for i, b in enumerate(hdr):
    mem[bi.EXEC_ORIGIN + bi.HEADER_OFFSET + i] = b
for i in range(0x400):
    mem[bi.EXEC_ORIGIN + bi.CODE_OFFSET + i] = (i * 7 + 1) & 0xFF
mem[0x800000] = 0x80; mem[0x800001] = 0x70                               # the application's own reset vector: not part of the image
tmp = tempfile.mkdtemp()
hx = os.path.join(tmp, "app.hex")
bi.write_hex(hx, mem)
img = bi.build_image(hx)
assert len(img) == bi.EXEC_LENGTH
print("synthetic:", bi.check_image(img))
assert bi.parse_header(img)[bi.T_VERSION] == 0x00010203
assert struct.unpack_from("<I", img, 0)[0] == bi.crc32q(img[4:0x80])
assert bi.parse_header(img)[bi.T_INTEGRITY] == bi.crc32q(img[0x80:])
assert img[0x80:0x90] == bytes(mem[bi.EXEC_ORIGIN + 0x80 + i] for i in range(16))
assert bi.read_hex(hx) == mem

# 3. damaged images are refused
bad = bytearray(img); bad[0x100] ^= 1
for name, data in (("code bit", bytes(bad)), ("short", img[:-4]), ("header bit", bytes(img[:8]) + bytes([img[8] ^ 1]) + bytes(img[9:]))):
    try:
        bi.check_image(data)
    except bi.ImageError as exc:
        print("refused (%s): %s" % (name, str(exc)[:70]))
    else:
        raise SystemExit("damaged image accepted: " + name)

# 4. a hex with code inside the boot loader region / without header / without vector table is refused
for name, m in (("boot region", {**mem, 0x801000: 1}), ("no header", {a: v for a, v in mem.items() if not (0x806004 <= a < 0x806080)}),
                ("no ivt", {a: v for a, v in mem.items() if not (0x806080 <= a < 0x806480)})):
    p = os.path.join(tmp, name.replace(" ", "_") + ".hex")
    bi.write_hex(p, m)
    try:
        bi.build_image(p)
    except bi.ImageError as exc:
        print("refused (%s): %s" % (name, str(exc)[:70]))
    else:
        raise SystemExit("bad hex accepted: " + name)

# 5. unified hex = boot loader hex + image; the application's data is exactly the image
bmem = {0x800000: 0x01, 0x800004: 0x02, 0x7F4000: 0x55}
bh = os.path.join(tmp, "boot.hex"); bi.write_hex(bh, bmem)
uh = os.path.join(tmp, "unified.hex"); bi.unified_hex(bh, img, uh)
u = bi.read_hex(uh)
assert all(u[a] == v for a, v in bmem.items()) and bytes(u[bi.EXEC_ORIGIN + i] for i in range(bi.EXEC_LENGTH)) == img

# 6. real builds: the image made here is identical to the one of the post build step (hexmate in VS Code, boot_image in the
#    headless build), for the harness and the generated projects
root = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
checked = 0
for proj in ["mb_float.X"] + sorted(d for d in (os.listdir(os.path.join(root, "generated")) if os.path.isdir(os.path.join(root, "generated")) else [])):
    pdir = os.path.join(root, proj) if proj == "mb_float.X" else os.path.join(root, "generated", proj)
    prod = os.path.join(pdir, "out", proj[:-2])
    if not os.path.isdir(prod):
        continue
    hexes = [f for f in os.listdir(prod) if f == proj[:-2] + ".hex"]
    for f in hexes:
        b = os.path.join(prod, f[:-3] + "bin")
        if not os.path.exists(b):
            continue
        try:
            mine = bi.build_image(os.path.join(prod, f))
        except bi.ImageError as exc:                                   # a project built before the boot loader existed
            print("skipped %s: %s" % (proj, str(exc)[:60]))
            continue
        with open(b, "rb") as fh:
            theirs = fh.read()
        assert mine == theirs, f"{proj}: image differs from the post build step's"
        print("identical to the post build step:", proj)
        checked += 1
print("OK (%d real build%s compared)" % (checked, "" if checked == 1 else "s"))
