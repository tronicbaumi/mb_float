"""
test_server_harness_sim.py -- the engine builds the tuner harness mb_float.X when it is needed and not built
(harness.ensure, turnkey.check).  Builds mb_float.X with XC-DSC (output in mb_float.X/out, a minute or two the first
time); no board access: the turnkey check runs against a COM port that does not exist.

    python test_server_harness_sim.py
"""
import os
import sys

from test_server_sim import Client

NO_PORT = "COM249"              # no such port: the firmware check finds no application


def main():
    c = Client()
    ok = True

    def check(cond, text):
        nonlocal ok
        print(("ok    " if cond else "FAIL  ") + text)
        ok = ok and cond

    info = c.call("app.info")
    elf = info["default_elf"]
    had = os.path.exists(elf)
    print(f"harness ELF {'exists' if had else 'missing'} before the test: {elf}")
    builds = []
    r = c.call("harness.ensure", timeout=1200)
    builds = [e["data"] for e in c.drain("harness_build")]
    check(os.path.exists(r["image"]) and os.path.exists(elf), f"harness.ensure -> {r['image']}")
    check(r["built"] == (not had), f"built = {r['built']} (the harness was {'there' if had else 'missing'})")
    check(builds == ([] if had else [True, False]), f"harness_build events {builds}")
    r2 = c.call("harness.ensure")
    check(r2 == {"image": r["image"], "built": False}, "second call: nothing to build")
    c.drain()
    try:                                       # the port does not exist: the check fails after the harness step
        chk = c.call("turnkey.check", port=NO_PORT, timeout=120)
        check(chk["action"] in ("load", "error"), f"turnkey.check: {chk}")
    except RuntimeError as exc:
        check(NO_PORT in str(exc), f"turnkey.check on a missing port: {str(exc)[:80]}")
    logs = [e["data"] for e in c.drain("log")]
    check(not any("building it now" in t for t in logs), "turnkey.check: the harness is there, no second build")
    c.call("shutdown")
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
