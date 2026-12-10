// 화면 훑기: 진짜 Python 코어를 가짜 텔레그램·가짜 AI 로 띄워(core-flow 와 같은 격리) 첫 실행부터 앱 틀까지 모든 화면을
// 1280×800 · 900×700 · 800×600 · 640×600(창 최소 폭), 라이트·다크로 찍고, 화면마다 모양을 자동으로 잰다.
//   - 가로 넘침(문서가 창보다 넓음), 창 밖으로 나간 요소
//   - 잘림: 자기 글이 칸보다 넓은데 잘리는 칸(말줄임 포함), 입력 칸 값이 칸보다 넓음, 잘라 내는 부모 밖으로 나간 요소
//   - 겹침: flex·grid 안의 형제끼리 4px² 넘게 겹침
//   - 안쪽 가로 스크롤이 생긴 상자
// 실행: cd desktop && npm run build && node test/e2e/sweep.e2e.js --out <증거 폴더>
// 결과: <out>/NN-<화면>-<폭>-<light|dark>.png, <out>/sweep.json(화면·크기·테마별 측정), <out>/sheet-<화면>.png(6장 한 장에)
// 실제 텔레그램·AI 는 쓰지 않는다(PFA_FAKE_TG, PFA_FAKE_LLM). 데이터는 임시 폴더, 키링은 시험용 서비스.
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const { _electron: electron } = require('playwright');
const L = require('./lib');

const argOut = process.argv.indexOf('--out');
const OUT = path.resolve(argOut > 0 ? process.argv[argOut + 1]
  : path.join(os.tmpdir(), 'pfa-e2e-evidence', 'sweep-' + new Date().toISOString().replace(/[:.]/g, '-')));
fs.mkdirSync(OUT, { recursive: true });
const SIZES = [[1280, 800], [900, 700], [800, 600], [640, 600]];
const THEMES = ['light', 'dark'];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 페이지 안에서 재는 함수(문자열로 넘기지 않고 evaluate 에 그대로 준다)
function audit() {
  const W = window.innerWidth;
  const out = { overflowX: document.documentElement.scrollWidth - W, offscreen: [], clipped: [], overlap: [], hscroll: [] };
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !el.closest('[aria-hidden="true"], .sr-only');
  };
  const name = (el) => {
    const cls = typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '';
    const t = (el.value || el.innerText || el.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 24);
    return `${el.id ? '#' + el.id : el.tagName.toLowerCase() + cls}${t ? ` "${t}"` : ''}`;
  };
  const push = (arr, v) => { if (!arr.includes(v)) arr.push(v); };
  const LEAF = 'button, a, th, td, label, h1, h2, h3, h4, b, .bar-stat, .wait, .tok, .opt, .tp-btn, .hint, .st-line, input, select, textarea';
  for (const el of document.querySelectorAll(LEAF)) {
    if (!vis(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.right > W + 1 || r.left < -1) push(out.offscreen, name(el));
    const cs = getComputedStyle(el);
    if (el.matches('input:not([type="checkbox"]):not([type="radio"]), select')) {
      if (el.scrollWidth > el.clientWidth + 1) push(out.clipped, `${name(el)} 값이 칸보다 넓음`);
    } else if ((cs.overflowX !== 'visible' || cs.textOverflow === 'ellipsis') && el.scrollWidth > el.clientWidth + 1 && !el.matches('textarea')) {
      push(out.clipped, `${name(el)} 글이 잘림(${el.scrollWidth}>${el.clientWidth})`);
    }
    // 잘라 내는 가장 가까운 부모 밖으로 나갔나
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const pcs = getComputedStyle(p);
      if (pcs.overflowX === 'visible' && pcs.overflowY === 'visible') continue;
      const pr = p.getBoundingClientRect();
      if ((pcs.overflowX === 'hidden' || pcs.overflowX === 'clip') && (r.right > pr.right + 1 || r.left < pr.left - 1)) push(out.clipped, `${name(el)} ⊄ ${name(p)}`);
      break;
    }
  }
  for (const p of document.querySelectorAll('*')) {
    const cs = getComputedStyle(p);
    if ((cs.overflowX === 'auto' || cs.overflowX === 'scroll') && p.scrollWidth > p.clientWidth + 1 && vis(p)) push(out.hscroll, `${name(p)} (${p.scrollWidth}>${p.clientWidth})`);
    if (!/flex|grid/.test(cs.display) || !vis(p)) continue;
    const kids = Array.from(p.children).filter((k) => vis(k) && !/absolute|fixed/.test(getComputedStyle(k).position));
    if (kids.length < 2 || kids.length > 40) continue;
    const rs = kids.map((k) => k.getBoundingClientRect());
    for (let i = 0; i < kids.length; i++) {
      for (let j = i + 1; j < kids.length; j++) {
        const a = rs[i]; const b = rs[j];
        const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (w > 2 && h > 2 && w * h > 4) push(out.overlap, `${name(kids[i])} × ${name(kids[j])} (${Math.round(w)}×${Math.round(h)})`);
      }
    }
  }
  return out;
}

async function main() {
  const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'pfa-e2e-sweep-'));
  const FEED = path.join(DATA, 'feed.jsonl');
  const env = { ...L.isolatedEnv(DATA), PFA_FAKE_TG: '1', PFA_FAKE_LLM: '1', PFA_FAKE_DISCORD: '1', PFA_COLLECT_GAP: '0.05', PFA_TICK_SECONDS: '3600', PFA_FAKE_TG_FEED: FEED };
  L.keyringTest('delete');
  console.log(`증거 폴더: ${OUT}\n임시 데이터: ${DATA}`);
  const app = await electron.launch({ executablePath: L.ELECTRON_EXE, args: L.APP_ARGS, cwd: L.APP_CWD, env: L.assertFakeTaskjob(env), timeout: 60_000 });
  const pid = app.process().pid;
  fs.writeFileSync(path.join(OUT, 'run.json'), JSON.stringify({ electronPid: pid, data: DATA }, null, 2));
  await app.evaluate(({ shell }) => { globalThis.__opened = []; shell.openExternal = async (url) => { globalThis.__opened.push(url); }; });
  const win = await app.firstWindow();
  const errors = [];
  win.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  win.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  const report = [];
  let n = 0;
  const setSize = async (w, h) => {
    await app.evaluate(({ BrowserWindow }, [cw, ch]) => BrowserWindow.getAllWindows()[0].setContentSize(cw, ch), [w, h]);
    await sleep(350);
  };
  const setTheme = (t) => win.evaluate((x) => document.documentElement.setAttribute('data-theme', x), t);
  /** 한 화면을 4폭 × 2테마로. prepare 는 크기·테마를 바꾼 뒤마다 다시 부른다(팝업 다시 열기 등). */
  const sweep = async (screen, prepare = async () => {}) => {
    for (const theme of THEMES) {
      for (const [w, h] of SIZES) {
        await setSize(w, h);
        await setTheme(theme);
        await prepare();
        await win.evaluate(() => document.fonts.ready);
        await sleep(150);
        const a = await win.evaluate(audit);
        const file = `${String(++n).padStart(2, '0')}-${screen}-${w}-${theme}.png`;
        await win.screenshot({ path: path.join(OUT, file) });
        report.push({ screen, w, theme, file, ...a });
        const bad = a.overflowX > 0 || a.offscreen.length || a.clipped.length || a.overlap.length;
        console.log(`${bad ? 'LOOK' : 'ok  '} ${screen} ${w} ${theme}${a.overflowX > 0 ? ` 가로넘침 ${a.overflowX}px` : ''}`
          + `${a.offscreen.length ? ` 창밖 ${a.offscreen.length}` : ''}${a.clipped.length ? ` 잘림 ${a.clipped.length}` : ''}${a.overlap.length ? ` 겹침 ${a.overlap.length}` : ''}`
          + `${a.hscroll.length ? ` 안쪽가로스크롤 ${a.hscroll.length}` : ''}`);
      }
    }
    await setSize(1280, 800);
    await setTheme('light');
  };
  const screen = (s, timeout = 30_000) => (s.startsWith('app')
    ? win.locator(s === 'app' ? '.app' : `.app[data-view="${s.slice(4)}"]`).waitFor({ state: 'visible', timeout })
    : win.locator(`.ob[data-screen="${s}"]`).waitFor({ state: 'visible', timeout }));
  const top = () => win.evaluate(() => { document.querySelector('.main, .ob-main')?.scrollTo(0, 0); window.scrollTo(0, 0); });

  try {
    await win.waitForURL((u) => u.toString().startsWith('pfa://app/'), { timeout: 60_000 });
    // ── 첫 실행 ──
    await screen('key', 60_000);
    await sweep('key');
    await win.fill('#api_id', '12345678');
    await win.fill('#api_hash', '0123456789abcdef0123456789abcdef');
    await sweep('key-filled');
    await win.click('#keys-submit');
    await screen('channels', 60_000);
    await win.locator('.ob-list tbody tr').first().waitFor({ timeout: 30_000 });
    await sweep('channels');
    await win.getByRole('button', { name: '계속' }).click();
    await screen('ai', 30_000);
    await win.locator('#llm-rows [data-provider]').first().waitFor({ timeout: 30_000 });
    await sweep('ai');
    await win.locator('[data-provider="claude"] [data-act="test"]').click();
    await win.locator('[data-provider="claude"][data-phase="ready"]').waitFor({ timeout: 30_000 });
    await sweep('ai-ready');
    await win.click('#ai-next');
    await screen('interests', 30_000);
    await win.locator('#int-sectors button.opt').first().waitFor({ timeout: 15_000 });
    for (const [k, v] of [['stocks', '한빛전자'], ['stocks', '세종바이오']]) { await win.fill(`#int-${k}`, v); await win.locator(`#int-${k}`).press('Enter'); }
    await win.locator('#int-sectors button.opt[data-opt="반도체"]').click();
    await win.locator('#int-sectors button.opt[data-opt="2차전지"]').click();
    await sweep('interests');
    await win.click('#int-save');
    // ── 앱 틀: 첫 수집 → 검토 ──
    await screen('app:briefing', 30_000);
    await win.locator('#ch-review tbody tr').first().waitFor({ timeout: 90_000 });
    await sweep('review');
    await win.click('#rv-save');
    await win.locator('#briefing-doc').waitFor({ timeout: 90_000 });
    await sweep('briefing', top);
    // 출처 원문 팝업
    await sweep('briefing-source', async () => {
      if (!(await win.locator('.pop').count())) await win.locator('[data-item] .it-src button.cite').first().click();
      await win.locator('.pop').waitFor({ timeout: 5000 });
    });
    await win.keyboard.press('Escape');
    // 이전 소식 펼침(그 줄 아래)
    await sweep('briefing-past', async () => {
      const it = win.locator('[data-item]').filter({ has: win.locator('.it-past') }).first();
      if (!(await win.locator('.past-open').count())) await it.locator('.past-row').first().click();
      await win.locator('.past-open').first().evaluate((e) => e.closest('[data-item]').scrollIntoView({ block: 'start' }));
    });
    await win.locator('.past-row[aria-expanded="true"]').first().click();
    // 대화: 질문 하나 + 웹 검색 질문 하나(가짜 AI)
    await win.locator('[data-item]').first().getByRole('button', { name: '더 알려줘' }).click();
    await win.locator('#conv .a').first().waitFor({ timeout: 30_000 });
    // 답을 기다리는 동안은 보내지 않으므로 답이 끝난 뒤 묻는다
    await win.waitForFunction(() => !document.querySelector('#conv .wait'), null, { timeout: 30_000 });
    await win.getByRole('switch', { name: '웹 검색' }).click();
    await win.fill('#ask', '세종바이오 임상 일정');
    await win.locator('#ask').press('Enter');
    await win.locator('#conv a.cite-web').first().waitFor({ timeout: 30_000 });
    await sweep('briefing-chat', () => win.evaluate(() => { const m = document.querySelector('.main'); m.scrollTo(0, m.scrollHeight); }));
    // 새 글 읽고 만들기(새 글 0건) → 상태값
    await top();
    await win.click('#brief-now');
    await win.waitForFunction(() => /새 글 없음/.test(document.querySelector('#brief-running')?.innerText || ''), null, { timeout: 60_000 });
    await sweep('briefing-no-new', top);
    // 지난 브리핑(새 글 넣고 하나 더 만든 뒤 첫 브리핑): 위 막대 '지난 브리핑' + '최신으로', 사이드바 기록(좁은 창은 펼친 사이드바)
    fs.appendFileSync(FEED, JSON.stringify({ channel: 'disclose_bot', text: '[공시] 한빛전자 3분기 잠정실적\n한빛전자는 3분기 영업이익이 2조 1천억 원으로 잠정 집계됐다고 공시했다.' }) + '\n', 'utf8');
    const firstRun = Number(await win.getAttribute('#briefing-doc', 'data-run'));
    await win.click('#brief-now');
    await win.waitForFunction((r) => Number(document.querySelector('#briefing-doc')?.dataset.run) > r, firstRun, { timeout: 90_000 });
    await win.waitForFunction(() => !document.querySelector('#brief-running[data-state="running"]'), null, { timeout: 60_000 });
    fs.rmSync(FEED, { force: true });
    await win.evaluate((r) => { window.location.hash = `#/briefing/${r}`; }, firstRun);
    await win.locator(`#briefing-doc[data-run="${firstRun}"]`).waitFor({ timeout: 10_000 });
    await sweep('briefing-old', top);
    await sweep('briefing-history', async () => {
      await top();
      if (await win.locator('#side-runs').isVisible().catch(() => false)) { await win.click('#side-runs'); await win.locator('#runs').waitFor({ timeout: 5000 }); }
    });
    await win.keyboard.press('Escape');
    await win.evaluate(() => { window.location.hash = '#/briefing'; });
    // ── 채널 ──
    await win.locator('.nav a', { hasText: '채널' }).click();
    await screen('app:channels');
    await win.locator('#ch-review tbody tr').first().waitFor({ timeout: 30_000 });
    await win.waitForFunction(() => !document.querySelector('#pick-counting'), null, { timeout: 30_000 });
    await win.locator('#ch-review td.r', { hasText: '≈' }).first().waitFor({ timeout: 30_000 });
    await sweep('channels-view');
    // 하나를 바꾸면 위 막대에 바뀐 수 + 취소·저장
    await win.locator('#ch-review tbody tr:not([data-on]) input.cb').first().click();
    await sweep('channels-diff');
    await win.click('#ch-cancel');
    // ── 설정 ──
    await win.locator('.nav a', { hasText: '설정' }).click();
    await screen('app:settings');
    for (const id of ['telegram', 'ai', 'brief', 'notify', 'interests', 'display', 'diagnostics']) {
      await win.evaluate((x) => { window.location.hash = `#/settings/${x}`; }, id);
      await win.locator(`#set-${id}`).waitFor({ timeout: 15_000 });
      await sleep(300);
      await sweep(`settings-${id}`, async () => { await win.evaluate((x) => document.getElementById(`set-${x}`)?.scrollIntoView({ block: 'start' }), id); });
    }
    // 알림: 가짜 디스코드(PFA_FAKE_DISCORD)에 연결하고 시험 보내기를 한 뒤(마지막 결과 줄까지)
    await win.evaluate(() => { window.location.hash = '#/settings/notify'; });
    await win.locator('#hook-url:not([disabled])').waitFor({ timeout: 15_000 });
    await win.fill('#hook-url', 'https://discord.com/api/webhooks/100000000000000001/FAKE_webhook_token_for_sweep_only_012345');
    await win.click('#notify-connect');
    await win.locator('#notify-test').waitFor({ timeout: 15_000 });
    await win.click('#notify-test');
    await win.locator('#notify-last').waitFor({ timeout: 15_000 });
    await sweep('settings-notify-on', async () => { await win.evaluate(() => document.getElementById('set-notify')?.scrollIntoView({ block: 'start' })); });
    await win.evaluate(() => { window.location.hash = '#/settings/brief'; });
    await sweep('settings-time-picker', async () => {
      if (!(await win.locator('.tp-pop').count())) await win.click('#brief-time');
      await win.locator('.tp-pop').waitFor({ timeout: 5000 });
    });
    await win.keyboard.press('Escape');

    fs.writeFileSync(path.join(OUT, 'sweep.json'), JSON.stringify(report, null, 2));
    console.log(`콘솔 오류 ${errors.length}건${errors.length ? ': ' + JSON.stringify(errors.slice(0, 5)) : ''}`);
  } finally {
    const tree = L.processTree(pid);
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close()).catch(() => {});
    await sleep(2500);
    L.killTree(pid);
    await sleep(500);
    const left = L.alivePids(tree.map((p) => p.pid));
    console.log(`남은 프로세스 ${left.length}개${left.length ? ' ' + JSON.stringify(left) : ''}`);
    L.keyringTest('delete');
    fs.rmSync(DATA, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
  }
  // 화면마다 6장을 한 장으로(폭 3 × 테마 2), 눈으로 훑기 쉽게
  const code = String.raw`
import json, sys, os
from PIL import Image
out = sys.argv[1]
rows = json.load(open(os.path.join(out, 'sweep.json'), encoding='utf-8'))
by = {}
for r in rows: by.setdefault(r['screen'], []).append(r)
for s, rs in by.items():
    ims = [Image.open(os.path.join(out, r['file'])) for r in rs]
    k = 0.5
    cw = [int(w * k) for w in (1280, 900, 800, 640)]
    ch = [int(h * k) for h in (800, 700, 600, 600)]
    sheet = Image.new('RGB', (sum(cw) + 40, max(ch) * 2 + 30), (128, 128, 128))
    for i, (r, im) in enumerate(zip(rs, ims)):
        col, row = i % 4, i // 4
        im = im.convert('RGB').resize((cw[col], ch[col]))
        sheet.paste(im, (sum(cw[:col]) + 10 * (col + 1), row * (max(ch) + 10) + 10))
    sheet.save(os.path.join(out, 'sheet-' + s + '.png'))
print('sheets', len(by))
`;
  try { console.log(execFileSync(L.PYTHON, ['-c', code, OUT], { encoding: 'utf8', windowsHide: true }).trim()); } catch (e) { console.log('합친 그림 실패: ' + e.message); }
}

main().catch((e) => { console.error(e); process.exitCode = 1; });
