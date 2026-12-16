// self-test of the menu Options > Advanced (src/selftest.js runs it first; npm run selftest -- --only options)
// Off (the default of a new settings file): the tab Identification and Tuning is greyed out and the GUI is not on it;
// the menu checkbox enables it; switching it off again leaves the tab.
import { nav, showTab } from './nav.svelte.js';
import { options, setAdvanced } from './options.svelte.js';

export default async function selftest(t) {
  const { check, click, sleep, until } = t;
  const was = options.advanced;
  setAdvanced(false);
  await sleep(100);
  const tab = () => [...document.querySelectorAll('[role="tab"]')].find((b) => b.textContent.trim() === 'Identification and Tuning');
  check(tab()?.disabled, 'Advanced off: tab Identification and Tuning disabled');
  check(nav.main !== 'tune', `Advanced off: not on the tuning tab (${nav.main})`);
  await click('Options');
  await sleep(100);
  const box = document.querySelector('[data-field="advanced"]');
  check(box && !box.checked, 'Options menu: Advanced checkbox, unticked');
  box.click();
  check(await until(() => options.advanced, 1000) && !tab()?.disabled, 'ticked: the tab is enabled');
  showTab('tune', 'current');
  await sleep(100);
  check(nav.main === 'tune', 'the tab can be opened');
  setAdvanced(false);
  await sleep(100);
  check(nav.main === 'turnkey' && tab()?.disabled, 'unticked while on it: back to Turnkey, tab disabled');
  setAdvanced(was);
}

/** screenshot: the menu Options open, Advanced off (npm start -- --sim --screenshot x.png --demo options) */
export async function demo(t) {
  setAdvanced(false);
  await t.sleep(100);
  document.querySelector('[data-field="options"]')?.click();
  await t.sleep(200);
}
