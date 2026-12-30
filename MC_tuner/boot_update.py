"""
boot_update.py -- firmware update over the X2Cscope UART with the boot loader (bootloader.X, MDFU protocol)

  1. request_boot()    the running application (mb_float.X or a generated project) is asked over X2Cscope to reset into the boot
                       loader: mcf.sys.bootRequest = 0xB007 (only honoured while no motor runs)
  2. mdfu_update()     the update image (boot_image.py) is sent with the MDFU protocol (pymdfu, UART, 460800 baud); the boot loader
                       programs the executable region 0x806000 - 0x81FFFF, verifies the CRC and starts the new application
  3. program_icsp()    first installation: boot loader + application as one hex with a programmer (MPLAB X IPE's ipecmd, PKoB4)
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import tempfile
import struct
import shutil
import sys
import time
from typing import Callable, Optional, Tuple

import boot_image
import fw_source
import mplab_project

HERE = fw_source.HERE
BOOT_REQUEST_VAR = "mcf.sys.bootRequest"
BOOT_REQUEST_KEY = 0xB007
SECURE_TIMEOUT_UNITS = 101               # default command timeout (0.1 s) the secured boot loader reports
VERSION_PAGE = 0x81F000                  # security version counter of the secured boot loader
BOOT_BAUD = 460800                       # UART1 of bootloader.X (mcc_generated_files/uart/src/uart1.c, U1BRG)
DFP_VERSION = "1.6.272"
DEVICE = "33AK128MC106"                  # default; the programmer uses the device of bootloader.X (icsp_device)


def icsp_device() -> str:
    """ipecmd part name of the device bootloader.X is built for (Hardware tab), e.g. 33AK512MC510"""
    dev = mplab_project.device(bootloader_project()) or ""
    return dev[len("dsPIC"):] if dev.lower().startswith("dspic") else DEVICE


class BootError(RuntimeError):
    pass


class PortBusy(BootError):
    """the serial port cannot be opened (another program / connection holds it)"""


# ---------------------------------------------------------------------------------------------------------- files
def bootloader_project() -> str:
    return os.path.normpath(os.path.join(HERE, "..", "bootloader.X"))


BUNDLED_BOOTLOADER = "bootloader.hex"   # the installer's prebuilt boot loader: <program>/bootloader/bootloader.hex


def bootloader_hex() -> str:
    """the boot loader build: bootloader.X/out/bootloader/bootloader.hex (or bundled next to the program)"""
    try:
        built = mplab_project.image_path(bootloader_project(), ".hex")
    except (mplab_project.ProjectError, OSError, ValueError):
        built = os.path.join(bootloader_project(), "out", "bootloader", "bootloader.hex")
    cands = [built, os.path.join(HERE, "bootloader", BUNDLED_BOOTLOADER),
             os.path.join(getattr(sys, "_MEIPASS", HERE), "bootloader", BUNDLED_BOOTLOADER)]
    for c in cands:
        if os.path.exists(c):
            return c
    return cands[0]


def default_application_image() -> str:
    """newest build of the harness firmware (mb_float.X)"""
    return boot_image.default_image_path(os.path.normpath(os.path.join(HERE, "..", "mb_float.X")))


def find_ipecmd() -> Optional[str]:
    found = sorted(glob.glob("C:/Program Files/Microchip/MPLABX/*/mplab_platform/mplab_ipe/ipecmd.exe"))
    return found[-1] if found else None


# ------------------------------------------------------------------------------------------------- connected programmers
# Microchip (04D8) / Atmel (03EB) USB devices that are a programmer / debugger, told by the product name they report (the
# vendor IDs also cover serial bridges and applications)
_TOOL_NAME = re.compile(r"PICkit|PKoB|\bICD\s?\d|\bICE\b|\bICE\s?\d|\bSnap\b|J-32|\bPM3\b", re.I)
_PNP_QUERY = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              "Get-PnpDevice -PresentOnly -InstanceId 'USB\\VID_04D8*','USB\\VID_03EB*' -ErrorAction SilentlyContinue | "
              "ForEach-Object { $_.InstanceId + '|' + (Get-PnpDeviceProperty -InstanceId $_.InstanceId "
              "-KeyName DEVPKEY_Device_BusReportedDeviceDesc -ErrorAction SilentlyContinue).Data }")


def parse_programmers(listing: str) -> list:
    """lines 'USB instance id|product name' -> [{serial, name}] of the programmers, one per serial number"""
    found = {}
    for line in listing.splitlines():
        dev, _, product = line.strip().partition("|")
        parts = dev.split("\\")
        # the device itself, not an interface of a composite one (&MI_xx: its last part is no serial number)
        if len(parts) != 3 or "&MI_" in parts[1].upper() or "&" in parts[2] or not _TOOL_NAME.search(product):
            continue
        name = " ".join(product.replace("\u00ae", "").replace("\u2122", "").split())
        found[parts[2]] = {"serial": parts[2], "name": name}
    return sorted(found.values(), key=lambda p: ("pkob" not in p["name"].lower(), p["name"], p["serial"]))


def list_programmers() -> list:
    """the Microchip programmers / debuggers plugged in now -> [{serial, name}], on-board PKoB first (Windows)"""
    if sys.platform != "win32":
        return []
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PNP_QUERY], capture_output=True,
                           encoding="utf-8", errors="replace", timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_programmers(r.stdout or "")


# --------------------------------------------------------------------------------------------- 1. enter the boot loader
def request_boot(backend, log: Callable[[str], None] = print) -> None:
    """write the boot request key over X2Cscope (backend: mc_tuner_core.HardwareBackend, connected).

    The firmware resets right away, so the answer of the write may not arrive: that is not an error.  Raises BootError when the
    firmware has no boot request variable or refuses (motor running: the request is dropped, the variable stays 0)."""
    try:
        backend.read(BOOT_REQUEST_VAR)
    except Exception as exc:                                               # noqa: BLE001
        raise BootError(f"'{BOOT_REQUEST_VAR}' not found in the firmware: it was built without boot loader support "
                        f"(rebuild mb_float.X / the generated project and program it with the boot loader first) - {exc}") from exc
    log(f"boot request: {BOOT_REQUEST_VAR} = 0x{BOOT_REQUEST_KEY:X}")
    try:
        backend.write(BOOT_REQUEST_VAR, BOOT_REQUEST_KEY)
    except Exception as exc:                                               # noqa: BLE001
        log(f"(no answer to the request - the device resets into the boot loader: {type(exc).__name__})")


# ------------------------------------------------------------------------------- which application runs on the board?
CODE_CRC_ADDRESS = boot_image.EXEC_ORIGIN + 0x18     # header item "integrity" = CRC-32Q of the code (flash, readable over X2Cscope)


class _X2cLink:
    """bare X2Cscope (LNet) session that always releases the port, also when the target does not answer (pyx2cscope's X2CScope
    keeps the port open when its handshake fails, the MDFU transfer after it could not open the port)"""

    def __init__(self, port: str, baud: int):
        self.port, self.baud, self.iface, self.lnet = port, baud, None, None

    def __enter__(self):
        from mchplnet.interfaces.uart import LNetSerial
        from mchplnet.lnet import LNet
        import serial
        self.iface = LNetSerial(port=self.port, baud_rate=self.baud)
        try:
            self.lnet = LNet(self.iface)
            if self.lnet.device_info is None:
                raise TimeoutError("no X2Cscope answer")
        except serial.SerialException as exc:
            self.close()
            if self.iface.serial is None or "could not open port" in str(exc):       # busy / missing port: not "no answer"
                raise PortBusy(f"serial port {self.port} cannot be opened (used by another program or connection?): {exc}") from exc
            raise
        except BaseException:
            self.close()
            raise
        return self

    def close(self):
        try:
            if self.iface is not None:
                self.iface.stop()
        except Exception:                                                      # noqa: BLE001
            pass

    def __exit__(self, *exc):
        self.close()
        return False

    def read_u32(self, address: int) -> int:
        return int.from_bytes(bytes(self.lnet.get_ram(address, 4)[:4]), "little")

    def write_u16(self, address: int, value: int):
        self.lnet.put_ram(address, 2, bytearray(int(value & 0xFFFF).to_bytes(2, "little")))


def running_code_crc(port: str, xbaud: int = 115200) -> Optional[int]:
    """code CRC (header at 0x806018) of the application that answers X2Cscope on `port`; None when nothing answers (no application:
    the boot loader waits for an image).  Raises PortBusy when the port cannot be opened at all."""
    try:
        with _X2cLink(port, xbaud) as link:
            return link.read_u32(CODE_CRC_ADDRESS)
    except PortBusy:
        raise
    except Exception:                                                          # noqa: BLE001
        board = secured_info(port, xbaud)                                      # a locked board answers its lock only
        return board["code_crc"] if board else None


def secured_info(port: str, xbaud: int = 115200) -> Optional[dict]:
    """info of a secured application (secure_link.info: locked, code_crc, device, version); None for anything else.
    Raises PortBusy."""
    try:
        import secure_link
    except ImportError:                                                        # no 'cryptography': no secured boards
        return None
    try:
        return secure_link.info(port, xbaud)
    except secure_link.PortError as exc:
        raise PortBusy(str(exc)) from exc
    except Exception:                                                          # noqa: BLE001
        return None


def image_code_crc(path: str) -> Optional[int]:
    """code CRC of an application build (.hex / .bin); None when it is not an image for the boot loader"""
    try:
        img, _ = boot_image.load_image(path)
        return boot_image.parse_header(img).get(boot_image.T_INTEGRITY)
    except Exception:                                                          # noqa: BLE001
        return None


def _image_of_elf(elf: str) -> str:
    stem = elf[:-4] if elf.lower().endswith(".elf") else elf
    for ext in (".bin", ".hex"):
        if os.path.exists(stem + ext):
            return stem + ext
    return ""


def elf_for_code_crc(crc: int, candidates) -> Optional[str]:
    """the candidate ELF whose build (the .hex / .bin next to it) has this code CRC"""
    seen = set()
    for elf in candidates:
        if not elf or not os.path.exists(elf) or os.path.normcase(os.path.abspath(elf)) in seen:
            continue
        seen.add(os.path.normcase(os.path.abspath(elf)))
        img = _image_of_elf(elf)
        if img and image_code_crc(img) == crc:
            return elf
    return None


def known_elfs(*extra: str) -> list:
    """ELFs the running firmware may belong to: the given ones, the harness build and every project in generated/"""
    out = [e for e in extra if e]
    out.append(os.path.splitext(default_application_image())[0] + ".elf" if default_application_image() else "")
    out += sorted(glob.glob(os.path.join(HERE, "..", "generated", "*.X", "out", "*", "*.elf")))
    return [os.path.normpath(e) for e in out if e]


def request_boot_identified(port: str, candidates, xbaud: int = 115200, log: Callable[[str], None] = print) -> Optional[str]:
    """enter the boot loader from whatever application runs: identify it by its code CRC, write the key to ITS mcf.sys.bootRequest.
    Returns the ELF of the firmware that was asked, None when no application answers (the boot loader is assumed to wait).
    Raises BootError for firmware that is none of the candidates (writing the key at a wrong address must not happen).
    A secured application takes the request over its lock: nothing to identify."""
    if secured_info(port, xbaud) is not None:
        import secure_link
        try:
            secure_link.enter_boot(port, xbaud)
        except secure_link.LinkError as exc:
            raise BootError(str(exc)) from exc
        log("secured firmware: reset into the boot loader requested")
        time.sleep(0.3)
        return None
    crc = running_code_crc(port, xbaud)
    if crc is None:
        log(f"no application answers X2Cscope on {port}: the boot loader is expected to wait for an image")
        return None
    elf = elf_for_code_crc(crc, candidates)
    if elf is None:
        raise BootError(f"the firmware on the board (code CRC 0x{crc:08X}) is none of the known builds - select its ELF (Boot loader tab, '...') "
                        "or start the boot loader by hand (Boot loader tab: untick the request box, after a reset without application)")
    from pyx2cscope.parser.generic_parser import GenericParser
    import logging
    root_log = logging.getLogger()
    level = root_log.level
    root_log.setLevel(logging.ERROR)
    try:
        info = GenericParser(elf).get_var_info(BOOT_REQUEST_VAR)
    finally:
        root_log.setLevel(level)
    if info is None:
        raise BootError(f"the firmware on the board ({os.path.basename(elf)}) has no {BOOT_REQUEST_VAR}: built without boot loader support")
    log(f"running firmware: {os.path.basename(elf)} (code CRC 0x{crc:08X}); boot request {BOOT_REQUEST_VAR} = 0x{BOOT_REQUEST_KEY:X}")
    with _X2cLink(port, xbaud) as link:
        try:
            link.write_u16(info.address, BOOT_REQUEST_KEY)
        except Exception as exc:                                               # noqa: BLE001
            log(f"(no answer to the request - the device resets into the boot loader: {type(exc).__name__})")
    time.sleep(0.3)
    return elf


def verify_running(port: str, image: bytes, xbaud: int = 115200, wait_s: float = 5.0) -> bool:
    """after an update: does the new application answer X2Cscope with the code CRC of `image`?"""
    want = boot_image.parse_header(image).get(boot_image.T_INTEGRITY)     # secured: pass the plain image
    t_end = time.time() + wait_s
    while True:
        time.sleep(0.5)
        try:
            if running_code_crc(port, xbaud) == want:
                return True
        except PortBusy:
            pass
        if time.time() > t_end:
            return False


# ------------------------------------------------------------------------------- is the boot loader on the chip?
# Read from flash over X2Cscope, so it does not depend on the application.  A boot loader built at another time / with another
# tool version differs in a few bytes (addresses of library code): the match is a fraction, not an exact comparison.  Flash
# with another firmware in this region (an application without boot loader, an erased chip) matches far less.
BOOT_MATCH = 0.95


def bootloader_match(lnet, hex_path: str) -> float:
    """fraction of the boot loader code (0x800000 ... 0x805FFF) of hex_path that the chip behind `lnet` holds"""
    mem = boot_image.read_hex(hex_path)
    addrs = sorted(a for a in mem if boot_image.BOOT_ORIGIN <= a < boot_image.EXEC_ORIGIN)
    if not addrs:
        raise BootError(f"{hex_path}: no boot loader code")
    runs = []
    for a in addrs:
        if runs and a == runs[-1][1]:
            runs[-1][1] = a + 1
        else:
            runs.append([a, a + 1])
    same = 0
    for start, end in runs:
        for s in range(start, end, 240):
            n = min(240, end - s)
            got = lnet.get_ram_array(s, n, 1)[:n]
            same += sum(got[i] == mem[s + i] for i in range(len(got)))
    return same / len(addrs)


def bootloader_match_on_port(port: str, hex_path: str, xbaud: int = 115200) -> Optional[float]:
    """bootloader_match of the board on `port`; None when no application answers X2Cscope.  Raises PortBusy."""
    try:
        with _X2cLink(port, xbaud) as link:
            return bootloader_match(link.lnet, hex_path)
    except PortBusy:
        raise
    except BootError:
        raise
    except Exception:                                                          # noqa: BLE001
        return None


# ---------------------------------------------------------------------------------------------------- 2. MDFU transfer
def mdfu_update(port: str, baud: int, image: bytes, progress: Callable[[float], None] = lambda f: None,
                log: Callable[[str], None] = print, wait_s: float = 6.0, retries: int = 5) -> None:
    """send the update image to the boot loader on `port`; retries the session start for wait_s seconds (the boot loader needs a
    moment after the reset).  image: a plain image (.bin) or a secured one (.sbin); the boot loader on the board must be of
    the same kind, which is checked before anything is erased.  Raises BootError."""
    secured = image[:4] == b"MCSB"
    if not secured:
        boot_image.check_image(image)
    try:
        from pymdfu.mdfu import Mdfu, MdfuUpdateError, ProgressNotifier
        from pymdfu.transport.uart_transport import UartTransport
        from pymdfu.mac.serial_mac import MacSerialPort
        from pymdfu.mac.exceptions import MacError
    except ImportError as exc:
        raise BootError(f"pymdfu is not installed (pip install pymdfu): {exc}") from exc

    class Notifier(ProgressNotifier):
        def __init__(self):
            super().__init__(total=1000)
            self.n = 0

        def update(self, increment):
            self.n += increment
            progress(max(0.0, min(1.0, self.n / max(1, self._total))))

        def update_total(self, new_total):
            self._total = int(new_total)

        def finalize(self):
            self.n = self._total
            progress(1.0)

        def close(self):
            pass

    class WrongKind(Exception):
        pass

    class CheckedMdfu(Mdfu):
        def _get_client_info(self, sync=False):
            super()._get_client_info(sync=sync)
            # bootloader.X/mdfu/mdfu_commands.h: the secured boot loader reports 10.1 s, the plain one 10.0 s
            board_secured = round(self.client.default_timeout * 10) == SECURE_TIMEOUT_UNITS
            if secured and not board_secured:
                raise WrongKind("the board runs the PLAIN boot loader: an encrypted image would destroy its application. "
                                "Install the encrypted boot loader first (menu Options > First installation)")
            if board_secured and not secured:
                raise WrongKind("the board runs the ENCRYPTED boot loader, which refuses plain images: tick 'Encrypted boot "
                                "loader' and build / select the image for it")

    t_end = time.time() + wait_s
    attempt = 0
    while True:
        attempt += 1
        notifier = Notifier()
        try:
            mac = MacSerialPort(port, baud)
            mdfu = CheckedMdfu(UartTransport(mac=mac), retries=retries)
            log(f"MDFU: {len(image)} bytes to {port} at {baud} baud (attempt {attempt})")
            mdfu.run_upgrade(image, notifier=notifier)
            progress(1.0)
            log("MDFU: update finished, the boot loader verifies the image and starts the application")
            return
        except MacError as exc:                                          # port busy / not there
            err = f"serial port {port}: {exc}"
        except WrongKind as exc:
            raise BootError(str(exc)) from None
        except MdfuUpdateError as exc:
            err = str(exc)
            if secured and notifier.n > 0:
                err += (" - the boot loader refused the image: other key file, older security version, or built for another "
                        "device")
        except Exception as exc:                                         # noqa: BLE001
            err = f"{type(exc).__name__}: {exc}"
        if notifier.n > 0:                                               # the transfer had started: do not repeat blindly
            raise BootError(f"update failed during the transfer: {err}")
        if time.time() > t_end:
            raise BootError(f"no answer from the boot loader on {port} at {baud} baud ({err}). Is the boot loader running "
                            "(LED1 on)? Is the baud rate that of bootloader.X (460800)? Is the port free (disconnect X2Cscope)?")
        time.sleep(0.5)


def program_application(port: str, image: bytes, candidates=(), request: bool = True, baud: int = BOOT_BAUD, xbaud: int = 115200,
                        progress: Callable[[float], None] = lambda f: None, log: Callable[[str], None] = print,
                        keys=None, device: str = "", version: int = 0) -> bool:
    """the whole update over the UART: enter the boot loader (request to the identified running firmware, or the boot loader already
    waits), MDFU transfer, then check that the new application answers with its code CRC.  Returns that check; raises BootError.
    image: a plain image.  keys (secure_keys.KeySet) + device + version: it is encrypted and signed for a secured board."""
    boot_image.check_image(image)
    payload = image
    if keys is not None:
        import secure_image
        payload = secure_image.seal(image, keys, device, version)
        log(secure_image.describe(payload))
    if request:
        request_boot_identified(port, known_elfs(*candidates), xbaud, log)
    mdfu_update(port, baud, payload, progress, log)
    ok = verify_running(port, image, xbaud)
    want = boot_image.parse_header(image).get(boot_image.T_INTEGRITY)
    log(f"verified: the new firmware runs (code CRC 0x{want:08X} read back over X2Cscope)" if ok else
        "the new firmware does not answer X2Cscope yet (code CRC not read back) - check LED1 / reset the board")
    return ok


# ----------------------------------------------------------------------------------------- 3. programmer (first install)
def program_icsp(hex_path: str, log: Callable[[str], None] = print, erase: bool = True, timeout: int = 240,
                 device: Optional[str] = None, programmer: Optional[dict] = None) -> Tuple[bool, str]:
    """program a hex file with the command line programmer of MPLAB X IPE; device: ipecmd part name (default: the device
    bootloader.X is built for); programmer: {serial, name} of list_programmers() (default: a PKoB4)"""
    ipe = find_ipecmd()
    if ipe is None:
        return False, "MPLAB X IPE (ipecmd.exe) not found - install MPLAB X / IPE for programming"
    tool = f"-TS{programmer['serial']}" if programmer else "-TPPKOB4"
    cmd = [ipe, f"-P{device or icsp_device()}", tool, f"-F{hex_path}", "-M", "-OL", f"-OWDdsPIC33AK-MC_DFP,{DFP_VERSION},Microchip"]
    if not programmer or "pkob" in programmer["name"].lower():
        cmd.append("-OWT2.0.1881")                       # tool pack of the PKoB4; other tools: the installed default
    if erase:
        cmd.insert(5, "-E")
    log("programmer: " + " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=os.path.dirname(hex_path))
    out = (r.stdout + r.stderr).strip()
    ok = "Succeeded" in out and r.returncode == 0
    return ok, "\n".join(l for l in out.splitlines() if l.strip())[-1500:]


def program_boot_and_app(app_image: bytes, work_dir: str, log: Callable[[str], None] = print,
                         programmer: Optional[dict] = None) -> Tuple[bool, str]:
    """first installation: boot loader + application image as one hex, with a programmer"""
    bh = bootloader_hex()
    if not os.path.exists(bh):
        return False, f"boot loader hex not found: {bh} (build bootloader.X: GUI menu Options > First installation, VS Code, or python MC_tuner/mplab_project.py bootloader.X)"
    boot_image.check_image(app_image)
    os.makedirs(work_dir, exist_ok=True)
    out = os.path.join(work_dir, "unified.hex")
    boot_image.unified_hex(bh, app_image, out)
    log(f"unified hex (boot loader + application): {out}")
    return program_icsp(out, log, programmer=programmer)


def build_bootloader(log: Callable[[str], None] = print, timeout: int = 600) -> Tuple[bool, str]:
    """production build of bootloader.X (MPLAB VS Code project, headless: mplab_project.py, XC-DSC)"""
    proj = bootloader_project()
    if not mplab_project.is_project(proj):
        return False, f"{proj}: no MPLAB VS Code project (.vscode/bootloader.mplab.json)"
    log("building bootloader.X ...")
    ok, out = mplab_project.build(proj, log=log, timeout=timeout)
    return ok and os.path.exists(bootloader_hex()), out


# -------------------------------------------------------------------------------- 4. secured boot loader and application
def secure_bootloader_hex() -> str:
    return mplab_project.image_path(bootloader_project(), ".hex", conf="secure")


def build_secure_bootloader(keys, permanent: bool = False, log: Callable[[str], None] = print,
                            timeout: int = 900) -> Tuple[bool, str]:
    """configuration 'secure' of bootloader.X with the keys of `keys`.  Its hex holds the decryption key: wipe_secure_build()"""
    import secure_image
    proj = bootloader_project()
    secure_image.write_boot_headers(proj, keys, mplab_project.device(proj), permanent)
    log("building the encrypted boot loader ...")
    ok, out = mplab_project.build(proj, log=log, timeout=timeout, conf="secure", clean=True)
    return ok and os.path.exists(secure_bootloader_hex()), out


def wipe_secure_build() -> None:
    """remove everything on disk that contains the decryption key"""
    import secure_image
    proj = bootloader_project()
    secure_image.wipe_boot_secrets(proj)
    shutil.rmtree(os.path.dirname(secure_bootloader_hex()), ignore_errors=True)


def build_secure_application(proj: str, unlock_public: bytes, log: Callable[[str], None] = print,
                             timeout: int = 900) -> Tuple[bool, str, str]:
    """configuration 'secure' of an application project -> (ok, output, hex)"""
    import secure_image
    if not mplab_project.is_project(proj):
        return False, f"{proj}: no MPLAB VS Code project", ""
    try:
        hex_path = mplab_project.image_path(proj, ".hex", conf="secure")
    except mplab_project.ProjectError:
        return False, f"{proj} has no 'secure' configuration: generate the project again", ""
    secure_image.write_app_header(proj, unlock_public, mplab_project.device(proj))
    ok, out = mplab_project.build(proj, log=log, timeout=timeout, conf="secure")
    return ok and os.path.exists(hex_path), out, hex_path


def secure_unified_hex(boot_hex: str, image: bytes, sealed: bytes, version: int, out_path: str) -> None:
    """secured boot loader + plain application + its signed manifest + the version counter -> one hex for the programmer"""
    import secure_image
    mem = boot_image.read_hex(boot_hex)
    if any(boot_image.SECURE_ORIGIN <= a < boot_image.EXEC_END for a in mem):
        raise boot_image.ImageError("this is not the encrypted boot loader (data in the application region)")
    for i, b in enumerate(image):
        mem[boot_image.SECURE_ORIGIN + i] = b
    manifest = boot_image.SECURE_ORIGIN + boot_image.SECURE_LENGTH
    for i, b in enumerate(sealed[:secure_image.MANIFEST_SIZE]):
        mem[manifest + i] = b
    record = struct.pack("<IIII", version, version ^ 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF)
    for i, b in enumerate(record):
        mem[VERSION_PAGE + i] = b
    boot_image.write_hex(out_path, mem)


def program_secure(image: bytes, keys, version: int = 1, permanent: bool = False, log: Callable[[str], None] = print,
                   programmer: Optional[dict] = None) -> Tuple[bool, str]:
    """first installation of the secured system: build the boot loader with the keys, one hex with the application, erase and
    program the chip.  Nothing with the key stays on disk."""
    import secure_image
    sealed = secure_image.seal(image, keys, mplab_project.device(bootloader_project()), version)
    work_dir = tempfile.mkdtemp(prefix="mc_tuner_secure_")
    try:
        ok, out = build_secure_bootloader(keys, permanent, log)
        if not ok:
            return False, "build of the encrypted boot loader FAILED\n" + out[-1500:]
        unified = os.path.join(work_dir, "unified.hex")
        secure_unified_hex(secure_bootloader_hex(), image, sealed, version, unified)
        return program_icsp(unified, log, programmer=programmer)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        wipe_secure_build()


# ------------------------------------------------------------------------------------------------------------------ CLI
def _passphrase(confirm: bool = False) -> str:
    pw = os.environ.get("MC_TUNER_PASSPHRASE")
    if pw:
        return pw
    import getpass
    pw = getpass.getpass("passphrase of the key file: ")
    if confirm and getpass.getpass("again: ") != pw:
        raise BootError("the passphrases differ")
    return pw


def _secured_cli(a) -> int:
    import secure_image
    import secure_keys
    import secure_link

    def progress(f, last=[-1.0]):
        if f - last[0] >= 0.1 or f >= 1.0:
            print(f"  {f * 100:.0f} %")
            last[0] = f
    try:
        if a.cmd == "keygen":
            path = a.path or secure_keys.default_path()
            secure_keys.save(path, secure_keys.generate(), _passphrase(confirm=True))
            print(f"keys written: {path}\nBack this file up: without it (and the passphrase) secured boards cannot be updated.")
            return 0
        keys = secure_keys.load(a.keys, _passphrase())
        if a.cmd == "unlock":
            board = secure_link.unlock(a.port, keys, a.xbaud)
            print(f"unlocked (security version {board['version']}); locks again after 60 s without traffic")
            return 0
        if a.cmd == "update" and a.image.lower().endswith(".sbin"):
            with open(a.image, "rb") as fh:
                sealed = fh.read()
            image, _info = secure_image.unseal(sealed, keys)
            if not a.no_request:
                request_boot_identified(a.port, [], a.xbaud)
            mdfu_update(a.port, a.baud, sealed, progress)
            return 0 if verify_running(a.port, image, a.xbaud) else 2
        image, info = boot_image.load_image(a.image)
        print("image:", info)
        if a.cmd == "program":
            ok, out = program_secure(image, keys, a.security_version, a.permanent)
            print(out)
            return 0 if ok else 1
        ok = program_application(a.port, image, [a.elf], request=not a.no_request, baud=a.baud, xbaud=a.xbaud,
                                 progress=progress, keys=keys, device=mplab_project.device(bootloader_project()),
                                 version=a.security_version)
        return 0 if ok else 2
    except (secure_keys.KeyError_, secure_link.LinkError) as exc:
        print("ERROR:", exc)
        return 1


def main(argv=None) -> int:
    """python boot_update.py update  <app.hex|.bin> --port COM3 [--elf app.elf] [--no-request]   (MDFU over the UART)
       python boot_update.py program <app.hex|.bin>                                               (boot loader + app, programmer)
       python boot_update.py image   <app.hex> <out.bin>
    encrypted boot loader (passphrase: asked, or environment variable MC_TUNER_PASSPHRASE):
       python boot_update.py keygen  [key file]
       python boot_update.py program <secured app.hex> --keys K [--security-version N] [--permanent]
       python boot_update.py update  <secured app.hex|.sbin> --keys K [--security-version N] --port COM3
       python boot_update.py unlock  --keys K --port COM3"""
    import argparse
    ap = argparse.ArgumentParser(description=main.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("update")
    u.add_argument("image")
    u.add_argument("--port", default="COM3")
    u.add_argument("--baud", type=int, default=BOOT_BAUD)
    u.add_argument("--elf", default="", help="ELF of the running firmware (to find mcf.sys.bootRequest); the harness build and "
                                             "generated/*.X are tried as well - the right one is found by the code CRC")
    u.add_argument("--xbaud", type=int, default=115200, help="X2Cscope baud rate of the running firmware")
    u.add_argument("--no-request", action="store_true", help="the board already runs the boot loader")
    p = sub.add_parser("program")
    p.add_argument("image")
    for x in (u, p):
        x.add_argument("--keys", default="", help="key file of the encrypted boot loader (selects it)")
        x.add_argument("--security-version", type=int, default=1)
    p.add_argument("--permanent", action="store_true", help="IRREVERSIBLE: the chip can never be programmed with a programmer again")
    k = sub.add_parser("keygen")
    k.add_argument("path", nargs="?", default="")
    un = sub.add_parser("unlock")
    un.add_argument("--keys", required=True)
    un.add_argument("--port", default="COM3")
    un.add_argument("--xbaud", type=int, default=115200)
    i = sub.add_parser("image")
    i.add_argument("hex")
    i.add_argument("out")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "image":
            img, info = boot_image.load_image(a.hex)
            with open(a.out, "wb") as fh:
                fh.write(img)
            print(info)
            return 0
        if a.cmd in ("keygen", "unlock") or getattr(a, "keys", ""):
            return _secured_cli(a)
        img, info = boot_image.load_image(a.image)
        print("image:", info)
        if a.cmd == "program":
            ok, out = program_boot_and_app(img, os.path.join(tempfile.gettempdir(), "mc_tuner_boot"))
            print(out)
            return 0 if ok else 1
        last = [-1.0]

        def prog(f):
            if f - last[0] >= 0.1 or f >= 1.0:
                print(f"  {f * 100:.0f} %")
                last[0] = f
        # the running firmware is identified by its code CRC among --elf, the harness build and generated/*.X
        ok = program_application(a.port, img, [a.elf], request=not a.no_request, baud=a.baud, xbaud=a.xbaud, progress=prog)
        return 0 if ok else 2
    except (BootError, boot_image.ImageError) as exc:
        print("ERROR:", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
