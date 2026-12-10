import { beforeEach, describe, expect, it } from 'vitest';
import type { AppState } from '../api/types';
import { allowedView, loadProgress, resolveStage, saveProgress } from './stage';

const base: AppState = { has_keys: false, logged_in: false, me: null, channels_selected: 0, interests_saved: false, collect: 'idle', review_pending: false };
const st = (p: Partial<AppState>): AppState => ({ ...base, ...p });

describe('resolveStage: 새로고침·재실행 때 돌아갈 화면', () => {
  it('키가 없으면 키 받기', () => expect(resolveStage(base, 'done')).toBe('key'));
  it('키만 있으면 QR 로그인', () => expect(resolveStage(st({ has_keys: true }), 'none')).toBe('qr'));
  it('로그인했고 채널이 없으면 채널 고르기', () => {
    expect(resolveStage(st({ has_keys: true, logged_in: true }), 'none')).toBe('channels');
  });
  const ready = st({ has_keys: true, logged_in: true, channels_selected: 3 });
  it('채널까지 했으면 AI 연결', () => expect(resolveStage(ready, 'none')).toBe('ai'));
  it('AI 연결을 끝냈으면 관심 종목', () => expect(resolveStage(ready, 'ai')).toBe('interests'));
  it('관심사가 이미 저장돼 있으면 관심 종목 단계를 다시 묻지 않는다', () => {
    expect(resolveStage({ ...ready, interests_saved: true }, 'ai')).toBe('app');
  });
  it('첫 실행을 끝냈으면 앱', () => expect(resolveStage(ready, 'done')).toBe('app'));
  it('끝낸 뒤 로그인이 풀려도 앱 틀은 그대로(띠가 QR 로그인을 연다). 첫 실행 중이면 QR 화면', () => {
    expect(resolveStage({ ...ready, logged_in: false }, 'done')).toBe('app');
    expect(resolveStage({ ...ready, logged_in: false, onboarded: true }, 'none')).toBe('app');
    expect(resolveStage({ ...ready, logged_in: false }, 'ai')).toBe('qr');
    expect(resolveStage({ ...ready, logged_in: false, channels_selected: 0 }, 'done')).toBe('qr');
    expect(resolveStage(ready, 'done')).toBe('app');
  });
  it('키를 초기화하면 처음부터', () => expect(resolveStage(base, 'done')).toBe('key'));
});

describe('allowedView: 단계 잠금', () => {
  it('아직 못 간 단계는 열리지 않는다', () => {
    expect(allowedView('channels', 'qr')).toBe('qr');
    expect(allowedView('interests', 'ai')).toBe('ai');
  });
  it('지나온 단계로는 돌아갈 수 있다', () => {
    expect(allowedView('key', 'qr')).toBe('key');
    expect(allowedView('channels', 'ai')).toBe('channels');
  });
  it('고른 것이 없으면 지금 단계', () => expect(allowedView(null, 'ai')).toBe('ai'));
});

describe('진행 표시 저장', () => {
  beforeEach(() => localStorage.clear());
  it('없으면 none', () => expect(loadProgress()).toBe('none'));
  it('저장하고 읽는다', () => {
    saveProgress('ai'); expect(loadProgress()).toBe('ai');
    saveProgress('done'); expect(loadProgress()).toBe('done');
    saveProgress('none'); expect(loadProgress()).toBe('none');
  });
  it('모르는 값은 none', () => { localStorage.setItem('pfa.onboarding', '9'); expect(loadProgress()).toBe('none'); });
});
