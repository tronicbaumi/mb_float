// Current loop (Id / Iq) tab: state and actions (the page is CurrentLoop.svelte)
import { call, on } from '../lib/engine.js';
import { app, job, log, motorParams, onConnected, onExportCtx, onLoad, onSave, onTargetValues } from '../lib/state.svelte.js';

export const cl = $state({
  axis: 'd',                     // 'd': rotor held, d axis; 'q': q axis
  qmode: 'locked',               // Iq test: 'locked' (rotor locked on d axis) or 'spinning' (sensorless)
  auto: { amp: true, half: true, bias: true, rpm: true },
  amp: 0.9, half: 5.0, bias: 2.25, rpm: 1000,
  sug: null,                     // engine suggestion for the auto fields
  bw: 400, os: 8, delay: 75,
  kp: { d: 0.2535, q: 0.2535 },
  ki: { d: 633.7, q: 633.7 },
  autoApply: true,               // write the gains immediately while live
  r: 0.241, ld: 102, lq: 132.5,  // plant model [ohm, uH]
  derivedText: '',
  gainsAtConnect: null,
});

// the last capture: raw (not deep-reactive) - big arrays, replaced as a whole on each capture
class LastCapture { value = $state.raw(null); }
export const last = new LastCapture();

export const needed = (key) => !(key === 'rpm' && (cl.axis === 'd' || cl.qmode === 'locked'));

export function tuneParams() {
  const a = cl.auto;
  return {
    bandwidth_hz: cl.bw, overshoot_target_pct: cl.os, loop_delay_us: cl.delay, q_mode: cl.qmode,
    amp_a: a.amp ? null : cl.amp,
    halfperiod_s: a.half ? null : cl.half * 1e-3,
    bias_a: a.bias ? null : cl.bias,
    test_rpm: a.rpm ? null : cl.rpm,
  };
}

// --------------------------------------------------------------------------------------- derived (engine)
let derivedSeq = 0;
export async function updateDerived() {
  const seq = ++derivedSeq;
  try {
    const d = await call('derived', { motor: motorParams(), axis: cl.axis, q_mode: cl.qmode });
    if (seq !== derivedSeq) return;                     // a newer request is on its way
    cl.sug = { amp: d.amp, half: d.half_ms, bias: d.bias, rpm: d.rpm };
    cl.derivedText = d.text;
  } catch { /* engine not up yet */ }
}

// --------------------------------------------------------------------------------------- gains
export function showGains(g) {
  for (const ax of ['d', 'q']) {
    cl.kp[ax] = g[`kp_${ax}`];
    cl.ki[ax] = g[`ki_${ax}`];
  }
}

export async function readGains() {
  const g = await job('gains.read');
  if (g) showGains(g);
}

export async function writeGains() {
  const g = await job('gains.write', { gains: { d: [cl.kp.d, cl.ki.d], q: [cl.kp.q, cl.ki.q] } });
  if (g) showGains(g);
}

export async function revertGains() {
  if (!cl.gainsAtConnect) return;
  showGains(cl.gainsAtConnect);
  await writeGains();
}

export async function designPi() {
  const g = await call('design_pi', { r: cl.r, ld_uh: cl.ld, lq_uh: cl.lq, bw: cl.bw });
  for (const ax of ['d', 'q']) { cl.kp[ax] = g[ax].kp; cl.ki[ax] = g[ax].ki; }
}

// --------------------------------------------------------------------------------------- tests
export const capture = () => job('capture', { axis: cl.axis, tp: tuneParams(), motor: motorParams() });

export async function autotune(both) {
  const axes = both ? ['d', 'q'] : [cl.axis];
  const r = await job('autotune', { axes, tp: tuneParams(), motor: motorParams() });
  if (r) showGains(r.gains);
}

let liveAxis = 'd';
export function toggleLive() {
  if (app.live === 'i') { call('live.stop'); return; }
  liveAxis = cl.axis;
  job('live.start', { axis: cl.axis, tp: tuneParams(), motor: motorParams() });
}

let liveTimer = null;
export function piChanged() {
  // while live: the gains of the live axis go to the target 350 ms after the last edit
  if (!(app.live === 'i' && cl.autoApply)) return;
  clearTimeout(liveTimer);
  liveTimer = setTimeout(() => {
    call('live.gains', { axis: liveAxis, kp: cl.kp[liveAxis], ki: cl.ki[liveAxis] }).catch((e) => log(e.message, 'error'));
  }, 350);
}

export const clearFault = () => job('clear_fault');

// --------------------------------------------------------------------------------------- engine events
on('capture', (c) => {
  if (c.kind !== 'current') return;
  last.value = c;
  const i = c.ident;
  if (i && i.ok) {
    if (!i.r_fixed && i.r != null) cl.r = Number(i.r.toFixed(4));
    if (i.l != null) cl[c.axis === 'd' ? 'ld' : 'lq'] = Number((i.l * 1e6).toFixed(2));
  }
});

onConnected((res) => {
  if (res.gains) cl.gainsAtConnect = { ...res.gains };
});
onTargetValues((s) => { if ('kp_d' in s) showGains(s); });

// --------------------------------------------------------------------------------------- settings, export
onLoad((s) => {
  for (const k of ['bw', 'os', 'delay']) if (typeof s[k] === 'number') cl[k] = s[k];
});
onSave(() => ({ bw: cl.bw, os: cl.os, delay: cl.delay }));
// values for the firmware export (Ld / Lq: the plant model of this tab, uH)
onExportCtx(() => ({
  current: { kp_d: cl.kp.d, ki_d: cl.ki.d, kp_q: cl.kp.q, ki_q: cl.ki.q, r: cl.r, ld_uh: cl.ld, lq_uh: cl.lq },
}));
