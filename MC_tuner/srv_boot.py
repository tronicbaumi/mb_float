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
import mplab_project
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
    def _secure_modules():
        try:
            import secure_image
            import secure_keys
            import secure_link
        except ImportError as exc:
            raise RpcError(f"the encrypted boot loader needs the Python package 'cryptography' (pip install cryptography): {exc}") from None
        return secure_image, secure_keys, secure_link

    def _secure_load_keys(self, secure: dict):
        """{keys, passphrase} -> KeySet; the passphrase is used here and nowhere stored or logged"""
        _si, sk, _sl = self._secure_modules()
        try:
            return sk.load(str(secure.get("keys") or ""), str(secure.get("passphrase") or ""))
        except sk.KeyError_ as exc:
            raise RpcError(str(exc)) from None

    def _secure_build_app(self, proj: str, keys_path: str) -> str:
        """configuration 'secure' of an application project (needs the public unlock key only) -> its hex"""
        _si, sk, _sl = self._secure_modules()
        try:
            public = sk.public_keys(keys_path)["unlock"]
        except sk.KeyError_ as exc:
            raise RpcError(str(exc)) from None
        if not self._boot_lock.acquire(blocking=False):
            raise RpcError("busy - a boot loader operation runs")
        try:
            good, out, hex_path = boot_update.build_secure_application(proj, public, self.log)
        except Exception as exc:                                       # noqa: BLE001
            raise RpcError(_err_text(exc)) from None
        finally:
            self._boot_lock.release()
        if not good:
            errs = [ln for ln in out.splitlines() if "error" in ln.lower()][:4] or [out[-300:]]
            self.log("secured build FAILED: " + " | ".join(errs))
            raise RpcError("secured build FAILED - see the log", logged=True)
        return hex_path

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

    def m_boot_check_image(self, image: str, secure: bool = False):
        """secure: the 'Encrypted boot loader' box - the image must be of the same kind"""
        p = (image or "").strip()
        if secure and p.lower().endswith(".sbin"):
            si, _sk, _sl = self._secure_modules()
            try:
                with open(p, "rb") as fh:
                    return {"tone": "good", "text": "image OK: " + si.describe(fh.read())}
            except (OSError, boot_image.ImageError) as exc:
                return {"tone": "bad", "text": str(exc)}
        img, chk = self._boot_image(p)
        if img is None:
            return chk
        linked_secured = len(img) == boot_image.SECURE_LENGTH
        if secure and not linked_secured:
            return {"tone": "bad", "text": "this application is built for the plain boot loader - press 'Harness build' or "
                                           "'Generated project' to build it for the encrypted one"}
        if linked_secured and not secure:
            return {"tone": "bad", "text": "this application is built for the encrypted boot loader - tick 'Encrypted boot loader'"}
        return chk

    def m_boot_harness_image(self, secure: bool = False, keys: str = ""):
        """'Harness build': the newest build of mb_float.X ('' = not built).  secure: built now for the encrypted boot loader"""
        if secure:
            return self._secure_build_app(os.path.normpath(os.path.join(boot_update.HERE, "..", "mb_float.X")), keys)
        p = boot_update.default_application_image()
        return p if p and os.path.exists(p) else ""

    def m_boot_generated_image(self, project_dir: str = "", secure: bool = False, keys: str = ""):
        """'Generated project': the newest build of the export tab's project ('' = not built).  secure: built now for the
        encrypted boot loader"""
        d = self._boot_export_project_dir(project_dir)
        if secure:
            return self._secure_build_app(d, keys) if d and os.path.isdir(d) else ""
        p = boot_image.default_image_path(d) if d else ""
        return p if p and os.path.exists(p) else ""

    def m_boot_hex(self):
        return self._boot_hex()

    # ---------------------------------------------------------------------------------------------- RPC: encrypted boot loader
    def m_secure_keys_info(self, keys: str = ""):
        """-> {default, path, exists, valid, error}"""
        _si, sk, _sl = self._secure_modules()
        path = (keys or "").strip() or sk.default_path()
        res = {"default": sk.default_path(), "path": path, "exists": os.path.isfile(path), "valid": False, "error": ""}
        if res["exists"]:
            try:
                sk.public_keys(path)
                res["valid"] = True
            except sk.KeyError_ as exc:
                res["error"] = str(exc)
        return res

    def m_secure_keygen(self, path: str, passphrase: str):
        """a new key file (never overwrites one)"""
        _si, sk, _sl = self._secure_modules()
        try:
            sk.save(path, sk.generate(), passphrase)
        except (sk.KeyError_, OSError) as exc:
            raise RpcError(str(exc)) from None
        self.log(f"keys of the encrypted boot loader written: {path} - back this file up")
        return {"path": path}

    def m_secure_backup(self, keys: str, target: str):
        """copy of the (passphrase protected) key file"""
        import shutil
        _si, sk, _sl = self._secure_modules()
        try:
            sk.public_keys(keys)
            if os.path.exists(target):
                raise RpcError(f"{target} exists already: choose another name")
            shutil.copyfile(keys, target)
        except (sk.KeyError_, OSError) as exc:
            raise RpcError(str(exc)) from None
        self.log(f"key file copied to {target}")
        return {"path": target}

    def m_secure_state(self, port: str, baud: int = 115200):
        """what the board's application says: {answer: false} (plain firmware, boot loader or nothing) or
        {answer: true, locked, version}"""
        if self.connected:
            raise RpcError("disconnect first (the port is in use)")
        board = boot_update.secured_info(port, int(baud))
        if board is None:
            return {"answer": False}
        return {"answer": True, "locked": board["locked"], "version": board["version"]}

    def m_secure_unlock(self, port: str, keys: str, passphrase: str, baud: int = 115200):
        """unlock X2Cscope of a secured board (until a reset or 60 s without traffic)"""
        _si, _sk, sl = self._secure_modules()
        key_set = self._secure_load_keys({"keys": keys, "passphrase": passphrase})
        try:
            board = sl.unlock(port, key_set, int(baud))
        except sl.LinkError as exc:
            raise RpcError(str(exc)) from None
        self.log(f"secured board unlocked (security version {board['version']})")
        return {"version": board["version"]}

    # ---------------------------------------------------------------------------------------------- RPC: update
    def m_boot_update(self, port: str, image: str, request: bool = True, baud: int = boot_update.BOOT_BAUD,
                      xbaud: int = 115200, elf: str = "", project_dir: str = "", sim: bool = False,
                      secure: Optional[dict] = None):
        """loads the image with the boot loader (request: ask the running firmware to enter it first); the connection is
        closed for it.  -> {verified}: the new firmware answers with its code CRC.  Failure: RpcError (logged)."""
        if sim:
            raise RpcError("Not available in the simulation.")
        image = (image or "").strip()
        payload = None
        if secure:                                             # {keys, passphrase, version}: encrypted boot loader
            img, payload = self._secure_payload(image, secure)
        else:
            if not os.path.exists(image) and (not image or is_harness_elf(image)) and hasattr(self, "ensure_harness"):
                image = self.ensure_harness("the firmware update loads it")    # the harness is not built yet: build it first
            img, chk = self._boot_image(image)
            if img is None:
                raise RpcError("Select a valid application image first.")
            if len(img) == boot_image.SECURE_LENGTH:
                raise RpcError("this application is built for the encrypted boot loader - tick 'Encrypted boot loader'")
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
                boot_update.mdfu_update(port, int(baud), payload or img, lambda f: self.emit("boot_progress", f), log)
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
    def _secure_payload(self, image: str, secure: dict):
        """(plain image, .sbin) of the file the tab names: a secured application hex / bin, or a finished .sbin"""
        si, _sk, _sl = self._secure_modules()
        keys = self._secure_load_keys(secure)
        device = mplab_project.device(boot_update.bootloader_project())
        try:
            if image.lower().endswith(".sbin"):
                with open(image, "rb") as fh:
                    payload = fh.read()
                return si.unseal(payload, keys)[0], payload
            img, _chk = self._boot_image(image)
            if img is None:
                raise RpcError("Select a valid application image first.")
            payload = si.seal(img, keys, device, int(secure.get("version", 1)))
        except (OSError, boot_image.ImageError) as exc:
            raise RpcError(str(exc)) from None
        self.log(si.describe(payload))
        return img, payload

    def m_boot_build(self, secure: Optional[dict] = None):
        """Build boot loader (bootloader.X) -> {ok, lines}; the build output goes to the log.  secure: {keys, passphrase}, a
        check build of the encrypted one - nothing with the key stays on disk (programming builds it again)"""
        keys = self._secure_load_keys(secure) if secure else None
        if not self._boot_lock.acquire(blocking=False):
            raise RpcError("busy - a boot loader operation runs")
        try:
            try:
                if keys is None:
                    good, out = boot_update.build_bootloader(self.log)
                else:
                    try:
                        good, out = boot_update.build_secure_bootloader(keys, log=self.log)
                    finally:
                        boot_update.wipe_secure_build()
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

    def m_boot_program(self, image: str = "", programmer: str = "", secure: Optional[dict] = None, permanent: str = ""):
        """Program boot loader + application (first installation, GUI menu Options): erases the chip, programs one hex with
        a programmer (MPLAB X IPE ipecmd; programmer: serial number of one of boot.programmers, '' = a PKoB4).
        image '' = the mb_float firmware (tuner harness; built first when it
        is missing); a boot loader that is not built yet is built first.
        -> {ok, lines (the last lines of the programmer output), image, hex}
        secure: {keys, passphrase, version} - encrypted boot loader; permanent: the word PERMANENT disables programming with a
        programmer for good"""
        image = (image or "").strip()
        keys = None
        if secure:
            if permanent not in ("", "PERMANENT"):
                raise RpcError("the permanent lock was not confirmed")
            keys = self._secure_load_keys(secure)                  # wrong passphrase: before anything is built
            if not image:
                image = self.m_boot_harness_image(True, str(secure.get("keys") or ""))
        elif not image and hasattr(self, "ensure_harness"):
            image = self.ensure_harness("the first installation programs it")
        img, _chk = self._boot_image(image)
        if img is None:
            raise RpcError("Select a valid application image first.")
        if (len(img) == boot_image.SECURE_LENGTH) != bool(secure):
            raise RpcError("the application image and 'Encrypted boot loader' do not match: build the image again")
        tool = None
        if programmer:                                          # before anything is built or erased
            tool = next((p for p in boot_update.list_programmers() if p["serial"] == programmer), None)
            if tool is None:
                raise RpcError(f"the selected programmer (serial number {programmer}) is not connected")
        if not self._boot_lock.acquire(blocking=False):
            raise RpcError("busy - a boot loader operation runs")
        try:
            if keys is not None:
                try:
                    good, out = boot_update.program_secure(img, keys, int(secure.get("version", 1)), permanent == "PERMANENT",
                                                           self.log, programmer=tool)
                except Exception as exc:                               # noqa: BLE001
                    raise RpcError(_err_text(exc)) from None
                self.log("encrypted boot loader + application programmed" if good else "programming FAILED: " + out[-300:])
                return {"ok": bool(good), "lines": out.splitlines()[-3:], "image": image, "hex": self._boot_hex()}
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
