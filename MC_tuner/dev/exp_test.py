import os, sys, shutil, subprocess
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import fw_export as fx
out = os.path.join(HERE, "exp")
drone = {"MCF_POLE_PAIRS": 7.0, "MCF_I_RATED": 8.0, "MCF_RS": 0.0615, "MCF_LD": 5.4e-6, "MCF_LQ": 10.3e-6, "MCF_L0": 7.85e-6,
         "MCF_KE_MECH": 0.000876 * 7, "MCF_KP_ID": 0.0333, "MCF_KI_ID": 383.0, "MCF_KP_IQ": 0.0645, "MCF_KI_IQ": 383.0,
         "MCF_KP_W": 0.029, "MCF_KI_W": 0.30, "MCF_PLL_KFILT_ESDQ": 731.8, "MCF_PLL_KFILT_VEL": 456.5}
act = {"MCF_POLE_PAIRS": 4.0, "MCF_I_RATED": 9.0, "MCF_RS": 0.241, "MCF_KE_MECH": 0.0371}
hurst = {"MCF_POLE_PAIRS": 5.0, "MCF_I_RATED": 1.16, "MCF_RS": 2.83, "MCF_LD": 2.42e-3, "MCF_LQ": 2.33e-3, "MCF_L0": 2.37e-3, "MCF_KE_MECH": 0.0417}
for n, more in ((1, []), (4, [dict(name="ACT57", macros=act), dict(name="Hurst075", macros=hurst), dict(name="drone copy", macros=drone)])):
    name = f"mm{n}"
    r = fx.export_project(out, name, drone, overwrite=True, rows=[("Pole pairs", "7", "", "MCF_POLE_PAIRS")], more_motors=more,
                          motor1_name="drone 3110", log=print)
    print("notes:", r.notes)
    ok, txt = fx.build_project(r.project_dir)
    errs = [l for l in txt.splitlines() if " error" in l.lower() or "warning:" in l.lower()]
    print(f"N={n} build {'OK' if ok else 'FAILED'}; error/warning lines:"); print("\n".join(errs[:30]))
    print("hex:", os.path.exists(r.hex_path))
