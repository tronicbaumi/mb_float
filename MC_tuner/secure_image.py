"""
secure_image.py -- encrypted and signed update image (.sbin) for the secured boot loader, and the key headers of the builds

    .sbin = manifest (256 bytes) + ChaCha20 ciphertext of the plain image (boot_image.build_image, SECURE_LENGTH bytes)

    manifest, little endian (bootloader.X: mdfu/secure_manifest.h):
        0   magic "MCSB"
        4   u16 format version (1), u16 manifest size (256)
        8   u32 device (secure_device_id)
        12  u32 security version: the boot loader refuses anything below the highest one it has installed
        16  u32 image length
        20  12 byte ChaCha20 nonce (IETF, block counter 0)
        32  SHA-512 of the plain image
        96  SHA-512 of the ciphertext
        160 32 bytes zero
        192 Ed25519 signature of bytes 0 ... 191
"""
from __future__ import annotations

import hashlib
import os
import re
import struct
from typing import Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms

import boot_image
import secure_keys

MAGIC = b"MCSB"
FORMAT_VERSION = 1
MANIFEST_SIZE = 256
SIGNED_SIZE = 192
SECURE_DIR = "_secure"                             # generated key headers inside a project (git ignored)


def secure_device_id(device: str) -> int:
    """dsPIC33AK512MC510 -> 512510 (flash size in kB, part number): an image of one device is refused by the other"""
    m = re.search(r"33AK(\d+)MC(\d+)", device or "")
    if not m:
        raise boot_image.ImageError(f"the secured boot loader does not support the device '{device}'")
    return int(m.group(1)) * 1000 + int(m.group(2))


def chacha20(key: bytes, nonce: bytes, data: bytes) -> bytes:
    # cryptography takes 16 bytes: 32 bit little endian block counter, then the 96 bit nonce (RFC 8439)
    enc = Cipher(algorithms.ChaCha20(key, b"\0\0\0\0" + nonce), mode=None).encryptor()
    return enc.update(data) + enc.finalize()


def seal(image: bytes, keys: secure_keys.KeySet, device: str, version: int, nonce: bytes = b"") -> bytes:
    """plain image of the secured layout -> .sbin"""
    if len(image) != boot_image.SECURE_LENGTH:
        raise boot_image.ImageError("this application is not linked for the secured boot loader (build it with "
                                    "'Encrypted boot loader' ticked)")
    boot_image.check_image(image)
    if not 0 <= int(version) <= 0xFFFFFFFE:
        raise boot_image.ImageError("the security version must be 0 ... 4294967294")
    nonce = nonce or os.urandom(12)
    ct = chacha20(keys.encryption_key, nonce, image)
    head = struct.pack("<4sHHIII", MAGIC, FORMAT_VERSION, MANIFEST_SIZE, secure_device_id(device), int(version), len(image))
    head += nonce + hashlib.sha512(image).digest() + hashlib.sha512(ct).digest()
    head += bytes(SIGNED_SIZE - len(head))
    return head + secure_keys.sign(keys.sign_private, head) + ct


def is_sealed(data: bytes) -> bool:
    return data[:4] == MAGIC


def parse(sbin: bytes) -> dict:
    """manifest fields of a .sbin (no signature check)"""
    if len(sbin) < MANIFEST_SIZE or not is_sealed(sbin):
        raise boot_image.ImageError("not a secured update image (.sbin)")
    _magic, fmt, size, device, version, length = struct.unpack_from("<4sHHIII", sbin, 0)
    if fmt != FORMAT_VERSION or size != MANIFEST_SIZE or len(sbin) != MANIFEST_SIZE + length:
        raise boot_image.ImageError("the secured update image is damaged or of another format version")
    return {"device": device, "version": version, "length": length, "nonce": sbin[20:32], "sha_plain": sbin[32:96],
            "sha_cipher": sbin[96:160]}


def verify(sbin: bytes, sign_public: bytes) -> dict:
    """as the boot loader before it erases: signature and ciphertext hash"""
    info = parse(sbin)
    try:
        Ed25519PublicKey.from_public_bytes(sign_public).verify(sbin[SIGNED_SIZE:MANIFEST_SIZE], sbin[:SIGNED_SIZE])
    except InvalidSignature:
        raise boot_image.ImageError("the image is not signed with this key set") from None
    if hashlib.sha512(sbin[MANIFEST_SIZE:]).digest() != info["sha_cipher"]:
        raise boot_image.ImageError("the secured update image is damaged")
    return info


def unseal(sbin: bytes, keys: secure_keys.KeySet) -> Tuple[bytes, dict]:
    info = verify(sbin, keys.sign_public)
    plain = chacha20(keys.encryption_key, info["nonce"], sbin[MANIFEST_SIZE:])
    if hashlib.sha512(plain).digest() != info["sha_plain"]:
        raise boot_image.ImageError("the image does not decrypt with this key set")
    return plain, info


def describe(sbin: bytes) -> str:
    info = parse(sbin)
    d = info["device"]
    return f"encrypted and signed, dsPIC33AK{d // 1000}MC{d % 1000}, security version {info['version']}"


# ------------------------------------------------------------------------------------------------ headers of the builds
def _c_bytes(b: bytes) -> str:
    return "{ " + ", ".join(f"0x{x:02X}u" for x in b) + " }"


def _write(path: str, text: str) -> None:
    """only when changed (the incremental build compares time stamps)"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ignore = os.path.join(os.path.dirname(path), ".gitignore")
    if not os.path.exists(ignore):
        with open(ignore, "w", encoding="ascii") as fh:
            fh.write("*\n")
    try:
        with open(path, encoding="ascii") as fh:
            if fh.read() == text:
                return
    except OSError:
        pass
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write(text)


def write_boot_headers(boot_project: str, keys: secure_keys.KeySet, device: str, permanent: bool = False) -> str:
    """<bootloader>/_secure/: secure_boot_keys.h (SECRET) and secure_boot_options.h.  Returns the folder."""
    d = os.path.join(boot_project, SECURE_DIR)
    _write(os.path.join(d, "secure_boot_keys.h"),
           "/* generated by MC_tuner/secure_image.py - SECRET, do not commit or pass on */\n"
           f"#define SECURE_SIGN_PUBLIC_KEY  {_c_bytes(keys.sign_public)}\n"
           f"#define SECURE_ENCRYPTION_KEY   {_c_bytes(keys.encryption_key)}\n")
    _write(os.path.join(d, "secure_boot_options.h"),
           "/* generated by MC_tuner/secure_image.py */\n"
           f"#define SECURE_DEVICE_ID        {secure_device_id(device)}UL\n"
           f"#define SECURE_PERMANENT_LOCK   {1 if permanent else 0}\n")
    return d


def wipe_boot_secrets(boot_project: str) -> None:
    """remove the generated secret header and the intermediate files compiled from it"""
    import shutil
    for p in (os.path.join(boot_project, SECURE_DIR, "secure_boot_keys.h"),):
        if os.path.exists(p):
            os.remove(p)
    shutil.rmtree(os.path.join(boot_project, "_build", "bootloader", "secure.production"), ignore_errors=True)


def write_app_header(app_project: str, unlock_public: bytes, device: str) -> str:
    """<project>/_secure/secure_app_keys.h (public key only)"""
    d = os.path.join(app_project, SECURE_DIR)
    _write(os.path.join(d, "secure_app_keys.h"),
           "/* generated by MC_tuner/secure_image.py */\n"
           f"#define SECURE_UNLOCK_PUBLIC_KEY {_c_bytes(unlock_public)}\n"
           f"#define SECURE_DEVICE_ID         {secure_device_id(device)}UL\n")
    return d
