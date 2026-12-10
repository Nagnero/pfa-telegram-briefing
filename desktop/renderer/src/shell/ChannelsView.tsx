// 채널 화면: 구독 채널 전체를 표 하나로(체크 = 읽기). 읽는 채널이 위, 안 읽는 채널은 아래에 흐리게(≈ 어림값).
// 바꾸면 위 막대에 '2곳 빼기 · 1곳 넣기' + 취소·저장. 뺀 채널은 더 읽지 않고, 저장된 글은 남기되 검색·새 브리핑에서 뺀다.
// 새로 넣은 채널은 저장하자마자 그 채널만 읽는다(진행은 이 화면·브리핑 화면·사이드바에 같은 글자로).
// 새 채널의 7일치 가운데 지난 브리핑보다 앞선 글은 브리핑에 넣지 않는다: 상태값 '새 채널 1곳 · 글 18건 · 다음 브리핑부터'.
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import { ChannelTable } from '../components/ChannelReview';
import { ErrorNote, Skeleton, useDelayed } from '../components/basics';
import { filterChannels } from '../lib/channels';
import { buildReview, currentPicked, diffPicked } from '../lib/review';
import { JobStatus } from './JobStatus';
import type { Pipeline } from './usePipeline';

export function ChannelsView({ pipeline }: { pipeline: Pipeline }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: qk.channels, queryFn: api.channels });
  const slow = useDelayed(list.isPending);
  const running = pipeline.running;
  const rows = pipeline.collect?.rows ?? [];
  // 아직 읽지 않은 채널의 어림값. 코어가 뒤에서 세는 동안 1.5초마다 다시 묻는다
  const stats = useQuery({
    queryKey: qk.channelStats, queryFn: api.channelStats, enabled: !!list.data,
    refetchInterval: (q) => (q.state.data?.counting ? 1500 : false),
  });
  const statMap = useMemo(() => new Map((stats.data?.rows ?? []).map((r) => [r.id, r])), [stats.data]);
  const base = useMemo(() => currentPicked(buildReview(list.data ?? [], rows, undefined, true)), [list.data, rows]);
  const [picked, setPicked] = useState<Set<number> | null>(null);
  const cur = picked ?? base;
  const diff = diffPicked(base, cur);
  const changed = diff.removed > 0 || diff.added > 0;
  const [query, setQuery] = useState('');
  const shown = useMemo(() => filterChannels(list.data ?? [], query), [list.data, query]);

  const save = useMutation({
    mutationFn: () => api.saveChannels([...cur]),
    onSuccess: async (r) => {
      setPicked(null);
      await Promise.all([qc.invalidateQueries({ queryKey: qk.channels }), qc.invalidateQueries({ queryKey: qk.state }),
        qc.invalidateQueries({ queryKey: qk.collect }), qc.invalidateQueries({ queryKey: qk.briefings }),
        qc.invalidateQueries({ queryKey: qk.channelStats })]);
      if (r.reading) await pipeline.follow('collect');
    },
  });
  const toggle = (id: number) => {
    const next = new Set(cur);
    if (next.has(id)) next.delete(id); else next.add(id);
    setPicked(next);
  };
  const pending = !running ? (pipeline.briefings?.pending?.messages ?? 0) : 0;
  const briefNow = () => { window.location.hash = '#/briefing'; void pipeline.briefNow(); };
  const diffText = [diff.removed ? `${diff.removed}곳 빼기` : '', diff.added ? `${diff.added}곳 넣기` : ''].filter(Boolean).join(' · ');

  return (
    <>
      <div className="topbar">
        <h1>채널</h1>
        <span className="sp" />
        {changed ? (
          <>
            <span className="t2 num text-[13px]" id="ch-diff">{diffText}</span>
            <button type="button" className="btn" id="ch-cancel" onClick={() => { setPicked(null); save.reset(); }} disabled={save.isPending}>취소</button>
            <button type="button" className="btn btn-pri" id="ch-save" disabled={!cur.size || save.isPending} onClick={() => save.mutate()}>
              저장
            </button>
          </>
        ) : (
          <>
            <JobStatus pipeline={pipeline} id="ch-job" view="channels" />
            {pending > 0 && (
              <button type="button" className="btn btn-pri" id="ch-reflect" onClick={briefNow} disabled={pipeline.starting}>새 글 읽고 만들기</button>
            )}
            <button type="button" className="btn" id="ch-measure" onClick={pipeline.startCollect} disabled={running || pipeline.starting || !base.size}>
              새 글 읽기
            </button>
          </>
        )}
      </div>
      <div className="wrap" id="channels-view">
        {list.isPending && slow && <Skeleton rows={3} label="채널 목록 읽는 중" />}
        {list.error ? <div className="pt-6" id="channels-err"><ErrorNote error={list.error} onRetry={() => list.refetch()} /></div> : null}
        {save.error ? <div className="pt-4"><ErrorNote error={save.error} /></div> : null}
        {pipeline.startError ? <div className="pt-4"><ErrorNote error={pipeline.startError} /></div> : null}
        {list.data && (list.data.length ? (
          <div className="max-w-215">
            <div className="mt-4 flex flex-wrap items-center gap-2" id="pick-tools">
              <label className="search w-60">
                <i className="ico ico-search" aria-hidden="true" />
                <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="채널 찾기" aria-label="채널 찾기" />
              </label>
              {stats.data?.counting
                ? <span className="wait num ml-auto" id="pick-counting"><span className="spin" />글 수 세는 중 <span className="t3">{stats.data.done} / {stats.data.total}곳</span></span>
                : stats.data?.stopped ? <span className="hint err ml-auto" id="pick-counting">{stats.data.stopped}</span> : null}
            </div>
            <ChannelTable channels={shown} rows={rows} stats={statMap} picked={cur} onToggle={toggle} mode="manage" />
          </div>
        ) : <div className="empty px-3 pt-6"><h2>구독 중인 채널 없음</h2></div>)}
      </div>
    </>
  );
}
