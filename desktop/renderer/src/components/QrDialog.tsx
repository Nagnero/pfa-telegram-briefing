// QR 로그인 대화 상자. 앱 틀은 그대로 두고 창 안에서 다시 로그인한다(띠의 'QR 로그인', 설정 계정 줄의 '로그인').
import { useEffect, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import { QrLogin } from '../onboarding/QrStep';

export function QrDialog({ id, open, onClose }: { id: string; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const dlg = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = dlg.current;
    if (!d) return;
    if (open && !d.open) d.showModal?.();
    if (!open && d.open) d.close();
  }, [open]);
  const done = async () => {
    onClose();
    try { await api.reconnect(); } catch { /* 띠와 사이드바가 상태를 다시 보인다 */ }
    await Promise.all([qc.invalidateQueries({ queryKey: qk.state }), qc.invalidateQueries({ queryKey: qk.briefings }),
      qc.invalidateQueries({ queryKey: qk.channels })]);
  };
  return (
    <dialog ref={dlg} className="dlg dlg-wide" id={id} aria-label="QR 로그인" onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <div className="flex items-center"><h2>QR 로그인</h2><span className="sp" />
        <button type="button" className="btn btn-sm" onClick={onClose}>닫기</button></div>
      {open && <QrLogin onDone={done} />}
    </dialog>
  );
}
