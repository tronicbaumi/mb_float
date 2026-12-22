// GUI self-test against the simulator: clicks the real buttons and checks the result
//   npm run selftest                       (= electron . --sim --selftest; exit code 1 when a check fails)
//   npm run selftest -- --only hall,qei    (some tabs; names as in TESTS)
// Each tab has its test in src/tabs/<name>.selftest.js: export default async function (t) {...}; it starts and ends
// disconnected. A module may also export demo(t): the state for its screenshot (npm start -- --sim --screenshot x.png --demo <name>).
import { app } from './lib/state.svelte.js';
import { showTab } from './lib/nav.svelte.js';
import * as currentLoop from './tabs/currentLoop.selftest.js';
import * as turnkey from './tabs/turnkey.selftest.js';
import * as tkharness from './tabs/tkharness.selftest.js';
import * as ident from './tabs/ident.selftest.js';
import * as speed from './tabs/speed.selftest.js';
import * as rotorSelect from './tabs/rotorSelect.selftest.js';
import * as estimator from './tabs/estimator.selftest.js';
import * as hfi from './tabs/hfi.selftest.js';
import * as hall from './tabs/hall.selftest.js';
import * as qei from './tabs/qei.selftest.js';
import * as exportTab from './tabs/export.selftest.js';
import * as x2c from './tabs/x2c.selftest.js';
import * as boot from './tabs/boot.selftest.js';
import * as board from './tabs/board.selftest.js';
import * as hardware from './tabs/hardware.selftest.js';
import * as autoconnect from './lib/autoconnect.selftest.js';
import * as optionsTest from './lib/options.selftest.js';
import * as ee from './lib/ee.selftest.js';
import { setAdvanced } from './lib/options.svelte.js';

export const TESTS = { options: optionsTest, currentLoop, turnkey, tkharness, ident, speed, rotorSelect, estimator, hfi, hall, qei, export: exportTab, x2c, boot,
                       board, hardware, autoconnect, ee };

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function until(cond, ms = 30000) {
  const t0 = Date.now();
  while (!cond()) {
    if (Date.now() - t0 > ms) return false;
    await sleep(50);
  }
  return true;
}

/** the helpers a tab test gets; out: the result lines */
export function helpers(out, prefix = '') {
  let root = document;                                  // scope(): buttons of that tab first
  const visible = (b) => !b.closest('[hidden]');
  const find = (r, text) => [...r.querySelectorAll('button')].filter(visible).find((b) => b.textContent.trim().startsWith(text));
  const t = {
    app, sleep, until,
    check: (cond, text) => { out.push(`${cond ? 'ok  ' : 'FAIL'}  ${prefix}${text}`); return !!cond; },
    logged: (text, from = 0) => app.log.slice(from).some((l) => l.text.startsWith(text)),
    /** a visible button whose text starts with `text`: in the current tab first, then anywhere (connection bar, dialogs) */
    button: (text) => (root !== document && find(root, text)) || find(document, text),
    /** shows the tab and searches its buttons first: scope('rotor', 'hall'), scope('export'), scope('top', 'hw') */
    scope: async (main, sub) => {
      showTab(main, sub);
      await sleep(100);
      const id = main === 'top' || sub ? sub : main;
      root = document.querySelector(`[data-tab="${id}"]`) ?? document;
      return root;
    },
    /** clicks the button; with doneLog: waits until a log line starts with it and no job runs */
    click: async (text, doneLog, ms) => {
      const b = t.button(text);
      if (!b || b.disabled) { t.check(false, `button "${text}" ${b ? 'is disabled' : 'not found'}`); return false; }
      const from = app.log.length;
      b.click();
      return doneLog ? until(() => t.logged(doneLog, from) && !app.busy, ms) : true;
    },
  };
  return t;
}

export async function selftest(only) {
  const out = [];
  const names = only ? String(only).split(',').map((s) => s.trim()).filter(Boolean) : Object.keys(TESTS);
  for (const name of names) {
    setAdvanced(true);                                  // the tests use every tab (options switches it itself)
    const mod = TESTS[name];
    if (!mod) { out.push(`FAIL  unknown test ${name}`); continue; }
    const t = helpers(out, `${name}: `);
    try {
      await mod.default(t);
    } catch (e) {
      t.check(false, `exception: ${e?.stack ?? e}`);
    }
    if (app.connected || app.monitor) {                 // the next test starts disconnected
      await t.click('Disconnect');
      await until(() => !app.connected && !app.monitor, 10000);
    }
  }
  return out;
}

/** screenshot demo of a tab (the test module's demo(t)) */
export async function demo(name) {
  const mod = TESTS[name];
  if (!mod?.demo) throw new Error(`no demo "${name}"`);
  if (name !== 'options') setAdvanced(true);           // the demos may show the tuning tab
  await mod.demo(helpers([]));
}
