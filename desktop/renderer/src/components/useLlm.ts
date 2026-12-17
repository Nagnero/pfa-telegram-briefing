// AI 연결 상태와 조작. 첫 실행의 AI 연결 화면과 설정 > AI 연결이 함께 쓴다.
// 원칙(API.md 5절): 앱은 비밀번호·토큰을 다루지 않는다. 로그인은 공식 CLI가 하고, 이 PC 의 로그인을 그대로 쓴다(이미 로그인돼 있으면 다시 하지 않는다).
// 설치도 앱 안에서 돈다(창을 따로 띄우지 않는다): 도는 동안 그 줄에 설치 출력의 마지막 줄을 보이고, 끝나면 설치 여부를 다시 확인한다.
// 로그인·설치가 도는 동안 1.5초마다 작업 상태(/api/llm/jobs)만 묻는다. 끝나면 AI 상태를 다시 읽고(실패한 설치도: 실행 파일이 남았을 수 있다),
// 성공으로 끝난 것만 곧바로 연결 시험을 돈다.
// 설치·로그인 상태는 창에 초점이 돌아올 때 다시 읽는다(따로 '다시 확인' 단추를 두지 않는다).
// 모델·'브리핑에 사용'·기본 AI 는 조용히 저장한다(0.4초 모아서, 요청은 한 번에 하나, 마지막 값이 남는다).
// 실패하면 저장된 값으로 되돌리고 그 AI 줄에 오류(saveErr).
import { useCallback, useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { LlmJobs, LlmSettings, LlmTest, Provider } from '../api/types';
import { anyRunning, finishedJobs, modelOf, moveFirst, phaseOf, usableBackends, visibleProviders } from '../lib/llm';

export function useLlm() {
  const qc = useQueryClient();
  const providersQ = useQuery({ queryKey: qk.providers, queryFn: () => api.providers(false) });
  const settingsQ = useQuery({ queryKey: qk.llmSettings, queryFn: api.llmSettings });
  const jobsQ = useQuery({
    queryKey: qk.llmJobs,
    queryFn: api.llmJobs,
    refetchInterval: (query) => (anyRunning(query.state.data) ? 1500 : false),
  });
  const [testing, setTesting] = useState<Record<string, boolean>>({});
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveErr, setSaveErr] = useState<{ id: string; text: string } | null>(null);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inflight = useRef<Promise<boolean> | null>(null);
  const dirty = useRef(false);
  const lastId = useRef('');
  const latest = useRef<LlmSettings | undefined>(undefined);
  if (!dirty.current) latest.current = settingsQ.data; // 저장을 기다리는 동안에는 다시 읽은 값으로 덮지 않는다

  const setProviders = useCallback((fn: (list: Provider[]) => Provider[]) => {
    qc.setQueryData<Provider[]>(qk.providers, (old) => (old ? fn(old) : old));
  }, [qc]);
  const setTest = useCallback((id: string, test: LlmTest | null) => {
    setProviders((list) => list.map((p) => (p.id === id ? { ...p, test } : p)));
  }, [setProviders]);

  /** 미뤄 둔 저장을 지금 한다(보내는 중이면 끝나기를 기다린 뒤 마지막 값을 한 번 더). 저장할 것이 없으면 그대로 성공. */
  const flush = useCallback(async (): Promise<boolean> => {
    if (saveTimer.current) { clearTimeout(saveTimer.current); saveTimer.current = null; }
    while (inflight.current) await inflight.current;
    if (!dirty.current || !latest.current) return true;
    dirty.current = false;
    const p = api.saveLlmSettings(latest.current).then(() => true, (e: unknown) => {
      setSaveErr({ id: lastId.current, text: errorMessage(e) });
      void qc.invalidateQueries({ queryKey: qk.llmSettings }); // 저장된 값으로 되돌린다
      return false;
    });
    inflight.current = p;
    const ok = await p;
    inflight.current = null;
    return dirty.current ? flush() : ok;
  }, [qc]);

  const update = useCallback((next: LlmSettings, id: string) => {
    latest.current = next;
    lastId.current = id;
    dirty.current = true;
    setSaveErr(null);
    qc.setQueryData(qk.llmSettings, next);
    if (saveTimer.current) clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => { saveTimer.current = null; void flush(); }, 400);
  }, [qc, flush]);

  useEffect(() => () => { void flush(); }, [flush]);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    setError(null);
    try {
      qc.setQueryData(qk.providers, await api.providers(true));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setRefreshing(false);
    }
  }, [qc]);

  // 로그인·설치가 끝나면 그 AI의 상태를 다시 읽는다. 성공으로 끝났고 로그인돼 있으면 바로 연결 시험을 돈다(실패한 설치 뒤에는 돌지 않는다).
  const prevJobs = useRef<LlmJobs | undefined>(undefined);
  const testRef = useRef<((id: string) => Promise<void>) | null>(null);
  useEffect(() => {
    const next = jobsQ.data;
    if (!next) return;
    const done = finishedJobs(prevJobs.current, next);
    const succeeded = finishedJobs(prevJobs.current, next, true);
    prevJobs.current = next;
    if (!done.length) return;
    void (async () => {
      await refresh();
      for (const id of succeeded) {
        const p = qc.getQueryData<Provider[]>(qk.providers)?.find((x) => x.id === id);
        if (p && phaseOf(p) === 'untested') await testRef.current?.(id);
      }
    })();
  }, [jobsQ.data, refresh, qc]);

  // 창에 초점이 돌아오면(다른 창에서 설치·로그인을 마쳤을 수 있다) 상태를 다시 읽는다. 10초에 한 번까지.
  const lastFocus = useRef(0);
  useEffect(() => {
    const on = () => {
      if (Date.now() - lastFocus.current < 10_000 || anyRunning(qc.getQueryData<LlmJobs>(qk.llmJobs))) return;
      lastFocus.current = Date.now();
      void refresh();
    };
    window.addEventListener('focus', on);
    return () => window.removeEventListener('focus', on);
  }, [refresh, qc]);

  const setJobs = useCallback((fn: (j: LlmJobs) => LlmJobs) => {
    qc.setQueryData<LlmJobs>(qk.llmJobs, (old) => fn(old ?? {}));
  }, [qc]);

  const start = useCallback(async (id: string, what: 'login' | 'install') => {
    setError(null);
    try {
      const r = await (what === 'login' ? api.llmLogin(id) : api.llmInstall(id));
      prevJobs.current = { ...(prevJobs.current ?? {}), [id]: { login: null, install: null, ...(prevJobs.current?.[id] ?? {}), [what]: r.job } };
      setJobs((j) => ({ ...j, [id]: { login: null, install: null, ...(j[id] ?? {}), [what]: r.job } }));
      await qc.invalidateQueries({ queryKey: qk.llmJobs });
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [qc, setJobs]);

  const cancel = useCallback(async (id: string, what: 'login' | 'install') => {
    setError(null);
    try {
      await (what === 'login' ? api.llmLoginCancel(id) : api.llmInstallCancel(id));
    } catch (e) {
      setError(errorMessage(e));
    }
    await qc.invalidateQueries({ queryKey: qk.llmJobs });
  }, [qc]);

  /** claude 로그인에서 브라우저가 보여 준 코드를 CLI에 넘긴다. 실패하면 오류 문장. */
  const sendCode = useCallback(async (id: string, code: string): Promise<string | null> => {
    try {
      await api.llmLoginCode(id, code);
      await qc.invalidateQueries({ queryKey: qk.llmJobs });
      return null;
    } catch (e) {
      return errorMessage(e);
    }
  }, [qc]);

  const logout = useCallback(async (id: string): Promise<boolean> => {
    setError(null);
    try {
      await api.llmLogout(id);
      setTest(id, null);
      await refresh();
      return true;
    } catch (e) {
      setError(errorMessage(e));
      return false;
    }
  }, [refresh, setTest]);

  const test = useCallback(async (id: string) => {
    const p = qc.getQueryData<Provider[]>(qk.providers)?.find((x) => x.id === id);
    if (!p) return;
    setTesting((cur) => ({ ...cur, [id]: true }));
    setError(null);
    await flush(); // 고른 모델을 먼저 저장
    const model = modelOf(p, latest.current);
    const t0 = Date.now();
    try {
      const r = await api.llmTest(id, model);
      setTest(id, { ok: true, seconds: r?.seconds ?? (Date.now() - t0) / 1000, error: null });
      const s = latest.current;
      if (s && !s.enabled[id]) update({ ...s, enabled: { ...s.enabled, [id]: true } }, id);
    } catch (e) {
      setTest(id, { ok: false, seconds: null, error: errorMessage(e) });
    } finally {
      setTesting((cur) => ({ ...cur, [id]: false }));
    }
  }, [qc, flush, setTest, update]);
  testRef.current = test;

  const setModel = useCallback((id: string, model: string) => {
    const s = latest.current;
    if (!s) return;
    update({ ...s, models: { ...s.models, [id]: model } }, id);
    setTest(id, null); // 모델이 바뀌면 다시 시험
  }, [update, setTest]);

  const setEnabled = useCallback((id: string, on: boolean) => {
    const s = latest.current;
    if (s) update({ ...s, enabled: { ...s.enabled, [id]: on } }, id);
  }, [update]);

  const makeFirst = useCallback((id: string) => {
    const s = latest.current;
    if (s) update(moveFirst(s, id), id);
  }, [update]);

  const providers = visibleProviders(providersQ.data ?? [], settingsQ.data);
  return {
    loading: providersQ.isPending || settingsQ.isPending,
    loadError: providersQ.error ?? settingsQ.error,
    reload: () => { void providersQ.refetch(); void settingsQ.refetch(); },
    providers,
    settings: settingsQ.data,
    jobs: jobsQ.data ?? {},
    usable: usableBackends(providersQ.data ?? [], settingsQ.data),
    testing, refreshing, error, saveErr,
    clearError: () => setError(null),
    refresh, flush, test, setModel, setEnabled, makeFirst, sendCode, logout,
    cancelLogin: (id: string) => cancel(id, 'login'),
    cancelInstall: (id: string) => cancel(id, 'install'),
    login: (id: string) => start(id, 'login'),
    install: (id: string) => start(id, 'install'),
  };
}

export type Llm = ReturnType<typeof useLlm>;
