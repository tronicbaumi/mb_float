"""
test_server_boot_sim.py -- the engine's Boot loader tab (srv_boot.py) over its JSON-lines protocol, without hardware:
image check (empty / missing / not an image / a synthetic application hex), harness / generated project / boot loader
hex lookup, and the refusals that keep the board untouched (simulation, no valid image).  Nothing is sent to a COM port
and nothing is programmed or built.

    python test_server_boot_sim.py
"""
import json
import os
import shutil
import struct
import sys
import tempfile

import boot_image as bi
import boot_update

tmp = tempfile.mkdtemp(prefix="srvboot_")
os.environ["MC_TUNER_SETTINGS"] = os.path.join(tmp, "settings.json")
from test_server_sim import Client  # noqa: E402

ok = True


def check(cond, text):
    global ok
    print(("ok    " if cond else "FAIL  ") + text)
    ok = ok and bool(cond)


def synthetic_hex(path):
    """an application hex as test_boot_image.py makes it: header at 0x806004, vector table at 0x806080, some code"""
    mem = {}
    hdr = struct.pack("<IIIIIIIIIII", 2, 4, 0x00010203, 3, 4, 0, 1, 4, bi.EXEC_LENGTH - bi.CODE_OFFSET, 0, 0)
    for i, b in enumerate(hdr):
        mem[bi.EXEC_ORIGIN + bi.HEADER_OFFSET + i] = b
    for i in range(0x400):
        mem[bi.EXEC_ORIGIN + bi.CODE_OFFSET + i] = (i * 7 + 1) & 0xFF
    bi.write_hex(path, mem)


def main():
    c = Client()
    harness = boot_update.default_application_image()
    info = c.call("boot.info", image=None)
    check(info["baud"] == boot_update.BOOT_BAUD == 460800, f"boot loader baud {info['baud']}")
    check(info["image"] == (harness or ""), f"image: the harness build ({info['image'] or 'not built'})")
    if harness and os.path.exists(harness):
        check(info["check"]["tone"] == "good" and info["check"]["text"].startswith("image OK"), "harness image: " + info["check"]["text"])
    else:
        check(info["check"]["tone"] == "warn", "no harness build: " + info["check"]["text"])
    check(info["hex"]["path"].endswith(".hex") and info["hex"]["built"] == os.path.exists(boot_update.bootloader_hex()),
          f"boot loader hex: {info['hex']['path']} built={info['hex']['built']}")

    r = c.call("boot.check_image", image="")
    check(r == {"tone": "warn", "text": "select the application .hex / .bin"}, "empty image field")
    r = c.call("boot.check_image", image=os.path.join(tmp, "missing.hex"))
    check(r == {"tone": "bad", "text": "file not found"}, "missing file")
    txt = os.path.join(tmp, "notes.txt")
    open(txt, "w").write("x")
    r = c.call("boot.check_image", image=txt)
    check(r["tone"] == "bad" and ".hex" in r["text"], "not an image: " + r["text"])
    hx = os.path.join(tmp, "app.hex")
    synthetic_hex(hx)
    r = c.call("boot.check_image", image=hx)
    check(r["tone"] == "good" and "version 1.2.3" in r["text"], "synthetic application hex: " + r["text"])
    info = c.call("boot.info", image=hx)
    check(info["image"] == hx, "saved boot_image is used when it exists")
    info = c.call("boot.info", image=os.path.join(tmp, "gone.hex"))
    check(info["image"] == (harness or ""), "a saved boot_image that does not exist: the harness build")

    check(c.call("boot.harness_image") == (harness if harness and os.path.exists(harness) else ""), "Harness build lookup")
    json.dump({"xdir": tmp, "xname": "nothing_here"}, open(os.environ["MC_TUNER_SETTINGS"], "w"))
    check(c.call("boot.generated_image") == "", "Generated project not built: ''")
    check(c.call("boot.generated_image", project_dir=os.path.join(tmp, "x.X")) == "", "Generated project (dir given) not built")

    for kw, want in ((dict(sim=True, image=hx), "Not available in the simulation"),
                     (dict(sim=False, image=os.path.join(tmp, "missing.hex")), "Select a valid application image")):
        try:
            c.call("boot.update", port="COM_NONE", request=False, **kw)
            check(False, f"update refused: {want}")
        except RuntimeError as exc:
            check(want in str(exc), f"update refused: {exc}")
    try:
        c.call("boot.program", image=txt)
        check(False, "program refused without a valid image")
    except RuntimeError as exc:
        check("valid application image" in str(exc), f"program refused: {exc}")
    check(not [e for e in c.drain("boot_progress")], "no transfer was started")

    c.call("shutdown")
    c.p.wait(10)
    shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
