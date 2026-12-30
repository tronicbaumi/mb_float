// shared GUI state (Svelte 5 runes) and the actions used by more than one tab
import { call, on } from './engine.js';

const time = () => new Date().toTimeString().slice(0, 8);

export const app = $state({
  ready: false,
  engineDown: '',                 // text when the Python engine has stopped
  connected: false,
  busy: false,
  live: false,                    // the live mode that runs: 'i' current loop, 'w' speed loop, 'e' estimator ... or false
  monitor: '',                    // connected to a firmware without the tuner harness (ELF): pyX2Cscope tab only
  harnessBuild: false,            // the engine builds the tuner harness mb_float.X (it was not built, and is needed)
  connecting: false,              // connect() runs (Connect button, autoconnect, turnkey ...)
  sim: false,                     // --sim: simulated motor instead of the board
  status: { text: 'not connected', tone: 'idle' },
  log: [],                        // {t, text, kind}
  firmware: null,                 // reply of connect: gains, est_params, hfi / hall / qei support, elf
  defaultElf: '',
});

export const conn = $state({ port: 'COM3', baud: 115200, elf: '', ports: [] });

// motor nameplate (top bar); names as MotorParams of mc_tuner_core
export const motor = $state({ v: 24.0, i: 9.01, n: 4000, pp: 4, kv: 0 });

export function motorParams() {
  return { rated_voltage: motor.v, rated_current: motor.i, rated_speed_rpm: motor.n, pole_pairs: motor.pp, kv_rpm_per_v: motor.kv };
}

export function log(text, kind = 'info') {
  app.log.push({ t: time(), text, kind });
  if (app.log.length > 1000) app.log.splice(0, app.log.length - 1000);
}

// --------------------------------------------------------------------------------------- engine events
on('ready', () => { app.ready = true; });
on('log', (line) => {
  // the engine stamps its lines "HH:MM:SS  text"
  const m = /^(\d\d:\d\d:\d\d)\s{2}(.*)$/s.exec(line);
  const text = m ? m[2] : line;
  const kind = /^(ABORTED|STOPPED|connect failed)/.test(text) ? 'error' : 'info';
  app.log.push({ t: m ? m[1] : time(), text, kind });
  if (app.log.length > 1000) app.log.splice(0, app.log.length - 1000);
});
on('stderr', (line) => {
  if (/Error parsing DWARF expression/.test(line)) return;          // pyx2cscope's ELF parser: harmless, one per variable
  if (/Traceback|Error|Exception|^\s+File /.test(line)) log(line, 'stderr');
});
on('busy', (b) => { app.busy = b; });
on('harness_build', (b) => { app.harnessBuild = b; });
on('live', (b) => { app.live = b; });
on('connected', (c) => {
  app.connected = c;
  if (!c) { app.status = { text: 'not connected', tone: 'idle' }; app.firmware = null; app.monitor = ''; }
});
on('status', (s) => {
  if (!s.ok) { app.status = { text: s.text, tone: 'bad' }; return; }
  let text = `state ${s.state_name}   Vdc ${s.vdc.toFixed(1)} V`;
  if (s.faults) text += `   FAULT: ${s.fault_text}`;
  app.status = { text, tone: s.fault ? 'bad' : 'good' };
});
on('engine-exit', (text) => {
  app.engineDown = text;
  app.connected = false;
  app.busy = false;
  log(text, 'error');
});

// --------------------------------------------------------------------------------------- settings
// the settings file of the PyQt GUI (mc_tuner_settings.json, same keys): the engine merges top-level keys, so the keys
// of the PyQt GUI that the web GUI does not know stay. A nested value (hall, qei, x2c ...) is replaced as a whole.
const loadHooks = [];
const saveHooks = [];
/** a tab reads its keys from the settings file: fn(settings) (called once at start-up) */
export function onLoad(fn) { loadHooks.push(fn); }
/** a tab adds its keys to the settings file: fn() -> {key: value}; it reads reactive state, so App saves on a change */
export function onSave(fn) { saveHooks.push(fn); }

const dirOf = (p) => String(p || '').replace(/[\\/][^\\/]*$/, '').replace(/\//g, '\\').toLowerCase();

/** an ELF of the self-commissioning firmware: mb_float.elf, or in the folder of the default harness build */
export function isHarnessElf(path) {
  const p = String(path || '');
  return /(^|[\\/])mb_float\.elf$/i.test(p) || (!!app.defaultElf && dirOf(p) === dirOf(app.defaultElf));
}

export async function loadSettings() {
  const s = await call('settings.load');
  for (const [k, w] of [['v', 'v'], ['i', 'i'], ['n', 'n'], ['kv', 'kv']]) if (typeof s[k] === 'number') motor[w] = s[k];
  if (typeof s.pp === 'number') motor.pp = Math.round(s.pp);
  if (typeof s.port === 'string' && s.port) conn.port = s.port;
  // the ELF of the self-commissioning firmware (harness mb_float.X); an older version also saved the ELF of a generated
  // project here after connecting to it - that one is not taken (the default harness build is used instead)
  if (typeof s.elf === 'string' && s.elf && isHarnessElf(s.elf)) conn.elf = s.elf;
  for (const fn of loadHooks) {
    try { fn(s); } catch (e) { log(`settings: ${e.message}`, 'error'); }
  }
  return s;
}

/** every value of the settings file (reads reactive state: an $effect around it sees each change) */
export function collectSettings() {
  const values = { v: motor.v, i: motor.i, n: motor.n, pp: motor.pp, kv: motor.kv, port: conn.port };
  if (conn.elf) values.elf = conn.elf;
  for (const fn of saveHooks) Object.assign(values, fn());
  return values;
}

export async function saveSettings() {
  const values = $state.snapshot(collectSettings());
  try { await call('settings.save', { values }); } catch (e) { log(`settings not saved: ${e.message}`, 'error'); }
}

// --------------------------------------------------------------------------------------- values on the target
// A snapshot of the controller / estimator values on the target (keys of Tuner.snapshot_params: kp_d ki_d kp_q ki_q
// kp_w ki_w est_rs est_l0 est_flux est_k_esdq est_k_vel mot_*): after connect, a turnkey run, its restore ... Each tab
// shows the keys it owns.
const targetHooks = [];
export function onTargetValues(fn) { targetHooks.push(fn); }
export function showTargetValues(snap) {
  if (!snap) return;
  for (const fn of targetHooks) fn(snap);
}

// --------------------------------------------------------------------------------------- firmware export context
// The Parameters / firmware export tab computes its table in the engine from the values of every tab. Each tab adds its
// part: fn() -> {key: value}. Keys: motor (motorParams), current, speed, est, rotor, hfi, hall, qei, hardware, boot.
const exportHooks = [];
export function onExportCtx(fn) { exportHooks.push(fn); }
export function exportCtx() {
  const ctx = { motor: motorParams() };
  for (const fn of exportHooks) Object.assign(ctx, fn());
  return $state.snapshot(ctx);
}

// --------------------------------------------------------------------------------------- connection
export async function refreshPorts() {
  try { conn.ports = await call('ports.list'); } catch { conn.ports = []; }
}

const connectHooks = [];
/** fn(reply of connect): {gains, speed_gains, est_params, hfi, hall, qei, elf, sim} - or {monitor: true, elf, ...} */
export function onConnected(fn) { connectHooks.push(fn); }

export async function connect() {
  if (app.connecting) return false;
  app.connecting = true;
  try {
    return await connectNow();
  } finally {
    app.connecting = false;
  }
}

// a board behind the encrypted boot loader is locked: the Boot loader tab asks for the passphrase and unlocks it
let unlockHook = null;
export function onSecuredLocked(fn) { unlockHook = fn; }

async function connectNow(unlocked = false) {
  await saveSettings();
  try {
    const res = await call('connect', { port: conn.port, baud: conn.baud, elf: conn.elf || app.defaultElf, sim: app.sim,
                                        motor: motorParams() });
    // the harness: its ELF is the one of the connection; a generated project (monitor) keeps its ELF in app.monitor / the
    // pyX2Cscope session - the self-commissioning ELF stays mb_float.elf
    if (res.elf && !res.sim && !res.monitor) conn.elf = res.elf;
    if (res.monitor) {                                  // a firmware without the tuner harness: pyX2Cscope tab only
      app.monitor = res.elf;
      for (const fn of connectHooks) fn(res);
      return false;
    }
    app.firmware = res;
    for (const fn of connectHooks) fn(res);
    const snap = { ...res.gains, ...(res.speed_gains ?? {}) };
    for (const [k, v] of Object.entries(res.est_params ?? {})) snap[`est_${k}`] = v;
    showTargetValues(snap);
    return true;
  } catch (e) {
    if (!unlocked && unlockHook && !app.sim && /SECURED-LOCKED/.test(e.message ?? '') && await unlockHook()) {
      return connectNow(true);
    }
    return false;                                       // the engine logged "connect failed: ..."
  }
}

export async function disconnect() {
  try { await call('disconnect'); } catch (e) { log(e.message, 'error'); }
  app.monitor = '';
}

// a job: the engine logs its progress and its failure, the GUI only has to keep going
export async function job(method, params = {}) {
  try {
    return await call(method, params);
  } catch (e) {
    if (!e.logged) log(e.message, 'error');            // aborts are in the log already ("ABORTED: ...")
    return undefined;
  }
}

export async function stop() {
  try { await call('stop'); } catch (e) { log(e.message, 'error'); }
}
