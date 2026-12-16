// menu Options: GUI options kept in the settings file
//   advanced (default off): the tab "Identification and Tuning" (motor identification, current / speed loop step by step)
//   is enabled; off, the tuning is done with the Turnkey tab.
import { onLoad, onSave } from './state.svelte.js';
import { nav } from './nav.svelte.js';

export const options = $state({ advanced: false });

export function setAdvanced(on) {
  options.advanced = !!on;
  if (!options.advanced && nav.main === 'tune') nav.main = 'turnkey';
}

onLoad((s) => setAdvanced(s.advanced === true));
onSave(() => ({ advanced: options.advanced }));
