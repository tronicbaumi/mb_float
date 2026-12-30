"""
test_server_export_sim.py -- the engine methods of the tab Parameters / firmware export (srv_export.py) over the protocol:
motorBench motor file, the table (sources, values edited by hand, refusals, reset), generate a project into a temporary
folder (values in mcf_config_m1.h, motor_m1.xml, parameters.json), motors 2-4 from a parameter set, overwrite, build with
XC-DSC (when installed) + boot loader compatibility check. Programming (boot loader) is not tested: no hardware here; in the
simulation it is refused.

    python test_server_export_sim.py            (python test_server_export_sim.py --nobuild: without the XC-DSC build)
"""
import json
import math
import os
import shutil
import sys
import tempfile

import fw_export as fx
import fw_source as fs
import motor_xml
import sbom  # noqa: E402
import mplab_project
from test_server_sim import MOTOR, Client

ok = True


def check(cond, text):
    global ok
    print(("ok    " if cond else "FAIL  ") + text)
    ok = ok and bool(cond)


def main():
    tmp = tempfile.mkdtemp(prefix="srvexp_")
    c = Client()
    try:
        info = c.call("export.info")
        check(info["dir"].endswith("generated") and info["max_motors"] == 4 and abs(info["oc_default"] - 22.0) < 1e-9,
              f"export.info: {info['dir']}")

        # ---- motorBench motor file -> measurement + nameplate
        mx = motor_xml.MotorXml(handle="test_motor", pole_pairs=4, rs=0.2312, ld=98e-6, lq=131e-6, ke=9.21e-3 * 4,
                                i_rated_cont=9.01, v_rated=24.0, rated_speed=5000 * 2 * math.pi / 60, j=4.2e-6)
        mpath = os.path.join(tmp, "test_motor.xml")
        motor_xml.save_motor_xml(mpath, mx)
        c.drain()
        r = c.call("motor_xml.load", path=mpath, pole_pairs=7)
        np_ = r["nameplate"]
        check(np_.get("pp") == 4 and abs(np_["i"] - 9.01) < 1e-6 and abs(np_["v"] - 24) < 1e-6 and abs(np_["n"] - 5000) < 1e-3,
              f"motor_xml.load: nameplate {np_}")
        evs = c.drain()                                  # drain(kind) drops the other events: split here
        meas = [e["data"] for e in evs if e["event"] == "measurement"]
        check(meas and abs(meas[-1]["r"] - 0.2312) < 1e-9 and abs(meas[-1]["ld"] - 98e-6) < 1e-12,
              "measurement event from the motor file")
        logs = [e["data"] for e in evs if e["event"] == "log"]
        try:
            c.call("motor_xml.load", path=os.path.join(tmp, "missing.xml"))
            check(False, "a missing motor file is refused")
        except RuntimeError as exc:
            check("missing.xml" in str(exc), "a missing motor file is refused")
        check(any("motorBench motor 'test_motor' loaded" in t for t in logs + [e["data"] for e in c.drain("log")]),
              "motor file logged")

        # ---- the table: values as if identified / tuned (as test_gui_export_sim.py)
        motor = dict(MOTOR, pole_pairs=4, rated_current=9.01, rated_speed_rpm=5000, rated_voltage=24.0)
        ctx = dict(motor=motor,
                   current=dict(kp_d=0.2711, ki_d=612.5, kp_q=0.2535, ki_q=633.7, r=0.2312, ld_uh=98.0, lq_uh=131.0),
                   est=dict(rs=0.2312, l0=114.5e-6, flux=9.21e-3, k_esdq=700.0, k_vel=430.0),
                   export=dict(dir=tmp, name="foc_srv_test", opt="2", oc=22.0, nmot=1, m1name="motor 1"))
        t = c.call("export.rows", ctx=ctx)
        rows = {row["name"]: row for row in t["rows"]}
        check(len(t["rows"]) >= 16 and not t["edited"], f"export.rows: {len(t['rows'])} rows")
        check(rows["Stator resistance Rs (line-neutral)"]["source"] == "measured" and rows["Inductance Ld"]["measured"]
              and rows["Current PI d: Kp"]["source"] == "tuned", "sources: measured / tuned")
        check(rows["BEMF constant, line-to-line peak"]["value"] == f"{9.21e-3 * 4 * 3 ** 0.5 * 2 * math.pi / 60 * 1000:.3f}"
              and rows["BEMF constant, line-to-line peak"]["info"], "BEMF V/krpm (informational)")
        check(rows["Inertia"]["value"] == "4.20" and not rows["Inertia"]["editable"], "inertia from the motor file")
        oc_row = next(rw for rw in t["rows"] if rw["macro"] == "MCF_FAULT_I_PEAK")
        check(not oc_row["editable"] and "Overcurrent trip" in oc_row["tip"], "overcurrent trip not editable in the table")
        check(t["sets"] == {"2": "same as motor 1", "3": "same as motor 1", "4": "same as motor 1"}, "motor slots")
        w = c.call("export.warnings", ctx=ctx)
        check(any("no motor setup" in x for x in w), f"warnings: {len(w)}")
        # defaults when the other tabs send nothing (speed, est missing)
        mac0 = c.call("export.macros", ctx={"motor": motor})
        check(abs(mac0["MCF_KP_W"] - 0.0141) < 1e-12 and abs(mac0["MCF_PLL_KFILT_VEL"] - 456.5) < 1e-9,
              "defaults of the PyQt spin boxes for missing ctx keys")

        # ---- values edited by hand
        def edit(macro, text):
            return c.call("export.set_value", ctx=ctx, macro=macro, text=text)
        for macro, text in (("MCF_KP_ID", "0.3125"), ("MCF_LD", "101,5"), ("MCF_SPEED_MAX_RPM", "4200"), ("MCF_IQ_MAX", "7.5")):
            e = edit(macro, text)
            check(e["error"] == "", f"edit {macro} = {text}")
        mac = c.call("export.macros", ctx=ctx)
        check(abs(mac["MCF_KP_ID"] - 0.3125) < 1e-12 and abs(mac["MCF_LD"] - 101.5e-6) < 1e-15, "edited values in the macros (uH -> H)")
        check(abs(mac["MCF_FAULT_OVERSPEED_RPM"] - 1.3 * 4200) < 1e-9 and abs(mac["MCF_FAULT_I_MAG"] - 9.0) < 1e-9,
              "dependent limits follow")
        rows = {row["macro"]: row for row in e["rows"]}
        check(rows["MCF_KP_ID"]["edited"] and rows["MCF_KP_ID"]["source"].startswith("edited (was 0.2711") and e["edited"],
              "edited row marked")
        e = edit("MCF_KE_MECH", f"{9.0e-3 * 4:.6g}")
        flux_row = next(rw for rw in e["rows"] if rw["name"].startswith("Flux linkage"))
        check(flux_row["value"] == "9.0000" and flux_row["source"] == "from the edited Ke", "flux display follows the edited Ke")
        check("must be above" in edit("MCF_IQ_MAX", "30")["error"], "|idq| fault below the limit: refused")
        check(edit("MCF_KP_IQ", "abc")["error"] == "not a number", "not a number: refused")
        check("cannot be edited" in edit("MCF_FAULT_I_PEAK", "10")["error"], "overcurrent trip: refused")
        e = edit("MCF_KP_ID", "0.2711")
        check(not next(rw for rw in e["rows"] if rw["macro"] == "MCF_KP_ID")["edited"], "typed back: no longer edited")

        # ---- generate
        chk = c.call("export.check", ctx=ctx)
        check(chk["error"] is None and not chk["exists"] and chk["proj"].endswith("foc_srv_test.X"), "export.check")
        bad = c.call("export.check", ctx=dict(ctx, export=dict(ctx["export"], name="1bad")))
        check(bad["error"] and "letters, digits" in bad["error"], "bad project name refused")
        g = c.call("export.generate", ctx=ctx, timeout=300)
        proj = os.path.join(tmp, "foc_srv_test.X")
        check(g["ok"] and os.path.normcase(g["proj"]) == os.path.normcase(proj) and g["status"][0]["text"] == "project written:",
              "export.generate: " + " | ".join(s["text"] for s in g["status"][:2]))
        cfg = fs.FirmwareSource(os.path.join(proj, "mcf", "mcf_config_m1.h"))
        want = {"MCF_RS": 0.2312, "MCF_LD": 101.5e-6, "MCF_LQ": 131e-6, "MCF_L0": 114.5e-6, "MCF_KE_MECH": 9.0e-3 * 4,
                "MCF_KP_ID": 0.2711, "MCF_KI_ID": 612.5, "MCF_PLL_KFILT_ESDQ": 700.0, "MCF_PLL_KFILT_VEL": 430.0,
                "MCF_POLE_PAIRS": 4.0, "MCF_SPEED_MAX_RPM": 4200.0, "MCF_FAULT_OVERSPEED_RPM": 5460.0, "MCF_IQ_MAX": 7.5,
                "MCF_FAULT_I_MAG": 9.0, "MCF_FAULT_I_PEAK": 22.0}
        bad_vals = [k for k, v in want.items() if cfg.value(k) is None or abs(cfg.value(k) - v) > 1e-5 * max(abs(v), 1e-9) + 1e-12]
        check(not bad_vals, "values in mcf_config_m1.h" + (f": MISMATCH {bad_vals}" if bad_vals else ""))
        pi = c.call("export.project_info", ctx=ctx)
        check(pi["is_project"] and pi["motor_xml"] and pi["parameters"] and pi["readme"] and pi["config_m1"],
              "project files: .vscode project, motor_m1.xml, parameters.json, README.md")
        check(sbom.check(proj) == [], "sbom.cdx.json matches the exported project, motor_m1.xml included")
        m1 = motor_xml.load_motor_xml(os.path.join(proj, "motor_m1.xml"))
        check(m1.handle == "motor 1" and abs(m1.ld - 101.5e-6) < 1e-12 and abs(m1.j - 4.2e-6) < 1e-12,
              "motor_m1.xml: values as written into the firmware")
        try:
            c.call("export.generate", ctx=ctx, timeout=300)
            check(False, "existing project without overwrite is refused")
        except RuntimeError as exc:
            check("exists" in str(exc), "existing project without overwrite is refused")
        check(c.call("export.check", ctx=ctx)["exists"], "export.check: the folder exists now")
        g = c.call("export.generate", ctx=ctx, overwrite=True, timeout=300)
        check(g["ok"], "overwrite")
        check(os.path.normcase(c.call("export.open", ctx=ctx)) == os.path.normcase(proj), "export.open: the project folder")

        # ---- motors 2 + 3: a parameter set and a copy of motor 1
        set_path = os.path.join(tmp, "set_m2.json")
        m2 = dict(mac, MCF_POLE_PAIRS=7.0, MCF_RS=0.0615, MCF_KE_MECH=0.000876 * 7)
        fx.save_parameter_set(set_path, "drone 3110", m2, [])
        s = c.call("export.load_set", k=2, path=set_path)
        check("drone 3110" in s["sets"]["2"] and s["sets"]["3"] == "same as motor 1", "motor 2: parameter set loaded")
        try:
            c.call("export.load_set", k=3, path=mpath)
            check(False, "a motor file is no parameter set")
        except RuntimeError:
            check(True, "a motor file is no parameter set")
        ctx3 = dict(ctx, export=dict(ctx["export"], name="foc_srv_multi", nmot=3))
        g = c.call("export.generate", ctx=ctx3, timeout=300)
        pm = os.path.join(tmp, "foc_srv_multi.X")
        pj = json.load(open(os.path.join(pm, "parameters.json")))
        check([mo["name"] for mo in pj["motors"]] == ["motor 1", "drone 3110", "motor 3 (copy of motor 1)"]
              and abs(fs.FirmwareSource(os.path.join(pm, "mcf", "mcf_config_m2.h")).value("MCF_POLE_PAIRS") - 7) < 1e-9,
              "3 motors: names and values")
        check(c.call("export.clear_set", k=2)["sets"]["2"] == "same as motor 1", "motor 2 cleared")

        # ---- with the test harness: mb_float's firmware with the values, one motor
        ctxh = dict(ctx, export=dict(ctx["export"], name="foc_srv_harness", harness=True))
        g = c.call("export.generate", ctx=ctxh, timeout=300)
        ph = os.path.join(tmp, "foc_srv_harness.X")
        check(g["ok"] and os.path.exists(os.path.join(ph, "mcf", "mcf_test.c"))
              and abs(fs.FirmwareSource(os.path.join(ph, "mcf", "mcf_config.h")).value("MCF_RS") - 0.2312) < 1e-6,
              "test harness: firmware of mb_float.X with the values")
        bad = c.call("export.check", ctx=dict(ctxh, export=dict(ctxh["export"], nmot=2)))
        check(bad["error"] and "one motor" in bad["error"], "test harness with 2 motors refused")

        t = c.call("export.reset_edits", ctx=ctx)
        check(not t["edited"] and not any(rw["edited"] for rw in t["rows"]), "reset edited values")

        # ---- programming: not in the simulation
        try:
            c.call("export.build_program", ctx=ctx, port="COM99", sim=True)
            check(False, "programming refused in the simulation")
        except RuntimeError as exc:
            check("not available in the simulation" in str(exc), "programming refused in the simulation")
        c.call("connect", sim=True, motor=MOTOR)
        try:
            c.call("export.build_program", ctx=ctx, port="COM99")
            check(False, "programming refused while connected to the simulator")
        except RuntimeError as exc:
            check("not available in the simulation" in str(exc), "programming refused while connected to the simulator")
        c.call("disconnect")

        # ---- build with XC-DSC
        if "--nobuild" in sys.argv:
            print("build skipped (--nobuild)")
        elif not mplab_project.find_compiler():
            print("XC-DSC not found: build skipped")
        else:
            b = c.call("export.build", ctx=ctx, timeout=900)
            check(b["ok"] and b["compatible"] and b["hex"], "export.build: " + " | ".join(s["text"] for s in b["status"]))
        try:
            c.call("export.build", ctx=dict(ctx, export=dict(ctx["export"], name="never_made")))
            check(False, "build of a project not generated is refused")
        except RuntimeError as exc:
            check("has not been generated yet" in str(exc), "build of a project not generated is refused")
    finally:
        try:
            c.call("shutdown")
            c.p.wait(10)
        except Exception:                                              # noqa: BLE001
            c.p.kill()
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
