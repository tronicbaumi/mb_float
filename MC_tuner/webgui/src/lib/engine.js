// RPC client of the Python engine (mc_tuner_server.py), through the Electron preload bridge (window.mc).
//   await call('capture', {axis: 'd', tp, motor})      -> result, or throws Error(text of the engine)
//   on('log', (text) => ...)                           events: ready log status busy connected live capture stderr engine-exit

const bridge = window.mc ?? {
  // opened in a plain browser (vite preview): no engine
  send: (msg) => setTimeout(() => dispatch({ id: msg.id, error: 'no engine: open the GUI with Electron (npm start)' }), 0),
  onMessage: () => {},
  args: async () => ({ sim: false, port: null, elf: null, screenshot: false }),
  openFile: async () => null,
  saveFile: async () => null,
  openPath: async () => '',
};

let nextId = 1;
const pending = new Map();
const listeners = new Map();

function dispatch(msg) {
  if (msg.id != null && pending.has(msg.id)) {
    const p = pending.get(msg.id);
    pending.delete(msg.id);
    if ('error' in msg) p.reject(Object.assign(new Error(msg.error), { logged: !!msg.logged }));
    else p.resolve(msg.result);
    return;
  }
  if (msg.event) for (const cb of listeners.get(msg.event) ?? []) cb(msg.data);
}
bridge.onMessage(dispatch);

export function call(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    bridge.send({ id, method, params });
  });
}

export function on(event, cb) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event).add(cb);
  return () => listeners.get(event).delete(cb);
}

export const appArgs = () => bridge.args();
// native file dialogs (Electron dialog.showOpenDialog / showSaveDialog options): the path, or null when cancelled
//   openFile({title, defaultPath, filters: [{name: 'ELF', extensions: ['elf']}]})
//   saveFile({title, defaultPath, filters})        openDir({title, defaultPath})
export const openFile = (opts) => bridge.openFile(opts);
export const saveFile = (opts) => bridge.saveFile(opts);
export const openDir = (opts) => bridge.openFile({ ...(opts ?? {}), properties: ['openDirectory', 'createDirectory'] });
/** opens a file / folder with its Windows program (Explorer for a folder); '' or the error text */
export const openPath = (p) => bridge.openPath(p);
