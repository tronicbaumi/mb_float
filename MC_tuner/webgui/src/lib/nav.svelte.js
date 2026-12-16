// which tab is shown (App.svelte); tabs, demos and the self-test switch with showTab('rotor', 'hall') etc.
export const nav = $state({ main: 'tune', tune: 'current', rotor: 'select', top: 'motor' });

const SUB = { tune: 'tune', rotor: 'rotor' };

/** showTab(main [, sub]): main = turnkey tune rotor export x2c boot board; sub = the sub tab of tune / rotor; or
 *  showTab('top', 'motor' | 'hw') for the small tabs next to the connection */
export function showTab(main, sub) {
  if (main === 'top') { nav.top = sub; return; }
  nav.main = main;
  if (sub && SUB[main]) nav[SUB[main]] = sub;
}
