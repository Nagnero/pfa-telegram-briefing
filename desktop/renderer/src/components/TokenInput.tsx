// 종목·섹터 이름을 하나씩 넣는 입력칸. Enter·쉼표·칸 밖 클릭으로 넣는다.
// 빼기(바로 저장되는 설정에서 실수로 지우지 않게):
//   - 빈 칸에서 Backspace 한 번은 마지막 칩을 고르기만 하고(테두리), 한 번 더 누르면 뺀다. ←/→ 로 고를 칩을 옮기고 Delete 로 뺀다. 글자를 치거나 Esc 면 고르기 해제.
//   - 칩의 × 는 마우스용이다(Tab 순서에서 뺀다: 칩 40개를 Tab 으로 지나며 Enter·Space 로 잘못 지우지 않게).
//   - 뺀 직후 칸 옆에 '<이름> 되돌리기' 단추가 남는다(다음에 넣거나 빼면 사라진다). 칸 안 Ctrl+Z 도 같다.
import { useRef, useState, type KeyboardEvent } from 'react';
import { addTokens } from '../lib/format';

export function TokenInput({ id, value, onChange, placeholder, label }: {
  id: string; value: string[]; onChange: (v: string[]) => void; placeholder?: string; label: string;
}) {
  const [text, setText] = useState('');
  const [sel, setSel] = useState<number | null>(null);
  const [undo, setUndo] = useState<{ name: string; at: number } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const commit = (raw: string) => {
    setText('');
    if (!raw.trim()) return;
    const next = addTokens(value, raw);
    if (next.length !== value.length) { setUndo(null); onChange(next); }
  };
  const remove = (i: number) => {
    const name = value[i];
    if (name == null) return;
    setSel(null);
    setUndo({ name, at: i });
    onChange(value.filter((_, j) => j !== i));
  };
  const restore = () => {
    if (!undo) return;
    const next = [...value];
    if (!next.includes(undo.name)) next.splice(Math.min(undo.at, next.length), 0, undo.name);
    setUndo(null);
    onChange(next);
    inputRef.current?.focus();
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    // 한글 조합 중의 Enter 는 글자 확정이므로 넘긴다
    if (e.key === 'Enter' && !e.nativeEvent.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      if (sel != null) setSel(null);
      commit(text);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.code === 'KeyZ') && !text && undo) {
      e.preventDefault();
      restore();
      return;
    }
    if (text || !value.length) return;
    const last = value.length - 1;
    if (e.key === 'Backspace') {
      e.preventDefault();
      if (sel === last) remove(last); else if (sel != null) remove(sel); else setSel(last);
    } else if (e.key === 'Delete' && sel != null) {
      e.preventDefault();
      remove(sel);
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      setSel(sel == null ? last : Math.max(0, sel - 1));
    } else if (e.key === 'ArrowRight' && sel != null) {
      e.preventDefault();
      setSel(sel >= last ? null : sel + 1);
    } else if (e.key === 'Escape' && sel != null) {
      e.preventDefault();
      setSel(null);
    }
  };
  return (
    <div className="toks-wrap">
      <div className="toks" data-key={id} onClick={(e) => { if (e.target === e.currentTarget) inputRef.current?.focus(); }}>
        {value.map((v, i) => (
          <span className={`tok${sel === i ? ' sel' : ''}`} key={v} data-sel={sel === i ? '1' : undefined}>
            <span className="tok-t">{v}</span>
            <button type="button" tabIndex={-1} aria-label={`${v} 빼기`} onClick={() => remove(i)}>×</button>
          </span>
        ))}
        <input
          ref={inputRef} id={id} value={text} aria-label={label} autoComplete="off"
          placeholder={value.length ? '' : placeholder}
          onChange={(e) => {
            const v = e.target.value;
            if (sel != null) setSel(null);
            if (v.includes(',')) commit(v); else setText(v);
          }}
          onKeyDown={onKey}
          onBlur={() => { setSel(null); commit(text); }}
        />
      </div>
      {undo && (
        <button type="button" className="linkish tok-undo" data-undo={undo.name} onClick={restore}>{undo.name} 되돌리기</button>
      )}
    </div>
  );
}
