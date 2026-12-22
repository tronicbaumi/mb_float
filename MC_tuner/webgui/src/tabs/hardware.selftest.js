// self-test of the Hardware tab next to the motor data (src/selftest.js runs it; npm run selftest -- --only hardware)
// The board list fills, a board is selected, the "applied?" state is shown, the Apply question is answered Cancel (the
// firmware projects are not touched), a custom board file in a temporary folder is added and removed.
import { call } from '../lib/engine.js';
import { closeDialog, dlg } from '../lib/dialog.svelte.js';
import { showTab } from '../lib/nav.svelte.js';
import { exportCtx } from '../lib/state.svelte.js';
import { boardIdle, loadBoard, saveBoard, setText, view } from './board.svelte.js';
import { hw, hwAdd } from './hardware.svelte.js';

export default async function selftest(t) {
  const { check, click, until, sleep, button } = t;
  const root = await t.scope('top', 'hw');
  check(await until(() => hw.loaded && hw.boards.length >= 2, 15000), `board list filled (${hw.boards.length})`);
  const builtin = hw.boards.filter((b) => !b.label.endsWith('(custom)'));
  check(builtin.some((b) => b.label.includes('AK128MC106')) && builtin.some((b) => b.label.includes('AK512MC510')),
        'the two supported boards are listed');
  const orig = hw.selected;
  const status = () => root.querySelector('.status')?.textContent.trim() ?? '';
  check(hw.info?.ok && status().length > 0, `selected ${hw.info?.name}: ${status()}`);
  check(hw.info?.matches ? status().includes('built for this board') : status().includes('Apply to firmware rewrites'),
        `"applied?" state shown (${hw.info?.matches ? 'applied' : 'not applied'})`);
  check(button('Remove').disabled, 'Remove disabled for a supported board');
  check(button('Apply to firmware').disabled === !hw.info.apply_enabled, 'Apply follows the board check');
  check(exportCtx().hardware?.board === orig, 'export context: the selected board');

  // the other board
  // (hardware/boards may also hold boards for motorBench only, without a firmware build: listed, Apply disabled)
  const other = builtin.find((b) => b.path !== orig && b.label.includes('MCLV-48V-300W'));
  const sel = root.querySelector('select.board');
  sel.value = other.path;
  sel.dispatchEvent(new Event('change', { bubbles: true }));
  check(await until(() => hw.info?.path === other.path, 5000), `other board selected: ${other.label}`);
  await sleep(50);
  check(root.querySelector('.info')?.textContent.includes(hw.info.device), `info: ${hw.info.device} ${hw.info.text.slice(0, 60)}`);
  check(hw.info.matches ? status().includes('built for this board') : status().includes('Apply to firmware rewrites'),
        `"applied?" of the other board: ${status().slice(0, 90)}`);

  // the Apply question, answered Cancel: nothing is written
  if (!button('Apply to firmware').disabled) {
    await click('Apply to firmware');
    check(await until(() => dlg.open, 5000) && dlg.text.startsWith('Rewrite mb_float.X and bootloader.X'), 'Apply asks first');
    closeDialog(2);
    await sleep(200);
    check(!hw.applying && hw.info.path === other.path, 'Cancel: nothing applied');
  }

  // a custom board file in a temporary folder (a copy of the supported board with another name)
  const dir = await call('board.tempdir');
  const path = `${dir}\\selftest-custom.yaml`;
  await loadBoard({ path: orig, ask: false });
  await setText('identification.id', 'selftest-custom');
  await setText('identification.displayName', 'Selftest custom board');
  await boardIdle();
  check(view.value?.errors.length === 0 && (await saveBoard({ path, ask: false })), 'custom board file written to a temp folder');
  check(await hwAdd(path), 'Add (the file path given)');
  await sleep(50);
  check(hw.selected.toLowerCase() === path.toLowerCase() && hw.boards.some((b) => b.label === 'Selftest custom board  (custom)')
        && hw.custom.length === 1, 'custom file listed and selected');
  check(!button('Remove').disabled && button('Apply to firmware').disabled === !hw.info.apply_enabled,
        `Remove enabled; Apply ${hw.info.apply_enabled ? 'enabled' : 'disabled'} by the check`);
  await click('Remove');
  check(await until(() => !hw.custom.length && !hw.boards.some((b) => b.label.endsWith('(custom)')), 5000),
        'Remove: the file left the list');
  check(!hw.boards.some((b) => b.path === path), 'the list holds the supported boards only again');

  sel.value = orig;
  sel.dispatchEvent(new Event('change', { bubbles: true }));
  await until(() => hw.info?.path === orig, 5000);
  showTab('top', 'motor');
}

export async function demo(t) {
  await t.scope('top', 'hw');
  await t.until(() => hw.loaded, 15000);
}
