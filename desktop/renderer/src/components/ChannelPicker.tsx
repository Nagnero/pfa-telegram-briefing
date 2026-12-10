// 구독 채널 목록에서 읽을 채널을 고르는 표. 첫 실행과 채널 화면의 '다시 고르기'가 함께 쓴다.
// 채널 화면에서는 stats 를 받아 채널별 7일 합계·하루 평균·최근 24시간을 함께 보이고 합계순·이름순으로 정렬한다
// (읽은 채널은 저장된 글로 센 값, 아직 읽지 않은 채널은 글 번호로 어림한 값이라 '≈').
import { useMemo, useRef, useState } from 'react';
import type { Channel, ChannelStat, ChannelStats } from '../api/types';
import { bySubscribers, filterChannels } from '../lib/channels';
import { fmt, fmtCount } from '../lib/format';

export type PickSort = 'total' | 'name';

export function sortPicker(channels: readonly Channel[], stats: ReadonlyMap<number, ChannelStat>, sort: PickSort): Channel[] {
  const name = (c: Channel) => c.title ?? '';
  return [...channels].sort((a, b) => {
    if (sort === 'name') return name(a).localeCompare(name(b), 'ko');
    const x = stats.get(a.id)?.total ?? -1;
    const y = stats.get(b.id)?.total ?? -1;
    return y - x || name(a).localeCompare(name(b), 'ko');
  });
}

function Num({ s, v }: { s: ChannelStat | undefined; v: number | undefined }) {
  if (!s || v == null) return <span className="t3">–</span>;
  return s.source === 'estimate' ? <span title="글 번호로 어림한 값">≈{fmt(v)}</span> : <>{fmt(v)}</>;
}

export function ChannelPicker({ channels, picked, onChange, stats }: {
  channels: Channel[]; picked: ReadonlySet<number>; onChange: (next: Set<number>) => void;
  /** 채널 화면에서만: 채널별 숫자. undefined 면 구독자 수만 보인다(첫 실행) */
  stats?: ChannelStats | null;
}) {
  const withStats = stats !== undefined;
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<PickSort>('total');
  const byId = useMemo(() => new Map((stats?.rows ?? []).map((r) => [r.id, r])), [stats]);
  // 처음 골라져 있던 채널을 위에 둔다. 고르는 동안에는 줄이 움직이지 않게 처음 순서를 지킨다.
  const first = useRef(picked);
  // 숫자가 도착하는 동안(세는 중)은 줄이 움직이지 않게, 다 센 뒤나 정렬을 바꿀 때만 다시 줄 세운다
  const counting = !!stats?.counting;
  const frozen = useRef<{ key: string; order: number[] } | null>(null);
  const sorted = useMemo(() => {
    if (!withStats) {
      return [...channels].sort((a, b) => Number(first.current.has(b.id)) - Number(first.current.has(a.id)) || bySubscribers(a, b));
    }
    const key = `${sort}-${counting ? 'counting' : 'done'}-${channels.length}`;
    if (!frozen.current || frozen.current.key !== key || !counting) {
      frozen.current = { key, order: sortPicker(channels, byId, sort).map((c) => c.id) };
    }
    const pos = new Map(frozen.current.order.map((id, i) => [id, i]));
    return [...channels].sort((a, b) => (pos.get(a.id) ?? 1e9) - (pos.get(b.id) ?? 1e9));
  }, [channels, withStats, sort, counting, byId]);
  const shown = useMemo(() => filterChannels(sorted, query), [sorted, query]);
  const toggle = (id: number) => {
    const next = new Set(picked);
    if (next.has(id)) next.delete(id); else next.add(id);
    onChange(next);
  };
  const setShown = (on: boolean) => {
    const next = new Set(picked);
    for (const c of shown) { if (on) next.add(c.id); else next.delete(c.id); }
    onChange(next);
  };
  const cols = withStats ? 6 : 3;
  return (
    <>
      <div className="mt-5 flex flex-wrap items-center gap-2" id="pick-tools">
        <label className="search w-60">
          <i className="ico ico-search" aria-hidden="true" />
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="채널 찾기" aria-label="채널 찾기" />
        </label>
        {withStats && (
          <div className="seg" id="pick-sort" role="radiogroup" aria-label="정렬">
            {([['total', '합계순'], ['name', '이름순']] as const).map(([v, label]) => (
              <button key={v} type="button" role="radio" aria-checked={sort === v} data-v={v} onClick={() => setSort(v)}>{label}</button>
            ))}
          </div>
        )}
        <button type="button" className="btn btn-sm" onClick={() => setShown(true)}>모두 고르기</button>
        <button type="button" className="btn btn-sm" onClick={() => setShown(false)}>모두 빼기</button>
        {withStats && (counting
          ? <span className="wait num ml-auto" id="pick-counting"><span className="spin" />글 수 세는 중 <span className="t3">{stats?.done ?? 0} / {stats?.total ?? 0}곳</span></span>
          : stats?.stopped ? <span className="hint err ml-auto" id="pick-counting">{stats.stopped}</span> : null)}
      </div>
      <div className="ob-list">
        <table className="tbl">
          <thead>
            <tr>
              <th className="w-9"><span className="sr-only">고르기</span></th><th>채널</th>
              {withStats && <><th className="r">7일 합계</th><th className="r col-hide">하루 평균</th><th className="r col-hide">최근 24시간</th></>}
              <th className="r col-hide">구독자</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((c) => {
              const on = picked.has(c.id);
              const name = c.title || '(이름 없음)';
              const s = byId.get(c.id);
              return (
                <tr key={c.id} onClick={() => toggle(c.id)} data-id={c.id} data-src={s?.source}>
                  <td>
                    <input
                      type="checkbox" className="cb" checked={on} aria-label={name}
                      onChange={() => toggle(c.id)} onClick={(e) => e.stopPropagation()}
                    />
                  </td>
                  <td className={on ? 'nm' : 'nm t2'}>
                    {name}{c.username ? <span className="t3 font-normal"> @{c.username}</span> : null}
                  </td>
                  {withStats && (
                    <>
                      <td className="r"><Num s={s} v={s?.total} /></td>
                      <td className="r col-hide"><Num s={s} v={s?.per_day} /></td>
                      <td className="r col-hide"><Num s={s} v={s?.last24h} /></td>
                    </>
                  )}
                  <td className="r col-hide t3">{c.participants != null ? fmtCount(c.participants) : '–'}</td>
                </tr>
              );
            })}
            {!shown.length && (
              <tr><td colSpan={cols} className="t3">없음</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
