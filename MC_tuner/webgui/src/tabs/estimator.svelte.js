// Sensorless estimator tab: state and actions (the page is Estimator.svelte); MC_tuner.py: _build_est_page, do_*_est
// est: the estimator parameter fields, in the units of the fields (as the PyQt spin boxes e_rs, e_l0, e_flux ...);
// other tabs set them too (Motor identification: "apply measurement").
import { call, on } from '../lib/engine.js';
import { app, job, log, motorParams, onConnected, onExportCtx, onTargetValues } from '../lib/state.svelte.js';
import { cl } from './currentLoop.svelte.js';
import { speedParams } from './speed.svelte.js';

export const est = $state({
  rs: 0.241,          // ohm
  l0: 117.25,         // uH
  flux: 9.2823,       // mV*s (electrical, phase peak)
  kesdq: 731.8,       // rad/s
  kvel: 456.5,        // rad/s
  baseAuto: true,     // test speed of the estimator tests: automatic ...
  base: 1200,         // ... or this [rpm]
  apply: true,        // "write the result to the target" (flux calibration, PLL tune)
  atConnect: null,    // the parameters read at connect (SI, as est.read): Revert to initial
});

/** test speed of the estimator for the turnkey run: null = automatic */
export const estBaseRpm = () => (est.baseAuto ? null : est.base);

// the ranges / decimals of the fields (spin boxes of the PyQt GUI): a value set by a program is rounded the same way
export const FIELDS = {
  rs: { min: 0.002, max: 100, decimals: 4, step: 0.01, suffix: ' ohm' },
  l0: { min: 1, max: 200000, decimals: 2, step: 5, suffix: ' uH' },
  flux: { min: 0.05, max: 1000, decimals: 4, step: 0.1, suffix: ' mV*s' },
  kesdq: { min: 100, max: 5000, decimals: 1, step: 25, suffix: ' rad/s' },
  kvel: { min: 50, max: 4000, decimals: 1, step: 25, suffix: ' rad/s' },
  base: { min: 10, max: 40000, decimals: 0, step: 100, suffix: ' rpm' },
};
const fit = (key, v) => {
  const f = FIELDS[key];
  return Number(Math.min(f.max, Math.max(f.min, v)).toFixed(f.decimals));
};

/** est_supported: the firmware has run-time estimator parameters (writing works) */
export const estSupported = () => !!(app.connected && app.firmware && app.firmware.est_params);

/** est_values: the fields in SI units (ohm, H, V*s, rad/s) */
export function estValues() {
  return { rs: est.rs, l0: est.l0 * 1e-6, flux: est.flux * 1e-3, k_esdq: est.kesdq, k_vel: est.kvel };
}

/** _show_est_params: parameters in SI units -> the fields */
export function showEstParams(ep) {
  if (!ep) return;
  for (const [k, key, scale] of [['rs', 'rs', 1], ['l0', 'l0', 1e6], ['flux', 'flux', 1e3], ['kesdq', 'k_esdq', 1], ['kvel', 'k_vel', 1]]) {
    if (typeof ep[key] === 'number' && Number.isFinite(ep[key])) est[k] = fit(k, ep[key] * scale);
  }
}

/** Ke label (_est_changed): flux and pole pairs */
export function keText(fluxMvs, pp) {
  const flux = fluxMvs * 1e-3;
  let txt = 'n/a V/krpm';
  if (Number.isFinite(flux) && flux > 0) {
    const ph = flux * pp * (2 * Math.PI / 60) * 1000;
    txt = `${(Math.sqrt(3) * ph).toFixed(3)} V/krpm (line-to-line peak), RMS ${(Math.sqrt(1.5) * ph).toFixed(3)} V/krpm`;
  }
  return `Ke = ${(flux * pp).toFixed(5)} V/(rad/s mech) = ${txt}`;
}

// --------------------------------------------------------------------------------------- derived (engine)
let derivedSeq = 0;
/** _update_est_derived: the automatic diagnostic speed */
export async function updateEstDerived() {
  if (!est.baseAuto) return;
  const seq = ++derivedSeq;
  try {
    const d = await call('est.derived', { motor: motorParams() });
    if (seq === derivedSeq && est.baseAuto) est.base = fit('base', d.base_rpm);
  } catch { /* engine not up yet */ }
}

/** est_tune_params: the speed-loop settings, the diagnostic speed when it is not on auto */
function estArgs() {
  return { sp: speedParams(), motor: motorParams(), base_rpm: estBaseRpm() };
}

// --------------------------------------------------------------------------------------- parameters
export async function readEst() {
  const ep = await job('est.read');               // null: logged by the engine
  if (ep) showEstParams(ep);
}

export async function writeEst() {
  const ep = await job('est.write', { values: estValues() });
  if (ep) showEstParams(ep);
}

export async function revertEst() {
  if (!est.atConnect) return;
  showEstParams(est.atConnect);
  await writeEst();
}

/** do_use_rl: Rs and L0 from the plant model of the current-loop tab */
export function useRl() {
  est.rs = fit('rs', cl.r);
  est.l0 = fit('l0', 0.5 * (cl.ld + cl.lq));
  log(`estimator Rs = ${cl.r.toFixed(4)} ohm, L0 = ${est.l0.toFixed(1)} uH taken from the current-loop plant model `
      + "(not written yet - press 'Write to target')");
}

// --------------------------------------------------------------------------------------- tests
export const captureEst = () => job('est.capture', estArgs());

export async function calibrateFlux() {
  const p = await job('est.calibrate_flux', { ...estArgs(), apply: est.apply && estSupported() });
  if (p) showEstParams(p);
}

export async function tunePll() {
  const ep = await job('est.tune_pll', { ...estArgs(), apply: est.apply });
  if (ep) showEstParams(ep);
}

export function toggleLiveEst() {
  if (app.live === 'e') { call('live.stop'); return; }
  job('est.live_start', estArgs());
}

let liveTimer = null;
/** a field was edited: while live, the parameters go to the target 500 ms after the last edit (_est_live_changed) */
export function estChanged() {
  if (!(app.live === 'e' && estSupported())) return;
  clearTimeout(liveTimer);
  liveTimer = setTimeout(() => {
    call('est.live_params', { values: estValues() }).catch((e) => log(e.message, 'error'));
  }, 500);
}

// --------------------------------------------------------------------------------------- engine events
// the last estimator capture (kind emf, axis e, with angle / speed / diagnostics): raw, replaced as a whole
class LastEst { value = $state.raw(null); }
export const lastEst = new LastEst();

on('capture', (c) => {
  if (c.kind === 'emf' && c.axis === 'e' && c.angle) lastEst.value = c;
});

onConnected((res) => {
  est.atConnect = res.est_params ? { ...res.est_params } : null;
});
onTargetValues((s) => {
  const ep = {};
  for (const k of ['rs', 'l0', 'flux', 'k_esdq', 'k_vel']) if (`est_${k}` in s) ep[k] = s[`est_${k}`];
  if (Object.keys(ep).length) showEstParams(ep);
});

// --------------------------------------------------------------------------------------- export
onExportCtx(() => ({ est: estValues() }));
