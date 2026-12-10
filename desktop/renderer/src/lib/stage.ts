// 지금 어느 화면을 보여 줄지. 서버 상태(/api/state)가 기준이고,
// 서버가 기억하지 않는 두 가지(AI 연결을 마쳤는지, 관심 종목 단계를 지났는지)만 이 PC의 저장소에 둔다.
import type { AppState } from '../api/types';

export const STAGES = ['key', 'qr', 'channels', 'ai', 'interests', 'app'] as const;
export type Stage = (typeof STAGES)[number];
/** 저장해 두는 진행 표시: none(아직) → ai(AI 연결까지 끝) → done(첫 실행 끝) */
export type Progress = 'none' | 'ai' | 'done';

export const stageIndex = (s: Stage): number => STAGES.indexOf(s);
export const isStage = (v: unknown): v is Stage => typeof v === 'string' && (STAGES as readonly string[]).includes(v);

/** 첫 실행을 마친 뒤(코어의 onboarded 또는 이 PC의 진행 표시)에는 텔레그램 로그인이 풀리거나 연결이 끊겨도 앱 틀을 연다.
 *  지난 브리핑·대화는 그대로 보이고, 앱 틀이 '텔레그램 로그인 필요'·'연결 안 됨' 띠와 다시 로그인·다시 연결 단추를 보인다. */
export function resolveStage(s: AppState, progress: Progress): Stage {
  if (!s.has_keys) return 'key';
  const settled = (!!s.onboarded || progress === 'done') && s.channels_selected > 0;
  if (!s.logged_in && !settled) return 'qr';
  if (!s.channels_selected) return 'channels';
  if (settled) return 'app';
  if (progress === 'none') return 'ai';
  if (progress === 'ai' && !s.interests_saved) return 'interests';
  return 'app';
}

/** 사용자가 고른 화면(되돌아가기)을 허용할지: 이미 지나온 단계까지만 */
export function allowedView(want: Stage | null, reached: Stage): Stage {
  if (!want || want === 'app') return reached;
  return stageIndex(want) <= stageIndex(reached) ? want : reached;
}

/** 왼쪽 단계 목록(4개)에서 각 화면이 속한 칸 */
export const STEP_OF: Record<Exclude<Stage, 'app'>, 0 | 1 | 2 | 3> = { key: 0, qr: 0, channels: 1, ai: 2, interests: 3 };

const KEY = 'pfa.onboarding';

export function loadProgress(): Progress {
  try {
    const v = localStorage.getItem(KEY);
    return v === 'ai' || v === 'done' ? v : 'none';
  } catch {
    return 'none';
  }
}

export function saveProgress(p: Progress): void {
  try {
    if (p === 'none') localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, p);
  } catch { /* 저장 불가: 다음 실행 때 AI 연결 화면부터 다시 보인다 */ }
}
