// 브리핑 기록(사이드바 목록)과 '[' ']' 이동이 같이 쓰는 로직. runs 는 코어가 준 순서(오래된 것부터)다.
// 글이 없어 항목 0개로 끝난 정한 시각·놓친 브리핑(묻은 것도 없음)은 기록·'[' ']'·'최신'에서 뺀다: 석 달이면 열 몇 줄이 빈 줄로 목록을 채운다.
// 그 브리핑을 직접 열었으면(주소 번호) 그것만 목록에 보인다.
import type { RunRef } from '../api/types';
import { dayKey, dayLabel, dayTitle, stamp } from './time';

const WD = ['일', '월', '화', '수', '목', '금', '토'];
/** 짧은 날짜 '12/04 금' */
export function shortDay(iso: string): string {
  const t = dayTitle(iso); // '12월 4일 금요일'
  const wd = WD.find((d) => t.endsWith(`${d}요일`)) ?? '';
  return `${stamp(iso).slice(0, 5)} ${wd}`.trim();
}

/** 글 폭 어림(한글 한 자 = 1, 빈칸 0.3, 가운뎃점 0.4, 그 밖 0.62) */
function textWidth(s: string): number {
  let w = 0;
  for (const ch of s) w += /[ᄀ-ᇿ㄰-㆏가-힯一-鿿]/.test(ch) ? 1 : ch === ' ' ? 0.3 : ch === '·' ? 0.4 : 0.62;
  return w;
}

/** 기록 줄의 대표 이름: 둘이 칸(room, 한글 글자 수)에 들면 '한빛전자·세종바이오', 아니면 하나. 나머지는 '외 N'(rest).
 *  칸을 넘는 긴 이름 하나는 화면이 말줄임으로 자른다(낱말 중간 줄바꿈 없음). */
export function runLabel(names: readonly string[] | undefined, room = 11): { text: string; rest: number } | null {
  const ns = (names ?? []).filter(Boolean);
  if (!ns.length) return null;
  if (ns.length > 1) {
    const two = `${ns[0]}·${ns[1]}`;
    const rest = ns.length - 2;
    if (textWidth(two) + (rest > 0 ? textWidth(` 외 ${rest}`) : 0) <= room) return { text: two, rest };
  }
  return { text: ns[0]!, rest: ns.length - 1 };
}

/** 항목도 질문도 없는 정한 시각·놓친 브리핑(직접 만든 것은 결과를 봐야 하므로 남긴다) */
export function isEmptyRun(r: RunRef): boolean {
  return r.items === 0 && !(r.questions ?? 0) && (r.trigger === 'schedule' || r.trigger === 'catchup');
}

/** 기록에 보이는 브리핑: 빈 브리핑은 지금 보는 것만 */
export function shownRuns(runs: readonly RunRef[], current: number | null): RunRef[] {
  return runs.filter((r) => !isEmptyRun(r) || r.id === current);
}

/** 최신 브리핑: 빈 브리핑을 뺀 마지막(모두 비었으면 마지막) */
export function latestRun(runs: readonly RunRef[]): number | null {
  for (let i = runs.length - 1; i >= 0; i--) if (!isEmptyRun(runs[i]!)) return runs[i]!.id;
  return runs.at(-1)?.id ?? null;
}

export interface RunDay { key: string; label: string; title: string; year: string | null; runs: RunRef[] }

/** 날짜별 묶음, 최신 날짜·최신 시각이 위. label 은 '오늘'·'어제'·'12/03 수'. 올해가 아니면 year('2025')를 따로(목록은 해가 바뀌는 자리에 한 줄) */
export function groupRuns(runs: readonly RunRef[], now = Date.now()): RunDay[] {
  const out: RunDay[] = [];
  for (const r of [...runs].reverse()) {
    const key = dayKey(r.created_at);
    const last = out[out.length - 1];
    if (last && last.key === key) { last.runs.push(r); continue; }
    const full = dayLabel(r.created_at, now); // 다른 해는 '2025/12/31 수'
    const m = /^(\d{4})\/(.*)$/.exec(full);
    out.push({ key, label: m ? m[2]! : full, title: dayTitle(r.created_at), year: m ? m[1]! : null, runs: [r] });
  }
  return out;
}

/** '[' / ']' 로 옮길 브리핑 id(빈 브리핑은 건너뛴다, 끝이면 null) */
export function runStep(runs: readonly RunRef[], id: number, dir: -1 | 1): number | null {
  const i = runs.findIndex((r) => r.id === id);
  if (i < 0) return null;
  for (let j = i + dir; j >= 0 && j < runs.length; j += dir) if (!isEmptyRun(runs[j]!)) return runs[j]!.id;
  return null;
}

/** 브리핑 주소: 최신은 번호 없이(새 브리핑을 따라간다), 지난 것은 '#/briefing/<번호>', 항목을 짚으면 '#/briefing/<번호>/<항목>' */
export function runHref(runs: readonly RunRef[], id: number, item?: number): string {
  if (item != null) return `#/briefing/${id}/${item}`;
  return id === latestRun(runs) ? '#/briefing' : `#/briefing/${id}`;
}

/** 주소의 번호(sub)로 지금 보는 브리핑. 없거나 모르는 번호면 최신 */
export function currentRun(runs: readonly RunRef[], sub: string | null): number | null {
  const want = sub && /^\d+$/.test(sub) ? Number(sub) : null;
  return runs.find((r) => r.id === want)?.id ?? latestRun(runs);
}
