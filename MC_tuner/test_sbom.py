"""SBOM of generated projects (sbom.py): every file in exactly one component, hashes, no keys, --check.  No board.

    python test_sbom.py [OUT_DIR]      # OUT_DIR: keep the exported projects there
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fw_export  # noqa: E402
import sbom  # noqa: E402

ok = True


def check(cond, text):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + text)


tmp = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
VARIANTS = {"single": {}, "two": dict(more_motors=[dict(name="m2", macros={}, rows=[])]), "harness": dict(harness=True),
            "music": dict(music_cfg={"amp": 1.0, "song": 1, "gap": 2.0})}
for name, kw in VARIANTS.items():
    shutil.rmtree(os.path.join(tmp, name + ".X"), ignore_errors=True)
    proj = fw_export.export_project(tmp, name, {}, log=lambda *_: None, **kw).project_dir
    path = os.path.join(proj, sbom.FILE_NAME)
    check(os.path.isfile(path), f"{name}: the export writes {sbom.FILE_NAME}")
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    listed = [f["name"] for c in doc["components"] for f in c.get("components", [])]
    check(sorted(listed) == sbom.project_files(proj) and len(set(listed)) == len(listed),
          f"{name}: {len(listed)} files, each in exactly one component")
    check(not sbom.unclassified(doc), f"{name}: nothing unclassified {sbom.unclassified(doc)[:5]}")
    check(not any(p.startswith(("out/", "_secure/")) or "/_secure/" in p or "secure_app_keys" in p for p in listed),
          f"{name}: no build output, no key folder")
    check(sbom.check(proj) == [], f"{name}: the project matches its SBOM")
    comps = {c["bom-ref"]: c for c in doc["components"]}
    check({"application", "mcc-adc", "mc-library", "x2cscope", "mdfu", "monocypher", "dfp", "xc-dsc-runtime"} <= set(comps),
          f"{name}: the expected components")
    m = comps.get("monocypher", {})
    check(m.get("version") == "4.0.2" and m.get("licenses") == [{"expression": "BSD-2-Clause OR CC0-1.0"}],
          f"{name}: Monocypher unmodified, with its own license ({m.get('version')})")
    with open(os.path.join(proj, "secure", "monocypher.c"), "rb") as fh:
        check(b"SOFTWARE LICENSE AGREEMENT" not in fh.read(), f"{name}: no Microchip disclaimer on Monocypher")
    built = {f["name"]: {p["name"]: p["value"] for p in f.get("properties", [])}.get("mc:configurations", "")
             for c in doc["components"] for f in c.get("components", [])}
    check(built.get("secure/monocypher.c") == "secure" and built.get("main.c") == "default,secure",
          f"{name}: configurations of the files")
    check(all(c.get("licenses") for k, c in comps.items() if k.startswith("mcc-") or k in ("application", "mdfu", "motorbench")),
          f"{name}: licenses of the source components")
    check(sbom.build(proj)["serialNumber"] == sbom.build(proj)["serialNumber"], f"{name}: the same content, the same serial")

# a change after the export is reported, and regenerating records it
with open(os.path.join(proj, "secure", "monocypher.c"), "ab") as fh:
    fh.write(b"\n/* edited */\n")
with open(os.path.join(proj, "extra.bin"), "wb") as fh:
    fh.write(b"x")
os.remove(os.path.join(proj, "main.c"))
diff = sbom.check(proj)
check(diff == ["added: extra.bin", "removed: main.c", "changed: secure/monocypher.c"], f"--check reports the changes {diff}")
doc = sbom.build(proj)
m = next(c for c in doc["components"] if c["bom-ref"] == "monocypher")
check(m["version"] == "unknown" and "purl" not in m, "a modified Monocypher is not called 4.0.2")
check(sbom.unclassified(doc) == ["extra.bin"], "an unknown file is reported as unclassified")

print("OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
