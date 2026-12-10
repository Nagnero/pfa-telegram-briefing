// 수집·브리핑 상태. 작업이 도는 동안은 1.5초, 쉬는 동안은 30초마다 다시 묻는다(정한 시각의 자동 브리핑을 알아채려고).
// 사이드바·브리핑·채널·진단이 함께 쓴다.
import { useCallback, useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, api, errorMessage, qk } from '../api/client';
import type { Briefings } from '../api/types';

export function usePipeline() {
  const qc = useQueryClient();
  const b = useQuery({
    queryKey: qk.briefings,
    queryFn: api.briefings,
    refetchInterval: (query) => (query.state.data?.job ? 1500 : 30_000),
  });
  const running = !!b.data?.job;
  const collecting = running && b.data?.job?.phase === 'collect';
  const c = useQuery({
    queryKey: qk.collect,
    queryFn: api.collectStatus,
    refetchInterval: collecting ? 1500 : false,
  });
  // 작업이 끝나는 순간 글 수·채널 표·상태를 새로 읽는다
  const was = useRef(running);
  useEffect(() => {
    if (was.current && !running) {
      void qc.invalidateQueries({ queryKey: ['briefing'] }); // 다시 요약한 브리핑
      void qc.invalidateQueries({ queryKey: qk.collect });
      void qc.invalidateQueries({ queryKey: qk.state });
      void qc.invalidateQueries({ queryKey: qk.diagnostics });
    }
    was.current = running;
  }, [running, qc]);

  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  // 방금 시작된 작업을 곧바로 '도는 중'으로 보이고(다음 응답을 기다리지 않게) 상태를 새로 읽는다
  const follow = useCallback(async (what: 'collect' | 'brief', trigger = 'manual') => {
    qc.setQueryData<Briefings>(qk.briefings, (old) => old && ({
      ...old, job: old.job ?? { kind: what, trigger, phase: 'collect', done: 0, total: 0, current: null, run_id: null, started_at: '' },
    }));
    await Promise.all([qc.invalidateQueries({ queryKey: qk.briefings }), qc.invalidateQueries({ queryKey: qk.collect })]);
  }, [qc]);

  /** 요약 없이 만든 브리핑을 같은 범위로 다시 요약 */
  const resummarize = useCallback(async (runId: number) => {
    setStartError(null);
    setStarting(true);
    try {
      await api.resummarize(runId);
      qc.setQueryData<Briefings>(qk.briefings, (old) => old && ({
        ...old, job: old.job ?? { kind: 'brief', trigger: 'resummarize', phase: 'summarize', done: 0, total: 0, current: null, run_id: runId, started_at: '' },
      }));
      await qc.invalidateQueries({ queryKey: qk.briefings });
    } catch (e) {
      setStartError(errorMessage(e));
    } finally {
      setStarting(false);
    }
  }, [qc]);

  const run = useCallback(async (what: 'collect' | 'brief') => {
    setStartError(null);
    setStarting(true);
    try {
      await (what === 'collect' ? api.collectStart() : api.briefNow());
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 409)) { // 409 = 이미 도는 중: 그대로 따라간다
        setStartError(errorMessage(e));
        setStarting(false);
        return false;
      }
    }
    await follow(what);
    setStarting(false);
    return true;
  }, [follow]);


  return {
    briefings: b.data, collect: c.data, loading: b.isPending, loadError: b.error ?? c.error,
    job: b.data?.job ?? null, running, collecting,
    startCollect: () => run('collect'), briefNow: () => run('brief'), resummarize, starting, startError,
    follow: (what: 'collect' | 'brief') => follow(what, what === 'collect' ? 'channels' : 'manual'),
  };
}

export type Pipeline = ReturnType<typeof usePipeline>;
