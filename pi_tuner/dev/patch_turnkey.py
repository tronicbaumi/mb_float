"""patch: turnkey with the wide-range measurement"""
p = "pi_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


rep("""        snap = dict(self.read_gains())
        snap.update(self.read_speed_gains())
        if self.has_est_params():
            snap.update({f"est_{k}": v for k, v in self.read_est_params().items()})
        return snap""", """        snap = dict(self.read_gains())
        snap.update(self.read_speed_gains())
        if self.has_est_params():
            snap.update({f"est_{k}": v for k, v in self.read_est_params().items()})
        snap.update({f"mot_{k}": v for k, v in self.read_motor_config().items()})
        return snap""")
rep("""                if key in snap:
                    try:
                        self.be.write(name, float(snap[key]))
                    except Exception as exc:                           # noqa: BLE001
                        self.log(f"[T] restore {name} failed: {exc}")
            self.log("[T] controller and estimator values restored to the state before the turnkey run")""", """                if key in snap:
                    try:
                        self.be.write(name, float(snap[key]))
                    except Exception as exc:                           # noqa: BLE001
                        self.log(f"[T] restore {name} failed: {exc}")
            for k in MOT_FIELDS:
                if f"mot_{k}" in snap:
                    try:
                        self.be.write(FW.mot(k), float(snap[f"mot_{k}"]))
                    except Exception as exc:                           # noqa: BLE001
                        self.log(f"[T] restore mcf.mot.{k} failed: {exc}")
            self.log("[T] controller, estimator and motor setup restored to the state before the turnkey run")""")
rep("""        if not new:
            raise TurnkeySkip("no measured value usable for the estimator model")
        self.write_est_params(**new)
        self.log("[T] estimator model written: " + ", ".join(f"{k} = {v:.6g}" for k, v in new.items()))""", """        if not new:
            raise TurnkeySkip("no measured value usable for the estimator model")
        self.write_est_params(**new)
        self.log("[T] estimator model written: " + ", ".join(f"{k} = {v:.6g}" for k, v in new.items()))
        if m.config and self.has_mot_par():
            self.write_motor_config(m.config)                  # startup / speed range of the measured motor""")
rep("""    def turnkey(self, tp: TuneParams, sp: SpeedTuneParams, est_sp: Optional[SpeedTuneParams] = None,
                repeats: int = 3, rpms=(1000.0, 1250.0, 1500.0, 1750.0, 2000.0), stages=None,""",
    """    def turnkey(self, tp: TuneParams, sp: SpeedTuneParams, est_sp: Optional[SpeedTuneParams] = None,
                repeats: int = 3, rpms=None, stages=None,""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
