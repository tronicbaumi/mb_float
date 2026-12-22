// self-test of the Encoder (QEI) tab (src/selftest.js; npm run selftest -- --only qei)
// The simulator has no encoder (PyQt GUI: "the encoder needs the real board"): the test checks the enabling rules, the
// refusal of the engine, the button wiring, the result display (a result of the shape qei.run returns), the settings key
// "qei" and the export context.
import { call } from '../lib/engine.js';
import { app, collectSettings, connect, exportCtx } from '../lib/state.svelte.js';
import { cprText, loadQei, qe, qeiCap, qeiParams, showQeiResult } from './qei.svelte.js';

/** a result as qei.run returns it (srv_sensors.qei_result_json); pos: with the position loop */
export function fakeQeiResult(pos = true) {
  const n = 250, dt = 2000 / n, t = [], th = [], rpm = [], iq = [], id = [], pa = [], pc = [];
  let p = 0;
  for (let k = 0; k < n; k++) {
    const ms = k * dt, on = ms > 500, tt = (ms - 500) / 1000;
    const cmd = on ? 90 : 0;
    const target = on ? 90 * (1 - Math.exp(-tt * 14) * (Math.cos(tt * 18) + 0.78 * Math.sin(tt * 18))) : 0;
    const w = (target - p) / (dt * 1e-3) / 6;            // deg/s -> rpm
    p = target;
    t.push(ms); pa.push(p); pc.push(cmd); rpm.push(w + 2 * Math.sin(k * 1.3));
    th.push(p * 4);
    iq.push(on ? 2.5 * Math.exp(-tt * 10) * Math.cos(tt * 18) + 0.03 * Math.sin(k * 2.1) : 0.02 * Math.sin(k * 2.1));
    id.push(0.03 * Math.sin(k * 1.9));
  }
  return {
    zero: 1234, dir: -1, ratio: 0.99, state: 4, error: 0, error_text: 'none', calibrated: true,
    rpm_end: 0.4, iq_end: 0.02, id_rms: 0.03, speed_ripple_pct: null,
    pos_final: pos ? 89.6 : null, pos_overshoot_pct: pos ? 4.1 : null, pos_error_deg: pos ? 0.4 : null, notes: [],
    cap: pos ? { t_ms: t, theta_deg: th, rpm, iq, id, pos_act: pa, pos_cmd: pc } : { t_ms: t, theta_deg: th, rpm, iq, id },
  };
}

export default async function selftest(t) {
  const { check, click, button, until } = t;
  const root = await t.scope('rotor', 'qei');
  const text = () => root.textContent;
  check(button('Calibrate zero and direction')?.disabled && button('Run FOC test with the encoder')?.disabled
        && button('STOP')?.disabled, 'buttons disabled before connect');
  check(cprText() === '4000', `counts per revolution ${cprText()}`);

  // settings key "qei" (as written by the PyQt GUI)
  loadQei({ qei: { cal: [1234, 3], lines: 500 } });
  check(qe.cal === null && qe.lines === 500, 'calibration with an invalid direction ignored');
  loadQei({ qei: { cal: [1234, -1], lines: 500, swap: true, offset_deg: -4.0, win: 200, filt: 0.3, ical: 1.5,
                   pos_en: true, pos_kp: 12, pos_ki: 3, pos_kd: 0.1, pos_vmax: 400 } });
  await t.sleep(50);
  check(qe.cal?.join() === '1234,-1' && qe.swap && qe.off === -4 && qe.win === 200 && qe.filt === 0.3 && qe.ical === 1.5,
        'settings loaded (cal, lines, swap, offset, window, filter, current)');
  check(cprText() === '2000' && text().includes('2000'), 'counts per revolution follow the lines');
  check(text().includes('zero count 1234, direction -'), 'calibration of the settings shown');
  const s = collectSettings().qei;
  check(s && Object.keys(s).sort().join() === 'cal,filt,ical,lines,offset_deg,pos_en,pos_kd,pos_ki,pos_kp,pos_vmax,swap,win' && s.cal.join() === '1234,-1'
        && s.lines === 500, `settings key qei: ${JSON.stringify(s)}`);
  check(exportCtx().qei?.cal?.length === 2, 'export context: qei');
  const xp = exportCtx().qei, tp = qeiParams();
  check(xp.pos_en === true && xp.pos_kp === 12 && xp.pos_ki === 3 && xp.pos_kd === 0.1 && xp.pos_vmax === 400,
        'export context: position loop and its PID gains');
  check(tp.pos_loop && tp.pos_ki === 3 && tp.pos_kd === 0.1, 'test parameters: position PID');
  loadQei({ qei: { pos_en: false } });
  qe.reuse = true;
  const qp = qeiParams();
  check(!qp.calibrate && qp.zero === 1234 && qp.dir === -1, 'reuse on: the stored zero / direction are sent');
  qe.reuse = false;

  // enabling rules of the position loop (_qei_mode_changed)
  qe.posEn = true;
  await t.sleep(50);
  const sel = root.querySelector('select');
  check(sel?.disabled, 'position loop: the command selection is off');
  qe.posEn = false;

  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(app.firmware && app.firmware.qei === false, 'simulator: no encoder mode in the firmware');
  await t.sleep(100);
  check(text().includes('The firmware on the chip has no encoder mode'), 'status: no encoder mode');
  check(button('Calibrate zero and direction').disabled && !button('STOP').disabled, 'test buttons off, STOP on');
  let err = '';
  try { await call('qei.run', { full: false, qp: qeiParams() }); } catch (e) { err = e.message; }
  check(err.includes('no encoder mode'), `engine refuses qei.run: ${err}`);
  check((await call('qei.monitor')) === null, 'qei.monitor: nothing without the encoder mode');

  app.firmware.qei = true;
  await t.sleep(50);
  let from = app.log.length;
  qe.lines = 17000;                                     // beyond the field range (16383 lines = 65532 counts)
  await t.sleep(50);
  await click('Calibrate zero and direction');
  check(await until(() => t.logged('the decoder counts at most 65535', from), 3000), 'too many lines refused');
  qe.lines = 500;
  await t.sleep(50);
  from = app.log.length;
  await click('Run FOC test with the encoder');
  check(await until(() => t.logged('the encoder needs the real board', from), 3000), 'simulator refused by the button');
  app.firmware.qei = false;

  showQeiResult(fakeQeiResult(true));
  await t.sleep(100);
  check(qeiCap.value?.pos_act?.length === 250, 'capture with the position shown');
  check(text().includes('Counts per electrical rev.') && text().includes('Position at the end') && text().includes('Overshoot'),
        'metrics shown');
  check(qe.status === 'done' && text().includes('99 % of expected'), 'status done, calibration text');
  check(collectSettings().qei.cal.join() === '1234,-1', 'calibration -> settings key qei.cal');

  await click('STOP');
  check(await until(() => app.log.some((l) => l.text === 'safe state applied'), 10000), 'STOP -> safe state');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
}

export async function demo(t) {
  await t.scope('rotor', 'qei');
  // the simulator has no encoder: the screenshot shows the tab as with a board that has them
  if (await connect()) app.firmware.qei = true;
  qe.posEn = true;
  showQeiResult(fakeQeiResult(true));
}
