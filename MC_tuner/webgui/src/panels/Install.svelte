<script>
  // First installation / recovery with the programmer (PKoB4, MPLAB X IPE): the window of the menu Options.
  // Default: the boot loader + the mb_float firmware (tuner harness); missing builds are made first (engine boot.program).
  import { boot, buildBootloader, closeInstall, install, programBoth } from '../tabs/boot.svelte.js';
  import { showTab } from '../lib/nav.svelte.js';

  const running = $derived(boot.running === 'build' || boot.running === 'program');
  const onkey = (e) => { if (install.open && e.key === 'Escape') closeInstall(); };
  const toTab = () => { install.open = false; showTab('boot'); };
</script>

<svelte:window onkeydown={onkey} />

{#if install.open}
  <div class="backdrop" role="presentation">
    <div class="box" role="dialog" aria-modal="true" aria-label="First installation" data-tab="install">
      <div class="title">First installation / recovery with the programmer (PKoB4, MPLAB X IPE)</div>
      <p class="text">Erases the chip and programs the boot loader together with an application (one hex, configuration
        words of the boot loader). Afterwards firmware updates go over the UART (Boot loader tab).</p>

      <div class="hex" data-field="hex">boot loader hex: {boot.hex.path}{#if !boot.hex.built}&nbsp; -
        <span class="warn">not built yet (built when programming)</span>{/if}</div>

      <fieldset class="group">
        <legend>Application</legend>
        <label class="radio" title="the self-commissioning firmware of this tool (mb_float.X); built first when it is missing">
          <input type="radio" bind:group={install.source} value="harness" disabled={running} data-field="src-harness" />
          mb_float firmware (tuner harness)</label>
        <div class="path" data-field="harness">{install.harness || 'mb_float.X not built yet (built when programming)'}</div>
        <label class="radio" title="the application image chosen on the Boot loader tab (e.g. a generated project)">
          <input type="radio" bind:group={install.source} value="tab" disabled={running} data-field="src-tab" />
          the image of the Boot loader tab</label>
        <div class="path">{boot.image || '(none)'} &nbsp;<button class="link" onclick={toTab} disabled={running}>change ...</button></div>
      </fieldset>

      <div class="info {boot.prog.tone}" data-field="prog">{boot.prog.text}
        {#each boot.prog.lines as l, i (i)}<br /><span class="plain">{l}</span>{/each}</div>

      <div class="buttons">
        <button onclick={buildBootloader} disabled={running}>Build boot loader (bootloader.X)</button>
        <span class="gap"></span>
        <button class="program" onclick={() => programBoth()} disabled={running}
                title="erases the chip and programs the boot loader and the application above with MPLAB X IPE">
          Program boot loader + application</button>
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
  .text { margin: 0; line-height: 1.35; }
  .hex, .path { color: var(--dim); word-break: break-all; user-select: text; }
  .path { margin: 0 0 6px 22px; }
  .radio { display: flex; align-items: center; gap: 4px; }
  .link { padding: 0 6px; font-size: 11px; }
  .info { min-height: 1.3em; user-select: text; word-break: break-word; }
  .plain { color: var(--fg); font-family: Consolas, monospace; font-size: 11px; }
  .buttons { display: flex; gap: 6px; margin-top: 6px; }
  .gap { flex: 1; }
  .program { background: #9a5a2a; color: white; font-weight: bold; border-color: #7a4520; }
  .program:disabled { background: #c9a78f; color: #eee; }
  .good { color: #2f8a2f; }
  .warn { color: #b06a00; }
  .bad { color: #c03030; }
</style>
