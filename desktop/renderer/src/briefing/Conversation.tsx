// 브리핑 아래에서 이어지는 대화. 브리핑마다 따로 저장되고(새 브리핑의 대화는 비어 있다), 그 브리핑을 다시 열면 이어진다.
// 보내지 않은 질문 칸 글은 브리핑마다 기억한다(새 브리핑으로 옮겨져도, 창을 닫았다 열어도 남는다. 보내면 지운다). localStorage 'pfa.draft.<브리핑 번호>'.
// 근거 글이 모두 출처를 밝히지 않은 소문인 줄에는 '미확인'(코어의 unverified, 브리핑 근거 줄과 같은 규칙).
// 답은 코어가 AI 를 한 번 불러 통째로 돌려준다(파이프는 요청·응답 한 쌍이라 글자 단위로 흘려 보내지 않는다).
// 묻는 동안은 '답 쓰는 중'(다른 작업이 AI 를 쓰는 동안은 '대기 중')을 보이고 1.5초마다 다시 읽는다. 답을 기다리는 동안은 보내지 않는다.
// '웹 검색' 스위치: 켠 질문 하나에만 웹 검색을 허용한다(보내면 다시 꺼진다). 웹 검색이 되는 AI 가 없으면 꺼진 채 비활성.
// 항목의 '더 알려줘': 말풍선에 항목 번호·제목을 보이고, 이미 물은 항목이면 그 답으로 옮긴다(다시 묻지 않는다).
// 웹 출처는 '사이트 이름' 칩(테두리)으로, 텔레그램 출처는 브리핑 항목의 '출처'와 같은 채널 칩(채운 바탕)·같은 팝업으로 구분한다. 웹 칩은 평소 브라우저로 연다(https 만).
// 답의 묶음 머리 '과거'는 항목과 같은 말 '이전 소식'으로 보인다.
import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { BriefItem, ChatMessage, Source, WebRef } from '../api/types';
import { ErrorNote, Switch } from '../components/basics';
import { mismatchText } from './Item';
import { CiteChip, SourcePop } from './SourcePop';

export const MORE = '더 알려줘';
const DRAFT = (runId: number) => `pfa.draft.${runId}`;
export const drafts = {
  get(runId: number): string | undefined {
    try { return window.localStorage.getItem(DRAFT(runId)) ?? undefined; } catch { return undefined; }
  },
  set(runId: number, v: string) { try { window.localStorage.setItem(DRAFT(runId), v); } catch { /* 저장 못 해도 칸은 그대로 */ } },
  delete(runId: number) { try { window.localStorage.removeItem(DRAFT(runId)); } catch { /* 위와 같다 */ } },
};
const NONE = new Set(['저장된 자료에 없습니다.', '저장된 자료와 웹 검색에서 찾지 못했습니다.']);
/** 답 묶음 머리: 브리핑 항목과 같은 말을 쓴다 */
const HEAD: Record<string, string> = { 과거: '이전 소식' };

/** 웹 출처 칩: 사이트 이름 → 바깥 브라우저. 주소는 코어가 검사했지만 화면에서도 https 만 링크로 그린다. */
function WebCite({ w }: { w: WebRef }) {
  if (!/^https:\/\//i.test(w.url)) return <span className="cite-web off">{w.site}</span>;
  return (
    <a className="cite-web" href={w.url} target="_blank" rel="noopener noreferrer" title={w.title}>
      {w.site}<i className="ico ico-ext" aria-hidden="true" />
    </a>
  );
}

function Answer({ m, day, onWebRetry, onRetry = null }: { m: ChatMessage; day: string; onWebRetry: (() => void) | null; onRetry?: (() => void) | null }) {
  const [open, setOpen] = useState<number | null>(null);
  const byId = new Map(m.sources.map((s) => [s.id, s]));
  const shown: Source | undefined = open != null ? byId.get(open) : undefined;
  if (m.status === 'pending') return <div className="a" data-msg={m.id}><p className="wait" role="status"><span className="spin" />답 쓰는 중</p></div>;
  if (m.status === 'queued') return <div className="a" data-msg={m.id}><p className="wait" role="status"><span className="spin" />대기 중</p></div>;
  // 실패한 답: 마지막 답이면 같은 질문을 다시 보내는 단추(질문을 다시 적지 않게)
  if (m.status === 'error') return <div className="a" data-msg={m.id}><ErrorNote error={m.error || '답을 받지 못했습니다.'} onRetry={onRetry ?? undefined} /></div>;
  // 같은 head 가 이어지는 줄끼리 한 묶음(작은 제목 + 글머리표)
  const groups: { head: string; parts: ChatMessage['parts'] }[] = [];
  for (const p of m.parts) {
    const head = p.head ?? '';
    const last = groups[groups.length - 1];
    if (last && last.head === head) last.parts.push(p);
    else groups.push({ head, parts: [p] });
  }
  const single = m.parts.length === 1 && !m.parts[0]!.cites.length && !m.parts[0]!.web?.length;
  const none = single && NONE.has(m.parts[0]!.text);
  return (
    <div className="a" data-msg={m.id}>
      {single ? <p>{m.parts[0]!.text}</p> : groups.map((g, gi) => (
        <div className="a-sec" key={gi}>
          {g.head && <h4>{HEAD[g.head] ?? g.head}</h4>}
          <ul>
            {g.parts.map((p, i) => (
              <li key={i}>
                {p.text}
                {p.cites.map((c) => {
                  const s = byId.get(c);
                  return s ? <CiteChip key={c} s={s} day={day} open={open === c} onToggle={() => setOpen((o) => (o === c ? null : c))} /> : null;
                })}
                {p.unverified && <span className="nat nat-warn">미확인</span>}
                {(p.web ?? []).map((w) => <WebCite key={w.url} w={w} />)}
                {p.checked === false && /\d/.test(p.text) && <span className="t3 unchecked">숫자 미대조</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {shown && <SourcePop src={shown} onClose={() => setOpen(null)} />}
      {m.mismatch.length > 0 && <p className="flag mt-2">{m.mismatch.map(mismatchText).join(' · ')}</p>}
      {none && onWebRetry && <button type="button" className="btn btn-sm mt-2" data-web-retry={m.id} onClick={onWebRetry}>웹 검색으로 다시</button>}
    </div>
  );
}

/** 항목 번호를 누르면 브리핑의 그 항목으로 돌아간다 */
function toItem(id: number) {
  const el = document.querySelector<HTMLElement>(`article.it[data-item="${id}"]`);
  if (!el) return;
  el.scrollIntoView?.({ block: 'center' });
  el.focus({ preventScroll: true });
}

function Question({ m, item }: { m: ChatMessage; item: BriefItem | undefined }) {
  const more = !!item && m.text.trim() === MORE;
  return (
    <div className="q" data-msg={m.id} data-web={m.web ? '1' : undefined}>
      {m.web && <span className="q-tag">웹 검색</span>}
      {more ? (
        <p>
          <button type="button" className="q-item num" data-goto={item.id} title={`${item.rank}번 항목`} onClick={() => toItem(item.id)}>{item.rank}.</button>{' '}
          {item.title} <span className="q-tag">{MORE}</span>
        </p>
      ) : <p>{m.text}</p>}
    </div>
  );
}

export const Conversation = forwardRef<ConversationHandle, { runId: number; items: BriefItem[]; day?: string }>(function Conversation({ runId, items, day = '' }, ref) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: qk.chat(runId),
    queryFn: () => api.chat(runId),
    refetchInterval: (query) => (query.state.data?.pending ? 1500 : false),
  });
  const [text, setTextState] = useState(() => drafts.get(runId) ?? '');
  const textNow = useRef(text); // 보내는 사이에 새로 적은 글은 지우지 않도록 지금 칸의 글
  const setText = (v: string) => { textNow.current = v; setTextState(v); if (v) drafts.set(runId, v); else drafts.delete(runId); };
  const [web, setWeb] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const byItem = new Map(items.map((i) => [i.id, i]));
  const pending = !!q.data?.pending;
  const webOk = q.data?.web_available !== false;
  const msgs = q.data?.messages ?? [];

  // 기다리던 답이 오면, '답 쓰는 중'이 보이던 자리였을 때만 그 질문을 화면 위로 올려 답 전체가 보이게 한다
  const waiting = useRef<Set<number>>(new Set());
  useEffect(() => {
    const now = new Set(msgs.filter((m) => m.role === 'assistant' && (m.status === 'pending' || m.status === 'queued')).map((m) => m.id));
    const main = document.querySelector('.main');
    for (const id of waiting.current) {
      if (now.has(id) || !main) continue;
      const a = document.querySelector<HTMLElement>(`[data-msg="${id}"]`);
      if (!a) continue;
      const r = a.getBoundingClientRect();
      const v = main.getBoundingClientRect();
      if (r.top < v.bottom && r.bottom > v.top) {
        const qEl = a.previousElementSibling as HTMLElement | null;
        (qEl ?? a).scrollIntoView?.({ block: 'start' });
      }
    }
    waiting.current = now;
  }, [msgs]);

  const ask = async (question: string, itemId: number | null = null, useWeb = false) => {
    const t = question.trim();
    if (!t || busy || pending) return;
    setBusy(true); setErr(null);
    try {
      await api.ask(runId, t, itemId, itemId == null && useWeb && webOk);
      if (itemId == null && textNow.current === question) { setText(''); setWeb(false); }
      await qc.invalidateQueries({ queryKey: qk.chat(runId) });
      requestAnimationFrame(() => end.current?.scrollIntoView?.({ block: 'end' }));
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  useImperativeHandle(ref, () => ({
    askAbout: (it) => {
      const asked = msgs.find((m) => m.role === 'user' && m.item_id === it.id && m.text.trim() === MORE);
      if (asked) {
        const ans = msgs.find((m) => m.role === 'assistant' && m.id > asked.id) ?? asked;
        document.querySelector(`[data-msg="${ans.id}"]`)?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
        return;
      }
      void ask(MORE, it.id);
    },
  }));
  const submit = (e: FormEvent) => { e.preventDefault(); void ask(text, null, web); };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (!pending && !busy) void ask(text, null, web);
    }
  };

  // 답마다 그 답의 질문(웹 검색으로 다시 물을 때 쓴다)
  const questionOf = new Map<number, ChatMessage>();
  let lastQ: ChatMessage | null = null;
  for (const m of msgs) {
    if (m.role === 'user') lastQ = m;
    else if (lastQ) questionOf.set(m.id, lastQ);
  }
  return (
    <section className="conv" id="conv" aria-label="대화">
      {msgs.length > 0 && <h2 className="sec-h"><b>대화</b></h2>}
      {q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : null}
      <div className="conv-list">
        {msgs.map((m, i) => {
          if (m.role === 'user') return <Question key={m.id} m={m} item={m.item_id ? byItem.get(m.item_id) : undefined} />;
          const qm = questionOf.get(m.id);
          const retry = webOk && qm && !qm.web && !qm.item_id ? () => void ask(qm.text, null, true) : null;
          const again = qm && m.status === 'error' && i === msgs.length - 1 && !pending ? () => void ask(qm.text, qm.item_id ?? null, !!qm.web) : null;
          return <Answer key={m.id} m={m} day={day} onWebRetry={retry} onRetry={again} />;
        })}
      </div>
      <form className="comp" onSubmit={submit}>
        <div className="box">
          <textarea
            ref={box} id="ask" rows={2} value={text} placeholder="질문 (/)" aria-label="질문"
            onChange={(e) => setText(e.target.value)} onKeyDown={onKey} maxLength={2000}
          />
          <div className="bar2">
            {/* 스위치에 초점이 있을 때 Enter 는 보내기(켜고 끄기는 Space·클릭). 켜 놓고 Enter 를 누르면 꺼지던 것 */}
            <label className="webtg" data-on={web && webOk ? '1' : undefined} data-off={webOk ? undefined : '1'}
              onKeyDown={(e) => { if (e.key === 'Enter' && (e.target as HTMLElement).getAttribute('role') === 'switch') { e.preventDefault(); if (!pending && !busy) void ask(text, null, web); } }}>
              <Switch checked={web && webOk} onChange={setWeb} label="웹 검색" disabled={!webOk} />
              <span aria-hidden="true">웹 검색</span>
            </label>
            <span className="sp" />
            <button type="submit" className="btn btn-pri btn-sm" id="ask-send" disabled={!text.trim() || busy || pending}>보내기</button>
          </div>
        </div>
        {err && <p className="hint err mt-2" role="alert">{err}</p>}
      </form>
      <div ref={end} />
    </section>
  );
});

export interface ConversationHandle {
  askAbout(it: BriefItem): void;
}
