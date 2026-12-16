<script>
  // selection list of the board editor (board_tab _be_combo / _be_fill_combo): a "none" entry, the items; a value that is
  // not possible (left over after a device change, or from a loaded file) is kept, shown "(not possible)" and marked
  import { choices, get, NONE_TEXT, setValue } from './board.svelte.js';

  let {
    path, items = null, noneText = NONE_TEXT, commit = null, cell = false, disabled = false, wide = false,
  } = $props();

  const fill = $derived.by(() => {
    const value = get(path, null);
    const ch = items ? { items, problem: '' } : choices(path);
    const opts = [];
    if (noneText !== null) opts.push({ value: null, text: noneText, bad: false });
    let index = value == null ? 0 : -1;
    for (const [v, t] of ch.items) {
      opts.push({ value: v, text: t, bad: false });
      if (value != null && v === value) index = opts.length - 1;
    }
    if (value != null && index < 0) {
      opts.push({ value, text: `${value}  (not possible)`, bad: true });
      index = opts.length - 1;
    }
    if (index < 0) {
      opts.push({ value: null, text: '- select -', bad: false });
      index = opts.length - 1;
    }
    return { opts, index, problem: ch.problem };
  });

  function changed(e) {
    const o = fill.opts[+e.currentTarget.value];
    if (!o) return;
    if (commit) commit(o.value);
    else setValue(path, o.value);
  }
</script>

<select class:bad={!!fill.problem} class:cell class:wide data-path={path} {disabled}
        title={fill.problem || fill.opts[fill.index]?.text} value={String(fill.index)} onchange={changed}>
  {#each fill.opts as o, i (i)}<option value={String(i)} class:badopt={o.bad}>{o.text}</option>{/each}
</select>

<style>
  select { min-width: 130px; max-width: 300px; }
  select.wide { min-width: 200px; }
  select.cell { min-width: 90px; max-width: 220px; }
  select.bad { color: #c03030; }
  option { color: var(--fg); }
  option.badopt { color: #c03030; }
</style>
