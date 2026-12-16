// Rotor position > Hall sensors: state and actions (the page is Hall.svelte; PyQt: _build_hall_page / do_hall)
import { call, on } from '../lib/engine.js';
import { app, log, onExportCtx, onLoad, onSave } from '../lib/state.svelte.js';
import { nav } from '../lib/nav.svelte.js';
import { confirmBox } from '../lib/dialog.svelte.js';
import { rotor } from './rotor.svelte.js';

export const hl = $state({
  pa: 6, pb: 7, pc: 8,           // Hall inputs (PORT C bit numbers)
  inv: 0,                        // XOR mask on the 3-bit code
  live: 'not connected',
  ical: 3.0, rate: 4.0,          // calibration current [A], field speed [rad/s el]
  reuse: false,
  table: null,                   // [seq[6], edge[6] rad] of the last calibration (settings key hall.table)
  tableNote: 'no calibration yet',
  tableRows: [],                 // [{k, code, edge, span}] the sector table shown
  control: 'torque',             // 'torque' | 'speed'
  iq: 1.0, speed: 300, hold: 0.5, run: 1.5, maxrpm: 1000, slew: 100,
  interp: true, off: 0.0,
  status: '', statusTone: '',    // '' | 'bad' | 'warn'
  metrics: null,                 // [{label, value, ok}] or null (no test yet)
  running: false,
});

// the capture of the last test: raw (big arrays, replaced as a whole)
class LastCapture { value = $state.raw(null); }
export const hallCap = new LastCapture();

export const hallStartSelected = () => rotor.sel === 'hall';
export const hallSupported = () => !!(app.connected && app.firmware?.hall);

/** the firmware's check of a sector table (fw_export.hall_table_ok): codes 1 ... 6, sector widths 0.4 ... 1.9 rad */
export function hallTableOk(seq, edge) {
  if (!Array.isArray(seq) || !Array.isArray(edge) || seq.length !== 6 || edge.length !== 6) return false;
  const codes = seq.map((v) => Math.round(Number(v))).sort((a, b) => a - b);
  if (codes.join(',') !== '1,2,3,4,5,6') return false;
  const tau = 2 * Math.PI;
  for (let k = 0; k < 6; k++) {
    const w = ((((Number(edge[(k + 1) % 6]) - Number(edge[k])) % tau) + tau) % tau);
    if (!(w >= 0.4 && w <= 1.9)) return false;
  }
  return true;
}

const deg = (r) => (r * 180) / Math.PI;

/** sector table rows from (seq, edge deg, span deg) - _hall_show_table of the Qt GUI */
function showTable(seq, edgeDeg, spanDeg) {
  hl.tableRows = seq.map((c, k) => ({ k, code: Number(c).toString(2).padStart(3, '0'), edge: edgeDeg[k], span: spanDeg[k] }));
}

function tableFromRad(tab) {
  const e = tab[1].map(deg);
  showTable(tab[0], e, e.map((v, k) => ((((e[(k + 1) % 6] - v) % 360) + 360) % 360)));
}

export function hallParams() {
  const reuse = hl.reuse && hl.table != null;
  return {
    control: hl.control, iq: hl.iq, speed_rpm: hl.speed, max_rpm: hl.maxrpm, i_slew: hl.slew, cal_current: hl.ical,
    cal_rate: hl.rate, calibrate: !reuse, table: reuse ? $state.snapshot(hl.table) : null, interp: hl.interp,
    offset_deg: hl.off, pin_a: hl.pa, pin_b: hl.pb, pin_c: hl.pc, invert: hl.inv, t_hold: hl.hold, t_run: hl.run,
  };
}

/** on_hall_result of the Qt GUI: table, plots, metrics */
export function showHallResult(r) {
  hl.table = r.table ?? null;
  hl.tableNote = '';
  showTable(r.seq, r.edge_deg, r.span_deg);
  hallCap.value = r.cap ?? null;
  const worst = r.span_deg.length ? Math.max(...r.span_deg.map((s) => Math.abs(s - 60))) : NaN;
  const f = (v, d) => (v == null ? 'nan' : Number(v).toFixed(d));
  const rows = [
    { label: 'Hall sequence (rising angle)', value: r.seq.map((c) => Number(c).toString(2).padStart(3, '0')).join(' '),
      ok: new Set(r.seq).size === 6 },
    { label: 'Sector widths (ideal 60 deg)', value: r.span_deg.map((s) => s.toFixed(0)).join(', '), ok: worst < 15 },
    { label: 'Worst deviation', value: `${f(worst, 1)} deg`, ok: worst < 15 },
  ];
  if (r.cap) {
    rows.push({ label: 'Torque current reached', value: `${f(r.iq_end, 2)} A`, ok: true },
              { label: 'Speed at the end', value: `${f(r.rpm_end, 0)} rpm`, ok: true },
              { label: 'd current (rms)', value: `${f(r.id_rms, 2)} A`, ok: r.id_rms != null && r.id_rms < 1.0 },
              { label: 'Speed ripple', value: `${f(r.speed_ripple_pct, 1)} %`,
                ok: r.speed_ripple_pct != null && r.speed_ripple_pct < 15.0 });
  }
  hl.metrics = rows;
  const ok = worst < 15;
  hl.status = ok ? 'done' : 'unusual sector widths: check wiring / pins';
  hl.statusTone = ok ? '' : 'warn';
}

// --------------------------------------------------------------------------------------- actions
/** do_hall(full) of the Qt GUI: full = false calibration only; true calibration (or the stored table) + command */
export async function runHall(full) {
  if (!hallSupported()) return;
  const hp = hallParams();
  if (app.firmware?.sim) { log('the Hall sensors need the real board (the simulator has none)'); return; }
  const what = full
    ? 'then the motor gets ' + (hp.control === 'torque' ? `torque current iq = ${hp.iq.toFixed(1)} A`
                                                         : `a speed command of ${hp.speed_rpm.toFixed(0)} rpm`)
    : 'no torque follows';
  const text = (hp.calibrate
    ? `The rotor is aligned with ${hp.cal_current.toFixed(1)} A and the field is turned forward and backward by about two `
      + 'electrical revolutions (the shaft moves), '
    : 'The stored calibration is used, ') + `${what}.\n\nThe shaft must be free to turn. Continue?`;
  if (!(await confirmBox('Hall test', text))) return;
  hl.status = 'running ...';
  hl.statusTone = '';
  hl.running = true;
  try {
    showHallResult(await call('hall.run', { full, hp }));
  } catch (e) {
    if (!e.logged) log(e.message, 'error');
    hl.status = e.message;
    hl.statusTone = 'bad';
  } finally {
    hl.running = false;
  }
}

// a failed run: the part of the sector table that was measured (event of hall.run before its error)
on('capture', (c) => {
  if (c?.kind === 'hall_table') showTable(c.seq, c.edge_deg, c.span_deg);
});

// live Hall code every 300 ms while the tab is shown (_hall_pin_poll)
let polling = false;
setInterval(async () => {
  if (!app.connected) { hl.live = 'not connected'; return; }
  if (polling || !hallSupported() || app.busy || nav.main !== 'rotor' || nav.rotor !== 'hall') return;
  polling = true;
  try {
    const p = await call('hall.pins');
    if (p) hl.live = p.text;
  } catch { /* the next poll */ } finally { polling = false; }
}, 300);

// --------------------------------------------------------------------------------------- settings, export
/** the settings key "hall" (_load_settings of the Qt GUI; the pins are restored here too) */
export function loadHall(s) {
  const h = s && typeof s.hall === 'object' && s.hall ? s.hall : {};
  const tab = h.table;
  if (Array.isArray(tab) && tab.length === 2 && hallTableOk(tab[0], tab[1])) {
    hl.table = [tab[0].map((v) => Math.round(Number(v))), tab[1].map(Number)];
    hl.tableNote = 'sector table of an earlier calibration (settings) - calibrate again after a motor change';
    tableFromRad(hl.table);
  }
  if (Array.isArray(h.pins) && h.pins.length === 3 && h.pins.every((v) => Number.isInteger(v) && v >= 0 && v <= 15)) {
    [hl.pa, hl.pb, hl.pc] = h.pins;
  }
  if (Number.isInteger(h.invert)) hl.inv = Math.min(7, Math.max(0, h.invert));
  if (typeof h.offset_deg === 'number') hl.off = Math.min(60, Math.max(-60, h.offset_deg));
  if ('interp' in h) hl.interp = !!h.interp;
}
onLoad(loadHall);

/** the settings key "hall" exactly as _settings of the Qt GUI */
export function hallSettings() {
  return {
    table: hl.table ? [hl.table[0].map((v) => Math.round(v)), hl.table[1].map(Number)] : null,
    pins: [hl.pa, hl.pb, hl.pc], invert: hl.inv, offset_deg: hl.off, interp: hl.interp,
  };
}
onSave(() => ({ hall: hallSettings() }));
// the firmware export: same shape as the settings key (srv_sensors.export_rows_hall / export_check_hall)
onExportCtx(() => ({ hall: hallSettings() }));
