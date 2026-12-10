// 창 단축키. Electron 기본 메뉴(File/Edit/View…)는 쓰지 않는다(main.js 가 Menu.setApplicationMenu(null)).
// 기본 메뉴가 있으면 Ctrl+W 한 번에 앱이 꺼지고(정한 시각 브리핑도 멈춤), Ctrl+R 이 쓰던 질문을 지우고, Alt 가 영어 메뉴를 띄운다.
// 남기는 것: 복사·붙여넣기·잘라내기·전체 선택·실행 취소(입력칸이 메뉴 없이 처리한다), 확대·축소·원래 크기(여기서 처리).
// 개발용 다시 읽기(Ctrl+R·F5)·개발자 도구(Ctrl+Shift+I·F12)는 환경 변수 PFA_DEV=1 일 때만.

/** before-input-event 의 input 하나 → 할 일('zoomIn' | 'zoomOut' | 'zoomReset' | 'reload' | 'devtools' | null) */
function shortcutAction(input, dev = false) {
  if (!input || input.type !== 'keyDown') return null;
  const ctrl = !!(input.control || input.meta);
  const key = String(input.key || '');
  const code = String(input.code || '');
  if (ctrl && !input.alt) {
    if (key === '+' || key === '=' || code === 'NumpadAdd' || code === 'Equal') return 'zoomIn';
    if (key === '-' || key === '_' || code === 'NumpadSubtract' || code === 'Minus') return 'zoomOut';
    if (key === '0' || code === 'Numpad0' || code === 'Digit0') return 'zoomReset';
  }
  if (!dev) return null;
  if ((ctrl && !input.shift && (key.toLowerCase() === 'r' || code === 'KeyR')) || key === 'F5') return 'reload';
  if ((ctrl && input.shift && (key.toLowerCase() === 'i' || code === 'KeyI')) || key === 'F12') return 'devtools';
  return null;
}

const ZOOM_MIN = -3;
const ZOOM_MAX = 3;

/** 확대 단계(Electron zoom level, 0 = 100%) 다음 값 */
function nextZoom(level, action) {
  if (action === 'zoomReset') return 0;
  const step = action === 'zoomIn' ? 0.5 : action === 'zoomOut' ? -0.5 : 0;
  return Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, (Number(level) || 0) + step));
}

module.exports = { shortcutAction, nextZoom };
