// 시각 표시(한국 시간). 저장은 UTC ISO 문자열이다.
const TZ = 'Asia/Seoul';
const DAYS = ['일', '월', '화', '수', '목', '금', '토'];

function parts(iso: string): { y: number; mo: number; d: number; h: number; mi: number; wd: number } | null {
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return null;
  const f = new Intl.DateTimeFormat('en-US', { timeZone: TZ, year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', hourCycle: 'h23', weekday: 'short' });
  const o = new Map<string, string>();
  for (const p of f.formatToParts(t)) o.set(p.type, p.value);
  const n = (k: string) => Number(o.get(k) ?? 0);
  const wd = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(o.get('weekday') ?? '');
  return { y: n('year'), mo: n('month'), d: n('day'), h: n('hour'), mi: n('minute'), wd };
}
const pad = (n: number) => String(n).padStart(2, '0');

/** '12월 3일 수요일' */
export function dayTitle(iso: string): string {
  const p = parts(iso);
  return p ? `${p.mo}월 ${p.d}일 ${DAYS[p.wd]}요일` : '';
}
/** 한국 날짜 '2026-12-03' (같은 날 묶기) */
export function dayKey(iso: string): string {
  const p = parts(iso);
  return p ? `${p.y}-${pad(p.mo)}-${pad(p.d)}` : '';
}
/** 기록 목록의 날짜 머리: '오늘' / '어제' / '12/03 수' / 다른 해는 '2025/12/31 수' */
export function dayLabel(iso: string, now = Date.now()): string {
  const p = parts(iso);
  if (!p) return '';
  const k = dayKey(iso);
  if (k === dayKey(new Date(now).toISOString())) return '오늘';
  if (k === dayKey(new Date(now - 86_400_000).toISOString())) return '어제';
  const y = parts(new Date(now).toISOString())?.y;
  return `${y === p.y ? '' : `${p.y}/`}${pad(p.mo)}/${pad(p.d)} ${DAYS[p.wd]}`;
}
/** '07:00' */
export function clock(iso: string): string {
  const p = parts(iso);
  return p ? `${pad(p.h)}:${pad(p.mi)}` : '';
}
/** '12/03 07:00' */
export function stamp(iso: string): string {
  const p = parts(iso);
  return p ? `${pad(p.mo)}/${pad(p.d)} ${pad(p.h)}:${pad(p.mi)}` : '';
}
/** 브리핑 범위: 같은 날이면 '07:00 – 18:02', 아니면 '12/03 07:00 – 12/04 07:00' */
export function span(a: string, b: string): string {
  const s = stamp(a);
  const e = stamp(b);
  if (!s || !e) return '';
  return s.slice(0, 5) === e.slice(0, 5) ? `${s.slice(6)} – ${e.slice(6)}` : `${s} – ${e}`;
}
/** '6분 전', '3시간 전', '12/02' */
export function ago(iso: string, now = Date.now()): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '';
  const m = Math.max(0, Math.round((now - t) / 60000));
  if (m < 1) return '방금';
  if (m < 60) return `${m}분 전`;
  if (m < 60 * 24) return `${Math.round(m / 60)}시간 전`;
  const p = parts(iso)!;
  return `${pad(p.mo)}/${pad(p.d)}`;
}
/** 다음 브리핑: '오늘 07:00' / '내일 07:00' / '12/05 07:00' */
export function hm(iso: string, now = Date.now()): string {
  const a = parts(iso);
  const b = parts(new Date(now).toISOString());
  if (!a || !b) return '';
  const same = (x: typeof a, y: typeof a) => x.y === y.y && x.mo === y.mo && x.d === y.d;
  const tom = parts(new Date(now + 86_400_000).toISOString())!;
  const day = same(a, b) ? '오늘' : same(a, tom) ? '내일' : `${pad(a.mo)}/${pad(a.d)}`;
  return `${day} ${pad(a.h)}:${pad(a.mi)}`;
}
