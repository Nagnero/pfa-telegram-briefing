// 창 단축키(shortcuts.js): 기본 메뉴 없이 남길 키와 막을 키
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { shortcutAction, nextZoom } = require('../shortcuts');

const k = (key, mods = {}) => ({ type: 'keyDown', key, code: mods.code || '', control: !!mods.ctrl, shift: !!mods.shift, alt: !!mods.alt, meta: false });

test('확대·축소·원래 크기는 남긴다', () => {
  assert.equal(shortcutAction(k('=', { ctrl: true, code: 'Equal' })), 'zoomIn');
  assert.equal(shortcutAction(k('+', { ctrl: true, shift: true, code: 'Equal' })), 'zoomIn');
  assert.equal(shortcutAction(k('-', { ctrl: true, code: 'Minus' })), 'zoomOut');
  assert.equal(shortcutAction(k('0', { ctrl: true, code: 'Digit0' })), 'zoomReset');
  assert.equal(shortcutAction(k('+', { ctrl: true, code: 'NumpadAdd' })), 'zoomIn');
});

test('Ctrl+W·Ctrl+R·F5·개발자 도구는 개발 모드가 아니면 아무 일도 하지 않는다', () => {
  for (const input of [k('w', { ctrl: true, code: 'KeyW' }), k('r', { ctrl: true, code: 'KeyR' }), k('F5'),
    k('I', { ctrl: true, shift: true, code: 'KeyI' }), k('F12'), k('Alt', { alt: true })]) {
    assert.equal(shortcutAction(input, false), null, JSON.stringify(input));
  }
});

test('개발 모드(PFA_DEV=1)에서만 다시 읽기·개발자 도구', () => {
  assert.equal(shortcutAction(k('r', { ctrl: true, code: 'KeyR' }), true), 'reload');
  assert.equal(shortcutAction(k('F5'), true), 'reload');
  assert.equal(shortcutAction(k('I', { ctrl: true, shift: true, code: 'KeyI' }), true), 'devtools');
  assert.equal(shortcutAction(k('w', { ctrl: true, code: 'KeyW' }), true), null);
});

test('복사·붙여넣기·전체 선택·실행 취소는 건드리지 않는다(입력칸이 처리)', () => {
  for (const c of ['c', 'v', 'x', 'a', 'z', 'y']) assert.equal(shortcutAction(k(c, { ctrl: true, code: `Key${c.toUpperCase()}` }), true), null);
  assert.equal(shortcutAction({ ...k('=', { ctrl: true }), type: 'keyUp' }), null);
});

test('확대 단계는 -3~3 안에서 0.5씩', () => {
  assert.equal(nextZoom(0, 'zoomIn'), 0.5);
  assert.equal(nextZoom(3, 'zoomIn'), 3);
  assert.equal(nextZoom(-3, 'zoomOut'), -3);
  assert.equal(nextZoom(2, 'zoomReset'), 0);
});

test('main.js 가 기본 메뉴를 없애고 autoHideMenuBar 를 쓰지 않는다', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
  assert.match(src, /Menu\.setApplicationMenu\(null\)/);
  assert.doesNotMatch(src, /autoHideMenuBar/);
  assert.match(src, /before-input-event/);
});
