// Claude 연결(요약 담당이 Claude 예약 작업일 때만 둔다): 줄 `Claude 연결`(연결 단추 + 상태값)과 줄 `예약 작업 폴더`(경로 + 복사·열기).
// 설정 > 브리핑과 첫 설정의 AI 연결이 함께 쓴다. 상태는 창이 앞에 올 때 다시 읽는다(lib/focusRefresh).
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import { stamp } from '../lib/time';

export function ConnectRows() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.connect, queryFn: api.connect });
  const [err, setErr] = useState<{ key: 'make' | 'folder'; text: string } | null>(null);
  const make = useMutation({
    mutationFn: api.connectMake,
    onMutate: () => setErr(null),
    onSuccess: (d) => qc.setQueryData(qk.connect, d),
    onError: (e) => setErr({ key: 'make', text: errorMessage(e) }),
  });
  const open = useMutation({
    mutationFn: api.connectFolderOpen,
    onMutate: () => setErr(null),
    onError: (e) => setErr({ key: 'folder', text: errorMessage(e) }),
  });
  const d = q.data;
  const state = !d ? '' : !d.mcpb.made_at ? '안 함' : `${stamp(d.mcpb.made_at)} 만듦${d.mcpb.opened === false ? ' · 열지 못함' : ''}`;
  const path = d?.folder.path ?? null;
  const copy = () => { if (path) void navigator.clipboard?.writeText(path).catch(() => {}); };
  return (
    <>
      <div className="srow">
        <div className="l"><b>Claude 연결</b>{err?.key === 'make' ? <span className="err-t" role="alert">{err.text}</span> : null}</div>
        <div className="c">
          <span className="num" id="connect-state">{state}</span>
          <button type="button" className="btn btn-sm" id="connect-make" disabled={!d || make.isPending} onClick={() => make.mutate()}>연결</button>
        </div>
      </div>
      <div className="srow">
        <div className="l"><b>예약 작업 폴더</b>{err?.key === 'folder' ? <span className="err-t" role="alert">{err.text}</span> : null}</div>
        <div className="c">
          <span className="num min-w-0 break-all text-right" id="connect-folder" title={path ?? undefined}>{d ? (path ?? '없음') : ''}</span>
          <button type="button" className="btn btn-sm" id="connect-copy" disabled={!path} onClick={copy}>복사</button>
          <button type="button" className="btn btn-sm" id="connect-open" disabled={!path || open.isPending} onClick={() => open.mutate()}>열기</button>
        </div>
      </div>
    </>
  );
}
