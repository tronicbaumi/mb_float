// rotor position selection (Rotor position > Selection), shared by the rotor position tabs and the firmware export.
// Owner: the Selection / HFI tabs (RotorSelect.svelte, Hfi.svelte); the Hall / QEI tabs read it.
//   sel: 'est' sensorless estimator | 'hfi' HFI (standstill) | 'hall' Hall sensors | 'qei' encoder (QEI)
//   hfiOk: HFI is usable for this motor (Ld and Lq differ enough) - from the current-loop plant model Ld / Lq
//   hfiEn: the checkbox "Enable: start from zero speed with IPD + HFI" of the HFI tab (settings key hfi_en); the
//          selection is 'hfi' when it is checked and HFI is usable
//   modulation: modulation scheme of the generated project (svm flattop flatbottom thi flat60 schoerner; settings key
//               modulation, export macro MCF_MODULATION)
//   fwEn: field weakening in the generated project (independent of the rotor position solution; settings key fw_en)
// Change the selection with selectRotor(sel) (the radio buttons), the checkbox with setHfiEnabled(on): HFI and Hall / QEI
// exclude each other, as _rotor_select_* of MC_tuner.py.
import { untrack } from 'svelte';
import { onExportCtx, onLoad, onSave } from '../lib/state.svelte.js';
import { cl } from './currentLoop.svelte.js';

export const rotor = $state({ sel: 'est', hfiOk: false, hfiEn: false, fwEn: false, modulation: 'svm', isense: 'two' });
export const MODULATIONS = ['svm', 'flattop', 'flatbottom', 'thi', 'flat60', 'schoerner'];

/** core.HFI_MIN_SALIENCY: HFI needs |Ld - Lq| / max(Ld, Lq) >= 10 % */
export const HFI_MIN_SALIENCY = 0.10;

/** relative difference of the two inductances (core.hfi_saliency) */
export function hfiSaliency(ld, lq) {
  const hi = Math.max(ld, lq);
  return hi > 0 && Number.isFinite(hi) ? Math.abs(lq - ld) / hi : 0;
}
export const hfiUsable = (ld, lq) => hfiSaliency(ld, lq) >= HFI_MIN_SALIENCY - 1e-9;

/** _rotor_select_sync: HFI wins when it is enabled and usable, else Hall / QEI as chosen, else the estimator */
export function syncRotor() {
  const want = rotor.hfiEn && rotor.hfiOk;
  const hall = rotor.sel === 'hall' && !want;
  const qei = rotor.sel === 'qei' && !want;
  rotor.sel = want ? 'hfi' : hall ? 'hall' : qei ? 'qei' : 'est';
}

/** a radio button of the Selection tab was clicked (also for the Hall / QEI tabs) */
export function selectRotor(sel) {
  if (sel === 'hfi') {
    if (!rotor.hfiOk) return;                 // the radio button is disabled
    rotor.hfiEn = true;                       // _rotor_select_changed
  } else {
    if (rotor.sel === 'hfi') rotor.hfiEn = false;               // HFI radio button off -> the checkbox follows
    if ((sel === 'hall' || sel === 'qei') && rotor.hfiEn) rotor.hfiEn = false;   // _rotor_select_hall
  }
  rotor.sel = sel;
  syncRotor();
}

/** the HFI tab's Enable checkbox */
export function setHfiEnabled(on) {
  rotor.hfiEn = !!on;
  syncRotor();
}

// hfiOk follows the plant model of the current-loop tab; the selection follows hfiOk / hfiEn (not rotor.sel itself:
// a direct write of rotor.sel stays)
$effect.root(() => {
  $effect(() => {
    rotor.hfiOk = hfiUsable(cl.ld * 1e-6, cl.lq * 1e-6);
    rotor.hfiEn;
    untrack(syncRotor);
  });
});

// --------------------------------------------------------------------------------------- settings, export
// keys of the PyQt GUI: rotor = 'hall' | 'qei' | '' (estimator or HFI), hfi_en (the checkbox); hfi_pct: hfi.svelte.js
onLoad((s) => {
  if ('hfi_en' in s) setHfiEnabled(!!s.hfi_en);
  if (s.rotor === 'hall' || s.rotor === 'qei') selectRotor(s.rotor);
  if ('fw_en' in s) rotor.fwEn = !!s.fw_en;
  if (MODULATIONS.includes(s.modulation)) rotor.modulation = s.modulation;
  if (['two', 'three', 'single'].includes(s.isense)) rotor.isense = s.isense;
});
onSave(() => ({ rotor: rotor.sel === 'hall' ? 'hall' : rotor.sel === 'qei' ? 'qei' : '', hfi_en: rotor.hfiEn,
                fw_en: rotor.fwEn, modulation: rotor.modulation, isense: rotor.isense }));
onExportCtx(() => ({ rotor: { sel: rotor.sel }, fw: { en: rotor.fwEn }, modulation: { id: rotor.modulation },
                        shunt: { mode: rotor.isense } }));
