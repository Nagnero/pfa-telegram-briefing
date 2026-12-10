// 출처: 이 소식(또는 대화 답 한 줄)을 뒷받침하는 텔레그램 글. 항목의 '출처' 줄과 대화 답이 같은 칩·같은 팝업을 쓴다.
// 칩: 채운 바탕에 '채널 시각'(브리핑 날짜와 다른 날이면 '채널 12/03 17:30'), 같은 글을 퍼 나른 채널이 있으면 '외 N곳'.
// 칩을 누르면 그 줄 바로 아래에 원문 발췌가 뜬다(머리 '출처 · 채널 · 12/03 17:30'). 원문은 평소 브라우저로 연다(main.js 가 https 만 바깥으로).
// 예전 맥락(이전 소식)은 PastList 가 따로 그린다: 칩·팝업을 같이 쓰지 않는다.
import { useEffect } from 'react';
import type { Source } from '../api/types';
import { ExtLink } from '../components/basics';
import { stamp } from '../lib/time';

/** 칩 시각: 브리핑 날짜(day='12/04')와 같은 날이면 시각만 */
export function chipTime(iso: string, day: string): string {
  const s = stamp(iso);
  return s.slice(0, 5) === day ? s.slice(6) : s;
}

export function CiteChip({ s, day, open, onToggle }: { s: Source; day: string; open: boolean; onToggle: () => void }) {
  return (
    <button type="button" className={`cite num${open ? ' on' : ''}`} aria-expanded={open} data-src={s.id} onClick={onToggle}>
      {s.channel} {chipTime(s.date, day)}{s.also?.length ? <> <span className="cite-also">외 {s.also.length}곳</span></> : null}
    </button>
  );
}

export function SourcePop({ src, onClose }: { src: Source; onClose: () => void }) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, [onClose]);
  const also = src.also ?? [];
  return (
    <div className="pop" role="dialog" aria-label={`${src.channel} 원문`} data-pop={src.id}>
      <div className="h">
        <span className="pop-k">출처</span><span>{src.channel}</span><span className="num">{stamp(src.date)}</span><span className="sp" />
        <button type="button" className="linkish" onClick={onClose}>닫기</button>
      </div>
      <q>{src.excerpt}</q>
      <div className="acts">
        {src.link && <ExtLink href={src.link} className="link">원문 열기</ExtLink>}
        {also.map((a) => {
          // 같은 날이면 시각만, 다른 날이면 날짜까지(칩과 같은 규칙)
          const label = a.date ? `${a.channel} ${chipTime(a.date, stamp(src.date).slice(0, 5))}` : a.channel;
          return a.link
            ? <ExtLink key={a.channel} href={a.link} className="t3">{label}</ExtLink>
            : <span key={a.channel} className="t3">{label}</span>;
        })}
      </div>
    </div>
  );
}
