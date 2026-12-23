"""Board editor model: device database, possible configurations of all dsPIC33A devices, checks, load / save."""
import copy
import os
import sys
import tempfile

import yaml

import board_model as bm
import hardware

ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


names = bm.device_names()
check("database: all devices of both dsPIC33A families", len(names) >= 60
      and any("MPS" in n for n in names) and any("MC" in n for n in names), f"{len(names)} devices")


def fill(doc):
    """complete a new board using only what the editor offers"""
    for path, v in (("characteristics.voltage.dcLink", dict(fullscale=75.9, minimum=12.0, maximum=48.0, default=24.0, timeConstant=4.7e-6)),
                    ("characteristics.current.phase", dict(fullscale=22.0, timeConstant=2e-7, maximum=dict(continuous=10.0)))):
        doc.set(path, v)
    for path in ("current.a", "current.b", "voltage.dcLink"):
        free = doc.choices(f"peripherals.adc.{path}.channel")
        # phase B on another ADC than phase A
        other = [c for c in free if path != "current.b" or c[0][:3] != doc.get("peripherals.adc.current.a.channel")[:3]]
        doc.set(f"peripherals.adc.{path}", dict(channel=(other or free)[0][0], signed=False))
        if path.startswith("current"):
            doc.set(f"peripherals.adc.{path}.inverted", True)
    for sect, pins in (("uart", ("RX", "TX")), ("qei", ("A", "B", "Z"))):
        doc.set(f"peripherals.{sect}", {"instance": 1, "pins": {}})
        for k in pins:
            doc.set(f"peripherals.{sect}.pins.{k}", doc.choices(f"peripherals.{sect}.pins.{k}")[0][0])
    doc.set("peripherals.gpio.MCAF_LED1", {"direction": "output", "polarity": "active-high"})
    doc.set("peripherals.gpio.MCAF_LED1.pin", doc.choices("peripherals.gpio.MCAF_LED1.pin")[0][0])
    src = doc.choices("peripherals.comparator.source")
    doc.set("peripherals.comparator", dict(source=src[0][0], inverted=False, threshold=0.9))
    doc.set("peripherals.pwm.fault.source", src[0][0][:4])


tmp = tempfile.mkdtemp(prefix="board_")
bad = []
for n in names:
    doc = bm.BoardDoc.new(n)
    fill(doc)
    errors, _w = doc.check()
    p = doc.save(os.path.join(tmp, n + ".yaml"))
    again = bm.BoardDoc.load(p)
    if errors or again.check()[0] or again.to_yaml() != doc.to_yaml():
        bad.append(f"{n}: {errors or again.check()[0]}")
check("every device: a board built from the offered choices has no errors and survives save / load", not bad, "; ".join(bad[:3]))

for p in hardware.builtin_board_paths():
    doc = bm.BoardDoc.load(p)
    errors, _w = doc.check()
    check(f"reference board {os.path.basename(p)}: no errors", not errors, "; ".join(errors))
    q = doc.save(os.path.join(tmp, "copy.yaml"))
    with open(p, encoding="utf-8") as fh:
        a = yaml.safe_load(fh)
    with open(q, encoding="utf-8") as fh:
        b = yaml.safe_load(fh)
    check("  saved copy has the same content", a == b)
    b_err = hardware.check_board(hardware.load_board(q))[0]
    if doc.device_name.lower() in {d.lower() for d in hardware.devices()}:
        check("  and the Hardware tab accepts it", not b_err, "; ".join(b_err))
    else:                                                   # a board for motorBench only: no firmware build for its device
        check("  and the Hardware tab refuses it (no firmware for its device)", any("not supported" in e for e in b_err),
              "; ".join(b_err))

ref = bm.BoardDoc.load(os.path.join(hardware.BOARDS_DIR, "mclv-48v-300w_dspic33ak128mc106.yaml"))
dev = ref.device()
offered = lambda key: [v for v, _t in ref.choices(key)]                          # noqa: E731
check("a used ADC channel is not offered again", "AD1AN0" not in offered("peripherals.adc.current.b.channel")
      and "AD1AN0" in offered("peripherals.adc.current.a.channel"))
check("PWM pins of the motor phases are not offered as GPIO", "RD2" not in offered("peripherals.gpio.MCAF_LED1.pin"))
check("UART pins are not offered for the encoder", "RC10" not in offered("peripherals.qei.pins.A"))
check("debugger pins are not offered", "RB3" not in offered("peripherals.uart.pins.RX"))
check("a used generator is not offered for another phase", offered("peripherals.pwm.generators.b") == [2, 4],
      str(offered("peripherals.pwm.generators.b")))
check("comparator may share the op-amp output with the ADC", "CMP3A" in offered("peripherals.comparator.source"))
check("channels of ADCs the device does not have are not offered",
      not [v for v in offered("peripherals.adc.current.a.channel") if v[:3] in ("AD3", "AD4", "AD5")])
check("QEI instances of the device", offered("peripherals.qei.instance") == [1] and offered("peripherals.uart.instance") == [1, 2, 3])


def broken(path, value, text):
    d = bm.BoardDoc(copy.deepcopy(ref.data))
    d.set(path, value)
    errors = d.check()[0]
    check(f"refused: {path} = {value}", any(text in e for e in errors), "; ".join(errors)[:160])


broken("peripherals.adc.current.b.channel", "AD1AN0", "also used by")
broken("peripherals.adc.current.b.channel", "AD3AN0", "does not exist")
broken("peripherals.uart.pins.TX", "RE1", "does not exist")
broken("peripherals.gpio.MCAF_LED1.pin", "RD2", "also used by")
broken("peripherals.pwm.generators.c", 1, "also used by")
broken("peripherals.pwm.generators.c", 7, "does not exist")
broken("peripherals.qei.instance", 2, "does not exist")
broken("peripherals.comparator.source", "CMP4A", "does not exist")
broken("peripherals.debugger.channel", 9, "does not exist")
broken("peripherals.oscillator.clockSource", "external crystal 8 MHz", "RC0") if "RC0" in [c.pin for c in ref.claims(dev)] else None
broken("peripherals.adc.current.c.channel", "AD2AN0", "also used by")                 # RA3 = OA1IN- of the enabled op-amp 1
broken("characteristics.voltage.dcLink.default", 99.0, "not within")
broken("characteristics.pwm.dutyCycle.maximum", 1.5, "duty cycle")
broken("characteristics.voltage.dcLink.fullscale", None, "missing")

small = bm.BoardDoc(copy.deepcopy(ref.data))
small.set("characteristics.device", "dsPIC33AK128MC102")
check("a 28 pin device reports the missing pins", any("does not exist" in e for e in small.check()[0]))

p = os.path.join(tmp, "ck.yaml")
with open(p, "w") as fh:
    fh.write("characteristics:\n  device: dsPIC33CK256MP508\nperipherals: {}\n")
try:
    bm.BoardDoc.load(p)
    check("a dsPIC33C board is refused", False)
except bm.BoardModelError as exc:
    check("a dsPIC33C board is refused", "not a dsPIC33A" in str(exc), str(exc))

# ---- PWM outputs on remappable pins (PPS, editor extension peripherals.pwm.pins.<phase>.<upper|lower>)
pp = bm.BoardDoc(copy.deepcopy(ref.data))
up = "peripherals.pwm.pins.a.upper"
rp = [v for v, _t in pp.choices(up)]
check("PPS: remappable pins offered for a PWM output, not the pins in use", rp and "RD2" not in rp
      and all(p in pp.device().rp_pins() for p in rp), f"{len(rp)} pins")
pin = rp[0]
pp.set(up, pin)
check("PPS: a remapped output on a free pin is fine", not pp.problem(up) and not any("PWM phase" in e for e in pp.check()[0]))
check("PPS: the pin is in use (not offered as GPIO any more)",
      pin not in [v for v, _t in pp.choices("peripherals.gpio.MCAF_LED1.pin")])
check("PPS: the fixed pins of the generator stay in use", "RD2" not in [v for v, _t in pp.choices("peripherals.gpio.MCAF_LED1.pin")])
again = bm.BoardDoc.load(pp.save(os.path.join(tmp, "pps.yaml")))
check("PPS: saved and loaded back", again.get(up) == pin and "pins:" in again.to_yaml())
check("PPS: the firmware refuses it (pins differ from the DIM mapping)",
      any("pwm.pins.a.upper" in e for e in hardware.check_board(hardware.load_board(again.path))[0]))
pp.set("peripherals.pwm.pins.b.lower", pin)
check("PPS: one pin for two outputs is refused", "also used by" in pp.problem("peripherals.pwm.pins.b.lower"))
pp.set("peripherals.pwm.pins.b.lower", None)
nogen = bm.BoardDoc.new("dsPIC33AK256MC205")
gens = [v for v, _t in nogen.choices("peripherals.pwm.generators.c")]
dev = nogen.device()
pps_only = [g for g in gens if g not in dev.generators()]
check("PPS: generators without fixed pins are offered (dsPIC33AK256MC205: PG5 ... PG8)", pps_only == [5, 6, 7, 8], str(gens))
nogen.set("peripherals.pwm.generators.c", 5)
need = [e for e in nogen.check()[0] if "PG5 has no fixed pins" in e]
check("PPS: such a generator needs both output pins", len(need) == 2, "; ".join(need))
for side in ("upper", "lower"):
    nogen.set(f"peripherals.pwm.pins.c.{side}", nogen.choices(f"peripherals.pwm.pins.c.{side}")[0][0])
check("PPS: ... and is fine with them", not any("PWM phase" in e or "PG5" in e for e in nogen.check()[0]))

print("BOARD MODEL:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
