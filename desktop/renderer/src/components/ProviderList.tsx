// AI 연결 줄 목록(카드 대신 줄). full 이면 설정 화면용으로 '브리핑에 사용' 스위치, 기본 AI 고르기, 로그아웃을 더 보인다.
// 로그인은 이 PC 의 것을 그대로 쓴다(pc_login): 이미 로그인돼 있으면 로그인 단추 없이 바로 쓰고, PC 의 로그인을 푸는 로그아웃 단추는 두지 않는다.
// 설치는 앱 안에서 돈다: 누르면 그 줄에 진행 막대·설치 출력의 마지막 줄·걸린 시간이 보이고, 끝나면 저절로 다시 확인해 로그인 단추로 넘어간다.
// 로그인이 끝나면 연결 시험은 저절로 돈다. 시험 단추는 시험 전(모델을 바꾼 뒤)·실패 때만 보인다.
// 순서는 줄 순서로 드러나므로 첫 실행에서는 표시하지 않는다.
import { useState, type FormEvent } from 'react';
import type { LlmJob, Provider } from '../api/types';
import { fmtDate } from '../lib/format';
import { CUSTOM_MODEL, isRunning, jobError, modelOf, phaseOf } from '../lib/llm';
import { ConfirmDialog, CopyButton, ErrorNote, ExtLink, ProgressBar, Skeleton, Switch, useDelayed } from './basics';
import type { Llm } from './useLlm';

/** 걸린 시간 '0:42' */
const elapsed = (sec: number): string => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, '0')}`;

function statusLine(p: Provider, llm: Llm, login: LlmJob | null, install: LlmJob | null): { dot: string; text: string } {
  const phase = phaseOf(p);
  if (phase === 'missing') return isRunning(install) ? { dot: 'warn', text: '설치 중' } : { dot: 'off', text: '설치 안 됨' };
  if (phase === 'signin') return isRunning(login) ? { dot: 'warn', text: '로그인 중' } : { dot: 'off', text: '연결 안 됨' };
  if (llm.testing[p.id]) return { dot: 'off', text: '시험 중' };
  if (phase === 'ready') return { dot: '', text: '연결됨' }; // 시험 응답 시간은 쓸데없는 숫자라 보이지 않는다
  if (phase === 'failed') return { dot: 'err', text: '시험 실패' };
  return { dot: 'warn', text: '로그인됨 · 시험 전' };
}

function ModelPicker({ p, llm }: { p: Provider; llm: Llm }) {
  const cur = modelOf(p, llm.settings);
  const known = p.models.some((m) => m.id === cur);
  // 고를 목록이 없는 AI(계정에 따라 목록을 못 받는 경우)는 처음부터 직접 입력칸을 보인다.
  const [custom, setCustom] = useState((!known && !!cur) || (!p.models.length && !!p.custom_model_allowed));
  const [text, setText] = useState(known ? '' : cur);
  const commit = () => { const v = text.trim(); if (v && v !== cur) llm.setModel(p.id, v); };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <label className="t3 text-[12.5px]" htmlFor={`model-${p.id}`}>모델</label>
      <select
        id={`model-${p.id}`} className="sel" value={custom ? CUSTOM_MODEL : cur}
        onChange={(e) => {
          if (e.target.value === CUSTOM_MODEL) { setCustom(true); return; }
          setCustom(false);
          llm.setModel(p.id, e.target.value);
        }}
      >
        {p.models.map((m) => <option key={m.id} value={m.id}>{m.label || m.id}</option>)}
        {!p.models.length && !p.custom_model_allowed && <option value="">없음</option>}
        {p.custom_model_allowed && <option value={CUSTOM_MODEL}>직접 입력</option>}
      </select>
      {custom && (
        <input
          className="input mono max-w-64" value={text} aria-label={`${p.name} 모델 이름`}
          placeholder="모델 이름" spellCheck={false}
          onChange={(e) => setText(e.target.value)} onBlur={commit}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); commit(); } }}
        />
      )}
    </div>
  );
}

/** 로그인이 도는 동안: 브라우저 다시 열기, (claude) 브라우저가 보여 준 코드 넣기 */
function LoginPending({ p, job, llm }: { p: Provider; job: LlmJob; llm: Llm }) {
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!code.trim()) return;
    setBusy(true); setErr(null);
    const r = await llm.sendCode(p.id, code.trim());
    setBusy(false);
    if (r) setErr(r); else setCode('');
  };
  const msg = err || job.hint;
  return (
    <div className="flex flex-col gap-2" data-login="running">
      {job.code_input && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={submit} noValidate>
          <label className="t3 text-[12.5px]" htmlFor={`code-${p.id}`}>코드</label>
          <input
            className="input mono w-72 max-w-full" id={`code-${p.id}`} value={code} autoComplete="off" spellCheck={false}
            onChange={(e) => setCode(e.target.value)}
          />
          <button type="submit" className="btn btn-sm" disabled={!code.trim() || busy}>{busy ? '확인 중' : '확인'}</button>
        </form>
      )}
      {msg && <p className="hint err" role="alert">{msg}</p>}
    </div>
  );
}

function Row({ p, llm, isFirst, full, many }: { p: Provider; llm: Llm; isFirst: boolean; full: boolean; many: boolean }) {
  const phase = phaseOf(p);
  const login = llm.jobs[p.id]?.login ?? null;
  const install = llm.jobs[p.id]?.install ?? null;
  const st = statusLine(p, llm, login, install);
  const enabled = !!llm.settings?.enabled[p.id];
  const inst = p.install ?? {};
  const [askOut, setAskOut] = useState(false);
  const [outBusy, setOutBusy] = useState(false);
  const account = [
    p.account?.email, p.account?.method,
    fmtDate(p.login_expires_at) ? `만료 ${fmtDate(p.login_expires_at)}` : null,
  ].filter(Boolean).join(' · ');
  const signed = phase !== 'missing' && phase !== 'signin';
  const loggingIn = phase === 'signin' && isRunning(login);
  const installing = phase === 'missing' && isRunning(install);
  const jobErr = phase === 'missing' ? jobError(install) : phase === 'signin' ? jobError(login) : null;

  return (
    <div data-provider={p.id} data-phase={phase}>
      <div className="srow">
        <div className="l">
          <b>{p.name}</b>
          <span className="st-line"><span className={`dot ${st.dot}`} />{st.text}</span>
        </div>
        <div className="c">
          {full && many && isFirst && signed && <span className="tag">기본</span>}
          {full && many && !isFirst && signed && (
            <button type="button" className="btn btn-sm" onClick={() => llm.makeFirst(p.id)}>기본으로</button>
          )}
          {phase === 'missing' && !installing && (
            <>
              {inst.url && <ExtLink href={inst.url}>공식 안내</ExtLink>}
              <button type="button" className="btn" data-act="install" onClick={() => llm.install(p.id)}>설치</button>
            </>
          )}
          {phase === 'signin' && !loggingIn && (
            <button type="button" className="btn" data-act="login" onClick={() => llm.login(p.id)}>로그인</button>
          )}
          {installing && (
            <button type="button" className="btn" data-act="cancel-install" onClick={() => llm.cancelInstall(p.id)}>취소</button>
          )}
          {loggingIn && (
            <>
              {login?.url && <ExtLink href={login.url}>브라우저 열기</ExtLink>}
              <button type="button" className="btn" data-act="cancel-login" onClick={() => llm.cancelLogin(p.id)}>취소</button>
            </>
          )}
          {(phase === 'untested' || phase === 'failed') && !llm.testing[p.id] && (
            <button type="button" className="btn" data-act="test" onClick={() => llm.test(p.id)}>
              연결 시험
            </button>
          )}
          {full && signed && !p.pc_login && (
            <button type="button" className="btn" data-act="logout" onClick={() => setAskOut(true)}>로그아웃</button>
          )}
          {full && signed && (
            <label className="use-sw">
              <span className="t2 text-[13px]">브리핑에 사용</span>
              <Switch checked={enabled} onChange={(v) => llm.setEnabled(p.id, v)} label={`${p.name} 브리핑에 사용`} />
            </label>
          )}
        </div>
      </div>
      {(phase === 'missing' || signed || loggingIn || jobErr || p.status_error) && (
        <div className="srow-sub">
          {installing && install && (
            <div className="flex flex-col gap-2" data-install="running" role="status">
              <ProgressBar label={`${p.name} 설치`} />
              <span className="wait num">
                <span className="min-w-0 break-all" data-install-line>{install.line || '설치 시작'}</span>
                <span className="t3">{elapsed(install.seconds)}</span>
              </span>
            </div>
          )}
          {phase === 'missing' && !installing && inst.command && (
            <div className="cmd">설치 명령 <code>{inst.command}</code><CopyButton text={inst.command} label={`${p.name} 설치 명령`} /></div>
          )}
          {loggingIn && login && <LoginPending p={p} job={login} llm={llm} />}
          {jobErr && <ErrorNote error={jobErr} />}
          {phase === 'signin' && !loggingIn && !jobErr && p.status_error && <p className="t3">{p.status_error}</p>}
          {signed && <ModelPicker p={p} llm={llm} />}
          {signed && account && <span className="t3">{account}</span>}
          {phase === 'failed' && <ErrorNote error={p.test?.error || '응답을 받지 못했습니다.'} />}
        </div>
      )}
      {llm.saveErr?.id === p.id && <div className="srow-sub" data-save-err={p.id}><ErrorNote error={llm.saveErr.text} /></div>}
      {full && (
        <ConfirmDialog
          open={askOut} busy={outBusy} title={`${p.name} 로그아웃`} confirmLabel="로그아웃"
          onCancel={() => setAskOut(false)}
          onConfirm={async () => { setOutBusy(true); await llm.logout(p.id); setOutBusy(false); setAskOut(false); }}
        />
      )}
    </div>
  );
}

export function ProviderList({ llm, full = false }: { llm: Llm; full?: boolean }) {
  const slow = useDelayed(llm.loading);
  if (llm.loading) return slow ? <Skeleton rows={2} label="AI 확인 중" /> : null;
  if (llm.loadError) return <ErrorNote error={llm.loadError} onRetry={llm.reload} />;
  // 순서를 고를 일이 있을 때(로그인된 AI 가 둘 이상)만 '기본' 표시와 버튼을 보인다
  const signed = llm.providers.filter((p) => !['missing', 'signin'].includes(phaseOf(p)));
  const signedCount = signed.length;
  return (
    <div id="llm-rows" className="border-t border-line">
      {llm.providers.map((p) => <Row key={p.id} p={p} llm={llm} isFirst={p.id === signed[0]?.id} full={full} many={signedCount > 1} />)}
      {llm.error && <div className="mt-3"><ErrorNote error={llm.error} onRetry={llm.clearError} retryLabel="닫기" /></div>}
    </div>
  );
}
