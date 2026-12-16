<script>
  import { hw } from './hardware.svelte.js';
  // Rotor position > Hall sensors (PyQt: _build_hall_page)
  import { app, stop } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { clearFault } from './currentLoop.svelte.js';
  import { hallCap, hallSupported, hl, runHall } from './hall.svelte.js';

  const ok = $derived(app.connected && !app.busy && hallSupported());
  const speedMode = $derived(hl.control === 'speed');
  const noFw = $derived(app.connected && !app.firmware?.hall);
  const status = $derived(noFw && !hl.running
    ? { text: 'The firmware on the chip has no Hall mode - build and flash the updated mb_float.X.', tone: '' }
    : { text: hl.status, tone: hl.statusTone });

  const c = $derived(hallCap.value);
  const thData = $derived(c ? [c.t_ms, c.theta_deg] : null);
  const rpmData = $derived(c ? [c.t_ms, c.rpm] : null);
  const iData = $derived(c ? [c.t_ms, c.iq, c.id] : null);
  const sgn = (v) => (v >= 0 ? '+' : '') + v.toFixed(1);
  // the Hall inputs of the selected board's device (Hardware tab; PyQt _hw_changed sets them on a board change)
  const hallIn = $derived(hw.info?.ok ? hw.info.hall : null);
  let hallBoard = '';
  $effect(() => {
    const h = hallIn, p = hw.info?.path ?? '';
    if (!h || p === hallBoard) return;
    hallBoard = p;
    if (Array.isArray(h.pins) && h.pins.length === 3) [hl.pa, hl.pb, hl.pc] = h.pins.map(Number);
  });
</script>

<div class="page">
  <div class="col">
    <div class="info">
      FOC on the angle of the three Hall sensors of the connected motor. The Hall lines are read from PORT C (default A =
      RC6, B = RC7, C = RC8, the lines of the Hall connector J5 / the QEI pins - check with the live monitor below by
      turning the shaft by hand). The calibration aligns the rotor with a d current, turns the current field forward and
      backward and records the electrical angle of the six Hall transitions (the mean of both directions cancels the rotor
      lag). The loop then runs on the sector boundaries, interpolated with the speed measured between transitions, and on
      the sector centre at standstill. The shaft must be free to turn.
    </div>

    <fieldset class="group">
      <legend>{hallIn ? `Hall inputs (PORT ${hallIn.port} bit numbers; ${hallIn.note})` : 'Hall inputs (PORT C bit numbers)'}</legend>
      <div class="grid4">
        <span>Hall A</span><NumField bind:value={hl.pa} min={0} max={15} decimals={0} step={1} width={50} />
        <span>Hall B</span><NumField bind:value={hl.pb} min={0} max={15} decimals={0} step={1} width={50} />
        <span>Hall C</span><NumField bind:value={hl.pc} min={0} max={15} decimals={0} step={1} width={50} />
        <span>Invert mask</span>
        <NumField bind:value={hl.inv} min={0} max={7} decimals={0} step={1} width={50}
                  title="XOR mask on the 3-bit code (bit 0 = A, 1 = B, 2 = C) for inverted sensor outputs" />
        <span class="live span4">{hl.live}</span>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Calibration</legend>
      <div class="grid4">
        <span>Calibration current</span>
        <NumField bind:value={hl.ical} min={0.3} max={5} decimals={1} step={0.5} suffix=" A" width={60}
                  title="d current that holds the rotor on the turning field; more for a loaded or high-friction shaft" />
        <span>Field speed</span>
        <NumField bind:value={hl.rate} min={0.5} max={20} decimals={1} step={0.5} suffix=" rad/s" width={60}
                  title="speed of the turning field (electrical); slow enough that the rotor follows without lag" />
        <label class="check span4" title="skips the alignment / sweep: only valid while the rotor and the Hall sensors are unchanged">
          <input type="checkbox" bind:checked={hl.reuse} /> reuse the last calibration (no sweep)</label>
      </div>
      <div class="table">
        {#if hl.tableRows.length}
          {#if hl.tableNote}<div class="note">{hl.tableNote}</div>{/if}
          <table>
            <thead><tr><th>sector</th><th>code C B A</th><th>entered at</th><th>width</th></tr></thead>
            <tbody>
              {#each hl.tableRows as r (r.k)}
                <tr><td>{r.k}</td><td>{r.code}</td><td>{sgn(r.edge)} deg</td><td>{r.span.toFixed(1)} deg</td></tr>
              {/each}
            </tbody>
          </table>
        {:else}
          {hl.tableNote}
        {/if}
      </div>
    </fieldset>
  </div>

  <div class="col">
    <fieldset class="group">
      <legend>Test</legend>
      <div class="grid4">
        <span>Command</span>
        <select class="span3" bind:value={hl.control}>
          <option value="torque">Torque: iq command</option>
          <option value="speed">Speed: speed loop on the Hall speed</option>
        </select>
        <span>Torque iq</span>
        <NumField bind:value={hl.iq} min={-9} max={9} decimals={2} step={0.1} suffix=" A" width={60} disabled={speedMode} />
        <span>Speed</span>
        <NumField bind:value={hl.speed} min={-3000} max={3000} decimals={0} step={50} suffix=" rpm" width={60}
                  disabled={!speedMode} />
        <span>Hold time</span>
        <NumField bind:value={hl.hold} min={0.1} max={3} decimals={2} step={0.05} suffix=" s" width={60} />
        <span>Command time</span>
        <NumField bind:value={hl.run} min={0.1} max={3} decimals={2} step={0.05} suffix=" s" width={60} />
        <span>Speed limit</span>
        <NumField bind:value={hl.maxrpm} min={20} max={20000} decimals={0} step={50} suffix=" rpm" width={60}
                  title="torque is tapered to zero towards this speed; the mode fails above 1.5 x" />
        <span>Current slew</span>
        <NumField bind:value={hl.slew} min={10} max={20000} decimals={0} step={50} suffix=" A/s" width={60} />
        <label class="check span4"><input type="checkbox" bind:checked={hl.interp} /> interpolate between the Hall transitions</label>
        <span>Angle offset</span>
        <NumField bind:value={hl.off} min={-60} max={60} decimals={1} step={1} suffix=" deg" width={60}
                  title="manual angle offset added to the Hall angle; with a correct calibration it stays at 0" />
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Actions</legend>
      <div class="buttons2">
        <button class="span2" onclick={() => runHall(false)} disabled={!ok}>Calibrate the Hall sectors</button>
        <button class="span2 go" onclick={() => runHall(true)} disabled={!ok}>Run FOC test with Hall sensors</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!ok}>Clear fault</button>
        <div class="span2 status {status.tone}">{status.text}</div>
      </div>
    </fieldset>
  </div>

  <div class="right">
    <div class="p3">
      <Plot title="Hall angle (electrical)" yLabel="Angle [deg]" data={thData} sync="hall"
            series={[{ label: 'angle', color: 'rgb(90,170,255)' }]} />
    </div>
    <div class="p2">
      <Plot title="Speed from the Hall sensors (mechanical)" yLabel="Speed [rpm]" data={rpmData} sync="hall"
            series={[{ label: 'speed', color: 'rgb(120,220,120)' }]} />
    </div>
    <div class="p2">
      <Plot title="Currents" yLabel="Current [A]" data={iData} sync="hall"
            series={[{ label: 'iq', color: 'rgb(255,120,70)' }, { label: 'id', color: 'rgb(120,220,120)' }]} />
    </div>
    <div class="metrics">
      {#if !hl.metrics}
        no test yet
      {:else}
        <table>
          <tbody>
            {#each hl.metrics as m (m.label)}
              <tr><td>{m.label}&nbsp;&nbsp;</td><td class:good={m.ok} class:warn={!m.ok}>{m.value}</td></tr>
            {/each}
          </tbody>
        </table>
      {/if}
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
  .grid4 { display: grid; grid-template-columns: auto auto auto auto; gap: 5px 8px; align-items: center; justify-content: start; }
  .span2 { grid-column: span 2; }
  .span3 { grid-column: span 3; }
  .span4 { grid-column: span 4; }
  .live { font-family: Consolas, monospace; white-space: pre; }
  .table { margin-top: 6px; }
  .table table { border-collapse: collapse; }
  .table td, .table th { padding: 0 10px 0 0; text-align: left; font-weight: normal; white-space: nowrap; }
  .table th { color: var(--dim); }
  .note { color: var(--dim); margin-bottom: 3px; }
  .buttons2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .check { display: inline-flex; align-items: center; gap: 4px; }
  .go { background: #2a7a3a; color: white; font-weight: bold; padding: 5px; border-color: #1f5c2b; }
  .go:disabled { background: #9cbca3; color: #eef; }
  .stop { background: #a02020; color: white; font-weight: bold; padding: 6px; border-color: #801818; }
  .stop:disabled { background: #c98a8a; }
  .status { min-height: 1.2em; }
  .status.bad { color: #d03030; }
  .status.warn { color: #c07020; }
  .metrics { font-family: Consolas, monospace; font-size: 12px; padding: 4px; min-height: 3.6em; }
  .metrics table { border-collapse: collapse; }
  .metrics td { padding: 0; }
  .good { color: #2f9a2f; }
  .warn { color: #c07020; }
</style>
