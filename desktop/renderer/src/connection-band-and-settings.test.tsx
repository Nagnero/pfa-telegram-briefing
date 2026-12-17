// I5 화면 시험: 텔레그램 끊김 띠·상태 줄, 설정(브리핑 구역의 항목 수·휴장일, 줄별 저장 상태, 숨김 풀기, 테마, 로그인), 대화(대기 중·웹 검색으로 다시·더 알려줘 한 번).
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState, ChatMessage, ChatThread } from './api/types';
import { collectStatus, Shell } from './shell/Shell';
import { BRIEF, briefings, CH, COLLECT_DONE, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const RUNS = [{ id: 7, status: 'ready' as const, created_at: BRIEF.created_at }];
const COMMON = { 'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/channels': CH };
const INTS = { macro: ['미국 기준금리'], sectors: ['반도체'], stocks: ['삼성전자'], briefing_items: 10 };
const SETTINGS = {
  'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
  'GET /api/interests': INTS, 'GET /api/interests/options': OPTIONS,
  'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, 'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] }, 'GET /api/notify': { hook: null, enabled: false, last: null }, 'POST /api/settings/briefing': { ok: true },
  'GET /api/diagnostics': { messages: 0, clusters: 0, db_bytes: 0, llm_24h: { calls: 0, failed: 0 }, runs: [] },
  'GET /api/muted': { items: [] },
};
const msg = (p: Partial<ChatMessage>): ChatMessage => ({
  id: 1, role: 'user', text: '', parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [], ...p,
});

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) { this.removeAttribute('open'); };
});
afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; localStorage.clear(); document.documentElement.removeAttribute('data-theme'); });

describe('텔레그램 끊김', () => {
  it('상태 줄: 로그인 풀림·연결 끊김·채널 확인 대기는 상태값으로(다음 브리핑 줄 없음)', () => {
    const at = Date.parse('2026-12-03T00:06:00Z');
    const p = (b: object) => ({ job: null, startError: null, briefings: briefings({ last_collect_at: '2026-12-03T00:00:00Z', ...b }) }) as never;
    expect(collectStatus(READY, p({ telegram: 'logged_out' }), at)).toEqual({ dot: 'err', title: '텔레그램 로그인 필요', lines: ['마지막 읽기 6분 전'] });
    expect(collectStatus(READY, p({ telegram: 'offline' }), at).title).toBe('텔레그램 연결 안 됨');
    expect(collectStatus(READY, p({ review_pending: true }), at)).toEqual({ dot: 'warn', title: '채널 확인 대기', lines: ['채널 3곳'] });
    const failed = collectStatus(READY, p({ last: { ok: true, error: null, warnings: [], finished_at: '', run_id: null, kind: 'collect', trigger: 'auto', failed: ['맛집'] } }), at);
    expect(failed.lines).toContain('1곳 못 읽음');
  });

  it('연결이 끊기면 앱 틀은 그대로, 본문 위 띠에 다시 연결', async () => {
    const api = mockBridge({ ...COMMON, 'GET /api/briefings': briefings({ runs: RUNS, telegram: 'offline', last_collect_at: '2026-12-03T00:00:00Z' }),
      'GET /api/briefings/7': BRIEF, 'GET /api/briefings/7/chat': { messages: [], pending: false },
      'POST /api/telegram/reconnect': { telegram: 'offline' }, 'GET /api/state': READY });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#tg-band')?.getAttribute('data-tg')).toBe('offline'));
    expect(document.querySelector('#tg-band')?.textContent).toContain('텔레그램 연결 안 됨');
    expect(screen.getByRole('navigation', { name: '주 메뉴' })).toBeTruthy();
    expect(await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정')).toBeTruthy(); // 지난 브리핑은 그대로
    fireEvent.click(screen.getByRole('button', { name: '다시 연결' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/telegram/reconnect', null));
    expect(await within(document.querySelector('#tg-band') as HTMLElement).findByText(/^다시 연결 실패 · \d\d:\d\d$/)).toBeTruthy(); // 누를 때마다 시도 시각(같은 띠만 남아 반응이 안 보이던 것)
  });

  it('로그인이 풀리면 띠의 QR 로그인이 창 안 대화 상자를 연다', async () => {
    mockBridge({ ...COMMON, 'GET /api/briefings': briefings({ runs: [], telegram: 'logged_out' }), 'POST /api/login/qr/start': { status: 500, data: { error: '시험' } } });
    renderWithQuery(<Shell state={{ ...READY, logged_in: false, telegram: 'logged_out', onboarded: true }} />);
    fireEvent.click(await screen.findByRole('button', { name: 'QR 로그인' }));
    await waitFor(() => expect(document.querySelector('#tg-qr')?.hasAttribute('open')).toBe(true));
  });
});

describe('설정', () => {
  it('브리핑 구역: 시각·항목 수·휴장일 건너뛰기. 조용히 저장(저장 중·저장됨 없음)', async () => {
    window.location.hash = '#/settings/brief';
    const sent: unknown[] = [];
    const api = mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings(),
      'POST /api/interests': (b: unknown) => { sent.push(b); return { ok: true, interests: b }; } });
    renderWithQuery(<Shell state={READY} />);
    const sec = (await screen.findByRole('heading', { level: 2, name: '브리핑' })).closest('section') as HTMLElement;
    await waitFor(() => expect(Array.from(sec.querySelectorAll('.l b')).map((b) => b.textContent)).toEqual(['시각', '항목 수', '휴장일 건너뛰기', '요약 담당', '수집기']));
    expect(document.querySelector('#set-interests')?.textContent).not.toContain('항목 수');
    const n = within(sec).getByLabelText('항목 수') as HTMLInputElement;
    await waitFor(() => expect(n.value).toBe('10'));
    fireEvent.change(n, { target: { value: '15' } });
    fireEvent.blur(n);
    await waitFor(() => expect(sent.at(-1)).toEqual({ ...INTS, briefing_items: 15 })); // 관심 값은 그대로
    expect(n.closest('.srow')?.querySelector('.l span')?.textContent).toBe('3–30');
    const sw = within(sec).getByRole('switch', { name: '휴장일 건너뛰기' });
    expect(sw.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(sw);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/settings/briefing', { skip_closed: false }));
    expect(sw.getAttribute('aria-checked')).toBe('false');
    expect(sec.textContent).not.toMatch(/저장 중|저장됨/);
  });

  it('관심: 종목 줄도 라벨이 위, 조용히 저장. 관심을 바꿔도 항목 수는 그대로', async () => {
    window.location.hash = '#/settings/interests';
    const sent: unknown[] = [];
    mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings(),
      'POST /api/interests': (b: unknown) => { sent.push(b); return { ok: true, interests: b }; } });
    renderWithQuery(<Shell state={READY} />);
    const st = await screen.findByLabelText('관심 종목');
    expect(st.closest('.srow-b')).toBeTruthy();
    fireEvent.change(st, { target: { value: 'SK하이닉스' } });
    fireEvent.keyDown(st, { key: 'Enter' });
    await waitFor(() => expect(sent.at(-1)).toEqual({ ...INTS, stocks: ['삼성전자', 'SK하이닉스'] }));
    expect(document.querySelector('#set-interests')?.textContent).not.toMatch(/저장 중|저장됨/);
  });

  it('숨김: 숨긴 종목이 있으면 관심 구역에 이름·기한, 종목별 다시 보기와 모두 다시 보기', async () => {
    window.location.hash = '#/settings/interests';
    let items = [{ id: 9, name: '가람조선', until: '2026-12-31T00:00:00+09:00' }, { id: 4, name: '바다해운', until: '2026-12-20T00:00:00+09:00' }];
    const api = mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings(),
      'GET /api/muted': () => ({ items }), 'DELETE /api/muted': () => { items = []; return { ok: true }; },
      'DELETE /api/muted/4': () => { items = items.filter((m) => m.id !== 4); return { ok: true }; },
      'DELETE /api/muted/9': () => { items = items.filter((m) => m.id !== 9); return { ok: true }; } });
    renderWithQuery(<Shell state={READY} />);
    const row = await waitFor(() => { const el = document.querySelector('#set-muted') as HTMLElement | null; expect(el).toBeTruthy(); return el!; });
    expect(row.textContent).toContain('가람조선 12/31까지');
    expect(within(row).getByRole('button', { name: '모두 다시 보기' })).toBeTruthy();
    fireEvent.click(row.querySelector('[data-muted="4"] button') as HTMLElement);
    await waitFor(() => expect(api).toHaveBeenCalledWith('DELETE', '/api/muted/4', null));
    await waitFor(() => expect(document.querySelector('#set-muted [data-muted="4"]')).toBeNull());
    const left = document.querySelector('#set-muted') as HTMLElement;
    expect(within(left).queryByRole('button', { name: '모두 다시 보기' })).toBeNull();
    fireEvent.click(within(left).getByRole('button', { name: '다시 보기' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('DELETE', '/api/muted/9', null));
    await waitFor(() => expect(document.querySelector('#set-muted')).toBeNull());
  });

  it('테마: 시스템·밝게·어둡게 분할 단추', async () => {
    window.location.hash = '#/settings/display';
    mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings() });
    renderWithQuery(<Shell state={READY} />);
    const g = await screen.findByRole('radiogroup', { name: '테마' });
    expect(within(g).getAllByRole('radio').map((r) => r.textContent)).toEqual(['시스템', '밝게', '어둡게']);
    fireEvent.click(within(g).getByRole('radio', { name: '어둡게' }));
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');
    expect(within(g).getByRole('radio', { name: '어둡게' }).getAttribute('aria-checked')).toBe('true');
    fireEvent.click(within(g).getByRole('radio', { name: '시스템' }));
    expect(document.documentElement.hasAttribute('data-theme')).toBe(false);
  });

  it('AI 연결: 이 PC 의 로그인을 쓰는 중이면 로그아웃 단추가 없다(PC 의 로그인을 풀지 않는다). 전용 계정 폴더면 있다', async () => {
    window.location.hash = '#/settings/ai';
    const prov = (pc: boolean) => [{
      id: 'claude', name: 'Claude', installed: true, version: '2.1.0', logged_in: true, account: { email: 'h***@example.com', method: 'claude.ai 구독' },
      login_expires_at: null, models: [{ id: 'sonnet', label: 'Sonnet' }], test: { ok: true, seconds: 1, error: null }, pc_login: pc,
    }];
    const routes = (pc: boolean) => ({
      ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings(), 'GET /api/llm/providers': prov(pc),
      'GET /api/llm/settings': { order: ['claude'], models: {}, enabled: { claude: true } }, 'GET /api/llm/jobs': {},
    });
    mockBridge(routes(true));
    renderWithQuery(<Shell state={READY} />);
    let sec = (await screen.findByRole('heading', { level: 2, name: 'AI 연결' })).closest('section') as HTMLElement;
    await within(sec).findByText('연결됨');
    expect(within(sec).queryByRole('button', { name: '로그아웃' })).toBeNull();
    expect(within(sec).getByRole('switch', { name: 'Claude 브리핑에 사용' })).toBeTruthy(); // 쓰지 않으려면 이 스위치
    expect(within(sec).getByText(/h\*\*\*@example\.com/)).toBeTruthy();
    cleanup();
    mockBridge(routes(false));
    renderWithQuery(<Shell state={READY} />);
    sec = (await screen.findByRole('heading', { level: 2, name: 'AI 연결' })).closest('section') as HTMLElement;
    expect(await within(sec).findByRole('button', { name: '로그아웃' })).toBeTruthy();
  });

  it('텔레그램 로그인이 풀렸으면 계정 줄의 단추는 로그인(창 안 QR)', async () => {
    window.location.hash = '#/settings/telegram';
    mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings({ telegram: 'logged_out' }), 'POST /api/login/qr/start': { status: 500, data: { error: '시험' } } });
    renderWithQuery(<Shell state={{ ...READY, logged_in: false, telegram: 'logged_out', onboarded: true }} />);
    const sec = (await screen.findByRole('heading', { level: 2, name: '텔레그램' })).closest('section') as HTMLElement;
    expect(within(sec).queryByRole('button', { name: '로그아웃' })).toBeNull();
    fireEvent.click(within(sec).getByRole('button', { name: '로그인' }));
    await waitFor(() => expect(document.querySelector('#set-qr')?.hasAttribute('open')).toBe(true));
  });
});

describe('대화', () => {
  const BASE = { ...COMMON, 'GET /api/briefings': briefings({ runs: RUNS }), 'GET /api/briefings/7': BRIEF, 'POST /api/feedback': { ok: true } };

  it('다른 작업이 AI 를 쓰는 동안은 대기 중, 답을 기다리는 동안은 Enter 로 보내지 않는다', async () => {
    const api = mockBridge({ ...BASE, 'GET /api/briefings/7/chat': { pending: true, web_available: true,
      messages: [msg({ id: 1, text: '질문 하나' }), msg({ id: 2, role: 'assistant', status: 'queued' })] } satisfies ChatThread });
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByText('대기 중')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('질문'), { target: { value: '두 번째' } });
    fireEvent.keyDown(screen.getByLabelText('질문'), { key: 'Enter' });
    expect(api).not.toHaveBeenCalledWith('POST', '/api/briefings/7/chat', expect.anything());
  });

  it('웹 검색이 되는 AI 가 없으면 스위치는 꺼진 채 비활성', async () => {
    mockBridge({ ...BASE, 'GET /api/briefings/7/chat': { pending: false, web_available: false, messages: [] } });
    renderWithQuery(<Shell state={READY} />);
    const sw = (await screen.findByRole('switch', { name: '웹 검색' })) as HTMLButtonElement;
    await waitFor(() => expect(sw.disabled).toBe(true));
  });

  it('저장된 자료에 없다는 답 아래 웹 검색으로 다시: 같은 질문을 web 으로', async () => {
    const api = mockBridge({ ...BASE, 'GET /api/briefings/7/chat': { pending: false, web_available: true, messages: [
      msg({ id: 1, text: '세종바이오 학회 일정' }),
      msg({ id: 2, role: 'assistant', parts: [{ text: '저장된 자료에 없습니다.', cites: [] }] })] },
    'POST /api/briefings/7/chat': { ok: true, message_id: 4 } });
    renderWithQuery(<Shell state={READY} />);
    fireEvent.click(await screen.findByRole('button', { name: '웹 검색으로 다시' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/chat', { text: '세종바이오 학회 일정', item_id: null, web: true }));
  });

  it('이미 물은 항목의 더 알려줘는 다시 묻지 않는다', async () => {
    const api = mockBridge({ ...BASE, 'GET /api/briefings/7/chat': { pending: false, web_available: true, messages: [
      msg({ id: 1, text: '더 알려줘', item_id: 1 }),
      msg({ id: 2, role: 'assistant', item_id: 1, parts: [{ text: '신주 1,200만 주', cites: [] }] })] } });
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정')).closest('article') as HTMLElement;
    await screen.findByText('신주 1,200만 주');
    fireEvent.click(within(it1).getByRole('button', { name: '더 알려줘' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'more', reason: null }));
    expect(api).not.toHaveBeenCalledWith('POST', '/api/briefings/7/chat', expect.anything());
  });
});
