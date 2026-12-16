<script>
  import { app, conn, connect, disconnect, refreshPorts } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import { boot } from '../tabs/boot.svelte.js';
  import { auto, setAutoconnect, suspendAutoconnect } from '../lib/autoconnect.svelte.js';

  const connecting = $derived(app.connecting);
  const on = $derived(app.connected || !!app.monitor);      // monitor: a firmware without harness (pyX2Cscope tab only)

  async function toggle() {
    if (on) { suspendAutoconnect(); await disconnect(); return; }
    await connect();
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
    <label class="auto" title="COM autoconnect: while not connected, look for the board (the port above, then every port of a Microchip tool such as the PKoB4) and connect when its firmware answers. Disconnect pauses it until the board is unplugged or the box is ticked again. Not in the simulation.">
      <input type="checkbox" checked={auto.enabled} onchange={(e) => setAutoconnect(e.currentTarget.checked)}
             disabled={app.sim} data-field="autoconnect" /> Auto</label>
    <button class="connect" onclick={toggle} disabled={connecting || (app.busy && !app.live) || !!app.engineDown || !!boot.running}>
      {on ? 'Disconnect' : app.harnessBuild ? 'Building the harness ...' : connecting ? 'Connecting ...' : 'Connect'}
    </button>
  </div>
  <div class="status {app.monitor && !app.connected ? 'good' : app.status.tone}">
    {app.engineDown || (app.monitor && !app.connected
      ? `${app.monitor.split(/[\\/]/).pop()}: no tuner harness - pyX2Cscope tab only` : app.status.text)}
    {#if !on && !app.sim && !app.engineDown && auto.enabled && auto.text}<div class="autotext" data-field="autotext">{auto.text}</div>{/if}</div>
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
  .auto { display: flex; align-items: center; gap: 3px; white-space: nowrap; }
  .autotext { font-weight: normal; color: var(--dim); font-size: 11px; }
</style>
