<script>
  import { app, conn, connect, disconnect, refreshPorts } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';

  let connecting = $state(false);

  async function toggle() {
    if (app.connected) { await disconnect(); return; }
    connecting = true;
    try { await connect(); } finally { connecting = false; }
  }
</script>

<fieldset class="group connection">
  <legend>Connection</legend>
  <div class="grid">
    <label for="port">Port</label>
    <span class="row">
      <input id="port" list="ports" bind:value={conn.port} disabled={app.connected || connecting} style="width: 110px" />
      <datalist id="ports">
        {#each conn.ports as p (p.device)}<option value={p.device}>{p.description}</option>{/each}
      </datalist>
      <button onclick={refreshPorts} title="rescan for available COM ports" disabled={app.connected}>Refresh</button>
    </span>
    <label for="baud">Baud</label>
    <NumField bind:value={conn.baud} min={9600} max={3000000} decimals={0} step={9600} width={74}
              disabled={app.connected || connecting} />
    <span class="sim">{#if app.sim}<span class="badge" title="started with --sim">SIMULATION</span>{/if}</span>
    <span></span>
    <button class="connect" onclick={toggle} disabled={connecting || (app.busy && !app.live) || !!app.engineDown}>
      {app.connected ? 'Disconnect' : connecting ? 'Connecting ...' : 'Connect'}
    </button>
  </div>
  <div class="status {app.status.tone}">{app.engineDown || app.status.text}</div>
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
