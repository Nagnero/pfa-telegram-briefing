// 브리핑 항목 하나: 번호 · 제목 · 요약 · 출처(성격 + 채널 칩) · 관련 · 이전 소식 · 평가(유용·무관) | 더 알려줘.
// 평가와 더 알려줘는 따로 남는다: 유용을 누른 뒤 더 알려줘를 눌러도 유용은 그대로(코어 feedback.kind rate|more).
// 출처는 요약 바로 아래. 맨 앞의 상태값은 소식의 성격(natureLabel): 공시 / 조회공시 / 발표 · 주체 / 보도 · 매체 / 리서치 · 증권사 / 미확인(이것만 눈에 띄게),
// 서로 다른 원출처가 2곳 이상이면 '원출처 N곳'을 붙인다. 칩은 대화 답과 같은 칩(SourcePop.CiteChip), 누르면 출처 줄 바로 아래에 원문.
// 예전 맥락은 따로 떨어진 '이전 소식' 묶음(PastList: 날짜 · 한 줄 · 채널, 시간순). 없으면 그리지 않는다.
import { useState, type KeyboardEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { BriefItem, Nature, Rating } from '../api/types';
import { PastList } from './PastList';
import { CiteChip, SourcePop } from './SourcePop';

const NATURE: Record<Nature, string> = {
  disclosure: '공시', inquiry: '조회공시', announcement: '발표', press: '보도', research: '리서치', unverified: '미확인',
};

/** 출처 줄의 상태값: 소식의 성격('공시', '발표 · 금융위원회', '보도 · 한국경제', '리서치 · 가람증권', '미확인')에
 *  서로 다른 원출처가 2곳 이상이면 '원출처 N곳'을 붙인다. 성격을 모르고 원출처가 1곳이면 아무것도 보이지 않는다(null).
 *  미확인만 눈에 띄게(nat-warn), 나머지는 조용히. */
export function natureLabel(it: Pick<BriefItem, 'nature' | 'source_name' | 'confidence' | 'origins'>): { cls: string; text: string } | null {
  const nat = it.nature !== undefined ? it.nature : it.confidence === 'disclosure' ? 'disclosure' : null; // 옛 응답(성격 없음)
  const n = it.origins ?? (it.confidence === 'multi' ? 2 : 1);
  const parts: string[] = [];
  if (nat) {
    const named = it.source_name && (nat === 'announcement' || nat === 'press' || nat === 'research');
    parts.push(named ? `${NATURE[nat]} · ${it.source_name}` : NATURE[nat]);
  }
  if (n >= 2 && nat !== 'disclosure' && nat !== 'inquiry') parts.push(`원출처 ${n}곳`);
  if (!parts.length) return null;
  return { cls: nat === 'unverified' ? 'nat nat-warn' : 'nat', text: parts.join(' · ') };
}

export function mismatchText(m: { value: string; source: string | null }): string {
  return m.source ? `요약 ${m.value} · 원문 ${m.source}` : `요약 ${m.value} · 원문에 없음`;
}

/** 응답의 평가(유용·무관만. 옛 코어의 'more' 는 평가가 아니다) */
function ratingOf(it: BriefItem): Rating | null {
  const v = it.feedback?.value;
  return v === 'useful' || v === 'irrelevant' ? v : null;
}

export function Item({ it, runId, day, relevance, onMore, picked = false }: {
  it: BriefItem; runId: number; day: string; relevance: string; onMore: (it: BriefItem) => void; picked?: boolean;
}) {
  const qc = useQueryClient();
  // 평가(유용·무관 중 하나, 다시 누르면 풀림)와 더 알려줘(물었음)는 따로 남는다
  const [rate, setRate] = useState<Rating | null>(() => ratingOf(it));
  const [asked, setAsked] = useState<boolean>(() => it.more ?? it.feedback?.value === 'more');
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null); // 펼친 출처 글 id

  const saved = () => void qc.invalidateQueries({ queryKey: qk.briefing(runId) });
  const rateBy = async (v: Rating) => {
    const prev = rate;
    const next = prev === v ? null : v;
    setRate(next);
    setErr(null);
    try {
      await api.feedback(it.id, next ?? 'none');
      saved();
    } catch (e) {
      setRate(prev);
      setErr(errorMessage(e));
    }
  };
  const askMore = async () => {
    if (asked) { onMore(it); return; } // 이미 물었으면 그 답으로 옮길 뿐(평가는 건드리지 않는다)
    setAsked(true);
    setErr(null);
    const req = api.feedback(it.id, 'more');
    onMore(it);
    try {
      await req;
      saved();
    } catch (e) {
      setAsked(false);
      setErr(errorMessage(e));
    }
  };
  const press = (v: Rating | 'more') => void (v === 'more' ? askMore() : rateBy(v));
  const onKey = (e: KeyboardEvent) => {
    if (e.target !== e.currentTarget || e.ctrlKey || e.altKey || e.metaKey) return;
    // 한글 입력 상태에서도 되도록 자판 위치(e.code)로 본다(J/K 와 같다)
    const k = e.code === 'KeyU' ? 'u' : e.code === 'KeyX' ? 'x' : e.code === 'KeyM' ? 'm' : e.key.toLowerCase();
    if (k === 'u') { e.preventDefault(); press('useful'); }
    if (k === 'x') { e.preventDefault(); press('irrelevant'); }
    if (k === 'm') { e.preventDefault(); press('more'); }
  };

  const srcOpen = it.sources.find((s) => open === s.id);
  const nat = natureLabel(it);
  return (
    <article className="it" tabIndex={0} data-item={it.id} data-kind={it.kind} data-picked={picked ? '' : undefined} onKeyDown={onKey}>
      <div className="it-n num">{it.rank}</div>
      <div className="min-w-0">
        <h3>{it.title}</h3>
        {it.summary && <p className="it-sum">{it.summary}</p>}
        <dl className="it-meta">
          <dt>출처</dt>
          <dd className="it-src">
            {nat && <span className={nat.cls} data-nature={it.nature ?? ''}>{nat.text}</span>}
            {it.sources.map((s) => (
              <CiteChip key={s.id} s={s} day={day} open={open === s.id} onToggle={() => setOpen((o) => (o === s.id ? null : s.id))} />
            ))}
            {it.mismatch.map((m) => <span className="flag" key={m.value}>{mismatchText(m)}</span>)}
          </dd>
          {srcOpen && <dd className="it-pop"><SourcePop src={srcOpen} onClose={() => setOpen(null)} /></dd>}
          {relevance && <><dt>관련</dt><dd>{relevance}</dd></>}
        </dl>
        <PastList refs={it.past_refs} past={it.past} />
        <div className="fb">
          <div className="fb-rate" role="group" aria-label={`${it.rank}번 평가`}>
            <button type="button" aria-pressed={rate === 'useful'} onClick={() => press('useful')} title="유용 (U)">
              {rate === 'useful' && <i className="ico ico-check" aria-hidden="true" />}유용
            </button>
            <button type="button" aria-pressed={rate === 'irrelevant'} onClick={() => press('irrelevant')} title="무관 (X)">
              {rate === 'irrelevant' && <i className="ico ico-check" aria-hidden="true" />}무관
            </button>
          </div>
          <button type="button" className="fb-more" aria-pressed={asked} onClick={() => press('more')} title="더 알려줘 (M)">
            {asked && <i className="ico ico-check" aria-hidden="true" />}더 알려줘
          </button>
        </div>
        {err && <p className="hint err" role="alert">{err}</p>}
      </div>
    </article>
  );
}
