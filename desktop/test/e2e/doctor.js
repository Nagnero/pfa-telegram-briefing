// 읽기 전용 점검: 이 PC에서 E2E를 돌려도 되는가. 실행: cd desktop && node test/e2e/doctor.js
// 아무것도 바꾸지 않는다(키링은 테스트 서비스만 읽음).
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const L = require('./lib');

let bad = 0;
function line(ok, what, detail = '') {
  if (!ok) bad++;
  console.log(`${ok ? 'OK  ' : 'BAD '} ${what}${detail ? '  — ' + detail : ''}`);
}

line(fs.existsSync(L.ELECTRON_EXE), 'electron.exe', L.ELECTRON_EXE);
let pw = null;
try { pw = require('playwright/package.json').version; } catch { /* 없음 */ }
line(!!pw, 'playwright 설치', pw ? `v${pw}` : 'cd desktop && npm install');
const dist = path.join(L.DESKTOP, 'renderer', 'dist', 'index.html');
const newestSrc = (dir) => fs.readdirSync(dir, { withFileTypes: true }).reduce((m, e) => Math.max(m,
  e.isDirectory() ? newestSrc(path.join(dir, e.name)) : fs.statSync(path.join(dir, e.name)).mtimeMs), 0);
const built = fs.existsSync(dist) ? fs.statSync(dist).mtimeMs : 0;
line(built > 0, '화면 빌드 결과(renderer/dist)', built ? dist : 'cd desktop && npm run build');
if (built) {
  const fresh = built >= newestSrc(path.join(L.DESKTOP, 'renderer', 'src'));
  line(fresh, '화면 빌드가 소스보다 최신', fresh ? '' : 'npm run build 를 다시 실행');
}
line(fs.existsSync(L.PYTHON), 'Python', L.PYTHON);
try {
  const v = execFileSync(L.PYTHON, ['-c', 'import fastapi, httpx, telethon, keyring, yaml, sqlite3, kiwipiepy; '
    + 'c = sqlite3.connect(":memory:"); c.execute("CREATE VIRTUAL TABLE t USING fts5(x)"); print("deps ok", kiwipiepy.__version__)'],
  { encoding: 'utf8', windowsHide: true, cwd: path.join(L.ROOT, 'backend') }).trim();
  line(v === 'deps ok 0.25.1', 'Python 패키지(fastapi httpx telethon keyring yaml kiwipiepy==0.25.1, SQLite FTS5)', v);
} catch (e) { line(false, 'Python 패키지', String(e.message).split('\n')[0]); }
try {
  const kr = L.keyringTest('get');
  line(!kr.tg_api_id && !kr.tg_api_hash && !kr.discord_webhook_url && !kr.tg_bot_token, `테스트 키링(${L.KEYRING_SERVICE}) 비어 있음`, JSON.stringify(kr));
} catch (e) { line(false, '키링 읽기', e.message); }
const desk = L.DESKTOP.toLowerCase();
const running = L.psJson('Get-CimInstance Win32_Process | Where-Object { $_.Name -eq "electron.exe" -or $_.Name -eq "python.exe" } | Select-Object ProcessId,Name,CommandLine')
  .filter((p) => (p.CommandLine || '').toLowerCase().includes(desk) || /bridge\.py/i.test(p.CommandLine || ''));
console.log(`INFO 실행 중인 PFA 관련 프로세스 ${running.length}개${running.length ? ': ' + running.map((p) => `${p.ProcessId} ${p.Name}`).join(', ') : ''}`);
console.log('     (사용자가 직접 띄운 PFA는 그대로 둔다. E2E는 별도 데이터 폴더·프로필이라 서로 잠금을 공유하지 않는다.)');
process.exit(bad ? 1 : 0);
