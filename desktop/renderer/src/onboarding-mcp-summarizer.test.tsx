// S1-앱: 요약 담당을 첫 설정에서 고르기, 첫 설정 중 밖에서 바뀐 값, 수집기 상태 줄, 요약 대기 머리말.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { App } from './App';
import type { AppState, Channel, CollectorState, Interests, LlmSettings, Provider } from './api/types';
import { collectorText } from './lib/collector';
import { Onboarding } from './onboarding/Onboarding';
import { AiStep } from './onboarding/AiStep';
import { InterestsStep } from './onboarding/InterestsStep';
import { Shell } from './shell/Shell';
import { BRIEF, briefings, COLLECT_DONE, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const ONB: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 2 };
const READY: AppState = { ...ONB, onboarded: true, collect: 'done' };
const SETTINGS: LlmSettings = { order: ['claude', 'codex'], models: {}, enabled: { claude: true, codex: true } };
const prov = (id: string, logged_in: boolean): Provider => ({
  id, name: id === 'claude' ? 'Claude' : 'ChatGPT (Codex)', installed: true, version: '1.0', logged_in, account: null, login_expires_at: null,
  models: [{ id: 'sonnet', label: 'Sonnet' }], custom_model_allowed: true, test: null, install: { command: 'x', url: 'https://example.com' },
});
const NO_LOGIN = { 'GET /api/llm/providers': [prov('claude', false), prov('codex', false)], 'GET /api/llm/settings': SETTINGS, 'GET /api/llm/jobs': {} };
const SUM = (value: string) => ({ 'GET /api/settings/summarizer': { value, options: ['app', 'mcp'] } });
const ready = () => waitFor(() => expect((screen.getByRole('radio', { name: '앱' }) as HTMLButtonElement).disabled).toBe(false));
const focus = () => act(() => { window.dispatchEvent(new Event('focus')); });

beforeEach(() => { localStorage.clear(); window.location.hash = ''; });
afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; vi.useRealTimers(); });

describe('첫 설정의 요약 담당', () => {
  it('AI 로그인이 없으면 앱일 때 계속이 막히고, Claude 예약 작업을 고르면 열려서 같은 저장으로 넘어간다', async () => {
    let value = 'app';
    const api = mockBridge({
      ...NO_LOGIN,
      'GET /api/settings/summarizer': () => ({ value, options: ['app', 'mcp'] }),
      'POST /api/settings/summarizer': (b: unknown) => { value = (b as { value: string }).value; return { ok: true }; },
      'GET /api/settings/collector': { registered: true, last: null },
    });
    const onDone = vi.fn();
    renderWithQuery(<AiStep onDone={onDone} />);
    const next = await screen.findByRole('button', { name: '계속' }) as HTMLButtonElement;
    await ready();
    expect(next.disabled).toBe(true);
    expect(screen.getByRole('radio', { name: '앱' }).getAttribute('aria-checked')).toBe('true');
    fireEvent.click(screen.getByRole('radio', { name: 'Claude 예약 작업' }));
    expect(next.disabled).toBe(false);
    fireEvent.click(next);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(api).toHaveBeenCalledWith('POST', '/api/settings/summarizer', { value: 'mcp' });
  });

  it('작업 스케줄러 등록이 실패하면 그 줄에 오류가 남고 계속은 다시 막힌다', async () => {
    mockBridge({ ...NO_LOGIN, ...SUM('app'), 'POST /api/settings/summarizer': { status: 500, data: { error: '작업 등록 실패' } } });
    const onDone = vi.fn();
    renderWithQuery(<AiStep onDone={onDone} />);
    await ready();
    fireEvent.click(screen.getByRole('radio', { name: 'Claude 예약 작업' }));
    expect((await screen.findByRole('alert')).textContent).toBe('작업 등록 실패');
    await waitFor(() => expect(screen.getByRole('radio', { name: '앱' }).getAttribute('aria-checked')).toBe('true'));
    expect((screen.getByRole('button', { name: '계속' }) as HTMLButtonElement).disabled).toBe(true);
    expect(onDone).not.toHaveBeenCalled();
  });

  it('로그인된 AI 가 있으면 요약 담당과 관계없이 계속할 수 있다(앱 사용자의 동작은 그대로)', async () => {
    mockBridge({ ...NO_LOGIN, 'GET /api/llm/providers': [prov('claude', true)], ...SUM('app') });
    renderWithQuery(<AiStep onDone={() => {}} />);
    await ready();
    await screen.findByText('Claude');
    await waitFor(() => expect((screen.getByRole('button', { name: '계속' }) as HTMLButtonElement).disabled).toBe(false));
  });

  it('AI 로그인 없이 Claude 예약 작업으로 마법사 끝까지: 채널 → AI 연결 → 관심 → 시작', async () => {
    let value = 'app';
    let ints: Interests = { macro: [], sectors: [], stocks: [], briefing_items: 10 };
    const api = mockBridge({
      'GET /api/state': () => ({ ...ONB, interests_saved: false }),
      ...NO_LOGIN,
      'GET /api/settings/summarizer': () => ({ value, options: ['app', 'mcp'] }),
      'POST /api/settings/summarizer': (b: unknown) => { value = (b as { value: string }).value; return { ok: true }; },
      'GET /api/interests': () => ints, 'GET /api/interests/options': OPTIONS,
      'POST /api/interests': (b: unknown) => { ints = b as Interests; return { ok: true }; },
      'GET /api/collect/status': { ...COLLECT_DONE, state: 'idle' }, 'GET /api/briefings': briefings(), 'POST /api/app/open': { ok: true },
    });
    renderWithQuery(<App />);
    expect(await screen.findByRole('heading', { name: 'AI 연결' })).toBeTruthy();
    await ready();
    fireEvent.click(screen.getByRole('radio', { name: 'Claude 예약 작업' }));
    fireEvent.click(screen.getByRole('button', { name: '계속' }));
    expect(await screen.findByRole('heading', { name: '관심' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '시작' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/app/open', null));
    expect(value).toBe('mcp');
    expect(api.mock.calls.some((c) => String(c[1]).includes('/api/llm/') && c[0] === 'POST')).toBe(false); // 로그인·시험 요청 없음
  });
});

describe('첫 설정 중 밖에서 바뀐 값', () => {
  const CH = (sel: number[]): Channel[] => [1, 2, 3].map((id) => ({ id, title: `채널${id} 리서치`, username: null, selected: sel.includes(id), participants: 1000 * id }));

  it('채널 선택이 밖에서 바뀌면 창이 앞에 올 때 보이고, 단계는 저절로 넘어가지 않는다', async () => {
    let sel = [1];
    const api = mockBridge({ 'GET /api/channels': () => CH(sel), 'GET /api/state': { ...ONB, channels_selected: 1 } });
    renderWithQuery(<Onboarding state={{ ...ONB, channels_selected: 0 }} reached="channels" onAiDone={() => {}} onFinish={() => {}} />);
    await screen.findByText('구독 3곳');
    const box = (n: number) => screen.getByRole('checkbox', { name: `채널${n} 리서치` }) as HTMLInputElement;
    expect(box(1).checked).toBe(true);
    expect(box(3).checked).toBe(false);
    sel = [1, 3];
    focus();
    await waitFor(() => expect(box(3).checked).toBe(true));
    expect(screen.getByRole('heading', { name: '읽을 채널 고르기' })).toBeTruthy();
    expect(api.mock.calls.some((c) => c[1] === '/api/state')).toBe(false);
  });

  it('채널 선택을 고치던 중이면 밖에서 바뀐 값이 덮지 않는다', async () => {
    let sel = [1];
    mockBridge({ 'GET /api/channels': () => CH(sel) });
    renderWithQuery(<Onboarding state={{ ...ONB, channels_selected: 0 }} reached="channels" onAiDone={() => {}} onFinish={() => {}} />);
    await screen.findByText('구독 3곳');
    const box = (n: number) => screen.getByRole('checkbox', { name: `채널${n} 리서치` }) as HTMLInputElement;
    fireEvent.click(box(2));
    sel = [3];
    focus();
    await new Promise((r) => setTimeout(r, 80));
    expect(box(1).checked).toBe(true);
    expect(box(2).checked).toBe(true);
    expect(box(3).checked).toBe(false);
  });

  it('관심 종목이 밖에서 바뀌면 보이고, 입력하던 칸은 지워지지 않는다', async () => {
    let ints: Interests = { macro: [], sectors: [], stocks: ['삼성전자'], briefing_items: 10 };
    mockBridge({ 'GET /api/interests': () => ints, 'GET /api/interests/options': OPTIONS, 'GET /api/state': ONB });
    renderWithQuery(<Onboarding state={ONB} reached="interests" onAiDone={() => {}} onFinish={() => {}} />);
    expect(await screen.findByText('삼성전자')).toBeTruthy();
    ints = { ...ints, stocks: ['삼성전자', 'SK하이닉스'] };
    focus();
    expect(await screen.findByText('SK하이닉스')).toBeTruthy();
    expect(screen.getByRole('heading', { name: '관심' })).toBeTruthy();
    // 사용자가 종목 칸을 고쳤으면(삭제) 그 칸은 밖의 값이 덮지 않는다
    cleanup();
    ints = { macro: [], sectors: [], stocks: ['삼성전자'], briefing_items: 10 };
    mockBridge({ 'GET /api/interests': () => ints, 'GET /api/interests/options': OPTIONS });
    renderWithQuery(<InterestsStep onFinish={() => {}} />);
    await screen.findByText('삼성전자');
    const input = document.querySelector('#int-stocks') as HTMLInputElement;
    fireEvent.change(input, { target: { value: '카카오' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await screen.findByText('카카오');
    ints = { ...ints, stocks: ['삼성전자', 'SK하이닉스'] };
    focus();
    await new Promise((r) => setTimeout(r, 80));
    expect(screen.queryByText('SK하이닉스')).toBeNull();
    expect(screen.getByText('카카오')).toBeTruthy();
  });

  it('첫 설정이 안 끝났으면 --open 으로 주소가 #/settings/ai 여도 마법사의 지금 단계가 보인다', async () => {
    mockBridge({ 'GET /api/state': { ...ONB, channels_selected: 0 }, 'GET /api/channels': CH([]) });
    window.location.hash = '#/settings/ai';
    renderWithQuery(<App />);
    expect(await screen.findByRole('heading', { name: '읽을 채널 고르기' })).toBeTruthy();
    expect(document.querySelector('.app')).toBeNull();
    expect(document.querySelector('.ob[data-screen="channels"]')).toBeTruthy();
  });
});

describe('설정 > 브리핑의 수집기 줄', () => {
  const base = (sum: string, collector: CollectorState | { status: number; data: unknown }) => ({
    'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/briefings': briefings(),
    'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
    'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, ...SUM(sum), 'GET /api/notify': { hook: null, enabled: false, last: null },
    'GET /api/muted': { items: [] }, 'GET /api/interests/options': OPTIONS, 'GET /api/state': READY,
    'GET /api/diagnostics': { messages: 1, clusters: 1, db_bytes: 1, llm_24h: { calls: 0, failed: 0 }, runs: [] },
    'GET /api/interests': { macro: [], sectors: [], stocks: ['삼성전자'], briefing_items: 10 }, 'GET /api/settings/collector': collector,
  });
  const line = () => document.querySelector('#collector-state')?.textContent;

  it('요약 담당이 무엇이든 줄이 있고, 등록됨·마지막 결과가 상태값으로 보인다', async () => {
    window.location.hash = '#/settings/brief';
    mockBridge(base('app', { registered: false, last: null }));
    renderWithQuery(<Shell state={READY} />);
    await screen.findByText('요약 담당');
    await waitFor(() => expect(line()).toBe('등록 안 됨')); // 앱이 요약할 때도 수집기가 돈다(앱이 꺼져 있을 때)
    cleanup();

    mockBridge(base('app', { registered: true, last: { at: new Date().toISOString(), result: 'app_running', run_id: null } }));
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(line()).toMatch(/^등록됨 · 마지막 \d\d:\d\d 앱 실행 중$/));
    cleanup();

    mockBridge(base('mcp', { registered: true, last: { at: new Date().toISOString(), result: 'made', run_id: 3 } }));
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(line()).toMatch(/^등록됨 · 마지막 \d\d:\d\d 만듦$/));
    expect(screen.getByText('수집기')).toBeTruthy();
  });

  it('값 세 가지: 만듦 · 실패 · 등록 안 됨', () => {
    const at = '2026-12-10T22:00:05+00:00'; // 한국 시간 12-11 07:00
    const now = Date.parse('2026-12-10T23:00:00Z');
    expect(collectorText({ registered: true, last: { at, result: 'made', run_id: 1 } }, now)).toBe('등록됨 · 마지막 07:00 만듦');
    expect(collectorText({ registered: true, last: { at, result: 'failed', run_id: null } }, now)).toBe('등록됨 · 마지막 07:00 실패');
    expect(collectorText({ registered: false, last: { at, result: 'made', run_id: 1 } }, now)).toBe('등록 안 됨');
    expect(collectorText({ registered: true, last: null }, now)).toBe('등록됨 · 아직 안 돎');
    expect(collectorText({ registered: true, last: { at, result: 'made', run_id: 1 } }, Date.parse('2026-12-12T00:00:00Z'))).toBe('등록됨 · 마지막 12/11 07:00 만듦');
    expect(collectorText({ registered: null, last: null }, now)).toBe('확인 못 함');
  });

  it('화면에서 고르는 줄이 등록 실패 오류를 그 줄에 보이고 수집기 줄은 저장된 값 기준이다', async () => {
    window.location.hash = '#/settings/brief';
    mockBridge({ ...base('app', { registered: false, last: null }), 'POST /api/settings/summarizer': { status: 500, data: { error: '작업 등록 실패' } } });
    renderWithQuery(<Shell state={READY} />);
    fireEvent.click(await screen.findByRole('radio', { name: 'Claude 예약 작업' }));
    expect((await screen.findByRole('alert')).textContent).toBe('작업 등록 실패');
    await waitFor(() => expect(line()).toBe('등록 안 됨'));
  });
});

describe('브리핑 머리말의 요약 대기', () => {
  const RUNS = [{ id: 7, status: 'ready_degraded' as const, created_at: BRIEF.created_at, items: 3 }];
  const base = (stats: Record<string, unknown>, providers: Provider[]) => ({
    'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/briefings': briefings({ runs: RUNS }),
    'GET /api/briefings/7': { ...BRIEF, status: 'ready_degraded', backend: null, error: 'Claude 예약 작업의 요약을 기다리는 중', stats: { ...BRIEF.stats, ...stats } },
    'GET /api/briefings/7/chat': { messages: [], pending: false },
    'GET /api/llm/providers': providers, 'GET /api/llm/settings': SETTINGS,
  });
  const meta = () => document.querySelector('#brief-meta')!.textContent!;

  it('Claude 의 요약을 기다리는 브리핑은 요약 대기, 연결된 AI 가 없으면 다시 요약이 없다', async () => {
    mockBridge(base({ awaiting_summary: true }, [prov('claude', false)]));
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(meta()).toContain('요약 대기'));
    await new Promise((r) => setTimeout(r, 80));
    expect(meta()).not.toContain('요약 없음');
    expect(screen.queryByRole('button', { name: '다시 요약' })).toBeNull();
    expect(document.querySelector('#brief-error')).toBeNull();
  });

  it('연결된 AI 가 있으면 요약 대기에도 다시 요약이 보인다', async () => {
    mockBridge(base({ awaiting_summary: true }, [prov('claude', true)]));
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByRole('button', { name: '다시 요약' })).toBeTruthy();
    expect(meta()).toContain('요약 대기');
  });

  it('AI 실패로 요약이 없는 브리핑은 지금 그대로(요약 없음 + 다시 요약, AI 가 없어도 단추는 있다)', async () => {
    mockBridge({ ...base({}, []), 'GET /api/briefings/7': { ...BRIEF, status: 'ready_degraded', backend: null, error: '구독 사용 한도 도달' } });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#brief-degraded')?.textContent).toBe('요약 없음'));
    expect(await screen.findByText('구독 사용 한도 도달')).toBeTruthy();
    expect(screen.getByRole('button', { name: '다시 요약' })).toBeTruthy();
  });
});
