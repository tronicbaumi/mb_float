<script>
  import { app, motor } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { stop } from '../lib/state.svelte.js';
  import {
    autotune, capture, cl, clearFault, designPi, last, needed, piChanged, readGains, revertGains, toggleLive,
    updateDerived, writeGains,
  } from './currentLoop.svelte.js';

  // suggestions follow the motor data, axis and Iq test mode
  $effect(() => {
    motor.v; motor.i; motor.n; motor.pp; motor.kv; cl.axis; cl.qmode;
    updateDerived();
  });
  // fields on "auto" show the suggestion
  $effect(() => {
    const s = cl.sug;
    if (!s) return;
    for (const k of ['amp', 'half', 'bias', 'rpm']) if (cl.auto[k]) cl[k] = s[k];
  });

  const idle = $derived(app.connected && !app.busy);
  const ti = (ax) => (cl.ki[ax] > 0 ? `${((cl.kp[ax] / cl.ki[ax]) * 1e3).toFixed(3)} ms` : '-');

  const testRows = [
    { key: 'amp', label: 'Step amplitude (+-)', min: 0.05, max: 2.0, decimals: 2, step: 0.1, suffix: ' A' },
    { key: 'half', label: 'Half period', min: 0.5, max: 40, decimals: 1, step: 0.5, suffix: ' ms' },
    { key: 'bias', label: 'd bias (hold rotor)', min: 0.2, max: 3.0, decimals: 2, step: 0.25, suffix: ' A' },
    { key: 'rpm', label: 'Test speed (q axis)', min: 10, max: 40000, decimals: 0, step: 100, suffix: ' rpm' },
  ];

  const c = $derived(last.value);
  const iData = $derived(c ? [c.t_ms, c.setpoint, c.measured] : null);
  const vData = $derived(c ? [c.t_ms, c.voltage] : null);
  const fmt = (v, d) => (v == null ? 'n/a' : v.toFixed(d));
</script>

<div class="page">
  <div class="col">
    <fieldset class="group">
      <legend>Perturbation / test settings</legend>
      <div class="grid4">
        <span>Axis</span>
        <select class="span3" bind:value={cl.axis}>
          <option value="d">Id (rotor held, d axis)</option>
          <option value="q">Iq (motor spinning, q axis)</option>
        </select>
        {#each testRows as r (r.key)}
          <span>{r.label}</span>
          <NumField bind:value={cl[r.key]} min={r.min} max={r.max} decimals={r.decimals} step={r.step} suffix={r.suffix}
                    disabled={cl.auto[r.key] || !needed(r.key)} />
          <label class="check"><input type="checkbox" bind:checked={cl.auto[r.key]} disabled={!needed(r.key)} /> auto</label>
          <span></span>
        {/each}
        <span>Target bandwidth</span>
        <NumField bind:value={cl.bw} min={50} max={1000} decimals={0} step={25} suffix=" Hz" /><span></span><span></span>
        <span>Max overshoot</span>
        <NumField bind:value={cl.os} min={0} max={50} decimals={1} step={1} suffix=" %" /><span></span><span></span>
        <span>Loop delay (ident.)</span>
        <NumField bind:value={cl.delay} min={0} max={300} decimals={0} step={5} suffix=" us" /><span></span><span></span>
        <select class="span4" bind:value={cl.qmode}>
          <option value="locked">Iq test: rotor locked on d axis (default)</option>
          <option value="spinning">Iq test: motor spinning (sensorless)</option>
        </select>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Actions</legend>
      <div class="buttons2">
        <button onclick={capture} disabled={!idle}>Capture step response</button>
        <button class:on={app.live === 'i'} onclick={toggleLive} disabled={!(app.connected && (!app.busy || app.live === 'i'))}>
          {app.live === 'i' ? 'Live (running) - stop' : 'Live (repeat capture)'}</button>
        <button onclick={() => autotune(false)} disabled={!idle}>Auto-tune selected axis</button>
        <button onclick={() => autotune(true)} disabled={!idle}>Auto-tune Id + Iq</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!idle}>Clear fault</button>
      </div>
    </fieldset>
  </div>

  <div class="col">
    <fieldset class="group">
      <legend>PI controller parameters (target firmware)</legend>
      <div class="pi">
        <span></span><span class="head">Kp [V/A]</span><span class="head">Ki [V/A/s]</span><span class="head">Ti = Kp/Ki</span>
        {#each ['d', 'q'] as ax (ax)}
          <span>I{ax}</span>
          <NumField bind:value={cl.kp[ax]} min={0} max={100} decimals={5} step={0.01} onchange={piChanged} />
          <NumField bind:value={cl.ki[ax]} min={0} max={5e5} decimals={2} step={10} width={70} onchange={piChanged} />
          <span>{ti(ax)}</span>
        {/each}
      </div>
      <div class="buttons2">
        <button onclick={readGains} disabled={!idle}>Read from target</button>
        <button onclick={writeGains} disabled={!idle}>Write to target</button>
        <button onclick={revertGains} disabled={!idle || !cl.gainsAtConnect}>Revert to initial</button>
        <label class="check"><input type="checkbox" bind:checked={cl.autoApply} /> write immediately while live</label>
      </div>
      <div class="sub">Plant model (identified / manual)</div>
      <div class="grid4">
        <span>R</span><NumField bind:value={cl.r} min={0.001} max={200} decimals={4} step={0.01} suffix=" ohm" />
        <span></span><span></span>
        <span>Ld</span><NumField bind:value={cl.ld} min={0.5} max={500000} decimals={2} step={5} suffix=" uH" />
        <span>Lq</span><NumField bind:value={cl.lq} min={0.5} max={500000} decimals={2} step={5} suffix=" uH" />
      </div>
      <button class="wide" onclick={designPi}>Design PI from R, L @ bandwidth</button>
    </fieldset>
  </div>

  <div class="right">
    <div class="p3">
      <Plot title={c ? `I${c.axis} step response   Kp=${c.kp.toFixed(4)} V/A   Ki=${c.ki.toFixed(1)} V/A/s`
                     : 'Current step response (triggered on the perturbation edge)'}
            yLabel="Current [A]" data={iData} sync="iloop" vline={0}
            series={[{ label: 'setpoint', color: 'rgb(90,170,255)' }, { label: 'measured', color: 'rgb(255,120,70)' }]} />
    </div>
    <div class="p2">
      <Plot title={c ? `PI output voltage V${c.axis}` : 'PI output voltage'} yLabel="Voltage [V]" data={vData} sync="iloop"
            series={[{ label: 'voltage', color: 'rgb(120,220,120)' }]} />
    </div>
    <div class="metrics">
      {#if !c}
        no capture yet
      {:else}
        {@const m = c.metrics}
        {#if m && m.ok}
          <div>rise 10-90 %: <b>{fmt(m.rise_time_s * 1e3, 2)} ms</b> &nbsp; overshoot: <b>{fmt(m.overshoot_pct, 1)} %</b>
            &nbsp; settling 5 %: <b>{fmt(m.settling_time_s * 1e3, 2)} ms</b> &nbsp; steady error:
            <b>{fmt(m.steady_error_pct, 1)} %</b> &nbsp; step: {fmt(m.step_a, 2)} A &nbsp; edges: {m.n_edges}</div>
        {:else}
          <div class="err">step analysis: {m ? m.message : 'n/a'}</div>
        {/if}
        {#if c.predicted && c.predicted.ok}
          {@const p = c.predicted}
          <div class="pred">design prediction (ideal plant): rise {fmt(p.rise_time_s * 1e3, 2)} ms, overshoot
            {fmt(p.overshoot_pct, 1)} %, settling {fmt(p.settling_time_s * 1e3, 2)} ms</div>
        {/if}
        {#if c.ident && c.ident.ok}
          {@const i = c.ident}
          <div>identified R = <b>{fmt(i.r, 4)} ohm</b>{i.r_fixed ? ' (from d axis)' : ''} &nbsp; L{c.axis} =
            <b>{fmt(i.l * 1e6, 1)} uH</b> &nbsp; delay {fmt(i.delay_s * 1e6, 0)} us
            {#if i.dead_v != null}&nbsp; dead-time {fmt(i.dead_v, 2)} V{/if}
            {#if i.kb != null}&nbsp; speed back-EMF kb {fmt(i.kb, 0)} V/(A*s){/if}</div>
        {/if}
      {/if}
    </div>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; }
  .col { width: 412px; flex: none; display: flex; flex-direction: column; gap: 6px; }
  .right { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .p3 { flex: 3; min-height: 0; }
  .p2 { flex: 2; min-height: 0; }
  .grid4 { display: grid; grid-template-columns: auto auto auto auto; gap: 5px 8px; align-items: center; justify-content: start; }
  .span3 { grid-column: span 3; }
  .span4 { grid-column: span 4; }
  .pi { display: grid; grid-template-columns: 30px auto auto auto; gap: 5px 8px; align-items: center; margin-bottom: 6px; }
  .head { color: var(--dim); }
  .buttons2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .sub { margin: 10px 0 5px; }
  .wide { width: 100%; margin-top: 6px; }
  .check { display: inline-flex; align-items: center; gap: 4px; }
  .stop { background: #a02020; color: white; font-weight: bold; padding: 6px; border-color: #801818; }
  .stop:disabled { background: #c98a8a; }
  button.on { background: #2a7ad2; color: white; }
  .metrics { font-family: Consolas, monospace; font-size: 12px; padding: 4px; min-height: 3.6em; }
  .err { color: #c03030; }
  .pred { color: #2f8a2f; }
</style>
