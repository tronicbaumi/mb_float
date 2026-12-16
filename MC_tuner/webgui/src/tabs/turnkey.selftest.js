// self-test of the Turnkey tab (src/selftest.js): started without connection - the motor data dialog, then it connects
import { cl } from './currentLoop.svelte.js';
import { closeDialog, dlg } from '../lib/dialog.svelte.js';
import { runTurnkey, tk, trace } from './turnkey.svelte.js';

export default async function selftest(t) {
  const { app, check, click, button, until, sleep } = t;
  await t.scope('turnkey');
  for (const k of Object.keys(tk.checked)) tk.checked[k] = k === 'current';
  await click('Run turnkey tuning');
  check(await until(() => !!button('Cancel'), 3000), 'turnkey asks for the motor data');
  button('Cancel')?.click();
  await sleep(300);
  check(!tk.active && !app.connected, 'Cancel: nothing started');
  await click('Run turnkey tuning');
  await until(() => !!button('Cancel'), 3000);
  button('OK')?.click();
  check(await until(() => tk.label === 'finished' && !tk.active, 120000), `turnkey (current stage only): ${tk.label}`);
  check(app.connected, 'turnkey connected first');
  check(tk.stage.current.status === 'done' && tk.stage.measure.status === 'skipped',
        `stage table: current ${tk.stage.current.status} (${tk.stage.current.text}), measure ${tk.stage.measure.status}`);
  check(tk.table.some((r) => r.label === 'Current PI d: Kp' && r.changed), `result table: ${tk.table.length} rows`);
  check(trace.value?.title?.includes('current step'), `last trace: ${trace.value?.title}`);
  check(Math.abs(cl.kp.d - Number(tk.table.find((r) => r.label === 'Current PI d: Kp')?.after)) < 1e-3,
        'turnkey gains shown on the current loop tab');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect after turnkey');
  for (const k of Object.keys(tk.checked)) tk.checked[k] = true;
}

export async function demo(t) {
  await t.scope('turnkey');
  const run = runTurnkey();
  while (!dlg.open) await new Promise((r) => setTimeout(r, 50));
  closeDialog(true);                                    // the motor data as they are
  await run;
}
