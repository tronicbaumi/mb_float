<script>
  import { onMount } from 'svelte';
  import { appArgs, call, openPath } from './lib/engine.js';
  import { app, collectSettings, conn, loadSettings, log, refreshPorts, saveSettings } from './lib/state.svelte.js';
  import { nav, showTab } from './lib/nav.svelte.js';
  import Tabs from './lib/Tabs.svelte';
  import Connection from './panels/Connection.svelte';
  import MotorData from './panels/MotorData.svelte';
  import Log from './panels/Log.svelte';
  import Dialog from './lib/Dialog.svelte';
  import Install from './panels/Install.svelte';
  import { openInstall } from './tabs/boot.svelte.js';
  import { options, setAdvanced } from './lib/options.svelte.js';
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
  import BoardWindow from './panels/BoardWindow.svelte';
  import EeWindow from './panels/EeWindow.svelte';
  import { openEe } from './lib/ee.svelte.js';
  import Hardware from './tabs/Hardware.svelte';
  import { cl } from './tabs/currentLoop.svelte.js';
  import { rotor } from './tabs/rotor.svelte.js';
  import { demo, selftest } from './selftest.js';

  // main tabs; the Board editor and the first installation with the programmer are windows of the menu Options, the
  // tab Identification and Tuning needs Options > Advanced
  // the tuning tab step by step only with Options > Advanced (otherwise: Turnkey)
  const mainTabs = $derived([
    { id: 'turnkey', label: 'Turnkey (one click)' },
    { id: 'tune', label: 'Identification and Tuning', disabled: !options.advanced,
      title: options.advanced ? '' : 'step-by-step identification and tuning: enable it in the menu Options > Advanced' },
    { id: 'rotor', label: 'Rotor position' },
    { id: 'export', label: 'Parameters / firmware export' },
    { id: 'x2c', label: 'pyX2Cscope' },
    { id: 'boot', label: 'Boot loader' },
  ]);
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
  ];
  const topTabs = [{ id: 'motor', label: 'Motor data (nameplate)' }, { id: 'hw', label: 'Hardware' }];

  let here = '';
  let loaded = $state(false);
  let menuOpen = $state(false);                 // the menu Options of the header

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
      <div class="menu">
        <button class="menubtn" class:open={menuOpen} onclick={(e) => { e.stopPropagation(); menuOpen = !menuOpen; }}
                data-field="options">Options &#9662;</button>
        {#if menuOpen}
          <div class="dropdown" role="menu">
            <button role="menuitem" onclick={() => { menuOpen = false; openInstall(); }}
                    title="erases the chip and programs the boot loader + the mb_float firmware with MPLAB X IPE (PKoB4)">
              First installation (boot loader + firmware, IPE) ...</button>
            <label class="menucheck"
                   title="enables the tab Identification and Tuning: motor identification, current and speed loop step by step (the Turnkey tab does all of it with one click)">
              <input type="checkbox" checked={options.advanced} onchange={(e) => setAdvanced(e.currentTarget.checked)}
                     data-field="advanced" />
              Advanced: Identification and Tuning tab</label>
            <div class="sep"></div>
            <button role="menuitem" onclick={() => { menuOpen = false; showTab('board'); }}
                    title="motorBench custom board files (YAML) for any dsPIC33A device: create, check, save, use in the Hardware tab">
              Board editor ...</button>
            <div class="sep"></div>
            <button role="menuitem" onclick={() => { menuOpen = false; openEe(); }} data-field="ee" title="password">
              EE ...</button>
          </div>
        {/if}
      </div>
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
<BoardWindow />
<EeWindow />
<Install />
<Dialog />
<svelte:window onclick={(e) => { if (!e.target?.closest?.('.menucheck')) menuOpen = false; }} onkeydown={(e) => e.key === 'Escape' && (menuOpen = false)} />

<style>
  .app { display: flex; flex-direction: column; height: 100vh; padding: 6px 8px; box-sizing: border-box; gap: 4px; }
  header { display: flex; gap: 10px; align-items: stretch; }
  .toptabs { display: flex; flex-direction: column; }
  .toptabs .tabbody { border: 1px solid var(--border); border-top: 0; padding: 6px 8px; background: var(--panel); flex: 1; }
  .toptabs [hidden] { display: none; }
  .help { margin-left: auto; display: flex; gap: 6px; align-items: flex-start; }
  .menu { position: relative; }
  .menubtn.open { background: var(--field); }
  .dropdown { position: absolute; right: 0; top: calc(100% + 2px); z-index: 50; background: var(--panel);
              border: 1px solid var(--border); border-radius: 3px; box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25); padding: 3px;
              display: flex; flex-direction: column; min-width: 280px; }
  .dropdown button { text-align: left; border: 0; background: transparent; padding: 5px 10px; white-space: nowrap; }
  .dropdown button:hover, .menucheck:hover { background: var(--field); }
  .menucheck { display: flex; align-items: center; gap: 6px; padding: 5px 10px; white-space: nowrap; cursor: pointer; }
  .sep { border-top: 1px solid var(--border); margin: 3px 0; }
  .body { flex: 1; min-height: 0; display: flex; flex-direction: column; border: 1px solid var(--border); border-top: 0;
          background: var(--panel); padding: 6px; }
  .tabpage { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .tabpage[hidden], .fill[hidden] { display: none; }
  .tabbody.fill { flex: 1; min-height: 0; padding-top: 6px; }
  .fill { height: 100%; }
</style>
