// 앱 틀 이동·대화 입력·사이드바 기록·채널 글 수 화면 시험. (F1) 사용자 검토(U-A·U-B·U-C)에서 나온 화면 지적을 고정한다.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState, ChatThread } from './api/types';
import { Shell, collectStatus } from './shell/Shell';
import { followSeen } from './shell/BriefingView';
import { scarceUsable } from './components/ChannelReview';
import { QrStep } from './onboarding/QrStep';
import { shortDay } from './lib/runs';
import { BRIEF, briefings, CH, COLLECT_DONE, row } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const RUNS = [{ id: 5, status: 'ready' as const, created_at: '2026-12-01T22:00:00+00:00', items: 4 }, { id: 7, status: 'ready' as const, created_at: BRIEF.created_at, items: 3 }];
const EMPTY: ChatThread = { messages: [], pending: false };
const BASE = {
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE,
  'GET /api/briefings': briefings({ runs: RUNS, last_collect_at: '2026-12-02T22:00:00Z' }),
  'GET /api/briefings/7': BRIEF, 'GET /api/briefings/7/chat': EMPTY, 'POST /api/feedback': { ok: true },
  'GET /api/channels': CH, 'GET /api/channels/stats': { rows: [], counting: false, done: 0, total: 0, stopped: null },
};
const frames = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });

let scrolled: Element[] = [];
beforeEach(() => {
  scrolled = [];
  // jsdom 에는 스크롤이 없다: 누가 어디로 옮겼는지만 적는다
  Element.prototype.scrollIntoView = function (this: Element) { scrolled.push(this); } as never;
  Element.prototype.scrollTo = function (this: Element, o?: ScrollToOptions | number) {
    if (typeof o === 'object' && o?.top != null) (this as HTMLElement).scrollTop = o.top;
  } as never;
});
afterEach(() => {
  cleanup(); delete window.pfa; window.location.hash = '';
  followSeen.latest = undefined;
  try { window.localStorage.clear(); } catch { /* 없음 */ }
});

describe('U-C 1: 화면을 옮기면 맨 위에서 연다', () => {
  it('채널 표를 내린 뒤 설정으로 가면 .main 이 맨 위', async () => {
    window.location.hash = '#/channels';
    mockBridge({ ...BASE });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { name: '채널' });
    const main = document.querySelector('.main') as HTMLElement;
    main.scrollTop = 1800;
    act(() => { window.location.hash = '#/settings'; window.dispatchEvent(new HashChangeEvent('hashchange')); });
    await screen.findByRole('heading', { name: '설정' });
    expect(main.scrollTop).toBe(0);
  });
  it('#/settings/<구역> 으로 오면 맨 위로 올린 뒤 그 구역으로 옮긴다(구역 이동이 이긴다)', async () => {
    mockBridge({ ...BASE });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    scrolled = [];
    act(() => { window.location.hash = '#/settings/interests'; window.dispatchEvent(new HashChangeEvent('hashchange')); });
    await screen.findByRole('heading', { name: '설정' });
    await frames();
    expect(scrolled.at(-1)?.id).toBe('set-interests');
  });
});

describe('U-C 2: 이미 물은 항목의 더 알려줘는 그 답으로 간다', () => {
  it('대화 머리(#conv)로 덮어 옮기지 않는다', async () => {
    const thread: ChatThread = { pending: false, messages: [
      { id: 1, role: 'user', text: '더 알려줘', parts: [], sources: [], status: 'done', error: null, item_id: 2, created_at: '', mismatch: [] },
      { id: 2, role: 'assistant', text: '', parts: [{ text: '수주 확정 공시는 아직 없다.', cites: [] }], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [] },
    ] };
    mockBridge({ ...BASE, 'GET /api/briefings/7/chat': thread });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByText('수주 확정 공시는 아직 없다.');
    scrolled = [];
    const it2 = document.querySelector('[data-item="2"]') as HTMLElement;
    fireEvent.click(within(it2).getByRole('button', { name: '더 알려줘' }));
    await frames();
    expect(scrolled.map((e) => e.getAttribute('data-msg') ?? e.id)).toEqual(['2']);
  });
  it('말풍선의 항목 번호를 누르면 그 항목으로 돌아간다', async () => {
    const thread: ChatThread = { pending: false, messages: [
      { id: 1, role: 'user', text: '더 알려줘', parts: [], sources: [], status: 'done', error: null, item_id: 2, created_at: '', mismatch: [] },
    ] };
    mockBridge({ ...BASE, 'GET /api/briefings/7/chat': thread });
    renderWithQuery(<Shell state={READY} />);
    const btn = await screen.findByRole('button', { name: '2.' });
    scrolled = [];
    fireEvent.click(btn);
    expect(scrolled[0]?.getAttribute('data-item')).toBe('2');
    expect(document.activeElement?.getAttribute('data-item')).toBe('2');
  });
});

describe('U-C 9: 숨김 팝업은 Esc·바깥 클릭으로 닫힌다', () => {
  it('Esc 와 바깥 mousedown', async () => {
    mockBridge({ ...BASE, 'GET /api/briefings/7': { ...BRIEF, muted: [{ id: 9, name: '가람조선', until: '2026-12-17T00:00:00Z' }] } });
    renderWithQuery(<Shell state={READY} />);
    fireEvent.click(await screen.findByRole('button', { name: '숨김 1' }));
    expect(screen.getByRole('dialog', { name: '숨긴 종목' })).toBeTruthy();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: '숨긴 종목' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '숨김 1' }));
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('dialog', { name: '숨긴 종목' })).toBeNull();
  });
});

describe('U-C 10: 쓰던 질문은 화면이 다시 그려져도 남는다', () => {
  it('localStorage 에 브리핑별로, 보내면 지운다', async () => {
    mockBridge({ ...BASE });
    const first = renderWithQuery(<Shell state={READY} />);
    const box = (await screen.findByLabelText('질문')) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: '닫기 전에 쓰던 질문' } });
    first.unmount();
    renderWithQuery(<Shell state={READY} />);
    expect(((await screen.findByLabelText('질문')) as HTMLTextAreaElement).value).toBe('닫기 전에 쓰던 질문');
    expect(window.localStorage.getItem('pfa.draft.7')).toBe('닫기 전에 쓰던 질문');
  });
});

describe('U-A 15: 새 브리핑 따라가기는 화면이 다시 마운트돼도 기준을 잃지 않는다', () => {
  it('지난 브리핑을 보다가 앱 틀이 다시 그려진 사이 새 브리핑이 생겨도 옮긴다', async () => {
    window.location.hash = '#/briefing/5';
    const OLD = { ...BRIEF, id: 5, created_at: RUNS[0]!.created_at };
    mockBridge({ ...BASE, 'GET /api/briefings/5': OLD, 'GET /api/briefings/5/chat': EMPTY });
    const a = renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 2일 수요일 07:00' });
    a.unmount();
    const NEW = { id: 8, status: 'ready' as const, created_at: '2026-12-03T09:00:00+00:00', items: 2 };
    mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs: [...RUNS, NEW] }), 'GET /api/briefings/5': OLD, 'GET /api/briefings/5/chat': EMPTY,
      'GET /api/briefings/8': { ...BRIEF, id: 8, created_at: NEW.created_at }, 'GET /api/briefings/8/chat': EMPTY });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(window.location.hash).toBe('#/briefing'));
  });

  it('글 0건인 정한 시각 브리핑이 생겨도 보던 브리핑에 머문다(U-B 22). H-UI: 기록 줄도 없고 보던 것이 그대로 최신', async () => {
    window.location.hash = '#/briefing';
    const LAST = RUNS.at(-1)!;
    mockBridge({ ...BASE, [`GET /api/briefings/${LAST.id}`]: { ...BRIEF, id: LAST.id, created_at: LAST.created_at },
      [`GET /api/briefings/${LAST.id}/chat`]: EMPTY });
    const a = renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1 });
    a.unmount();
    const EMPTY_RUN = { id: 9, status: 'ready' as const, trigger: 'schedule', created_at: '2026-12-04T22:00:00+00:00', items: 0 };
    mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs: [...RUNS, EMPTY_RUN] }),
      [`GET /api/briefings/${LAST.id}`]: { ...BRIEF, id: LAST.id, created_at: LAST.created_at }, [`GET /api/briefings/${LAST.id}/chat`]: EMPTY,
      'GET /api/briefings/9': { ...BRIEF, id: 9, sections: [], created_at: EMPTY_RUN.created_at }, 'GET /api/briefings/9/chat': EMPTY });
    renderWithQuery(<Shell state={READY} />);
    const nav = await screen.findByRole('navigation', { name: '브리핑 기록' });
    await waitFor(() => expect(document.querySelector('#briefing-doc')?.getAttribute('data-run')).toBe(String(LAST.id)));
    expect(window.location.hash).toBe('#/briefing');
    expect(nav.querySelector('a[data-run="9"]')).toBeNull();
    expect(document.querySelector('#brief-past')).toBeNull(); // '지난 브리핑'·'최신으로'가 붙지 않는다
  });
});

describe('U-C 7 · G-UI: 브리핑 기록', () => {
  it('사이드바 기록의 줄마다 시각 · 항목 N · 질문 N(물은 것이 있을 때만). 이름이 없으면 그 줄만', async () => {
    const runs = [{ ...RUNS[0]!, questions: 0 }, { ...RUNS[1]!, questions: 12 }];
    mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs }) });
    renderWithQuery(<Shell state={READY} />);
    const nav = await screen.findByRole('navigation', { name: '브리핑 기록' });
    expect(within(nav).getAllByRole('link').map((o) => o.textContent)).toEqual(['07:00 · 항목 3 · 질문 12', '07:00 · 항목 4']);
    expect(nav.textContent).not.toMatch(/대화 \d+/);
    expect(shortDay('2026-12-03T22:00:00Z')).toBe('12/04 금');
  });
});

describe('U-C 6 · 지적 11: 채널 표', () => {
  it('브리핑에 쓸 글이 드문 채널만 쓸 글 N(코어 usable 이 먼저, 없으면 text, 둘 다 없으면 없음)', () => {
    expect(scarceUsable({ ...row(1, 'a', 119), text: 119, usable: 3 })).toBe(3);
    expect(scarceUsable({ ...row(1, 'a', 44), text: 2 })).toBe(2);
    expect(scarceUsable({ ...row(1, 'a', 100), text: 90 })).toBeNull();
    expect(scarceUsable({ ...row(1, 'a', 3), text: 0 })).toBeNull(); // 글이 적으면 판단하지 않는다
    const bare = { ...row(1, 'a', 50) } as Record<string, unknown>;
    delete bare.text;
    expect(scarceUsable(bare as never)).toBeNull();
  });
  it('채널 화면에 쓸 글 N 이 보인다', async () => {
    window.location.hash = '#/channels';
    const rows = COLLECT_DONE.rows.map((r) => (r.id === 1 ? { ...r, usable: 1 } : { ...r, usable: r.total }));
    mockBridge({ ...BASE, 'GET /api/collect/status': { ...COLLECT_DONE, rows } });
    renderWithQuery(<Shell state={READY} />);
    const tag = await waitFor(() => { const e = document.querySelector('#ch-review [data-scarce]'); expect(e).toBeTruthy(); return e!; });
    expect(tag.textContent).toBe('쓸 글 1');
    expect(tag.closest('tr')?.getAttribute('data-id')).toBe('1');
  });
});

describe('U-B 사이드바: 하루 넘게 못 읽었으면 정상이 아니다', () => {
  it('제목이 마지막 읽기 날짜, 노란 점', () => {
    const p = { briefings: briefings({ last_collect_at: '2026-12-03T09:33:00Z', next_at: '2026-12-06T22:00:00Z' }), job: null } as never;
    const s = collectStatus(READY, p, Date.parse('2026-12-04T16:00:00Z'));
    expect(s.title).toBe('마지막 읽기 12/03');
    expect(s.dot).toBe('warn');
  });
});

describe('U-B 4: 로그인 화면에서 빠져나갈 길', () => {
  const state: AppState = { ...STATE0, has_keys: true };
  it('2단계 인증: 제목이 바뀌고 QR 다시 · 키 다시 넣기', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let status: unknown = { status: 'need_password', qr_png: null, me: null };
    const api = mockBridge({
      'POST /api/login/qr/start': { qr_png: 'data:image/png;base64,AAAA', expires_in: 30 },
      'GET /api/login/qr/status': () => status,
    });
    const onEditKeys = vi.fn();
    renderWithQuery(<QrStep state={state} onEditKeys={onEditKeys} onContinue={() => {}} canContinue={false} />);
    await screen.findByAltText('텔레그램 로그인 QR 코드');
    await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
    expect(await screen.findByRole('heading', { level: 1, name: '2단계 인증' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '키 다시 넣기' }));
    expect(onEditKeys).toHaveBeenCalled();
    status = { status: 'waiting', qr_png: 'data:image/png;base64,AAAA', me: null };
    fireEvent.click(screen.getByRole('button', { name: 'QR 다시' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'QR 로그인' })).toBeTruthy();
    expect(api.mock.calls.filter((c) => c[1] === '/api/login/qr/start').length).toBe(2);
    vi.useRealTimers();
  });
  it('전화번호: 코드 다시 받기 · 번호 바꾸기, 칸을 닫으면 QR 을 다시 만든다. 그동안 QR 안내는 숨긴다', async () => {
    const api = mockBridge({
      'POST /api/login/qr/start': { qr_png: 'data:image/png;base64,AAAA', expires_in: 30 },
      'GET /api/login/qr/status': { status: 'waiting', qr_png: 'data:image/png;base64,AAAA', me: null },
      'POST /api/login/phone/start': { ok: true },
      'POST /api/login/phone/code': { status: 400, data: { error: '인증 코드 만료' } },
    });
    renderWithQuery(<QrStep state={state} onEditKeys={() => {}} onContinue={() => {}} canContinue={false} />);
    await screen.findByAltText('텔레그램 로그인 QR 코드');
    expect(document.querySelector('#qr-guide')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '전화번호로 로그인' }));
    fireEvent.change(screen.getByLabelText('휴대폰 번호'), { target: { value: '010-1234-5678' } });
    fireEvent.click(screen.getByRole('button', { name: '확인 코드 받기' }));
    expect(await screen.findByRole('heading', { level: 1, name: '전화번호 로그인' })).toBeTruthy();
    expect(document.querySelector('#qr-guide')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '코드 다시 받기' }));
    await waitFor(() => expect(api.mock.calls.filter((c) => c[1] === '/api/login/phone/start').length).toBe(2));
    fireEvent.click(screen.getByRole('button', { name: '번호 바꾸기' }));
    expect(screen.getByLabelText('휴대폰 번호')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'QR 로그인으로' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'QR 로그인' })).toBeTruthy();
    await waitFor(() => expect(api.mock.calls.filter((c) => c[1] === '/api/login/qr/start').length).toBe(2));
  });
});
