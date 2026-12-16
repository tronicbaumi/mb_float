// self-test of the pyX2Cscope tab against the simulator (src/selftest.js runs it; --only x2c)
import { call } from '../lib/engine.js';
import { connect } from '../lib/state.svelte.js';
import {
  addChan, addWatch, applyFilter, cursorToggle, exportCsv, formatValue, loadSetup, parseValue, raw, removeChan, removeWatch,
  saveSetup, scopeInfo, scopeStart, scopeStop, selectedNames, tmpDir, trendSamples, treeClick, visibleRows, xs,
} from './x2c.svelte.js';

const KP_D = 'mcf.ctl.piD.kp', KI_D = 'mcf.ctl.piD.ki', VDC = 'mcf.meas.vdc', I_D = 'mcf.meas.idq.d', STATE = 'mcf.sys.state';

export default async function selftest(t) {
  const { app, check, click, until, sleep } = t;
  const root = await t.scope('x2c');
  const q = (sel) => root.querySelector(sel);
  const rowEl = (name) => [...root.querySelectorAll('.watch tbody tr')].find((tr) => tr.querySelector('td')?.title === name);
  const cellText = (name, col) => rowEl(name)?.querySelectorAll('td')[col]?.textContent.trim() ?? '';
  const setInput = (el, v) => { el.value = v; el.dispatchEvent(new Event('change', { bubbles: true })); };

  // ---- pure helpers (the same cases as test_gui_x2c_sim.py)
  const row = { scale: 2, offset: 1, fmt: 'auto', desc: { integer: false, enum: {} } };
  const irow = { scale: 1, offset: 0, fmt: 'hex', desc: { integer: true, bits: 16, enum: { A: 0, B: 3 }, lo: -32768, hi: 32767 } };
  let rangeOk = false;
  try { parseValue('40000', { ...irow, fmt: 'auto' }); } catch (e) { rangeOk = /outside the range/.test(e.message); }
  check(formatValue(1.5, row) === '4' && Math.abs(parseValue('4', row) - 1.5) < 1e-12 && formatValue(-1, irow) === '0xFFFF'
        && formatValue(3, { ...irow, fmt: 'auto' }) === 'B (3)' && parseValue('B', irow) === 3 && parseValue('0x10', irow) === 16
        && formatValue(1234567.0, row) === '2.46914e+06' && rangeOk, 'format / parse helpers');

  check(q('.mode')?.textContent.includes('not connected'), 'not connected shown');
  removeWatch(true);
  removeChan(true);

  // ---- connect (tuner connection, simulator)
  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(await until(() => xs.sess?.mode === 'shared', 5000), 'the tab uses the tuner connection');
  check(raw.tree.names.length > 50 && /^\d+ of \d+ variables$/.test(xs.count), `variable list filled (${xs.count})`);
  const top = visibleRows().filter((r) => r.depth === 0).map((r) => r.n.label);
  check(top.length > 0 && top.length < 10 && top.includes('mcf'), `tree: structures folded into top entries (${top})`);

  // ---- filter
  const filt = q('.vars input[type=search]');
  filt.value = 'piD.k';
  filt.dispatchEvent(new Event('input', { bubbles: true }));
  await sleep(400);
  check(xs.nmatch === 2 && root.querySelector(`.tree [title="${KP_D}"]`) && xs.count === `2 of ${raw.tree.names.length} variables`,
        `filter (${xs.count}, parents unfolded)`);
  xs.filter = 'mcf.ctl.pi*.kp';
  applyFilter();
  check(xs.nmatch >= 2, `wildcard filter (${xs.nmatch} matches)`);
  xs.filter = '';
  applyFilter();
  treeClick('mcf.ctl.piD');
  const sel = selectedNames();
  check(sel.includes(KP_D) && sel.includes(KI_D) && sel.every((n) => n.startsWith('mcf.ctl.piD.')), 'a selected structure gives its variables');

  // ---- watch
  treeClick(KP_D);
  await click('Add to watch');
  for (const n of [STATE, VDC, I_D, KP_D]) addWatch(n);  // KP_D again: ignored
  check(xs.rows.length === 4, `watch rows (${xs.rows.length})`);
  check(await until(() => xs.rows.every((r) => r.got), 5000), 'values read');
  await sleep(100);
  check(Math.abs(Number(cellText(VDC, 2)) - 24) < 1, `Vdc shown (${cellText(VDC, 2)})`);
  check(cellText(STATE, 1) === 'int (sim)', `type shown (${cellText(STATE, 1)})`);
  setInput(rowEl(VDC).querySelectorAll('td')[4].querySelector('input'), '1000');
  setInput(rowEl(VDC).querySelectorAll('td')[3].querySelector('input'), 'mV');
  await sleep(600);
  check(Math.abs(Number(cellText(VDC, 2)) - 24000) < 1000, `scale applied (${cellText(VDC, 2)} mV)`);
  const from = app.log.length;
  const setv = rowEl(KP_D).querySelector('input.setv');
  setv.value = '0.4321';
  setv.dispatchEvent(new Event('input', { bubbles: true }));
  setv.dispatchEvent(new Event('change', { bubbles: true }));
  check(await until(() => cellText(KP_D, 2) === '0.4321', 5000), 'write: written value read back');
  check(t.logged(`pyX2Cscope: ${KP_D} = 0.4321`, from), 'write logged');
  const g = await call('gains.read');
  check(Math.abs(g.kp_d - 0.4321) < 1e-9, `the tuner sees the written value (Kp_d ${g.kp_d})`);
  const v0 = cellText(I_D, 2);
  check(await until(() => cellText(I_D, 2) !== v0, 3000), `live refresh changes the value (${v0} -> ${cellText(I_D, 2)})`);
  const idRow = xs.rows.find((r) => r.name === I_D);
  idRow.trend = true;
  const n0 = trendSamples(idRow.id);
  await sleep(1500);
  check(trendSamples(idRow.id) - n0 >= 3, `trend samples (${trendSamples(idRow.id) - n0})`);

  // ---- scope: 2 channels
  addChan(I_D);
  addChan(VDC, false, { gain: 2 });
  await sleep(100);
  check(xs.chans.length === 2 && root.querySelectorAll('.scope select')[0].options.length === 3, 'channels, trigger sources');
  const last0 = raw.last;
  await click('Single');
  check(await until(() => xs.scope === 'idle' && raw.last && raw.last !== last0, 10000), 'single capture');
  const L = raw.last;
  check(L && L.t.length > 100 && Object.keys(L.data).length === 2 && L.data[VDC].length === L.t.length,
        `capture data (${L?.t.length} samples, 2 channels)`);
  const sample = root.querySelector('.sample')?.textContent ?? '';
  check(sample.startsWith('50 us') && sample.includes('record'), `sample time shown (${sample})`);
  cursorToggle(true);
  await sleep(150);
  check((root.querySelector('.curtext')?.textContent ?? '').includes('dt'), 'cursor read-out');
  {                                                      // drag cursor A to the middle of the record
    const over = root.querySelector('.scope .u-over');
    const r = over.getBoundingClientRect();
    const t0 = L.t[0] * 1e3, t1 = L.t[L.t.length - 1] * 1e3;
    const px = r.left + ((xs.cur[0] - t0) / (t1 - t0)) * r.width;
    const a0 = xs.cur[0];
    const opt = (x) => ({ bubbles: true, clientX: x, clientY: r.top + r.height / 2 });
    over.dispatchEvent(new MouseEvent('mousedown', opt(px)));
    window.dispatchEvent(new MouseEvent('mousemove', opt(r.left + r.width / 2)));
    window.dispatchEvent(new MouseEvent('mouseup', opt(r.left + r.width / 2)));
    await sleep(100);
    const mid = (t0 + t1) / 2;
    check(Math.abs(xs.cur[0] - mid) < 0.05 * (t1 - t0) && xs.cur[0] !== a0, `cursor A dragged (${a0.toFixed(2)} -> ${xs.cur[0].toFixed(2)} ms)`);
  }
  xs.trig = 'mcf.meas.idq.d';
  xs.pre = 25;
  const c0 = scopeInfo.captures;
  await click('Run');
  check(await until(() => scopeInfo.captures - c0 >= 3, 8000), `continuous captures (${scopeInfo.captures - c0})`);
  check(raw.last.t[0] < 0, 'pre-trigger on the time axis');
  await click('Stop');
  await sleep(300);
  check(xs.scope === 'idle', 'scope stopped');

  // ---- set-up save / load (temporary file), CSV export
  const tmp = await tmpDir();
  const path = `${tmp}\\mc_tuner_x2c_selftest_${Date.now()}.json`;
  check(await saveSetup(path), 'set-up saved');
  removeWatch(true);
  removeChan(true);
  check(await loadSetup(path), 'set-up loaded');
  const vrow = xs.rows.find((r) => r.name === VDC);
  check(xs.rows.length === 4 && vrow?.scale === 1000 && vrow?.unit === 'mV' && xs.chans.length === 2
        && xs.chans[1].gain === 2 && xs.trig === I_D && xs.pre === 25, 'set-up restored');
  const csv = `${tmp}\\mc_tuner_x2c_selftest_${Date.now()}.csv`;
  const f2 = app.log.length;
  check(await exportCsv(csv) && t.logged('pyX2Cscope: capture exported to', f2), 'CSV export');

  // ---- a tuner job while the scope runs: the tab pauses, the scope continues afterwards
  scopeStart(true);
  await sleep(500);
  const g2 = await call('gains.read');
  const c1 = scopeInfo.captures;
  check(g2 && (await until(() => scopeInfo.captures - c1 >= 2, 8000)), 'scope continues after a tuner job');
  scopeStop();

  // leave nothing that polls the board for the next tests
  removeWatch(true);
  removeChan(true);
  cursorToggle(false);
  await click('Disconnect');
  check(await until(() => !app.connected && xs.sess === null, 10000), 'disconnected, the tab follows');
}

export async function demo(t) {
  await t.scope('x2c');
  if (!(await connect())) return;
  await t.until(() => xs.sess !== null, 5000);
  removeWatch(true);
  removeChan(true);
  for (const n of [STATE, VDC, I_D, KP_D, KI_D]) addWatch(n);
  xs.filter = 'piD';
  applyFilter();
  addChan(I_D);
  addChan(VDC, false, { gain: 0.05 });
  xs.trig = I_D;
  scopeStart(false);
  await t.until(() => xs.scope === 'idle' && raw.last, 10000);
  cursorToggle(true);
}
