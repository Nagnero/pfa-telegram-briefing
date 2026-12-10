// 설정 > 관심을 바꾼 직후 항목 수를 바꾸는 순서들(E2E interests.settings-autosave 가 가끔 떨어지던 순서).
// 화면 쪽 순서(매크로 저장 응답 전·후, 직접 입력칸 blur, 상태 다시 읽기)로는 항목 수가 사라지지 않는다.
// 사라지는 순서는 하나: 항목 수 저장 요청이 코어에서 실패하면(파일 교체가 막힘, backend/tests/test_interests_write_locked.py) 화면은 저장된 값으로 되돌린다.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import type { AppState, Interests } from './api/types';
import { qk } from './api/client';
import { Shell } from './shell/Shell';
import { briefings, COLLECT_DONE, CH, OPTIONS } from './test-fixtures';
import { STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const INTS: Interests = { macro: [], sectors: ['반도체'], stocks: ['삼성전자', 'SK하이닉스'], briefing_items: 10 };
const canon = (v: Interests): Interests => ({ ...v, macro: v.macro.flatMap((m) => (m === '미국 금리' ? ['미국 기준금리'] : [m])) });
const ROUTES: Record<string, unknown> = {
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/channels': CH, 'GET /api/briefings': briefings(),
  'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
  'GET /api/interests/options': OPTIONS, 'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, 'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] }, 'GET /api/notify': { hook: null, enabled: false, last: null },
  'GET /api/diagnostics': { messages: 0, clusters: 0, db_bytes: 0, llm_24h: { calls: 0, failed: 0 }, runs: [] },
  'GET /api/muted': { items: [] }, 'GET /api/state': READY,
};

type Reply = { status: number; data: unknown };
/** 관심 저장을 손으로 풀어 주는 가짜 코어. file 은 코어가 파일에 쓴 값, posts 는 보낸 몸통 순서 */
function fakeCore() {
  let file: Interests = { ...INTS };
  const posts: Interests[] = [];
  const waiting: { body: Interests; resolve: (r: Reply) => void }[] = [];
  const api = vi.fn(async (method: string, path: string, body: unknown): Promise<Reply> => {
    const key = `${method} ${path}`;
    if (key === 'GET /api/interests') return { status: 200, data: file };
    if (key === 'POST /api/interests') {
      posts.push(body as Interests);
      return new Promise<Reply>((resolve) => waiting.push({ body: body as Interests, resolve }));
    }
    if (key in ROUTES) return { status: 200, data: ROUTES[key] };
    return { status: 404, data: { error: `시험에 없는 요청: ${key}` } };
  });
  window.pfa = { api };
  /** 가장 먼저 기다리는 저장 하나에 답한다(ok=false 면 코어가 파일을 쓰지 못한 것처럼 500) */
  const answer = async (ok = true) => {
    await waitFor(() => expect(waiting.length).toBeGreaterThan(0));
    const w = waiting.shift()!;
    await act(async () => {
      if (ok) { file = canon(w.body); w.resolve({ status: 200, data: { ok: true, interests: file } }); }
      else w.resolve({ status: 500, data: { error: '처리 실패 · PFA 다시 켜기' } });
    });
  };
  return { api, posts, answer, file: () => file, pending: () => waiting.length };
}

function renderShell() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><Shell state={READY} /></QueryClientProvider>);
  return qc;
}

const custom = () => screen.findByLabelText('매크로 직접 추가') as Promise<HTMLInputElement>;
const items = () => document.querySelector('#briefing_items') as HTMLInputElement;
const typeMacro = (el: HTMLInputElement) => { fireEvent.change(el, { target: { value: '미국 금리' } }); fireEvent.keyDown(el, { key: 'Enter', keyCode: 13 }); };
/** E2E 처럼: 항목 수 칸으로 옮겨 가며(직접 입력칸 blur) 12 를 넣고 Enter(→ blur 로 저장) */
const typeItems = (from: HTMLInputElement, v = '12') => {
  fireEvent.blur(from);
  items().focus();
  fireEvent.change(items(), { target: { value: v } });
  fireEvent.keyDown(items(), { key: 'Enter' });
};
const pressed = (o: string) => document.querySelector(`#set-macro button.opt[data-opt="${o}"]`)?.getAttribute('aria-pressed');

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

describe('관심을 바꾼 직후 항목 수', () => {
  it('매크로 저장 응답 뒤에 항목 수를 바꾸면 12 가 저장되고 칸에 남는다(E2E 순서)', async () => {
    window.location.hash = '#/settings/interests';
    const core = fakeCore();
    renderShell();
    const c = await custom();
    await waitFor(() => expect(items().value).toBe('10'));
    typeMacro(c);
    await core.answer();
    await waitFor(() => expect(pressed('미국 기준금리')).toBe('true'));
    typeItems(c);
    await core.answer();
    expect(core.posts.map((p) => p.briefing_items)).toEqual([10, 12]);
    expect(core.file()).toEqual({ ...INTS, macro: ['미국 기준금리'], briefing_items: 12 });
    expect(items().value).toBe('12');
    expect(core.pending()).toBe(0);
  });

  it('매크로 저장 응답 전에 항목 수를 바꿔도 마지막 저장은 둘 다 담는다', async () => {
    window.location.hash = '#/settings/interests';
    const core = fakeCore();
    renderShell();
    const c = await custom();
    await waitFor(() => expect(items().value).toBe('10'));
    typeMacro(c);
    typeItems(c); // 첫 저장이 아직 돌아오지 않았다
    await core.answer();
    await core.answer();
    expect(core.posts.map((p) => [p.macro, p.briefing_items])).toEqual([[['미국 금리'], 10], [['미국 금리'], 12]]);
    expect(core.file()).toEqual({ ...INTS, macro: ['미국 기준금리'], briefing_items: 12 });
    await waitFor(() => expect(pressed('미국 기준금리')).toBe('true'));
    expect(items().value).toBe('12');
  });

  it('직접 입력칸에 남은 글자가 blur 로 늦게 저장돼도 항목 수를 덮지 않는다', async () => {
    window.location.hash = '#/settings/interests';
    const core = fakeCore();
    renderShell();
    const c = await custom();
    await waitFor(() => expect(items().value).toBe('10'));
    fireEvent.change(c, { target: { value: '미국 금리' } }); // Enter 없이 항목 수 칸으로 옮긴다 → blur 가 매크로를 저장
    typeItems(c);
    await core.answer();
    await core.answer();
    expect(core.posts.at(-1)).toEqual({ ...INTS, macro: ['미국 금리'], briefing_items: 12 });
    expect(core.file().briefing_items).toBe(12);
    expect(items().value).toBe('12');
  });

  it('저장 뒤 상태를 다시 읽어 화면이 다시 그려져도 입력 중이던 항목 수는 남는다', async () => {
    window.location.hash = '#/settings/interests';
    const core = fakeCore();
    const qc = renderShell();
    const c = await custom();
    await waitFor(() => expect(items().value).toBe('10'));
    typeMacro(c);
    await core.answer();
    await waitFor(() => expect(pressed('미국 기준금리')).toBe('true'));
    fireEvent.blur(c);
    items().focus();
    fireEvent.change(items(), { target: { value: '12' } });
    await act(async () => { await qc.invalidateQueries({ queryKey: qk.state }); await qc.invalidateQueries({ queryKey: qk.interests }); });
    expect(items().value).toBe('12');
    fireEvent.keyDown(items(), { key: 'Enter' });
    await core.answer();
    expect(core.file().briefing_items).toBe(12);
  });

  it('사라지는 순서: 항목 수 저장이 코어에서 실패하면 저장된 값(10)으로 돌아가고 그 줄에 오류', async () => {
    window.location.hash = '#/settings/interests';
    const core = fakeCore();
    renderShell();
    const c = await custom();
    await waitFor(() => expect(items().value).toBe('10'));
    typeMacro(c);
    await core.answer();
    await waitFor(() => expect(pressed('미국 기준금리')).toBe('true'));
    typeItems(c);
    await core.answer(false); // 코어가 interests.yaml 을 바꾸지 못했다(다른 쪽이 파일을 열고 있던 순간)
    expect(core.file().briefing_items).toBe(10);
    await waitFor(() => expect(items().value).toBe('10'));
    expect(document.querySelector('#items-err')?.textContent).toBeTruthy();
    expect(pressed('미국 기준금리')).toBe('true'); // 매크로는 남는다(E2E 에서 본 그대로)
  });
});
