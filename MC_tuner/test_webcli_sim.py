"""
test_webcli_sim.py -- the command line of the web GUI (mc_tuner_webcli.py) against the simulator: usage errors, the --yes
guard, every group of actions (connection, current / speed loop, estimator, live modes with edits, identification, turnkey,
HFI, rotor selection / field weakening / modulation, hardware, board editor, export with hand edits and a second motor,
boot loader info, pyX2Cscope read / write / watch / scope / set-up files), --set, --save, the results JSON.  About 2 min.

    python test_webcli_sim.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CLI = os.path.join(HERE, "mc_tuner_webcli.py")
OK = True


def check(cond, text):
    global OK
    print(("ok    " if cond else "FAIL  ") + text)
    OK = OK and bool(cond)


def run(*args, timeout=900):
    p = subprocess.run([sys.executable, CLI, *args], cwd=HERE, capture_output=True, text=True, encoding="utf-8",
                       timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def result(out, action):
    """the result lines '== action: ...' of an action"""
    return [ln for ln in out.splitlines() if ln.startswith(f"== {action}:")]


def ok(out, action, n=1):
    r = result(out, action)
    return len(r) >= n and all(": ok" in x for x in r)


def main():
    tmp = tempfile.mkdtemp(prefix="mc_webcli_test_")
    settings = os.path.join(tmp, "settings.json")
    with open(settings, "w") as fh:
        json.dump({"v": 24.0, "i": 9.01, "n": 4000.0, "pp": 4, "port": "COM249", "modulation": "svm"}, fh)
    base = ["--sim", "--quiet", "--settings", settings]

    rc, out = run("actions")
    check(rc == 0 and "turnkey" in out and "scope:VAR" in out, f"actions: {len(out.splitlines())} lines, no engine needed")
    rc, out = run(*base, "bogus")
    check(rc == 2 and "unknown action" in out, "unknown action: exit 2")
    rc, out = run(*base, "--set", "nope.x=1", "status")
    check(rc == 2 and "no field" in out, "--set of an unknown field: exit 2")
    rc, out = run(*base, "connect", "capture-current")
    check(rc == 1 and "refused" in out and "--yes" in out, "a motor action without --yes is refused (exit 1)")
    rc, out = run(*base, "capture-current")
    check(rc == 1 and "not connected" in out, "an action that needs the connection, without it")

    # ---- tuning
    rc, out = run(*base, "--yes", "--set", "cl.bw=500", "--set", "ident.repeats=1", "connect", "status", "fields:cl.bw",
                  "capture-current:d", "tune-current:d", "read-gains", "write-gains", "revert-gains", "design-current",
                  "live-current:1.5@0.33,700", "read-gains", "capture-speed", "tune-speed", "live-speed:1.5@0.02,0.3",
                  "read-speed-gains", "design-speed", "read-est", "use-rl", "capture-est", "live-est:1.5@flux=9.4",
                  "read-est", "write-est", "revert-est", "derived", "disconnect")
    check(rc == 0, f"tuning run: exit {rc}")
    check(re.search(r"cl\.bw\s+500", out) is not None, "--set cl.bw=500 shown by fields")
    check(ok(out, "capture-current") and "rise" in result(out, "capture-current")[0], "capture-current: step metrics")
    check("Kp_d 0.3300 Ki_d 700.0" in "".join(result(out, "read-gains")), "live-current edit reached the target")
    check("Kp 0.020000 Ki 0.3000" in "".join(result(out, "read-speed-gains")), "live-speed edit reached the target")
    check("flux 9.4000" in "".join(result(out, "read-est")), "live-est edit reached the target")
    check(ok(out, "tune-speed") and ok(out, "revert-est") and ok(out, "derived"), "tune-speed, revert-est, derived")

    # ---- identification, turnkey, HFI, selection
    rc, out = run(*base, "--yes", "--set", "ident.repeats=1", "connect", "measure:rl", "measurement", "apply-measurement",
                  "clear-measurement", "turnkey:current", "hfi-suggest", "hfi-pulses", "hfi-test", "rotor:hfi", "hfi-spinup",
                  "rotor:qei", "fieldweak:on", "modulation:thi", "modulation", "fw-info", "disconnect", timeout=1200)
    check(rc == 0, f"identification / turnkey / HFI run: exit {rc}")
    check("Phase-to-phase resistance" in out, "measurement table printed")
    check(ok(out, "turnkey") and "Current PI d: Kp" in out, "turnkey (current stage) with the before / after table")
    check(ok(out, "hfi-spinup") and "observer locked" in "".join(result(out, "hfi-test")), "HFI test and spin-up")
    check(re.search(r"\* thi\s+3", out) is not None, "modulation list marks the selected scheme")

    # ---- hardware, board editor, export, boot, pyX2Cscope, --save
    rc, out = run(*base, "--yes", "--save", "--out", tmp, "--name", "webcli_t", "--fieldweak", "on", "--modulation",
                  "schoerner", "hw-list", "board-new", "board-set:identification.id=\"webcli-test\"", f"board-save:{tmp}/b.yaml",
                  f"board-load:{tmp}/b.yaml", "board-pins", f"board-yaml:{tmp}/b2.yaml", "export-table",
                  "export-set:MCF_FW_ID_MAX=3.3", "export", f"export-motor:2={tmp}/webcli_t.X/parameters.json",
                  "--motors", "2", "export", "export-reset", "export-motor:2=-", "export-dir", "boot-info", "connect", "vars:piD",
                  "read:mcf.ctl.piD.kp,mcf.meas.vdc", "write:mcf.ctl.piD.kp=0.31", "read-gains", "watch:mcf.meas.vdc@0.5",
                  "--csv", f"{tmp}/scope.csv", "scope:mcf.meas.idq.d,mcf.meas.vdc", f"x2c-setup-save:{tmp}/x.json",
                  f"x2c-setup-load:{tmp}/x.json", f"results:{tmp}/r.json", "disconnect")
    check(rc == 0, f"tools run: exit {rc}")
    check(os.path.exists(os.path.join(tmp, "b.yaml")) and "webcli-test" in open(os.path.join(tmp, "b2.yaml")).read(),
          "board editor: saved, loaded, YAML written")
    cfg = os.path.join(tmp, "webcli_t.X", "mcf", "mcf_config_m1.h")
    txt = open(cfg, encoding="utf-8").read() if os.path.exists(cfg) else ""
    check(re.search(r"MCF_FW_ID_MAX\s+3\.3", txt) and re.search(r"MCF_MODULATION\s+5", txt) and
          re.search(r"MCF_FW_ENABLE\s+1", txt), "export: hand edit, field weakening and the Schoerner scheme in mcf_config_m1.h")
    check(os.path.exists(os.path.join(tmp, "webcli_t.X", "mcf", "mcf_config_m2.h")), "export: motor 2 from a parameter set")
    check("Kp_d 0.3100" in "".join(result(out, "read-gains")), "pyX2Cscope write reached the tuner")
    check(os.path.exists(os.path.join(tmp, "scope.csv")) and ok(out, "scope"), "scope capture -> CSV")
    check(ok(out, "watch") and "t_s,mcf.meas.vdc" in out, "watch: CSV lines")
    res = json.load(open(os.path.join(tmp, "r.json"))) if os.path.exists(os.path.join(tmp, "r.json")) else {}
    check(res.get("export") and res.get("motor", {}).get("pole_pairs") == 4, "results JSON")
    s = json.load(open(settings))
    check(s.get("fw_en") is True and s.get("modulation") == "schoerner" and s.get("xname") == "webcli_t",
          "--save wrote the session's settings (fw_en, modulation, xname)")
    print("PASS" if OK else "FAILED")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
