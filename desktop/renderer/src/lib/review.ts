// 채널 표: 저장된 글의 채널별 7일 합계로 정렬한다. 첫 브리핑 앞 '채널 확인'은 0건 채널의 읽기를 미리 꺼 둔다(확정은 사용자가).
// 검토를 보일지는 코어가 정한다(/api/state 의 review_pending: 첫 수집 뒤 한 번).
import type { Channel, ChannelStat, CollectRow } from '../api/types';

export interface ReviewRow {
  id: number;
  title: string;
  username: string | null;
  /** 지금 읽는 채널인가(저장된 선택) */
  selected: boolean;
  measured: boolean;
  total: number;
  perDay: number;
  last24h: number;
  /** 읽은 채널 전체 7일 합계에서 차지하는 비율(0~1). 읽지 않았으면 null */
  share: number | null;
  /** 합계가 유난히 많은 채널 */
  heavy: boolean;
}

/** 한 채널이 '유난히 많다'고 볼 비율: 평균 몫의 2.5배, 그리고 15% 이상 */
export function heavyCut(measuredCount: number): number {
  return Math.max(0.15, measuredCount ? 2.5 / measuredCount : 1);
}

/** 표에 넣을 채널: 지금 읽는 채널 + 마지막 읽기 결과에 있는 채널(뺀 것을 다시 넣을 수 있게). all 이면 구독 채널 전체.
 *  stats: 아직 읽지 않은 채널의 어림값(글 번호 차이). 읽은 채널은 저장된 글로 센 rows 가 우선이다. */
export function buildReview(channels: readonly Channel[], rows: readonly CollectRow[], stats?: ReadonlyMap<number, ChannelStat>,
  all = false): ReviewRow[] {
  const byId = new Map<number, CollectRow>();
  const byTitle = new Map<string, CollectRow>();
  for (const r of rows) {
    if (typeof r.id === 'number') byId.set(r.id, r);
    else if (r.title) byTitle.set(r.title, r); // id 가 없던 예전 결과
  }
  const found = (c: Channel) => byId.get(c.id) ?? (c.title ? byTitle.get(c.title) : undefined);
  const list = all ? [...channels] : channels.filter((c) => c.selected || found(c));
  const measured = list.filter((c) => found(c));
  const sum = measured.reduce((n, c) => n + (found(c)?.total ?? 0), 0);
  const cut = heavyCut(measured.length);
  const out = list.map((c): ReviewRow => {
    const m = found(c);
    const e = m ? undefined : stats?.get(c.id);
    const total = m?.total ?? e?.total ?? 0;
    const share = m && sum > 0 ? total / sum : null;
    return {
      id: c.id, title: c.title || '(이름 없음)', username: c.username, selected: c.selected, measured: !!m,
      total, perDay: m?.per_day ?? e?.per_day ?? 0, last24h: m?.last24h ?? e?.last24h ?? 0, share,
      heavy: share != null && total > 0 && share >= cut,
    };
  });
  return out.sort((a, b) => Number(b.measured) - Number(a.measured) || b.total - a.total || a.title.localeCompare(b.title, 'ko'));
}

/** 첫 브리핑 앞 '채널 확인'의 처음 체크(읽기): 지금 읽는 채널 중 7일 합계가 0 이 아닌 것 */
export function suggestPicked(rows: readonly ReviewRow[]): Set<number> {
  return new Set(rows.filter((r) => r.selected && !(r.measured && r.total === 0)).map((r) => r.id));
}

/** 지금 저장된 읽기 */
export function currentPicked(rows: readonly ReviewRow[]): Set<number> {
  return new Set(rows.filter((r) => r.selected).map((r) => r.id));
}

/** 바꾼 것: 뺀 채널 수·넣은 채널 수 */
export function diffPicked(base: ReadonlySet<number>, picked: ReadonlySet<number>): { removed: number; added: number } {
  return { removed: [...base].filter((x) => !picked.has(x)).length, added: [...picked].filter((x) => !base.has(x)).length };
}

/** 읽기를 끝낸 뒤 제안: 지금 읽지 않는 채널 + 7일 합계 0 인 채널 */
export function suggestExcluded(rows: readonly ReviewRow[]): Set<number> {
  return new Set(rows.filter((r) => !r.selected || (r.measured && r.total === 0)).map((r) => r.id));
}

/** 지금 저장된 그대로 */
export function currentExcluded(rows: readonly ReviewRow[]): Set<number> {
  return new Set(rows.filter((r) => !r.selected).map((r) => r.id));
}

/** 저장할 채널 id: 표에서 제외하지 않은 것 */
export function keptIds(rows: readonly ReviewRow[], excluded: ReadonlySet<number>): number[] {
  return rows.filter((r) => !excluded.has(r.id)).map((r) => r.id);
}

export function sameSet(a: ReadonlySet<number>, b: ReadonlySet<number>): boolean {
  return a.size === b.size && [...a].every((x) => b.has(x));
}
