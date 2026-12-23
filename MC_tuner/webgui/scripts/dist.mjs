// npm run dist: the MC tuner as a Windows program, webgui/build/app/MC_tuner.exe (no Node.js or Python needed to run it)
// npm run installer: the same + the setup MC_tuner/installer/output/MC_Tuner_Setup.exe (MC_tuner/installer/build_installer.py)
//   1. the renderer (vite build -> dist/)
//   2. the Python engine frozen with PyInstaller (mc_tuner_server.py -> build/engine/mc_tuner_engine/, one folder)
//   3. Electron packaged with @electron/packager, the engine as a resource (resources/mc_tuner_engine/)
//   4. copied to build/app/ (a build artifact, not in git; replaces an earlier build there)
//   5. (--installer) the setup: the program + the firmware projects in the repository's folder layout
// The program works on the firmware projects: main.cjs looks for the MC_tuner folder (fw_template/, ../mb_float.X) above
// the executable - in the repository build/app/ is inside MC_tuner, the installation has the same layout (elsewhere set
// MC_TUNER_HOME). Settings: <MC_tuner folder>/mc_tuner_settings.json, as with npm start.
//   npm run dist | installer          MC_TUNER_PYTHON=C:\path\python.exe npm run installer   (Python with requirements.txt + pyinstaller)
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import gfs from 'graceful-fs';

// Windows: right after the Electron zip is unpacked, the virus scanner holds the new 240 MB executable and the packager's
// rename of the template folder fails with EPERM. graceful-fs retries such renames in its callback API but not in
// fs.promises, which the packager uses: retry there as well (up to 60 s, as graceful-fs does).
for (const target of new Set([fs.promises, gfs.promises].filter(Boolean))) {
  const rename = target.rename.bind(target);
  target.rename = async (from, to) => {
    const t0 = Date.now();
    for (;;) {
      try { return await rename(from, to); } catch (e) {
        if (!['EPERM', 'EACCES', 'EBUSY'].includes(e.code) || Date.now() - t0 > 60000) throw e;
        await new Promise((r) => setTimeout(r, 500));
      }
    }
  };
}
const { packager } = await import('@electron/packager');

const WEBGUI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const MC_TUNER = path.resolve(WEBGUI, '..');
const BUILD = path.join(WEBGUI, 'build');
const OUT = path.join(BUILD, 'app');
const INSTALLER = process.argv.includes('--installer');
const steps = INSTALLER ? 5 : 4;
const python = process.env.MC_TUNER_PYTHON || 'python';
const run = (cmd, args, opts = {}) => execFileSync(cmd, args, { stdio: 'inherit', ...opts });

console.log(`1/${steps} renderer (vite build)`);
run(process.execPath, [path.join(WEBGUI, 'node_modules', 'vite', 'bin', 'vite.js'), 'build'], { cwd: WEBGUI });

console.log(`2/${steps} engine (PyInstaller)`);
// pyx2cscope without its own Qt GUI; the engine needs no Qt / matplotlib
const pyx = ['x2cscope', 'parser', 'variable', 'utils'].flatMap((m) => ['--collect-submodules', `pyx2cscope.${m}`]);
const excl = ['PyQt5', 'PyQt6', 'PySide6', 'pyqtgraph', 'pyx2cscope.gui', 'matplotlib', 'tkinter', 'IPython', 'pandas']
  .flatMap((m) => ['--exclude-module', m]);
run(python, ['-m', 'PyInstaller', '--noconfirm', '--onedir', '--console', '--name', 'mc_tuner_engine',
  '--distpath', path.join(BUILD, 'engine'), '--workpath', path.join(BUILD, 'pyi'), '--specpath', BUILD,
  '--collect-data', 'pyx2cscope', ...pyx, '--collect-all', 'mchplnet', '--collect-all', 'pymdfu', '--copy-metadata', 'pymdfu',
  ...excl, '--log-level', 'WARN', path.join(MC_TUNER, 'mc_tuner_server.py')], { cwd: MC_TUNER });
const engineDir = path.join(BUILD, 'engine', 'mc_tuner_engine');
if (!fs.existsSync(path.join(engineDir, 'mc_tuner_engine.exe'))) throw new Error('PyInstaller did not write the engine');

console.log(`3/${steps} Electron (@electron/packager)`);
const pack = path.join(BUILD, 'pack');                         // leftovers of an interrupted run (template-* folders)
if (fs.existsSync(pack)) for (const f of fs.readdirSync(pack)) if (f.startsWith('win32-x64-template-')) {
  try { fs.rmSync(path.join(pack, f), { recursive: true, force: true }); } catch { /* still held: it stays */ }
}
const keep = new Set(['', '/package.json', '/electron', '/dist']);
const [appDir] = await packager({
  dir: WEBGUI, out: path.join(BUILD, 'pack'), name: 'MC_tuner', executableName: 'MC_tuner', platform: 'win32', arch: 'x64',
  overwrite: true, asar: true, prune: true, extraResource: [engineDir],
  tmpdir: false,                                               // no rename of a temp copy (Windows: the virus scanner locks it)
  appCopyright: 'Microchip Technology Inc.', win32metadata: { FileDescription: 'MC tuner - motor control commissioning',
                                                               ProductName: 'MC tuner' },
  // only the main process and the built renderer go into the archive
  ignore: (p) => !(keep.has(p) || [...keep].some((k) => k && p.startsWith(k + '/'))),
});

console.log(`4/${steps} -> ${OUT}`);
fs.rmSync(OUT, { recursive: true, force: true });
fs.cpSync(appDir, OUT, { recursive: true });
// the GUI is in English: Chromium's other UI translations are not needed (it falls back to en-US) - about 45 MB
for (const f of fs.readdirSync(path.join(OUT, 'locales'))) if (f !== 'en-US.pak') fs.rmSync(path.join(OUT, 'locales', f));
console.log(`program: ${path.join(OUT, 'MC_tuner.exe')}`);

if (INSTALLER) {
  console.log(`5/${steps} setup (installer/build_installer.py)`);
  run(python, [path.join(MC_TUNER, 'installer', 'build_installer.py'), '--app', OUT,
    ...process.argv.slice(2).filter((a) => a !== '--installer')], { cwd: MC_TUNER });
}
