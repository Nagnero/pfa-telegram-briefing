// QR 로그인. 로그인되면 저절로 다음으로 넘어간다. 2단계 인증 비밀번호와 전화번호 로그인(QR을 못 찍을 때)도 여기서 한다.
// QrLogin 은 첫 실행(QrStep)과 앱 안의 다시 로그인 대화 상자(Shell)가 같이 쓴다.
// 빠져나갈 길: 2단계 인증 화면에 'QR 다시'(+ 첫 실행이면 '키 다시 넣기'), 전화번호 코드 단계에 '코드 다시 받기'·'번호 바꾸기'.
// 전화번호 칸을 닫으면 멈췄던 QR 을 다시 만든다. 오류·전화번호 로그인 중에는 QR 스캔 안내(1~3)를 숨긴다.
// 첫 실행 제목은 지금 하는 일: 'QR 로그인' / '2단계 인증' / '전화번호 로그인'.
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError, api, errorMessage, qk } from '../api/client';
import type { AppState } from '../api/types';
import { ErrorNote } from '../components/basics';
import { meName } from '../lib/format';

type Phase = 'starting' | 'waiting' | 'password' | 'phone' | 'error' | 'done';

function useQrLogin(enabled: boolean, onDone: () => void) {
  const [phase, setPhase] = useState<Phase>('starting');
  const [qr, setQr] = useState<string | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hint, setHint] = useState<string | null>(null); // 2단계 인증 비밀번호 힌트
  const ttl = useRef(30);
  const gen = useRef(0); // 화면을 떠났거나 다시 시작한 뒤 도착한 응답은 버린다
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  const start = useCallback(async () => {
    const my = ++gen.current;
    setPhase('starting'); setError(null); setQr(null); setLeft(null);
    try {
      const r = await api.qrStart();
      if (my !== gen.current) return;
      ttl.current = r.expires_in || 30;
      setQr(r.qr_png); setLeft(r.expires_in || null); setPhase('waiting');
    } catch (e) {
      if (my !== gen.current) return;
      if (e instanceof ApiError && e.status === 409) { setPhase('done'); doneRef.current(); return; } // 이미 로그인됨
      setError(errorMessage(e)); setPhase('error');
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    void start();
    return () => { gen.current++; };
  }, [enabled, start]);

  // 2초마다 상태 확인. 코드가 만료되면 서버가 새 코드를 만들어 같은 응답에 실어 준다.
  useEffect(() => {
    if (phase !== 'waiting') return;
    const my = gen.current;
    const t = setInterval(async () => {
      try {
        const r = await api.qrStatus();
        if (my !== gen.current) return;
        if (r.status === 'done') { setPhase('done'); doneRef.current(); }
        else if (r.status === 'need_password') { setHint(r.hint ?? null); setPhase('password'); }
        else if (r.status === 'expired') void start();
        else if (r.qr_png) setQr((old) => { if (old !== r.qr_png) setLeft(ttl.current); return r.qr_png; });
      } catch (e) {
        if (my !== gen.current) return;
        setError(errorMessage(e)); setPhase('error');
      }
    }, 2000);
    return () => clearInterval(t);
  }, [phase, start]);

  useEffect(() => {
    if (phase !== 'waiting') return;
    const t = setInterval(() => setLeft((n) => (n == null ? n : Math.max(0, n - 1))), 1000);
    return () => clearInterval(t);
  }, [phase]);

  return { phase, setPhase, qr, left, error, hint, setHint, start, stop: () => { gen.current++; } };
}

function PasswordForm({ onDone, hint, children }: { onDone: () => void; hint?: string | null; children?: ReactNode }) {
  const [pw, setPw] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!pw) { setError('비밀번호 입력'); return; }
    setBusy(true); setError(null);
    try {
      await api.loginPassword(pw);
      setPw('');
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally { setBusy(false); }
  };
  return (
    <form className="pane max-w-90" onSubmit={submit} noValidate id="pw-form">
      <h2>2단계 인증 비밀번호</h2>
      <div className="field">
        <label htmlFor="password">비밀번호</label>
        <input className="input" id="password" type="password" autoComplete="current-password" autoFocus value={pw} onChange={(e) => setPw(e.target.value)} />
        {error ? <span className="hint err" role="alert">{error}</span> : hint ? <span className="hint" id="pw-hint">힌트 {hint}</span> : null}
      </div>
      <div className="flex gap-2 flex-wrap">
        <button type="submit" className="btn btn-pri" disabled={busy}>{busy ? '확인 중' : '확인'}</button>
        {children}
      </div>
    </form>
  );
}

function PhoneForm({ onStarted, onNeedPassword, onDone }: { onStarted: () => void; onNeedPassword: (hint: string | null) => void; onDone: () => void }) {
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sendPhone = async (e?: FormEvent) => {
    e?.preventDefault();
    if (phone.replace(/\D/g, '').length < 8) { setError('번호가 짧음'); return; }
    setBusy(true); setError(null);
    try {
      await api.phoneStart(phone.trim());
      onStarted(); // 전화번호로 로그인하는 동안 QR 확인을 멈춘다
      setSent(true); setCode('');
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(false); }
  };
  const sendCode = async (e: FormEvent) => {
    e.preventDefault();
    const digits = code.replace(/\D/g, '');
    if (digits.length < 4) { setError('코드 입력'); return; }
    setBusy(true); setError(null);
    try {
      const r = await api.phoneCode(digits);
      if (r?.need_password) onNeedPassword(r.hint ?? null); else onDone();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(false); }
  };
  return !sent ? (
    <form className="mt-3 flex flex-col gap-2 max-w-90" onSubmit={sendPhone} noValidate id="phone-form">
      <div className="field">
        <label htmlFor="phone">휴대폰 번호</label>
        <input className="input" id="phone" type="tel" autoComplete="tel" placeholder="010-1234-5678" value={phone} onChange={(e) => setPhone(e.target.value)} />
        {error && <span className="hint err" role="alert">{error}</span>}
      </div>
      <button type="submit" className="btn self-start" disabled={busy}>{busy ? '보내는 중' : '확인 코드 받기'}</button>
    </form>
  ) : (
    <form className="mt-3 flex flex-col gap-2 max-w-90" onSubmit={sendCode} noValidate id="code-form">
      <div className="field">
        <label htmlFor="code">텔레그램 앱으로 온 코드</label>
        <input className="input num" id="code" inputMode="numeric" autoComplete="one-time-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)} />
        {error && <span className="hint err" role="alert">{error}</span>}
      </div>
      <div className="flex gap-2 flex-wrap">
        <button type="submit" className="btn" disabled={busy}>{busy ? '확인 중' : '로그인'}</button>
        <button type="button" className="btn" id="code-again" disabled={busy} onClick={() => void sendPhone()}>코드 다시 받기</button>
        <button type="button" className="btn" id="phone-change" disabled={busy} onClick={() => { setSent(false); setCode(''); setError(null); }}>번호 바꾸기</button>
      </div>
    </form>
  );
}

/** QR·전화번호·2단계 비밀번호 로그인 본문. onEditKeys 가 있으면(첫 실행) 키 다시 넣기 단추를 둔다. */
export function QrLogin({ onDone, onEditKeys, heading }: { onDone: () => void; onEditKeys?: () => void; heading?: boolean }) {
  const [showPhone, setShowPhone] = useState(false);
  const login = useQrLogin(true, onDone);
  const keyErr = login.phase === 'error' && /API 키|api_id|api_hash/.test(login.error ?? '');
  const title = login.phase === 'password' ? '2단계 인증' : login.phase === 'phone' ? '전화번호 로그인' : 'QR 로그인';
  const h = heading ? <h1 tabIndex={-1} id="login-title">{title}</h1> : null;
  const qrAgain = () => { setShowPhone(false); void login.start(); };
  if (login.phase === 'password') {
    return (
      <>
        {h}
        <div className="mt-7">
          <PasswordForm onDone={onDone} hint={login.hint}>
            <button type="button" className="btn" id="pw-qr-again" onClick={qrAgain}>QR 다시</button>
            {onEditKeys && <button type="button" className="btn" id="pw-keys-again" onClick={onEditKeys}>키 다시 넣기</button>}
          </PasswordForm>
        </div>
      </>
    );
  }
  const togglePhone = () => {
    // 전화번호 로그인 중에 칸을 닫으면 멈춘 QR 을 다시 만든다
    if (showPhone && login.phase === 'phone') { qrAgain(); return; }
    setShowPhone((v) => !v);
  };
  const guide = login.phase !== 'error' && login.phase !== 'phone';
  return (
    <>
      {h}
      <div className="qr-wrap">
        <div>
          <div className="qr" id="qr-box">
            {login.qr && login.phase === 'waiting'
              ? <img src={login.qr} alt="텔레그램 로그인 QR 코드" />
              : <span>{login.phase === 'error' ? '만들지 못함' : login.phase === 'phone' ? '전화번호로 로그인 중' : '만드는 중'}</span>}
          </div>
          {login.phase === 'waiting' && (
            <div className="wait mt-4" role="status">
              <span className="num">{login.left != null && login.left > 0 ? `${login.left}초 뒤 새 코드` : '새 코드 받는 중'}</span>
            </div>
          )}
        </div>
        <div>
          {guide && (
            <ol className="todo" id="qr-guide">
              <li><p>휴대폰 텔레그램 <strong>설정</strong></p></li>
              <li><p><strong>기기</strong> &gt; <strong>데스크톱 기기 연결</strong></p></li>
              <li><p>왼쪽 QR 코드 스캔</p></li>
            </ol>
          )}
          {login.phase === 'error' && (
            <div className="mt-4" id="qr-err">
              {keyErr && onEditKeys
                ? <ErrorNote error={login.error}><button type="button" className="btn btn-sm btn-pri" onClick={onEditKeys}>키 다시 넣기</button></ErrorNote>
                : <ErrorNote error={login.error} onRetry={login.start} />}
            </div>
          )}
          {!keyErr && <div className="mt-4">
            <button type="button" className="link text-[13px]" aria-expanded={showPhone} onClick={togglePhone}>
              {login.phase === 'phone' && showPhone ? 'QR 로그인으로' : '전화번호로 로그인'}
            </button>
            {showPhone && (
              <PhoneForm
                onStarted={() => { login.stop(); login.setPhase('phone'); }}
                onNeedPassword={(hint) => { login.setHint(hint); login.setPhase('password'); }}
                onDone={onDone}
              />
            )}
          </div>}
        </div>
      </div>
      {onEditKeys && login.phase !== 'error' && (
        <div className="ob-foot">
          <button type="button" className="btn" id="keys-again" onClick={onEditKeys}>키 다시 넣기</button>
        </div>
      )}
    </>
  );
}

export function QrStep({ state, onEditKeys, onContinue, canContinue }: {
  state: AppState; onEditKeys: () => void; onContinue: () => void; canContinue: boolean;
}) {
  const qc = useQueryClient();
  const finished = useCallback(async () => {
    await qc.invalidateQueries({ queryKey: qk.state });
    onContinue();
  }, [qc, onContinue]);

  if (state.logged_in) {
    return (
      <>
        <h1 tabIndex={-1}>텔레그램 연결됨</h1>
        <p className="lead" id="login-done">{meName(state.me)}</p>
        <div className="ob-foot">
          <span className="sp" />
          {canContinue && <button type="button" className="btn btn-pri btn-lg" onClick={onContinue}>계속</button>}
        </div>
      </>
    );
  }
  return (
    <>
      <QrLogin onDone={finished} onEditKeys={onEditKeys} heading />
    </>
  );
}
