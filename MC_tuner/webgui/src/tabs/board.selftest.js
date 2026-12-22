// self-test of the Board editor window, menu Options (src/selftest.js runs it; npm run selftest -- --only board)
// New board, edit fields through the inputs / selection lists, checks + YAML preview follow, a refused number, the discard
// question, save to a temporary file, Use in Hardware tab, load it back. Nothing in hardware/boards is written.
import { call } from '../lib/engine.js';
import { closeDialog, dlg } from '../lib/dialog.svelte.js';
import { nav, showTab } from '../lib/nav.svelte.js';
import { be, boardIdle, get, loadBoard, newBoard, saveBoard, view } from './board.svelte.js';
import { hw, hwRemove, hwSelect } from './hardware.svelte.js';

export default async function selftest(t) {
  const { check, click, until, sleep } = t;
  // a window of the menu Options, no main tab
  showTab('turnkey');
  await sleep(100);
  check(![...document.querySelectorAll('.tabs button, [role="tab"]')].some((b) => b.textContent.trim() === 'Board editor'),
        'no Board editor tab');
  await click('Options');
  await sleep(100);
  await click('Board editor');
  check(await until(() => nav.board, 2000), 'Options > Board editor opens the window');
  const root = await t.scope('board');
  check(await until(() => !!view.value, 15000), 'board editor loaded');
  if (!view.value) return;
  check(!view.value.path && view.value.errors.length === 0,
        `starts with a valid copy of a reference board (${view.value.device}, ${view.value.errors.length} errors)`);
  check(view.value.devices.length >= 60, `all dsPIC33A devices selectable (${view.value.devices.length})`);
  const field = (path, tag = 'input') => root.querySelector(`${tag}[data-path="${path}"]`);
  const type = async (path, text) => {
    const el = field(path);
    if (!el) { check(false, `field ${path} not found`); return; }
    el.value = text;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    await sleep(20);
    await boardIdle();
    await sleep(20);
  };
  const pick = async (path, test) => {
    const el = field(path, 'select');
    const i = [...(el?.options ?? [])].findIndex((o) => test(o.textContent));
    if (i < 0) { check(false, `no choice for ${path}`); return; }
    el.value = String(i);
    el.dispatchEvent(new Event('change', { bubbles: true }));
    await sleep(20);
    await boardIdle();
    await sleep(20);
  };
  const options = (path) => [...(field(path, 'select')?.options ?? [])].map((o) => o.textContent);

  // ---- New
  check(await click('New'), 'New');
  await until(() => view.value.texts['identification.id'] === 'my-board', 5000);
  await sleep(50);
  check(view.value.errors.some((e) => e.includes('fullscale: missing')), 'new board: scaling still to be entered');
  check(/error\(s\)/.test(root.querySelector('.status')?.textContent ?? ''), 'status shows the errors');
  check(field('identification.id')?.value === 'my-board', 'ID field shows the new board');

  // ---- PWM outputs on remappable pins (PPS): empty = the fixed pin of the generator; a pin selected goes into the file
  await click('PWM / protection');
  const up = 'peripherals.pwm.pins.a.upper';
  const pins = root.querySelectorAll('[data-field="pwm-pins"] select');
  check(pins.length === 6, `PWM output pins: upper + lower of the three phases (${pins.length})`);
  check(options(up)[0] === `fixed pin ${view.value.pwm_fixed.a.upper}` && view.value.pwm_fixed.a.upper,
        `empty = the fixed pin (${options(up)[0]})`);
  check(options(up).length > 10, `remappable pins offered (${options(up).length - 1})`);
  await pick(up, (t) => /^R[A-K]\d+/.test(t));
  check(await until(() => typeof get(up, null) === 'string', 3000) && view.value.yaml.includes('pins:'),
        `remapped: ${get(up, null)} in the file`);
  await pick(up, (t) => t.startsWith('fixed pin'));
  check(await until(() => get(up, null) == null, 3000), 'back to the fixed pin');

  // ---- edit
  await click('Power stage');
  for (const [p, txt] of [['identification.id', 'selftest-board'], ['identification.displayName', 'Selftest board'],
                          ['characteristics.voltage.dcLink.fullscale', '75.9'], ['characteristics.voltage.dcLink.minimum', '12'],
                          ['characteristics.voltage.dcLink.maximum', '48'], ['characteristics.voltage.dcLink.default', '24'],
                          ['characteristics.voltage.dcLink.timeConstant', '4.7e-6'],
                          ['characteristics.current.phase.fullscale', '22'],
                          ['characteristics.current.phase.maximum.continuous', '10'],
                          ['characteristics.current.phase.timeConstant', '2e-7']]) await type(p, txt);
  check(get('characteristics.voltage.dcLink.fullscale') === 75.9 && field('characteristics.voltage.dcLink.timeConstant').value === '4.7e-06',
        'numbers entered (shown as the PyQt GUI does: 4.7e-06)');
  check(!view.value.errors.some((e) => e.includes('fullscale: missing')), 'checks follow: scaling no longer missing');
  await type('characteristics.voltage.dcLink.default', 'abc');
  check(get('characteristics.voltage.dcLink.default') === 24 && field('characteristics.voltage.dcLink.default').classList.contains('bad')
        && !!be.fieldErr['characteristics.voltage.dcLink.default'], 'text in a number field is refused and marked');
  await type('characteristics.voltage.dcLink.default', '24');

  await click('ADC');
  await pick('peripherals.adc.current.a.channel', (s) => s.startsWith('AD1'));
  const chA = get('peripherals.adc.current.a.channel');
  check(typeof chA === 'string' && get('peripherals.adc.current.a.signed') === false, `ADC channel selected (${chA})`);
  check(!options('peripherals.adc.current.b.channel').some((s) => s.startsWith(`${chA} `)), 'used channel not offered for another signal');
  await pick('peripherals.adc.current.b.channel', (s) => s.startsWith('AD2'));
  await pick('peripherals.adc.voltage.dcLink.channel', (s) => s.startsWith('AD3'));

  await click('PWM / protection');
  const op = field('peripherals.opamp.1');
  if (op && !op.disabled) {
    op.click();
    await sleep(20); await boardIdle(); await sleep(20);
    check(JSON.stringify(get('peripherals.opamp.enabled')) === '[1]', 'op-amp 1 enabled');
  }
  await click('Interfaces');
  const sect = field('peripherals.uart');
  sect.click();
  await sleep(20); await boardIdle(); await sleep(20);
  check(get('peripherals.uart') != null && !field('peripherals.uart.pins.RX', 'select').disabled, 'optional section switched on');
  await pick('peripherals.uart.pins.RX', (s) => /^R[A-Z]\d/.test(s));
  const rx = get('peripherals.uart.pins.RX');
  check(!options('peripherals.uart.pins.TX').some((s) => s.split(' ')[0] === rx), `RX pin ${rx} not offered for TX`);

  await click('GPIO / custom ADC');
  await type('gpio-name', 'MCAF_LED1');
  await click('Add GPIO');
  await until(() => view.value.gpio.length === 1, 3000);
  check(view.value.gpio[0] === 'MCAF_LED1' && be.gpioName === view.value.gpio_free[0] && be.gpioName !== 'MCAF_LED1',
        `GPIO added (the next free name offered: ${be.gpioName})`);
  await pick('peripherals.gpio.MCAF_LED1.pin', (s) => /^R[A-Z]\d/.test(s));
  check(get('peripherals.gpio.MCAF_LED1.pin') != null, 'GPIO pin selected');
  await click('Add GPIO');
  await until(() => view.value.gpio.length === 2, 3000);
  be.gpioRow = 1;
  await click('Remove GPIO');
  check(await until(() => view.value.gpio.length === 1, 3000) && view.value.gpio[0] === 'MCAF_LED1', 'Remove GPIO (the selected row)');
  await click('Add channel');
  await until(() => (get('peripherals.adc.custom') ?? []).length === 1, 3000);
  check(get('peripherals.adc.custom.0.name') === 'custom1', 'custom ADC channel added');

  await click('YAML');
  await sleep(50);
  const pre = root.querySelector('pre.yaml');
  check(pre && !pre.hidden && pre.textContent.includes('id: selftest-board') && pre.textContent.includes('displayName: Selftest board'),
        'YAML preview follows the edits');
  await click('Pin usage');
  await sleep(50);
  check(view.value.usage.some(([, by]) => by.includes('current a')), 'pin usage lists the ADC channel');
  await click('Checks');
  check(view.value.modified && root.querySelector('.file')?.textContent.startsWith('* '), 'modified: * before the file name');

  // ---- the discard question (answered Cancel)
  await click('New');
  check(await until(() => dlg.open, 3000) && dlg.title === 'Board editor' && dlg.text.includes('Discard'), 'New asks before discarding');
  closeDialog(1);
  await sleep(100);
  check(get('identification.id') === 'selftest-board', 'Cancel keeps the edited board');

  // ---- save to a temporary file, Use in Hardware tab, load it back
  const dir = await call('board.tempdir');
  const path = `${dir}\\selftest-board.yaml`;
  check(await saveBoard({ path, ask: false }), `saved to ${path}`);
  check(!view.value.modified && view.value.path.toLowerCase() === path.toLowerCase()
        && root.querySelector('.file')?.textContent === view.value.path, 'file name shown, not modified');
  const errs = view.value.errors.length;
  check(await click('Use in Hardware tab'), 'Use in Hardware tab');
  check(await until(() => nav.top === 'hw' && hw.selected.toLowerCase() === path.toLowerCase(), 5000),
        'the file is in the Hardware tab list and selected');
  check(await newBoard({ ask: false }), 'new board');
  check(get('identification.id') === 'my-board', 'the new board is shown');
  check(await loadBoard({ path, ask: false }), 'load the saved file');
  check(get('identification.id') === 'selftest-board' && get('peripherals.adc.current.a.channel') === chA
        && view.value.errors.length === errs, 'loaded back with its values');

  // clean-up: the temporary file leaves the Hardware list
  await hwSelect(view.value.path);
  await hwRemove();
  check(!hw.custom.length, 'temporary board removed from the Hardware list');
  await t.scope('board');
  await click('Close');
  check(await until(() => !nav.board, 2000), 'Close hides the window');
  showTab('top', 'motor');
}

export async function demo(t) {
  await t.scope('board');
  await t.until(() => !!view.value, 15000);
  const ref = view.value?.boards_dir;
  if (ref) await loadBoard({ path: `${ref}\\mclv-48v-300w_dspic33ak512mc510.yaml`, ask: false });
  be.page = 'adc';
  be.side = 'checks';
}
