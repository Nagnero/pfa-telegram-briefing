import type { Me } from '../api/types';

export function fmt(n: number | null | undefined): string {
  if (n == null || Number.isNaN(Number(n))) return '–';
  return Number(n).toLocaleString('ko-KR');
}

/** 구독자 수: 41000 → 4.1만, 120000 → 12만, 9400 → 9,400 */
export function fmtCount(n: number | null | undefined): string {
  if (n == null || Number.isNaN(Number(n))) return '–';
  if (n < 10000) return n.toLocaleString('ko-KR');
  const man = n / 10000;
  return `${man >= 10 ? Math.round(man).toLocaleString('ko-KR') : String(Math.round(man * 10) / 10)}만`;
}

export function fmtDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString('ko-KR', { year: 'numeric', month: 'long', day: 'numeric' });
}

export function meName(me: Me | null | undefined): string {
  if (!me) return '내 계정';
  return me.name || (me.username ? `@${me.username}` : '내 계정');
}

/** 쉼표로 이어 쓴 입력을 항목으로 나눠 기존 목록에 더한다(중복 제외). */
export function addTokens(list: readonly string[], input: string): string[] {
  const out = [...list];
  for (const v of input.split(/[,\n]/).map((x) => x.trim()).filter(Boolean)) {
    if (!out.includes(v)) out.push(v);
  }
  return out;
}
