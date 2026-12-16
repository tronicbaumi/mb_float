// HFI (standstill) tab: state and actions (the page is Hfi.svelte); MC_tuner.py: _build_hfi_page, hfi_params, do_hfi*
// The Enable checkbox is rotor.hfiEn (rotor.svelte.js: it is the 'hfi' choice of the Selection tab).
import { call, on } from '../lib/engine.js';
import { confirmBox } from '../lib/dialog.svelte.js';
import { app, job, log, motor, motorParams, onExportCtx, onLoad, onSave } from '../lib/state.svelte.js';
import { cl } from './currentLoop.svelte.js';
import { rotor } from './rotor.svelte.js';

export const hfi = $state({
  pct: 20,                       // run with HFI up to this percentage of the nominal speed (settings key hfi_pct)
  // injection and observer
  mode: 0,                       // 0 square wave at half the PWM frequency, 1 sine
  vh: 4.8, fh: 3000, bw: 20, zeta: 1.0, cs: 0.0,
  // test
  control: 'torque',             // 'torque' | 'speed'
  iq: 1.2, speed: 200, hold: 0.12, run: 0.13, maxrpm: 600, slew: 200,
  // initial position (voltage pulses)
  init: true, theta0: 0, pv: 3.4, pn: 2, polv: 5.2, poln: 5, imax: 8.0, pinv: false,
  // status line of the Actions group: {text, tone: '' | 'good' | 'warn' | 'bad'}
  status: { text: '', tone: '' },
  running: false,                // an HFI test runs (started from this tab)
});

// the ranges / decimals of the fields (spin boxes of the PyQt GUI)
export const F = {
  pct: { min: 2, max: 60, decimals: 0, step: 1, suffix: ' %' },
  vh: { min: 0.05, max: 20, decimals: 2, step: 0.1, suffix: ' V' },
  fh: { min: 100, max: 8000, decimals: 0, step: 100, suffix: ' Hz' },
  bw: { min: 2, max: 900, decimals: 0, step: 5, suffix: ' Hz' },
  zeta: { min: 0.3, max: 3.0, decimals: 2, step: 0.1, suffix: '' },
  cs: { min: -30, max: 30, decimals: 2, step: 0.1, suffix: ' deg/A' },
  iq: { min: -9, max: 9, decimals: 2, step: 0.1, suffix: ' A' },
  speed: { min: -3000, max: 3000, decimals: 0, step: 50, suffix: ' rpm' },
  hold: { min: 0.1, max: 3, decimals: 2, step: 0.05, suffix: ' s' },
  run: { min: 0.1, max: 3, decimals: 2, step: 0.05, suffix: ' s' },
  maxrpm: { min: 20, max: 20000, decimals: 0, step: 50, suffix: ' rpm' },
  slew: { min: 10, max: 20000, decimals: 0, step: 50, suffix: ' A/s' },
  theta0: { min: -180, max: 180, decimals: 1, step: 5, suffix: ' deg' },
  pv: { min: 0.1, max: 24, decimals: 2, step: 0.1, suffix: ' V' },
  pn: { min: 1, max: 20, decimals: 0, step: 1, suffix: '' },
  polv: { min: 0.1, max: 24, decimals: 2, step: 0.1, suffix: ' V' },
  poln: { min: 1, max: 20, decimals: 0, step: 1, suffix: '' },
  imax: { min: 0.5, max: 20, decimals: 1, step: 0.5, suffix: ' A' },
};
const fit = (key, v) => {
  const f = F[key];
  return Number(Math.min(f.max, Math.max(f.min, v)).toFixed(f.decimals));
};

/** hfi_supported: the firmware on the chip has the HFI test */
export const hfiSupported = () => !!(app.connected && app.firmware && app.firmware.hfi);

/** hfi_target_rpm: speed up to which HFI runs the motor (the selected percentage of the nominal speed) */
export const hfiTargetRpm = () => (hfi.pct / 100) * motor.n;

/** hfi_start_enabled: the IPD + HFI start is selected and possible (spin-up test, firmware export) */
export const hfiStartEnabled = () => !!(rotor.hfiEn && rotor.hfiOk);

/** hfi_params: core.HfiParams (Ld / Lq of the current-loop plant model, H) */
export function hfiParams() {
  const h = hfi;
  return {
    ld: cl.ld * 1e-6, lq: cl.lq * 1e-6, mode: h.mode, vh: h.vh, fh: h.fh, pll_bw_hz: h.bw, zeta: h.zeta,
    init_detect: h.init, theta_init_deg: h.theta0, pulse_v: h.pv, pulse_cycles: h.pn, pol_v: h.polv, pol_cycles: h.poln,
    pulse_imax: h.imax, pol_invert: h.pinv, control: h.control, iq: h.iq, speed_rpm: h.speed, t_hold: h.hold, t_run: h.run,
    cs_deg_per_a: h.cs, max_rpm: h.maxrpm, i_slew: h.slew,
  };
}

// --------------------------------------------------------------------------------------- actions
/** do_hfi_suggest: injection / pulse settings from the motor data */
export async function hfiSuggest() {
  const s = await job('hfi.suggest', { motor: motorParams(), hp: hfiParams() });
  if (!s) return;
  hfi.vh = fit('vh', s.vh);
  hfi.pv = fit('pv', s.pulse_v);
  hfi.pn = fit('pn', s.pulse_cycles);
  hfi.polv = fit('polv', s.pol_v);
  hfi.poln = fit('poln', s.pol_cycles);
  hfi.imax = fit('imax', s.pulse_imax);
  hfi.bw = fit('bw', s.pll_bw_hz);
  hfi.slew = fit('slew', s.i_slew);
}

async function runHfi(method, params) {
  hfi.status = { text: 'running ...', tone: '' };
  hfi.running = true;
  try {
    const r = await call(method, params);
    hfi.status = r.locked ? { text: 'done', tone: '' } : { text: 'observer not locked', tone: 'warn' };
    return r;
  } catch (e) {
    if (!e.logged) log(e.message, 'error');
    hfi.status = { text: e.message, tone: 'bad' };
    return undefined;
  } finally {
    hfi.running = false;
  }
}

/** do_hfi: full = pulses, then the closed loop from standstill (Run HFI test); false: initial position only */
export async function hfiTest(full) {
  if (!app.connected) return;
  if (!rotor.hfiOk) { log('HFI needs Ld and Lq to differ by at least 10 %'); return; }
  const hp = hfiParams();
  if (full && !app.firmware?.sim) {
    const what = hp.control === 'torque' ? `torque current iq = ${hp.iq.toFixed(1)} A` : `speed command ${hp.speed_rpm.toFixed(0)} rpm`;
    const yes = await confirmBox('HFI test', `The rotor is pulsed to find its position, then the motor gets ${what} from standstill.\n\n`
      + 'The shaft must be free of loads that could be damaged, or clamped / braked for a high-torque test. Continue?');
    if (!yes) return;
  }
  return runHfi('hfi.run', { hp, full: !!full, motor: motorParams() });
}

/** do_hfi_spinup: IPD + HFI from standstill to the selected percentage of the nominal speed */
export async function hfiSpinup() {
  if (!app.connected || !hfiStartEnabled()) return;
  const target = hfiTargetRpm();
  if (!app.firmware?.sim) {
    const yes = await confirmBox('HFI spin-up', `The rotor is pulsed to find its position, then the motor is run from standstill to `
      + `${target.toFixed(0)} rpm (${hfi.pct.toFixed(0)} % of the nominal speed) with the injected signal as the only position `
      + 'information.\n\nThe shaft must be free to turn. Continue?');
    if (!yes) return;
  }
  return runHfi('hfi.spinup', { hp: hfiParams(), target_rpm: target, motor: motorParams() });
}

// --------------------------------------------------------------------------------------- engine events
// the last HFI result (event capture kind 'hfi'): the time traces of the last closed-loop test, the pulse scan, the rows
class LastHfi {
  cap = $state.raw(null);        // {t_ms, theta, theta_true, err, err_true, iq, id, rpm, rpm_true}
  scan = $state.raw(null);       // {deg, rise, fit_x, fit_y, det, pol_x, pol_y}
  rows = $state.raw(null);       // [[label, text, ok]]
  locked = $state(false);
}
export const lastHfi = new LastHfi();

on('capture', (c) => {
  if (c.kind !== 'hfi') return;
  if (c.scan) lastHfi.scan = c.scan;
  if (c.failed) return;
  if (c.cap) lastHfi.cap = c.cap;
  lastHfi.rows = c.rows;
  lastHfi.locked = c.locked;
});

// --------------------------------------------------------------------------------------- settings, export
onLoad((s) => {
  if (typeof s.hfi_pct === 'number') hfi.pct = fit('pct', s.hfi_pct);
});
onSave(() => ({ hfi_pct: hfi.pct }));
// the firmware export (engine export_rows_hfi): en / ok / pct and the HfiParams (SI); handover = pct of the nominal speed
onExportCtx(() => ({ hfi: { en: rotor.hfiEn, ok: rotor.hfiOk, pct: hfi.pct, target_rpm: hfiTargetRpm(), params: hfiParams() } }));
