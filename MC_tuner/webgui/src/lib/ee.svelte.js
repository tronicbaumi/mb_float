// menu Options > EE (password): music through the motor in the generated project (engine: music.py, srv_export.py
// m_ee_unlock / m_music_songs; firmware: MCF_MUSIC_BUILD). The songs are in MC_tuner/fw_template/music_songs.json.
//   ee.en        the generated project plays the selected song over and over: from the motor start until the stop, or
//                from button 2 until button 2 again (X2Cscope music.play = k); nothing after power-up
//   ee.amp       d current amplitude [A]
//   ee.song      the song (1 ...)
//   ee.gap       silence between the repetitions [s]
// The password is asked once per session (the engine checks it); en / amp / song / gap are kept in the settings file.
import { call, openPath } from './engine.js';
import { exportCtx, log, onExportCtx, onLoad, onSave } from './state.svelte.js';
import { messageBox, promptBox } from './dialog.svelte.js';

export const ee = $state({
  open: false, unlocked: false,
  en: false, amp: 0, song: 1, gap: 3,            // amp 0: not chosen yet (the default of the motor when the window opens)
  songs: [], file: '', error: '', defaultAmp: 1.0, ampMin: 0.05, ampMax: 10,
});

/** the password once per session, then the window */
export async function openEe() {
  if (!ee.unlocked) {
    const pw = await promptBox('EE', 'Password:', '', { password: true });
    if (pw === null) return false;
    let ok = false;
    try { ok = !!(await call('ee.unlock', { password: pw })).ok; } catch (e) { log(`EE: ${e.message}`, 'error'); }
    if (!ok) { await messageBox('EE', 'Wrong password.'); return false; }
    ee.unlocked = true;
  }
  await loadSongs();
  ee.open = true;
  return true;
}

export function closeEe() { ee.open = false; }

export async function loadSongs() {
  try {
    const r = await call('music.songs', { ctx: exportCtx() });
    Object.assign(ee, { songs: r.songs, file: r.file, error: r.error, defaultAmp: r.default_amp, ampMin: r.amp_min, ampMax: r.amp_max });
    if (!(ee.amp > 0)) ee.amp = ee.defaultAmp;
    if (!(ee.song >= 1 && ee.song <= ee.songs.length)) ee.song = 1;
  } catch (e) {
    ee.error = e.message;
  }
}

export async function openSongsFile() {
  if (!ee.file) return;
  const err = await openPath(ee.file);
  if (err) log(`could not open ${ee.file}: ${err}`, 'error');
}

export function setEe(on) {
  ee.en = !!on;
  log(ee.en ? 'EE: music through the motor ON for the generated project (firmware export)'
            : 'EE: music through the motor off');
}

onLoad((s) => {
  const v = s.ee;
  if (!v || typeof v !== 'object') return;
  ee.en = v.en === true;
  if (typeof v.amp === 'number' && v.amp > 0) ee.amp = v.amp;
  if (Number.isInteger(v.song) && v.song >= 1) ee.song = v.song;
  if (typeof v.gap === 'number' && v.gap >= 0 && v.gap <= 60) ee.gap = v.gap;
});
onSave(() => ({ ee: { en: ee.en, amp: ee.amp, song: ee.song, gap: ee.gap } }));
onExportCtx(() => ({ ee: ee.en ? { en: true, amp: ee.amp, song: ee.song, gap: ee.gap } : { en: false } }));
