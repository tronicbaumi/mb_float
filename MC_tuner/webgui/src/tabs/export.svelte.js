// Parameters / firmware export tab: state and actions (the page is Export.svelte); MC_tuner.py: _build_export_page,
// export_rows, _export_*, do_export, do_export_build_program, do_build_export, do_load_motor_xml.
// The table is built by the engine (srv_export.py) from exportCtx() - the values of every tab - and its own state
// (measurement, motor setup, motor file, the values edited by hand, the parameter sets of motors 2-4).
import { call, on, openDir, openFile, openPath } from '../lib/engine.js';
import { app, conn, connect, exportCtx, log, motor, onExportCtx, onLoad, onSave } from '../lib/state.svelte.js';
import { showTab } from '../lib/nav.svelte.js';
import { confirmBox, messageBox } from '../lib/dialog.svelte.js';

export const OPT_LEVELS = [['-O2  speed (default)', '2'], ['-O3  maximum speed', '3'], ['-Os  smallest code', 's'], ['-O1', '1']];
export const MAX_MOTORS = 4;
export const I_FULLSCALE_A = 1.65 / (0.003 * (4990.0 / 200.0));     // 22.04 A (fw_export.I_FULLSCALE_A)
const validName = (s) => /^[A-Za-z][A-Za-z0-9_]{0,40}$/.test(s);

export const xp = $state({
  dir: '',                        // output directory ('' until the engine's default arrives: <repo>/generated)
  name: 'sensorless_foc',
  opt: '2',
  oc: 22.0,                       // overcurrent trip, phase peak [A]
  nmot: 1,                        // motors in the project
  m1name: 'motor 1',
  harness: false,                 // the generated project has the test harness of mb_float.X
  rows: [],                       // the table: {name, value, unit, source, macro, editable, info, edited, measured, tip}
  edited: false,                  // values edited by hand exist
  sets: { 2: 'same as motor 1', 3: 'same as motor 1', 4: 'same as motor 1' },
  status: [],                     // [{text, tone: '' | good | warn | bad, more}]
  running: false,                 // generate / build / program runs
  programming: false,             // boot_progress events are ours
  progress: 0,                    // 0 ... 1
  info: null,                     // export.info: defaults (dir, motors_dir, here, tmp ...)
  mxmlDir: '',                    // folder of the motor file loaded last
});

// --------------------------------------------------------------------------------------- engine
export async function loadInfo() {
  try {
    xp.info = await call('export.info');
    if (!xp.dir) xp.dir = xp.info.dir;
  } catch { /* engine not up yet */ }
}

function showTable(t) {
  if (!t) return;
  xp.rows = t.rows;
  xp.edited = t.edited;
  xp.sets = t.sets;
}

let refreshSeq = 0;
/** Refresh values: the table from the values of every tab */
export async function refresh() {
  const seq = ++refreshSeq;
  try {
    const t = await call('export.rows', { ctx: exportCtx() });
    if (seq === refreshSeq) showTable(t);
  } catch (e) { log(`export: ${e.message}`, 'error'); }
}

/** a value typed into the table (in the unit shown); '' or the reason it was refused (also shown in a box) */
export async function setValue(macro, text) {
  let r;
  try { r = await call('export.set_value', { ctx: exportCtx(), macro, text: String(text) }); } catch (e) {
    log(e.message, 'error');
    return e.message;
  }
  showTable(r);
  if (r.error) await messageBox('Parameter', `${macro}: ${r.error}`);   // the engine logged "export: ... not changed - ..."
  return r.error;
}

export async function resetEdits() {
  try { showTable(await call('export.reset_edits', { ctx: exportCtx() })); } catch (e) { log(e.message, 'error'); }
}

export async function browse() {
  const d = await openDir({ title: 'Output directory', defaultPath: xp.dir || xp.info?.here });
  if (d) xp.dir = d;
}

export async function openFolder() {
  try {
    const d = await call('export.open', { ctx: exportCtx() });
    const err = await openPath(d);
    if (err) log(`could not open ${d}: ${err}`, 'error');
  } catch (e) { await messageBox('Open folder', e.message); }
}

/** parameter set of motor k (2-4): path = null -> file dialog */
export async function loadSet(k, path = null) {
  if (path == null) {
    path = await openFile({ title: `Parameter set of motor ${k}`, defaultPath: xp.dir,
                            filters: [{ name: 'Parameter set (parameters.json *.json)', extensions: ['json'] }] });
    if (!path) return false;
  }
  try {
    xp.sets = (await call('export.load_set', { k, path })).sets;
    return true;
  } catch (e) {
    await messageBox('Parameter set', e.message);
    return false;
  }
}

export async function clearSet(k) {
  try { xp.sets = (await call('export.clear_set', { k })).sets; } catch (e) { log(e.message, 'error'); }
}

/** Load motor...: a motorBench motor file -> results (Motor identification tab) + nameplate (motor data); path = null -> dialog */
export async function loadMotor(path = null) {
  if (path == null) {
    path = await openFile({ title: 'Load motorBench motor file', defaultPath: xp.mxmlDir || xp.info?.motors_dir,
                            filters: [{ name: 'motorBench motor (*.xml)', extensions: ['xml'] }] });
    if (!path) return false;
  }
  let r;
  try { r = await call('motor_xml.load', { path, pole_pairs: motor.pp }); } catch (e) {
    await messageBox('motorBench motor file', e.message);
    return false;
  }
  xp.mxmlDir = r.dir;
  const n = r.nameplate;
  if (n.pp != null) motor.pp = n.pp;
  if (n.i != null) motor.i = Number(n.i.toFixed(2));
  if (n.v != null) motor.v = Number(n.v.toFixed(1));
  if (n.n != null) motor.n = Math.round(n.n);
  refresh();
  return true;
}

// --------------------------------------------------------------------------------------- generate / build / program
/** _export_prepare: the engine's refusals as a box, the overwrite question; null when cancelled / invalid */
async function prepare() {
  const ctx = exportCtx();
  let c;
  try { c = await call('export.check', { ctx }); } catch (e) { log(e.message, 'error'); return null; }
  if (c.error) { await messageBox('Firmware export', c.error); return null; }
  let overwrite = false;
  if (c.exists) {
    if (!(await confirmBox('Firmware export', `${c.proj}\nalready contains files. Overwrite the generated files `
                           + '(other files in the folder are left alone)?'))) return null;
    overwrite = true;
  }
  return { ctx, overwrite, proj: c.proj };
}

const failed = (e, what) => {
  xp.status = [{ text: `${what}: ${e.message}`, tone: 'bad' }];
  if (!e.logged) log(e.message, 'error');
};

/** do_export: generate the project as configured (no button, as in the PyQt GUI: scripts / self-test); true when written */
export async function generate() {
  const p = await prepare();
  if (!p) return false;
  xp.running = true;
  xp.status = [{ text: 'generating ...', tone: '' }];
  try {
    const r = await call('export.generate', { ctx: p.ctx, overwrite: p.overwrite });
    xp.status = r.status;
    return true;
  } catch (e) {
    failed(e, 'failed');
    return false;
  } finally {
    xp.running = false;
  }
}

/** do_build_export: build the generated project (XC-DSC) + boot loader check (no button, as in the PyQt GUI) */
export async function build() {
  xp.running = true;
  xp.status = [{ text: 'building ...', tone: '' }];
  try {
    const r = await call('export.build', { ctx: exportCtx() });
    xp.status = r.status;
    return r.ok;
  } catch (e) {
    if (/has not been generated yet/.test(e.message)) { xp.status = []; await messageBox('Build', e.message); } else failed(e, 'build did not run');
    return false;
  } finally {
    xp.running = false;
  }
}

/** one click: generate as configured -> build -> boot loader compatibility check -> program over the UART -> verify */
export async function buildProgram() {
  if (app.sim) { await messageBox('Firmware export', 'Programming is not available in the simulation.'); return false; }
  const p = await prepare();
  if (!p) return false;
  const name = xp.name.trim();
  if (!(await confirmBox('Generate + build + program',
    `Generate ${name}.X, build it and program it into the board on ${conn.port} with the boot loader?\n\n`
    + 'The motor must be stopped (the boot request is ignored while it runs). The connection to the board is closed. '
    + (xp.harness ? 'Afterwards the generated firmware runs (with test harness): connect to tune again.'
      : 'Afterwards the generated firmware runs (no test harness): to tune again, load mb_float.X with the Boot loader tab.')))) return false;
  xp.running = true;
  xp.programming = true;
  xp.progress = 0;
  xp.status = [{ text: '1/4 generating ...', tone: '' }];
  try {
    const r = await call('export.build_program', { ctx: p.ctx, overwrite: p.overwrite, port: conn.port, xbaud: conn.baud,
                                                   elf: conn.elf || app.defaultElf });
    xp.progress = 1;
    xp.status = r.status;
    afterBootLoad(r);
    return true;
  } catch (e) {
    failed(e, 'failed');
    return false;
  } finally {
    xp.running = false;
    xp.programming = false;
  }
}

// _after_boot_load: a generated project is connected right away (without test harness: for the pyX2Cscope tab)
function afterBootLoad(r) {
  if (!r.verified || app.sim || app.connected || app.monitor) return;
  log(`generated firmware ${r.hex.split(/[\\/]/).pop()} loaded: connecting ${r.harness ? '' : 'for the pyX2Cscope tab '}...`);
  if (!r.harness) showTab('x2c');
  setTimeout(connect, 300);
}

// --------------------------------------------------------------------------------------- engine events
on('export_step', (s) => { xp.status = [{ text: s, tone: '' }]; });
on('boot_progress', (f) => { if (xp.programming) xp.progress = f; });
on('export_busy', (b) => { xp.running = b || xp.programming; });

// --------------------------------------------------------------------------------------- settings, export context
onLoad((s) => {
  if (s.xdir) xp.dir = s.xdir;
  if (validName(s.xname ?? '')) xp.name = s.xname;
  if (typeof s.xoc === 'number') xp.oc = Math.min(I_FULLSCALE_A, Math.max(1, s.xoc));
  if (['1', '2', '3', 's'].includes(s.xopt)) xp.opt = s.xopt;
  if (typeof s.xharness === 'boolean') xp.harness = s.xharness;
});
onSave(() => ({ ...(xp.dir ? { xdir: xp.dir } : {}), xname: xp.name, xopt: xp.opt, xoc: xp.oc, xharness: xp.harness }));
onExportCtx(() => ({
  export: { dir: xp.dir, name: xp.name, opt: xp.opt, oc: xp.oc, nmot: xp.nmot, m1name: xp.m1name, harness: xp.harness },
}));
