// COM autoconnect (checkbox "Auto" of the connection panel, settings key autoconnect): while not connected, the port list
// is watched and the board is looked for - the saved port first, then every port of a Microchip tool (PKoB4) - by asking
// for the code CRC of the running firmware over X2Cscope (engine ports.scan: nothing is sent to other serial devices).
// When a firmware answers, the GUI connects as with Connect.
//   * not in the simulation, not while a job, a turnkey run, a boot loader / export operation or a connect runs
//   * Disconnect by hand suspends it until the board is unplugged (its port disappears) or the box is ticked again; a lost
//     connection (board reset, cable) is picked up again by itself
//   * a firmware that does not connect (unknown build) is tried once - again when the port list or the firmware changes
import { call, on } from './engine.js';
import { app, conn, connect, log, onLoad, onSave } from './state.svelte.js';
import { boot } from '../tabs/boot.svelte.js';
import { tk } from '../tabs/turnkey.svelte.js';
import { xp } from '../tabs/export.svelte.js';

export const auto = $state({
  enabled: true,
  suspended: false,              // Disconnect by hand
  text: '',                      // what it is doing (connection panel)
  connecting: false,             // this module's connect() runs (the pyX2Cscope tab then does not take the focus)
});

const POLL_MS = 2000;            // port list
const PROBE_MS = 5000;           // ask the ports again (a board powered up behind a PKoB4 that stays plugged in)
let timer = null;
let running = false;
let sig = '';                    // port list of the last scan
let lastProbe = 0;
let failed = '';
let started = false;             // the settings are loaded (the engine answers; its 'ready' event comes before the window)                 // port + CRC whose connect failed (not tried again until something changes)

const basename = (p) => String(p || '').replace(/^.*[\\/]/, '');

function mayConnect() {
  return auto.enabled && !auto.suspended && started && !app.sim && !app.connected && !app.monitor && !app.connecting
    && !app.busy && !app.engineDown && !boot.running && !tk.active && !xp.running;
}

async function tick() {
  if (running || app.sim || !started || app.engineDown || app.connected || app.monitor) return;
  running = true;
  try {
    const probe = mayConnect() && Date.now() - lastProbe >= PROBE_MS;
    const r = await call('ports.scan', { prefer: conn.port, baud: Math.round(conn.baud), probe });
    const s = r.ports.map((p) => p.device).join(',');
    if (s !== sig) {
      conn.ports = r.ports;
      if (auto.suspended && !r.ports.some((p) => p.device === conn.port)) auto.suspended = false;   // unplugged
      failed = '';
      lastProbe = 0;                                 // a new port: ask at the next tick
      sig = s;
    }
    if (!probe) return;
    lastProbe = Date.now();
    if (!r.found) {
      auto.text = r.busy?.length ? `auto: ${r.busy.join(', ')} is used by another program (a second MC tuner, a terminal ...)`
        : r.ports.some((p) => p.microchip || p.device === conn.port)
        ? 'auto: no firmware answers (board off, or the boot loader waits)' : 'auto: no board (Microchip tool) found';
      return;
    }
    const key = `${r.found}:${r.crc}`;
    if (key === failed || !mayConnect()) return;
    conn.port = r.found;
    auto.text = `auto: ${r.found} answers - connecting ...`;
    log(`autoconnect: ${r.found} answers (${r.elf ? basename(r.elf) : 'firmware of an unknown build'}) - connecting`);
    auto.connecting = true;
    let ok = false;
    try { ok = await connect(); } finally { auto.connecting = false; }
    if (!ok && !app.monitor) {
      failed = key;
      auto.text = `auto: ${r.found} answers, but the connection failed - see the log (Connect to try again)`;
    } else {
      auto.text = '';
    }
  } catch {
    /* the engine is busy / restarting: next tick */
  } finally {
    running = false;
  }
}

/** Disconnect by hand: no automatic reconnect until the board is unplugged or Auto is ticked again */
export function suspendAutoconnect() {
  if (auto.enabled) {
    auto.suspended = true;
    auto.text = 'auto: paused (Disconnect) - tick Auto again or replug the board';
  }
}

/** the checkbox */
export function setAutoconnect(on) {
  auto.enabled = !!on;
  auto.suspended = false;
  failed = '';
  lastProbe = 0;
  auto.text = '';
}

on('connected', (c) => {
  if (c) { auto.suspended = false; auto.text = ''; failed = ''; }
  else lastProbe = Date.now();                        // a lost connection: ask again after PROBE_MS (the board may reset)
});

onLoad((s) => {
  if (typeof s.autoconnect === 'boolean') auto.enabled = s.autoconnect;
  if (!timer) timer = setInterval(tick, POLL_MS);
  setTimeout(() => { started = true; }, 500);         // App sets app.sim / the command-line port right after the settings
});
onSave(() => ({ autoconnect: auto.enabled }));
