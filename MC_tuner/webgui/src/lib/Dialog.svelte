<script>
  import NumField from './NumField.svelte';
  import { closeDialog, dlg } from './dialog.svelte.js';

  let okBtn = $state();
  $effect(() => {
    if (!dlg.open) return;
    queueMicrotask(() => (dlg.kind === 'prompt' ? document.querySelector('.box input.prompt')?.select() : okBtn?.focus()));
  });
  const onkey = (e) => {
    if (!dlg.open) return;
    if (e.key === 'Escape') closeDialog(dlg.kind === 'choice' ? -1 : false);
  };
</script>

<svelte:window onkeydown={onkey} />

{#if dlg.open}
  <div class="backdrop" role="presentation">
    <div class="box" role="dialog" aria-modal="true" aria-label={dlg.title}>
      <div class="title">{dlg.title}</div>
      {#if dlg.kind === 'motor'}
        <div class="form">
          <span>Rated voltage (DC)</span><NumField bind:value={dlg.motor.v} min={1} max={100} decimals={1} step={1} suffix=" V" />
          <span>Rated speed</span><NumField bind:value={dlg.motor.n} min={100} max={30000} decimals={0} step={100} suffix=" rpm" />
          <span>Rated current (peak)</span><NumField bind:value={dlg.motor.i} min={0.1} max={50} decimals={2} step={0.5} suffix=" A" />
          <span>Pole pairs</span><NumField bind:value={dlg.motor.pp} min={1} max={50} decimals={0} step={1} />
          <span>Kv (optional)</span><NumField bind:value={dlg.motor.kv} min={0} max={20000} decimals={0} step={10} suffix=" rpm/V"
                                              special="unknown" />
        </div>
      {:else if dlg.kind === 'prompt'}
        {#if dlg.text}<div class="text">{dlg.text}</div>{/if}
        {#if dlg.password}
          <input class="prompt" type="password" bind:value={dlg.value} data-field="password"
                 onkeydown={(e) => e.key === 'Enter' && closeDialog(true)} />
        {:else}
          <input class="prompt" type="text" bind:value={dlg.value} onkeydown={(e) => e.key === 'Enter' && closeDialog(true)} />
        {/if}
      {:else}
        <div class="text">{dlg.text}</div>
      {/if}
      <div class="buttons">
        {#if dlg.kind === 'confirm'}
          <button bind:this={okBtn} onclick={() => closeDialog(true)}>Yes</button>
          <button onclick={() => closeDialog(false)}>No</button>
        {:else if dlg.kind === 'choice'}
          {#each dlg.choices as c, i (i)}
            {#if i === 0}<button bind:this={okBtn} onclick={() => closeDialog(i)}>{c}</button>
            {:else}<button onclick={() => closeDialog(i)}>{c}</button>{/if}
          {/each}
        {:else if dlg.kind === 'motor' || dlg.kind === 'prompt'}
          <button bind:this={okBtn} onclick={() => closeDialog(true)}>OK</button>
          <button onclick={() => closeDialog(false)}>Cancel</button>
        {:else}
          <button bind:this={okBtn} onclick={() => closeDialog(true)}>OK</button>
        {/if}
      </div>
    </div>
  </div>
{/if}

<style>
  .backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.3); display: flex; align-items: center;
              justify-content: center; z-index: 100; }
  .box { background: var(--panel); border: 1px solid var(--border); border-radius: 4px; padding: 12px 16px; min-width: 320px;
         max-width: 640px; box-shadow: 0 6px 24px rgba(0, 0, 0, 0.3); }
  .title { font-weight: bold; margin-bottom: 10px; }
  .form { display: grid; grid-template-columns: auto auto; gap: 6px 12px; align-items: center; }
  .text { white-space: pre-wrap; user-select: text; }
  .prompt { width: 100%; box-sizing: border-box; margin-top: 8px; }
  .buttons { display: flex; justify-content: flex-end; gap: 6px; margin-top: 14px; }
  .buttons button { min-width: 76px; }
</style>
