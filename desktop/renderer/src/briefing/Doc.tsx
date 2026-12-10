// 브리핑 문서: 제목(날짜·생성 시각), 머리말 한 줄(상태값), 구역별 항목, 아래에 이어지는 대화. 지난 브리핑은 사이드바 기록에서 연다.
// 머리말: 범위(같은 날이면 '07:00 – 18:02') · 글 N건 · 항목 N개 · 요약(AI 이름 | 요약 없음 + 다시 요약) · 못 읽은 채널 수 · 숨김 수.
// 단축키(입력칸 밖에서만): J / K 항목 이동, / 질문 칸, [ / ] 이전·다음 브리핑. 한글 입력 상태에서도 되도록 자판 위치(e.code)로 본다.
import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { BriefItem, BriefSection, RunRef } from '../api/types';
import { ErrorNote, Skeleton, useDelayed } from '../components/basics';
import { fmt } from '../lib/format';
import { visibleProviders } from '../lib/llm';
import { clock, dayTitle, span, stamp } from '../lib/time';
import type { Pipeline } from '../shell/usePipeline';
import { isTyping } from '../shell/keys';
import { Conversation, type ConversationHandle } from './Conversation';
import { runStep } from '../lib/runs';
import { Item } from './Item';

const AI_NAME: Record<string, string> = { claude: 'Claude', codex: 'ChatGPT', ollama: 'Ollama' };

/** 구역 머리와 같은 '관련' 글은 지우고 뒤의 설명만 남긴다('관심 섹터 2차전지 · 공급 계약 상대' → '공급 계약 상대') */
export function relevanceText(rel: string, sec: Pick<BriefSection, 'label' | 'sub'>): string {
  const [base, ...rest] = rel.split(' · ');
  const head = [sec.label, sec.sub].filter(Boolean).join(' ');
  const b = (base ?? '').trim();
  if (b === head || b === sec.label || (sec.sub && b.endsWith(sec.sub) && b.startsWith(sec.label.split(' ')[0] ?? ''))) {
    return rest.join(' · ').trim();
  }
  return rel;
}

function MutedNote({ runId, names }: { runId: number; names: { id: number; name: string; until: string }[] }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const wrap = useRef<HTMLSpanElement>(null);
  // 다른 팝업(출처)처럼 Esc·바깥 클릭으로 닫는다
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      setOpen(false);
      wrap.current?.querySelector<HTMLButtonElement>('#brief-muted')?.focus();
    };
    document.addEventListener('mousedown', away);
    window.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', away); window.removeEventListener('keydown', esc); };
  }, [open]);
  const restore = async (id?: number) => {
    setErr(null);
    try {
      await (id === undefined ? api.unmuteAll() : api.unmuteOne(id));
      if (id === undefined || names.length <= 1) setOpen(false);
      await Promise.all([qc.invalidateQueries({ queryKey: qk.briefing(runId) }), qc.invalidateQueries({ queryKey: qk.muted })]);
    } catch (e) { setErr(errorMessage(e)); }
  };
  return (
    <span className="muted-note" ref={wrap}>
      <button type="button" className="linkish" id="brief-muted" aria-expanded={open} onClick={() => setOpen((o) => !o)}>숨김 {names.length}</button>
      {open && (
        <span className="pop pop-inline" role="dialog" aria-label="숨긴 종목">
          <span className="h"><span>숨긴 관심 종목</span><span className="sp" />
            <button type="button" className="linkish" onClick={() => setOpen(false)}>닫기</button></span>
          <ul>{names.map((m) => (
            <li key={m.id} data-muted={m.id}><b>{m.name}</b> <span className="t3 num">{stamp(m.until).slice(0, 5)}까지</span>
              <button type="button" className="linkish unmute-one" onClick={() => restore(m.id)}>다시 보기</button></li>
          ))}</ul>
          {names.length > 1 && <span className="acts"><button type="button" className="btn btn-sm" id="unmute-all" onClick={() => restore()}>모두 다시 보기</button></span>}
          {err && <span className="hint err" role="alert">{err}</span>}
        </span>
      )}
    </span>
  );
}

export function Doc({ runId, runs, pipeline, onGo, failNote = null, pick = null }: {
  runId: number; runs: RunRef[]; pipeline: Pipeline; onGo: (id: number) => void; failNote?: string | null; pick?: number | null;
}) {
  const q = useQuery({ queryKey: qk.briefing(runId), queryFn: () => api.briefing(runId) });
  // 관심이 비었으면 구역 자리에 '관심 없음'(설정 > 관심 링크). 읽지 못하면 아무것도 보이지 않는다
  const ints = useQuery({ queryKey: qk.interests, queryFn: api.interests, retry: false });
  const noInterests = !!ints.data && !ints.data.stocks.length && !ints.data.sectors.length && !ints.data.macro.length;
  // 요약 대기 브리핑의 '다시 요약'은 연결된 AI(로그인돼 있고 꺼 두지 않은 것)가 있을 때만 보인다
  const waiting = q.data?.status === 'ready_degraded' && !!q.data.stats.awaiting_summary;
  const provQ = useQuery({ queryKey: qk.providers, queryFn: () => api.providers(false), enabled: waiting });
  const llmQ = useQuery({ queryKey: qk.llmSettings, queryFn: api.llmSettings, enabled: waiting });
  const hasAi = !!provQ.data && !!llmQ.data && visibleProviders(provQ.data, llmQ.data).some((p) => p.logged_in && llmQ.data.enabled[p.id] !== false);
  const slow = useDelayed(q.isPending);
  const conv = useRef<ConversationHandle>(null);
  const root = useRef<HTMLDivElement>(null);

  // J/K: 항목 사이 이동, '/': 질문 칸, '[' ']': 이전·다음 브리핑
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.altKey || e.metaKey || e.defaultPrevented || isTyping(e.target)) return;
      if (e.key === '/' || e.code === 'Slash') { e.preventDefault(); document.getElementById('ask')?.focus(); return; }
      if (e.code === 'BracketLeft' || e.code === 'BracketRight' || e.key === '[' || e.key === ']') {
        const to = runStep(runs, runId, e.code === 'BracketLeft' || e.key === '[' ? -1 : 1);
        e.preventDefault();
        if (to != null) onGo(to);
        return;
      }
      const k = e.code === 'KeyJ' ? 'j' : e.code === 'KeyK' ? 'k' : e.key.toLowerCase();
      if (k !== 'j' && k !== 'k') return;
      const arts = Array.from(root.current?.querySelectorAll<HTMLElement>('article.it') ?? []);
      if (!arts.length) return;
      e.preventDefault();
      const at = arts.findIndex((a) => a === document.activeElement || a.contains(document.activeElement));
      const to = at < 0 ? 0 : Math.min(arts.length - 1, Math.max(0, at + (k === 'j' ? 1 : -1)));
      arts[to]!.focus();
      arts[to]!.scrollIntoView?.({ block: 'nearest' });
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, [runs, runId, onGo]);

  // 짚은 항목(이전 소식의 '브리핑 열기')으로 내려가 초점. 브리핑을 바꿀 때 맨 위로 올리는 것(BriefingView)보다 뒤에 돌도록 다음 프레임에
  const loaded = !!q.data;
  useEffect(() => {
    if (pick == null || !loaded) return;
    const f = requestAnimationFrame(() => {
      const el = root.current?.querySelector<HTMLElement>(`article.it[data-item="${pick}"]`);
      if (!el) return;
      el.scrollIntoView?.({ block: 'center' });
      el.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(f);
  }, [pick, loaded]);

  if (q.error) return <div className="pa"><div><ErrorNote error={q.error} onRetry={() => q.refetch()} /></div></div>;
  if (!q.data) return slow ? <div className="pa"><div><Skeleton rows={4} label="브리핑 읽는 중" /></div></div> : null;
  const b = q.data;
  const items = b.sections.flatMap((s) => s.items);
  const day = stamp(b.window_end).slice(0, 5);
  // 스크롤은 대화가 맡는다: 새 질문은 대화 끝으로, 이미 물은 항목은 그 답으로(여기서 대화 머리로 옮기면 그 이동을 덮는다)
  const more = (it: BriefItem) => conv.current?.askAbout(it);
  const job = pipeline.job;
  const resummarizing = job?.trigger === 'resummarize' && job.run_id === b.id;
  // '다시 요약'이 또 실패하면 같은 화면이 되므로 마지막 시도 시각을 오류 줄 끝에(상태값)
  const lastJob = pipeline.briefings?.last;
  const resumAt = lastJob && lastJob.trigger === 'resummarize' && lastJob.run_id === b.id && lastJob.finished_at ? clock(lastJob.finished_at) : null;
  const failed = b.stats.collect_failed ?? 0;
  const awaiting = waiting;
  const muted = b.muted ?? [];
  return (
    <div className="pa" id="briefing-doc" data-run={b.id} data-status={b.status} ref={root}>
      <div className="min-w-0">
        <header className="pa-head">
          <h1 className="date num" id="brief-title" tabIndex={-1}>{`${dayTitle(b.created_at)} ${clock(b.created_at)}`}</h1>
          <div className="meta num" id="brief-meta">
            <span id="brief-window">{span(b.window_start, b.window_end)}</span>
            <span><a href="#/channels" className="meta-link" id="brief-msgs">글 {fmt(b.stats.messages)}건</a> · 항목 {fmt(b.stats.items)}개</span>
            {b.status === 'ready_degraded' ? (
              <>
                <span className="warn-t" id="brief-degraded">{awaiting ? '요약 대기' : '요약 없음'}</span>
                {(!awaiting || hasAi) && (
                  <button type="button" className="btn btn-sm" id="brief-resummarize" onClick={() => void pipeline.resummarize(b.id)}
                    disabled={!!job || pipeline.starting}>{resummarizing ? '요약 중' : '다시 요약'}</button>
                )}
              </>
            ) : b.backend ? <span>요약 {AI_NAME[b.backend] ?? b.backend}</span> : null /* 항목 0개면 AI 를 부르지 않아 값이 없다 */}
            {failed > 0 && (
              <a className="warn-t" id="brief-failed" href="#/channels" title={(b.stats.failed_channels ?? []).join(', ')}>{failed}곳 못 읽음</a>
            )}
            {muted.length > 0 && <MutedNote runId={b.id} names={muted} />}
          </div>
          {b.status === 'ready_degraded' && b.error && !awaiting && (
            <p className="note note-warn mt-3" id="brief-error">{b.error}{resumAt && <span className="num"> · {resumAt}</span>}</p>
          )}
          {failNote && <div className="mt-3" id="brief-last-error"><ErrorNote error={failNote} /></div>}
          {pipeline.startError && <div className="mt-3"><ErrorNote error={pipeline.startError} /></div>}
        </header>
        {noInterests && (
          <p className="quiet pl-0! no-int" id="brief-no-interests">관심 없음 <a href="#/settings/interests" className="link">관심 넣기</a></p>
        )}
        {b.sections.map((s) => (
          <section className="sec" key={`${s.key}-${s.sub ?? ''}`} data-sec={s.key}>
            <h2 className="sec-h">
              {s.key === 'topic' ? <b>{s.label}</b> : <a href="#/settings/interests" className="sec-link"><b>{s.label}</b></a>}
              {s.sub && <span>{s.sub}</span>}
            </h2>
            {/* 관심 밖은 관련 줄을 그리지 않는다(채널 수가 묶음 단위라 항목 근거와 맞지 않는다) */}
            {s.items.map((it) => <Item key={it.id} it={it} runId={b.id} day={day} relevance={s.key === 'topic' ? '' : relevanceText(it.relevance, s)} onMore={more} picked={it.id === pick} />)}
            {s.key === 'watch' && b.quiet.map((n) => <p className="quiet" key={n}><b>{n}</b> 새 소식 없음</p>)}
          </section>
        ))}
        {items.length === 0 && b.quiet.length === 0 && <p className="quiet pl-0!" id="brief-none">새 소식 없음</p>}
        <Conversation ref={conv} runId={b.id} items={items} day={day} />
      </div>
    </div>
  );
}
