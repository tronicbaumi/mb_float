// self-test of the Current loop tab (src/selftest.js)
import { cl, last, piChanged, capture } from './currentLoop.svelte.js';
import { connect } from '../lib/state.svelte.js';

export default async function selftest(t) {
  const { app, check, click, button, until, sleep } = t;
  await t.scope('tune', 'current');
  check(button('Capture step response').disabled, 'test buttons disabled before connect');
  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(await until(() => app.status.tone === 'good', 5000), `status poll: ${app.status.text}`);
  check(!button('Capture step response').disabled, 'test buttons enabled after connect');

  const before = last.value;
  check(await click('Capture step response', 'capture done'), 'capture');
  check(last.value !== before && last.value?.measured?.length > 100, `capture plotted (${last.value?.measured?.length} samples)`);
  check(document.querySelector('[data-tab="current"] .metrics')?.textContent.includes('rise 10-90'), 'step metrics shown');

  await click('Live');
  check(await until(() => app.live === 'i'), 'live mode on');
  check(button('Capture step response').disabled && !button('Live').disabled, 'only Live / STOP while live');
  const n0 = last.value;
  cl.kp.d = 0.3;
  piChanged();
  await sleep(2000);
  check(last.value !== n0, 'live captures arrive');
  await click('Live');
  check(await until(() => !app.live && !app.busy), 'live mode off');
  cl.kp.d = 0;
  check(await click('Read from target', ''), 'read gains');
  check(await until(() => Math.abs(cl.kp.d - 0.3) < 1e-6, 5000), `the live edit reached the target (Kp_d ${cl.kp.d})`);

  check(await click('Auto-tune selected axis', 'auto-tune finished', 120000), 'auto-tune Id');
  check(Math.abs(cl.kp.d - 0.3) > 1e-4, `auto-tune result shown (Kp_d ${cl.kp.d})`);

  await click('STOP');
  check(await until(() => app.log.some((l) => l.text === 'safe state applied'), 10000), 'STOP -> safe state');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
}

export async function demo(t) {
  await t.scope('tune', 'current');
  if (!(await connect())) return;
  await capture();
}
