// 첫 실행: 전체 화면 연결 흐름. 왼쪽에 단계 4개, 오른쪽에 지금 할 일 하나.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { AppState } from '../api/types';
import { refreshOnboardingOnFocus, useFocusRefresh } from '../lib/focusRefresh';
import { STEP_OF, allowedView, stageIndex, type Stage } from '../lib/stage';
import { KeyStep } from './KeyStep';
import { QrStep } from './QrStep';
import { ChannelsStep } from './ChannelsStep';
import { AiStep } from './AiStep';
import { InterestsStep } from './InterestsStep';

type Screen = Exclude<Stage, 'app'>;

export function Onboarding({ state, reached, onAiDone, onFinish }: {
  state: AppState;
  /** 지금까지 끝낸 것으로 볼 때 사용자가 있어야 할 화면 */
  reached: Screen;
  onAiDone: () => void;
  onFinish: () => void;
}) {
  useFocusRefresh(refreshOnboardingOnFocus); // 첫 설정 중 MCP 서버가 바꾼 채널·관심·요약 담당을 창이 앞에 올 때 다시 읽는다
  const [want, setWant] = useState<Stage | null>(null);
  const view = allowedView(want, reached) as Screen;
  const forward = () => setWant(null);
  // 있어야 할 화면이 바뀌면(단계를 끝냈거나 로그인이 풀렸거나) 되돌아가 보던 화면은 잊는다.
  useEffect(() => { setWant(null); }, [reached]);

  // 화면이 바뀌면 제목으로 초점을 옮긴다(키보드·화면 낭독기 사용자가 바뀐 것을 알 수 있게).
  const mainRef = useRef<HTMLElement>(null);
  useEffect(() => {
    mainRef.current?.querySelector<HTMLElement>('h1')?.focus();
  }, [view]);

  const steps: { label: string; sub: string; to: Screen }[] = [
    { label: '텔레그램 연결', sub: state.has_keys ? '키 저장됨' : '', to: state.has_keys ? 'qr' : 'key' },
    { label: '채널 고르기', sub: state.channels_selected ? `${state.channels_selected}곳` : '', to: 'channels' },
    { label: 'AI 연결', sub: '', to: 'ai' },
    { label: '관심', sub: '', to: 'interests' },
  ];
  const cur = STEP_OF[view];
  const reachedStep = STEP_OF[reached];

  let screen: ReactNode;
  if (view === 'key') screen = <KeyStep hasKeys={state.has_keys} onSaved={forward} onBack={state.has_keys ? () => setWant('qr') : undefined} />;
  else if (view === 'qr') screen = <QrStep state={state} onEditKeys={() => setWant('key')} onContinue={forward} canContinue={stageIndex(reached) > stageIndex('qr')} />;
  else if (view === 'channels') screen = <ChannelsStep onSaved={forward} />;
  else if (view === 'ai') screen = <AiStep onDone={() => { forward(); onAiDone(); }} />;
  else screen = <InterestsStep onFinish={onFinish} />;

  return (
    <div className="ob" data-screen={view}>
      <aside className="ob-side">
        <div className="brand">PFA</div>
        <ol className="ob-steps" aria-label="연결 순서">
          {steps.map((s, i) => {
            const cls = i === cur ? 'st now' : i < reachedStep ? 'st done' : 'st';
            const body = <span>{s.label}{s.sub && (i === cur || (i === 1 && i < reachedStep && state.channels_selected > 0)) && <small>{s.sub}</small>}</span>;
            return (
              <li key={s.label} aria-current={i === cur ? 'step' : undefined}>
                {i !== cur && i <= reachedStep
                  ? <button type="button" className={cls} onClick={() => setWant(s.to)}>{body}</button>
                  : <div className={cls} aria-disabled={i > reachedStep || undefined}>{body}</div>}
              </li>
            );
          })}
        </ol>
      </aside>
      <main className="ob-main" ref={mainRef}>
        <div className="in">{screen}</div>
      </main>
    </div>
  );
}
