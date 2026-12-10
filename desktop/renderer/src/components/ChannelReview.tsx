// 채널 표 하나. 첫 브리핑 앞의 '채널 확인'(브리핑 화면)과 채널 화면이 같이 쓴다. 체크 = 읽기.
// 숫자: 읽은 채널은 저장된 글로 센 7일 합계·최근 24시간, 아직 읽지 않은 채널은 글 번호로 어림한 값(≈). 하루 평균(= 7일 합계 / 7)은 뺐다.
// 읽는 채널을 위에, 안 읽는 채널은 아래에 흐리게. 마지막 읽기 칸은 시각 또는 '못 읽음'(사유는 칸의 title). 좁은 창에서도 이 칸은 남긴다(최근 24시간을 숨긴다).
// 브리핑에 쓸 글: 7일 합계 가운데 브리핑에 쓸 수 있는 글(코어의 usable, 없으면 글자가 있는 글 text)이 2할 밑이면 채널 이름 아래 '쓸 글 N'.
//   링크만·사진만 올리는 채널을 알아보게 한다. 두 값이 다 없으면 아무것도 보이지 않는다.
import { useMemo } from 'react';
import type { Channel, ChannelStat, CollectRow } from '../api/types';
import { fmt } from '../lib/format';
import { buildReview, type ReviewRow } from '../lib/review';
import { ago } from '../lib/time';

function pct(share: number | null): string {
  if (share == null) return '–';
  const p = share * 100;
  return p > 0 && p < 1 ? '<1%' : `${Math.round(p)}%`;
}

function Num({ r, v, est }: { r: ReviewRow; v: number; est: ChannelStat | undefined }) {
  const t = fmt(v);
  if (r.measured) return <>{t}</>;
  if (est) return <span className="t3" title="글 번호로 어림한 값">≈{t}</span>;
  return <span className="t3">–</span>;
}

/** 마지막 읽기: '6분 전' / '못 읽음' / '–' */
export function lastRead(row: CollectRow | undefined, now = Date.now()): { text: string; err: boolean } {
  if (!row) return { text: '–', err: false };
  if (row.last_error) return { text: '못 읽음', err: true };
  return row.last_ok_at ? { text: ago(row.last_ok_at, now), err: false } : { text: '–', err: false };
}

/** 브리핑에 쓸 수 있는 글이 드문 채널이면 그 수(아니면 null). 코어의 usable 이 먼저, 없으면 글자 있는 글(text). */
export function scarceUsable(row: CollectRow | undefined): number | null {
  if (!row || !row.total || row.total < 5) return null;
  const u = typeof row.usable === 'number' ? row.usable : typeof row.text === 'number' ? row.text : null;
  if (u == null) return null;
  return u / row.total < 0.2 ? u : null;
}

export function ChannelTable({ channels, rows, stats, picked, onToggle, mode }: {
  channels: readonly Channel[]; rows: readonly CollectRow[]; stats?: ReadonlyMap<number, ChannelStat>;
  picked: ReadonlySet<number>; onToggle: (id: number) => void; mode: 'review' | 'manage';
}) {
  const list = useMemo(() => buildReview(channels, rows, stats, mode === 'manage'), [channels, rows, stats, mode]);
  const byRow = useMemo(() => new Map(rows.filter((r) => typeof r.id === 'number').map((r) => [r.id as number, r])), [rows]);
  // 읽는 채널(저장된 선택)을 위에. 고르는 동안에는 줄이 움직이지 않게 저장된 선택 기준으로만 줄 세운다
  const ordered = useMemo(() => [...list].sort((a, b) => Number(b.selected) - Number(a.selected)), [list]);
  const reading = list.filter((r) => picked.has(r.id)).length;
  const sum = list.reduce((n, r) => n + (r.measured && picked.has(r.id) ? r.total : 0), 0);
  return (
    <div id="ch-review" data-mode={mode}>
      <div className="sumline num">
        <span>읽기 <b>{reading}</b> / {list.length}곳</span>
        {sum > 0 && <span>7일 합계 <b>{fmt(sum)}</b>건</span>}
      </div>
      <table className="tbl review">
        <thead>
          <tr>
            <th className="w-12">읽기</th><th>채널</th><th className="r">7일 합계</th>
            {mode === 'review' && <th className="r">비중</th>}
            <th className="r col-hide">최근 24시간</th>
            {mode === 'manage' && <th className="r">마지막 읽기</th>}
          </tr>
        </thead>
        <tbody>
          {ordered.map((r) => {
            const on = picked.has(r.id);
            const est = stats?.get(r.id);
            const row = byRow.get(r.id);
            const lr = lastRead(row);
            const scarce = r.measured && on ? scarceUsable(row) : null;
            const cls = [on ? '' : 'off', r.heavy && on ? 'heavy' : ''].filter(Boolean).join(' ');
            return (
              <tr key={r.id} className={cls || undefined} data-id={r.id} data-zero={r.measured && r.total === 0 ? '1' : undefined}
                data-on={on ? '1' : undefined} onClick={() => onToggle(r.id)}>
                <td>
                  <input type="checkbox" className="cb" checked={on} aria-label={`${r.title} 읽기`}
                    onChange={() => onToggle(r.id)} onClick={(e) => e.stopPropagation()} />
                </td>
                <td className="nm">{r.title}{r.username ? <small>@{r.username}</small> : null}
                  {scarce != null && <small className="warn-t" data-scarce={scarce}>쓸 글 {fmt(scarce)}</small>}</td>
                <td className="r"><Num r={r} v={r.total} est={est} /></td>
                {mode === 'review' && <td className="r share">{pct(r.share)}</td>}
                <td className="r col-hide"><Num r={r} v={r.last24h} est={est} /></td>
                {mode === 'manage' && (
                  <td className={`r${lr.err ? ' err-t' : ' t3'}`} title={r.selected && row?.last_error ? row.last_error : undefined}>{r.selected ? lr.text : ''}</td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
