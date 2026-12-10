// 텔레그램 키 받기: 할 일 3줄과 입력칸을 한 화면에. 치는 동안 형식을 검사하고,
// my.telegram.org 결과 페이지를 통째로 붙여 넣으면 두 값을 찾아 채운다.
import { useEffect, useState, type ClipboardEvent, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import { CopyButton, ErrorNote, ExtLink } from '../components/basics';
import { checkHash, checkId, extractKeys, looksLikePageText, type FieldCheck } from '../lib/keys';

const DESCRIPTION = 'Personal tool that reads my subscribed Telegram channels and makes a daily summary for myself only.';

function hintClass(c: FieldCheck): string {
  return c.tone === 'ok' ? 'hint ok' : c.tone === 'err' ? 'hint err' : 'hint';
}

export function KeyStep({ hasKeys, onSaved, onBack }: { hasKeys: boolean; onSaved: () => void; onBack?: () => void }) {
  const qc = useQueryClient();
  const [id, setId] = useState('');
  const [hash, setHash] = useState('');
  const [pasteMsg, setPasteMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [help, setHelp] = useState(false);
  const [left, setLeft] = useState({ id: false, hash: false }); // 칸을 떠났나(짧은 값은 그때만 오류)
  // 저장된 api_id 는 칸에 채워 둔다(비밀이 아니다). 키가 거절됐을 때 무엇을 넣었는지 볼 수 있게. api_hash 는 다시 받는다
  useEffect(() => {
    if (!hasKeys) return;
    let live = true;
    api.keys().then((k) => { if (live && k.api_id) setId((cur) => cur || k.api_id!); }).catch(() => {});
    return () => { live = false; };
  }, [hasKeys]);
  const idCheck = checkId(id, left.id);
  const hashCheck = checkHash(hash, left.hash);

  const save = useMutation({
    mutationFn: () => api.saveKeys(id.trim(), hash.trim()),
    onSuccess: async () => {
      setHash('');
      await qc.invalidateQueries({ queryKey: qk.state });
      onSaved();
    },
  });

  const fillFrom = (text: string): boolean => {
    const k = extractKeys(text);
    if (k.apiId) setId(k.apiId);
    if (k.apiHash) setHash(k.apiHash);
    if (k.apiId && k.apiHash) setPasteMsg({ ok: true, text: '두 값 채움' });
    else if (k.apiId) setPasteMsg({ ok: false, text: 'api_id만 찾음' });
    else if (k.apiHash) setPasteMsg({ ok: false, text: 'api_hash만 찾음' });
    else setPasteMsg({ ok: false, text: 'api_id·api_hash 없음' });
    return !!(k.apiId || k.apiHash);
  };
  // 값 한 개가 아니라 페이지 조각을 칸에 붙여 넣으면 두 값을 찾아 나눠 넣는다.
  const onFieldPaste = (e: ClipboardEvent<HTMLInputElement>) => {
    const text = e.clipboardData.getData('text');
    if (!looksLikePageText(text)) return;
    e.preventDefault();
    fillFrom(text);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (idCheck.ok && hashCheck.ok && !save.isPending) save.mutate();
  };

  return (
    <>
      <h1 tabIndex={-1}>텔레그램 키 받기</h1>

      <form className="contents" onSubmit={submit} noValidate id="keys-form">
        <div className="ob-cols">
          <ol className="todo">
            <li><div>
              <p><strong>my.telegram.org 로그인</strong></p>
              <ExtLink href="https://my.telegram.org">my.telegram.org 열기</ExtLink>
            </div></li>
            <li><div>
              <p><strong>API development tools에서 앱 만들기</strong></p>
              <table className="copyt">
                <tbody>
                  <tr><td>App title</td><td className="mono">PFA Reader</td><td><CopyButton text="PFA Reader" label="App title" /></td></tr>
                  <tr><td>Short name</td><td className="mono">pfareader</td><td><CopyButton text="pfareader" label="Short name" /></td></tr>
                  <tr><td>Platform</td><td>Desktop</td><td /></tr>
                </tbody>
              </table>
            </div></li>
            <li><div>
              <p><strong>api_id, api_hash 붙여 넣기</strong></p>
            </div></li>
          </ol>

          <div className="pane">
            <div className="field">
              <textarea
                className="paste" id="paste-all" rows={2} value="" aria-label="결과 페이지 통째로 붙여 넣기"
                placeholder="결과 페이지 전체 붙여 넣기"
                onChange={() => { /* 붙여 넣기만 받는다 */ }}
                onPaste={(e) => { e.preventDefault(); fillFrom(e.clipboardData.getData('text')); }}
              />
              {pasteMsg && <span id="paste-msg" className={pasteMsg.ok ? 'hint ok' : pasteMsg.text.endsWith('없음') ? 'hint err' : 'hint'} role="status">{pasteMsg.text}</span>}
            </div>
            <div className="field">
              <label htmlFor="api_id">api_id</label>
              <input
                className="input mono" id="api_id" name="api_id" inputMode="numeric" autoComplete="off" spellCheck={false}
                value={id} onChange={(e) => setId(e.target.value)} onPaste={onFieldPaste}
                onFocus={() => setLeft((l) => ({ ...l, id: false }))} onBlur={() => setLeft((l) => ({ ...l, id: true }))}
                aria-invalid={idCheck.tone === 'err'} aria-describedby="api_id-msg"
              />
              <span className={hintClass(idCheck)} id="api_id-msg">{idCheck.msg}</span>
            </div>
            <div className="field">
              <label htmlFor="api_hash">api_hash</label>
              <input
                className="input mono" id="api_hash" name="api_hash" autoComplete="off" spellCheck={false}
                value={hash} onChange={(e) => setHash(e.target.value)} onPaste={onFieldPaste}
                onFocus={() => setLeft((l) => ({ ...l, hash: false }))} onBlur={() => setLeft((l) => ({ ...l, hash: true }))}
                aria-invalid={hashCheck.tone === 'err'} aria-describedby="api_hash-msg"
              />
              <span className={hintClass(hashCheck)} id="api_hash-msg">{hashCheck.msg}</span>
            </div>
            {hasKeys && <p className="hint" id="keys-saved">저장된 키 있음</p>}
            {save.error ? <ErrorNote error={save.error} /> : null}
          </div>
        </div>

        {help && (
          <ul className="help" id="key-help">
            <li>확인 코드: 텔레그램 앱의 "Telegram" 대화방</li>
            <li>전화번호: +821012345678 형식</li>
            <li>App title·Short name에 Telegram 금지</li>
            <li>URL: 비움</li>
            <li className="flex flex-wrap items-center gap-2">
              Description: <span className="mono">{DESCRIPTION}</span>
              <CopyButton text={DESCRIPTION} label="Description" />
            </li>
          </ul>
        )}

        <div className="ob-foot">
          <button type="button" className="link" aria-expanded={help} aria-controls="key-help" onClick={() => setHelp((v) => !v)}>막혔을 때</button>
          <span className="sp" />
          {onBack && <button type="button" className="btn" onClick={onBack}>QR 로그인으로</button>}
          <button type="submit" className="btn btn-pri btn-lg" id="keys-submit" disabled={!idCheck.ok || !hashCheck.ok || save.isPending}>
            {save.isPending ? '저장 중' : '저장하고 QR 로그인'}
          </button>
        </div>
      </form>
    </>
  );
}
