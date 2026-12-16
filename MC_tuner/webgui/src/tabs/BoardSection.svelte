<script>
  // optional part of the board file (board_tab _be_section): a group box with a check box; off = the entry is removed,
  // on again = its values of before (or the defaults of the engine)
  import { isSet, setSection } from './board.svelte.js';

  let { path, title, tip = '', children } = $props();
  const on = $derived(isSet(path));
</script>

<fieldset class="group" disabled={!on} title={tip || null}>
  <legend><label class="check"><input type="checkbox" data-path={path} checked={on}
                                      onchange={(e) => setSection(path, e.currentTarget.checked)} /> {title}</label></legend>
  {@render children()}
</fieldset>

<style>
  .check { display: inline-flex; align-items: center; gap: 4px; }
  fieldset:disabled :global(.rows) { opacity: 0.55; }
</style>
