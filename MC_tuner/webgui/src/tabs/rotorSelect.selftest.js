// self-test of the Rotor position > Selection tab (src/selftest.js): the radio buttons, HFI <-> Hall / QEI exclusion,
// the HFI choice follows the saliency, the settings keys rotor / hfi_en
import { call } from '../lib/engine.js';
import { collectSettings, exportCtx, loadSettings, saveSettings } from '../lib/state.svelte.js';
import { cl } from './currentLoop.svelte.js';
import { rotor, selectRotor } from './rotor.svelte.js';

export default async function selftest(t) {
  const { check, sleep } = t;
  const root = await t.scope('rotor', 'select');
  const radio = (id) => root.querySelector(`input[type="radio"][value="${id}"]`);
  const ld0 = cl.ld, lq0 = cl.lq;
  selectRotor('est');
  await sleep(100);
  check(radio('est')?.checked && !radio('hfi')?.disabled, `start: estimator selected, HFI available (Ld ${cl.ld} / Lq ${cl.lq} uH)`);

  radio('hfi').click();
  await sleep(100);
  check(rotor.sel === 'hfi' && rotor.hfiEn, 'HFI radio button: selection hfi, HFI start enabled');
  await t.scope('rotor', 'hfi');
  const en = document.querySelector('[data-tab="hfi"] input[type="checkbox"]');
  check(en?.checked, 'the Enable checkbox of the HFI tab follows');
  await t.scope('rotor', 'select');

  radio('hall').click();
  await sleep(100);
  check(rotor.sel === 'hall' && !rotor.hfiEn && radio('hall').checked, 'Hall radio button: HFI start switched off');
  check(collectSettings().rotor === 'hall' && collectSettings().hfi_en === false, 'settings: rotor = hall, hfi_en = false');

  await t.scope('rotor', 'hfi');
  en.click();                                            // the checkbox of the HFI tab: HFI wins over Hall
  await sleep(100);
  check(rotor.sel === 'hfi' && rotor.hfiEn, 'HFI Enable checkbox: selection hfi (Hall dropped)');
  await t.scope('rotor', 'select');

  cl.lq = cl.ld / 0.91;                                  // 9 % saliency: HFI not usable
  await sleep(150);
  check(!rotor.hfiOk && rotor.sel === 'est' && radio('hfi').disabled && root.textContent.includes('HFI is not available'),
        'too little saliency: HFI radio button disabled, estimator selected');
  check(rotor.hfiEn, '... the Enable checkbox stays (as in the PyQt GUI)');
  cl.lq = lq0;
  await sleep(150);
  check(rotor.hfiOk && rotor.sel === 'hfi', 'saliency back: HFI selected again');

  radio('est').click();
  await sleep(100);
  check(rotor.sel === 'est' && !rotor.hfiEn, 'estimator radio button: HFI start off');
  check(collectSettings().rotor === '', "settings: rotor = '' for the estimator");

  radio('qei').click();
  await sleep(100);
  await saveSettings();
  selectRotor('est');
  await loadSettings();
  await sleep(100);
  check(rotor.sel === 'qei' && radio('qei').checked, 'settings round trip: encoder (QEI) restored');
  selectRotor('est');
  cl.ld = ld0;
  cl.lq = lq0;

  // field weakening of the generated project: checkbox, computed values, export rows, settings key fw_en
  const fwBox = [...root.querySelectorAll('input[type="checkbox"]')].find((b) => b.closest('label')?.textContent
    .includes('Field weakening in the generated project'));
  check(!!fwBox, 'field weakening checkbox');
  if (fwBox) {
    if (fwBox.checked) fwBox.click();
    await t.until(() => root.textContent.includes('off - base speed'), 3000);
    check(!rotor.fwEn && root.textContent.includes('off - base speed'), 'field weakening off: base speed shown');
    fwBox.click();
    await t.until(() => /with field weakening up to \d+ rpm/.test(root.textContent) && !root.textContent.includes('off - base'), 3000);
    check(rotor.fwEn && exportCtx().fw?.en === true, 'checkbox on: export context fw.en');
    check(/with field weakening up to \d+ rpm \(d current up to [\d.]+ A\)/.test(root.textContent),
          `computed values shown: ${root.querySelector('.fwinfo')?.textContent}`);
    const r = await call('export.rows', { ctx: exportCtx() });
    const rows = r.rows ?? r;
    const by = (m) => rows.find((x) => x.macro === m);
    check(by('MCF_FW_ENABLE')?.value === '1' && Number(by('MCF_FW_ID_MAX')?.value) > 0 && by('MCF_FW_BW') && by('MCF_FW_VOLT_RATIO'),
          `export rows MCF_FW_*: id max ${by('MCF_FW_ID_MAX')?.value} A`);
    check(collectSettings().fw_en === true, 'settings: fw_en');
    fwBox.click();
    await t.sleep(100);
    check(!rotor.fwEn && collectSettings().fw_en === false, 'checkbox off again');
  }

  // modulation scheme of the generated project: radio buttons, export row MCF_MODULATION, settings key modulation
  await t.until(() => root.querySelectorAll('input[name="modulation"]').length === 6, 3000);
  const mod = (id) => root.querySelector(`input[name="modulation"][value="${id}"]`);
  check(root.querySelectorAll('input[name="modulation"]').length === 6 && mod('svm')?.checked, 'six modulation schemes, SVM selected');
  mod('schoerner')?.click();
  await sleep(100);
  const r2 = await call('export.rows', { ctx: exportCtx() });
  const mrow = (r2.rows ?? r2).find((x) => x.macro === 'MCF_MODULATION');
  check(rotor.modulation === 'schoerner' && mrow?.value === '5' && collectSettings().modulation === 'schoerner',
        `Schoerner: export MCF_MODULATION ${mrow?.value}, settings ${collectSettings().modulation}`);
  mod('svm')?.click();
  await sleep(100);
  check(rotor.modulation === 'svm', 'back to SVM');
  await saveSettings();
}

export async function demo(t) {
  await t.scope('rotor', 'select');
}
