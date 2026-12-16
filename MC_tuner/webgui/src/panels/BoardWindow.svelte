<script>
  // Board editor (motorBench custom board files): a window of the menu Options.
  // It stays mounted while closed - an edit in progress is still there when it is opened again.
  import Board from '../tabs/Board.svelte';
  import { nav } from '../lib/nav.svelte.js';
  import { dlg } from '../lib/dialog.svelte.js';

  const close = () => { nav.board = false; };
  const onkey = (e) => { if (nav.board && !dlg.open && e.key === 'Escape') close(); };
</script>

<svelte:window onkeydown={onkey} />

<!-- below the message boxes of Dialog.svelte (z-index 100) and the First installation window (90) -->
<div class="backdrop" role="presentation" hidden={!nav.board}>
  <div class="box" role="dialog" aria-label="Board editor" data-tab="board">
    <div class="titlebar">
      <span class="title">Board editor - motorBench custom board files</span>
      <button class="close" onclick={close} title="close (Escape); the edit stays, open it again from the menu Options">Close</button>
    </div>
    <div class="content"><Board /></div>
  </div>
</div>

<style>
  .backdrop { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.3); display: flex; align-items: center;
              justify-content: center; z-index: 80; }
  .backdrop[hidden] { display: none; }
  .box { background: var(--panel); border: 1px solid var(--border); border-radius: 4px; width: calc(100vw - 40px);
         height: calc(100vh - 40px); box-shadow: 0 6px 24px rgba(0, 0, 0, 0.3); display: flex; flex-direction: column;
         padding: 8px 10px; box-sizing: border-box; gap: 6px; }
  .titlebar { display: flex; align-items: center; gap: 8px; }
  .title { font-weight: bold; flex: 1; }
  .close { min-width: 76px; }
  .content { flex: 1; min-height: 0; }
</style>
