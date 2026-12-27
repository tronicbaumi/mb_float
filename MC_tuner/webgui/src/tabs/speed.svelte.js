// Speed loop tab: state and actions (the page is Speed.svelte); MC_tuner.py: _build_speed_page, do_*_speed
// The turnkey run uses speed / speedParams() too.
import { call, on } from '../lib/engine.js';
import { app, exportCtx, job, log, motor, motorParams, onConnected, onExportCtx, onLoad, onSave, onTargetValues }
  from '../lib/state.svelte.js';
import { est } from './estimator.svelte.js';

// targets (bw, ratio, os), the test settings (base, amp, half; auto: the suggestion / automatic), the speed PI, the plant
export const speed = $state({
  bw: 15.0, ratio: 6.0, os: 15.0,
  auto: { base: true, amp: true, half: true },
  base: 1200, amp: 40, half: 200,          // rpm, rad/s el, ms
  sug: null,                               // engine suggestion {base_rpm, amp_el, rpm_to_rads}
  kp: 0.0141, ki: 0.235,                   // A/(rad/s el), A/(rad/s el)/s
  autoApply: true,                         // write the gains immediately while live
  a: 7400, b: 1.5,                         // plant model w' = a*iq - b*w
  jText: '',
  gainsAtConnect: null,
  ai: false, aiInertia: 0,                 // speed controller of the generated project; inertia [1e-6 kg*m^2], 0: measured
});

// the last training of the neural speed controller (engine ai_speed.py)
class AiResult { value = $state.raw(null); }
export const aiResult = new AiResult();

export async function trainAi() {
  aiResult.value = null;
  const r = await job('ai.train', { ctx: exportCtx() });
  if (r) aiResult.value = r;
}

/** the test parameters (SpeedTuneParams); the fields on "auto": null */
export function speedParams() {
  const a = speed.auto;
  return { bandwidth_hz: speed.bw, integral_ratio: speed.ratio, overshoot_target_pct: speed.os,
           base_rpm: a.base ? null : speed.base, amp_el: a.amp ? null : speed.amp,
           halfperiod_s: a.half ? null : speed.half * 1e-3 };
}

// the last speed capture: raw (big arrays, replaced as a whole)
class LastCapture { value = $state.raw(null); }
export const lastSpeed = new LastCapture();

// --------------------------------------------------------------------------------------- derived (engine)
let derivedSeq = 0;
export async function updateSpeedDerived() {
  const seq = ++derivedSeq;
  try {
    const d = await call('speed.derived', { motor: motorParams() });
    if (seq === derivedSeq) speed.sug = d;
  } catch { /* engine not up yet */ }
}

/** "step +-40 rad/s el = +-95 rpm mechanical around 1200 rpm ..." (MC_tuner.py _update_speed_derived) */
export function ampText() {
  const k = speed.sug?.rpm_to_rads ?? (2 * Math.PI) / 60;
  const rpm = speed.amp / (k * Math.max(1, motor.pp));
  return `step +-${speed.amp.toFixed(0)} rad/s el = +-${rpm.toFixed(0)} rpm mechanical around ${speed.base.toFixed(0)} rpm `
    + `(${(speed.base - rpm).toFixed(0)} ... ${(speed.base + rpm).toFixed(0)} rpm). Half period: auto = about 5 integral `
    + 'time constants (80-200 ms).';
}

// the estimator flux field [mV*s] for the inertia hint - only when the firmware has run-time estimator parameters
const estFlux = () => (app.firmware?.est_params ? est.flux : null);

// --------------------------------------------------------------------------------------- gains
export function showSpeedGains(g) {
  speed.kp = g.kp_w;
  speed.ki = g.ki_w;
}

export async function readSpeedGains() {
  const g = await job('speed.read');
  if (g) showSpeedGains(g);
}

export async function writeSpeedGains() {
  const g = await job('speed.write', { kp: speed.kp, ki: speed.ki });
  if (g) showSpeedGains(g);
}

export async function revertSpeedGains() {
  if (!speed.gainsAtConnect) return;
  showSpeedGains(speed.gainsAtConnect);
  await writeSpeedGains();
}

export async function designSpeed() {
  const g = await call('speed.design', { a: speed.a, bw: speed.bw, ratio: speed.ratio });
  speed.kp = Number(g.kp.toFixed(6));
  speed.ki = Number(g.ki.toFixed(4));
  speedPiChanged();
}

// --------------------------------------------------------------------------------------- tests
export const captureSpeed = () => job('speed.capture', { sp: speedParams(), motor: motorParams(), est_flux: estFlux() });

export async function autotuneSpeed() {
  const r = await job('speed.autotune', { sp: speedParams(), motor: motorParams(), est_flux: estFlux() });
  if (r) showSpeedGains(r.gains);
}

export function toggleLiveSpeed() {
  if (app.live === 'w') { call('live.stop'); return; }
  job('speed.live_start', { sp: speedParams(), motor: motorParams(), est_flux: estFlux() });
}

let liveTimer = null;
export function speedPiChanged() {
  // while live: the gains go to the target 350 ms after the last edit
  if (!(app.live === 'w' && speed.autoApply)) return;
  clearTimeout(liveTimer);
  liveTimer = setTimeout(() => {
    call('speed.live_gains', { kp: speed.kp, ki: speed.ki }).catch((e) => log(e.message, 'error'));
  }, 350);
}

// --------------------------------------------------------------------------------------- engine events
on('capture', (c) => {
  if (c.kind !== 'speed' || !c.iq) return;              // the speed tab's capture (cap_speed of srv_tuning.py)
  lastSpeed.value = c;
  const i = c.ident;
  if (i && i.ok) {
    speed.a = Math.min(300000, Math.max(100, Math.round(i.a)));
    speed.b = Math.min(300, Number(Math.max(i.b, 0).toFixed(2)));
    if (i.j != null) speed.jText = `rotor inertia ~ ${i.j.toExponential(2)} kg*m^2 (flux linkage ${(i.flux * 1e3).toFixed(3)} mV*s, ${i.flux_src})`;
  }
});

onConnected((res) => {
  if (res.speed_gains) speed.gainsAtConnect = { ...res.speed_gains };
});
onTargetValues((s) => { if ('kp_w' in s) showSpeedGains(s); });

// values for the firmware export
onExportCtx(() => ({ speed: { kp_w: speed.kp, ki_w: speed.ki, bw: speed.bw },
                        aispeed: { on: speed.ai, inertia: speed.aiInertia } }));

onLoad((s) => {
  if (!s.aispeed) return;
  speed.ai = !!s.aispeed.on;
  if (typeof s.aispeed.inertia === 'number') speed.aiInertia = s.aispeed.inertia;
});
onSave(() => ({ aispeed: { on: speed.ai, inertia: speed.aiInertia } }));
