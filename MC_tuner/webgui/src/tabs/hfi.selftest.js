// self-test of the Rotor position > HFI (standstill) tab (src/selftest.js): saliency rule, suggest, initial position,
// closed-loop test, the Enable checkbox (selection) and the spin-up test, the export context, STOP
import { connect, exportCtx } from '../lib/state.svelte.js';
import { cl } from './currentLoop.svelte.js';
import { rotor, selectRotor } from './rotor.svelte.js';
import { hfi, hfiTest, lastHfi } from './hfi.svelte.js';

export default async function selftest(t) {
  const { app, check, click, button, until, sleep } = t;
  const root = await t.scope('rotor', 'hfi');
  const en = root.querySelector('input[type="checkbox"]');
  selectRotor('est');
  check(button('Run HFI test').disabled && button('Suggest settings').disabled, 'buttons disabled before connect');
  check(root.textContent.includes('HFI can be used') && !en.disabled, `saliency ok for Ld ${cl.ld} / Lq ${cl.lq} uH`);
  const lq0 = cl.lq;
  cl.lq = cl.ld / 0.91;
  await sleep(150);
  check(root.textContent.includes('too little saliency') && en.disabled, 'tab disabled at 9 % difference');
  cl.lq = cl.ld / 0.90 + 0.02;
  await sleep(150);
  check(rotor.hfiOk && !en.disabled, 'usable at 10 % difference');
  cl.lq = lq0;

  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  await until(() => !app.busy, 5000);
  check(!button('Run HFI test').disabled && button('Run spin-up test').disabled,
        'HFI support detected; spin-up disabled while Enable is unchecked');

  check(await click('Suggest settings', 'HFI settings suggested'), 'suggest settings');
  check(await until(() => Math.abs(hfi.vh - 4.78) < 0.02, 2000), `suggested Vh ${hfi.vh} V, scan pulse ${hfi.pv} V`);

  const runTest = async (text) => {
    await click(text);
    await until(() => hfi.running, 3000);
    return until(() => !hfi.running && !app.busy, 60000);
  };
  check(await runTest('Initial position only'), 'initial position only');
  check(hfi.status.text === 'done' && lastHfi.scan?.deg?.length === 12 && lastHfi.rows?.[0]?.[0] === 'Start angle (pulses)',
        `pulse scan shown, status "${hfi.status.text}", start angle ${lastHfi.rows?.[0]?.[1]}`);
  check(await runTest('Run HFI test'), 'closed-loop HFI test');
  check(hfi.status.text === 'done' && lastHfi.cap?.theta_true?.length > 50 && lastHfi.locked
        && root.querySelector('.metrics')?.textContent.includes('observer locked'),
        `observer locked, ${lastHfi.cap?.t_ms?.length} samples`);

  en.click();
  await sleep(100);
  check(rotor.hfiEn && rotor.sel === 'hfi' && !button('Run spin-up test').disabled, 'Enable: selection hfi, spin-up enabled');
  hfi.pct = 15;
  hfi.mode = 1;
  await sleep(100);
  check(root.textContent.includes('= 600 rpm of the nominal 4000 rpm'), 'target speed shown (15 % of 4000 rpm)');
  await click('Suggest settings', 'HFI settings suggested');
  check(await runTest('Run spin-up test'), 'spin-up test');
  const sp = lastHfi.rows?.find((r) => r[0] === 'Spin-up target');
  check(hfi.status.text === 'done' && sp && sp[2], `spin-up: ${sp?.[1]} (status "${hfi.status.text}")`);
  const x = exportCtx().hfi;
  check(x.en && x.ok && x.pct === 15 && x.params.mode === 1 && Math.abs(x.params.ld - cl.ld * 1e-6) < 1e-12, 'export context of the HFI start');

  en.click();
  await sleep(100);
  check(!rotor.hfiEn && rotor.sel === 'est' && button('Run spin-up test').disabled, 'Enable off: estimator selected again');
  hfi.pct = 20;
  hfi.mode = 0;
  await click('Suggest settings', 'HFI settings suggested');

  await click('STOP');
  check(await until(() => app.log.some((l) => l.text === 'safe state applied'), 10000), 'STOP -> safe state');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
}

export async function demo(t) {
  await t.scope('rotor', 'hfi');
  if (!(await connect())) return;
  await hfiTest(false);
  await hfiTest(true);
}
