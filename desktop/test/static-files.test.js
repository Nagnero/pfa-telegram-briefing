// pfa://app/ 파일 찾기 규칙 시험 (Electron 없이). 실행: npm run test:node
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { resolveStatic, CSP } = require('../static-files');

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pfa-static-'));
fs.mkdirSync(path.join(dir, 'assets'));
fs.writeFileSync(path.join(dir, 'index.html'), '<!doctype html>');
fs.writeFileSync(path.join(dir, 'assets', 'a.js'), '1');
fs.writeFileSync(path.join(dir, 'assets', 'a.exe'), '1');
fs.writeFileSync(path.join(os.tmpdir(), 'pfa-static-secret.txt'), 'x');
test.after(() => { fs.rmSync(dir, { recursive: true, force: true }); fs.rmSync(path.join(os.tmpdir(), 'pfa-static-secret.txt'), { force: true }); });

test('/ 는 index.html, CSP 와 종류가 붙는다', () => {
  const r = resolveStatic(dir, '/');
  assert.equal(r.status, 200);
  assert.equal(r.file, path.join(dir, 'index.html'));
  assert.match(r.headers['Content-Type'], /^text\/html/);
  assert.equal(r.headers['Content-Security-Policy'], CSP);
});

test('스크립트는 모듈로 읽힐 수 있는 종류로 내보낸다', () => {
  const r = resolveStatic(dir, '/assets/a.js');
  assert.equal(r.status, 200);
  assert.match(r.headers['Content-Type'], /^text\/javascript/);
});

test('폴더 밖은 내보내지 않는다', () => {
  for (const p of ['/../pfa-static-secret.txt', '/%2e%2e/pfa-static-secret.txt', '/assets/../../pfa-static-secret.txt', '/..%5cpfa-static-secret.txt']) {
    assert.equal(resolveStatic(dir, p).status, 404, p);
  }
});

test('없는 파일·폴더·모르는 종류·깨진 주소', () => {
  assert.equal(resolveStatic(dir, '/nope.js').status, 404);
  assert.equal(resolveStatic(dir, '/assets').status, 404);
  assert.equal(resolveStatic(dir, '/assets/a.exe').status, 404);
  assert.equal(resolveStatic(dir, '/favicon.ico').status, 204);
  assert.equal(resolveStatic(dir, '/%E0%A4%A').status, 400);
});

test('CSP 는 인라인 스크립트와 바깥 주소를 허용하지 않는다', () => {
  assert.ok(!/unsafe-inline|unsafe-eval|https?:|\*/.test(CSP), CSP);
  assert.match(CSP, /script-src 'self'/);
});
