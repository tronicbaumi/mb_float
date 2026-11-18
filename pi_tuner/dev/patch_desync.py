"""patch: loss of synchronism at the top of the I-f ladder ends the ladder (points kept), next speed <= 2x the best"""
p = "pi_tuner_core.py"
s = open(p, encoding="utf-8").read()
lines = s.split("\n")
start = next(i for i, l in enumerate(lines) if l == "            while k < (len(ladder) if ladder else 6):")
end = next(i for i in range(start, len(lines)) if lines[i] == "        finally:" and "_flux_measuring = False" in lines[i + 1])
body = lines[start:end]
new = ["            try:"] + ["    " + l if l.strip() else l for l in body] + [
    "            except TunerAbort as exc:",
    "                # a low-impedance winding (drone motor) makes a current spike when the rotor slips at speed: the",
    "                # safety watch / firmware switched off.  Outputs off, let the rotor coast, keep the points measured.",
    "                txt = str(exc)",
    "                if self.cancel or not (txt.startswith(\"|I|=\") or \"overcurrent\" in txt) or not any(q.sync for q in res.points):",
    "                    raise",
    "                self.log(f\"[M] the rotor lost synchronism on the way to {target:.0f} rad/s el ({txt}): outputs off, \"",
    "                         f\"the measurement continues with the {sum(q.sync for q in res.points)} speeds measured\")",
    "                self.safe_state()",
    "                self._sleep(3.0)                          # the rotor coasts down",
    "                if int(be.read(FW.STATE)) == State.FAULT:",
    "                    be.write(FW.CLEAR, 1)",
    "                    self._wait_state([State.STOPPED, State.INIT], 5.0, \"fault cleared\")",
    "                    self._wait_state(State.STOPPED, 5.0, \"STOPPED\")",
    "                res.desync_w = float(target)",
]
lines[start:end] = new
s = "\n".join(lines)


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


# next speed at most 2x the highest speed that worked
rep("""                        above = [f * self.vmax() / lam for f in frac[n_strong:] if f * self.vmax() / lam > 1.05 * w]
                        target = min(min(above) if above else w, w_v, w_cap)""",
    """                        above = [f * self.vmax() / lam for f in frac[n_strong:] if f * self.vmax() / lam > 1.05 * w]
                        w_best = max([q.w_forced for q in res.points if q.sync] or [w])
                        target = min(min(above) if above else w, w_v, w_cap, 2.0 * w_best)""")
rep("""    from_drive: bool = False          # flux from the driven estimate (no usable coasting capture)""",
    """    from_drive: bool = False          # flux from the driven estimate (no usable coasting capture)
    desync_w: float = float("nan")    # forced speed at which the rotor lost synchronism with a current spike""")
open(p, "w", encoding="utf-8").write(s)
print("ok", start, end)
