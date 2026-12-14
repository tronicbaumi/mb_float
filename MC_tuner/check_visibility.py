"""Headless check: every button / input of every tab and Settings window must be visible, inside its page and not truncated."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from types import SimpleNamespace
from PyQt5 import QtWidgets, QtCore
import tempfile
import MC_tuner as g
g.SETTINGS_FILE = os.path.join(tempfile.mkdtemp(), "settings.json")     # keep the user's settings untouched

W, H = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (1480, 900)
app = QtWidgets.QApplication([]); win = g.MainWindow(SimpleNamespace(sim=True, port=None, elf=None)); win.resize(W, H); win.show()
def drain(s):
    t0 = time.time()
    while time.time() - t0 < s: app.processEvents(); time.sleep(0.01)
drain(0.5)
print(f"window {win.width()}x{win.height()}  (minimum {win.minimumSizeHint().width()}x{win.minimumSizeHint().height()})")
bad = 0
pages = [(win.tabs.tabText(i), win.tabs.widget(i), i) for i in range(win.tabs.count())]
pages += [(title, dlg, None) for title, dlg in win.settings_dialogs.items()]   # windows of the Settings menu
for name, page, ti in pages:
    if ti is None:
        win.open_settings_page(name)
    else:
        win.tabs.setCurrentIndex(ti)
    drain(0.3)
    prect = page.rect()
    n = 0
    for w in page.findChildren(QtWidgets.QWidget):
        if isinstance(w, QtWidgets.QLabel) and not w.wordWrap() and w.text() and w.isVisible():
            need = w.fontMetrics().horizontalAdvance(w.text().replace('<b>', '').replace('</b>', '')) if '<' not in w.text() else 0
            if need and w.width() + 2 < need:
                bad += 1; print(f"  [{name}] label '{w.text()[:40]}': truncated ({w.width()} < {need}px)")
            continue
        if not isinstance(w, (QtWidgets.QPushButton, QtWidgets.QCheckBox, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox)):
            continue
        n += 1
        pos = w.mapTo(page, QtCore.QPoint(0, 0)); r = QtCore.QRect(pos, w.size())
        problems = []
        if not w.isVisible(): problems.append("not visible")
        if not prect.contains(r): problems.append(f"outside page ({r.x()},{r.y()},{r.width()}x{r.height()} in {prect.width()}x{prect.height()})")
        # clipped by a scroll area / parent group?
        p = w.parentWidget()
        while p is not None and p is not page:
            if isinstance(p, QtWidgets.QScrollArea): problems.append("inside a scroll area")
            p = p.parentWidget()
        q = w.parentWidget()
        while q is not None and q is not page:
            rq = QtCore.QRect(QtCore.QPoint(0, 0), q.size()); rr = QtCore.QRect(w.mapTo(q, QtCore.QPoint(0, 0)), w.size())
            if not rq.contains(rr) and not isinstance(q, QtWidgets.QScrollArea):
                problems.append(f"clipped by its container {type(q).__name__} ({rr.right() - rq.right()}px)"); break
            q = q.parentWidget()
        if isinstance(w, (QtWidgets.QPushButton, QtWidgets.QCheckBox)):
            fm = w.fontMetrics(); need = fm.horizontalAdvance(w.text()) + (30 if isinstance(w, QtWidgets.QPushButton) else 28)
            if w.width() < need: problems.append(f"text truncated ({w.width()} < {need}px)")
        if problems:
            bad += 1; print(f"  [{name}] '{getattr(w, 'text', lambda: '')() if hasattr(w, 'text') else type(w).__name__}': " + "; ".join(problems))
    print(f"tab '{name}': {n} controls checked")
print("VISIBILITY:", "PASS" if bad == 0 else f"FAIL ({bad} problems)")
win.grab().save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hw_out", f"layout_{W}x{H}.png")) if False else None
win.close(); sys.exit(0 if bad == 0 else 1)
