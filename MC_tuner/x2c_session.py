"""
x2c_session.py -- the Qt-free part of the pyX2Cscope tab: target sessions, value formatting / parsing, variable tree helpers

Used by the PyQt tab (x2c_tab.py, which re-exports these names) and by the web GUI engine (srv_x2c.py).
  * X2cSession: generic access to the target through a pyX2Cscope X2CScope object (shared with the tuner, or own)
  * SimSession: the simulator's variables (offline test)
  * format_value / parse_value: text of a watch value, raw value of a typed text
  * _split_name / _tree_tokens / _display / _natkey: the variable tree (names split at '.' and '[i]')
  * elf_var_lists: the variable / SFR lists of an ELF without a connection
"""
from __future__ import annotations

import re
import time
from typing import Dict, List, Optional

import numpy as np

import mc_tuner_core as core

MAX_CHANNELS = 8
COLORS = [(90, 170, 255), (255, 120, 70), (120, 220, 120), (240, 200, 80), (200, 120, 240), (80, 220, 220),
          (240, 110, 170), (200, 200, 200)]
FORMATS = ("auto", "dec", "hex", "bin")


# ---------------------------------------------------------------------------------------------------------- sessions
class X2cSession:
    """Generic access to the target through a pyX2Cscope X2CScope object (shared with the tuner or own)."""
    kind = "x2c"

    def __init__(self, x2c, elf: str, backend=None, own=False):
        self.x2c, self.elf, self.backend, self.own = x2c, elf, backend, own
        self._vars: Dict[tuple, object] = {}
        self._armed: Optional[tuple] = None

    def variables(self) -> List[str]:
        return sorted(self.x2c.list_variables())

    def sfrs(self) -> List[str]:
        try:
            return sorted(self.x2c.list_sfr())
        except Exception:                                                     # noqa: BLE001
            return []

    def _var(self, name: str, sfr: bool = False):
        key = (name, bool(sfr))
        v = self._vars.get(key)
        if v is None:
            v = self.x2c.get_variable(name, sfr=bool(sfr))
            if v is None:
                raise KeyError(f"'{name}' not found in the ELF")
            self._vars[key] = v
        return v

    def describe(self, name: str, sfr: bool) -> dict:
        v = self._var(name, sfr)
        i = v.info
        try:
            lo, hi = v._get_min_max_values()
        except Exception:                                                     # noqa: BLE001
            lo, hi = None, None
        t = str(i.type) + (f"[{i.array_size}]" if i.array_size else "") + (f" :{i.bit_size}" if i.bit_size else "")
        enum = dict(i.valid_values or {})
        return dict(type=t, integer=bool(v.is_integer()), signed=bool(v.is_signed()), array=int(i.array_size or 0),
                    bits=int(i.bit_size or v.get_width() * 8), enum=enum, lo=lo, hi=hi, address=int(i.address))

    def read(self, name: str, sfr: bool):
        return self._var(name, sfr).get_value()

    def write(self, name: str, sfr: bool, value):
        self._var(name, sfr).set_value(value)

    def scope_arm(self, chans: List[tuple], trig: Optional[dict], factor: int):
        from pyx2cscope.x2cscope import TriggerConfig
        x = self.x2c
        x.clear_all_scope_channel()
        x.clear_trigger()
        vs = [self._var(n, s) for n, s in chans]
        for v in vs:
            if x.add_scope_channel(v) < 0:
                raise RuntimeError("too many scope channels")
        x.set_sample_time(int(factor))
        sd = x.lnet.load_parameters()
        nbuf = max(int(sd.data_array_size // x.scope_setup.get_dataset_size()), 1)
        pre = 0
        if trig:
            pre = min(int(round(trig["pre_pct"] / 100.0 * (nbuf - 1))), nbuf - 2)
            tc = TriggerConfig(self._var(trig["name"], trig["sfr"]))
            tc.trigger_level = trig["level"]
            tc.trigger_delay = pre
            tc.trigger_edge = 1 if trig["rising"] else 0
            tc.trigger_mode = 1                               # the target only knows "triggered"; Auto is done by the tab
            x.set_scope_trigger(tc)
        x.request_scope_data()
        # the target reports its 0-based sample time factor: make sure the requested one is in use
        used = int(x.lnet.load_parameters().sample_time_factor) + 1
        if used != int(factor):
            raise RuntimeError(f"the target samples with sample time factor {used}, requested {int(factor)}")
        self._armed = ([(n, v.info.name) for (n, _), v in zip(chans, vs)], pre)
        return nbuf, pre, used

    def scope_ready(self) -> bool:
        return bool(self.x2c.is_scope_data_ready())

    def scope_fetch(self) -> tuple:
        names, pre = self._armed
        raw = self.x2c.get_scope_channel_data()
        data = {n: np.asarray(raw.get(key, []), float) for n, key in names}
        n = min((len(a) for a in data.values()), default=0)
        return {k: a[:n] for k, a in data.items()}, pre

    def device_text(self) -> str:
        try:
            d = self.x2c.get_device_info()
            pid = d.get("processor_id")
            pid = f"0x{pid:04X}" if isinstance(pid, int) else str(pid)
            return f"processor {pid}, {d.get('uc_width', '')}, app version {d.get('AppVer', '')}"
        except Exception as exc:                                              # noqa: BLE001
            return f"(device info not available: {exc})"

    def close(self):
        if self.own and self.backend is not None:
            self.backend.disconnect()


class SimSession:
    """The simulator's variables (offline GUI test): read / write by name, the scope samples the values over time."""
    kind = "sim"

    def __init__(self, backend):
        self.be = backend
        self.elf = "(simulator)"
        self._armed = None

    def variables(self):
        return sorted(str(k) for k in self.be.v)

    def sfrs(self):
        return []

    def describe(self, name, sfr):
        val = self.be.read(name)
        integer = isinstance(val, (int, np.integer)) and not isinstance(val, bool)
        return dict(type="int (sim)" if integer else "float (sim)", integer=integer, signed=True, array=0, bits=32, enum={},
                    lo=None, hi=None, address=0)

    def read(self, name, sfr):
        return self.be.read(name)

    def write(self, name, sfr, value):
        self.be.write(name, value)

    def scope_arm(self, chans, trig, factor):
        nbuf = int(4900 // (4 * len(chans) + 2))
        pre = int(round(trig["pre_pct"] / 100.0 * (nbuf - 1))) if trig else 0
        self._armed = ([n for n, _ in chans], pre, nbuf, time.time() + min(nbuf * factor * core.TS, 2.0))
        return nbuf, pre, int(factor)

    def scope_ready(self):
        return time.time() >= self._armed[3]

    def scope_fetch(self):
        names, pre, nbuf, _ = self._armed
        out = {}
        for n in names:
            vals = []
            for _ in range(nbuf):
                try:
                    vals.append(float(self.be.read(n)))
                except Exception:                                             # noqa: BLE001
                    vals.append(np.nan)
            out[n] = np.asarray(vals)
        return out, pre

    def device_text(self):
        return "simulator (no hardware)"

    def close(self):
        pass


def elf_var_lists(elf: str) -> tuple:
    """(variables, SFRs) of an ELF, read without a connection (browsing only)"""
    import logging
    from pyx2cscope.parser.generic_parser import GenericParser
    root = logging.getLogger()
    level = root.level
    root.setLevel(logging.ERROR)                      # the parser logs a warning per skipped DWARF expression
    try:
        p = GenericParser(elf)
        try:
            sfr = sorted(p.get_register_list())
        except Exception:                                                     # noqa: BLE001
            sfr = []
        return sorted(p.get_var_list()), sfr
    finally:
        root.setLevel(level)


# ------------------------------------------------------------------------------------------------------------ helpers
def _num(v) -> str:
    if isinstance(v, (int, np.integer)) and not isinstance(v, bool):
        return str(int(v))
    try:
        return f"{float(v):.6g}"
    except (TypeError, ValueError):
        return str(v)


def format_value(val, row: dict) -> str:
    """text of a watch value: enum name, hex / bin of the raw integer, or the scaled number"""
    if val is None:
        return "no reply"
    if isinstance(val, Exception):
        return f"error: {val}"
    if isinstance(val, (list, tuple)):
        body = ", ".join(_num(v) for v in val[:8])
        return f"[{body}{', ...' if len(val) > 8 else ''}]  ({len(val)})"
    d = row.get("desc") or {}
    fmt = row.get("fmt", "auto")
    if d.get("integer") and fmt in ("hex", "bin"):
        bits = int(d.get("bits", 32))
        iv = int(val)
        if iv < 0:
            iv &= (1 << bits) - 1
        return f"0x{iv:0{(bits + 3) // 4}X}" if fmt == "hex" else f"0b{iv:0{bits}b}"
    enum = d.get("enum") or {}
    if enum and fmt == "auto":
        inv = {v: k for k, v in enum.items()}
        if int(val) in inv:
            return f"{inv[int(val)]} ({int(val)})"
    scale, ofs = row.get("scale", 1.0), row.get("offset", 0.0)
    if scale == 1.0 and ofs == 0.0:
        return _num(val)
    return f"{float(val) * scale + ofs:.6g}"


def parse_value(text: str, row: dict):
    """raw value to write for the text typed in 'Set value' (scaled units; enum names and 0x / 0b raw integers too)"""
    t = text.strip()
    d = row.get("desc") or {}
    if not t:
        raise ValueError("empty")
    if d.get("array"):
        raise ValueError("arrays: watch and write the single elements (name[i])")
    enum = d.get("enum") or {}
    if t in enum:
        return enum[t]
    tl = t.lower().lstrip("+-")
    if tl.startswith(("0x", "0b", "0o")):
        return int(t, 0)
    scale, ofs = row.get("scale", 1.0), row.get("offset", 0.0)
    if scale == 0:
        raise ValueError("scale is 0")
    raw = (float(t) - ofs) / scale
    if d.get("integer"):
        raw = int(round(raw))
    lo, hi = d.get("lo"), d.get("hi")
    if lo is not None and hi is not None and not (lo <= raw <= hi):
        raise ValueError(f"{raw} outside the range of the type [{lo}, {hi}]")
    return raw


_TOKEN = re.compile(r"\[[^\]]*\]|[^.\[\]]+")


def _split_name(name: str) -> List[str]:
    """'mcf.motor.meas.vdc[0]' -> ['mcf', 'motor', 'meas', 'vdc', '[0]']"""
    return _TOKEN.findall(name) or [name]


def _tree_tokens(names: List[str]) -> Dict[str, List[str]]:
    """tree path of every name: split at '.' and '[i]', but an index of an array that has only that one element (pyX2Cscope
    names arrays of structures 'mcf.motor.hall.theta[0]') stays on the variable: 'theta[0]' instead of 'theta' -> '[0]'"""
    count: Dict[str, int] = {}
    toks = {n: _split_name(n) for n in names}
    for n, t in toks.items():
        if len(t) >= 2 and t[-1].startswith("["):
            base = n[:len(n) - len(t[-1])]
            count[base] = count.get(base, 0) + 1
    for n, t in toks.items():
        if len(t) >= 2 and t[-1].startswith("[") and not t[-2].startswith("[") and count.get(n[:len(n) - len(t[-1])]) == 1:
            toks[n] = t[:-2] + [t[-2] + t[-1]]
    return toks


def _display(name: str, names) -> str:
    """name shown in the tab: without the '[0]' of a one-element array (pyX2Cscope: 'mcf.motor.meas.vdc[0]' -> '...vdc')"""
    if name.endswith("[0]") and (name[:-3] + "[1]") not in names:
        return name[:-3]
    return name


def _natkey(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]
