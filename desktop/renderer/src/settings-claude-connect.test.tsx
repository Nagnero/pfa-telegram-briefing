// S2-앱: Claude 연결 두 줄(설정 > 브리핑, 첫 설정의 AI 연결). 요약 담당이 Claude 예약 작업일 때만 보인다.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import type { AppState, ConnectState } from './api/types';
import { AiStep } from './onboarding/AiStep';
import { Shell } from './shell/Shell';
import { briefings, COLLECT_DONE, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done', onboarded: true };
const NONE: ConnectState = { mcpb: { made_at: null, opened: null }, folder: { path: null, made_at: null } };
const MADE: ConnectState = { mcpb: { made_at: '2026-12-10T00:30:00+00:00', opened: true }, folder: { path: 'C:\\Users\\x\\AppData\\Local\\PFA-claude', made_at: '2026-12-10T00:30:00+00:00' } };
const SUM = (v: string) => ({ 'GET /api/settings/summarizer': { value: v, options: ['app', 'mcp'] } });
const settings = (sum: string, connect: unknown) => ({
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/briefings': briefings(),
  'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
  'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, ...SUM(sum), 'GET /api/notify': { hook: null, enabled: false, last: null },
  'GET /api/muted': { items: [] }, 'GET /api/interests/options': OPTIONS, 'GET /api/state': READY,
  'GET /api/diagnostics': { messages: 1, clusters: 1, db_bytes: 1, llm_24h: { calls: 0, failed: 0 }, runs: [] },
  'GET /api/interests': { macro: [], sectors: [], stocks: ['삼성전자'], briefing_items: 10 },
  'GET /api/settings/collector': { registered: true, last: null }, 'GET /api/connect': connect,
});
const labels = () => Array.from(document.querySelectorAll('#set-brief .srow .l b')).map((b) => b.textContent);
const focus = () => act(() => { window.dispatchEvent(new Event('focus')); });

beforeEach(() => { window.location.hash = '#/settings/brief'; });
afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

describe('설정 > 브리핑의 Claude 연결', () => {
  it('요약 담당이 앱이면 두 줄이 없고 연결 상태도 묻지 않는다', async () => {
    const api = mockBridge(settings('app', NONE));
    renderWithQuery(<Shell state={READY} />);
    await screen.findByText('요약 담당');
    await new Promise((r) => setTimeout(r, 60));
    expect(labels()).toEqual(['시각', '항목 수', '휴장일 건너뛰기', '요약 담당']);
    expect(api.mock.calls.some((c) => c[1] === '/api/connect')).toBe(false);
  });

  it('Claude 예약 작업이면 수집기 줄 아래에 두 줄: 안 함 · 폴더 없음(단추 꺼짐) → 연결 → 만든 시각 · 폴더 경로', async () => {
    let state: ConnectState = NONE;
    const api = mockBridge({ ...settings('mcp', NONE), 'GET /api/connect': () => state, 'POST /api/connect': () => { state = MADE; return MADE; } });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toBe('안 함'));
    expect(labels()).toEqual(['시각', '항목 수', '휴장일 건너뛰기', '요약 담당', '수집기', 'Claude 연결', '예약 작업 폴더']);
    expect(document.querySelector('#connect-folder')?.textContent).toBe('없음');
    expect((document.querySelector('#connect-copy') as HTMLButtonElement).disabled).toBe(true);
    expect((document.querySelector('#connect-open') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(document.querySelector('#connect-make') as HTMLButtonElement);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toMatch(/^\d\d\/\d\d \d\d:\d\d 만듦$/));
    expect(api).toHaveBeenCalledWith('POST', '/api/connect', null);
    expect(document.querySelector('#connect-folder')?.textContent).toBe(MADE.folder.path);
    expect((document.querySelector('#connect-open') as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(document.querySelector('#connect-open') as HTMLButtonElement);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/connect/folder/open', null));
  });

  it('열지 못했으면 만든 시각 뒤에 그 사실만 상태값으로, 만들기가 실패하면 그 줄에 오류', async () => {
    mockBridge({ ...settings('mcp', { ...MADE, mcpb: { ...MADE.mcpb, opened: false } }) });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toMatch(/만듦 · 열지 못함$/));
    cleanup();
    mockBridge({ ...settings('mcp', NONE), 'POST /api/connect': { status: 400, data: { error: '예약 작업 전용 폴더는 PFA 데이터 폴더 밖에 있어야 합니다' } } });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toBe('안 함'));
    fireEvent.click(document.querySelector('#connect-make') as HTMLButtonElement);
    expect((await screen.findByRole('alert')).textContent).toContain('데이터 폴더 밖');
    expect(document.querySelector('#connect-state')?.textContent).toBe('안 함');
  });

  it('창이 앞에 오면 상태를 다시 읽는다', async () => {
    let state: ConnectState = NONE;
    mockBridge({ ...settings('mcp', NONE), 'GET /api/connect': () => state });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toBe('안 함'));
    state = MADE;
    focus();
    await waitFor(() => expect(document.querySelector('#connect-folder')?.textContent).toBe(MADE.folder.path));
  });
});

describe('첫 설정의 AI 연결', () => {
  const ai = (sum: string) => ({ 'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} }, 'GET /api/llm/jobs': {}, ...SUM(sum), 'GET /api/connect': NONE });

  it('요약 담당이 앱이면 두 줄이 없다', async () => {
    mockBridge(ai('app'));
    renderWithQuery(<AiStep onDone={() => {}} />);
    await screen.findByText('요약 담당');
    await new Promise((r) => setTimeout(r, 60));
    expect(screen.queryByText('Claude 연결')).toBeNull();
    expect(screen.queryByText('예약 작업 폴더')).toBeNull();
  });

  it('Claude 예약 작업을 고르면 요약 담당 줄 아래에 두 줄이 나타난다', async () => {
    mockBridge({ ...ai('app'), 'POST /api/settings/summarizer': { ok: true }, 'GET /api/settings/collector': { registered: true, last: null } });
    renderWithQuery(<AiStep onDone={() => {}} />);
    await waitFor(() => expect((screen.getByRole('radio', { name: '앱' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('radio', { name: 'Claude 예약 작업' }));
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toBe('안 함'));
    const rows = Array.from(document.querySelectorAll('.srow .l b')).map((b) => b.textContent);
    expect(rows.slice(0, 3)).toEqual(['요약 담당', 'Claude 연결', '예약 작업 폴더']);
  });
});
