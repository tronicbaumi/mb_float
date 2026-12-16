<script>
  import { app, conn, connect, disconnect, refreshPorts } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import { boot } from '../tabs/boot.svelte.js';

  let connecting = $state(false);
  const on = $derived(app.connected || !!app.monitor);      // monitor: a firmware without harness (pyX2Cscope tab only)

  async function toggle() {
    if (on) { await disconnect(); return; }
    connecting = true;
    try { await connect(); } finally { connecting = false; }
  }
</script>

<fieldset class="group connection">
  <legend>Connection</legend>
  <div class="grid">
    <label for="port">Port</label>
    <span class="row">
      <input id="port" list="ports" bind:value={conn.port} disabled={on || connecting} style="width: 110px" />
      <datalist id="ports">
        {#each conn.ports as p (p.device)}<option value={p.device}>{p.description}</option>{/each}
      </datalist>
      <button onclick={refreshPorts} title="rescan for available COM ports" disabled={on}>Refresh</button>
    </span>
    <label for="baud">Baud</label>
    <NumField bind:value={conn.baud} min={9600} max={3000000} decimals={0} step={9600} width={74}
              disabled={on || connecting} />
    <span class="sim">{#if app.sim}<span class="badge" title="started with --sim">SIMULATION</span>{/if}</span>
    <span></span>
    <button class="connect" onclick={toggle} disabled={connecting || (app.busy && !app.live) || !!app.engineDown || !!boot.running}>
      {on ? 'Disconnect' : app.harnessBuild ? 'Building the harness ...' : connecting ? 'Connecting ...' : 'Connect'}
    </button>
  </div>
  <div class="status {app.monitor && !app.connected ? 'good' : app.status.tone}">
    {app.engineDown || (app.monitor && !app.connected
      ? `${app.monitor.split(/[\\/]/).pop()}: no tuner harness - pyX2Cscope tab only` : app.status.text)}</div>
</fieldset>

<style>
  .connection { width: 380px; }
  .grid { display: grid; grid-template-columns: auto 1fr auto auto; gap: 5px 8px; align-items: center; }
  .row { display: flex; gap: 4px; }
  .connect { grid-column: 3 / span 2; }
  .badge { background: #6a4a00; color: #ffd27a; border-radius: 3px; padding: 1px 6px; font-size: 11px; }
  .status { font-weight: bold; margin-top: 6px; min-height: 2.6em; }
  .status.good { color: #7d7; }
  .status.bad { color: #e66; }
</style>
