// pyX2Cscope tab: state and actions (the page is X2c.svelte, its plots X2cScope.svelte; PyQt: x2c_tab.py)
//   * Variables: every variable of the ELF (or the SFRs of the device) as a tree, filter by text or wildcards (* ?)
//   * Watch: read / write any variable, live refresh, per row scale / offset / unit / number format, trend plot
//   * Scope: up to 8 channels, trigger (source, edge, level, pre-trigger, auto / normal), sample time factor,
//     single / continuous capture, two cursors, CSV / PNG export
//   * The set-up (watch list, scope channels, trigger) is kept in the settings (key x2c, as the PyQt GUI) and can be
//     saved / loaded as JSON.
// The serial line has one user at a time: the tab sends one short batch of transfers per tick (engine x2c.tick, about
// every 50 ms when there is something to do) and pauses while a job runs (the engine refuses the tick then, too).
import { call, on, openFile, saveFile } from '../lib/engine.js';
import { app, conn, log, onConnected, onLoad, onSave } from '../lib/state.svelte.js';
import { showTab } from '../lib/nav.svelte.js';
import { auto } from '../lib/autoconnect.svelte.js';
import { messageBox } from '../lib/dialog.svelte.js';

export const MAX_CHANNELS = 8;
export const COLORS = [[90, 170, 255], [255, 120, 70], [120, 220, 120], [240, 200, 80], [200, 120, 240], [80, 220, 220],
                       [240, 110, 170], [200, 200, 200]];
export const FORMATS = ['auto', 'dec', 'hex', 'bin'];
export const NO_TRIG = '(none - free running)';
const TS_US = 50;                                        // core.TS: period of the X2Cscope update call (20 kHz ISR)
const NO_LIST = 'no variable list - connect or load the ELF';

export const xs = $state({
  sess: null,                    // {mode: 'shared' | 'own', kind, elf, port, device} or null (not connected)
  sfr: false,                    // the list shows the SFRs of the device instead of the firmware variables
  filter: '',
  nmatch: 0,
  count: NO_LIST,
  countErr: false,
  listBusy: false,
  rows: [],                      // watch rows {id, name, sfr, live, scale, offset, unit, fmt, trend, desc, value, got, setText}
  wsel: [],                      // ids of the selected watch rows
  chans: [],                     // scope channels {name, sfr, on, gain, offset, color: [r, g, b]}
  csel: [],                      // indices of the selected channels
  live: true, interval: 250,
  factor: 1, ts: TS_US, trig: NO_TRIG, mode: 0, edge: 0, level: 0, pre: 20,
  trendWin: 30,
  scope: 'idle',                 // idle / arm / wait
  cont: false,
  cursors: false,
  cur: [0, 0],                   // cursor A / B [ms]
  plotTab: 'scope',              // 'scope' | 'trend'
  nbuf: {},                      // channel set -> samples per channel (from the target)
  trendV: 0,                     // bumps when the trend history changed
});

// big / replaced-as-a-whole things: not deep reactive
class Raw {
  lists = $state.raw({ vars: [], sfrs: [] });
  tree = $state.raw({ roots: [], nodes: new Map(), prefixes: new Map(), names: [], nameset: new Set() });
  accept = $state.raw(null);                            // Set of the paths shown (filter), null: all
  expanded = $state.raw(new Set());
  selected = $state.raw(new Set());
  last = $state.raw(null);                              // last capture {t: [s], data: {name: raw[]}, trig}
}
export const raw = new Raw();
const hist = new Map();                                  // watch row id -> {t: [], v: []} (trend, s since trendT0)
let trendT0 = Date.now() / 1000;
let anchor = null;                                       // tree: shift-click range start

// ======================================================================================= value formatting (x2c_session)
/** Python format(v, '.<p>g') */
export function fmtG(v, p = 6) {
  if (typeof v !== 'number') return String(v);
  if (Number.isNaN(v)) return 'nan';
  if (!Number.isFinite(v)) return v > 0 ? 'inf' : '-inf';
  if (v === 0) return Object.is(v, -0) ? '-0' : '0';
  const [mant, e] = v.toExponential(p - 1).split('e');
  const x = Number(e);
  const strip = (s) => (s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s);
  if (x < -4 || x >= p) return `${strip(mant)}e${x < 0 ? '-' : '+'}${String(Math.abs(x)).padStart(2, '0')}`;
  return strip(v.toFixed(Math.max(0, p - 1 - x)));
}

/** _num: an integer as it is, else 6 significant digits */
export const numText = (v, int = false) => (int && Number.isInteger(v) ? String(v) : fmtG(v));

const isErr = (v) => v !== null && typeof v === 'object' && !Array.isArray(v) && 'err' in v;

/** text of a watch value: enum name, hex / bin of the raw integer, or the scaled number (format_value) */
export function formatValue(val, row) {
  if (val === null || val === undefined) return 'no reply';
  if (isErr(val)) return `error: ${val.err}`;
  const d = row.desc ?? {};
  const int = !!d.integer;
  if (Array.isArray(val)) {
    const body = val.slice(0, 8).map((v) => numText(v, int)).join(', ');
    return `[${body}${val.length > 8 ? ', ...' : ''}]  (${val.length})`;
  }
  if (typeof val !== 'number') return String(val);
  const fmt = row.fmt ?? 'auto';
  if (int && (fmt === 'hex' || fmt === 'bin') && Number.isFinite(val)) {
    const bits = Number(d.bits ?? 32);
    let iv = BigInt(Math.trunc(val));
    if (iv < 0n) iv &= (1n << BigInt(bits)) - 1n;
    return fmt === 'hex' ? `0x${iv.toString(16).toUpperCase().padStart(Math.floor((bits + 3) / 4), '0')}`
                         : `0b${iv.toString(2).padStart(bits, '0')}`;
  }
  const en = d.enum ?? {};
  if (Object.keys(en).length && fmt === 'auto' && Number.isFinite(val)) {
    const inv = new Map(Object.entries(en).map(([k, v]) => [v, k]));
    const iv = Math.trunc(val);
    if (inv.has(iv)) return `${inv.get(iv)} (${iv})`;
  }
  const scale = row.scale ?? 1, ofs = row.offset ?? 0;
  if (scale === 1 && ofs === 0) return numText(val, int);
  return fmtG(val * scale + ofs);
}

const pyRound = (x) => {                                 // Python round(): half to even
  const r = Math.round(x);
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
};
const FLOAT_RE = /^[+-]?((\d+(_\d+)*)?\.?(\d+(_\d+)*)?([eE][+-]?\d+)?|inf|infinity|nan)$/i;
function pyFloat(t) {
  if (!FLOAT_RE.test(t) || !/\d|inf|nan/i.test(t)) throw new Error(`could not convert string to float: '${t}'`);
  const s = t.replace(/_/g, '').toLowerCase();
  if (/inf/.test(s)) return s.startsWith('-') ? -Infinity : Infinity;
  if (/nan/.test(s)) return NaN;
  return Number(s);
}

/** raw value to write for the text typed in 'Set value' (scaled units; enum names and 0x / 0b raw integers too);
 *  throws Error (parse_value) */
export function parseValue(text, row) {
  const t = String(text).trim();
  const d = row.desc ?? {};
  if (!t) throw new Error('empty');
  if (d.array) throw new Error('arrays: watch and write the single elements (name[i])');
  const en = d.enum ?? {};
  if (Object.hasOwn(en, t)) return en[t];
  const tl = t.toLowerCase().replace(/^[+-]+/, '');
  if (/^0[xbo]/.test(tl)) {
    const m = /^([+-]?)0([xbo])([0-9a-f]+(_[0-9a-f]+)*)$/i.exec(t);
    const base = m ? { x: 16, b: 2, o: 8 }[m[2].toLowerCase()] : 0;
    const digits = m ? m[3].replace(/_/g, '') : '';
    if (!m || [...digits].some((c) => parseInt(c, 16) >= base)) throw new Error(`invalid literal for int() with base 0: '${t}'`);
    const v = parseInt(digits, base);
    return m[1] === '-' ? -v : v;
  }
  const scale = row.scale ?? 1, ofs = row.offset ?? 0;
  if (scale === 0) throw new Error('scale is 0');
  let rawv = (pyFloat(t) - ofs) / scale;
  if (d.integer) {
    if (!Number.isFinite(rawv)) throw new Error('cannot convert float to integer');
    rawv = pyRound(rawv);
  }
  const { lo, hi } = d;
  if (lo != null && hi != null && !(lo <= rawv && rawv <= hi)) {
    const shown = d.integer || !Number.isInteger(rawv) ? fmtRepr(rawv) : `${rawv}.0`;
    throw new Error(`${shown} outside the range of the type [${lo}, ${hi}]`);
  }
  return rawv;
}
const fmtRepr = (v) => (Number.isFinite(v) ? String(v) : fmtG(v));

// ======================================================================================= variable tree (x2c_session)
const TOKEN = /\[[^\]]*\]|[^.[\]]+/g;
/** 'mcf.motor.meas.vdc[0]' -> ['mcf', 'motor', 'meas', 'vdc', '[0]'] */
export const splitName = (name) => name.match(TOKEN) ?? [name];

/** tree path of every name: split at '.' and '[i]', but the index of an array with only that one element stays on the
 *  variable ('theta[0]' instead of 'theta' -> '[0]') */
export function treeTokens(names) {
  const count = new Map();
  const toks = new Map(names.map((n) => [n, splitName(n)]));
  for (const [n, t] of toks) {
    if (t.length >= 2 && t[t.length - 1].startsWith('[')) {
      const base = n.slice(0, n.length - t[t.length - 1].length);
      count.set(base, (count.get(base) ?? 0) + 1);
    }
  }
  for (const [n, t] of toks) {
    const k = t.length;
    if (k >= 2 && t[k - 1].startsWith('[') && !t[k - 2].startsWith('[') && count.get(n.slice(0, n.length - t[k - 1].length)) === 1) {
      toks.set(n, [...t.slice(0, k - 2), t[k - 2] + t[k - 1]]);
    }
  }
  return toks;
}

/** name shown in the tab: without the '[0]' of a one-element array */
export function display(name, names = raw.tree.nameset) {
  if (name.endsWith('[0]') && !names.has(`${name.slice(0, -3)}[1]`)) return name.slice(0, -3);
  return name;
}

function natkey(s) {
  return s.split(/(\d+)/).map((t) => (/^\d+$/.test(t) ? { n: Number(t), s: t } : t.toLowerCase()));
}
export function natCompare(a, b) {
  const ka = natkey(a), kb = natkey(b);
  for (let i = 0; i < Math.min(ka.length, kb.length); i++) {
    const x = ka[i], y = kb[i];
    if (typeof x === 'object' && typeof y === 'object') {
      if (x.n !== y.n) return x.n < y.n ? -1 : 1;
      if (x.s !== y.s) return x.s.length - y.s.length || (x.s < y.s ? -1 : 1);
    } else if (x !== y) {
      const xs_ = typeof x === 'object' ? x.s : x, ys_ = typeof y === 'object' ? y.s : y;
      return xs_ < ys_ ? -1 : 1;
    }
  }
  return ka.length - kb.length;
}

/** variable tree: names split at '.' and '[i]' - a structure / an array is one entry that unfolds (_x2c_fill_list) */
export function fillList() {
  const items = [...(xs.sfr ? raw.lists.sfrs : raw.lists.vars)];
  const names = new Set(items);
  const nodes = new Map(), roots = [], prefixes = new Map();
  const toks = treeTokens(items);
  for (const name of [...items].sort(natCompare)) {
    let parent = null, path = '';
    const pref = [];
    for (const tok of toks.get(name)) {
      path = !path || tok.startsWith('[') ? path + tok : `${path}.${tok}`;
      pref.push(path);
      let it = nodes.get(path);
      if (!it) {
        it = { path, label: tok.endsWith('[0]') && !tok.startsWith('[') ? tok.slice(0, -3) : tok, isVar: names.has(path),
               children: [] };
        (parent ? parent.children : roots).push(it);
        nodes.set(path, it);
      }
      parent = it;
    }
    prefixes.set(name, pref);
  }
  raw.tree = { roots, nodes, prefixes, names: items, nameset: names };
  raw.expanded = new Set();
  raw.selected = new Set();
  applyFilter();
}

let filterTimer = null;
/** the filter text changed: apply it 150 ms after the last key */
export function filterChanged() {
  clearTimeout(filterTimer);
  filterTimer = setTimeout(applyFilter, 150);
}

export function applyFilter() {
  const t = xs.filter.trim();
  const { names, prefixes, nodes } = raw.tree;
  let accept = null;
  if (!t) {
    xs.nmatch = names.length;
  } else {
    let hit;
    if (t.includes('*') || t.includes('?')) {           // wildcards; anything else literal (also [i])
      const rx = new RegExp(t.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.'), 'i');
      hit = names.filter((n) => rx.test(n));
    } else {
      const tl = t.toLowerCase();
      hit = names.filter((n) => n.toLowerCase().includes(tl));
    }
    xs.nmatch = hit.length;
    accept = new Set();
    for (const n of hit) for (const p of prefixes.get(n) ?? [n]) accept.add(p);   // the variable and every structure above
  }
  raw.accept = accept;
  if (accept !== null && xs.nmatch <= 300) raw.expanded = new Set([...nodes.values()].filter((n) => n.children.length).map((n) => n.path));
  const nAll = names.length;
  xs.count = nAll ? `${xs.nmatch} of ${nAll} ${xs.sfr ? 'SFRs' : 'variables'}` : NO_LIST;
  xs.countErr = false;
}

/** the tree entries shown: [{n: node, depth}] (filtered, folded) */
export function visibleRows(tree = raw.tree, accept = raw.accept, expanded = raw.expanded) {
  const out = [];
  const walk = (list, depth) => {
    for (const n of list) {
      if (accept && !accept.has(n.path)) continue;
      out.push({ n, depth });
      if (n.children.length && expanded.has(n.path)) walk(n.children, depth + 1);
    }
  };
  walk(tree.roots, 0);
  return out;
}

export function toggleExpand(path) {
  const e = new Set(raw.expanded);
  if (e.has(path)) e.delete(path); else e.add(path);
  raw.expanded = e;
}

/** click on a tree entry (ctrl: toggle, shift: range) */
export function treeClick(path, ev = {}) {
  let sel;
  if (ev.shiftKey && anchor) {
    const vis = visibleRows().map((r) => r.n.path);
    const a = vis.indexOf(anchor), b = vis.indexOf(path);
    sel = new Set(ev.ctrlKey ? raw.selected : []);
    if (a >= 0 && b >= 0) for (const p of vis.slice(Math.min(a, b), Math.max(a, b) + 1)) sel.add(p);
  } else if (ev.ctrlKey) {
    sel = new Set(raw.selected);
    if (sel.has(path)) sel.delete(path); else sel.add(path);
    anchor = path;
  } else {
    sel = new Set([path]);
    anchor = path;
  }
  raw.selected = sel;
}

export function treeDouble(node) {
  if (node.isVar) addWatch(node.path, xs.sfr);            // structures / arrays: the double click unfolds them
  else if (node.children.length) toggleExpand(node.path);
}

function itemVars(node, out, visibleOnly) {
  if (node.isVar) { out.push(node.path); return; }
  const acc = raw.accept;
  for (const ch of node.children) if (!visibleOnly || acc === null || acc.has(ch.path)) itemVars(ch, out, visibleOnly);
}

/** the variables of the selected tree entries (a structure / array: the variables in it), in the order shown */
export function selectedNames() {
  const out = [];
  for (const { n } of visibleRows()) if (raw.selected.has(n.path)) itemVars(n, out, true);
  return [...new Set(out)];
}

export function addSelected(where) {
  const names = selectedNames();
  if (!names.length) return;
  if (where === 'watch') {
    if (names.length > 200) log(`pyX2Cscope: ${names.length} variables selected - the first 200 are added`);
    for (const n of names.slice(0, 200)) addWatch(n, xs.sfr);
  } else {
    for (const n of names) if (!addChan(n, xs.sfr)) break;
  }
}

// ============================================================================================== connection / list
export const connElf = () => conn.elf || app.defaultElf;
/** ELF of the connected firmware, else the ELF of the connection panel */
export const tabElf = () => (xs.sess ? xs.sess.elf : connElf());

let info = null;
async function x2cInfo() {
  info ??= await call('x2c.info');
  return info;
}

let autoTs = false;                                       // xs.ts came from the firmware (pwm_frequency)

/** the target changed (connect / disconnect): new variable list, re-describe the rows (_x2c_new_session) */
function setSession(s) {
  xs.sess = s && s.mode !== 'none' ? { mode: s.mode, kind: s.kind, elf: s.elf, port: s.port, device: s.device ?? '' } : null;
  for (const r of xs.rows) { r.desc = null; r.value = null; r.got = false; }
  readOnce = true;
  if (!xs.sess) { xs.scope = 'idle'; return; }
  raw.lists = { vars: s.vars ?? [], sfrs: s.sfrs ?? [] };
  fillList();
  // scope time base: the control period the firmware tells (control_frequency of a generated project); back to 50 us for a
  // firmware that does not tell it, unless the time base was set by hand / a set-up file
  if (Number.isFinite(s.ts_us)) {
    const ts = Math.round(s.ts_us * 1000) / 1000;
    if (Math.abs(ts - xs.ts) > 1e-6) log(`pyX2Cscope tab: scope time base ${ts} us (control rate ${(1e3 / ts).toFixed(3)} kHz of the firmware)`);
    xs.ts = ts;
    autoTs = true;
  } else if (autoTs) {
    xs.ts = TS_US;
    autoTs = false;
  }
  if (xs.scope === 'wait') xs.scope = 'arm';
}

export async function refreshSession() {
  try {
    setSession(await call('x2c.session'));
  } catch (e) {
    log(`pyX2Cscope tab: ${e.message}`, 'error');
  }
}

onConnected(async (res) => {
  const automatic = auto.connecting;                     // read before the await: the connect has returned by then
  await refreshSession();
  // a firmware without the tuner harness: only this tab works - shown after Connect, not after the automatic connection
  // (the GUI stays e.g. on Turnkey, whose Run loads the harness itself)
  if (res.monitor && !automatic) showTab('x2c');
});
on('connected', (c) => { if (!c) setSession(null); });
on('engine-exit', () => setSession(null));

/** 'Load variables from ELF': the variable list without a connection (browsing only) */
export async function loadElfList() {
  const elf = tabElf();
  if (xs.listBusy) return;
  xs.count = 'reading the ELF ...';
  xs.countErr = false;
  xs.listBusy = true;
  try {
    const r = await call('x2c.elf_list', { elf });
    if (r.missing) {
      applyFilter();
      await messageBox('pyX2Cscope', `ELF not found:\n${elf}`);
      return;
    }
    raw.lists = { vars: r.vars, sfrs: r.sfrs };
    fillList();
  } catch (e) {
    xs.count = e.message;
    xs.countErr = true;
  } finally {
    xs.listBusy = false;
  }
}

// ======================================================================================================= watch list
let nextId = 1;
export function addWatch(name, sfr = false, cfg = {}) {
  if (xs.rows.some((r) => r.name === name && r.sfr === !!sfr)) return;
  const id = Math.max(0, ...xs.rows.map((r) => r.id), nextId - 1) + 1;
  nextId = id + 1;
  xs.rows.push({
    id, name, sfr: !!sfr, live: cfg.live ?? true, scale: Number(cfg.scale ?? 1), offset: Number(cfg.offset ?? 0),
    unit: String(cfg.unit ?? ''), fmt: FORMATS.includes(cfg.fmt) ? cfg.fmt : 'auto', trend: !!cfg.trend,
    desc: null, value: null, got: false, setText: '',
  });
  hist.set(id, { t: [], v: [] });
  readOnce = true;
}

export const rowById = (id) => xs.rows.find((r) => r.id === id);

/** scale / offset typed: a number, else the old value stays */
export function setRowNum(r, key, text) {
  const v = pyFloatOrNull(text);
  if (v !== null) r[key] = v;
  return numText(r[key]);
}
const pyFloatOrNull = (t) => { try { return pyFloat(String(t).trim()); } catch { return null; } };

/** 'Set value' + Enter: queue the write (the next tick writes and reads back) */
export function writeRow(r, text) {
  const txt = String(text).trim();
  if (!txt) return;
  if (r.desc == null) { log(`pyX2Cscope: ${r.name} - not connected / type not known yet, not written`); return; }
  let rawv;
  try { rawv = parseValue(txt, r); } catch (e) { log(`pyX2Cscope: ${r.name} = '${txt}' not written: ${e.message}`); return; }
  writes.push({ id: r.id, name: r.name, sfr: r.sfr, value: rawv });
}

export function watchClick(id, ev = {}) {
  if (ev.ctrlKey) xs.wsel = xs.wsel.includes(id) ? xs.wsel.filter((x) => x !== id) : [...xs.wsel, id];
  else if (ev.shiftKey && xs.wsel.length) {
    const ids = xs.rows.map((r) => r.id);
    const a = ids.indexOf(xs.wsel[xs.wsel.length - 1]), b = ids.indexOf(id);
    xs.wsel = ids.slice(Math.min(a, b), Math.max(a, b) + 1);
  } else xs.wsel = [id];
}
const selectedWatch = () => xs.rows.map((r, i) => (xs.wsel.includes(r.id) ? i : -1)).filter((i) => i >= 0);

export function removeWatch(all = false) {
  if (all) xs.rows = [];
  else xs.rows = xs.rows.filter((r) => !xs.wsel.includes(r.id));
  for (const id of [...hist.keys()]) if (!xs.rows.some((r) => r.id === id)) hist.delete(id);
  xs.wsel = xs.wsel.filter((id) => xs.rows.some((r) => r.id === id));
  xs.trendV++;
}

export function moveWatch(d) {
  const sel = selectedWatch();
  if (sel.length !== 1) return;
  const i = sel[0], j = i + d;
  if (j >= 0 && j < xs.rows.length) {
    const rows = [...xs.rows];
    [rows[i], rows[j]] = [rows[j], rows[i]];
    xs.rows = rows;
  }
}

export function watchToScope() {
  for (const i of selectedWatch()) {
    const r = xs.rows[i];
    if (!addChan(r.name, r.sfr, { gain: r.scale, offset: r.offset })) break;
  }
}

export function readAll() { readOnce = true; }

// =================================================================================================== scope channels
export function addChan(name, sfr = false, cfg = {}) {
  if (xs.chans.some((c) => c.name === name && c.sfr === !!sfr)) return true;
  if (xs.chans.length >= MAX_CHANNELS) { log(`pyX2Cscope: the scope has max. ${MAX_CHANNELS} channels`); return false; }
  const used = new Set(xs.chans.map((c) => c.color.join(',')));
  const color = cfg.color ?? COLORS.find((c) => !used.has(c.join(','))) ?? COLORS[xs.chans.length % COLORS.length];
  xs.chans.push({ name, sfr: !!sfr, on: cfg.on ?? true, gain: Number(cfg.gain ?? 1), offset: Number(cfg.offset ?? 0),
                  color: color.map((x) => Math.round(Number(x))) });
  chansChanged();
  return true;
}

/** the trigger source list follows the channels (selection kept by name) */
export function trigOptions() {
  return [NO_TRIG, ...xs.chans.map((c) => display(c.name))];
}
function chansChanged() {
  if (!trigOptions().includes(xs.trig)) xs.trig = NO_TRIG;
  xs.csel = xs.csel.filter((i) => i < xs.chans.length);
}

export function chanClick(i, ev = {}) {
  if (ev.ctrlKey) xs.csel = xs.csel.includes(i) ? xs.csel.filter((x) => x !== i) : [...xs.csel, i];
  else xs.csel = [i];
}

export function removeChan(all = false) {
  if (all) xs.chans = [];
  else xs.chans = xs.chans.filter((_, i) => !xs.csel.includes(i));
  xs.csel = [];
  chansChanged();
}

export const chanKey = () => JSON.stringify(xs.chans.map((c) => [c.name, c.sfr]));

/** 'Sample time factor' read-out: sample time, record length (_x2c_sample_text) */
export function sampleText() {
  const dt = xs.factor * xs.ts;
  let txt = dt ? `${fmtG(dt, 4)} us (${fmtG(1e3 / dt, 4)} kHz)` : '';
  const n = xs.nbuf[chanKey()];
  if (n) txt += `, record ${fmtG(n * dt * 1e-3, 4)} ms`;
  return txt;
}

// ============================================================================================================ scope
export async function scopeStart(continuous) {
  if (!xs.chans.length) {
    await messageBox('pyX2Cscope', 'Add scope channels first (variable list -> Add to scope).');
    return;
  }
  const arrays = xs.rows.filter((r) => r.desc?.array).map((r) => r.name);
  if (xs.chans.some((c) => arrays.includes(c.name))) {
    await messageBox('pyX2Cscope', 'Arrays can not be scope channels - use the elements (name[i]).');
    return;
  }
  xs.cont = continuous;
  scopeToken++;
  xs.scope = 'arm';
}

export function scopeStop() {
  scopeToken++;
  xs.scope = 'idle';
}

function trigCfg() {
  const c = xs.chans.find((ch) => display(ch.name) === xs.trig);
  if (!c || xs.trig === NO_TRIG) return null;
  return { name: c.name, sfr: c.sfr, level: xs.level, rising: xs.edge === 0, normal: xs.mode === 1, pre_pct: xs.pre };
}

function showCapture(data, pre, trig, factor) {
  const keys = Object.keys(data);
  if (!keys.length) return;
  const n = Math.min(...keys.map((k) => data[k].length));
  const dt = factor * xs.ts * 1e-6;
  const t = Array.from({ length: n }, (_, i) => (i - (trig ? pre : 0)) * dt);
  const d = {};
  for (const k of keys) d[k] = data[k].slice(0, n).map((v) => (v === null ? NaN : v));
  raw.last = { t, data: d, trig };
  if (xs.cursors && n) {                                 // keep the cursors inside the record
    const t0 = t[0] * 1e3, t1 = t[n - 1] * 1e3;
    xs.cur = xs.cur.map((c, k) => (t0 <= c && c <= t1 ? c : t0 + (t1 - t0) * (k === 0 ? 0.25 : 0.75)));
  }
}

export function cursorToggle(onoff) {
  xs.cursors = onoff;
  const last = raw.last;
  if (onoff && last && last.t.length) {
    const t0 = last.t[0] * 1e3, t1 = last.t[last.t.length - 1] * 1e3;
    xs.cur = [t0 + (t1 - t0) * 0.25, t0 + (t1 - t0) * 0.75];
  }
}

function searchsorted(t, x) {
  let lo = 0, hi = t.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (t[m] < x) lo = m + 1; else hi = m; }
  return lo;
}

/** the cursor read-out: head line + one line per channel shown (_x2c_cursor_text) */
export function cursorText() {
  const last = raw.last;
  if (!xs.cursors || !last || !last.t.length) return '';
  const tms = last.t.map((v) => v * 1e3);
  const [a, b] = xs.cur;
  const clip = (i) => Math.min(Math.max(i, 0), tms.length - 1);
  const parts = [];
  for (const c of xs.chans) {
    if (!c.on || !(c.name in last.data)) continue;
    const y = last.data[c.name];
    const ia = clip(searchsorted(tms, a)), ib = clip(searchsorted(tms, b));
    const ya = y[ia] * c.gain + c.offset, yb = y[ib] * c.gain + c.offset;
    const nm = display(c.name).split('.').slice(-2).join('.');
    parts.push(`${nm}: A ${fmtG(ya, 5)}  B ${fmtG(yb, 5)}  B-A ${fmtG(yb - ya, 5)}`);
  }
  const dt = b - a;
  const head = `A ${fmtG(a, 4)} ms  B ${fmtG(b, 4)} ms  dt ${fmtG(dt, 4)} ms` + (dt ? ` (${fmtG(1e3 / Math.abs(dt), 4)} Hz)` : '');
  return [head, ...parts].join('\n');
}

/** scope plot data: [t_ms, y...] of the channels shown, and their series */
export function scopePlot() {
  const last = raw.last;
  const shown = xs.chans.filter((c) => c.on);
  const series = shown.map((c) => ({ label: display(c.name), color: `rgb(${c.color.join(',')})` }));
  if (!last) return { data: null, series, vline: null };
  const data = [last.t.map((v) => v * 1e3),
                ...shown.map((c) => (last.data[c.name] ? last.data[c.name].map((v) => v * c.gain + c.offset) : last.t.map(() => null)))];
  return { data, series, vline: last.trig ? 0 : null };
}

// ============================================================================================================ trend
/** trend plot data: the rows with 'Trend' ticked within the time window */
export function trendPlot() {
  const want = xs.rows.filter((r) => r.trend);
  const series = want.map((r, k) => ({ label: display(r.name) + (r.unit ? ` [${r.unit}]` : ''),
                                       color: `rgb(${COLORS[k % COLORS.length].join(',')})` }));
  const now = Date.now() / 1000 - trendT0;
  const t0 = now - xs.trendWin;
  const times = new Set();
  for (const r of want) for (const t of hist.get(r.id)?.t ?? []) if (t >= t0) times.add(t);
  const x = [...times].sort((a, b) => a - b);
  const at = new Map(x.map((t, i) => [t, i]));
  const ys = want.map((r) => {
    const y = new Array(x.length).fill(null);
    const h = hist.get(r.id);
    if (h) h.t.forEach((t, i) => { if (at.has(t)) y[at.get(t)] = h.v[i] * r.scale + r.offset; });
    return y;
  });
  return { data: [x, ...ys], series };
}

export function trendClear() {
  for (const h of hist.values()) { h.t.length = 0; h.v.length = 0; }
  trendT0 = Date.now() / 1000;
  xs.trendV++;
}
export const trendSamples = (id) => hist.get(id)?.t.length ?? 0;

// ============================================================================================================ ticks
let inflight = false;
let readOnce = false;
let nextWatch = 0;
let writes = [];
let scopeToken = 0;
let nextScope = 0;
let autoDeadline = null;
export const scopeInfo = { autoForced: false, armedTrig: false, armedPre: 0, armedFactor: 1, captures: 0 };
let jobSinceArm = false;

on('busy', (b) => { if (b) jobSinceArm = true; });    // a tuner job re-configures the scope: re-arm after it

async function tick() {
  const sess = xs.sess;
  if (!sess || inflight || app.busy) return;
  const now = Date.now() / 1000;
  const w = writes;
  writes = [];
  const ref = (r) => ({ id: r.id, name: r.name, sfr: r.sfr });
  const describe = xs.rows.filter((r) => r.desc == null).map(ref);
  let reads = [];
  const once = readOnce;
  if (readOnce || (xs.live && now >= nextWatch)) {
    reads = xs.rows.filter((r) => (readOnce || r.live) && !r.desc?.error).map(ref);
    nextWatch = now + xs.interval * 1e-3;
    readOnce = false;
  }
  const wrote = new Set(w.map((x) => x.id));
  reads.push(...xs.rows.filter((r) => wrote.has(r.id) && !reads.some((x) => x.id === r.id)).map(ref));
  let scope = null;
  const token = scopeToken;
  if (xs.scope === 'wait' && sess.mode !== 'own' && jobSinceArm) xs.scope = 'arm';
  const chans = xs.chans.map((c) => [c.name, c.sfr]);
  if (xs.scope === 'arm') {
    scopeInfo.autoForced = false;
    scope = { op: 'arm', chans, trig: trigCfg(), factor: xs.factor };
    jobSinceArm = false;
  } else if (xs.scope === 'wait' && now >= nextScope) {
    if (autoDeadline && now >= autoDeadline) {         // Auto: no trigger event in time - one capture without trigger
      scope = { op: 'arm', chans, trig: null, factor: xs.factor };
      scopeInfo.autoForced = true;
    } else scope = { op: 'poll' };
  }
  if (!(w.length || describe.length || reads.length || scope)) return;
  const trigOn = !!(scope && scope.op === 'arm' && scope.trig);
  const armKey = scope && scope.op === 'arm' ? JSON.stringify(chans) : null;
  inflight = true;
  let res;
  try {
    res = await call('x2c.tick', $state.snapshot({ describe, writes: w, reads, scope }));
  } catch (e) {
    log(`pyX2Cscope: ${e.message}`, 'error');
    return;
  } finally {
    inflight = false;
  }
  if (res.skipped) {                                     // nothing done: again at the next tick
    writes = [...w, ...writes];
    if (once) readOnce = true;
    return;
  }
  done(res, token, trigOn, armKey);
}

function done(res, token, trigOn, armKey) {
  const byId = new Map(xs.rows.map((r) => [String(r.id), r]));
  for (const [rid, d] of Object.entries(res.desc)) { const r = byId.get(rid); if (r) r.desc = d; }
  for (const [name, val, err] of res.writes) log(`pyX2Cscope: ${name} = ${val}` + (err ? ` FAILED: ${err}` : ''));
  const tt = res.t - trendT0;
  let trend = false;
  for (const [rid, v] of Object.entries(res.reads)) {
    const r = byId.get(rid);
    if (!r) continue;
    const val = 'err' in v ? { err: v.err } : 'nf' in v ? Number(v.nf === 'nan' ? NaN : v.nf === 'inf' ? Infinity : -Infinity) : v.v;
    r.value = val;
    r.got = true;
    if (typeof val === 'number') {
      const h = hist.get(r.id);
      if (h) {
        h.t.push(tt); h.v.push(val);
        if (h.t.length > 20000) { h.t.splice(0, h.t.length - 20000); h.v.splice(0, h.v.length - 20000); }
        if (r.trend) trend = true;
      }
    }
  }
  if (trend) xs.trendV++;
  const sc = res.scope;
  if (!sc || token !== scopeToken) return;              // stopped / restarted meanwhile
  const now = Date.now() / 1000;
  if (sc[0] === 'armed') {
    xs.scope = 'wait';
    scopeInfo.armedTrig = trigOn;
    scopeInfo.armedPre = sc[2];
    scopeInfo.armedFactor = sc[3];                       // read back from the target
    if (armKey !== null) xs.nbuf[armKey] = sc[1];
    nextScope = now + 0.05;
    const record = sc[1] * sc[3] * xs.ts * 1e-6;
    autoDeadline = trigOn && xs.mode === 0 ? now + Math.max(0.5, 3.0 * record) : null;
  } else if (sc[0] === 'waiting') {
    nextScope = now + 0.1;
  } else if (sc[0] === 'data') {
    showCapture(sc[1], sc[2], scopeInfo.armedTrig, scopeInfo.armedFactor);
    scopeInfo.captures++;
    xs.scope = xs.cont ? 'arm' : 'idle';
  } else if (sc[0] === 'error') {
    xs.scope = 'idle';
    log(`pyX2Cscope scope: ${sc[1]}`, 'error');
  }
}

setInterval(tick, 50);

// ============================================================================================================ files
export async function exportCsv(path) {
  const last = raw.last;
  if (!last) { await messageBox('pyX2Cscope', 'No capture yet.'); return false; }
  path ??= await saveFile({ title: 'Export capture', defaultPath: `${(await x2cInfo()).home}\\scope.csv`,
                            filters: [{ name: 'CSV', extensions: ['csv'] }] });
  if (!path) return false;
  const chans = xs.chans.filter((c) => c.name in last.data);
  const cols = chans.map((c) => last.data[c.name].map((v) => (Number.isFinite(v) ? v * c.gain + c.offset : null)));
  try {
    await call('x2c.export_csv', { path, t_ms: last.t.map((v) => v * 1e3), names: chans.map((c) => c.name), cols });
    return true;
  } catch (e) { log(`pyX2Cscope: ${e.message}`, 'error'); return false; }
}

/** png: a function that renders the plot shown -> data URL (X2c.svelte passes it) */
export async function exportPng(png, path) {
  path ??= await saveFile({ title: 'Save plot', defaultPath: `${(await x2cInfo()).home}\\scope.png`,
                            filters: [{ name: 'PNG', extensions: ['png'] }] });
  if (!path) return false;
  try {
    await call('x2c.save_png', { path, png_base64: png() });
    return true;
  } catch (e) { log(`pyX2Cscope: ${e.message}`, 'error'); return false; }
}

export async function saveSetup(path) {
  path ??= await saveFile({ title: 'Save pyX2Cscope set-up', defaultPath: `${(await x2cInfo()).home}\\x2c_setup.json`,
                            filters: [{ name: 'JSON', extensions: ['json'] }] });
  if (!path) return false;
  try {
    await call('x2c.save_setup', { path, cfg: $state.snapshot(config()) });
    return true;
  } catch (e) { log(`pyX2Cscope: ${e.message}`, 'error'); return false; }
}

export async function loadSetup(path) {
  path ??= await openFile({ title: 'Load pyX2Cscope set-up', defaultPath: (await x2cInfo()).home,
                            filters: [{ name: 'JSON', extensions: ['json'] }, { name: 'All files', extensions: ['*'] }] });
  if (!path) return false;
  let cfg;
  try {
    cfg = await call('x2c.load_setup', { path });
  } catch (e) {
    await messageBox('pyX2Cscope', e.message);
    return false;
  }
  applyConfig(cfg);
  return true;
}

export const tmpDir = async () => (await x2cInfo()).tmp;

// ========================================================================================== configuration (key x2c)
export function config() {
  return {
    watch: xs.rows.map((r) => ({ name: r.name, sfr: r.sfr, live: r.live, scale: r.scale, offset: r.offset, unit: r.unit,
                                 fmt: r.fmt, trend: r.trend })),
    scope: xs.chans.map((c) => ({ name: c.name, sfr: c.sfr, on: c.on, gain: c.gain, offset: c.offset, color: [...c.color] })),
    trig: xs.trig, mode: xs.mode, edge: xs.edge, level: xs.level, pre: xs.pre, factor: xs.factor, ts_us: xs.ts,
    live: xs.live, interval: xs.interval, trend_s: xs.trendWin,
  };
}

const clampNum = (v, lo, hi, int) => { const x = Math.min(hi, Math.max(lo, Number(v))); return int ? Math.round(x) : x; };

export function applyConfig(cfg) {
  if (!cfg || typeof cfg !== 'object' || Array.isArray(cfg)) return;
  try {
    xs.rows = [];
    hist.clear();
    for (const w of cfg.watch ?? []) {
      if (w && typeof w === 'object' && typeof w.name === 'string') {
        const { name, sfr, ...rest } = w;
        addWatch(name, !!sfr, rest);
      }
    }
    xs.chans = [];
    for (const c of (cfg.scope ?? []).slice(0, MAX_CHANNELS)) {
      if (c && typeof c === 'object' && typeof c.name === 'string') {
        const { name, sfr, ...rest } = c;
        addChan(name, !!sfr, rest);
      }
    }
    xs.trig = trigOptions().includes(String(cfg.trig ?? '')) ? String(cfg.trig) : NO_TRIG;
    if (Number.isInteger(cfg.mode)) xs.mode = cfg.mode;
    if (Number.isInteger(cfg.edge)) xs.edge = cfg.edge;
    const num = (k) => typeof cfg[k] === 'number';
    if (num('level')) xs.level = clampNum(cfg.level, -1e9, 1e9, false);
    if (num('ts_us')) xs.ts = clampNum(cfg.ts_us, 0.1, 100000, false);
    if (num('trend_s')) xs.trendWin = clampNum(cfg.trend_s, 1, 3600, false);
    if (num('pre')) xs.pre = clampNum(cfg.pre, 0, 100, true);
    if (num('factor')) xs.factor = clampNum(cfg.factor, 1, 65536, true);
    if (num('interval')) xs.interval = clampNum(cfg.interval, 50, 10000, true);
    if ('live' in cfg) xs.live = !!cfg.live;
    xs.trendV++;
  } catch (e) {
    log(`pyX2Cscope: set-up not restored: ${e.message}`, 'error');
  }
}

onLoad((s) => applyConfig(s.x2c));
onSave(() => ({ x2c: config() }));
