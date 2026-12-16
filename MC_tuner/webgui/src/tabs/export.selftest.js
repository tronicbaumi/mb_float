// self-test of the Parameters / firmware export tab (src/selftest.js): table, a value edited by hand + reset, generate a
// project into the temp folder (no build, no programming: in the simulation that is refused with a message), load the
// motor file the project got (motor_m1.xml)
import { tick } from 'svelte';
import { call } from '../lib/engine.js';
import { connect, exportCtx, motor } from '../lib/state.svelte.js';
import { dlg } from '../lib/dialog.svelte.js';
import { generate, loadInfo, loadMotor, refresh, xp } from './export.svelte.js';

const row = (macro) => xp.rows.find((r) => r.macro === macro);

export default async function selftest(t) {
  const { app, check, click, button, until, sleep, logged } = t;
  const saved = { dir: xp.dir, name: xp.name, nmot: xp.nmot };
  await t.scope('export');
  if (!xp.info) await loadInfo();
  check(await until(() => xp.rows.length >= 16, 5000), `table shown when the tab is shown (${xp.rows.length} rows)`);
  check(!button('Generate + build + program').disabled && button('Reset edited values').disabled, 'buttons before connect');

  await click('Connect');
  check(await until(() => app.connected), 'connect (simulator)');
  try {
    xp.dir = `${xp.info.tmp}\\mc_tuner_selftest_export`;
    xp.name = 'selftest_export';
    xp.nmot = 1;
    await click('Refresh values');
    check(await until(() => row('MCF_KP_ID') != null, 5000), 'refresh values');
    check(row('MCF_FAULT_I_PEAK') && !row('MCF_FAULT_I_PEAK').editable, 'overcurrent trip not editable in the table');

    // edit a value as the user does: double-click the value cell, type, Enter
    const cell = document.querySelector('[data-tab="export"] td.value[data-macro="MCF_KP_ID"]');
    cell?.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    await tick();
    const input = document.querySelector('[data-tab="export"] input.cell');
    check(!!input, 'double-click opens the value editor');
    if (input) {
      input.value = '0.3125';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    }
    check(await until(() => row('MCF_KP_ID')?.edited, 5000), `edited value marked (${row('MCF_KP_ID')?.source})`);
    check(row('MCF_KP_ID')?.value === '0.3125' && !button('Reset edited values').disabled, 'edited value shown, reset enabled');
    const mac = await call('export.macros', { ctx: exportCtx() });
    check(Math.abs(mac.MCF_KP_ID - 0.3125) < 1e-12, 'edited value goes into the firmware values');
    check(await click('Reset edited values'), 'reset edited values');
    check(await until(() => !xp.edited && !row('MCF_KP_ID')?.edited, 5000), 'edits reset');

    // generate (no build / programming); an earlier run left the folder: the overwrite question is answered with Yes
    const before = await call('export.project_info', { ctx: exportCtx() });
    const gen = generate();
    if (before.exists) {
      check(await until(() => dlg.open && /already contains files/.test(dlg.text), 5000), 'overwrite question');
      await click('Yes');
    }
    check(await gen, 'generate the project');
    check(xp.status[0]?.text === 'project written:', `status: ${xp.status.map((s) => s.text).join(' | ').slice(0, 120)}`);
    const pi = await call('export.project_info', { ctx: exportCtx() });
    check(pi.is_project && pi.motor_xml && pi.parameters && pi.config_m1, `project files in ${pi.proj}`);

    // the motor file of the project -> results + nameplate
    const from = app.log.length;
    motor.pp = 7;
    check(await loadMotor(`${pi.proj}\\motor_m1.xml`), 'load motor file');
    check(motor.pp === 4 && logged('motorBench motor', from), `nameplate from the motor file (pole pairs ${motor.pp})`);

    // programming is refused in the simulation (message box)
    await click('Generate + build + program');
    check(await until(() => dlg.open && /not available in the simulation/.test(dlg.text), 5000), 'programming refused in the simulation');
    await click('OK');
    await sleep(100);
  } finally {
    Object.assign(xp, saved);
    refresh();
  }
  await click('Disconnect');
  check(await until(() => !app.connected), 'disconnect');
}

export async function demo(t) {
  await t.scope('export');
  if (!(await connect())) return;
  await refresh();
}
