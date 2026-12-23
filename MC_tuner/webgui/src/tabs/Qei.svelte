<script>
  // Rotor position > Encoder (QEI) (PyQt: _build_qei_page)
  import { app, stop } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { clearFault } from './currentLoop.svelte.js';
  import { cprText, qe, qeiCap, qeiSupported, runQei } from './qei.svelte.js';

  const ok = $derived(app.connected && !app.busy && qeiSupported());
  const speedMode = $derived(qe.control === 'speed');
  const noFw = $derived(app.connected && !app.firmware?.qei);
  const status = $derived(noFw && !qe.running
    ? { text: 'The firmware on the chip has no encoder mode - build and flash the updated mb_float.X.', tone: '' }
    : { text: qe.status, tone: qe.statusTone });

  const c = $derived(qeiCap.value);
  const thData = $derived(c ? [c.t_ms, c.theta_deg] : null);
  const rpmData = $derived(c ? [c.t_ms, c.rpm] : null);
  const iData = $derived(c ? [c.t_ms, c.iq, c.id] : null);
  const posData = $derived(c ? (c.pos_act ? [c.t_ms, c.pos_act, c.pos_cmd] : [[], [], []]) : null);
</script>

<div class="page">
  <div class="col">
    <div class="info">
      FOC on the angle of an incremental quadrature encoder (A / B / index on RC6 / RC7 / RC8; the QEI / HALL switch of the
      inverter board selects which one drives these lines). The position counter runs in modulo mode 0 ... counts per
      revolution - 1 (4 x lines). The calibration aligns the rotor with a d current at electrical angle 0, turns the field a
      quarter electrical revolution forward and back (counting direction and counts per electrical revolution are checked
      against lines and pole pairs) and takes the count at angle 0 as the zero. Firmware and tab are untested on hardware so
      far. The shaft must be free to turn.
    </div>

    <fieldset class="group">
      <legend>Encoder settings</legend>
      <div class="grid4">
        <span>Lines per revolution</span>
        <NumField bind:value={qe.lines} min={1} max={16383} decimals={0} step={1} width={60}
                  title="encoder lines per revolution (PPR); the decoder counts 4 x lines per revolution (max. 65535 counts)" />
        <span>Counts per rev.</span><span>{cprText()}</span>
        <label class="check span2" title="swaps the decoder inputs: reverses the counting direction (the calibration also detects the direction)">
          <input type="checkbox" bind:checked={qe.swap} /> swap A / B</label>
        <label class="check span2" title="latches the position count at every index pulse (monitor value; use it to check lines per revolution)">
          <input type="checkbox" bind:checked={qe.index} /> capture the index pulse</label>
        <span>Speed window</span>
        <NumField bind:value={qe.win} min={4} max={2000} decimals={0} step={1} suffix=" cycles" width={60}
                  title="speed = position change over this many 50 us control cycles; longer = smoother at low speed" />
        <span>Speed filter</span>
        <NumField bind:value={qe.filt} min={0.02} max={1.0} decimals={2} step={0.05} width={60}
                  title="speed low-pass coefficient per measurement (1 = none)" />
        <span class="live span4">{qe.live}</span>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Calibration</legend>
      <div class="grid4">
        <span>Calibration current</span>
        <NumField bind:value={qe.ical} min={0.3} max={5} decimals={1} step={0.5} suffix=" A" width={60}
                  title="d current that holds the rotor on the turning field; more for a loaded or high-friction shaft" />
        <span>Field speed</span>
        <NumField bind:value={qe.rate} min={0.5} max={20} decimals={1} step={0.5} suffix=" rad/s" width={60} />
        <label class="check span4" title="uses the stored zero count and direction: only valid while the encoder is not re-mounted or slipping">
          <input type="checkbox" bind:checked={qe.reuse} /> reuse the last calibration (no alignment)</label>
        <span class="span4 caltext">{qe.calText}</span>
      </div>
    </fieldset>
  </div>

  <div class="col">
    <fieldset class="group">
      <legend>Test</legend>
      <div class="grid4">
        <span>Command</span>
        <select class="span3" bind:value={qe.control} disabled={qe.posEn}>
          <option value="torque">Torque: iq command</option>
          <option value="speed">Speed: speed loop on the encoder speed</option>
        </select>
        <span>Torque iq</span>
        <NumField bind:value={qe.iq} min={-9} max={9} decimals={2} step={0.1} suffix=" A" width={60}
                  disabled={speedMode || qe.posEn} />
        <span>Speed</span>
        <NumField bind:value={qe.speed} min={-3000} max={3000} decimals={0} step={50} suffix=" rpm" width={60}
                  disabled={!speedMode || qe.posEn} />
        <span>Hold time</span>
        <NumField bind:value={qe.hold} min={0.1} max={3} decimals={2} step={0.05} suffix=" s" width={60} />
        <span>Command time</span>
        <NumField bind:value={qe.run} min={0.1} max={3} decimals={2} step={0.05} suffix=" s" width={60} />
        <span>Speed limit</span>
        <NumField bind:value={qe.maxrpm} min={20} max={20000} decimals={0} step={50} suffix=" rpm" width={60}
                  title="torque is tapered to zero towards this speed; the mode fails above 1.5 x" />
        <span>Current slew</span>
        <NumField bind:value={qe.slew} min={10} max={20000} decimals={0} step={50} suffix=" A/s" width={60} />
        <span>Angle offset</span>
        <NumField bind:value={qe.off} min={-60} max={60} decimals={1} step={1} suffix=" deg" width={60}
                  title="manual angle offset added to the encoder angle; with a correct calibration it stays at 0" />
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Position loop (PID on top of the speed loop)</legend>
      <div class="grid4">
        <label class="check span4" title="cascade: position PID = speed command (limited) for the speed loop; implies the speed loop. In this test the position is multi-turn and counted from the start of the run (0 = start position). The firmware export takes the setting and the gains over.">
          <input type="checkbox" bind:checked={qe.posEn} /> enable the position loop (test and generated firmware)</label>
        <span>Kp</span>
        <NumField bind:value={qe.posKp} min={0.1} max={200} decimals={1} step={1} suffix=" 1/s" width={60} disabled={!qe.posEn}
                  title="speed command per position error: 10 1/s = 600 rpm per revolution of error; the speed loop must be several times faster (position bandwidth ~ Kp / 2 pi)" />
        <span>Speed limit</span>
        <NumField bind:value={qe.posVmax} min={1} max={20000} decimals={0} step={50} suffix=" rpm" width={60} disabled={!qe.posEn}
                  title="speed limit of the position loop (also limited by the speed limit above)" />
        <span>Ki</span>
        <NumField bind:value={qe.posKi} min={0} max={5000} decimals={1} step={1} suffix=" 1/s²" width={60} disabled={!qe.posEn}
                  title="integral gain; start with 0 - the speed loop has an integrator and already removes the position error under load. Above Kp² / 4 the position overshoots" />
        <span>Kd</span>
        <NumField bind:value={qe.posKd} min={0} max={5} decimals={2} step={0.05} width={60} disabled={!qe.posEn}
                  title="derivative gain on the measured speed (no kick at a command step): more damping, slower approach; start with 0" />
        <span>Test step</span>
        <NumField bind:value={qe.posStep} min={-36000} max={36000} decimals={0} step={10} suffix=" deg" width={60} disabled={!qe.posEn}
                  title="position step applied in the test (mechanical degrees, relative to the start position)" />
        <span class="span4 caltext">Generated firmware: angle command <code>mcf.motor[0].pos.refDeg</code> [deg, multi-turn] - write it
          while <code>pos.active</code> = 1</span>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Actions</legend>
      <div class="buttons2">
        <button class="span2" onclick={() => runQei(false)} disabled={!ok}>Calibrate zero and direction</button>
        <button class="span2 go" onclick={() => runQei(true)} disabled={!ok}>Run FOC test with the encoder</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!ok}>Clear fault</button>
        <div class="span2 status {status.tone}">{status.text}</div>
      </div>
    </fieldset>
  </div>

  <div class="right">
    <div class="p3">
      <Plot title="Encoder angle (electrical)" yLabel="Angle [deg]" data={thData} sync="qei"
            series={[{ label: 'angle', color: 'rgb(90,170,255)' }]} />
    </div>
    <div class="p2">
      <Plot title="Speed from the encoder (mechanical)" yLabel="Speed [rpm]" data={rpmData} sync="qei"
            series={[{ label: 'speed', color: 'rgb(120,220,120)' }]} />
    </div>
    <div class="p2">
      <Plot title="Currents" yLabel="Current [A]" data={iData} sync="qei"
            series={[{ label: 'iq', color: 'rgb(255,120,70)' }, { label: 'id', color: 'rgb(120,220,120)' }]} />
    </div>
    <div class="p2">
      <Plot title="Position (position loop, mechanical)" yLabel="Position [deg]" data={posData} sync="qei"
            series={[{ label: 'actual', color: 'rgb(90,170,255)' }, { label: 'command', color: 'rgb(230,230,230)', dash: [6, 4] }]} />
    </div>
    <div class="metrics">
      {#if !qe.metrics}
        no test yet
      {:else}
        <table>
          <tbody>
            {#each qe.metrics as m (m.label)}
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
  .caltext { white-space: normal; }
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
