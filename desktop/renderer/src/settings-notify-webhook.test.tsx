// K 화면 시험: 설정 > 알림(디스코드 웹훅). 연결 전·연결 오류·연결 뒤(시험 보내기·끊기)·스위치 조용한 저장·마지막 결과 줄.
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { AppState, NotifyState } from './api/types';
import { Shell } from './shell/Shell';
import { lastText, NotifySection } from './shell/NotifySection';
import { briefings, CH, COLLECT_DONE, OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const HOOK = 'https://discord.com/api/webhooks/100000000000000001/FAKE_webhook_token_for_tests_only_0123456789';
const OFF: NotifyState = { hook: null, enabled: false, last: null };
const ON: NotifyState = { hook: 'PFA 시험 웹훅', enabled: true, last: null };
const today = (hhmm: string) => {
  const d = new Date();
  const kst = new Date(d.getTime() + 9 * 3600_000);
  const [h = 0, m = 0] = hhmm.split(':').map(Number);
  return new Date(Date.UTC(kst.getUTCFullYear(), kst.getUTCMonth(), kst.getUTCDate(), h - 9, m)).toISOString();
};

afterEach(() => { cleanup(); delete window.pfa; window.location.hash = ''; });

const section = async () => (await screen.findByRole('heading', { level: 2, name: '알림' })).closest('section') as HTMLElement;

describe('설정 > 알림', () => {
  it('마지막 결과 한 줄', () => {
    const now = Date.parse('2026-12-08T05:00:00Z'); // 14:00 KST
    expect(lastText(null, now)).toBe('');
    expect(lastText({ ok: true, at: '2026-12-07T22:01:00Z', error: null, test: false }, now)).toBe('보냄 07:01');
    expect(lastText({ ok: true, at: '2026-12-08T04:02:00Z', error: null, test: true }, now)).toBe('시험 보냄 13:02');
    expect(lastText({ ok: true, at: '2026-12-06T22:01:00Z', error: null, test: false }, now)).toBe('보냄 12/07 07:01');
    expect(lastText({ ok: false, at: '2026-12-07T22:01:00Z', error: '웹훅 없음', test: false }, now)).toBe('실패 · 웹훅 없음');
  });

  it('연결 전: 주소 칸(가림)·연결, 스위치 없음, 링크·설명 문장 없음', async () => {
    mockBridge({ 'GET /api/notify': OFF });
    renderWithQuery(<NotifySection />);
    const sec = await section();
    await waitFor(() => expect((within(sec).getByLabelText('웹훅 주소') as HTMLInputElement).disabled).toBe(false));
    expect(within(sec).getByText('연결 안 됨')).toBeTruthy();
    const input = within(sec).getByLabelText('웹훅 주소') as HTMLInputElement;
    expect(input.type).toBe('password');
    expect((within(sec).getByRole('button', { name: '연결' }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(sec).queryAllByRole('link').length).toBe(0);
    expect(input.placeholder).toBe('https://discord.com/api/webhooks/…');
    expect(within(sec).queryByRole('switch')).toBeNull();
    expect(Array.from(sec.querySelectorAll('.l b')).map((b) => b.textContent)).toEqual(['디스코드 웹훅']);
    expect(sec.querySelectorAll('p').length).toBe(0);
  });

  it('없는 웹훅: 그 줄에 오류, 고치면 사라짐. 맞는 주소: 웹훅 이름·시험 보내기·끊기·스위치(켜짐), 주소는 화면에 없음', async () => {
    let reply: unknown = { status: 400, data: { error: '웹훅 없음' } };
    const api = mockBridge({ 'GET /api/notify': OFF, 'POST /api/notify/connect': () => reply });
    renderWithQuery(<NotifySection />);
    const sec = await section();
    const input = within(sec).getByLabelText('웹훅 주소') as HTMLInputElement;
    await waitFor(() => expect(input.disabled).toBe(false));
    fireEvent.change(input, { target: { value: 'https://discord.com/api/webhooks/100000000000000404/FAKE_webhook_token_for_tests_only_0123456789' } });
    fireEvent.click(within(sec).getByRole('button', { name: '연결' }));
    expect((await within(sec).findByRole('alert')).textContent).toBe('웹훅 없음');
    expect(input.getAttribute('aria-invalid')).toBe('true');
    fireEvent.change(input, { target: { value: `  ${HOOK} ` } });
    expect(within(sec).queryByRole('alert')).toBeNull();
    reply = { ok: true, ...ON };
    fireEvent.submit(input.closest('form')!); // Enter
    await waitFor(() => expect(api).toHaveBeenLastCalledWith('POST', '/api/notify/connect', { url: HOOK }));
    expect(await within(sec).findByText('PFA 시험 웹훅')).toBeTruthy();
    expect(within(sec).queryByLabelText('웹훅 주소')).toBeNull();
    expect(within(sec).getByRole('button', { name: '시험 보내기' })).toBeTruthy();
    expect(within(sec).getByRole('button', { name: '끊기' })).toBeTruthy();
    expect(within(sec).getByRole('switch', { name: '브리핑 알림' }).getAttribute('aria-checked')).toBe('true');
    expect(sec.textContent).not.toContain('FAKE_webhook');
    expect((sec.querySelector('input') as HTMLInputElement | null)?.value ?? '').toBe('');
  });

  it('시험 보내기: 웹훅이 없어졌으면 상태값, 되면 시험 보냄 HH:MM', async () => {
    let last: NotifyState['last'] = { ok: false, at: today('14:02'), error: '웹훅 없음', test: true };
    const api = mockBridge({ 'GET /api/notify': ON, 'POST /api/notify/test': () => ({ ok: !!last?.ok, ...ON, last }) });
    renderWithQuery(<NotifySection />);
    const sec = await section();
    fireEvent.click(await within(sec).findByRole('button', { name: '시험 보내기' }));
    await waitFor(() => expect(sec.querySelector('#notify-last')?.textContent).toBe('실패 · 웹훅 없음'));
    expect(sec.querySelector('#notify-last')?.classList.contains('err-t')).toBe(true);
    last = { ok: true, at: today('14:03'), error: null, test: true };
    fireEvent.click(within(sec).getByRole('button', { name: '시험 보내기' }));
    await waitFor(() => expect(sec.querySelector('#notify-last')?.textContent).toBe('시험 보냄 14:03'));
    expect(sec.querySelector('#notify-last')?.classList.contains('err-t')).toBe(false);
    expect(api.mock.calls.filter((c) => c[1] === '/api/notify/test').length).toBe(2);
  });

  it('스위치는 조용히 저장하고 실패하면 되돌리며 그 줄에 오류. 끊기는 묻지 않고 바로', async () => {
    let fail = false;
    const api = mockBridge({ 'GET /api/notify': { ...ON, last: { ok: true, at: today('07:01'), error: null, test: false } },
      'POST /api/notify/settings': () => (fail ? { status: 400, data: { error: '웹훅 연결 안 됨' } } : { ok: true }),
      'DELETE /api/notify': { ok: true } });
    renderWithQuery(<NotifySection />);
    const sec = await section();
    const sw = await within(sec).findByRole('switch', { name: '브리핑 알림' });
    expect(sec.querySelector('#notify-last')?.textContent).toBe('보냄 07:01');
    fireEvent.click(sw);
    expect(sw.getAttribute('aria-checked')).toBe('false');
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/notify/settings', { enabled: false }));
    expect(sec.textContent).not.toMatch(/저장 중|저장됨/);
    fail = true;
    fireEvent.click(sw);
    await waitFor(() => expect(within(sec).getByRole('alert').textContent).toBe('웹훅 연결 안 됨'));
    expect(sw.getAttribute('aria-checked')).toBe('false'); // 저장된 값(꺼짐)으로
    fireEvent.click(within(sec).getByRole('button', { name: '끊기' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('DELETE', '/api/notify', null));
    expect(await within(sec).findByLabelText('웹훅 주소')).toBeTruthy();
    expect(document.querySelector('dialog[open]')).toBeNull();
    expect(within(sec).queryByRole('switch')).toBeNull();
  });

  it('설정 목록: 브리핑 다음에 알림', async () => {
    window.location.hash = '#/settings/notify';
    const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 3, collect: 'done' };
    mockBridge({ 'POST /api/app/open': { ok: true }, 'GET /api/collect/status': COLLECT_DONE, 'GET /api/channels': CH,
      'GET /api/briefings': briefings(), 'GET /api/llm/providers': [], 'GET /api/llm/settings': { order: [], models: {}, enabled: {} },
      'GET /api/interests': { macro: [], sectors: [], stocks: [], briefing_items: 10 }, 'GET /api/interests/options': OPTIONS,
      'GET /api/settings/briefing': { time: '07:00', skip_closed: true }, 'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] }, 'GET /api/notify': ON, 'GET /api/muted': { items: [] },
      'GET /api/diagnostics': { messages: 0, clusters: 0, db_bytes: 0, llm_24h: { calls: 0, failed: 0 }, runs: [] } });
    renderWithQuery(<Shell state={READY} />);
    const nav = await screen.findByRole('navigation', { name: '설정 구역' });
    expect(Array.from(nav.querySelectorAll('a')).map((a) => a.textContent)).toEqual(['텔레그램', 'AI 연결', '브리핑', '알림', '관심', '화면', '진단']);
    expect(await within(await section()).findByText('PFA 시험 웹훅')).toBeTruthy();
  });
});
