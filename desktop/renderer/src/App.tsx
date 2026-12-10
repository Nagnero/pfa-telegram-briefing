// 맨 위: 서버 상태를 읽어 첫 실행 흐름과 앱 틀 중 하나를 보여 준다.
import { useCallback, useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qk } from './api/client';
import { ErrorNote, useDelayed } from './components/basics';
import { isStage, loadProgress, resolveStage, saveProgress, type Progress, type Stage } from './lib/stage';
import { Onboarding } from './onboarding/Onboarding';
import { Shell } from './shell/Shell';

declare global {
  interface Window {
    /** 검증·개발용: 로그인 없이는 화면 이동으로 갈 수 없는 곳을 직접 연다(E2E 가 '직접 진입'으로 쓴다). 서버 쪽 잠금은 그대로다. */
    pfaDev?: { go(stage: Stage | null): void };
  }
}

export function App() {
  const qc = useQueryClient();
  const stateQ = useQuery({ queryKey: qk.state, queryFn: api.state });
  const [progress, setProgress] = useState<Progress>(loadProgress);
  const [forced, setForced] = useState<Stage | null>(null);
  const slow = useDelayed(stateQ.isPending);

  useEffect(() => {
    window.pfaDev = { go: (s) => setForced(s && isStage(s) ? s : null) };
    return () => { delete window.pfaDev; };
  }, []);

  const mark = useCallback((p: Progress) => { saveProgress(p); setProgress(p); }, []);

  // 첫 실행을 끝내는 순간: 앱 틀로 들어간다. 앱 틀이 코어에 '열림'을 알리면 코어가 첫 수집(채널별 7일)을 시작한다.
  const finish = useCallback(() => {
    mark('done');
    setForced(null);
    window.location.hash = '#/briefing';
    void qc.invalidateQueries({ queryKey: qk.state });
  }, [mark, qc]);

  if (stateQ.isPending) {
    return <div className="boot" id="boot">{slow && <p className="wait" role="status"><span className="spin" />불러오는 중</p>}</div>;
  }
  // 이미 받은 상태가 있으면 다시 읽기가 한 번 실패해도 앱 틀을 그대로 둔다
  // (틀을 내렸다 다시 올리면 브리핑 화면이 새로 마운트되어 '새 브리핑 따라가기'가 기준을 잃는다).
  if (!stateQ.data) {
    return (
      <div className="boot" id="boot">
        <div className="empty">
          <h2>PFA를 시작하지 못했습니다</h2>
          <div className="mt-3"><ErrorNote error={stateQ.error} onRetry={() => stateQ.refetch()} /></div>
        </div>
      </div>
    );
  }

  const state = stateQ.data;
  const stage = forced ?? resolveStage(state, progress);
  if (stage === 'app') return <Shell state={state} />;
  return (
    <Onboarding
      state={state} reached={stage}
      onAiDone={() => { if (state.interests_saved) finish(); else { mark('ai'); if (forced) setForced('interests'); } }}
      onFinish={finish}
    />
  );
}
