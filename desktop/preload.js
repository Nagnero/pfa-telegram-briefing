// 화면(마법사)에 딱 하나의 통로만 열어 준다: window.pfa.api(method, path, body)
// Node 기능이나 파일 시스템은 화면에 노출하지 않는다(contextIsolation + sandbox).
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pfa', {
  api: (method, path, body) => ipcRenderer.invoke('pfa:api', { method, path, body }),
});
