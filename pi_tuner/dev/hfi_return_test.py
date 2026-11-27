"""HFI return hysteresis on the board (generated project hfi_ret.X, motor free, 24 V, supply <= 2 A):
standstill -> 1000 rpm (IPD + HFI, handover at 600) -> 250 (return to HFI below 360) -> 500 (inside the band: stays HFI)
-> 800 (handover again) -> 500 (inside the band: stays estimator) -> 250 (return) -> stop.
usage: python dev/hfi_return_test.py [name=hfi_ret] [port=COM3]"""
import sys, os, time, math
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from pyx2cscope.x2cscope import X2CScope

name = sys.argv[1] if len(sys.argv) > 1 else "hfi_ret"
port = sys.argv[2] if len(sys.argv) > 2 else "COM3"
elf = os.path.normpath(os.path.join(HERE, "..", "..", "generated", name + ".X", "dist", "default", "production", f"{name}.X.production.elf"))
x = X2CScope(port=port, baud_rate=115200, elf_file=elf)
M = "mcf.motor"
cache = {}
def var(n):
    v = cache.get(n)
    if v is None:
        v = cache[n] = x.get_variable(f"{M}.{n}[0]")
        if v is None: raise KeyError(n)
    return v
g = lambda n: var(n).get_value()
s = lambda n, v: var(n).set_value(v)
ST = {0: "INIT", 1: "STOPPED", 2: "STARTING", 3: "RUNNING", 4: "STOPPING", 5: "FAULT"}
IMAX = 5.0
LIMIT_RPM = 1000.0

def snap():
    return dict(sys=int(g("sys.state")), act=int(g("hfi.active")), hs=int(g("hfi.state")), rpm=g("ctl.rpmEst"), hrpm=g("hfi.rpm"),
                ret=int(g("hfi.returns")), im=g("meas.iMag"), f=int(g("sys.faults")))

def dwell(cmd, sec, log):
    s("cmd.speedRefRpmRemote", float(cmd))
    t0 = time.time(); last = None; mx = 0.0
    while time.time() - t0 < sec:
        d = snap(); mx = max(mx, d["im"])
        if d["im"] > IMAX or d["f"] != 0 or d["sys"] == 5:
            raise RuntimeError(f"abort {d}")
        key = (d["sys"], d["act"], d["hs"], d["ret"])
        if key != last:
            print(f"   t={time.time()-t0:5.2f}s  {ST.get(d['sys'])} hfi.active {d['act']} hfi.state {d['hs']} returns {d['ret']}  rpm est {d['rpm']:7.1f} hfi {d['hrpm']:7.1f}  |i| {d['im']:.2f} A")
            last = key
        time.sleep(0.03)
    d = snap()
    print(f"-> cmd {cmd:5.0f}: end {ST.get(d['sys'])}, method {'HFI' if d['act'] else 'back-EMF'}, rpm {d['rpm']:.0f}, returns {d['ret']}, max |i| {mx:.2f} A")
    log.append((cmd, d["act"], d["rpm"], d["ret"]))

log = []
try:
    assert int(g("sys.state")) == 1, "not STOPPED"
    s("hfi.enable", 1); s("cmd.remote", 1); s("cmd.speedRefRpmRemote", 0.0)
    s("cmd.runRemote", 1)
    t0 = time.time()
    for cmd, sec in ((1000, 6), (250, 5), (500, 4), (800, 5), (500, 4), (250, 5)):
        assert cmd <= LIMIT_RPM
        dwell(cmd, sec, log)
    print("\nsummary (cmd rpm, HFI active, rpm, returns):")
    for r in log: print("  ", r)
finally:
    try: s("cmd.runRemote", 0)
    except Exception as e: print("run=0", e)
    time.sleep(3.0)
    try: print("final", ST.get(int(g("sys.state"))), "faults", int(g("sys.faults")), "hfi.error", int(g("hfi.error")), "fallbacks", int(g("hfi.fallbacks")))
    except Exception as e: print(e)
    x.disconnect()
