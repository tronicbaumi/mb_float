<script>
  import { app, motor, stop } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { clearFault } from './currentLoop.svelte.js';
  import {
    ampText, autotuneSpeed, captureSpeed, designSpeed, lastSpeed, readSpeedGains, revertSpeedGains, speed, speedPiChanged,
    toggleLiveSpeed, updateSpeedDerived, writeSpeedGains, aiResult, trainAi,
  } from './speed.svelte.js';

  const ai = $derived(aiResult.value);
  const aiData = $derived(ai ? [ai.traces.t_ms, ai.traces.ref, ai.traces.pi, ai.traces.ai] : null);

  // suggestions follow the motor data
  $effect(() => {
    motor.v; motor.i; motor.n; motor.pp; motor.kv;
    updateSpeedDerived();
  });
  // fields on "auto" show the suggestion (the half period has none: automatic in the tuner)
  $effect(() => {
    const s = speed.sug;
    if (!s) return;
    if (speed.auto.base) speed.base = s.base_rpm;
    if (speed.auto.amp) speed.amp = s.amp_el;
  });

  const idle = $derived(app.connected && !app.busy);
  const ti = $derived(speed.ki > 0 ? `${((speed.kp / speed.ki) * 1e3).toFixed(1)} ms` : '-');

  const testRows = [
    { key: 'base', label: 'Test speed', min: 10, max: 40000, decimals: 0, step: 100, suffix: ' rpm' },
    { key: 'amp', label: 'Step amplitude (+-)', min: 5, max: 3000, decimals: 0, step: 5, suffix: ' rad/s el' },
    { key: 'half', label: 'Half period', min: 50, max: 500, decimals: 0, step: 10, suffix: ' ms' },
  ];

  const c = $derived(lastSpeed.value);
  const wData = $derived(c ? [c.t_ms, c.target ?? c.t_ms.map(() => null), c.reference, c.measured] : null);
  const uData = $derived(c ? [c.t_ms, c.iq] : null);
  const fmt = (v, d) => (v == null || !Number.isFinite(v) ? 'n/a' : v.toFixed(d));
  const ms = (x, d = 0) => (x != null && Number.isFinite(x) ? `${(x * 1e3).toFixed(d)} ms` : 'not settled in window');
</script>

<div class="page">
  <div class="col">
    <div class="info">
      The motor runs sensorless in closed loop at the test speed. A square-wave speed perturbation (test harness) is added
      to the speed command; the scope is triggered on its edge and records the slew-limited reference, the estimated speed
      and the iq command of the speed PI.
    </div>

    <fieldset class="group">
      <legend>Speed perturbation / test settings</legend>
      <div class="grid3">
        {#each testRows as r (r.key)}
          <span>{r.label}</span>
          <NumField bind:value={speed[r.key]} min={r.min} max={r.max} decimals={r.decimals} step={r.step} suffix={r.suffix}
                    disabled={speed.auto[r.key]} />
          <label class="check"><input type="checkbox" bind:checked={speed.auto[r.key]} /> auto</label>
        {/each}
        <span class="note span3">{ampText()}</span>
        <span>Target bandwidth</span>
        <NumField bind:value={speed.bw} min={2} max={40} decimals={1} step={1} suffix=" Hz" /><span></span>
        <span>wc / wi (integral ratio)</span>
        <NumField bind:value={speed.ratio} min={2} max={20} decimals={1} step={0.5} /><span></span>
        <span>Max overshoot</span>
        <NumField bind:value={speed.os} min={0} max={60} decimals={1} step={1} suffix=" %" /><span></span>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Actions</legend>
      <div class="buttons2">
        <button onclick={captureSpeed} disabled={!idle}>Capture step response</button>
        <button class:on={app.live === 'w'} onclick={toggleLiveSpeed}
                disabled={!(app.connected && (!app.busy || app.live === 'w'))}>
          {app.live === 'w' ? 'Live (running) - stop' : 'Live (repeat capture)'}</button>
        <button class="span2" onclick={autotuneSpeed} disabled={!idle}>Auto-tune speed loop</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!idle}>Clear fault</button>
      </div>
    </fieldset>
  </div>

  <div class="col">
    <fieldset class="group">
      <legend>Speed PI (Kp: A per rad/s el, Ki: per s)</legend>
      <div class="pi">
        <span></span><span class="head">Kp</span><span class="head">Ki</span><span class="head">Ti = Kp/Ki</span>
        <span>speed</span>
        <NumField bind:value={speed.kp} min={0} max={5} decimals={6} step={0.001} onchange={speedPiChanged} />
        <NumField bind:value={speed.ki} min={0} max={2000} decimals={4} step={0.01} width={70} onchange={speedPiChanged} />
        <span>{ti}</span>
      </div>
      <div class="buttons2">
        <button onclick={readSpeedGains} disabled={!idle}>Read from target</button>
        <button onclick={writeSpeedGains} disabled={!idle}>Write to target</button>
        <button onclick={revertSpeedGains} disabled={!idle || !speed.gainsAtConnect}>Revert to initial</button>
        <label class="check"><input type="checkbox" bind:checked={speed.autoApply} /> write immediately while live</label>
      </div>
      <div class="sub">Plant model (identified / manual):&nbsp; w' = a*iq - b*w</div>
      <div class="grid2">
        <span>a (rad/s^2 per A)</span><NumField bind:value={speed.a} min={100} max={300000} decimals={0} step={100} />
        <span>b (1/s)</span><NumField bind:value={speed.b} min={0} max={300} decimals={2} step={0.5} />
      </div>
      {#if speed.jText}<div class="note">{speed.jText}</div>{/if}
      <button class="wide" onclick={designSpeed}>Design speed PI from a @ bandwidth</button>
    </fieldset>

    <fieldset class="group">
      <legend>Speed controller (generated project)</legend>
      <label class="radio"><input type="radio" name="speedctl" checked={!speed.ai} onchange={() => (speed.ai = false)} />
        <span><b>PI</b> <span class="dim">- the gains above</span></span></label>
      <label class="radio"><input type="radio" name="speedctl" checked={speed.ai} onchange={() => (speed.ai = true)} />
        <span><b>AI</b> <span class="dim">- a small neural network trained on the measured motor; the PI stays as
          fallback</span></span></label>
      <div class="grid2">
        <span>Inertia (0: as measured)</span>
        <NumField bind:value={speed.aiInertia} min={0} max={1000000} decimals={2} step={1} suffix=" x1e-6 kg*m^2" />
      </div>
      <button class="wide" onclick={trainAi} disabled={app.busy}>Train and compare with the PI (about a minute)</button>
      {#if ai}
        <div class={ai.ok ? 'note' : 'err'}>
          {ai.ok ? `At least as good as the PI for 0.3 ... 5 x the inertia (${ai.inertia.toFixed(2)} x1e-6 kg*m^2).`
                 : `Not exported - ${ai.problems.join('; ')}`}
        </div>
        <pre class="aireport">{ai.report}</pre>
        <div class="aiplot">
          <Plot title="Simulation at the measured inertia: speed steps, then a load step" yLabel="Speed [rad/s el]"
                data={aiData} sync="aiw"
                series={[{ label: 'command', color: 'rgb(140,140,140)', dash: [6, 4], width: 1 },
                         { label: 'PI', color: 'rgb(90,170,255)' }, { label: 'AI', color: 'rgb(255,120,70)' }]} />
        </div>
      {/if}
    </fieldset>
  </div>

  <div class="right">
    <div class="p3">
      <Plot title={c ? `Speed step response   Kp=${c.kp.toFixed(5)} A/(rad/s)   Ki=${c.ki.toFixed(4)} A/(rad/s)/s   (sample time ${c.dt_ms.toFixed(1)} ms)`
                     : 'Speed step response (triggered on the perturbation edge)'}
            yLabel="Speed [rpm (mechanical)]" data={wData} sync="wloop" vline={0}
            series={[{ label: 'perturbation target', color: 'rgb(140,140,140)', dash: [6, 4], width: 1 },
                     { label: 'reference (slew limited)', color: 'rgb(90,170,255)' },
                     { label: 'measured (estimated)', color: 'rgb(255,120,70)' }]} />
    </div>
    <div class="p2">
      <Plot title="iq command of the speed PI" yLabel="Current [A]" data={uData} sync="wloop"
            series={[{ label: 'iq command', color: 'rgb(120,220,120)' }]} />
    </div>
    <div class="metrics">
      {#if !c}
        no capture yet
      {:else}
        {@const m = c.metrics}
        {#if m && m.ok}
          <div>rise 10-90 %: <b>{fmt(m.rise_time_s * 1e3, 1)} ms</b> (includes the reference slew limit) &nbsp; overshoot:
            <b>{fmt(m.overshoot_pct, 1)} %</b> &nbsp; settling 5 %: <b>{ms(m.settling_time_s)}</b> &nbsp; steady error:
            <b>{fmt(m.steady_error_pct, 1)} %</b> &nbsp; step: {fmt(c.step_rpm, 0)} rpm &nbsp; edges: {m.n_edges}</div>
        {:else}
          <div class="err">step analysis: {m ? m.message : 'n/a'}</div>
        {/if}
        {#if c.predicted && c.predicted.ok}
          {@const p = c.predicted}
          <div class="pred">design prediction (ideal plant, no slew): overshoot {fmt(p.overshoot_pct, 1)} %, settling
            {fmt(p.settling_time_s * 1e3, 0)} ms</div>
        {/if}
        {#if c.ident && c.ident.ok}
          {@const i = c.ident}
          <div>identified a = <b>{fmt(i.a, 0)}</b> (rad/s el)/s per A &nbsp; b = <b>{fmt(i.b, 2)}</b> 1/s &nbsp; delay
            {fmt(i.delay_s * 1e3, 1)} ms{#if i.j != null}&nbsp; J ~ {i.j.toExponential(2)} kg*m^2{/if}</div>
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
  .info { color: #6f8796; }
  .note { color: #6f8796; margin: 2px 0; }
  .grid3 { display: grid; grid-template-columns: auto auto auto; gap: 5px 8px; align-items: center; justify-content: start; }
  .grid2 { display: grid; grid-template-columns: auto auto; gap: 5px 8px; align-items: center; justify-content: start; }
  .span2 { grid-column: span 2; }
  .span3 { grid-column: span 3; }
  .pi { display: grid; grid-template-columns: 44px auto auto auto; gap: 5px 8px; align-items: center; margin-bottom: 6px; }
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
  .aireport { font-size: 11px; overflow: auto; max-height: 260px; margin: 6px 0; }
  .aiplot { height: 240px; display: flex; flex-direction: column; }
</style>
