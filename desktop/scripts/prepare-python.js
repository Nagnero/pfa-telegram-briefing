// 설치 파일에 넣을 Python 묶음을 desktop/build/python 에 만든다 (npm run dist 가 먼저 부른다).
//  1) python.org 의 embeddable 판(3.12.10, 이 판이 3.12 의 마지막 Windows 바이너리 배포)을 받아 sha256 을 확인하고 푼다.
//  2) python312._pth 를 써서 격리한다: PYTHONPATH·PYTHONHOME·사용자 site-packages·레지스트리를 보지 않고,
//     core·backend·묶음의 site-packages 만 찾는다(경로는 설치 뒤 resources/ 안의 배치 기준).
//  3) requirements.txt 를 PyPI 에서 이 폴더로만 설치한다(--target + 바이너리 휠만). 어떤 conda 환경·시스템 Python 도 바뀌지 않는다.
//     pip 을 돌릴 Python 은 빌드하는 PC 에만 필요하다(PFA_PYTHON → conda 환경 pfa → py -3.12 → python 순서).
//  4) 묶음의 python.exe 로 import 전부를 시험한다.
// 입력(판·요구사항)이 같으면 다시 만들지 않는다. --force 로 강제.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const https = require('node:https');
const crypto = require('node:crypto');
const { execFileSync, spawnSync } = require('node:child_process');

const PY_VERSION = '3.12.10';
const PY_ZIP = `python-${PY_VERSION}-embed-amd64.zip`;
const PY_URL = `https://www.python.org/ftp/python/${PY_VERSION}/${PY_ZIP}`;
const PY_SHA256 = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3';

const DESKTOP = path.resolve(__dirname, '..');
const ROOT = path.resolve(DESKTOP, '..');
const REQ = path.join(ROOT, 'requirements.txt');
const CACHE = path.join(DESKTOP, 'build-cache');
const OUT = path.join(DESKTOP, 'build', 'python');
const STAMP = path.join(OUT, '.pfa-bundle-stamp');
// `import site` 는 넣지 않는다: 넣으면 사용자 site-packages(%APPDATA%\Python)와 .pth 가 켜져 사용자 PC 의 패키지가 끼어든다.
// pywin32 의 .pth 가 하던 일(경로 추가, DLL 두 개 찾기)은 여기와 아래의 DLL 복사로 대신한다.
const PTH = ['python312.zip', '.', '..\\pfa\\core', '..\\pfa\\backend', 'Lib\\site-packages',
  'Lib\\site-packages\\win32', 'Lib\\site-packages\\win32\\lib', 'Lib\\site-packages\\pythonwin', ''].join('\r\n');
// requirements.txt 의 이름 → import 이름(시험용)
const IMPORTS = ['fastapi', 'starlette', 'httpx', 'uvicorn', 'telethon', 'yaml', 'keyring', 'qrcode', 'PIL', 'kiwipiepy', 'kiwipiepy_model', 'mcp'];

function sha256(file) { return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'); }

function download(url, dest, redirects = 5) {
  return new Promise((resolve, reject) => {
    https.get(url, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location && redirects > 0) {
        res.resume();
        return resolve(download(new URL(res.headers.location, url).href, dest, redirects - 1));
      }
      if (res.statusCode !== 200) { res.resume(); return reject(new Error(`${url} → HTTP ${res.statusCode}`)); }
      const tmp = dest + '.part';
      const f = fs.createWriteStream(tmp);
      res.pipe(f);
      f.on('finish', () => f.close(() => { fs.renameSync(tmp, dest); resolve(); }));
      f.on('error', reject);
    }).on('error', reject);
  });
}

function hostPython() {
  const cands = [];
  if (process.env.PFA_PYTHON) cands.push([process.env.PFA_PYTHON, []]);
  cands.push([path.join(os.homedir(), 'anaconda3', 'envs', 'pfa', 'python.exe'), []]);
  cands.push(['py', ['-3.12']]);
  cands.push(['python', []]);
  for (const [exe, pre] of cands) {
    if (path.isAbsolute(exe) && !fs.existsSync(exe)) continue;
    const r = spawnSync(exe, [...pre, '-m', 'pip', '--version'], { encoding: 'utf8', windowsHide: true });
    if (r.status === 0) return [exe, pre];
  }
  throw new Error('pip 이 있는 Python 을 찾지 못했습니다. PFA_PYTHON 에 python.exe 경로를 지정하세요(빌드하는 PC 에만 필요).');
}

function cleanEnv() {
  const env = { ...process.env };
  for (const k of ['PYTHONPATH', 'PYTHONHOME', 'PYTHONUSERBASE', 'PIP_REQUIRE_VIRTUALENV', 'PIP_TARGET', 'PIP_USER']) delete env[k];
  return env;
}

async function main() {
  const force = process.argv.includes('--force');
  const want = crypto.createHash('sha256').update([PY_VERSION, PY_SHA256, PTH, fs.readFileSync(REQ, 'utf8')].join('\n--\n')).digest('hex');
  if (!force && fs.existsSync(STAMP) && fs.readFileSync(STAMP, 'utf8').trim() === want && fs.existsSync(path.join(OUT, 'python.exe'))) {
    console.log(`[prepare-python] 최신: ${OUT}`);
    return;
  }
  const t0 = Date.now();
  fs.mkdirSync(CACHE, { recursive: true });
  const zip = path.join(CACHE, PY_ZIP);
  if (!fs.existsSync(zip)) { console.log(`[prepare-python] 내려받기 ${PY_URL}`); await download(PY_URL, zip); }
  const got = sha256(zip);
  if (got !== PY_SHA256) { fs.rmSync(zip, { force: true }); throw new Error(`${PY_ZIP} sha256 불일치: ${got}`); }

  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', 'Expand-Archive -LiteralPath $env:PFA_ZIP -DestinationPath $env:PFA_OUT -Force'],
    { windowsHide: true, env: { ...process.env, PFA_ZIP: zip, PFA_OUT: OUT } });
  fs.writeFileSync(path.join(OUT, 'python312._pth'), PTH);

  const [py, pre] = hostPython();
  const site = path.join(OUT, 'Lib', 'site-packages');
  fs.mkdirSync(site, { recursive: true });
  console.log(`[prepare-python] 패키지 설치(${REQ}) — pip: ${py}`);
  // 휠을 먼저 모은다: PyPI 에 소스 배포만 있는 순수 파이썬 패키지(kiwipiepy_model, pyaes 등)는 빌드하는 PC 의 Python 이 휠로 만든다.
  // 그래서 빌드하는 Python 은 3.12·Windows x64(묶음과 같은 ABI)여야 한다(아래에서 확인).
  const abi = spawnSync(py, [...pre, '-c', 'import sys,struct;print(sys.version_info[:2],struct.calcsize("P")*8)'], { encoding: 'utf8', windowsHide: true }).stdout.trim();
  if (abi !== '(3, 12) 64') throw new Error(`빌드하는 Python 은 3.12 64비트여야 합니다(지금 ${abi}): ${py}`);
  const wheels = path.join(CACHE, 'wheels');
  fs.rmSync(wheels, { recursive: true, force: true });
  const opts = { stdio: 'inherit', windowsHide: true, env: cleanEnv() };
  const pip = [...pre, '-m', 'pip'];
  const flags = ['--disable-pip-version-check', '--no-input'];
  execFileSync(py, [...pip, 'wheel', ...flags, '-r', REQ, '-w', wheels], opts);
  execFileSync(py, [...pip, 'install', ...flags, '--no-compile', '--no-index', '--find-links', wheels, '--target', site, '-r', REQ], opts);
  for (const dll of ['pywintypes312.dll', 'pythoncom312.dll']) fs.copyFileSync(path.join(site, 'pywin32_system32', dll), path.join(OUT, dll));
  fs.rmSync(path.join(site, 'PyWin32.chm'), { force: true });
  fs.rmSync(path.join(site, 'bin'), { recursive: true, force: true }); // 실행 스크립트(절대 경로가 박힘)는 쓰지 않는다

  // 묶음 python 이 환경 변수·사용자 패키지에 끌려가지 않는지까지 같이 본다
  const probe = `import sys, ${IMPORTS.join(', ')}, win32api, pywintypes\nprint('site' in sys.modules)`;
  const r = spawnSync(path.join(OUT, 'python.exe'), ['-c', probe], {
    encoding: 'utf8', windowsHide: true, cwd: os.tmpdir(), env: { ...cleanEnv(), PYTHONPATH: os.tmpdir(), PYTHONHOME: os.tmpdir() },
  });
  if (r.status !== 0) throw new Error(`묶음 Python 의 import 시험 실패:\n${r.stdout}${r.stderr}`);
  if (r.stdout.trim() !== 'False') throw new Error('묶음 Python 이 site 를 불러왔습니다(사용자 패키지가 끼어들 수 있음)');
  console.log('[prepare-python] import 시험 통과 (site 안 불러옴)');
  fs.writeFileSync(STAMP, want + '\n');
  console.log(`[prepare-python] 끝 ${((Date.now() - t0) / 1000).toFixed(0)}초: ${OUT}`);
}

main().catch((e) => { console.error(`[prepare-python] 실패: ${e.message}`); process.exit(1); });
