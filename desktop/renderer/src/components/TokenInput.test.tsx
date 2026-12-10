import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { TokenInput } from './TokenInput';

afterEach(cleanup);

function Host({ spy }: { spy: (v: string[]) => void }) {
  const [v, setV] = useState<string[]>(['반도체']);
  return <TokenInput id="t" label="관심 섹터" value={v} onChange={(n) => { spy(n); setV(n); }} />;
}

describe('TokenInput', () => {
  it('Enter·쉼표·칸 밖 클릭으로 넣고 중복은 무시한다', () => {
    const spy = vi.fn();
    render(<Host spy={spy} />);
    const input = screen.getByLabelText('관심 섹터') as HTMLInputElement;
    fireEvent.change(input, { target: { value: '2차전지' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(spy).toHaveBeenLastCalledWith(['반도체', '2차전지']);
    fireEvent.change(input, { target: { value: '조선, 방산' } });
    expect(spy).toHaveBeenLastCalledWith(['반도체', '2차전지', '조선', '방산']);
    fireEvent.change(input, { target: { value: '반도체' } });
    fireEvent.blur(input);
    expect(spy).toHaveBeenCalledTimes(2);
    expect(input.value).toBe('');
  });
  it('한글 조합 중의 Enter 는 넣지 않는다', () => {
    const spy = vi.fn();
    render(<Host spy={spy} />);
    const input = screen.getByLabelText('관심 섹터');
    fireEvent.change(input, { target: { value: '바이' } });
    fireEvent.keyDown(input, { key: 'Enter', keyCode: 229 });
    expect(spy).not.toHaveBeenCalled();
  });
  it('× 로 빼고, 뺀 직후 되돌리기 단추로 제자리에 돌린다', () => {
    const spy = vi.fn();
    render(<Host spy={spy} />);
    const x = screen.getByRole('button', { name: '반도체 빼기' });
    expect(x.tabIndex).toBe(-1); // Tab 으로 칩 × 를 지나지 않는다
    fireEvent.click(x);
    expect(spy).toHaveBeenLastCalledWith([]);
    fireEvent.click(screen.getByRole('button', { name: '반도체 되돌리기' }));
    expect(spy).toHaveBeenLastCalledWith(['반도체']);
    expect(screen.queryByRole('button', { name: '반도체 되돌리기' })).toBeNull();
  });
  it('빈 칸의 Backspace: 첫 번째는 마지막 칩을 고르기만, 두 번째에 뺀다(U-C: 오타 지우다 종목이 저장째 사라짐)', () => {
    const spy = vi.fn();
    function Many() {
      const [v, setV] = useState<string[]>(['바다해운', '하람철강']);
      return <TokenInput id="t" label="관심 종목" value={v} onChange={(n) => { spy(n); setV(n); }} />;
    }
    render(<Many />);
    const input = screen.getByLabelText('관심 종목') as HTMLInputElement;
    // '가나' 를 치고 Backspace 4번: 글자 2개는 입력칸이 지우고(여기서는 값 변경으로), 그 뒤 두 번은 고르기 → 하나 빼기
    fireEvent.change(input, { target: { value: '가나' } });
    fireEvent.keyDown(input, { key: 'Backspace' });
    fireEvent.change(input, { target: { value: '' } });
    expect(spy).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: 'Backspace' });
    expect(spy).not.toHaveBeenCalled();
    expect(document.querySelector('.tok.sel')?.textContent).toContain('하람철강');
    fireEvent.keyDown(input, { key: 'Backspace' });
    expect(spy).toHaveBeenLastCalledWith(['바다해운']);
    expect(spy).toHaveBeenCalledTimes(1);
    // Ctrl+Z 로 되돌린다
    fireEvent.keyDown(input, { key: 'z', ctrlKey: true });
    expect(spy).toHaveBeenLastCalledWith(['바다해운', '하람철강']);
  });
  it('←/→ 로 칩을 고르고 Delete 로 뺀다. 글자를 치면 고르기 해제', () => {
    const spy = vi.fn();
    function Many() {
      const [v, setV] = useState<string[]>(['가', '나', '다']);
      return <TokenInput id="t" label="관심 종목" value={v} onChange={(n) => { spy(n); setV(n); }} />;
    }
    render(<Many />);
    const input = screen.getByLabelText('관심 종목');
    fireEvent.keyDown(input, { key: 'ArrowLeft' });
    fireEvent.keyDown(input, { key: 'ArrowLeft' });
    expect(document.querySelector('.tok.sel')?.textContent).toContain('나');
    fireEvent.keyDown(input, { key: 'Delete' });
    expect(spy).toHaveBeenLastCalledWith(['가', '다']);
    fireEvent.keyDown(input, { key: 'ArrowLeft' });
    fireEvent.change(input, { target: { value: 'x' } });
    expect(document.querySelector('.tok.sel')).toBeNull();
  });
});
