"""Command line of the GUI (mc_tuner_cli.py) in the simulator: a whole session in one process, refusals and exit codes.
The user's settings file is not touched (the CLI works on a copy, and this test starts from an empty settings file).

    python test_cli_sim.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GUI = os.path.join(HERE, "MC_tuner.py")
tmp = tempfile.mkdtemp(prefix="clitest_")
settings = os.path.join(tmp, "settings.json")
with open(settings, "w") as fh:
    json.dump({}, fh)
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


def run(*args, timeout=1200):
    r = subprocess.run([sys.executable, GUI, "--settings", settings, "--quiet"] + list(args), capture_output=True, text=True,
                       timeout=timeout, cwd=HERE)
    return r.returncode, r.stdout + r.stderr


# 1. usage
rc, out = run("no-such-action")
check("unknown action: exit code 2", rc == 2 and "unknown action" in out)
rc, out = run("actions")
check("actions lists the actions", rc == 0 and "turnkey" in out and "boot-update" in out)
rc, out = run("--set", "no_such_field=1", "status")
check("unknown field: exit code 2", rc == 2 and "no such field" in out)

# 2. safety: motion without --yes is refused (on the board; nothing is connected for that)
rc, out = run("measure")
check("measure without --yes refused, exit code 1", rc == 1 and "confirm with --yes" in out)

# 3. a session in the simulator: connect, measurement, current-loop tuning, gains, X2Cscope read / write, export, build, results
res = os.path.join(tmp, "results.json")
shot = os.path.join(tmp, "export.png")
rc, out = run("--sim", "--out", tmp, "--name", "cli_sim", "--set", "m_repeats=1", "--pole-pairs", "4",
              "connect", "measure:rl,bemf", "tune-current", "read-gains", "read:mcf.sys.state",
              "write:mcf.cmd.speedRefRpmRemote=0", "export-table", "export", "build", f"results:{res}", f"screenshot:{shot}@export",
              "fields:m_rep", timeout=2400)
lines = [l for l in out.splitlines() if l.startswith(("OK", "FAIL"))]
print("\n".join("   " + l[:150] for l in lines))
check("simulator session: every action OK, exit code 0", rc == 0 and lines and all(l.startswith("OK") for l in lines), f"exit {rc}")
check("measurement table printed", "Phase-to-phase resistance" in out)
check("X2Cscope read", "mcf.sys.state = " in out)
check("project generated and built", os.path.exists(os.path.join(tmp, "cli_sim.X", "out", "cli_sim", "cli_sim.hex")))
try:
    data = json.load(open(res))
    check("results JSON: measurement, gains, export macros", data["measurement"].get("r_phase") and "MCF_RS" in data["export"]["macros"]
          and data["current_gains"]["d"]["kp"] > 0)
except (OSError, ValueError, KeyError) as exc:
    check("results JSON", False, str(exc))
check("screenshot", os.path.exists(shot) and os.path.getsize(shot) > 10000)
check("fields lists m_repeats", "m_repeats" in out)
check("settings file unchanged without --save", json.load(open(settings)) == {})

rc, out = run("write:mcf.cmd.runRemote=1")
check("write without --yes refused (on the board)", rc == 1 and "confirm with --yes" in out)

# 4. --keep-going: a failing action does not end the run
rc, out = run("--sim", "--keep-going", "wait:x", "status")
check("--keep-going: the next action runs, exit code 1", rc == 1 and "FAIL wait:x" in out and "OK   status" in out)

# 5. --save writes the settings back
rc, out = run("--sim", "--pole-pairs", "6", "--save", "status")
check("--save writes the settings", rc == 0 and json.load(open(settings)).get("pp") == 6)
print("CLI TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
