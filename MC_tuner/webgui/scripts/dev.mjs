// npm run dev -- [--sim] ...: Vite dev server (hot reload of the Svelte code) + Electron pointing at it
import { createServer } from 'vite';
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const electron = require('electron');            // path of the electron binary

const server = await createServer({ configFile: 'vite.config.js' });
await server.listen();
const url = server.resolvedUrls.local[0];
console.log(`vite dev server: ${url}`);
const child = spawn(electron, ['.', ...process.argv.slice(2)], {
  stdio: 'inherit', env: { ...process.env, MC_TUNER_DEV_URL: url },
});
child.on('exit', async (code) => { await server.close(); process.exit(code ?? 0); });
