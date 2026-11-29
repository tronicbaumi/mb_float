"""
boot_update.py -- firmware update over the X2Cscope UART with the boot loader (bootloader.X, MDFU protocol)

  1. request_boot()    the running application (mb_float.X or a generated project) is asked over X2Cscope to reset into the boot
                       loader: mcf.sys.bootRequest = 0xB007 (only honoured while no motor runs)
  2. mdfu_update()     the update image (boot_image.py) is sent with the MDFU protocol (pymdfu, UART, 460800 baud); the boot loader
                       programs the executable region 0x806000 - 0x81FFFF, verifies the CRC and starts the new application
  3. program_icsp()    first installation: boot loader + application as one hex with a programmer (MPLAB X ipecmd, PKoB4)
"""
from __future__ import annotations

import glob
import os
import subprocess
import sys
import time
from typing import Callable, Optional, Tuple

import boot_image
import fw_source

HERE = fw_source.HERE
BOOT_REQUEST_VAR = "mcf.sys.bootRequest"
BOOT_REQUEST_KEY = 0xB007
BOOT_BAUD = 460800                       # UART1 of bootloader.X (mcc_generated_files/uart/src/uart1.c, U1BRG)
DFP_VERSION = "1.6.272"
DEVICE = "33AK128MC106"


class BootError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------------------- files
def bootloader_project() -> str:
    return os.path.normpath(os.path.join(HERE, "..", "bootloader.X"))


def bootloader_hex() -> str:
    """the boot loader build: bootloader.X/dist/default/production/bootloader.X.production.hex (or bundled next to the program)"""
    cands = [os.path.join(bootloader_project(), "dist", "default", "production", "bootloader.X.production.hex"),
             os.path.join(HERE, "bootloader", "bootloader.X.production.hex"),
             os.path.join(getattr(sys, "_MEIPASS", HERE), "bootloader", "bootloader.X.production.hex")]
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


# --------------------------------------------------------------------------------------------- 1. enter the boot loader
def request_boot(backend, log: Callable[[str], None] = print) -> None:
    """write the boot request key over X2Cscope (backend: pi_tuner_core.HardwareBackend, connected).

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


# ---------------------------------------------------------------------------------------------------- 2. MDFU transfer
def mdfu_update(port: str, baud: int, image: bytes, progress: Callable[[float], None] = lambda f: None,
                log: Callable[[str], None] = print, wait_s: float = 6.0, retries: int = 5) -> None:
    """send the update image to the boot loader on `port`; retries the session start for wait_s seconds (the boot loader needs a
    moment after the reset).  Raises BootError."""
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

    t_end = time.time() + wait_s
    attempt = 0
    while True:
        attempt += 1
        notifier = Notifier()
        try:
            mac = MacSerialPort(port, baud)
            mdfu = Mdfu(UartTransport(mac=mac), retries=retries)
            log(f"MDFU: {len(image)} bytes to {port} at {baud} baud (attempt {attempt})")
            mdfu.run_upgrade(image, notifier=notifier)
            progress(1.0)
            log("MDFU: update finished, the boot loader verifies the image and starts the application")
            return
        except MacError as exc:                                          # port busy / not there
            err = f"serial port {port}: {exc}"
        except MdfuUpdateError as exc:
            err = str(exc)
        except Exception as exc:                                         # noqa: BLE001
            err = f"{type(exc).__name__}: {exc}"
        if notifier.n > 0:                                               # the transfer had started: do not repeat blindly
            raise BootError(f"update failed during the transfer: {err}")
        if time.time() > t_end:
            raise BootError(f"no answer from the boot loader on {port} at {baud} baud ({err}). Is the boot loader running "
                            "(LED1 on)? Is the baud rate that of bootloader.X (460800)? Is the port free (disconnect X2Cscope)?")
        time.sleep(0.5)


# ----------------------------------------------------------------------------------------- 3. programmer (first install)
def program_icsp(hex_path: str, log: Callable[[str], None] = print, erase: bool = True, timeout: int = 240) -> Tuple[bool, str]:
    """program a hex file with the MPLAB X command line programmer (PKoB4 on the board)"""
    ipe = find_ipecmd()
    if ipe is None:
        return False, "MPLAB X (ipecmd.exe) not found"
    cmd = [ipe, f"-P{DEVICE}", "-TPPKOB4", f"-F{hex_path}", "-M", "-OL", f"-OWDdsPIC33AK-MC_DFP,{DFP_VERSION},Microchip", "-OWT2.0.1881"]
    if erase:
        cmd.insert(5, "-E")
    log("programmer: " + " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=os.path.dirname(hex_path))
    out = (r.stdout + r.stderr).strip()
    ok = "Succeeded" in out and r.returncode == 0
    return ok, "\n".join(l for l in out.splitlines() if l.strip())[-1500:]


def program_boot_and_app(app_image: bytes, work_dir: str, log: Callable[[str], None] = print) -> Tuple[bool, str]:
    """first installation: boot loader + application image as one hex, with a programmer"""
    bh = bootloader_hex()
    if not os.path.exists(bh):
        return False, f"boot loader hex not found: {bh} (build bootloader.X in MPLAB X, or: sh pi_tuner/dev/build_bootloader.sh)"
    boot_image.check_image(app_image)
    os.makedirs(work_dir, exist_ok=True)
    out = os.path.join(work_dir, "unified.hex")
    boot_image.unified_hex(bh, app_image, out)
    log(f"unified hex (boot loader + application): {out}")
    return program_icsp(out, log)


def build_bootloader(log: Callable[[str], None] = print, timeout: int = 600) -> Tuple[bool, str]:
    """make bootloader.X (MPLAB X make, XC-DSC); the makefiles are generated first when they are missing"""
    import fw_export
    proj = bootloader_project()
    if not os.path.exists(os.path.join(proj, "nbproject", "configurations.xml")):
        return False, f"{proj} not found"
    make = fw_export.find_make()
    if make is None:
        return False, "MPLAB X (make.exe) not found"
    if not os.path.exists(os.path.join(proj, "nbproject", "Makefile-default.mk")):
        gen = fw_export.find_prj_makefiles_generator()
        if gen is None:
            return False, "MPLAB X (prjMakefilesGenerator) not found: open bootloader.X in MPLAB X once"
        subprocess.run(["cmd", "/c", gen, f"{proj}@default"], capture_output=True, text=True, timeout=180)
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(make) + os.pathsep + env.get("PATH", "")
    log("building bootloader.X ...")
    r = subprocess.run([make, "-f", "Makefile", "CONF=default", "-j8"], cwd=proj, capture_output=True, text=True, timeout=timeout, env=env)
    out = r.stdout + r.stderr
    return r.returncode == 0 and os.path.exists(bootloader_hex()), out


# ------------------------------------------------------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    """python boot_update.py update  <app.hex|.bin> --port COM3 [--elf app.elf] [--no-request]   (MDFU over the UART)
       python boot_update.py program <app.hex|.bin>                                               (boot loader + app, programmer)
       python boot_update.py image   <app.hex> <out.bin>"""
    import argparse
    ap = argparse.ArgumentParser(description=main.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("update")
    u.add_argument("image")
    u.add_argument("--port", default="COM3")
    u.add_argument("--baud", type=int, default=BOOT_BAUD)
    u.add_argument("--elf", default="", help="ELF of the running firmware (to find mcf.sys.bootRequest)")
    u.add_argument("--xbaud", type=int, default=115200, help="X2Cscope baud rate of the running firmware")
    u.add_argument("--no-request", action="store_true", help="the board already runs the boot loader")
    p = sub.add_parser("program")
    p.add_argument("image")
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
        img, info = boot_image.load_image(a.image)
        print("image:", info)
        if a.cmd == "program":
            import tempfile
            ok, out = program_boot_and_app(img, os.path.join(tempfile.gettempdir(), "pi_tuner_boot"))
            print(out)
            return 0 if ok else 1
        if not a.no_request:
            import pi_tuner_core as core
            if not a.elf:
                raise BootError("--elf <firmware elf> is needed to request the boot loader (or use --no-request)")
            be = core.HardwareBackend(a.port, a.elf, a.xbaud, core.SafetyLimits())
            be.connect()
            request_boot(be)
            try:
                be.disconnect()
            except Exception:                                                  # noqa: BLE001
                pass
            time.sleep(0.3)
        last = [-1.0]

        def prog(f):
            if f - last[0] >= 0.1 or f >= 1.0:
                print(f"  {f * 100:.0f} %")
                last[0] = f
        mdfu_update(a.port, a.baud, img, prog)
        return 0
    except (BootError, boot_image.ImageError) as exc:
        print("ERROR:", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
