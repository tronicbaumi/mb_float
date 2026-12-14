"""
boot_tab.py -- GUI window "Boot loader" (menu Settings): firmware update over the X2Cscope UART (MDFU) and first installation with a programmer

Mixin of MC_tuner.MainWindow (uses its port / baud / ELF controls, the connection, Job and the log).
  * Update firmware: requests the boot loader from the running firmware (X2Cscope), sends the application image with the MDFU
    protocol (460800 baud), the boot loader verifies and starts it.  Works for mb_float.X and for generated projects.
  * Program boot loader + application: first installation (or recovery) with the PKoB4 programmer through MPLAB X IPE's ipecmd.
"""
from __future__ import annotations

import os
import tempfile
import time

from PyQt5 import QtCore, QtWidgets

import boot_image
import boot_update
import mc_tuner_core as core


class _BootJob(QtCore.QThread):
    """background thread for the slow / blocking operations of this tab (serial transfer, programmer, make)"""
    done = QtCore.pyqtSignal(bool, str, object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(True, "", self.fn())
        except Exception as exc:                                              # noqa: BLE001
            self.done.emit(False, str(exc) if isinstance(exc, boot_update.BootError) else f"{type(exc).__name__}: {exc}", None)


class BootTabMixin:
    # ------------------------------------------------------------------------------------------------------------- UI
    def _build_boot_page(self):
        page = QtWidgets.QWidget()
        root = QtWidgets.QHBoxLayout(page)
        colA, colB = self._two_columns(root)
        root.addStretch(1)
        self._boot_job = None

        # ---- ELF of the self-commissioning firmware (used by Connect)
        g = QtWidgets.QGroupBox("Self-commissioning firmware ELF (read only)")
        gl = QtWidgets.QHBoxLayout(g)
        self.elf_browse.setFixedWidth(44)
        gl.addWidget(self.elf_edit, 1)
        gl.addWidget(self.elf_browse)
        colA.addWidget(g)

        # ---- image
        g = QtWidgets.QGroupBox("Application image")
        gl = QtWidgets.QGridLayout(g)
        self.b_image = QtWidgets.QLineEdit(boot_update.default_application_image())
        self.b_image.setToolTip("application .hex (the CRCs are computed here) or the .bin made by the post build step of the project")
        self.b_image.textChanged.connect(self._boot_check_image)
        b_browse = QtWidgets.QPushButton("Browse...")
        b_browse.clicked.connect(self._boot_browse)
        b_harness = QtWidgets.QPushButton("Harness build")
        b_harness.setToolTip("newest build of the self-commissioning firmware")
        b_harness.clicked.connect(lambda: self._boot_use(boot_update.default_application_image()))
        b_gen = QtWidgets.QPushButton("Generated project")
        b_gen.setToolTip("newest build of the project generated on the export tab")
        b_gen.clicked.connect(lambda: self._boot_use(boot_image.default_image_path(self._export_project_dir())))
        self.b_info = QtWidgets.QLabel("")
        self.b_info.setWordWrap(True)
        gl.addWidget(self.b_image, 0, 0, 1, 3)
        gl.addWidget(b_browse, 1, 0)
        gl.addWidget(b_harness, 1, 1)
        gl.addWidget(b_gen, 1, 2)
        gl.addWidget(self.b_info, 2, 0, 1, 3)
        colA.addWidget(g)

        # ---- update over UART
        g = QtWidgets.QGroupBox("Update firmware over the UART (boot loader on the board)")
        gl = QtWidgets.QGridLayout(g)
        self.b_baud = QtWidgets.QSpinBox()
        self.b_baud.setRange(9600, 3_000_000)
        self.b_baud.setValue(boot_update.BOOT_BAUD)
        self.b_baud.setToolTip("baud rate of the boot loader (bootloader.X: 460800); the application's X2Cscope uses the baud rate of the connection bar")
        self.b_request = QtWidgets.QCheckBox("Request the boot loader from the running firmware (X2Cscope)")
        self.b_request.setChecked(True)
        self.b_request.setToolTip("writes mcf.sys.bootRequest; uncheck when the board already runs the boot loader (LED1 on: no valid "
                                  "application, or the previous update did not finish)")
        self.b_update_btn = QtWidgets.QPushButton("Update firmware")
        self.b_update_btn.setStyleSheet("background:#2a7a3a;color:white;font-weight:bold;font-size:13px;padding:8px")
        self.b_update_btn.clicked.connect(self.do_boot_update)
        self.b_progress = QtWidgets.QProgressBar()
        self.b_progress.setRange(0, 1000)
        self.b_status = QtWidgets.QLabel("")
        self.b_status.setWordWrap(True)
        gl.addWidget(QtWidgets.QLabel("Boot loader baud"), 0, 0)
        gl.addWidget(self.b_baud, 0, 1)
        gl.addWidget(self.b_request, 1, 0, 1, 2)
        gl.addWidget(self.b_update_btn, 2, 0, 1, 2)
        gl.addWidget(self.b_progress, 3, 0, 1, 2)
        gl.addWidget(self.b_status, 4, 0, 1, 2)
        colA.addWidget(g)
        colA.addStretch(1)

        # ---- programmer
        g = QtWidgets.QGroupBox("First installation / recovery with the programmer (PKoB4, MPLAB X IPE)")
        gl = QtWidgets.QGridLayout(g)
        self.b_boot_hex = QtWidgets.QLabel("")
        self.b_boot_hex.setWordWrap(True)
        self.b_boot_hex.setStyleSheet("color:#9ab")
        self.b_build_boot_btn = QtWidgets.QPushButton("Build boot loader (bootloader.X)")
        self.b_build_boot_btn.clicked.connect(self.do_boot_build)
        self.b_prog_btn = QtWidgets.QPushButton("Program boot loader + application")
        self.b_prog_btn.setStyleSheet("background:#9a5a2a;color:white;font-weight:bold;padding:8px")
        self.b_prog_btn.setToolTip("erases the chip and programs the boot loader and the application image above (one hex, "
                                   "configuration words of the boot loader)")
        self.b_prog_btn.clicked.connect(self.do_boot_program)
        self.b_prog_status = QtWidgets.QLabel("")
        self.b_prog_status.setWordWrap(True)
        gl.addWidget(self.b_boot_hex, 0, 0)
        gl.addWidget(self.b_build_boot_btn, 1, 0)
        gl.addWidget(self.b_prog_btn, 2, 0)
        gl.addWidget(self.b_prog_status, 3, 0)
        colB.addWidget(g)

        g = QtWidgets.QGroupBox("How it works")
        gl = QtWidgets.QVBoxLayout(g)
        t = QtWidgets.QLabel(
            "<b>Memory map</b> (dsPIC33AK128MC106 and dsPIC33AK512MC510, device of bootloader.X: Hardware tab): boot loader 0x800000-0x805FFF, application 0x806000-0x81FFFF (header, CRC-32Q, "
            "interrupt vector table at 0x806080).<br><br>"
            "<b>Update</b>: the application is asked over X2Cscope (<code>mcf.sys.bootRequest = 0xB007</code>, only while no motor "
            "runs) to reset into the boot loader. The MDFU protocol then transfers the image over the same UART (460800 baud, "
            "about 4 s); the boot loader programs it, checks the CRC and starts it. The connection of this program is closed "
            "for the update - press <i>Connect</i> afterwards.<br><br>"
            "<b>First installation</b>: the boot loader itself has to be programmed once with the programmer, together with an "
            "application (one hex, erases the chip). Do not program an application hex of mb_float.X / a generated project with "
            "the programmer on its own: it would replace the boot loader's reset vector.<br><br>"
            "<b>A board without valid application</b> stays in the boot loader (LED1 on) and waits for an image: untick the "
            "request box and press <i>Update firmware</i>.<br><br>"
            "Applications and boot loader must be built from this repository version (<code>mdfu/</code>, identical configuration "
            "words in <code>config_bits.c</code>).")
        t.setWordWrap(True)
        t.setTextFormat(QtCore.Qt.RichText)
        gl.addWidget(t)
        colB.addWidget(g)
        colB.addStretch(1)
        self.boot_dlg = self._add_settings_page("Boot loader", page, (900, 580))
        self._boot_check_image()
        self._boot_refresh_hex()

    # ----------------------------------------------------------------------------------------------------- image helpers
    def _boot_browse(self):
        start = os.path.dirname(self.b_image.text()) or os.path.expanduser("~")
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self._dialog_parent(self.boot_dlg), "Application image", start,
                                                      "Application (*.hex *.bin);;All files (*)")
        if fn:
            self.b_image.setText(fn)

    def _boot_use(self, path: str):
        if path and os.path.exists(path):
            self.b_image.setText(path)
        else:
            self.b_info.setText("<span style='color:#e9a'>no build found - build the project first</span>")

    def _boot_check_image(self, *_):
        p = self.b_image.text().strip()
        if not p:
            self.b_info.setText("<span style='color:#e9a'>select the application .hex / .bin</span>")
            return None
        if not os.path.exists(p):
            self.b_info.setText("<span style='color:#e77'>file not found</span>")
            return None
        try:
            img, info = boot_image.load_image(p)
        except Exception as exc:                                             # noqa: BLE001
            self.b_info.setText(f"<span style='color:#e77'>{exc}</span>")
            return None
        self.b_info.setText(f"<span style='color:#7d7'>image OK</span>: {info}")
        return img

    def _boot_refresh_hex(self):
        h = boot_update.bootloader_hex()
        ok = os.path.exists(h)
        self.b_boot_hex.setText(f"boot loader hex: {h}" + ("" if ok else "  - <span style='color:#e9a'>not built yet</span>"))

    # ------------------------------------------------------------------------------------------------------------ running
    def _boot_busy(self, busy: bool):
        for w in (self.b_update_btn, self.b_prog_btn, self.b_build_boot_btn, self.tk_run_btn):
            w.setEnabled(not busy)
        self.connect_btn.setEnabled(not busy)

    def _boot_run(self, work, finished):
        job = _BootJob(work, self)
        self._boot_job = job
        self._boot_busy(True)

        def done(ok, msg, res):
            self._boot_busy(False)
            finished(ok, msg, res)
        job.done.connect(done)
        job.start()

    def do_boot_update(self):
        if self.sim_check.isChecked():
            QtWidgets.QMessageBox.information(self._dialog_parent(self.boot_dlg), "Boot loader", "Not available in the simulation.")
            return
        img = self._boot_check_image()
        if img is None:
            QtWidgets.QMessageBox.warning(self._dialog_parent(self.boot_dlg), "Boot loader", "Select a valid application image first.")
            return
        port = self.port_combo.currentText()
        if QtWidgets.QMessageBox.question(
                self._dialog_parent(self.boot_dlg), "Update firmware",
                f"Send the image to the board on {port}?\n\nThe motor must be stopped (the request is ignored while it runs). "
                "The connection to the board is closed for the update.") != QtWidgets.QMessageBox.Yes:
            return
        self._boot_start(self.b_image.text().strip(), img, self.b_request.isChecked())

    def _boot_start(self, image_path: str, img: bytes, request: bool, then=None):
        """loads `img` with the boot loader (request: ask the running firmware to enter it first);
        then(ok, verified, msg) is called at the end (turnkey: load the harness, then connect and run)"""
        port, baud = self.port_combo.currentText(), self.b_baud.value()
        be = self.backend if (self.connected and isinstance(self.backend, core.HardwareBackend)) else None
        tuner = self.tuner if be is not None else None
        xbaud = self.baud_spin.value()
        candidates = self._elf_candidates()                                  # ELFs the running firmware may belong to
        # leave the tuner connection: nobody else may use the serial line
        self.status_timer.stop()
        if self.poll_job is not None and self.poll_job.isRunning():
            self.poll_job.wait(3000)
        self._x2c_close_own()                                                # pyX2Cscope tab: own connection holds the port
        self._x2c_wait()
        log, prog = self.bridge.log.emit, self.bridge.boot_progress.emit
        self.b_progress.setValue(0)
        self.b_status.setText("working ...")

        def work():
            if request and be is not None:                                   # connected: the harness checked at connect
                if tuner is not None:
                    tuner.safe_state()
                try:
                    boot_update.request_boot(be, log)
                finally:                                                     # the port must be free for MDFU / the next try
                    try:
                        be.disconnect()
                    except Exception:                                        # noqa: BLE001
                        pass
                time.sleep(0.3)
            else:
                if be is not None:
                    be.disconnect()
                if request:                                                  # not connected: identify the running firmware first
                    boot_update.request_boot_identified(port, candidates, xbaud, log)
            boot_update.mdfu_update(port, baud, img, prog, log)
            return boot_update.verify_running(port, img, xbaud)

        def finished(ok, msg, res):
            self.backend = None
            self.tuner = None
            self._set_connected(False)
            if ok:
                self.b_progress.setValue(1000)
                stem = os.path.splitext(image_path)[0]
                self._running_elf = stem + ".elf" if os.path.exists(stem + ".elf") else ""
                self.b_status.setText("<span style='color:#7d7'>update finished - the new firmware runs (code CRC read back); press "
                                      "Connect</span>" if res else
                                      "<span style='color:#e9a'>update finished, but the new firmware did not answer X2Cscope yet</span>")
                self.append_log("firmware update finished" + (", new firmware verified" if res else ""))
                self._after_boot_load(image_path, bool(res))           # generated project: connect the pyX2Cscope tab
            else:
                self.b_status.setText(f"<span style='color:#e77'>{msg}</span>")
                self.append_log("firmware update FAILED: " + msg)
            if then is not None:
                then(ok, bool(res) if ok else False, msg)
        self._boot_run(work, finished)

    def do_boot_build(self):
        self.b_prog_status.setText("building ...")

        def work():
            return boot_update.build_bootloader(self.bridge.log.emit)

        def finished(ok, msg, res):
            self._boot_refresh_hex()
            if not ok:
                self.b_prog_status.setText(f"<span style='color:#e77'>{msg}</span>")
                return
            good, out = res
            mem = [l.strip() for l in out.splitlines() if "Total" in l and "memory used" in l]
            errs = [l for l in out.splitlines() if "error" in l.lower()][:4]
            if good:
                self.b_prog_status.setText("<span style='color:#7d7'>boot loader built</span><br>" + "<br>".join(mem))
            else:
                self.b_prog_status.setText("<span style='color:#e77'>build FAILED</span><br>" + "<br>".join(errs or [out[-300:]]))
        self._boot_run(work, finished)

    def do_boot_program(self):
        img = self._boot_check_image()
        if img is None:
            QtWidgets.QMessageBox.warning(self._dialog_parent(self.boot_dlg), "Boot loader", "Select a valid application image first.")
            return
        if not os.path.exists(boot_update.bootloader_hex()):
            QtWidgets.QMessageBox.warning(self._dialog_parent(self.boot_dlg), "Boot loader", "The boot loader is not built yet: press 'Build boot loader'.")
            return
        if QtWidgets.QMessageBox.question(
                self._dialog_parent(self.boot_dlg), "Program boot loader + application",
                "This ERASES the chip and programs the boot loader and the application image with the programmer (PKoB4).\n\n"
                "The motor power must be off. Continue?") != QtWidgets.QMessageBox.Yes:
            return
        work_dir = os.path.join(tempfile.gettempdir(), "mc_tuner_boot")
        self.b_prog_status.setText("programming ...")
        log = self.bridge.log.emit

        def work():
            return boot_update.program_boot_and_app(img, work_dir, log)

        def finished(ok, msg, res):
            if not ok:
                self.b_prog_status.setText(f"<span style='color:#e77'>{msg}</span>")
                return
            good, out = res
            tail = "<br>".join(out.splitlines()[-3:])
            if good:
                self.b_prog_status.setText("<span style='color:#7d7'>programmed</span> - the application runs behind the boot loader "
                                           "(press Connect)<br>" + tail)
                self.append_log("boot loader + application programmed")
            else:
                self.b_prog_status.setText("<span style='color:#e77'>programming FAILED</span><br>" + tail)
                self.append_log("programming FAILED: " + out[-300:])
        self._boot_run(work, finished)
