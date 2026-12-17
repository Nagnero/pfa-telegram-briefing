// 로그인한 뒤에야 볼 수 있는 화면들(E2E 는 실제 로그인을 하지 않는다)을 가짜 통로로 시험한다.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import type { AppState, Channel, LlmJob, LlmJobs, LlmSettings, Provider } from '../api/types';
import { mockBridge, renderWithQuery, STATE0 } from '../test-utils';
import { AiStep } from './AiStep';
import { ChannelsStep } from './ChannelsStep';
import { QrStep } from './QrStep';

afterEach(() => { cleanup(); vi.useRealTimers(); delete window.pfa; });

const CHANNELS: Channel[] = [
  { id: 1, title: '여의도 아침노트 리서치', username: 'yeouido', selected: false, participants: 41000 },
  { id: 2, title: '동네 맛집 알림', username: null, selected: false, participants: 830 },
  { id: 3, title: '반도체 공부방', username: null, selected: false, participants: 27000 },
];

describe('채널 고르기', () => {
  it('경제 채널로 보이는 것을 먼저 골라 두고, 고친 대로 저장한다', async () => {
    const api = mockBridge({ 'GET /api/channels': CHANNELS, 'POST /api/channels': { ok: true, count: 2 }, 'GET /api/state': STATE0 });
    const onSaved = vi.fn();
    renderWithQuery(<ChannelsStep onSaved={onSaved} />);
    expect(await screen.findByText('구독 3곳 · 경제 채널 2곳 미리 고름')).toBeTruthy();
    const box = (name: string) => screen.getByRole('checkbox', { name }) as HTMLInputElement;
    expect(box('여의도 아침노트 리서치').checked).toBe(true);
    expect(box('동네 맛집 알림').checked).toBe(false);
    fireEvent.click(box('동네 맛집 알림'));
    fireEvent.click(box('반도체 공부방'));
    expect(screen.getByText('2곳')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '계속' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(api).toHaveBeenCalledWith('POST', '/api/channels', { ids: [1, 2] });
  });

  it('찾기와 모두 빼기는 보이는 줄에만 적용되고, 하나도 없으면 계속할 수 없다', async () => {
    mockBridge({ 'GET /api/channels': CHANNELS.map((c) => ({ ...c, selected: true })) });
    renderWithQuery(<ChannelsStep onSaved={() => {}} />);
    await screen.findByText('구독 3곳'); // 저장된 선택이 있으면 짐작하지 않는다
    fireEvent.change(screen.getByLabelText('채널 찾기'), { target: { value: '맛집' } });
    expect(screen.queryByRole('checkbox', { name: '반도체 공부방' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '모두 빼기' }));
    expect(screen.getByText('2곳')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('채널 찾기'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: '모두 빼기' }));
    expect((screen.getByRole('button', { name: '계속' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('읽지 못하면 문장과 다시 시도', async () => {
    mockBridge({ 'GET /api/channels': { status: 401, data: { error: '먼저 텔레그램에 로그인해 주세요.' } } });
    renderWithQuery(<ChannelsStep onSaved={() => {}} />);
    expect((await screen.findByRole('alert')).textContent).toContain('먼저 텔레그램에 로그인해 주세요.');
    expect(screen.getByRole('button', { name: '다시 시도' })).toBeTruthy();
  });
});

describe('QR 로그인', () => {
  const state: AppState = { ...STATE0, has_keys: true };
  it('코드를 보여 주고, 2단계 인증이면 비밀번호를 받아 끝낸다', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let status: unknown = { status: 'waiting', qr_png: 'data:image/png;base64,AAAA', me: null };
    const api = mockBridge({
      'POST /api/login/qr/start': { qr_png: 'data:image/png;base64,AAAA', expires_in: 30 },
      'GET /api/login/qr/status': () => status,
      'POST /api/login/password': (body: unknown) => ((body as { password: string }).password === 'right'
        ? { ok: true, me: { name: '홍길동', username: null } }
        : { status: 400, data: { error: '2단계 인증 비밀번호가 맞지 않습니다. 다시 입력해 주세요.' } }),
      'GET /api/state': { ...state, logged_in: true },
    });
    const onContinue = vi.fn();
    renderWithQuery(<QrStep state={state} onEditKeys={() => {}} onContinue={onContinue} canContinue={false} />);
    expect((await screen.findByAltText('텔레그램 로그인 QR 코드')).getAttribute('src')).toBe('data:image/png;base64,AAAA');
    expect(screen.getByText(/30초 뒤 새 코드/)).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
    expect(screen.getByText(/2[78]초 뒤 새 코드/)).toBeTruthy();
    status = { status: 'need_password', qr_png: null, me: null };
    await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
    const pw = await screen.findByLabelText('비밀번호');
    fireEvent.change(pw, { target: { value: 'wrong' } });
    fireEvent.click(screen.getByRole('button', { name: '확인' }));
    expect((await screen.findByRole('alert')).textContent).toContain('맞지 않습니다');
    expect(onContinue).not.toHaveBeenCalled();
    fireEvent.change(pw, { target: { value: 'right' } });
    fireEvent.click(screen.getByRole('button', { name: '확인' }));
    await waitFor(() => expect(onContinue).toHaveBeenCalledTimes(1));
    expect(api).toHaveBeenCalledWith('POST', '/api/login/password', { password: 'right' });
  });

  it('키가 틀려 코드를 못 만들면 같은 화면에서 키를 다시 넣게 한다', async () => {
    mockBridge({ 'POST /api/login/qr/start': { status: 400, data: { error: 'API 키가 텔레그램에 등록된 값과 맞지 않습니다.' } } });
    const onEditKeys = vi.fn();
    renderWithQuery(<QrStep state={state} onEditKeys={onEditKeys} onContinue={() => {}} canContinue={false} />);
    expect((await screen.findByRole('alert')).textContent).toContain('맞지 않습니다');
    fireEvent.click(screen.getAllByRole('button', { name: '키 다시 넣기' })[0]!);
    expect(onEditKeys).toHaveBeenCalled();
  });

  it('이미 로그인돼 있으면(409) 곧바로 넘어간다', async () => {
    mockBridge({ 'POST /api/login/qr/start': { status: 409, data: { error: '이미 로그인되어 있습니다.' } }, 'GET /api/state': { ...state, logged_in: true } });
    const onContinue = vi.fn();
    renderWithQuery(<QrStep state={state} onEditKeys={() => {}} onContinue={onContinue} canContinue={false} />);
    await waitFor(() => expect(onContinue).toHaveBeenCalled());
  });
});

describe('AI 연결', () => {
  const prov = (id: string, name: string, p: Partial<Provider> = {}): Provider => ({
    id, name, installed: true, version: '1.0', logged_in: true, account: { email: 'a***@x.com', method: '구독' }, login_expires_at: null,
    models: [{ id: 'sonnet', label: 'Sonnet' }, { id: 'opus', label: 'Opus' }], custom_model_allowed: true, test: null,
    install: { command: 'irm https://example.com/install.ps1 | iex', url: 'https://example.com/docs' }, ...p,
  });
  const settings: LlmSettings = { order: ['claude', 'codex', 'ollama'], models: { claude: 'sonnet' }, enabled: { claude: true, codex: true, ollama: false } };

  it('연결 시험을 통과해야 계속할 수 있고, 로컬 모델은 보이지 않는다', async () => {
    const api = mockBridge({
      'GET /api/llm/providers': [prov('claude', 'Claude'), prov('codex', 'ChatGPT (Codex)', { logged_in: false }), prov('ollama', '로컬 모델 (Ollama)')],
      'GET /api/llm/settings': settings,
      'POST /api/llm/settings': { ok: true },
      'POST /api/llm/claude/test': { ok: true, seconds: 2.14 },
    });
    const onDone = vi.fn();
    renderWithQuery(<AiStep onDone={onDone} />);
    expect(await screen.findByText('Claude')).toBeTruthy();
    expect(screen.queryByText(/Ollama/)).toBeNull();
    expect(screen.getByText('연결 안 됨')).toBeTruthy();
    expect(document.querySelector('.ob-foot')?.textContent).toBe('계속'); // 할 일 설명 문장 없음
    expect(screen.queryByRole('button', { name: '다시 확인' })).toBeNull();
    const next = screen.getByRole('button', { name: '계속' }) as HTMLButtonElement;
    expect(next.disabled).toBe(false); // 로그인된 AI 가 있으면 시험 전에도 계속(U-B 9: 한도·오프라인이면 첫 실행을 끝낼 수 없었다)
    // 모델을 바꾸면 그 모델로 시험한다(시험 전에 설정을 먼저 저장)
    fireEvent.change(screen.getByLabelText('모델'), { target: { value: 'opus' } });
    fireEvent.click(screen.getByRole('button', { name: '연결 시험' }));
    expect(await screen.findByText('연결됨')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /시험/ })).toBeNull(); // 통과하면 시험 단추는 사라진다
    expect(api).toHaveBeenCalledWith('POST', '/api/llm/settings', expect.objectContaining({ models: { claude: 'opus' } }));
    expect(api).toHaveBeenCalledWith('POST', '/api/llm/claude/test', { model: 'opus' });
    expect(screen.queryByText('먼저 씀')).toBeNull(); // 순서는 줄 순서로 드러난다(첫 실행에서는 표시 없음)
    expect(screen.queryByText('기본')).toBeNull();
    expect(next.disabled).toBe(false);
    fireEvent.click(next);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });

  it('시험이 실패하면 원인 문장을 그 줄에 보이고, 로그인돼 있으니 계속은 열려 있다', async () => {
    mockBridge({
      'GET /api/llm/providers': [prov('claude', 'Claude')],
      'GET /api/llm/settings': settings,
      'POST /api/llm/claude/test': { status: 400, data: { error: '이 계정에서 쓸 수 없는 모델입니다.' } },
    });
    renderWithQuery(<AiStep onDone={() => {}} />);
    fireEvent.click(await screen.findByRole('button', { name: '연결 시험' }));
    expect((await screen.findByRole('alert')).textContent).toContain('이 계정에서 쓸 수 없는 모델입니다.');
    expect(screen.getByText('시험 실패')).toBeTruthy();
    expect(screen.getByRole('button', { name: '연결 시험' })).toBeTruthy();
    expect((screen.getByRole('button', { name: '계속' }) as HTMLButtonElement).disabled).toBe(false);
  });

  const job = (p: Partial<LlmJob> = {}): LlmJob =>
    ({ kind: 'login', state: 'running', url: 'https://claude.com/cai/oauth/authorize?x=1', error: null, hint: null, code_input: true, seconds: 3, ...p });

  it('로그인은 창 없이 돌고, 브라우저 주소·코드 칸·취소를 보이고, 성공하면 상태를 다시 읽고 곧바로 연결 시험을 돈다', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let signed = false;
    let jobs: LlmJobs = { claude: { login: null, install: null } };
    const api = mockBridge({
      'GET /api/llm/providers': () => [prov('claude', 'Claude', { logged_in: signed })],
      'GET /api/llm/providers?refresh=1': () => [prov('claude', 'Claude', { logged_in: signed })],
      'GET /api/llm/settings': settings,
      'GET /api/llm/jobs': () => jobs,
      'POST /api/llm/claude/login': () => { jobs = { claude: { login: job(), install: null } }; return { ok: true, job: job() }; },
      'POST /api/llm/claude/login/code': () => { jobs = { claude: { login: job({ hint: '코드가 맞지 않습니다. # 을 포함해 전체를 붙여 넣어 주세요.' }), install: null } }; return { ok: true }; },
      'POST /api/llm/settings': { ok: true },
      'POST /api/llm/claude/test': { ok: true, seconds: 1.5 },
    });
    renderWithQuery(<AiStep onDone={() => {}} />);
    fireEvent.click(await screen.findByRole('button', { name: '로그인' }));
    expect(await screen.findByText('로그인 중')).toBeTruthy();
    expect(screen.getByRole('link', { name: /브라우저 열기/ }).getAttribute('href')).toBe('https://claude.com/cai/oauth/authorize?x=1');
    expect(screen.getByRole('button', { name: '취소' })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('코드'), { target: { value: 'abc' } });
    fireEvent.click(screen.getByRole('button', { name: '확인' }));
    expect((await screen.findByRole('alert')).textContent).toContain('# 을 포함해');
    expect(api).toHaveBeenCalledWith('POST', '/api/llm/claude/login/code', { code: 'abc' });
    signed = true;
    jobs = { claude: { login: job({ state: 'done' }), install: null } };
    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    expect(await screen.findByText('연결됨')).toBeTruthy(); // '연결 시험'을 따로 누르지 않는다
    expect(api).toHaveBeenCalledWith('GET', '/api/llm/providers?refresh=1', null);
    expect(api).toHaveBeenCalledWith('POST', '/api/llm/claude/test', { model: 'sonnet' });
    expect((screen.getByRole('button', { name: '계속' }) as HTMLButtonElement).disabled).toBe(false);
    const polls = api.mock.calls.filter((c) => c[1] === '/api/llm/jobs').length;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(api.mock.calls.filter((c) => c[1] === '/api/llm/jobs').length).toBe(polls); // 끝나면 묻지 않는다
  });

  it('10분이 지나 멈추면 사유를 남기고 다시 로그인할 수 있다', async () => {
    mockBridge({
      'GET /api/llm/providers': [prov('claude', 'Claude', { logged_in: false })],
      'GET /api/llm/settings': settings,
      'GET /api/llm/jobs': { claude: { login: job({ state: 'timeout', error: '10분 안에 끝나지 않아 멈췄습니다.' }), install: null } },
    });
    renderWithQuery(<AiStep onDone={() => {}} />);
    expect((await screen.findByRole('alert')).textContent).toContain('10분');
    expect(screen.getByText('연결 안 됨')).toBeTruthy();
    expect(screen.getByRole('button', { name: '로그인' })).toBeTruthy();
  });

  it('설치는 앱 안에서 돈다: 누르면 진행 막대·설치 출력의 마지막 줄·걸린 시간, 취소 단추', async () => {
    let jobs: LlmJobs = { codex: { login: null, install: null } };
    const running = job({ kind: 'install', url: null, code_input: false, seconds: 42, line: 'Downloading codex 0.144.3' });
    const api = mockBridge({
      'GET /api/llm/providers': [prov('codex', 'ChatGPT (Codex)', { installed: false, logged_in: false })],
      'GET /api/llm/settings': settings,
      'GET /api/llm/jobs': () => jobs,
      'POST /api/llm/codex/install': () => { jobs = { codex: { login: null, install: running } }; return { ok: true, job: running }; },
      'DELETE /api/llm/codex/install': () => { jobs = { codex: { login: null, install: { ...running, state: 'cancelled', line: null } } }; return { ok: true }; },
    });
    renderWithQuery(<AiStep onDone={() => {}} />);
    fireEvent.click(await screen.findByRole('button', { name: '설치' }));
    expect(await screen.findByText('설치 중')).toBeTruthy();
    const box = document.querySelector('[data-install="running"]') as HTMLElement;
    expect(box.querySelector('[role="progressbar"]')?.getAttribute('aria-label')).toBe('ChatGPT (Codex) 설치');
    expect(box.querySelector('[data-install-line]')?.textContent).toBe('Downloading codex 0.144.3');
    expect(box.textContent).toContain('0:42');
    expect(screen.queryByRole('button', { name: '설치' })).toBeNull();       // 도는 동안에는 설치 단추·설치 명령을 접는다
    expect(screen.queryByText('irm https://example.com/install.ps1 | iex')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '취소' }));
    await waitFor(() => expect(api).toHaveBeenCalledWith('DELETE', '/api/llm/codex/install', null));
    expect(await screen.findByRole('button', { name: '설치' })).toBeTruthy();
    expect(screen.getByText('설치 안 됨')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();                          // 취소는 오류로 남기지 않는다
  });

  it('설치가 실패하면 설치 안 됨으로 돌아오고 사유(출력의 마지막 줄)와 직접 설치 명령을 남긴다', async () => {
    mockBridge({
      'GET /api/llm/providers': [prov('codex', 'ChatGPT (Codex)', { installed: false, logged_in: false })],
      'GET /api/llm/settings': settings,
      'GET /api/llm/jobs': { codex: { login: null, install: job({ kind: 'install', state: 'failed', error: '설치 실패 (원격 서버에 연결할 수 없습니다.)', url: null, code_input: false }) } },
    });
    renderWithQuery(<AiStep onDone={() => {}} />);
    expect((await screen.findByRole('alert')).textContent).toContain('설치 실패 (원격 서버에 연결할 수 없습니다.)');
    expect(screen.getByText('설치 안 됨')).toBeTruthy();
    expect(screen.getByRole('button', { name: '설치' })).toBeTruthy();
    expect(screen.getByText('irm https://example.com/install.ps1 | iex')).toBeTruthy();
  });

  it('설치가 안 돼 있으면 설치 버튼과 직접 설치 명령, 공식 안내 링크', async () => {
    mockBridge({ 'GET /api/llm/providers': [prov('codex', 'ChatGPT (Codex)', { installed: false, logged_in: false })], 'GET /api/llm/settings': settings, 'GET /api/llm/jobs': {} });
    renderWithQuery(<AiStep onDone={() => {}} />);
    expect(await screen.findByRole('button', { name: '설치' })).toBeTruthy();
    expect(screen.getByText('irm https://example.com/install.ps1 | iex')).toBeTruthy();
    expect(screen.getByRole('link', { name: /공식 안내/ }).getAttribute('href')).toBe('https://example.com/docs');
  });
});
