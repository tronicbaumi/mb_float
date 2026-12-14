// shared GUI state (Svelte 5 runes) and the actions used by more than one tab
import { call, on } from './engine.js';

const time = () => new Date().toTimeString().slice(0, 8);

export const app = $state({
  ready: false,
  engineDown: '',                 // text when the Python engine has stopped
  connected: false,
  busy: false,
  live: false,                    // a live mode runs (current loop for now)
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
  if (/Traceback|Error|Exception|^\s+File /.test(line)) log(line, 'stderr');
});
on('busy', (b) => { app.busy = b; });
on('live', (b) => { app.live = b; });
on('connected', (c) => {
  app.connected = c;
  if (!c) { app.status = { text: 'not connected', tone: 'idle' }; app.firmware = null; }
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
// the settings file of the PyQt GUI (mc_tuner_settings.json): the engine merges, keys of other tabs stay
export async function loadSettings() {
  const s = await call('settings.load');
  for (const [k, w] of [['v', 'v'], ['i', 'i'], ['n', 'n'], ['kv', 'kv']]) if (typeof s[k] === 'number') motor[w] = s[k];
  if (typeof s.pp === 'number') motor.pp = Math.round(s.pp);
  if (typeof s.port === 'string' && s.port) conn.port = s.port;
  if (typeof s.elf === 'string' && s.elf) conn.elf = s.elf;
  return s;
}

const saveHooks = [];
export function onSave(fn) { saveHooks.push(fn); }     // tabs add their keys

export async function saveSettings() {
  const values = { v: motor.v, i: motor.i, n: motor.n, pp: motor.pp, kv: motor.kv, port: conn.port };
  if (conn.elf) values.elf = conn.elf;
  for (const fn of saveHooks) Object.assign(values, fn());
  try { await call('settings.save', { values }); } catch (e) { log(`settings not saved: ${e.message}`, 'error'); }
}

// --------------------------------------------------------------------------------------- connection
export async function refreshPorts() {
  try { conn.ports = await call('ports.list'); } catch { conn.ports = []; }
}

const connectHooks = [];
export function onConnected(fn) { connectHooks.push(fn); }

export async function connect() {
  await saveSettings();
  try {
    const res = await call('connect', { port: conn.port, baud: conn.baud, elf: conn.elf || app.defaultElf, sim: app.sim,
                                        motor: motorParams() });
    if (res.elf && !res.sim) conn.elf = res.elf;
    app.firmware = res;
    for (const fn of connectHooks) fn(res);
    return true;
  } catch {
    return false;                                       // the engine logged "connect failed: ..."
  }
}

export async function disconnect() {
  try { await call('disconnect'); } catch (e) { log(e.message, 'error'); }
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
