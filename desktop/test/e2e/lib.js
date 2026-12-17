// E2E 공용 도구: 경로, 격리 환경변수, 프로세스 트리·포트 조회(PowerShell), 키링 조회(Python).
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');

const DESKTOP = path.resolve(__dirname, '..', '..');
const ROOT = path.resolve(DESKTOP, '..');
// PFA_E2E_EXE: 풀어 놓은 설치 빌드(dist-installer/win-unpacked/PFA.exe)로 시험한다. 이때는 Node·conda·Python 이 PATH 에 없고 PFA_PYTHON 도 없는
// 상태로 앱을 띄워, 코어가 묶음 안의 Python 으로 붙는지 본다(isolatedEnv).
const PACKAGED_EXE = process.env.PFA_E2E_EXE || '';
const ELECTRON_EXE = PACKAGED_EXE || path.join(DESKTOP, 'node_modules', 'electron', 'dist', 'electron.exe');
const APP_ARGS = PACKAGED_EXE ? [] : [DESKTOP];
const APP_CWD = PACKAGED_EXE ? path.dirname(PACKAGED_EXE) : DESKTOP;
const PYTHON = process.env.PFA_PYTHON || path.join(os.homedir(), 'anaconda3', 'envs', 'pfa', 'python.exe');
const KEYRING_SERVICE = process.env.PFA_E2E_KEYRING_SERVICE || 'PFA-verify-pfa-app-test';

// 앱을 사용자 실제 데이터와 분리해서 띄우는 환경변수. ELECTRON_RUN_AS_NODE 가 남아 있으면 창이 안 뜬다.
const TOOL_ON_PATH = /anaconda|miniconda|conda|nodejs|python|[\\/]npm|[\\/]node[\\/]/i;
function isolatedEnv(dataDir) {
  const env = { ...process.env };
  delete env.ELECTRON_RUN_AS_NODE;
  if (PACKAGED_EXE) {
    for (const k of Object.keys(env)) if (/^(PYTHON|CONDA|VIRTUAL_ENV|PFA_PYTHON)/i.test(k)) delete env[k];
    const pathKey = Object.keys(env).find((k) => k.toLowerCase() === 'path') || 'Path';
    env[pathKey] = String(env[pathKey] || '').split(';').filter((d) => d && !TOOL_ON_PATH.test(d)).join(';');
  }
  return {
    ...env,
    PFA_DATA_DIR: dataDir,
    PFA_KEYRING_SERVICE: KEYRING_SERVICE,
    PFA_INTERESTS_PATH: path.join(dataDir, 'interests.yaml'),
    PFA_NO_BROWSER: '1',
    ...(PACKAGED_EXE ? {} : { PFA_PYTHON: PYTHON }),
    // 작업 스케줄러: 가짜 등록기(데이터 폴더의 fake-taskjob.json). 실제 이름 PFA-collector 를 등록·삭제하지 않는다
    // 예약 작업 폴더: 폴더 고르기 창을 띄우지 않고 이 경로를 고른 것으로 한다(main.js 의 pfa:pick-folder, PFA_TEST_RUN=1 일 때만). 시험이 폴더를 만들어 둔다.
    PFA_E2E_PICK_FOLDER: path.join(os.tmpdir(), `pfa-e2e-taskfolder-${path.basename(dataDir)}`),
    PFA_TASKJOB: 'fake',
    PFA_TEST_RUN: '1',
  };
}

/** 앱을 띄우기 전에 부른다: 가짜 작업 등록기 장치가 빠졌으면(isolatedEnv 를 안 거쳤거나 덮어씀) 시험을 멈춘다. */
function assertFakeTaskjob(env) {
  if (env.PFA_TASKJOB !== 'fake' || env.PFA_TEST_RUN !== '1') {
    throw new Error('PFA_TASKJOB=fake·PFA_TEST_RUN=1 이 없습니다: 시험이 실제 작업 스케줄러(PFA-collector)를 만질 수 있어 멈춥니다');
  }
  return env;
}

function ps(script) {
  return execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script],
    { encoding: 'utf8', windowsHide: true, maxBuffer: 32 * 1024 * 1024 });
}
function psJson(script) {
  const out = ps(`${script} | ConvertTo-Json -Depth 3 -Compress`).trim();
  if (!out) return [];
  const v = JSON.parse(out);
  return Array.isArray(v) ? v : [v];
}

/** rootPid 와 그 모든 하위 프로세스 [{pid, ppid, name, cmd}] */
// 윈도는 죽은 프로세스의 PID 를 다시 쓴다: 오래전에 부모가 죽은 남의 프로세스(예: 어제 켠 게임 런처)의 ParentProcessId 가
// 마침 우리 프로세스의 PID 와 같을 수 있다. 부모보다 먼저 생긴 '자식'은 자식이 아니므로 뺀다(만든 시각 비교).
function processTree(rootPid) {
  const all = psJson("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine,@{n='T';e={if ($_.CreationDate) { $_.CreationDate.ToFileTimeUtc() } else { 0 }}}")
    .map((p) => ({ pid: p.ProcessId, ppid: p.ParentProcessId, name: p.Name, cmd: p.CommandLine || '', t: Number(p.T) || 0 }));
  const out = [];
  const born = new Map();
  const root = all.find((p) => p.pid === rootPid);
  if (root) { out.push(root); born.set(rootPid, root.t); } else born.set(rootPid, 0);
  let grew = true;
  while (grew) {
    grew = false;
    for (const p of all) {
      if (!born.has(p.pid) && born.has(p.ppid) && p.t >= born.get(p.ppid)) { born.set(p.pid, p.t); out.push(p); grew = true; }
    }
  }
  return out;
}

function alivePids(pids) {
  if (!pids.length) return [];
  // Get-Process -Id 는 없는 PID가 섞이면 실패 코드로 끝나므로 CIM 목록에서 거른다
  return psJson(`Get-CimInstance Win32_Process | Where-Object { @(${pids.join(',')}) -contains $_.ProcessId } | Select-Object ProcessId,Name`)
    .map((p) => ({ pid: p.ProcessId, name: p.Name }));
}

/** pids 가 연 TCP 리슨 포트와 UDP 엔드포인트 */
function listeningPorts(pids) {
  if (!pids.length) return [];
  const list = pids.join(',');
  const tcp = psJson(`Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { @(${list}) -contains $_.OwningProcess } | Select-Object LocalAddress,LocalPort,OwningProcess`)
    .map((c) => ({ proto: 'tcp', addr: c.LocalAddress, port: c.LocalPort, pid: c.OwningProcess }));
  const udp = psJson(`Get-NetUDPEndpoint -ErrorAction SilentlyContinue | Where-Object { @(${list}) -contains $_.OwningProcess } | Select-Object LocalAddress,LocalPort,OwningProcess`)
    .map((c) => ({ proto: 'udp', addr: c.LocalAddress, port: c.LocalPort, pid: c.OwningProcess }));
  return [...tcp, ...udp];
}

function killTree(pid) {
  try { execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' }); } catch { /* 이미 없음 */ }
}

// 테스트 전용 키링 서비스만 읽고 지운다. 실제 서비스(PFA)는 절대 건드리지 않는다.
function keyringTest(action) {
  if (KEYRING_SERVICE === 'PFA') throw new Error('실제 키링 서비스 PFA 는 사용 금지');
  const code = action === 'delete'
    ? `import keyring\nfor k in ('tg_api_id','tg_api_hash','discord_webhook_url','tg_bot_token'):\n    try: keyring.delete_password(${JSON.stringify(KEYRING_SERVICE)}, k)\n    except Exception: pass\nprint('deleted')`
    : `import keyring, json\nprint(json.dumps({k: keyring.get_password(${JSON.stringify(KEYRING_SERVICE)}, k) for k in ('tg_api_id','tg_api_hash','discord_webhook_url','tg_bot_token')}))`;
  const out = execFileSync(PYTHON, ['-c', code], { encoding: 'utf8', windowsHide: true }).trim();
  return action === 'delete' ? out : JSON.parse(out);
}

function fileFingerprint(p) {
  try { const s = fs.statSync(p); return `${s.size}:${s.mtimeMs}`; } catch { return 'missing'; }
}

module.exports = {
  DESKTOP, ROOT, ELECTRON_EXE, APP_ARGS, APP_CWD, PACKAGED_EXE, PYTHON, KEYRING_SERVICE,
  isolatedEnv, assertFakeTaskjob, processTree, alivePids, listeningPorts, killTree, keyringTest, fileFingerprint, psJson,
};
