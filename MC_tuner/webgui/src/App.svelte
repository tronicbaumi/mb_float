<script>
  import { onMount } from 'svelte';
  import { appArgs, call, openPath } from './lib/engine.js';
  import { app, conn, connect, loadSettings, log, motor, refreshPorts, saveSettings } from './lib/state.svelte.js';
  import Tabs from './lib/Tabs.svelte';
  import Connection from './panels/Connection.svelte';
  import MotorData from './panels/MotorData.svelte';
  import Log from './panels/Log.svelte';
  import NotPorted from './panels/NotPorted.svelte';
  import CurrentLoop from './tabs/CurrentLoop.svelte';
  import { applySettings as clSettings, capture, cl } from './tabs/currentLoop.svelte.js';
  import { selftest } from './selftest.js';

  // same structure as the PyQt window; ported: false = still only in MC_tuner.py
  const mainTabs = [
    { id: 'turnkey', label: 'Turnkey (one click)', ported: false },
    { id: 'tune', label: 'Identification and Tuning' },
    { id: 'rotor', label: 'Rotor position', ported: false },
    { id: 'export', label: 'Parameters / firmware export', ported: false },
    { id: 'x2c', label: 'pyX2Cscope', ported: false },
    { id: 'boot', label: 'Boot loader', ported: false },
    { id: 'board', label: 'Board editor', ported: false },
  ];
  const tuneTabs = [
    { id: 'ident', label: 'Motor identification', ported: false },
    { id: 'current', label: 'Current loop (Id / Iq)' },
    { id: 'speed', label: 'Speed loop', ported: false },
  ];
  const rotorTabs = [
    { id: 'select', label: 'Selection', ported: false },
    { id: 'est', label: 'Sensorless estimator', ported: false },
    { id: 'hfi', label: 'HFI (standstill)', ported: false },
    { id: 'hall', label: 'Hall sensors', ported: false },
    { id: 'qei', label: 'Encoder (QEI)', ported: false },
  ];
  const topTabs = [{ id: 'motor', label: 'Motor data (nameplate)' }, { id: 'hw', label: 'Hardware', ported: false }];

  let main = $state('tune');
  let tune = $state('current');
  let rotor = $state('select');
  let top = $state('motor');
  let here = '';
  let loaded = $state(false);

  const label = (list, id) => list.find((t) => t.id === id)?.label ?? id;

  onMount(async () => {
    const args = await appArgs();
    const info = await call('app.info');
    here = info.here;
    app.defaultElf = info.default_elf;
    conn.elf = info.default_elf;
    const s = await loadSettings();
    clSettings(s);
    app.sim = !!args.sim;                     // command line wins over the settings file
    if (args.port) conn.port = args.port;
    if (args.elf) conn.elf = args.elf;
    loaded = true;
    refreshPorts();
    // (testing / docs) npm start -- --sim --screenshot out.png
    window.__demo = async () => {
      if (!(await connect())) return;
      await capture();
    };
    window.__selftest = selftest;                // npm run selftest
  });

  // settings are written 1 s after the last change (the window may be closed at any time)
  let saveTimer = null;
  $effect(() => {
    motor.v; motor.i; motor.n; motor.pp; motor.kv; conn.port; conn.elf; cl.bw; cl.os; cl.delay;
    if (!loaded) return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveSettings, 1000);
  });

  async function docs() {
    const err = await openPath(`${here}\\README.md`);
    if (err) log(`could not open README.md: ${err}`, 'error');
  }
</script>

<div class="app">
  <header>
    <Connection />
    <div class="toptabs">
      <Tabs items={topTabs} bind:active={top} small />
      <div class="tabbody">
        {#if top === 'motor'}<MotorData derivedText={cl.derivedText} />
        {:else}<NotPorted title="Hardware (board file)" />{/if}
      </div>
    </div>
    <div class="help">
      <button onclick={docs}>Documentation</button>
    </div>
  </header>

  <Tabs items={mainTabs} bind:active={main} />
  <section class="body">
    <!-- every page stays mounted (state, plots), only the visible one is shown -->
    <div class="tabpage" hidden={main !== 'tune'}>
      <Tabs items={tuneTabs} bind:active={tune} />
      <div class="tabbody fill">
        <div class="fill" hidden={tune !== 'current'}><CurrentLoop /></div>
        {#if tune !== 'current'}<NotPorted title={label(tuneTabs, tune)} />{/if}
      </div>
    </div>
    <div class="tabpage" hidden={main !== 'rotor'}>
      <Tabs items={rotorTabs} bind:active={rotor} />
      <div class="tabbody fill"><NotPorted title={label(rotorTabs, rotor)} /></div>
    </div>
    {#if main !== 'tune' && main !== 'rotor'}
      <div class="tabpage"><NotPorted title={label(mainTabs, main)} /></div>
    {/if}
  </section>
  <Log />
</div>

<style>
  .app { display: flex; flex-direction: column; height: 100vh; padding: 6px 8px; box-sizing: border-box; gap: 4px; }
  header { display: flex; gap: 10px; align-items: stretch; }
  .toptabs { display: flex; flex-direction: column; }
  .toptabs .tabbody { border: 1px solid var(--border); border-top: 0; padding: 6px 8px; background: var(--panel); flex: 1; }
  .help { margin-left: auto; }
  .body { flex: 1; min-height: 0; display: flex; flex-direction: column; border: 1px solid var(--border); border-top: 0;
          background: var(--panel); padding: 6px; }
  .tabpage { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .tabpage[hidden], .fill[hidden] { display: none; }
  .tabbody.fill { flex: 1; min-height: 0; padding-top: 6px; }
  .fill { height: 100%; }
</style>
