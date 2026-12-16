<script>
  // text with suggestions (board_tab _be_free): clock source, PWM fault source
  import { get, setValue } from './board.svelte.js';

  let { path, items = [], title = '' } = $props();
  const id = $derived(`dl-${path.replace(/\./g, '-')}`);
  const shown = $derived(String(get(path, '') ?? ''));
  let value = $state('');
  $effect.pre(() => { value = shown; });

  function commit() {
    if (value.trim() !== shown) setValue(path, value.trim() || null);
  }
</script>

<input type="text" list={id} data-path={path} {title} bind:value onchange={commit}
       onkeydown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />
<datalist {id}>{#each items as it (it)}<option value={it}></option>{/each}</datalist>

<style>
  input { width: 200px; box-sizing: border-box; }
</style>
