import { describe, expect, it } from 'vitest';
import type { Channel, CollectRow } from '../api/types';
import { buildReview, currentExcluded, heavyCut, keptIds, suggestExcluded } from './review';

const ch = (id: number, title: string, selected = true): Channel => ({ id, title, username: null, selected, participants: null });
const row = (id: number, title: string, total: number): CollectRow =>
  ({ id, title, total, per_day: Math.round((total / 7) * 10) / 10, last24h: Math.round(total / 7), text: 0, media_only: 0, forwarded: 0, chars: 0 });

describe('채널 검토', () => {
  const channels = [ch(1, '여의도'), ch(2, '반도체'), ch(3, '조용한 채널'), ch(4, '읽지 못한 채널'), ch(5, '예전에 뺀 채널', false), ch(6, '구독만', false)];
  const rows = [row(1, '여의도', 700), row(2, '반도체', 140), row(3, '조용한 채널', 0), row(5, '예전에 뺀 채널', 70)];

  it('합계 큰 순, 읽지 못한 채널은 아래, 읽지도 고르지도 않은 구독 채널은 넣지 않는다', () => {
    const r = buildReview(channels, rows);
    expect(r.map((x) => x.id)).toEqual([1, 2, 5, 3, 4]);
    expect(r.find((x) => x.id === 4)).toMatchObject({ measured: false, share: null });
    expect(r.find((x) => x.id === 1)?.share).toBeCloseTo(700 / 910);
  });

  it('유난히 많은 채널을 표시한다(평균 몫의 2.5배, 15% 이상)', () => {
    const r = buildReview(channels, rows);
    expect(r.filter((x) => x.heavy).map((x) => x.id)).toEqual([1]);
    expect(heavyCut(4)).toBeCloseTo(0.625);
    expect(heavyCut(40)).toBe(0.15);
  });

  it('0건 채널은 제외 쪽으로 미리 체크하고(이미 뺀 채널은 그대로 제외), 저장은 남긴 채널만', () => {
    const r = buildReview(channels, rows);
    const ex = suggestExcluded(r);
    expect([...ex].sort()).toEqual([3, 5]);
    expect(keptIds(r, ex)).toEqual([1, 2, 4]);
    // 채널 화면은 저장된 그대로에서 시작한다(0건이어도 제안하지 않는다)
    expect([...currentExcluded(r)]).toEqual([5]);
  });

  it('id 가 없던 예전 결과는 이름으로 맞춘다', () => {
    const old = [{ ...row(0, '여의도', 70), id: undefined }];
    expect(buildReview([ch(1, '여의도')], old)[0]).toMatchObject({ id: 1, measured: true, total: 70 });
  });
});
