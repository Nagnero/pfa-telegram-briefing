// 수집·브리핑 작업의 진행 글자. 사이드바·브리핑·채널 화면이 같은 글자를 쓴다.
import type { Briefings, PipelineJob } from '../api/types';
import { clock } from './time';

/** '새 글 읽는 중' + '3 / 12곳' / '요약 중' + '1 / 2'. 채널 수를 알기 전에는 숫자 없이(잠깐 뜨는 '준비 중' 없음) */
export function jobText(job: PipelineJob): { title: string; count: string | null } {
  if (job.phase === 'summarize') return { title: '요약 중', count: job.step_total ? `${job.step_done ?? 0} / ${job.step_total}` : null };
  const title = job.trigger === 'channels' ? '넣은 채널 읽는 중' : job.trigger === 'first' ? '채널 글 읽는 중' : '새 글 읽는 중';
  return { title, count: job.total ? `${job.done} / ${job.total}곳` : null };
}

/** 진행 막대 값: 읽기는 채널 수, 요약은 호출 수. 전체를 모르면 max 0(움직이기만 하는 막대). */
export function jobProgress(job: PipelineJob, fallbackTotal = 0): { value: number; max: number } {
  if (job.phase === 'summarize') return { value: job.step_done ?? 0, max: job.step_total ?? 0 };
  return { value: job.done, max: job.total || fallbackTotal };
}

/** 작업이 없을 때 화면 위에 보이는 상태값. 없으면 null.
 *  - 브리핑: 새 글 0건이라 만들지 않았으면 '새 글 없음 · 14:02'
 *  - 둘 다: 지난 브리핑 뒤로 저장된 글이 있으면 '새 글 23건'
 *  - 채널: 넣은 채널(처음 넣었든 뺐다 다시 넣었든)을 읽었으면 '채널 2곳 읽음 · 글 152건 · 다음 브리핑부터'(7일치 중 지난 브리핑보다 앞선 글은 브리핑에 넣지 않는다),
 *    새 글 읽기에서 0건이면 '새 글 없음 · 14:02' */
export function idleText(b: Briefings | undefined, view: 'briefing' | 'channels' = 'briefing'): string | null {
  if (!b || b.job) return null;
  const last = b.last?.ok ? b.last : null;
  const n = (x: number) => x.toLocaleString('ko-KR');
  if (view === 'briefing' && last?.kind === 'brief' && last.skipped === 'no_new') return `새 글 없음 · ${clock(last.finished_at)}`;
  const pending = b.pending?.messages ?? 0;
  if (pending > 0) return `새 글 ${n(pending)}건`;
  if (view === 'channels' && last?.kind === 'collect') {
    if (last.trigger === 'channels') return `채널 ${n(last.channels ?? 0)}곳 읽음 · 글 ${n(last.new_messages ?? 0)}건 · 다음 브리핑부터`;
    if (last.trigger === 'manual' && !last.new_messages) return `새 글 없음 · ${clock(last.finished_at)}`;
  }
  return null;
}
