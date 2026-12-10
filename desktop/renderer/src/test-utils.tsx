// 부품 시험 공용: 가짜 window.pfa 와 QueryClient 감싸기.
import type { ReactElement } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import { vi } from 'vitest';
import type { AppState } from './api/types';

export const STATE0: AppState = { has_keys: false, logged_in: false, me: null, channels_selected: 0, interests_saved: false, collect: 'idle', review_pending: false };

type Reply = { status: number; data: unknown };
type Handler = (body: unknown) => Reply | unknown;

/** 경로별 응답을 정해 둔 가짜 통로. 값이면 200 으로, {status,data} 면 그대로 돌려준다. */
export function mockBridge(routes: Record<string, Handler | unknown>) {
  const api = vi.fn(async (method: string, path: string, body: unknown): Promise<Reply> => {
    const key = `${method} ${path}`;
    if (!(key in routes)) return { status: 404, data: { error: `시험에 없는 요청: ${key}` } };
    const h = routes[key];
    const v = typeof h === 'function' ? (h as Handler)(body) : h;
    if (v && typeof v === 'object' && 'status' in v && 'data' in v) return v as Reply;
    return { status: 200, data: v };
  });
  window.pfa = { api };
  return api;
}

export function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}
