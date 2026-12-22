"""
test_server_board_sim.py -- the engine's Board editor and Hardware tab (srv_board.py) over its JSON-lines protocol:
choices follow the device and the used pins, edit, sections, op-amps, GPIO / custom ADC, save / load, reference files
refused; board list, "applied?", add / remove custom files, Apply (no build) to COPIES of mb_float.X / bootloader.X
(MC_TUNER_FW_ROOT), the export check.  No hardware, the repository projects are not touched.

    python test_server_board_sim.py
"""
import os
import shutil
import sys
import tempfile

import yaml

import board_model as bm
import hardware as hw

tmp = tempfile.mkdtemp(prefix="srvboard_")
for n in ("mb_float.X", "bootloader.X"):
    shutil.copytree(os.path.join(hw.REPO, n), os.path.join(tmp, n),
                    ignore=shutil.ignore_patterns("_build", "out", "cmake", "build", "dist", "debug", ".generated_files"))
os.environ["MC_TUNER_FW_ROOT"] = tmp
hw.MB_FLOAT, hw.BOOTLOADER = os.path.join(tmp, "mb_float.X"), os.path.join(tmp, "bootloader.X")   # this process, too
os.environ["MC_TUNER_SETTINGS"] = os.path.join(tmp, "settings.json")
from test_server_sim import Client  # noqa: E402

ok = True


def check(cond, text):
    global ok
    print(("ok    " if cond else "FAIL  ") + text)
    ok = ok and bool(cond)


def items(view, path):
    return [v for v, _t in view["choices"][path]["items"]]


def get(view, path, default=None):
    node = view["data"]
    for k in path.split("."):
        if isinstance(node, list) and k.isdigit() and int(k) < len(node):
            node = node[int(k)]
        elif isinstance(node, dict) and k in node:
            node = node[k]
        else:
            return default
    return node


def main():
    c = Client()
    repo_dev = hw.project_device(os.path.join(hw.REPO, "mb_float.X"))
    # ------------------------------------------------------------------ board editor
    v = c.call("board.init", be_dir="")
    check("unavailable" not in v and not v["errors"] and not v["path"], f"starts with a valid copy of a reference board "
          f"({v.get('device')}; {'; '.join(v.get('errors', []))[:120]})")
    check(v["devices"] == bm.device_names() and len(v["devices"]) >= 60, f"all dsPIC33A devices: {len(v['devices'])}")

    ref = os.path.join(hw.BOARDS_DIR, "mclv-48v-300w_dspic33ak128mc106.yaml")
    v = c.call("board.load", path=ref)
    check(v["path"] == "", "reference board is opened as a copy")
    check("AD1AN0" not in items(v, "peripherals.adc.current.b.channel"), "used channel not offered for another signal")
    v = c.call("board.adc", base="peripherals.adc.current.a", value=None)
    check("AD1AN0" in items(v, "peripherals.adc.current.b.channel") and get(v, "peripherals.adc.current.a") is None,
          "freed channel is offered again")
    v = c.call("board.adc", base="peripherals.adc.current.a", value="AD1AN0")
    v = c.call("board.set", path="peripherals.adc.current.a.inverted", value=True)
    check(get(v, "peripherals.adc.current.a") == {"channel": "AD1AN0", "inverted": True, "signed": False},
          f"channel selected again: {get(v, 'peripherals.adc.current.a')}")
    v = c.call("board.device", name="dsPIC33AK32MC102")
    check(len(v["errors"]) > 0, f"device change to 28 pins: impossible selections are errors ({len(v['errors'])})")
    check(bool(v["choices"]["peripherals.uart.pins.RX"]["problem"]), "impossible value kept and marked: "
          + v["choices"]["peripherals.uart.pins.RX"]["problem"])
    v = c.call("board.clear")
    check(not [e for e in v["errors"] if "does not exist" in e or "also used" in e], "Clear impossible selections")

    v = c.call("board.new", device="dsPIC33AK256MC506")
    check(any("fullscale: missing" in e for e in v["errors"]), "new board: scaling still to be entered")
    for path, text in (("identification.id", "test-board"), ("identification.displayName", "Test board"),
                       ("characteristics.voltage.dcLink.fullscale", "75.9"), ("characteristics.voltage.dcLink.minimum", "12"),
                       ("characteristics.voltage.dcLink.maximum", "48"), ("characteristics.voltage.dcLink.default", "24"),
                       ("characteristics.voltage.dcLink.timeConstant", "4.7e-6"),
                       ("characteristics.current.phase.fullscale", "22"),
                       ("characteristics.current.phase.maximum.continuous", "10"),
                       ("characteristics.current.phase.timeConstant", "2e-7")):
        v = c.call("board.set_text", path=path, text=text, number=path.startswith("characteristics"))
    check(v["texts"]["characteristics.voltage.dcLink.timeConstant"] == "4.7e-06", "number shown as in the PyQt GUI (4.7e-06)")
    v = c.call("board.set_text", path="characteristics.voltage.dcLink.default", text="abc", number=True)
    check(get(v, "characteristics.voltage.dcLink.default") == 24 and v.get("field_error", {}).get("path")
          == "characteristics.voltage.dcLink.default", "text in a number field is refused")
    for path, adc in (("current.a", "AD1"), ("current.b", "AD2"), ("voltage.dcLink", "AD3")):
        key = f"peripherals.adc.{path}.channel"
        v = c.call("board.adc", base=f"peripherals.adc.{path}", value=next(x for x in items(v, key) if x.startswith(adc)))
    v = c.call("board.section", path="peripherals.uart", on=True)
    v = c.call("board.set", path="peripherals.uart.pins.RX", value=items(v, "peripherals.uart.pins.RX")[0])
    check(get(v, "peripherals.uart.pins.RX") not in items(v, "peripherals.uart.pins.TX"), "RX pin not offered for TX")
    v = c.call("board.set", path="peripherals.uart.pins.TX", value=items(v, "peripherals.uart.pins.TX")[0])
    v = c.call("board.section", path="peripherals.uart", on=False)
    check(get(v, "peripherals.uart") is None, "optional section switched off")
    v = c.call("board.section", path="peripherals.uart", on=True)
    check(get(v, "peripherals.uart.pins.TX") is not None, "and on again with its values")
    v = c.call("board.section", path="peripherals.comparator", on=True)
    v = c.call("board.opamp", n=1, on=True)
    check(get(v, "peripherals.opamp.enabled") == [1] and v["opamps"][0]["checked"], "op-amp enabled")
    v = c.call("board.gpio_add", name="MCAF_LED1")
    check(v["gpio"] == ["MCAF_LED1"] and "MCAF_LED1" not in v["gpio_free"], "GPIO added")
    v = c.call("board.set", path="peripherals.gpio.MCAF_LED1.pin", value=items(v, "peripherals.gpio.MCAF_LED1.pin")[0])
    check(get(v, "peripherals.gpio.MCAF_LED1.pin") is not None, "GPIO pin selected")
    v = c.call("board.custom_add")
    v = c.call("board.set", path="peripherals.adc.custom.0.channel", value=items(v, "peripherals.adc.custom.0.channel")[0])
    check(get(v, "peripherals.adc.custom.0.channel") is not None, "custom ADC channel added")
    check(not v["errors"], "complete new board without errors: " + "; ".join(v["errors"])[:200])
    check("id: test-board" in v["yaml"] and v["usage"], "YAML preview and pin usage")

    path = os.path.join(tmp, "test-board")
    v = c.call("board.save", path=path)
    path += ".yaml"
    check(v["path"] == os.path.abspath(path) and os.path.exists(path) and not v["modified"], "save (.yaml added)")
    saved = yaml.safe_load(open(path))
    check(saved["characteristics"]["device"] == "dsPIC33AK256MC506" and saved["peripherals"]["opamp"]["enabled"] == [1],
          "saved file")
    check(not hw.validate_schema(saved), "saved file passes the schema")
    before = v["yaml"]
    c.call("board.new", device="dsPIC33AK128MC106")
    v = c.call("board.load", path=path)
    check(v["yaml"] == before and v["path"] == os.path.abspath(path), "load")
    try:
        c.call("board.save", path=ref)
        check(False, "reference files are not overwritten")
    except RuntimeError as exc:
        check("not overwritten" in str(exc), "reference files are not overwritten")
    v = c.call("board.gpio_remove", row=0)
    check(get(v, "peripherals.gpio") is None and v["modified"], "GPIO removed")
    v = c.call("board.custom_remove", row=0)
    check(get(v, "peripherals.adc.custom") is None, "custom ADC channel removed")

    # ------------------------------------------------------------------ hardware tab (copies of the projects)
    lst = c.call("hw.list", custom=[], select=None)
    labels = [b["label"] for b in lst["boards"]]
    check(any("AK128MC106" in n for n in labels) and any("AK512MC510" in n for n in labels), f"two supported boards: {labels}")
    # boards for motorBench only (no firmware build for their device) are listed too, but cannot be applied
    supported = {d.lower() for d in hw.devices()}
    fw_boards = [b["path"] for b in lst["boards"] if hw.load_board(b["path"]).device.lower() in supported]
    for p in (b["path"] for b in lst["boards"] if b["path"] not in fw_boards):
        info = c.call("hw.select", path=p)
        check(not info["apply_enabled"] and any("not supported" in e for e in info["errors"]),
              f"listed, not applicable: {os.path.basename(p)}")
    dev = hw.project_device(hw.MB_FLOAT)
    check(dev.lower() in os.path.basename(lst["selected"]).lower() and lst["info"]["matches"]
          and "built for this board" in lst["info"]["status"], f"selected: the board the project is built for ({dev})")
    other = next(p for p in fw_boards if dev.lower() not in os.path.basename(p).lower())
    info = c.call("hw.select", path=other)
    check(not info["matches"] and f"built for {dev}" in info["status"] and info["apply_enabled"],
          f"other board: firmware does not match yet ({info['status'][:80]})")
    check(info["hall"] and len(info["hall"]["pins"]) == 3, f"Hall inputs of the DIM: {info['hall']}")
    a = c.call("hw.apply_info", path=other)
    check(a["old_dev"] == dev and not a["errors"], f"apply question: {a['old_dev']} -> {a['device']}")
    r = c.call("hw.apply", path=other, build=False, timeout=300)
    check(r["info"]["matches"] and hw.project_device(hw.MB_FLOAT).lower() == a["device"].lower()
          and hw.project_device(hw.BOOTLOADER).lower() == a["device"].lower(), "apply: copies rewritten for " + a["device"])
    check(hw.project_device(os.path.join(hw.REPO, "mb_float.X")) == repo_dev, "the repository projects are untouched")

    data = yaml.safe_load(open(other))
    data["identification"]["id"] = "custom-gain"
    data["identification"]["displayName"] = "MCLV gain 12.45"
    data["characteristics"]["current"]["phase"]["fullscale"] = 44.176
    cp = os.path.join(tmp, "custom.yaml")
    yaml.safe_dump(data, open(cp, "w"))
    lst = c.call("hw.add", path=cp, custom=[])
    check(lst["custom"] == [os.path.abspath(cp)] and lst["selected"] == os.path.abspath(cp)
          and any(b["label"].startswith("MCLV gain 12.45") for b in lst["boards"]) and lst["info"]["apply_enabled"],
          "custom file added and selected")
    check(abs(lst["info"]["i_fullscale"] - 44.176) < 1e-6, "board limits for the other tabs (current full scale)")
    data["peripherals"]["uart"]["pins"]["TX"] = data["peripherals"]["uart"]["pins"]["RX"][:2] + "9"   # another pin
    bad = os.path.join(tmp, "bad.yaml")
    yaml.safe_dump(data, open(bad, "w"))
    lst = c.call("hw.add", path=bad, custom=lst["custom"])
    check(not lst["info"]["apply_enabled"] and any("differ" in e for e in lst["info"]["errors"]),
          "custom file with other pins listed but not applicable")
    lst = c.call("hw.list", custom=[p for p in lst["custom"] if p != os.path.abspath(bad)], select=None)
    check(all("bad" not in b["path"] for b in lst["boards"]) and lst["custom"] == [os.path.abspath(cp)],
          "custom file removed from the list")
    try:
        c.call("hw.add", path=os.path.join(tmp, "settings_missing.yaml"), custom=[])
        check(False, "a missing file is refused")
    except RuntimeError:
        check(True, "a missing file is refused")
    lst = c.call("hw.list", custom=["C:/nowhere/x.yaml", cp], select="C:/nowhere/x.yaml")
    check(lst["custom"] == [os.path.abspath(cp)], "custom files that do not exist are dropped (settings)")

    # firmware export check (the export agent calls export_check_hardware through getattr; here: in-process)
    import srv_board
    m = srv_board.BoardMixin()
    m.init_board()
    check(m.export_check_hardware({"hardware": {"board": other}}) is None, "export check: applied board passes")
    ref512 = next(p for p in fw_boards if p != other)
    msg = m.export_check_hardware({"hardware": {"board": ref512}})
    check(msg and "Apply it first" in msg, f"export check: not applied -> {msg.splitlines()[0] if msg else None}")
    check(m.export_check_hardware({"hardware": {"board": ""}}) is None, "export check: no board selected")

    c.call("shutdown")
    c.p.wait(10)
    shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
