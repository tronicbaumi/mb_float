// self-test of the Boot loader tab and of the window Options > First installation (src/selftest.js runs it;
// npm run selftest -- --only boot)
// The image check of the harness build (when mb_float.X is built) and of missing / empty images, the lookups, the enabling
// of the buttons; Update is refused in the simulation, Program is answered No - nothing is sent, built or programmed.
import { call } from '../lib/engine.js';
import { closeDialog, dlg } from '../lib/dialog.svelte.js';
import { conn, isHarnessElf } from '../lib/state.svelte.js';
import { boot, install } from './boot.svelte.js';

export default async function selftest(t) {
  const { app, check, click, until, sleep, button } = t;
  const root = await t.scope('boot');
  check(await until(() => boot.loaded, 10000), 'boot loader tab loaded');
  const shown = (f) => root.querySelector(`[data-field="${f}"]`);
  check(shown('elf')?.value === conn.elf && !!conn.elf, `ELF of the connection shown (${conn.elf})`);
  check(/[\\/]mb_float\.elf$/i.test(conn.elf) && isHarnessElf(conn.elf), 'self-commissioning ELF: mb_float.elf by default');
  check(!isHarnessElf('C:\\x\\generated\\p.X\\out\\p\\p.elf'), "a generated project's ELF is not taken as the self-commissioning ELF");
  check(boot.baud === 460800 && boot.request, `boot loader baud ${boot.baud}, request ticked`);
  check(!shown('hex') && !button('Program boot loader'), 'no programmer group on the tab (it is in the menu Options)');

  const harness = await call('boot.harness_image');
  const saved = boot.image;
  if (harness) {
    boot.image = harness;
    check(await until(() => boot.info.tone === 'good', 5000) && boot.info.text.startsWith('image OK'),
          `harness build: ${boot.info.text}`);
  } else {
    check(true, 'mb_float.X is not built here: no harness image to check');
  }
  for (const b of ['Update firmware', 'Harness build', 'Generated project']) {
    check(button(b) && !button(b).disabled, `"${b}" enabled`);
  }

  // image checks
  boot.image = 'C:\\nowhere\\missing.hex';
  check(await until(() => boot.info.text === 'file not found', 5000) && shown('info').classList.contains('bad'), 'missing image: file not found');
  boot.image = '';
  check(await until(() => boot.info.text === 'select the application .hex / .bin', 5000), 'empty image field');
  await click('Harness build');
  check(await until(() => (harness ? boot.image === harness : boot.info.text.startsWith('no build found')), 5000),
        harness ? 'Harness build: image set' : 'Harness build: no build found');
  await click('Generated project');
  await sleep(300);
  check(boot.image || boot.info.text.startsWith('no build found'), `Generated project: ${boot.image || boot.info.text}`);

  // Update in the simulation: refused with a message; nothing is sent
  await click('Update firmware');
  check(await until(() => dlg.open, 3000) && dlg.text === 'Not available in the simulation.', 'Update: not available in the simulation');
  closeDialog(true);
  await sleep(100);
  check(!boot.running && boot.progress === 0, 'no update started');

  // Options > First installation: always the boot loader + the mb_float firmware (no choice); Program asks first - answered No
  await click('Options');
  await sleep(100);
  await click('First installation');
  check(await until(() => install.open, 3000), 'Options > First installation opens the window');
  await sleep(200);
  const win = document.querySelector('[data-tab="install"]');
  const f = (n) => win?.querySelector(`[data-field="${n}"]`);
  check(!!f('programmer') && await until(() => !install.searching, 30000),
        `programmer list: ${install.programmers.map((p) => p.name).join(', ') || 'none connected'}`);
  check(!win?.querySelector('input[type="radio"]'), 'no application choice: boot loader + the mb_float firmware');
  check(!f('hex') && !f('harness') && !win?.querySelector('p.text'), 'no description, no boot loader / firmware paths');
  for (const b of ['Build boot loader', 'Program boot loader + mb_float firmware', 'Close']) {
    check(button(b) && !button(b).disabled, `"${b}" enabled`);
  }
  await click('Program boot loader + mb_float firmware');
  check(await until(() => dlg.open, 5000) && dlg.text.includes('mb_float firmware'), `Program asks first: ${dlg.title}`);
  closeDialog(false);
  await sleep(200);
  check(!boot.running && !boot.prog.text, 'nothing programmed');
  await click('Close');
  check(await until(() => !install.open, 2000), 'window closed');

  // encrypted boot loader: off by default, its controls and the help appear with the box; nothing is built or programmed
  const wasSecure = boot.secure;
  boot.secure = false;
  await sleep(150);
  const box = shown('secure');
  check(box && !box.checked && !shown('keys') && !button('Create keys'), 'encrypted boot loader: unticked, its controls hidden');
  box.click();
  check(await until(() => boot.secure && shown('keys') && button('Create keys') && button('Unlock board'), 3000),
        'ticked: key file and buttons shown');
  check(await until(() => boot.keyInfo.text !== '', 10000), `key file state: ${boot.keyInfo.text}`);
  if (harness) {
    boot.image = harness;
    check(await until(() => boot.info.tone === 'bad' && /plain boot loader/.test(boot.info.text), 5000),
          'a plain build is reported as not fitting');
  }
  await click('?');
  const help = () => document.querySelector('[data-tab="help"]');
  check(await until(() => !!help(), 3000), 'help opens');
  const headings = [...help().querySelectorAll('nav button')];
  check(headings.length === 7, `help: ${headings.length} sections`);
  headings[5].click();
  await sleep(100);
  check(/cannot be undone/.test(help().querySelector('[data-field="help-text"]').textContent), 'help: permanent lock explained');
  [...help().querySelectorAll('button')].find((b) => b.textContent.trim() === 'Close').click();
  check(await until(() => !help(), 2000), 'help closes');
  await click('Unlock board');
  check(await until(() => dlg.open, 3000) && dlg.text === 'Not available in the simulation.', 'Unlock: not in the simulation');
  closeDialog(true);
  await click('Options');
  await sleep(100);
  await click('First installation');
  check(await until(() => install.open, 3000), 'window of the first installation');
  const permanent = document.querySelector('[data-tab="install"] [data-field="permanent"]');
  check(permanent && !permanent.checked, 'permanent lock offered, unticked');
  await click('Close');
  boot.secure = wasSecure;
  boot.image = saved;
  await sleep(200);

  // while connected: the buttons stay usable (the update closes the connection itself)
  await click('Connect');
  check(await until(() => app.connected, 10000), 'connect (simulator)');
  check(!button('Update firmware').disabled, 'Update enabled while connected and idle');
  await click('Disconnect');
  await until(() => !app.connected, 10000);
  boot.image = saved;
  await until(() => boot.info.tone !== '', 3000);
}

export async function demo(t) {
  await t.scope('boot');
  await t.until(() => boot.loaded, 10000);
}
