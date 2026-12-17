// 설정 > 브리핑의 '수집기' 줄 값(앱이 꺼져 있을 때 브리핑 시각에 도는 작업 스케줄러 작업, 요약 담당과 관계없이 보인다). 상태값만: `등록됨 · 마지막 07:00 만듦` / `등록됨 · 마지막 07:00 실패` / `등록 안 됨`.
import type { CollectorState } from '../api/types';
import { clock, dayKey } from './time';

const RESULT: Record<string, string> = { made: '만듦', failed: '실패', nothing: '할 일 없음', app_running: '앱 실행 중' };

export function collectorText(c: CollectorState | undefined, now = Date.now()): string {
  if (!c) return '';
  if (c.registered === null) return '확인 못 함';
  if (!c.registered) return '등록 안 됨';
  const at = c.last?.at;
  if (!c.last || !at) return '등록됨 · 아직 안 돎';
  const res = (c.last.result && RESULT[c.last.result]) || '';
  const day = dayKey(at) === dayKey(new Date(now).toISOString()) ? '' : `${at ? dayKey(at).slice(5).replace('-', '/') : ''} `;
  return `등록됨 · 마지막 ${day}${clock(at)}${res ? ` ${res}` : ''}`;
}
