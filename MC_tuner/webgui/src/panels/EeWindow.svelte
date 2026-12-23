<script>
  // menu Options > EE (after the password): music through the motor in the generated project (lib/ee.svelte.js)
  import NumField from '../lib/NumField.svelte';
  import { closeEe, ee, loadSongs, openSongsFile, setEe } from '../lib/ee.svelte.js';
  import { showTab } from '../lib/nav.svelte.js';

  const onkey = (e) => { if (ee.open && e.key === 'Escape') closeEe(); };
  const toExport = () => { closeEe(); showTab('export'); };
  const total = $derived(ee.songs.reduce((s, x) => s + x.seconds, 0));
</script>

<svelte:window onkeydown={onkey} />

{#if ee.open}
  <div class="backdrop" role="presentation">
    <div class="box" role="dialog" aria-modal="true" aria-label="EE" data-tab="ee">
      <div class="title">&#127876; EE: music through the motor</div>
      <p class="text">The generated firmware project plays the selected song through the motor windings, over and over
        with a pause in between: from the <b>motor start</b> until the motor is stopped, or from <b>button 2</b> on the board
        until button 2 is pressed again (at standstill or while running). Nothing plays after power-up. The sound is a
        sinusoidal d-axis current at the frequency of each note - no torque from it, the rotor does not turn at standstill
        and the speed is not disturbed while running.</p>

      <label class="check" title="compiles the music player and the songs below into the next firmware export">
        <input type="checkbox" checked={ee.en} onchange={(e) => setEe(e.currentTarget.checked)} data-field="ee-en" />
        Play music through the motor in the generated project</label>

      <div class="form" class:off={!ee.en}>
        <span>Current amplitude</span>
        <span class="row">
          <NumField bind:value={ee.amp} min={ee.ampMin} max={ee.ampMax} decimals={2} step={0.1} suffix=" A" disabled={!ee.en} />
          <button class="link" onclick={() => (ee.amp = ee.defaultAmp)} disabled={!ee.en}
                  title="a quarter of the speed-PI current limit of the export (0.3 ... 3 A)">default {ee.defaultAmp.toFixed(2)} A</button>
          <span class="dim">louder with more current; the firmware limits it to the speed-PI current limit</span>
        </span>
        <span>Song</span>
        <select bind:value={ee.song} disabled={!ee.en} data-field="ee-song">
          {#each ee.songs as s (s.k)}<option value={s.k}>{s.k}: {s.title}</option>{/each}
        </select>
        <span>Pause in between</span>
        <span class="row">
          <NumField bind:value={ee.gap} min={0} max={60} decimals={1} step={0.5} suffix=" s" disabled={!ee.en} />
          <span class="dim">silence before the song starts again</span>
        </span>
      </div>

      <fieldset class="group">
        <legend>Songs ({ee.songs.length}, {total.toFixed(0)} s)</legend>
        {#if ee.error}
          <div class="bad" data-field="ee-error">{ee.error}</div>
        {:else}
          <table>
            <thead><tr><th>#</th><th>Title</th><th>Time</th><th>Tempo</th><th>Notes</th><th>Length</th><th>Range</th></tr></thead>
            <tbody>
              {#each ee.songs as s (s.k)}
                <tr title={s.credit + (s.warnings.length ? '\n' + s.warnings.join('\n') : '')}>
                  <td>{s.k}</td><td>{s.title}{#if s.warnings.length}<span class="warn"> (!)</span>{/if}</td><td>{s.time}</td>
                  <td>{s.tempo_bpm} bpm</td><td>{s.notes}</td><td>{s.seconds.toFixed(1)} s</td><td>{s.lo_hz} ... {s.hi_hz} Hz</td>
                </tr>
              {/each}
            </tbody>
          </table>
        {/if}
        <div class="path" data-field="ee-file">{ee.file}</div>
        <div class="row">
          <button class="link" onclick={openSongsFile} title="the notes: one string per bar, e.g. E5/4 (quarter note E5), C5/4. (dotted), R/2 (rest)">
            open the songs file ...</button>
          <button class="link" onclick={loadSongs} title="after editing the file">reload</button>
        </div>
      </fieldset>

      <div class="text dim">In the generated firmware: X2Cscope <code>mcf.motor[0].music.play</code> = song number plays it,
        0 stops it (<code>music.select</code>, <code>music.gap</code>, <code>music.amp</code>, <code>music.tempo</code>
        writable). Button 2 exists in one-motor projects (with more motors it selects the motor).</div>

      <div class="buttons">
        <button onclick={toExport} title="the tab Parameters / firmware export">Firmware export ...</button>
        <span class="gap"></span>
        <button onclick={closeEe}>Close</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.3); display: flex; align-items: center;
              justify-content: center; z-index: 90; }
  .box { background: var(--panel); border: 1px solid var(--border); border-radius: 4px; padding: 12px 16px; width: 640px;
         box-shadow: 0 6px 24px rgba(0, 0, 0, 0.3); display: flex; flex-direction: column; gap: 8px; }
  .title { font-weight: bold; }
  .text { margin: 0; line-height: 1.35; }
  .check { display: flex; align-items: center; gap: 6px; font-weight: bold; }
  .form { display: grid; grid-template-columns: auto 1fr; gap: 6px 12px; align-items: center; }
  .form.off { opacity: 0.6; }
  .row { display: flex; align-items: center; gap: 8px; }
  .dim { color: var(--dim); }
  .form .dim { font-size: 11px; }
  table { border-collapse: collapse; width: 100%; }
  th, td { text-align: left; padding: 2px 6px; border-bottom: 1px solid var(--border); white-space: nowrap; }
  th { font-weight: normal; color: var(--dim); }
  .path { color: var(--dim); word-break: break-all; user-select: text; margin-top: 4px; font-size: 11px; }
  .link { padding: 0 6px; font-size: 11px; white-space: nowrap; }
  code { font-family: Consolas, monospace; font-size: 11px; }
  .buttons { display: flex; gap: 6px; margin-top: 6px; }
  .gap { flex: 1; }
  .warn { color: #b06a00; }
  .bad { color: #c03030; }
</style>
