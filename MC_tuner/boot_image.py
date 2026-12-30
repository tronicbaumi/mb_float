"""
boot_image.py -- MDFU update image for the boot loader (bootloader.X) from an application hex file

The boot loader (bootloader.X, Microchip MDFU demo; dsPIC33AK128MC106 or dsPIC33AK512MC510) owns 0x800000 ... 0x805FFF.  The application is linked
into the executable region 0x806000 ... 0x81FFFF (mb_float.X and the generated projects: p33AK128MC106.gld / p33AK512MC510.gld, --ivt=0x806080):

    0x806000  CRC-32Q of the header                          (4 bytes, little endian)
    0x806004  header: TLV list version / integrity / data size / end            (0x7C bytes, written by the application)
    0x806018  CRC-32Q of the executable space 0x806080 ... 0x81FFFF            (header item "integrity")
    0x806080  interrupt vector table + code (the unused rest of the region is filled with 0x00)

The post build step of the projects (mdfu/postBuild.bat, hexmate; VS Code production build) produces the same <name>.bin;
build_image() does it without hexmate (headless build mplab_project.py, the GUI: any application hex linked for the boot loader).

CRC-32Q: polynomial 0x814141AB, initial value 0, no reflection, no final xor (hexmate -CK=...w-4g5p814141AB).
"""
from __future__ import annotations

import os
import struct
from typing import Dict, List, Tuple

EXEC_ORIGIN = 0x806000
EXEC_LENGTH = 0x1A000
EXEC_END = EXEC_ORIGIN + EXEC_LENGTH              # 0x820000
HEADER_OFFSET = 4
HEADER_LENGTH = 0x7C
CODE_OFFSET = HEADER_OFFSET + HEADER_LENGTH       # 0x80: interrupt vector table
BOOT_ORIGIN = 0x800000

# secured (encrypted + signed) boot loader, secure_image.py: a larger boot loader region, then the application. The image
# ends 256 bytes below the last page of the region: those bytes hold the signed manifest (written by the boot loader).
SECURE_ORIGIN = 0x80A000
SECURE_LENGTH = 0x14F00                            # 0x80A000 ... 0x81EEFF

# header type codes (mdfu_partition_header.h)
T_END, T_DATA_SIZE, T_VERSION, T_INTEGRITY = 0, 1, 2, 3


class ImageError(ValueError):
    pass


def _make_table() -> List[int]:
    tab = []
    for i in range(256):
        c = i << 24
        for _ in range(8):
            c = ((c << 1) ^ 0x814141AB) & 0xFFFFFFFF if c & 0x80000000 else (c << 1) & 0xFFFFFFFF
        tab.append(c)
    return tab


_TABLE = _make_table()
assert _TABLE[1] == 0x814141AB and _TABLE[255] == 0x80006EEE        # same table as mdfu_verification_crc.c


def crc32q(data: bytes, crc: int = 0) -> int:
    for b in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _TABLE[((crc >> 24) ^ b) & 0xFF]
    return crc


def read_hex(path: str) -> Dict[int, int]:
    """Intel hex -> {byte address: value}.  dsPIC33A hex files carry byte addresses (instruction = 4 bytes)."""
    mem: Dict[int, int] = {}
    upper = 0
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        for ln, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            if line[0] != ":":
                raise ImageError(f"{os.path.basename(path)}:{ln}: not an Intel hex file")
            try:
                raw = bytes.fromhex(line[1:])
            except ValueError:
                raise ImageError(f"{os.path.basename(path)}:{ln}: bad hex record") from None
            if len(raw) < 5 or len(raw) != raw[0] + 5 or (sum(raw) & 0xFF) != 0:
                raise ImageError(f"{os.path.basename(path)}:{ln}: record length / checksum error")
            n, addr, rt = raw[0], (raw[1] << 8) | raw[2], raw[3]
            data = raw[4:4 + n]
            if rt == 0:
                base = upper + addr
                for i, b in enumerate(data):
                    mem[base + i] = b
            elif rt == 1:
                break
            elif rt == 2:
                upper = ((data[0] << 8) | data[1]) << 4
            elif rt == 4:
                upper = ((data[0] << 8) | data[1]) << 16
            # 3 / 5 (start addresses) are not needed
    return mem


def layout_of(mem: Dict[int, int]) -> Tuple[int, int]:
    """(origin, image length) the application hex was linked for: secured when nothing lies below the secured origin"""
    if not any(EXEC_ORIGIN <= a < SECURE_ORIGIN for a in mem) and any(SECURE_ORIGIN <= a < EXEC_END for a in mem):
        return SECURE_ORIGIN, SECURE_LENGTH
    return EXEC_ORIGIN, EXEC_LENGTH


def layout_of_image(img: bytes) -> Tuple[int, int]:
    """(origin, image length) of a finished plain image, by its size"""
    return (SECURE_ORIGIN, SECURE_LENGTH) if len(img) == SECURE_LENGTH else (EXEC_ORIGIN, EXEC_LENGTH)


def build_image(hex_path: str) -> bytes:
    """application hex -> the update image (header + code, CRCs filled in): 0x1A000 bytes, or SECURE_LENGTH bytes for
    an application linked for the secured boot loader (which is then encrypted and signed by secure_image.py)"""
    mem = read_hex(hex_path)
    origin, length = layout_of(mem)
    inside = {a: v for a, v in mem.items() if origin <= a < origin + length}
    if any(origin + length <= a < EXEC_END for a in mem):
        raise ImageError(f"{os.path.basename(hex_path)} does not fit the secured boot loader layout (data above "
                         f"0x{origin + length:X})")
    # the application's own reset vector at 0x800000 (.reset, 4 bytes) is not part of the image: the boot loader owns it
    boot = [a for a in mem if BOOT_ORIGIN + 4 <= a < origin]
    if boot:
        raise ImageError(f"{os.path.basename(hex_path)} has code in the boot loader region below 0x{origin:X}: it was not linked "
                         "for the boot loader (application projects use the p33AK...gld of their device with the code there)")
    if not inside:
        raise ImageError(f"{os.path.basename(hex_path)} has no data in the executable region at 0x{origin:X}")
    img = bytearray(length)                            # unused locations are 0x00 (as in the post build step)
    for a, v in inside.items():
        img[a - origin] = v
    if not any(img[HEADER_OFFSET:CODE_OFFSET]):
        raise ImageError(f"the executable header at 0x{origin + HEADER_OFFSET:X} is empty: mdfu/src/application_header.c is not part of the application")
    if not any(img[CODE_OFFSET:CODE_OFFSET + 0x400]):
        raise ImageError(f"no interrupt vector table at 0x{origin + CODE_OFFSET:X}: linker option --ivt is missing")
    hdr = parse_header(bytes(img))
    if hdr.get(T_DATA_SIZE) != length - CODE_OFFSET:
        raise ImageError(f"header data size {hdr.get(T_DATA_SIZE)} differs from the executable space {length - CODE_OFFSET}")
    if T_INTEGRITY not in hdr:
        raise ImageError("the executable header has no integrity item")
    # integrity item value: position of the 4 byte value of the T_INTEGRITY entry
    pos = _item_value_offset(bytes(img), T_INTEGRITY)
    img[pos:pos + 4] = b"\0\0\0\0"
    img[pos:pos + 4] = struct.pack("<I", crc32q(bytes(img[CODE_OFFSET:])))
    img[0:4] = struct.pack("<I", crc32q(bytes(img[HEADER_OFFSET:CODE_OFFSET])))
    return bytes(img)


def write_hex(path: str, mem: Dict[int, int]) -> None:
    """{byte address: value} -> Intel hex (byte addresses, 16 bytes per record)"""
    lines = []
    upper = None
    addrs = sorted(mem)
    i = 0
    while i < len(addrs):
        a = addrs[i]
        run = [mem[a]]
        while len(run) < 16 and i + len(run) < len(addrs) and addrs[i + len(run)] == a + len(run) and ((a + len(run)) >> 16) == (a >> 16):
            run.append(mem[a + len(run)])
        if (a >> 16) != upper:
            upper = a >> 16
            rec = bytes([2, 0, 0, 4, upper >> 8, upper & 0xFF])
            lines.append(":" + (rec + bytes([(-sum(rec)) & 0xFF])).hex().upper())
        rec = bytes([len(run), (a >> 8) & 0xFF, a & 0xFF, 0]) + bytes(run)
        lines.append(":" + (rec + bytes([(-sum(rec)) & 0xFF])).hex().upper())
        i += len(run)
    lines.append(":00000001FF")
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def unified_hex(boot_hex: str, image: bytes, out_path: str) -> None:
    """boot loader hex (code + configuration words) + application image -> one hex for programming with a programmer (ICSP)"""
    mem = read_hex(boot_hex)
    origin, _length = layout_of_image(image)
    for a in list(mem):
        if origin <= a < EXEC_END:
            raise ImageError("the boot loader hex has data in the executable region (plain / secured boot loader mixed up?)")
    for i, b in enumerate(image):
        mem[origin + i] = b
    write_hex(out_path, mem)


def _items(img: bytes) -> List[Tuple[int, int, int]]:
    """TLV list of the header: [(type, length, offset of the value)]"""
    out = []
    off = HEADER_OFFSET
    while off + 8 <= CODE_OFFSET:
        t, ln = struct.unpack_from("<II", img, off)
        if t == T_END:
            break
        out.append((t, ln, off + 8))
        off += 8 + ln
    return out


def _item_value_offset(img: bytes, typ: int) -> int:
    for t, ln, off in _items(img):
        if t == typ:
            return off
    raise ImageError(f"header item {typ} not found")


def parse_header(img: bytes) -> Dict[int, int]:
    """{type: value} of the 32 bit items of the header (integrity: the CRC)"""
    out = {}
    for t, ln, off in _items(img):
        if ln == 4:
            out[t] = struct.unpack_from("<I", img, off)[0]
    return out


def check_image(img: bytes) -> str:
    """verify an update image (.bin); returns a one line description, raises ImageError"""
    length = layout_of_image(img)[1]
    if len(img) != length:
        raise ImageError(f"image is {len(img)} bytes, the boot loader expects {EXEC_LENGTH} (0x{EXEC_LENGTH:X}): not an MDFU image "
                         "for this boot loader")
    hcrc = struct.unpack_from("<I", img, 0)[0]
    if hcrc != crc32q(img[HEADER_OFFSET:CODE_OFFSET]):
        raise ImageError("header CRC mismatch (run the post build step / use the application hex file)")
    hdr = parse_header(img)
    if hdr.get(T_DATA_SIZE) != length - CODE_OFFSET:
        raise ImageError("header data size does not match the executable space")
    if hdr.get(T_INTEGRITY) != crc32q(img[CODE_OFFSET:]):
        raise ImageError("code CRC mismatch (run the post build step / use the application hex file)")
    ver = hdr.get(T_VERSION, 0)
    used = length
    while used > CODE_OFFSET and img[used - 1] == 0:
        used -= 1
    return (f"version {(ver >> 16) & 0xFF}.{(ver >> 8) & 0xFF}.{ver & 0xFF}, code CRC 0x{hdr[T_INTEGRITY]:08X}, "
            f"{used - CODE_OFFSET} of {length - CODE_OFFSET} bytes used")


def load_image(path: str) -> Tuple[bytes, str]:
    """.hex (application hex, CRCs are computed) or .bin (finished image) -> (image, description)"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".hex":
        img = build_image(path)
    elif ext == ".bin":
        with open(path, "rb") as fh:
            img = fh.read()
    else:
        raise ImageError("select an application .hex or the .bin made by the post build step")
    return img, check_image(img)


def default_image_path(project_dir: str) -> str:
    """newest out/<name>/<name>.hex / .bin of an MPLAB VS Code project folder, or ''"""
    import mplab_project
    return mplab_project.newest_output(project_dir, (".hex", ".bin"))


if __name__ == "__main__":                     # python boot_image.py app.hex [out.bin]
    import sys
    if len(sys.argv) < 2:
        raise SystemExit("usage: boot_image.py <app.hex|app.bin> [out.bin]")
    image, info = load_image(sys.argv[1])
    print(info)
    if len(sys.argv) > 2:
        with open(sys.argv[2], "wb") as fh:
            fh.write(image)
        print("written", sys.argv[2])
