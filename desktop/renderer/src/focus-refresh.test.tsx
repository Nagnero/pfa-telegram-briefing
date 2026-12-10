import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import type { AppState } from './api/types';
import { briefings, COLLECT_DONE, job, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';
import { Shell } from './shell/Shell';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const I1 = { macro: [], sectors: [], stocks: ['삼성전자'], briefing_items: 10 };
const base = (over: Record<string, unknown> = {}) => ({
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/briefings': briefings({ runs: [] }),
  'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
  'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, 'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] }, 'GET /api/notify': { hook: null, enabled: false, last: null },
  'GET /api/muted': { items: [] }, 'GET /api/interests/options': OPTIONS, 'GET /api/state': READY,
  'GET /api/diagnostics': { messages: 1, clusters: 1, db_bytes: 1, llm_24h: { calls: 0, failed: 0 }, runs: [] },
  'GET /api/interests': I1, ...over,
});
const count = (api: ReturnType<typeof mockBridge>, path: string) => api.mock.calls.filter((c) => c[0] === 'GET' && c[1] === path).length;
const focus = () => act(() => { window.dispatchEvent(new Event('focus')); });

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; localStorage.clear(); vi.useRealTimers(); });

describe('창에 돌아오면 다시 읽기', () => {
  it('다른 프로세스가 바꾼 브리핑 시각과 관심이 보이고, AI 상태는 건드리지 않는다', async () => {
    window.location.hash = '#/settings/brief';
    let brief = { time: '07:00', skip_closed: true };
    let ints = I1;
    const api = mockBridge(base({ 'GET /api/settings/briefing': () => brief, 'GET /api/interests': () => ints }));
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#brief-time')).toBeTruthy());
    await waitFor(() => expect((document.querySelector('#briefing_items') as HTMLInputElement).value).toBe('10'));
    const llmBefore = count(api, '/api/llm/settings') + count(api, '/api/llm/providers');
    brief = { time: '08:30', skip_closed: false };
    ints = { ...I1, stocks: ['삼성전자', 'SK하이닉스'], briefing_items: 12 };
    focus();
    await waitFor(() => expect((document.querySelector('#briefing_items') as HTMLInputElement).value).toBe('12'));
    expect(screen.getByText('SK하이닉스')).toBeTruthy();
    expect(count(api, '/api/settings/briefing')).toBe(2);
    expect(count(api, '/api/llm/settings') + count(api, '/api/llm/providers')).toBe(llmBefore);
  });

  it('입력 중인 항목 수는 다시 읽어도 지워지지 않는다', async () => {
    window.location.hash = '#/settings/brief';
    let ints = I1;
    mockBridge(base({ 'GET /api/interests': () => ints }));
    renderWithQuery(<Shell state={READY} />);
    const input = async () => (await waitFor(() => {
      const el = document.querySelector('#briefing_items') as HTMLInputElement;
      expect(el.value).not.toBe('');
      return el;
    }));
    const el = await input();
    fireEvent.change(el, { target: { value: '25' } });
    ints = { ...I1, briefing_items: 15 };
    focus();
    await waitFor(() => expect(screen.getByText('삼성전자')).toBeTruthy());
    await new Promise((r) => setTimeout(r, 50));
    expect((document.querySelector('#briefing_items') as HTMLInputElement).value).toBe('25');
  });

  it('3초 안에 다시 돌아오면 또 읽지 않고, 작업이 도는 동안 브리핑 상태는 따로 묻지 않는다', async () => {
    window.location.hash = '#/settings/brief';
    const api = mockBridge(base());
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(count(api, '/api/settings/briefing')).toBe(1));
    focus(); focus();
    await waitFor(() => expect(count(api, '/api/settings/briefing')).toBe(2));
    await new Promise((r) => setTimeout(r, 50));
    expect(count(api, '/api/settings/briefing')).toBe(2);
    cleanup();

    const api2 = mockBridge(base({ 'GET /api/briefings': briefings({ job: job() }) }));
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(count(api2, '/api/briefings')).toBe(1));
    focus();
    await waitFor(() => expect(count(api2, '/api/settings/briefing')).toBe(2));
    expect(count(api2, '/api/briefings')).toBe(1);
  });
});
