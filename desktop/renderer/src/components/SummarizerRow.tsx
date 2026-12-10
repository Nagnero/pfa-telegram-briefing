// 요약 담당(앱 | Claude 예약 작업) 고르기. 설정 > 브리핑과 첫 설정의 AI 연결이 같은 줄·같은 저장을 쓴다.
// 고르는 즉시 저장한다. 코어가 작업 스케줄러 등록까지 맞추고, 실패하면 저장된 값으로 돌아가며 그 줄에 오류.
import { useCallback, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { Summarizer } from '../api/types';
import { serialSaver, type SerialSaver } from '../lib/serialSave';

const SUMMARIZERS: { v: Summarizer; label: string }[] = [{ v: 'app', label: '앱' }, { v: 'mcp', label: 'Claude 예약 작업' }];
type Data = { value: Summarizer; options: Summarizer[] };

export function useSummarizer() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.summarizer, queryFn: api.summarizer });
  const [local, setLocal] = useState<Summarizer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const waiters = useRef<(() => void)[]>([]);
  const saver = useRef<SerialSaver<Summarizer> | null>(null);
  const apply = (value: Summarizer) => qc.setQueryData<Data>(qk.summarizer, (old) => ({ options: ['app', 'mcp'], ...old, value }));
  const release = () => { const w = waiters.current; waiters.current = []; w.forEach((f) => f()); };
  saver.current ??= serialSaver((v: Summarizer) => api.saveSummarizer(v), {
    done: (_r, _v, ok) => {
      apply(ok); setLocal(null); release();
      void qc.invalidateQueries({ queryKey: qk.collector });
    },
    fail: (e, _v, ok) => {
      if (ok) apply(ok);
      setLocal(null); setError(errorMessage(e)); release();
      void qc.invalidateQueries({ queryKey: qk.summarizer });
    },
  });
  const value: Summarizer = local ?? q.data?.value ?? 'app';
  const commit = (v: Summarizer) => {
    if (v === value) return;
    setLocal(v);
    setError(null);
    saver.current!.save(v);
  };
  /** 보내는 중인 저장이 끝나기를 기다린 뒤 저장된 값을 돌려준다 */
  const settle = useCallback(async (): Promise<Summarizer> => {
    if (saver.current!.busy()) await new Promise<void>((r) => { waiters.current.push(r); });
    return qc.getQueryData<Data>(qk.summarizer)?.value ?? 'app';
  }, [qc]);
  return { value, ready: !!q.data, error, commit, settle };
}

export type SummarizerPick = ReturnType<typeof useSummarizer>;

export function SummarizerRow({ pick }: { pick: SummarizerPick }) {
  return (
    <div className="srow">
      <div className="l"><b id="summarizer-l">요약 담당</b>{pick.error ? <span className="err-t" role="alert" id="summarizer-err">{pick.error}</span> : null}</div>
      <div className="c">
        <div className="seg" id="summarizer" role="radiogroup" aria-labelledby="summarizer-l">
          {SUMMARIZERS.map((s) => (
            <button key={s.v} type="button" role="radio" aria-checked={pick.value === s.v} data-v={s.v} disabled={!pick.ready}
              onClick={() => pick.commit(s.v)}>{s.label}</button>
          ))}
        </div>
      </div>
    </div>
  );
}
