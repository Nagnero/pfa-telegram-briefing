// 이전 소식: 이 항목과 이어지는 예전 글·지난 브리핑 항목. 출처 줄과 떨어진 묶음으로, 날짜가 앞에 오는 시간순(오래된 것부터) 목록.
// 줄: 날짜 · 한 줄 · 채널(지난 브리핑 항목이면 '지난 브리핑'). 참고가 하나뿐이면 한 줄은 AI 가 쓴 과거 문장(앞의 날짜는 날짜 칸으로),
// 여럿이면 AI 문장을 묶음 머리 아래에 두고 줄마다 원문 첫 줄. 줄을 누르면 그 자리에서 펼쳐 원문 전체 + 원문 열기(글) / 브리핑 열기(지난 브리핑).
// 과거가 없으면 아무것도 그리지 않는다.
import { useState } from 'react';
import type { PastRef } from '../api/types';
import { ExtLink } from '../components/basics';
import { stamp } from '../lib/time';

const LEAD_DATE = /^\s*\d{1,2}\/\d{1,2}\.?\s*/;
const firstLine = (s: string) => (s.split('\n').map((x) => x.trim()).find(Boolean) ?? '');
const key = (p: PastRef) => `${p.kind}${p.id}`;

export function PastList({ refs, past }: { refs: readonly PastRef[]; past: string }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!refs.length) return null;
  const rows = [...refs].sort((a, b) => a.date.localeCompare(b.date));
  const one = rows.length === 1 && past.trim() ? past.replace(LEAD_DATE, '').trim() : null;
  return (
    <section className="it-past" aria-label="이전 소식">
      <h4>이전 소식</h4>
      {!one && past.trim() && <p className="it-past-sum">{past}</p>}
      <ol>
        {rows.map((p) => {
          const k = key(p);
          const on = open === k;
          const ch = p.kind === 'item' ? '지난 브리핑' : p.channel;
          return (
            <li key={k} data-past={k}>
              <button type="button" className="past-row" aria-expanded={on} onClick={() => setOpen(on ? null : k)}>
                <span className="pd num">{stamp(p.date).slice(0, 5)}</span>
                <span className="pt">{one ?? firstLine(p.excerpt)}</span>
                <span className="pc">{ch}</span>
              </button>
              {on && (
                <div className="past-open" role="region" aria-label={`${stamp(p.date).slice(0, 5)} ${ch}`}>
                  <q>{p.excerpt}</q>
                  <div className="acts">
                    <span className="t3 num">{ch} · {stamp(p.date)}</span>
                    {p.link && <ExtLink href={p.link} className="link">원문 열기</ExtLink>}
                    {/* 그 브리핑의 그 항목으로(문서 맨 위가 아니라) */}
                    {p.kind === 'item' && p.run_id != null && <a href={`#/briefing/${p.run_id}/${p.id}`} className="link">브리핑 열기</a>}
                  </div>
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
