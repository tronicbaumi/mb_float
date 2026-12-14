// Electron main process of the MC tuner web GUI.
//
// Starts the Python engine (../mc_tuner_server.py) as a child process and relays its JSON-lines protocol to the
// renderer (Svelte, src/).  Closing the window asks the engine to put the motor into the safe state before it exits.
//
//   npm start -- [--sim] [--port COM22] [--elf path] [--screenshot out.png] [--selftest]
//   MC_TUNER_PYTHON=C:\path\python.exe npm start       (default: python on the PATH)
'use strict';
const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const readline = require('readline');

const MC_TUNER_DIR = path.resolve(__dirname, '..', '..');
const SERVER = path.join(MC_TUNER_DIR, 'mc_tuner_server.py');

function parseArgs(argv) {
  const out = { sim: false, port: null, elf: null, screenshot: null, selftest: false,
                dev: process.env.MC_TUNER_DEV_URL || null };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--sim') out.sim = true;
    else if (a === '--port') out.port = argv[++i];
    else if (a === '--elf') out.elf = argv[++i];
    else if (a === '--screenshot') out.screenshot = path.resolve(argv[++i]);
    else if (a === '--selftest') out.selftest = true;
  }
  return out;
}
const args = parseArgs(process.argv.slice(1));

let win = null;
let engine = null;
let engineAlive = false;
let quitting = false;

function toRenderer(msg) {
  if (win && !win.isDestroyed()) win.webContents.send('engine', msg);
}

function startEngine() {
  const py = process.env.MC_TUNER_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  engine = spawn(py, ['-u', SERVER], { cwd: MC_TUNER_DIR, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true });
  engineAlive = true;
  readline.createInterface({ input: engine.stdout }).on('line', (line) => {
    let msg;
    try { msg = JSON.parse(line); } catch { msg = { event: 'stderr', data: line }; }
    toRenderer(msg);
  });
  readline.createInterface({ input: engine.stderr }).on('line', (line) => {
    process.stderr.write(`[engine] ${line}\n`);
    toRenderer({ event: 'stderr', data: line });
  });
  engine.on('error', (err) => {
    engineAlive = false;
    toRenderer({ event: 'engine-exit', data: `could not start ${py}: ${err.message} (set MC_TUNER_PYTHON)` });
  });
  engine.on('exit', (code) => {
    engineAlive = false;
    if (!quitting) toRenderer({ event: 'engine-exit', data: `the Python engine stopped (exit code ${code})` });
  });
}

function stopEngine() {
  // shutdown = safe state + release the port; give it a few seconds, then make sure it is gone
  return new Promise((resolve) => {
    if (!engine || !engineAlive) return resolve();
    const timer = setTimeout(() => { try { engine.kill(); } catch {} resolve(); }, 8000);
    engine.once('exit', () => { clearTimeout(timer); resolve(); });
    try {
      engine.stdin.write(JSON.stringify({ id: null, method: 'shutdown' }) + '\n');
      engine.stdin.end();
    } catch { clearTimeout(timer); resolve(); }
  });
}

function createWindow() {
  win = new BrowserWindow({
    width: 1500, height: 940, minWidth: 1100, minHeight: 700,
    backgroundColor: '#f0f0f0',
    title: 'MC tuner - motor control commissioning',
    show: false,
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, nodeIntegration: false,
                      backgroundThrottling: false },
  });
  // a hidden window is not repainted: the screenshot mode shows it too, without taking the focus
  const unattended = !!(args.screenshot || args.selftest);
  win.once('ready-to-show', () => (unattended ? win.showInactive() : win.show()));
  win.setMenuBarVisibility(false);
  if (args.dev) win.loadURL(args.dev);
  else win.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));

  win.on('close', (ev) => {
    if (quitting) return;
    ev.preventDefault();
    quitting = true;
    stopEngine().then(() => { win.destroy(); app.quit(); });
  });

  if (args.screenshot) {
    // (testing / docs) sim demo: connect, capture, save a picture of the window, quit
    win.webContents.once('did-finish-load', async () => {
      try {
        // the renderer defines __demo once it has its settings; then connect + capture
        await win.webContents.executeJavaScript(`(async () => {
          for (let i = 0; i < 200 && !window.__demo; i++) await new Promise((r) => setTimeout(r, 100));
          if (!window.__demo) throw new Error('GUI did not start');
          await window.__demo();
        })()`, true);
        await new Promise((r) => setTimeout(r, 1500));
        const img = await win.webContents.capturePage();
        fs.writeFileSync(args.screenshot, img.toPNG());
        process.stdout.write(`screenshot saved: ${args.screenshot}\n`);
      } catch (err) {
        process.stderr.write(`screenshot failed: ${err}\n`);
        process.exitCode = 1;
      }
      win.close();
    });
  }

  if (args.selftest) {
    // (testing) src/selftest.js clicks through the current-loop tab against the simulator
    win.webContents.once('did-finish-load', async () => {
      try {
        const lines = await win.webContents.executeJavaScript(`(async () => {
          for (let i = 0; i < 200 && !window.__selftest; i++) await new Promise((r) => setTimeout(r, 100));
          return window.__selftest ? window.__selftest() : ['FAIL  GUI did not start'];
        })()`, true);
        for (const l of lines) process.stdout.write(l + '\n');
        const failed = lines.some((l) => l.startsWith('FAIL'));
        process.stdout.write(failed ? 'FAILED\n' : 'PASS\n');
        process.exitCode = failed ? 1 : 0;
      } catch (err) {
        process.stderr.write(`selftest failed: ${err}\n`);
        process.exitCode = 1;
      }
      win.close();
    });
  }
}

ipcMain.on('engine', (_ev, msg) => {
  if (engine && engineAlive) engine.stdin.write(JSON.stringify(msg) + '\n');
  else if (msg && msg.id != null) toRenderer({ id: msg.id, error: 'the Python engine is not running' });
});
ipcMain.handle('app-args', () => ({ sim: args.sim || args.selftest, port: args.port, elf: args.elf }));
ipcMain.handle('open-file', async (_ev, opts) => {
  const r = await dialog.showOpenDialog(win, opts || {});
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('open-path', (_ev, p) => shell.openPath(p));

app.whenReady().then(() => {
  startEngine();
  createWindow();
});
app.on('window-all-closed', () => app.quit());
