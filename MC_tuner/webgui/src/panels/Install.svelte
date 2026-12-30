<script>
  // First installation / recovery with a programmer (MPLAB X IPE): the window of the menu Options.
  // Always the boot loader + the mb_float firmware (tuner harness); missing builds are made first (engine boot.program).
  import { boot, buildBootloader, closeInstall, install, programBoth, refreshProgrammers } from '../tabs/boot.svelte.js';

  const running = $derived(boot.running === 'build' || boot.running === 'program');
  const onkey = (e) => { if (install.open && e.key === 'Escape') closeInstall(); };
</script>

<svelte:window onkeydown={onkey} />

{#if install.open}
  <div class="backdrop" role="presentation">
    <div class="box" role="dialog" aria-modal="true" aria-label="First installation" data-tab="install">
      <div class="title">First installation / recovery with a programmer (MPLAB X IPE)</div>
      <div class="tool">
        <label for="programmer">Programmer</label>
        <select id="programmer" data-field="programmer" bind:value={install.programmer} disabled={running || install.searching}
                title="Microchip programmers / debuggers plugged in (on-board PKoB4, PICkit, ICD, Snap, ...)">
          {#each install.programmers as p (p.serial)}
            <option value={p.serial}>{p.name} - {p.serial}</option>
          {:else}
            <option value="">{install.searching ? 'searching ...' : 'none found (ipecmd looks for a PKoB4)'}</option>
          {/each}
        </select>
        <button onclick={refreshProgrammers} disabled={running || install.searching}
                title="search again for connected programmers">Refresh</button>
      </div>
      {#if boot.secure}
        <div class="secure" data-field="secure-note">
          <b>Encrypted boot loader</b> is ticked (Boot loader tab): both are built with the keys of<br />
          <span class="plain">{boot.keys || '(no key file)'}</span>
          <label title="IRREVERSIBLE: disables erasing and programming with a programmer for good">
            <input type="checkbox" bind:checked={install.permanent} disabled={running} data-field="permanent" />
            Permanent lock (cannot be undone: the chip can never be programmed with a programmer again)</label>
        </div>
      {/if}
      <div class="info {boot.prog.tone}" data-field="prog">{boot.prog.text}
        {#each boot.prog.lines as l, i (i)}<br /><span class="plain">{l}</span>{/each}</div>

      <div class="buttons">
        <button onclick={buildBootloader} disabled={running}>Build boot loader (bootloader.X)</button>
        <span class="gap"></span>
        <button class="program" onclick={() => programBoth()} disabled={running}
                title="erases the chip and programs the boot loader and the mb_float firmware with MPLAB X IPE">
          Program boot loader + mb_float firmware</button>
        <button onclick={closeInstall} disabled={running}>Close</button>
      </div>
    </div>
  </div>
{/if}

<style>
  /* below the message boxes of Dialog.svelte (z-index 100): the questions of Program show on top */
  .backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.3); display: flex; align-items: center;
              justify-content: center; z-index: 90; }
  .box { background: var(--panel); border: 1px solid var(--border); border-radius: 4px; padding: 12px 16px; width: 600px;
         box-shadow: 0 6px 24px rgba(0, 0, 0, 0.3); display: flex; flex-direction: column; gap: 8px; }
  .title { font-weight: bold; }
  .tool { display: flex; gap: 8px; align-items: center; }
  .tool select { flex: 1; min-width: 0; }
  .info { min-height: 1.3em; user-select: text; word-break: break-word; }
  .plain { color: var(--fg); font-family: Consolas, monospace; font-size: 11px; }
  .buttons { display: flex; gap: 6px; margin-top: 6px; }
  .gap { flex: 1; }
  .secure { border: 1px solid var(--border); border-radius: 3px; padding: 6px 8px; line-height: 1.5; }
  .secure label { display: flex; gap: 4px; align-items: center; color: #c03030; }
  .program { background: #9a5a2a; color: white; font-weight: bold; border-color: #7a4520; }
  .program:disabled { background: #c9a78f; color: #eee; }
  .good { color: #2f8a2f; }
  .bad { color: #c03030; }
</style>
