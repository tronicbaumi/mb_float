"""motorBench motor files: import of every file in ../motors, the engine load of the web GUI (offline)."""
import glob, math, os, sys
import motor_xml as mx
HERE = os.path.dirname(os.path.abspath(__file__))
ok = True
files = sorted(glob.glob(os.path.join(HERE, "..", "motors", "**", "*.xml"), recursive=True))
for f in files:
    m = mx.load_motor_xml(f)
    good = all(math.isfinite(getattr(m, k)) and getattr(m, k) > 0 for k in ("rs", "ld", "lq", "ke", "j", "pole_pairs"))
    ok &= good
    print(f"{os.path.basename(f):30s} pp {m.pole_pairs:.0f} Rs {m.rs:.4f} ohm Ld/Lq {m.ld * 1e6:.1f}/{m.lq * 1e6:.1f} uH flux {m.flux_e * 1e3:.3f} mV*s J {m.j:.3g}{'' if good else '  INCOMPLETE'}")
act = mx.load_motor_xml(os.path.join(HERE, "..", "motors", "low-voltage", "zsmt", "act57blf02.xml"))
ok &= abs(act.flux_e - 0.037129 / 4) < 1e-6 and abs(act.rs - 0.241) < 1e-9          # = mcf_config.h of mb_float.X
lead = mx.load_motor_xml(os.path.join(HERE, "..", "motors", "low-voltage", "Leadshine-ELVM-200-24.xml"))
ok &= abs(lead.ke - 12.18665084838867 / 2 / math.sqrt(3) / (1000 * 2 * math.pi / 60)) < 1e-9   # Vppll_per_kRPM

# engine (web GUI): load a file -> nameplate for the motor data and the results (event measurement)
from test_server_sim import Client
c = Client()
try:
    r = c.call("motor_xml.load", path=os.path.join(HERE, "..", "motors", "low-voltage", "Hurst075.xml"), pole_pairs=4)
    npl = r["nameplate"]
    good = npl.get("pp") == 5 and abs(npl.get("i", 0) - 1.16) < 1e-6 and abs(npl.get("n", 0) - 6000) < 1 and bool(r["handle"])
    meas = [e["data"] for e in c.drain("measurement")]
    good &= (not meas) or abs(meas[-1].get("r_phase", 2.8322) - 2.8322) < 1e-6
    print("engine load:", "OK" if good else f"problem {r}")
    ok &= bool(good)
finally:
    c.call("shutdown")
print("MOTOR XML TEST:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
