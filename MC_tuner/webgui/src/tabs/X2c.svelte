<script>
  // pyX2Cscope tab: variable browser, watch list, scope (state and actions: x2c.svelte.js; PyQt: x2c_tab.py)
  import NumField from '../lib/NumField.svelte';
  import X2cScope from './X2cScope.svelte';
  import {
    FORMATS, MAX_CHANNELS, addSelected, chanClick, connElf, cursorText, cursorToggle, display,
    exportCsv, exportPng, fillList, filterChanged, formatValue, loadElfList, loadSetup, moveWatch, numText, raw, readAll,
    removeChan, removeWatch, sampleText, saveSetup, scopePlot, scopeStart, scopeStop, setRowNum, toggleExpand, treeClick,
    treeDouble, trendClear, trendPlot, trigOptions, visibleRows, watchClick, watchToScope, writeRow, xs,
  } from './x2c.svelte.js';

  const sess = $derived(xs.sess);
  const elf = $derived(sess ? sess.elf : connElf());
  const tree = $derived(visibleRows(raw.tree, raw.accept, raw.expanded));
  const sp = $derived.by(() => { xs.chans.forEach((c) => [c.on, c.gain, c.offset, c.color[0], c.color[1], c.color[2]]);
                                 raw.last; return scopePlot(); });
  const tp = $derived.by(() => { xs.trendV; xs.trendWin; xs.rows.forEach((r) => [r.trend, r.scale, r.offset, r.unit]);
                                 return trendPlot(); });
  const curText = $derived.by(() => { xs.cursors; xs.cur[0]; xs.cur[1]; raw.last;
                                      xs.chans.forEach((c) => [c.on, c.gain, c.offset]); return cursorText(); });
  const sample = $derived.by(() => { xs.factor; xs.ts; xs.nbuf; xs.chans.length; return sampleText(); });

  let scopePlotEl = $state(null);
  let trendPlotEl = $state(null);
  const png = () => (xs.plotTab === 'scope' ? scopePlotEl : trendPlotEl)?.png() ?? '';

  const hex = (c) => `#${c.map((v) => v.toString(16).padStart(2, '0')).join('')}`;
  const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  let colorInput = $state(null);
  let colorRow = -1;
  function pickColor(i) {
    colorRow = i;
    colorInput.value = hex(xs.chans[i].color);
    colorInput.click();
  }

  const typeTitle = (d) => (d && 'address' in d ? `address 0x${d.address.toString(16).toUpperCase()}` +
                                                  (d.enum && Object.keys(d.enum).length ? `\nenum: ${JSON.stringify(d.enum)}` : '') : '');
  const bad = (r) => r.got && (r.value === null || (typeof r.value === 'object' && !Array.isArray(r.value)));
  const rawTitle = (v) => (v !== null && typeof v === 'number' ? `raw ${numText(v, true)}` : '');
</script>

<div class="page">
  <div class="left">
    <fieldset class="group">
      <legend>Connection</legend>
      <div class="mode">
        {#if sess?.mode === 'own'}
          <b class="warn">connected</b> on {sess.port} - firmware without the tuner's test harness (e.g. a generated project):
          only this tab
        {:else if sess}
          <b class="good">connected</b> (tuner firmware) - the tab pauses while a tuner operation runs
        {:else}
          <b>not connected</b> - press Connect in the connection bar: the firmware on the chip is identified and its ELF
          loaded (harness or generated project)
        {/if}
      </div>
      <div class="elf" title="Connect (connection bar) identifies the firmware on the chip by the code CRC of its image and loads its ELF: the harness (mb_float.X) or a generated project">
        ELF: {elf}{sess ? '' : '  (connection bar)'}</div>
      <div class="devrow">
        <span class="dev">{sess?.device ?? ''}</span>
        <button onclick={loadElfList} disabled={xs.listBusy}
                title="reads the variable list from the ELF without a connection (browsing only)">Load variables from ELF</button>
      </div>
    </fieldset>

    <fieldset class="group vars">
      <legend>Variables</legend>
      <div class="row">
        <input type="search" class="grow" placeholder="filter, e.g. idq  or  mcf.*.kp*" bind:value={xs.filter}
               oninput={filterChanged} />
        <label class="check" title="list the special function registers of the device instead of the firmware variables">
          <input type="checkbox" bind:checked={xs.sfr} onchange={fillList} /> SFRs</label>
      </div>
      <div class="tree" role="tree" tabindex="-1"
           title="structures and arrays are one entry: + unfolds them. Double click a variable: watch; Add to watch / scope with a structure or array selected adds the variables in it">
        {#each tree as { n, depth } (n.path)}
          <!-- svelte-ignore a11y_click_events_have_key_events -->
          <div class="node" class:sel={raw.selected.has(n.path)} class:grey={n.children.length && !n.isVar}
               style:padding-left="{depth * 14 + 2}px" role="treeitem" aria-selected={raw.selected.has(n.path)} tabindex="-1"
               title={n.path} onclick={(e) => treeClick(n.path, e)} ondblclick={() => treeDouble(n)}>
            {#if n.children.length}
              <!-- svelte-ignore a11y_no_static_element_interactions -->
              <span class="box" onclick={(e) => { e.stopPropagation(); toggleExpand(n.path); }}
                    ondblclick={(e) => e.stopPropagation()}>{raw.expanded.has(n.path) ? '-' : '+'}</span>
            {:else}<span class="box none"></span>{/if}
            {n.label}
          </div>
        {/each}
      </div>
      <div class="count" class:err={xs.countErr}>{xs.count}</div>
      <div class="buttons2">
        <button onclick={() => addSelected('watch')} title="adds the selected variables to the watch list (or double click)">
          Add to watch</button>
        <button onclick={() => addSelected('scope')} title="adds the selected variables as scope channels (max. {MAX_CHANNELS})">
          Add to scope</button>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Set-up</legend>
      <div class="row">
        <button onclick={() => saveSetup()} title="saves the watch list, the scope channels and the trigger as JSON">Save...</button>
        <button onclick={() => loadSetup()}>Load...</button>
        <span class="grow"></span>
        <span class="note">writes bypass the tuner's safety limits</span>
      </div>
    </fieldset>
  </div>

  <div class="right">
    <fieldset class="group watch">
      <legend>Watch</legend>
      <div class="row">
        <label class="check" title="reads the rows with a tick in 'Name (live)' periodically">
          <input type="checkbox" bind:checked={xs.live} /> Live refresh every</label>
        <NumField bind:value={xs.interval} min={50} max={10000} decimals={0} step={50} suffix=" ms" width={60} />
        <span class="grow"></span>
        <button onclick={readAll} title="reads every row once">Read all</button>
        <button onclick={() => moveWatch(-1)}>Up</button>
        <button onclick={() => moveWatch(1)}>Down</button>
        <button onclick={watchToScope} title="adds the selected watch rows as scope channels">To scope</button>
        <button onclick={() => removeWatch()}>Remove</button>
        <button onclick={() => removeWatch(true)}>Clear</button>
      </div>
      <div class="table" title="tick the name: live refresh; type into 'Set value' + Enter: write (scaled units; enum names, 0x.. / 0b.. raw integers); tick 'Trend': plot over time">
        <table>
          <thead><tr><th class="wname">Name (live)</th><th style="width:120px">Type</th><th style="width:150px">Value</th>
            <th style="width:50px">Unit</th><th style="width:70px">Scale</th><th style="width:60px">Offset</th>
            <th style="width:66px">Format</th><th style="width:100px">Set value</th><th style="width:46px">Trend</th></tr></thead>
          <tbody>
            {#each xs.rows as r (r.id)}
              <tr class:sel={xs.wsel.includes(r.id)} onclick={(e) => { if (!(e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement)) watchClick(r.id, e); }}>
                <td title={r.name}><label class="check"><input type="checkbox" bind:checked={r.live} />
                  <span class="nm">{display(r.name)}{r.sfr ? '  (SFR)' : ''}</span></label></td>
                <td title={typeTitle(r.desc)}>{r.desc == null ? '' : (r.desc.error ?? r.desc.type ?? '')}</td>
                <td class="val" class:bad={bad(r)} title={rawTitle(r.value)}>{r.got ? formatValue(r.value, r) : ''}</td>
                <td><input class="cell" value={r.unit} onchange={(e) => { r.unit = e.currentTarget.value.trim(); }} /></td>
                <td><input class="cell num" value={numText(r.scale)}
                           onchange={(e) => { e.currentTarget.value = setRowNum(r, 'scale', e.currentTarget.value); }} /></td>
                <td><input class="cell num" value={numText(r.offset)}
                           onchange={(e) => { e.currentTarget.value = setRowNum(r, 'offset', e.currentTarget.value); }} /></td>
                <td><select class="cell" bind:value={r.fmt}>{#each FORMATS as f (f)}<option value={f}>{f}</option>{/each}</select></td>
                <td><input class="cell setv" bind:value={r.setText} onchange={() => writeRow(r, r.setText)} /></td>
                <td class="c"><input type="checkbox" bind:checked={r.trend} /></td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </fieldset>

    <fieldset class="group scope">
      <legend>Scope</legend>
      <div class="ctl">
        <div class="buttons3">
          <button class="run" onclick={() => scopeStart(true)} title="captures continuously (re-arms after every capture)">Run</button>
          <button onclick={() => scopeStart(false)}>Single</button>
          <button onclick={scopeStop}>Stop</button>
        </div>
        <fieldset class="group inner">
          <legend>Sampling and trigger</legend>
          <div class="grid2">
            <span>Sample time factor</span>
            <span class="row">
              <NumField bind:value={xs.factor} min={1} max={65536} decimals={0} step={1} width={56}
                        title={'sample time factor of the X2Cscope scope: 1 = a sample at every X2Cscope update call (control ISR), 2 = every 2nd call, ...\nsample time = factor x update period; longer records at lower resolution (the buffer holds a fixed number of samples)'} />
              <span class="sample" title="resulting sample time; record length = samples per channel x sample time (samples per channel known after the first capture with these channels)">{sample}</span>
            </span>
            <span>Update period</span>
            <NumField bind:value={xs.ts} min={0.1} max={100000} decimals={2} step={1} suffix=" us" width={70}
                      title="period of the X2Cscope update call in the firmware = its control period: 50 us for the harness (20 kHz); a generated project tells its own (control_frequency), set at connect" />
            <span>Trigger</span>
            <select bind:value={xs.trig}>{#each trigOptions() as o (o)}<option value={o}>{o}</option>{/each}</select>
            <span>Mode</span>
            <select bind:value={xs.mode} title="Auto: without trigger event within the time-out, one free-running capture is taken; Normal: waits for the trigger event">
              <option value={0}>Auto</option><option value={1}>Normal</option></select>
            <span>Edge</span>
            <select bind:value={xs.edge}><option value={0}>Rising</option><option value={1}>Falling</option></select>
            <span>Level</span>
            <NumField bind:value={xs.level} min={-1e9} max={1e9} decimals={4} step={1} width={90}
                      title="trigger level in raw units of the trigger variable (gain / offset of the channel not applied)" />
            <span>Pre-trigger</span>
            <NumField bind:value={xs.pre} min={0} max={100} decimals={0} step={1} suffix=" %" width={50}
                      title="part of the record before the trigger event" />
          </div>
        </fieldset>
        <div class="table chans" title="On: shown in the plot (all channels are captured); gain / offset: display scaling; double click the color to change it">
          <table>
            <thead><tr><th style="width:28px">On</th><th>Channel</th><th style="width:56px">Gain</th><th style="width:52px">Offset</th>
              <th style="width:40px">Color</th></tr></thead>
            <tbody>
              {#each xs.chans as c, i (c.name + (c.sfr ? ':sfr' : ''))}
                <tr class:sel={xs.csel.includes(i)} onclick={(e) => { if (!(e.target instanceof HTMLInputElement)) chanClick(i, e); }}>
                  <td class="c"><input type="checkbox" bind:checked={c.on} /></td>
                  <td title={c.name} class="nm">{display(c.name)}{c.sfr ? '  (SFR)' : ''}</td>
                  <td><input class="cell num" value={numText(c.gain)}
                             onchange={(e) => { e.currentTarget.value = setRowNum(c, 'gain', e.currentTarget.value); }} /></td>
                  <td><input class="cell num" value={numText(c.offset)}
                             onchange={(e) => { e.currentTarget.value = setRowNum(c, 'offset', e.currentTarget.value); }} /></td>
                  <td class="color" style:background={`rgb(${c.color.join(',')})`} ondblclick={() => pickColor(i)}></td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
        <input type="color" class="hidden" bind:this={colorInput}
               onchange={(e) => { if (colorRow >= 0 && xs.chans[colorRow]) xs.chans[colorRow].color = rgb(e.currentTarget.value); }} />
        <div class="buttons4">
          <button onclick={() => removeChan()}>Remove</button>
          <button onclick={() => removeChan(true)}>Clear</button>
          <button onclick={() => exportCsv()} title="exports the last capture (scaled values)">CSV...</button>
          <button onclick={() => exportPng(png)}>PNG...</button>
        </div>
      </div>

      <div class="plots">
        <div class="ptabs">
          <button class:active={xs.plotTab === 'scope'} onclick={() => (xs.plotTab = 'scope')}>Scope</button>
          <button class:active={xs.plotTab === 'trend'} onclick={() => (xs.plotTab = 'trend')}>Watch trend</button>
        </div>
        <div class="pbody" hidden={xs.plotTab !== 'scope'}>
          <div class="pl">
            <X2cScope bind:this={scopePlotEl} data={sp.data} series={sp.series} vline={sp.vline}
                      cursors={xs.cursors && raw.last ? xs.cur : null} oncursor={(i, x) => { xs.cur[i] = x; }} />
          </div>
          <div class="row curs">
            <label class="check"><input type="checkbox" checked={xs.cursors}
                                        onchange={(e) => cursorToggle(e.currentTarget.checked)} /> Cursors</label>
            <pre class="curtext">{curText}</pre>
          </div>
        </div>
        <div class="pbody" hidden={xs.plotTab !== 'trend'}>
          <div class="pl">
            <X2cScope bind:this={trendPlotEl} data={tp.data} series={tp.series} xLabel="time [s]" gaps />
          </div>
          <div class="row">
            <span>Window</span>
            <NumField bind:value={xs.trendWin} min={1} max={3600} decimals={2} step={1} suffix=" s" width={60} />
            <button onclick={trendClear}>Clear trend</button>
            <span class="note2">values of the watch rows with 'Trend' ticked, sampled at the live refresh rate</span>
          </div>
        </div>
      </div>
    </fieldset>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; }
  .left { width: 540px; flex: none; display: flex; flex-direction: column; gap: 6px; min-height: 0; }
  .right { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; min-height: 0; }
  .row { display: flex; gap: 5px; align-items: center; }
  .grow { flex: 1; min-width: 0; }
  .check { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
  .mode { margin-bottom: 3px; }
  .good { color: #2f8a2f; }
  .warn { color: #b8730b; }
  .elf { font-size: 11px; word-break: break-all; margin-bottom: 3px; user-select: text; }
  .devrow { display: flex; gap: 8px; align-items: flex-start; }
  .dev { flex: 1; color: var(--dim); font-size: 11px; user-select: text; }
  .vars { flex: 1; min-height: 120px; display: flex; flex-direction: column; gap: 4px; }
  .tree { flex: 1; min-height: 0; overflow: auto; background: var(--field); border: 1px solid var(--border); border-radius: 3px;
          font-size: 12px; }
  .node { white-space: nowrap; cursor: default; line-height: 18px; }
  .node.sel { background: #cce4f7; }
  .node.grey { color: #678; }
  .box { display: inline-block; width: 11px; height: 11px; line-height: 10px; text-align: center; font-size: 10px;
         border: 1px solid #999; margin-right: 4px; vertical-align: -1px; background: #fff; color: #333; cursor: pointer; }
  .box.none { border-color: transparent; background: transparent; cursor: default; }
  .count { color: var(--dim); font-size: 11px; }
  .count.err { color: #c03030; }
  .buttons2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .buttons3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 5px; }
  .buttons4 { display: grid; grid-template-columns: 1fr 1fr 1fr 1fr; gap: 4px; }
  .note { color: #c0306a; font-size: 11px; }
  .note2 { color: var(--dim); font-size: 11px; }
  .watch { flex: 2 1 0; min-height: 130px; display: flex; flex-direction: column; gap: 4px; }
  .scope { flex: 3 1 0; display: flex; gap: 8px; }              /* min-height auto: the controls stay visible */
  .table { flex: 1; min-height: 0; overflow: auto; background: var(--field); border: 1px solid var(--border); border-radius: 3px; }
  table { border-collapse: collapse; width: 100%; table-layout: fixed; }
  th { position: sticky; top: 0; background: var(--panel2); font-weight: normal; text-align: left; padding: 2px 4px;
       border-bottom: 1px solid var(--border); white-space: nowrap; overflow: hidden; }
  td { padding: 0 4px; height: 21px; border-bottom: 1px solid #eee; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  tr.sel td { background: #cce4f7; }
  td.c { text-align: center; }
  td.val { font-family: Consolas, monospace; }
  td.bad { color: #d33; }
  .nm { overflow: hidden; text-overflow: ellipsis; }
  .cell { width: 100%; box-sizing: border-box; border: 0 !important; background: transparent !important; padding: 1px 2px !important; }
  .cell:focus { outline: 1px solid var(--accent); background: #fff !important; }
  .cell.num { text-align: right; }
  .ctl { width: 330px; flex: none; display: flex; flex-direction: column; gap: 4px; min-height: 0; }
  .inner { padding: 2px 8px 5px; }
  .grid2 { display: grid; grid-template-columns: auto 1fr; gap: 2px 8px; align-items: center; }
  .grid2 select { padding: 1px 4px; }
  .grid2 select { min-width: 0; }
  .sample { color: var(--dim); font-size: 11px; }
  .chans { flex: 1 1 66px; min-height: 66px; }
  td.color { cursor: pointer; }
  .hidden { position: absolute; width: 0; height: 0; opacity: 0; pointer-events: none; }
  .run { background: #2a7a3a; color: white; font-weight: bold; border-color: #1f5c2b; }
  .run:hover:not(:disabled) { background: #33914a; }
  .plots { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; }
  .ptabs { display: flex; gap: 2px; border-bottom: 1px solid var(--border); }
  .ptabs button { background: var(--panel2); color: var(--dim); border-bottom: 0; border-radius: 4px 4px 0 0; padding: 3px 10px; }
  .ptabs button.active { background: var(--panel); color: var(--fg); border-color: var(--accent); }
  .pbody { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 4px; padding-top: 4px; }
  .pbody[hidden] { display: none; }
  .pl { flex: 1; min-height: 120px; position: relative; }
  .pl > :global(.plot) { position: absolute; inset: 0; height: auto; }
  .curs { align-items: flex-start; }
  .curtext { margin: 0; font-family: Consolas, monospace; font-size: 11px; white-space: pre-wrap; flex: 1; min-height: 2.6em;
             max-height: 7.5em; overflow: auto; user-select: text; }
</style>
