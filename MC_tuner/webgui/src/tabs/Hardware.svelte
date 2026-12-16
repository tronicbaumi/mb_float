<script>
  // Hardware tab next to the motor data (small box in the header): board file of the firmware projects
  import { hw, hwAdd, hwApply, hwRemove, hwSelect, isCustom } from './hardware.svelte.js';

  const info = $derived(hw.info);
  const fmtTitle = (i) => (i ? `${i.description ?? ''}\n${i.path}`.trim() : '');
</script>

<div class="hw">
  <div class="row">
    <span>Board</span>
    <select class="board" value={hw.selected} onchange={(e) => hwSelect(e.currentTarget.value)}
            title="Hardware file (motorBench custom board format, *.yaml): the board and the DIM the firmware projects are built for. Supported: MCLV-48V-300W with the dsPIC33AK128MC106 or the dsPIC33AK512MC510 DIM; a custom file may change the scaling and the limits only">
      {#each hw.boards as b (b.path)}<option value={b.path} title={b.error || b.path}>{b.label}</option>{/each}
    </select>
    <button onclick={() => hwAdd()} title="Add a custom board file exported from motorBench (*.yaml)">Add...</button>
    <button onclick={hwRemove} disabled={!isCustom(hw.selected)}
            title="Remove the selected custom board file from the list (the file stays on disk)">Remove</button>
  </div>
  <div class="info" title={fmtTitle(info)}>
    {#if info && !info.ok}
      <span class="bad">{info.error}</span>
    {:else if info}
      <b>{info.device}</b>&nbsp; {info.text}
      {#each info.errors as e, i (i)}<br /><span class="bad">{e}</span>{/each}
      {#each info.warnings as w, i (i)}<br /><span class="warn">{w}</span>{/each}
    {/if}
  </div>
  <div class="row">
    <span class="status" class:good={info?.matches} class:warn={info?.ok && !info.matches}>
      {hw.applying ? 'applying ...' : info?.ok ? info.status : ''}</span>
    <button class="apply" onclick={() => hwApply()} disabled={!info?.apply_enabled || hw.applying}
            title="Rewrites the self-commissioning project mb_float.X and the boot loader bootloader.X for this board (device files, linker script, current / voltage scaling, dead time) and builds them. The generated projects take the device files from mb_float.X.">
      Apply to firmware</button>
  </div>
</div>

<style>
  .hw { display: flex; flex-direction: column; gap: 4px; width: 560px; font-size: 11px; }
  .row { display: flex; gap: 6px; align-items: center; }
  .board { flex: 1; min-width: 260px; font-size: 12px; }
  .info { line-height: 1.35; user-select: text; }
  .status { flex: 1; }
  .apply { margin-left: auto; flex: none; }
  .good { color: #2f8a2f; }
  .warn { color: #b06a00; }
  .bad { color: #c03030; }
</style>
