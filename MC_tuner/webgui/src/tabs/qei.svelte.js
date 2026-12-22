// Rotor position > Encoder (QEI): state and actions (the page is Qei.svelte; PyQt: _build_qei_page / do_qei)
import { call } from '../lib/engine.js';
import { app, log, onExportCtx, onLoad, onSave } from '../lib/state.svelte.js';
import { nav } from '../lib/nav.svelte.js';
import { confirmBox } from '../lib/dialog.svelte.js';
import { rotor } from './rotor.svelte.js';

export const qe = $state({
  lines: 1000,                   // lines per revolution (the decoder counts 4 x lines)
  swap: false, index: false,
  win: 100,                      // speed window [50 us cycles]
  filt: 0.4,                     // speed low-pass coefficient
  live: 'not connected',
  ical: 3.0, rate: 4.0,
  reuse: false,
  cal: null,                     // [zero count, direction] of the last calibration (settings key qei.cal)
  calText: 'no calibration yet',
  control: 'torque',
  iq: 1.0, speed: 300, hold: 0.5, run: 1.5, maxrpm: 1000, slew: 100, off: 0.0,
  posEn: false, posKp: 10, posKi: 0, posKd: 0, posVmax: 500, posStep: 90,
  status: '', statusTone: '',
  metrics: null,
  running: false,
});

class LastCapture { value = $state.raw(null); }
export const qeiCap = new LastCapture();

export const qeiStartSelected = () => rotor.sel === 'qei';
export const qeiSupported = () => !!(app.connected && app.firmware?.qei);
export const cprText = () => { const cpr = 4 * qe.lines; return `${cpr}` + (cpr <= 65535 ? '' : ' (max 65535)'); };

export function qeiParams() {
  const reuse = qe.reuse && qe.cal != null;
  return {
    lines: qe.lines, control: qe.control, iq: qe.iq, speed_rpm: qe.speed, max_rpm: qe.maxrpm, i_slew: qe.slew,
    cal_current: qe.ical, cal_rate: qe.rate, calibrate: !reuse, zero: reuse ? qe.cal[0] : null, dir: reuse ? qe.cal[1] : 1,
    swap_ab: qe.swap, use_index: qe.index, speed_cycles: qe.win, speed_filt: qe.filt, offset_deg: qe.off,
    pos_loop: qe.posEn, pos_kp: qe.posKp, pos_ki: qe.posKi, pos_kd: qe.posKd, pos_speed_max: qe.posVmax, pos_step_deg: qe.posStep, t_hold: qe.hold, t_run: qe.run,
  };
}

const f = (v, d) => (v == null ? 'nan' : Number(v).toFixed(d));

/** on_qei_result of the Qt GUI */
export function showQeiResult(r) {
  qe.cal = [r.zero, r.dir];
  qe.calText = `zero count ${r.zero}, direction ${r.dir >= 0 ? '+' : '-'}, counts per electrical rev. ${f(r.ratio * 100, 0)} % of expected`;
  qeiCap.value = r.cap ?? null;
  const okRatio = r.ratio != null && r.ratio >= 0.85 && r.ratio <= 1.15;
  const rows = [
    { label: 'Zero count', value: `${r.zero}`, ok: true },
    { label: 'Counting direction', value: r.dir >= 0 ? '+' : '-', ok: true },
    { label: 'Counts per electrical rev.', value: `${f(r.ratio * 100, 0)} % of expected`, ok: okRatio },
  ];
  if (r.cap) {
    rows.push({ label: 'Torque current reached', value: `${f(r.iq_end, 2)} A`, ok: true },
              { label: 'Speed at the end', value: `${f(r.rpm_end, 0)} rpm`, ok: true },
              { label: 'd current (rms)', value: `${f(r.id_rms, 2)} A`, ok: r.id_rms != null && r.id_rms < 1.0 },
              { label: 'Speed ripple', value: `${f(r.speed_ripple_pct, 1)} %`,
                ok: r.speed_ripple_pct != null && r.speed_ripple_pct < 15.0 });
    if (r.pos_error_deg != null) {
      const e = r.pos_error_deg;
      rows.push({ label: 'Position at the end', value: `${f(r.pos_final, 1)} deg (error ${e >= 0 ? '+' : ''}${e.toFixed(1)} deg)`,
                  ok: Math.abs(e) < 3.0 },
                { label: 'Overshoot', value: `${f(r.pos_overshoot_pct, 1)} %`,
                  ok: r.pos_overshoot_pct != null && r.pos_overshoot_pct < 10.0 });
    }
  }
  qe.metrics = rows;
  qe.status = okRatio ? 'done' : 'unusual counts per electrical revolution: check lines and pole pairs';
  qe.statusTone = okRatio ? '' : 'warn';
}

// --------------------------------------------------------------------------------------- actions
/** do_qei(full) of the Qt GUI */
export async function runQei(full) {
  if (!qeiSupported()) return;
  const qp = qeiParams();
  if (4 * qp.lines > 65535) { log('the decoder counts at most 65535 per revolution: reduce the lines per revolution'); return; }
  if (app.firmware?.sim) { log('the encoder needs the real board (the simulator has none)'); return; }
  const what = full
    ? 'then the motor gets ' + (qp.pos_loop ? `a position step of ${qp.pos_step_deg.toFixed(0)} deg (at most ${qp.pos_speed_max.toFixed(0)} rpm)`
      : qp.control === 'torque' ? `torque current iq = ${qp.iq.toFixed(1)} A`
                                                         : `a speed command of ${qp.speed_rpm.toFixed(0)} rpm`)
    : 'no torque follows';
  const text = (qp.calibrate
    ? `The rotor is aligned with ${qp.cal_current.toFixed(1)} A and the field is turned a quarter electrical revolution `
      + 'forward and back (the shaft moves slightly), '
    : 'The stored zero is used, ') + `${what}.\n\nThe shaft must be free to turn. Continue?`;
  if (!(await confirmBox('Encoder test', text))) return;
  qe.status = 'running ...';
  qe.statusTone = '';
  qe.running = true;
  try {
    showQeiResult(await call('qei.run', { full, qp }));
  } catch (e) {
    if (!e.logged) log(e.message, 'error');
    qe.status = e.message;
    qe.statusTone = 'bad';
  } finally {
    qe.running = false;
  }
}

// live position count / index capture every 300 ms while the tab is shown (_qei_poll)
let polling = false;
setInterval(async () => {
  if (!app.connected) { qe.live = 'not connected'; return; }
  if (polling || !qeiSupported() || app.busy || nav.main !== 'rotor' || nav.rotor !== 'qei') return;
  polling = true;
  try {
    const m = await call('qei.monitor');
    if (m) qe.live = m.text;
  } catch { /* the next poll */ } finally { polling = false; }
}, 300);

// --------------------------------------------------------------------------------------- settings, export
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** the settings key "qei" (_load_settings of the Qt GUI) */
export function loadQei(s) {
  const q = s && typeof s.qei === 'object' && s.qei ? s.qei : {};
  if (Number.isInteger(q.lines)) qe.lines = clamp(q.lines, 1, 16383);
  if ('swap' in q) qe.swap = !!q.swap;
  if (typeof q.offset_deg === 'number') qe.off = clamp(q.offset_deg, -60, 60);
  if (typeof q.filt === 'number') qe.filt = clamp(q.filt, 0.02, 1.0);
  if (typeof q.ical === 'number') qe.ical = clamp(q.ical, 0.3, 5);
  if (Number.isInteger(q.win)) qe.win = clamp(q.win, 4, 2000);
  if ('pos_en' in q) qe.posEn = !!q.pos_en;
  if (typeof q.pos_kp === 'number') qe.posKp = clamp(q.pos_kp, 0.1, 200);
  if (typeof q.pos_ki === 'number') qe.posKi = clamp(q.pos_ki, 0, 5000);
  if (typeof q.pos_kd === 'number') qe.posKd = clamp(q.pos_kd, 0, 5);
  if (typeof q.pos_vmax === 'number') qe.posVmax = clamp(q.pos_vmax, 1, 20000);
  const cal = q.cal;
  if (Array.isArray(cal) && cal.length === 2 && [1, -1].includes(Math.trunc(Number(cal[1])))) {
    // the direction stays valid; the zero is found again after power-up
    qe.cal = [Math.trunc(Number(cal[0])), Math.trunc(Number(cal[1]))];
    qe.calText = `calibration of an earlier session (settings): zero count ${qe.cal[0]}, direction ${qe.cal[1] >= 0 ? '+' : '-'}`;
  }
}
onLoad(loadQei);

/** the settings key "qei": _settings of the Qt GUI + the position loop (pos_*) */
export function qeiSettings() {
  return {
    cal: qe.cal ? [Math.trunc(qe.cal[0]), Math.trunc(qe.cal[1])] : null, lines: qe.lines, swap: qe.swap,
    offset_deg: qe.off, win: qe.win, filt: qe.filt, ical: qe.ical,
    pos_en: qe.posEn, pos_kp: qe.posKp, pos_ki: qe.posKi, pos_kd: qe.posKd, pos_vmax: qe.posVmax,
  };
}
onSave(() => ({ qei: qeiSettings() }));
// the firmware export: same shape as the settings key (srv_sensors.export_rows_qei / export_check_qei)
onExportCtx(() => ({ qei: qeiSettings() }));
