// npm run screenshot [-- hall qei]: the pictures of the documentation, ../docs/img/webgui_<name>.png (simulator, all or the
// given ones). Each is the demo(t) of a tab's self-test (src/selftest.js); the settings file of the user is not changed.
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import electron from 'electron';                               // in Node.js: the path of the executable

const WEBGUI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SHOTS = {                                                // picture -> demo
  turnkey: 'turnkey', ident: 'ident', current_loop: 'current', speed: 'speed', rotor_select: 'rotorSelect', estimator: 'estimator',
  hfi: 'hfi', hall: 'hall', qei: 'qei', export: 'export', x2c: 'x2c', boot: 'boot', board: 'board', hardware: 'hardware',
};
const names = process.argv.slice(2);
const unknown = names.filter((n) => !SHOTS[n]);
if (unknown.length) throw new Error(`unknown picture ${unknown.join(', ')} (known: ${Object.keys(SHOTS).join(', ')})`);
execFileSync(process.execPath, [path.join(WEBGUI, 'node_modules', 'vite', 'bin', 'vite.js'), 'build'], { cwd: WEBGUI, stdio: 'inherit' });
for (const n of names.length ? names : Object.keys(SHOTS)) {
  execFileSync(electron, ['.', '--sim', '--screenshot', path.join(WEBGUI, '..', 'docs', 'img', `webgui_${n}.png`), '--demo', SHOTS[n]],
    { cwd: WEBGUI, stdio: 'inherit' });
}
