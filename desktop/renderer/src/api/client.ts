// Python 코어를 부르는 단 하나의 통로.
//  - 데스크톱 앱: preload.js 가 연 window.pfa.api (파이프, 포트 없음)
//  - 브라우저 방식(python backend/server.py, 개발·비교용): 같은 경로로 fetch
// 두 경로를 남긴 이유: fetch 쪽은 20줄 남짓이고, 서버만 띄워 화면을 확인하는 방법이 계속 살아 있다.
import type {
  AppState, Briefing, Briefings, CollectorState, ConnectState, Summarizer, Channel, ChannelStats, ChatThread, CollectStatus, Diagnostics, FeedbackReason, FeedbackValue, InterestOptions,
  Interests, LlmJob, LlmJobs, LlmSettings, LoginResult, Muted, NotifyState, Ok, Provider, QrStart, QrStatus, TelegramState,
} from './types';

export type ApiErrorKind = 'http' | 'timeout' | 'disconnected' | 'network';

export class ApiError extends Error {
  readonly status: number;
  readonly data: unknown;
  readonly kind: ApiErrorKind;
  constructor(message: string, status: number, kind: ApiErrorKind, data: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.kind = kind;
    this.data = data;
  }
}

export const MSG_TIMEOUT = '응답 없음(시간 초과)';
export const MSG_DISCONNECTED = 'PFA 내부 연결이 끊겼습니다. PFA를 다시 켜 주세요.';
export const MSG_NETWORK = 'PFA 프로그램에 연결할 수 없습니다. 검은 창(PFA 프로그램)이 켜져 있는지 확인해 주세요.';

type Method = 'GET' | 'POST' | 'DELETE';
interface BridgeReply { status: number; data: unknown }
interface Bridge {
  api(method: string, path: string, body: unknown): Promise<BridgeReply>;
  /** 폴더 고르기 창. 고른 경로, 취소면 null. 데스크톱 앱에만 있다. */
  pickFolder?(): Promise<string | null>;
}
declare global {
  interface Window { pfa?: Bridge }
}

function errorText(data: unknown, status: number): string {
  if (data && typeof data === 'object' && 'error' in data) {
    const e = (data as { error: unknown }).error;
    if (typeof e === 'string' && e.trim()) return e;
  }
  return `처리 중 문제가 생겼습니다. (오류 번호 ${status})`;
}

export function errorMessage(e: unknown): string {
  if (e instanceof Error && e.message) return e.message;
  return '처리 중 문제가 생겼습니다.';
}

export async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  const bridge = typeof window !== 'undefined' ? window.pfa : undefined;
  if (bridge && typeof bridge.api === 'function') {
    let r: BridgeReply | null | undefined;
    try {
      r = await bridge.api(method, path, body === undefined ? null : body);
    } catch (e) {
      // 시간 초과와 연결 끊김은 사용자가 할 일이 달라 문구를 나눈다(bridge-client.js 의 오류 문장 기준).
      const timedOut = /시간이 초과/.test(String((e as Error | undefined)?.message ?? e));
      throw timedOut ? new ApiError(MSG_TIMEOUT, 0, 'timeout') : new ApiError(MSG_DISCONNECTED, 0, 'disconnected');
    }
    if (!r || typeof r.status !== 'number' || r.status < 200 || r.status >= 300) {
      const status = r && typeof r.status === 'number' ? r.status : 0;
      throw new ApiError(errorText(r?.data, status), status, 'http', r?.data ?? null);
    }
    return r.data as T;
  }

  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store',
    });
  } catch {
    throw new ApiError(MSG_NETWORK, 0, 'network');
  }
  let data: unknown = null;
  try { data = await res.json(); } catch { /* 본문 없음 */ }
  if (!res.ok) throw new ApiError(errorText(data, res.status), res.status, 'http', data);
  return data as T;
}

export const api = {
  state: () => request<AppState>('GET', '/api/state'),

  saveKeys: (api_id: string, api_hash: string) => request<Ok>('POST', '/api/keys', { api_id, api_hash }),
  deleteKeys: () => request<Ok>('DELETE', '/api/keys'),
  /** 저장된 api_id(비밀이 아니다). api_hash 는 돌려주지 않는다 */
  keys: () => request<{ api_id: string | null; has_hash: boolean }>('GET', '/api/keys'),

  qrStart: () => request<QrStart>('POST', '/api/login/qr/start'),
  qrStatus: () => request<QrStatus>('GET', '/api/login/qr/status'),
  loginPassword: (password: string) => request<LoginResult>('POST', '/api/login/password', { password }),
  phoneStart: (phone: string) => request<Ok>('POST', '/api/login/phone/start', { phone }),
  phoneCode: (code: string) => request<LoginResult>('POST', '/api/login/phone/code', { code }),
  logout: () => request<Ok>('POST', '/api/logout'),
  reconnect: () => request<{ telegram: TelegramState }>('POST', '/api/telegram/reconnect'),

  channels: () => request<Channel[]>('GET', '/api/channels'),
  saveChannels: (ids: number[]) => request<Ok & { count: number; added?: number; reading?: boolean }>('POST', '/api/channels', { ids }),
  channelStats: () => request<ChannelStats>('GET', '/api/channels/stats'),

  interests: () => request<Interests>('GET', '/api/interests'),
  interestOptions: () => request<InterestOptions>('GET', '/api/interests/options'),
  saveInterests: (v: Interests) => request<Ok & { interests?: Interests }>('POST', '/api/interests', v),

  providers: (refresh = false) => request<Provider[]>('GET', `/api/llm/providers${refresh ? '?refresh=1' : ''}`),
  llmInstall: (id: string) => request<Ok & { job: LlmJob }>('POST', `/api/llm/${id}/install`),
  llmInstallCancel: (id: string) => request<Ok>('DELETE', `/api/llm/${id}/install`),
  llmLogin: (id: string) => request<Ok & { job: LlmJob }>('POST', `/api/llm/${id}/login`),
  llmLoginCode: (id: string, code: string) => request<Ok>('POST', `/api/llm/${id}/login/code`, { code }),
  llmLoginCancel: (id: string) => request<Ok>('DELETE', `/api/llm/${id}/login`),
  llmLogout: (id: string) => request<Ok>('POST', `/api/llm/${id}/logout`),
  llmJobs: () => request<LlmJobs>('GET', '/api/llm/jobs'),
  llmTest: (id: string, model: string) => request<Ok & { seconds: number }>('POST', `/api/llm/${id}/test`, { model }),
  llmSettings: () => request<LlmSettings>('GET', '/api/llm/settings'),
  saveLlmSettings: (s: LlmSettings) => request<Ok>('POST', '/api/llm/settings', s),

  appOpen: () => request<Ok>('POST', '/api/app/open'),
  collectStart: () => request<Ok>('POST', '/api/collect/start'),
  collectStatus: () => request<CollectStatus>('GET', '/api/collect/status'),
  reviewDone: () => request<Ok & { started: boolean }>('POST', '/api/review/done'),

  briefings: () => request<Briefings>('GET', '/api/briefings'),
  briefing: (id: number) => request<Briefing>('GET', `/api/briefings/${id}`),
  briefNow: () => request<Ok>('POST', '/api/briefings/run'),
  resummarize: (id: number) => request<Ok>('POST', `/api/briefings/${id}/resummarize`),
  muted: () => request<{ items: Muted[] }>('GET', '/api/muted'),
  unmuteAll: () => request<Ok>('DELETE', '/api/muted'),
  unmuteOne: (id: number) => request<Ok>('DELETE', `/api/muted/${id}`),
  feedback: (item_id: number, value: FeedbackValue | 'none', reason?: FeedbackReason | null) =>
    request<Ok>('POST', '/api/feedback', { item_id, value, reason: reason ?? null }),
  chat: (runId: number) => request<ChatThread>('GET', `/api/briefings/${runId}/chat`),
  ask: (runId: number, text: string, item_id?: number | null, web = false) =>
    request<Ok & { message_id: number }>('POST', `/api/briefings/${runId}/chat`, { text, item_id: item_id ?? null, ...(web ? { web: true } : {}) }),

  briefSettings: () => request<{ time: string; skip_closed: boolean }>('GET', '/api/settings/briefing'),
  saveBriefSettings: (v: { time?: string; skip_closed?: boolean }) => request<Ok>('POST', '/api/settings/briefing', v),
  summarizer: () => request<{ value: Summarizer; options: Summarizer[] }>('GET', '/api/settings/summarizer'),
  saveSummarizer: (value: Summarizer) => request<Ok>('POST', '/api/settings/summarizer', { value }),
  connect: () => request<ConnectState>('GET', '/api/connect'),
  connectMake: () => request<ConnectState>('POST', '/api/connect'),
  connectFolderSet: (path: string) => request<ConnectState>('POST', '/api/connect/folder', { path }),
  connectFolderOpen: () => request<Ok>('POST', '/api/connect/folder/open'),
  collector: () => request<CollectorState>('GET', '/api/settings/collector'),
  diagnostics: () => request<Diagnostics>('GET', '/api/diagnostics'),

  notify: () => request<NotifyState>('GET', '/api/notify'),
  notifyConnect: (url: string) => request<Ok & NotifyState>('POST', '/api/notify/connect', { url }),
  /** 결과는 last 에(실패해도 200, ok: false) */
  notifyTest: () => request<{ ok: boolean } & NotifyState>('POST', '/api/notify/test'),
  saveNotify: (v: { enabled: boolean }) => request<Ok>('POST', '/api/notify/settings', v),
  notifyDisconnect: () => request<Ok>('DELETE', '/api/notify'),
};

export const qk = {
  state: ['state'] as const,
  channels: ['channels'] as const,
  interests: ['interests'] as const,
  interestOptions: ['interestOptions'] as const,
  channelStats: ['channelStats'] as const,
  providers: ['providers'] as const,
  llmSettings: ['llmSettings'] as const,
  llmJobs: ['llmJobs'] as const,
  collect: ['collect'] as const,
  briefings: ['briefings'] as const,
  briefing: (id: number) => ['briefing', id] as const,
  chat: (id: number) => ['chat', id] as const,
  briefSettings: ['briefSettings'] as const,
  summarizer: ['summarizer'] as const,
  collector: ['collector'] as const,
  connect: ['connect'] as const,
  muted: ['muted'] as const,
  diagnostics: ['diagnostics'] as const,
  notify: ['notify'] as const,
};
