# MC tuner web GUI (Electron + Svelte)

This is the next GUI of the MC tuner, written in Node.js / Electron and Svelte 5. The motor-control code stays in Python
(pyX2Cscope, the tuners, the simulator). Electron starts it as a child process with no GUI of its own:
`../mc_tuner_server.py`.

```
 Svelte renderer (src/)  --IPC-->  Electron main (electron/main.cjs)  --stdin/stdout JSON lines-->  mc_tuner_server.py
                                                                                                     mc_tuner_core, tuners
```

![current loop tab](../docs/img/webgui_current_loop.png)

## Status of the port

| Part of the GUI | Web GUI |
|---|---|
| Connection (port, baud, connect, status poll), motor data, log | done |
| Identification and Tuning > Current loop (Id / Iq) | done: capture, live, auto-tune, read / write / revert, PI design |
| Turnkey, Motor identification, Speed loop | not yet |
| Rotor position: selection, estimator, HFI, Hall, QEI | not yet |
| Parameters / firmware export, pyX2Cscope, Boot loader, Board editor, Hardware | not yet |

Tabs that are not ported yet are shown in *italics* and point to the PyQt GUI (`python MC_tuner.py`). Both GUIs share
`mc_tuner_settings.json`. The engine merges its keys into the file, so the PyQt GUI keeps its own keys. Only one
program can use the COM port at a time.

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

## Tests

```
python ../test_server_sim.py     # the engine over its protocol (connect, gains, capture, live, auto-tune, STOP)
npm run selftest                 # the GUI: clicks the real buttons against the simulator; exit code 1 on a failure
npm run screenshot               # sim demo (connect + capture) -> ../docs/img/webgui_current_loop.png
npm run check                    # svelte-check
```

## Engine protocol

There is one JSON object per line. Requests are `{"id", "method", "params"}`. Replies are `{"id", "result"}` or
`{"id", "error", "logged"}`. Events are `{"event", "data"}`: `ready`, `log`, `status`, `busy`, `connected`, `live` and
`capture`. Each request runs in its own thread, but only one job (anything that uses the board) runs at a time; a second
one is refused with "busy". `stop` and `live.gains` work while a job runs. When stdin closes (the window was closed, or
Electron crashed), the engine puts the motor into the safe state and releases the port.

The methods are the `m_*` functions of `mc_tuner_server.py`, with dots for underscores (`gains.write` -> `m_gains_write`).
Porting a tab means adding its methods there (the code of the matching `do_*` handlers in `MC_tuner.py`, without the
widgets), and then a `src/tabs/<tab>.svelte.js` (state and actions) with a `<Tab>.svelte` (the page). The current-loop
tab is the example to follow.

## Files

| File | What it is |
|---|---|
| `electron/main.cjs` | window, starts / stops the Python engine, `--sim --screenshot --selftest` |
| `electron/preload.cjs` | the bridge to the renderer (`window.mc`) |
| `src/lib/engine.js` | RPC client: `call(method, params)`, `on(event, cb)` |
| `src/lib/state.svelte.js` | shared state (connection, motor data, log), connect / settings / job helpers |
| `src/lib/NumField.svelte`, `Plot.svelte`, `Tabs.svelte` | spin box, uPlot time plot, tab bar |
| `src/panels/` | connection, motor data, log, the placeholder for tabs that are not ported yet |
| `src/tabs/currentLoop.svelte.js`, `CurrentLoop.svelte` | the current loop tab |
| `src/selftest.js` | the GUI self-test |
