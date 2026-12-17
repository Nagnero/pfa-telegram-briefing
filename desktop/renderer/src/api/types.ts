// 화면과 Python 코어 사이 계약(backend/API.md)의 응답 모양.

export type JobState = 'idle' | 'running' | 'done' | 'error';

export interface Me {
  name: string | null;
  username: string | null;
}

export interface AppState {
  has_keys: boolean;
  logged_in: boolean;
  me: Me | null;
  channels_selected: number;
  interests_saved: boolean;
  /** 채널 글 수집: 한 번도 안 함(idle) / 도는 중 / 끝남 / 실패 */
  collect: JobState;
  /** 첫 수집 뒤 채널 검토를 기다리는 중 */
  review_pending: boolean;
  /** 텔레그램 연결: ok · offline(세션은 있는데 연결 안 됨) · logged_out(로그인 풀림) · none(키 없음) · checking */
  telegram?: TelegramState;
  /** 첫 실행을 마쳤나. 마쳤으면 로그인이 풀려도 앱 틀을 연다 */
  onboarded?: boolean;
}

export type TelegramState = 'ok' | 'offline' | 'logged_out' | 'none' | 'checking';

export interface Ok {
  ok: true;
}

export interface QrStart {
  qr_png: string;
  expires_in: number;
}

export interface QrStatus {
  status: 'waiting' | 'need_password' | 'done' | 'expired';
  qr_png: string | null;
  me: Me | null;
  error?: string | null;
  /** 2단계 인증 비밀번호 힌트(need_password 일 때, 사용자가 텔레그램에 적어 둔 것) */
  hint?: string | null;
}

export interface LoginResult {
  ok?: true;
  me?: Me | null;
  need_password?: boolean;
  hint?: string | null;
}

export interface Channel {
  id: number;
  title: string | null;
  username: string | null;
  selected: boolean;
  participants: number | null;
}

export interface Interests {
  macro: string[];
  sectors: string[];
  stocks: string[];
  briefing_items: number;
}

/** 섹터·매크로 선택지(묶음별). 목록 밖 이름은 직접 넣는다 */
export interface OptionGroup {
  group: string;
  options: string[];
}
export interface InterestOptions {
  sectors: OptionGroup[];
  macro: OptionGroup[];
}

/** 채널 고르기 화면의 숫자. store = 읽은 글로 센 것, estimate = 글 번호로 어림한 것 */
export interface ChannelStat {
  id: number;
  total: number;
  per_day: number;
  last24h: number;
  source: 'store' | 'estimate';
}
export interface ChannelStats {
  rows: ChannelStat[];
  counting: boolean;
  done: number;
  total: number;
  stopped: string | null;
}

export interface LlmModel {
  id: string;
  label?: string;
}

export interface LlmTest {
  ok: boolean;
  seconds: number | null;
  error: string | null;
  at?: string;
  model?: string;
}

export interface Provider {
  id: string;
  name: string;
  subscription?: string;
  installed: boolean;
  version: string | null;
  logged_in: boolean;
  running?: boolean;
  account: { email: string | null; method: string | null } | null;
  login_expires_at: string | null;
  models: LlmModel[];
  model?: string | null;
  custom_model_allowed?: boolean;
  status_error?: string | null;
  test: LlmTest | null;
  /** true = 이 PC 의 로그인을 그대로 쓰는 중(PFA 에서 로그아웃하지 않는다). 없거나 false = PFA 전용 계정 폴더 */
  pc_login?: boolean;
  install?: { command?: string | null; url?: string | null; note?: string | null };
}

export type LlmJobState = 'running' | 'done' | 'failed' | 'timeout' | 'cancelled';

/** 로그인·설치 한 번(API.md 5절). 로그인은 창 없이, 설치는 보이는 창에서 돈다. */
export interface LlmJob {
  kind: 'login' | 'install';
  state: LlmJobState;
  url: string | null;
  error: string | null;
  hint: string | null;
  code_input: boolean;
  seconds: number;
  /** 설치가 도는 동안: 설치 출력의 마지막 줄 */
  line?: string | null;
}

export type LlmJobs = Record<string, { login: LlmJob | null; install: LlmJob | null }>;

export interface LlmSettings {
  order: string[];
  models: Record<string, string>;
  enabled: Record<string, boolean>;
}

/** 채널 하나의 저장된 글 수(최근 7일) */
export interface CollectRow {
  id?: number;
  username?: string | null;
  title: string | null;
  per_day: number;
  total: number;
  last24h: number;
  text: number;
  media_only: number;
  forwarded: number;
  chars: number;
  last_ok_at?: string | null;
  last_error?: string | null;
  /** 최근 7일 글 가운데 브리핑에 쓸 수 있는 글(잡글·주소만·빈 글 제외). 코어가 주면 채널 표의 '쓸 글 N'에 쓴다(없으면 text) */
  usable?: number;
}

export interface CollectStatus {
  state: JobState;
  done: number;
  total: number;
  current: string | null;
  rows: CollectRow[];
  summary: { per_day_total: number; chars_per_day: number } | null;
  error: string | null;
  warnings?: string[];
  finished_at?: string | null;
  review_pending?: boolean;
}

/** 수집·브리핑 작업 하나(API.md 7절) */
export interface PipelineJob {
  kind: 'collect' | 'brief';
  /** first | schedule | catchup | manual | channels(새로 넣은 채널만) */
  trigger: string;
  phase: 'collect' | 'summarize';
  done: number;
  total: number;
  current: string | null;
  run_id: number | null;
  started_at: string;
  new_messages?: number;
  /** 요약: 호출 n / m */
  step_done?: number;
  step_total?: number;
}

/** 브리핑 고르기의 한 줄(만든 브리핑만: 새 글 없음으로 건너뛴 실행·실패는 없다) */
export interface RunRef {
  id: number;
  status: 'ready' | 'ready_degraded';
  created_at: string;
  /** first | schedule | catchup | manual */
  trigger?: string;
  window_start?: string | null;
  window_end?: string | null;
  items?: number;
  /** 그 브리핑에서 사용자가 물은 수(코어에 바라는 필드. 없으면 목록에 '대화 N'을 보이지 않는다) */
  questions?: number;
  /** 대표 이름(관심 종목 → 섹터 → 매크로, 항목 순위순, 그런 항목이 없으면 관심 밖 초점·짧은 제목). 기록 줄은 앞의 한두 개 + '외 N' */
  names?: string[];
}

/** 요약 담당: app = 앱이 AI 로 요약, mcp = Claude 예약 작업이 MCP 로 요약 */
export type Summarizer = 'app' | 'mcp';
/** Claude 연결: .mcpb 를 만든 시각(없으면 아직 안 함)·열었는지(false = 연결 프로그램이 없어 열지 못함), 사용자가 고른 예약 작업 폴더 경로(없으면 아직 고르지 않음) */
export interface ConnectState {
  mcpb: { made_at: string | null; opened: boolean | null };
  /** state: 고른 폴더가 지금 어떤가(고르지 않았으면 null). ok 가 아니면 그 줄에 상태값을 보인다 */
  folder: { path: string | null; made_at: string | null; state?: 'ok' | 'missing_folder' | 'missing_files' | 'foreign' | null };
}
/** 수집기(작업 스케줄러 작업) 상태. registered null = 확인하지 못함. last.result = 수집기 종료 이름 */
export interface CollectorState {
  registered: boolean | null;
  last: { at: string | null; result: 'made' | 'failed' | 'nothing' | 'app_running' | string | null; run_id: number | null } | null;
}

export interface Briefings {
  runs: RunRef[];
  job: PipelineJob | null;
  last: {
    kind: string; trigger?: string; ok: boolean; error: string | null; warnings: string[]; finished_at: string; run_id: number | null;
    new_messages?: number; skipped?: 'no_new' | null; channels?: number; failed?: string[]; ok_channels?: number;
  } | null;
  review_pending: boolean;
  brief_time: string;
  next_at: string;
  last_collect_at: string | null;
  /** 마지막 브리핑 뒤로 저장된 글(고른 채널, 잡글 제외). 브리핑이 없거나 작업 중이면 null */
  pending?: { messages: number; since: string } | null;
  skip_closed?: boolean;
  telegram?: TelegramState;
}

/** 근거 글(같은 글을 올린 다른 채널은 also) */
export interface Source {
  id: number;
  channel: string;
  date: string;
  excerpt: string;
  link: string | null;
  also?: { channel: string; link: string | null; date?: string }[];
}

export interface PastRef {
  kind: 'message' | 'item';
  id: number;
  /** kind 'item'(지난 브리핑 항목)이면 그 브리핑 번호(서버가 채운다) */
  run_id?: number | null;
  channel: string;
  date: string;
  excerpt: string;
  link: string | null;
}

/** POST /api/feedback 의 값: useful·irrelevant 는 평가(none 은 평가 풀기), more 는 더 알려줘(평가와 따로 남는다) */
export type FeedbackValue = 'useful' | 'irrelevant' | 'more';
export type Rating = 'useful' | 'irrelevant';
export type FeedbackReason = 'entity' | 'type' | 'channel';

export interface BriefItem {
  id: number;
  rank: number;
  section: 'watch' | 'sector' | 'macro' | 'topic';
  focus: string | null;
  title: string;
  summary: string;
  relevance: string;
  past: string;
  past_refs: PastRef[];
  /** disclosure: 공시 / multi: 서로 다른 원출처 2곳 이상 / single */
  confidence: 'disclosure' | 'multi' | 'single';
  /** 서로 독립된 원출처 수(퍼 나른 것·다시 쓴 것은 하나로) */
  origins?: number;
  kind: 'llm' | 'fallback';
  mismatch: { value: string; source: string | null }[];
  /** 소식의 성격(코어가 근거 원문으로 정함). null = 판단하지 않음 */
  nature?: Nature | null;
  /** 발표 주체·매체·증권사 이름 */
  source_name?: string | null;
  sources: Source[];
  channels: number;
  /** 평가(유용·무관). 옛 코어는 항목당 값 하나라 'more' 가 올 수 있다 */
  feedback: { value: FeedbackValue; reason: FeedbackReason | null } | null;
  /** 더 알려줘를 물었음(평가와 따로) */
  more?: boolean;
}

export type Nature = 'disclosure' | 'inquiry' | 'announcement' | 'press' | 'research' | 'unverified';

export interface BriefSection {
  key: BriefItem['section'];
  label: string;
  sub: string | null;
  items: BriefItem[];
}

export interface Briefing {
  id: number;
  status: 'ready' | 'ready_degraded';
  trigger: string;
  window_start: string;
  window_end: string;
  created_at: string;
  backend: string | null;
  model: string | null;
  error: string | null;
  /** awaiting_summary: Claude 예약 작업의 요약을 기다리는 요약 없는 브리핑 */
  stats: { messages: number; items: number; clusters: number; collect_failed?: number; failed_channels?: string[]; awaiting_summary?: boolean };
  sections: BriefSection[];
  quiet: string[];
  /** 진행 중인 단계(다시 요약 중이면 summarize) */
  phase?: string | null;
  muted?: Muted[];
}

/** '무관'이 쌓여 숨긴 관심 종목 */
export interface Muted {
  id: number;
  name: string;
  until: string;
}

/** 웹 출처(코어가 https·길이를 검사한 것만) */
export interface WebRef {
  url: string;
  title: string;
  site: string;
}

export interface ChatMessage {
  id: number;
  role: 'user' | 'assistant';
  text: string;
  /** checked=false: 웹에서 온 줄이라 숫자를 원문과 대조하지 않음 */
  parts: { head?: string; text: string; cites: number[]; web?: WebRef[]; checked?: boolean; unverified?: boolean }[];
  sources: Source[];
  /** queued: 다른 작업이 AI 를 쓰고 있어 차례를 기다림 */
  status: 'done' | 'pending' | 'queued' | 'error';
  error: string | null;
  item_id: number | null;
  created_at: string;
  mismatch: { value: string; source: string | null }[];
  /** 질문: 웹 검색을 켜고 물었는가 */
  web?: boolean;
}

export interface ChatThread {
  messages: ChatMessage[];
  pending: boolean;
  /** 웹 검색을 쓸 수 있는 AI(Claude, ChatGPT)가 켜져 있나 */
  web_available?: boolean;
}

export interface Diagnostics {
  messages: number;
  clusters: number;
  db_bytes: number;
  llm_24h: { calls: number; failed: number; web?: number };
  runs: { id: number; trigger: string; status: string; started_at: string; finished_at: string | null; error: string | null }[];
}

/** 설정 > 알림(디스코드 웹훅). 주소는 돌려주지 않는다: 웹훅 이름과 연결 여부만 */
export interface NotifyLast {
  ok: boolean;
  at: string;
  /** 실패 사유 한 구절('웹훅 없음' 등) */
  error: string | null;
  /** 시험 보내기였나(아니면 브리핑) */
  test: boolean;
  run_id?: number | null;
}

export interface NotifyState {
  /** 연결된 웹훅의 이름(없으면 연결 안 됨) */
  hook: string | null;
  enabled: boolean;
  last: NotifyLast | null;
}
