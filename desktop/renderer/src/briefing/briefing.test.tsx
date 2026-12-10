import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState, ChatThread } from '../api/types';
import { Shell } from '../shell/Shell';
import { currentRun, groupRuns, latestRun, runHref, runStep, shownRuns } from '../lib/runs';
import { BRIEF, briefings, COLLECT_DONE } from '../test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from '../test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const RUNS = [{ id: 5, status: 'ready' as const, created_at: '2026-12-01T22:00:00+00:00', items: 4 }, { id: 7, status: 'ready' as const, created_at: BRIEF.created_at, items: 3 }];
// 성격이 붙은 브리핑: 공시 / 미확인(눈에 띄게) / 보도 · 매체 + 원출처 2곳
const NAT = { ...BRIEF, sections: [
  { ...BRIEF.sections[0]!, items: [{ ...BRIEF.sections[0]!.items[0]!, nature: 'disclosure' as const, origins: 1 }] },
  { ...BRIEF.sections[1]!, items: [{ ...BRIEF.sections[1]!.items[0]!, nature: 'unverified' as const }] },
  { ...BRIEF.sections[2]!, items: [{ ...BRIEF.sections[2]!.items[0]!, nature: 'press' as const, source_name: '한국경제', origins: 2 }] },
] };
const EMPTY: ChatThread = { messages: [], pending: false };
const BASE = {
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE,
  'GET /api/briefings': briefings({ runs: RUNS, last_collect_at: '2026-12-02T22:00:00Z' }),
  'GET /api/briefings/7': BRIEF, 'GET /api/briefings/7/chat': EMPTY, 'POST /api/feedback': { ok: true },
};

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

describe('브리핑 문서', () => {
  it('제목(날짜·생성 시각), 머리말, 구역 순서, 소식 없는 관심 종목, 소식 성격·숫자 대조·과거 관련을 그린다', async () => {
    mockBridge({ ...BASE, 'GET /api/briefings/7': NAT });
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' })).toBeTruthy();
    const meta = document.querySelector('#brief-meta')!.textContent!;
    expect(meta).not.toContain('생성'); // 생성 시각은 제목에
    expect(meta).toContain('글 412건 · 항목 3개');
    expect(meta).toContain('요약 Claude');
    expect(Array.from(document.querySelectorAll('.sec-h b')).map((b) => b.textContent)).toEqual(['관심 종목', '관심 섹터', '관심 밖']);
    expect(screen.getByText('새 소식 없음', { exact: false }).textContent).toContain('한빛전자');
    const first = document.querySelector('[data-item="1"]') as HTMLElement;
    expect(within(first).getByText('공시').className).toBe('nat');
    expect(within(first).getByText('지난주 자금 조달 검토 보도가 있었다.')).toBeTruthy();
    const second = document.querySelector('[data-item="2"]') as HTMLElement;
    expect(within(second).getByText('미확인').className).toBe('nat nat-warn'); // 미확인만 눈에 띄게
    expect(second.textContent).not.toContain('원출처 1곳');
    const third = document.querySelector('[data-item="3"]') as HTMLElement;
    expect(within(third).getByText('보도 · 한국경제 · 원출처 2곳').className).toBe('nat');
    expect(document.body.textContent).not.toContain('(풍문)');
    expect(within(second).getByText('요약 1.2조 원 · 원문 1조 원')).toBeTruthy();
    expect(within(second).queryByText('과거')).toBeNull(); // 쌓인 것이 없으면 그 줄은 없다
    expect(screen.queryByRole('complementary')).toBeNull(); // 오른쪽 보조 열 없음(한 열)
    expect(document.body.textContent).not.toMatch(/투자 권유|오늘 일정|지표/);
  });

  it('출처 칩을 누르면 원문 발췌(글자 그대로)와 텔레그램 링크', async () => {
    mockBridge(BASE);
    renderWithQuery(<Shell state={READY} />);
    await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정');
    const chip = within(document.querySelector('[data-item="1"]') as HTMLElement).getByRole('button', { name: /공시 알리미/ });
    fireEvent.click(chip);
    const pop = await screen.findByRole('dialog', { name: '공시 알리미 원문' });
    expect(pop.textContent).toContain('<b>원문</b>'); // 태그가 아니라 글자로
    expect(pop.querySelector('b')).toBeNull();
    const link = within(pop).getByText('원문 열기').closest('a')!;
    expect(link.getAttribute('href')).toBe('https://t.me/disclose_bot/11');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(within(pop).getByText('속보 모음')).toBeTruthy(); // 같은 글을 올린 다른 채널
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('출처는 요약 바로 아래(성격 + 채널 칩), 이전 소식은 따로 떨어진 묶음(날짜 · 한 줄 · 채널, 시간순). 팝업이 섞이지 않고, 대화 답도 같은 말·같은 칩', async () => {
    const I1 = BRIEF.sections[0]!.items[0]!;
    const PAST2 = { ...BRIEF, sections: [{ ...BRIEF.sections[0]!, items: [{ ...I1, past: '11/20 증자설, 11/30 검토 보도.', past_refs: [
      { kind: 'message' as const, id: 90, channel: '2차전지 스크랩', date: '2026-11-30T01:00:00+00:00', excerpt: '자금 조달 방안 검토 중\n둘째 줄', link: 'https://t.me/x/90' },
      { kind: 'item' as const, id: 31, run_id: 5, channel: '이전 브리핑', date: '2026-11-20T22:00:00+00:00', excerpt: '누리배터리 증자설 — 시장에 증자설', link: null },
    ] }] }, BRIEF.sections[1]!, BRIEF.sections[2]!] };
    const CHAT: ChatThread = { pending: false, messages: [
      { id: 1, role: 'user', text: '더 알려줘', item_id: 1, parts: [], sources: [], status: 'done', error: null, created_at: '', mismatch: [] },
      { id: 2, role: 'assistant', text: '', item_id: 1, parts: [{ head: '과거', text: '11/30 자금 조달 검토 보도', cites: [11] }], sources: [I1.sources[0]!],
        status: 'done', error: null, created_at: '', mismatch: [] }] };
    mockBridge({ ...BASE, 'GET /api/briefings/7': PAST2, 'GET /api/briefings/7/chat': CHAT });
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정')).closest('article') as HTMLElement;
    // 출처 줄은 요약 바로 다음, 이전 소식 묶음은 그 뒤에 따로
    const src = it1.querySelector('.it-src') as HTMLElement;
    const past = within(it1).getByRole('region', { name: '이전 소식' });
    expect(it1.querySelector('.it-sum')!.nextElementSibling?.classList.contains('it-meta')).toBe(true);
    expect(it1.querySelector('.it-meta dt')?.textContent).toBe('출처');
    expect(src.compareDocumentPosition(past) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(past).getByRole('heading').textContent).toBe('이전 소식');
    expect(within(past).queryByRole('button', { name: /공시 알리미/ })).toBeNull(); // 출처 칩은 이전 소식에 없다
    const rows = within(past).getAllByRole('button');
    expect(rows.map((r) => Array.from(r.children).map((c) => c.textContent))).toEqual([
      ['11/21', '누리배터리 증자설 — 시장에 증자설', '지난 브리핑'],
      ['11/30', '자금 조달 방안 검토 중', '2차전지 스크랩'],
    ]); // 날짜가 앞, 시간순, 여럿이면 줄마다 원문 첫 줄
    expect(past.textContent).toContain('11/20 증자설, 11/30 검토 보도.'); // AI 문장은 묶음 머리 아래
    // 이전 소식은 그 줄 아래에서 펼친다(떠 있는 팝업이 아니다)
    fireEvent.click(rows[1]!);
    const open = within(past).getByRole('region', { name: '11/30 2차전지 스크랩' });
    expect(open.textContent).toContain('둘째 줄');
    expect(within(open).getByText('원문 열기').closest('a')!.getAttribute('href')).toBe('https://t.me/x/90');
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(rows[0]!);
    expect(within(past).getByText('브리핑 열기').getAttribute('href')).toBe('#/briefing/5/31'); // 그 브리핑의 그 항목으로(문서 맨 위가 아니라)
    // 출처 칩은 출처 팝업만
    const chip = within(src).getByRole('button', { name: /공시 알리미/ });
    fireEvent.click(chip);
    const pop = await screen.findByRole('dialog', { name: '공시 알리미 원문' });
    expect(pop.textContent).toMatch(/^출처공시 알리미/);
    expect(pop.textContent).not.toContain('자금 조달 방안');
    expect(past.contains(pop)).toBe(false);
    // 대화 답: 머리 '과거'는 '이전 소식', 칩은 출처 칩과 같은 칩
    const conv = document.querySelector('#conv') as HTMLElement;
    expect(conv.querySelector('.a-sec h4')?.textContent).toBe('이전 소식');
    const answerChip = within(conv).getByRole('button', { name: chip.textContent! });
    expect(answerChip.className).toBe(chip.className.replace(' on', ''));
  });

  it('이전 소식이 하나면 한 줄은 AI 과거 문장(앞 날짜는 날짜 칸으로), 없으면 묶음을 그리지 않는다', async () => {
    const I1 = BRIEF.sections[0]!.items[0]!;
    mockBridge({ ...BASE, 'GET /api/briefings/7': { ...BRIEF, sections: [{ ...BRIEF.sections[0]!, items: [{ ...I1, past: '11/30 자금 조달 검토 보도가 있었다.' }] },
      BRIEF.sections[1]!, BRIEF.sections[2]!] } });
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정')).closest('article') as HTMLElement;
    const row = within(within(it1).getByRole('region', { name: '이전 소식' })).getByRole('button');
    expect(Array.from(row.children).map((c) => c.textContent)).toEqual(['11/30', '자금 조달 검토 보도가 있었다.', '2차전지 스크랩']);
    const it2 = document.querySelector('[data-item="2"]') as HTMLElement;
    expect(it2.querySelector('.it-past')).toBeNull();
    expect(it2.textContent).not.toContain('이전 소식');
  });

  it('요약 없이 만든 브리핑은 머리말에 요약 없음 + 다시 요약, 그리고 실제 오류', async () => {
    let calls = 0;
    const api = mockBridge({ ...BASE, 'GET /api/briefings/7': { ...BRIEF, status: 'ready_degraded', backend: null, error: '구독 사용 한도 도달' },
      'POST /api/briefings/7/resummarize': () => { calls += 1; return { ok: true }; } });
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByText('요약 없음')).toBeTruthy();
    expect(screen.getByText('구독 사용 한도 도달')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '다시 요약' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/resummarize', null));
    expect(calls).toBe(1);
  });

  it('항목 0개 브리핑(AI 를 부르지 않음)은 머리말에 빈 "요약" 꼬리를 남기지 않는다', async () => {
    mockBridge({ ...BASE, 'GET /api/briefings/7': { ...BRIEF, backend: null, model: null, stats: { ...BRIEF.stats, items: 0 }, sections: [] } });
    renderWithQuery(<Shell state={READY} />);
    await waitFor(() => expect(document.querySelector('#brief-meta')?.textContent).toContain('항목 0개'));
    expect(document.querySelector('#brief-meta')?.textContent).not.toMatch(/요약/);
  });

  it('못 읽은 채널 수는 채널 화면으로 가는 링크, 숨긴 종목은 하나씩 다시 보기', async () => {
    const api = mockBridge({ ...BASE, 'GET /api/briefings/7': { ...BRIEF, stats: { ...BRIEF.stats, collect_failed: 2, failed_channels: ['맛집', '여행'] },
      muted: [{ id: 9, name: '가람조선', until: '2026-12-31T00:00:00+09:00' }] }, 'DELETE /api/muted/9': { ok: true } });
    renderWithQuery(<Shell state={READY} />);
    const failed = (await screen.findByText('2곳 못 읽음')).closest('a')!;
    expect(failed.getAttribute('href')).toBe('#/channels');
    fireEvent.click(screen.getByRole('button', { name: '숨김 1' }));
    const pop = await screen.findByRole('dialog', { name: '숨긴 종목' });
    expect(pop.textContent).toContain('가람조선');
    expect(within(pop).queryByRole('button', { name: '모두 다시 보기' })).toBeNull(); // 하나뿐이면 '모두'는 없다
    fireEvent.click(within(pop).getByRole('button', { name: '다시 보기' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('DELETE', '/api/muted/9', null));
  });
});

describe('피드백', () => {
  it('유용은 다시 누르면 취소, 무관은 누르면 끝(이유를 다시 묻지 않는다)', async () => {
    const api = mockBridge(BASE);
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정')).closest('article') as HTMLElement;
    const useful = within(it1).getByRole('button', { name: '유용' });
    fireEvent.click(useful);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'useful', reason: null }));
    expect(useful.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(useful);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'none', reason: null }));
    fireEvent.click(within(it1).getByRole('button', { name: '무관' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'irrelevant', reason: null }));
    expect(within(it1).getByRole('group').querySelectorAll('button').length).toBe(2); // 평가 둘, 더 알려줘는 따로
    expect(it1.querySelectorAll('.fb button').length).toBe(3);
  });

  it('키보드: 항목에 초점을 두고 U 로 유용', async () => {
    const api = mockBridge(BASE);
    renderWithQuery(<Shell state={READY} />);
    const it2 = (await screen.findByText('가람조선, LNG선 4척 수주 임박설')).closest('article') as HTMLElement;
    it2.focus();
    fireEvent.keyDown(it2, { key: 'u' });
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 2, value: 'useful', reason: null }));
  });
});

describe('이어지는 대화', () => {
  it('더 알려줘는 피드백을 남기고 그 항목으로 질문한다. 답에는 출처 칩', async () => {
    let thread: ChatThread = EMPTY;
    const api = mockBridge({
      ...BASE,
      'GET /api/briefings/7/chat': () => thread,
      'POST /api/briefings/7/chat': () => {
        thread = { pending: false, messages: [
          { id: 1, role: 'user', text: '더 알려줘', parts: [], sources: [], status: 'done', error: null, item_id: 1, created_at: '', mismatch: [] },
          { id: 2, role: 'assistant', text: '', parts: [{ text: '공시 알리미는 신주 1,200만 주를 발행한다고 했다.', cites: [11] }],
            sources: [BRIEF.sections[0]!.items[0]!.sources[0]!], status: 'done', error: null, item_id: 1, created_at: '', mismatch: [] },
        ] };
        return { ok: true, message_id: 2 };
      },
    });
    renderWithQuery(<Shell state={READY} />);
    const it1 = (await screen.findByText('누리배터리, 1,800억 원 주주배정 유상증자 결정')).closest('article') as HTMLElement;
    fireEvent.click(within(it1).getByRole('button', { name: '더 알려줘' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/feedback', { item_id: 1, value: 'more', reason: null }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/chat', { text: '더 알려줘', item_id: 1 }));
    await waitFor(() => expect(document.querySelector('#conv .q')?.textContent).toBe('1. 누리배터리, 1,800억 원 주주배정 유상증자 결정 더 알려줘'));
    const conv = document.querySelector('#conv') as HTMLElement;
    const cite = await within(conv).findByRole('button', { name: /^공시 알리미 (\d\d\/\d\d )?\d\d:\d\d( 외 \d+곳)?$/, expanded: false });
    expect(cite.className).toContain('cite');
    fireEvent.click(cite);
    expect(await screen.findByRole('dialog', { name: '공시 알리미 원문' })).toBeTruthy();
  });

  it('입력칸에서 Enter 로 보내고, 답을 기다리는 동안 진행 표시', async () => {
    let thread: ChatThread = { pending: false, messages: [] };
    const api = mockBridge({
      ...BASE,
      'GET /api/briefings/7/chat': () => thread,
      'POST /api/briefings/7/chat': (body: unknown) => {
        thread = { pending: true, messages: [
          { id: 1, role: 'user', text: (body as { text: string }).text, parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [] },
          { id: 2, role: 'assistant', text: '', parts: [], sources: [], status: 'pending', error: null, item_id: null, created_at: '', mismatch: [] },
        ] };
        return { ok: true, message_id: 2 };
      },
    });
    renderWithQuery(<Shell state={READY} />);
    const box = await screen.findByLabelText('질문');
    fireEvent.change(box, { target: { value: '세종바이오 발표일은?' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/chat', { text: '세종바이오 발표일은?', item_id: null }));
    expect(await screen.findByText('답 쓰는 중')).toBeTruthy();
    expect(screen.getByText('세종바이오 발표일은?')).toBeTruthy();
    expect((screen.getByRole('button', { name: '보내기' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('웹 검색 스위치에 초점이 있을 때 Enter 는 보내기(스위치는 그대로 켠 채 보냄), 보내는 사이에 새로 적은 글은 남는다', async () => {
    let release: () => void = () => {};
    const api = mockBridge({ ...BASE, 'POST /api/briefings/7/chat': () => new Promise((r) => { release = () => r({ ok: true, message_id: 2 }); }) });
    renderWithQuery(<Shell state={READY} />);
    const box = (await screen.findByLabelText('질문')) as HTMLTextAreaElement;
    const sw = screen.getByRole('switch', { name: '웹 검색' });
    fireEvent.click(sw);
    fireEvent.change(box, { target: { value: '세종바이오 임상 일정' } });
    fireEvent.keyDown(sw, { key: 'Enter' });
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/chat', { text: '세종바이오 임상 일정', item_id: null, web: true }));
    fireEvent.change(box, { target: { value: '다음 질문' } });
    release();
    await waitFor(() => expect(api.mock.calls.filter((c) => c[0] === 'GET' && c[1] === '/api/briefings/7/chat').length).toBeGreaterThan(1));
    expect(box.value).toBe('다음 질문');
  });

  it('기다리던 답이 오면 그 질문을 화면 위로 올려 답이 보이게 한다(답 쓰는 중이 보이던 경우)', async () => {
    const msg = (id: number, role: 'user' | 'assistant', text: string, status: 'done' | 'pending') =>
      ({ id, role, text, parts: role === 'assistant' && status === 'done' ? [{ text, cites: [] }] : [], sources: [], status, error: null, item_id: null, created_at: '', mismatch: [] });
    let thread: ChatThread = { pending: false, messages: [] };
    let served = 0;
    mockBridge({
      ...BASE,
      'GET /api/briefings/7/chat': () => {
        if (thread.pending && served++ > 0) thread = { pending: false, messages: [msg(1, 'user', '발표일은?', 'done'), msg(2, 'assistant', '12/10 발표', 'done')] };
        return thread;
      },
      'POST /api/briefings/7/chat': () => {
        thread = { pending: true, messages: [msg(1, 'user', '발표일은?', 'done'), msg(2, 'assistant', '', 'pending')] };
        return { ok: true, message_id: 2 };
      },
    });
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const r = this.classList.contains('main') ? [0, 800] : this.dataset.msg === '2' ? [700, 740] : [0, 0];
      return { top: r[0], bottom: r[1], left: 0, right: 0, width: 0, height: r[1]! - r[0]!, x: 0, y: r[0], toJSON() {} } as DOMRect;
    });
    const scrolled: string[] = [];
    const orig = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = function (this: HTMLElement) { scrolled.push(this.dataset.msg ?? this.className); } as never;
    try {
      renderWithQuery(<Shell state={READY} />);
      const box = await screen.findByLabelText('질문');
      fireEvent.change(box, { target: { value: '발표일은?' } });
      fireEvent.keyDown(box, { key: 'Enter' });
      expect(await screen.findByText('답 쓰는 중')).toBeTruthy();
      await screen.findByText(/12\/10 발표/, undefined, { timeout: 4000 });
      await waitFor(() => expect(scrolled).toContain('1'));
    } finally {
      rect.mockRestore();
      HTMLElement.prototype.scrollIntoView = orig;
    }
  });
});

describe('브리핑 기록(사이드바)', () => {
  it('날짜 묶음 아래 시각 · 항목 N · 질문 N, 지금 보는 것 표시. 누르면 그 브리핑과 그 대화, 지난 것을 보면 위 막대에 지난 브리핑 + 최신으로', async () => {
    const OLD = { ...BRIEF, id: 5, created_at: '2026-12-01T22:00:00+00:00', sections: [], quiet: [] };
    const OLD_CHAT: ChatThread = { pending: false, messages: [
      { id: 1, role: 'user', text: '지난 질문', parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [] }] };
    const runs = [{ ...RUNS[0]!, questions: 2 }, RUNS[1]!];
    const api = mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs }), 'GET /api/briefings/5': OLD, 'GET /api/briefings/5/chat': OLD_CHAT });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    expect(screen.queryByRole('listbox')).toBeNull(); // 제목의 작은 목록은 없다
    expect(screen.queryByRole('button', { name: /12월 3일/ })).toBeNull(); // 제목은 단추가 아니다
    expect(screen.queryByRole('button', { name: /이전 브리핑|다음 브리핑/ })).toBeNull(); // ‹ › 단추 없음
    const nav = screen.getByRole('navigation', { name: '브리핑 기록' });
    expect(within(nav).getAllByRole('region').map((g) => g.getAttribute('aria-label'))).toEqual(['12월 3일 목요일', '12월 2일 수요일']);
    const rows = within(nav).getAllByRole('link');
    expect(rows.map((r) => r.textContent)).toEqual(['07:00 · 항목 3', '07:00 · 항목 4 · 질문 2']);
    expect(rows.map((r) => r.getAttribute('href'))).toEqual(['#/briefing', '#/briefing/5']); // 최신은 번호 없이(새 브리핑을 따라간다)
    expect(rows[0]!.getAttribute('aria-current')).toBe('true');
    expect(document.querySelector('#brief-past')).toBeNull();
    fireEvent.click(rows[1]!);
    await waitFor(() => expect(window.location.hash).toBe('#/briefing/5'));
    expect(await screen.findByRole('heading', { level: 1, name: '12월 2일 수요일 07:00' })).toBeTruthy();
    expect(await screen.findByText('지난 질문')).toBeTruthy(); // 대화도 그 브리핑의 것
    await waitFor(() => expect(api).toHaveBeenCalledWith('GET', '/api/briefings/5/chat', null));
    expect(rows[1]!.getAttribute('aria-current')).toBe('true');
    expect(rows[0]!.getAttribute('aria-current')).toBeNull();
    expect(document.querySelector('#brief-past')?.textContent).toBe('지난 브리핑');
    fireEvent.click(screen.getByRole('button', { name: '최신으로' }));
    expect(window.location.hash).toBe('#/briefing');
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    expect(screen.queryByRole('button', { name: '최신으로' })).toBeNull();
    await waitFor(() => expect(document.activeElement?.id).toBe('brief-title')); // 사라진 단추 대신 새 문서의 제목에 초점
    // 다른 화면에서는 지금 보는 줄이 없고, 누르면 브리핑 화면으로
    window.location.hash = '#/settings';
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await waitFor(() => expect(document.querySelector('.app')?.getAttribute('data-view')).toBe('settings'));
    expect(within(screen.getByRole('navigation', { name: '브리핑 기록' })).getAllByRole('link').some((r) => r.getAttribute('aria-current'))).toBe(false);
  });

  it('같은 날 여러 개면 그 날 묶음 안에 최신 시각부터, 요약 없음 표시. 키보드: 기록은 Tab 한 번 + ↑↓, 화면 어디서나 [ ] 로 이전·다음', async () => {
    const R3 = [...RUNS, { id: 8, status: 'ready_degraded' as const, created_at: '2026-12-03T09:02:00+00:00', items: 2 }];
    const B8 = { ...BRIEF, id: 8, status: 'ready_degraded' as const, created_at: '2026-12-03T09:02:00+00:00', window_start: BRIEF.window_end,
      window_end: '2026-12-03T09:00:00+00:00', sections: [], quiet: [] };
    mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs: R3 }), 'GET /api/briefings/8': B8, 'GET /api/briefings/8/chat': EMPTY });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 18:02' });
    expect(document.querySelector('#brief-window')?.textContent).toBe('07:00 – 18:00'); // 같은 날이면 시각만: 지난 브리핑 뒤의 새 글
    const nav = screen.getByRole('navigation', { name: '브리핑 기록' });
    const day = within(nav).getAllByRole('region')[0]!;
    expect(within(day).getAllByRole('link').map((r) => r.textContent)).toEqual(['18:02 · 항목 2 · 요약 없음', '07:00 · 항목 3']);
    const rows = within(nav).getAllByRole('link');
    expect(rows.map((r) => r.tabIndex)).toEqual([0, -1, -1]); // 목록 전체가 Tab 한 번(지금 보는 줄)
    rows[0]!.focus();
    fireEvent.keyDown(rows[0]!, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(rows[1]);
    fireEvent.keyDown(rows[1]!, { key: 'End' });
    expect(document.activeElement).toBe(rows[2]);
    rows[2]!.blur();
    fireEvent.keyDown(window, { key: '[', code: 'BracketLeft' });
    expect(window.location.hash).toBe('#/briefing/7');
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    fireEvent.keyDown(window, { key: ']', code: 'BracketRight' });
    expect(window.location.hash).toBe('#/briefing');
  });

  it('날짜 칸은 오늘 · 어제 · 날짜(다른 해는 해가 바뀌는 자리에 한 줄), 묶음과 그 안은 최신부터', () => {
    const now = Date.parse('2026-12-05T03:00:00Z'); // 12/05 12:00
    const r = (id: number, created_at: string) => ({ id, status: 'ready' as const, created_at });
    const g = groupRuns([r(1, '2025-12-31T01:00:00Z'), r(2, '2026-12-02T22:00:00Z'), r(3, '2026-12-03T22:00:00Z'), r(4, '2026-12-04T22:00:00Z'), r(5, '2026-12-05T02:00:00Z')], now);
    expect(g.map((x) => [x.label, x.runs.map((y) => y.id)])).toEqual([['오늘', [5, 4]], ['어제', [3]], ['12/03 목', [2]], ['12/31 수', [1]]]);
    expect(g.map((x) => x.year)).toEqual([null, null, null, '2025']); // 좁은 날짜 칸에 '2025/12/31 수'가 들어가지 않는다
    expect(g[0]!.title).toBe('12월 5일 토요일');
  });

  it('H-UI: 항목도 질문도 없는 정한 시각·놓친 브리핑은 기록·[ ]·최신에서 빠진다(지금 보는 것만 보인다)', () => {
    const r = (id: number, trigger: string, items: number, questions = 0) => ({ id, status: 'ready' as const, created_at: `2026-12-0${id}T22:00:00Z`, trigger, items, questions });
    const runs = [r(1, 'first', 3), r(2, 'schedule', 0), r(3, 'catchup', 0, 1), r(4, 'manual', 0), r(5, 'schedule', 2), r(6, 'schedule', 0)];
    expect(shownRuns(runs, null).map((x) => x.id)).toEqual([1, 3, 4, 5]); // 물은 것이 있거나 직접 만든 것은 남는다
    expect(shownRuns(runs, 6).map((x) => x.id)).toEqual([1, 3, 4, 5, 6]);
    expect(latestRun(runs)).toBe(5);
    expect(currentRun(runs, null)).toBe(5);
    expect(runHref(runs, 5)).toBe('#/briefing');
    expect(runHref(runs, 1, 31)).toBe('#/briefing/1/31');
    expect(runStep(runs, 3, -1)).toBe(1); // 2 를 건너뛴다
    expect(runStep(runs, 5, 1)).toBeNull(); // 뒤의 빈 브리핑은 없다
    expect(latestRun([r(1, 'schedule', 0)])).toBe(1); // 모두 비었으면 마지막
  });

  it('H-UI: 석 달치 기록은 날짜 칸 + 시각 줄(날짜 머리 줄 없음), PageUp·PageDown 으로 쪽 넘기기, 빈 정한 시각 브리핑은 줄이 없다', async () => {
    const runs = Array.from({ length: 60 }, (_, i) => ({ id: i + 1, status: 'ready' as const, trigger: i % 7 === 3 ? 'schedule' : 'manual',
      created_at: new Date(Date.parse('2026-09-01T22:00:00Z') + i * 86_400_000).toISOString(), items: i % 7 === 3 ? 0 : 2 }));
    mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs }), 'GET /api/briefings/60': { ...BRIEF, id: 60, created_at: runs[59]!.created_at }, 'GET /api/briefings/60/chat': EMPTY });
    renderWithQuery(<Shell state={READY} />);
    const nav = await screen.findByRole('navigation', { name: '브리핑 기록' });
    const rows = within(nav).getAllByRole('link');
    expect(rows).toHaveLength(60 - runs.filter((x) => x.items === 0).length);
    expect(rows.some((a) => /항목 0/.test(a.textContent ?? ''))).toBe(false);
    expect(nav.querySelectorAll('.rl-g > .rl-day')).toHaveLength(rows.length); // 하루 한 줄씩: 날짜는 줄 왼쪽 칸
    rows[0]!.focus();
    Object.defineProperty(nav, 'clientHeight', { value: 280, configurable: true });
    fireEvent.keyDown(rows[0]!, { key: 'PageDown' });
    expect(document.activeElement).toBe(rows[6]); // 280 / 36(이름 줄 + 시각 줄) - 1 = 6 줄
    fireEvent.keyDown(rows[6]!, { key: 'PageUp' });
    expect(document.activeElement).toBe(rows[0]);
    expect(document.activeElement).toBe(rows[0]);
  });

  it('좁은 창: 기록 단추·상태 점을 누르면 사이드바가 펼쳐져 기록과 상태 글이 보이고, Esc 로 닫힌다', async () => {
    const mm = vi.fn((q: string) => ({ matches: q.includes('max-width: 1000px'), addEventListener: vi.fn(), removeEventListener: vi.fn() }));
    vi.stubGlobal('matchMedia', mm);
    try {
      mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs: RUNS, last_collect_at: new Date().toISOString() }) });
      renderWithQuery(<Shell state={READY} />);
      await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
      expect(screen.queryByRole('navigation', { name: '브리핑 기록' })).toBeNull(); // 접힌 사이드바: 단추만
      const status = document.querySelector('#side-status') as HTMLButtonElement;
      expect(status.textContent).toContain('읽기 정상'); // 점만이 아니라 상태 글이 단추 이름
      const open = screen.getByRole('button', { name: '브리핑 기록' });
      fireEvent.click(open);
      expect(document.querySelector('.app')!.hasAttribute('data-drawer')).toBe(true);
      const nav = screen.getByRole('navigation', { name: '브리핑 기록' });
      await waitFor(() => expect(document.activeElement).toBe(within(nav).getAllByRole('link')[0]));
      expect(document.querySelector('#collect-status .txt')?.textContent).toContain('읽기 정상');
      fireEvent.keyDown(window, { key: 'Escape' });
      await waitFor(() => expect(document.querySelector('.app')!.hasAttribute('data-drawer')).toBe(false));
      expect(document.activeElement).toBe(screen.getByRole('button', { name: '브리핑 기록' }));
      // 상태 점으로도 펼치고, 기록에서 고르면 닫힌다
      fireEvent.click(document.querySelector('#side-status')!);
      fireEvent.click(within(screen.getByRole('navigation', { name: '브리핑 기록' })).getAllByRole('link')[1]!);
      await waitFor(() => expect(document.querySelector('.app')!.hasAttribute('data-drawer')).toBe(false));
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('지난 브리핑을 보던 중에 새 브리핑이 생기면 새 브리핑으로 옮기고 맨 위로. 새 브리핑의 대화는 비어 있다', async () => {
    const scrolls: unknown[] = [];
    HTMLElement.prototype.scrollTo = vi.fn(function scrollTo(this: HTMLElement, o?: unknown) { if (this.classList.contains('main')) scrolls.push(o); }) as never;
    const OLD = { ...BRIEF, id: 5, created_at: '2026-12-01T22:00:00+00:00', sections: [], quiet: [] };
    const OLD_CHAT: ChatThread = { pending: false, messages: [
      { id: 1, role: 'user', text: '지난 질문', parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [] }] };
    const NEW = { ...BRIEF, id: 9, created_at: '2026-12-03T09:30:00+00:00', sections: [], quiet: [] };
    let n = 0;
    window.location.hash = '#/briefing/5';
    mockBridge({ ...BASE, 'GET /api/briefings/5': OLD, 'GET /api/briefings/5/chat': OLD_CHAT, 'GET /api/briefings/9': NEW, 'GET /api/briefings/9/chat': EMPTY,
      'GET /api/briefings': () => (n++ < 1
        ? briefings({ runs: RUNS, job: { kind: 'brief', trigger: 'manual', phase: 'summarize', done: 0, total: 0, current: null, run_id: 9, started_at: '' } })
        : briefings({ runs: [...RUNS, { id: 9, status: 'ready', created_at: NEW.created_at, items: 0 }] })) });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 2일 수요일 07:00' });
    expect(await screen.findByText('지난 질문')).toBeTruthy();
    await waitFor(() => expect(window.location.hash).toBe('#/briefing'), { timeout: 4000 });
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    expect(await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 18:30' })).toBeTruthy();
    expect(screen.queryByText('지난 질문')).toBeNull();
    expect(document.querySelectorAll('#conv .q, #conv .a')).toHaveLength(0);
    expect(scrolls.at(-1)).toEqual({ top: 0 });
  });

  it('보내지 않은 질문 칸 글은 브리핑마다 남는다', async () => {
    const OLD = { ...BRIEF, id: 5, created_at: '2026-12-01T22:00:00+00:00', sections: [], quiet: [] };
    mockBridge({ ...BASE, 'GET /api/briefings/5': OLD, 'GET /api/briefings/5/chat': EMPTY });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    fireEvent.change(screen.getByLabelText('질문'), { target: { value: '적던 질문' } });
    fireEvent.keyDown(window, { key: '[', code: 'BracketLeft' });
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await screen.findByRole('heading', { level: 1, name: '12월 2일 수요일 07:00' });
    expect((screen.getByLabelText('질문') as HTMLTextAreaElement).value).toBe('');
    fireEvent.keyDown(window, { key: ']', code: 'BracketRight' });
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    expect((screen.getByLabelText('질문') as HTMLTextAreaElement).value).toBe('적던 질문');
  });

  it('새 글 읽고 만들기: 누르면 시작하고, 진행은 새 글 읽기 → 요약으로 보인다', async () => {
    let calls = 0;
    const api = mockBridge({
      ...BASE, 'POST /api/briefings/run': { ok: true },
      'GET /api/briefings': () => (calls++ === 0 ? briefings({ runs: RUNS })
        : briefings({ runs: RUNS, job: { kind: 'brief', trigger: 'manual', phase: 'collect', done: 2, total: 12, current: 'A', run_id: 9, started_at: '' } })),
    });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    expect(screen.queryByRole('button', { name: '지금 만들기' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '새 글 읽고 만들기' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/run', null));
    await waitFor(() => expect(document.querySelector('#brief-running')?.textContent).toBe('새 글 읽는 중2 / 12곳'));
    // 도는 동안은 aria-disabled(키보드로 누른 단추에 초점이 남는다), 다시 눌러도 요청을 또 보내지 않는다
    const now = screen.getByRole('button', { name: '새 글 읽고 만들기' }) as HTMLButtonElement;
    expect(now.getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(now);
    expect(api.mock.calls.filter((c) => c[1] === '/api/briefings/run')).toHaveLength(1);
  });

  it('새 글이 0건이라 만들지 않았으면 상태값으로, 지난 브리핑 뒤 글이 있으면 그 수를 보인다', async () => {
    mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs: RUNS,
      last: { kind: 'brief', trigger: 'manual', ok: true, error: null, warnings: [], finished_at: '2026-12-03T05:02:00+00:00', run_id: 9, skipped: 'no_new', new_messages: 0 },
      pending: { messages: 0, since: BRIEF.window_end } }) });
    renderWithQuery(<Shell state={READY} />);
    expect((await screen.findByText('새 글 없음 · 14:02')).id).toBe('brief-running');
    cleanup();
    mockBridge({ ...BASE, 'GET /api/briefings': briefings({ runs: RUNS, pending: { messages: 23, since: BRIEF.window_end } }) });
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByText('새 글 23건')).toBeTruthy();
  });

  it('머리말에 기간(지난 브리핑 끝 – 이번 끝)이 보인다', async () => {
    mockBridge(BASE);
    renderWithQuery(<Shell state={READY} />);
    await screen.findByRole('heading', { level: 1, name: '12월 3일 목요일 07:00' });
    expect(document.querySelector('#brief-window')?.textContent).toBe('12/02 07:00 – 12/03 07:00'); // 날이 다르면 날짜까지
  });
});
