<script>
  // Board editor (a window of the menu Options, panels/BoardWindow.svelte): motorBench(R) custom board files (YAML) for any
  // dsPIC33A device (ported from board_tab.py of the removed PyQt GUI)
  import Tabs from '../lib/Tabs.svelte';
  import BoardCombo from './BoardCombo.svelte';
  import BoardFlag from './BoardFlag.svelte';
  import BoardFree from './BoardFree.svelte';
  import BoardLine from './BoardLine.svelte';
  import BoardSection from './BoardSection.svelte';
  import {
    be, clearImpossible, customAdd, customRemove, get, GPIO_FLAGS, gpioAdd, gpioRemove, isSet, loadBoard, newBoard,
    POLARITIES, saveBoard, setAdc, setDevice, setOpamp, setPims, setValue, useInHardware, view,
  } from './board.svelte.js';

  const v = $derived(view.value);
  const C = 'characteristics';
  const P = 'peripherals';

  const pages = [
    { id: 'board', label: 'Board' }, { id: 'power', label: 'Power stage' }, { id: 'adc', label: 'ADC' },
    { id: 'pwm', label: 'PWM / protection' }, { id: 'if', label: 'Interfaces' }, { id: 'gpio', label: 'GPIO / custom ADC' },
  ];
  const sideTabs = [{ id: 'checks', label: 'Checks' }, { id: 'yaml', label: 'YAML' }, { id: 'usage', label: 'Pin usage' }];

  const adcRows = [
    ['Phase current A', `${P}.adc.current.a`, true], ['Phase current B', `${P}.adc.current.b`, true],
    ['Phase current C', `${P}.adc.current.c`, true], ['DC-link current', `${P}.adc.current.dcLink`, true],
    ['DC-link voltage', `${P}.adc.voltage.dcLink`, false], ['Phase voltage A', `${P}.adc.voltage.a`, false],
    ['Phase voltage B', `${P}.adc.voltage.b`, false], ['Phase voltage C', `${P}.adc.voltage.c`, false],
    ['Potentiometer', `${P}.adc.other.potentiometer`, true],
    ['Bridge temperature', `${P}.adc.other.bridgeTemperature`, false],
    ['Absolute reference', `${P}.adc.voltage.absoluteReference`, false],
  ];
  const adcExtras = {
    Potentiometer: [['min', 'minimum'], ['max', 'maximum']],
    'Bridge temperature': [['offset', 'offset'], ['gain', 'gain']],
    'Absolute reference': [['nominal V', 'nominal']],
  };
  const pwmRanges = [['frequency', 'PWM frequency', 'Hz'], ['deadTime', 'Dead time', 's']];
  const cap = (s) => s[0].toUpperCase() + s.slice(1);
  const enumItems = (vals) => vals.map((x) => [x, x]);

  const pims = $derived((get('identification.supportedPims', []) ?? []).map(String).join(', '));
  let pimsText = $state('');
  $effect.pre(() => { pimsText = pims; });

  const custom = $derived(get(`${P}.adc.custom`, []) ?? []);
  const nErr = $derived(v?.errors.length ?? 0);
  const nWarn = $derived(v?.warnings.length ?? 0);
  const fileName = $derived(v ? (v.path || '(not saved yet)') : '');
</script>

{#if be.unavailable}
  <div class="unavail">{be.unavailable}</div>
{:else if v}
<div class="page">
  <div class="bar">
    <button onclick={() => newBoard()}
            title="New board for the selected device: the required entries, the scaling still to be filled in">New</button>
    <button onclick={() => loadBoard()} title="Load a motorBench custom board file (*.yaml) of a dsPIC33A board">Load...</button>
    <button onclick={() => saveBoard()}>Save</button>
    <button onclick={() => saveBoard({ saveAs: true })}>Save as...</button>
    <button onclick={useInHardware} disabled={!(v.path && !v.modified)}
            title="Adds the saved file to the board list of the Hardware tab. The firmware of this repository can only be built for the MCLV-48V-300W DIM pin mappings; the Hardware tab says so for other boards.">
      Use in Hardware tab</button>
    <span class="gap"></span>
    <span>Device</span>
    <BoardCombo path="{C}.device" items={v.devices.map((d) => [d, d])} noneText={null} commit={setDevice} wide />
    <span class="file" title={fileName}>{(v.modified ? '* ' : '') + fileName}</span>
  </div>
  <div class="summary">{v.summary}</div>

  <div class="body">
    <div class="main">
      <Tabs items={pages} bind:active={be.page} small />
      <div class="pagebody">
        <!-- ======================================================== Board -->
        <div class="cols" hidden={be.page !== 'board'}>
          <div class="col">
            <fieldset class="group"><legend>Identification</legend>
              <div class="rows">
                <span>ID</span><BoardLine path="identification.id" tip="identifier of the board (printable ASCII)" width={260} />
                <span>Board name</span><BoardLine path="identification.displayName" width={260} />
                <span>Description</span><BoardLine path="identification.description" width={260} />
                <span>Supported PIMs</span>
                <input type="text" style="width: 260px" data-path="identification.supportedPims" bind:value={pimsText}
                       title="supported plug-in modules, separated by commas (optional)"
                       onchange={() => pimsText !== pims && setPims(pimsText)}
                       onkeydown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />
              </div>
            </fieldset>
            <fieldset class="group"><legend>Oscillator and debugger</legend>
              <div class="rows">
                <span>Clock source</span><BoardFree path="{P}.oscillator.clockSource" items={v.clock_sources} />
                <span>Debugger channel</span><BoardCombo path="{P}.debugger.channel" noneText={null} />
              </div>
            </fieldset>
            <div class="note">A clock source containing "external" occupies OSCI / CLKI, "crystal" also OSCO.</div>
          </div>
        </div>

        <!-- ======================================================== Power stage -->
        <div class="cols" hidden={be.page !== 'power'}>
          <div class="col">
            <fieldset class="group"><legend>DC-link voltage</legend>
              <div class="rows">
                <span>Full scale [V]</span><BoardLine path="{C}.voltage.dcLink.fullscale" number tip="DC-link voltage at ADC full scale" />
                <span>Minimum [V]</span><BoardLine path="{C}.voltage.dcLink.minimum" number />
                <span>Maximum [V]</span><BoardLine path="{C}.voltage.dcLink.maximum" number />
                <span>Default [V]</span><BoardLine path="{C}.voltage.dcLink.default" number />
                <span>Time constant [s]</span><BoardLine path="{C}.voltage.dcLink.timeConstant" number tip="of the measurement filter, e.g. 4.7e-6" />
              </div>
            </fieldset>
            <BoardSection path="{C}.voltage.phase" title="Phase voltage">
              <div class="rows">
                <span>Full scale [V]</span><BoardLine path="{C}.voltage.phase.fullscale" number />
                <span>Time constant [s]</span><BoardLine path="{C}.voltage.phase.timeConstant" number />
              </div>
            </BoardSection>
          </div>
          <div class="col">
            <BoardSection path="{C}.current.phase" title="Phase current">
              <div class="rows">
                <span>Full scale [A]</span><BoardLine path="{C}.current.phase.fullscale" number tip="phase current at +- ADC full scale (peak)" />
                <span>Max. continuous [A]</span><BoardLine path="{C}.current.phase.maximum.continuous" number />
                <span>Max. peak [A]</span><BoardLine path="{C}.current.phase.maximum.peak" number tip="optional" />
                <span>Time constant [s]</span><BoardLine path="{C}.current.phase.timeConstant" number />
              </div>
            </BoardSection>
            <BoardSection path="{C}.current.dcLink" title="DC-link current">
              <div class="rows">
                <span>Full scale [A]</span><BoardLine path="{C}.current.dcLink.fullscale" number />
                <span>Time constant [s]</span><BoardLine path="{C}.current.dcLink.timeConstant" number />
              </div>
            </BoardSection>
            <BoardSection path="{C}.current.phase.gainCorrectionFactors" title="Current gain correction">
              <div class="rows">
                {#each ['Kaa', 'Kab', 'Kba', 'Kbb', 'Kcc'] as k (k)}
                  <span>{k}</span><BoardLine path="{C}.current.phase.gainCorrectionFactors.{k}" number />
                {/each}
              </div>
            </BoardSection>
          </div>
          <div class="col">
            {#each pwmRanges as [key, title, unit] (key)}
              <fieldset class="group"><legend>{title} [{unit}]</legend>
                <div class="rows">
                  {#each ['minimum', 'maximum', 'default'] as k (k)}
                    <span>{cap(k)}</span><BoardLine path="{C}.pwm.{key}.{k}" number />
                  {/each}
                </div>
              </fieldset>
            {/each}
            <fieldset class="group"><legend>Duty cycle (0 ... 1)</legend>
              <div class="rows">
                {#each ['minimum', 'maximum'] as k (k)}
                  <span>{cap(k)}</span><BoardLine path="{C}.pwm.dutyCycle.{k}" number />
                {/each}
              </div>
            </fieldset>
          </div>
        </div>

        <!-- ======================================================== ADC -->
        <div class="cols vert" hidden={be.page !== 'adc'}>
          <fieldset class="group"><legend>ADC channels (only inputs of this package that are still free are offered)</legend>
            <div class="adc">
              <b>Signal</b><b>ADC channel</b><b>Signed</b><b>Inverted</b><b></b>
              {#each adcRows as [label, base, hasInv] (base)}
                <span>{label}</span>
                <BoardCombo path="{base}.channel" commit={(val) => setAdc(base, val)} wide />
                <BoardFlag path="{base}.signed" parent={base} />
                {#if hasInv}<BoardFlag path="{base}.inverted" parent={base} />{:else}<span></span>{/if}
                <span class="extras">
                  {#each adcExtras[label] ?? [] as [name, key] (key)}
                    <span>{name}</span><BoardLine path="{base}.{key}" number width={80} disabled={!isSet(base)} />
                  {/each}
                </span>
              {/each}
            </div>
          </fieldset>
          <fieldset class="group"><legend>Sampling time [s]</legend>
            <div class="inline">
              {#each ['minimum', 'maximum', 'default'] as k (k)}
                <span>{cap(k)}</span><BoardLine path="{P}.adc.samplingTime.{k}" number width={110} />
              {/each}
            </div>
          </fieldset>
        </div>

        <!-- ======================================================== PWM / protection -->
        <div class="cols" hidden={be.page !== 'pwm'}>
          <div class="col">
            <fieldset class="group"><legend>PWM generator of each motor phase</legend>
              <div class="rows">
                {#each ['a', 'b', 'c'] as k (k)}
                  <span>Phase {k.toUpperCase()}</span><BoardCombo path="{P}.pwm.generators.{k}" noneText="- select -" wide />
                {/each}
              </div>
            </fieldset>
            <fieldset class="group" data-field="pwm-pins"
                      title="Optional (MC tuner extension, not in the motorBench schema): put a PWM output on a remappable pin (PPS output). Empty = the fixed pin of the generator. A generator without fixed pins needs both outputs here.">
              <legend>PWM output pins (remappable, PPS)</legend>
              <div class="pwmpins">
                <span></span><span class="dim">Upper (PWMxH)</span><span class="dim">Lower (PWMxL)</span>
                {#each ['a', 'b', 'c'] as k (k)}
                  <span>Phase {k.toUpperCase()}</span>
                  {#each ['upper', 'lower'] as s (s)}
                    <BoardCombo path="{P}.pwm.pins.{k}.{s}"
                                noneText={v.pwm_fixed?.[k]?.[s] ? `fixed pin ${v.pwm_fixed[k][s]}` : '- select -'} />
                  {/each}
                {/each}
              </div>
            </fieldset>
            <fieldset class="group"><legend>Gate signal polarity</legend>
              <div class="rows">
                {#each ['upper', 'lower'] as k (k)}
                  <span>{cap(k)}</span><BoardCombo path="{P}.pwm.polarity.{k}" items={enumItems(POLARITIES)} noneText={null} />
                {/each}
              </div>
            </fieldset>
            <fieldset class="group" title="CMPn: comparator of the chip; PCIn: PWM fault input on a remappable pin. Text after it is allowed.">
              <legend>PWM fault</legend>
              <div class="rows">
                <span>Polarity</span><BoardCombo path="{P}.pwm.fault.polarity" items={enumItems(POLARITIES)} noneText={null} />
                <span>Source</span><BoardFree path="{P}.pwm.fault.source" items={v.fault_sources} />
              </div>
            </fieldset>
          </div>
          <div class="col">
            <BoardSection path="{P}.comparator" title="Comparator (overcurrent)">
              <div class="rows">
                <span>Input</span><BoardCombo path="{P}.comparator.source" noneText={null} />
                <span>Output inverted</span><BoardFlag path="{P}.comparator.inverted" />
                <span>Threshold (of AVDD)</span><BoardLine path="{P}.comparator.threshold" number tip="0 ... 1" />
              </div>
            </BoardSection>
            <fieldset class="group"><legend>Op-amps enabled</legend>
              <div class="opamps">
                {#each v.opamps as o (o.n)}
                  <label class="check" class:bad={o.bad} title={o.why}>
                    <input type="checkbox" data-path="{P}.opamp.{o.n}" checked={o.checked} disabled={!o.enabled}
                           onchange={(e) => setOpamp(o.n, e.currentTarget.checked)} /> {o.text}</label>
                {/each}
              </div>
            </fieldset>
          </div>
        </div>

        <!-- ======================================================== Interfaces -->
        <div class="cols" hidden={be.page !== 'if'}>
          <div class="col">
            <BoardSection path="{P}.uart" title="UART (X2Cscope, boot loader)">
              <div class="rows">
                <span>Instance</span><BoardCombo path="{P}.uart.instance" noneText="- not given -" />
                <span>RX pin</span><BoardCombo path="{P}.uart.pins.RX" />
                <span>TX pin</span><BoardCombo path="{P}.uart.pins.TX" />
              </div>
            </BoardSection>
            <BoardSection path="{P}.qei" title="Quadrature encoder (QEI)">
              <div class="rows">
                <span>Instance</span><BoardCombo path="{P}.qei.instance" noneText="- not given -" />
                <span>A pin</span><BoardCombo path="{P}.qei.pins.A" />
                <span>B pin</span><BoardCombo path="{P}.qei.pins.B" />
                <span>Index pin</span><BoardCombo path="{P}.qei.pins.Z" />
              </div>
            </BoardSection>
          </div>
          <div class="col">
            <BoardSection path="{C}.gateDriver" title="Smart gate driver">
              <div class="rows">
                <span>Device</span><BoardLine path="{C}.gateDriver.device" />
                <span>RX pin</span><BoardCombo path="{C}.gateDriver.pins.RX" />
                <span>TX pin</span><BoardCombo path="{C}.gateDriver.pins.TX" />
                <span>Fault pin</span><BoardCombo path="{C}.gateDriver.pins.fault" />
                <span>Output enable pin</span><BoardCombo path="{C}.gateDriver.pins.outputEnable" />
                <span>Dead time [ns]</span><BoardLine path="{C}.gateDriver.configuration.deadTime" number integer tip="optional" />
                <span>Blanking time [ns]</span><BoardLine path="{C}.gateDriver.configuration.blankingTime" number integer tip="optional" />
                <span>Overcurrent thr. [V]</span><BoardLine path="{C}.gateDriver.configuration.overcurrentThreshold" number tip="optional" />
                <span>Short circuit detect</span><BoardFlag path="{C}.gateDriver.configuration.shortCircuitDetect" />
                <span>Under-voltage lockout</span><BoardFlag path="{C}.gateDriver.configuration.underVoltageLockout" />
              </div>
            </BoardSection>
          </div>
        </div>

        <!-- ======================================================== GPIO / custom ADC -->
        <div class="cols vert" hidden={be.page !== 'gpio'}>
          <b>GPIO pins</b>
          <div class="table">
            <table>
              <thead><tr><th>Name</th><th>Pin</th><th>Direction</th><th>Polarity</th><th>Open<br />drain</th>
                <th>Start<br />high</th><th>Pull<br />up</th><th>Pull<br />down</th></tr></thead>
              <tbody>
                {#each v.gpio as name, i (name)}
                  {@const base = `${P}.gpio.${name}`}
                  <tr class:sel={be.gpioRow === i} onclick={() => (be.gpioRow = i)}>
                    <td>{name}</td>
                    <td><BoardCombo path="{base}.pin" noneText="- select -" cell /></td>
                    <td><BoardCombo path="{base}.direction" items={enumItems(['input', 'output'])} noneText={null} cell /></td>
                    <td><BoardCombo path="{base}.polarity" items={enumItems(POLARITIES)} noneText={null} cell /></td>
                    {#each GPIO_FLAGS as k (k)}
                      <td class="c"><input type="checkbox" data-path="{base}.{k}" checked={!!get(`${base}.${k}`, false)}
                                           onchange={(e) => setValue(`${base}.${k}`, e.currentTarget.checked ? true : null)} /></td>
                    {/each}
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          <div class="inline">
            <span>Name</span>
            <input type="text" list="be-gpio-names" style="width: 190px" bind:value={be.gpioName} data-path="gpio-name"
                   onkeydown={(e) => e.key === 'Enter' && gpioAdd()} />
            <datalist id="be-gpio-names">{#each v.gpio_free as n (n)}<option value={n}></option>{/each}</datalist>
            <button onclick={() => gpioAdd()}>Add GPIO</button>
            <span class="gap"></span>
            <button onclick={gpioRemove} disabled={be.gpioRow < 0}>Remove GPIO</button>
          </div>
          <fieldset class="group"><legend>Custom ADC channels</legend>
            <div class="table">
              <table>
                <thead><tr><th>Name</th><th>ADC channel</th><th>Signed</th></tr></thead>
                <tbody>
                  {#each custom as entry, i (i)}
                    {@const base = `${P}.adc.custom.${i}`}
                    {@const old = String(entry?.name ?? '')}
                    <tr class:sel={be.customRow === i} onclick={() => (be.customRow = i)}>
                      <td><input type="text" value={old} data-path="{base}.name"
                                 onchange={(e) => e.currentTarget.value.trim() !== old && setValue(`${base}.name`, e.currentTarget.value.trim())} /></td>
                      <td><BoardCombo path="{base}.channel" noneText="- select -" cell /></td>
                      <td class="c"><input type="checkbox" data-path="{base}.signed" checked={!!entry?.signed}
                                           onchange={(e) => setValue(`${base}.signed`, e.currentTarget.checked)} /></td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
            <div class="inline">
              <button onclick={customAdd}>Add channel</button>
              <button onclick={customRemove} disabled={be.customRow < 0}>Remove channel</button>
            </div>
          </fieldset>
        </div>
      </div>
    </div>

    <!-- ========================================================== side: checks / YAML / pin usage -->
    <div class="side">
      <div class="status">
        {#if nErr}<b class="bad">{nErr} error(s)</b>, {nWarn} warning(s)
        {:else}<b class="good">configuration possible on this device</b>, {nWarn} warning(s){/if}
      </div>
      <Tabs items={sideTabs} bind:active={be.side} small />
      <div class="sidebody">
        <div class="checks" hidden={be.side !== 'checks'}>
          {#each v.errors as e, i (i)}<div class="bad" title={e}>error: {e}</div>{/each}
          {#each v.warnings as w, i (i)}<div class="warn" title={w}>warning: {w}</div>{/each}
        </div>
        <pre class="yaml" hidden={be.side !== 'yaml'}>{v.yaml}</pre>
        <div class="table" hidden={be.side !== 'usage'}>
          <table>
            <thead><tr><th>Pin</th><th>Used by</th><th>Device functions</th></tr></thead>
            <tbody>
              {#each v.usage as [pin, by, funcs] (pin)}
                <tr><td title={pin}>{pin}</td><td title={by}>{by}</td><td title={funcs}>{funcs}</td></tr>
              {/each}
            </tbody>
          </table>
        </div>
      </div>
      <button onclick={clearImpossible}
              title="removes every pin, channel and instance the selected device does not have (after a device change)">
        Clear impossible selections</button>
    </div>
  </div>
</div>
{:else}
  <div class="unavail">loading the board editor ...</div>
{/if}

<style>
  .page { display: flex; flex-direction: column; height: 100%; min-height: 0; gap: 4px; }
  .bar { display: flex; gap: 6px; align-items: center; }
  .gap { width: 12px; }
  .file { flex: 1; min-width: 0; color: var(--dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .summary { color: var(--dim); font-size: 11px; }
  .body { flex: 1; min-height: 0; display: flex; gap: 8px; }
  .main { flex: 5; min-width: 0; display: flex; flex-direction: column; }
  .pagebody { flex: 1; min-height: 0; overflow: auto; border: 1px solid var(--border); border-top: 0; padding: 6px; }
  .cols { display: flex; gap: 8px; align-items: flex-start; }
  .cols.vert { flex-direction: column; align-items: stretch; }
  .cols[hidden], [hidden] { display: none !important; }
  .col { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .rows { display: grid; grid-template-columns: auto 1fr; gap: 4px 10px; align-items: center; justify-items: start; }
  .adc { display: grid; grid-template-columns: auto auto auto auto 1fr; gap: 3px 12px; align-items: center; justify-items: start; }
  .extras { display: inline-flex; gap: 6px; align-items: center; }
  .inline { display: flex; gap: 6px; align-items: center; margin-top: 4px; }
  .note { color: var(--dim); font-size: 11px; }
  .opamps { display: flex; flex-direction: column; gap: 4px; }
  .check { display: inline-flex; align-items: center; gap: 4px; }
  .pwmpins { display: grid; grid-template-columns: auto auto auto; gap: 4px 8px; align-items: center; }
  .pwmpins .dim { color: var(--dim); font-size: 11px; }
  .table { overflow: auto; border: 1px solid var(--border); background: var(--field); min-height: 60px; max-height: 300px; }
  table { border-collapse: collapse; width: 100%; }
  th { position: sticky; top: 0; background: var(--panel2); font-weight: normal; text-align: left; padding: 2px 6px; }
  td { padding: 1px 6px; border-top: 1px solid #eee; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 260px; }
  td.c { text-align: center; }
  tr.sel td { background: #dbe9f9; }
  .side { flex: 3; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
  .sidebody { flex: 1; min-height: 0; display: flex; flex-direction: column; border: 1px solid var(--border); border-top: 0; }
  .sidebody > * { flex: 1; min-height: 0; overflow: auto; }
  .sidebody .table { border: 0; max-height: none; }
  .checks { padding: 4px; user-select: text; }
  .checks div { margin-bottom: 3px; }
  .yaml { margin: 0; padding: 4px; font-family: Consolas, monospace; font-size: 11px; user-select: text; background: var(--field); }
  .good { color: #2f8a2f; }
  .warn { color: #b06a00; }
  .bad { color: #c03030; }
  .unavail { padding: 30px; }
</style>
