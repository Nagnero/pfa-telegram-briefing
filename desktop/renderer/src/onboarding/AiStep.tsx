// 요약 담당 고르기 + 요약에 쓸 AI 연결. 하나만 로그인돼도 계속할 수 있다(연결 시험이 한도·오프라인으로 실패해도: 코어는 요약 없는 브리핑과 '다시 요약'을 만든다).
// 요약 담당이 Claude 예약 작업이면 로그인이 없어도 계속할 수 있고, 첫 브리핑은 요약 대기로 만들어진다.
// 로그인이 끝나면 연결 시험은 저절로 돈다. 시험 실패는 그 줄의 상태값으로 남는다. 계정은 이 PC 에 로그인된 것을 그대로 쓴다.
import { useState } from 'react';
import { ProviderList } from '../components/ProviderList';
import { ConnectRows } from '../components/ConnectRows';
import { SummarizerRow, useSummarizer } from '../components/SummarizerRow';
import { useLlm } from '../components/useLlm';

export function AiStep({ onDone }: { onDone: () => void }) {
  const llm = useLlm();
  const [busy, setBusy] = useState(false);
  const sum = useSummarizer();
  const hasAi = llm.usable.length > 0 || llm.providers.some((p) => p.logged_in && llm.settings?.enabled[p.id] !== false);
  // 요약 담당이 Claude 예약 작업이면 AI 로그인 없이도 계속할 수 있다
  const ok = hasAi || sum.value === 'mcp';
  const go = async () => {
    setBusy(true);
    const [saved, who] = await Promise.all([llm.flush(), sum.settle()]); // 요약 담당 저장(작업 스케줄러 등록까지)이 끝난 뒤에 넘어간다
    setBusy(false);
    if (saved && (hasAi || who === 'mcp')) onDone();
  };
  return (
    <>
      <h1 tabIndex={-1}>AI 연결</h1>

      <div className="mt-7 max-w-160">
        <SummarizerRow pick={sum} />
        {sum.value === 'mcp' && <ConnectRows />}
        <ProviderList llm={llm} />
      </div>

      <div className="ob-foot">
        <span className="sp" />
        <button type="button" className="btn btn-pri btn-lg" id="ai-next" disabled={!ok || busy} onClick={go}>{busy ? '저장 중' : '계속'}</button>
      </div>
    </>
  );
}
