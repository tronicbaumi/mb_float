<script>
  import { app, stop } from '../lib/state.svelte.js';
  import { speed } from './speed.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { cl, clearFault } from './currentLoop.svelte.js';
  import { runTurnkey, STAGES, tk, trace } from './turnkey.svelte.js';
  import { boot } from './boot.svelte.js';

  const t = $derived(trace.value);
</script>

<div class="page">
  <div class="col">
    <div class="info">
      One click runs the whole chain: motor parameter measurement, estimator model from the measured values, current
      controller (Id + Iq), speed controller, sensorless estimator (flux + PLL filters). The motor is held with current and
      then spins up to the highest identification speed (shaft free, no load). If a stage fails or STOP is pressed, the
      motor stops and all controller / estimator values return to the state before the run. Speeds / repeats:
      Identification and Tuning &gt; Motor identification; test speeds: Identification and Tuning &gt; Speed loop (that tab:
      menu Options &gt; Advanced).
    </div>

    <fieldset class="group">
      <legend>Sequence</legend>
      {#each STAGES as s, n (s.key)}
        <label class="check"><input type="checkbox" bind:checked={tk.checked[s.key]} disabled={tk.active} />
          {n + 1}. {s.label}</label>
      {/each}
    </fieldset>

    <fieldset class="group">
      <legend>Targets (shared with the other tabs)</legend>
      <div class="grid2">
        <span>Current loop bandwidth</span>
        <NumField bind:value={cl.bw} min={50} max={1000} decimals={0} step={25} suffix=" Hz" />
        <span>Current loop max overshoot</span>
        <NumField bind:value={cl.os} min={0} max={50} decimals={1} step={1} suffix=" %" />
        <span>Speed loop bandwidth</span>
        <NumField bind:value={speed.bw} min={2} max={40} decimals={1} step={1} suffix=" Hz" />
        <span>Speed loop max overshoot</span>
        <NumField bind:value={speed.os} min={0} max={60} decimals={1} step={1} suffix=" %" />
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Run</legend>
      <div class="run">
        <button class="go" onclick={runTurnkey} disabled={app.busy || tk.active || !!app.engineDown || !!boot.running}
                title="not connected: connects first. When the chip runs a generated project (no tuner harness) or no application, the harness mb_float.X is loaded with the boot loader automatically (built first when needed), then the tuning starts">
          Run turnkey tuning</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!app.connected || app.busy}>Clear fault</button>
      </div>
    </fieldset>
  </div>

  <div class="right">
    <div class="bar">
      <div class="progress"><div class="fill" style:width="{tk.progress * 100}%"></div><span>{tk.label}</span></div>
      <span class="elapsed">{tk.elapsed}</span>
    </div>

    <table class="stages">
      <thead><tr><th style="width: 290px">Stage</th><th style="width: 80px">Status</th><th style="width: 60px">Time</th><th>Result</th></tr></thead>
      <tbody>
        {#each STAGES as s, n (s.key)}
          {@const st = tk.stage[s.key]}
          <tr>
            <td>{n + 1}. {s.label}</td>
            <td class="status {st.status}">{st.status}</td>
            <td>{st.time}</td>
            <td class="result" title={st.text}>{st.text}</td>
          </tr>
        {/each}
      </tbody>
    </table>

    <div class="mid">
      <div class="plot">
        <Plot title={t ? t.title : 'Last captured trace'} yLabel={t ? t.yLabel : ''} data={t ? t.data : null}
              series={[{ label: 'reference / alpha', color: 'rgb(90,170,255)' }, { label: 'measured / beta', color: 'rgb(255,120,70)' }]} />
      </div>
      <div class="results">
        <table>
          <thead><tr><th style="width: 230px">Parameter</th><th style="width: 80px">Before</th><th style="width: 80px">After</th><th>Unit</th></tr></thead>
          <tbody>
            {#each tk.table as r, i (i)}
              <tr>
                <td title={r.label}>{r.label}</td>
                <td class="num">{r.before}</td>
                <td class="num" class:changed={r.changed}>{r.after}</td>
                <td>{r.unit}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </div>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; }
  .col { width: 412px; flex: none; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
  .right { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .info { color: #6f8796; }
  .check { display: flex; align-items: center; gap: 6px; padding: 0; }
  .grid2 { display: grid; grid-template-columns: auto auto; gap: 4px 10px; align-items: center; justify-content: start; }
  .run { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .go { grid-column: span 2; background: #2a7a3a; color: white; font-weight: bold; font-size: 14px; padding: 8px;
        border-color: #1f5c2b; }
  .go:disabled { background: #9cbca3; color: #eef; }
  .stop { background: #a02020; color: white; font-weight: bold; padding: 6px; border-color: #801818; }
  .stop:disabled { background: #c98a8a; }
  .bar { display: flex; gap: 10px; align-items: center; }
  .progress { flex: 1; position: relative; height: 22px; border: 1px solid var(--border); border-radius: 3px; background: var(--field);
              overflow: hidden; }
  .progress .fill { position: absolute; inset: 0 auto 0 0; background: #8fc8f0; transition: width 0.4s; }
  .progress span { position: relative; display: block; text-align: center; line-height: 22px; }
  .elapsed { min-width: 130px; }
  table { border-collapse: collapse; width: 100%; table-layout: fixed; background: var(--field); }
  th, td { border: 1px solid #dcdcdc; padding: 3px 6px; text-align: left; white-space: nowrap; overflow: hidden;
           text-overflow: ellipsis; height: 17px; }
  th { background: #efefef; font-weight: normal; }
  .stages { flex: none; }
  .status { font-weight: bold; }
  .status.running { color: #c79600; }
  .status.done { color: #2f9a2f; }
  .status.failed { color: #d03030; }
  .status.skipped { color: #8a8a8a; }
  .result { user-select: text; }
  .mid { flex: 1; min-height: 0; display: flex; gap: 6px; }
  .plot { flex: 1; min-width: 0; }
  .results { flex: none; width: 540px; overflow-y: auto; border: 1px solid var(--border); background: var(--field); }
  .num { text-align: right; }
  .changed { font-weight: bold; color: #2f9a2f; }
</style>
