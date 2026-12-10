// Python 연결부(backend/bridge.py)를 자식 프로그램으로 켜고, 한 줄 JSON으로 요청·응답을 짝지어 주는 중계기.
// Electron 없이도 시험할 수 있게 main.js와 분리했다(test/bridge-client.test.js).
const { spawn, execFile } = require('node:child_process');
const { EventEmitter } = require('node:events');
const readline = require('node:readline');

const DEFAULT_TIMEOUT_MS = 15 * 60 * 1000; // 측정·브리핑 초안 같은 긴 요청도 있어서 넉넉하게

class BridgeClient extends EventEmitter {
  /**
   * @param {{python: string, script: string, env?: object, cwd?: string, timeoutMs?: number}} opts
   */
  constructor(opts) {
    super();
    this.opts = opts;
    this.proc = null;
    this.nextId = 1;
    this.pending = new Map(); // id -> {resolve, reject, timer}
    this.ready = false;
    this.exited = false;
    this.stderrTail = '';
  }

  start() {
    const { python, script, env, cwd } = this.opts;
    this.proc = spawn(python, ['-u', script], {
      cwd,
      env: { ...process.env, ...env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true, // 검은 콘솔 창을 띄우지 않는다
    });
    this.proc.on('error', (err) => this._fail(err));
    this.proc.on('exit', (code, signal) => {
      this.exited = true;
      const err = new Error(`Python 연결부가 종료되었습니다 (code=${code}, signal=${signal})`);
      for (const [, p] of this.pending) { clearTimeout(p.timer); p.reject(err); }
      this.pending.clear();
      this.emit('exit', { code, signal, stderrTail: this.stderrTail });
    });
    this.proc.stderr.setEncoding('utf8');
    this.proc.stderr.on('data', (chunk) => {
      this.stderrTail = (this.stderrTail + chunk).slice(-4000);
    });
    const rl = readline.createInterface({ input: this.proc.stdout });
    rl.on('line', (line) => this._onLine(line));
  }

  _onLine(line) {
    let msg;
    try { msg = JSON.parse(line); } catch { return; } // 통신 줄이 아니면 무시
    if (!msg || typeof msg !== 'object') return; // "null"·숫자처럼 JSON이지만 통신 줄이 아닌 것도 무시
    if (msg.event === 'ready') {
      this.ready = true;
      this.emit('ready');
      return;
    }
    if (msg.event) { this.emit('event', msg); return; }
    const p = this.pending.get(msg.id);
    if (!p) return;
    clearTimeout(p.timer);
    this.pending.delete(msg.id);
    p.resolve({ status: msg.status, data: msg.data });
  }

  _fail(err) {
    this.emit('failed', err);
  }

  /** @returns {Promise<{status:number, data:any}>} */
  request(method, path, body) {
    if (!this.proc || this.exited) return Promise.reject(new Error('Python 연결부가 실행 중이 아닙니다'));
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error('응답 시간이 초과되었습니다'));
      }, this.opts.timeoutMs || DEFAULT_TIMEOUT_MS);
      this.pending.set(id, { resolve, reject, timer });
      this.proc.stdin.write(JSON.stringify({ id, method, path, body: body ?? null }) + '\n');
    });
  }

  /** Python과 그 하위 프로그램(claude·codex 호출)까지 모두 종료한다. */
  stop() {
    return new Promise((resolve) => {
      if (!this.proc || this.exited) return resolve();
      try { this.proc.stdin.end(); } catch { /* 이미 닫힘 */ }
      const pid = this.proc.pid;
      if (process.platform === 'win32') {
        execFile('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true }, () => resolve());
      } else {
        try { process.kill(-pid, 'SIGTERM'); } catch { try { this.proc.kill('SIGTERM'); } catch { /* 무시 */ } }
        resolve();
      }
    });
  }
}

module.exports = { BridgeClient };
