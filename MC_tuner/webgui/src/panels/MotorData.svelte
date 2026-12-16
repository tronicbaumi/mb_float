<script>
  import { motor } from '../lib/state.svelte.js';
  import { hw } from '../tabs/hardware.svelte.js';
  import NumField from '../lib/NumField.svelte';

  let { derivedText = '' } = $props();

  // limits from the selected board (Hardware tab; PyQt _hw_changed)
  const fin = (v) => typeof v === 'number' && Number.isFinite(v);
  const b = $derived(hw.info?.ok ? hw.info : null);
  const iMax = $derived(fin(b?.i_fullscale) ? Math.round(b.i_fullscale * 100) / 100 : 50);
  const vMax = $derived(fin(b?.vdc_max) ? b.vdc_max : 100);
  const iTitle = $derived(fin(b?.i_fullscale)
    ? `rated (peak) phase current of the motor; at most the board's current full scale ${b.i_fullscale.toFixed(2)} A` : '');
  const vTitle = $derived(fin(b?.vdc_max)
    ? `DC supply voltage of the test; ${b.name}: ${fin(b.vdc_min) ? b.vdc_min.toFixed(0) : '-'} ... ${b.vdc_max.toFixed(0)} V` : '');
</script>

<div class="grid">
  <span>Rated voltage (DC)</span>
  <NumField bind:value={motor.v} min={1} max={vMax} decimals={1} step={1} suffix=" V" title={vTitle} />
  <span>Rated current (peak)</span>
  <NumField bind:value={motor.i} min={0.1} max={iMax} decimals={2} step={0.5} suffix=" A" title={iTitle} />
  <span>Rated speed</span>
  <NumField bind:value={motor.n} min={100} max={30000} decimals={0} step={100} suffix=" rpm"
            title="rated speed = the highest speed the measurement and the tuning run the motor at (also limited by the bus voltage and 1 kHz electrical)" />
  <span>Pole pairs</span>
  <NumField bind:value={motor.pp} min={1} max={50} decimals={0} step={1} />
  <span>Kv (optional)</span>
  <NumField bind:value={motor.kv} min={0} max={20000} decimals={0} step={10} suffix=" rpm/V" special="unknown"
            title="optional nameplate Kv: only used to check the pole pairs against the measured back-EMF constant" />
</div>
<div class="derived">{derivedText}</div>

<style>
  .grid { display: grid; grid-template-columns: auto auto auto auto; gap: 4px 10px; align-items: center; }
  .derived { color: #9ab; font-size: 11px; margin-top: 6px; max-width: 520px; }
</style>
