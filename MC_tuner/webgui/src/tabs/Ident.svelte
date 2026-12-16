<script>
  import { onMount } from 'svelte';
  import uPlot from 'uplot';
  import 'uplot/dist/uPlot.min.css';
  import { app, stop } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { clearFault } from './currentLoop.svelte.js';
  import {
    applyMeasurement, clearMeasurement, cogCompare, cogging, cogSwitch, friction, ident, loadMeasurement, meas, measure,
    trace,
  } from './ident.svelte.js';

  onMount(loadMeasurement);                     // the measurement the engine has (also from before a reload)

  const idle = $derived(app.connected && !app.busy);
  const t = $derived(trace.value);
  const cg = $derived(cogging.value);
  const rows = $derived(meas.value?.rows ?? []);
  const cgRipple = $derived(cg && (cg.off || cg.on) ? [cg.deg, cg.off ?? cg.deg.map(() => null), cg.on ?? cg.deg.map(() => null)] : null);
  const cgTorque = $derived(cg && cg.torque_mnm?.length ? [cg.deg, cg.torque_mnm] : null);

  // ------------------------------------------------------------------ friction: steady iq against speed (x-y scatter + fit)
  // (lib/Plot.svelte draws time lines only; this plot needs points)
  function frictionData(fr) {
    if (!fr) return [[], [], [], []];
    const xs = new Map();
    const put = (x, k, y) => { if (!xs.has(x)) xs.set(x, [null, null, null]); xs.get(x)[k] = y; };
    for (const [x, y] of fr.points ?? []) put(x, 0, y);
    for (const [x, y] of fr.rejected ?? []) put(x, 1, y);
    (fr.fit_rpm ?? []).forEach((x, i) => put(x, 2, fr.fit_iq[i]));
    const keys = [...xs.keys()].sort((a, b) => a - b);
    return [keys, keys.map((k) => xs.get(k)[0]), keys.map((k) => xs.get(k)[1]), keys.map((k) => xs.get(k)[2])];
  }

  function xyPlot(node) {
    const axis = (label) => ({
      label, stroke: '#c8ccd2', grid: { stroke: 'rgba(255,255,255,0.08)', width: 1 },
      ticks: { stroke: 'rgba(255,255,255,0.15)', width: 1 }, labelSize: 18, size: 46,
    });
    const dots = (color, size) => ({ paths: () => null, points: { show: true, size, fill: color, stroke: color } });
    let plot = null;
    const ro = new ResizeObserver(() => {
      const w = Math.max(200, node.clientWidth), h = Math.max(120, node.clientHeight);
      if (!plot) {
        plot = new uPlot({
          width: w, height: h, legend: { show: false }, scales: { x: { time: false } },
          axes: [axis('Speed [rpm]'), axis('iq [A]')],
          series: [{ label: 'rpm' },
                   { label: 'steady iq', ...dots('rgb(255,200,80)', 9) },
                   { label: 'rejected', ...dots('rgb(255,80,80)', 11) },
                   { label: 'fit', stroke: 'rgb(120,220,120)', width: 2, spanGaps: true, points: { show: false } }],
        }, frictionData(friction.value), node);
      } else plot.setSize({ width: w, height: h });
    });
    ro.observe(node);
    $effect(() => {
      const d = frictionData(friction.value);
      plot?.setData(d);
    });
    return () => { ro.disconnect(); plot?.destroy(); plot = null; };
  }
</script>

<div class="page">
  <div class="col">
    <div class="info">
      Measures the motor with the board itself - nothing but pole pairs and rated current has to be known. R and L: rotor
      locked, current loops start with gains that are stable for any winding. BEMF constant: rotor dragged by a rotating
      current, then zero current: the voltage is the back-EMF. Then the firmware is set up for the measured motor
      (estimator, startup, speed range) and inertia (speed steps), friction (steady iq) and cogging are measured
      sensorless. Phase-to-phase = 2 x line-to-neutral (wye winding assumed).
    </div>

    <fieldset class="group">
      <legend>Measurement settings</legend>
      <div class="grid3">
        <span>Repeats per measurement</span>
        <NumField bind:value={ident.repeats} min={1} max={6} decimals={0} step={1} width={110} /><span></span>
        <span>Speeds [rpm]</span>
        <input class="span2" type="text" bind:value={ident.speeds}
               title="'auto': chosen from the measured motor (back-EMF 25 ... 55 % of the voltage limit, friction at 20 ... 80 % of the speed range), or a list of rpm (mechanical); the first three are used for the BEMF constant" />
        <span>Cogging test speed / averaging time</span>
        <NumField bind:value={ident.cogRpm} min={0} max={30000} decimals={0} step={10} suffix=" rpm" special="auto" width={110}
                  title="Cogging is identified at one low speed where the estimator still follows the rotor; the lower, the better the signal" />
        <NumField bind:value={ident.cogTime} min={2} max={30} decimals={0} step={1} suffix=" s" width={70}
                  title="Averaging time of each of the four cogging measurements" />
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Measure</legend>
      <div class="buttons2">
        <button onclick={() => measure(['rl'])} disabled={!idle}>R and L (rotor locked)</button>
        <button onclick={() => measure(['bemf'])} disabled={!idle}>BEMF constant</button>
        <button onclick={() => measure(['friction'])} disabled={!idle}>Friction and damping</button>
        <button onclick={() => measure(['inertia'])} disabled={!idle}>Inertia</button>
        <button class="span2" onclick={() => measure(['cogging'])} disabled={!idle}
                title="Identifies the speed-synchronous torque ripple (cogging) at a low speed and the compensation table for the firmware">
          Cogging torque (about 1 minute)</button>
        <button onclick={cogCompare} disabled={app.busy}
                title="Runs the motor at the cogging speed and measures the speed ripple with the table switched off and on">
          Compare with / without compensation</button>
        <button class:on={ident.cogOn === true} onclick={cogSwitch} disabled={app.busy}
                title="Switches the cogging compensation of the running target on / off (mcf.cog.gain = 1 / 0)">
          Compensation: {ident.cogOn == null ? '?' : ident.cogOn ? 'ON' : 'OFF'}</button>
        <button class="span2 all" onclick={() => measure(['rl', 'bemf', 'friction', 'inertia'])} disabled={!idle}>
          Measure all (about 2 minutes)</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!idle}>Clear fault</button>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Results</legend>
      <div class="buttons2">
        <button onclick={applyMeasurement}
                title="R, Ld, Lq -> current-loop plant model; Rs, L0, flux -> estimator parameters (not written to the board)">
          Apply to the other tabs</button>
        <button onclick={clearMeasurement}>Clear results</button>
      </div>
    </fieldset>
  </div>

  <div class="right">
    <div class="row p3">
      <div class="cell">
        <Plot title={t ? t.title : 'Last captured trace'} yLabel={t ? t.yLabel : ''} data={t ? t.data : null}
              series={[{ label: 'reference / alpha', color: 'rgb(90,170,255)' }, { label: 'measured / beta', color: 'rgb(255,120,70)' }]} />
      </div>
      <div class="cell xy">
        <div class="title">Friction: steady iq against speed</div>
        <div class="canvas" {@attach xyPlot}></div>
      </div>
    </div>
    <div class="row p2">
      <div class="cell">
        <Plot title={cg?.title || 'Cogging: speed ripple over one electrical revolution'} xLabel="Electrical angle [deg]"
              yLabel="Speed ripple [rpm]" data={cgRipple}
              series={[{ label: 'without compensation', color: 'rgb(255,120,70)' }, { label: 'with compensation', color: 'rgb(120,220,120)' }]} />
      </div>
      <div class="cell">
        <Plot title="Identified cogging / periodic torque" xLabel="Electrical angle [deg]" yLabel="Torque [mNm]" data={cgTorque}
              series={[{ label: 'torque', color: 'rgb(90,170,255)' }]} />
      </div>
    </div>
    <div class="results p3">
      <table>
        <thead><tr><th style="width: 340px">Parameter</th><th style="width: 90px">Value</th><th style="width: 130px">Unit</th><th>Note</th></tr></thead>
        <tbody>
          {#each rows as [name, val, unit, note], i (i)}
            {@const tip = `${name}: ${val} ${unit}  -  ${note}`}
            <tr>
              <td title={tip}>{name}</td>
              <td class="val" class:na={val === 'n/a'} title={tip}>{val}</td>
              <td title={tip}>{unit}</td>
              <td title={tip}>{note}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; }
  .col { width: 412px; flex: none; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
  .right { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .row { display: flex; gap: 6px; min-height: 0; }
  .cell { flex: 1; min-width: 0; }
  .p3 { flex: 3; min-height: 0; }
  .p2 { flex: 2; min-height: 0; }
  .xy { display: flex; flex-direction: column; background: #181a1e; border: 1px solid var(--border); border-radius: 3px; }
  .xy .title { text-align: center; color: #c8ccd2; padding: 4px 0 0; font-size: 12px; }
  .xy .canvas { flex: 1; min-height: 0; overflow: hidden; }
  .info { color: #6f8796; }
  .grid3 { display: grid; grid-template-columns: auto auto auto; gap: 5px 8px; align-items: center; justify-content: start; }
  .span2 { grid-column: span 2; }
  .buttons2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .all { font-weight: bold; }
  .stop { background: #a02020; color: white; font-weight: bold; padding: 6px; border-color: #801818; }
  .stop:disabled { background: #c98a8a; }
  button.on { background: #2a7ad2; color: white; }
  .results { overflow: auto; border: 1px solid var(--border); background: var(--field); }
  table { border-collapse: collapse; width: 100%; table-layout: fixed; font-size: 12px; }
  th, td { border: 1px solid #dcdcdc; padding: 3px 6px; text-align: left; white-space: nowrap; overflow: hidden;
           text-overflow: ellipsis; height: 17px; }
  th { background: #efefef; font-weight: normal; position: sticky; top: 0; }
  td { user-select: text; }
  .val { font-weight: bold; text-align: right; }
  .val.na { color: #969696; }
</style>
