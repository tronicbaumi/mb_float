// self-test of the COM autoconnect (src/selftest.js runs it; npm run selftest -- --only autoconnect)
// In the simulation it stays off (checkbox disabled, no connection by itself). The board test is the demo:
//   npm start -- --screenshot out.png --demo autoconnect      (board mode, a copy of the settings): waits for the connection
import { app, conn } from './state.svelte.js';
import { showTab } from './nav.svelte.js';
import { auto, setAutoconnect } from './autoconnect.svelte.js';

export default async function selftest(t) {
  const { check, sleep } = t;
  const box = document.querySelector('[data-field="autoconnect"]');
  check(box && box.disabled, 'Auto checkbox present, disabled in the simulation');
  check(typeof auto.enabled === 'boolean', `autoconnect setting: ${auto.enabled}`);
  const was = auto.enabled;
  setAutoconnect(true);
  await sleep(5000);
  check(!app.connected && !app.monitor && !app.connecting, 'simulation: no automatic connection');
  setAutoconnect(was);
}

export async function demo(t) {
  const ok = await t.until(() => app.connected || !!app.monitor, 25000);
  if (!ok) throw new Error(`autoconnect: no connection (${auto.text || 'no status'})`);
  await t.sleep(2000);
  showTab('boot');                                   // the self-commissioning ELF stays mb_float.elf (also with a generated project)
  console.log(`self-commissioning ELF: ${conn.elf}; connected firmware: ${app.monitor || 'harness'}`);
  await t.sleep(500);
}
