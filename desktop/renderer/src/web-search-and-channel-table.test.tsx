// I4 화면 시험: 웹 검색 스위치와 웹 출처 칩, 채널 고르기 숫자·정렬, 새 채널 읽기 → 브리핑에 반영, 설정 > 관심(섹터·매크로 선택지), 시각 계산.
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState, ChannelStats, ChatThread } from './api/types';
import { stepHm } from './components/TimePicker';
import { idleText, jobText } from './lib/jobs';
import { Shell } from './shell/Shell';
import { BRIEF, briefings, CH, COLLECT_DONE, job, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
const RUNS = [{ id: 7, status: 'ready' as const, created_at: BRIEF.created_at }];
const BASE = {
  'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE,
  'GET /api/briefings': briefings({ runs: RUNS, last_collect_at: '2026-12-02T22:00:00Z' }),
  'GET /api/briefings/7': BRIEF, 'POST /api/feedback': { ok: true },
};

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

describe('대화: 웹 검색', () => {
  it('스위치를 켠 질문에만 web 을 보내고 보낸 뒤에는 꺼진다. 웹 출처는 사이트 이름 링크(https 만)로, 텔레그램 칩과 다른 모양', async () => {
    let thread: ChatThread = { messages: [], pending: false };
    const bodies: unknown[] = [];
    const api = mockBridge({
      ...BASE,
      'GET /api/briefings/7/chat': () => thread,
      'POST /api/briefings/7/chat': (body: unknown) => {
        bodies.push(body);
        thread = { pending: false, messages: [
          { id: 1, role: 'user', text: '세종바이오 일정', parts: [], sources: [], status: 'done', error: null, item_id: null, created_at: '', mismatch: [], web: true },
          { id: 2, role: 'assistant', text: '', status: 'done', error: null, item_id: null, created_at: '', mismatch: [],
            parts: [
              { text: '12월 10일 톱라인 공시 예정', cites: [11] },
              { text: '학회 발표는 내년 3월', cites: [], web: [
                { url: 'https://news.example.com/a/1', title: '가상 기사 <b>제목</b>', site: 'news.example.com' },
                { url: 'http://bad.example/x', title: 'http', site: 'bad.example' }] },
            ],
            sources: [BRIEF.sections[0]!.items[0]!.sources[0]!] },
        ] };
        return { ok: true, message_id: 2 };
      },
    });
    renderWithQuery(<Shell state={READY} />);
    const sw = await screen.findByRole('switch', { name: '웹 검색' });
    expect(sw.getAttribute('aria-checked')).toBe('false'); // 기본은 끔
    fireEvent.click(sw);
    expect(sw.getAttribute('aria-checked')).toBe('true');
    fireEvent.change(screen.getByLabelText('질문'), { target: { value: '세종바이오 일정' } });
    fireEvent.keyDown(screen.getByLabelText('질문'), { key: 'Enter' });
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/7/chat', { text: '세종바이오 일정', item_id: null, web: true }));
    await waitFor(() => expect(screen.getByRole('switch', { name: '웹 검색' }).getAttribute('aria-checked')).toBe('false'));
    // 질문 말풍선에 웹 검색 표시
    expect(document.querySelector('.q[data-web="1"] .q-tag')?.textContent).toBe('웹 검색');
    // 텔레그램 근거는 채운 칩(button.cite), 웹은 테두리 칩(a.cite-web) — 사이트 이름 → 바깥 링크
    const web = (await screen.findByRole('link', { name: 'news.example.com' })) as HTMLAnchorElement;
    expect(web.className).toBe('cite-web');
    expect(web.getAttribute('href')).toBe('https://news.example.com/a/1');
    expect(web.target).toBe('_blank');
    expect(web.title).toBe('가상 기사 <b>제목</b>');
    // 채널 이름 + 시각(다른 날이면 날짜도) + 퍼 나른 채널 수. 브리핑 항목의 '출처' 칩과 같은 칩
    const chip = within(document.querySelector('#conv') as HTMLElement).getByRole('button', { name: /^공시 알리미 (\d\d\/\d\d )?\d\d:\d\d( 외 \d+곳)?$/ });
    expect(chip.className).toContain('cite');
    const itemChip = within(document.querySelector('[data-item="1"]') as HTMLElement).getByRole('button', { name: chip.textContent! });
    expect(itemChip.className).toBe(chip.className);
    // https 가 아닌 주소는 링크로 그리지 않는다
    expect(screen.queryByRole('link', { name: 'bad.example' })).toBeNull();
    expect(screen.getByText('bad.example').tagName).toBe('SPAN');
    expect(document.querySelector('#conv .a b')).toBeNull(); // 제목의 태그는 글자 그대로(title 속성)
    // 다음 질문은 web 없이
    fireEvent.change(screen.getByLabelText('질문'), { target: { value: '한빛전자 계약' } });
    fireEvent.keyDown(screen.getByLabelText('질문'), { key: 'Enter' });
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toEqual({ text: '한빛전자 계약', item_id: null });
  });
});

const STATS: ChannelStats = {
  counting: false, done: 1, total: 1, stopped: null,
  rows: [{ id: 1, total: 100, per_day: 14.3, last24h: 12, source: 'store' }, { id: 4, total: 352, per_day: 50.3, last24h: 40, source: 'estimate' }],
};

describe('채널 화면', () => {
  it('표 하나(체크 = 읽기): 7일 합계·최근 24시간(하루 평균 없음), 어림값은 ≈, 모르면 –, 읽는 채널이 위', async () => {
    window.location.hash = '#/channels';
    const ch = [...CH, { id: 5, title: '새로 구독', username: null, selected: false, participants: 5 }];
    mockBridge({ ...BASE, 'GET /api/channels': ch, 'GET /api/channels/stats': STATS });
    renderWithQuery(<Shell state={READY} />);
    await screen.findByText('≈352');
    const rows = () => Array.from(document.querySelectorAll('#ch-review tbody tr')).map((tr) => tr.getAttribute('data-id'));
    expect(rows()).toEqual(['2', '1', '3', '4', '5']); // 읽는 채널(합계순) 다음 안 읽는 채널
    const r4 = document.querySelector('#ch-review tr[data-id="4"]') as HTMLElement;
    expect(within(r4).getByText('≈352')).toBeTruthy();
    expect(screen.queryByRole('columnheader', { name: '하루 평균' })).toBeNull();
    expect(within(document.querySelector('#ch-review tr[data-id="1"]') as HTMLElement).getByText('100')).toBeTruthy();
    expect(within(document.querySelector('#ch-review tr[data-id="5"]') as HTMLElement).getAllByText('–').length).toBe(2);
    expect(screen.getByRole('columnheader', { name: '7일 합계' })).toBeTruthy();
    expect(screen.getByRole('columnheader', { name: '마지막 읽기' })).toBeTruthy();
    expect((screen.getByRole('checkbox', { name: '속보 모음 읽기' }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole('checkbox', { name: '구독만 한 채널 읽기' }) as HTMLInputElement).checked).toBe(false);
    fireEvent.change(screen.getByLabelText('채널 찾기'), { target: { value: '속보' } });
    expect(rows()).toEqual(['2']);
  });

  it('마지막 읽기 칸: 읽지 못한 채널은 빨간 글자 못 읽음, 사유는 title, 좁아도 숨기지 않는다', async () => {
    window.location.hash = '#/channels';
    const rowsWithErr = COLLECT_DONE.rows.map((r) => (r.id === 3 ? { ...r, last_error: '읽기 실패' } : { ...r, last_ok_at: '2026-12-03T00:00:00Z' }));
    mockBridge({ ...BASE, 'GET /api/channels': CH, 'GET /api/channels/stats': STATS, 'GET /api/collect/status': { ...COLLECT_DONE, rows: rowsWithErr } });
    renderWithQuery(<Shell state={READY} />);
    const cell = await screen.findByText('못 읽음');
    expect(cell.className).toContain('err-t');
    expect(cell.className).not.toContain('col-hide');
    expect(cell.getAttribute('title')).toBe('읽기 실패');
    expect(cell.closest('tr')?.getAttribute('data-id')).toBe('3');
  });

  it('세는 중이면 진행을 보인다', async () => {
    window.location.hash = '#/channels';
    mockBridge({ ...BASE, 'GET /api/channels': CH, 'GET /api/channels/stats': { ...STATS, counting: true, done: 3, total: 40 } });
    renderWithQuery(<Shell state={READY} />);
    expect((await screen.findByText('3 / 40곳')).closest('#pick-counting')?.textContent).toBe('글 수 세는 중 3 / 40곳');
  });

  it('새 채널을 넣고 저장하면 그 채널을 곧바로 읽고(두 탭·사이드바 같은 글자), 끝나면 새 글 읽고 만들기', async () => {
    window.location.hash = '#/channels';
    let phase: 'idle' | 'reading' | 'done' = 'idle';
    const api = mockBridge({
      ...BASE, 'GET /api/channels': CH, 'GET /api/channels/stats': STATS,
      'POST /api/channels': () => { phase = 'reading'; return { ok: true, count: 4, added: 1, reading: true }; },
      'GET /api/state': READY,
      'GET /api/briefings': () => (phase === 'reading'
        ? briefings({ runs: RUNS, job: job({ trigger: 'channels', done: 0, total: 1, current: '구독만 한 채널' }) })
        : briefings({ runs: RUNS, pending: phase === 'done' ? { messages: 5, since: BRIEF.window_end } : { messages: 0, since: BRIEF.window_end } })),
      'POST /api/briefings/run': { ok: true },
    });
    renderWithQuery(<Shell state={READY} />);
    fireEvent.click(await screen.findByRole('checkbox', { name: '구독만 한 채널 읽기' }));
    expect(document.querySelector('#ch-diff')?.textContent).toBe('1곳 넣기');
    fireEvent.click(screen.getByRole('button', { name: '저장' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/channels', { ids: [2, 1, 3, 4] }));
    await waitFor(() => expect(document.querySelector('#ch-job')?.textContent).toBe('넣은 채널 읽는 중0 / 1곳'));
    expect(document.querySelector('#collect-status')?.textContent).toContain('넣은 채널 읽는 중');
    expect((screen.getByRole('button', { name: '새 글 읽기' }) as HTMLButtonElement).disabled).toBe(true);
    expect(document.querySelector('#ch-reflect')).toBeNull();
    phase = 'done';
    fireEvent.click(screen.getByRole('link', { name: /브리핑/ }));
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await waitFor(() => expect(document.querySelector('#brief-now')).toBeTruthy());
    window.location.hash = '#/channels';
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await waitFor(() => expect(document.querySelector('#ch-reflect')).toBeTruthy(), { timeout: 4000 });
    expect(document.querySelector('#ch-job')?.textContent).toBe('새 글 5건');
    fireEvent.click(document.querySelector('#ch-reflect') as HTMLButtonElement);
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/briefings/run', null));
    expect(window.location.hash).toBe('#/briefing');
  });
});

describe('설정 > 관심', () => {
  it('대제목은 관심, 하위는 관심 종목·섹터·매크로. 섹터·매크로는 선택지를 누르면 저장, 목록 밖 값은 직접 추가 칸에', async () => {
    window.location.hash = '#/settings/interests';
    const sent: unknown[] = [];
    mockBridge({
      ...BASE, 'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
      'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, 'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] }, 'GET /api/notify': { hook: null, enabled: false, last: null }, 'GET /api/interests/options': OPTIONS, 'GET /api/muted': { items: [] },
      'GET /api/diagnostics': { messages: 0, clusters: 0, db_bytes: 0, llm_24h: { calls: 0, failed: 0 }, runs: [] },
      'GET /api/interests': { macro: ['미국 기준금리'], sectors: ['반도체', '우주항공'], stocks: [], briefing_items: 10 },
      'POST /api/interests': (body: unknown) => {
        sent.push(body);
        const b = body as { stocks: string[] };
        return { ok: true, interests: { ...(body as object), stocks: b.stocks.map((s) => (s === '삼전' ? '삼성전자' : s)) } };
      },
    });
    renderWithQuery(<Shell state={READY} />);
    expect(await screen.findByRole('heading', { level: 2, name: '관심' })).toBeTruthy();
    expect(screen.queryByRole('heading', { level: 2, name: '관심 종목' })).toBeNull();
    const nav = screen.getByRole('navigation', { name: '설정 구역' });
    expect(within(nav).getByRole('link', { name: '관심' })).toBeTruthy();
    const sec = await screen.findByRole('group', { name: '섹터' });
    expect(within(sec).getByRole('button', { name: '반도체' }).getAttribute('aria-pressed')).toBe('true');
    expect(within(sec).getByText('정보기술')).toBeTruthy(); // 묶음 이름
    expect(within(sec).getByText('우주항공')).toBeTruthy(); // 목록 밖 값은 직접 추가 칸에
    fireEvent.click(within(sec).getByRole('button', { name: '조선' }));
    await waitFor(() => expect(sent.at(-1)).toMatchObject({ sectors: ['반도체', '우주항공', '조선'] }));
    const mac = screen.getByRole('group', { name: '매크로' });
    fireEvent.click(within(mac).getByRole('button', { name: '원/달러' }));
    await waitFor(() => expect(sent.at(-1)).toMatchObject({ macro: ['미국 기준금리', '원/달러'] }));
    // 종목 별칭은 코어가 맞춘 이름으로 다시 그린다
    const st = screen.getByLabelText('관심 종목');
    fireEvent.change(st, { target: { value: '삼전' } });
    fireEvent.keyDown(st, { key: 'Enter' });
    expect(await screen.findByText('삼성전자')).toBeTruthy();
  });
});

describe('작은 로직', () => {
  it('시각 15분씩: 칸에 안 맞는 값은 가까운 칸으로, 자정을 넘으면 돈다', () => {
    expect(stepHm('07:00', 15)).toBe('07:15');
    expect(stepHm('06:05', 15)).toBe('06:15');
    expect(stepHm('06:05', -15)).toBe('06:00');
    expect(stepHm('23:45', 15)).toBe('00:00');
    expect(stepHm('00:00', -15)).toBe('23:45');
    expect(stepHm('07:00', 60)).toBe('08:00');
    expect(stepHm('00:30', -60)).toBe('23:30');
  });

  it('작업 글자는 한 곳에서: 첫 수집·새 채널·새 글·요약', () => {
    expect(jobText(job({ trigger: 'first' }))).toEqual({ title: '채널 글 읽는 중', count: '1 / 3곳' });
    expect(jobText(job({ trigger: 'channels', total: 0 }))).toEqual({ title: '넣은 채널 읽는 중', count: null }); // 잠깐 뜨는 '준비 중' 없음
    expect(jobText(job({ kind: 'brief', trigger: 'manual' })).title).toBe('새 글 읽는 중');
    expect(jobText(job({ kind: 'brief', phase: 'summarize' }))).toEqual({ title: '요약 중', count: null });
    expect(idleText(briefings({ pending: { messages: 0, since: '' } }))).toBeNull();
    const done = { ok: true, error: null, warnings: [], finished_at: '2026-12-03T05:02:00+00:00', run_id: null };
    expect(idleText(briefings({ last: { ...done, kind: 'collect', trigger: 'channels', channels: 2, new_messages: 152 } }), 'channels')).toBe('채널 2곳 읽음 · 글 152건 · 다음 브리핑부터');
    expect(idleText(briefings({ last: { ...done, kind: 'collect', trigger: 'manual', new_messages: 0 } }), 'channels')).toBe('새 글 없음 · 14:02');
    expect(idleText(briefings({ last: { ...done, kind: 'brief', trigger: 'manual', skipped: 'no_new' } }), 'channels')).toBeNull();
    expect(idleText(briefings({ job: job(), pending: { messages: 9, since: '' } }))).toBeNull();
  });
});
