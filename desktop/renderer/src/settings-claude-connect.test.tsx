// 예약 작업 폴더·Claude 데스크톱 채팅 연결 두 줄(설정 > 브리핑, 첫 설정의 AI 연결). 요약 담당이 Claude 예약 작업일 때만 보인다.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import type { AppState, ConnectState } from './api/types';
import { AiStep } from './onboarding/AiStep';
import { Shell } from './shell/Shell';
import { briefings, COLLECT_DONE, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done', onboarded: true };
const NONE: ConnectState = { mcpb: { made_at: null, opened: null }, folder: { path: null, made_at: null } };
const MADE: ConnectState = { mcpb: { made_at: '2026-12-10T00:30:00+00:00', opened: true }, folder: { path: 'D:\\claude-tasks\\pfa', made_at: '2026-12-10T00:30:00+00:00' } };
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

describe('설정 > 브리핑의 예약 작업 폴더·Claude 데스크톱 채팅 연결', () => {
  it('요약 담당이 앱이면 두 줄이 없고 연결 상태도 묻지 않는다', async () => {
    const api = mockBridge(settings('app', NONE));
    renderWithQuery(<Shell state={READY} />);
    await screen.findByText('요약 담당');
    await new Promise((r) => setTimeout(r, 60));
    expect(labels()).toEqual(['시각', '항목 수', '휴장일 건너뛰기', '요약 담당', '수집기']);
    expect(api.mock.calls.some((c) => c[1] === '/api/connect')).toBe(false);
  });

  it('Claude 예약 작업이면 수집기 줄 아래에 두 줄: 설치 창 열기는 설치 파일만 만들어 열고, 폴더는 사용자가 고른 것만 쓴다', async () => {
    let state: ConnectState = NONE;
    const api = mockBridge({
      ...settings('mcp', NONE), 'GET /api/connect': () => state,
      'POST /api/connect': () => { state = { ...state, mcpb: MADE.mcpb }; return state; },
      'POST /api/connect/folder': (body: unknown) => { state = { ...state, folder: { path: (body as { path: string }).path, made_at: MADE.folder.made_at } }; return state; },
    });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toBe('안 함'));
    expect(labels()).toEqual(['시각', '항목 수', '휴장일 건너뛰기', '요약 담당', '수집기', '예약 작업 폴더', 'Claude 데스크톱 채팅 연결']);
    expect(document.querySelector('#connect-folder')?.textContent).toBe('없음');
    expect(document.querySelector('#connect-pick')?.textContent).toBe('선택');
    expect((document.querySelector('#connect-copy') as HTMLButtonElement).disabled).toBe(true);
    expect((document.querySelector('#connect-open') as HTMLButtonElement).disabled).toBe(true);
    // 설치 창 열기: Claude 데스크톱 설치 파일만 만들어 연다. 폴더는 여전히 없다. 단추 이름과 상태값이 무엇을 했는지 그대로 말한다
    expect(document.querySelector('#connect-make')?.textContent).toBe('설치 창 열기');
    fireEvent.click(document.querySelector('#connect-make') as HTMLButtonElement);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toMatch(/^설치 창 띄움 · \d\d\/\d\d \d\d:\d\d$/));
    expect(api).toHaveBeenCalledWith('POST', '/api/connect', null);
    expect(document.querySelector('#connect-folder')?.textContent).toBe('없음');
    // 선택: 폴더 고르기 창에서 취소하면 아무것도 보내지 않는다
    const pickFolder = vi.fn(async (): Promise<string | null> => null);
    window.pfa!.pickFolder = pickFolder;
    fireEvent.click(document.querySelector('#connect-pick') as HTMLButtonElement);
    await waitFor(() => expect(pickFolder).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 30));
    expect(api.mock.calls.some((c) => c[1] === '/api/connect/folder')).toBe(false);
    // 고르면 그 경로를 보내고, 줄에 그 경로와 `변경`
    pickFolder.mockResolvedValue(MADE.folder.path);
    fireEvent.click(document.querySelector('#connect-pick') as HTMLButtonElement);
    await waitFor(() => expect(document.querySelector('#connect-folder')?.textContent).toBe(MADE.folder.path));
    expect(api).toHaveBeenCalledWith('POST', '/api/connect/folder', { path: MADE.folder.path });
    expect(document.querySelector('#connect-pick')?.textContent).toBe('변경');
    expect((document.querySelector('#connect-open') as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(document.querySelector('#connect-open') as HTMLButtonElement);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/connect/folder/open', null));
  });

  it('열지 못했으면 그 사실만 상태값으로, 고른 폴더를 쓸 수 없으면 그 줄에 오류', async () => {
    mockBridge({ ...settings('mcp', { ...MADE, mcpb: { ...MADE.mcpb, opened: false } }) });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toBe('열지 못함'));
    cleanup();
    mockBridge({ ...settings('mcp', NONE), 'POST /api/connect/folder': { status: 400, data: { error: '다른 Claude 설정이 있는 폴더' } } });
    window.pfa!.pickFolder = async () => 'C:\work\my-project';
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-folder')?.textContent).toBe('없음'));
    fireEvent.click(document.querySelector('#connect-pick') as HTMLButtonElement);
    expect((await screen.findByRole('alert')).textContent).toBe('다른 Claude 설정이 있는 폴더');
    expect(document.querySelector('#connect-folder')?.textContent).toBe('없음');
  });

  it('고른 폴더가 온전하지 않으면 그 줄에 상태값: 없어진 폴더는 열 수 없고, 변경으로 다시 고른다', async () => {
    const withState = (state: NonNullable<ConnectState['folder']['state']>): ConnectState => ({ ...MADE, folder: { ...MADE.folder, state } });
    for (const [state, text] of [['missing_folder', '폴더 없음'], ['missing_files', 'PFA 설정 파일 없음'], ['foreign', '다른 Claude 설정 있음']] as const) {
      mockBridge(settings('mcp', withState(state)));
      renderWithQuery(<Shell state={READY} />);
      await waitFor(() => expect(document.querySelector('#connect-folder-state')?.textContent).toBe(text));
      expect(document.querySelector('#connect-folder')?.textContent).toBe(MADE.folder.path);
      expect(document.querySelector('#connect-pick')?.textContent).toBe('변경');
      expect((document.querySelector('#connect-open') as HTMLButtonElement).disabled).toBe(state === 'missing_folder');
      cleanup();
    }
    mockBridge(settings('mcp', withState('ok')));
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#connect-folder')?.textContent).toBe(MADE.folder.path));
    expect(document.querySelector('#connect-folder-state')).toBeNull();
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
    expect(screen.queryByText('Claude 데스크톱 채팅 연결')).toBeNull();
    expect(screen.queryByText('예약 작업 폴더')).toBeNull();
  });

  it('Claude 예약 작업을 고르면 요약 담당 줄 아래에 두 줄이 나타난다', async () => {
    mockBridge({ ...ai('app'), 'POST /api/settings/summarizer': { ok: true }, 'GET /api/settings/collector': { registered: true, last: null } });
    renderWithQuery(<AiStep onDone={() => {}} />);
    await waitFor(() => expect((screen.getByRole('radio', { name: '앱' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('radio', { name: 'Claude 예약 작업' }));
    await waitFor(() => expect(document.querySelector('#connect-state')?.textContent).toBe('안 함'));
    const rows = Array.from(document.querySelectorAll('.srow .l b')).map((b) => b.textContent);
    expect(rows.slice(0, 3)).toEqual(['요약 담당', '예약 작업 폴더', 'Claude 데스크톱 채팅 연결']);
  });
});
