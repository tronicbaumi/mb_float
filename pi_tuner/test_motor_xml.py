"""motorBench motor files: import of every file in ../motors, export / re-import round trip, GUI load / save (offline)."""
import glob, math, os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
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

# GUI: load a file, check the motor data and results, save, re-load
from types import SimpleNamespace
from PyQt5 import QtWidgets
import pi_tuner_gui as g
g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")
app = QtWidgets.QApplication([])
win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None))
win.do_load_motor_xml(os.path.join(HERE, "..", "motors", "low-voltage", "Hurst075.xml"))
app.processEvents()
ok &= win.pp.value() == 5 and abs(win.i_rated.value() - 1.16) < 1e-6 and abs(win.meas.r_phase - 2.8322) < 1e-6
ok &= abs(win.n_rated.value() - 6000) < 1 and win.m_table.item(0, 1).text() == f"{2 * 2.8322:.4f}"
win.meas.inertia = 7.7e-6                                                            # e.g. re-measured
win.do_apply_measurement(); app.processEvents()                                     # results -> controller / estimator tabs
# the motor file of a generated project: built from the firmware values of the export table
macros, _table = win._export_macros()
out = os.path.join(tempfile.mkdtemp(), win.EXPORT_MOTOR_XML)
mx.save_motor_xml(out, win.motor_xml_for_export(macros, "Hurst075 measured"))
back = mx.load_motor_xml(out)
ok &= back.handle == "Hurst075 measured" and abs(back.j - 7.7e-6) < 1e-15 and abs(back.rs - 2.8322) < 1e-3
ok &= back.mfr_company == "Nidec Hurst" and abs(back.flux_e - 0.0417238369547375914 / 5) < 1e-5 and back.pole_pairs == 5
print("GUI load / save:", "OK" if ok else "problem")
win.close()
print("MOTOR XML TEST:", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
