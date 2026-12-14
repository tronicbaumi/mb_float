<script>
  import { app } from '../lib/state.svelte.js';

  let box;
  let follow = true;                       // keep the newest line in view unless the user scrolled up

  $effect(() => {
    app.log.length;
    if (box && follow) queueMicrotask(() => { box.scrollTop = box.scrollHeight; });
  });
  const onscroll = () => { follow = box.scrollTop + box.clientHeight >= box.scrollHeight - 4; };
</script>

<div class="log" bind:this={box} {onscroll}>
  {#each app.log as l, i (i)}
    <div class={l.kind}>{l.t}&nbsp; {l.text}</div>
  {/each}
</div>

<style>
  .log { height: 92px; overflow-y: auto; font-family: Consolas, monospace; font-size: 11px; background: var(--field);
         border: 1px solid var(--border); border-radius: 3px; padding: 3px 6px; white-space: pre-wrap; user-select: text; }
  .error { color: #f08a8a; }
  .stderr { color: #8a8f98; }
</style>
