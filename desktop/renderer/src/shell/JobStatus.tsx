// 화면 위 막대의 작업 상태: 도는 중이면 진행('새 글 읽는 중 3 / 12곳', '요약 중'), 쉬면 상태값('새 글 없음 · 14:02', '새 글 23건').
// 브리핑·채널 화면이 같은 부품을 쓰고, 사이드바도 같은 글자(lib/jobs)를 쓴다.
import { idleText, jobText } from '../lib/jobs';
import type { Pipeline } from './usePipeline';

export function JobStatus({ pipeline, id, view }: { pipeline: Pipeline; id: string; view: 'briefing' | 'channels' }) {
  const job = pipeline.job;
  if (job) {
    const t = jobText(job);
    return (
      <span className="wait num" id={id} data-state="running" role="status">
        <span className="spin" />{t.title}{t.count && <span className="t3">{t.count}</span>}
      </span>
    );
  }
  const idle = idleText(pipeline.briefings, view);
  return idle ? <span className="bar-stat num" id={id} data-state="idle" role="status">{idle}</span> : null;
}
