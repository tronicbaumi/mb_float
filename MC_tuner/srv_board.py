"""
srv_board.py -- engine methods of the tab(s) Board editor and the Hardware tab next to the motor data
(mixin of mc_tuner_server.Server; PyQt GUI: board_tab.py, MC_tuner.py _build_hardware_tab / do_hw_*).

Board editor: the document (board_model.BoardDoc) lives here.  Every action returns the whole view of the editor
(_be_view: the data, the texts of the fields, what each resource field can select now and why its value is not possible,
checks, YAML, pin usage, op-amps), the GUI (webgui/src/tabs/board.svelte.js) only draws it - like _be_refresh of the
PyQt tab after every commit.

Hardware: the board list (hardware/boards + custom files), the check of the selected board, "applied?" (does mb_float.X /
bootloader.X build for it) and Apply to firmware (+ build).  The custom file list and the selection are kept by the GUI
(settings keys hw_custom / hw_board) and sent with the calls.

Test hook: MC_TUNER_FW_ROOT=<dir> with copies of mb_float.X and bootloader.X - Apply rewrites those instead of the
projects of the repository (test_server_board_sim.py).
"""
from __future__ import annotations

import copy
import math
import os
import re
import tempfile
import threading
from typing import Optional

import board_model as bm
import hardware
from srv_common import RpcError

_FW_ROOT = os.environ.get("MC_TUNER_FW_ROOT")
if _FW_ROOT:                                           # (tests) Apply / "applied?" on copies of the firmware projects
    hardware.MB_FLOAT = os.path.join(_FW_ROOT, "mb_float.X")
    hardware.BOOTLOADER = os.path.join(_FW_ROOT, "bootloader.X")

# the resource fields of the editor pages (selection lists that depend on the device and on the used pins);
# the dynamic ones (custom ADC channels, GPIO pins) are added by _be_view
_ADC = "peripherals.adc"
ADC_BASES = [f"{_ADC}.current.a", f"{_ADC}.current.b", f"{_ADC}.current.c", f"{_ADC}.current.dcLink",
             f"{_ADC}.voltage.dcLink", f"{_ADC}.voltage.a", f"{_ADC}.voltage.b", f"{_ADC}.voltage.c",
             f"{_ADC}.other.potentiometer", f"{_ADC}.other.bridgeTemperature", f"{_ADC}.voltage.absoluteReference"]
RESOURCE_PATHS = (["peripherals.debugger.channel"] + [f"{b}.channel" for b in ADC_BASES]
                  + [f"peripherals.pwm.generators.{k}" for k in bm.PHASES]
                  + [f"peripherals.pwm.pins.{k}.{s}" for k in bm.PHASES for s in ("upper", "lower")]
                  + ["peripherals.comparator.source"]
                  + ["peripherals.uart.instance", "peripherals.uart.pins.RX", "peripherals.uart.pins.TX"]
                  + ["peripherals.qei.instance", "peripherals.qei.pins.A", "peripherals.qei.pins.B", "peripherals.qei.pins.Z"]
                  + [f"characteristics.gateDriver.pins.{k}" for k in bm.GATE_PINS])


def _parse_number(text: str, integer: bool):
    """as board_tab._parse_number: '' -> None, whole numbers stay int (the file keeps 20000, not 20000.0)"""
    t = text.strip().replace(",", ".")
    if not t:
        return None
    if integer:
        return int(t)
    if re.match(r"^[+-]?\d+$", t):
        return int(t)
    v = float(t)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(t)
    return v


def _text(v) -> str:
    """the text of a value in its line edit (board_tab _be_line refresh)"""
    return "" if v is None else (repr(v) if isinstance(v, float) else str(v))


def _same_path(a: str, b: str) -> bool:
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class BoardMixin:
    def init_board(self):
        self.be_doc: Optional[bm.BoardDoc] = None
        self.be_dir = ""
        self.be_stash: dict = {}                       # optional sections switched off: their values (switching on restores)
        self.be_unavailable = ""
        self._be_lock = threading.RLock()
        self._hw_lock = threading.Lock()

    # ================================================================================================ board editor
    @staticmethod
    def _be_initial_doc() -> bm.BoardDoc:
        """a copy of the reference board of the self-commissioning project, as a starting point"""
        dev = (hardware.project_device(hardware.MB_FLOAT) or "").lower()
        paths = hardware.builtin_board_paths()
        for p in sorted(paths, key=lambda p: not (dev and dev in os.path.basename(p).lower())):
            try:
                doc = bm.BoardDoc.load(p)
            except bm.BoardModelError:
                continue
            doc.path = ""                                              # a copy: the reference files are not overwritten
            return doc
        return bm.BoardDoc.new("dsPIC33AK128MC106")

    @staticmethod
    def _be_is_reference(path: str) -> bool:
        """one of the board files the device builds of the repository are checked against"""
        refs = {str(d.get("reference_board", "")).lower() for d in hardware.devices().values()}
        return os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(hardware.BOARDS_DIR) \
            and os.path.basename(path).lower() in refs

    def _be_need(self) -> bm.BoardDoc:
        if self.be_doc is None:
            if self.be_unavailable:
                raise RpcError(self.be_unavailable)
            try:
                self.be_doc = self._be_initial_doc()
            except bm.BoardModelError as exc:                          # no device database: the other tabs still work
                self.be_unavailable = f"Board editor not available: {exc}"
                raise RpcError(self.be_unavailable) from None
        return self.be_doc

    def _be_set_doc(self, doc: bm.BoardDoc):
        self.be_doc = doc
        self.be_stash.clear()

    def _be_save_start(self, doc: bm.BoardDoc) -> str:
        """where the save dialog starts (board_tab do_be_save)"""
        name = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(doc.get("identification.id", "") or "board")).strip("-") or "board"
        d = self.be_dir if self.be_dir and not self.be_dir.startswith(hardware.BOARDS_DIR) else os.path.expanduser("~")
        return os.path.join(d, f"{name}.yaml")

    def _be_view(self, **extra) -> dict:
        doc = self._be_need()
        dev = doc.device()
        custom = doc.get(f"{_ADC}.custom", []) or []
        gpio = doc.get("peripherals.gpio", {}) or {}
        paths = list(RESOURCE_PATHS) + [f"{_ADC}.custom.{i}.channel" for i in range(len(custom))] \
            + [f"peripherals.gpio.{n}.pin" for n in gpio]
        choices = {p: {"items": [[v, t] for v, t in doc.choices(p)], "problem": doc.problem(p)} for p in paths}
        errors, warnings = doc.check()
        used: dict = {}
        if dev:
            for c in doc.claims(dev):
                used.setdefault(c.pin, []).append(bm.label(c.key, doc.data))
        usage = [[pin, ", ".join(dict.fromkeys(used[pin])), ", ".join(dev.pins.get(pin, ["internal"]))]
                 for pin in sorted(used, key=bm._natural)] if dev else []
        enabled = doc.get("peripherals.opamp.enabled", []) or []
        opamps = []
        for k in (1, 2, 3):
            on = k in enabled
            exists = bool(dev) and k in dev.opamps()
            if not exists:
                why = "not available on this device / package"
            else:
                b = doc.blockers(dev, f"peripherals.opamp.{k}", "opamp", k)
                why = "; ".join(dict.fromkeys(f"{pin} is used by {bm.label(o, doc.data)}" for pin, o in b))
            text = dict(doc.possible(dev, "opamp")).get(k, f"OA{k}") if dev else f"OA{k}"
            opamps.append(dict(n=k, text=text, checked=on, enabled=on or (exists and not why), bad=bool(on and why), why=why))
        # the fixed pins of the PWM outputs of each phase ('' = the generator has none / none selected)
        pwm_fixed = {}
        for k in bm.PHASES:
            gen = doc.get(f"peripherals.pwm.generators.{k}")
            pwm_fixed[k] = {s: (dev.func.get(f"PWM{gen}{h}", [""])[0] if dev and gen is not None else "")
                            for s, h in (("upper", "H"), ("lower", "L"))}
        out = dict(data=copy.deepcopy(doc.data), texts={p: _text(v) for p, v in bm._walk(doc.data)}, choices=choices,
                   pwm_fixed=pwm_fixed,
                   device=doc.device_name, devices=bm.device_names(), summary=f"{dev.name} - {dev.summary()}" if dev else "",
                   fault_sources=dev.fault_sources() if dev else [], clock_sources=list(bm.CLOCK_SOURCES), errors=errors, warnings=warnings, yaml=doc.to_yaml(),
                   usage=usage, opamps=opamps, gpio=list(gpio), gpio_free=[n for n in bm.GPIO_NAMES if n not in gpio],
                   path=doc.path, modified=doc.modified, be_dir=self.be_dir, boards_dir=hardware.BOARDS_DIR,
                   save_start=self._be_save_start(doc))
        out.update(extra)
        return out

    # ---------------------------------------------------------------------------------------------- RPC: view, edits
    def m_board_init(self, be_dir: str = ""):
        """the editor's first view (settings key be_dir: the folder of the last board file); {unavailable: text} without
        the device database"""
        with self._be_lock:
            if isinstance(be_dir, str) and be_dir and os.path.isdir(be_dir) and not self.be_dir:
                self.be_dir = be_dir
            try:
                return self._be_view()
            except RpcError as exc:
                return {"unavailable": str(exc)}

    def m_board_view(self):
        with self._be_lock:
            return self._be_view()

    def m_board_set(self, path: str, value=None):
        """a value of a field (None removes the entry): selection lists, check boxes, lists"""
        with self._be_lock:
            self._be_need().set(str(path), value)
            return self._be_view()

    def m_board_set_text(self, path: str, text: str, number: bool = False, integer: bool = False):
        """a line edit was edited: numbers are parsed here (int stays int); a wrong number leaves the value as it is
        -> view + field_error {path, text}"""
        with self._be_lock:
            doc = self._be_need()
            text = str(text if text is not None else "")
            if number:
                try:
                    value = _parse_number(text, integer)
                except ValueError:
                    return self._be_view(field_error={"path": path, "text": f"'{text}' is not a {'whole ' if integer else ''}"
                                                                             "number (value unchanged)"})
            else:
                value = text.strip() or None
            doc.set(str(path), value)
            return self._be_view()

    def m_board_device(self, name: str):
        with self._be_lock:
            doc = self._be_need()
            if name and name != doc.device_name:
                doc.set("characteristics.device", name)
            return self._be_view()

    def _be_section_defaults(self, path: str):
        doc = self.be_doc
        dev = doc.device()
        c = "characteristics"
        if path == f"{c}.current.phase":
            return {"maximum": {}}
        if path == f"{c}.current.phase.gainCorrectionFactors":
            return dict(Kaa=1.0, Kab=0.0, Kba=0.0, Kbb=1.0, Kcc=1.0)
        if path == "peripherals.comparator":
            free = doc.choices("peripherals.comparator.source") if dev else []
            return dict(source=free[0][0] if free else "CMP1A", inverted=False, threshold=0.5)
        if path in ("peripherals.uart", "peripherals.qei"):
            inst = (dev.uarts() if path.endswith("uart") else dev.qeis()) if dev else []
            return {"instance": inst[0] if inst else 1, "pins": {}}
        if path == f"{c}.gateDriver":
            return {"device": "MCP8021", "pins": {}}
        if path in (f"{c}.voltage.phase", f"{c}.current.dcLink"):
            return {}
        raise RpcError(f"board editor: {path} is not an optional section")

    def m_board_section(self, path: str, on: bool):
        """an optional part of the file switched on (its values of before, or the defaults) or off"""
        with self._be_lock:
            doc = self._be_need()
            if on:
                doc.set(path, self.be_stash.pop(path, None) or self._be_section_defaults(path))
            else:
                if doc.get(path) is not None:
                    self.be_stash[path] = copy.deepcopy(doc.get(path))
                doc.set(path, None)
            return self._be_view()

    def m_board_adc(self, base: str, value=None):
        """channel of one ADC measurement: selecting creates the entry, None ('not used') removes it"""
        with self._be_lock:
            doc = self._be_need()
            if value is None:
                doc.set(base, None)
            else:
                if doc.get(base) is None:
                    defaults = {"signed": False}
                    if base.startswith(f"{_ADC}.current"):
                        defaults["inverted"] = False
                    doc.set(base, dict(channel=value, **defaults))
                doc.set(f"{base}.channel", value)
            return self._be_view()

    def _be_opamp_list(self, enabled: list):
        if enabled:
            self.be_doc.set("peripherals.opamp.enabled", sorted(enabled))
        else:
            self.be_doc.set("peripherals.opamp", None)

    def m_board_opamp(self, n: int, on: bool):
        with self._be_lock:
            doc = self._be_need()
            n = int(n)
            enabled = [x for x in (doc.get("peripherals.opamp.enabled", []) or []) if x != n]
            self._be_opamp_list(enabled + [n] if on else enabled)
            return self._be_view()

    def m_board_clear(self):
        """Clear impossible selections"""
        with self._be_lock:
            doc = self._be_need()
            dev = doc.device()
            if dev is None:
                return self._be_view()
            removed = []
            while True:                    # one at a time: removing one of two signals on the same pin frees the other
                bad = next((p for p, v in reversed(list(bm._walk(doc.data))) if bm.field_kind(p) and doc.problem(p)), None)
                if bad is None:
                    n = next((n for n in reversed(doc.get("peripherals.opamp.enabled", []) or [])
                              if doc.problem(f"peripherals.opamp.{n}", "opamp", n)), None)
                    if n is None:
                        break
                    self._be_opamp_list([x for x in doc.get("peripherals.opamp.enabled") if x != n])
                    removed.append(f"op-amp {n}")
                    continue
                removed.append(f"{bm.label(bad, doc.data)} = {doc.get(bad)}")
                m = re.match(r"^(peripherals\.adc\.(current|voltage|other)\.\w+)\.channel$", bad)
                doc.set(m.group(1) if m else bad, None)
            self.log("board editor: removed " + (", ".join(removed) if removed else "nothing (every selection is possible)"))
            return self._be_view()

    def m_board_custom_add(self):
        with self._be_lock:
            doc = self._be_need()
            custom = list(doc.get(f"{_ADC}.custom", []) or [])
            names = {c.get("name") for c in custom}
            k = next(k for k in range(1, 1000) if f"custom{k}" not in names)
            doc.set(f"{_ADC}.custom", custom + [{"name": f"custom{k}", "signed": False}])
            return self._be_view(selected_row=len(custom))

    def m_board_custom_remove(self, row: int):
        with self._be_lock:
            doc = self._be_need()
            custom = list(doc.get(f"{_ADC}.custom", []) or [])
            if 0 <= int(row) < len(custom):
                del custom[int(row)]
                doc.set(f"{_ADC}.custom", custom or None)
            return self._be_view()

    def m_board_gpio_add(self, name: str):
        with self._be_lock:
            doc = self._be_need()
            name = str(name or "").strip()
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name) or doc.get(f"peripherals.gpio.{name}") is not None:
                self.log(f"board editor: GPIO name '{name}' is not an identifier or exists already")
                return self._be_view(gpio_refused=True)
            out = not re.search(r"BUTTON|FAULT|INPUT", name, re.I)
            doc.set(f"peripherals.gpio.{name}", {"direction": "output" if out else "input", "polarity": "active-high"})
            return self._be_view(selected_row=len(doc.get("peripherals.gpio")) - 1)

    def m_board_gpio_remove(self, row: int):
        with self._be_lock:
            doc = self._be_need()
            names = list(doc.get("peripherals.gpio", {}) or {})
            if 0 <= int(row) < len(names):
                doc.set(f"peripherals.gpio.{names[int(row)]}", None)
                if len(names) == 1:
                    doc.set("peripherals.gpio", None)
            return self._be_view()

    # ---------------------------------------------------------------------------------------------- RPC: files
    def m_board_new(self, device: Optional[str] = None):
        """New: the required entries for the device (default: the device of the board being edited)"""
        with self._be_lock:
            device = device or self._be_need().device_name
            self._be_set_doc(bm.BoardDoc.new(bm.find_device(device) or "dsPIC33AK128MC106"))
            return self._be_view()

    def m_board_load(self, path: str):
        """Load...: a reference board of the repository is opened as a copy (no path); errors -> RpcError (logged)"""
        with self._be_lock:
            self._be_need()
            try:
                doc = bm.BoardDoc.load(path)
            except bm.BoardModelError as exc:
                self.log(f"board editor: {exc}")
                raise RpcError(str(exc), logged=True) from None
            self.be_dir = os.path.dirname(doc.path)
            if self._be_is_reference(doc.path):
                doc.path = ""                                              # reference boards are edited as copies
            self._be_set_doc(doc)
            view = self._be_view()
            self.log(f"board editor: loaded {os.path.basename(path)} ({doc.device_name}), "
                     f"{len(view['errors'])} errors, {len(view['warnings'])} warnings")
            return view

    def m_board_save(self, path: str):
        """Save / Save as... to `path` (the GUI asks for it); .yaml is added without an extension; the reference files are
        refused (RpcError, logged)"""
        with self._be_lock:
            doc = self._be_need()
            path = str(path or "").strip()
            if not path:
                raise RpcError("board editor: no file name")
            if not os.path.splitext(path)[1]:
                path += ".yaml"
            if self._be_is_reference(path):
                msg = "The reference board files of the firmware are not overwritten: choose another name."
                self.log(f"board editor: {msg}")
                raise RpcError(msg, logged=True)
            errors, _w = doc.check()
            try:
                doc.save(path)
            except OSError as exc:
                self.log(f"board editor: save FAILED: {exc}")
                raise RpcError(str(exc), logged=True) from None
            self.be_dir = os.path.dirname(doc.path)
            self.log(f"board editor: saved {doc.path}" + (f" ({len(errors)} errors)" if errors else ""))
            return self._be_view()

    def m_board_tempdir(self):
        """(self-test) a new empty temporary folder for board files"""
        return tempfile.mkdtemp(prefix="mc_tuner_board_")

    # ================================================================================================ hardware tab
    def _hw_info(self, path: str) -> dict:
        """what the Hardware tab shows for a board file (MC_tuner.py _hw_changed / _hw_update_status)"""
        try:
            b = hardware.load_board(path)
        except hardware.BoardError as exc:
            return dict(path=path, ok=False, error=str(exc), apply_enabled=False)
        errors, warnings = hardware.check_board(b)

        def fmt(v, d=1):
            return "-" if not math.isfinite(v) else f"{v:.{d}f}"
        text = (f"DC link {fmt(b.vdc_min, 0)}-{fmt(b.vdc_max, 0)} V, current full scale {fmt(b.i_fullscale, 2)} A, voltage "
                f"full scale {fmt(b.v_fullscale)} V, rating {fmt(b.i_continuous)} A continuous / {fmt(b.i_peak)} A peak, "
                f"dead time {fmt(b.dead_time[2] * 1e9, 0)} ns")
        match, why = hardware.firmware_matches(b)
        try:
            hall = dict(hardware.device_info(b.device)["hall"])
        except (hardware.BoardError, KeyError, TypeError):
            hall = None
        return dict(path=b.path, ok=True, error="", name=b.name, device=b.device, description=b.description, text=text,
                    errors=errors, warnings=warnings, apply_enabled=not errors, matches=match,
                    status=("mb_float.X and bootloader.X are built for this board" if match
                            else f"{why} - Apply to firmware rewrites them for this board"),
                    i_fullscale=b.i_fullscale, v_fullscale=b.v_fullscale, vdc_min=b.vdc_min, vdc_max=b.vdc_max, hall=hall)

    def m_hw_list(self, custom: Optional[list] = None, select: Optional[str] = None):
        """board list: the supported boards, then the custom files that exist; select a path (default: the board
        mb_float.X is built for, else the file of its device) -> {boards [{path, label, error}], custom, selected, info}"""
        custom = [os.path.abspath(p) for p in (custom or []) if isinstance(p, str) and p and os.path.exists(p)]
        if select and not os.path.exists(select):
            select = None
        if not select:
            mk = hardware.project_board(hardware.MB_FLOAT)
            select = mk.get("board_file") if mk.get("board_file") and os.path.exists(mk.get("board_file")) else None
        if not select:
            dev = (hardware.project_device(hardware.MB_FLOAT) or "").lower()
            for p in hardware.builtin_board_paths():
                if dev and dev in os.path.basename(p).lower():
                    select = p
                    break
        boards = []
        for p in hardware.builtin_board_paths() + [c for c in custom if c not in hardware.builtin_board_paths()]:
            try:
                b = hardware.load_board(p)
                boards.append(dict(path=p, label=b.label, error=""))
            except hardware.BoardError as exc:
                boards.append(dict(path=p, label=f"{os.path.basename(p)} (unreadable)", error=str(exc)))
        chosen = next((b["path"] for b in boards if _same_path(b["path"], select)), boards[0]["path"] if boards else "")
        return dict(boards=boards, custom=custom, selected=chosen, info=self._hw_info(chosen) if chosen else None)

    def m_hw_select(self, path: str):
        return self._hw_info(path)

    def m_hw_add(self, path: str, custom: Optional[list] = None):
        """Add...: a custom board file (not a file of hardware/boards) -> the new list, with it selected"""
        try:
            b = hardware.load_board(path)
        except hardware.BoardError as exc:
            raise RpcError(str(exc)) from None
        path = os.path.abspath(path)
        custom = list(custom or [])
        if path not in custom and not b.builtin:
            custom.append(path)
        out = self.m_hw_list(custom, path)
        errors, _w = hardware.check_board(b)
        self.log(f"board file {os.path.basename(path)}: {b.name} ({b.device})"
                 + (f" - not usable: {'; '.join(errors)}" if errors else ""))
        return out

    def m_hw_apply_info(self, path: str):
        """before Apply: errors of the board, the device mb_float.X is built for now (the question of the GUI)"""
        try:
            b = hardware.load_board(path)
        except hardware.BoardError as exc:
            return dict(errors=[str(exc)], old_dev="", device="", name="")
        errors, _w = hardware.check_board(b)
        return dict(errors=errors, old_dev=hardware.project_device(hardware.MB_FLOAT) or "", device=b.device, name=b.name)

    def m_hw_apply(self, path: str, build: bool = False):
        """rewrite mb_float.X and bootloader.X for the board, then (build) build both -> {elf, info}"""
        try:
            b = hardware.load_board(path)
        except hardware.BoardError as exc:
            raise RpcError(str(exc)) from None
        errors, _w = hardware.check_board(b)
        if errors:
            raise RpcError("\n".join(errors))
        if not self._hw_lock.acquire(blocking=False):
            raise RpcError("busy - the firmware projects are being rewritten")
        try:
            try:
                changed = hardware.apply_to_firmware(b, self.log)
                built = {}
                if build:
                    import boot_update
                    import fw_export
                    self.log("building mb_float.X ...")
                    built["mb_float.X"] = fw_export.build_project(hardware.MB_FLOAT)
                    self.log("building bootloader.X ...")
                    built["bootloader.X"] = boot_update.build_bootloader(self.log)
            except Exception as exc:                                   # noqa: BLE001
                msg = f"{type(exc).__name__}: {exc}"
                self.log(f"hardware: apply FAILED: {msg}")
                raise RpcError(msg, logged=True) from None
            for proj, ch in changed.items():
                self.log(f"{proj}: " + (", ".join(ch) if ch else "already built for this board"))
            for proj, (good, out) in built.items():
                mem = [ln.strip() for ln in out.splitlines() if "Total" in ln and "memory used" in ln]
                errs = [ln for ln in out.splitlines() if "error" in ln.lower()][:4] or [out.strip()[-300:]]
                self.log(f"{proj} build " + ("OK: " + "; ".join(mem) if good else "FAILED: " + " | ".join(errs)))
            elf = ""
            if "mb_float.X" in built and built["mb_float.X"][0]:
                import mplab_project
                e = mplab_project.image_path(hardware.MB_FLOAT, ".elf")
                elf = e if os.path.exists(e) else ""
            return dict(elf=elf, info=self._hw_info(b.path))
        finally:
            self._hw_lock.release()

    # ---------------------------------------------------------------------------------------------- export hook
    def export_check_hardware(self, ctx: dict) -> Optional[str]:
        """the firmware export refuses when the selected board is not applied to mb_float.X yet (MC_tuner.py
        _export_prepare): the message, or None"""
        path = ((ctx or {}).get("hardware") or {}).get("board") or ""
        if not path:
            return None
        try:
            b = hardware.load_board(path)
        except hardware.BoardError:
            return None                                # an unreadable file: no board selected (PyQt: hw_board None)
        match, why = hardware.firmware_matches(b)
        if match:
            return None
        return f"The selected hardware is {b.name}, but {why}.\n\nApply it first (Hardware tab -> Apply to firmware)."
