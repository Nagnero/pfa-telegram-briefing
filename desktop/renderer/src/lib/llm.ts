// AI 연결(Claude·Codex) 상태 판정. 로컬 모델(Ollama)은 화면에서 숨긴다(백엔드에는 그대로 있다).
import type { LlmJob, LlmJobs, LlmSettings, Provider } from '../api/types';

export const HIDDEN_PROVIDERS: readonly string[] = ['ollama'];
export const CUSTOM_MODEL = '__custom__';

export const isSignedIn = (p: Provider | undefined): boolean => !!p && p.installed && !!p.logged_in;
export const isReady = (p: Provider | undefined): boolean => isSignedIn(p) && !!p?.test?.ok;

/** 화면에 보일 AI를 설정의 순서대로 */
export function visibleProviders(providers: readonly Provider[], settings: LlmSettings | undefined): Provider[] {
  const shown = providers.filter((p) => !HIDDEN_PROVIDERS.includes(p.id));
  const order = settings?.order ?? [];
  const rank = (id: string) => { const i = order.indexOf(id); return i < 0 ? order.length : i; };
  return [...shown].sort((a, b) => rank(a.id) - rank(b.id));
}

export function modelOf(p: Provider, settings: LlmSettings | undefined): string {
  return settings?.models[p.id] || p.model || p.models[0]?.id || '';
}

/** 브리핑에 쓸 AI: 켜져 있고 연결 시험을 통과한 것, 순서대로 */
export function usableBackends(providers: readonly Provider[], settings: LlmSettings | undefined): string[] {
  if (!settings) return [];
  return visibleProviders(providers, settings).filter((p) => settings.enabled[p.id] && isReady(p)).map((p) => p.id);
}

export function moveFirst(settings: LlmSettings, id: string): LlmSettings {
  return { ...settings, order: [id, ...settings.order.filter((x) => x !== id)] };
}

export type ProviderPhase = 'missing' | 'signin' | 'untested' | 'ready' | 'failed';

export function phaseOf(p: Provider): ProviderPhase {
  if (!p.installed) return 'missing';
  if (!isSignedIn(p)) return 'signin';
  if (p.test?.ok) return 'ready';
  if (p.test && p.test.ok === false) return 'failed';
  return 'untested';
}

export const isRunning = (j: LlmJob | null | undefined): boolean => j?.state === 'running';

export function anyRunning(jobs: LlmJobs | undefined): boolean {
  return Object.values(jobs ?? {}).some((j) => isRunning(j.login) || isRunning(j.install));
}

/** 직전 조회에서 돌던 작업 가운데 상태를 다시 확인할 AI: 성공으로 끝난 것과 실패로 끝난 설치(실패해도 실행 파일이 남았을 수 있다).
 *  succeededOnly: 성공으로 끝난 것만(곧바로 연결 시험을 돌릴 AI. 실패한 설치 뒤에는 시험을 돌리지 않는다: 사용자가 바라지 않은 AI 호출이 된다) */
export function finishedJobs(prev: LlmJobs | undefined, next: LlmJobs, succeededOnly = false): string[] {
  const out: string[] = [];
  for (const [id, j] of Object.entries(next)) {
    for (const kind of ['login', 'install'] as const) {
      const state = j[kind]?.state;
      if (isRunning(prev?.[id]?.[kind]) && (state === 'done' || (!succeededOnly && kind === 'install' && state === 'failed'))) out.push(id);
    }
  }
  return [...new Set(out)];
}

/** 화면에 남길 작업 오류: 실패·시간 초과만(취소와 성공은 남기지 않는다) */
export function jobError(j: LlmJob | null | undefined): string | null {
  if (!j || !['failed', 'timeout'].includes(j.state)) return null;
  return j.error || '끝나지 않았습니다.';
}
