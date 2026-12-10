// pfa://app/ 주소를 화면 빌드 결과(renderer/dist)의 파일로 바꿔 준다. Electron 없이 시험할 수 있게 main.js 와 분리했다.
const path = require('node:path');
const fs = require('node:fs');

const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.txt': 'text/plain; charset=utf-8',
  '.ico': 'image/x-icon',
};

// 화면이 할 수 있는 일을 묶는다: 스크립트·스타일·글꼴은 앱 안의 파일만, 그림은 앱 파일과 data:(QR·아이콘),
// 바깥 주소로의 요청·프레임·폼 전송은 없음. renderer/index.html 의 meta 와 같은 내용에 frame-ancestors 를 더했다.
const CSP = [
  "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:", "font-src 'self'",
  "connect-src 'self'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
].join('; ');

/**
 * @param {string} distDir 화면 빌드 폴더
 * @param {string} pathname 요청 주소의 경로(/, /assets/x.js …)
 * @returns {{status: number, file?: string, headers: Record<string,string>}}
 */
function resolveStatic(distDir, pathname) {
  let rel;
  try { rel = decodeURIComponent(pathname); } catch { return { status: 400, headers: {} }; }
  if (rel === '/' || rel === '') rel = '/index.html';
  if (rel.includes('\0')) return { status: 400, headers: {} };
  const root = path.resolve(distDir);
  const target = path.normalize(path.join(root, rel));
  if (!target.startsWith(root + path.sep)) return { status: 404, headers: {} };
  let stat = null;
  try { stat = fs.statSync(target); } catch { /* 없음 */ }
  if (!stat || !stat.isFile()) return { status: rel === '/favicon.ico' ? 204 : 404, headers: {} };
  const type = TYPES[path.extname(target).toLowerCase()];
  if (!type) return { status: 404, headers: {} }; // 모르는 종류의 파일은 내보내지 않는다
  return {
    status: 200,
    file: target,
    headers: {
      'Content-Type': type,
      'Content-Security-Policy': CSP,
      'X-Content-Type-Options': 'nosniff',
      'Cache-Control': 'no-store',
    },
  };
}

module.exports = { resolveStatic, CSP, TYPES };
