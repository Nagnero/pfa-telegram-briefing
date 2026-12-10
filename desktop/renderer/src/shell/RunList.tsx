// 사이드바의 브리핑 기록. 하루가 한 묶음: 왼쪽 칸에 날짜('오늘'·'어제'·'12/03 수'), 오른쪽에 그날 만든 브리핑이 최신 시각부터.
// 날짜를 따로 한 줄로 두지 않아 석 달치도 짧다(날짜 머리 줄이 기록 줄만큼 길이를 먹었다). 올해가 아닌 날은 해가 바뀌는 자리에 '2025년' 한 줄.
// 줄: 윗줄에 대표 이름(코어 runs[].names 의 앞 한두 개 + '외 N', 넘치면 말줄임), 아랫줄에 시각 · 항목 N · 질문 N(물은 것이 있을 때) · 요약 없음.
// 이름이 없으면(항목 0개) 아랫줄만. 지금 보는 브리핑(브리핑 화면일 때만)은 aria-current.
// 글 0건인 정한 시각·놓친 브리핑은 보이지 않는다(lib/runs shownRuns, 지금 보는 것이면 보인다).
// 누르면 그 브리핑과 그 대화로 간다. 최신은 '#/briefing'(새 브리핑을 따라감), 지난 것은 '#/briefing/<번호>'.
// 키보드: 목록 전체가 Tab 한 번(지금 보는 줄), ↑↓ PageUp PageDown Home End 로 옮기고 Enter.
import { Fragment, useEffect, useRef, type KeyboardEvent } from 'react';
import type { RunRef } from '../api/types';
import { groupRuns, runHref, runLabel, shownRuns } from '../lib/runs';
import { clock } from '../lib/time';

/** 줄 높이 어림(이름 줄 + 시각 줄). 실제 높이를 못 재면(창 없는 시험) 이 값으로 한 쪽을 센다 */
const ROW_H = 36;

/** 아랫줄의 숫자들. 좁은 칸에서 '항목 / 1' 처럼 끊기지 않게 조각마다 한 덩어리 */
function meta(r: RunRef) {
  const out: string[] = [];
  if (r.items != null) out.push(`항목 ${r.items}`);
  if ((r.questions ?? 0) > 0) out.push(`질문 ${r.questions}`);
  return out.map((t) => <Fragment key={t}>{' · '}<span className="rl-n">{t}</span></Fragment>);
}

function Names({ names }: { names: readonly string[] | undefined }) {
  const l = runLabel(names);
  if (!l) return null;
  return (
    <span className="rl-names" title={l.rest > 0 ? names!.join(', ') : undefined}>
      <span className="rl-nm">{l.text}</span>
      {l.rest > 0 && <span className="rl-rest">외 {l.rest}</span>}
    </span>
  );
}

export function RunList({ runs, current, onPick, autoFocus = false }: {
  runs: readonly RunRef[]; current: number | null; onPick?: () => void; autoFocus?: boolean;
}) {
  const box = useRef<HTMLElement>(null);
  // 지금 보는 줄이 목록 밖에 있으면 보이게('[' ']'·새 브리핑으로 옮겼을 때)
  useEffect(() => {
    if (current == null) return;
    box.current?.querySelector<HTMLElement>(`a[data-run="${current}"]`)?.scrollIntoView?.({ block: 'nearest' });
  }, [current]);
  useEffect(() => {
    if (autoFocus) box.current?.querySelector<HTMLElement>('a[tabindex="0"]')?.focus();
  }, [autoFocus]);
  const shown = shownRuns(runs, current);
  const groups = groupRuns(shown);
  const tab = current ?? shown.at(-1)?.id;
  const onKey = (e: KeyboardEvent<HTMLElement>) => {
    const rows = Array.from(e.currentTarget.querySelectorAll<HTMLAnchorElement>('a.rl-row'));
    const i = rows.indexOf(document.activeElement as HTMLAnchorElement);
    // 한 쪽: 목록 높이에 드는 줄 수(줄 높이는 지금 줄을 잰다)
    const rowH = rows[i]?.getBoundingClientRect().height || ROW_H;
    const page = Math.max(1, Math.floor((e.currentTarget.clientHeight || 280) / rowH) - 1);
    const to = { ArrowDown: i + 1, ArrowUp: i - 1, PageDown: i + page, PageUp: i - page, Home: 0, End: rows.length - 1 }[e.key];
    if (to === undefined || i < 0) return;
    e.preventDefault();
    const row = rows[Math.min(rows.length - 1, Math.max(0, to))];
    row?.focus();
    row?.scrollIntoView?.({ block: 'nearest' });
  };
  return (
    <nav className="rl" id="runs" ref={box} aria-label="브리핑 기록" onKeyDown={onKey}>
      {groups.map((g, i) => (
        <Fragment key={g.key}>
        {g.year && g.year !== groups[i - 1]?.year && <div className="rl-year num" aria-hidden="true">{g.year}년</div>}
        <section className="rl-g" aria-label={g.title}>
          <div className="rl-day num" title={g.title} aria-hidden="true">{g.label}</div>
          {g.runs.map((r) => (
            <a key={r.id} href={runHref(runs, r.id)} className="rl-row num" data-run={r.id}
              aria-current={r.id === current ? 'true' : undefined} tabIndex={r.id === tab ? 0 : -1} onClick={onPick}>
              <Names names={r.names} />
              <span className="rl-meta"><b>{clock(r.created_at)}</b>{meta(r)}{r.status === 'ready_degraded' && <>{' · '}<span className="rl-warn">요약 없음</span></>}</span>
            </a>
          ))}
        </section>
        </Fragment>
      ))}
    </nav>
  );
}
