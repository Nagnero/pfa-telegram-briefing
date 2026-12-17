// PFA 데스크톱 앱 본체 (Electron 메인 프로세스)
// 하는 일: 창 띄우기 → Python 연결부를 자식 프로그램으로 켜기 → 화면 요청을 파이프로 중계 → 닫을 때 정리.
// 열린 주소(포트)는 없다. 화면은 전용 주소 pfa://app/ 으로 화면 빌드 결과(renderer/dist)만 보여 준다.
const { app, BrowserWindow, Menu, ipcMain, protocol, shell, dialog } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const { BridgeClient } = require('./bridge-client');
const { resolveStatic } = require('./static-files');
const { shortcutAction, nextZoom } = require('./shortcuts');
const { openHash } = require('./open-arg');
const { layout } = require('./locate');

// 개발용 다시 읽기·개발자 도구는 이 환경 변수가 있을 때만(shortcuts.js)
const DEV = process.env.PFA_DEV === '1';

// 설치된 앱이면 resources/python(묶음 Python)·resources/pfa(코어), 개발 실행이면 저장소와 PFA_PYTHON → conda 환경 pfa (locate.js)
const LAYOUT = layout({ packaged: app.isPackaged, resourcesPath: process.resourcesPath, devRoot: path.resolve(__dirname, '..'),
  env: process.env, home: os.homedir() });
const ROOT = LAYOUT.root;
const BRIDGE_SCRIPT = LAYOUT.bridgeScript;
const DIST_DIR = path.join(__dirname, 'renderer', 'dist');
const DATA_DIR = process.env.PFA_DATA_DIR
  || path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'PFA');
const LOG_FILE = path.join(DATA_DIR, 'logs', 'bridge.log');
// Electron 프로필(localStorage·캐시·단일 실행 잠금)도 앱 데이터 폴더 안에 둔다.
// 기본값(%APPDATA%\PFA)으로 두면 PFA_DATA_DIR 로 분리한 실행이 사용자 실제 프로필과 잠금을 같이 쓴다.
// requestSingleInstanceLock 보다 먼저 정해야 잠금도 이 폴더 기준이 된다.
app.setPath('userData', path.join(DATA_DIR, 'electron'));

function pythonPath() { return LAYOUT.python; }

// pfa:// 를 정식 주소처럼 다루게 해야 localStorage·fetch 등이 정상 동작한다(app ready 전에 등록).
protocol.registerSchemesAsPrivileged([
  { scheme: 'pfa', privileges: { standard: true, secure: true, supportFetchAPI: true } },
]);

let win = null;
let bridge = null;
let quitting = false;
// --open=<대상> 으로 정해진 화면 주소의 # 부분. 화면을 아직 못 띄웠으면 띄울 때 붙인다.
let pendingHash = openHash(process.argv);

// ── 단일 실행: 두 번째 실행은 기존 창을 앞으로 ──
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', (_e, argv) => {
    if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
    const hash = openHash(argv); // 허용 목록 밖이면 null: 창만 앞으로
    if (hash) goTo(hash);
  });
  app.whenReady().then(start);
}

// 화면이 떠 있으면 주소의 # 만 바꾼다(새 통로 없음, 쓰던 입력 유지). 아직이면 화면을 띄울 때 붙인다.
// 첫 실행 흐름은 # 를 보지 않고, 끝낼 때 #/briefing 으로 덮는다.
function goTo(hash) {
  const wc = win && win.webContents;
  if (wc && !wc.isDestroyed() && wc.getURL().startsWith('pfa://app/')) {
    wc.executeJavaScript(`window.location.hash = ${JSON.stringify(hash)}`).catch(() => {});
  } else {
    pendingHash = hash;
  }
}

function page(title, body) {
  // 색은 화면 토큰과 같게(밝게 #fbfaf8 / 어둡게 #181716)
  const html = `<!doctype html><html lang="ko"><meta charset="utf-8"><title>PFA</title>
<style>body{font-family:'Pretendard','Malgun Gothic','Segoe UI',sans-serif;display:flex;align-items:center;justify-content:center;
height:100vh;margin:0;background:#fbfaf8;color:#1b1a18}@media(prefers-color-scheme:dark){body{background:#181716;color:#eceae5}}
main{max-width:34em;padding:2em;line-height:1.7}h1{font-size:1.4em}code{word-break:break-all}
.logo{font-size:15px;font-weight:600;letter-spacing:.08em;opacity:.55}</style>
<main>${title ? `<h1>${title}</h1>` : ''}${body}</main></html>`;
  return 'data:text/html;charset=utf-8,' + encodeURIComponent(html);
}

function serveStatic() {
  // pfa://app/             → renderer/dist/index.html
  // pfa://app/assets/x.js  → renderer/dist/assets/x.js
  // 파일 종류와 CSP 를 직접 붙여 내보낸다(모듈 스크립트는 종류가 맞아야 실행된다).
  protocol.handle('pfa', async (request) => {
    const url = new URL(request.url);
    if (url.host !== 'app') return new Response('', { status: 404 });
    const r = resolveStatic(DIST_DIR, url.pathname);
    if (r.status !== 200) return new Response('', { status: r.status });
    try {
      return new Response(await fs.promises.readFile(r.file), { status: 200, headers: r.headers });
    } catch {
      return new Response('', { status: 404 });
    }
  });
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280, height: 800, minWidth: 640, minHeight: 560, useContentSize: true,
    title: 'PFA', show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true, nodeIntegration: false, sandbox: true,
    },
  });
  win.once('ready-to-show', () => win.show());
  // 메뉴가 없으므로 확대·축소는 여기서. 개발용 키는 PFA_DEV=1 일 때만.
  win.webContents.on('before-input-event', (e, input) => {
    const act = shortcutAction(input, DEV);
    if (!act) return;
    e.preventDefault();
    const wc = win.webContents;
    if (act === 'reload') wc.reload();
    else if (act === 'devtools') wc.toggleDevTools();
    else wc.setZoomLevel(nextZoom(wc.getZoomLevel(), act));
  });
  // 새 창 열기(target=_blank)는 앱 안에서 열지 않고 평소 브라우저로. https만 허용.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\//i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  // 화면이 앱 밖 주소로 이동하려 하면 막고, https면 평소 브라우저로.
  win.webContents.on('will-navigate', (e, url) => {
    if (url.startsWith('pfa://app/')) return;
    e.preventDefault();
    if (/^https:\/\//i.test(url)) shell.openExternal(url);
  });
  win.on('closed', () => { win = null; });
  win.loadURL(page('', '<div class="logo">PFA</div>'));
}

function showError(title, detail) {
  if (!win) return;
  const tail = detail ? `<details><summary>자세한 내용</summary><pre style="white-space:pre-wrap">${
    String(detail).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))}</pre></details>` : '';
  win.loadURL(page(title, `<p>기록 파일: <code>${LOG_FILE}</code></p>${tail}<p>PFA를 닫았다가 다시 실행해 주세요.</p>`));
}

function startBridge() {
  const python = pythonPath();
  if (!fs.existsSync(python)) {
    showError('Python 실행 파일을 찾지 못했습니다',
      `찾아본 위치: ${python}\n다른 위치라면 환경변수 PFA_PYTHON 에 python.exe 경로를 지정해 주세요.`);
    return;
  }
  bridge = new BridgeClient({ python, script: BRIDGE_SCRIPT, cwd: ROOT });
  const readyTimer = setTimeout(() => {
    if (!bridge.ready) showError('PFA 내부 프로그램이 제시간에 준비되지 않았습니다', bridge.stderrTail);
  }, 60_000);
  bridge.on('ready', () => {
    clearTimeout(readyTimer);
    if (win) { win.loadURL('pfa://app/' + (pendingHash || '')); pendingHash = null; }
  });
  bridge.on('failed', (err) => { clearTimeout(readyTimer); showError('PFA 내부 프로그램을 시작하지 못했습니다', err.message); });
  bridge.on('exit', ({ code, stderrTail }) => {
    clearTimeout(readyTimer);
    if (!quitting) showError(`PFA 내부 프로그램이 멈췄습니다 (종료 코드 ${code})`, stderrTail);
  });
  bridge.start();
}

ipcMain.handle('pfa:api', async (_e, req) => {
  if (!bridge || !bridge.ready) throw new Error('PFA 내부 프로그램이 아직 준비되지 않았습니다');
  const { method, path: p, body } = req || {};
  if (typeof p !== 'string' || !p.startsWith('/api/')) throw new Error('알 수 없는 요청입니다');
  return bridge.request(String(method || 'GET'), p, body);
});

// 폴더 고르기 창(예약 작업 폴더). 화면에는 고른 경로 한 줄만 돌려준다(취소면 null). 파일 시스템 접근은 여전히 화면에 열지 않는다.
// 시험(PFA_TEST_RUN=1)에서는 창을 띄우지 않고 PFA_E2E_PICK_FOLDER 의 경로를 고른 것으로 한다(없으면 취소).
ipcMain.handle('pfa:pick-folder', async () => {
  if (process.env.PFA_TEST_RUN === '1') return process.env.PFA_E2E_PICK_FOLDER || null;
  const opts = { title: '예약 작업 폴더', buttonLabel: '선택', properties: ['openDirectory', 'createDirectory'] };
  const r = win ? await dialog.showOpenDialog(win, opts) : await dialog.showOpenDialog(opts);
  return r.canceled || !r.filePaths.length ? null : r.filePaths[0];
});

function start() {
  // Electron 기본 메뉴를 없앤다: Ctrl+W(확인 없이 종료)·Ctrl+R(쓰던 질문 지움)·Alt(영어 개발자 메뉴)가 사라진다.
  Menu.setApplicationMenu(null);
  serveStatic();
  createWindow();
  if (!fs.existsSync(path.join(DIST_DIR, 'index.html'))) {
    showError('화면 파일이 없습니다', `찾아본 위치: ${DIST_DIR}
desktop 폴더에서 npm run build 를 한 번 실행해 주세요. (PFA.bat 은 자동으로 합니다.)`);
    return;
  }
  startBridge();
}

app.on('window-all-closed', () => app.quit());
app.on('before-quit', async (e) => {
  if (quitting || !bridge) return;
  quitting = true;
  e.preventDefault();
  await bridge.stop(); // Python과 하위 프로그램까지 정리한 뒤 종료
  app.quit();
});

process.on('uncaughtException', (err) => {
  dialog.showErrorBox('PFA 오류', String(err && err.stack || err));
});
