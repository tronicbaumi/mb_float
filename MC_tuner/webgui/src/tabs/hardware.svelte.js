// Hardware tab (the small tab next to the motor data): state and actions (the page is Hardware.svelte);
// PyQt: MC_tuner.py _build_hardware_tab, _hw_fill, _hw_changed, do_hw_add / do_hw_remove / do_hw_apply
//
// hw.info (the selected board) also carries the limits other tabs may follow, as _hw_changed does in the PyQt GUI:
// i_fullscale [A] (rated current, overcurrent trip of the export), vdc_min / vdc_max [V] (rated voltage), hall {port, pins,
// note} (the Hall inputs of the DIM).
import { call, openFile } from '../lib/engine.js';
import { choiceBox, messageBox } from '../lib/dialog.svelte.js';
import { app, conn, disconnect, log, onExportCtx, onLoad, onSave } from '../lib/state.svelte.js';
import { suspendAutoconnect } from '../lib/autoconnect.svelte.js';

export const hw = $state({
  boards: [],                    // [{path, label, error}]: hardware/boards, then the custom files
  custom: [],                    // custom board files (settings key hw_custom)
  selected: '',                  // path of the selected board
  info: null,                    // the engine's check of the selected board (srv_board.py _hw_info)
  applying: false,
  loaded: false,
});

let saved = null;                // hw_board of the settings file until the list is filled

const dirname = (p) => p.replace(/[\\/][^\\/]*$/, '');
const FILTERS = [{ name: 'motorBench board file', extensions: ['yaml', 'yml'] }];

function showList(r) {
  hw.boards = r.boards;
  hw.custom = r.custom;
  hw.selected = r.selected;
  hw.info = r.info;
  hw.loaded = true;
}

/** the board list; select: a path (default: the board mb_float.X is built for, else the file of its device) */
export async function hwFill(select = null) {
  try {
    showList(await call('hw.list', { custom: $state.snapshot(hw.custom), select }));
  } catch (e) {
    log(`hardware: ${e.message}`, 'error');
  }
}

export async function hwSelect(path) {
  hw.selected = path;
  try {
    const info = await call('hw.select', { path });
    if (hw.selected === path) hw.info = info;
  } catch (e) {
    log(`hardware: ${e.message}`, 'error');
  }
}

export const isCustom = (path) => hw.custom.includes(path);

/** Add...: path = null asks for the file */
export async function hwAdd(path = null) {
  if (path == null) {
    path = await openFile({ title: 'Add motorBench board file', filters: FILTERS,
                            defaultPath: hw.custom.length ? dirname(hw.custom[hw.custom.length - 1]) : undefined });
    if (!path) return false;
  }
  try {
    showList(await call('hw.add', { path, custom: $state.snapshot(hw.custom) }));
    return true;
  } catch (e) {
    await messageBox('Board file', e.message);
    return false;
  }
}

/** Remove: the selected custom file leaves the list (the file stays on disk) */
export async function hwRemove() {
  if (!isCustom(hw.selected)) return;
  hw.custom = hw.custom.filter((p) => p !== hw.selected);
  await hwFill();
}

/** Apply to firmware: rewrites mb_float.X and bootloader.X for the selected board (ask: the question with
 *  Apply and build / Apply only; without it: build as given) */
export async function hwApply({ build = null, ask = true } = {}) {
  const path = hw.info?.ok ? hw.info.path : '';
  if (!path) return false;
  const a = await call('hw.apply_info', { path });
  if (a.errors.length) { await messageBox('Hardware', a.errors.join('\n')); return false; }
  const devChanges = a.old_dev && a.old_dev.toLowerCase() !== a.device.toLowerCase();
  if (ask) {
    let msg = `Rewrite mb_float.X and bootloader.X for\n${a.name} (${a.device})?\n\nDevice files (MCC drivers, pins, clock, `
      + 'configuration bits), linker script, current / voltage scaling and dead time are replaced in the MPLAB VS Code projects.';
    if (devChanges) {
      msg += `\n\nThe device changes (${a.old_dev} -> ${a.device}): put the ${a.device} DIM on the board and program the boot `
        + 'loader + harness once with the programmer (menu Options > First installation). The connection '
        + 'is closed.';
    }
    const r = await choiceBox('Hardware', msg, ['Apply and build', 'Apply only', 'Cancel']);
    if (r !== 0 && r !== 1) return false;
    build = r === 0;
  }
  if (devChanges && app.connected) { suspendAutoconnect(); await disconnect(); }   // the firmware on the chip no longer matches
  hw.applying = true;
  try {
    const r = await call('hw.apply', { path, build: !!build });
    if (r.elf) conn.elf = r.elf;
    if (hw.selected === path) hw.info = r.info;
    return true;
  } catch (e) {
    if (!e.logged) log(`hardware: ${e.message}`, 'error');
    await hwSelect(hw.selected);
    return false;
  } finally {
    hw.applying = false;
  }
}

// --------------------------------------------------------------------------------------- settings, export
onLoad((s) => {
  if (Array.isArray(s.hw_custom)) hw.custom = s.hw_custom.filter((p) => typeof p === 'string' && p);
  saved = typeof s.hw_board === 'string' && s.hw_board ? s.hw_board : null;
  hwFill(saved);
});
onSave(() => ({
  hw_board: hw.loaded ? (hw.info?.ok ? hw.info.path : '') : (saved ?? ''),
  hw_custom: [...hw.custom],
}));
// the firmware export refuses when this board is not applied to mb_float.X (srv_board.py export_check_hardware)
onExportCtx(() => ({ hardware: { board: hw.info?.ok ? hw.info.path : '' } }));
