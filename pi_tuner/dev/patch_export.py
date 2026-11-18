"""patch fw_export.py: multi-motor project structure"""
p = "fw_export.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


rep('''What the generated project contains
  * the MCC generated drivers + motorBench HAL + the X2Cscope and motor-control libraries of the source project
    (only the files that are part of the build, no dead MCAF sources)
  * mcf/mcf.c, mcf.h  from ./fw_template : the production variant of the firmware (no test harness, estimator
    parameters as compile-time constants, polynomial sin/cos, X2Cscope kept)
  * mcf/mcf_config.h  = the source project's configuration with the identified parameters written in''',
    '''What the generated project contains
  * the MCC generated drivers + motorBench HAL + the X2Cscope and motor-control libraries of the source project
    (only the files that are part of the build, no dead MCAF sources)
  * mcf/  from ./fw_template : the production variant of the firmware (no test harness, estimator constants
    pre-computed, polynomial sin/cos, X2Cscope kept), structured for up to 4 motors per core:
      mcf_motor.c/.h     one motor instance (state in MCF_MOTOR, constants in MCF_MOTOR_CFG, peripherals via MCF_MOTOR_HW)
      mcf_cfg_mK.c       motor K's constant configuration, from mcf_config_mK.h
      mcf_config_mK.h    the source project's configuration with motor K's identified / tuned parameters written in
      mcf_hw_m1.c        motor 1 bound to the MCLV-48V-300W (own ADC interrupt); mcf_hw_mK.c (K > 1): skeletons
      mcf_app.c/.h       start-up, main loop, 1 ms tick, board user interface; mcf_app_config.h: MCF_NUM_MOTORS''')

rep('''def export_project(out_dir: str, name: str, updates: Dict[str, float], *, src_project: str = DEFAULT_SOURCE_PROJECT,
                   opt_level: str = "2", overwrite: bool = False, oc_peak_a: float = DEFAULT_OC_PEAK_A,
                   rows: Sequence[Tuple[str, str, str, str]] = (), log: Callable[[str], None] = print,
                   generate_makefiles: bool = True) -> ExportResult:''',
    '''TEMPLATE_STATIC = ("mcf_types.h", "mcf_hw.h", "mcf_motor_cfg.h", "mcf_motor.h", "mcf_motor.c", "mcf_hw_m1.c",
                   "mcf_app.h", "mcf_app.c")
TEMPLATE_GENERATED = ("mcf_cfg_mK.c.in", "mcf_hw_mK.c.in", "mcf_app_config.h.in")
MAX_MOTORS = 4


def project_sources(n_motors: int) -> Tuple[List[str], List[str]]:
    """(source files, header files) of the application in a project with n_motors motors (paths below the project)"""
    src = ["mcf/mcf_motor.c", "mcf/mcf_app.c", "mcf/mcf_hw_m1.c"] + [f"mcf/mcf_cfg_m{k}.c" for k in range(1, n_motors + 1)]
    src += [f"mcf/mcf_hw_m{k}.c" for k in range(2, n_motors + 1)] + ["mcf/mcf_traps.c"]
    hdr = ["mcf/mcf_types.h", "mcf/mcf_hw.h", "mcf/mcf_motor_cfg.h", "mcf/mcf_motor.h", "mcf/mcf_app.h", "mcf/mcf_app_config.h"]
    hdr += [f"mcf/mcf_config_m{k}.h" for k in range(1, n_motors + 1)]
    return src, hdr


def _fill(template: str, **kw) -> str:
    for k, v in kw.items():
        template = template.replace(f"@{k}@", str(v))
    return template


# ---- parameter sets: the values of the export tab for one motor, saved so that motors measured one after the other can
#      be combined in one project --------------------------------------------------------------------------------------
def save_parameter_set(path: str, name: str, macros: Dict[str, float], rows: Sequence[Tuple[str, str, str, str]] = ()):
    data = dict(kind="mcf_parameter_set", version=1, name=name, saved=_dt.datetime.now().isoformat(timespec="seconds"),
                macros=macros, rows=[list(r) for r in rows])
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)


def load_parameter_set(path: str) -> List[dict]:
    """parameter set(s) from a file: a saved set (one motor) or a generated project's parameters.json (all its motors,
    also the old single-motor format).  Returns [{"name", "macros", "rows"}]."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: not a parameter set")
    if "motors" in data:
        sets = [dict(name=mo.get("name", f"motor {i + 1}"), macros=mo["macros"], rows=[tuple(r) for r in mo.get("rows", [])])
                for i, mo in enumerate(data["motors"])]
    elif "macros" in data:
        sets = [dict(name=data.get("name", os.path.splitext(os.path.basename(path))[0]), macros=data["macros"],
                     rows=[tuple(r) for r in data.get("rows", [])])]
    else:
        raise ValueError(f"{path}: no 'macros' in the file - save a parameter set on the export tab first")
    for st in sets:
        if not isinstance(st["macros"], dict) or not st["macros"]:
            raise ValueError(f"{path}: empty parameter set")
    return sets


def export_project(out_dir: str, name: str, updates: Dict[str, float], *, src_project: str = DEFAULT_SOURCE_PROJECT,
                   opt_level: str = "2", overwrite: bool = False, oc_peak_a: float = DEFAULT_OC_PEAK_A,
                   rows: Sequence[Tuple[str, str, str, str]] = (), log: Callable[[str], None] = print,
                   generate_makefiles: bool = True, more_motors: Sequence[dict] = (),
                   motor1_name: str = "motor 1") -> ExportResult:
    """more_motors: parameter sets of motors 2 ... (each {"name", "macros", "rows"}); up to 4 motors in total.
    Motor 1 is bound to the board, the others get skeleton hardware bindings."""''')

rep('''    for t in ("mcf.c", "mcf.h", "main.c"):
        if not os.path.exists(os.path.join(TEMPLATE_DIR, t)):
            raise FileNotFoundError(f"firmware template missing: {os.path.join(TEMPLATE_DIR, t)}")''',
    '''    for t in TEMPLATE_STATIC + TEMPLATE_GENERATED + ("main.c",):
        if not os.path.exists(os.path.join(TEMPLATE_DIR, t)):
            raise FileNotFoundError(f"firmware template missing: {os.path.join(TEMPLATE_DIR, t)}")
    if len(more_motors) > MAX_MOTORS - 1:
        raise ValueError(f"at most {MAX_MOTORS} motors per project")''')

rep('''    updates = dict(updates)
    updates["MCF_FAULT_I_PEAK"] = float(oc_peak_a)
    warnings = check_updates(updates)''', '''    updates = dict(updates)
    updates["MCF_FAULT_I_PEAK"] = float(oc_peak_a)
    warnings = check_updates(updates)
    motors = [dict(name=motor1_name, macros=updates, rows=list(rows))]
    for k, mo in enumerate(more_motors, start=2):
        mac = dict(mo["macros"])
        mac.setdefault("MCF_FAULT_I_PEAK", float(oc_peak_a))
        warnings += [f"motor {k}: {w}" for w in check_updates(mac)]
        motors.append(dict(name=mo.get("name") or f"motor {k}", macros=mac, rows=list(mo.get("rows") or [])))
    n_motors = len(motors)''')

rep('''    # 2. application
    os.makedirs(os.path.join(proj, "mcf"), exist_ok=True)
    for t, dst in (("mcf.c", "mcf/mcf.c"), ("mcf.h", "mcf/mcf.h"), ("main.c", "main.c")):
        shutil.copyfile(os.path.join(TEMPLATE_DIR, t), os.path.join(proj, dst))
    shutil.copyfile(os.path.join(src_project, "mcf", "mcf_traps.c"), os.path.join(proj, "mcf", "mcf_traps.c"))
    with open(os.path.join(proj, "mcf", "mcf_config.h"), "w", encoding="utf-8", newline="\\n") as fh:
        fh.write(_config_header(cfg_src, updates, rows))
    n_copy += 4''', '''    # 2. application: motor-independent code, one configuration + binding per motor, system level
    os.makedirs(os.path.join(proj, "mcf"), exist_ok=True)
    for stale in ("mcf.c", "mcf.h", "mcf_config.h"):                     # single-motor layout of earlier exports
        if os.path.exists(os.path.join(proj, "mcf", stale)):
            os.remove(os.path.join(proj, "mcf", stale))
    for k in range(n_motors + 1, MAX_MOTORS + 1):                          # fewer motors than in an earlier export
        for stale in (f"mcf_config_m{k}.h", f"mcf_cfg_m{k}.c", f"mcf_hw_m{k}.c"):
            if os.path.exists(os.path.join(proj, "mcf", stale)):
                os.remove(os.path.join(proj, "mcf", stale))
    for t in TEMPLATE_STATIC:
        shutil.copyfile(os.path.join(TEMPLATE_DIR, t), os.path.join(proj, "mcf", t))
    shutil.copyfile(os.path.join(TEMPLATE_DIR, "main.c"), os.path.join(proj, "main.c"))
    shutil.copyfile(os.path.join(src_project, "mcf", "mcf_traps.c"), os.path.join(proj, "mcf", "mcf_traps.c"))
    n_copy += len(TEMPLATE_STATIC) + 2

    def tpl(fn):
        with open(os.path.join(TEMPLATE_DIR, fn), encoding="utf-8") as fh:
            return fh.read()

    def write(rel, text):
        with open(os.path.join(proj, rel), "w", encoding="utf-8", newline="\\n") as fh:
            fh.write(text)
    src_cfg = fw_source.FirmwareSource(cfg_src)
    pod = src_cfg.value("MCF_POWER_ON_DELAY_MS")
    write("mcf/mcf_app_config.h", _fill(tpl("mcf_app_config.h.in"), N=n_motors, POWER_ON_DELAY_MS=int(pod if pod else 50)))
    for k, mo in enumerate(motors, start=1):
        write(f"mcf/mcf_config_m{k}.h", _config_header(cfg_src, mo["macros"], mo["rows"], motor=k, motor_name=mo["name"]))
        write(f"mcf/mcf_cfg_m{k}.c", _fill(tpl("mcf_cfg_mK.c.in"), K=k, IDX=k - 1))
        n_copy += 2
        if k >= 2:
            write(f"mcf/mcf_hw_m{k}.c", _fill(tpl("mcf_hw_mK.c.in"), K=k, IDX=k - 1))
            n_copy += 1
    n_copy += 1''')

rep('''    with open(os.path.join(proj, "nbproject", "configurations.xml"), "w", encoding="utf-8", newline="\\n") as fh:
        fh.write(_edit_configurations(conf_text, name, opt_level))''',
    '''    with open(os.path.join(proj, "nbproject", "configurations.xml"), "w", encoding="utf-8", newline="\\n") as fh:
        fh.write(_edit_configurations(conf_text, name, opt_level, n_motors))''')

rep('''    with open(os.path.join(proj, "README.md"), "w", encoding="utf-8", newline="\\n") as fh:
        fh.write(readme_text(name, opt_level, updates, rows))
    with open(os.path.join(proj, "parameters.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(generated=_dt.datetime.now().isoformat(timespec="seconds"), optimisation=opt_level,
                       macros=updates), fh, indent=1)''', '''    with open(os.path.join(proj, "README.md"), "w", encoding="utf-8", newline="\\n") as fh:
        fh.write(readme_text(name, opt_level, updates, rows, motors))
    with open(os.path.join(proj, "parameters.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(generated=_dt.datetime.now().isoformat(timespec="seconds"), optimisation=opt_level,
                       motors=[dict(name=mo["name"], macros=mo["macros"], rows=[list(r) for r in mo["rows"]]) for mo in motors]),
                  fh, indent=1)''')
rep('''    res.files, res.pruned = n_copy, n_prune
    res.notes += warnings''', '''    res.files, res.pruned = n_copy, n_prune
    res.notes += warnings
    res.motors = n_motors
    if n_motors > 1:
        res.notes.append(f"motors 2 ... {n_motors}: skeleton hardware bindings (mcf/mcf_hw_m2.c ...) - they stay in INIT until "
                         "bound to their own PWM generators / ADC channels (see README)")''')
rep('''    makefiles_generated: bool = False
    notes: List[str] = field(default_factory=list)''', '''    makefiles_generated: bool = False
    notes: List[str] = field(default_factory=list)
    motors: int = 1''')

# configurations.xml: application sources / headers
rep('''def _edit_configurations(text: str, name: str, opt_level: str) -> str:
    # test harness / MCC project files of the source project are not part of the new project
    text = re.sub(r"[ \\t]*<itemPath>mcf/mcf_test\\.c</itemPath>\\r?\\n", "", text)''', '''def _edit_configurations(text: str, name: str, opt_level: str, n_motors: int = 1) -> str:
    # test harness / MCC project files of the source project are not part of the new project
    text = re.sub(r"[ \\t]*<itemPath>mcf/mcf_test\\.c</itemPath>\\r?\\n", "", text)
    # application sources of the multi-motor structure instead of mcf.c / mcf_traps.c
    srcs, hdrs = project_sources(n_motors)
    text = re.sub(r"[ \\t]*<itemPath>mcf/mcf_traps\\.c</itemPath>\\r?\\n", "", text)
    text, n = re.subn(r"([ \\t]*)<itemPath>mcf/mcf\\.c</itemPath>(\\r?\\n)",
                      lambda mo: "".join(f"{mo.group(1)}<itemPath>{f}</itemPath>{mo.group(2)}" for f in srcs), text, count=1)
    if n != 1:
        raise RuntimeError("configurations.xml: mcf/mcf.c item not found")''')
rep('''    hdr = ('      <logicalFolder name="mcf" displayName="mcf" projectFiles="true">\\n'
           '        <itemPath>mcf/mcf.h</itemPath>\\n'
           '        <itemPath>mcf/mcf_config.h</itemPath>\\n'
           '      </logicalFolder>\\n')''', '''    hdr = ('      <logicalFolder name="mcf" displayName="mcf" projectFiles="true">\\n'
           + "".join(f"        <itemPath>{h}</itemPath>\\n" for h in hdrs)
           + '      </logicalFolder>\\n')''')

# per-motor config header banner
rep('''def _config_header(src_cfg: str, updates: Dict[str, float], summary: Sequence[Tuple[str, str, str, str]]) -> str:
    fs = fw_source.FirmwareSource(src_cfg)
    changes = fs.plan(updates)
    body = fs.render(changes)
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    banner = ["/* ------------------------------------------------------------------------------------",
              f" * GENERATED by the PI tuner GUI ({stamp}) from identified / tuned motor parameters.",
              " * Values below were written into the configuration of the source project:"]''',
    '''def _config_header(src_cfg: str, updates: Dict[str, float], summary: Sequence[Tuple[str, str, str, str]],
                   motor: int = 1, motor_name: str = "") -> str:
    fs = fw_source.FirmwareSource(src_cfg)
    changes = fs.plan(updates)
    body = fs.render(changes)
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    banner = ["/* ------------------------------------------------------------------------------------",
              f" * MOTOR {motor}{(' - ' + motor_name) if motor_name else ''}: configuration (included only by mcf_cfg_m{motor}.c)",
              f" * GENERATED by the PI tuner GUI ({stamp}) from identified / tuned motor parameters.",
              " * Values below were written into the configuration of the source project:"]''')
open(p, "w", encoding="utf-8").write(s)
print("ok")
