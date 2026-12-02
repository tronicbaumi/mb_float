"""hardware files and device switching (pi_tuner/hardware.py), on copies of mb_float.X and bootloader.X.

  python test_hardware.py            board files, check rules, AK128 -> AK512 -> AK128 round trip of both projects
  python test_hardware.py --build    the same plus MPLAB X builds of every step (several minutes)
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

import hardware as hw

BUILD = "--build" in sys.argv
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


def tree(proj):
    """device-relevant text of a project: every source / header / linker script / configurations.xml"""
    out = {}
    for p in glob.glob(os.path.join(proj, "**", "*"), recursive=True):
        rel = os.path.relpath(p, proj).replace("\\", "/")
        if rel.split("/")[0] in ("build", "dist", "debug", ".generated_files") or not os.path.isfile(p):
            continue
        if rel.endswith((".c", ".h", ".s", ".S", ".gld")) or rel == "nbproject/configurations.xml":
            with open(p, encoding="latin-1") as fh:
                out[rel] = fh.read().replace("\r\n", "\n")
    return out


def hex_bytes(path):
    """Intel HEX -> {address: byte}"""
    mem, base = {}, 0
    with open(path) as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln.startswith(":"):
                continue
            n, addr, typ = int(ln[1:3], 16), int(ln[3:7], 16), int(ln[7:9], 16)
            data = bytes.fromhex(ln[9:9 + 2 * n])
            if typ == 0:
                for i, v in enumerate(data):
                    mem[base + addr + i] = v
            elif typ == 4:
                base = int.from_bytes(data, "big") << 16
    return mem


def same_but_timestamp(a, b):
    """equal hex files apart from the build date / time strings (diagnostics.c: __DATE__ / __TIME__) and the
    image CRCs that cover them (MDFU header, post build step)"""
    ma, mb = hex_bytes(a), hex_bytes(b)
    diff = sorted(k for k in set(ma) | set(mb) if ma.get(k) != mb.get(k))
    crc = [k for k in diff if 0x806000 <= k < 0x806080]            # header CRCs (boot_image / postBuild)
    rest = [k for k in diff if k not in crc]
    printable = all(32 <= ma.get(k, 0) < 127 and 32 <= mb.get(k, 0) < 127 for k in rest)
    return len(rest) <= 24 and printable and len(crc) <= 8, len(diff)


def build(proj):
    make = sorted(glob.glob("C:/Program Files/Microchip/MPLABX/*/gnuBins/GnuWin32/bin/make.exe"))[-1]
    r = subprocess.run([make, "-f", "nbproject/Makefile-default.mk", "CONF=default", "build", "-j8"], cwd=proj,
                       capture_output=True, text=True, timeout=1200)
    hexes = glob.glob(os.path.join(proj, "dist", "default", "production", "*.production.hex"))
    return r.returncode == 0 and bool(hexes), (r.stdout + r.stderr)[-600:], (hexes[0] if hexes else None)


# ---- board files
b128 = hw.load_board(os.path.join(hw.BOARDS_DIR, "mclv-48v-300w_dspic33ak128mc106.yaml"))
b512 = hw.load_board(os.path.join(hw.BOARDS_DIR, "mclv-48v-300w_dspic33ak512mc510.yaml"))
for b in (b128, b512):
    e, w = hw.check_board(b)
    check(f"{os.path.basename(b.path)}: valid, no errors", not e, "; ".join(e))
check("motorBench schema found (installed motorBench)", hw.motorbench_schema() is not None)
check("board macros", hw.board_macros(b128) == {"MCF_BOARD_I_FULLSCALE": "22.0441f", "MCF_BOARD_V_FULLSCALE": "75.9f",
                                                 "MCF_BOARD_I_SIGN": "-1.0f"}, str(hw.board_macros(b128)))
check("dead time 590 ns = 118 counts", hw.deadtime_counts(b128) == 118)

# ---- every numbered peripheral driver of a device (ADC1_Initialize, OPA3_Initialize, ...) must be called from that
#      device's SYSTEM_Initialize (system.c): the shared code calls nothing else
import re  # noqa: E402
for dev in hw.devices().values():
    base = os.path.join(dev["dir"], "mb_float")
    srcs = {rel: open(os.path.join(base, *rel.split("/")), encoding="latin-1").read()
            for rel in dev["files"]["mb_float"] if rel.endswith(".c")}
    shared = glob.glob(os.path.join(hw.REPO, "mb_float.X", "mcc_generated_files", "*", "src", "*.c"))
    defined = set()
    for rel, txt in srcs.items():
        defined |= set(re.findall(r"^void\s+(\w*\d\w*_Initialize)\s*\(\s*void\s*\)", txt, re.M))
    for p in shared:
        rel = os.path.relpath(p, os.path.join(hw.REPO, "mb_float.X")).replace("\\", "/")
        if rel not in srcs:
            defined |= set(re.findall(r"^void\s+(\w*\d\w*_Initialize)\s*\(\s*void\s*\)", open(p, encoding="latin-1").read(), re.M))
    system = srcs.get("mcc_generated_files/system/src/system.c", "")
    body = system[system.find("SYSTEM_Initialize(void)"):]
    missing = sorted(f for f in defined if f + "()" not in body)
    check(f"{dev['device']}: SYSTEM_Initialize calls every peripheral initialisation", system and not missing, ", ".join(missing))

# ---- custom files: scaling may change, pins may not
import copy  # noqa: E402
tmp = tempfile.mkdtemp(prefix="hwtest_")
c = copy.deepcopy(b512.data)
c["identification"]["id"] = "my-board"
c["characteristics"]["current"]["phase"]["fullscale"] = 44.176
c["characteristics"]["pwm"]["deadTime"]["default"] = 1.0e-6
import yaml  # noqa: E402
p = os.path.join(tmp, "custom.yaml")
with open(p, "w") as fh:
    yaml.safe_dump(c, fh)
bc = hw.load_board(p)
e, w = hw.check_board(bc)
check("custom file with other scaling / dead time accepted", not e and bc.i_fullscale == 44.176 and hw.deadtime_counts(bc) == 200, "; ".join(e))
c["peripherals"]["adc"]["current"]["b"]["channel"] = "AD2AN3"
with open(p, "w") as fh:
    yaml.safe_dump(c, fh)
e, w = hw.check_board(hw.load_board(p))
check("custom file with another ADC channel refused", any("differ from the dsPIC33AK512MC510 DIM" in x for x in e), "; ".join(e))
c2 = copy.deepcopy(b128.data)
c2["characteristics"]["device"] = "dsPIC33CK256MP508"
with open(p, "w") as fh:
    yaml.safe_dump(c2, fh)
e, w = hw.check_board(hw.load_board(p))
check("unsupported device refused", any("not supported" in x for x in e))
with open(p, "w") as fh:
    fh.write("just: [text\n")
try:
    hw.load_board(p)
    check("broken YAML refused", False)
except hw.BoardError as exc:
    check("broken YAML refused", "YAML" in str(exc), str(exc)[:80])

# ---- round trip on copies of the projects
work = os.path.join(tmp, "repo")
for name in ("mb_float.X", "bootloader.X"):
    shutil.copytree(os.path.join(hw.REPO, name), os.path.join(work, name),
                    ignore=shutil.ignore_patterns("build", "dist", "debug", ".generated_files"))
hw.MB_FLOAT, hw.BOOTLOADER = os.path.join(work, "mb_float.X"), os.path.join(work, "bootloader.X")
logs = []
log = logs.append
# start from the dsPIC33AK128MC106 build, whatever the repository projects are built for at the moment
hw.apply_to_firmware(b128, log, makefiles=False)
orig = {n: tree(os.path.join(work, n)) for n in ("mb_float.X", "bootloader.X")}
if BUILD:
    for n in ("mb_float.X", "bootloader.X"):
        hw.regenerate_makefiles(os.path.join(work, n), log)
        good, out, hx = build(os.path.join(work, n))
        check(f"{n} builds (dsPIC33AK128MC106, before)", good, out[-200:] if not good else "")
        if hx:
            shutil.copy(hx, os.path.join(tmp, n + ".128.before.hex"))

for n in ("mb_float.X", "bootloader.X"):                     # stale objects of the other device must not survive
    os.makedirs(os.path.join(work, n, "build", "default", "production"), exist_ok=True)
    open(os.path.join(work, n, "build", "default", "production", "stale.o"), "w").close()
ch = hw.apply_to_firmware(b512, log, makefiles=BUILD)
check("device switch removes the object files (full rebuild)", not any(os.path.exists(os.path.join(work, n, "build"))
      for n in ("mb_float.X", "bootloader.X")))
check("switch to the dsPIC33AK512MC510: files changed", len(ch["mb_float.X"]) >= 25 and len(ch["bootloader.X"]) >= 7,
      f"{len(ch['mb_float.X'])} / {len(ch['bootloader.X'])}")
check("device and linker script in configurations.xml",
      hw.project_device(hw.MB_FLOAT) == "dsPIC33AK512MC510" and hw.project_linker_script(hw.MB_FLOAT) == "p33AK512MC510.gld"
      and hw.project_device(hw.BOOTLOADER) == "dsPIC33AK512MC510" and not os.path.exists(os.path.join(hw.MB_FLOAT, "p33AK128MC106.gld")))
check("firmware_matches", hw.firmware_matches(b512)[0] and not hw.firmware_matches(b128)[0], hw.firmware_matches(b512)[1])
check("apply again: nothing to do", hw.apply_to_firmware(b512, log, makefiles=False) == {"mb_float.X": [], "bootloader.X": []})
if BUILD:
    for n in ("mb_float.X", "bootloader.X"):
        good, out, hx = build(os.path.join(work, n))
        check(f"{n} builds for the dsPIC33AK512MC510", good, out[-300:] if not good else "")

ch = hw.apply_to_firmware(bc if False else b128, log, makefiles=BUILD)
back = {n: tree(os.path.join(work, n)) for n in ("mb_float.X", "bootloader.X")}
for n in ("mb_float.X", "bootloader.X"):
    d = sorted(k for k in set(orig[n]) | set(back[n]) if orig[n].get(k) != back[n].get(k))
    check(f"{n}: back to the dsPIC33AK128MC106 restores every file", not d, ", ".join(d[:6]))
if BUILD:
    for n in ("mb_float.X", "bootloader.X"):
        good, out, hx = build(os.path.join(work, n))
        before = os.path.join(tmp, n + ".128.before.hex")
        same, nd = same_but_timestamp(hx, before) if (hx and os.path.exists(before)) else (False, -1)
        check(f"{n} builds for the dsPIC33AK128MC106 again, same hex as before (but the build time stamp)", good and same,
              out[-200:] if not good else f"{nd} bytes differ")

# scaling of a custom board in the self-commissioning project
bc = hw.load_board(os.path.join(tmp, "custom_ok.yaml")) if False else None
c = copy.deepcopy(b128.data)
c["identification"]["id"] = "mclv-gain-12"
c["characteristics"]["current"]["phase"]["fullscale"] = 44.176
c["characteristics"]["pwm"]["deadTime"]["default"] = 1.0e-6
p2 = os.path.join(tmp, "custom_128.yaml")
with open(p2, "w") as fh:
    yaml.safe_dump(c, fh)
bc = hw.load_board(p2)
ch = hw.apply_board(bc, hw.MB_FLOAT, "mb_float", log, makefiles=False)
import fw_source  # noqa: E402
cfg = fw_source.FirmwareSource(os.path.join(hw.MB_FLOAT, "mcf", "mcf_config.h"))
with open(os.path.join(hw.MB_FLOAT, "mcc_generated_files", "motorBench", "parameters", "hal_params.h")) as fh:
    hp = fh.read()
check("custom scaling written (MCF_I_FULLSCALE, I per count, dead time 200 counts)",
      abs(cfg.value("MCF_I_FULLSCALE") - 44.176) < 1e-6 and abs(cfg.value("MCF_I_PER_COUNT") - 44.176 / 32768) < 1e-12
      and "#define HAL_PARAM_DEADTIME_COUNTS              200" in hp, ", ".join(ch))
check("hardware.json records the board", hw.project_board(hw.MB_FLOAT).get("board_id") == "mclv-gain-12")
print("\n".join("   log: " + x for x in logs[-4:]))
shutil.rmtree(tmp, ignore_errors=True)
print("HARDWARE TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
