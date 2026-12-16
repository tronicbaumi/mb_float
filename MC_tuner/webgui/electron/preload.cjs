// the only bridge between the renderer (Svelte) and Electron: messages to / from the Python engine, a few dialogs
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('mc', {
  send: (msg) => ipcRenderer.send('engine', msg),
  onMessage: (cb) => ipcRenderer.on('engine', (_ev, msg) => cb(msg)),
  args: () => ipcRenderer.invoke('app-args'),
  openFile: (opts) => ipcRenderer.invoke('open-file', opts),
  saveFile: (opts) => ipcRenderer.invoke('save-file', opts),
  openPath: (p) => ipcRenderer.invoke('open-path', p),
});
