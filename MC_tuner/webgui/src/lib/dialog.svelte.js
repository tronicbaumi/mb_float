// modal dialogs (Dialog.svelte shows them):
//   await askMotorData()                         -> true / false
//   await confirmBox(title, text)                -> true / false (Yes / No)
//   await messageBox(title, text)
//   await promptBox(title, text, value)          -> the text entered, or null (Cancel)
//   await choiceBox(title, text, ['A', 'B'])     -> index of the button pressed, or -1 (Escape)
// File dialogs are native: openFile / saveFile / openDir of lib/engine.js.
import { motor } from './state.svelte.js';

export const dlg = $state({ open: false, kind: '', title: '', text: '', motor: null, value: '', password: false, choices: [],
                            resolve: null });

function show(kind, title, text, extra = {}) {
  return new Promise((resolve) => Object.assign(dlg, { open: true, kind, title, text, ...extra, resolve }));
}

export function closeDialog(result) {
  const r = dlg.resolve;
  Object.assign(dlg, { open: false, resolve: null });
  r?.(result);
}

/** nameplate data before a turnkey run; OK writes the values back to the motor data (true), Cancel: false */
export async function askMotorData() {
  const ok = await show('motor', 'Motor data', '', { motor: { ...motor } });
  if (ok) Object.assign(motor, dlg.motor);
  return !!ok;
}

export const confirmBox = (title, text) => show('confirm', title, text).then((r) => !!r);
export const messageBox = (title, text) => show('message', title, text);

/** opts.password: the input hides the text */
export async function promptBox(title, text, value = '', opts = {}) {
  const ok = await show('prompt', title, text, { value: String(value ?? ''), password: !!opts.password });
  const v = dlg.value;
  dlg.value = '';
  return ok ? v : null;
}

export async function choiceBox(title, text, choices) {
  const r = await show('choice', title, text, { choices: [...choices] });
  return typeof r === 'number' ? r : -1;
}
