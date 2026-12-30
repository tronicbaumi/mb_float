"""
secure_keys.py -- the key file of the secured (encrypted + signed) boot loader

One key set per product:
    signing key (Ed25519)   signs update images.  Private half: only in the key file.  Public half: in the boot loader.
    unlock key  (Ed25519)   unlocks X2Cscope on a secured board.  Public half: in the application.
    encryption key (256 bit) ChaCha20 key of the update images.  In the key file and in the boot loader.

The key file is JSON: the public keys in clear (application builds need only those), the secrets encrypted with AES-256-GCM
under a key derived from the passphrase (scrypt); the public keys are authenticated by it too.  Neither the key file nor the
headers generated from it belong into the repository.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

FORMAT = "mc_tuner-secure-keys-1"
MIN_PASSPHRASE = 8
_SCRYPT = {"n": 1 << 17, "r": 8, "p": 1}


class KeyError_(RuntimeError):
    """key file or passphrase problem (the text is shown to the user)"""


@dataclass
class KeySet:
    sign_private: bytes
    unlock_private: bytes
    encryption_key: bytes

    @property
    def sign_public(self) -> bytes:
        return public_of(self.sign_private)

    @property
    def unlock_public(self) -> bytes:
        return public_of(self.unlock_private)


def public_of(private: bytes) -> bytes:
    return Ed25519PrivateKey.from_private_bytes(private).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def sign(private: bytes, message: bytes) -> bytes:
    return Ed25519PrivateKey.from_private_bytes(private).sign(message)


def generate() -> KeySet:
    def one() -> bytes:
        return Ed25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    return KeySet(one(), one(), os.urandom(32))


def default_path(name: str = "product") -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "MC_tuner", "keys", name + ".mckeys")


def _derive(passphrase: str, salt: bytes, params: dict) -> bytes:
    return Scrypt(salt=salt, length=32, n=int(params["n"]), r=int(params["r"]), p=int(params["p"])).derive(passphrase.encode("utf-8"))


def _aad(public: dict) -> bytes:
    return (FORMAT + "|" + public["sign"] + "|" + public["unlock"]).encode()


def save(path: str, keys: KeySet, passphrase: str, overwrite: bool = False) -> None:
    if len(passphrase or "") < MIN_PASSPHRASE:
        raise KeyError_(f"the passphrase needs at least {MIN_PASSPHRASE} characters")
    if os.path.exists(path) and not overwrite:
        # a replaced key file locks out every board that was installed with the old one
        raise KeyError_(f"{path} exists already: choose another file name (boards installed with it need exactly these keys)")
    salt, nonce = os.urandom(16), os.urandom(12)
    public = {"sign": keys.sign_public.hex(), "unlock": keys.unlock_public.hex()}
    secret = json.dumps({"sign": keys.sign_private.hex(), "unlock": keys.unlock_private.hex(),
                         "encryption": keys.encryption_key.hex()}).encode()
    box = AESGCM(_derive(passphrase, salt, _SCRYPT)).encrypt(nonce, secret, _aad(public))
    data = {"format": FORMAT, "public": public, "kdf": dict(_SCRYPT, salt=salt.hex()), "nonce": nonce.hex(), "secret": box.hex()}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def _read(path: str) -> dict:
    if not path or not os.path.isfile(path):
        raise KeyError_(f"key file not found: {path or '(none selected)'}")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("format") != FORMAT:
            raise ValueError
        data["public"]["sign"], data["public"]["unlock"]
    except (OSError, ValueError, KeyError, TypeError):
        raise KeyError_(f"{os.path.basename(path)} is not a key file of this program") from None
    return data


def public_keys(path: str) -> dict:
    """{'sign': bytes, 'unlock': bytes} without the passphrase"""
    return {k: bytes.fromhex(v) for k, v in _read(path)["public"].items()}


def load(path: str, passphrase: str) -> KeySet:
    data = _read(path)
    try:
        key = _derive(passphrase or "", bytes.fromhex(data["kdf"]["salt"]), data["kdf"])
        secret = json.loads(AESGCM(key).decrypt(bytes.fromhex(data["nonce"]), bytes.fromhex(data["secret"]), _aad(data["public"])))
    except InvalidTag:
        raise KeyError_("wrong passphrase (or the key file is damaged)") from None
    except (ValueError, KeyError, TypeError):
        raise KeyError_(f"{os.path.basename(path)} is damaged") from None
    return KeySet(bytes.fromhex(secret["sign"]), bytes.fromhex(secret["unlock"]), bytes.fromhex(secret["encryption"]))
