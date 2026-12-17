// 요약 담당이 Claude 예약 작업일 때만 두는 두 줄: `예약 작업 폴더`(경로 + 선택·복사·열기)와 `Claude 데스크톱 채팅 연결`(설치 창 열기 단추 + 상태값).
// 예약 작업 폴더: 보통은 Claude 가 설정 대화의 폴더로 정한다(MCP set_task_folder). 여기서는 사용자가 직접 고르거나 바꾼다:
//   `선택`이 폴더 고르기 창을 띄우고, 고른 폴더에 PFA 설정 파일 두 개(.mcp.json, .claude/settings.json)만 쓴다. 고른 뒤에는 `변경`.
// Claude 데스크톱 채팅 연결: 예약 작업과는 상관없다. Claude 데스크톱 설치 파일(.mcpb)을 만들어 열면 Claude 데스크톱이 설치 창을 띄운다.
//   그 창에서 설치를 눌렀는지는 앱이 알 수 없어 상태값은 `설치 창 띄움 · 시각`까지만 말한다.
// 설정 > 브리핑과 첫 설정의 AI 연결이 함께 쓴다. 상태는 창이 앞에 올 때 다시 읽는다(lib/focusRefresh).
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage, qk } from '../api/client';
import type { ConnectState } from '../api/types';
import { stamp } from '../lib/time';

const FOLDER_STATE: Record<string, string | undefined> = {
  missing_folder: '폴더 없음',
  missing_files: 'PFA 설정 파일 없음',
  foreign: '다른 Claude 설정 있음',
};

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
  const pick = useMutation({
    // 폴더 고르기 창에서 취소하면(null) 아무것도 바꾸지 않는다
    mutationFn: async (): Promise<ConnectState | null> => {
      const picked = await window.pfa?.pickFolder?.();
      return picked ? api.connectFolderSet(picked) : null;
    },
    onMutate: () => setErr(null),
    onSuccess: (d) => { if (d) qc.setQueryData(qk.connect, d); },
    onError: (e) => setErr({ key: 'folder', text: errorMessage(e) }),
  });
  const open = useMutation({
    mutationFn: api.connectFolderOpen,
    onMutate: () => setErr(null),
    onError: (e) => setErr({ key: 'folder', text: errorMessage(e) }),
  });
  const d = q.data;
  const state = !d ? '' : !d.mcpb.made_at ? '안 함' : d.mcpb.opened === false ? '열지 못함' : `설치 창 띄움 · ${stamp(d.mcpb.made_at)}`;
  const path = d?.folder.path ?? null;
  // 고른 폴더가 온전하지 않으면 상태값(없어짐 / PFA 설정 파일 빠짐 / PFA 가 만들지 않은 Claude 설정이 들어 있음).
  // 없어짐·빠짐은 '변경'으로 다시 고르면 맞춘다. 다른 Claude 설정이 들어 있으면 PFA 는 덮어쓰지 않는다: 그 파일을 치우거나 다른 폴더를 고른다
  const folderState = FOLDER_STATE[d?.folder.state ?? 'ok'] ?? null;
  const copy = () => { if (path) void navigator.clipboard?.writeText(path).catch(() => {}); };
  return (
    <>
      <div className="srow">
        {/* 경로는 길다: 이름 아래 줄에 두고(줄바꿈 허용) 오른쪽에는 단추만 둔다 */}
        <div className="l">
          <b>예약 작업 폴더</b>
          <span className="num block break-all" id="connect-folder" title={path ?? undefined}>{d ? (path ?? '없음') : ''}</span>
          {folderState ? <span className="warn-t block" id="connect-folder-state">{folderState}</span> : null}
          {err?.key === 'folder' ? <span className="err-t block" role="alert">{err.text}</span> : null}
        </div>
        <div className="c">
          <button type="button" className="btn btn-sm" id="connect-pick" disabled={!d || pick.isPending} onClick={() => pick.mutate()}>{path ? '변경' : '선택'}</button>
          <button type="button" className="btn btn-sm" id="connect-copy" disabled={!path} onClick={copy}>복사</button>
          <button type="button" className="btn btn-sm" id="connect-open" disabled={!path || open.isPending || d?.folder.state === 'missing_folder'} onClick={() => open.mutate()}>열기</button>
        </div>
      </div>
      <div className="srow">
        <div className="l"><b>Claude 데스크톱 채팅 연결</b>{err?.key === 'make' ? <span className="err-t" role="alert">{err.text}</span> : null}</div>
        <div className="c">
          <span className="num" id="connect-state">{state}</span>
          <button type="button" className="btn btn-sm" id="connect-make" disabled={!d || make.isPending} onClick={() => make.mutate()}>설치 창 열기</button>
        </div>
      </div>
    </>
  );
}
