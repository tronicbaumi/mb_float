<script>
  // Boot loader tab (ported from boot_tab.py of the removed PyQt GUI): firmware update over the X2Cscope UART (MDFU);
  // the first installation with a programmer is in the menu Options (panels/Install.svelte)
  import { app, conn } from '../lib/state.svelte.js';
  import NumField from '../lib/NumField.svelte';
  import { backupKeys, boot, browseElf, browseImage, browseKeys, checkBoard, checkImage, createKeys, refreshKeys,
           unlockBoard, updateFirmware, useGenerated, useHarness } from './boot.svelte.js';
  import HelpDialog from '../lib/HelpDialog.svelte';
  import { SECURE_HELP } from './bootHelp.js';

  let help = $state(false);
  $effect(() => { boot.secure; refreshKeys(); });

  // the image is checked while it is typed (boot_tab: textChanged)
  let timer = null;
  $effect(() => {
    boot.image;
    boot.secure;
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
      <legend>Security</legend>
      <div class="line between">
        <label class="check"
               title="signed and encrypted updates, read protected chip, locked X2Cscope. Unticked (default): the plain boot loader as before">
          <input type="checkbox" bind:checked={boot.secure} disabled={running} data-field="secure" /> Encrypted boot loader</label>
        <button class="help" onclick={() => (help = true)} title="help: what it does, set up, update, unlock, recovery">?</button>
      </div>
      {#if boot.secure}
        <div class="line">
          <input type="text" class="full" bind:value={boot.keys} onchange={refreshKeys} data-field="keys"
                 title="key file (signing, unlock and encryption keys), protected by a passphrase. Keep it outside the project and back it up" />
          <button class="dots" onclick={browseKeys} title="choose an existing key file">...</button>
        </div>
        <div class="info {boot.keyInfo.tone}" data-field="keyinfo">{boot.keyInfo.text}</div>
        <div class="buttons2">
          <button onclick={createKeys} disabled={running} title="a new key set; an existing file is never overwritten">Create keys...</button>
          <button onclick={backupKeys} disabled={running} title="copy the key file to a second place">Back up keys...</button>
          <button onclick={checkBoard} disabled={running || app.busy || app.connected}
                  title="ask the board: secured firmware, locked? (disconnected only)">Board state</button>
          <button onclick={unlockBoard} disabled={running || app.busy || app.connected}
                  title="unlock X2Cscope of the board with the key file (until a reset or 60 s without traffic)">Unlock board</button>
        </div>
        <div class="grid">
          <span>Security version</span>
          <NumField bind:value={boot.version} min={0} max={4294967294} decimals={0} step={1} width={90}
                    title="the board refuses images below the highest version it has installed; raise it to block older releases - it cannot be lowered again" />
        </div>
        <div class="info {boot.board.tone}" data-field="board">{boot.board.text}</div>
      {/if}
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
      <legend>How it works</legend>
      <div class="how">
        <p><b>Memory map</b> (dsPIC33AK128MC106 and dsPIC33AK512MC510, device of bootloader.X: Hardware tab): boot loader
          0x800000-0x805FFF, application 0x806000-0x81FFFF (header, CRC-32Q, interrupt vector table at 0x806080).</p>
        <p><b>Update</b>: the application is asked over X2Cscope (<code>mcf.sys.bootRequest = 0xB007</code>, only while no
          motor runs) to reset into the boot loader. The MDFU protocol then transfers the image over the same UART (460800
          baud, about 4 s); the boot loader programs it, checks the CRC and starts it. The connection of this program is
          closed for the update - <i>Auto</i> connects again afterwards (or press <i>Connect</i>).</p>
        <p><b>First installation</b>: the boot loader itself has to be programmed once with the programmer, together with an
          application (one hex, erases the chip): menu <i>Options &gt; First installation</i> (default: boot loader + the
          mb_float firmware with MPLAB X IPE). Do not program an application hex of mb_float.X / a generated project with
          the programmer on its own: it would replace the boot loader's reset vector.</p>
        <p><b>A board without valid application</b> stays in the boot loader (LED1 on) and waits for an image: untick the
          request box and press <i>Update firmware</i>.</p>
        <p><b>Encrypted boot loader</b> (optional, box <i>Security</i>): updates are signed and encrypted, the chip is read
          protected and X2Cscope is locked until unlocked with your key file. It changes the memory map (boot loader up to
          0x809FFF, application from 0x80A000), so switching needs a new first installation. See the <b>?</b> button.</p>
        <p>Applications and boot loader must be built from this repository version (<code>mdfu/</code>, identical
          configuration words in <code>config_bits.c</code>).</p>
      </div>
    </fieldset>
  </div>
</div>

<HelpDialog bind:open={help} title="Encrypted boot loader - help" sections={SECURE_HELP} />

<style>
  .page { display: flex; gap: 8px; height: 100%; min-height: 0; overflow: auto; }
  .col { width: 412px; flex: none; display: flex; flex-direction: column; gap: 6px; }
  .line { display: flex; gap: 4px; }
  .line input { flex: 1; min-width: 0; color: var(--dim); }
  .dots { width: 44px; }
  .between { justify-content: space-between; align-items: flex-start; }
  .help { width: 26px; font-weight: bold; }
  .buttons2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; margin: 5px 0; }
  .full { width: 100%; box-sizing: border-box; }
  .buttons3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 5px; margin-top: 5px; }
  .grid { display: grid; grid-template-columns: auto auto; gap: 5px 8px; align-items: center; justify-content: start;
          margin-bottom: 5px; }
  .check { display: flex; align-items: center; gap: 4px; margin-bottom: 6px; }
  .update { width: 100%; background: #2a7a3a; color: white; font-weight: bold; font-size: 13px; padding: 8px;
            border-color: #1f5f2c; }
  .update:disabled { background: #8fb79a; color: #eef; }
  .bar { position: relative; height: 16px; border: 1px solid var(--border); border-radius: 3px; background: var(--field);
         margin-top: 6px; overflow: hidden; }
  .fill { position: absolute; left: 0; top: 0; bottom: 0; background: #6fb37c; }
  .bar span { position: relative; display: block; text-align: center; font-size: 11px; line-height: 16px; }
  .info { margin-top: 5px; min-height: 1.3em; user-select: text; word-break: break-word; }
  .how p { margin: 0 0 8px; line-height: 1.35; }
  .how code { background: var(--field); padding: 0 3px; border-radius: 2px; }
  .good { color: #2f8a2f; }
  .warn { color: #b06a00; }
  .bad { color: #c03030; }
</style>
