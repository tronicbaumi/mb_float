// Boot loader tab: state and actions (the page is Boot.svelte); ported from boot_tab.py of the removed PyQt GUI
//   Update firmware over the UART (MDFU, the boot loader on the board); the first installation with the programmer is
//   the window of the menu Options (panels/Install.svelte, its state / actions are here too).
import { call, on, openFile, saveFile } from '../lib/engine.js';
import { confirmBox, messageBox, promptBox } from '../lib/dialog.svelte.js';
import { app, conn, connect, exportCtx, job, log, onExportCtx, onLoad, onSave, onSecuredLocked } from '../lib/state.svelte.js';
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
  // encrypted boot loader (the passphrase is asked every time and never kept)
  secure: false,                 // settings key boot_secure
  keys: '',                      // key file (settings key boot_keys)
  version: 1,                    // security version of the next image (settings key boot_version)
  keyInfo: { tone: '', text: '' },
  board: { tone: '', text: '' },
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
    const r = await call('boot.check_image', { image: boot.image, secure: boot.secure });
    if (seq === checkSeq) boot.info = r;
    return r.tone === 'good';
  } catch {
    return false;                                       // engine not up yet
  }
}

export async function browseImage() {
  const fn = await openFile({ title: 'Application image', defaultPath: dirname(boot.image) || undefined,
                              filters: [{ name: 'Application', extensions: boot.secure ? ['hex', 'sbin'] : ['hex', 'bin'] },
                                        { name: 'All files', extensions: ['*'] }] });
  if (fn) boot.image = fn;
}

function useImage(path) {
  if (path) boot.image = path;
  else boot.info = { tone: 'warn', text: 'no build found - build the project first' };
}

/** Harness build: the newest build of the self-commissioning firmware; not built yet: the engine builds it now */
export async function useHarness() {
  if (boot.secure) { await buildSecured('boot.harness_image', {}, 'the harness mb_float.X'); return; }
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
  if (boot.secure) { await buildSecured('boot.generated_image', { project_dir: dir }, 'the generated project'); return; }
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

// ------------------------------------------------------------------------------------- encrypted boot loader
/** the secured builds need the key file (its public part); built on every press (incremental) */
async function buildSecured(method, params, what) {
  if (!(await haveKeys())) return;
  boot.running = 'build';
  boot.status = { tone: '', text: `building ${what} for the encrypted boot loader ...` };
  try {
    const p = await call(method, { ...params, secure: true, keys: boot.keys });
    if (p) { boot.image = p; boot.status = { tone: 'good', text: 'built for the encrypted boot loader' }; checkImage(); }
    else boot.status = { tone: 'warn', text: 'no project to build' };
  } catch (e) {
    if (!e.logged) log(e.message, 'error');
    boot.status = { tone: 'bad', text: e.message };
  } finally {
    boot.running = '';
  }
}

export async function refreshKeys() {
  if (!boot.secure) return;
  try {
    const r = await call('secure.keys_info', { keys: boot.keys });
    if (!boot.keys && r.exists) boot.keys = r.path;
    boot.keyInfo = r.valid ? { tone: 'good', text: 'key file found' }
      : r.exists ? { tone: 'bad', text: r.error } : { tone: 'warn', text: 'no key file yet: "Create keys..."' };
  } catch (e) {
    boot.keyInfo = { tone: 'bad', text: e.message };
  }
}

async function haveKeys() {
  await refreshKeys();
  if (boot.keyInfo.tone === 'good') return true;
  await messageBox('Encrypted boot loader', 'No usable key file: create one ("Create keys...") or choose yours ("...").');
  return false;
}

/** the passphrase of the key file, or null */
const askPassphrase = (title, text = 'Passphrase of the key file:') => promptBox(title, text, '', { password: true });

const KEY_FILTER = [{ name: 'Key file', extensions: ['mckeys'] }, { name: 'All files', extensions: ['*'] }];

export async function createKeys() {
  const info = await call('secure.keys_info', { keys: '' });
  const path = await saveFile({ title: 'New key file (keep it outside the project)', defaultPath: info.default,
                                filters: KEY_FILTER });
  if (!path) return false;
  const pw = await askPassphrase('Create keys', 'New passphrase (at least 8 characters). There is no way to recover it:');
  if (pw === null) return false;
  const again = await askPassphrase('Create keys', 'Repeat the passphrase:');
  if (again === null) return false;
  if (again !== pw) { await messageBox('Create keys', 'The passphrases differ. No key file was written.'); return false; }
  try {
    await call('secure.keygen', { path, passphrase: pw });
  } catch (e) {
    await messageBox('Create keys', e.message);
    return false;
  }
  boot.keys = path;
  await refreshKeys();
  await messageBox('Create keys', `Keys written to\n${path}\n\nBack this file up now ("Back up keys..."). Without it and `
    + 'the passphrase, secured boards cannot be updated.');
  return true;
}

export async function browseKeys() {
  const fn = await openFile({ title: 'Key file', defaultPath: boot.keys || undefined, filters: KEY_FILTER });
  if (fn) { boot.keys = fn; await refreshKeys(); }
}

export async function backupKeys() {
  if (!(await haveKeys())) return;
  const target = await saveFile({ title: 'Copy of the key file', defaultPath: basename(boot.keys), filters: KEY_FILTER });
  if (!target) return;
  try {
    await call('secure.backup', { keys: boot.keys, target });
    boot.keyInfo = { tone: 'good', text: `copied to ${target}` };
  } catch (e) {
    await messageBox('Back up keys', e.message);
  }
}

/** asks for the passphrase and unlocks X2Cscope of the board; true when unlocked */
export async function unlockBoard() {
  if (app.sim) { await messageBox('Unlock board', 'Not available in the simulation.'); return false; }
  if (!(await haveKeys())) return false;
  const pw = await askPassphrase('Unlock board', 'The board is secured. Passphrase of the key file (motor stopped):');
  if (pw === null) return false;
  try {
    const r = await call('secure.unlock', { port: conn.port, keys: boot.keys, passphrase: pw, baud: conn.baud });
    boot.board = { tone: 'good', text: `board unlocked (security version ${r.version}); locks after 60 s without traffic` };
    return true;
  } catch (e) {
    boot.board = { tone: 'bad', text: e.message };
    await messageBox('Unlock board', e.message);
    return false;
  }
}
onSecuredLocked(async () => {
  boot.secure = true;                                   // a secured board was found: show its controls
  return unlockBoard();
});

export async function checkBoard() {
  if (app.sim) { await messageBox('Encrypted boot loader', 'Not available in the simulation.'); return; }
  try {
    const r = await call('secure.state', { port: conn.port, baud: conn.baud });
    boot.board = r.answer
      ? { tone: 'good', text: `secured board, ${r.locked ? 'locked' : 'unlocked'}, security version ${r.version}` }
      : { tone: 'warn', text: 'no secured firmware answers (plain firmware, boot loader waiting, or no board)' };
  } catch (e) {
    boot.board = { tone: 'bad', text: e.message };
  }
}

// --------------------------------------------------------------------------------------- update over the UART
export async function updateFirmware() {
  if (app.sim) { await messageBox('Boot loader', 'Not available in the simulation.'); return false; }
  const img = boot.image.trim();
  const norm = (p) => p.replace(/\//g, '\\').toLowerCase();
  if (boot.secure) return updateSecured();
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

async function updateSecured() {
  if (!(await checkImage())) { await messageBox('Boot loader', boot.info.text || 'Select a valid application image first.'); return false; }
  if (!(await haveKeys())) return false;
  const version = Math.round(boot.version);
  const pw = await askPassphrase('Update firmware (encrypted)', `The image is encrypted, signed with security version ${version} `
    + `and sent to the board on ${conn.port}.\nThe motor must be stopped.\n\nPassphrase of the key file:`);
  if (pw === null) return false;
  return startUpdate(boot.image.trim(), boot.request, { keys: boot.keys, passphrase: pw, version });
}

/** loads the image with the boot loader (request: ask the running firmware to enter it first) -> verified (true / false),
 *  null on a failure */
export async function startUpdate(image, request, secure = null) {
  boot.running = 'update';
  boot.progress = 0;
  boot.status = { tone: '', text: 'working ...' };
  const x = exportCtx().export ?? {};
  try {
    const r = await call('boot.update', {
      port: conn.port, image, request, baud: boot.baud, xbaud: conn.baud, elf: conn.elf || app.defaultElf,
      project_dir: x.dir && x.name ? `${String(x.dir).trim()}\\${String(x.name).trim()}.X` : '', sim: app.sim, secure,
    });
    boot.progress = 1;
    if (r.image && r.image !== image) { boot.image = r.image; image = r.image; }    // the harness was built first
    boot.status = r.verified
      ? { tone: 'good', text: 'update finished - the new firmware runs (code CRC read back); press Connect' }
      : { tone: 'warn', text: 'update finished, but the new firmware did not answer X2Cscope yet' };
    boot.running = '';
    if (!secure) afterBootLoad(image, r.verified);       // secured: locked again, connect asks for the passphrase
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
  permanent: false,              // encrypted boot loader: lock for good (never saved, unticked on every opening)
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
  install.permanent = false;
  refreshKeys();
  refreshHex();
  refreshProgrammers();
  try { install.harness = await call('boot.harness_image'); } catch { install.harness = ''; }
}

export function closeInstall() {
  if (boot.running === 'build' || boot.running === 'program') return;      // it waits for the programmer / the build
  install.open = false;
}

export async function buildBootloader() {
  let secure = null;
  if (boot.secure) {
    if (!(await haveKeys())) return;
    const pw = await askPassphrase('Build the encrypted boot loader');
    if (pw === null) return;
    secure = { keys: boot.keys, passphrase: pw };
  }
  boot.running = 'build';
  boot.prog = { tone: '', text: 'building ...', lines: [] };
  try {
    const r = await call('boot.build', { secure });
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
  if (boot.secure) return programSecured();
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

/** first installation of the encrypted boot loader + the mb_float firmware (both built with the keys) */
async function programSecured() {
  if (!(await haveKeys())) return false;
  const permanent = install.permanent;
  const tool = install.programmers.find((p) => p.serial === install.programmer);
  const yes = await confirmBox('Program ENCRYPTED boot loader + mb_float firmware', 'This ERASES the chip and programs the '
    + 'encrypted boot loader and the mb_float firmware (tuner harness)\nwith '
    + `${tool ? `${tool.name} (serial number ${tool.serial})` : 'a PKoB4'}. Afterwards the chip cannot be read out and `
    + 'X2Cscope is locked.\n\nKey file: ' + `${boot.keys}\n\nThe motor power must be off. Continue?`);
  if (!yes) return false;
  let word = '';
  if (permanent) {
    word = await promptBox('PERMANENT LOCK', 'This cannot be undone by anybody. A programmer can never erase or program this '
      + 'chip again; only signed updates over the UART remain.\n\nType PERMANENT to continue:', '');
    if (word !== 'PERMANENT') {
      if (word !== null) await messageBox('Permanent lock', 'Not confirmed: nothing was programmed.');
      return false;
    }
  }
  const pw = await askPassphrase('Program the encrypted boot loader');
  if (pw === null) return false;
  boot.running = 'program';
  boot.prog = { tone: '', text: 'building and programming ...', lines: [] };
  try {
    const r = await call('boot.program', { image: '', programmer: install.programmer, permanent: word,
                                           secure: { keys: boot.keys, passphrase: pw, version: Math.round(boot.version) } });
    boot.prog = r.ok
      ? { tone: 'good', text: 'programmed - press Connect and enter the passphrase to unlock', lines: r.lines }
      : { tone: 'bad', text: 'programming FAILED', lines: r.lines };
    return r.ok;
  } catch (e) {
    boot.prog = { tone: 'bad', text: e.message, lines: [] };
    return false;
  } finally {
    boot.running = '';
    install.permanent = false;
  }
}

// --------------------------------------------------------------------------------------- start-up, settings, export
let savedImage = null;
onLoad((s) => {
  if (typeof s.boot_image === 'string' && s.boot_image) { savedImage = s.boot_image; boot.image = s.boot_image; }
  if (Number.isInteger(s.boot_baud)) boot.baud = s.boot_baud;
  boot.secure = s.boot_secure === true;
  if (typeof s.boot_keys === 'string') boot.keys = s.boot_keys;
  if (Number.isInteger(s.boot_version)) boot.version = s.boot_version;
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
    if (boot.secure) { await refreshKeys(); await checkImage(); }
  } catch (e) {
    log(`boot loader: ${e.message}`, 'error');
  }
}

onSave(() => ({ boot_image: boot.image, boot_baud: Math.round(boot.baud), boot_secure: boot.secure, boot_keys: boot.keys,
                boot_version: Math.round(boot.version) }));
// building + loading a generated project with the boot loader (export tab): its baud and the image of this tab
onExportCtx(() => ({ boot: { baud: Math.round(boot.baud), image: boot.image } }));
