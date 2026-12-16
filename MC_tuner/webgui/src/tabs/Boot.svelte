<script>
  // Boot loader tab (PyQt: boot_tab.py, window Settings > Boot loader): firmware update over the X2Cscope UART (MDFU) and
  // the first installation with a programmer
  import { app, conn } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import {
    boot, browseElf, browseImage, buildBootloader, checkImage, programBoth, updateFirmware, useGenerated, useHarness,
  } from './boot.svelte.js';

  // the image is checked while it is typed (boot_tab: textChanged)
  let timer = null;
  $effect(() => {
    boot.image;
    clearTimeout(timer);
    timer = setTimeout(checkImage, 150);
  });

  const running = $derived(!!boot.running);
</script>

<div class="page">
  <div class="col">
    <fieldset class="group">
      <legend>Self-commissioning firmware ELF (read only)</legend>
      <div class="line">
        <input type="text" readonly value={conn.elf} data-field="elf"
               title="ELF of the firmware that is on the chip (read only, only used for the variable addresses)" />
        <button class="dots" onclick={browseElf}>...</button>
      </div>
    </fieldset>

    <fieldset class="group">
      <legend>Application image</legend>
      <input type="text" class="full" bind:value={boot.image} data-field="image"
             title="application .hex (the CRCs are computed here) or the .bin made by the post build step of the project" />
      <div class="buttons3">
        <button onclick={browseImage}>Browse...</button>
        <button onclick={useHarness} title="newest build of the self-commissioning firmware">Harness build</button>
        <button onclick={useGenerated} title="newest build of the project generated on the export tab">Generated project</button>
      </div>
      <div class="info {boot.info.tone}" data-field="info">{boot.info.text}</div>
    </fieldset>

    <fieldset class="group">
      <legend>Update firmware over the UART (boot loader on the board)</legend>
      <div class="grid">
        <span>Boot loader baud</span>
        <NumField bind:value={boot.baud} min={9600} max={3000000} decimals={0} step={1} width={80}
                  title="baud rate of the boot loader (bootloader.X: 460800); the application's X2Cscope uses the baud rate of the connection bar" />
      </div>
      <label class="check"
             title="writes mcf.sys.bootRequest; uncheck when the board already runs the boot loader (LED1 on: no valid application, or the previous update did not finish)">
        <input type="checkbox" bind:checked={boot.request} /> Request the boot loader from the running firmware (X2Cscope)</label>
      <button class="update" onclick={updateFirmware} disabled={running || app.busy}>Update firmware</button>
      <div class="bar"><div class="fill" style:width="{Math.round(boot.progress * 100)}%"></div>
        <span>{Math.round(boot.progress * 100)} %</span></div>
      <div class="info {boot.status.tone}" data-field="status">{boot.status.text}</div>
    </fieldset>
  </div>

  <div class="col">
    <fieldset class="group">
      <legend>First installation / recovery with the programmer (PKoB4, MPLAB X IPE)</legend>
      <div class="hex" data-field="hex">boot loader hex: {boot.hex.path}{#if !boot.hex.built}&nbsp; - <span class="warn">not built yet</span>{/if}</div>
      <button class="wide" onclick={buildBootloader} disabled={running}>Build boot loader (bootloader.X)</button>
      <button class="wide program" onclick={programBoth} disabled={running}
              title="erases the chip and programs the boot loader and the application image above (one hex, configuration words of the boot loader)">
        Program boot loader + application</button>
      <div class="info {boot.prog.tone}" data-field="prog">{boot.prog.text}
        {#each boot.prog.lines as l, i (i)}<br /><span class="plain">{l}</span>{/each}</div>
    </fieldset>

    <fieldset class="group">
      <legend>How it works</legend>
      <div class="how">
        <p><b>Memory map</b> (dsPIC33AK128MC106 and dsPIC33AK512MC510, device of bootloader.X: Hardware tab): boot loader
          0x800000-0x805FFF, application 0x806000-0x81FFFF (header, CRC-32Q, interrupt vector table at 0x806080).</p>
        <p><b>Update</b>: the application is asked over X2Cscope (<code>mcf.sys.bootRequest = 0xB007</code>, only while no
          motor runs) to reset into the boot loader. The MDFU protocol then transfers the image over the same UART (460800
          baud, about 4 s); the boot loader programs it, checks the CRC and starts it. The connection of this program is
          closed for the update - press <i>Connect</i> afterwards.</p>
        <p><b>First installation</b>: the boot loader itself has to be programmed once with the programmer, together with an
          application (one hex, erases the chip). Do not program an application hex of mb_float.X / a generated project with
          the programmer on its own: it would replace the boot loader's reset vector.</p>
        <p><b>A board without valid application</b> stays in the boot loader (LED1 on) and waits for an image: untick the
          request box and press <i>Update firmware</i>.</p>
        <p>Applications and boot loader must be built from this repository version (<code>mdfu/</code>, identical
          configuration words in <code>config_bits.c</code>).</p>
      </div>
    </fieldset>
  </div>
</div>

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; overflow: auto; }
  .col { width: 412px; flex: none; display: flex; flex-direction: column; gap: 6px; }
  .line { display: flex; gap: 4px; }
  .line input { flex: 1; min-width: 0; color: var(--dim); }
  .dots { width: 44px; }
  .full { width: 100%; box-sizing: border-box; }
  .buttons3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 5px; margin-top: 5px; }
  .grid { display: grid; grid-template-columns: auto auto; gap: 5px 8px; align-items: center; justify-content: start;
          margin-bottom: 5px; }
  .check { display: flex; align-items: center; gap: 4px; margin-bottom: 6px; }
  .update { width: 100%; background: #2a7a3a; color: white; font-weight: bold; font-size: 13px; padding: 8px;
            border-color: #1f5f2c; }
  .update:disabled { background: #8fb79a; color: #eef; }
  .program { background: #9a5a2a; color: white; font-weight: bold; padding: 8px; border-color: #7a4520; }
  .program:disabled { background: #c9a78f; color: #eee; }
  .wide { width: 100%; margin-top: 5px; }
  .bar { position: relative; height: 16px; border: 1px solid var(--border); border-radius: 3px; background: var(--field);
         margin-top: 6px; overflow: hidden; }
  .fill { position: absolute; left: 0; top: 0; bottom: 0; background: #6fb37c; }
  .bar span { position: relative; display: block; text-align: center; font-size: 11px; line-height: 16px; }
  .info { margin-top: 5px; min-height: 1.3em; user-select: text; word-break: break-word; }
  .hex { color: var(--dim); word-break: break-all; user-select: text; }
  .plain { color: var(--fg); font-family: Consolas, monospace; font-size: 11px; }
  .how p { margin: 0 0 8px; line-height: 1.35; }
  .how code { background: var(--field); padding: 0 3px; border-radius: 2px; }
  .good { color: #2f8a2f; }
  .warn { color: #b06a00; }
  .bad { color: #c03030; }
</style>
