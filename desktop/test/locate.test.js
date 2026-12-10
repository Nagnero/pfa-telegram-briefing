const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { layout } = require('../locate');

test('설치된 앱: 묶음 안의 Python, PFA_PYTHON 은 무시', () => {
  const l = layout({ packaged: true, resourcesPath: 'C:\A\resources', devRoot: 'X', env: { PFA_PYTHON: 'D:\other\python.exe' }, home: 'C:\U' });
  assert.equal(l.kind, 'installed');
  assert.equal(l.python, path.join('C:\A\resources', 'python', 'python.exe'));
  assert.equal(l.bridgeScript, path.join('C:\A\resources', 'pfa', 'backend', 'bridge.py'));
  assert.match(l.missingDetail(l.python), /다시 설치/);
});

test('개발 실행: PFA_PYTHON 이 먼저, 없으면 conda 환경 pfa', () => {
  const a = layout({ packaged: false, devRoot: 'R', env: { PFA_PYTHON: 'D:\p\python.exe' }, home: 'C:\U' });
  assert.equal(a.python, 'D:\p\python.exe');
  const b = layout({ packaged: false, devRoot: 'R', env: {}, home: 'C:\U' });
  assert.equal(b.python, path.join('C:\U', 'anaconda3', 'envs', 'pfa', 'python.exe'));
  assert.equal(b.bridgeScript, path.join('R', 'backend', 'bridge.py'));
  assert.match(b.missingDetail(b.python), /PFA_PYTHON/);
});
