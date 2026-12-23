// Electron main process of the MC tuner web GUI.
//
// Starts the Python engine (../mc_tuner_server.py) as a child process and relays its JSON-lines protocol to the
// renderer (Svelte, src/).  Closing the window asks the engine to put the motor into the safe state before it exits.
//
//   npm start -- [--sim] [--port COM22] [--elf path] [--screenshot out.png [--demo current|turnkey|<tab>]]
//                [--selftest [--only name,name]]
//   MC_TUNER_PYTHON=C:\path\python.exe npm start       (default: python on the PATH)
//   MC_TUNER_DIST=dist-x electron . ...                  (the renderer built into another folder: vite build --outDir dist-x)
//   MC_TUNER_SETTINGS=file                               (the engine: another settings file - the self-test uses a temporary one)
//   MC_TUNER_HOME=<repo>\MC_tuner                        (the MC_tuner folder; packaged: found above the executable)
// Packaged (npm run dist -> webgui/build/app/MC_tuner.exe, npm run installer -> the setup): the same arguments, the engine
// is the bundled frozen one.
'use strict';
const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const readline = require('readline');

// The MC_tuner folder of the repository (the tool works on its firmware projects): MC_TUNER_HOME, else - packaged
// (webgui/build/app/MC_tuner.exe of npm run dist, <install dir>/MC_tuner/app/MC_tuner.exe of the setup) - the first folder
// above the executable that holds fw_template/ and a ../mb_float.X; in development the folder above webgui/.
function findMcTunerDir() {
  if (process.env.MC_TUNER_HOME) return path.resolve(process.env.MC_TUNER_HOME);
  if (!app.isPackaged) return path.resolve(__dirname, '..', '..');
  for (let d = path.dirname(process.execPath), i = 0; i < 6; i++, d = path.dirname(d)) {
    if (fs.existsSync(path.join(d, 'fw_template')) && fs.existsSync(path.join(d, '..', 'mb_float.X'))) return d;
  }
  return null;
}
const MC_TUNER_DIR = findMcTunerDir();
const SERVER = MC_TUNER_DIR ? path.join(MC_TUNER_DIR, 'mc_tuner_server.py') : '';
// packaged: the engine frozen with PyInstaller (resources/mc_tuner_engine/), no Python needed; MC_TUNER_PYTHON wins
const ENGINE_EXE = app.isPackaged ? path.join(process.resourcesPath, 'mc_tuner_engine', 'mc_tuner_engine.exe') : '';

function parseArgs(argv) {
  const out = { sim: false, port: null, elf: null, screenshot: null, selftest: false, only: null, demo: 'current',
                dev: process.env.MC_TUNER_DEV_URL || null };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--sim') out.sim = true;
    else if (a === '--port') out.port = argv[++i];
    else if (a === '--elf') out.elf = argv[++i];
    else if (a === '--screenshot') out.screenshot = path.resolve(argv[++i]);
    else if (a === '--selftest') out.selftest = true;
    else if (a === '--demo') out.demo = argv[++i];
    else if (a === '--only') out.only = argv[++i];
  }
  return out;
}
const args = parseArgs(process.argv.slice(1));
if (args.screenshot || args.selftest) {
  // Windows: a window covered by others is not repainted (native occlusion) - the screenshot would show an old frame
  app.commandLine.appendSwitch('disable-features', 'CalculateNativeWinOcclusion');
}

let win = null;
let engine = null;
let engineAlive = false;
let quitting = false;

function toRenderer(msg) {
  if (win && !win.isDestroyed()) win.webContents.send('engine', msg);
}

function startEngine() {
  const frozen = !process.env.MC_TUNER_PYTHON && ENGINE_EXE && fs.existsSync(ENGINE_EXE);
  const py = frozen ? ENGINE_EXE : (process.env.MC_TUNER_PYTHON || (process.platform === 'win32' ? 'python' : 'python3'));
  const env = { ...process.env, MC_TUNER_HOME: MC_TUNER_DIR };
  if ((args.selftest || args.screenshot) && !env.MC_TUNER_SETTINGS) {
    // the self-test and the screenshot demos change values: they must not write the user's settings file
    // (a screenshot starts from a copy of it, the self-test from an empty one)
    env.MC_TUNER_SETTINGS = path.join(require('os').tmpdir(), `mc_tuner_selftest_${process.pid}.json`);
    const user = path.join(MC_TUNER_DIR, 'mc_tuner_settings.json');
    if (args.screenshot && fs.existsSync(user)) fs.copyFileSync(user, env.MC_TUNER_SETTINGS);
  }
  engine = spawn(py, frozen ? [] : ['-u', SERVER], { cwd: MC_TUNER_DIR, env, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true });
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
  else win.loadFile(path.join(__dirname, '..', process.env.MC_TUNER_DIST || 'dist', 'index.html'));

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
          await window.__demo(${JSON.stringify(args.demo)});
        })()`, true);
        win.webContents.invalidate();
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
    // (testing) src/selftest.js clicks through the tabs against the simulator (--only: some of them)
    win.webContents.once('did-finish-load', async () => {
      try {
        const lines = await win.webContents.executeJavaScript(`(async () => {
          for (let i = 0; i < 200 && !window.__selftest; i++) await new Promise((r) => setTimeout(r, 100));
          return window.__selftest ? window.__selftest(${JSON.stringify(args.only)}) : ['FAIL  GUI did not start'];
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
ipcMain.handle('save-file', async (_ev, opts) => {
  const r = await dialog.showSaveDialog(win, opts || {});
  return r.canceled ? null : r.filePath;
});
ipcMain.handle('open-path', (_ev, p) => shell.openPath(p));

app.whenReady().then(() => {
  if (!MC_TUNER_DIR) {
    dialog.showErrorBox('MC tuner', 'The MC_tuner folder (fw_template and ../mb_float.X) was not found above the program.\n\n'
      + 'Install the MC tuner with MC_Tuner_Setup.exe, or set MC_TUNER_HOME to the MC_tuner folder.');
    app.quit();
    return;
  }
  startEngine();
  createWindow();
});
app.on('window-all-closed', () => app.quit());
