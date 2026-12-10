// Electron 없이 BridgeClient ↔ bridge.py 실제 통신을 시험한다.
// 실행: cd desktop && npm test   (PFA_PYTHON 이 없으면 conda env pfa 의 python 사용)
// 뒤쪽 시험은 bridge.py 대신 가짜 Python 스크립트로 시간 초과·중간 종료·잘못된 줄·하위 프로그램 정리를 재현한다.
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { BridgeClient } = require('../bridge-client');

const ROOT = path.resolve(__dirname, '..', '..');
const python = process.env.PFA_PYTHON || path.join(os.homedir(), 'anaconda3', 'envs', 'pfa', 'python.exe');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pfa-bridge-test-'));
test.after(() => fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }));

function client(script = path.join(ROOT, 'backend', 'bridge.py'), timeoutMs = 60_000) {
  return new BridgeClient({
    python,
    script,
    cwd: ROOT,
    env: { PFA_DATA_DIR: tmp, PFA_KEYRING_SERVICE: 'PFA-bridge-test',
           PFA_INTERESTS_PATH: path.join(tmp, 'interests.yaml') },
    timeoutMs,
  });
}

function waitReady(c) {
  return new Promise((resolve, reject) => {
    c.once('ready', resolve);
    c.once('exit', (e) => reject(new Error('bridge exited: ' + e.stderrTail)));
    c.start();
  });
}

let fakeN = 0;
function fake(body) {
  const file = path.join(tmp, `fake${++fakeN}.py`);
  fs.writeFileSync(file, `import json, os, subprocess, sys, time\n${body}\n`);
  return client(file, 2_000);
}

const READY = 'print(json.dumps({"event": "ready"}), flush=True)';
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch { return false; } };

async function gone(pid, ms = 5000) {
  const end = Date.now() + ms;
  while (alive(pid) && Date.now() < end) await new Promise((r) => setTimeout(r, 100));
  return !alive(pid);
}

test('ready, 요청-응답 짝짓기, 동시 요청, 오류 전달, 종료', { timeout: 120_000 }, async (t) => {
  const c = client();
  t.after(() => { if (!c.exited) return c.stop(); }); // 단언이 실패해도 bridge.py 가 남아 시험이 끝나지 않는 일이 없게
  await waitReady(c);

  const st = await c.request('GET', '/api/state');
  assert.strictEqual(st.status, 200);
  assert.strictEqual(st.data.has_keys, false);

  // 동시 요청이 각자 자기 응답을 받는지
  const [a, b, d] = await Promise.all([
    c.request('GET', '/api/state'),
    c.request('GET', '/api/interests'),
    c.request('POST', '/api/keys', { api_id: 'abc', api_hash: 'zz' }),
  ]);
  assert.strictEqual(a.status, 200);
  assert.ok(Array.isArray(b.data.macro));
  assert.strictEqual(d.status, 400);
  assert.ok(typeof d.data.error === 'string' && d.data.error.length > 0);

  // 관심사 저장 후 다시 읽기(매크로는 선택지 이름으로 맞춰 저장된다: 미국 금리 → 미국 기준금리 + 미 국채 10년)
  const body = { macro: ['미국 금리'], sectors: ['반도체'], stocks: [], briefing_items: 7 };
  assert.strictEqual((await c.request('POST', '/api/interests', body)).status, 200);
  const back = await c.request('GET', '/api/interests');
  assert.deepStrictEqual(back.data.macro, ['미국 기준금리', '미 국채 10년']);
  assert.strictEqual(back.data.briefing_items, 7);

  // /api/ 밖 경로는 거부
  assert.strictEqual((await c.request('GET', '/static/app.js')).status, 400);

  const exited = new Promise((r) => c.once('exit', r));
  await c.stop();
  await exited;
  assert.ok(c.exited);
});

test('응답이 없으면 시간 초과로 실패하고 대기 목록에서 빠진다', { timeout: 30_000 }, async () => {
  const c = fake(`${READY}\nfor _ in sys.stdin: pass`);
  await waitReady(c);
  await assert.rejects(c.request('GET', '/api/state'), /시간이 초과/);
  assert.strictEqual(c.pending.size, 0);
  await c.stop();
});

test('Python이 도중에 죽으면 기다리던 요청이 모두 실패하고 이후 요청도 바로 실패한다', { timeout: 30_000 }, async () => {
  const c = fake(`${READY}\nsys.stdin.readline(); time.sleep(0.3); os._exit(3)`);
  await waitReady(c);
  const started = Date.now();
  const results = await Promise.allSettled([1, 2, 3].map(() => c.request('GET', '/api/state')));
  assert.ok(results.every((r) => r.status === 'rejected' && /종료/.test(r.reason.message)));
  assert.ok(Date.now() - started < 1_500, '시간 초과(2초)까지 기다리지 않아야 한다');
  await assert.rejects(c.request('GET', '/api/state'), /실행 중이 아닙니다/);
});

test('통신 줄이 아닌 출력은 무시하고, 아주 긴 줄도 받는다', { timeout: 30_000 }, async () => {
  const c = fake(`${READY}
for raw in sys.stdin:
    req = json.loads(raw)
    for junk in ["garbage", "{not json", "null", "42", '"text"', "[1]", json.dumps({"id": 9999, "status": 200})]:
        print(junk, flush=True)
    print(json.dumps({"id": req["id"], "status": 200, "data": {"text": "가😀" * 2_000_000}}, ensure_ascii=False), flush=True)`);
  await waitReady(c);
  const r = await c.request('GET', '/api/x');
  assert.strictEqual(r.status, 200);
  assert.strictEqual(r.data.text, '가😀'.repeat(2_000_000));
  await c.stop();
});

test('stop()은 Python 아래에 떠 있는 하위 프로그램(claude -p 등)까지 끝낸다', { timeout: 30_000 }, async () => {
  const pidFile = path.join(tmp, 'grandchild.pid');
  const c = fake(`p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open(${JSON.stringify(pidFile)}, "w").write(str(p.pid))
${READY}
time.sleep(120)`);
  await waitReady(c);
  const grandchild = Number(fs.readFileSync(pidFile, 'utf8'));
  assert.ok(alive(grandchild));
  await c.stop();
  assert.ok(await gone(grandchild), '하위 프로그램이 남아 있다');
  assert.ok(await gone(c.proc.pid), 'Python이 남아 있다');
});
