// 브리핑 화면. 첫 수집 → (한 번) 채널 확인 → 첫 브리핑. 그 뒤로는 고른 브리핑과 그 아래 대화(대화는 브리핑마다 따로).
// 주소 #/briefing 은 늘 최신 브리핑, #/briefing/<번호> 는 지난 브리핑을 골라 본 것(새로고침해도 남는다). 사이드바 기록에서 최신을 고르면 번호를 뗀다.
// #/briefing/<번호>/<항목> 은 그 브리핑의 그 항목(이전 소식의 '브리핑 열기'): 문서가 그 항목으로 내려가고 왼쪽 선으로 짚는다.
// 지난 브리핑을 보는 동안 위 막대에 '지난 브리핑' 상태값과 '최신으로' 단추.
// 새 브리핑이 생기면(새 글 읽고 만들기·정한 시각·놓친 브리핑) 지난 브리핑을 보던 중이어도 새 브리핑으로 옮긴다:
//   직접 누른 '새 글 읽고 만들기'의 결과는 그 자리에서 보는 것이 맞고, 창을 켜 둔 채 지난 브리핑에 머물러 있다가 아침 브리핑을 놓치지 않게.
//   지난 브리핑과 그 대화는 사이드바 기록·'['로 그대로 다시 열린다. 옮기거나 다른 브리핑을 고르면 맨 위로 올린다.
// '새 글 읽고 만들기': 채널의 새 글을 먼저 읽고(진행: 새 글 읽는 중 n / N곳) 지난 브리핑 뒤의 글로 만든다(요약 중 n / m).
// 새로 읽은 글까지 지난 브리핑 뒤의 글이 0건이면 만들지 않고 '새 글 없음'.
// 채널 확인: 위 막대 제목 '채널 확인', 주 단추 '첫 브리핑 만들기'(읽기를 끈 채널이 있으면 'N곳 빼고 첫 브리핑 만들기'). 체크 = 읽기.
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import type { AppState, PipelineJob } from '../api/types';
import { Doc } from '../briefing/Doc';
import { ChannelTable } from '../components/ChannelReview';
import { ErrorNote, ProgressBar, Skeleton, useDelayed } from '../components/basics';
import { jobProgress } from '../lib/jobs';
import { buildReview, currentPicked, diffPicked, suggestPicked } from '../lib/review';
import { currentRun, latestRun, runHref } from '../lib/runs';
import { JobStatus } from './JobStatus';
import type { Pipeline } from './usePipeline';

function Review({ pipeline }: { pipeline: Pipeline }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: qk.channels, queryFn: api.channels });
  const slow = useDelayed(list.isPending);
  const c = pipeline.collect;
  const rows = useMemo(() => buildReview(list.data ?? [], c?.rows ?? []), [list.data, c]);
  const [picked, setPicked] = useState<Set<number> | null>(null);
  const cur = picked ?? suggestPicked(rows);
  const off = diffPicked(currentPicked(rows), cur).removed;
  const save = useMutation({
    mutationFn: async () => {
      if (off || diffPicked(currentPicked(rows), cur).added) await api.saveChannels([...cur]);
      await api.reviewDone();
    },
    onSuccess: async () => {
      await Promise.all([qc.invalidateQueries({ queryKey: qk.briefings }), qc.invalidateQueries({ queryKey: qk.state }),
        qc.invalidateQueries({ queryKey: qk.channels }), qc.invalidateQueries({ queryKey: qk.collect })]);
    },
  });
  const toggle = (id: number) => {
    const next = new Set(cur);
    if (next.has(id)) next.delete(id); else next.add(id);
    setPicked(next);
  };
  const ready = !!list.data && !!c && c.state !== 'idle' && c.state !== 'running';
  return (
    <>
      <div className="topbar">
        <h1>채널 확인</h1>
        <span className="sp" />
        <button type="button" className="btn btn-pri num" id="rv-save" data-excluded={off}
          disabled={!ready || !cur.size || save.isPending} onClick={() => save.mutate()}>
          {off ? `${off}곳 빼고 첫 브리핑 만들기` : '첫 브리핑 만들기'}
        </button>
      </div>
      <div className="wrap pt-2" id="briefing-review">
        <div className="max-w-215">
          {list.error ? <ErrorNote error={list.error} onRetry={() => list.refetch()} /> : null}
          {save.error ? <div className="pb-3"><ErrorNote error={save.error} /></div> : null}
          {ready ? <ChannelTable channels={list.data!} rows={c!.rows} picked={cur} onToggle={toggle} mode="review" />
            : slow ? <Skeleton rows={3} label="채널 목록 읽는 중" /> : null}
        </div>
      </div>
    </>
  );
}

/** 새 브리핑 따라가기의 기준(마지막으로 본 최신 브리핑 번호). 화면이 다시 마운트돼도 남도록 모듈에 둔다. */
export const followSeen: { latest: number | null | undefined } = { latest: undefined };

function Progress({ job, idle, n, first }: { job: PipelineJob | null; idle: boolean; n: number; first: boolean }) {
  const collecting = job?.phase === 'collect';
  const summarizing = job?.phase === 'summarize';
  const collectDone = summarizing || (!job && !idle);
  // 채널 확인 뒤의 첫 브리핑: 채널 확인은 이미 끝난 단계이고, 다시 도는 읽기는 그 사이의 새 글 읽기다
  const afterReview = first && job?.kind === 'brief' && job.trigger === 'first';
  const mark = (on: boolean, done: boolean) => (on ? <span className="spin" />
    : done ? <i className="ico ico-check text-accent" aria-hidden="true" /> : <span className="dot off mr-0!" />);
  const reviewLine = first && <li><span className="mark">{mark(false, summarizing || afterReview)}</span>채널 확인</li>;
  return (
    <>
    <ul className="prog mt-0! max-w-120" id="brief-progress" data-phase={job?.phase ?? 'idle'} role="status">
      {afterReview && reviewLine}
      <li>
        <span className="mark">{mark(collecting, collectDone)}</span>
        {afterReview ? '새 글 읽기' : '채널 글 읽기'} <span className="v num">{collecting ? `${job?.done ?? 0} / ${job?.total || n}곳` : `${n}곳`}</span>
      </li>
      {collecting && job?.current && <li className="t3 pl-6" id="brief-current">{job.current}</li>}
      {!afterReview && reviewLine}
      {job?.kind !== 'collect' && (
        <li>
          <span className="mark">{mark(summarizing, false)}</span>
          요약 {summarizing && job?.step_total ? <span className="v num">{job.step_done ?? 0} / {job.step_total}</span> : null}
        </li>
      )}
    </ul>
    {job && <div className="mt-3 max-w-120"><ProgressBar id="brief-bar" {...jobProgress(job, n)} label={summarizing ? '요약' : '채널 글 읽기'} /></div>}
    </>
  );
}

export function BriefingView({ state, pipeline, sub, pick = null }: { state: AppState; pipeline: Pipeline; sub: string | null; pick?: string | null }) {
  const b = pipeline.briefings;
  const runs = b?.runs ?? [];
  const want = sub && /^\d+$/.test(sub) ? Number(sub) : null;
  const latest = latestRun(runs);
  const current = currentRun(runs, sub);
  const job = pipeline.job;
  const review = !!b?.review_pending && !job;
  const lastErr = b?.last && !b.last.ok ? b.last.error : null;
  const go = (id: number) => { window.location.hash = runHref(runs, id); };
  const old = current != null && latest != null && current !== latest;

  // 새 브리핑이 생기면 그 브리핑으로(지난 브리핑을 보던 중이면 주소의 번호를 뗀다).
  // 마지막으로 본 최신 번호는 모듈 값(followSeen)이다: 화면이 다시 마운트돼도(다른 화면에 다녀옴·앱 틀 다시 그림) 기준을 잃지 않는다.
  // 글 0건인 정한 시각·놓친 브리핑은 최신으로 치지 않으므로(lib/runs 의 latestRun) 생겨도 보던 브리핑에 머문다(U-B 22).
  useEffect(() => {
    if (!b) return;
    const prev = followSeen.latest;
    followSeen.latest = latest;
    if (prev === undefined || latest == null || (prev != null && latest <= prev)) return;
    if (want != null && want !== latest) window.location.hash = '#/briefing';
  }, [b, latest, want]);
  // 보는 브리핑이 바뀌면 맨 위로. '최신으로'를 눌렀으면(단추가 사라진다) 초점을 새 문서의 제목으로
  const toTitle = useRef(false);
  useEffect(() => {
    if (current != null) document.querySelector('.main')?.scrollTo?.({ top: 0 });
    if (!toTitle.current) return;
    toTitle.current = false;
    let tries = 0;
    const put = () => {
      const t = document.getElementById('brief-title');
      if (t) t.focus({ preventScroll: true });
      else if (++tries < 60) requestAnimationFrame(put);
    };
    requestAnimationFrame(put);
  }, [current]);

  if (review) return <Review pipeline={pipeline} />;
  return (
    <>
      <div className="topbar">
        <h1>브리핑</h1>
        {old && (
          <>
            <span className="tag tag-past" id="brief-past">지난 브리핑</span>
            <button type="button" className="btn btn-sm" id="brief-latest" onClick={() => { toTitle.current = true; go(latest!); }}>최신으로</button>
          </>
        )}
        <span className="sp" />
        {(current != null || !job) && <JobStatus pipeline={pipeline} id="brief-running" view="briefing" />}
        {/* 첫 수집이 도는 동안(아직 브리핑 없음)에는 잠긴 단추를 보이지 않는다 */}
        {(runs.length > 0 || !job) && (
          // 도는 동안은 aria-disabled: disabled 로 바꾸면 키보드로 누른 뒤 초점이 문서 밖(body)으로 빠진다
          <button type="button" className="btn" id="brief-now" disabled={!state.channels_selected}
            aria-disabled={!!job || pipeline.starting ? 'true' : undefined}
            onClick={() => { if (!job && !pipeline.starting) pipeline.briefNow(); }}>
            새 글 읽고 만들기
          </button>
        )}
      </div>
      {pipeline.loadError && !b ? <div className="wrap pt-6"><ErrorNote error={pipeline.loadError} /></div> : null}
      {pipeline.startError && current == null && <div className="wrap pt-4 max-w-160"><ErrorNote error={pipeline.startError} /></div>}
      {current != null ? (
        <>
          {/* 마지막 '새 글 읽고 만들기'가 실패했으면 문서 머리 안에(다시 하기는 위 막대의 같은 단추) */}
          <Doc key={current} runId={current} runs={runs} pipeline={pipeline} onGo={go}
            pick={current === want && pick && /^\d+$/.test(pick) ? Number(pick) : null}
            failNote={lastErr && !job && b?.last?.kind === 'brief' ? lastErr : null} />
        </>
      ) : b ? (
        <div className="wrap pt-6" id="briefing-empty" data-job={job?.phase ?? 'idle'}>
          <Progress job={job} idle={!b.last_collect_at} n={state.channels_selected} first={!runs.length} />
          {lastErr && !job && <div className="mt-3 max-w-120"><ErrorNote error={lastErr} onRetry={b.last?.kind === 'collect' ? pipeline.startCollect : pipeline.briefNow} /></div>}
        </div>
      ) : null}
    </>
  );
}
