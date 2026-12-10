// I6 화면 시험: 설정의 조용한 저장(저장 중·저장됨 없음, 빠르게 눌러도 요청이 겹치지 않고 마지막 값, 실패만 그 줄에),
// 글자 수 표시 없음(진단), 대화의 미확인 줄, 작업 글자에 '준비 중' 없음, serialSaver 단위 시험.
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState, ChatThread, Provider } from './api/types';
import { serialSaver } from './lib/serialSave';
import { Shell } from './shell/Shell';
import { BRIEF, briefings, CH, COLLECT_DONE, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const COMMON = { 'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/channels': CH, 'GET /api/briefings': briefings() };
const INTS = { macro: ['미국 기준금리'], sectors: ['반도체'], stocks: ['삼성전자'], briefing_items: 10 };
const CLAUDE: Provider = {
  id: 'claude', name: 'Claude', installed: true, version: '2', logged_in: true, account: null, login_expires_at: null,
  models: [{ id: 'sonnet', label: 'Sonnet' }, { id: 'opus', label: 'Opus' }], test: { ok: true, seconds: 1.2, error: null },
};
const SETTINGS = {
  'GET /api/llm/providers': [CLAUDE], 'GET /api/llm/settings': { order: ['claude'], models: { claude: 'sonnet' }, enabled: { claude: true } },
  'GET /api/llm/jobs': {}, 'GET /api/interests': INTS, 'GET /api/interests/options': OPTIONS,
  'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, 'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] }, 'GET /api/notify': { hook: null, enabled: false, last: null },
  'GET /api/diagnostics': { messages: 1486, clusters: 900, db_bytes: 4096000, llm_24h: { calls: 3, failed: 0 }, runs: [] },
  'GET /api/muted': { items: [] },
};
const SAVE_WORDS = /저장 중|저장됨/;

/** 손으로 끝내는 가짜 저장: 보낸 값, 동시에 열린 요청 수의 최댓값 */
function slowSave(result: (body: unknown) => unknown = (b) => ({ ok: true, interests: b })) {
  const sent: unknown[] = [];
  const open: { body: unknown; resolve: (v: unknown) => void }[] = [];
  let max = 0;
  const handler = (body: unknown) => new Promise((resolve) => {
    sent.push(body);
    open.push({ body, resolve });
    max = Math.max(max, open.length);
  });
  const finishOne = async () => {
    const o = open.shift();
    await act(async () => { o?.resolve(result(o?.body)); await Promise.resolve(); });
  };
  return { sent, open, handler, finishOne, max: () => max };
}

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) { this.removeAttribute('open'); };
});
afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

describe('설정: 조용한 저장', () => {
  it('섹터 칩을 빠르게 다섯 번 눌러도 요청은 하나씩, 마지막 상태가 저장되고 저장 표시는 한 번도 뜨지 않는다', async () => {
    window.location.hash = '#/settings/interests';
    const s = slowSave();
    mockBridge({ ...COMMON, ...SETTINGS, 'POST /api/interests': s.handler });
    renderWithQuery(<Shell state={READY} />);
    const sec = (await screen.findByRole('heading', { level: 2, name: '관심' })).closest('section') as HTMLElement;
    const chip = async (name: string) => within(sec).findByRole('button', { name });
    for (const name of ['반도체', '디스플레이', '2차전지', '조선', '디스플레이']) {
      fireEvent.click(await chip(name));
      expect(sec.textContent).not.toMatch(SAVE_WORDS);
    }
    // 화면은 누른 대로 바로
    expect((await chip('2차전지')).getAttribute('aria-pressed')).toBe('true');
    expect((await chip('반도체')).getAttribute('aria-pressed')).toBe('false');
    expect((await chip('디스플레이')).getAttribute('aria-pressed')).toBe('false');
    expect(s.sent).toHaveLength(1); // 첫 요청이 끝나기 전에는 더 보내지 않는다
    await s.finishOne();
    await waitFor(() => expect(s.sent).toHaveLength(2));
    expect((s.sent[1] as typeof INTS).sectors).toEqual(['2차전지', '조선']); // 그동안의 마지막 상태 하나만
    await s.finishOne();
    expect(s.max()).toBe(1);
    expect(s.sent).toHaveLength(2);
    expect(sec.textContent).not.toMatch(SAVE_WORDS);
    expect((await chip('조선')).getAttribute('aria-pressed')).toBe('true');
  });

  it('저장이 실패하면 저장된 값으로 돌아가고, 그 줄에만 오류', async () => {
    window.location.hash = '#/settings/interests';
    mockBridge({ ...COMMON, ...SETTINGS, 'POST /api/interests': { status: 500, data: { error: '저장 실패: 디스크 가득 참' } } });
    renderWithQuery(<Shell state={READY} />);
    const sec = (await screen.findByRole('heading', { level: 2, name: '관심' })).closest('section') as HTMLElement;
    fireEvent.click(await within(sec).findByRole('button', { name: '조선' }));
    const err = await waitFor(() => { const e = document.querySelector('[data-err="sectors"]'); expect(e).toBeTruthy(); return e!; });
    expect(err.textContent).toBe('저장 실패: 디스크 가득 참');
    expect(within(sec).getByRole('button', { name: '조선' }).getAttribute('aria-pressed')).toBe('false');
    expect(document.querySelector('[data-err="macro"]')).toBeNull();
  });

  it('브리핑 시각·휴장일: 겹치지 않게 보내고 둘 다 남는다. 실패하면 그 줄에 오류와 함께 되돌린다', async () => {
    window.location.hash = '#/settings/brief';
    const s = slowSave(() => ({ ok: true }));
    mockBridge({ ...COMMON, ...SETTINGS, 'POST /api/settings/briefing': s.handler });
    renderWithQuery(<Shell state={READY} />);
    const sec = (await screen.findByRole('heading', { level: 2, name: '브리핑' })).closest('section') as HTMLElement;
    const t = (await within(sec).findByRole('button', { name: '브리핑 시각 07:00' })) as HTMLButtonElement;
    await waitFor(() => expect(t.disabled).toBe(false));
    fireEvent.keyDown(t, { key: 'ArrowUp' });
    const sw = within(sec).getByRole('switch', { name: '휴장일 건너뛰기' });
    fireEvent.click(sw);
    fireEvent.keyDown(within(sec).getByRole('button', { name: '브리핑 시각 07:15' }), { key: 'ArrowUp' });
    expect(sw.getAttribute('aria-checked')).toBe('false'); // 바로 바뀐다
    expect(s.sent).toEqual([{ time: '07:15' }]);
    await s.finishOne();
    await waitFor(() => expect(s.sent).toHaveLength(2));
    expect(s.sent[1]).toEqual({ skip_closed: false, time: '07:30' });
    await s.finishOne();
    expect(s.max()).toBe(1);
    expect(sec.textContent).not.toMatch(SAVE_WORDS);
    expect(within(sec).getByRole('button', { name: '브리핑 시각 07:30' })).toBeTruthy();
    cleanup();
    mockBridge({ ...COMMON, ...SETTINGS, 'POST /api/settings/briefing': { status: 400, data: { error: '시각 형식 00:00–23:59' } } });
    renderWithQuery(<Shell state={READY} />);
    const sec2 = (await screen.findByRole('heading', { level: 2, name: '브리핑' })).closest('section') as HTMLElement;
    const sw2 = within(sec2).getByRole('switch', { name: '휴장일 건너뛰기' });
    await waitFor(() => expect((sw2 as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(sw2);
    expect(await within(sw2.closest('.srow') as HTMLElement).findByRole('alert')).toBeTruthy();
    expect(sw2.getAttribute('aria-checked')).toBe('true');
    expect((within(sec2).getByText('시각').closest('.srow') as HTMLElement).querySelector('[role="alert"]')).toBeNull();
  });

  it('요약 담당: 앱 / Claude 예약 작업, 고르는 즉시 조용히 저장. 설명 문장 없음', async () => {
    window.location.hash = '#/settings/brief';
    const s = slowSave(() => ({ ok: true }));
    mockBridge({ ...COMMON, ...SETTINGS, 'POST /api/settings/summarizer': s.handler });
    renderWithQuery(<Shell state={READY} />);
    const sec = (await screen.findByRole('heading', { level: 2, name: '브리핑' })).closest('section') as HTMLElement;
    const group = await within(sec).findByRole('radiogroup', { name: '요약 담당' });
    const app = within(group).getByRole('radio', { name: '앱' });
    const mcp = within(group).getByRole('radio', { name: 'Claude 예약 작업' });
    await waitFor(() => expect((mcp as HTMLButtonElement).disabled).toBe(false));
    expect(app.getAttribute('aria-checked')).toBe('true');
    expect(within(group).getAllByRole('radio')).toHaveLength(2);
    fireEvent.click(mcp);
    expect(mcp.getAttribute('aria-checked')).toBe('true');                       // 바로 바뀐다
    expect(app.getAttribute('aria-checked')).toBe('false');
    expect(s.sent).toEqual([{ value: 'mcp' }]);
    fireEvent.click(app);                                                        // 저장 중에 또 바꿔도 요청은 겹치지 않는다
    await s.finishOne();
    await waitFor(() => expect(s.sent).toHaveLength(2));
    expect(s.sent[1]).toEqual({ value: 'app' });
    await s.finishOne();
    expect(s.max()).toBe(1);
    await waitFor(() => expect(app.getAttribute('aria-checked')).toBe('true'));
    fireEvent.click(app);                                                        // 같은 값은 보내지 않는다
    expect(s.sent).toHaveLength(2);
    const row = group.closest('.srow') as HTMLElement;
    expect(row.querySelector('.l b')?.textContent).toBe('요약 담당');
    expect(row.querySelector('.l')?.textContent).toBe('요약 담당');             // 줄 안에 설명·안내 문장이 없다
    expect(sec.textContent).not.toMatch(SAVE_WORDS);
  });

  it('요약 담당: 등록 실패하면 저장된 값으로 되돌리고 그 줄에 짧은 상태값', async () => {
    window.location.hash = '#/settings/brief';
    mockBridge({ ...COMMON, ...SETTINGS, 'POST /api/settings/summarizer': { status: 500, data: { error: '작업 등록 실패' } } });
    renderWithQuery(<Shell state={READY} />);
    const sec = (await screen.findByRole('heading', { level: 2, name: '브리핑' })).closest('section') as HTMLElement;
    const mcp = await within(sec).findByRole('radio', { name: 'Claude 예약 작업' });
    await waitFor(() => expect((mcp as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(mcp);
    const row = mcp.closest('.srow') as HTMLElement;
    expect((await within(row).findByRole('alert')).textContent).toBe('작업 등록 실패');
    expect(mcp.getAttribute('aria-checked')).toBe('false');
    expect(within(sec).getByRole('radio', { name: '앱' }).getAttribute('aria-checked')).toBe('true');
  });

  it('AI: 모델·브리핑에 사용은 조용히 저장. 실패하면 그 AI 줄에 오류', async () => {
    window.location.hash = '#/settings/ai';
    let fail = false;
    const sent: unknown[] = [];
    mockBridge({ ...COMMON, ...SETTINGS, 'POST /api/llm/settings': (b: unknown) => {
      sent.push(b);
      return fail ? { status: 500, data: { error: '설정 파일을 쓰지 못함' } } : { ok: true };
    } });
    renderWithQuery(<Shell state={READY} />);
    const sel = (await screen.findByLabelText('모델')) as HTMLSelectElement;
    fireEvent.change(sel, { target: { value: 'opus' } });
    fireEvent.click(screen.getByRole('switch', { name: 'Claude 브리핑에 사용' }));
    await waitFor(() => expect(sent).toHaveLength(1), { timeout: 2000 }); // 0.4초 모아서 한 번
    expect(sent[0]).toEqual({ order: ['claude'], models: { claude: 'opus' }, enabled: { claude: false } });
    expect(document.querySelector('#set-ai')?.textContent).not.toMatch(SAVE_WORDS);
    expect(document.querySelector('#llm-saved')).toBeNull();
    fail = true;
    fireEvent.click(screen.getByRole('switch', { name: 'Claude 브리핑에 사용' }));
    const row = await waitFor(() => { const r = document.querySelector('[data-save-err="claude"]'); expect(r).toBeTruthy(); return r!; }, { timeout: 2000 });
    expect(row.textContent).toContain('설정 파일을 쓰지 못함');
  });
});

describe('글자 수 표시 없음', () => {
  it('진단: 하루 N건만, 글자 수 칸·하루 N자 없음', async () => {
    window.location.hash = '#/settings/diagnostics';
    mockBridge({ ...COMMON, ...SETTINGS });
    renderWithQuery(<Shell state={READY} />);
    const m = await waitFor(() => { const e = document.querySelector('#m-text'); expect(e?.textContent).toContain('하루 143건'); return e!; });
    expect(m.textContent).toBe('채널 3곳 · 하루 143건');
    expect(document.querySelector('#diag')?.textContent).not.toMatch(/글자 수|\d자\b|120,000/);
    expect(document.querySelector('#m-rows')).toBeNull(); // 채널별 표는 채널 화면에만(U-C 14)
  });
});

describe('대화의 미확인 줄', () => {
  it('근거 글이 모두 소문인 줄에만 미확인(눈에 띄게), 나머지 줄은 꼬리표 없음', async () => {
    const thread: ChatThread = { pending: false, messages: [
      { id: 1, role: 'user', text: '가람조선 수주', parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [] },
      { id: 2, role: 'assistant', text: '', status: 'done', error: null, item_id: null, created_at: '', mismatch: [],
        parts: [{ text: 'LNG선 4척 수주 임박 (12/02)', cites: [11], unverified: true }, { text: '조회공시 요구 (12/02)', cites: [11] }],
        sources: [BRIEF.sections[0]!.items[0]!.sources[0]!] },
    ] };
    mockBridge({ ...COMMON, 'GET /api/briefings': briefings({ runs: [{ id: 7, status: 'ready', created_at: BRIEF.created_at, items: 3 }] }),
      'GET /api/briefings/7': BRIEF, 'GET /api/briefings/7/chat': thread });
    renderWithQuery(<Shell state={READY} />);
    const lis = await waitFor(() => { const l = document.querySelectorAll('#conv .a-sec li'); expect(l).toHaveLength(2); return l; });
    expect(lis[0]!.querySelector('.nat-warn')?.textContent).toBe('미확인');
    expect(lis[1]!.querySelector('.nat-warn')).toBeNull();
    expect(document.querySelector('#conv')?.textContent).not.toContain('(풍문)');
  });
});

describe('serialSaver', () => {
  it('보내는 중에 들어온 값은 합쳐 하나로, 실패한 값은 다음 값과 합쳐 다시 보낸다', async () => {
    const calls: Record<string, number>[] = [];
    const gate: (() => void)[] = [];
    let failNext = false;
    const done: unknown[] = [];
    const fails: unknown[] = [];
    const s = serialSaver((v: Record<string, number>) => new Promise<number>((res, rej) => {
      calls.push(v);
      gate.push(() => (failNext ? (failNext = false, rej(new Error('x'))) : res(calls.length)));
    }), { done: (_r, v, ok) => done.push([v, ok]), fail: (e, v) => fails.push([String(e), v]) }, (a, b) => ({ ...a, ...b }));
    s.save({ a: 1 });
    s.save({ b: 1 });
    s.save({ a: 2 });
    expect(calls).toEqual([{ a: 1 }]);
    gate.shift()!();
    await new Promise((r) => setTimeout(r, 0));
    expect(calls).toEqual([{ a: 1 }, { b: 1, a: 2 }]);
    failNext = true;
    s.save({ c: 3 });
    gate.shift()!();
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.at(-1)).toEqual({ b: 1, a: 2, c: 3 }); // 실패한 값 + 새 값
    gate.shift()!();
    await new Promise((r) => setTimeout(r, 0));
    expect(done).toEqual([[{ b: 1, a: 2, c: 3 }, { a: 2, b: 1, c: 3 }]]);
    expect(fails).toEqual([]);
    expect(s.busy()).toBe(false);
  });
});
