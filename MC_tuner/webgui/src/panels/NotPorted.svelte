<script>
  let { title } = $props();
</script>

<div class="todo">
  <h3>{title}</h3>
  <p>This tab is not in the web GUI yet. Until it is, use the PyQt GUI: <code>python MC_tuner.py</code>
     (or <code>MC_tuner.exe</code>). It uses the same settings file.</p>
  <p class="dim">Close the web GUI first, because only one program can use the COM port.</p>
</div>

<style>
  .todo { padding: 30px; max-width: 640px; }
  h3 { margin: 0 0 10px; }
  .dim { color: var(--dim); }
  code { background: var(--field); padding: 1px 5px; border-radius: 3px; }
</style>
