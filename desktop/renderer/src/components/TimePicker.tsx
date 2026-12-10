// 시각 고르기. 브라우저 기본 시각 칸(오전/오후 + 스크롤 선택 창) 대신 앱 모양으로:
// '07:00' 단추를 누르면 시(00–23) 칸과 분(00·15·30·45) 칸이 열린다. 시를 고르면 화면에만 두고, 분을 고르거나 칸이 닫힐 때(Esc·바깥 클릭) 한 번 onChange.
// (시를 누르는 순간 저장하면 분을 고르기 전 값으로 다음 브리핑 시각이 바뀌고, 지금 시각과 겹치면 원치 않는 브리핑이 돌 수 있다)
// 키보드: 단추에서 ↑↓ 15분씩, PageUp/PageDown 1시간씩, Enter·Space·Alt+↓ 로 열기. 열리면 지금 시에 초점, 화살표로 옮기고 Enter 로 시를 고르면
// 분 칸(지금 분)으로 초점이 옮겨 가고, 분에서 Enter 로 저장·닫기. Esc 로 닫기.
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';

export const STEP = 15;
const pad = (n: number) => String(n).padStart(2, '0');
const HOURS = Array.from({ length: 24 }, (_, i) => i);
const MINUTES = Array.from({ length: 60 / STEP }, (_, i) => i * STEP);

export function parseHm(v: string): { h: number; m: number } | null {
  const x = /^(\d{2}):(\d{2})$/.exec(v);
  if (!x) return null;
  const h = Number(x[1]);
  const m = Number(x[2]);
  return h < 24 && m < 60 ? { h, m } : null;
}

export function fmtHm(h: number, m: number): string {
  return `${pad(h)}:${pad(m)}`;
}

/** 분 단위로 옮기기. 15분 칸에 안 맞는 값(06:05)은 먼저 가까운 칸으로(위 06:15, 아래 06:00). 자정을 넘으면 돈다. */
export function stepHm(v: string, delta: number): string {
  const p = parseHm(v) ?? { h: 7, m: 0 };
  let t = p.h * 60 + p.m;
  if (Math.abs(delta) === STEP && t % STEP) t = delta > 0 ? Math.ceil(t / STEP) * STEP : Math.floor(t / STEP) * STEP;
  else t += delta;
  t = ((t % 1440) + 1440) % 1440;
  return fmtHm(Math.floor(t / 60), t % 60);
}

export function TimePicker({ id, value, onChange, disabled, label }: {
  id: string; value: string; onChange: (v: string) => void; disabled?: boolean; label: string;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraftState] = useState<string | null>(null); // 시만 고르고 아직 저장하지 않은 값
  const draftRef = useRef<string | null>(null);
  const setDraft = (v: string | null) => { draftRef.current = v; setDraftState(v); };
  const wrap = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const shown = draft ?? value;
  const cur = parseHm(shown);
  const valueRef = useRef(value);
  valueRef.current = value;
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  /** 닫으면서 고르다 만 시를 한 번 저장한다 */
  const settle = () => {
    const d = draftRef.current;
    setDraft(null);
    if (d && d !== valueRef.current) onChangeRef.current(d);
  };

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) { settle(); setOpen(false); } };
    document.addEventListener('mousedown', away);
    // 열리면 지금 고른 시에 초점(선택자 목록 하나로 찾으면 문서 순서상 00 이 먼저 잡힌다)
    requestAnimationFrame(() => (wrap.current?.querySelector<HTMLButtonElement>('[data-h][aria-selected="true"]') ?? wrap.current?.querySelector<HTMLButtonElement>('[data-h]'))?.focus());
    return () => document.removeEventListener('mousedown', away);
  }, [open]);

  const close = () => { settle(); setOpen(false); btn.current?.focus(); };
  const pickHour = (h: number) => {
    setDraft(fmtHm(h, cur?.m ?? 0));
    // 다음은 분: 지금 분 칸으로 초점을 옮긴다(키보드로 Enter 한 번 더면 저장)
    requestAnimationFrame(() => (wrap.current?.querySelector<HTMLButtonElement>('[data-m][aria-selected="true"]') ?? wrap.current?.querySelector<HTMLButtonElement>('[data-m]'))?.focus());
  };
  const pickMinute = (m: number) => {
    const v = fmtHm(cur?.h ?? 7, m);
    setDraft(null);
    if (v !== value) onChange(v);
    setOpen(false); btn.current?.focus();
  };

  const onBtnKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    const d = { ArrowUp: STEP, ArrowDown: -STEP, PageUp: 60, PageDown: -60 }[e.key];
    if (e.altKey && e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); return; }
    if (d !== undefined && !disabled) { e.preventDefault(); onChange(stepHm(value, d)); }
  };
  // 열린 칸 안에서 화살표로 옮긴다(시 칸은 6열)
  const onGridKey = (e: KeyboardEvent<HTMLDivElement>, cols: number) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
    const d = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols }[e.key];
    if (d === undefined) return;
    const cells = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('button'));
    const i = cells.indexOf(document.activeElement as HTMLButtonElement);
    const next = cells[Math.min(cells.length - 1, Math.max(0, i + d))];
    if (next) { e.preventDefault(); next.focus(); }
  };

  return (
    <div className="tp" ref={wrap}>
      <button
        ref={btn} type="button" className="tp-btn" id={id} aria-label={`${label} ${shown}`} aria-haspopup="dialog" aria-expanded={open}
        disabled={disabled} onClick={() => { if (open) settle(); setOpen((o) => !o); }} onKeyDown={onBtnKey}
      >
        {shown || '--:--'}
      </button>
      {open && (
        <div className="tp-pop" role="dialog" aria-label={label} onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } }}>
          <div className="tp-h">시</div>
          <div className="tp-grid" role="listbox" aria-label="시" onKeyDown={(e) => onGridKey(e, 6)}>
            {HOURS.map((h) => (
              <button key={h} type="button" role="option" className="tp-cell" data-h={h} aria-selected={cur?.h === h}
                onClick={() => pickHour(h)}>{pad(h)}</button>
            ))}
          </div>
          <div className="tp-h mt-3">분</div>
          <div className="tp-row" role="listbox" aria-label="분" onKeyDown={(e) => onGridKey(e, MINUTES.length)}>
            {MINUTES.map((m) => (
              <button key={m} type="button" role="option" className="tp-cell" data-m={m} aria-selected={cur?.m === m}
                onClick={() => pickMinute(m)}>{pad(m)}</button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
