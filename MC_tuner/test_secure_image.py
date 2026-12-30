"""Secured boot loader, PC side (no board): key file, encrypted and signed image, the lock protocol, and that the constants
agree between the Python tools and the C sources.

    python test_secure_image.py
"""
import hashlib
import json
import os
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot_image as bi  # noqa: E402
import boot_update as bu  # noqa: E402
import secure_image as si  # noqa: E402
import secure_keys as sk  # noqa: E402
import secure_link as sl  # noqa: E402

ROOT = os.path.dirname(HERE)
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


def refused(fn, *args, exc=(sk.KeyError_, bi.ImageError)):
    try:
        fn(*args)
    except exc as e:
        return str(e)
    return ""


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="latin-1") as fh:
        return fh.read()


def fake_image():
    """a finished plain image of the secured layout: header CRCs as boot_image expects them"""
    img = bytearray(bi.SECURE_LENGTH)
    img[bi.CODE_OFFSET:bi.CODE_OFFSET + 0x1000] = bytes(range(256)) * 16
    off = bi.HEADER_OFFSET
    for t, v in ((bi.T_VERSION, 0x10000), (bi.T_INTEGRITY, bi.crc32q(bytes(img[bi.CODE_OFFSET:]))),
                 (bi.T_DATA_SIZE, bi.SECURE_LENGTH - bi.CODE_OFFSET)):
        struct.pack_into("<III", img, off, t, 4, v)
        off += 12
    struct.pack_into("<I", img, 0, bi.crc32q(bytes(img[bi.HEADER_OFFSET:bi.CODE_OFFSET])))
    return bytes(img)


# ---- published test vectors -----------------------------------------------------------------------------------------
# RFC 8032 section 7.1, test 1 (Ed25519, empty message)
priv = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
check("Ed25519 public key (RFC 8032)", sk.public_of(priv).hex() == "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
check("Ed25519 signature (RFC 8032)", sk.sign(priv, b"").hex().startswith("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974"))
# RFC 8439 appendix A.1 test vector 1: key and nonce zero, block counter 0
check("ChaCha20 key stream (RFC 8439)",
      si.chacha20(bytes(32), bytes(12), bytes(16)).hex() == "76b8e0ada0f13d90405d6ae55386bd28")

# ---- key file -------------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "k.mckeys")
    keys = sk.generate()
    check("short passphrase refused", refused(sk.save, path, keys, "abc"))
    sk.save(path, keys, "correct horse")
    check("existing key file is not overwritten", refused(sk.save, path, keys, "correct horse"))
    back = sk.load(path, "correct horse")
    check("key file round trip", back == keys)
    check("wrong passphrase refused", "passphrase" in refused(sk.load, path, "wrong horse!"))
    check("public keys without passphrase", sk.public_keys(path) == {"sign": keys.sign_public, "unlock": keys.unlock_public})
    text = open(path).read()
    check("no secret in clear text", keys.sign_private.hex() not in text and keys.encryption_key.hex() not in text)
    data = json.loads(text)
    data["public"]["unlock"] = sk.generate().unlock_public.hex()
    open(path, "w").write(json.dumps(data))
    check("exchanged public key is detected", refused(sk.load, path, "correct horse"))

# ---- image ----------------------------------------------------------------------------------------------------------
img = fake_image()
bi.check_image(img)
dev = "dsPIC33AK512MC510"
sbin = si.seal(img, keys, dev, 7)
info = si.parse(sbin)
check("image size and version", len(sbin) == si.MANIFEST_SIZE + bi.SECURE_LENGTH and info["version"] == 7
      and info["device"] == 512510)
check("the plain code is not visible", img[0x80:0x180] not in sbin)
check("a new nonce for every image", si.seal(img, keys, dev, 7)[20:32] != sbin[20:32])
check("unseal gives the image back", si.unseal(sbin, keys)[0] == img)
for name, pos in (("magic", 0), ("device", 8), ("version", 12), ("plain hash", 40), ("signature", 200), ("code", 5000)):
    bad = bytearray(sbin)
    bad[pos] ^= 1
    check(f"changed {name} refused", refused(si.verify, bytes(bad), keys.sign_public))
check("other key set refused", refused(si.verify, sbin, sk.generate().sign_public))
check("plain layout image refused", refused(si.seal, bytes(bi.EXEC_LENGTH), keys, dev, 1))

# ---- hex for the programmer -----------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    boot, out = os.path.join(tmp, "boot.hex"), os.path.join(tmp, "u.hex")
    bi.write_hex(boot, {bi.BOOT_ORIGIN + i: 0x11 for i in range(64)})
    bu.secure_unified_hex(boot, img, sbin, 7, out)
    mem = bi.read_hex(out)
    at = lambda a, n: bytes(mem[a + i] for i in range(n))
    check("unified hex: application, manifest and version counter",
          at(bi.SECURE_ORIGIN, len(img)) == img and at(0x81EF00, 256) == sbin[:256]
          and struct.unpack("<II", at(0x81F000, 8)) == (7, 7 ^ 0xFFFFFFFF))

# ---- the lock protocol ----------------------------------------------------------------------------------------------
body = bytes([sl.CMD_INFO, 0, 2]) + b"ab"
answer = sl.RESPONSE_MAGIC + body + bytes([sum(body) & 0xFF])
check("response found behind noise", sl.parse_response(b"\x55\x01" + answer, sl.CMD_INFO) == (0, b"ab"))
check("broken response ignored", sl.parse_response(answer[:-1] + b"\x00", sl.CMD_INFO) is None)
check("request frame", sl.frame(sl.CMD_CHALLENGE) == b"\xc5MG1\x03\x00\x03")
check("request frame holds no X2Cscope start byte", 0x55 not in sl.frame(sl.CMD_INFO))

# ---- the constants of the C sources ---------------------------------------------------------------------------------
for proj in ("bootloader.X", "mb_float.X"):
    cfg = read(proj, "mdfu", "mdfu_config.h")
    sec = cfg[cfg.index("#if defined(MDFU_SECURE)"):cfg.index("#else", cfg.index("#if defined(MDFU_SECURE)"))]
    val = {m[0]: int(m[1], 16) for m in re.findall(r"#define\s+MDFU_CONFIG_(\w+)\s+\((0x[0-9A-Fa-f]+)UL\)", sec)}
    check(f"{proj}: memory map", val["EXECUTABLE_ORIGIN"] == bi.SECURE_ORIGIN and val["EXECUTABLE_LENGTH"] == bi.SECURE_LENGTH
          and val["VERSION_PAGE_ADDRESS"] == bu.VERSION_PAGE)
gate = read("mb_float.X", "secure", "secure_gate.c")
check("lock: unlock context as in secure_link.py", f'"{sl.UNLOCK_CONTEXT.decode()}"' in gate)
check("boot loader marker as in boot_update.py",
      f"0x{bu.SECURE_TIMEOUT_UNITS:04X}UL" in read("bootloader.X", "mdfu", "mdfu_commands.h"))
for name in ("monocypher.c", "monocypher.h", "monocypher-ed25519.c", "monocypher-ed25519.h"):
    check(f"{name}: boot loader and application use the same file",
          read("bootloader.X", "secure", name) == read("mb_float.X", "secure", name))

print("OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
