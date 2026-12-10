// F2: 두 수정 워커가 넘긴 화면 몫(종목별 다시 보기, 저장된 api_id, 2단계 인증 힌트)
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { KeyStep } from './onboarding/KeyStep';
import { relevanceText } from './briefing/Doc';
import { QrStep } from './onboarding/QrStep';
import { mockBridge, renderWithQuery, STATE0 } from './test-utils';

describe('F2 화면', () => {
  it('키를 저장해 둔 사람의 키 화면은 api_id 를 채워 둔다(api_hash 는 비움)', async () => {
    mockBridge({ 'GET /api/keys': { api_id: '12345678', has_hash: true } });
    renderWithQuery(<KeyStep hasKeys onSaved={() => {}} />);
    await waitFor(() => expect((document.querySelector('#api_id') as HTMLInputElement).value).toBe('12345678'));
    expect((document.querySelector('#api_hash') as HTMLInputElement).value).toBe('');
  });

  it('2단계 인증 화면에 텔레그램에 적어 둔 힌트를 상태값으로', async () => {
    mockBridge({ 'POST /api/login/qr/start': { qr_png: 'data:image/png;base64,AA', expires_in: 30 },
      'GET /api/login/qr/status': { status: 'need_password', qr_png: null, me: null, hint: '강아지 이름' } });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderWithQuery(<QrStep state={{ ...STATE0, has_keys: true }} onEditKeys={() => {}} onContinue={() => {}} canContinue={false} />);
    await screen.findByAltText('텔레그램 로그인 QR 코드');
    await vi.advanceTimersByTimeAsync(2100);
    expect((await screen.findByText('힌트 강아지 이름')).id).toBe('pw-hint');
    fireEvent.change(document.querySelector('#password') as HTMLInputElement, { target: { value: 'x' } });
    vi.useRealTimers();
  });

  it('매크로 시장 구역: 머리는 매크로 시장, 항목의 관련 줄(매크로 시장)은 머리와 같아 그리지 않는다', () => {
    const sec = { label: '매크로', sub: '시장' };
    expect(relevanceText('매크로 시장', sec)).toBe('');
  });
});
