<script>
  // Rotor position > Sensorless estimator (MC_tuner.py: _build_est_page)
  import { app, motor, stop } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { clearFault } from './currentLoop.svelte.js';
  import {
    calibrateFlux, captureEst, est, estChanged, estSupported, FIELDS, keText, lastEst, readEst, revertEst, toggleLiveEst,
    tunePll, updateEstDerived, useRl, writeEst,
  } from './estimator.svelte.js';

  // the automatic diagnostic speed follows the motor data
  $effect(() => {
    motor.v; motor.i; motor.n; motor.pp; motor.kv; est.baseAuto;
    updateEstDerived();
  });

  const idle = $derived(app.connected && !app.busy);
  const supported = $derived(estSupported());
  const ke = $derived(keText(est.flux, motor.pp));

  const params = [
    { key: 'rs', label: 'Rs' },
    { key: 'l0', label: 'L0 = (Ld+Lq)/2' },
    { key: 'flux', label: 'Flux linkage' },
    { key: 'kesdq', label: 'e_dq filter pole' },
    { key: 'kvel', label: 'Speed filter pole' },
  ];

  const c = $derived(lastEst.value);
  const emfData = $derived(c ? [c.t_ms, c.alpha, c.beta] : null);
  const angData = $derived(c ? [c.t_ms, c.angle] : null);
  const spdData = $derived(c ? [c.t_ms, c.speed, c.t_ms.map(() => c.true_rpm)] : null);
</script>

<div class="page">
  <div class="col">
    <div class="info">
      The motor runs sensorless at the test speed. The true electrical speed is taken from the rotation rate of the
      estimated back-EMF vector (independent of the flux parameter); its amplitude gives the flux linkage. A flux error
      shows up as a static PLL angle error. The filter scan judges angle error and speed noise during speed steps.
    </div>

    <fieldset class="group">
      <legend>Estimator parameters (target firmware)</legend>
      <div class="grid">
        {#each params as p (p.key)}
          {@const f = FIELDS[p.key]}
          <span>{p.label}</span>
          <NumField bind:value={est[p.key]} min={f.min} max={f.max} decimals={f.decimals} step={f.step} suffix={f.suffix}
                    onchange={estChanged} />
          <span></span>
          {#if p.key === 'flux'}<span></span><span class="ke span2">{ke}</span>{/if}
        {/each}
      </div>
      <div class="status">
        {#if supported}
          Run-time estimator parameters: <b>available</b> (the values below are in the firmware RAM).
        {:else}
          <span class="warn">The firmware on the chip has no run-time estimator parameters: diagnostics and the flux
            measurement work, writing needs the updated firmware (build + flash).</span>
        {/if}
      </div>
      <div class="buttons2">
        <button onclick={readEst} disabled={!idle}>Read from target</button>
        <button onclick={writeEst} disabled={!idle || !supported}>Write to target</button>
        <button onclick={revertEst} disabled={!idle || !supported}>Revert to initial</button>
        <span></span>
        <button class="span2" onclick={useRl} disabled={!idle}>Use R and L from the current-loop tab</button>
      </div>
    </fieldset>
  </div>

  <div class="col">
    <fieldset class="group">
      <legend>Test settings (speed steps use the Speed loop tab settings)</legend>
      <div class="grid">
        <span>Diagnostic speed</span>
        <NumField bind:value={est.base} min={FIELDS.base.min} max={FIELDS.base.max} decimals={0} step={FIELDS.base.step}
                  suffix={FIELDS.base.suffix} disabled={est.baseAuto} />
        <label class="check"><input type="checkbox" bind:checked={est.baseAuto} /> auto</label>
      </div>
      <label class="check top"><input type="checkbox" bind:checked={est.apply} /> write the result to the target</label>
    </fieldset>

    <fieldset class="group">
      <legend>Actions</legend>
      <div class="buttons2">
        <button onclick={captureEst} disabled={!idle}>Capture diagnostics</button>
        <button class:on={app.live === 'e'} onclick={toggleLiveEst}
                disabled={!(app.connected && (!app.busy || app.live === 'e'))}>
          {app.live === 'e' ? 'Live diagnostics (running) - stop' : 'Live diagnostics'}</button>
        <button onclick={calibrateFlux} disabled={!idle}>Calibrate flux linkage</button>
        <button onclick={tunePll} disabled={!idle || !supported}>Auto-tune PLL filters</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!idle}>Clear fault</button>
      </div>
    </fieldset>
  </div>

  <div class="right">
    <div class="p3">
      <Plot title="Estimated back-EMF (alpha / beta)" yLabel="Voltage [V]" data={emfData} sync="est"
            series={[{ label: 'e alpha', color: 'rgb(90,170,255)' }, { label: 'e beta', color: 'rgb(255,120,70)' }]} />
    </div>
    <div class="p2">
      <Plot title="PLL angle error" yLabel="Error [deg]" data={angData} sync="est"
            series={[{ label: 'angle error', color: 'rgb(220,120,220)' }]} />
    </div>
    <div class="p3">
      <Plot title="Speed: estimator output vs true (back-EMF rotation)" yLabel="Speed [rpm mech.]" data={spdData}
            sync="est" series={[{ label: 'estimated', color: 'rgb(120,220,120)' }, { label: 'true', color: 'rgb(230,230,230)' }]} />
    </div>
    <div class="metrics">
      {#if !c}no capture yet{:else}{@html c.html}{/if}
    </div>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; }
  .col { width: 412px; flex: none; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
  .right { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .p3 { flex: 3; min-height: 0; }
  .p2 { flex: 2; min-height: 0; }
  .info { color: #6f8796; }
  .grid { display: grid; grid-template-columns: auto auto 1fr; gap: 5px 8px; align-items: center; justify-content: start; }
  .ke { color: #6f8796; font-size: 11px; margin-top: -3px; }
  .status { margin: 8px 0 6px; }
  .warn { color: #c0508a; }
  .buttons2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .span2 { grid-column: span 2; }
  .check { display: inline-flex; align-items: center; gap: 4px; }
  .check.top { margin-top: 6px; }
  .stop { background: #a02020; color: white; font-weight: bold; padding: 6px; border-color: #801818; }
  .stop:disabled { background: #c98a8a; }
  button.on { background: #2a7ad2; color: white; }
  .metrics { font-family: Consolas, monospace; font-size: 12px; padding: 4px; min-height: 3.6em; user-select: text; }
  .metrics :global(.warn) { color: #c07a10; }
  .metrics :global(.err) { color: #c03030; }
</style>
