// 앱 틀: 사이드바(브리핑·채널·설정, 그 아래 브리핑 기록, 맨 아래 상태) + 본문. 화면 전환은 주소의 # 뒤(#/settings)로 하고 새로고침해도 남는다.
// 대화는 따로 메뉴를 두지 않고 브리핑 화면 아래에서 이어진다(지난 대화는 기록에서 그 브리핑을 연다).
// 1000px 이하에서는 사이드바가 아이콘 줄(52px)로 접힌다. 기록 단추·상태 점을 누르면 사이드바 전체가 본문 위로 펼쳐진다(Esc·바깥 클릭·고르면 닫힘).
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { AppState, TelegramState } from '../api/types';
import { useFocusRefresh } from '../lib/focusRefresh';
import { jobText } from '../lib/jobs';
import { currentRun } from '../lib/runs';
import { ago, clock, hm, stamp } from '../lib/time';
import { QrDialog } from '../components/QrDialog';
import { BriefingView } from './BriefingView';
import { ChannelsView } from './ChannelsView';
import { RunList } from './RunList';
import { SettingsView } from './SettingsView';
import { isTyping } from './keys';
import { usePipeline, type Pipeline } from './usePipeline';

/** 사이드바가 아이콘 줄로 접히는 폭(styles.css 의 같은 미디어 쿼리). matchMedia 가 없으면(시험 환경) 넓은 창 */
const NARROW = '(max-width: 1000px)';
export function useNarrow(): boolean {
  const get = () => typeof window.matchMedia === 'function' && window.matchMedia(NARROW).matches;
  const [v, setV] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const m = window.matchMedia(NARROW);
    const on = () => setV(m.matches);
    on();
    m.addEventListener?.('change', on);
    return () => m.removeEventListener?.('change', on);
  }, []);
  return v;
}

export const VIEWS = [
  { id: 'briefing', label: '브리핑', icon: 'ico-brief' },
  { id: 'channels', label: '채널', icon: 'ico-chan' },
  { id: 'settings', label: '설정', icon: 'ico-set' },
] as const;
export type ViewId = (typeof VIEWS)[number]['id'];

/** '#/settings/ai' → { view: 'settings', sub: 'ai' }, '#/briefing/7/31' → 브리핑 7 의 항목 31(pick). 모르는 주소(예전 '#/chat' 포함)는 브리핑. */
export function parseHash(hash: string): { view: ViewId; sub: string | null; pick: string | null } {
  const [, v, sub, pick] = hash.replace(/^#/, '').split('/');
  const view = VIEWS.find((x) => x.id === v)?.id ?? 'briefing';
  return { view, sub: sub || null, pick: pick || null };
}

function useHashRoute() {
  const [route, setRoute] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const on = () => setRoute(parseHash(window.location.hash));
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return route;
}

export { isTyping };

export function telegramOf(state: AppState, p: Pipeline): TelegramState | undefined {
  return p.briefings?.telegram ?? state.telegram;
}

/** 사이드바 아래 상태 한 줄. 읽기(수집)·텔레그램 연결·채널 확인 대기·실패를 상태값으로 */
export function collectStatus(state: AppState, p: Pipeline, now = Date.now()): { dot: string; title: string; lines: string[] } {
  const job = p.job;
  const n = state.channels_selected;
  const b = p.briefings;
  if (job) {
    const t = jobText(job);
    return { dot: 'warn', title: t.title, lines: [t.count ?? `채널 ${n}곳`] };
  }
  const since = b?.last_collect_at ? [`마지막 읽기 ${ago(b.last_collect_at, now)}`] : [];
  const tg = telegramOf(state, p);
  if (tg === 'logged_out') return { dot: 'err', title: '텔레그램 로그인 필요', lines: since };
  if (tg === 'offline') return { dot: 'err', title: '텔레그램 연결 안 됨', lines: since };
  if (b?.review_pending) return { dot: 'warn', title: '채널 확인 대기', lines: [`채널 ${n}곳`] };
  const last = b?.last;
  if ((last && !last.ok) || p.startError) return { dot: 'err', title: last?.kind === 'brief' ? '브리핑 실패' : '읽기 실패', lines: since };
  const failed = last?.failed?.length ?? 0;
  if (b?.last_collect_at) {
    // 마지막 읽기가 하루를 넘으면(꺼 둔 주말 등) '정상'이 아니라 마지막 읽기 날짜가 제목
    const stale = now - Date.parse(b.last_collect_at) > 24 * 3600_000;
    return {
      dot: failed || stale ? 'warn' : '', title: stale ? `마지막 읽기 ${stamp(b.last_collect_at).slice(0, 5)}` : '읽기 정상',
      lines: [`채널 ${n}곳 · ${ago(b.last_collect_at, now)}`, ...(failed ? [`${failed}곳 못 읽음`] : []), `다음 브리핑 ${hm(b.next_at, now)}`],
    };
  }
  return { dot: 'off', title: '읽기 대기', lines: [`채널 ${n}곳`] };
}

/** 텔레그램이 끊겼거나 로그인이 풀렸을 때 본문 위의 띠: 상태값 + 다시 연결 / QR 로그인 */
function TelegramBand({ tg, since }: { tg: TelegramState | undefined; since: string | null }) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [qr, setQr] = useState(false);
  if (tg !== 'offline' && tg !== 'logged_out') return null;
  const reconnect = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.reconnect();
      // 다시 눌러도 같은 띠가 남으므로 시도한 시각을 붙인다(눌렀는데 반응이 안 보이지 않게)
      if (r.telegram !== 'ok') setErr(`${r.telegram === 'logged_out' ? '로그인 풀림' : '다시 연결 실패'} · ${clock(new Date().toISOString())}`);
      await Promise.all([qc.invalidateQueries({ queryKey: qk.state }), qc.invalidateQueries({ queryKey: qk.briefings })]);
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  return (
    <div className="band band-err" id="tg-band" role="status" data-tg={tg}>
      <b>{tg === 'offline' ? '텔레그램 연결 안 됨' : '텔레그램 로그인 필요'}</b>
      {since && <span className="num">{stamp(since)}부터 못 읽음</span>}
      {err && <span className="t2">{err}</span>}
      <span className="sp" />
      {tg === 'offline'
        ? <button type="button" className="btn btn-sm" id="tg-reconnect" onClick={reconnect} disabled={busy}>{busy ? '연결 중' : '다시 연결'}</button>
        : <button type="button" className="btn btn-sm btn-pri" id="tg-login" onClick={() => setQr(true)}>QR 로그인</button>}
      <QrDialog id="tg-qr" open={qr} onClose={() => setQr(false)} />
    </div>
  );
}

export function Shell({ state }: { state: AppState }) {
  const route = useHashRoute();
  const pipeline = usePipeline();
  const qc = useQueryClient();
  useFocusRefresh(); // 창에 돌아오면 다른 프로세스가 고친 값을 다시 읽는다

  // 앱 틀이 열리면 코어에 알린다: 자동 수집·브리핑 시작, 꺼져 있던 동안 놓친 브리핑 하나
  useEffect(() => {
    api.appOpen().then(() => qc.invalidateQueries({ queryKey: qk.briefings })).catch(() => { /* 상태 줄이 오류를 보인다 */ });
  }, [qc]);

  // 숫자 키 1~3 으로 화면 이동(입력칸 밖에서만)
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.altKey || e.metaKey || e.defaultPrevented || isTyping(e.target)) return;
      const v = VIEWS[Number(e.key) - 1];
      if (v && /^[1-3]$/.test(e.key)) { e.preventDefault(); window.location.hash = `#/${v.id}`; }
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, []);

  // 화면을 옮기면 맨 위에서 연다(세 화면이 같은 .main 스크롤 상자를 쓴다).
  // 레이아웃 효과라 자식의 보통 효과보다 먼저 돈다: #/settings/<구역> 은 SettingsView 가 그 뒤에 그 구역으로 옮긴다.
  useLayoutEffect(() => {
    document.querySelector('.main')?.scrollTo?.({ top: 0 });
  }, [route.view]);

  // 좁은 창: 접힌 사이드바를 펼친 상태. 넓어지거나 화면을 옮기면 닫는다
  const narrow = useNarrow();
  const [drawer, setDrawer] = useState(false);
  const open = narrow && drawer;
  const opener = useRef<string | null>(null); // 펼친 단추 id(접으면 다시 그려진 그 단추로 초점을 돌린다)
  const refocus = useRef(false);
  useEffect(() => { setDrawer(false); }, [narrow, route.view, route.sub]);
  useEffect(() => {
    if (!open) {
      if (refocus.current && opener.current) document.getElementById(opener.current)?.focus();
      refocus.current = false;
      return;
    }
    const esc = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      refocus.current = true;
      setDrawer(false);
    };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [open]);
  const unfold = (e: { currentTarget: HTMLElement }) => { opener.current = e.currentTarget.id; setDrawer(true); };

  const runs = pipeline.briefings?.runs ?? [];
  // 펼친 사이드바로 초점을 옮긴다(기록이 있으면 RunList 가 지금 보는 줄로, 없으면 지금 메뉴로)
  useEffect(() => {
    if (open && !runs.length) document.querySelector<HTMLElement>('.side .nav a[aria-current="page"]')?.focus();
  }, [open, runs.length]);
  const current = route.view === 'briefing' ? currentRun(runs, route.sub) : null;
  const status = collectStatus(state, pipeline);
  const dot = <span className={`dot ${status.dot}`} aria-hidden={narrow && !open ? 'true' : undefined}>{status.dot === 'err' || (status.dot === 'warn' && !pipeline.job) ? '!' : ''}</span>;
  return (
    <div className="app" data-view={route.view} data-drawer={open ? '' : undefined}>
      <nav className="side" aria-label="주 메뉴">
        <div className="side-head">PFA</div>
        <div className="nav">
          {VIEWS.map((v, i) => (
            <a key={v.id} href={`#/${v.id}`} aria-current={route.view === v.id ? 'page' : undefined} title={`${v.label} (${i + 1})`}>
              <i className={`ico ${v.icon}`} aria-hidden="true" /><span className="lb">{v.label}</span>
            </a>
          ))}
        </div>
        {runs.length > 0 && (narrow && !open
          ? <button type="button" className="side-btn" id="side-runs" title="브리핑 기록" aria-label="브리핑 기록" aria-expanded="false" onClick={unfold}>
              <i className="ico ico-hist" aria-hidden="true" /></button>
          : <RunList runs={runs} current={current} onPick={() => setDrawer(false)} autoFocus={open} />)}
        <div className="side-foot" id="collect-status" role="status" title={[status.title, ...status.lines].join(' · ')} data-dot={status.dot || 'ok'}>
          {narrow && !open ? (
            <button type="button" className="side-dot" id="side-status" aria-expanded="false" onClick={unfold}>
              {dot}<span className="sr-only">{[status.title, ...status.lines].join(' · ')}</span>
            </button>
          ) : (
            <>{dot}<span className="txt"><b>{status.title}</b>{status.lines.map((l) => <span key={l}><br />{l}</span>)}</span></>
          )}
        </div>
      </nav>
      {open && <div className="side-scrim" aria-hidden="true" onClick={() => setDrawer(false)} />}
      <main className="main">
        <TelegramBand tg={telegramOf(state, pipeline)} since={pipeline.briefings?.last_collect_at ?? null} />
        {route.view === 'briefing' && <BriefingView state={state} pipeline={pipeline} sub={route.sub} pick={route.pick} />}
        {route.view === 'channels' && <ChannelsView pipeline={pipeline} />}
        {route.view === 'settings' && <SettingsView state={state} pipeline={pipeline} sub={route.sub} />}
      </main>
    </div>
  );
}
