// self-test of the Speed loop tab against the simulator (src/selftest.js; electron . --sim --selftest --only speed)
import { captureSpeed, lastSpeed, speed, speedPiChanged } from './speed.svelte.js';
import { connect } from '../lib/state.svelte.js';

export default async function selftest(t) {
  const { app, check, click, button, until, sleep, logged } = t;
  await t.scope('tune', 'speed');
  check(button('Capture step response').disabled && button('Auto-tune speed loop').disabled, 'test buttons disabled before connect');
  check(await until(() => speed.sug && speed.base === speed.sug.base_rpm, 5000), `auto test speed: ${speed.base} rpm`);
  speed.kp = 0;
  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(speed.kp > 0 && speed.gainsAtConnect?.kp_w === speed.kp, `speed gains shown after connect: Kp ${speed.kp}`);
  check(!button('Capture step response').disabled, 'test buttons enabled after connect');

  const before = lastSpeed.value;
  check(await click('Capture step response', 'capture done, motor stopped', 120000), 'capture');
  const c = lastSpeed.value;
  check(c !== before && c?.measured?.length > 50 && c.iq?.length === c.measured.length, `capture plotted (${c?.measured?.length} samples)`);
  const metrics = () => document.querySelector('[data-tab="speed"] .metrics')?.textContent ?? '';
  check(metrics().includes('rise 10-90') && metrics().includes('identified a ='), 'step metrics + plant shown');
  check(c?.ident?.ok && Math.abs(speed.a - Math.round(c.ident.a)) < 1 && speed.jText.includes('rotor inertia'),
        `plant model from the capture: a ${speed.a}, ${speed.jText}`);

  const kp0 = speed.kp;
  check(await click('Auto-tune speed loop', 'speed auto-tune finished', 180000), 'auto-tune');
  check(Math.abs(speed.kp - kp0) > 1e-6, `auto-tune result shown (Kp ${speed.kp})`);

  await click('Live');
  check(await until(() => app.live === 'w'), 'live mode on');
  check(button('Capture step response').disabled && !button('Live').disabled, 'only Live / STOP while live');
  const from = app.log.length;
  await sleep(1500);
  speed.kp = 0.016;
  speedPiChanged();
  const n0 = lastSpeed.value;
  check(await until(() => logged('live: wrote speed', from), 15000), 'live: the edit was written');
  await sleep(1500);
  check(lastSpeed.value !== n0, 'live captures arrive');
  await click('Live');
  check(await until(() => !app.live && !app.busy, 30000), 'live mode off');
  speed.kp = 0;
  await click('Read from target');
  check(await until(() => Math.abs(speed.kp - 0.016) < 1e-9, 5000), `read: the live edit is on the target (Kp ${speed.kp})`);

  speed.kp = 0.0123; speed.ki = 0.2;
  check(await click('Write to target', 'speed gains written'), 'write');
  speed.a = 7400; speed.bw = 15; speed.ratio = 6;
  check(await click('Design speed PI', 'designed speed PI'), 'design');
  check(Math.abs(speed.kp - (2 * Math.PI * 15) / 7400) < 1e-6, `designed Kp ${speed.kp}`);
  check(await click('Revert to initial', 'speed gains written'), 'revert');
  check(Math.abs(speed.kp - speed.gainsAtConnect.kp_w) < 1e-9, `reverted to Kp ${speed.kp}`);

  await click('STOP');
  check(await until(() => app.log.some((l) => l.text === 'safe state applied'), 10000), 'STOP -> safe state');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
}

export async function demo(t) {
  await t.scope('tune', 'speed');
  if (!(await connect())) return;
  await captureSpeed();
}
