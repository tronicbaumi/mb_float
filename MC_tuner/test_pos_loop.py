"""Position control of the generated firmware (MCF_POS_ENABLE, mcf.motor[k].pos.*): the firmware's own C code in simulation.

fw_template/mcf_motor.c of an exported project is compiled unchanged with a host gcc and runs against a motor / encoder / load
model (test_pos_loop_plant.c).  Checked: a start holds the position, steps reach the angle command pos.refDeg without overshoot,
the PID parts, load, set zero, restart after the shaft was turned, button operation, speed <-> position, and the faults (blocked
rotor, dead encoder).  Host compiler: MCF_HOST_GCC, gcc on the PATH, or the one of a Typhoon HIL installation; none: skipped.

    python test_pos_loop.py
"""
import glob
import io
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

import fw_export as fe

HERE = os.path.dirname(os.path.abspath(__file__))
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


def host_gcc():
    cand = [os.environ.get("MCF_HOST_GCC"), shutil.which("gcc")]
    cand += sorted(glob.glob(r"C:\Program Files\Typhoon*\compilers\windows\vhil\gcc\bin\gcc.exe"), reverse=True)
    return next((c for c in cand if c and os.path.isfile(c)), None)


# 24 V / 8 A servo-size motor (4 pole pairs), 2500-line encoder, current and speed PI as the MC tuner tunes them
MACROS = {"MCF_POLE_PAIRS": 4.0, "MCF_I_RATED": 8.0, "MCF_RS": 0.2085, "MCF_LD": 125e-6, "MCF_LQ": 182e-6, "MCF_L0": 153.6e-6,
          "MCF_KE_MECH": 0.03798, "MCF_KP_ID": 0.8286, "MCF_KI_ID": 1310.0, "MCF_KP_IQ": 0.6747, "MCF_KI_IQ": 804.6,
          "MCF_KP_W": 0.0184, "MCF_KI_W": 0.2088, "MCF_SPEED_MIN_RPM": 156.0, "MCF_SPEED_ACCEL_MECH": 1843.0,
          "MCF_SPEED_DECEL_MECH": 1843.0, "MCF_SPEED_MAX_RPM": 3000.0, "MCF_FAULT_OVERSPEED_RPM": 3900.0, "MCF_IQ_MAX": 8.0,
          "MCF_FAULT_I_MAG": 9.6, "MCF_FAULT_I_PEAK": 21.2, "MCF_QEI_ENABLE": 1.0, "MCF_QEI_CPR": 10000.0, "MCF_QEI_DIR": -1.0,
          "MCF_QEI_SWAP_AB": 0.0, "MCF_QEI_OFFSET": 0.0, "MCF_QEI_SPEED_CYCLES": 100.0, "MCF_QEI_SPEED_FILT": 0.4,
          "MCF_QEI_ALIGN_I": 3.0, "MCF_QEI_ALIGN_TIME": 0.3,
          "MCF_POS_ENABLE": 1.0, "MCF_POS_KP": 10.0, "MCF_POS_KI": 0.0, "MCF_POS_KD": 0.0, "MCF_POS_SPEED_MAX": 500.0}
RUNNING, FAULT = 3, 5
START = ("0.5:remote:1", "0.6:run:1")                 # alignment about 0.6 s, then the position loop
T0 = 1.8

# ---- settings refused by the export
for name, bad, what in (("position control without the encoder", {"MCF_QEI_ENABLE": 0.0}, "needs the encoder"),
                        ("Kp out of range", {"MCF_POS_KP": 0.0}, "0.1 ... 200"), ("negative Ki", {"MCF_POS_KI": -1.0}, "Ki"),
                        ("no speed limit", {"MCF_POS_SPEED_MAX": 0.0}, "at least 1 rpm")):
    try:
        fe.check_updates({**MACROS, **bad})
        check(f"refused: {name}", False)
    except ValueError as exc:
        check(f"refused: {name}", what in str(exc), str(exc)[:90])
check("warning: speed limit above the maximum speed", any("speed limit" in w for w in fe.check_updates({**MACROS, "MCF_POS_SPEED_MAX": 4000.0})))

gcc = host_gcc()
if not gcc:
    print("no host gcc found (MCF_HOST_GCC): simulation skipped")
    print("POSITION LOOP TEST:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)

tmp = tempfile.mkdtemp(prefix="pos_")
env = dict(os.environ, PATH=os.path.dirname(gcc) + os.pathsep + os.environ.get("PATH", ""))
exe = os.path.join(tmp, "plant.exe")
mcf = os.path.join(fe.export_project(tmp, "pos_test", MACROS, oc_peak_a=21.2, log=lambda m: None).project_dir, "mcf")
p = subprocess.run([gcc, "-O2", "-Wall", "-Wextra", "-I", mcf, "-o", exe, os.path.join(HERE, "test_pos_loop_plant.c"),
                    os.path.join(mcf, "mcf_motor.c"), os.path.join(mcf, "mcf_cfg_m1.c"), "-lm"], capture_output=True, text=True, env=env)
check("the firmware code compiles on the host without warnings", p.returncode == 0 and not p.stderr.strip(), p.stderr[:500])


def sim(t_end, *events):
    r = subprocess.run([exe, str(t_end), *events], capture_output=True, text=True, env=env, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return np.genfromtxt(io.StringIO(r.stdout), delimiter=",", names=True)


def at(d, t):
    return d[min(np.searchsorted(d["t"], t), len(d) - 1)]


def step(deg, *events, t=1.5):
    """(record, position error at the end, overshoot, time to stay within 0.5 deg) of a step of the angle command"""
    d = sim(T0 + t, *START, f"{T0}:ref:{deg}", *events)
    s = d[d["t"] >= T0]
    e = s["act"] - deg
    over = max(0.0, float(np.max(e * np.sign(deg))))
    out = np.nonzero(np.abs(e) > 0.5)[0]
    return d, float(e[-1]), over, float(s["t"][out[-1]] - T0) if len(out) else 0.0


if p.returncode == 0:
    COUNT = 360.0 / 10000.0
    d, err, over, ts = step(90.0)
    a = at(d, T0 - 0.01)
    check("start: alignment, then the loop is active and holds the position", a["state"] == RUNNING and a["active"] == 1 and a["inpos"] == 1
          and np.max(np.abs(d["act"][(d["t"] > 1.35) & (d["t"] < T0)])) < 2 * COUNT)
    check("step +90 deg", abs(err) <= 4 * COUNT and over < 0.5 and ts < 1.0 and d["faults"].max() == 0,
          f"error {err:.3f} deg, overshoot {over:.2f} deg, {ts:.2f} s to 0.5 deg")
    z = at(d, T0 - 0.01)
    check("the shaft moved by the commanded angle, positive = forward", abs(d["shaft"][-1] - z["shaft"] - 90.0) < 5 * COUNT,
          f"shaft {d['shaft'][-1] - z['shaft']:.2f} deg")
    d, err, over, ts = step(-360.0)
    check("step -360 deg", abs(err) <= 4 * COUNT and over < 0.5 and d["faults"].max() == 0, f"error {err:.3f}, overshoot {over:.2f}")
    d, err, over, ts = step(7200.0, t=4.5)
    check("20 turns at the speed limit", abs(err) <= 4 * COUNT and over < 0.5 and 450 < np.median(np.abs(d["rpm"][(d["t"] > 2.6) & (d["t"] < 3.6)])) < 550,
          f"error {err:.3f}, overshoot {over:.2f}")
    d, err, over, ts = step(3600.0, "1.7:kp:20", "1.7:vmax:3000", t=2.5)
    check("fast move with a high gain: the approach follows the deceleration ramp", over < 0.5 and abs(err) < 0.5 and d["rpm"].max() > 2500,
          f"{d['rpm'].max():.0f} rpm, overshoot {over:.2f}")
    d, err, over, ts = step(90.0, "1.7:ki:25")
    check("integral part works and does not drive past the target", d["iterm"].max() > 5 and over < 2.0 and abs(err) < 0.5,
          f"I part up to {d['iterm'].max():.0f} rpm, overshoot {over:.2f}")
    d, err, *_ = step(90.0, "1.7:kd:0.5", t=3.0)
    w = d["t"] >= T0
    d0 = step(90.0, t=3.0)[0]
    check("derivative part: lower speed peak, target reached", np.max(d["rpm"][w]) < 0.95 * np.max(d0["rpm"][w]) and abs(err) < 0.5,
          f"{np.max(d0['rpm'][w]):.0f} -> {np.max(d['rpm'][w]):.0f} rpm, error {err:.3f}")
    d, err, over, ts = step(90.0, "2.8:load:0.15", t=3.5)
    check("load torque: back at the target", abs(err) < 0.5 and d["faults"].max() == 0, f"error {err:.3f} deg at iq {d['iq'][-1]:.1f} A")
    d, err, over, ts = step(90.0, "2.8:load:0.35", t=5.0)
    check("holding more than half the current limit is no fault", d["faults"].max() == 0 and d["iq"][-1] > 4.0 and abs(err) < 0.5,
          f"iq {d['iq'][-1]:.1f} A")
    d, *_ = step(90.0, "2.8:load:0.35", "6.5:ref:120", t=8.0)
    check("a new command after holding that load for seconds is no fault", d["faults"].max() == 0 and abs(d["act"][-1] - 120.0) < 0.5,
          f"error {d['act'][-1] - 120.0:.3f} deg")
    d, err, *_ = step(7200.0, "3.95:vdc:30", "4.6:vdc:24", t=5.0)
    check("bus voltage high while braking: no fault, the target is reached", d["faults"].max() == 0 and abs(err) < 0.5, f"error {err:.3f}")

    d = sim(3.4, *START, f"{T0}:ref:90", "2.6:zero:1", "2.8:ref:-45")
    check("setZero: position 0 without a movement, then relative to it", abs(at(d, 2.65)["act"]) < 1.0
          and abs(at(d, 2.65)["shaft"] - at(d, 2.55)["shaft"]) < 1.0 and abs(d["act"][-1] + 45.0) < 1.0)
    d = sim(4.9, *START, f"{T0}:ref:90", "2.8:run:0", "3.5:turn:40", "3.8:run:1", "4.0:ref:0")
    w = (d["t"] > 3.6) & (d["t"] < 4.0)
    check("stopped, shaft turned by hand, restarted: holds the new position, no jump", np.ptp(d["shaft"][w]) < 0.2 and at(d, 3.95)["active"] == 1
          and abs(at(d, 3.95)["ref"] - 130.0) < 1.0 and abs(d["act"][-1]) < 1.0, f"held {at(d, 3.95)['act']:.1f} deg")
    d = sim(3.0, "0.6:button:1", f"{T0}:ref:90")
    check("button 1 (potentiometer in the middle) starts the position control", d["state"][-1] == RUNNING and abs(d["act"][-1] - 90.0) < 1.0)
    d = sim(4.2, *START, "0.5:rpm:300", "2.0:enable:0", "3.0:enable:1")
    check("speed control and back while running", abs(at(d, 2.95)["rpm"] - 300) < 15 and at(d, 2.95)["active"] == 0 and d["active"][-1] == 1
          and abs(d["rpm"][-1]) < 5 and d["faults"].max() == 0)
    d = sim(3.0, *START, f"{T0}:ref:90", "2.6:ref:nan")
    check("an angle command that is not a number is ignored", abs(d["ref"][-1] - 90.0) < 1e-3 and d["state"][-1] == RUNNING)
    for name, ev in (("blocked rotor", "1.75:block:1"), ("encoder without counts", "1.75:encdead:1")):
        d = sim(4.5, *START, f"{T0}:ref:90", ev)
        t_f = d["t"][np.nonzero(d["faults"])[0][0]] - T0 if d["faults"].any() else float("nan")
        check(f"fault: {name}", d["state"][-1] == FAULT and int(d["faults"].max()) & 0x0220 and 0.4 < t_f < 2.5, f"after {t_f:.2f} s")
shutil.rmtree(tmp, ignore_errors=True)
print("POSITION LOOP TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
