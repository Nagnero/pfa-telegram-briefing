import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { App } from './App';
import { MSG_DISCONNECTED } from './api/client';
import type { AppState } from './api/types';
import { parseHash } from './shell/Shell';
import { OPTIONS } from './test-fixtures';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

const READY: AppState = { ...STATE0, has_keys: true, logged_in: true, me: { name: '홍길동', username: null }, channels_selected: 2 };
const SHELL_ROUTES = {
  'GET /api/collect/status': { state: 'idle', done: 0, total: 0, current: null, rows: [], summary: null, error: null, warnings: [] },
  'GET /api/briefings': { runs: [], job: null, last: null, review_pending: false, brief_time: '07:00', next_at: '2026-12-04T22:00:00+00:00', last_collect_at: null },
  'POST /api/app/open': { ok: true },
  'GET /api/interests/options': OPTIONS,
};

beforeEach(() => { localStorage.clear(); window.location.hash = ''; });
afterEach(() => { cleanup(); delete window.pfa; });

describe('앱 시작: 상태에 따라 화면을 고른다', () => {
  it('처음이면 키 받기 화면', async () => {
    mockBridge({ 'GET /api/state': STATE0 });
    renderWithQuery(<App />);
    expect(await screen.findByRole('heading', { name: '텔레그램 키 받기' })).toBeTruthy();
    // 뒤 단계는 잠겨 있다(버튼이 아니다)
    expect(screen.queryByRole('button', { name: /채널 고르기/ })).toBeNull();
    expect(screen.getByText('채널 고르기').closest('[aria-disabled="true"]')).toBeTruthy();
  });

  it('첫 실행을 끝낸 뒤 다시 켜면 앱 틀', async () => {
    localStorage.setItem('pfa.onboarding', 'done');
    mockBridge({ 'GET /api/state': READY, ...SHELL_ROUTES });
    renderWithQuery(<App />);
    expect(await screen.findByRole('navigation', { name: '주 메뉴' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: '브리핑' })).toBeTruthy();
    expect(screen.getByText('읽기 대기')).toBeTruthy();
  });

  it('AI 연결까지 끝냈으면 관심 화면으로 돌아오고, 빈 채로 시작하면 저장 없이 앱으로 들어가 코어에 열림을 알린다(첫 수집 시작)', async () => {
    localStorage.setItem('pfa.onboarding', 'ai');
    const api = mockBridge({
      'GET /api/state': READY,
      'GET /api/interests': { macro: [], sectors: [], stocks: [], briefing_items: 12 },
      ...SHELL_ROUTES,
    });
    renderWithQuery(<App />);
    expect(await screen.findByRole('heading', { name: '관심' })).toBeTruthy();
    // 단계 이름도 '관심'(하위 칸 '관심 종목'과 겹치지 않게)
    expect(Array.from(document.querySelectorAll('.ob-steps li')).map((li) => li.textContent)).toContain('관심');
    expect(screen.queryByRole('button', { name: '건너뛰기' })).toBeNull(); // 주 단추는 '시작' 하나
    await waitFor(() => expect(api).toHaveBeenCalledWith('GET', '/api/interests', null));
    fireEvent.click(screen.getByRole('button', { name: '시작' }));
    expect(await screen.findByRole('navigation', { name: '주 메뉴' })).toBeTruthy();
    expect(localStorage.getItem('pfa.onboarding')).toBe('done');
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/app/open', null));
    expect(api).not.toHaveBeenCalledWith('POST', '/api/interests', expect.anything());
  });

  it('관심을 저장할 때 여기서 받지 않는 항목 수는 그대로 두고, 섹터·매크로는 선택지에서 고른다(설정과 같은 칸)', async () => {
    localStorage.setItem('pfa.onboarding', 'ai');
    const api = mockBridge({
      'GET /api/state': READY,
      'GET /api/interests': { macro: ['금리'], sectors: [], stocks: [], briefing_items: 12 },
      'POST /api/interests': { ok: true },
      ...SHELL_ROUTES,
    });
    renderWithQuery(<App />);
    const input = await screen.findByLabelText('관심 종목');
    await waitFor(() => expect(api).toHaveBeenCalledWith('GET', '/api/interests', null));
    fireEvent.click(await screen.findByRole('button', { name: '2차전지' }));
    expect(screen.getByRole('button', { name: '2차전지' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('group', { name: '매크로' })).toBeTruthy();
    fireEvent.change(input, { target: { value: '삼성전자' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.click(screen.getByRole('button', { name: '시작' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('POST', '/api/interests',
      { macro: ['금리'], sectors: ['2차전지'], stocks: ['삼성전자'], briefing_items: 12 }));
  });

  it('연결이 끊기면 문장과 다시 시도 버튼', async () => {
    window.pfa = { api: async () => { throw new Error('Python 연결부가 실행 중이 아닙니다'); } };
    renderWithQuery(<App />);
    expect((await screen.findByRole('alert')).textContent).toContain(MSG_DISCONNECTED);
    expect(screen.getByRole('button', { name: '다시 시도' })).toBeTruthy();
  });
});

describe('화면 주소', () => {
  it('# 뒤로 화면과 구역을 정한다', () => {
    expect(parseHash('#/settings/ai')).toEqual({ view: 'settings', sub: 'ai', pick: null });
    expect(parseHash('#/channels')).toEqual({ view: 'channels', sub: null, pick: null });
    expect(parseHash('')).toEqual({ view: 'briefing', sub: null, pick: null });
    expect(parseHash('#/nope')).toEqual({ view: 'briefing', sub: null, pick: null });
    expect(parseHash('#/chat')).toEqual({ view: 'briefing', sub: null, pick: null }); // 예전 채팅 주소는 브리핑으로
    expect(parseHash('#/briefing/12')).toEqual({ view: 'briefing', sub: '12', pick: null });
    expect(parseHash('#/briefing/12/31')).toEqual({ view: 'briefing', sub: '12', pick: '31' }); // 이전 소식의 '브리핑 열기': 그 브리핑의 그 항목
  });
});
