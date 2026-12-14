<script>
  // number entry like the QDoubleSpinBox of the Qt GUI: range, decimals, suffix, arrow keys / wheel step;
  // the value is committed on Enter / leaving the field (no update per keystroke)
  let {
    value = $bindable(0), min = -Infinity, max = Infinity, decimals = 3, step = null, suffix = '',
    disabled = false, width = 92, title = '', special = '', onchange = null,
  } = $props();

  const fmt = (v) => (special && v === min ? special : Number(v).toFixed(decimals));
  let text = $state('');
  $effect.pre(() => { text = fmt(value); });

  const stepSize = $derived(step ?? Math.pow(10, -Math.min(decimals, 2)));

  function commit(v) {
    if (!Number.isFinite(v)) { text = fmt(value); return; }
    v = Math.min(max, Math.max(min, v));
    v = Number(v.toFixed(decimals));
    text = fmt(v);
    if (v !== value) { value = v; onchange?.(v); }
  }
  function onkey(e) {
    if (e.key === 'Enter') { commit(parseFloat(text)); e.target.select(); }
    else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault();
      commit((parseFloat(text) || 0) + (e.key === 'ArrowUp' ? stepSize : -stepSize));
    } else if (e.key === 'Escape') text = fmt(value);
  }
  function onwheel(e) {
    if (document.activeElement !== e.currentTarget) return;
    e.preventDefault();
    commit((parseFloat(text) || 0) + (e.deltaY < 0 ? stepSize : -stepSize));
  }
</script>

<span class="num" class:disabled style:width="{width + 18}px" {title}>
  <input type="text" inputmode="decimal" bind:value={text} {disabled} onkeydown={onkey} onwheel={onwheel}
         onblur={() => commit(text === special ? min : parseFloat(text))} />
  {#if suffix}<span class="suffix">{suffix.trim()}</span>{/if}
</span>

<style>
  .num { display: inline-flex; align-items: center; background: var(--field); border: 1px solid var(--border);
         border-radius: 3px; padding: 0 4px; box-sizing: border-box; }
  .num:focus-within { border-color: var(--accent); }
  .num.disabled { opacity: 0.5; }
  input { flex: 1; min-width: 0; background: transparent; border: 0; color: var(--fg); padding: 2px 0;
          font: inherit; text-align: right; outline: none; }
  .suffix { color: var(--dim); margin-left: 4px; white-space: nowrap; }
</style>
