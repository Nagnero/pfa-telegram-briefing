// 채널 목록 보조: 경제 채널로 보이는 것 미리 고르기, 찾기.
// 미리 고르기는 이름·주소의 낱말만 본다(설명 글은 API에 없다). 정확도는 재 보지 않았고, 사용자가 확인하는 전제다.
import type { Channel } from '../api/types';

const ECON_WORDS = [
  '경제', '증권', '주식', '투자', '금융', '시황', '리서치', '애널', '매크로', '채권', '금리', '환율', '공시', '실적', '종목',
  '코스피', '코스닥', '나스닥', '증시', '여의도', '월가', '마켓', '펀드', '자산', '재테크', '트레이', '퀀트', '밸류', '산업', '반도체', '2차전지', '이차전지',
  '배터리', '바이오', '제약', '조선', '방산', '자동차', '에너지', '원자재', '부동산', '리포트', '속보', '뉴스', 'ipo', '공모주', '테크',
  // 국내 주식 채널 이름에 흔한 낱말(U-B: '수급 체크'를 놓쳤다)
  '수급', '차트', '매매', '단타', '스윙', '테마', '급등', '배당', 'etf', '미장', '국장', '해외주식', '선물', '옵션', '공매도', '주린이', '시그널',
  'stock', 'invest', 'macro', 'market', 'econ', 'finance', 'research', 'equity', 'trading', 'capital', 'news', 'fed',
];
// 경제 낱말이 있어도 빼는 것: 가상자산 채널은 PFA가 다루는 범위(공시·국내 종목)가 아니다.
const SKIP_WORDS = ['코인', '비트', '가상자산', '암호화폐', 'crypto', 'coin', 'bitcoin', 'nft', '에어드랍', 'airdrop'];

export function looksEconomic(c: Pick<Channel, 'title' | 'username'>): boolean {
  const hay = `${c.title ?? ''} ${c.username ?? ''}`.toLowerCase();
  if (SKIP_WORDS.some((w) => hay.includes(w))) return false;
  return ECON_WORDS.some((w) => hay.includes(w));
}

export interface InitialPick {
  ids: number[];
  /** 저장된 선택이 없어 미리 골라 둔 것인가 */
  guessed: boolean;
}

/** 처음 보여 줄 선택: 저장된 선택이 있으면 그대로, 없으면 경제 채널로 보이는 것 */
export function initialPick(channels: readonly Channel[]): InitialPick {
  const saved = channels.filter((c) => c.selected).map((c) => c.id);
  if (saved.length) return { ids: saved, guessed: false };
  const guess = channels.filter(looksEconomic).map((c) => c.id);
  return { ids: guess, guessed: guess.length > 0 };
}

export function filterChannels<T extends Pick<Channel, 'title' | 'username'>>(channels: readonly T[], query: string): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return [...channels];
  return channels.filter((c) => (c.title ?? '').toLowerCase().includes(q) || (c.username ?? '').toLowerCase().includes(q));
}

export function bySubscribers(a: Channel, b: Channel): number {
  return (b.participants ?? 0) - (a.participants ?? 0);
}
