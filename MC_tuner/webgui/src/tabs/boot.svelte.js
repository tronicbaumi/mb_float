// Boot loader tab: state and actions (the page is Boot.svelte); ported from boot_tab.py of the removed PyQt GUI
//   Update firmware over the UART (MDFU, the boot loader on the board); the first installation with the programmer is
//   the window of the menu Options (panels/Install.svelte, its state / actions are here too).
import { call, on, openFile } from '../lib/engine.js';
import { confirmBox, messageBox } from '../lib/dialog.svelte.js';
import { app, conn, connect, exportCtx, job, log, onExportCtx, onLoad, onSave } from '../lib/state.svelte.js';
import { showTab } from '../lib/nav.svelte.js';

export const boot = $state({
  image: '',                     // application .hex / .bin (settings key boot_image)
  baud: 460800,                  // boot loader baud (settings key boot_baud)
  request: true,                 // request the boot loader from the running firmware (X2Cscope)
  info: { tone: '', text: '' },  // image check: tone good / warn / bad
  hex: { path: '', built: false },
  progress: 0,                   // 0 ... 1
  status: { tone: '', text: '' },              // of the update
  prog: { tone: '', text: '', lines: [] },     // of build / program
  running: '',                   // the boot operation that runs: 'update' | 'build' | 'program' | ''
  loaded: false,
});

const dirname = (p) => p.replace(/[\\/][^\\/]*$/, '');
const basename = (p) => p.replace(/^.*[\\/]/, '');
const norm = (p) => p.replace(/\//g, '\\').toLowerCase();

// --------------------------------------------------------------------------------------- image
let checkSeq = 0;
/** the image check (boot_tab _boot_check_image); returns true for a valid image */
export async function checkImage() {
  const seq = ++checkSeq;
  try {
    const r = await call('boot.check_image', { image: boot.image });
    if (seq === checkSeq) boot.info = r;
    return r.tone === 'good';
  } catch {
    return false;                                       // engine not up yet
  }
}

export async function browseImage() {
  const fn = await openFile({ title: 'Application image', defaultPath: dirname(boot.image) || undefined,
                              filters: [{ name: 'Application', extensions: ['hex', 'bin'] }, { name: 'All files', extensions: ['*'] }] });
  if (fn) boot.image = fn;
}

function useImage(path) {
  if (path) boot.image = path;
  else boot.info = { tone: 'warn', text: 'no build found - build the project first' };
}

/** Harness build: the newest build of the self-commissioning firmware; not built yet: the engine builds it now */
export async function useHarness() {
  const p = await call('boot.harness_image');
  if (p) { useImage(p); return; }
  boot.running = 'build';
  boot.status = { tone: '', text: 'the harness mb_float.X is not built - building it (a minute or two) ...' };
  try {
    const r = await job('harness.ensure');
    if (r?.image) { useImage(r.image); boot.status = { tone: 'good', text: 'harness built' }; }
    else boot.status = { tone: 'bad', text: 'harness build failed - see the log' };
  } finally {
    boot.running = '';
  }
}

/** Generated project: the newest build of the project generated on the export tab */
export async function useGenerated() {
  const x = exportCtx().export ?? {};
  const dir = x.dir && x.name ? `${String(x.dir).trim()}\\${String(x.name).trim()}.X` : '';
  useImage(await call('boot.generated_image', { project_dir: dir }));
}

/** ELF of the self-commissioning firmware (the connection's ELF; read only, "..." chooses it) */
export async function browseElf() {
  const fn = await openFile({ title: 'Firmware ELF', defaultPath: conn.elf ? dirname(conn.elf) : undefined,
                              filters: [{ name: 'ELF', extensions: ['elf'] }, { name: 'All files', extensions: ['*'] }] });
  if (fn) conn.elf = fn;
}

export async function refreshHex() {
  try { boot.hex = await call('boot.hex'); } catch { /* engine not up */ }
}

// --------------------------------------------------------------------------------------- update over the UART
export async function updateFirmware() {
  if (app.sim) { await messageBox('Boot loader', 'Not available in the simulation.'); return false; }
  const img = boot.image.trim();
  const norm = (p) => p.replace(/\//g, '\\').toLowerCase();
  // the harness (its build folder, or no image chosen): when it is not built yet, the engine builds it first
  const harness = !img || (app.defaultElf && norm(dirname(img)) === norm(dirname(app.defaultElf)));
  let build = false;
  if (!(await checkImage())) {
    if (!harness) { await messageBox('Boot loader', 'Select a valid application image first.'); return false; }
    build = true;
  }
  const yes = await confirmBox('Update firmware', (build ? 'The tuner harness mb_float.X is not built yet: it is built first '
    + '(a minute or two).\n\n' : '') + `Send the image to the board on ${conn.port}?\n\nThe motor must be stopped `
    + '(the request is ignored while it runs). The connection to the board is closed for the update.');
  if (!yes) return false;
  return startUpdate(boot.image.trim(), boot.request);
}

/** loads the image with the boot loader (request: ask the running firmware to enter it first) -> verified (true / false),
 *  null on a failure */
export async function startUpdate(image, request) {
  boot.running = 'update';
  boot.progress = 0;
  boot.status = { tone: '', text: 'working ...' };
  const x = exportCtx().export ?? {};
  try {
    const r = await call('boot.update', {
      port: conn.port, image, request, baud: boot.baud, xbaud: conn.baud, elf: conn.elf || app.defaultElf,
      project_dir: x.dir && x.name ? `${String(x.dir).trim()}\\${String(x.name).trim()}.X` : '', sim: app.sim,
    });
    boot.progress = 1;
    if (r.image && r.image !== image) { boot.image = r.image; image = r.image; }    // the harness was built first
    boot.status = r.verified
      ? { tone: 'good', text: 'update finished - the new firmware runs (code CRC read back); press Connect' }
      : { tone: 'warn', text: 'update finished, but the new firmware did not answer X2Cscope yet' };
    boot.running = '';
    afterBootLoad(image, r.verified);
    return r.verified;
  } catch (e) {
    if (!e.logged) log(e.message, 'error');
    boot.status = { tone: 'bad', text: e.message };
    return null;
  } finally {
    boot.running = '';
  }
}

/** a firmware was loaded with the boot loader: a generated project (no tuner harness) is connected right away for the
 *  pyX2Cscope tab (MC_tuner.py _after_boot_load; connect identifies it by its code CRC and loads its ELF) */
export function afterBootLoad(image, verified) {
  if (!verified || app.sim || app.connected || app.monitor) return;
  // the harness (srv_common.is_harness_elf: its folder, or the name mb_float): tuning continues with Connect as usual
  const isHarness = (app.defaultElf && norm(dirname(image)) === norm(dirname(app.defaultElf)))
    || /^mb_float\.(hex|bin|elf)$/i.test(basename(image));
  if (isHarness) return;
  showTab('x2c');
  log(`generated firmware ${basename(image)} loaded: connecting for the pyX2Cscope tab ...`);
  setTimeout(connect, 300);
}

on('boot_progress', (f) => {
  if (boot.running === 'update') boot.progress = f;
});

// --------------------------------------------------------------------------------------- programmer (menu Options)
// First installation / recovery with the programmer (PKoB4, MPLAB X IPE): the window panels/Install.svelte, opened from
// the menu Options of the header.  Always the boot loader + the mb_float firmware (tuner harness); the engine builds
// whichever of the two is missing first.  Other applications go over the boot loader afterwards (Boot loader tab).
export const install = $state({
  open: false,
  harness: '',                   // the harness image ('' = not built yet: built when programming)
  programmers: [],               // the programmers plugged in: {serial, name}
  programmer: '',                // serial number of the selected one ('' = none found: ipecmd looks for a PKoB4)
  searching: false,
});

/** the programmers plugged in; the selection is kept while it is there, else the first (an on-board PKoB comes first) */
export async function refreshProgrammers() {
  install.searching = true;
  try {
    const list = await call('boot.programmers');
    install.programmers = list;
    if (!list.some((p) => p.serial === install.programmer)) install.programmer = list[0]?.serial ?? '';
  } catch { /* engine not up */ } finally {
    install.searching = false;
  }
}

export async function openInstall() {
  install.open = true;
  refreshHex();
  refreshProgrammers();
  try { install.harness = await call('boot.harness_image'); } catch { install.harness = ''; }
}

export function closeInstall() {
  if (boot.running === 'build' || boot.running === 'program') return;      // it waits for the programmer / the build
  install.open = false;
}

export async function buildBootloader() {
  boot.running = 'build';
  boot.prog = { tone: '', text: 'building ...', lines: [] };
  try {
    const r = await call('boot.build');
    boot.hex = r.hex;
    boot.prog = r.ok ? { tone: 'good', text: 'boot loader built', lines: r.lines }
      : { tone: 'bad', text: 'build FAILED', lines: r.lines };
  } catch (e) {
    boot.prog = { tone: 'bad', text: e.message, lines: [] };
  } finally {
    boot.running = '';
    refreshHex();
  }
}

/** programs the boot loader + the mb_float firmware (tuner harness) with the selected programmer (MPLAB X IPE); missing
 *  builds are made first */
export async function programBoth() {
  await refreshHex();
  try { install.harness = await call('boot.harness_image'); } catch { /* engine not up */ }
  const tool = install.programmers.find((p) => p.serial === install.programmer);
  const with_ = tool ? `${tool.name} (serial number ${tool.serial})` : 'a PKoB4';
  const todo = [!boot.hex.built && 'the boot loader bootloader.X', !install.harness && 'the mb_float firmware'].filter(Boolean);
  const yes = await confirmBox('Program boot loader + mb_float firmware', (todo.length ? `Not built yet: ${todo.join(' and ')} - `
    + 'built first (a minute or two).\n\n' : '') + 'This ERASES the chip and programs the boot loader and the mb_float '
    + `firmware (tuner harness mb_float.X)\nwith ${with_}, MPLAB X IPE.\n\nThe motor power must be off. Continue?`);
  if (!yes) return false;
  boot.running = 'program';
  boot.prog = { tone: '', text: todo.length ? 'building and programming ...' : 'programming ...', lines: [] };
  try {
    const r = await call('boot.program', { image: '', programmer: install.programmer });
    if (r.hex) boot.hex = r.hex;
    if (r.image) install.harness = r.image;
    boot.prog = r.ok
      ? { tone: 'good', text: 'programmed - the mb_float firmware runs behind the boot loader (press Connect)', lines: r.lines }
      : { tone: 'bad', text: 'programming FAILED', lines: r.lines };
    return r.ok;
  } catch (e) {
    boot.prog = { tone: 'bad', text: e.message, lines: [] };
    return false;
  } finally {
    boot.running = '';
  }
}

// --------------------------------------------------------------------------------------- start-up, settings, export
let savedImage = null;
onLoad((s) => {
  if (typeof s.boot_image === 'string' && s.boot_image) { savedImage = s.boot_image; boot.image = s.boot_image; }
  if (Number.isInteger(s.boot_baud)) boot.baud = s.boot_baud;
  initBoot();
});

/** the image of the settings when it exists, else the harness build; the boot loader hex */
export async function initBoot() {
  try {
    const r = await call('boot.info', { image: savedImage });
    boot.image = r.image;
    boot.info = r.check;
    boot.hex = r.hex;
    boot.loaded = true;
  } catch (e) {
    log(`boot loader: ${e.message}`, 'error');
  }
}

onSave(() => ({ boot_image: boot.image, boot_baud: Math.round(boot.baud) }));
// building + loading a generated project with the boot loader (export tab): its baud and the image of this tab
onExportCtx(() => ({ boot: { baud: Math.round(boot.baud), image: boot.image } }));
