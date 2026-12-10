// 설정 > 알림: 브리핑이 만들어지면 디스코드 웹훅으로 본인 채널에 보낸다(폰 푸시 알림).
// 웹훅 주소는 그 자체가 비밀이라 코어가 keyring 에 두고, 화면은 웹훅 이름과 연결 여부만 받는다.
// 연결 전: 주소 칸(가림) + 연결. 연결 뒤: 웹훅 이름 · 시험 보내기 · 끊기, 그리고 브리핑 알림 스위치와 마지막 결과.
// 스위치는 다른 설정처럼 조용히 저장하고, 실패했을 때만 그 줄에 오류를 보이고 되돌린다.
import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { NotifyLast, NotifyState } from '../api/types';
import { ErrorNote, Switch } from '../components/basics';
import { serialSaver, type SerialSaver } from '../lib/serialSave';
import { clock, dayKey, stamp } from '../lib/time';

/** 마지막 결과 한 줄: '보냄 07:01' · '시험 보냄 14:02' · 다른 날은 '12/07 07:01' · '실패 · 사유' */
export function lastText(last: NotifyLast | null, now = Date.now()): string {
  if (!last) return '';
  if (!last.ok) return `실패 · ${last.error ?? '보내지 못함'}`;
  const when = dayKey(last.at) === dayKey(new Date(now).toISOString()) ? clock(last.at) : stamp(last.at);
  return `${last.test ? '시험 보냄' : '보냄'} ${when}`;
}

type Row = 'hook' | 'switch';

export function NotifySection() {
  const qc = useQueryClient();
  // 연결돼 있으면 뒤에서 보낸 브리핑 결과를 따라간다
  const q = useQuery({ queryKey: qk.notify, queryFn: api.notify, refetchInterval: (s) => (s.state.data?.hook ? 15_000 : false) });
  const [url, setUrl] = useState('');
  const [local, setLocal] = useState<boolean | null>(null);
  const [error, setError] = useState<{ row: Row; text: string } | null>(null);
  const put = (s: NotifyState) => qc.setQueryData<NotifyState>(qk.notify, { hook: s.hook, enabled: s.enabled, last: s.last });
  const fail = (row: Row) => (e: unknown) => setError({ row, text: errorMessage(e) });
  const connect = useMutation({
    mutationFn: (u: string) => api.notifyConnect(u),
    onSuccess: (r) => { setUrl(''); setLocal(null); put(r); },
    onError: fail('hook'),
  });
  const test = useMutation({ mutationFn: api.notifyTest, onSuccess: put, onError: fail('hook') });
  const drop = useMutation({
    mutationFn: api.notifyDisconnect,
    onSuccess: () => { setLocal(null); put({ hook: null, enabled: false, last: null }); },
    onError: fail('hook'),
  });
  const saver = useRef<SerialSaver<boolean> | null>(null);
  const setEnabled = (v: boolean) => qc.setQueryData<NotifyState>(qk.notify, (o) => (o ? { ...o, enabled: v } : o));
  saver.current ??= serialSaver((v: boolean) => api.saveNotify({ enabled: v }), {
    done: (_r, v) => { setEnabled(v); setLocal(null); },
    fail: (e, _v, ok) => {
      if (ok !== undefined) setEnabled(ok);
      setLocal(null);
      setError({ row: 'switch', text: errorMessage(e) });
    },
  });
  const d = q.data;
  const hook = d?.hook ?? null;
  const on = local ?? d?.enabled ?? false;
  const last = d?.last ?? null;
  const busy = connect.isPending || test.isPending || drop.isPending;
  const errOf = (row: Row) => (error?.row === row ? <span className="err-t" role="alert" id={`notify-err-${row}`}>{error.text}</span> : null);
  const submit = () => {
    if (!url.trim() || busy) return;
    setError(null);
    connect.mutate(url.trim());
  };
  return (
    <section id="set-notify" aria-labelledby="h-notify">
      <h2 id="h-notify">알림</h2>
      {q.error ? <div className="pt-3"><ErrorNote error={q.error} onRetry={() => q.refetch()} /></div> : null}
      <div className={hook ? 'srow' : 'srow srow-stack'} id="notify-hook" data-state={hook ? 'on' : 'off'}>
        <div className="l"><b>디스코드 웹훅</b>{errOf('hook') ?? <span id="notify-hook-name">{hook ?? '연결 안 됨'}</span>}</div>
        <div className="c">
          {hook ? (
            <>
              <button type="button" className="btn" id="notify-test" aria-disabled={busy || undefined}
                onClick={() => { if (busy) return; setError(null); test.mutate(); }}>시험 보내기</button>
              <button type="button" className="btn" id="notify-disconnect" aria-disabled={busy || undefined}
                onClick={() => { if (busy) return; setError(null); drop.mutate(); }}>끊기</button>
            </>
          ) : (
            <form className="notify-form" onSubmit={(e) => { e.preventDefault(); submit(); }}>
              <input
                className="input" id="hook-url" type="password" autoComplete="off" spellCheck={false} aria-label="웹훅 주소"
                placeholder="https://discord.com/api/webhooks/…" value={url} disabled={!d || connect.isPending}
                aria-invalid={error?.row === 'hook' || undefined}
                onChange={(e) => { setUrl(e.target.value); if (error) setError(null); }}
              />
              <button type="submit" className="btn btn-pri" id="notify-connect" disabled={!url.trim() || busy}>연결</button>
            </form>
          )}
        </div>
      </div>
      {hook && (
        <div className="srow" id="notify-switch">
          <div className="l"><b>브리핑 알림</b>{errOf('switch')
            ?? (last ? <span id="notify-last" className={last.ok ? undefined : 'err-t'}>{lastText(last)}</span> : null)}</div>
          <div className="c">
            <Switch checked={on} label="브리핑 알림" onChange={(v) => { setLocal(v); setError(null); saver.current!.save(v); }} />
          </div>
        </div>
      )}
    </section>
  );
}
