// The bridge of the first-start page (setup.html, installer.js): only the app's own local pages get it, never the
// studio's pages or a site.
const { contextBridge, ipcRenderer } = require('electron');

if (location.protocol === 'file:') {
  contextBridge.exposeInMainWorld('setup', {
    on: (name, fn) => ipcRenderer.on(`setup:${name}`, (_, data) => fn(data)),
    answer: data => ipcRenderer.send('setup:answer', data),
  });
}
