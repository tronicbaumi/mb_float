<script>
  // check box of the board editor (board_tab _be_flag): parent = the entry it belongs to (disabled while that is not set)
  import { get, isSet, setValue } from './board.svelte.js';

  let { path, parent = '', label = '' } = $props();
</script>

<label class="check">
  <input type="checkbox" data-path={path} checked={!!get(path, false)} disabled={!!parent && !isSet(parent)}
         onchange={(e) => setValue(path, e.currentTarget.checked)} />{label}
</label>

<style>
  .check { display: inline-flex; align-items: center; gap: 4px; }
</style>
