// 설정: 텔레그램, AI 연결, 브리핑(시각·항목 수·휴장일·요약 담당), 알림(디스코드 웹훅), 관심(+숨김), 화면, 진단. 줄 단위 폼이고 저장 버튼 없이 바로 반영한다.
// 저장은 조용히 한다('저장 중'·'저장됨' 없음). 실패했을 때만 그 줄에 오류를 보이고 저장된 값으로 되돌린다.
// 자동 저장은 lib/serialSave 로 한 줄로 세운다(빠르게 여러 번 바꿔도 요청이 겹치지 않고 마지막 값이 남는다).
// 로그인이 풀리면 계정 줄의 '로그인'이 창 안 QR 대화 상자를 연다.
import { useEffect, useRef, useState } from 'react';
import { serialSaver, type SerialSaver } from '../lib/serialSave';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { AppState, Interests } from '../api/types';
import { ConfirmDialog, ErrorNote, Switch } from '../components/basics';
import { QrDialog } from '../components/QrDialog';
import { INTEREST_FIELDS, InterestInput } from '../components/InterestsFields';
import { ProviderList } from '../components/ProviderList';
import { SummarizerRow, useSummarizer } from '../components/SummarizerRow';
import { ConnectRows } from '../components/ConnectRows';
import { collectorText } from '../lib/collector';
import { TimePicker } from '../components/TimePicker';
import { useLlm } from '../components/useLlm';
import { meName } from '../lib/format';
import { stamp } from '../lib/time';
import { loadTheme, saveTheme, type Theme } from '../lib/theme';
import { Diagnostics } from './Diagnostics';
import { NotifySection } from './NotifySection';
import type { Pipeline } from './usePipeline';

const SECTIONS = [
  { id: 'telegram', label: '텔레그램' },
  { id: 'ai', label: 'AI 연결' },
  { id: 'brief', label: '브리핑' },
  { id: 'notify', label: '알림' },
  { id: 'interests', label: '관심' },
  { id: 'display', label: '화면' },
  { id: 'diagnostics', label: '진단' },
] as const;

function TelegramSection({ state }: { state: AppState }) {
  const qc = useQueryClient();
  const [ask, setAsk] = useState<'logout' | 'reset' | null>(null);
  const [qr, setQr] = useState(false);
  const act = useMutation({
    mutationFn: (what: 'logout' | 'reset') => (what === 'logout' ? api.logout() : api.deleteKeys()),
    onSuccess: async () => {
      setAsk(null);
      qc.removeQueries({ queryKey: qk.channels });
      await qc.invalidateQueries({ queryKey: qk.state });
    },
  });
  const offline = state.logged_in && state.telegram === 'offline';
  const account = state.logged_in ? `${meName(state.me)} · ${offline ? '연결 안 됨' : '로그인됨'}` : '로그인 필요';
  return (
    <section id="set-telegram" aria-labelledby="h-telegram">
      <h2 id="h-telegram">텔레그램</h2>
      <div className="srow">
        <div className="l"><b>계정</b><span><span className={`dot ${state.logged_in && !offline ? '' : 'err'}`} />{account}</span></div>
        <div className="c">
          {state.logged_in
            ? <button type="button" className="btn" id="tg-logout" onClick={() => { act.reset(); setAsk('logout'); }}>로그아웃</button>
            : <button type="button" className="btn btn-pri" id="tg-relogin" disabled={!state.has_keys} onClick={() => setQr(true)}>로그인</button>}
        </div>
      </div>
      <div className="srow">
        <div className="l"><b>API 키</b><span>{state.has_keys ? '저장됨' : '없음'}</span></div>
        <div className="c"><button type="button" className="btn" id="keys-reset" onClick={() => { act.reset(); setAsk('reset'); }}>키 초기화</button></div>
      </div>
      <ConfirmDialog
        open={ask !== null} busy={act.isPending} error={act.error}
        title={ask === 'reset' ? '키 초기화' : '텔레그램 로그아웃'}
        confirmLabel={ask === 'reset' ? '지우기' : '로그아웃'}
        onCancel={() => setAsk(null)} onConfirm={() => ask && act.mutate(ask)}
      />
      <QrDialog id="set-qr" open={qr} onClose={() => setQr(false)} />
    </section>
  );
}

function AiSection() {
  const llm = useLlm();
  return (
    <section id="set-ai" aria-labelledby="h-ai">
      <h2 id="h-ai">AI 연결</h2>
      <ProviderList llm={llm} full />
    </section>
  );
}

/** 관심(종목·섹터·매크로·항목 수)은 한 묶음으로 저장된다. 두 구역이 같은 값을 나눠 쓰도록 위에서 한 번만 든다.
 *  화면은 고른 값을 바로 보이고 뒤에서 저장한다. 실패하면 마지막으로 저장된 값으로 되돌리고 바꾼 줄(key)에 오류. */
function useInterestsSave() {
  const qc = useQueryClient();
  const saved = useQuery({ queryKey: qk.interests, queryFn: api.interests });
  const [value, setValue] = useState<Interests | null>(null);
  const [error, setError] = useState<{ key: string; text: string } | null>(null);
  const lastKey = useRef('');
  const saver = useRef<SerialSaver<Interests> | null>(null);
  // 처음 값을 받으면 채우고, 그 뒤 다시 읽은 값(다른 프로세스가 고친 것)은 저장 중이 아닐 때만 바꾼다
  useEffect(() => {
    if (!saved.data || saver.current?.busy()) return;
    if (!value || JSON.stringify(value) !== JSON.stringify(saved.data)) setValue(saved.data);
  }, [saved.data]); // eslint-disable-line react-hooks/exhaustive-deps
  saver.current ??= serialSaver((v: Interests) => api.saveInterests(v), {
    done: (r, v) => {
      const got = r.interests ?? v; // 코어가 이름을 맞춰 저장한다(삼전 → 삼성전자)
      setValue(got);
      qc.setQueryData(qk.interests, got);
      void qc.invalidateQueries({ queryKey: qk.state });
    },
    fail: (e, _v, ok) => {
      if (ok) qc.setQueryData(qk.interests, ok);
      const back = qc.getQueryData<Interests>(qk.interests);
      if (back) setValue(back);
      setError({ key: lastKey.current, text: errorMessage(e) });
    },
  });
  const save = (next: Interests, key: string) => {
    setValue(next);
    lastKey.current = key;
    setError(null);
    saver.current!.save(next);
  };
  return { saved, value, save, error };
}
type InterestsSave = ReturnType<typeof useInterestsSave>;

function Muted() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.muted, queryFn: api.muted });
  const clear = useMutation({
    mutationFn: (id?: number) => (id === undefined ? api.unmuteAll() : api.unmuteOne(id)),
    onSuccess: async () => {
      await Promise.all([qc.invalidateQueries({ queryKey: qk.muted }), qc.invalidateQueries({ queryKey: ['briefing'] })]);
    },
  });
  const items = q.data?.items ?? [];
  if (!items.length) return null;
  return (
    <div className="srow" id="set-muted">
      <div className="l"><b>숨김</b>
        <span className="muted-list">{items.map((m) => (
          <span key={m.id} data-muted={m.id}><span className="num">{m.name} {stamp(m.until).slice(0, 5)}까지</span>
            <button type="button" className="linkish unmute-one" disabled={clear.isPending} onClick={() => clear.mutate(m.id)}>다시 보기</button></span>
        ))}</span>
        {clear.error ? <span className="err-t">{errorMessage(clear.error)}</span> : null}
      </div>
      {items.length > 1 && <div className="c"><button type="button" className="btn" id="set-unmute" disabled={clear.isPending} onClick={() => clear.mutate(undefined)}>모두 다시 보기</button></div>}
    </div>
  );
}

type BriefPatch = { time?: string; skip_closed?: boolean };

function BriefSection({ ints }: { ints: InterestsSave }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.briefSettings, queryFn: api.briefSettings });
  const [local, setLocal] = useState<BriefPatch>({}); // 저장을 기다리는 값(화면은 이것을 먼저 보인다)
  const [error, setError] = useState<{ keys: string[]; text: string } | null>(null);
  const [items, setItems] = useState<string | null>(null);
  const saver = useRef<SerialSaver<BriefPatch> | null>(null);
  const apply = (v: BriefPatch) => qc.setQueryData<{ time: string; skip_closed: boolean }>(qk.briefSettings,
    (old) => ({ ...(old ?? { time: '', skip_closed: true }), ...v }));
  saver.current ??= serialSaver((v: BriefPatch) => api.saveBriefSettings(v), {
    done: (_r, _v, ok) => {
      apply(ok);
      setLocal({});
      void qc.invalidateQueries({ queryKey: qk.briefings }); // 사이드바의 '다음 브리핑'
    },
    fail: (e, v, ok) => {
      if (ok) apply(ok);
      setLocal({});
      setError({ keys: Object.keys(v), text: errorMessage(e) });
    },
  }, (a, b) => ({ ...a, ...b }));
  const sumPick = useSummarizer(); // 요약 담당: 첫 설정의 AI 연결과 같은 줄·같은 저장
  const cq = useQuery({ queryKey: qk.collector, queryFn: api.collector, enabled: sumPick.value === 'mcp' });
  const cur = local.time ?? q.data?.time ?? '';
  const skip = local.skip_closed ?? q.data?.skip_closed ?? true;
  // 고르는 즉시 저장한다(화면은 바로 바뀌고, 실패하면 저장된 값으로 돌아가며 그 줄에 오류)
  const commit = (v: BriefPatch) => {
    setLocal((l) => ({ ...l, ...v }));
    setError(null);
    saver.current!.save(v);
  };
  const v = ints.value;
  const itemsText = items ?? (v ? String(v.briefing_items) : '');
  const commitItems = () => {
    if (!v) return;
    const raw = parseInt(itemsText, 10);
    setItems(null);
    if (Number.isNaN(raw)) return; // 숫자가 아니면 저장된 값으로 돌아간다
    const n = Math.min(30, Math.max(3, raw));
    if (n !== v.briefing_items) void ints.save({ ...v, briefing_items: n }, 'items');
  };
  const errOf = (key: string) => (error?.keys.includes(key) ? <span className="err-t" role="alert">{error.text}</span> : null);
  return (
    <section id="set-brief" aria-labelledby="h-brief">
      <h2 id="h-brief">브리핑</h2>
      {q.error ? <div className="pt-3"><ErrorNote error={q.error} onRetry={() => q.refetch()} /></div> : null}
      <div className="srow">
        <div className="l"><b>시각</b>{errOf('time')}</div>
        <div className="c">
          <TimePicker id="brief-time" label="브리핑 시각" value={cur} disabled={!q.data}
            onChange={(t) => { if (t && t !== cur) commit({ time: t }); }} />
        </div>
      </div>
      <div className="srow">
        <div className="l"><b>항목 수</b>{ints.error?.key === 'items'
          ? <span className="err-t" role="alert" id="items-err">{ints.error.text}</span> : <span>3–30</span>}</div>
        <div className="c">
          <input
            className="input num w-18 text-right" id="briefing_items" type="number" min={3} max={30} aria-label="항목 수"
            value={itemsText} disabled={!v} onChange={(e) => setItems(e.target.value)} onBlur={commitItems}
            onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
          />
        </div>
      </div>
      <div className="srow">
        <div className="l"><b>휴장일 건너뛰기</b>{errOf('skip_closed')}</div>
        <div className="c">
          <Switch checked={skip} disabled={!q.data} label="휴장일 건너뛰기"
            onChange={(on) => commit({ skip_closed: on })} />
        </div>
      </div>
      <SummarizerRow pick={sumPick} />
      {sumPick.value === 'mcp' && (
        <div className="srow">
          <div className="l"><b>수집기</b></div>
          <div className="c"><span className="num" id="collector-state">{cq.data ? collectorText(cq.data) : ''}</span></div>
        </div>
      )}
      {sumPick.value === 'mcp' && <ConnectRows />}
    </section>
  );
}

function InterestsSection({ ints }: { ints: InterestsSave }) {
  const { saved, value, save, error } = ints;
  return (
    <section id="set-interests" aria-labelledby="h-interests">
      <h2 id="h-interests">관심</h2>
      {saved.error ? <div className="pt-3"><ErrorNote error={saved.error} onRetry={() => saved.refetch()} /></div> : null}
      {value && INTEREST_FIELDS.map((f) => (
        <div className="srow-b" key={f.key} data-field={f.key}>
          <div className="l"><b>{f.label}</b>{error?.key === f.key && <span className="err-t" role="alert" data-err={f.key}>{error.text}</span>}</div>
          <div className={f.pick ? '' : 'mt-2 max-w-120'}>
            <InterestInput field={f} idPrefix="set" value={value}
              onChange={(v) => void save({ ...v, briefing_items: value.briefing_items }, f.key)} />
          </div>
        </div>
      ))}
      <Muted />
    </section>
  );
}

const THEMES: { v: Theme; label: string }[] = [{ v: 'system', label: '시스템' }, { v: 'light', label: '밝게' }, { v: 'dark', label: '어둡게' }];

function DisplaySection() {
  const [theme, setTheme] = useState<Theme>(loadTheme);
  return (
    <section id="set-display" aria-labelledby="h-display">
      <h2 id="h-display">화면</h2>
      <div className="srow">
        <div className="l"><b id="theme-l">테마</b></div>
        <div className="c">
          <div className="seg" id="theme" role="radiogroup" aria-labelledby="theme-l">
            {THEMES.map((t) => (
              <button key={t.v} type="button" role="radio" aria-checked={theme === t.v} data-v={t.v}
                onClick={() => { setTheme(t.v); saveTheme(t.v); }}>{t.label}</button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

export function SettingsView({ state, pipeline, sub }: { state: AppState; pipeline: Pipeline; sub: string | null }) {
  const [cur, setCur] = useState<string>(sub ?? 'telegram');
  const ints = useInterestsSave();
  const lockUntil = useRef(0); // 구역 이름을 눌러 옮겨 가는 동안에는 스크롤 위치로 다시 계산하지 않는다
  const pick = (id: string) => { lockUntil.current = Date.now() + 500; setCur(id); };
  useEffect(() => {
    if (!sub) return;
    pick(sub);
    document.getElementById(`set-${sub}`)?.scrollIntoView?.({ block: 'start' });
  }, [sub]);
  // 스크롤하면 지금 보는 구역을 왼쪽 목록에 표시한다.
  useEffect(() => {
    const main = document.querySelector('.main');
    if (!main) return;
    const on = () => {
      if (Date.now() < lockUntil.current) return;
      let id: string = SECTIONS[0].id;
      for (const s of SECTIONS) {
        const el = document.getElementById(`set-${s.id}`);
        if (el && el.getBoundingClientRect().top <= 140) id = s.id;
      }
      setCur(id);
    };
    main.addEventListener('scroll', on, { passive: true });
    return () => main.removeEventListener('scroll', on);
  }, []);
  return (
    <>
      <div className="topbar"><h1>설정</h1></div>
      <div className="set">
        <nav className="set-nav" aria-label="설정 구역">
          {SECTIONS.map((s) => (
            <a key={s.id} href={`#/settings/${s.id}`} aria-current={cur === s.id ? 'true' : undefined} onClick={() => pick(s.id)}>{s.label}</a>
          ))}
        </nav>
        <div>
          <TelegramSection state={state} />
          <AiSection />
          <BriefSection ints={ints} />
          <NotifySection />
          <InterestsSection ints={ints} />
          <DisplaySection />
          <section id="set-diagnostics" aria-labelledby="h-diag">
            <h2 id="h-diag">진단</h2>
            <Diagnostics pipeline={pipeline} />
          </section>
        </div>
      </div>
    </>
  );
}
