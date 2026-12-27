"""
srv_boot.py -- engine methods of the tab(s) Boot loader
(mixin of mc_tuner_server.Server; PyQt GUI: boot_tab.py).

  * Update firmware: requests the boot loader from the running firmware (X2Cscope), sends the application image with the
    MDFU protocol (460800 baud), the boot loader verifies and starts it.  The tuner connection is closed for it (event
    connected false); progress: event boot_progress (0 ... 1).  Runs as THE job (it uses the serial line).
  * Build boot loader / Program boot loader + application (programmer, MPLAB X IPE; web GUI: menu Options > First
    installation): no serial line, they run beside the tuner jobs (one boot operation at a time), as in the PyQt GUI.
    Program without an image = boot loader + the mb_float firmware (each built first when it is missing).
"""
from __future__ import annotations

import glob
import json
import os
import tempfile
import threading
import time
from typing import Optional

import boot_image
import boot_update
import mc_tuner_core as core
from srv_common import SETTINGS_FILE, RpcError, is_harness_elf


def _err_text(exc: Exception) -> str:
    """as boot_tab._BootJob: the text of a BootError, else the type and the text"""
    return str(exc) if isinstance(exc, (boot_update.BootError, RpcError)) else f"{type(exc).__name__}: {exc}"


class BootMixin:
    def init_boot(self):
        self._boot_lock = threading.Lock()             # one boot operation at a time (update, build, program)

    # ---------------------------------------------------------------------------------------------- helpers
    @staticmethod
    def _boot_export_project_dir(project_dir: str = "") -> str:
        """the project of the export tab (<xdir>/<xname>.X): given by the GUI, else from the settings file"""
        if project_dir:
            return project_dir
        try:
            with open(SETTINGS_FILE) as fh:
                s = json.load(fh)
            if s.get("xdir") and s.get("xname"):
                return os.path.join(str(s["xdir"]).strip(), str(s["xname"]).strip() + ".X")
        except Exception:                                              # noqa: BLE001
            pass
        return ""

    def _boot_candidates(self, elf: str = "", project_dir: str = "") -> list:
        """ELFs the firmware on the chip may belong to: the connection's, the one loaded last, the export project, the
        harness, generated/*.X (MC_tuner.py _elf_candidates)"""
        extra = [elf, self.running_elf]
        d = self._boot_export_project_dir(project_dir)
        if d:
            extra += sorted(glob.glob(os.path.join(d, "out", "*", "*.elf")))
        return boot_update.known_elfs(*extra)

    @staticmethod
    def _boot_image(path: str):
        """(image bytes or None, {tone, text}) - boot_tab _boot_check_image"""
        p = (path or "").strip()
        if not p:
            return None, {"tone": "warn", "text": "select the application .hex / .bin"}
        if not os.path.exists(p):
            return None, {"tone": "bad", "text": "file not found"}
        try:
            img, info = boot_image.load_image(p)
        except Exception as exc:                                       # noqa: BLE001
            return None, {"tone": "bad", "text": str(exc)}
        return img, {"tone": "good", "text": f"image OK: {info}"}

    @staticmethod
    def _boot_hex() -> dict:
        h = boot_update.bootloader_hex()
        return {"path": h, "built": os.path.exists(h)}

    # ---------------------------------------------------------------------------------------------- RPC: image
    def m_boot_info(self, image: Optional[str] = None):
        """start-up of the tab: image = the saved boot_image (used when it exists, else the harness build) ->
        {image, check, harness, hex, baud}"""
        harness = boot_update.default_application_image()
        img = image if image and os.path.exists(image) else harness
        return dict(image=img or "", check=self._boot_image(img)[1], harness=harness or "", hex=self._boot_hex(),
                    baud=boot_update.BOOT_BAUD)

    def m_boot_check_image(self, image: str):
        return self._boot_image(image)[1]

    def m_boot_harness_image(self):
        """'Harness build': the newest build of mb_float.X ('' = not built)"""
        p = boot_update.default_application_image()
        return p if p and os.path.exists(p) else ""

    def m_boot_generated_image(self, project_dir: str = ""):
        """'Generated project': the newest build of the export tab's project ('' = not built)"""
        d = self._boot_export_project_dir(project_dir)
        p = boot_image.default_image_path(d) if d else ""
        return p if p and os.path.exists(p) else ""

    def m_boot_hex(self):
        return self._boot_hex()

    # ---------------------------------------------------------------------------------------------- RPC: update
    def m_boot_update(self, port: str, image: str, request: bool = True, baud: int = boot_update.BOOT_BAUD,
                      xbaud: int = 115200, elf: str = "", project_dir: str = "", sim: bool = False):
        """loads the image with the boot loader (request: ask the running firmware to enter it first); the connection is
        closed for it.  -> {verified}: the new firmware answers with its code CRC.  Failure: RpcError (logged)."""
        if sim:
            raise RpcError("Not available in the simulation.")
        image = (image or "").strip()
        if not os.path.exists(image) and (not image or is_harness_elf(image)) and hasattr(self, "ensure_harness"):
            image = self.ensure_harness("the firmware update loads it")    # the harness is not built yet: build it first
        img, chk = self._boot_image(image)
        if img is None:
            raise RpcError("Select a valid application image first.")
        if self.busy:
            raise RpcError("busy - wait for the current operation or press STOP")
        if not self._boot_lock.acquire(blocking=False):
            raise RpcError("busy - a boot loader operation runs")
        try:
            candidates = self._boot_candidates(elf, project_dir)
            if hasattr(self, "x2c_close_own"):
                self.x2c_close_own()                                   # the pyX2Cscope tab's own connection holds the port
            be = self.backend if (self.connected and isinstance(self.backend, core.HardwareBackend)) else None
            tuner = self.tuner if be is not None else None
            if self.connected and be is None:                          # (simulator) nothing on the line: just disconnect
                self.m_disconnect()
            if be is not None:                                         # leave the tuner connection: the job owns the line now
                self.connected = False
                self.backend = self.tuner = None
                self.emit("connected", False)
            log = self.log

            def work():
                if request and be is not None:                         # connected: the harness was checked at connect
                    if tuner is not None:
                        tuner.safe_state()
                    try:
                        boot_update.request_boot(be, log)
                    finally:                                           # the port must be free for MDFU / the next try
                        try:
                            be.disconnect()
                        except Exception:                              # noqa: BLE001
                            pass
                    time.sleep(0.3)
                else:
                    if be is not None:
                        be.disconnect()
                    if request:                                        # not connected: identify the running firmware first
                        boot_update.request_boot_identified(port, candidates, int(xbaud), log)
                boot_update.mdfu_update(port, int(baud), img, lambda f: self.emit("boot_progress", f), log)
                return boot_update.verify_running(port, img, int(xbaud))
            self.emit("boot_progress", 0.0)
            try:
                res = self.job(work, cancel_reset=False)
            except Exception as exc:                                   # BootError, PortBusy, RpcError (busy) ...
                if isinstance(exc, RpcError) and exc.logged:
                    raise
                msg = _err_text(exc)
                self.log("firmware update FAILED: " + msg)
                raise RpcError(msg, logged=True) from None
            self.emit("boot_progress", 1.0)
            stem = os.path.splitext(image.strip())[0]
            self.running_elf = stem + ".elf" if os.path.exists(stem + ".elf") else ""
            self.log("firmware update finished" + (", new firmware verified" if res else ""))
            return {"verified": bool(res), "image": image}
        finally:
            self._boot_lock.release()

    # ---------------------------------------------------------------------------------------------- RPC: programmer
    def m_boot_build(self):
        """Build boot loader (bootloader.X) -> {ok, lines}; the build output goes to the log"""
        if not self._boot_lock.acquire(blocking=False):
            raise RpcError("busy - a boot loader operation runs")
        try:
            try:
                good, out = boot_update.build_bootloader(self.log)
            except Exception as exc:                                   # noqa: BLE001
                raise RpcError(_err_text(exc)) from None
            if good:
                lines = [ln.strip() for ln in out.splitlines() if "Total" in ln and "memory used" in ln]
            else:
                lines = [ln for ln in out.splitlines() if "error" in ln.lower()][:4] or [out[-300:]]
            return {"ok": bool(good), "lines": lines, "hex": self._boot_hex()}
        finally:
            self._boot_lock.release()

    def m_boot_programmers(self):
        """the Microchip programmers / debuggers plugged in -> [{serial, name}]"""
        return boot_update.list_programmers()

    def m_boot_program(self, image: str = "", programmer: str = ""):
        """Program boot loader + application (first installation, GUI menu Options): erases the chip, programs one hex with
        a programmer (MPLAB X IPE ipecmd; programmer: serial number of one of boot.programmers, '' = a PKoB4).
        image '' = the mb_float firmware (tuner harness; built first when it
        is missing); a boot loader that is not built yet is built first.
        -> {ok, lines (the last lines of the programmer output), image, hex}"""
        image = (image or "").strip()
        if not image and hasattr(self, "ensure_harness"):
            image = self.ensure_harness("the first installation programs it")
        img, _chk = self._boot_image(image)
        if img is None:
            raise RpcError("Select a valid application image first.")
        tool = None
        if programmer:                                          # before anything is built or erased
            tool = next((p for p in boot_update.list_programmers() if p["serial"] == programmer), None)
            if tool is None:
                raise RpcError(f"the selected programmer (serial number {programmer}) is not connected")
        if not self._boot_lock.acquire(blocking=False):
            raise RpcError("busy - a boot loader operation runs")
        try:
            if not os.path.exists(boot_update.bootloader_hex()):
                self.log("the boot loader bootloader.X is not built - building it first ...")
                try:
                    good, out = boot_update.build_bootloader(self.log)
                except Exception as exc:                               # noqa: BLE001
                    raise RpcError(_err_text(exc)) from None
                if not good:
                    errs = [ln for ln in out.splitlines() if "error" in ln.lower()][:4] or [out[-300:]]
                    self.log("boot loader build FAILED")
                    return {"ok": False, "lines": ["boot loader build FAILED"] + errs, "image": image, "hex": self._boot_hex()}
            work_dir = os.path.join(tempfile.gettempdir(), "mc_tuner_boot")
            try:
                good, out = boot_update.program_boot_and_app(img, work_dir, self.log, programmer=tool)
            except Exception as exc:                                   # noqa: BLE001
                raise RpcError(_err_text(exc)) from None
            if good:
                self.log("boot loader + application programmed")
            else:
                self.log("programming FAILED: " + out[-300:])
            return {"ok": bool(good), "lines": out.splitlines()[-3:], "image": image, "hex": self._boot_hex()}
        finally:
            self._boot_lock.release()
