# MC tuner web GUI (Electron + Svelte)

This is the next GUI of the MC tuner, written in Node.js / Electron and Svelte 5. The motor-control code stays in Python
(pyX2Cscope, the tuners, the simulator). Electron starts it as a child process with no GUI of its own:
`../mc_tuner_server.py`.

```
 Svelte renderer (src/)  --IPC-->  Electron main (electron/main.cjs)  --stdin/stdout JSON lines-->  mc_tuner_server.py
                                                                                                     mc_tuner_core, tuners
```

![turnkey tab](../docs/img/webgui_turnkey.png)

![current loop tab](../docs/img/webgui_current_loop.png)

![pyX2Cscope tab](../docs/img/webgui_x2c.png)

## Status of the port

Every tab of the PyQt GUI is in the web GUI:

| Part of the GUI | Web GUI |
|---|---|
| Connection (port, baud, connect, status poll), motor data (limits from the board), log | done |
| Hardware (next to the motor data): board list, add / remove board files, apply to firmware (+ build) | done |
| Turnkey (one click) | done: stage selection, motor data dialog, connects (and loads the harness with the boot loader) when not connected, progress, stage / result tables, live trace, restore after STOP |
| Identification and Tuning > Motor identification | done: measurement steps, measure all, cogging identify / compare / compensation, results table and plots, apply, clear |
| Identification and Tuning > Current loop (Id / Iq) | done: capture, live, auto-tune, read / write / revert, PI design |
| Identification and Tuning > Speed loop | done: capture, live, auto-tune, read / write / revert, PI design |
| Rotor position > Selection, Sensorless estimator, HFI (standstill) | done: selection incl. the field weakening of the generated project (`fw.info`); estimator read / write / revert, capture, live, flux calibration, PLL tuning; HFI suggest, initial position, closed loop, spin-up |
| Rotor position > Hall sensors, Encoder (QEI) | done; the simulator has neither, so their test runs need the board |
| Parameters / firmware export | done: table with hand edits, motors 2-4, motorBench motor file, generate + build + program (boot loader) |
| pyX2Cscope | done: variable tree, watch, trend, scope with trigger and cursors, CSV / PNG, set-up files; also for a firmware without the tuner harness |
| Boot loader (a Settings window in the PyQt GUI) | done: image check, update firmware, build / program the boot loader |
| Board editor (a Settings window in the PyQt GUI) | done |

The tuner harness `mb_float.X` is built automatically (XC-DSC, in the engine) when it is needed and not built yet:
Connect (its ELF identifies the firmware on the chip), Run turnkey tuning (then loaded with the boot loader, after a
confirmation, when the chip does not run it), and the Boot loader tab (Harness build, Update firmware with the harness).

Differences to the PyQt GUI: zoom in the plots is drag-to-zoom / double-click (uPlot); the scope colour picker is the
browser's. Both GUIs share `mc_tuner_settings.json` (the engine merges its keys into the file). Only one program can use
the COM port at a time.

## Running

You need Node.js 20 or newer and the Python requirements of the MC tuner (`pip install -r ../requirements.txt`).

```
cd MC_tuner/webgui
npm install                      # once
npm start                        # build the renderer and open the GUI (board)
npm start -- --sim               # simulated motor instead of the board
npm start -- --port COM22        # COM port (otherwise: the last one, from the settings file)
npm run dev -- --sim             # development: Vite dev server with hot reload of the Svelte code
```

By default the engine runs with `python` from the PATH. To use another interpreter, set it with
`set MC_TUNER_PYTHON=C:\path\python.exe`.

## Command line

`python ../mc_tuner_webcli.py [options] ACTION[:ARG] ...` (or `npm run cli -- ...`) runs every function of the tabs without a
window: it starts the same engine and sends it what the tabs send, with the same field defaults and settings-file keys
(`webcli_core.py`; actions in `webcli_actions_a.py` / `webcli_actions_b.py`). The actions run in one session, one after the
other; results of one action are there for the next.

```
python ../mc_tuner_webcli.py actions                                   # the list (about 100 actions)
python ../mc_tuner_webcli.py --sim --yes connect measure tune-current tune-speed flux-cal export build
python ../mc_tuner_webcli.py --port COM22 --yes turnkey                # builds / loads the harness when needed
python ../mc_tuner_webcli.py --set cl.bw=500 --set speed.auto.base=false --set speed.base=1500 --yes connect tune-speed
python ../mc_tuner_webcli.py --yes connect "live-current:4@0.3,700"    # live mode, new gains after 2 s
python ../mc_tuner_webcli.py --fieldweak on --modulation schoerner --out C:/tmp --name app export-set:MCF_FW_ID_MAX=3 export build
python ../mc_tuner_webcli.py connect read:mcf.meas.vdc watch:mcf.meas.vdc@5 --csv s.csv scope:mcf.meas.idq.d,mcf.meas.idq.q
python ../mc_tuner_webcli.py board-load:my.yaml board-text:characteristics.current.phase.fullscale=22 board-check board-save
```

* Everything that moves the motor, programs firmware or overwrites files is refused without `--yes`.
* `--set GROUP.FIELD=VALUE` sets any field of a tab (`fields` lists them: `motor.*`, `cl.*`, `speed.*`, `ident.*`, `est.*`,
  `rotor.*`, `hfi.*`, `hall.*`, `qei.*`, `export.*`, `boot.*`, `hw.*`, `x2c.*`); the nameplate, rotor, export and boot loader
  options (`--rated-current`, `--rotor`, `--fieldweak`, `--modulation`, `--out` ...) are shortcuts.
* The settings file is read but not written (a copy is used) unless `--save`; `--settings FILE` starts from another one.
* The engine's log goes to stdout (`--quiet`: only the results `== action: ok / FAILED - ...`); exit code 0, 1 (an action
  failed; `--keep-going` continues) or 2 (usage). `--captures DIR` writes every capture (step responses ...) as JSON,
  `results:FILE` the measurement, gains, estimator values and export table.
* Not in the command line: the plots and the native dialogs. The values are printed, captures go to `--captures`, the scope
  to `--csv`, and files are arguments.

## Tests

```
python ../test_server_sim.py          # the engine over its protocol (connect, gains, capture, live, auto-tune, STOP)
python ../test_server_turnkey_sim.py  # a full turnkey run (about 1 min), STOP during a run restores the values
python ../test_server_tuning_sim.py   # motor identification, speed loop
python ../test_server_rotor_sim.py    # rotor selection, estimator, HFI
python ../test_server_sensors_sim.py  # Hall, QEI (fake tuner: the simulator has no sensors)
python ../test_server_export_sim.py   # firmware export (generates and builds a project; --nobuild)
python ../test_server_x2c_sim.py      # pyX2Cscope
python ../test_server_boot_sim.py     # boot loader (no programming)
python ../test_server_board_sim.py    # board editor, hardware (apply on temporary copies of the projects)
python ../test_server_harness_sim.py  # the harness mb_float.X is built when it is needed and missing (XC-DSC)
python ../test_webcli_sim.py          # the command line: every group of actions against the simulator (about 2 min)
npm run selftest                      # the GUI: clicks the real buttons of every tab against the simulator; exit 1 on a failure
npm run selftest -- --only hall,qei   # some tabs (names: src/selftest.js TESTS)
npm run screenshot                    # sim demos -> ../docs/img/webgui_*.png
npm run check                         # svelte-check
```

The tests use temporary settings files (`MC_TUNER_SETTINGS`), never the user's `mc_tuner_settings.json`. To test two
front ends at the same time, build into separate folders: `npx vite build --outDir dist-x` and
`MC_TUNER_DIST=dist-x electron . --sim --selftest`.

## Engine protocol

There is one JSON object per line. Requests are `{"id", "method", "params"}`. Replies are `{"id", "result"}` or
`{"id", "error", "logged"}`. Events are `{"event", "data"}`: `ready`, `log`, `status`, `busy`, `connected`, `live`
(the kind of live mode, or false), `capture` (with a `kind`), `measurement`, `tk_stage`, `boot_progress`, `export_step` and
`export_busy`. Each request runs in its own thread, but only one job (anything that uses the board) runs at a time; a second
one is refused with "busy". `stop` and `live.gains` work while a job runs. When stdin closes (the window was closed, or
Electron crashed), the engine puts the motor into the safe state and releases the port.

The methods are the `m_*` functions of the engine, with dots for underscores (`gains.write` -> `m_gains_write`).

## Porting a tab

Each group of tabs has its own engine mixin and its own front-end files, so tabs can be worked on separately:

| Tabs | Engine mixin | Front end (`src/tabs/`) |
|---|---|---|
| Motor identification, Speed loop | `srv_tuning.py` | `ident.svelte.js` `Ident.svelte`, `speed.svelte.js` `Speed.svelte` |
| Rotor position: Selection, Sensorless estimator, HFI | `srv_rotor.py` | `RotorSelect.svelte`, `Estimator.svelte`, `Hfi.svelte` (+ `*.svelte.js`) |
| Rotor position: Hall sensors, Encoder (QEI) | `srv_sensors.py` | `Hall.svelte`, `Qei.svelte` (+ `*.svelte.js`) |
| Parameters / firmware export | `srv_export.py` | `Export.svelte` (+ `export.svelte.js`) |
| pyX2Cscope | `srv_x2c.py` | `X2c.svelte` (+ `x2c.svelte.js`) |
| Boot loader | `srv_boot.py` | `Boot.svelte` (+ `boot.svelte.js`) |
| Board editor, Hardware (next to the motor data) | `srv_board.py` | `Board.svelte`, `Hardware.svelte` (+ `*.svelte.js`) |

A tab is the code of the matching `do_*` handlers of the PyQt GUI (`MC_tuner.py`, `board_tab.py`, `boot_tab.py`,
`x2c_tab.py`) without the widgets: `m_<tab>_<action>` methods in the mixin, state and actions in `<tab>.svelte.js`, the
page in `<Tab>.svelte`. The current-loop tab is the example to follow.

Engine (`mc_tuner_server.Server`, the mixins are its base classes):

- `self.job(fn)` runs `fn` as THE job (busy events, the serial line held, TunerAbort -> logged error). `self.live_job(kind,
  fn)` and `self.live_drain()` run a live mode (event `live` = kind or false; `live.stop` ends it).
- `self._need_tuner()`, `self.tuner` (a `QeiTuner`: every tuner class of the core), `self.backend`, `self.limits`,
  `self.log(text)`, `self.emit(event, data)`, `self.meas` / `self.set_meas(m)` (event `measurement`), `self.motor_cfg`.
- Hooks (optional): `init_<name>()` (set-up in `__init__`), `cap_<name>(res) -> dict | None` (a tuner capture -> event
  `capture`), `settings_fix_<name>(values)`, `x2c_attach_monitor(be, elf)` / `x2c_close_own()`.
- Shared helpers: `srv_common.py` (`RpcError`, `jsonable`, `motor_params`, `tune_params`, `speed_params`, `dataclass_from` ...).
  Do not import `mc_tuner_server` from a mixin.

Front end (`src/lib/state.svelte.js` unless noted):

- `job(method, params)` (errors go to the log), `call` / `on` (`lib/engine.js`), `motorParams()`, `app` (connected, busy,
  live, monitor, firmware = the reply of connect), `conn` (port, baud, elf).
- `onLoad(fn(settings))` / `onSave(() => ({key: value}))`: the keys of `mc_tuner_settings.json`, the same as the PyQt GUI.
- `onConnected(fn(reply))`; `onTargetValues(fn(snapshot))`: the values on the target (`kp_d` ... `kp_w` `ki_w` `est_*`)
  after connect, a turnkey run or its restore - each tab shows its keys.
- `onExportCtx(() => ({key: value}))`: the values the firmware export needs from this tab (`exportCtx()` collects them).
- `lib/nav.svelte.js` `showTab(main, sub)`; `lib/dialog.svelte.js` message / yes-no / prompt / choice boxes;
  `openFile` / `saveFile` / `openDir` / `openPath` (`lib/engine.js`).
- Self-test: `src/tabs/<name>.selftest.js` (see `src/selftest.js`); `npm run selftest -- --only <name>`.
- STOP must stay visible without scrolling at a window height of about 900 px.

## Files

| File | What it is |
|---|---|
| `electron/main.cjs` | window, starts / stops the Python engine, `--sim --screenshot --selftest --only` |
| `electron/preload.cjs` | the bridge to the renderer (`window.mc`) |
| `src/lib/engine.js` | RPC client: `call(method, params)`, `on(event, cb)`, file dialogs |
| `src/lib/state.svelte.js` | shared state (connection, motor data, log), connect / settings / job helpers, the hooks of the tabs |
| `src/lib/nav.svelte.js` | the tab shown (`showTab`) |
| `src/lib/NumField.svelte`, `Plot.svelte`, `Tabs.svelte` | spin box, uPlot time plot, tab bar |
| `src/lib/dialog.svelte.js`, `Dialog.svelte` | modal dialogs: motor data, yes / no, message, text, choice |
| `src/panels/` | connection, motor data, log |
| `src/tabs/<tab>.svelte.js`, `<Tab>.svelte` | one tab each (table "Porting a tab"); `rotor.svelte.js`: the rotor position selection |
| `src/tabs/<tab>.selftest.js` | the self-test (and the screenshot demo) of a tab |
| `src/selftest.js` | runs the self-tests of the tabs |
| `../mc_tuner_server.py`, `../srv_*.py` | the engine and its tab mixins; `../x2c_session.py`: the Qt-free pyX2Cscope sessions |
