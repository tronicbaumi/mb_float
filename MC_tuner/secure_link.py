"""
secure_link.py -- the commands of the lock in front of X2Cscope of a secured application (mb_float.X/secure/secure_gate.c)

    info()        answers only on a secured application: locked or not, code CRC, device, security version
    enter_boot()  reset into the boot loader (no key needed: the boot loader accepts signed images only)
    unlock()      signs the challenge of the board with the unlock key; X2Cscope then works until a reset or 60 s silence

Each call opens the serial port and closes it again, so that pyX2Cscope or the MDFU transfer can use it next.
"""
from __future__ import annotations

import struct
import time
from typing import Optional

import secure_keys

REQUEST_MAGIC = b"\xC5MG1"
RESPONSE_MAGIC = b"\xC5MG2"
CMD_INFO, CMD_BOOT, CMD_CHALLENGE, CMD_UNLOCK = 1, 2, 3, 4
STATUS_OK, STATUS_MOTOR_RUNS, STATUS_REFUSED = 0, 1, 2
UNLOCK_CONTEXT = b"MCF-UNLOCK1"


class LinkError(RuntimeError):
    """no answer / refused (the text is shown to the user)"""


class PortError(LinkError):
    """the serial port cannot be opened"""


def frame(command: int, payload: bytes = b"") -> bytes:
    body = bytes([command, len(payload)]) + payload
    return REQUEST_MAGIC + body + bytes([sum(body) & 0xFF])


def parse_response(data: bytes, command: int) -> Optional[tuple]:
    """(status, payload) of the first complete, correct response to `command` in data, else None"""
    start = data.find(RESPONSE_MAGIC)
    while start >= 0:
        body = data[start + 4:]
        if len(body) >= 3 and len(body) >= 4 + body[2]:
            n = body[2]
            if body[0] == command and (sum(body[:3 + n]) & 0xFF) == body[3 + n]:
                return body[1], bytes(body[3:3 + n])
        start = data.find(RESPONSE_MAGIC, start + 1)
    return None


def _open(port: str, baud: int):
    import serial
    try:
        return serial.Serial(port, baud, timeout=0.02)
    except (serial.SerialException, ValueError) as exc:
        raise PortError(f"serial port {port} cannot be opened (used by another program or connection?): {exc}") from exc


def _exchange(ser, command: int, payload: bytes = b"", timeout: float = 0.3) -> Optional[tuple]:
    ser.reset_input_buffer()
    ser.write(frame(command, payload))
    data = bytearray()
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        data += ser.read(128)
        got = parse_response(bytes(data), command)
        if got is not None:
            return got
    return None


def _info_of(payload: bytes) -> dict:
    proto, locked, crc, device, version, udid = struct.unpack_from("<BBIIII", payload, 0)
    return {"protocol": proto, "locked": bool(locked), "code_crc": crc, "device": device, "version": version, "udid": udid}


def info(port: str, baud: int = 115200) -> Optional[dict]:
    """None: no secured application answers (plain firmware, boot loader, nothing)"""
    with _open(port, baud) as ser:
        for _ in range(2):                                  # a byte of an earlier exchange may still be in the way
            got = _exchange(ser, CMD_INFO)
            if got and got[0] == STATUS_OK and len(got[1]) >= 18:
                return _info_of(got[1])
    return None


def enter_boot(port: str, baud: int = 115200) -> None:
    with _open(port, baud) as ser:
        got = _exchange(ser, CMD_BOOT)
    if got is None:
        raise LinkError("no answer to the boot request")
    if got[0] == STATUS_MOTOR_RUNS:
        raise LinkError("the board refuses the boot request: a motor is running")
    if got[0] != STATUS_OK:
        raise LinkError("the board refuses the boot request")


def unlock_message(device: int, nonce: bytes) -> bytes:
    return UNLOCK_CONTEXT + struct.pack("<I", device) + nonce


def unlock(port: str, keys: secure_keys.KeySet, baud: int = 115200) -> dict:
    """unlock X2Cscope; returns the info of the board"""
    with _open(port, baud) as ser:
        got = _exchange(ser, CMD_INFO) or _exchange(ser, CMD_INFO)
        if not got or got[0] != STATUS_OK:
            raise LinkError("no secured firmware answers on this port")
        board = _info_of(got[1])
        ch = _exchange(ser, CMD_CHALLENGE)
        if not ch or ch[0] != STATUS_OK or len(ch[1]) != 32:
            raise LinkError("no challenge from the board")
        sig = secure_keys.sign(keys.unlock_private, unlock_message(board["device"], ch[1]))
        res = _exchange(ser, CMD_UNLOCK, sig, timeout=3.0)
    if res is None:
        raise LinkError("no answer to the unlock request")
    if res[0] == STATUS_MOTOR_RUNS:
        raise LinkError("the board can only be unlocked while no motor runs")
    if res[0] != STATUS_OK:
        raise LinkError("the board refuses these keys (it was installed with another key file)")
    board["locked"] = False
    return board
