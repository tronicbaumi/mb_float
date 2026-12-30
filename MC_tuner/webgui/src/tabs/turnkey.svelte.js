// Turnkey (one click) tab: state and actions (the page is Turnkey.svelte); MC_tuner.py: _build_turnkey_page, do_turnkey
import { install, refreshProgrammers } from './boot.svelte.js';
import { call, on } from '../lib/engine.js';
import { askMotorData, messageBox } from '../lib/dialog.svelte.js';
import { app, conn, connect, disconnect, job, log, motorParams, showTargetValues } from '../lib/state.svelte.js';
import { ident } from './ident.svelte.js';
import { speedParams } from './speed.svelte.js';
import { estBaseRpm } from './estimator.svelte.js';
import { cl, tuneParams } from './currentLoop.svelte.js';

// as TURNKEY_STAGES / TK_EXPECTED_S of the engine (turnkey.info)
export const STAGES = [
  { key: 'measure', label: 'Motor parameter measurement', expected: 180 },
  { key: 'model', label: 'Estimator model from the measurement', expected: 3 },
  { key: 'current', label: 'Current controller (Id + Iq)', expected: 40 },
  { key: 'speed', label: 'Speed controller', expected: 60 },
  { key: 'estimator', label: 'Sensorless estimator (flux + PLL filters)', expected: 70 },
];

const blank = () => Object.fromEntries(STAGES.map((s) => [s.key, { status: '', time: '', text: '', t0: 0 }]));

export const tk = $state({
  checked: Object.fromEntries(STAGES.map((s) => [s.key, true])),
  stage: blank(),
  active: false,                 // a turnkey run (or its preparation) is going on
  progress: 0,                   // 0 ... 1
  label: 'idle',                 // text in the progress bar
  elapsed: '',
  table: [],                     // [{label, before, after, unit, changed}]
});

// the last trace of the run: raw (big arrays, replaced as a whole)
class Trace { value = $state.raw(null); }
export const trace = new Trace();

let t0 = 0;
let timer = null;

function tick() {
  if (!tk.active || !t0) return;
  const sel = STAGES.filter((s) => tk.checked[s.key]);
  const total = sel.reduce((a, s) => a + s.expected, 0) || 1;
  let acc = 0;
  let running = null;
  const now = Date.now() / 1000;
  for (const s of sel) {
    const st = tk.stage[s.key];
    if (['done', 'skipped', 'failed'].includes(st.status)) acc += s.expected;
    else if (st.status === 'running') {
      running = s;
      acc += Math.min(now - st.t0, 0.95 * s.expected);
      st.time = `${Math.round(now - st.t0)} s`;
    }
  }
  tk.progress = acc / total;
  tk.label = `${Math.round(tk.progress * 100)} %${running ? `  -  ${running.label}` : ''}`;
  const el = now - t0;
  tk.elapsed = `elapsed ${Math.floor(el / 60)}:${String(Math.floor(el % 60)).padStart(2, '0')}`;
}

function prep(text) {
  tk.progress = 0;
  tk.label = text;
  log(`turnkey: ${text}`);
}

// --------------------------------------------------------------------------------------- run
export async function runTurnkey() {
  if (!(await askMotorData())) return;
  const stages = STAGES.filter((s) => tk.checked[s.key]).map((s) => s.key);
  if (!stages.length) { log('turnkey: no stage selected'); return; }
  if (!/^\s*(auto)?\s*$/i.test(ident.speeds)) {
    const v = ident.speeds.replace(/;/g, ',').split(',').filter((x) => x.trim()).map(Number);
    if (v.length < 3 || v.some((x) => !(x >= 10 && x <= 40000))) {
      await messageBox('Speeds', "speed list (Motor identification tab): 'auto' or at least three speeds between 10 and 40000 rpm");
      return;
    }
  }
  tk.active = true;
  try {
    if ((!app.connected || !app.sim) && !(await prepare())) return;
    await go(stages);
  } finally {
    tk.active = false;
    clearInterval(timer);
    timer = null;
  }
}

/** boot loader missing on the chip: programmed with the programmer (boot loader + tuner harness), without asking;
 *  not connected: connect; when the chip runs another firmware (a generated project) or none, the harness is loaded with
 *  the boot loader first - automatically, the turnkey tuning needs it (the generated project can be loaded again on the
 *  Boot loader tab or with Generate + build + program) */
export async function prepare() {
  if (app.monitor) await disconnect();               // a firmware without harness, connected for the pyX2Cscope tab
  if (!app.sim) {
    prep('checking the firmware on the chip ...');
    const chk = await job('turnkey.check', { port: conn.port, baud: conn.baud, elf: conn.elf || app.defaultElf });
    if (chk?.action === 'connect' && app.connected) return true;
    if (!chk) { prep('not started - the firmware on the chip could not be read'); return false; }
    if (chk.action === 'error') {
      prep('not started - the harness can not be loaded');
      await messageBox('Turnkey', 'The turnkey tuning needs the tuner harness mb_float.X, and the harness build can not be '
        + 'loaded with the boot loader:\n\n- ' + chk.errors.join('\n- ') + '\n\nCheck that mb_float.X is set up for this board '
        + '(Hardware tab next to the motor data: Apply to firmware).');
      return false;
    }
    if (chk.action === 'program') {
      if (app.connected) await disconnect();
      await refreshProgrammers();
      prep('programming the boot loader and the tuner harness (erases the chip) ...');
      const running = await job('turnkey.program_bootloader', { port: conn.port, programmer: install.programmer,
                                                                 baud: conn.baud });
      if (!running) { prep('not started - the boot loader could not be programmed (see the log)'); return false; }
      prep('boot loader programmed - connecting ...');
    }
    if (chk.action === 'load') {
      log(`turnkey: the chip runs ${chk.what}, not the tuner harness - loading ${chk.image} with the boot loader`);
      prep('loading the tuner harness with the boot loader ...');
      const verified = await job('turnkey.load_harness', { port: conn.port, image: chk.image, request: chk.request,
                                                            baud: conn.baud });
      if (!verified) { prep('not started - harness not loaded: the new firmware did not answer'); return false; }
      prep('harness loaded - connecting ...');
    }
  }
  if (!(await connect())) {
    if (app.monitor) {                                 // answers, but a build without harness the GUI does not know
      prep('not started - the chip runs a firmware without the tuner harness');
      await messageBox('Turnkey', `The chip runs ${app.monitor.split(/[\\/]/).pop()}, a firmware without the tuner harness, `
        + 'and it could not be asked to enter the boot loader. Load the harness on the Boot loader tab (Harness build -> '
        + 'Update firmware) and start the turnkey tuning again.');
      return false;
    }
    prep('not started - no connection to the tuner harness');
    return false;
  }
  return true;
}

async function go(stages) {
  tk.stage = blank();
  for (const s of STAGES) tk.stage[s.key].status = stages.includes(s.key) ? 'pending' : 'skipped';
  tk.table = [];
  t0 = Date.now() / 1000;
  timer = setInterval(tick, 500);
  tick();
  try {
    const r = await call('turnkey', {
      stages, tp: { ...tuneParams(), q_mode: 'locked' }, sp: speedParams(), motor: motorParams(),
      repeats: ident.repeats, speeds: ident.speeds, est_base_rpm: estBaseRpm(),
    });
    tick();
    tk.progress = 1;
    tk.label = 'finished';
    showTargetValues(r.after);                      // every tab shows its new values
    const m = r.measured;
    if (m) {
      if (Number.isFinite(m.r)) cl.r = Number(m.r.toFixed(4));
      if (Number.isFinite(m.ld) && Number.isFinite(m.lq)) {
        cl.ld = Number((m.ld * 1e6).toFixed(2));
        cl.lq = Number((m.lq * 1e6).toFixed(2));
      }
    }
    tk.table = r.table;
  } catch (e) {
    if (!e.logged) log(e.message, 'error');
    tk.label = /stopped by user/.test(e.message) ? 'stopped' : 'aborted';
    if (app.connected) {
      await new Promise((res) => setTimeout(res, 200));
      const s = await job('turnkey.read_back');                // the restored values: the fields match the target again
      showTargetValues(s);
    }
  }
}

// --------------------------------------------------------------------------------------- engine events
on('tk_stage', ({ key, status, dt, text }) => {
  const st = tk.stage[key];
  if (!st) return;
  st.status = status;
  if (status === 'running') { st.t0 = Date.now() / 1000; st.text = ''; }
  else { st.time = dt > 0 ? `${Math.round(dt)} s` : ''; st.text = text; }
  tick();
});

on('capture', (c) => {
  if (!tk.active) return;
  if (c.kind === 'current') {
    trace.value = { title: `I${c.axis} current step`, yLabel: 'Current [A]', data: [c.t_ms, c.setpoint, c.measured] };
  } else if (c.kind === 'speed') {
    trace.value = { title: 'speed step', yLabel: 'Speed [rpm]', data: [c.t_ms, c.reference, c.measured] };
  } else if (c.kind === 'emf') {
    trace.value = { title: c.axis === 'e' ? 'estimated back-EMF' : 'back-EMF with zero current after the I-f drag',
                    yLabel: 'Voltage [V]', data: [c.t_ms, c.alpha, c.beta] };
  }
});

on('harness_build', (b) => {
  if (tk.active && b) prep('building the tuner harness mb_float.X (not built yet) ...');
});

on('boot_progress', (f) => {
  if (tk.active) { tk.progress = f; tk.label = `loading the tuner harness ... ${Math.round(f * 100)} %`; }
});
