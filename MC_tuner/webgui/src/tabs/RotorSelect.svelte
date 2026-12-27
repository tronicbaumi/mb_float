<script>
  // Rotor position > Selection (MC_tuner.py: _build_rotor_select_page, _rotor_select_*): which rotor position solution the
  // generated firmware uses. HFI needs a salient motor; HFI and Hall / encoder exclude each other.
  import { call } from '../lib/engine.js';
  import { exportCtx } from '../lib/state.svelte.js';
  import { rotor, selectRotor } from './rotor.svelte.js';

  const choices = [
    { id: 'est', label: 'Sensorless estimator' },
    { id: 'hfi', label: 'HFI (standstill): initial position detection + high-frequency injection from zero speed' },
    { id: 'hall', label: 'Hall sensors: angle from the three Hall sensors, closed loop from standstill '
                      + '(generated firmware: needs the calibration of the Hall tab)' },
    { id: 'qei', label: 'Encoder (QEI): angle from an incremental quadrature encoder, closed loop from standstill '
                     + '(generated firmware: needs the calibration of the encoder tab; one alignment after power-up)' },
  ];

  // current measurement of the generated firmware (engine single_shunt.py)
  const shunts = [
    { id: 'two', label: 'Two phases', text: 'two phase shunts (A, B), the third current is calculated (default)' },
    { id: 'three', label: 'Three phases', text: 'three phase shunts; the phase with the shortest sampling time is '
                                               + 'calculated from the other two' },
    { id: 'single', label: 'DC link / single shunt', text: 'only the DC-link shunt: the phase currents are rebuilt from it '
                                                          + 'for the control (shifted PWM edges); SVM or third harmonic, not with HFI' },
  ];

  // modulation schemes of the generated firmware (engine modulation.list = modulation.py)
  let schemes = $state([]);
  $effect(() => { call('modulation.list').then((r) => { schemes = r; }).catch(() => {}); });

  // field weakening: its values follow the motor (Ld, flux), the bus voltage and the current limit (engine fw.info)
  let fw = $state(null);
  let seq = 0;
  $effect(() => {
    const ctx = exportCtx();                     // every value the export uses: re-run on a change
    const n = ++seq;
    call('fw.info', { ctx }).then((r) => { if (n === seq) fw = r; }).catch(() => {});
  });
</script>

<div class="page">
  <fieldset class="group">
    <legend>Rotor position solution</legend>
    {#each choices as ch (ch.id)}
      <label class="radio" class:disabled={ch.id === 'hfi' && !rotor.hfiOk}>
        <input type="radio" name="rotor-sel" value={ch.id} checked={rotor.sel === ch.id}
               disabled={ch.id === 'hfi' && !rotor.hfiOk} onchange={() => selectRotor(ch.id)} />
        {ch.label}</label>
    {/each}
    {#if !rotor.hfiOk}
      <div class="note">HFI is not available: Ld and Lq differ too little (see the HFI tab).</div>
    {/if}
  </fieldset>

  <fieldset class="group">
    <legend>Modulation (generated project)</legend>
    <div class="mods">
      {#each schemes as s (s.id)}
        <label class="radio" title={s.text}>
          <input type="radio" name="modulation" value={s.id} checked={rotor.modulation === s.id}
                 onchange={() => (rotor.modulation = s.id)} />
          <span><b>{s.label}</b> <span class="dim">- {s.text}</span></span></label>
      {/each}
    </div>
    <div class="fwinfo">The line-to-line voltages are the same for every scheme; the zero-sequence voltage differs. A clamped
      phase is held at the limit of the duty window (minimum upper pulse, sampling window of the low-side shunts). Can also be
      changed in the running generated firmware: mcf.motor[k].ctl.modulation (MCF_MODULATION 0 ... 5).</div>
  </fieldset>

  <fieldset class="group">
    <legend>Current measurement (generated project)</legend>
    {#each shunts as s (s.id)}
      <label class="radio">
        <input type="radio" name="isense" value={s.id} checked={rotor.isense === s.id}
               onchange={() => (rotor.isense = s.id)} />
        <span><b>{s.label}</b> <span class="dim">- {s.text}</span></span></label>
    {/each}
  </fieldset>

  <fieldset class="group">
    <legend>Field weakening</legend>
    <label class="radio" title="Generated project: above the speed where the back-EMF reaches the voltage limit, a negative d current lowers the stator flux, so the motor runs faster than the rated voltage allows otherwise. The values are computed from the identified motor (Ld, flux linkage), the rated voltage and the current limit - see the export table (MCF_FW_*); they can be edited there.">
      <input type="checkbox" bind:checked={rotor.fwEn} />
      Field weakening in the generated project: negative d current above the voltage limit (works with every rotor
      position solution)</label>
    {#if fw}
      <div class="fwinfo">{fw.text}</div>
      {#each fw.warnings as w, i (i)}<div class="fwwarn" class:danger={w.startsWith('CAUTION')}>{w}</div>{/each}
    {/if}
  </fieldset>
</div>

<style>
  .page { display: flex; flex-direction: column; gap: 6px; height: 100%; min-height: 0; max-width: 900px; }
  .radio { display: flex; align-items: flex-start; gap: 6px; padding: 3px 0; }
  .radio input { margin-top: 2px; }
  .radio.disabled { opacity: 0.5; }
  .note { margin-top: 6px; }
  .fwinfo { color: #4f6f86; margin: 4px 0 0 22px; }
  .dim { color: var(--dim); }
  .fwwarn { color: #a86a00; margin: 4px 0 0 22px; }
  .fwwarn.danger { color: #c03030; font-weight: bold; }
</style>
