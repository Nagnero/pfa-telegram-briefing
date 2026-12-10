// 설정 > 진단: 저장소에 쌓인 글, 채널 글(곳·하루 건수 한 줄. 채널별 숫자는 채널 화면에 있다), 최근 24시간 AI 호출, 최근 브리핑 실행.
import { useQuery } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import { ErrorNote } from '../components/basics';
import { fmt } from '../lib/format';
import { stamp } from '../lib/time';
import type { Pipeline } from './usePipeline';

const STATUS: Record<string, string> = { ready: '완료', ready_degraded: '요약 없음', failed: '실패', running: '만드는 중', skipped: '새 글 없음' };

export function Diagnostics({ pipeline }: { pipeline: Pipeline }) {
  const q = useQuery({ queryKey: qk.diagnostics, queryFn: api.diagnostics });
  const c = pipeline.collect;
  const rows = [...(c?.rows ?? [])].sort((a, b) => b.total - a.total);
  const d = q.data;
  return (
    <div id="diag">
      {q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : null}
      <div className="srow" id="diag-store">
        <div className="l">
          <b>저장소</b>
          <span className="num">{d ? `글 ${fmt(d.messages)}건 · 같은 글 묶음 ${fmt(d.clusters)}개 · ${fmt(Math.round(d.db_bytes / 1024))}KB` : ''}</span>
        </div>
      </div>
      <div className="srow" id="diag-llm">
        <div className="l">
          <b>AI 호출</b>
          <span className="num">{d ? `최근 24시간 ${fmt(d.llm_24h.calls)}회 · 실패 ${fmt(d.llm_24h.failed)}회${d.llm_24h.web ? ` · 웹 검색 ${fmt(d.llm_24h.web)}회` : ''}` : ''}</span>
        </div>
      </div>
      <div className="srow" id="diag-measure" data-state={c?.state ?? 'idle'}>
        <div className="l">
          <b>채널 글</b>
          <span className="num" id="m-text">
            {c?.state === 'running' ? `${pipeline.job?.done ?? 0} / ${pipeline.job?.total ?? 0}${pipeline.job?.current ? ` · ${pipeline.job.current}` : ''}`
              : c?.summary ? `채널 ${rows.length}곳 · 하루 ${fmt(c.summary.per_day_total)}건` : '최근 7일'}
          </span>
        </div>
      </div>
      {(c?.warnings ?? []).map((w) => <p className="note note-warn mt-3" key={w}>{w}</p>)}
      {c?.error && <div className="py-3"><ErrorNote error={c.error} /></div>}
      {d && d.runs.length > 0 && (
        <table className="tbl plain mt-6" id="diag-runs">
          <thead><tr><th>브리핑</th><th>상태</th><th className="col-hide">오류</th></tr></thead>
          <tbody>
            {d.runs.map((r) => (
              <tr key={r.id}>
                <td className="num">{stamp(r.finished_at ?? r.started_at)}</td>
                <td>{STATUS[r.status] ?? r.status}</td>
                <td className="col-hide t3">{r.error ?? ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
