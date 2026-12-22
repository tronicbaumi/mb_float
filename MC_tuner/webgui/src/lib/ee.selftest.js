// self-test of the menu Options > EE (npm run selftest -- --only ee)
// A wrong password is refused (no window); MCHP1234 opens the window with the two songs of music_songs.json; the checkbox
// puts the music rows into the export table and the music into the export context; unticked, both are gone.
import { call } from './engine.js';
import { exportCtx } from './state.svelte.js';
import { closeEe, ee, openEe, setEe } from './ee.svelte.js';

export default async function selftest(t) {
  const { check, click, sleep, until } = t;
  const was = { en: ee.en, amp: ee.amp, song: ee.song, gap: ee.gap };
  ee.song = 1;
  ee.gap = 3;
  ee.unlocked = false;
  closeEe();
  setEe(false);

  const password = async (text) => {
    await click('Options');
    await sleep(100);
    document.querySelector('[data-field="ee"]')?.click();
    const input = await until(() => document.querySelector('[data-field="password"]'), 2000)
      && document.querySelector('[data-field="password"]');
    if (!check(input && input.type === 'password', 'EE asks for the password (hidden input)')) return false;
    input.value = text;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(50);
    await click('OK');
    return true;
  };

  if (await password('mchp1234')) {
    const msg = await until(() => [...document.querySelectorAll('.box .text')].some((e) => e.textContent.includes('Wrong password')), 3000);
    check(msg && !ee.open && !ee.unlocked, 'wrong password: refused, no window');
    await click('OK');
    await sleep(100);
  }
  if (await password('MCHP1234')) {
    check(await until(() => ee.open, 3000) && ee.unlocked, 'MCHP1234: the EE window opens');
    await sleep(200);
    const rows = [...document.querySelectorAll('[data-tab="ee"] tbody tr')].map((r) => r.textContent);
    check(rows.length === 3 && rows[0].includes('Jingle Bells') && rows[1].includes('We Wish You a Merry Christmas')
          && rows[2].includes('Autumn Rain'),
          `songs: ${rows.map((r) => r.slice(0, 40)).join(' | ')}`);
    check(ee.file.endsWith('music_songs.json') && !ee.error, `songs file ${ee.file} ${ee.error}`);

    const box = document.querySelector('[data-field="ee-en"]');
    check(box && !box.checked, 'checkbox: off');
    box.click();
    check(await until(() => ee.en, 1000), 'ticked: music on');
    const ctx = exportCtx();
    check(ctx.ee?.en === true && ctx.ee.amp > 0, `export context: ${JSON.stringify(ctx.ee)}`);
    const tab = await call('export.rows', { ctx });
    check(tab.rows.some((r) => r.name.startsWith('EE: music through the motor') && r.value === 'on'), 'export table: music rows');
    const row = (name) => call('export.rows', { ctx: exportCtx() }).then((x) => x.rows.find((r) => r.name === name)?.value);
    check((await row('EE: song (played over and over)'))?.startsWith('1: Jingle Bells'), 'export table: song 1');
    check((await row('EE: silence between the repetitions')) === '3', 'export table: 3 s pause');
    const sel = document.querySelector('[data-field="ee-song"]');
    sel.value = '2';
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    check(await until(() => ee.song === 2, 1000) && exportCtx().ee.song === 2, 'song 2 selected: in the export context');
    check((await row('EE: song (played over and over)'))?.startsWith('2: We Wish You'), 'export table: song 2');
    check(!document.querySelector('[data-field="ee-autoplay"]') && !document.querySelector('[data-field="ee-running"]'),
          'no power-up song, no running option (always: motor start / button 2)');
    ee.song = 1;
    box.click();
    check(await until(() => !ee.en, 1000), 'unticked: music off');
    const tab2 = await call('export.rows', { ctx: exportCtx() });
    check(!tab2.rows.some((r) => r.name.startsWith('EE:')), 'export table: no music rows');
    await click('Close');
    await sleep(100);
    check(!ee.open, 'Close: window closed');
  }
  Object.assign(ee, was);
}

/** screenshot: the EE window (npm start -- --sim --screenshot x.png --demo ee) */
export async function demo(t) {
  ee.unlocked = true;
  await openEe();
  await t.sleep(300);
}
