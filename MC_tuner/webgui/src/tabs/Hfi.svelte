<script>
  // Rotor position > HFI (standstill) (MC_tuner.py: _build_hfi_page, _hfi_mode_changed, _hfi_update_enabled, _set_hfi_buttons,
  // on_hfi_result, _hfi_show_scan)
  import uPlot from 'uplot';
  import { app, motor, stop } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import Plot from '../lib/Plot.svelte';
  import { cl, clearFault } from './currentLoop.svelte.js';
  import { HFI_MIN_SALIENCY, hfiSaliency, rotor, setHfiEnabled } from './rotor.svelte.js';
  import { F, hfi, hfiSpinup, hfiSuggest, hfiSupported, hfiTargetRpm, hfiTest, lastHfi } from './hfi.svelte.js';

  const minPct = (HFI_MIN_SALIENCY * 100).toFixed(0);
  const sal = $derived(hfiSaliency(cl.ld * 1e-6, cl.lq * 1e-6));
  const ok = $derived(rotor.hfiOk);                    // the tab is usable (PyQt: the tab is disabled otherwise)
  const sine = $derived(hfi.mode === 1);
  const speedCtl = $derived(hfi.control === 'speed');

  // _set_hfi_buttons
  const btnOk = $derived(app.connected && !app.busy && ok && hfiSupported());
  const status = $derived(app.connected && !hfiSupported()
    ? { text: 'The firmware on the chip has no HFI test - build and flash the updated mb_float.X.', tone: '' }
    : !ok ? { text: '', tone: '' } : hfi.status);

  // ---------------------------------------------------------------- time plots (last closed-loop test)
  const c = $derived(lastHfi.cap);
  const nul = (a) => a.map(() => null);
  const thData = $derived(c ? [c.t_ms, c.theta, c.theta_true ?? nul(c.t_ms)] : null);
  const erData = $derived(c ? [c.t_ms, c.err, c.err_true ?? nul(c.t_ms)] : null);
  const iData = $derived(c ? [c.t_ms, c.iq, c.id] : null);
  const wData = $derived(c ? [c.t_ms, c.rpm, c.rpm_true ?? nul(c.t_ms)] : null);

  // ---------------------------------------------------------------- pulse scan plot (points, fit, polarity, detected angle)
  let scanBox;
  let scanPlot = null;
  let det = null;
  const ax = (label) => ({
    label, stroke: '#c8ccd2', grid: { stroke: 'rgba(255,255,255,0.08)', width: 1 },
    ticks: { stroke: 'rgba(255,255,255,0.15)', width: 1 }, labelSize: 18, size: 46,
  });
  const dots = (color, size) => ({ stroke: color, width: 0, paths: () => null, points: { show: true, size, fill: color, stroke: color } });

  function scanData(s) {
    if (!s) return [[], [], [], []];
    const xs = new Set([...s.fit_x, ...s.deg, ...(s.pol_x ?? [])]);
    const x = [...xs].sort((a, b) => a - b);
    const at = new Map(x.map((v, i) => [v, i]));
    const pts = x.map(() => null), fitY = x.map(() => null), pol = x.map(() => null);
    s.deg.forEach((d, i) => { pts[at.get(d)] = s.rise[i]; });
    s.fit_x.forEach((d, i) => { fitY[at.get(d)] = s.fit_y[i]; });
    (s.pol_x ?? []).forEach((d, i) => { pol[at.get(d)] = s.pol_y[i]; });
    return [x, pts, fitY, pol];
  }

  $effect(() => {
    const ro = new ResizeObserver(() => {
      const w = Math.max(200, scanBox.clientWidth), h = Math.max(100, scanBox.clientHeight);
      if (!scanPlot) {
        scanPlot = new uPlot({
          width: w, height: h, legend: { show: false },
          scales: { x: { time: false, range: [-180, 180] } },
          axes: [ax('Pulse direction [deg]'), ax('Current rise [A]')],
          series: [{ label: 'x' }, { label: 'pulses', ...dots('rgb(90,170,255)', 7) },
                   { label: 'fit', stroke: 'rgb(255,200,80)', width: 2, points: { show: false }, spanGaps: true },
                   { label: 'polarity', ...dots('rgb(255,120,70)', 11) }],
          hooks: {
            draw: [(u) => {
              if (det == null) return;
              const px = u.valToPos(det, 'x', true);
              const ctx = u.ctx;
              ctx.save();
              ctx.strokeStyle = 'rgb(120,220,120)';
              ctx.lineWidth = 2;
              ctx.setLineDash([6, 4]);
              ctx.beginPath();
              ctx.moveTo(px, u.bbox.top);
              ctx.lineTo(px, u.bbox.top + u.bbox.height);
              ctx.stroke();
              ctx.restore();
            }],
          },
        }, scanData(lastHfi.scan), scanBox);
      } else scanPlot.setSize({ width: w, height: h });
    });
    ro.observe(scanBox);
    return () => { ro.disconnect(); scanPlot?.destroy(); scanPlot = null; };
  });
  $effect(() => {
    const s = lastHfi.scan;
    det = s ? s.det : null;
    if (scanPlot) scanPlot.setData(scanData(s));
  });

  const fmt = (v, d) => (v == null || !Number.isFinite(v) ? 'n/a' : v.toFixed(d));
</script>

<div class="page">
  <div class="col">
    <div class="info">
      High-frequency injection finds the rotor position from the saliency (Ld != Lq) - at standstill and at low speed,
      without back-EMF. A high-frequency voltage is injected in the estimated d axis (square wave at half the PWM frequency,
      or a sine wave); the q-axis HF current is proportional to sin(2 x angle error) and drives a PLL. Before the loop closes
      a few voltage pulses (30 deg apart) give the d axis, two longer pulses the magnet polarity. The test then applies a
      torque (or speed) command from standstill. HFI needs |Ld - Lq| / max(Ld, Lq) &gt;= {minPct} %, otherwise this tab
      stays disabled.
    </div>

    <fieldset class="group">
      <legend>Saliency (from the current-loop tab)</legend>
      <div class="grid4">
        <span>Ld</span><span>{fmt(cl.ld, 1)} uH</span><span>Lq</span><span>{fmt(cl.lq, 1)} uH</span>
      </div>
      {#if ok}
        <div class="good">Lq / Ld differ by {(sal * 100).toFixed(1)} % (&gt;= {minPct} %): HFI can be used.</div>
      {:else}
        <div class="warn" title="Needs Ld and Lq to differ by at least {minPct} % (now {(sal * 100).toFixed(1)} %) - measure the motor or enter Ld / Lq on the current-loop tab">
          Lq / Ld differ by only {(sal * 100).toFixed(1)} % (&lt; {minPct} %): too little saliency for high-frequency
          injection - the tab is disabled.</div>
      {/if}
    </fieldset>

    <fieldset class="group">
      <legend>Start-up with initial position detection + HFI</legend>
      <label class="check" title="Checked: the spin-up test below runs the motor from standstill with IPD + HFI up to the selected percentage of the nominal speed, and the generated firmware (Parameters / firmware export tab) starts the motor this way: pulses, HFI to that speed, then the back-EMF estimator takes over. If the pulses fail the generated firmware uses the I-f startup.">
        <input type="checkbox" checked={rotor.hfiEn} disabled={!ok} onchange={(e) => setHfiEnabled(e.currentTarget.checked)} />
        Enable: start from zero speed with initial position detection (IPD) + HFI</label>
      <div class="grid3">
        <span>Run with HFI up to</span>
        <NumField bind:value={hfi.pct} {...F.pct} disabled={!ok || !rotor.hfiEn}
                  title="speed up to which HFI runs the motor, as a percentage of the nominal speed (motor data); generated firmware: handover to the back-EMF estimator at this speed" />
        <span class="dim">= {hfiTargetRpm().toFixed(0)} rpm of the nominal {motor.n.toFixed(0)} rpm</span>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Injection and observer</legend>
      <div class="grid4">
        <span>Signal</span>
        <select class="span3" bind:value={hfi.mode} disabled={!ok}
                title="the harness runs at 20 kHz; a generated project at another PWM frequency (export table) uses the sine injection - the square wave works at the 20 kHz timing only">
          <option value={0}>Square wave, half the PWM frequency (10 kHz)</option>
          <option value={1}>Sine wave, adjustable frequency</option>
        </select>
        <span>Amplitude Vh</span>
        <NumField bind:value={hfi.vh} {...F.vh} width={70} disabled={!ok}
                  title="amplitude of the injected voltage in the estimated d axis (both signal forms)" />
        <span>Sine frequency</span>
        <NumField bind:value={hfi.fh} {...F.fh} width={70} disabled={!ok || !sine}
                  title="sine carrier frequency; keep it well above the current-loop bandwidth (the current loop would suppress the injected current) and below 40 % of the PWM frequency" />
        <span>PLL bandwidth</span>
        <NumField bind:value={hfi.bw} {...F.bw} width={70} disabled={!ok}
                  title="PLL natural frequency. Square wave: noise limited on the board, 20 Hz works, up to 160 Hz. Sine: the firmware limits it to 3 % of the carrier (the demodulation filters sit inside the loop)" />
        <span>PLL damping</span>
        <NumField bind:value={hfi.zeta} {...F.zeta} width={70} disabled={!ok} />
        <span>Cross-saturation</span>
        <NumField bind:value={hfi.cs} {...F.cs} width={70} disabled={!ok}
                  title="cross-saturation compensation: the saliency axis shifts with the q current; angle offset subtracted per ampere of torque current (0 = none)" />
        <span></span><span></span>
      </div>
    </fieldset>
  </div>

  <div class="col">
    <fieldset class="group">
      <legend>Test</legend>
      <div class="grid4">
        <span>Command</span>
        <select class="span3" bind:value={hfi.control} disabled={!ok}
                title="Torque: with a free rotor the torque accelerates it within milliseconds; it is tapered towards the speed limit. For a high-torque test clamp or load the shaft.">
          <option value="torque">Torque: iq command from standstill</option>
          <option value="speed">Speed: speed loop on the HFI speed</option>
        </select>
        <span>Torque iq</span>
        <NumField bind:value={hfi.iq} {...F.iq} width={70} disabled={!ok || speedCtl} />
        <span>Speed</span>
        <NumField bind:value={hfi.speed} {...F.speed} width={70} disabled={!ok || !speedCtl} />
        <span>Hold time</span>
        <NumField bind:value={hfi.hold} {...F.hold} width={70} disabled={!ok}
                  title="standstill with the observer running before the command is applied" />
        <span>Command time</span>
        <NumField bind:value={hfi.run} {...F.run} width={70} disabled={!ok} />
        <span>Speed limit</span>
        <NumField bind:value={hfi.maxrpm} {...F.maxrpm} width={70} disabled={!ok}
                  title="HFI is a standstill / low-speed method: torque is tapered to zero towards this speed (fail above 1.5 x)" />
        <span>Current slew</span>
        <NumField bind:value={hfi.slew} {...F.slew} width={70} disabled={!ok} />
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Initial position (voltage pulses)</legend>
      <label class="check"><input type="checkbox" bind:checked={hfi.init} disabled={!ok} /> detect the start angle with pulses</label>
      <div class="grid4 top">
        <span>Start angle (manual)</span>
        <NumField bind:value={hfi.theta0} {...F.theta0} width={70} disabled={!ok || hfi.init} />
        <span></span><span></span>
        <span>Scan pulse</span>
        <NumField bind:value={hfi.pv} {...F.pv} width={70} disabled={!ok || !hfi.init} />
        <NumField bind:value={hfi.pn} {...F.pn} width={40} disabled={!ok || !hfi.init}
                  title="scan pulse: +V for n control cycles (50 us each), then -V for n cycles" />
        <span>cycles</span>
        <span>Polarity pulse</span>
        <NumField bind:value={hfi.polv} {...F.polv} width={70} disabled={!ok || !hfi.init} />
        <NumField bind:value={hfi.poln} {...F.poln} width={40} disabled={!ok || !hfi.init} />
        <span>cycles</span>
        <span>Pulse current limit</span>
        <NumField bind:value={hfi.imax} {...F.imax} width={70} disabled={!ok || !hfi.init} />
        <label class="check span2" title="only if the observer starts 180 deg off for this motor (saturation behaves the other way round)">
          <input type="checkbox" bind:checked={hfi.pinv} disabled={!ok || !hfi.init} /> invert polarity decision</label>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Actions</legend>
      <div class="buttons2">
        <button class="span2" onclick={hfiSuggest} disabled={!btnOk}>Suggest settings from the motor data</button>
        <button class="span2 go" onclick={hfiSpinup} disabled={!(btnOk && rotor.hfiEn)}
                title="Needs 'Enable' above: initial position pulses, then the speed loop on the HFI speed from standstill to the selected percentage of the nominal speed (free rotor)">
          Run spin-up test (IPD + HFI, standstill to the selected speed)</button>
        <button onclick={() => hfiTest(false)} disabled={!btnOk}>Initial position only</button>
        <button class="bold" onclick={() => hfiTest(true)} disabled={!btnOk}>Run HFI test</button>
        <button class="stop" onclick={stop} disabled={!app.connected}>STOP / SAFE STATE</button>
        <button onclick={clearFault} disabled={!btnOk}>Clear fault</button>
      </div>
      <div class="status {status.tone}">{status.text}</div>
    </fieldset>
  </div>

  <div class="right">
    <!-- the four time plots of the PyQt tab (stacked there) as a 2 x 2 grid: readable at a window height of 900 px -->
    <div class="plots">
      <Plot title="Rotor angle (electrical)" yLabel="Angle [deg]" data={thData} sync="hfi"
            series={[{ label: 'HFI estimate', color: 'rgb(90,170,255)' }, { label: 'true (simulation)', color: 'rgb(230,230,230)' }]} />
      <Plot title="Angle error" yLabel="Error [deg]" data={erData} sync="hfi"
            series={[{ label: 'PLL error estimate', color: 'rgb(220,120,220)' }, { label: 'est - true (simulation)', color: 'rgb(255,200,80)' }]} />
      <Plot title="Currents" yLabel="Current [A]" data={iData} sync="hfi"
            series={[{ label: 'iq', color: 'rgb(255,120,70)' }, { label: 'id', color: 'rgb(120,220,120)' }]} />
      <Plot title="Speed" yLabel="Speed [rpm mech.]" data={wData} sync="hfi"
            series={[{ label: 'HFI speed', color: 'rgb(120,220,120)' }, { label: 'true (simulation)', color: 'rgb(230,230,230)' }]} />
    </div>
    <div class="bottom">
      <div class="scan">
        <div class="title">Initial position: current rise per pulse direction</div>
        <div class="canvas" bind:this={scanBox}></div>
      </div>
      <div class="metrics">
        {#if !lastHfi.rows}
          no test yet
        {:else}
          <table>
            <tbody>
              {#each lastHfi.rows as r, i (i)}
                <tr><td>{r[0]}&nbsp;&nbsp;</td><td class={r[2] ? 'good' : 'warn'}>{r[1]}</td></tr>
              {/each}
            </tbody>
          </table>
        {/if}
      </div>
    </div>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; }
  .col { width: 412px; flex: none; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
  .right { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .plots { flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: 1fr 1fr; gap: 6px; }
  .plots > :global(*) { min-width: 0; min-height: 0; }
  .info { color: #6f8796; }
  .dim { color: #6f8796; }
  .grid4 { display: grid; grid-template-columns: auto auto auto auto; gap: 5px 8px; align-items: center; justify-content: start; }
  .grid3 { display: grid; grid-template-columns: auto auto auto; gap: 5px 8px; align-items: center; justify-content: start; margin-top: 5px; }
  .top { margin-top: 5px; }
  .span2 { grid-column: span 2; }
  .span3 { grid-column: span 3; }
  .check { display: inline-flex; align-items: center; gap: 4px; }
  .good { color: #2f8a2f; }
  .warn { color: #c07a10; }
  .buttons2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .go { background: #2a7a3a; color: white; font-weight: bold; padding: 5px; border-color: #1f5c2b; }
  .go:disabled { background: #9cbca3; color: #eef; }
  .bold { font-weight: bold; }
  .stop { background: #a02020; color: white; font-weight: bold; padding: 6px; border-color: #801818; }
  .stop:disabled { background: #c98a8a; }
  .status { margin-top: 6px; min-height: 1.2em; }
  .status.bad { color: #d03030; }
  .bottom { flex: none; height: 190px; display: flex; gap: 6px; }
  .scan { flex: 1; min-width: 0; display: flex; flex-direction: column; background: #181a1e; border: 1px solid var(--border);
          border-radius: 3px; }
  .scan .title { text-align: center; color: #c8ccd2; padding: 4px 0 0; font-size: 12px; }
  .scan .canvas { flex: 1; min-height: 0; overflow: hidden; }
  .metrics { flex: 1; min-width: 0; font-family: Consolas, monospace; font-size: 12px; padding: 4px; overflow-y: auto;
             user-select: text; }
  .metrics td { padding: 0; }
</style>
