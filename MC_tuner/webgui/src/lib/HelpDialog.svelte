<script>
  // a help window: sections [{title, body: [paragraph | [list item, ...]]}], the headings on the left
  let { open = $bindable(false), title = 'Help', sections = [] } = $props();
  let current = $state(0);

  const onkey = (e) => { if (open && e.key === 'Escape') open = false; };
</script>

<svelte:window onkeydown={onkey} />

{#if open}
  <div class="backdrop" role="presentation">
    <div class="box" role="dialog" aria-modal="true" aria-label={title} data-tab="help">
      <div class="title">{title}</div>
      <div class="main">
        <nav>
          {#each sections as s, i (s.title)}
            <button class:active={i === current} onclick={() => (current = i)}>{s.title}</button>
          {/each}
        </nav>
        <article data-field="help-text">
          <h3>{sections[current]?.title}</h3>
          {#each sections[current]?.body ?? [] as block, i (i)}
            {#if Array.isArray(block)}
              <ul>{#each block as item, k (k)}<li>{item}</li>{/each}</ul>
            {:else}
              <p>{block}</p>
            {/if}
          {/each}
        </article>
      </div>
      <div class="buttons"><button onclick={() => (open = false)}>Close</button></div>
    </div>
  </div>
{/if}

<style>
  .backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.3); display: flex; align-items: center;
              justify-content: center; z-index: 95; }
  .box { background: var(--panel); border: 1px solid var(--border); border-radius: 4px; padding: 12px 16px; width: 760px;
         max-width: 95vw; height: 470px; max-height: 90vh; display: flex; flex-direction: column; gap: 8px;
         box-shadow: 0 6px 24px rgba(0, 0, 0, 0.3); }
  .title { font-weight: bold; }
  .main { flex: 1; min-height: 0; display: flex; gap: 10px; }
  nav { width: 190px; flex: none; display: flex; flex-direction: column; gap: 3px; }
  nav button { text-align: left; }
  nav button.active { font-weight: bold; background: var(--field); }
  article { flex: 1; overflow: auto; background: var(--field); border: 1px solid var(--border); border-radius: 3px;
            padding: 4px 12px; user-select: text; line-height: 1.4; }
  h3 { font-size: 13px; margin: 6px 0 8px; }
  p { margin: 0 0 8px; }
  ul { margin: 0 0 8px; padding-left: 18px; }
  .buttons { display: flex; justify-content: flex-end; }
</style>
