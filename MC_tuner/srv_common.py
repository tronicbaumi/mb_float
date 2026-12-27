"""
srv_common.py -- helpers shared by the web GUI engine (mc_tuner_server.py) and its tab mixins (srv_*.py).

No GUI code and no fd / stdout handling here: the tab modules import this, never mc_tuner_server itself (that module is
__main__ when the engine runs - importing it again would run its pipe set-up a second time).
"""
from __future__ import annotations

import dataclasses
import json
import math
import os
from typing import Optional

import numpy as np

import fw_source
from mc_tuner_core import MotorParams, SpeedTuneParams, TuneParams

HERE = fw_source.HERE
DEFAULT_ELF = os.path.normpath(os.path.join(HERE, "..", "mb_float.X", "out", "mb_float", "mb_float.elf"))
# shared with the PyQt GUI; MC_TUNER_SETTINGS=<file> (tests): another file, so a test does not change the user's settings
SETTINGS_FILE = os.environ.get("MC_TUNER_SETTINGS") or os.path.join(HERE, "mc_tuner_settings.json")


class RpcError(Exception):
    """Error returned to the GUI as plain text (no traceback); logged=True: the engine has written it to the log already"""

    def __init__(self, text: str, logged: bool = False):
        super().__init__(text)
        self.logged = logged


# ------------------------------------------------------------------------------------------------ JSON conversion
def jsonable(o):
    """numpy / dataclasses -> plain JSON; NaN and inf become null (JSON has no NaN)."""
    if o is None or isinstance(o, (bool, str, int)):
        return o
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, np.ndarray):
        a = np.asarray(o, dtype=float)
        if np.all(np.isfinite(a)):
            return a.tolist()
        return [v if math.isfinite(v) else None for v in a.tolist()]
    if isinstance(o, np.generic):
        return jsonable(o.item())
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if dataclasses.is_dataclass(o):
        return {f.name: jsonable(getattr(o, f.name)) for f in dataclasses.fields(o)}
    return str(o)


def fnum(v, default=float("nan")) -> float:
    """a number from the GUI (JSON null = NaN / the default)"""
    try:
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


def dataclass_from(cls, d: Optional[dict]):
    """an instance of the dataclass `cls` from the keys of `d` that are its fields (the GUI may send more)"""
    names = {f.name for f in dataclasses.fields(cls)}
    return cls(**{k: v for k, v in (d or {}).items() if k in names})


def motor_params(d: Optional[dict]) -> MotorParams:
    m = dataclass_from(MotorParams, d)
    m.pole_pairs = int(m.pole_pairs)
    return m


def tune_params(d: Optional[dict]) -> TuneParams:
    return dataclass_from(TuneParams, d)


def speed_params(d: Optional[dict]) -> SpeedTuneParams:
    return dataclass_from(SpeedTuneParams, d)


def ident_speeds(text) -> Optional[tuple]:
    """None = automatic (from the measured motor), else the speed list [rpm] (Motor identification tab of MC_tuner.py)"""
    txt = str(text or "").strip().lower()
    if txt in ("", "auto"):
        return None
    try:
        v = [float(x) for x in txt.replace(";", ",").split(",") if x.strip()]
    except ValueError:
        raise RpcError("speed list: 'auto' or numbers separated by commas, please") from None
    if len(v) < 3 or any(not (10.0 <= x <= 40000.0) for x in v):
        raise RpcError("speed list: 'auto' or at least three speeds between 10 and 40000 rpm")
    return tuple(sorted(v))


def is_harness_elf(path: str) -> bool:
    """the file is a build of the tuner harness mb_float.X (its folder, or its name: the ELF may be in another checkout) or
    of a generated project with test harness (parameters.json of <project>/out/<name>/<name>.elf)"""
    if not path:
        return False
    proj = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(path))))
    try:
        with open(os.path.join(proj, "parameters.json"), encoding="utf-8") as fh:
            if json.load(fh).get("harness") is True:
                return True
    except (OSError, ValueError, AttributeError):
        pass
    harness_dir = os.path.normcase(os.path.dirname(os.path.abspath(DEFAULT_ELF)))
    return (os.path.normcase(os.path.dirname(os.path.abspath(path))) == harness_dir
            or os.path.basename(path).lower() == "mb_float.elf")
