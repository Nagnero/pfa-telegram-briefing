// E2E 공용 도구의 안전장치: 시험이 실제 작업 스케줄러 작업(PFA-collector)을 만들지 않게 하는 환경변수.
const test = require('node:test');
const assert = require('node:assert/strict');
const L = require('./e2e/lib');

test('isolatedEnv 는 가짜 작업 등록기와 시험 표시를 켠다', () => {
  const env = L.isolatedEnv('C:\tmp\pfa-x');
  assert.equal(env.PFA_TASKJOB, 'fake');
  assert.equal(env.PFA_TEST_RUN, '1');
  assert.equal(L.assertFakeTaskjob(env), env);
});

test('가짜 등록기 장치가 빠지면 assertFakeTaskjob 이 멈춘다', () => {
  const env = L.isolatedEnv('C:\tmp\pfa-x');
  assert.throws(() => L.assertFakeTaskjob({ ...env, PFA_TASKJOB: undefined }), /PFA-collector/);
  assert.throws(() => L.assertFakeTaskjob({ ...env, PFA_TEST_RUN: undefined }), /PFA-collector/);
  assert.throws(() => L.assertFakeTaskjob({ PFA_DATA_DIR: 'x' }), /PFA-collector/);
});
