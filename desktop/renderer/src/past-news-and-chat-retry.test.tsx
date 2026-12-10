// H-UI(사용자로 써 보고 고친 것): 이전 소식의 '브리핑 열기'는 그 항목으로, 대화 답이 실패하면 같은 질문 다시 보내기, 관심이 비었을 때 '관심 넣기'.
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import type { AppState, ChatThread } from './api/types';
import { Shell } from './shell/Shell';
import { BRIEF, briefings, COLLECT_DONE } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const RUNS = [{ id: 5, status: 'ready' as const, trigger: 'schedule', created_at: '2026-12-01T22:00:00+00:00', items: 3 },
  { id: 7, status: 'ready' as const, trigger: 'schedule', created_at: BRIEF.created_at, items: 3 }];
const EMPTY: ChatThread = { messages: [], pending: false };
const BASE = {
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE,
  'GET /api/briefings': briefings({ runs: RUNS, last_collect_at: '2026-12-02T22:00:00Z' }),
  'GET /api/briefings/7': BRIEF, 'GET /api/briefings/7/chat': EMPTY,
  'GET /api/briefings/5': { ...BRIEF, id: 5, created_at: RUNS[0]!.created_at }, 'GET /api/briefings/5/chat': EMPTY,
};

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

describe('H-UI', () => {
  it("이전 소식의 '브리핑 열기'(#/briefing/<번호>/<항목>)는 그 브리핑을 열고 그 항목을 짚어 초점을 둔다", async () => {
    const target = BRIEF.sections[2]!.items[0]!.id;
    window.location.hash = `#/briefing/5/${target}`;
    mockBridge(BASE);
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 2일 수요일 07:00' });
    await waitFor(() => expect(document.activeElement?.getAttribute('data-item')).toBe(String(target)));
    expect(Array.from(document.querySelectorAll('article[data-picked]')).map((a) => a.getAttribute('data-item'))).toEqual([String(target)]);
    expect(document.querySelector('#brief-past')?.textContent).toBe('지난 브리핑');
  });

  it('대화 답이 실패하면 마지막 답에만 다시 시도: 같은 질문을 다시 보낸다', async () => {
    const chat: ChatThread = { pending: false, messages: [
      { id: 1, role: 'user', text: '첫 질문', parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [] },
      { id: 2, role: 'assistant', text: '', parts: [], sources: [], status: 'error', error: '구독 사용 한도 도달', item_id: null, created_at: '', mismatch: [] },
      { id: 3, role: 'user', text: '누리배터리 계약 상대는?', parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [] },
      { id: 4, role: 'assistant', text: '', parts: [], sources: [], status: 'error', error: '구독 사용 한도 도달', item_id: null, created_at: '', mismatch: [] }] };
    const api = mockBridge({ ...BASE, 'GET /api/briefings/7/chat': chat, 'POST /api/briefings/7/chat': { ok: true, message_id: 5 } });
    renderWithQuery(<Shell state={READY} />);
    await screen.findAllByText('구독 사용 한도 도달');
    const again = screen.getAllByRole('button', { name: '다시 시도' });
    expect(again).toHaveLength(1);
    fireEvent.click(again[0]!);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/chat', { text: '누리배터리 계약 상대는?', item_id: null }));
  });

  it("관심이 비었으면 문서 위에 '관심 없음'과 설정 > 관심으로 가는 '관심 넣기'", async () => {
    mockBridge({ ...BASE, 'GET /api/interests': { macro: [], sectors: [], stocks: [], briefing_items: 10 } });
    renderWithQuery(<Shell state={READY} />);
    const link = await screen.findByRole('link', { name: '관심 넣기' });
    expect(link.getAttribute('href')).toBe('#/settings/interests');
    expect(document.querySelector('#brief-no-interests')?.textContent).toBe('관심 없음 관심 넣기');
  });
});
