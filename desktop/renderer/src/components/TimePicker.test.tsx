import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { TimePicker } from './TimePicker';

afterEach(() => cleanup());

describe('시각 고르기(키보드)', () => {
  it('열면 지금 시(00 이 아니라)에 초점, 시를 고르면 분 칸으로, 분에서 한 번 저장', async () => {
    const onChange = vi.fn();
    render(<TimePicker id="t" label="브리핑 시각" value="07:15" onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: '브리핑 시각 07:15' }));
    await waitFor(() => expect((document.activeElement as HTMLElement).dataset.h).toBe('7'));
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight' });
    expect((document.activeElement as HTMLElement).dataset.h).toBe('8');
    fireEvent.click(document.activeElement!); // Enter 는 단추의 클릭
    await waitFor(() => expect((document.activeElement as HTMLElement).dataset.m).toBe('15'));
    expect(onChange).not.toHaveBeenCalled(); // 시만 골랐을 때는 저장하지 않는다
    fireEvent.click(document.activeElement!);
    expect(onChange).toHaveBeenCalledWith('08:15');
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
