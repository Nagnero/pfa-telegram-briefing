// J: 사이드바 기록 줄의 대표 이름(윗줄 이름 한두 개 + '외 N', 아랫줄 시각 · 항목 N · 질문 N),
// 항목 평가(유용·무관, 다시 누르면 풀림)와 '더 알려줘'(물었음)는 따로 남는다.
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState, Briefing, ChatThread } from './api/types';
import { runLabel } from './lib/runs';
import { Shell } from './shell/Shell';
import { BRIEF, briefings, COLLECT_DONE } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const RUNS = [
  { id: 4, status: 'ready' as const, trigger: 'manual', created_at: '2026-12-01T22:00:00+00:00', items: 0, names: [] },
  { id: 5, status: 'ready_degraded' as const, trigger: 'schedule', created_at: '2026-12-01T22:30:00+00:00', items: 5, questions: 1,
    names: ['동해에너지솔루션', '세종바이오', '반도체', '시장'] },
  { id: 6, status: 'ready' as const, trigger: 'schedule', created_at: '2026-12-02T09:00:00+00:00', items: 2, names: ['한빛전자', '세종바이오'] },
  { id: 7, status: 'ready' as const, trigger: 'schedule', created_at: BRIEF.created_at, items: 3, questions: 2, names: ['한빛전자', '반도체', '시장'] },
];
const EMPTY: ChatThread = { messages: [], pending: false };
const BASE = {
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE,
  'GET /api/briefings': briefings({ runs: RUNS, last_collect_at: '2026-12-02T22:00:00Z' }),
  'GET /api/briefings/7': BRIEF, 'GET /api/briefings/7/chat': EMPTY, 'POST /api/feedback': { ok: true },
  'POST /api/briefings/7/chat': { ok: true, message_id: 1 },
};
const TITLE = '누리배터리, 1,800억 원 주주배정 유상증자 결정';

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

describe('J: 기록 줄의 대표 이름', () => {
  it('둘이 칸에 들면 둘, 아니면 하나 + 외 N. 없으면 이름 줄 없음', () => {
    expect(runLabel(['한빛전자', '세종바이오'])).toEqual({ text: '한빛전자·세종바이오', rest: 0 });
    expect(runLabel(['누리배터리', '가람조선', '반도체'])).toEqual({ text: '누리배터리', rest: 2 }); // 둘 + '외 1' 은 칸을 넘는다
    expect(runLabel(['한빛전자', '세종바이오', '반도체', '2차전지'])).toEqual({ text: '한빛전자', rest: 3 });
    expect(runLabel(['한빛전자', '반도체', '시장'])).toEqual({ text: '한빛전자·반도체', rest: 1 });
    expect(runLabel(['동해에너지솔루션', '세종바이오'])).toEqual({ text: '동해에너지솔루션', rest: 1 });
    expect(runLabel(['SK하이닉스', '반도체', '시장'])).toEqual({ text: 'SK하이닉스·반도체', rest: 1 });
    expect(runLabel(['원전'])).toEqual({ text: '원전', rest: 0 });
    expect(runLabel([])).toBeNull();
    expect(runLabel(undefined)).toBeNull(); // 옛 코어(names 없음)
  });

  it('윗줄 이름 + 외 N(전체 이름은 title), 아랫줄 시각 · 항목 N · 질문 N · 요약 없음. 이름이 없으면 시각 줄만', async () => {
    mockBridge(BASE);
    renderWithQuery(<Shell state={READY} />);
    const nav = await screen.findByRole('navigation', { name: '브리핑 기록' });
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    const rows = within(nav).getAllByRole('link');
    expect(rows.map((r) => r.textContent)).toEqual([
      '한빛전자·반도체외 107:00 · 항목 3 · 질문 2',
      '한빛전자·세종바이오18:00 · 항목 2',
      '동해에너지솔루션외 307:30 · 항목 5 · 질문 1 · 요약 없음',
      '07:00 · 항목 0',
    ]);
    expect(rows.map((r) => [r.querySelector('.rl-nm')?.textContent ?? null, r.querySelector('.rl-rest')?.textContent ?? null])).toEqual([
      ['한빛전자·반도체', '외 1'], ['한빛전자·세종바이오', null], ['동해에너지솔루션', '외 3'], [null, null]]);
    expect(rows[0]!.querySelector('.rl-names')?.getAttribute('title')).toBe('한빛전자, 반도체, 시장');
    expect(rows[1]!.querySelector('.rl-names')?.getAttribute('title')).toBeNull(); // 다 보이면 title 없음
    expect(rows.map((r) => r.querySelector('.rl-meta b')?.textContent)).toEqual(['07:00', '18:00', '07:30', '07:00']);
    // 조각마다 한 덩어리(낱말 중간 줄바꿈 없음)
    expect(Array.from(rows[2]!.querySelectorAll('.rl-n, .rl-warn')).map((e) => e.textContent)).toEqual(['항목 5', '질문 1', '요약 없음']);
    expect(rows[0]!.getAttribute('aria-current')).toBe('true');
  });
});

describe('J: 평가와 더 알려줘는 따로', () => {
  const pressed = (it: HTMLElement) => Array.from(it.querySelectorAll('.fb button')).map((b) => `${b.textContent}:${b.getAttribute('aria-pressed')}`);

  it('유용 → 더 알려줘: 유용이 남는다. 유용을 다시 누르면 평가만 풀리고 물었음은 그대로', async () => {
    const api = mockBridge(BASE);
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText(TITLE)).closest('article') as HTMLElement;
    fireEvent.click(within(it1).getByRole('button', { name: '유용' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'useful', reason: null }));
    fireEvent.click(within(it1).getByRole('button', { name: '더 알려줘' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'more', reason: null }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/chat', { text: '더 알려줘', item_id: 1 }));
    expect(pressed(it1)).toEqual(['유용:true', '무관:false', '더 알려줘:true']);
    // 무관으로 바꾸면 유용은 풀리고(둘 중 하나), 더 알려줘는 그대로
    fireEvent.click(within(it1).getByRole('button', { name: '무관' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'irrelevant', reason: null }));
    expect(pressed(it1)).toEqual(['유용:false', '무관:true', '더 알려줘:true']);
    fireEvent.click(within(it1).getByRole('button', { name: '무관' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'none', reason: null }));
    expect(pressed(it1)).toEqual(['유용:false', '무관:false', '더 알려줘:true']);
    // 더 알려줘를 다시 눌러도 다시 저장하지 않는다(평가도 건드리지 않음)
    const n = api.mock.calls.filter((c) => c[1] === '/api/feedback').length;
    fireEvent.click(within(it1).getByRole('button', { name: '더 알려줘' }));
    expect(api.mock.calls.filter((c) => c[1] === '/api/feedback').length).toBe(n);
    expect(pressed(it1)).toEqual(['유용:false', '무관:false', '더 알려줘:true']);
  });

  it('키보드 U·M·X 도 따로, 응답의 평가·물었음을 그대로 보이고, 옛 코어의 feedback more 는 물었음으로', async () => {
    const items = BRIEF.sections[0]!.items;
    const B: Briefing = { ...BRIEF, sections: [{ ...BRIEF.sections[0]!, items: [
      { ...items[0]!, feedback: { value: 'useful', reason: null }, more: true },
      ...(items[1] ? [{ ...items[1], feedback: { value: 'more' as const, reason: null } }] : []),
    ] }, ...BRIEF.sections.slice(1)] };
    const api = mockBridge({ ...BASE, 'GET /api/briefings/7': B });
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText(TITLE)).closest('article') as HTMLElement;
    expect(pressed(it1)).toEqual(['유용:true', '무관:false', '더 알려줘:true']);
    if (items[1]) expect(pressed(document.querySelector(`[data-item="${items[1].id}"]`) as HTMLElement)).toEqual(['유용:false', '무관:false', '더 알려줘:true']);
    const it3 = document.querySelectorAll<HTMLElement>('article[data-item]')[2]!;
    it3.focus();
    fireEvent.keyDown(it3, { key: 'u', code: 'KeyU' });
    fireEvent.keyDown(it3, { key: 'm', code: 'KeyM' });
    const id3 = Number(it3.dataset.item);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: id3, value: 'more', reason: null }));
    expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: id3, value: 'useful', reason: null });
    expect(pressed(it3)).toEqual(['유용:true', '무관:false', '더 알려줘:true']);
    fireEvent.keyDown(it3, { key: 'x', code: 'KeyX' });
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: id3, value: 'irrelevant', reason: null }));
    expect(pressed(it3)).toEqual(['유용:false', '무관:true', '더 알려줘:true']);
  });

  it('저장이 실패하면 그 단추만 되돌리고 실제 오류를 보인다', async () => {
    mockBridge({ ...BASE, 'POST /api/feedback': { status: 503, data: { error: '저장소 잠김 · pfa.db' } } });
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText(TITLE)).closest('article') as HTMLElement;
    fireEvent.click(within(it1).getByRole('button', { name: '더 알려줘' }));
    expect((await within(it1).findByRole('alert')).textContent).toBe('저장소 잠김 · pfa.db');
    expect(pressed(it1)).toEqual(['유용:false', '무관:false', '더 알려줘:false']);
  });
});
