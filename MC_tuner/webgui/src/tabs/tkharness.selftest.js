// the start of a turnkey run on a chip with a generated project (src/selftest.js: tkharness)
//   simulation (selftest): the preparation connects to the simulator
//   board (npm start -- --screenshot x.png --demo tkharness): Auto connects to the generated project, then the preparation
//   loads the tuner harness with the boot loader by itself and connects to it - the tuning itself is not started
import { app, conn } from '../lib/state.svelte.js';
import { tk, prepare } from './turnkey.svelte.js';

export default async function selftest(t) {
  const { check, until } = t;
  tk.active = true;
  try {
    check(await prepare(), 'preparation of a turnkey run (simulator: connect)');
    check(await until(() => app.connected, 10000), 'connected');
  } finally {
    tk.active = false;
  }
}

export async function demo(t) {
  const { until, sleep } = t;
  if (!(await until(() => app.connected || !!app.monitor, 25000))) throw new Error('no automatic connection');
  console.log(`before: ${app.monitor ? `generated project ${app.monitor}` : 'tuner harness'}`);
  tk.active = true;
  let ok = false;
  try {
    ok = await prepare();
  } finally {
    tk.active = false;
  }
  await sleep(1000);
  console.log(`after: prepare ${ok}, connected ${app.connected}, monitor '${app.monitor}', elf ${conn.elf}, label '${tk.label}'`);
  if (!ok || !app.connected) throw new Error(`turnkey preparation failed: ${tk.label}`);
}
