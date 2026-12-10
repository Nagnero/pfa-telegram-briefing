import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { mockBridge, renderWithQuery, STATE0 } from '../test-utils';
import { KeyStep } from './KeyStep';

const HASH = '0123456789abcdef0123456789abcdef';
afterEach(() => { cleanup(); delete window.pfa; });

const idInput = () => screen.getByLabelText('api_id') as HTMLInputElement;
const hashInput = () => screen.getByLabelText('api_hash') as HTMLInputElement;
const submit = () => screen.getByRole('button', { name: '저장하고 QR 로그인' }) as HTMLButtonElement;
const paste = (el: Element, text: string) => fireEvent.paste(el, { clipboardData: { getData: () => text } });

describe('텔레그램 키 화면', () => {
  it('치는 동안 칸별로 검사하고, 둘 다 맞아야 저장할 수 있다', () => {
    mockBridge({});
    renderWithQuery(<KeyStep hasKeys={false} onSaved={() => {}} />);
    expect(submit().disabled).toBe(true);
    fireEvent.change(idInput(), { target: { value: '12ab' } });
    fireEvent.change(hashInput(), { target: { value: 'abc' } });
    expect(screen.getByText('숫자만')).toBeTruthy();
    expect(document.querySelector('#api_hash-msg')?.textContent).toBe(''); // 치는 동안 글자 수 없음
    fireEvent.blur(hashInput());
    expect(screen.getByText('32자 미만')).toBeTruthy(); // 칸을 떠나면 짧다는 오류
    expect(document.body.textContent).not.toMatch(/\d+ \/ 32자|\d+자리/);
    expect(idInput().getAttribute('aria-invalid')).toBe('true');
    expect(submit().disabled).toBe(true);
    fireEvent.change(idInput(), { target: { value: '12345678' } });
    fireEvent.change(hashInput(), { target: { value: HASH } });
    expect(screen.getAllByText('형식 맞음')).toHaveLength(2);
    expect(submit().disabled).toBe(false);
  });

  it('통째로 붙여 넣으면 두 값을 찾아 채운다', () => {
    mockBridge({});
    renderWithQuery(<KeyStep hasKeys={false} onSaved={() => {}} />);
    paste(screen.getByLabelText('결과 페이지 통째로 붙여 넣기'), `App api_id:\n24817395\nApp api_hash:\n${HASH}\n`);
    expect(idInput().value).toBe('24817395');
    expect(hashInput().value).toBe(HASH);
    expect(screen.getByText('두 값 채움')).toBeTruthy();
    expect(submit().disabled).toBe(false);
  });

  it('입력칸에 페이지 조각을 붙여도 나눠 넣고, 값 하나는 그대로 둔다', () => {
    mockBridge({});
    renderWithQuery(<KeyStep hasKeys={false} onSaved={() => {}} />);
    expect(paste(idInput(), '12345678')).toBe(true); // 기본 동작을 막지 않음
    expect(paste(idInput(), `api_id 7654321 api_hash ${HASH}`)).toBe(false);
    expect(idInput().value).toBe('7654321');
    expect(hashInput().value).toBe(HASH);
  });

  it('값을 못 찾으면 그렇게 말한다', () => {
    mockBridge({});
    renderWithQuery(<KeyStep hasKeys={false} onSaved={() => {}} />);
    paste(screen.getByLabelText('결과 페이지 통째로 붙여 넣기'), '아무 글');
    expect(screen.getByText('api_id·api_hash 없음').className).toContain('err');
  });

  it('저장하면 다음으로 넘어가고, 서버가 거절하면 그 문장을 보여 준다', async () => {
    let ok = false;
    const api = mockBridge({
      'POST /api/keys': () => (ok ? { ok: true } : { status: 400, data: { error: 'api_id 가 너무 깁니다.' } }),
      'GET /api/state': STATE0,
    });
    const onSaved = vi.fn();
    renderWithQuery(<KeyStep hasKeys={false} onSaved={onSaved} />);
    fireEvent.change(idInput(), { target: { value: ' 12345678 ' } });
    fireEvent.change(hashInput(), { target: { value: HASH } });
    fireEvent.click(submit());
    expect((await screen.findByRole('alert')).textContent).toContain('api_id 가 너무 깁니다.');
    expect(onSaved).not.toHaveBeenCalled();
    ok = true;
    fireEvent.click(submit());
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(api).toHaveBeenCalledWith('POST', '/api/keys', { api_id: '12345678', api_hash: HASH });
    expect(hashInput().value).toBe(''); // 저장한 뒤 화면에 남기지 않는다
  });
});
