// 화면 시험용 가짜 응답(이름·수치는 지어낸 것).
import type { Briefing, Briefings, BriefItem, Channel, CollectRow, CollectStatus, InterestOptions, PipelineJob } from './api/types';

export const OPTIONS: InterestOptions = {
  sectors: [{ group: '정보기술', options: ['반도체', '디스플레이'] }, { group: '산업재', options: ['2차전지', '조선'] }],
  macro: [{ group: '금리', options: ['한국 기준금리', '미국 기준금리'] }, { group: '환율', options: ['원/달러'] }],
};

export const row = (id: number, title: string, total: number): CollectRow =>
  ({ id, title, total, per_day: Math.round((total / 7) * 10) / 10, last24h: 1, text: total, media_only: 0, forwarded: 0, chars: 0 });

export const CH: Channel[] = [
  { id: 1, title: '여의도 아침노트', username: null, selected: true, participants: 41000 },
  { id: 2, title: '속보 모음', username: null, selected: true, participants: 89000 },
  { id: 3, title: '조용한 채널', username: null, selected: true, participants: 900 },
  { id: 4, title: '구독만 한 채널', username: null, selected: false, participants: 10 },
];

export const COLLECT_DONE: CollectStatus = {
  state: 'done', done: 3, total: 3, current: null, error: null, warnings: ["'맛집' 채널을 읽지 못해 건너뛰었습니다: 대기"],
  finished_at: '2026-12-03T01:00:00+00:00', rows: [row(2, '속보 모음', 900), row(1, '여의도 아침노트', 100), row(3, '조용한 채널', 0)],
  summary: { per_day_total: 143, chars_per_day: 120000 },
};

export const job = (p: Partial<PipelineJob> = {}): PipelineJob =>
  ({ kind: 'collect', trigger: 'first', phase: 'collect', done: 1, total: 3, current: '반도체 공부방', run_id: null, started_at: '', ...p });

export const briefings = (p: Partial<Briefings> = {}): Briefings => ({
  runs: [], job: null, last: null, review_pending: false, brief_time: '07:00', next_at: '2026-12-03T22:00:00+00:00',
  last_collect_at: null, ...p,
});

export const item = (id: number, p: Partial<BriefItem> = {}): BriefItem => ({
  id, rank: id, section: 'watch', focus: '누리배터리', title: '누리배터리, 1,800억 원 주주배정 유상증자 결정',
  summary: '신주 1,200만 주를 주주배정 후 실권주 일반공모로 발행한다.', relevance: '관심 종목', past: '지난주 자금 조달 검토 보도가 있었다.',
  past_refs: [{ kind: 'message', id: 90, channel: '2차전지 스크랩', date: '2026-11-30T01:00:00+00:00', excerpt: '자금 조달 방안 검토 중', link: 'https://t.me/x/90' }],
  confidence: 'multi', kind: 'llm', mismatch: [],
  sources: [{ id: 11, channel: '공시 알리미', date: '2026-12-02T07:05:00+00:00', excerpt: '[누리배터리] 주요사항보고서(유상증자결정) <b>원문</b>', link: 'https://t.me/disclose_bot/11',
    also: [{ channel: '속보 모음', link: 'https://t.me/c/2/5' }] }],
  channels: 2, feedback: null, ...p,
});

export const BRIEF: Briefing = {
  id: 7, status: 'ready', trigger: 'first', window_start: '2026-12-01T22:00:00+00:00', window_end: '2026-12-02T22:00:00+00:00',
  created_at: '2026-12-02T22:00:00+00:00', backend: 'claude', model: 'sonnet', error: null, stats: { messages: 412, items: 3, clusters: 80 },
  sections: [
    { key: 'watch', label: '관심 종목', sub: null, items: [item(1)] },
    { key: 'sector', label: '관심 섹터', sub: '조선', items: [item(2, { section: 'sector', focus: '조선', title: '가람조선, LNG선 4척 수주 임박설', relevance: '관심 섹터 · 조선',
      confidence: 'single', past: '', past_refs: [], mismatch: [{ value: '1.2조 원', source: '1조 원' }] })] },
    { key: 'topic', label: '관심 밖', sub: null, items: [item(3, { section: 'topic', focus: '변압기', title: '전력기기 북미 변압기 수주 잇따라', relevance: '관심 밖 · 채널 4곳에서 언급', past: '', past_refs: [] })] },
  ],
  quiet: ['한빛전자'],
};
