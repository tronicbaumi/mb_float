<script>
  // line edit of the board editor (board_tab _be_line): text / number (parsed by the engine), committed on Enter or when
  // the field is left; a text that is not a number is refused and marked, the value stays
  import { be, setText, text } from './board.svelte.js';

  let { path, number = false, integer = false, tip = '', width = null, disabled = false } = $props();

  const shown = $derived(text(path));
  const err = $derived(be.fieldErr[path] ?? '');
  let value = $state('');
  $effect.pre(() => {
    const s = shown;
    if (!be.fieldErr[path]) value = s;
  });

  function commit() {
    if (value === shown && !err) return;
    setText(path, value, number, integer);
  }
</script>

<input type="text" class:bad={!!err} data-path={path} title={err || tip} {disabled} bind:value
       style:width={width ? `${width}px` : null}
       onchange={commit} onkeydown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />

<style>
  input { min-width: 60px; width: 150px; box-sizing: border-box; }
  input.bad { color: #c03030; border-color: #c03030; }
</style>
