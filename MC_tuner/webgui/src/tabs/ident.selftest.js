// self-test of the Motor identification tab against the simulator (src/selftest.js; electron . --sim --selftest --only ident)
import { cl } from './currentLoop.svelte.js';
import { est } from './estimator.svelte.js';
import { cogging, friction, ident, meas, measure, trace } from './ident.svelte.js';
import { connect } from '../lib/state.svelte.js';
import { closeDialog, dlg } from '../lib/dialog.svelte.js';

const value = (name) => meas.value?.rows?.find((r) => r[0] === name)?.[1];

export default async function selftest(t) {
  const { app, check, click, button, until, sleep } = t;
  const keep = { repeats: ident.repeats, cogTime: ident.cogTime, speeds: ident.speeds };
  await t.scope('tune', 'ident');
  check(await until(() => (meas.value?.rows?.length ?? 0) >= 9, 5000), `results table at start-up: ${meas.value?.rows?.length} rows`);
  check(button('R and L').disabled && button('Measure all').disabled, 'measure buttons disabled before connect');
  await click('Compensation');
  check(await until(() => dlg.open && dlg.text.includes('connect to the board first'), 3000), 'compensation switch: connect first');
  closeDialog(true);
  await sleep(200);

  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(!button('R and L').disabled, 'measure buttons enabled after connect');

  // a wrong speed list: message box, nothing started
  ident.speeds = '100, x';
  await click('Friction and damping');
  check(await until(() => dlg.open && dlg.title === 'Speeds', 3000), 'wrong speed list: message box');
  closeDialog(true);
  await sleep(200);
  check(!app.busy, 'wrong speed list: nothing started');
  ident.speeds = 'auto';

  ident.repeats = 1;
  check(await click('R and L', 'motor identification finished', 120000), 'R and L (rotor locked)');
  check(value('Phase-to-phase resistance') && value('Phase-to-phase resistance') !== 'n/a',
        `R measured: ${value('Phase-to-phase resistance')} ohm`);
  check(/I[dq] step/.test(trace.value?.title ?? ''), `trace: ${trace.value?.title}`);
  check(value('BEMF constant, line-to-line peak') === 'n/a', 'BEMF not measured yet');

  check(await click('Measure all', 'motor identification finished', 240000), 'measure all');
  for (const n of ['BEMF constant, line-to-line peak', 'Inertia', 'Friction (Coulomb)']) {
    check(value(n) && value(n) !== 'n/a', `${n}: ${value(n)}`);
  }
  check((friction.value?.points?.length ?? 0) >= 2 && friction.value?.fit_rpm?.length === 20,
        `friction plot: ${friction.value?.points?.length} points`);
  const rendered = document.querySelector('[data-tab="ident"] .results tbody')?.textContent ?? '';
  check(rendered.includes('Inertia') && rendered.includes('mNm'), 'results table rendered');

  ident.cogTime = 2;
  check(await click('Cogging torque', 'motor identification finished', 180000), 'cogging identification');
  check(cogging.value?.torque_mnm?.length === 720, `cogging torque curve: ${cogging.value?.torque_mnm?.length} points`);
  check(await click('Compare with', '[M] speed ripple peak-to-peak', 180000), 'cogging comparison');
  check(await until(() => !!cogging.value?.on && !!cogging.value?.off, 3000), `ripple curves: ${cogging.value?.title}`);
  check(await click('Compensation', 'cogging compensation on', 10000), 'compensation switch on');
  check(button('Compensation').textContent.includes('ON'), `button: ${button('Compensation').textContent.trim()}`);
  check(await click('Compensation', 'cogging compensation off', 10000), 'compensation switch off');

  cl.r = 1; cl.ld = 1; est.flux = 1;
  await click('Apply to the other tabs');
  const m = meas.value;
  check(Math.abs(cl.r - m.r) < 1e-3 && Math.abs(cl.ld - m.ld * 1e6) < 0.1 && Math.abs(est.flux - m.flux * 1e3) < 1e-3
        && Math.abs(est.l0 - 0.5 * (m.ld + m.lq) * 1e6) < 0.1, `applied: R ${cl.r}, Ld ${cl.ld} uH, flux ${est.flux} mV*s`);

  await click('Clear results');
  check(await until(() => value('Inertia') === 'n/a' && !friction.value, 5000), 'results cleared');

  await click('STOP');
  check(await until(() => app.log.some((l) => l.text === 'safe state applied'), 10000), 'STOP -> safe state');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
  Object.assign(ident, keep);
}

export async function demo(t) {
  await t.scope('tune', 'ident');
  if (!(await connect())) return;
  const r = ident.repeats;
  ident.repeats = 1;
  await measure(['rl', 'bemf', 'friction', 'inertia']);
  ident.repeats = r;
}
