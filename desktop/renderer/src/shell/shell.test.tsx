import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState } from '../api/types';
import { BRIEF, briefings, CH, COLLECT_DONE, job, OPTIONS } from '../test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from '../test-utils';
import { collectStatus, Shell } from './Shell';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const COMMON = { 'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE };
const SETTINGS = {
  'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
  'GET /api/interests': { macro: [], sectors: [], stocks: [], briefing_items: 10 },
  'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, 'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] }, 'GET /api/notify': { hook: null, enabled: false, last: null }, 'GET /api/muted': { items: [] }, 'POST /api/settings/briefing': { ok: true }, 'GET /api/interests/options': OPTIONS,
  'GET /api/diagnostics': { messages: 1204, clusters: 830, db_bytes: 2048000, llm_24h: { calls: 3, failed: 1 }, runs: [] },
};

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; localStorage.clear(); });

describe('앱 틀', () => {
  it('메뉴는 브리핑·채널·설정 셋이고, 열리면 코어에 알린다', async () => {
    const api = mockBridge({ ...COMMON, 'GET /api/briefings': briefings({ runs: [] }) });
    renderWithQuery(<Shell state={READY} />);
    const links = await screen.findAllByRole('link');
    expect(links.map((a) => a.textContent?.replace(/\d/g, ''))).toEqual(['브리핑', '채널', '설정']);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/app/open', null));
  });

  it('첫 수집 동안 사이드바와 브리핑 화면에 진행을 보여 준다', async () => {
    mockBridge({ ...COMMON, 'GET /api/briefings': briefings({ job: job() }) });
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByText('채널 글 읽는 중')).toBeTruthy();
    expect(screen.getAllByText('1 / 3곳')).toHaveLength(2);
    expect(screen.getByText('반도체 공부방')).toBeTruthy();
  });

  it('요약 중에는 수집 칸에 체크, 요약 칸에 회전 표시', async () => {
    mockBridge({ ...COMMON, 'GET /api/briefings': briefings({ job: job({ kind: 'brief', phase: 'summarize' }), last_collect_at: '2026-12-03T00:00:00Z' }) });
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByText('요약 중')).toBeTruthy();
    expect(document.querySelector('#brief-progress')?.getAttribute('data-phase')).toBe('summarize');
  });

  it('상태 줄: 정상이면 마지막 수집과 다음 브리핑 시각', () => {
    const p = { job: null, startError: null, briefings: briefings({ last_collect_at: '2026-12-03T00:00:00Z', next_at: '2026-12-03T22:00:00Z' }) };
    const s = collectStatus(READY, p as never, Date.parse('2026-12-03T00:06:00Z'));
    expect(s).toEqual({ dot: '', title: '읽기 정상', lines: ['채널 3곳 · 6분 전', '다음 브리핑 내일 07:00'] });
  });

  it('첫 수집 뒤 채널 확인: 0건 채널은 읽기를 꺼 두고, 위 막대 단추에 뺄 수가 붙으며 누르면 첫 브리핑을 시작한다', async () => {
    window.location.hash = '#/briefing';
    const api = mockBridge({
      ...COMMON, 'GET /api/briefings': briefings({ review_pending: true, last_collect_at: '2026-12-03T00:00:00Z' }),
      'GET /api/channels': CH, 'POST /api/channels': { ok: true, count: 2 }, 'POST /api/review/done': { ok: true, started: true }, 'GET /api/state': READY,
    });
    renderWithQuery(<Shell state={READY} />);
    const box = async (name: string) => (await screen.findByRole('checkbox', { name: `${name} 읽기` })) as HTMLInputElement;
    expect((await box('조용한 채널')).checked).toBe(false);
    expect((await box('속보 모음')).checked).toBe(true);
    expect(screen.queryByRole('checkbox', { name: '구독만 한 채널 읽기' })).toBeNull();
    expect(screen.getByRole('heading', { name: '채널 확인' })).toBeTruthy();
    const rows = Array.from(document.querySelectorAll('#ch-review tbody tr'));
    expect(rows.map((x) => x.getAttribute('data-id'))).toEqual(['2', '1', '3']);
    expect(screen.getByRole('button', { name: '1곳 빼고 첫 브리핑 만들기' }).closest('.topbar')).toBeTruthy();
    fireEvent.click(await box('속보 모음'));
    expect(screen.getByRole('button', { name: '2곳 빼고 첫 브리핑 만들기' })).toBeTruthy();
    fireEvent.click(await box('속보 모음'));
    fireEvent.click(screen.getByRole('button', { name: '1곳 빼고 첫 브리핑 만들기' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/channels', { ids: [1, 2] }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/review/done', null));
    expect(window.location.hash).toBe('#/briefing');
  });

  it('채널 확인에서 바꾼 것이 없으면 채널을 다시 저장하지 않고 첫 브리핑만 시작한다', async () => {
    window.location.hash = '#/briefing';
    const api = mockBridge({
      ...COMMON, 'GET /api/briefings': briefings({ review_pending: true, last_collect_at: '2026-12-03T00:00:00Z' }),
      'GET /api/channels': CH, 'POST /api/review/done': { ok: true, started: true }, 'GET /api/state': READY,
    });
    renderWithQuery(<Shell state={READY} />);
    fireEvent.click(await screen.findByRole('checkbox', { name: '조용한 채널 읽기' }));
    fireEvent.click(screen.getByRole('button', { name: '첫 브리핑 만들기' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/review/done', null));
    expect(api).not.toHaveBeenCalledWith('POST', '/api/channels', expect.anything());
  });

  it('검토 표는 수집이 끝난 결과로만 그린다(중간 결과로 제안을 정하지 않는다)', async () => {
    window.location.hash = '#/briefing';
    const api = mockBridge({
      ...COMMON, 'GET /api/collect/status': { ...COLLECT_DONE, state: 'running', rows: COLLECT_DONE.rows.slice(0, 2) },
      'GET /api/briefings': briefings({ review_pending: true }), 'GET /api/channels': CH,
    });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(api).toHaveBeenCalledWith('GET', '/api/collect/status', null));
    await waitFor(() => expect(api).toHaveBeenCalledWith('GET', '/api/channels', null));
    expect(document.querySelector('#ch-review')).toBeNull();
  });

  it('숫자 키로 화면을 옮기고, 입력칸 안에서는 옮기지 않는다. 설정에 브리핑 시각·진단', async () => {
    mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings({ runs: [{ id: 7, status: 'ready', created_at: BRIEF.created_at }] }),
      'GET /api/briefings/7': BRIEF, 'GET /api/briefings/7/chat': { messages: [], pending: false }, 'GET /api/channels': CH });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정');
    fireEvent.keyDown(window, { key: '2' });
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    expect(await screen.findByRole('heading', { name: '채널' })).toBeTruthy();
    expect(await screen.findByText('900')).toBeTruthy(); // 저장된 글로 센 7일 합계
    fireEvent.keyDown(window, { key: '3' });
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    expect(await screen.findByRole('heading', { name: '설정' })).toBeTruthy();
    expect(await screen.findByRole('button', { name: '브리핑 시각 07:00' })).toBeTruthy();
    expect(await screen.findByText('최근 24시간 3회 · 실패 1회')).toBeTruthy();
    expect(screen.getByText(/'맛집' 채널을 읽지 못해/)).toBeTruthy();
    const input = await screen.findByLabelText('관심 종목');
    fireEvent.keyDown(input, { key: '1' });
    expect(window.location.hash).toBe('#/settings');
  });

  it('브리핑 시각: 시를 고르면 화면에만, 분을 고를 때 한 번 저장하고, 단추에서 ↑ 로 15분씩 옮긴다', async () => {
    window.location.hash = '#/settings/brief';
    const api = mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings() });
    renderWithQuery(<Shell state={READY} />);
    const t = (await screen.findByRole('button', { name: '브리핑 시각 07:00' })) as HTMLButtonElement;
    await waitFor(() => expect(t.disabled).toBe(false));
    expect(document.querySelector('input[type="time"]')).toBeNull(); // 브라우저 기본 시각 칸을 쓰지 않는다
    fireEvent.click(t);
    const pop = await screen.findByRole('dialog', { name: '브리핑 시각' });
    expect(within(pop).getAllByRole('option')).toHaveLength(24 + 4);
    fireEvent.click(within(pop).getByRole('option', { name: '06' }));
    expect(screen.getByRole('button', { name: '브리핑 시각 06:00' })).toBeTruthy();
    expect(api).not.toHaveBeenCalledWith('POST', '/api/settings/briefing', { time: '06:00' }); // U-B 18: 분을 고르기 전 값으로 저장하지 않는다
    fireEvent.click(within(screen.getByRole('dialog', { name: '브리핑 시각' })).getByRole('option', { name: '30' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/settings/briefing', { time: '06:30' }));
    expect(screen.queryByRole('dialog', { name: '브리핑 시각' })).toBeNull(); // 분을 고르면 닫힌다
    await waitFor(() => expect(api).toHaveBeenCalledWith('GET', '/api/briefings', null));
    const b = screen.getByRole('button', { name: '브리핑 시각 06:30' });
    fireEvent.keyDown(b, { key: 'ArrowUp' });
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/settings/briefing', { time: '06:45' }));
    expect(document.querySelector('#set-brief')?.textContent).not.toMatch(/저장 중|저장됨/); // 조용히 저장
  });

  it('키 초기화는 확인을 받은 뒤에만 지운다', async () => {
    HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) { this.setAttribute('open', ''); };
    HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) { this.removeAttribute('open'); };
    window.location.hash = '#/settings';
    const api = mockBridge({ ...COMMON, ...SETTINGS, 'GET /api/briefings': briefings(), 'DELETE /api/keys': { ok: true }, 'GET /api/state': STATE0 });
    renderWithQuery(<Shell state={READY} />);
    fireEvent.click(await screen.findByRole('button', { name: '키 초기화' }));
    expect(api).not.toHaveBeenCalledWith('DELETE', '/api/keys', null);
    fireEvent.click(screen.getByRole('button', { name: '지우기', hidden: true }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('DELETE', '/api/keys', null));
  });

  it('채널 화면: 뺀 채널을 다시 넣을 수 있다(바꾸면 위 막대에 바뀐 수·취소·저장)', async () => {
    window.location.hash = '#/channels';
    const after = CH.map((c) => ({ ...c, selected: c.id === 1 || c.id === 3 }));
    const api = mockBridge({ ...COMMON, 'GET /api/briefings': briefings(), 'GET /api/channels': after, 'GET /api/channels/stats': { counting: false, rows: [] },
      'POST /api/channels': { ok: true, count: 3 }, 'GET /api/state': READY });
    renderWithQuery(<Shell state={READY} />);
    const back = (await screen.findByRole('checkbox', { name: '속보 모음 읽기' })) as HTMLInputElement;
    expect(back.checked).toBe(false);
    expect(screen.queryByRole('button', { name: '저장' })).toBeNull(); // 바뀐 게 없으면 저장 단추가 없다
    fireEvent.click(back);
    expect(document.querySelector('#ch-diff')?.textContent).toBe('1곳 넣기');
    fireEvent.click(screen.getByRole('button', { name: '저장' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/channels', { ids: [1, 3, 2] }));
  });
});
