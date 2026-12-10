// 읽을 채널 고르기. 저장된 선택이 없으면 경제 채널로 보이는 것을 먼저 골라 두고 확인만 받는다.
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import { ChannelPicker } from '../components/ChannelPicker';
import { ErrorNote, Skeleton, useDelayed } from '../components/basics';
import { initialPick } from '../lib/channels';

const sameSet = (s: Set<number>, key: string | null): boolean => [...s].sort((a, b) => a - b).join(',') === key;

export function ChannelsStep({ onSaved }: { onSaved: () => void }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: qk.channels, queryFn: api.channels });
  const [picked, setPicked] = useState<Set<number> | null>(null);
  const [guessed, setGuessed] = useState(0);
  // 서버가 가진 선택(다른 프로세스, 예: MCP 서버가 바꿀 수 있다)이 바뀌면 사용자가 고치지 않은 때만 화면 선택을 따라간다.
  // 이미 고치던 선택은 덮지 않는다. base = 마지막으로 화면에 맞춘 서버 선택.
  const base = useRef<string | null>(null);
  useEffect(() => {
    if (!list.data) return;
    const first = initialPick(list.data);
    const key = [...first.ids].sort((a, b) => a - b).join(',');
    if (picked && base.current === key) return;
    if (picked && !sameSet(picked, base.current)) return; // 고치던 중
    base.current = key;
    setPicked(new Set(first.ids));
    setGuessed(first.guessed ? first.ids.length : 0);
  }, [list.data, picked]);

  const save = useMutation({
    mutationFn: () => api.saveChannels([...(picked ?? [])]),
    onSuccess: async () => {
      await Promise.all([qc.invalidateQueries({ queryKey: qk.state }), qc.invalidateQueries({ queryKey: qk.channels })]);
      onSaved();
    },
  });
  const slow = useDelayed(list.isPending);
  const total = list.data?.length ?? 0;
  const count = picked?.size ?? 0;

  return (
    <>
      <h1 tabIndex={-1}>읽을 채널 고르기</h1>
      {list.data && (
        <p className="lead" id="ch-lead">
          {!total ? '구독 중인 채널 없음' : guessed ? `구독 ${total}곳 · 경제 채널 ${guessed}곳 미리 고름` : `구독 ${total}곳`}
        </p>
      )}

      {list.isPending && slow && <div className="mt-5"><Skeleton rows={3} label="채널 목록 읽는 중" /></div>}
      {list.error ? <div className="mt-5" id="ch-err"><ErrorNote error={list.error} onRetry={() => list.refetch()} /></div> : null}
      {list.data && !total && (
        <div className="mt-5"><button type="button" className="btn" onClick={() => list.refetch()}>다시 읽기</button></div>
      )}
      {list.data && total > 0 && picked && <ChannelPicker channels={list.data} picked={picked} onChange={setPicked} />}
      {save.error ? <div className="mt-4"><ErrorNote error={save.error} /></div> : null}

      <div className="ob-foot">
        <span className="num" id="ch-count"><strong>{count}곳</strong> 고름</span>
        <span className="sp" />
        <button type="button" className="btn btn-pri btn-lg" disabled={!count || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? '저장 중' : '계속'}
        </button>
      </div>
    </>
  );
}
