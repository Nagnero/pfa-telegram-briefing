// 화면(마법사)에 통로 둘만 열어 준다: window.pfa.api(method, path, body) 와 window.pfa.pickFolder()
// Node 기능이나 파일 시스템은 화면에 노출하지 않는다(contextIsolation + sandbox). pickFolder 는 폴더 고르기 창을 띄워 고른 경로(취소면 null)만 돌려준다.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pfa', {
  api: (method, path, body) => ipcRenderer.invoke('pfa:api', { method, path, body }),
  pickFolder: () => ipcRenderer.invoke('pfa:pick-folder'),
});
