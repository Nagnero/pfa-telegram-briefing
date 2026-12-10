// 다른 프로세스(MCP 서버 등)가 같은 DB·설정을 고친 뒤 창으로 돌아오면 화면 값을 다시 읽는다.
// 값만 바꾸고 쓰던 입력(저장 전 수정)은 각 화면의 로컬 상태가 먼저 보이므로 덮이지 않는다.
// 무거운 AI 상태(providers·llmSettings·llmJobs)는 useLlm 이 따로 처리하므로 여기서 건드리지 않는다.
import { useEffect } from 'react';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import type { Briefings } from '../api/types';
import { qk } from '../api/client';

/** 이 간격 안에 또 돌아오면 다시 읽지 않는다 */
export const FOCUS_REFRESH_MS = 3_000;

/** 지금 화면에 쓰이는(active) 값만 다시 읽는다. 이미 읽는 중이면 취소하지 않고 그 요청을 따른다. */
export function refreshOnFocus(qc: QueryClient): void {
  const keys: (readonly unknown[])[] = [
    qk.state, qk.channels, qk.interests, qk.briefSettings, qk.summarizer, qk.collector, qk.connect, qk.notify, qk.muted,
    ['briefing'], // 브리핑 본문(항목·피드백)
  ];
  // 작업이 도는 동안은 1.5초 주기 조회가 이미 최신을 가져온다
  if (!qc.getQueryData<Briefings>(qk.briefings)?.job) keys.push(qk.briefings);
  for (const queryKey of keys) void qc.invalidateQueries({ queryKey, refetchType: 'active' }, { cancelRefetch: false });
}

/** 첫 설정 중: 채널 선택·관심·요약 담당만 다시 읽는다. 상태(qk.state)는 읽지 않는다: 단계가 저절로 넘어가지 않게(사용자가 '계속'을 누른다). */
export function refreshOnboardingOnFocus(qc: QueryClient): void {
  for (const queryKey of [qk.channels, qk.interests, qk.summarizer, qk.connect]) {
    void qc.invalidateQueries({ queryKey, refetchType: 'active' }, { cancelRefetch: false });
  }
}

export function useFocusRefresh(refresh: (qc: QueryClient) => void = refreshOnFocus): void {
  const qc = useQueryClient();
  useEffect(() => {
    let last = 0;
    const on = () => {
      if (document.visibilityState === 'hidden') return;
      const now = Date.now();
      if (now - last < FOCUS_REFRESH_MS) return;
      last = now;
      refresh(qc);
    };
    window.addEventListener('focus', on);
    document.addEventListener('visibilitychange', on);
    return () => {
      window.removeEventListener('focus', on);
      document.removeEventListener('visibilitychange', on);
    };
  }, [qc, refresh]);
}
