<script>
  import { onMount } from 'svelte';
  import { appArgs, call, openPath } from './lib/engine.js';
  import { app, collectSettings, conn, loadSettings, log, refreshPorts, saveSettings } from './lib/state.svelte.js';
  import { nav } from './lib/nav.svelte.js';
  import Tabs from './lib/Tabs.svelte';
  import Connection from './panels/Connection.svelte';
  import MotorData from './panels/MotorData.svelte';
  import Log from './panels/Log.svelte';
  import Dialog from './lib/Dialog.svelte';
  import Turnkey from './tabs/Turnkey.svelte';
  import Ident from './tabs/Ident.svelte';
  import CurrentLoop from './tabs/CurrentLoop.svelte';
  import Speed from './tabs/Speed.svelte';
  import RotorSelect from './tabs/RotorSelect.svelte';
  import Estimator from './tabs/Estimator.svelte';
  import Hfi from './tabs/Hfi.svelte';
  import Hall from './tabs/Hall.svelte';
  import Qei from './tabs/Qei.svelte';
  import Export from './tabs/Export.svelte';
  import X2c from './tabs/X2c.svelte';
  import Boot from './tabs/Boot.svelte';
  import Board from './tabs/Board.svelte';
  import Hardware from './tabs/Hardware.svelte';
  import { cl } from './tabs/currentLoop.svelte.js';
  import { rotor } from './tabs/rotor.svelte.js';
  import { demo, selftest } from './selftest.js';

  // same structure as the PyQt window (its Settings windows Boot loader / Board editor are tabs here)
  const mainTabs = [
    { id: 'turnkey', label: 'Turnkey (one click)' },
    { id: 'tune', label: 'Identification and Tuning' },
    { id: 'rotor', label: 'Rotor position' },
    { id: 'export', label: 'Parameters / firmware export' },
    { id: 'x2c', label: 'pyX2Cscope' },
    { id: 'boot', label: 'Boot loader' },
    { id: 'board', label: 'Board editor' },
  ];
  const tuneTabs = [
    { id: 'ident', label: 'Motor identification', comp: Ident },
    { id: 'current', label: 'Current loop (Id / Iq)', comp: CurrentLoop },
    { id: 'speed', label: 'Speed loop', comp: Speed },
  ];
  // the HFI tab is off while Ld and Lq differ too little (as the PyQt GUI)
  const rotorTabs = $derived([
    { id: 'select', label: 'Selection', comp: RotorSelect },
    { id: 'est', label: 'Sensorless estimator', comp: Estimator },
    { id: 'hfi', label: 'HFI (standstill)', comp: Hfi, disabled: !rotor.hfiOk,
      title: rotor.hfiOk ? '' : 'Needs Ld and Lq to differ by at least 10 % - measure the motor or enter Ld / Lq on the current-loop tab' },
    { id: 'hall', label: 'Hall sensors', comp: Hall },
    { id: 'qei', label: 'Encoder (QEI)', comp: Qei },
  ]);
  const pageTabs = [
    { id: 'turnkey', comp: Turnkey }, { id: 'export', comp: Export }, { id: 'x2c', comp: X2c }, { id: 'boot', comp: Boot },
    { id: 'board', comp: Board },
  ];
  const topTabs = [{ id: 'motor', label: 'Motor data (nameplate)' }, { id: 'hw', label: 'Hardware' }];

  let here = '';
  let loaded = $state(false);

  onMount(async () => {
    const args = await appArgs();
    const info = await call('app.info');
    here = info.here;
    app.defaultElf = info.default_elf;
    conn.elf = info.default_elf;
    await loadSettings();                       // every tab reads its keys (onLoad)
    app.sim = !!args.sim;                       // command line wins over the settings file
    if (args.port) conn.port = args.port;
    if (args.elf) conn.elf = args.elf;
    loaded = true;
    refreshPorts();
    // (testing / docs) npm start -- --sim --screenshot out.png [--demo current|turnkey|<test name>]
    window.__demo = (mode) => demo(mode === 'current' ? 'currentLoop' : mode);
    window.__selftest = selftest;                // npm run selftest
  });

  // settings are written 1 s after the last change (the window may be closed at any time); collectSettings() reads
  // every value of every tab, so this effect runs on each change
  let saveTimer = null;
  $effect(() => {
    JSON.stringify(collectSettings());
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
      <Tabs items={topTabs} bind:active={nav.top} small />
      <div class="tabbody">
        <div data-tab="motor" hidden={nav.top !== 'motor'}><MotorData derivedText={cl.derivedText} /></div>
        <div data-tab="hw" hidden={nav.top !== 'hw'}><Hardware /></div>
      </div>
    </div>
    <div class="help">
      <button onclick={docs}>Documentation</button>
    </div>
  </header>

  <Tabs items={mainTabs} bind:active={nav.main} />
  <section class="body">
    <!-- every page stays mounted (state, plots), only the visible one is shown -->
    {#each pageTabs as p (p.id)}
      <div class="tabpage" data-tab={p.id} hidden={nav.main !== p.id}><p.comp /></div>
    {/each}
    <div class="tabpage" hidden={nav.main !== 'tune'}>
      <Tabs items={tuneTabs} bind:active={nav.tune} />
      <div class="tabbody fill">
        {#each tuneTabs as p (p.id)}
          <div class="fill" data-tab={p.id} hidden={nav.tune !== p.id}><p.comp /></div>
        {/each}
      </div>
    </div>
    <div class="tabpage" hidden={nav.main !== 'rotor'}>
      <Tabs items={rotorTabs} bind:active={nav.rotor} />
      <div class="tabbody fill">
        {#each rotorTabs as p (p.id)}
          <div class="fill" data-tab={p.id} hidden={nav.rotor !== p.id}><p.comp /></div>
        {/each}
      </div>
    </div>
  </section>
  <Log />
</div>
<Dialog />

<style>
  .app { display: flex; flex-direction: column; height: 100vh; padding: 6px 8px; box-sizing: border-box; gap: 4px; }
  header { display: flex; gap: 10px; align-items: stretch; }
  .toptabs { display: flex; flex-direction: column; }
  .toptabs .tabbody { border: 1px solid var(--border); border-top: 0; padding: 6px 8px; background: var(--panel); flex: 1; }
  .toptabs [hidden] { display: none; }
  .help { margin-left: auto; }
  .body { flex: 1; min-height: 0; display: flex; flex-direction: column; border: 1px solid var(--border); border-top: 0;
          background: var(--panel); padding: 6px; }
  .tabpage { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .tabpage[hidden], .fill[hidden] { display: none; }
  .tabbody.fill { flex: 1; min-height: 0; padding-top: 6px; }
  .fill { height: 100%; }
</style>
