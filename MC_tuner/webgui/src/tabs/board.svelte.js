// Board editor (menu Options window): state and actions (the page is Board.svelte, its fields Board*.svelte); PyQt: board_tab.py
// The document lives in the engine (srv_board.py): every action returns the whole view of the editor (data, texts of the
// fields, the choices of every resource field and why its value is not possible, checks, YAML, pin usage, op-amps).
import { call, openFile, saveFile } from '../lib/engine.js';
import { choiceBox, messageBox } from '../lib/dialog.svelte.js';
import { log, onLoad, onSave } from '../lib/state.svelte.js';
import { showTab } from '../lib/nav.svelte.js';
import { hw, hwAdd, hwFill } from './hardware.svelte.js';

export const NONE_TEXT = '- not used -';
export const POLARITIES = ['active-high', 'active-low'];
export const GPIO_FLAGS = ['openDrain', 'startHigh', 'weakPullUp', 'weakPullDown'];
const FILTERS = [{ name: 'motorBench board file', extensions: ['yaml', 'yml'] }];

export const be = $state({
  unavailable: '',               // no device database: the text instead of the editor
  page: 'board',                 // sub tab of the editor
  side: 'checks',                // Checks / YAML / Pin usage
  fieldErr: {},                  // path -> why the text of a number field was refused (value unchanged)
  gpioName: '',                  // name for "Add GPIO"
  customRow: -1,                 // selected rows of the tables
  gpioRow: -1,
  dir: '',                       // folder of the last board file (settings key be_dir)
});

// the engine's view: raw (replaced as a whole after every action)
class View { value = $state.raw(null); }
export const view = new View();

/** a value of the document (path with dots; list items by index) */
export function get(path, dflt = undefined) {
  let node = view.value?.data;
  for (const k of path.split('.')) {
    if (Array.isArray(node) && /^\d+$/.test(k) && +k < node.length) node = node[+k];
    else if (node && typeof node === 'object' && !Array.isArray(node) && k in node) node = node[k];
    else return dflt;
  }
  return node;
}
export const isSet = (path) => get(path) != null;
/** the text of a line edit (Python repr of the value: 4.7e-06, 20000, 20000.0) */
export const text = (path) => view.value?.texts?.[path] ?? '';
export const choices = (path) => view.value?.choices?.[path] ?? { items: [], problem: '' };

function show(v) {
  if (!v) return;
  if (v.unavailable) { be.unavailable = v.unavailable; return; }
  be.fieldErr = v.field_error ? { [v.field_error.path]: v.field_error.text } : {};
  view.value = v;
  be.dir = v.be_dir ?? be.dir;
  if (!be.gpioName || v.gpio.includes(be.gpioName)) be.gpioName = v.gpio_free[0] ?? '';
  const nc = (get('peripherals.adc.custom') ?? []).length;
  if (be.customRow >= nc) be.customRow = nc - 1;
  if (be.gpioRow >= v.gpio.length) be.gpioRow = v.gpio.length - 1;
}

// one request after the other: each reply is the newest state of the document
let chain = Promise.resolve();
function act(method, params = {}) {
  const p = chain.then(async () => {
    try {
      const v = await call(method, params);
      show(v);
      return v;
    } catch (e) {
      if (!e.logged) log(e.message, 'error');
      throw e;
    }
  });
  chain = p.catch(() => {});
  return p;
}
const quiet = (p) => p.catch(() => null);
/** resolves when every action sent so far has been answered (self-test) */
export const boardIdle = () => chain;

// --------------------------------------------------------------------------------------- edits
export const setValue = (path, value) => quiet(act('board.set', { path, value: value ?? null }));
export const setText = (path, txt, number = false, integer = false) =>
  quiet(act('board.set_text', { path, text: txt, number, integer }));
export const setDevice = (name) => quiet(act('board.device', { name }));
export const setSection = (path, on) => quiet(act('board.section', { path, on }));
export const setAdc = (base, value) => quiet(act('board.adc', { base, value: value ?? null }));
export const setOpamp = (n, on) => quiet(act('board.opamp', { n, on }));
export const clearImpossible = () => quiet(act('board.clear'));

export async function customAdd() {
  const v = await quiet(act('board.custom_add'));
  if (v?.selected_row != null) be.customRow = v.selected_row;
}
export const customRemove = () => quiet(act('board.custom_remove', { row: be.customRow }));

export async function gpioAdd(name) {
  const v = await quiet(act('board.gpio_add', { name: (name ?? be.gpioName).trim() }));
  if (v && !v.gpio_refused) {
    be.gpioName = v.gpio_free[0] ?? '';
    if (v.selected_row != null) be.gpioRow = v.selected_row;
  }
}
export const gpioRemove = () => quiet(act('board.gpio_remove', { row: be.gpioRow }));

/** Supported PIMs: text separated by commas -> list (or removed) */
export function setPims(txt) {
  const list = txt.split(',').map((s) => s.trim()).filter(Boolean);
  return setValue('identification.supportedPims', list.length ? list : null);
}

// --------------------------------------------------------------------------------------- files
async function confirmDiscard() {
  if (!view.value?.modified) return true;
  return (await choiceBox('Board editor', 'Discard the unsaved changes of the board file?', ['Discard', 'Cancel'])) === 0;
}

/** New: the required entries for the device (default: the device of the board being edited) */
export async function newBoard({ device = null, ask = true } = {}) {
  if (ask && !(await confirmDiscard())) return false;
  return !!(await quiet(act('board.new', { device })));
}

/** Load...: path = null asks for the file; a reference board of the repository is opened as a copy */
export async function loadBoard({ path = null, ask = true } = {}) {
  if (ask && !(await confirmDiscard())) return false;
  if (path == null) {
    path = await openFile({ title: 'Load motorBench board file', defaultPath: be.dir || view.value?.boards_dir, filters: FILTERS });
    if (!path) return false;
  }
  try {
    const v = await act('board.load', { path });
    return !!v;
  } catch (e) {
    if (ask) await messageBox('Board editor', e.message);
    return false;
  }
}

/** Save / Save as...: path = null uses the file of the document (Save as: always asks) */
export async function saveBoard({ path = null, saveAs = false, ask = true } = {}) {
  const v = view.value;
  if (!v) return false;
  if (ask && v.errors.length) {
    const txt = v.errors.slice(0, 12).join('\n') + (v.errors.length > 12 ? '\n...' : '');
    const r = await choiceBox('Board editor', `The board file has ${v.errors.length} error(s); motorBench will not accept `
      + `it:\n\n${txt}\n\nSave it anyway?`, ['Save', 'Cancel']);
    if (r !== 0) return false;
  }
  if (path == null) path = saveAs ? '' : v.path;
  if (!path) {
    path = await saveFile({ title: 'Save motorBench board file', defaultPath: v.save_start, filters: FILTERS });
    if (!path) return false;
  }
  let res;
  try {
    res = await act('board.save', { path });
  } catch (e) {
    if (ask) await messageBox('Board editor', e.message);
    return false;
  }
  const same = (a, b) => a.toLowerCase() === b.toLowerCase();
  if (hw.custom.some((c) => same(c, res.path))) await hwFill(hw.selected);    // the Hardware tab shows the new content
  return true;
}

/** Use in Hardware tab: the saved file goes to the board list there, and that tab is shown */
export async function useInHardware() {
  const v = view.value;
  if (!(v?.path && !v.modified)) return;
  await hwAdd(v.path);
  showTab('top', 'hw');
}

// --------------------------------------------------------------------------------------- start-up, settings
export function initBoard() {
  return quiet(act('board.init', { be_dir: be.dir }));
}

onLoad((s) => {
  if (typeof s.be_dir === 'string') be.dir = s.be_dir;
  initBoard();
});
onSave(() => ({ be_dir: be.dir }));
