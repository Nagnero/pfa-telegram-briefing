// 텔레그램 키 두 값의 형식 검사와, 통째로 붙여 넣은 글에서 두 값을 찾아내는 일.
// 서버(server.py validate_keys)와 같은 기준: api_id 는 숫자 4~12자리, api_hash 는 16진수 32자.
// 치는 동안 자릿수·글자 수를 보이지 않는다. 형식이 틀렸을 때만 오류(숫자 아님, 너무 김, 16진수 아님, 칸을 떠났는데 짧음).

export type Tone = 'none' | 'info' | 'ok' | 'err';
export interface FieldCheck {
  ok: boolean;
  tone: Tone;
  msg: string;
}

/** done: 칸을 떠났다(짧은 값도 오류로) */
export function checkId(raw: string, done = false): FieldCheck {
  const v = raw.trim();
  if (!v) return { ok: false, tone: 'none', msg: '' };
  if (!/^\d+$/.test(v)) return { ok: false, tone: 'err', msg: '숫자만' };
  if (v.length > 12) return { ok: false, tone: 'err', msg: '12자리 초과' };
  if (v.length < 4) return done ? { ok: false, tone: 'err', msg: '4자리 미만' } : { ok: false, tone: 'none', msg: '' };
  return { ok: true, tone: 'ok', msg: '형식 맞음' };
}

export function checkHash(raw: string, done = false): FieldCheck {
  const v = raw.trim();
  if (!v) return { ok: false, tone: 'none', msg: '' };
  if (!/^[0-9a-fA-F]+$/.test(v)) return { ok: false, tone: 'err', msg: '0~9, a~f만' };
  if (v.length > 32) return { ok: false, tone: 'err', msg: '32자 초과' };
  if (v.length < 32) return done ? { ok: false, tone: 'err', msg: '32자 미만' } : { ok: false, tone: 'none', msg: '' };
  return { ok: true, tone: 'ok', msg: '형식 맞음' };
}

export interface ExtractedKeys {
  apiId: string | null;
  apiHash: string | null;
}

const HASH_LABELED = /api[_\s-]?hash[^0-9a-zA-Z]{0,40}([0-9a-fA-F]{32})(?![0-9a-zA-Z])/i;
const HASH_BARE = /(?<![0-9a-zA-Z])[0-9a-fA-F]{32}(?![0-9a-zA-Z])/;
const ID_LABELED = /api[_\s-]?id[^0-9a-zA-Z]{0,40}(\d{4,12})(?!\d)/i;
// 전화번호(+82…), 주소(149.154.167.40:443)의 숫자는 건너뛴다.
const ID_BARE = /(?<![\d+.:\-])\d{7,10}(?![\d.:\-])/g;

/** my.telegram.org 결과 페이지를 통째로 복사한 글에서 api_id 와 api_hash 를 찾는다. 못 찾은 값은 null. */
export function extractKeys(text: string): ExtractedKeys {
  const src = String(text ?? '');
  const hashM = HASH_LABELED.exec(src) ?? HASH_BARE.exec(src);
  const apiHash = hashM ? (hashM[1] ?? hashM[0]).toLowerCase() : null;

  let apiId: string | null = ID_LABELED.exec(src)?.[1] ?? null;
  if (!apiId) {
    const rest = apiHash ? src.replace(new RegExp(apiHash, 'ig'), ' ') : src;
    const cands = rest.match(ID_BARE) ?? [];
    if (cands.length === 1) apiId = cands[0] ?? null; // 후보가 여럿이면 짐작하지 않는다
  }
  return { apiId, apiHash };
}

/** 한 칸에 붙여 넣은 글이 '값 하나'가 아니라 페이지 조각처럼 보이는가 */
export function looksLikePageText(text: string): boolean {
  const t = text.trim();
  return t.length > 40 || /\s/.test(t);
}
