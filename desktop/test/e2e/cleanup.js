// 실패·중단된 E2E가 남긴 것을 정리한다. 증거(스크린샷·report.json)는 지우지 않는다.
// 실행: cd desktop && node test/e2e/cleanup.js <증거 폴더>
// 그 실행이 기록한 run.json 의 Electron PID 트리만 종료한다(이름으로 죽이지 않음). 임시 데이터 폴더와 테스트 키링을 지운다.
const fs = require('node:fs');
const path = require('node:path');
const L = require('./lib');

const dir = process.argv[2];
if (!dir) { console.error('사용법: node test/e2e/cleanup.js <증거 폴더>'); process.exit(2); }
const runFile = path.join(path.resolve(dir), 'run.json');
if (fs.existsSync(runFile)) {
  const run = JSON.parse(fs.readFileSync(runFile, 'utf8'));
  const tree = L.processTree(run.electronPid)
    .filter((p) => /electron|python|cmd|conhost/i.test(p.name));
  const ours = tree.some((p) => (p.cmd || '').toLowerCase().includes(L.DESKTOP.toLowerCase()));
  if (tree.length && ours) { L.killTree(run.electronPid); console.log(`종료: ${tree.map((p) => `${p.pid}:${p.name}`).join(', ')}`); }
  else console.log('남은 프로세스 없음');
  if (run.data && path.basename(run.data).startsWith('pfa-e2e-data-')) {
    fs.rmSync(run.data, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
    console.log(`임시 데이터 삭제: ${run.data}`);
  }
} else console.log(`run.json 없음: ${runFile}`);
L.keyringTest('delete');
console.log(`테스트 키링(${L.KEYRING_SERVICE}) 비움. 증거는 남김: ${path.resolve(dir)}`);
