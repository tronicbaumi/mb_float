<script>
  // tab bar; items = [{id, label, ported, disabled, title}] - tabs that are not in the web GUI yet are shown in italics
  let { items, active = $bindable(), small = false } = $props();
</script>

<div class="tabs" class:small role="tablist">
  {#each items as it (it.id)}
    <button role="tab" class:active={active === it.id} class:todo={it.ported === false} aria-selected={active === it.id}
            disabled={!!it.disabled} title={it.title ?? ''} onclick={() => (active = it.id)}>{it.label}</button>
  {/each}
</div>

<style>
  .tabs { display: flex; gap: 2px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
  button { background: var(--panel2); color: var(--dim); border: 1px solid var(--border); border-bottom: 0;
           border-radius: 4px 4px 0 0; padding: 5px 12px; cursor: pointer; font: inherit; }
  .small button { padding: 3px 10px; }
  button:hover { color: var(--fg); }
  button.active { background: var(--panel); color: var(--fg); border-color: var(--accent); border-bottom: 1px solid var(--panel);
                  margin-bottom: -1px; }
  button.todo { font-style: italic; }
  button:disabled { color: #a8a8a8; background: var(--panel2); border-color: var(--border); }
</style>
