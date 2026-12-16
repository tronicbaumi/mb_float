// self-test of the Hall sensors tab (src/selftest.js; npm run selftest -- --only hall)
// The simulator has no Hall sensors (like the PyQt GUI: "the Hall sensors need the real board"), so the test checks the
// enabling rules, the refusal of the engine, the button wiring, the result / sector table display (with a result of the
// shape hall.run returns), the settings key "hall" and the export context.
import { call } from '../lib/engine.js';
import { app, collectSettings, connect, exportCtx } from '../lib/state.svelte.js';
import { hallCap, hallParams, hallTableOk, hl, loadHall, showHallResult } from './hall.svelte.js';

const SEQ = [5, 4, 6, 2, 3, 1];
const EDGE_DEG = [-150.0, -92.0, -31.0, 29.0, 88.0, 151.0];
const rad = (d) => (d * Math.PI) / 180;

/** a result as hall.run returns it (srv_sensors.hall_result_json); withCap: the FOC test capture */
export function fakeHallResult(withCap = true) {
  const span = EDGE_DEG.map((e, k) => ((((EDGE_DEG[(k + 1) % 6] - e) % 360) + 360) % 360));
  let cap = null;
  if (withCap) {
    const n = 300, dt = 2000 / n, t = [], th = [], rpm = [], iq = [], id = [];
    let a = 0;
    for (let k = 0; k < n; k++) {
      const ms = k * dt, on = ms > 500 ? 1 : 0;
      const w = on * 620 * (1 - Math.exp(-(ms - 500) / 220));
      const ripple = 6 * Math.sin(k * 1.7) + 3 * Math.sin(k * 0.61);
      a += (w * 4 * 360 / 60) * dt * 1e-3;
      t.push(ms); th.push(a); rpm.push(w + on * ripple);
      iq.push(on * (1.0 - 0.6 * Math.exp(-(ms - 500) / 15)) + 0.03 * Math.sin(k * 2.3));
      id.push(0.04 * Math.sin(k * 1.1) + 0.02 * Math.sin(k * 3.7));
    }
    cap = { t_ms: t, theta_deg: th, rpm, iq, id };
  }
  return {
    seq: SEQ, edge_deg: EDGE_DEG, span_deg: span, state: 4, error: 0, error_text: 'none', calibrated: true,
    rpm_end: withCap ? 618.0 : null, iq_end: withCap ? 0.99 : null, id_rms: withCap ? 0.05 : null,
    speed_ripple_pct: withCap ? 1.2 : null, notes: [], table: [SEQ, EDGE_DEG.map(rad)], cap,
  };
}

export default async function selftest(t) {
  const { check, click, button, until } = t;
  const root = await t.scope('rotor', 'hall');
  const text = () => root.textContent;
  check(button('Calibrate the Hall sectors')?.disabled && button('Run FOC test with Hall sensors')?.disabled
        && button('STOP')?.disabled, 'buttons disabled before connect');
  check(hl.live === 'not connected', 'live monitor: not connected');

  // settings key "hall" (as written by the PyQt GUI)
  check(!hallTableOk([1, 1, 2, 3, 4, 5], EDGE_DEG.map(rad)) && !hallTableOk(SEQ, [0, 0.1, 0.2, 0.3, 0.4, 0.5])
        && hallTableOk(SEQ, EDGE_DEG.map(rad)), 'sector table check (fw_export.hall_table_ok)');
  loadHall({ hall: { table: [[1, 1, 2, 3, 4, 5], EDGE_DEG.map(rad)] } });
  check(hl.table === null, 'invalid sector table of the settings file ignored');
  loadHall({ hall: { table: [SEQ, EDGE_DEG.map(rad)], pins: [4, 5, 6], invert: 2, offset_deg: 5.0, interp: false } });
  await t.sleep(50);
  check(hl.table && hl.table[0].join() === SEQ.join() && hl.pa === 4 && hl.pc === 6 && hl.inv === 2 && hl.off === 5
        && !hl.interp, 'settings loaded (table, pins, invert, offset, interp)');
  check(text().includes('sector table of an earlier calibration') && root.querySelectorAll('.table tbody tr').length === 6
        && text().includes('-150.0 deg'), 'sector table of the settings shown');
  const s = collectSettings().hall;
  check(s && Object.keys(s).sort().join() === 'interp,invert,offset_deg,pins,table' && s.pins.join() === '4,5,6'
        && s.table[0].join() === SEQ.join() && s.invert === 2, `settings key hall: ${JSON.stringify(s?.pins)}`);
  const x = exportCtx().hall;
  check(x && x.table && x.pins.length === 3, 'export context: hall');
  check(hallParams().calibrate === true, 'reuse off: calibrate');
  hl.reuse = true;
  check(hallParams().calibrate === false && hallParams().table[0].join() === SEQ.join(), 'reuse on: the stored table is sent');
  hl.reuse = false;

  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  check(app.firmware && app.firmware.hall === false, 'simulator: no Hall mode in the firmware');
  await t.sleep(100);
  check(text().includes('The firmware on the chip has no Hall mode'), 'status: no Hall mode');
  check(button('Calibrate the Hall sectors').disabled && button('Clear fault').disabled && !button('STOP').disabled,
        'test buttons off, STOP on');
  let err = '';
  try { await call('hall.run', { full: false, hp: hallParams() }); } catch (e) { err = e.message; }
  check(err.includes('no Hall mode'), `engine refuses hall.run: ${err}`);
  check((await call('hall.pins')) === null, 'hall.pins: nothing without the Hall mode');

  // the button wiring: pretend the firmware had the Hall mode -> the simulator is refused (do_hall of the Qt GUI)
  app.firmware.hall = true;
  await t.sleep(50);
  const from = app.log.length;
  await click('Calibrate the Hall sectors');
  check(await until(() => t.logged('the Hall sensors need the real board', from), 3000), 'simulator refused by the button');
  app.firmware.hall = false;

  // a result as the engine returns it: table, metrics, plots
  showHallResult(fakeHallResult(true));
  await t.sleep(100);
  check(hallCap.value?.rpm?.length === 300, 'capture shown');
  check(text().includes('Hall sequence (rising angle)') && text().includes('101 100 110 010 011 001')
        && text().includes('Speed ripple'), 'metrics shown');
  check(hl.status === 'done' && !text().includes('sector table of an earlier'), 'status done, table of the calibration');
  check(collectSettings().hall.table[1].length === 6, 'calibration -> settings key hall.table');

  await click('STOP');
  check(await until(() => app.log.some((l) => l.text === 'safe state applied'), 10000), 'STOP -> safe state');
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
}

export async function demo(t) {
  await t.scope('rotor', 'hall');
  // the simulator has no Hall sensors: the screenshot shows the tab as with a board that has them
  if (await connect()) app.firmware.hall = true;
  showHallResult(fakeHallResult(true));
}
