<script>
  import { hw } from './hardware.svelte.js';
  import { onMount, tick } from 'svelte';
  import { on } from '../lib/engine.js';
  import { app, exportCtx } from '../lib/state.svelte.js';
  import { nav } from '../lib/nav.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import {
    browse, buildProgram, clearSet, I_FULLSCALE_A, loadInfo, loadMotor, loadSet, MAX_MOTORS, OPT_LEVELS, openFolder,
    refresh, resetEdits, setValue, xp,
  } from './export.svelte.js';

  onMount(loadInfo);

  // the table follows every value of the other tabs while the tab is shown (and is refreshed when it is shown)
  let timer = null;
  $effect(() => {
    if (nav.main !== 'export') return;
    JSON.stringify(exportCtx());
    clearTimeout(timer);
    timer = setTimeout(refresh, 150);
  });
  onMount(() => on('measurement', () => { if (nav.main === 'export') refresh(); }));

  const slots = Array.from({ length: MAX_MOTORS - 1 }, (_, i) => i + 2);

  // editing a value: double-click, Enter or F2 on the value cell; Enter / leaving the cell commits, Escape cancels
  let editing = $state(null);           // {macro, text}
  async function startEdit(row) {
    if (!row.editable || xp.running) return;
    editing = { macro: row.macro, text: row.value };
    await tick();
    const el = document.querySelector('[data-tab="export"] input.cell');
    el?.focus();
    el?.select();
  }
  async function commit() {
    if (!editing) return;
    const { macro, text } = editing;
    editing = null;
    const row = xp.rows.find((r) => r.macro === macro);
    if (row && text.trim() === row.value) return;     // unchanged
    await setValue(macro, text);
  }
  function cellKey(e, row) {
    if (e.key === 'Enter' || e.key === 'F2') { e.preventDefault(); startEdit(row); }
  }
  function editKey(e) {
    if (e.key === 'Enter') { e.preventDefault(); commit(); } else if (e.key === 'Escape') { e.preventDefault(); editing = null; }
  }
  // the overcurrent trip follows the current full scale of the selected board (Hardware tab; PyQt _hw_changed)
  const hwb = $derived(hw.info?.ok && Number.isFinite(hw.info.i_fullscale) ? hw.info : null);
  const ocMax = $derived(hwb ? Math.round(hwb.i_fullscale * 10) / 10 : I_FULLSCALE_A);
  const ocTitle = $derived(hwb
    ? `Phase peak current trip of the generated firmware (software fault, every control cycle). ${hwb.i_fullscale.toFixed(2)} A = full scale of the current sensing of ${hwb.name}. The hardware comparator CMP3 on the DC-link current stays near its full scale (short-circuit detection, filtered): a narrower window trips on the switching / bootstrap transients`
    : 'Phase peak current trip of the generated firmware (software fault, every control cycle). 22 A = maximum of the MCLV-48V-300W current sensing (full scale 22.04 A). The hardware comparator CMP3 on the DC-link current stays near its full scale (short-circuit detection, filtered)');
</script>

<div class="page">
  <div class="col">
    <fieldset class="group">
      <legend>Motor file</legend>
      <button class="wide" onclick={() => loadMotor()}
              title="Reads a motorBench motor file (*.xml, also the motor_m1.xml of a generated project): Rs, Ld, Lq, Ke, J, B, Tf into the results and the nameplate (rated current, voltage, speed, pole pairs) into the motor data. Each generated project gets its motor as motorBench XML (motor_m1.xml) and its parameters as parameters.json automatically.">
        Load motor...</button>
    </fieldset>

    <fieldset class="group">
      <legend>Generated project</legend>
      <div class="grid3">
        <span>Output directory</span>
        <input type="text" bind:value={xp.dir} title="Output directory; the project folder <name>.X is created inside" />
        <button class="small" onclick={browse}>...</button>
        <span>Project name</span>
        <input class="span2" type="text" bind:value={xp.name} title="Project name (letters, digits, _); the folder is <name>.X" />
        <span>Optimisation</span>
        <select class="span2" bind:value={xp.opt}>
          {#each OPT_LEVELS as [label, key] (key)}<option value={key}>{label}</option>{/each}
        </select>
        <span>Overcurrent trip</span>
        <span class="span2"><NumField bind:value={xp.oc} min={1.0} max={ocMax} decimals={1} step={0.5} suffix=" A"
                  title={ocTitle} /></span>
        <span>Test harness</span>
        <label class="span2" title="Adds the test harness to the generated project: it is then the firmware of mb_float.X (mcf.test.*) with the values of the table, so the tuner can connect to it and tune again. One motor, PWM frequency of the tuning (20 kHz), no music player.">
          <input type="checkbox" bind:checked={xp.harness} disabled={xp.running} /> add to the generated project</label>
      </div>
    </fieldset>

    <!-- motors of the project: motor 1 = the values of this tab, motors 2-4 = saved parameter sets -->
    <fieldset class="group">
      <legend>Motors in the project</legend>
      <div class="motors">
        <span>Number</span>
        <NumField bind:value={xp.nmot} min={1} max={MAX_MOTORS} decimals={0} step={1} width={36}
                  title="Motor instances in the generated project. Motor 1 runs on the MCLV-48V-300W; motors 2-4 get their own configuration and a hardware-binding skeleton (mcf/mcf_hw_mK.c) to be ported to their inverter" />
        <input class="span3" type="text" bind:value={xp.m1name}
               title="Name of motor 1 (comments, README, parameters.json, handle in motor_m1.xml)" />
        {#each slots as k (k)}
          {@const on_ = k <= xp.nmot}
          <span class:off={!on_}>Motor {k}</span>
          <span class="slot span2" class:off={!on_} title={xp.sets[k]}>{xp.sets[k]}</span>
          <button onclick={() => loadSet(k)} disabled={!on_}
                  title="Parameter set of motor {k}: the parameters.json of a generated project (its motor 1; also older saved parameter set files)">
            Load...</button>
          <button class="small" onclick={() => clearSet(k)} disabled={!on_} title="Motor {k}: same values as motor 1">x</button>
        {/each}
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Actions</legend>
      <div class="actions">
        <button class="flash" onclick={buildProgram} disabled={xp.running || app.busy || !!app.engineDown}
                title="Generates the project as configured, builds it, checks that it fits the boot loader and loads it into the board over the serial port (port of the connection, MDFU at the baud rate of the Boot loader tab). The firmware that runs is asked to enter the boot loader (it is identified by its code CRC); a board that already waits in the boot loader is programmed directly. The motor must be stopped. Afterwards the generated firmware runs: without test harness the tuning tabs need mb_float.X again (Boot loader tab -> Harness build -> Update firmware).">
          Generate + build + program (boot loader)</button>
        <div class="progress"><div class="fill" style:width="{xp.progress * 100}%"></div></div>
        <button class="span2" onclick={openFolder}>Open folder</button>
        <button onclick={refresh}>Refresh values</button>
        <button onclick={resetEdits} disabled={!xp.edited}
                title="Back to the identified / tuned values for every value changed by hand in the table">Reset edited values</button>
      </div>
    </fieldset>
    <div class="status">
      {#each xp.status as s, i (i)}
        <div><span class={s.tone}>{s.text}</span>{#if s.more}&nbsp;{s.more}{/if}</div>
      {/each}
    </div>
  </div>

  <div class="right" title="Double-click a value to change it by hand, in the unit shown. Edited values are marked in the Source column and go into the generated project and the saved parameter set.">
    <table>
      <thead><tr><th style="width: 300px">Parameter</th><th style="width: 110px">Value</th><th style="width: 130px">Unit</th>
        <th style="width: 130px">Source</th><th>Firmware macro</th></tr></thead>
      <tbody>
        {#each xp.rows as r, i (i)}
          <tr class:info={r.info}>
            <td title={r.name}>{r.name}</td>
            {#if editing && editing.macro === r.macro && r.editable}
              <td class="value editing"><input class="cell" type="text" bind:value={editing.text} onkeydown={editKey} onblur={commit} /></td>
            {:else}
              <td class="value" class:edited={r.edited} class:editable={r.editable} data-macro={r.macro}
                  tabindex={r.editable ? 0 : -1} title={r.tip || r.value} ondblclick={() => startEdit(r)}
                  onkeydown={(e) => cellKey(e, r)}>{r.value}</td>
            {/if}
            <td>{r.unit}</td>
            <td class:measured={r.measured} class:edited={r.edited} title={r.source}>{r.source}</td>
            <td title={r.macro}>{r.macro}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; }
  .col { width: 430px; flex: none; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
  .right { flex: 1; min-width: 0; overflow: auto; border: 1px solid var(--border); background: var(--field); }
  .wide { width: 100%; }
  .grid3 { display: grid; grid-template-columns: auto 1fr auto; gap: 5px 8px; align-items: center; }
  .span2 { grid-column: span 2; }
  .span3 { grid-column: span 3; }
  .motors { display: grid; grid-template-columns: auto auto 1fr auto auto; gap: 5px 8px; align-items: center; }
  .slot { color: #6f8796; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .off { opacity: 0.5; }
  .small { min-width: 44px; }
  .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .flash { grid-column: span 2; background: #9a5a2a; color: white; font-weight: bold; font-size: 13px; padding: 8px;
           border-color: #7a4520; }
  .flash:disabled { background: #c9a78f; }
  .progress { grid-column: span 2; height: 10px; border: 1px solid var(--border); border-radius: 3px; background: var(--field);
              position: relative; overflow: hidden; }
  .progress .fill { position: absolute; inset: 0 auto 0 0; background: #8fc8f0; transition: width 0.3s; }
  .status { font-size: 12px; user-select: text; word-break: break-word; }
  .status .good { color: #2f9a2f; }
  .status .warn { color: #b8650a; }
  .status .bad { color: #d03030; }
  table { border-collapse: collapse; width: 100%; table-layout: fixed; font-size: 12px; }
  th, td { border: 1px solid #dcdcdc; padding: 3px 6px; text-align: left; white-space: nowrap; overflow: hidden;
           text-overflow: ellipsis; height: 18px; }
  th { background: #efefef; font-weight: normal; position: sticky; top: 0; }
  td.value { font-weight: bold; text-align: right; }
  td.editable { cursor: text; }
  td.editable:focus { outline: 2px solid var(--accent); outline-offset: -2px; }
  td.editing { padding: 0; }
  input.cell { width: 100%; box-sizing: border-box; text-align: right; font: inherit; font-weight: bold; }
  tr.info td:not(:first-child) { color: #969696; }
  td.measured { color: #2f9a2f; }
  td.edited, tr.info td.edited { color: #d08a1a; }
</style>
