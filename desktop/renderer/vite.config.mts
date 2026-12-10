// PFA 화면(React) 빌드 설정. 결과물 dist/ 를 Electron 의 pfa://app/ 과 server.py(브라우저 방식)가 그대로 내보낸다.
// 개발 서버(HMR)는 쓰지 않는다: `npm run watch` 로 다시 빌드하고 창에서 Ctrl+R. 실행 경로가 하나라 포트 0개가 개발 중에도 유지된다.
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const root = fileURLToPath(new URL('.', import.meta.url));

export default defineConfig({
  root,
  base: './', // pfa://app/ 과 http://127.0.0.1:8765/ 양쪽에서 같은 상대 경로로 읽힌다
  plugins: [react(), tailwindcss()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    assetsInlineLimit: 0, // CSP(img-src/font-src 'self')에 맞춰 파일로만 내보낸다
    modulePreload: { polyfill: false },
    sourcemap: false,
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    restoreMocks: true,
  },
});
