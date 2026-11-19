"""Hardware check of the tuner core on the MCLV-48V-300W board (same code path as the GUI).

    python hw_check.py guard            # harness guard key test (no motion)
    python hw_check.py capture d|q      # one triggered step capture with the gains in the firmware
    python hw_check.py autotune d|q|dq  # full automated tuning
    python hw_check.py ident rl,bemf,inertia,friction port=COM22 i=8 n=6000 pp=7 v=13.8
                                        # motor identification of any motor (pole pairs, rated current / speed given)
    python hw_check.py sweep 1500,3000,4500,5500 port=COM22 i=8 n=6000 pp=7
                                        # closed-loop sensorless run held at each speed (values in the target RAM):
                                        # speed estimate, PLL angle error, current tracking, voltage margin
Optional key=value arguments: port (default COM3), v, i, n, pp, kv (motor data).  Plots/CSV go to ./hw_out/.
"""
import csv
import os
import sys
import time

import numpy as np

from pi_tuner_core import (FW, GUARD_KEY, EstTuner, MotorIdTuner, HardwareBackend, MotorParams, SafetyLimits, SpeedTuner, SpeedTuneParams, State, TuneParams, Tuner)

HERE = os.path.dirname(os.path.abspath(__file__))
ELF = os.path.normpath(os.path.join(HERE, "..", "mb_float.X", "dist", "default", "production",
                                    "mb_float.X.production.elf"))
OUT = os.path.join(HERE, "hw_out")
os.makedirs(OUT, exist_ok=True)


def save(res, tag):
    cap = res.capture
    path = os.path.join(OUT, f"{tag}.csv")
    names = list(cap.data)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_s"] + names)
        for k in range(len(cap.t)):
            w.writerow([cap.t[k]] + [cap.data[n][k] for n in names])
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        d = res.axis == "d"
        fig, ax = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
        ax[0].plot(cap.t * 1e3, cap.data[FW.ICMD_D if d else FW.ICMD_Q], label="setpoint")
        ax[0].plot(cap.t * 1e3, cap.data[FW.I_D if d else FW.I_Q], label="measured")
        ax[0].set_ylabel("A")
        ax[0].legend()
        ax[0].grid(alpha=.3)
        ax[1].plot(cap.t * 1e3, cap.data[FW.V_D if d else FW.V_Q], color="g")
        ax[1].set_ylabel("V")
        ax[1].set_xlabel("ms")
        ax[1].grid(alpha=.3)
        m, i = res.metrics, res.ident
        ax[0].set_title(f"I{res.axis} Kp={res.kp:.4f} Ki={res.ki:.1f} | rise {m.rise_time_s * 1e3:.2f} ms "
                        f"os {m.overshoot_pct:.1f}% | R={i.r:.3f} L={i.l * 1e6:.0f}uH")
        fig.tight_layout()
        fig.savefig(os.path.join(OUT, f"{tag}.png"), dpi=90)
        plt.close(fig)
    except Exception as exc:                          # noqa: BLE001
        print("plot failed:", exc)


def report(res):
    m, i = res.metrics, res.ident
    print(f"  I{res.axis}: Kp={res.kp:.4f} Ki={res.ki:.1f}")
    print(f"  step={m.step_a:.2f} A edges={m.n_edges} delay={m.delay_s * 1e6:.0f}us rise={m.rise_time_s * 1e3:.3f} ms "
          f"overshoot={m.overshoot_pct:.1f}% settle={m.settling_time_s * 1e3:.2f} ms err={m.steady_error_pct:.1f}%  [{m.message}]")
    print(f"  ident: ok={i.ok} R={i.r:.4f} ohm L={i.l * 1e6:.1f} uH dead={i.dead_v} lam={i.lam}  [{i.message}]")


def main():
    kw = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
    sys.argv[1:] = [a for a in sys.argv[1:] if "=" not in a]
    mode = sys.argv[1] if len(sys.argv) > 1 else "guard"
    d = MotorParams()
    motor = MotorParams(float(kw.get("v", d.rated_voltage)), float(kw.get("i", d.rated_current)),
                        float(kw.get("n", d.rated_speed_rpm)), int(kw.get("pp", d.pole_pairs)), float(kw.get("kv", 0.0)))
    be = HardwareBackend(kw.get("port", "COM3"), ELF)
    be.connect()
    t = MotorIdTuner(be, motor, log=lambda s: print("   ", s))
    try:
        print("firmware check: opMode", be.read(FW.OP_MODE), "avg", be.read("mcf.test.avg.sampleCount"),
              "state", State.name(int(be.read(FW.STATE))), "Vdc %.2f" % be.read(FW.VDC))
        print("gains:", t.read_gains())
        if mode == "guard":
            be.write(FW.GUARD, 0)
            be.write(FW.OVERRIDES, 2)
            time.sleep(0.2)
            ov = be.read(FW.OVERRIDES)
            print("guard invalid: overrides written 2 -> read back", ov, "(expect 0)")
            be.write(FW.GUARD, GUARD_KEY)
            be.write(FW.OVERRIDES, 2)
            time.sleep(0.2)
            ov2 = be.read(FW.OVERRIDES)
            print("guard valid:   overrides written 2 -> read back", ov2, "(expect 2)")
            be.write(FW.OVERRIDES, 0)
            be.write(FW.GUARD, 0)
            time.sleep(0.2)
            print("guard cleared: overrides", be.read(FW.OVERRIDES), " state", State.name(int(be.read(FW.STATE))))
        elif mode == "capture":
            ax = sys.argv[2]
            res = t.capture_step(ax, TuneParams())
            report(res)
            save(res, f"capture_{ax}_{int(time.time())}")
        elif mode == "ident":
            steps = tuple(sys.argv[2].split(",")) if len(sys.argv) > 2 else ("rl", "bemf", "friction", "inertia")
            m = t.measure_all(TuneParams(), SpeedTuneParams(), repeats=3, steps=steps)
            if m.config:
                print("  firmware setup written for the measured motor:", {k: round(v, 4) for k, v in m.config.items()})
            print()
            for row in m.rows(): print(f"  {row[0]:<52} {row[1]:>10} {row[2]:<16} {row[3]}")
            if m.friction:
                print("  friction points (rpm, iq A, std):", [(round(a), round(b, 3), round(c, 4)) for a, b, c in m.friction.points])
        elif mode == "est":
            sub = sys.argv[2]
            print("run-time estimator parameters in firmware:", t.has_est_params())
            if sub == "capture":
                res = t.capture_estimator(SpeedTuneParams())
            elif sub == "flux":
                res = t.calibrate_flux(SpeedTuneParams(), apply=(len(sys.argv) > 3 and sys.argv[3] == "apply"))
            else:
                res = t.tune_pll(SpeedTuneParams(), apply=(len(sys.argv) > 3 and sys.argv[3] == "apply"))
            d = res.diag
            t._log_diag("result", d, res.params["flux"] if res.params else float("nan"))
            if res.table: print("table:", res.table)
            try:
                import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
                cap = res.capture
                fig, ax = plt.subplots(3, 1, figsize=(9, 8), sharex=True)
                ax[0].plot(cap.t*1e3, cap.data[FW.ES_A], label="e_alpha"); ax[0].plot(cap.t*1e3, cap.data[FW.ES_B], label="e_beta"); ax[0].legend(); ax[0].set_ylabel("V")
                ang = np.degrees(np.arcsin(np.clip(-cap.data[FW.ESF_D]/max(d.emf_amp,1e-6), -1, 1)))
                ax[1].plot(cap.t*1e3, ang, color="m"); ax[1].set_ylabel("PLL angle error deg")
                ax[2].plot(cap.t*1e3, cap.data[FW.OMEGA]*60/(2*np.pi*4), color="g", label="estimated"); ax[2].axhline(abs(d.omega_true)*60/(2*np.pi*4), color="k", ls="--", label="true (EMF rotation)"); ax[2].legend(); ax[2].set_ylabel("rpm"); ax[2].set_xlabel("ms")
                for a in ax: a.grid(alpha=.3)
                fig.tight_layout(); fig.savefig(os.path.join(OUT, f"est_{sub}_{int(time.time())}.png"), dpi=90)
            except Exception as exc:
                print("plot failed:", exc)
        elif mode == "sweep":
            # closed-loop sensorless running with the values in the target RAM, held at each speed:
            # estimator quality (angle error, speed noise) and current-loop tracking at each speed
            rpms = [float(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else [1500, 3000, 4500, 5500]
            hi = t.rpm_test_max()
            if max(rpms) > hi:
                print(f"  speeds above the test limit {hi:.0f} rpm (75 % back-EMF / rated speed) clipped")
            rpms = [min(r, hi) for r in rpms]
            print("  current gains", {k: round(v, 4) for k, v in t.read_gains().items()},
                  "| speed gains", {k: round(v, 5) for k, v in t.read_speed_gains().items()},
                  "| est", {k: round(v, 6) for k, v in t.read_est_params().items()})
            prm = t._est_params(SpeedTuneParams(base_rpm=rpms[0]))
            rows = []
            try:
                t._enter_speed_test(prm)
                for rpm in rpms:
                    be.write(FW.SPEED, rpm)
                    t._sleep(2.0 + abs(rpm - prm["base_rpm"]) / 2000.0)
                    t._watch()
                    prm["base_rpm"] = rpm
                    d = t._capture_diag(prm).diag
                    cap = be.capture([FW.IREF_D, FW.I_D, FW.IREF_Q, FW.I_Q, FW.V_Q], None, 0.0, True, 2, 0, 6.0,
                                     poll_cb=t._watch)
                    eq = cap.data[FW.I_Q] - cap.data[FW.IREF_Q]
                    ed = cap.data[FW.I_D] - cap.data[FW.IREF_D]
                    vdc = float(be.read(FW.VDC))
                    row = (rpm, d.omega_true / (2 * np.pi / 60 * motor.pole_pairs), d.speed_err_pct, d.angle_mean_deg,
                           d.angle_rms_deg, d.noise_rpm, float(np.mean(cap.data[FW.IREF_Q])), float(np.std(eq)),
                           float(np.std(ed)), float(np.max(np.abs(cap.data[FW.V_Q]))) / (vdc / np.sqrt(3)))
                    rows.append(row)
                    print("  %5.0f rpm: true %6.0f rpm (est err %+.2f %%), angle %+.2f / %.2f deg, noise %.1f rpm, "
                          "iq ref %.2f A, iq err rms %.3f A, id err rms %.3f A, |vq| %.0f %% of Vdc/sqrt3" % (
                              row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9] * 100))
            finally:
                t._leave_test()
            with open(os.path.join(OUT, f"sweep_{int(time.time())}.csv"), "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["rpm_cmd", "rpm_true", "est_err_pct", "angle_mean_deg", "angle_rms_deg", "noise_rpm",
                            "iq_ref_a", "iq_err_rms_a", "id_err_rms_a", "vq_frac"])
                w.writerows(rows)
        elif mode == "speed":
            sub = sys.argv[2]
            if sub == "capture":
                res = t.capture_speed(SpeedTuneParams())
            else:
                res = t.autotune_speed(SpeedTuneParams(bandwidth_hz=float(sys.argv[3]) if len(sys.argv) > 3 else 15.0))
            m, i = res.metrics, res.ident
            print(f"  speed: Kp={res.kp:.5f} Ki={res.ki:.4f} dt={res.capture.dt*1e3:.1f} ms")
            print(f"  rise={m.rise_time_s*1e3:.1f} ms overshoot={m.overshoot_pct:.1f}% settle={m.settling_time_s*1e3:.0f} ms err={m.steady_error_pct:.1f}% step={m.step_a:.0f} rad/s  [{m.message}]")
            print(f"  ident: a={i.a:.0f} b={i.b:.2f} delay={i.delay_s*1e3:.1f} ms  J~{i.inertia_hint(MotorParams(), 0.037129/4):.2e}  [{i.message}]")
            try:
                import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
                cap = res.capture; k = 60 / (2 * np.pi * 4)
                fig, ax = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
                ax[0].plot(cap.t*1e3, cap.data[FW.OMEGA_CMD]*k, label="reference"); ax[0].plot(cap.t*1e3, cap.data[FW.OMEGA]*k, label="measured"); ax[0].legend(); ax[0].set_ylabel("rpm"); ax[0].grid(alpha=.3)
                ax[0].set_title(f"speed Kp={res.kp:.5f} Ki={res.ki:.4f} | overshoot {m.overshoot_pct:.1f}% settle {m.settling_time_s*1e3:.0f} ms | a={i.a:.0f}")
                ax[1].plot(cap.t*1e3, cap.data[FW.IREF_Q], color="g"); ax[1].set_ylabel("iq cmd A"); ax[1].set_xlabel("ms"); ax[1].grid(alpha=.3)
                fig.tight_layout(); fig.savefig(os.path.join(OUT, f"speed_{sub}_{int(time.time())}.png"), dpi=90)
            except Exception as exc:
                print("plot failed:", exc)
            print("speed gains now:", t.read_speed_gains())
        elif mode == "autotune":
            axes = list(sys.argv[2])
            tp = TuneParams(bandwidth_hz=float(sys.argv[3]) if len(sys.argv) > 3 else 400.0)
            results = t.autotune(axes, tp)
            for a, r in results.items():
                report(r)
                save(r, f"autotune_{a}_{int(time.time())}")
            print("final gains:", t.read_gains())
    except Exception as exc:                          # noqa: BLE001
        print("ABORTED:", type(exc).__name__, exc)
        try:
            t.cancel = False
            t.safe_state()
        except Exception as e2:                       # noqa: BLE001
            print("safe_state failed:", e2)
    finally:
        print("final state:", State.name(int(be.read(FW.STATE))), "faults", int(be.read(FW.FAULTS)),
              "guard", int(be.read(FW.GUARD)), "remote", int(be.read(FW.REMOTE)), "run", int(be.read(FW.RUN)))
        be.disconnect()


if __name__ == "__main__":
    main()
