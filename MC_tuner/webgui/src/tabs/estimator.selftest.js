// self-test of the Rotor position > Sensorless estimator tab (src/selftest.js): read / write / revert, R and L from the
// current loop, capture, live (edits reach the target), flux calibration, PLL filter tune, STOP
import { connect } from '../lib/state.svelte.js';
import { cl } from './currentLoop.svelte.js';
import { captureEst, est, estChanged, lastEst } from './estimator.svelte.js';

export default async function selftest(t) {
  const { app, check, click, button, until, sleep } = t;
  const root = await t.scope('rotor', 'est');
  check(button('Capture diagnostics').disabled && button('Write to target').disabled, 'buttons disabled before connect');
  check(root.textContent.includes('has no run-time estimator parameters'), 'status: no estimator parameters before connect');
  est.flux = 1.0;
  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(await until(() => Math.abs(est.flux - 9.2823) < 1e-9, 3000), `parameters of the target shown (flux ${est.flux} mV*s)`);
  check(root.textContent.includes('Run-time estimator parameters: available'), 'status: parameters available');
  check(!button('Write to target').disabled && !button('Auto-tune PLL filters').disabled, 'write buttons enabled');

  est.kvel = 500;
  check(await click('Write to target', 'estimator parameters written'), 'write');
  est.kvel = 50;
  await click('Read from target');
  check(await until(() => est.kvel === 500 && !app.busy, 5000), `read back: speed filter pole ${est.kvel} rad/s`);
  check(await click('Revert to initial', 'estimator parameters written'), 'revert');
  check(est.kvel === 456.5, `revert: speed filter pole ${est.kvel} rad/s`);

  const rs0 = est.rs, l00 = est.l0;
  cl.r = 0.25;
  await click('Use R and L');
  check(est.rs === 0.25 && est.l0 === Number((0.5 * (cl.ld + cl.lq)).toFixed(2)) && t.logged('estimator Rs = 0.2500 ohm'),
        `R and L from the current loop: Rs ${est.rs} ohm, L0 ${est.l0} uH`);
  est.rs = rs0;
  est.l0 = l00;
  cl.r = 0.241;

  const before = lastEst.value;
  check(await click('Capture diagnostics', 'diagnostics done', 60000), 'capture diagnostics');
  const c = lastEst.value;
  check(c !== before && c?.angle?.length > 100 && c.true_rpm > 0, `capture plotted (${c?.angle?.length} samples, true ${c?.true_rpm?.toFixed(0)} rpm)`);
  check(root.querySelector('.metrics')?.textContent.includes('true speed'), 'diagnostics text shown');

  await click('Live diagnostics');
  check(await until(() => app.live === 'e', 5000), 'live mode on');
  check(button('Capture diagnostics').disabled && !button('Live diagnostics').disabled, 'only Live / STOP while live');
  await sleep(1500);
  const n0 = lastEst.value;
  est.kesdq = 800;
  estChanged();
  await sleep(2500);
  check(lastEst.value !== n0 && t.logged('live: estimator parameters written'), 'live captures arrive, the edit is written');
  await click('Live diagnostics');
  check(await until(() => !app.live && !app.busy, 15000), 'live mode off');
  est.kesdq = 100;
  await click('Read from target');
  check(await until(() => est.kesdq === 800 && !app.busy, 5000), `the live edit reached the target (e_dq pole ${est.kesdq})`);
  await click('Revert to initial', 'estimator parameters written');

  check(await click('Calibrate flux linkage', 'flux calibration finished', 120000), 'flux calibration');
  check(Math.abs(est.flux - 9.2823) > 0.05, `flux calibrated: ${est.flux} mV*s`);
  check(await click('Auto-tune PLL filters', 'PLL filter scan finished', 120000), 'PLL filter tune');
  check(root.querySelector('.metrics')?.textContent.includes('PLL filter scan'), 'PLL scan table shown');

  await click('STOP');
  check(await until(() => app.log.some((l) => l.text === 'safe state applied'), 10000), 'STOP -> safe state');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
  check(button('Capture diagnostics').disabled, 'buttons disabled after disconnect');
}

export async function demo(t) {
  await t.scope('rotor', 'est');
  if (!(await connect())) return;
  await captureEst();
}
