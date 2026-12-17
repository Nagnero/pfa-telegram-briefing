// --open=<대상> 인자 해석 시험 (Electron 없이). 실행: npm run test:node
const test = require('node:test');
const assert = require('node:assert/strict');
const { TARGETS, openHash } = require('../open-arg');

test('허용한 값은 각각 정해진 화면 주소', () => {
  assert.deepEqual(Object.keys(TARGETS).sort(), ['ai', 'brief', 'briefing', 'channels', 'interests', 'notify', 'telegram']);
  assert.equal(openHash(['PFA.exe', '--open=briefing']), '#/briefing');
  assert.equal(openHash(['PFA.exe', '--open=telegram']), '#/settings/telegram');
  assert.equal(openHash(['PFA.exe', '--open=channels']), '#/channels');
  assert.equal(openHash(['PFA.exe', '--open=interests']), '#/settings/interests');
  assert.equal(openHash(['PFA.exe', '--open=brief']), '#/settings/brief');
  assert.equal(openHash(['PFA.exe', '--open=notify']), '#/settings/notify');
  assert.equal(openHash(['PFA.exe', '--open=ai']), '#/settings/ai');
});

test('허용 목록 밖·모양이 다른 값은 무시', () => {
  for (const v of ['--open=', '--open=display', '--open=AI', '--open=ai ', '--open=ai/../x', '--open=toString',
    '--open=__proto__', '--open=#/settings/ai', '--open=javascript:1', '--open', '--open ai', 'open=ai', '-open=ai']) {
    assert.equal(openHash(['PFA.exe', v]), null, v);
  }
});

test('인자가 없거나 배열이 아니면 null, 여러 개면 마지막 것', () => {
  assert.equal(openHash([]), null);
  assert.equal(openHash(['PFA.exe', '--other=1']), null);
  assert.equal(openHash(undefined), null);
  assert.equal(openHash('--open=ai'), null);
  assert.equal(openHash(['--open=ai', '--open=notify']), '#/settings/notify');
  assert.equal(openHash(['--open=ai', '--open=bogus']), null);
  assert.equal(openHash(['--open=ai', 7, null]), '#/settings/ai');
});
