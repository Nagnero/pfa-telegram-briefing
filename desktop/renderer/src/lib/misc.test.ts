import { describe, expect, it } from 'vitest';
import type { Channel, LlmJob, LlmSettings, Provider } from '../api/types';
import { filterChannels, initialPick, looksEconomic } from './channels';
import { addTokens, fmtCount, meName } from './format';
import { anyRunning, finishedJobs, isReady, jobError, moveFirst, phaseOf, usableBackends, visibleProviders } from './llm';

const ch = (id: number, title: string, selected = false, username: string | null = null): Channel =>
  ({ id, title, username, selected, participants: null });

describe('채널 미리 고르기', () => {
  it('이름에 경제 낱말이 있으면 고른다', () => {
    expect(looksEconomic(ch(1, '여의도 리서치 요약'))).toBe(true);
    expect(looksEconomic(ch(2, '반도체 공부방'))).toBe(true);
    expect(looksEconomic(ch(3, 'x', false, 'macro_daily'))).toBe(true);
  });
  it('관계없는 채널과 가상자산 채널은 고르지 않는다', () => {
    expect(looksEconomic(ch(4, '동네 맛집 알림'))).toBe(false);
    expect(looksEconomic(ch(5, '코인 투자 새벽반'))).toBe(false);
  });
  it('저장된 선택이 있으면 그대로 두고 짐작하지 않는다', () => {
    expect(initialPick([ch(1, '증권 속보'), ch(2, '맛집', true)])).toEqual({ ids: [2], guessed: false });
  });
  it('저장된 선택이 없으면 경제 채널로 보이는 것', () => {
    expect(initialPick([ch(1, '증권 속보'), ch(2, '맛집')])).toEqual({ ids: [1], guessed: true });
    expect(initialPick([ch(2, '맛집')])).toEqual({ ids: [], guessed: false });
  });
  it('찾기는 이름과 주소를 본다', () => {
    const list = [ch(1, '증권 속보', false, 'sok'), ch(2, '맛집')];
    expect(filterChannels(list, 'SOK').map((c) => c.id)).toEqual([1]);
    expect(filterChannels(list, ' ')).toHaveLength(2);
  });
});

describe('표기', () => {
  it('구독자 수', () => {
    expect(fmtCount(830)).toBe('830'); expect(fmtCount(9400)).toBe('9,400');
    expect(fmtCount(41000)).toBe('4.1만'); expect(fmtCount(120000)).toBe('12만'); expect(fmtCount(null)).toBe('–');
  });
  it('계정 이름', () => {
    expect(meName({ name: '홍길동', username: 'a' })).toBe('홍길동');
    expect(meName({ name: null, username: 'a' })).toBe('@a'); expect(meName(null)).toBe('내 계정');
  });
  it('쉼표로 여러 개, 중복과 빈 것은 뺀다', () => {
    expect(addTokens(['삼성전자'], '삼성전자, 엔비디아 ,, ')).toEqual(['삼성전자', '엔비디아']);
  });
});

const prov = (id: string, p: Partial<Provider> = {}): Provider => ({
  id, name: id, installed: true, version: null, logged_in: true, account: null, login_expires_at: null, models: [], test: null, ...p,
});
const settings: LlmSettings = { order: ['codex', 'claude', 'ollama'], models: {}, enabled: { claude: true, codex: true, ollama: true } };

describe('AI 연결 판정', () => {
  const list = [prov('claude', { test: { ok: true, seconds: 1, error: null } }), prov('codex'), prov('ollama', { test: { ok: true, seconds: 1, error: null } })];
  it('로컬 모델은 숨기고 설정 순서대로', () => {
    expect(visibleProviders(list, settings).map((p) => p.id)).toEqual(['codex', 'claude']);
  });
  it('쓸 수 있는 AI: 켜져 있고 시험을 통과한 것만, 숨긴 것은 빼고', () => {
    expect(usableBackends(list, settings)).toEqual(['claude']);
    expect(usableBackends(list, { ...settings, enabled: { ...settings.enabled, claude: false } })).toEqual([]);
    expect(usableBackends(list, undefined)).toEqual([]);
  });
  it('단계 판정', () => {
    expect(phaseOf(prov('a', { installed: false }))).toBe('missing');
    expect(phaseOf(prov('a', { logged_in: false }))).toBe('signin');
    expect(phaseOf(prov('a'))).toBe('untested');
    expect(phaseOf(prov('a', { test: { ok: false, seconds: null, error: 'x' } }))).toBe('failed');
    expect(isReady(prov('a', { logged_in: false, test: { ok: true, seconds: 1, error: null } }))).toBe(false);
  });
  it('먼저 쓰기', () => expect(moveFirst(settings, 'claude').order).toEqual(['claude', 'codex', 'ollama']));
  const job = (state: LlmJob['state'], p: Partial<LlmJob> = {}): LlmJob =>
    ({ kind: 'login', state, url: null, error: null, hint: null, code_input: false, seconds: 1, ...p });
  it('로그인·설치 작업: 도는 것이 있으면 계속 묻고, 성공으로 끝난 것만 다시 확인한다', () => {
    const prev = { claude: { login: job('running'), install: null }, codex: { login: job('running'), install: job('running', { kind: 'install' }) } };
    expect(anyRunning(prev)).toBe(true);
    expect(anyRunning({ claude: { login: job('done'), install: null } })).toBe(false);
    const next = { claude: { login: job('done'), install: null }, codex: { login: job('cancelled'), install: job('done', { kind: 'install' }) } };
    expect(finishedJobs(prev, next)).toEqual(['claude', 'codex']);
    expect(finishedJobs(next, next)).toEqual([]); // 이미 끝난 것은 다시 세지 않는다
    // 실패로 끝난 설치도 다시 확인한다(실패해도 실행 파일이 남았을 수 있다). 실패한 로그인·취소한 설치는 아니다
    const failed = { claude: { login: job('failed'), install: null }, codex: { login: job('running'), install: job('failed', { kind: 'install' }) } };
    expect(finishedJobs(prev, failed)).toEqual(['codex']);
    expect(finishedJobs(prev, failed, true)).toEqual([]); // 실패한 설치 뒤에는 연결 시험을 저절로 돌리지 않는다
    expect(finishedJobs(prev, next, true)).toEqual(['claude', 'codex']);
    expect(finishedJobs(prev, { codex: { login: job('running'), install: job('cancelled', { kind: 'install' }) } })).toEqual([]);
  });
  it('화면에 남길 작업 오류: 실패·시간 초과만', () => {
    expect(jobError(job('timeout', { error: '10분 안에 끝나지 않아 멈췄습니다.' }))).toMatch(/10분/);
    expect(jobError(job('failed', { error: '설치 실패 (연결할 수 없습니다.)' }))).toMatch(/설치 실패/);
    expect(jobError(job('failed'))).toBeTruthy();
    expect(jobError(job('cancelled'))).toBeNull();
    expect(jobError(job('done'))).toBeNull();
    expect(jobError(null)).toBeNull();
  });
});
