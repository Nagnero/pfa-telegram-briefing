// 화면 밝기: 기본은 시스템 설정을 따르고, 설정에서 고정할 수 있다(이 PC에만 저장).
export type Theme = 'system' | 'light' | 'dark';
const KEY = 'pfa.theme';

export function loadTheme(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    return v === 'light' || v === 'dark' ? v : 'system';
  } catch {
    return 'system';
  }
}

export function applyTheme(t: Theme): void {
  const root = document.documentElement;
  if (t === 'system') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', t);
}

export function saveTheme(t: Theme): void {
  try {
    if (t === 'system') localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, t);
  } catch { /* 저장 불가: 이번 실행에만 적용 */ }
  applyTheme(t);
}
