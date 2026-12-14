// GUI self-test against the simulator: clicks the real buttons and checks the result
//   npm run selftest        (= electron . --sim --selftest; exit code 1 when a check fails)
import { app } from './lib/state.svelte.js';
import { cl, last, piChanged } from './tabs/currentLoop.svelte.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function until(cond, ms = 30000) {
  const t0 = Date.now();
  while (!cond()) {
    if (Date.now() - t0 > ms) return false;
    await sleep(50);
  }
  return true;
}

const button = (text) => [...document.querySelectorAll('button')].find((b) => b.textContent.trim().startsWith(text));
const logged = (text, from) => app.log.slice(from).some((l) => l.text.startsWith(text));

export async function selftest() {
  const out = [];
  const check = (cond, text) => out.push(`${cond ? 'ok  ' : 'FAIL'}  ${text}`);
  const click = async (text, doneLog, ms) => {
    const b = button(text);
    if (!b || b.disabled) { check(false, `button "${text}" ${b ? 'is disabled' : 'not found'}`); return false; }
    const from = app.log.length;
    b.click();
    return doneLog ? until(() => logged(doneLog, from) && !app.busy, ms) : true;
  };

  check(button('Capture step response').disabled, 'test buttons disabled before connect');
  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(await until(() => app.status.tone === 'good', 5000), `status poll: ${app.status.text}`);
  check(!button('Capture step response').disabled, 'test buttons enabled after connect');

  const before = last.value;
  check(await click('Capture step response', 'capture done'), 'capture');
  check(last.value !== before && last.value?.measured?.length > 100, `capture plotted (${last.value?.measured?.length} samples)`);
  check(document.querySelector('.metrics')?.textContent.includes('rise 10-90'), 'step metrics shown');

  await click('Live');
  check(await until(() => app.live), 'live mode on');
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
  return out;
}
