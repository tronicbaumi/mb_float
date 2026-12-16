// Motor identification tab: state and actions (the page is Ident.svelte); MC_tuner.py: _build_ident_page, do_measure,
// _show_measurement, _ident_trace, do_cog_compare, do_cog_switch, do_clear_measurement, do_apply_measurement.
// The turnkey run uses ident.repeats / ident.speeds too.
import { call, on } from '../lib/engine.js';
import { messageBox } from '../lib/dialog.svelte.js';
import { app, job, log, motor, motorParams, showTargetValues } from '../lib/state.svelte.js';
import { cl, tuneParams } from './currentLoop.svelte.js';
import { est } from './estimator.svelte.js';
import { speedParams } from './speed.svelte.js';

export const ident = $state({
  repeats: 3, speeds: 'auto',
  cogRpm: 0,                     // 0 = auto
  cogTime: 8,                    // s
  active: false,                 // a measurement of this tab runs: its captures go to the trace plot
  cogOn: null,                   // the compensation switch: null (unknown, "?"), true, false
});

// the measurement (event "measurement": meas_json of srv_tuning.py) and the plots: raw (replaced as a whole)
class Raw { value = $state.raw(null); }
export const meas = new Raw();        // {rows, r, ld, lq, flux, ..., friction, cogging}
export const trace = new Raw();       // {title, yLabel, data: [t, a, b]}
export const friction = new Raw();    // {points, rejected, fit_rpm, fit_iq}
export const cogging = new Raw();     // {deg, torque_mnm, off, on, title}

export const STEP_LABELS = { rl: 'R and L', bemf: 'BEMF', friction: 'friction', inertia: 'inertia', cogging: 'cogging' };

/** null = automatic, else the speed list - or a text when it is wrong (MC_tuner.py ident_speeds) */
export function checkSpeeds(text) {
  const txt = String(text ?? '').trim().toLowerCase();
  if (txt === '' || txt === 'auto') return null;
  const v = txt.replace(/;/g, ',').split(',').filter((x) => x.trim()).map(Number);
  if (v.some((x) => !Number.isFinite(x))) return "speed list: 'auto' or numbers separated by commas, please";
  if (v.length < 3 || v.some((x) => !(x >= 10 && x <= 40000))) return "speed list: 'auto' or at least three speeds between 10 and 40000 rpm";
  return null;
}

// --------------------------------------------------------------------------------------- measurement
/** steps: ['rl'] ... or ['rl', 'bemf', 'friction', 'inertia'] (Measure all) */
export async function measure(steps) {
  const err = checkSpeeds(ident.speeds);
  if (err) { await messageBox('Speeds', err); return undefined; }
  ident.active = true;
  try {
    const r = await job('ident.measure', {
      steps, tp: { ...tuneParams(), q_mode: 'locked' }, sp: speedParams(), motor: motorParams(), repeats: ident.repeats,
      speeds: ident.speeds, cog_rpm: ident.cogRpm || null, cog_time: ident.cogTime, est_flux: est.flux,
    });
    if (r) {
      showTargetValues(r.snapshot);                     // current / speed PI, estimator: every tab shows its values
      if (r.bw_run != null && r.bw_run > cl.bw + 1.0) { // MC_tuner.py _bw_from_measurement
        const bw = Math.min(Math.ceil(r.bw_run / 25.0) * 25.0, 1000);
        log(`current-loop bandwidth target raised from ${cl.bw.toFixed(0)} to ${r.bw_run.toFixed(0)} Hz `
            + '(winding corner R/L of the measured motor)');
        cl.bw = bw;
      }
    }
    return r;
  } finally {
    ident.active = false;
  }
}

export async function cogCompare() {
  if (!app.connected) { await messageBox('Cogging', 'connect to the board first'); return; }
  ident.active = false;
  await job('ident.cog_compare', { sp: speedParams(), motor: motorParams(), cog_rpm: ident.cogRpm || null,
                                   cog_time: ident.cogTime, est_flux: est.flux });
}

export async function cogSwitch() {
  if (!app.connected) { await messageBox('Cogging', 'connect to the board first'); return; }
  const on = !ident.cogOn;
  try {
    ident.cogOn = await call('ident.cog_switch', { on });
  } catch (e) {
    await messageBox('Cogging', e.message);
  }
}

export async function clearMeasurement() {
  const ok = await job('ident.clear', { pole_pairs: motor.pp });
  if (ok) friction.value = null;
}

/** R, Ld, Lq -> current-loop plant model; Rs, L0, flux -> estimator parameter fields (not written to the board) */
export function applyMeasurement() {
  const m = meas.value;
  const ok = (v) => v != null && Number.isFinite(v);
  let n = 0;
  if (m && ok(m.r)) {
    cl.r = Number(m.r.toFixed(4));
    est.rs = Number(m.r.toFixed(4));
    n += 1;
  }
  if (m && ok(m.ld) && ok(m.lq)) {
    cl.ld = Number((m.ld * 1e6).toFixed(2));
    cl.lq = Number((m.lq * 1e6).toFixed(2));
    est.l0 = Number((0.5 * (m.ld + m.lq) * 1e6).toFixed(2));
    n += 1;
  }
  if (m && ok(m.flux)) {
    est.flux = Number((m.flux * 1e3).toFixed(4));
    n += 1;
  }
  log(`${n} measured value groups copied to the current-loop plant model and the estimator parameter fields `
      + "(not written to the board; use 'Write to target' there)");
  return n;
}

/** the measurement the engine has (at start-up: an earlier one of this session) */
export async function loadMeasurement() {
  try { showMeasurement(await call('ident.get')); } catch { /* engine not up yet */ }
}

function showMeasurement(m) {
  meas.value = m;
  if (m.cogging) cogging.value = m.cogging;             // as _show_measurement: the plots keep a result until a new one
  if (m.friction) friction.value = m.friction;
}

// --------------------------------------------------------------------------------------- engine events
on('measurement', showMeasurement);

on('capture', (c) => {
  if (c.kind === 'cogging') { cogging.value = c; return; }     // always (MC_tuner.py on_capture: CoggingResult)
  if (!ident.active) return;
  if (c.kind === 'current') {
    trace.value = { title: `I${c.axis} step (R, L${c.axis} measurement)`, yLabel: 'Current [A]',
                    data: [c.t_ms, c.setpoint, c.measured] };
  } else if (c.kind === 'speed') {
    trace.value = { title: 'speed step (inertia measurement)', yLabel: 'Speed [rpm]', data: [c.t_ms, c.reference, c.measured] };
  } else if (c.axis === 'b' && c.alpha) {
    trace.value = { title: c.title ?? 'back-EMF with zero current after the I-f drag', yLabel: 'Voltage [V]',
                    data: [c.t_ms, c.alpha, c.beta] };
  } else if (c.axis === 'e' && c.alpha) {
    trace.value = { title: 'estimated back-EMF (BEMF constant measurement)', yLabel: 'Voltage [V]',
                    data: [c.t_ms, c.alpha, c.beta] };
  } else if (c.kind === 'friction') {
    friction.value = c;
  }
});
