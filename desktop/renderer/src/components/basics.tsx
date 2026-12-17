// 여러 화면이 함께 쓰는 작은 부품들.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { errorMessage } from '../api/client';

/** 오류 한 줄: 무슨 일인지 + 할 일(버튼). 화면당 하나만 쓴다. */
export function ErrorNote({ error, onRetry, retryLabel = '다시 시도', children }: {
  error: unknown; onRetry?: () => void; retryLabel?: string; children?: ReactNode;
}) {
  if (!error) return null;
  return (
    <div className="note note-err" role="alert">
      <p>{typeof error === 'string' ? error : errorMessage(error)}</p>
      {(onRetry || children) && (
        <div className="acts">
          {onRetry && <button type="button" className="btn btn-sm" onClick={onRetry}>{retryLabel}</button>}
          {children}
        </div>
      )}
    </div>
  );
}

export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    ta.remove();
    return ok;
  }
}

export function CopyButton({ text, label }: { text: string; label: string }) {
  const [state, setState] = useState<'idle' | 'ok' | 'fail'>('idle');
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  return (
    <button
      type="button" className="btn btn-sm" aria-label={`${label} 복사`}
      onClick={async () => {
        setState((await copyToClipboard(text)) ? 'ok' : 'fail');
        if (timer.current) clearTimeout(timer.current);
        timer.current = setTimeout(() => setState('idle'), 1500);
      }}
    >
      {state === 'ok' ? '복사됨' : state === 'fail' ? '복사 실패' : '복사'}
    </button>
  );
}

/** 바깥 링크: 앱 안에서 열리지 않고 평소 브라우저로 넘어간다(main.js 가 https 만 허용). */
export function ExtLink({ href, children, className = 'btn' }: { href: string; children: ReactNode; className?: string }) {
  return (
    <a className={className} href={href} target="_blank" rel="noopener noreferrer">
      {children} <i className="ico ico-ext" aria-hidden="true" />
    </a>
  );
}

/** 0.3초 안에 끝나는 로딩은 보이지 않게 한다. */
export function useDelayed(active: boolean, ms = 300): boolean {
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!active) { setShow(false); return; }
    const t = setTimeout(() => setShow(true), ms);
    return () => clearTimeout(t);
  }, [active, ms]);
  return show;
}

export function Skeleton({ rows = 2, label = '불러오는 중' }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={label}>
      {Array.from({ length: rows }, (_, i) => (
        <div className="skit" key={i}>
          <div className="sk t" /><div className="sk w9" /><div className="sk w4" />
        </div>
      ))}
    </div>
  );
}

/** 진행 막대. max 를 알면 채워지는 막대, 모르면(0·없음) 좌우로 움직이는 막대. */
export function ProgressBar({ value = 0, max = 0, label, id }: { value?: number; max?: number; label: string; id?: string }) {
  const known = max > 0;
  const now = Math.max(0, Math.min(max, value)); // 도는 중에 전체 수가 줄어도 max 를 넘지 않게
  const pct = known ? Math.round((now / max) * 100) : 0;
  return (
    <span className={known ? 'pbar' : 'pbar ind'} id={id} role="progressbar" aria-label={label}
      aria-valuemin={known ? 0 : undefined} aria-valuemax={known ? max : undefined} aria-valuenow={known ? now : undefined}>
      <i style={known ? { width: `${pct}%` } : undefined} />
    </span>
  );
}

export function Switch({ checked, onChange, label, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean;
}) {
  return (
    <button
      type="button" role="switch" className="sw" aria-checked={checked} aria-label={label}
      disabled={disabled} onClick={() => onChange(!checked)}
    />
  );
}

export function ConfirmDialog({ open, title, body, confirmLabel, busy, error, onConfirm, onCancel }: {
  open: boolean; title: string; body?: string; confirmLabel: string; busy?: boolean; error?: unknown;
  onConfirm: () => void; onCancel: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} className="dlg" aria-labelledby="dlg-title" onCancel={(e) => { e.preventDefault(); onCancel(); }}>
      <h2 id="dlg-title">{title}</h2>
      {body && <p>{body}</p>}
      {error ? <p className="hint err" role="alert">{errorMessage(error)}</p> : null}
      <div className="acts">
        <button type="button" className="btn" onClick={onCancel} disabled={busy}>취소</button>
        <button type="button" className="btn btn-pri" onClick={onConfirm} disabled={busy}>{busy ? '처리 중' : confirmLabel}</button>
      </div>
    </dialog>
  );
}
