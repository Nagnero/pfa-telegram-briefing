import { describe, expect, it } from 'vitest';
import { checkHash, checkId, extractKeys, looksLikePageText } from './keys';

const HASH = '0123456789abcdef0123456789abcdef';

describe('checkId', () => {
  it('빈 칸은 아무 말도 하지 않는다', () => expect(checkId('  ')).toEqual({ ok: false, tone: 'none', msg: '' }));
  it('숫자가 아니면 오류', () => {
    const r = checkId('12ab');
    expect(r.ok).toBe(false); expect(r.tone).toBe('err'); expect(r.msg).toMatch(/숫자만/);
  });
  it('치는 중(짧음)은 아무것도 보이지 않고(자릿수 없음), 칸을 떠나면 오류', () => {
    expect(checkId('12')).toEqual({ ok: false, tone: 'none', msg: '' });
    expect(checkId('12', true)).toEqual({ ok: false, tone: 'err', msg: '4자리 미만' });
  });
  it('서버와 같은 상한(12자리)', () => {
    expect(checkId('123456789012').ok).toBe(true);
    expect(checkId('1234567890123')).toEqual({ ok: false, tone: 'err', msg: '12자리 초과' });
  });
  it('앞뒤 공백은 봐준다', () => expect(checkId(' 12345678 ')).toMatchObject({ ok: true, tone: 'ok' }));
});

describe('checkHash', () => {
  it('16진수가 아니면 오류', () => expect(checkHash('xyz!').msg).toMatch(/0~9.*a~f/));
  it('치는 중에는 글자 수를 보이지 않고, 칸을 떠나면 짧다는 오류', () => {
    expect(checkHash('9f2c41d07ab3')).toEqual({ ok: false, tone: 'none', msg: '' });
    expect(checkHash('9f2c41d07ab3', true)).toEqual({ ok: false, tone: 'err', msg: '32자 미만' });
  });
  it('32자를 넘으면 오류(글자 수 없이)', () => expect(checkHash(HASH + 'a')).toEqual({ ok: false, tone: 'err', msg: '32자 초과' }));
  it('대문자도 맞는 형식', () => expect(checkHash(HASH.toUpperCase()).ok).toBe(true));
});

describe('extractKeys', () => {
  it('my.telegram.org 결과 페이지 모양에서 두 값을 찾는다', () => {
    const page = `App configuration
App api_id:
24817395
App api_hash:
${HASH}
App title:
PFA Reader
Short name:
pfareader
Available MTProto servers
Test configuration:
149.154.167.40:443
DC 2
Production configuration:
149.154.167.50:443
Public keys:
-----BEGIN RSA PUBLIC KEY-----
MIIBCgKCAQEAyMEdY1aR+sCR3ZSJrtztKTKqigvO/vBfqACJLZtS7QMgCGXJ6XIR
-----END RSA PUBLIC KEY-----`;
    expect(extractKeys(page)).toEqual({ apiId: '24817395', apiHash: HASH });
  });
  it('이름표 없이 한 줄에 붙여도 찾는다', () => {
    expect(extractKeys(`12345678 ${HASH.toUpperCase()}`)).toEqual({ apiId: '12345678', apiHash: HASH });
  });
  it('전화번호와 서버 주소의 숫자를 api_id 로 착각하지 않는다', () => {
    expect(extractKeys(`+821012345678 149.154.167.40:443 ${HASH}`)).toEqual({ apiId: null, apiHash: HASH });
  });
  it('후보 숫자가 여럿이면 짐작하지 않는다', () => {
    expect(extractKeys('1234567 7654321').apiId).toBeNull();
  });
  it('이름표가 있으면 후보가 여럿이어도 고른다', () => {
    expect(extractKeys('api_id: 1234567\nother 7654321').apiId).toBe('1234567');
  });
  it('33자 16진수는 api_hash 가 아니다', () => expect(extractKeys(HASH + 'a').apiHash).toBeNull());
  it('없으면 둘 다 null', () => expect(extractKeys('안녕하세요')).toEqual({ apiId: null, apiHash: null }));
});

describe('looksLikePageText', () => {
  it('값 하나는 그대로 붙인다', () => {
    expect(looksLikePageText('12345678')).toBe(false);
    expect(looksLikePageText(` ${HASH}\n`)).toBe(false);
  });
  it('공백이 낀 글이나 긴 글은 페이지 조각으로 본다', () => {
    expect(looksLikePageText(`api_id 123 api_hash ${HASH}`)).toBe(true);
  });
});
