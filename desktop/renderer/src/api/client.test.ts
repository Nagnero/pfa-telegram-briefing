import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, MSG_DISCONNECTED, MSG_NETWORK, MSG_TIMEOUT, errorMessage, request } from './client';

afterEach(() => { delete window.pfa; vi.unstubAllGlobals(); });

async function fails(p: Promise<unknown>): Promise<ApiError> {
  try { await p; } catch (e) { return e as ApiError; }
  throw new Error('오류가 나야 한다');
}

describe('데스크톱 앱 경로(window.pfa.api)', () => {
  it('성공하면 data 를 돌려주고, 본문이 없으면 null 을 보낸다', async () => {
    const apiFn = vi.fn().mockResolvedValue({ status: 200, data: { ok: true } });
    window.pfa = { api: apiFn };
    await expect(request('GET', '/api/state')).resolves.toEqual({ ok: true });
    expect(apiFn).toHaveBeenCalledWith('GET', '/api/state', null);
    await request('POST', '/api/keys', { api_id: '1' });
    expect(apiFn).toHaveBeenLastCalledWith('POST', '/api/keys', { api_id: '1' });
  });
  it('서버가 준 한국어 문장을 그대로 쓴다', async () => {
    window.pfa = { api: vi.fn().mockResolvedValue({ status: 400, data: { error: '먼저 읽을 채널을 골라 주세요.', fields: { a: 'b' } } }) };
    const e = await fails(request('POST', '/api/collect/start'));
    expect(e).toBeInstanceOf(ApiError);
    expect(e.message).toBe('먼저 읽을 채널을 골라 주세요.');
    expect(e.status).toBe(400); expect(e.kind).toBe('http');
    expect(e.data).toMatchObject({ fields: { a: 'b' } });
  });
  it('문장이 없으면 오류 번호를 넣은 문장', async () => {
    window.pfa = { api: vi.fn().mockResolvedValue({ status: 500, data: null }) };
    expect((await fails(request('GET', '/api/state'))).message).toMatch(/오류 번호 500/);
  });
  it('시간 초과와 연결 끊김은 문구가 다르다', async () => {
    window.pfa = { api: vi.fn().mockRejectedValue(new Error("Error invoking remote method 'pfa:api': Error: 응답 시간이 초과되었습니다")) };
    const t = await fails(request('GET', '/api/state'));
    expect(t.message).toBe(MSG_TIMEOUT); expect(t.kind).toBe('timeout');
    window.pfa = { api: vi.fn().mockRejectedValue(new Error('Python 연결부가 종료되었습니다 (code=1, signal=null)')) };
    const d = await fails(request('GET', '/api/state'));
    expect(d.message).toBe(MSG_DISCONNECTED); expect(d.kind).toBe('disconnected');
  });
  it('응답이 비어 있어도 죽지 않는다', async () => {
    window.pfa = { api: vi.fn().mockResolvedValue(undefined) };
    expect((await fails(request('GET', '/api/state'))).status).toBe(0);
  });
});

describe('브라우저 경로(fetch)', () => {
  it('성공', async () => {
    const f = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ has_keys: false }) });
    vi.stubGlobal('fetch', f);
    await expect(request('GET', '/api/state')).resolves.toEqual({ has_keys: false });
    expect(f).toHaveBeenCalledWith('/api/state', expect.objectContaining({ method: 'GET', cache: 'no-store' }));
  });
  it('연결할 수 없으면 안내 문장', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    const e = await fails(request('GET', '/api/state'));
    expect(e.message).toBe(MSG_NETWORK); expect(e.kind).toBe('network');
  });
  it('4xx 는 서버 문장, 본문이 JSON 이 아니어도 문장을 만든다', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 409, json: async () => ({ error: '이미 측정 중입니다.' }) }));
    expect((await fails(request('POST', '/api/collect/start'))).status).toBe(409);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 502, json: async () => { throw new Error('no json'); } }));
    expect((await fails(request('GET', '/api/state'))).message).toMatch(/오류 번호 502/);
  });
});

describe('errorMessage', () => {
  it('문장이 없는 값에도 문장을 준다', () => {
    expect(errorMessage(new Error('가'))).toBe('가');
    expect(errorMessage(null)).toMatch(/문제가 생겼습니다/);
  });
});
