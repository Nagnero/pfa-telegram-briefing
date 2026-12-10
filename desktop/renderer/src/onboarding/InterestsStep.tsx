// 관심(첫 실행의 마지막 화면): 관심 종목·섹터·매크로. 설정 > 관심과 같은 칸. 주 단추는 '시작' 하나(빈 칸이면 저장하지 않고 넘어간다).
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import type { Interests } from '../api/types';
import { ErrorNote } from '../components/basics';
import { EMPTY_INTERESTS, InterestsFields } from '../components/InterestsFields';

const LISTS = ['stocks', 'sectors', 'macro'] as const;
const same = (a: readonly string[], b: readonly string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

export function InterestsStep({ onFinish }: { onFinish: () => void }) {
  const qc = useQueryClient();
  const saved = useQuery({ queryKey: qk.interests, queryFn: api.interests });
  const [value, setValue] = useState<Interests | null>(null);
  // 서버 값(다른 프로세스, 예: MCP 서버가 바꿀 수 있다)이 바뀌면 칸마다 사용자가 고치지 않은 칸만 따라간다. 고치던 칸은 덮지 않는다.
  const base = useRef<Interests | null>(null);
  useEffect(() => {
    const s = saved.data;
    if (!s) return;
    const b = base.current;
    base.current = s;
    setValue((cur) => {
      if (!cur || !b) return s;
      const next = { ...cur, briefing_items: s.briefing_items };
      for (const k of LISTS) if (same(cur[k], b[k])) next[k] = s[k];
      return next;
    });
  }, [saved.data]);
  const cur = value ?? EMPTY_INTERESTS;
  const filled = cur.stocks.length + cur.sectors.length + cur.macro.length > 0;

  const save = useMutation({
    // 여기서 받지 않는 값(항목 수)은 저장돼 있던 그대로 둔다.
    mutationFn: () => api.saveInterests({ ...(saved.data ?? EMPTY_INTERESTS), ...cur }),
    onSuccess: async () => {
      await Promise.all([qc.invalidateQueries({ queryKey: qk.interests }), qc.invalidateQueries({ queryKey: qk.state })]);
      onFinish();
    },
  });

  return (
    <>
      <h1 tabIndex={-1}>관심</h1>

      <div className="mt-7 flex max-w-140 flex-col gap-5" id="interests-form">
        {saved.error ? <ErrorNote error={saved.error} onRetry={() => saved.refetch()} /> : null}
        <InterestsFields value={cur} onChange={setValue} keys={['stocks', 'sectors', 'macro']} />
        {save.error ? <ErrorNote error={save.error} /> : null}
      </div>

      <div className="ob-foot">
        <span className="sp" />
        <button type="button" className="btn btn-pri btn-lg" id="int-save" disabled={save.isPending}
          onClick={() => { if (filled) save.mutate(); else onFinish(); /* 빈 채로는 파일을 만들지 않는다 */ }}
        >
          {save.isPending ? '저장 중' : '시작'}
        </button>
      </div>
    </>
  );
}
