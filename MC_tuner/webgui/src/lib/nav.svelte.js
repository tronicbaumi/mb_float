// which tab is shown (App.svelte); tabs, demos and the self-test switch with showTab('rotor', 'hall') etc.
export const nav = $state({ main: 'turnkey', tune: 'current', rotor: 'select', top: 'motor', board: false });

const SUB = { tune: 'tune', rotor: 'rotor' };

/** showTab(main [, sub]): main = turnkey tune rotor export x2c boot; sub = the sub tab of tune / rotor; or
 *  showTab('top', 'motor' | 'hw') for the small tabs next to the connection; showTab('board'): the Board editor window
 *  (menu Options) - any other target closes that window */
export function showTab(main, sub) {
  nav.board = main === 'board';
  if (main === 'board') return;
  if (main === 'top') { nav.top = sub; return; }
  nav.main = main;
  if (sub && SUB[main]) nav[SUB[main]] = sub;
}
