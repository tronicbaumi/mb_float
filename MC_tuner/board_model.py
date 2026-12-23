"""
board_model.py -- motorBench(R) custom board files for any dsPIC33A device: which configurations a device allows, checks,
loading and saving (the model behind the "Board editor" tab, board_tab.py; no Qt here)

The pins and peripherals of every device come from ../hardware/devices_db/dspic33a.json (generated from the Microchip
device family packs by ../hardware/tools/make_devicedb.py).  A configuration is possible when the device (its package)
has the function and no pin is used twice.  Analog functions may share a pin where the silicon connects them: an ADC
channel and a comparator input on an op-amp output, a comparator input and an ADC input.

    python board_model.py check FILE.yaml [FILE.yaml ...]
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import yaml

import hardware

DB_FILE = os.path.join(hardware.HW_DIR, "devices_db", "dspic33a.json")
DEFAULT_HEADER = ["# motorBench(R) custom board file (schema: motorBench 2.55 \"Custom board configuration file definition\")",
                  "# written by the board editor of the MC tuner"]
PHASES = ("a", "b", "c")
CURRENT_KEYS = ("a", "b", "c", "dcLink")
VOLTAGE_KEYS = ("dcLink", "a", "b", "c")
POLARITIES = ("active-high", "active-low")
GPIO_NAMES = ("MCAF_LED1", "MCAF_LED2", "MCAF_BUTTON1", "MCAF_BUTTON2", "MCAF_TESTPOINT1", "MCAF_TESTPOINT2")
GPIO_FLAGS = ("openDrain", "startHigh", "weakPullUp", "weakPullDown")
GATE_PINS = ("RX", "TX", "fault", "outputEnable")
CLOCK_SOURCES = ("internal FRC 8 MHz", "external clock 8 MHz", "external crystal 8 MHz")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ASCII = re.compile(r"^[ -~]+$")
_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
# entries that must stay in the file even when empty (required by the schema)
_KEEP_EMPTY = {"characteristics.current", "peripherals.adc.current"}
_STRING_KEYS = {"id", "displayName", "description", "device", "clockSource", "source", "name", "pin", "channel"}


class BoardModelError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------------------- devices
_DB: Dict[str, dict] = {}


def device_db() -> Dict[str, dict]:
    """all dsPIC33A devices of the database: name -> description (pins, remappable functions, peripherals)"""
    if not _DB:
        try:
            with open(DB_FILE, encoding="utf-8") as fh:
                _DB.update(json.load(fh)["devices"])
        except (OSError, ValueError, KeyError) as exc:
            raise BoardModelError(f"device database {DB_FILE}: {exc} (create it with hardware/tools/make_devicedb.py)") from exc
    return _DB


def device_names() -> List[str]:
    def order(n):
        m = re.match(r"dsPIC33A([A-Z]+)(\d+)([A-Z]+)(\d+)", n)
        return (m.group(1), m.group(3), int(m.group(2)), int(m.group(4))) if m else (n, "", 0, 0)
    return sorted(device_db(), key=order)


def find_device(name: str) -> Optional[str]:
    return next((d for d in device_db() if d.lower() == str(name or "").lower()), None)


def _natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


class Device:
    def __init__(self, name: str):
        found = find_device(name)
        if not found:
            raise BoardModelError(f"{name or 'no device'}: not a dsPIC33A device of the database")
        self.name = found
        self.info = device_db()[found]
        self.pins: Dict[str, List[str]] = {p: v["f"] for p, v in self.info["pins"].items()}
        self.func: Dict[str, List[str]] = {}                       # function -> pins
        for p, funcs in self.pins.items():
            for f in funcs:
                self.func.setdefault(f, []).append(p)

    @property
    def package(self) -> str:
        return self.info.get("package", "")

    def port_pins(self) -> List[str]:
        return sorted((p for p in self.pins if p.startswith("R")), key=_natural)

    def rp_pins(self) -> List[str]:
        return [p for p in self.port_pins() if any(re.match(r"^RP\d+$", f) for f in self.pins[p])]

    def adc_channels(self) -> List[str]:
        """positive ADC inputs bonded out in this package"""
        return sorted((f for f in self.func if re.match(r"^AD\dAN\d+$", f)), key=_natural)

    def adc_internal(self) -> Dict[str, str]:
        """ADC inputs connected inside the chip (reference, temperature sensor, ...)"""
        return {k: v for k, v in self.info["adc_internal"].items() if k not in self.func}

    def generators(self) -> List[int]:
        """PWM generators with both outputs PWMxH / PWMxL on (fixed) pins of this package"""
        out = []
        for f in self.func:
            m = re.match(r"^PWM(\d+)H$", f)
            if m and f"PWM{m.group(1)}L" in self.func:
                out.append(int(m.group(1)))
        return sorted(out)

    def pwm_remappable(self, gen, side: str) -> bool:
        """can the output PWM<gen>H (side 'upper') / PWM<gen>L ('lower') be put on a remappable pin (PPS output)?"""
        return f"PWM{gen}{'H' if side == 'upper' else 'L'}" in self.info.get("pps_out", [])

    def pps_generators(self) -> List[int]:
        """PWM generators whose two outputs can both go to remappable pins (PPS)"""
        return sorted({int(m.group(1)) for f in self.info.get("pps_out", []) for m in [re.match(r"^PWM(\d+)H$", f)]
                       if m and self.pwm_remappable(m.group(1), "lower")})

    def all_generators(self) -> List[int]:
        """the generators a phase can use: on fixed pins, or with both outputs on remappable pins"""
        return sorted(set(self.generators()) | set(self.pps_generators()))

    def opamps(self) -> List[int]:
        return [n for n in self.info["opa"] if all(f"OA{n}{s}" in self.func for s in ("OUT", "IN+", "IN-"))]

    def comparator_sources(self) -> List[str]:
        out = [f for f in self.func if re.match(r"^CMP\d+[A-F]$", f) and int(re.findall(r"\d+", f)[0]) in self.info["cmp"]]
        return sorted(out, key=_natural)

    def debug_channels(self) -> List[int]:
        return sorted(int(f[3:]) for f in self.func if re.match(r"^PGC\d+$", f) and f"PGD{f[3:]}" in self.func)

    def _remap(self, direction: str, pattern: str) -> List[int]:
        return sorted({int(m.group(1)) for m in (re.match(pattern, f) for f in self.info[direction]) if m})

    def uarts(self) -> List[int]:
        rx, tx = self._remap("pps_in", r"^U(\d)RX$"), self._remap("pps_out", r"^U(\d)TX$")
        return [n for n in self.info["uart"] if n in rx and n in tx]

    def qeis(self) -> List[int]:
        inp = self._remap("pps_in", r"^QEI?A(\d)$")
        return [n for n in self.info["qei"] if n in inp]

    def pci_inputs(self) -> List[int]:
        return self._remap("pps_in", r"^PCI(\d+)$")

    def fault_sources(self) -> List[str]:
        return [f"CMP{n}" for n in self.info["cmp"]] + [f"PCI{n}" for n in self.pci_inputs()]

    def pin_text(self, pin: str, skip: str = "") -> str:
        """the functions of a pin worth showing next to it"""
        f = [x for x in self.pins.get(pin, []) if x != skip and re.match(r"^(OA\d|AD\dAN\d|RP\d|PWM\d|PGC|PGD|OSC)", x)]
        return ", ".join(f[:4])

    def summary(self) -> str:
        return (f"{self.package}: {len(self.port_pins())} I/O pins, {len(self.adc_channels())} ADC inputs on "
                f"{len(self.info['adc'])} ADCs, PWM generators with pins {', '.join(map(str, self.generators()))}, "
                f"{len(self.uarts())} UART, {len(self.qeis())} QEI, {len(self.info['cmp'])} comparators, "
                f"{len(self.opamps())} op-amps")


# ---------------------------------------------------------------------------------------------------------- fields
def field_kind(path: str) -> Optional[str]:
    """kind of a field that selects a device resource (None: plain value)"""
    if re.match(r"^peripherals\.adc\.current\.(a|b|c|dcLink)\.channel$", path) or \
            re.match(r"^peripherals\.adc\.voltage\.(a|b|c|dcLink)\.channel$", path) or \
            re.match(r"^peripherals\.adc\.other\.(potentiometer|bridgeTemperature)\.channel$", path):
        return "adc"
    if path == "peripherals.adc.voltage.absoluteReference.channel" or re.match(r"^peripherals\.adc\.custom\.\d+\.channel$", path):
        return "adc_any"
    if re.match(r"^peripherals\.pwm\.generators\.[abc]$", path):
        return "generator"
    if re.match(r"^peripherals\.pwm\.pins\.[abc]\.(upper|lower)$", path):
        return "pwm_pin"
    if re.match(r"^peripherals\.gpio\.[^.]+\.pin$", path) or path == "characteristics.gateDriver.pins.outputEnable":
        return "pin"
    if re.match(r"^peripherals\.(uart\.pins\.(RX|TX)|qei\.pins\.(A|B|Z))$", path) or \
            re.match(r"^characteristics\.gateDriver\.pins\.(RX|TX|fault)$", path):
        return "rp"
    return {"peripherals.comparator.source": "comparator", "peripherals.debugger.channel": "debugger",
            "peripherals.uart.instance": "uart", "peripherals.qei.instance": "qei"}.get(path)


@dataclass
class Claim:
    key: str                       # field that uses the pin
    pin: str                       # pin, or the name of an internal ADC channel
    role: str                      # "adc", "cmp", "opout", "opin", "digital"


_SHARED = {frozenset(("adc", "cmp")), frozenset(("adc", "opout")), frozenset(("cmp", "opout")), frozenset(("cmp", "opin"))}


def claims_of(dev: Device, key: str, kind: str, value) -> List[Claim]:
    """pins a field occupies with this value"""
    if value is None or value == "":
        return []
    if kind in ("adc", "adc_any"):
        pins = dev.func.get(str(value)) or [str(value)]
        return [Claim(key, p, "adc") for p in pins]
    if kind == "generator":
        return [Claim(key, p, "digital") for s in "HL" for p in dev.func.get(f"PWM{value}{s}", [])]
    if kind in ("pin", "rp", "pwm_pin"):
        return [Claim(key, str(value), "digital")]
    if kind == "comparator":
        return [Claim(key, p, "cmp") for p in dev.func.get(str(value), [])]
    if kind == "debugger":
        return [Claim(key, p, "digital") for s in ("PGC", "PGD") for p in dev.func.get(f"{s}{value}", [])]
    if kind == "opamp":
        return [Claim(key, p, "opout" if s == "OUT" else "opin") for s in ("OUT", "IN+", "IN-")
                for p in dev.func.get(f"OA{value}{s}", [])]
    if kind == "clock":
        text = str(value).lower()
        if not re.search(r"external|crystal|xtal", text):
            return []
        funcs = ["OSCI", "CLKI"] + (["OSCO"] if re.search(r"crystal|xtal", text) else [])
        return [Claim(key, p, "digital") for p in dict.fromkeys(p for f in funcs for p in dev.func.get(f, []))]
    return []


LABELS = {"peripherals.debugger.channel": "debugger", "peripherals.oscillator.clockSource": "oscillator"}


def label(path: str, data: Optional[dict] = None) -> str:
    """short readable name of a field"""
    if path in LABELS:
        return LABELS[path]
    m = re.match(r"^peripherals\.adc\.custom\.(\d+)\.(\w+)$", path)
    if m:
        try:
            name = data["peripherals"]["adc"]["custom"][int(m.group(1))].get("name") or f"#{int(m.group(1)) + 1}"
        except (KeyError, IndexError, TypeError, AttributeError):
            name = f"#{int(m.group(1)) + 1}"
        return f"custom ADC {name} {m.group(2)}"
    m = re.match(r"^peripherals\.opamp\.(\d+)$", path)
    if m:
        return f"op-amp {m.group(1)}"
    m = re.match(r"^peripherals\.pwm\.pins\.([abc])\.(upper|lower)$", path)
    if m:
        return f"PWM phase {m.group(1).upper()} {m.group(2)} output pin"
    s = re.sub(r"^(peripherals|characteristics)\.", "", path)
    s = re.sub(r"\.(channel|pin)$", "", s).replace("pins.", "")
    return s.replace(".", " ")


# ---------------------------------------------------------------------------------------------------------- document
def _walk(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}.{i}")
    else:
        yield path, node


def _normalise(node, key=""):
    """numbers that YAML 1.1 reads as text (75e0, 2e-7) become numbers"""
    if isinstance(node, dict):
        return {k: _normalise(v, k) for k, v in node.items()}
    if isinstance(node, list):
        return [_normalise(v, key) for v in node]
    if isinstance(node, str) and key not in _STRING_KEYS and _NUMBER.match(node.strip()):
        return float(node)
    return node


def _prune(node, path=""):
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            p = f"{path}.{k}" if path else str(k)
            v = _prune(v, p)
            if v is None or v == "" or (isinstance(v, (dict, list)) and not v and p not in _KEEP_EMPTY):
                continue
            out[k] = v
        return out
    if isinstance(node, list):
        return [x for x in (_prune(v, path) for v in node) if x not in (None, "", {}, [])]
    return node


def skeleton(device: str) -> dict:
    """a new board for a device: the structure motorBench requires; the scaling of the power stage is left to be entered"""
    dev = Device(device)
    channels = dev.debug_channels()
    gens = dev.generators()
    data = {
        "identification": {"id": "my-board", "displayName": "My board"},
        "characteristics": {
            "device": dev.name,
            "voltage": {"dcLink": {}},
            "current": {"phase": {"maximum": {}}},
            "pwm": {"frequency": {"minimum": 20000, "maximum": 20000, "default": 20000},
                    "deadTime": {"minimum": 5.0e-7, "maximum": 2.0e-6, "default": 1.0e-6},
                    "dutyCycle": {"minimum": 0.02, "maximum": 0.95}},
        },
        "peripherals": {
            "oscillator": {"clockSource": CLOCK_SOURCES[0]},
            "adc": {"current": {}, "voltage": {}, "samplingTime": {"default": 1.0e-7, "minimum": 1.0e-7, "maximum": 1.0e-7}},
            "pwm": {"polarity": {"upper": "active-high", "lower": "active-high"},
                    "generators": dict(zip(PHASES, gens)),
                    "fault": {"polarity": "active-high", "source": "CMP1"}},
            "debugger": {"channel": channels[0] if channels else 1},
        },
    }
    return data


class BoardDoc:
    """one board file being edited"""

    def __init__(self, data: Optional[dict] = None, path: str = "", header: Optional[List[str]] = None):
        self.data = data if data is not None else skeleton("dsPIC33AK128MC106")
        self.path = path
        self.header = list(DEFAULT_HEADER) if header is None else header
        self.modified = False

    # ---- values
    def get(self, path: str, default=None):
        node: Any = self.data
        for k in path.split("."):
            if isinstance(node, list) and k.isdigit() and int(k) < len(node):
                node = node[int(k)]
            elif isinstance(node, dict) and k in node:
                node = node[k]
            else:
                return default
        return node

    def set(self, path: str, value):
        """set a value; None removes the entry.  Empty sections stay (they are being edited) and are left out of the file."""
        keys = path.split(".")
        node: Any = self.data
        for k in keys[:-1]:
            key: Any = int(k) if isinstance(node, list) else k
            if isinstance(node, dict) and not isinstance(node.get(key), (dict, list)):
                if value is None:
                    return
                node[key] = {}
            node = node[key]
        last: Any = int(keys[-1]) if isinstance(node, list) else keys[-1]
        if value is None:
            if isinstance(node, dict) and last not in node:
                return
            del node[last]
        else:
            if isinstance(node, dict) and last in node and node[last] == value and type(node[last]) is type(value):
                return
            node[last] = value
        self.modified = True

    @property
    def device_name(self) -> str:
        return str(self.get("characteristics.device", "") or "")

    def device(self) -> Optional[Device]:
        return Device(self.device_name) if find_device(self.device_name) else None

    # ---- resources
    def claims(self, dev: Device) -> List[Claim]:
        out: List[Claim] = []
        for path, value in _walk(self.data):
            kind = field_kind(path)
            if kind:
                out += claims_of(dev, path, kind, value)
        for n in self.get("peripherals.opamp.enabled", []) or []:
            out += claims_of(dev, f"peripherals.opamp.{n}", "opamp", n)
        out += claims_of(dev, "peripherals.oscillator.clockSource", "clock", self.get("peripherals.oscillator.clockSource"))
        return out

    def blockers(self, dev: Device, key: str, kind: str, value, claims: Optional[List[Claim]] = None) -> List[Tuple[str, str]]:
        """(pin, other field) pairs that exclude this value for the field"""
        mine = claims_of(dev, key, kind, value)
        others = self.claims(dev) if claims is None else claims
        out = []
        for m in mine:
            for o in others:
                if o.key != key and o.pin == m.pin and frozenset((m.role, o.role)) not in _SHARED:
                    out.append((m.pin, o.key))
        return out

    def pwm_output(self, key: str) -> Tuple[Any, str, str]:
        """(generator, side, PWM output name) of a field peripherals.pwm.pins.<phase>.<upper|lower>"""
        _p, _w, _x, phase, side = key.split(".")
        gen = self.get(f"peripherals.pwm.generators.{phase}")
        return gen, side, f"PWM{gen}{'H' if side == 'upper' else 'L'}"

    def possible(self, dev: Device, kind: str, key: str = "") -> List[Tuple[Any, str]]:
        """(value, text) of everything the device has for a kind of field, ignoring what is already used"""
        if kind in ("adc", "adc_any"):
            out = [(c, f"{c}  ({', '.join(dev.func[c])}{'; ' + dev.pin_text(dev.func[c][0], c) if dev.pin_text(dev.func[c][0], c) else ''})")
                   for c in dev.adc_channels()]
            if kind == "adc_any":
                out += [(c, f"{c}  (internal: {t})") for c, t in sorted(dev.adc_internal().items(), key=lambda x: _natural(x[0]))]
            return out
        if kind == "generator":
            fixed = dev.generators()
            return [(n, f"PG{n}  (PWM{n}H {'/'.join(dev.func[f'PWM{n}H'])}, PWM{n}L {'/'.join(dev.func[f'PWM{n}L'])})"
                     if n in fixed else f"PG{n}  (no fixed pins: both outputs on remappable pins)")
                    for n in dev.all_generators()]
        if kind == "pwm_pin":
            gen, side, name = self.pwm_output(key)
            if gen is None or not dev.pwm_remappable(gen, side):
                return []
            return [(p, f"{p}  ({dev.pin_text(p)})" if dev.pin_text(p) else p) for p in dev.rp_pins()]
        if kind in ("pin", "rp"):
            pins = dev.rp_pins() if kind == "rp" else dev.port_pins()
            return [(p, f"{p}  ({dev.pin_text(p)})" if dev.pin_text(p) else p) for p in pins]
        if kind == "comparator":
            return [(c, f"{c}  ({', '.join(dev.func[c])})") for c in dev.comparator_sources()]
        if kind == "debugger":
            return [(n, f"{n}  (PGC{n} {dev.func[f'PGC{n}'][0]}, PGD{n} {dev.func[f'PGD{n}'][0]})") for n in dev.debug_channels()]
        if kind == "uart":
            return [(n, f"UART{n}") for n in dev.uarts()]
        if kind == "qei":
            return [(n, f"QEI{n}") for n in dev.qeis()]
        if kind == "opamp":
            return [(n, f"OA{n}  (out {dev.func[f'OA{n}OUT'][0]}, + {dev.func[f'OA{n}IN+'][0]}, - {dev.func[f'OA{n}IN-'][0]})")
                    for n in dev.opamps()]
        return []

    def choices(self, key: str, kind: Optional[str] = None) -> List[Tuple[Any, str]]:
        """what can be selected for a field now: the device has it and its pins are free"""
        dev = self.device()
        if dev is None:
            return []
        kind = kind or field_kind(key)
        claims = self.claims(dev)
        return [(v, t) for v, t in self.possible(dev, kind, key) if not self.blockers(dev, key, kind, v, claims)]

    def problem(self, key: str, kind: Optional[str] = None, value=None) -> str:
        """why the present value of a field is not possible ('' = fine)"""
        dev = self.device()
        kind = kind or field_kind(key)
        value = self.get(key) if value is None else value
        if dev is None or value is None:
            return ""
        values = [v for v, _t in self.possible(dev, kind, key)]
        if kind == "pwm_pin" and not values:
            gen, _side, name = self.pwm_output(key)
            return (f"select the generator of phase {key.split('.')[3].upper()} first" if gen is None
                    else f"{name} cannot be put on a remappable pin on the {dev.name}")
        if value not in values or type(value) not in {type(v) for v in values}:
            return f"{value} does not exist on the {dev.name} ({dev.package})"
        b = self.blockers(dev, key, kind, value)
        if b:
            return "; ".join(dict.fromkeys(f"{pin} is also used by {label(o, self.data)}" for pin, o in b))
        return ""

    # ---- checks
    def check(self) -> Tuple[List[str], List[str]]:
        """(errors, warnings): errors make the file unusable for motorBench or impossible on the device"""
        errors: List[str] = []
        warnings: List[str] = []
        get = self.get

        def number(path, required=True, positive=True):
            v = get(path)
            if v is None:
                if required:
                    errors.append(f"{label(path)}: missing")
                return None
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                errors.append(f"{label(path)}: not a number")
                return None
            if positive and v <= 0:
                errors.append(f"{label(path)}: must be positive")
                return None
            return v

        def ranged(path, positive=True):
            lo, hi, d = (number(f"{path}.{k}", positive=positive) for k in ("minimum", "maximum", "default"))
            if None not in (lo, hi, d) and not lo <= d <= hi:
                errors.append(f"{label(path)}: default {d:g} not within {lo:g} ... {hi:g}")

        def text(path, pattern=_ASCII, what="printable ASCII text", required=True):
            v = get(path)
            if v is None or v == "":
                if required:
                    errors.append(f"{label(path)}: missing")
            elif not isinstance(v, str) or not pattern.match(v):
                errors.append(f"{label(path)}: {what} expected")

        def choice(path, values):
            v = get(path)
            if v is None:
                errors.append(f"{label(path)}: missing")
            elif v not in values:
                errors.append(f"{label(path)}: one of {', '.join(values)} expected")

        def flag(path, required=True):
            v = get(path)
            if (v is None and required) or (v is not None and not isinstance(v, bool)):
                errors.append(f"{label(path)}: true or false expected")

        def resource(path, required=True):
            if get(path) is None:
                if required:
                    errors.append(f"{label(path, self.data)}: not selected")
                return
            p = self.problem(path)
            if p:
                errors.append(f"{label(path, self.data)}: {p}")

        text("identification.id")
        text("identification.displayName")
        dev = self.device()
        if dev is None:
            errors.append(f"device {self.device_name or '(none)'}: not a dsPIC33A device")

        # characteristics
        ranged("characteristics.voltage.dcLink")
        number("characteristics.voltage.dcLink.fullscale")
        number("characteristics.voltage.dcLink.timeConstant")
        vmax, vfs = get("characteristics.voltage.dcLink.maximum"), get("characteristics.voltage.dcLink.fullscale")
        if isinstance(vmax, (int, float)) and isinstance(vfs, (int, float)) and vmax > vfs:
            warnings.append(f"DC-link maximum {vmax:g} V above the voltage full scale {vfs:g} V: it cannot be measured")
        if get("characteristics.voltage.phase") is not None:
            number("characteristics.voltage.phase.fullscale")
            number("characteristics.voltage.phase.timeConstant")
        if get("characteristics.current.phase") is not None:
            fs = number("characteristics.current.phase.fullscale")
            number("characteristics.current.phase.timeConstant")
            cont = number("characteristics.current.phase.maximum.continuous")
            peak = number("characteristics.current.phase.maximum.peak", required=False)
            if cont and peak and cont > peak:
                errors.append("current phase: continuous rating above the peak rating")
            if fs and peak and peak > fs:
                warnings.append(f"peak current {peak:g} A above the current full scale {fs:g} A")
            g = "characteristics.current.phase.gainCorrectionFactors"
            if get(g) is not None:
                for k, lo, hi in (("Kaa", .5, 1.5), ("Kab", -.5, .5), ("Kba", -.5, .5), ("Kbb", .5, 1.5), ("Kcc", .5, 1.5)):
                    v = number(f"{g}.{k}", positive=False)
                    if v is not None and not lo <= v <= hi:
                        errors.append(f"gain correction {k}: {lo:g} ... {hi:g}")
        else:
            warnings.append("phase current measurement not described (motor control needs it)")
        if get("characteristics.current.dcLink") is not None:
            number("characteristics.current.dcLink.fullscale")
            number("characteristics.current.dcLink.timeConstant")
        ranged("characteristics.pwm.frequency")
        ranged("characteristics.pwm.deadTime", positive=False)
        lo = number("characteristics.pwm.dutyCycle.minimum", positive=False)
        hi = number("characteristics.pwm.dutyCycle.maximum", positive=False)
        if lo is not None and hi is not None and not 0.0 <= lo < hi <= 1.0:
            errors.append("duty cycle: 0 <= minimum < maximum <= 1 expected")
        if get("characteristics.gateDriver") is not None:
            text("characteristics.gateDriver.device", _IDENT, "an identifier (letters, digits, _)")
            for k in GATE_PINS:
                resource(f"characteristics.gateDriver.pins.{k}")
            for k in ("blankingTime", "deadTime"):
                v = get(f"characteristics.gateDriver.configuration.{k}")
                if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
                    errors.append(f"gate driver {k}: a whole number of ns expected")

        # peripherals
        text("peripherals.oscillator.clockSource")
        resource("peripherals.debugger.channel")
        if dev:
            for c in claims_of(dev, "peripherals.oscillator.clockSource", "clock", get("peripherals.oscillator.clockSource")):
                for o in self.claims(dev):
                    if o.pin == c.pin and o.key != c.key:
                        errors.append(f"oscillator: {c.pin} is also used by {label(o.key, self.data)}")
        ranged("peripherals.adc.samplingTime")
        if not isinstance(get("peripherals.adc.current"), dict):
            errors.append("ADC current channels: section missing")
        for k in CURRENT_KEYS:
            base = f"peripherals.adc.current.{k}"
            if get(base) is not None:
                resource(f"{base}.channel")
                flag(f"{base}.inverted")
                flag(f"{base}.signed")
        for k in ("a", "b"):
            if get(f"peripherals.adc.current.{k}") is None:
                warnings.append(f"no ADC channel for the phase {k.upper()} current")
        resource("peripherals.adc.voltage.dcLink.channel")
        flag("peripherals.adc.voltage.dcLink.signed", required=get("peripherals.adc.voltage.dcLink") is not None)
        for k in PHASES:
            base = f"peripherals.adc.voltage.{k}"
            if get(base) is not None:
                resource(f"{base}.channel")
                flag(f"{base}.signed")
        base = "peripherals.adc.voltage.absoluteReference"
        if get(base) is not None:
            resource(f"{base}.channel")
            number(f"{base}.nominal")
            flag(f"{base}.signed")
        base = "peripherals.adc.other.potentiometer"
        if get(base) is not None:
            resource(f"{base}.channel")
            flag(f"{base}.signed")
            flag(f"{base}.inverted", required=False)
            lo, hi = (number(f"{base}.{k}", required=False, positive=False) for k in ("minimum", "maximum"))
            if any(v is not None and not 0 <= v <= 1 for v in (lo, hi)) or (lo is not None and hi is not None and lo >= hi):
                errors.append("potentiometer: 0 <= minimum < maximum <= 1 expected")
        base = "peripherals.adc.other.bridgeTemperature"
        if get(base) is not None:
            resource(f"{base}.channel")
            flag(f"{base}.signed")
            number(f"{base}.offset", positive=False)
            number(f"{base}.gain", positive=False)
        names = []
        for i, _c in enumerate(get("peripherals.adc.custom", []) or []):
            base = f"peripherals.adc.custom.{i}"
            text(f"{base}.name", _IDENT, "an identifier (letters, digits, _)")
            resource(f"{base}.channel")
            flag(f"{base}.signed")
            names.append(get(f"{base}.name"))
        if len(names) != len(set(names)):
            errors.append("custom ADC channels: names must be unique")
        if dev:
            ia, ib = get("peripherals.adc.current.a.channel"), get("peripherals.adc.current.b.channel")
            if ia and ib and str(ia)[:3] == str(ib)[:3]:
                warnings.append(f"phase currents A ({ia}) and B ({ib}) share one ADC: they cannot be sampled at the same instant")

        for k in ("upper", "lower"):
            choice(f"peripherals.pwm.polarity.{k}", POLARITIES)
        for k in PHASES:
            resource(f"peripherals.pwm.generators.{k}")
            # output pins on remappable pins (PPS, MC tuner extension): optional with fixed pins, required without
            gen = get(f"peripherals.pwm.generators.{k}")
            fixed = dev is not None and gen in dev.generators()
            for side in ("upper", "lower"):
                path = f"peripherals.pwm.pins.{k}.{side}"
                if get(path) is None:
                    if dev is not None and gen is not None and not fixed and gen in dev.all_generators():
                        errors.append(f"{label(path)}: PG{gen} has no fixed pins on the {dev.name} - select a remappable pin")
                    continue
                resource(path)
        choice("peripherals.pwm.fault.polarity", POLARITIES)
        text("peripherals.pwm.fault.source")
        src = str(get("peripherals.pwm.fault.source", "") or "")
        m = re.match(r"^(CMP|PCI)(\d+)", src)
        if dev and m and f"{m.group(1)}{m.group(2)}" not in dev.fault_sources():
            errors.append(f"PWM fault source: {m.group(1)}{m.group(2)} does not exist on the {dev.name}")
        if get("peripherals.comparator") is not None:
            resource("peripherals.comparator.source")
            flag("peripherals.comparator.inverted")
            t = number("peripherals.comparator.threshold", positive=False)
            if t is not None and not 0 <= t <= 1:
                errors.append("comparator threshold: 0 ... 1 (fraction of AVDD)")
        if m and m.group(1) == "CMP":
            cs = re.match(r"^CMP(\d+)", str(get("peripherals.comparator.source", "") or ""))
            if not cs or cs.group(1) != m.group(2):
                warnings.append(f"PWM fault source CMP{m.group(2)}, but the comparator section does not configure CMP{m.group(2)}")
        if get("peripherals.opamp") is not None and dev:
            en = get("peripherals.opamp.enabled")
            if not isinstance(en, list):
                errors.append("op-amps: list of enabled op-amps missing")
            else:
                for n in en:
                    p = self.problem(f"peripherals.opamp.{n}", "opamp", n)
                    if p:
                        errors.append(f"op-amp {n}: {p}")
                    elif n > 3:
                        errors.append(f"op-amp {n}: the motorBench schema allows 1 ... 3")
        for sect, pins, optional in (("uart", ("RX", "TX"), ()), ("qei", ("A", "B"), ("Z",))):
            if get(f"peripherals.{sect}") is not None:
                if get(f"peripherals.{sect}.instance") is not None:
                    resource(f"peripherals.{sect}.instance")
                for k in pins:
                    resource(f"peripherals.{sect}.pins.{k}")
                for k in optional:
                    resource(f"peripherals.{sect}.pins.{k}", required=False)
        for name, entry in (get("peripherals.gpio", {}) or {}).items():
            base = f"peripherals.gpio.{name}"
            if not _IDENT.match(str(name)):
                errors.append(f"GPIO '{name}': the name must be an identifier")
            resource(f"{base}.pin")
            choice(f"{base}.direction", ("input", "output"))
            choice(f"{base}.polarity", POLARITIES)
            for k in GPIO_FLAGS:
                flag(f"{base}.{k}", required=False)
            if isinstance(entry, dict) and entry.get("weakPullUp") and entry.get("weakPullDown"):
                errors.append(f"GPIO {name}: weak pull-up and pull-down together")

        # entries the schema does not know, and whatever else the installed motorBench schema objects to
        if hardware.motorbench_schema() is not None:
            schema = hardware.validate_schema(_prune(self.data))
            warnings += [f"schema: {e.replace('not allowed here', 'unknown entry (kept)')}" for e in schema
                         if e.endswith("not allowed here")]
            if not errors:
                errors += [f"schema: {e}" for e in schema if not e.endswith("not allowed here")]
        return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings))

    # ---- files
    def to_yaml(self) -> str:
        data = _prune(self.data)
        top = [k for k in ("identification", "characteristics", "peripherals") if k in data]
        data = {k: data[k] for k in top + [k for k in data if k not in top]}
        body = yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True, width=1000)
        return "".join(h + "\n" for h in self.header) + body

    def save(self, path: Optional[str] = None) -> str:
        path = os.path.abspath(path or self.path)
        text = self.to_yaml()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
        self.path, self.modified = path, False
        return path

    @classmethod
    def new(cls, device: str) -> "BoardDoc":
        return cls(skeleton(device))

    @classmethod
    def load(cls, path: str) -> "BoardDoc":
        name = os.path.basename(path)
        try:
            with open(path, encoding="utf-8-sig") as fh:
                text = fh.read()
            data = yaml.safe_load(text)
        except (OSError, UnicodeDecodeError) as exc:
            raise BoardModelError(f"{name}: {exc}") from exc
        except yaml.YAMLError as exc:
            raise BoardModelError(f"{name}: not a valid YAML file ({exc})") from exc
        if not isinstance(data, dict) or not isinstance(data.get("characteristics"), dict) \
                or not isinstance(data.get("peripherals"), dict):
            raise BoardModelError(f"{name}: not a motorBench board file (characteristics / peripherals missing)")
        data = _normalise(data)
        dev = find_device(data["characteristics"].get("device", ""))
        if not dev:
            raise BoardModelError(f"{name}: device {data['characteristics'].get('device', '(none)')} is not a dsPIC33A "
                                  "device of the database")
        data["characteristics"]["device"] = dev
        bad = _wrong_shape(data)
        if bad:
            raise BoardModelError(f"{name}: unexpected structure at {bad}")
        header = []
        for line in text.splitlines():
            if not line.startswith("#"):
                break
            header.append(line.rstrip())
        return cls(data, os.path.abspath(path), header)


# sections the editor walks into: they must be mappings (lists where noted)
_MAPPINGS = ["identification", "characteristics.voltage", "characteristics.voltage.dcLink", "characteristics.voltage.phase",
             "characteristics.current", "characteristics.current.phase", "characteristics.current.phase.maximum",
             "characteristics.current.phase.gainCorrectionFactors", "characteristics.current.dcLink", "characteristics.pwm",
             "characteristics.pwm.frequency", "characteristics.pwm.deadTime", "characteristics.pwm.dutyCycle",
             "characteristics.gateDriver", "characteristics.gateDriver.pins", "characteristics.gateDriver.configuration",
             "peripherals.oscillator", "peripherals.debugger", "peripherals.adc", "peripherals.adc.current",
             "peripherals.adc.voltage", "peripherals.adc.other", "peripherals.adc.samplingTime", "peripherals.pwm",
             "peripherals.pwm.polarity", "peripherals.pwm.generators", "peripherals.pwm.fault", "peripherals.pwm.pins",
             "peripherals.pwm.pins.a", "peripherals.pwm.pins.b", "peripherals.pwm.pins.c", "peripherals.comparator",
             "peripherals.opamp", "peripherals.uart", "peripherals.uart.pins", "peripherals.qei", "peripherals.qei.pins",
             "peripherals.gpio"]


def _wrong_shape(data: dict) -> str:
    doc = BoardDoc(data)
    for p in _MAPPINGS:
        v = doc.get(p)
        if v is not None and not isinstance(v, dict):
            return p
    for p in [f"peripherals.adc.{s}.{k}" for s, keys in (("current", CURRENT_KEYS), ("voltage", VOLTAGE_KEYS + ("absoluteReference",)),
                                                         ("other", ("potentiometer", "bridgeTemperature"))) for k in keys]:
        v = doc.get(p)
        if v is not None and not isinstance(v, dict):
            return p
    for p in ("peripherals.adc.custom", "peripherals.opamp.enabled", "identification.supportedPims"):
        v = doc.get(p)
        if v is not None and not isinstance(v, list):
            return p
    for p, v in _walk(data):
        if field_kind(p) and v is not None and not isinstance(v, (str, int)):
            return p
    if any(not isinstance(v, dict) for v in (doc.get("peripherals.gpio") or {}).values()):
        return "peripherals.gpio"
    if any(not isinstance(v, dict) for v in (doc.get("peripherals.adc.custom") or [])):
        return "peripherals.adc.custom"
    if any(not isinstance(v, int) for v in (doc.get("peripherals.opamp.enabled") or [])):
        return "peripherals.opamp.enabled"
    return ""


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2 or args[0] != "check":
        print(__doc__)
        return 2
    bad = 0
    for p in args[1:]:
        try:
            errors, warnings = BoardDoc.load(p).check()
        except BoardModelError as exc:
            errors, warnings = [str(exc)], []
        print(f"{p}: {'OK' if not errors else f'{len(errors)} errors'}")
        for e in errors:
            print("  ERROR:", e)
        for w in warnings:
            print("  warning:", w)
        bad += bool(errors)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
