// PFA 데스크톱 앱 전체 흐름 E2E. 실제 Electron 앱을 격리된 데이터로 띄워 사용자처럼 클릭한다.
// 실행: cd desktop && npm run build && node test/e2e/app.e2e.js [--out <증거 폴더>]
// 결과: 각 검사 PASS / FAIL / KNOWN 출력, <out>/report.json, <out>/NN-*.png
// FAIL 이 하나라도 있으면 종료 코드 1.
//
// 로그인 없이는 화면 이동으로 갈 수 없는 곳(채널·AI·관심 종목·앱 틀)은 window.pfaDev.go() 로 직접 연다.
// 화면 이동을 건너뛴 것이므로 검사 이름에 direct 를 붙였다. 서버 쪽 잠금은 그대로라 그 화면의 실제 오류 문장이 나온다.
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { spawn } = require('node:child_process');
const { _electron: electron } = require('playwright');
const L = require('./lib');

const argOut = process.argv.indexOf('--out');
const OUT = path.resolve(argOut > 0 ? process.argv[argOut + 1]
  : path.join(os.tmpdir(), 'pfa-e2e-evidence', new Date().toISOString().replace(/[:.]/g, '-')));
fs.mkdirSync(OUT, { recursive: true });
const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'pfa-e2e-data-'));
const ENV = L.isolatedEnv(DATA);
// claude 는 BROWSER 가 있으면 그 프로그램으로 인증 주소를 연다(2.1.327 실행 파일에서 확인).
// 아무것도 하지 않는 true.exe 를 넣어, 로그인 시작 → 주소 → 취소 흐름을 사용자 브라우저 없이 시험한다. codex 로그인은 누르지 않는다.
const NOOP_BROWSER = 'C:\\Program Files\\Git\\usr\\bin\\true.exe';
if (fs.existsSync(NOOP_BROWSER)) ENV.BROWSER = NOOP_BROWSER;
const HOME_GUARD = ['.claude/.credentials.json', '.claude/settings.json', '.codex/auth.json', '.codex/config.toml'].map((p) => path.join(os.homedir(), p));
const BANNED = ['(풍문)', '글자 수', '/ 32자', '먼저 씀', '먼저 쓰기', '투자 권유가 아닙니다', '이름에 Telegram이라는 단어를 넣으면 오류가 납니다', '전화번호는 +8210', 'ChatGPT 구독 한도 안에서 돌아갑니다',
  '양을 세는 데까지 됩니다', '아직 없는 기능', '아직 만들고 있습니다', '비밀번호와 토큰을 저장하지 않습니다', '인터넷으로 나가지 않습니다'];
const seenText = [];
const HASH = '0123456789abcdef0123456789abcdef';

const results = [];
function check(id, ok, detail, { known = false } = {}) {
  const status = ok ? 'PASS' : known ? 'KNOWN' : 'FAIL';
  results.push({ id, status, detail });
  console.log(`${status.padEnd(5)} ${id}${detail !== undefined && detail !== '' ? '  — ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) : ''}`);
}
let shotNo = 0;
async function shot(win, name) {
  const file = path.join(OUT, `${String(++shotNo).padStart(2, '0')}-${name}.png`);
  seenText.push(await win.evaluate(() => document.body.innerText).catch(() => ''));
  try { await win.screenshot({ path: file }); } catch (e) { console.log(`  (스크린샷 실패 ${name}: ${e.message})`); }
  return file;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const screenOf = (win) => win.evaluate(() => {
  const ob = document.querySelector('.ob');
  if (ob) return ob.dataset.screen;
  const app = document.querySelector('.app');
  return app ? `app:${app.dataset.view}` : null;
});
const waitScreen = (win, name, timeout = 30_000) => (name.startsWith('app')
  ? win.locator(name === 'app' ? '.app' : `.app[data-view="${name.slice(4)}"]`).waitFor({ state: 'visible', timeout })
  : win.locator(`.ob[data-screen="${name}"]`).waitFor({ state: 'visible', timeout }));
const go = (win, stage) => win.evaluate((s) => window.pfaDev.go(s), stage);
async function alertText(win, scope, timeout = 90_000) {
  const box = win.locator(`${scope} [role="alert"]`).first();
  await box.waitFor({ state: 'visible', timeout });
  return (await box.locator('p').first().innerText()).trim();
}
// 사용자에게 보여 줄 만한 문장인가: 한글, 내부 예외 흔적 없음
const friendly = (t) => /[가-힣]/.test(t) && !/Traceback|Exception|Errno|\bError\b|undefined|null|\[object/.test(t);
// 오류 문장이 사용자를 단계 번호로 돌려보내지 않는가("2단계 인증"은 텔레그램 용어라 제외)
const noStepNumber = (t) => !/\d단계(?!\s*인증)/.test(t);
function friendlyChecks(id, text) {
  check(`${id}.friendly`, friendly(text), text);
  check(`${id}.no-step-number`, noStepNumber(text), text);
}
const noOverflow = (win) => win.evaluate(() => ({
  w: window.innerWidth, h: window.innerHeight, sw: document.documentElement.scrollWidth,
}));
async function setSize(app, w, h) {
  await app.evaluate(({ BrowserWindow }, [cw, chh]) => BrowserWindow.getAllWindows()[0].setContentSize(cw, chh), [w, h]);
  await sleep(400);
}

async function main() {
  const homeBefore = HOME_GUARD.map(L.fileFingerprint);
  // 글 읽기 결과 폴더는 PFA_DATA_DIR/out 이다.
  if (!fs.existsSync(path.join(L.DESKTOP, 'renderer', 'dist', 'index.html'))) {
    throw new Error('화면 빌드 결과가 없습니다. cd desktop && npm run build 를 먼저 실행해 주세요.');
  }
  L.keyringTest('delete');

  console.log(`증거 폴더: ${OUT}\n임시 데이터: ${DATA}\n키링 서비스: ${L.KEYRING_SERVICE}`);
  const app = await electron.launch({ executablePath: L.ELECTRON_EXE, args: L.APP_ARGS, cwd: L.APP_CWD, env: L.assertFakeTaskjob(ENV), timeout: 60_000 });
  const mainPid = app.process().pid;
  fs.writeFileSync(path.join(OUT, 'run.json'), JSON.stringify({ electronPid: mainPid, data: DATA }, null, 2));
  let closed = false;
  const exited = new Promise((r) => app.process().once('exit', (code) => { closed = true; r(code); }));

  try {
    // 바깥 링크 가로채기: 실제 브라우저를 열지 않고 요청된 주소만 기록
    await app.evaluate(({ shell }) => {
      globalThis.__opened = [];
      shell.openExternal = async (url) => { globalThis.__opened.push(url); };
    });
    const opened = () => app.evaluate(() => globalThis.__opened.slice());

    const win = await app.firstWindow();
    const consoleErrors = [];
    win.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
    win.on('pageerror', (e) => consoleErrors.push('pageerror: ' + e.message));

    // ── 격리: Electron 프로필(localStorage 등)이 임시 데이터 폴더 안에 있어야 한다 ──
    const userData = await app.evaluate(({ app: a }) => a.getPath('userData'));
    check('isolation.userData', path.resolve(userData).startsWith(path.resolve(DATA)), userData);

    // ── 로딩 화면 → 첫 실행의 키 화면 ──
    const firstUrl = win.url();
    check('boot.loading-screen', firstUrl.startsWith('data:text/html'), firstUrl.slice(0, 40));
    await shot(win, 'loading');
    await win.waitForURL((u) => u.toString().startsWith('pfa://app/'), { timeout: 60_000 });
    await waitScreen(win, 'key', 60_000);
    check('boot.first-screen-key', (await screenOf(win)) === 'key');
    const titles = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().map((w) => w.getTitle()));
    check('boot.window-title', titles.length === 1 && titles[0] === 'PFA', titles);
    await setSize(app, 1280, 800);
    const size0 = await noOverflow(win);
    check('boot.window-1280x800', size0.w === 1280 && size0.h === 800, size0);
    await win.evaluate(() => document.fonts.ready);
    const font = await win.evaluate(() => ({
      loaded: Array.from(document.fonts).some((f) => /Pretendard/.test(f.family) && f.status === 'loaded'),
      family: getComputedStyle(document.body).fontFamily.split(',')[0],
      size: getComputedStyle(document.body).fontSize,
    }));
    check('boot.font-pretendard-loaded', font.loaded && /Pretendard/.test(font.family) && font.size === '14px', font);
    const licence = await win.evaluate(() => fetch('./fonts/LICENSE.txt').then((r) => r.text()).then((t) => /SIL Open Font License/i.test(t)).catch(() => false));
    check('boot.font-licence-shipped', licence === true);
    const steps = await win.evaluate(() => Array.from(document.querySelectorAll('.ob-steps li')).map((li) => ({
      text: li.innerText.split('\n')[0], current: li.getAttribute('aria-current'), button: !!li.querySelector('button'),
    })));
    check('boot.four-steps', steps.length === 4 && steps[0].current === 'step' && ['텔레그램 연결', '채널 고르기', 'AI 연결', '관심'].every((t, i) => steps[i].text === t), steps);
    check('boot.later-steps-locked', steps.slice(1).every((s) => !s.button), steps.map((s) => s.button));
    await shot(win, 'key-empty-1280-light');

    // ── 키 화면: 치는 동안 칸별 검사, 형식이 틀리면 저장 버튼이 잠김 ──
    await win.fill('#api_id', '12ab');
    await win.fill('#api_hash', 'xyz!');
    let idMsg = await win.innerText('#api_id-msg');
    let hashMsg = await win.innerText('#api_hash-msg');
    check('keys.bad-id-msg', /숫자만/.test(idMsg), idMsg);
    check('keys.bad-hash-msg', /0~9.*a~f/.test(hashMsg), hashMsg);
    // 칸에 있는 동안은 짧아도 말이 없다(다른 칸을 채우면 앞 칸은 떠난 것이므로 칸마다 그 자리에서 읽는다)
    await win.fill('#api_id', '12');
    idMsg = await win.innerText('#api_id-msg');
    await win.fill('#api_hash', 'abc');
    hashMsg = await win.innerText('#api_hash-msg');
    check('keys.no-count-while-typing', idMsg.trim() === '' && hashMsg.trim() === '', { idMsg, hashMsg }); // 자릿수·글자 수 없음
    await win.locator('#api_id').focus();    // api_hash 칸을 떠남
    await win.locator('#paste-all').focus(); // api_id 칸을 떠남
    idMsg = await win.innerText('#api_id-msg'); hashMsg = await win.innerText('#api_hash-msg');
    check('keys.short-error-after-leaving', idMsg === '4자리 미만' && hashMsg === '32자 미만', { idMsg, hashMsg });
    check('keys.submit-blocked', await win.isDisabled('#keys-submit') && (await screenOf(win)) === 'key');
    await shot(win, 'key-bad-1280-light');

    // 통째 붙여넣기: 결과 페이지 글에서 두 값을 찾아 채운다(사용자 클립보드를 건드리지 않으려고 붙여넣기 이벤트를 직접 보낸다)
    await win.fill('#api_id', '');
    await win.fill('#api_hash', '');
    await win.evaluate((text) => {
      const dt = new DataTransfer();
      dt.setData('text', text);
      document.querySelector('#paste-all').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
    }, `App configuration\nApp api_id:\n12345678\nApp api_hash:\n${HASH}\nApp title:\nPFA Reader\nTest configuration:\n149.154.167.40:443\n`);
    check('keys.paste-fills-both', (await win.inputValue('#api_id')) === '12345678' && (await win.inputValue('#api_hash')) === HASH
      && /두 값 채움/.test(await win.innerText('#paste-msg')), await win.innerText('#paste-msg'));
    check('keys.valid-enables-submit', !(await win.isDisabled('#keys-submit')) && /형식 맞음/.test(await win.innerText('#api_hash-msg')));
    await shot(win, 'key-filled-1280-light');

    // 키보드: Tab 으로 닿고 초점 테두리가 보인다
    await win.locator('#api_id').focus();
    await win.keyboard.press('Tab');
    const focus = await win.evaluate(() => {
      const el = document.activeElement; const cs = getComputedStyle(el);
      return { id: el.id, outline: cs.outlineStyle, width: cs.outlineWidth };
    });
    check('a11y.focus-visible', focus.id === 'api_hash' && focus.outline !== 'none' && focus.width === '2px', focus);

    // 좁은 창(900, 800): 가로 넘침 없음
    await setSize(app, 900, 700);
    const n900 = await noOverflow(win);
    check('layout.key-900-no-overflow', n900.w === 900 && n900.sw <= n900.w, n900);
    await shot(win, 'key-filled-900-light');
    await setSize(app, 800, 600);
    const n800 = await noOverflow(win);
    check('layout.key-800-no-overflow', n800.w === 800 && n800.sw <= n800.w, n800);
    await shot(win, 'key-filled-800-light');
    await setSize(app, 1280, 800);

    // 형식만 맞는 가짜 키 저장(Enter) → QR 화면, 테스트 키링에 저장됐는지 확인
    await win.locator('#api_hash').press('Enter');
    await waitScreen(win, 'qr');
    const kr = L.keyringTest('get');
    check('keys.saved-to-test-keyring', kr.tg_api_id === '12345678' && !!kr.tg_api_hash, { service: L.KEYRING_SERVICE, api_id: kr.tg_api_id });

    // ── QR 화면: 가짜 키로 시작 → 사용자 친화 오류, 같은 화면에서 고칠 길 ──
    const qrErr = await alertText(win, '#qr-err');
    check('login.qr-error-shown', qrErr.length > 0, qrErr);
    friendlyChecks('login.qr-error', qrErr);
    const qrBtns = await win.locator('#qr-err button').allInnerTexts();
    // 키가 틀린 오류는 '다시 시도'로 풀리지 않으므로 주 단추 '키 다시 넣기' 하나(아래 막대의 키 단추는 숨김)
    check('login.key-error-single-action', qrBtns.join() === '키 다시 넣기' && (await win.locator('#keys-again').count()) === 0, qrBtns);
    const locked = await win.evaluate(() => Array.from(document.querySelectorAll('.ob-steps li')).map((li) => !!li.querySelector('button')));
    check('login.later-steps-locked', locked.slice(1).every((b) => !b), locked);
    await shot(win, 'qr-error-1280-light');

    // 전화번호 로그인(QR을 못 찍을 때): 형식이 틀리면 서버에 보내지 않고 그 칸에서 알려 준다
    // 키가 틀린 상태에서는 전화번호 로그인도 될 수 없으므로 그 길을 보이지 않는다(전화번호 칸 검사는 flow-fake 와 vitest 에 있다)
    check('login.key-error-hides-phone-login', (await win.getByRole('button', { name: /전화번호로 로그인/ }).count()) === 0);

    // 새로고침해도 /api/state 기준으로 같은 자리(QR)로 돌아온다
    await win.reload();
    await waitScreen(win, 'qr', 60_000);
    check('restore.reload-returns-to-qr', (await screenOf(win)) === 'qr');
    await alertText(win, '#qr-err');

    // ── 키 다시 넣기 → 키 화면, 바깥 링크는 앱 안에서 열리지 않고 shell.openExternal 로 ──
    await win.locator('#qr-err button', { hasText: '키 다시 넣기' }).click();
    await waitScreen(win, 'key');
    check('keys.saved-note', await win.isVisible('#keys-saved'), await win.innerText('#keys-saved').catch(() => ''));
    await win.click('a[href="https://my.telegram.org"]');
    await sleep(800);
    const wins = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length);
    const op = await opened();
    check('link.target-blank-external', op.some((u) => u.startsWith('https://my.telegram.org')) && wins === 1 && win.url().startsWith('pfa://app/'),
      { opened: op, windows: wins, url: win.url() });
    await win.getByRole('button', { name: '막혔을 때' }).click();
    check('keys.help-opens', await win.isVisible('#key-help'), (await win.innerText('#key-help')).split('\n')[0]);
    // (QR 화면을 열 때마다 가짜 키로 텔레그램에 한 번 접속하므로, 돌아가기 버튼은 있는지만 본다)
    check('keys.back-to-qr-offered', await win.getByRole('button', { name: 'QR 로그인으로' }).isVisible());

    // ── 채널 고르기 (직접 진입): 로그인 전이라 서버가 막는다 → 문장과 다시 시도 ──
    await go(win, 'channels');
    await waitScreen(win, 'channels');
    const chErr = await alertText(win, '#ch-err');
    friendlyChecks('channels.direct.error', chErr);
    check('channels.direct.next-disabled', await win.getByRole('button', { name: '계속' }).isDisabled(), await win.innerText('#ch-count'));
    await shot(win, 'channels-error-1280-light');

    // ── AI 연결 (직접 진입): 상태 조회만. 로그인·설치·연결 시험 버튼은 누르지 않는다 ──
    await go(win, 'ai');
    await waitScreen(win, 'ai');
    await win.locator('#llm-rows [data-provider]').first().waitFor({ timeout: 90_000 });
    const rows = await win.evaluate(() => Array.from(document.querySelectorAll('#llm-rows [data-provider]')).map((r) => ({
      id: r.dataset.provider, phase: r.dataset.phase, name: r.querySelector('.l b').textContent,
      status: r.querySelector('.st-line').textContent, buttons: Array.from(r.querySelectorAll('button')).map((b) => b.textContent.trim()),
    })));
    check('ai.direct.rows-claude-codex', rows.length === 2 && ['claude', 'codex'].every((id) => rows.some((r) => r.id === id)), rows);
    check('ai.direct.ollama-hidden', !rows.some((r) => r.id === 'ollama') && !/Ollama|로컬 모델/.test(await win.innerText('.ob-main')));
    check('ai.direct.no-error', (await win.locator('.ob-main [role="alert"]').count()) === 0);
    // 시험은 전용 계정 폴더(PFA_TEST_RUN=1. 실제 실행은 PC 의 로그인을 그대로 쓴다): 이 PC의 전역 claude·codex 로그인(codex 는 로그인돼 있다)과 상관없이 처음에는 둘 다 연결 안 됨
    check('ai.direct.isolated-not-connected', rows.every((r) => r.phase === 'signin' && r.status === '연결 안 됨'), rows.map((r) => `${r.id}:${r.phase}:${r.status}`));
    const homes = ['claude', 'codex'].map((d) => path.join(DATA, 'ai', d));
    check('ai.direct.pfa-account-dirs', homes.every((d) => fs.existsSync(d)) && !fs.existsSync(path.join(homes[0], '.credentials.json')) && !fs.existsSync(path.join(homes[1], 'auth.json')),
      homes.map((d) => `${path.relative(DATA, d)}: ${fs.existsSync(d) ? fs.readdirSync(d).join(',') : 'missing'}`));
    check('ai.direct.next-disabled', await win.isDisabled('#ai-next') && (await win.innerText('.ob-foot')).trim() === '계속', await win.innerText('.ob-foot'));
    check('ai.direct.no-recheck-button', (await win.getByRole('button', { name: '다시 확인' }).count()) === 0);
    await shot(win, 'ai-1280-light');

    // 로그인(창 없이): claude 만, 브라우저는 true.exe 로 막아 둔 채 시작 → 주소가 잡히는지, 창이 없는지 → 취소
    if (ENV.BROWSER === NOOP_BROWSER) {
      await win.locator('[data-provider="claude"] [data-act="login"]').click();
      const link = win.locator('[data-provider="claude"] a', { hasText: '브라우저 열기' });
      await link.waitFor({ timeout: 60_000 });
      const href = await link.getAttribute('href');
      const cl = L.processTree(mainPid).filter((p) => /^claude(\.exe)?$/i.test(p.name));
      const wins = cl.length ? L.psJson(`Get-Process -Id ${cl.map((p) => p.pid).join(',')} | Select-Object Id,MainWindowHandle`) : [];
      check('ai.login.hidden-process', cl.length >= 1 && cl.some((p) => /auth login/.test(p.cmd)) && wins.every((w) => Number(w.MainWindowHandle) === 0), { procs: cl.map((p) => p.cmd.slice(-40)), wins });
      check('ai.login.url-captured', /^https:\/\/claude\.(com|ai)\//.test(href || ''), (href || '').slice(0, 60));
      check('ai.login.code-input', await win.locator('#code-claude').isVisible());
      await shot(win, 'ai-login-running-1280-light');
      await win.locator('[data-provider="claude"] [data-act="cancel-login"]').click();
      await win.locator('[data-provider="claude"] [data-act="login"]').waitFor({ timeout: 15_000 });
      await sleep(1000);
      const left = L.alivePids(cl.map((p) => p.pid));
      check('ai.login.cancel-kills', left.length === 0 && /연결 안 됨/.test(await win.innerText('[data-provider="claude"]')), left);
      check('ai.login.no-credentials-written', !fs.existsSync(path.join(homes[0], '.credentials.json')));
      check('ai.login.browser-not-opened-by-app', (await opened()).every((u) => !/claude\.(com|ai)/.test(u)), await opened());
    } else {
      check('ai.login.hidden-process', true, 'true.exe 없음: 로그인 시험 건너뜀', { known: true });
    }

    // ── 관심 (직접 진입): 종목은 입력, 섹터는 선택지 → 저장 → 파일 확인 ──
    await go(win, 'interests');
    await waitScreen(win, 'interests');
    const typeTag = async (id, value, how = 'enter') => {
      const input = win.locator(`#${id}`);
      await input.fill(value);
      if (how === 'enter') await input.press('Enter'); else await win.locator('.ob-main h1').click();
    };
    await typeTag('int-stocks', 'SK하이닉스', 'blur');
    await typeTag('int-stocks', '삼성전자, 엔비디아');
    await win.locator('#int-sectors button.opt[data-opt="반도체"]').click();
    // 종목 칸(이름 입력)과 섹터·매크로 칸(눌린 선택지 + 직접 추가)을 한 모양으로 읽는다
    const tagsOf = (prefix) => win.evaluate((p) => {
      const out = Object.fromEntries(Array.from(document.querySelectorAll(`.toks[data-key^="${p}"]`)).filter((f) => !f.dataset.key.endsWith('-custom'))
        .map((f) => [f.dataset.key.slice(p.length), Array.from(f.querySelectorAll('.tok-t')).map((t) => t.textContent)]));
      for (const k of ['sectors', 'macro']) {
        const g = document.getElementById(p + k);
        if (g) out[k] = [...Array.from(g.querySelectorAll('button.opt[aria-pressed="true"]')).map((b) => b.textContent),
          ...Array.from(g.querySelectorAll('.tok-t')).map((t) => t.textContent)];
      }
      return out;
    }, prefix);
    check('interests.direct.step-name', (await win.innerText('.ob-main h1')) === '관심' && /관심/.test(await win.innerText('.ob-steps li:nth-child(4)')),
      await win.innerText('.ob-steps li:nth-child(4)'));
    check('interests.direct.sector-options', (await win.locator('#int-sectors button.opt').count()) >= 20 && (await win.locator('#int-sectors .opt-gl').allInnerTexts()).includes('정보기술'));
    const want3 = { stocks: ['SK하이닉스', '삼성전자', '엔비디아'], sectors: ['반도체'] };
    check('interests.direct.no-holdings-field', (await win.locator('#int-holdings').count()) === 0 && !/보유/.test(await win.innerText('.ob-main')), await win.innerText('.ob-main'));
    check('interests.direct.tags-entered', JSON.stringify(await tagsOf('int-')) === JSON.stringify({ ...want3, macro: [] }), await tagsOf('int-'));
    check('interests.direct.single-primary', (await win.locator('#int-skip').count()) === 0 && await win.isVisible('#int-save') && (await win.innerText('#int-save')) === '시작');
    await shot(win, 'interests-1280-light');
    // 창이 낮아 내용이 넘칠 때: 끝까지 내리면 마지막 칸(매크로 직접 추가)이 아래 줄(시작 단추)에 가려지지 않는다
    await setSize(app, 1280, 620);
    const foot = await win.evaluate(() => {
      const m = document.querySelector('.ob-main');
      m.scrollTop = m.scrollHeight;
      const form = document.querySelector('#interests-form').getBoundingClientRect();
      const last = document.querySelector('#int-macro').getBoundingClientRect();
      const f = document.querySelector('.ob-foot').getBoundingClientRect();
      return { scrollable: m.scrollHeight > m.clientHeight + 40, formBottom: Math.round(form.bottom), lastBottom: Math.round(last.bottom), footTop: Math.round(f.top), footBottom: Math.round(f.bottom), winH: window.innerHeight };
    });
    check('interests.bottom-field-clear-of-footer', foot.scrollable && foot.lastBottom <= foot.footTop - 12 && foot.formBottom <= foot.footTop - 12 && foot.footBottom <= foot.winH + 1, foot);
    await shot(win, 'interests-bottom-1280x620-light');
    await win.evaluate(() => { document.querySelector('.ob-main').scrollTop = 0; });
    await setSize(app, 1280, 800);
    await win.click('#int-save');
    // 로그인하지 않았으므로 끝내도 앱으로 들어가지 못하고 서버 상태대로 QR 화면으로 돌아온다
    await waitScreen(win, 'qr');
    const readYaml = () => (fs.existsSync(ENV.PFA_INTERESTS_PATH) ? fs.readFileSync(ENV.PFA_INTERESTS_PATH, 'utf8') : '');
    let yaml = readYaml();
    check('interests.saved-file', ['반도체', '삼성전자', '엔비디아', 'SK하이닉스'].every((v) => yaml.includes(v)), yaml.replace(/\n/g, ' | ').slice(0, 200));
    check('lock.finish-without-login-stays-out', (await screenOf(win)) === 'qr');

    // ── 앱 틀 (직접 진입) ──
    await go(win, 'app');
    await waitScreen(win, 'app');
    const nav = await win.evaluate(() => Array.from(document.querySelectorAll('.nav a')).map((a) => ({ text: a.querySelector('.lb').textContent, current: a.getAttribute('aria-current') })));
    check('shell.direct.nav-three', nav.map((n) => n.text).join() === '브리핑,채널,설정' && nav[0].current === 'page', nav);
    // 로그인하지 않은 임시 데이터라 텔레그램 상태는 '로그인 필요'일 수 있다(띠의 QR 로그인은 누르지 않는다: 실제 텔레그램 호출)
    check('shell.direct.collect-status', /읽기 대기|글 읽기|읽는 중|텔레그램 로그인 필요/.test(await win.innerText('#collect-status')), (await win.innerText('#collect-status')).replace(/\n/g, ' / '));
    const brief = await win.innerText('#briefing-empty');
    check('shell.direct.briefing-progress-only', /채널 글 읽기/.test(brief) && !/아직|준비하고 있습니다/.test(brief), brief.replace(/\n/g, ' / ').slice(0, 160));
    check('shell.direct.brief-now-needs-channels', await win.isDisabled('#brief-now'));
    await shot(win, 'app-briefing-1280-light');

    // 숫자 키로 화면 이동(입력칸 밖에서만)
    await win.locator('.topbar h1').click();
    await win.keyboard.press('2');
    await waitScreen(win, 'app:channels');
    const chViewErr = await alertText(win, '#channels-err');
    friendlyChecks('shell.direct.channels-error', chViewErr);
    await shot(win, 'app-channels-error-1280-light');
    await win.keyboard.press('3');
    await waitScreen(win, 'app:settings');
    check('keyboard.number-keys-navigate', (await screenOf(win)) === 'app:settings');

    // ── 설정: 관심 종목 복원·고치기 ──
    await win.locator('#set-stocks').waitFor({ timeout: 15_000 });
    check('settings.no-holdings-field', (await win.locator('#set-holdings').count()) === 0 && !/보유/.test(await win.innerText('#set-interests')));
    const got = await tagsOf('set-');
    check('interests.restored-in-settings', ['stocks', 'sectors'].every((k) => JSON.stringify(got[k]) === JSON.stringify(want3[k])) && got.macro.length === 0, got);
    check('settings.interests-heading', (await win.innerText('#h-interests')) === '관심' && (await win.locator('#set-macro button.opt').count()) >= 12);
    await win.locator('#set-macro-custom').press('1');
    check('keyboard.number-keys-ignored-while-typing', (await screenOf(win)) === 'app:settings' && (await win.inputValue('#set-macro-custom')) === '1');
    // 예전처럼 자유 입력으로 적어도 선택지 이름으로 저장된다(미국 금리 → 미국 기준금리 + 미 국채 10년, 눌린 선택지로 다시 그림)
    await win.locator('#set-macro-custom').fill('미국 금리');
    await win.locator('#set-macro-custom').press('Enter');
    await win.locator('#set-macro button.opt[data-opt="미국 기준금리"][aria-pressed="true"]').waitFor({ timeout: 15_000 });
    await win.locator('#briefing_items').fill('12');
    await win.locator('#briefing_items').press('Enter');
    for (let i = 0; i < 60 && !/briefing_items:\s*12/.test(readYaml()); i++) await sleep(250); // 조용히 저장된다(저장 표시 없음)
    check('settings.no-save-status', !/저장 중|저장됨/.test(await win.innerText('#set-brief')) && !/저장 중|저장됨/.test(await win.innerText('#set-interests')));
    yaml = readYaml();
    check('interests.settings-autosave', yaml.includes('미국 기준금리') && !yaml.includes('미국 금리') && /briefing_items:\s*12/.test(yaml) && yaml.includes('SK하이닉스'), yaml.replace(/\n/g, ' | ').slice(0, 220));
    await shot(win, 'app-settings-1280-light');

    // 새로고침 → 서버 상태대로 QR 화면, 다시 들어가면 저장한 값이 그대로
    await win.reload();
    await waitScreen(win, 'qr', 60_000);
    check('restore.reload-keeps-server-truth', (await screenOf(win)) === 'qr');
    await go(win, 'app');
    await waitScreen(win, 'app:settings'); // 주소의 #/settings 가 남아 있다
    await win.locator('#set-macro button.opt').first().waitFor({ timeout: 15_000 });
    const got2 = await tagsOf('set-');
    check('interests.restored-after-reload', JSON.stringify(got2.macro) === JSON.stringify(['미국 기준금리', '미 국채 10년']) && JSON.stringify(got2.stocks) === JSON.stringify(want3.stocks)
      && (await win.inputValue('#briefing_items')) === '12', got2);

    // ── 설정 > AI 연결: 같은 두 줄 ──
    await win.locator('#set-ai [data-provider]').first().waitFor({ timeout: 90_000 });
    const setRows = await win.evaluate(() => Array.from(document.querySelectorAll('#set-ai [data-provider]')).map((r) => r.dataset.provider));
    check('settings.ai-rows', setRows.length === 2 && setRows.includes('claude') && setRows.includes('codex'), setRows);

    // ── 설정 > 브리핑 시각, 진단(저장소 숫자). 옛 '초안 시험'은 없어졌다 ──
    check('settings.brief-time-default', (await win.innerText('#brief-time')) === '07:00' && (await win.locator('input[type="time"]').count()) === 0);
    await win.locator('.set-nav a', { hasText: '진단' }).click();
    await win.locator('#diag-store', { hasText: '글 0건' }).waitFor({ timeout: 15_000 });
    check('diagnostics.store-empty', /글 0건/.test(await win.innerText('#diag-store')) && /최근 24시간 0회/.test(await win.innerText('#diag-llm')));
    check('diagnostics.no-probe', (await win.locator('#diag-probe, #p-start, #m-start').count()) === 0);
    check('store.db-in-data-dir', fs.existsSync(path.join(DATA, 'pfa.db')));
    await shot(win, 'app-settings-diagnostics-1280-light');

    // ── 좁은 창: 사이드바가 아이콘 줄(52px), 가로 넘침 없음 ──
    await setSize(app, 900, 700);
    const narrow = await win.evaluate(() => ({ side: document.querySelector('.side').getBoundingClientRect().width, w: window.innerWidth, sw: document.documentElement.scrollWidth }));
    check('layout.shell-900-icon-rail', narrow.side === 52 && narrow.sw <= narrow.w, narrow);
    await shot(win, 'app-settings-900-light');
    await setSize(app, 800, 600);
    const n8 = await noOverflow(win);
    check('layout.shell-800-no-overflow', n8.sw <= n8.w, n8);
    await setSize(app, 1280, 800);

    // ── 어둡게: 설정에서 고르면 바로 바뀌고 다음 화면에도 이어진다 ──
    await win.click('#theme [data-v="dark"]');
    const dark = await win.evaluate(() => ({ attr: document.documentElement.dataset.theme, bg: getComputedStyle(document.body).backgroundColor }));
    check('theme.dark-applies', dark.attr === 'dark' && dark.bg === 'rgb(24, 23, 22)', dark);
    await win.locator('.set-nav a', { hasText: '텔레그램' }).click();
    await sleep(200);
    await shot(win, 'app-settings-1280-dark');
    await win.locator('.topbar h1').click();
    await win.keyboard.press('1');
    await waitScreen(win, 'app:briefing');
    await shot(win, 'app-briefing-1280-dark');
    for (const s of ['ai', 'interests', 'key']) {
      await go(win, s);
      await waitScreen(win, s);
      if (s === 'ai') await win.locator('#llm-rows [data-provider]').first().waitFor({ timeout: 90_000 });
      await sleep(300);
      await shot(win, `${s}-1280-dark`);
    }
    await go(win, 'app');
    await waitScreen(win, 'app');
    await win.evaluate(() => { window.location.hash = '#/settings/display'; });
    await waitScreen(win, 'app:settings');
    await win.click('#theme [data-v="system"]');
    check('theme.back-to-system', (await win.evaluate(() => document.documentElement.dataset.theme)) === undefined);

    // ── 실행 중 프로세스·포트 ──
    const tree = L.processTree(mainPid);
    fs.writeFileSync(path.join(OUT, 'process-tree.json'), JSON.stringify(tree, null, 2));
    const pys = tree.filter((p) => /python/i.test(p.name));
    check('proc.bridge-python', pys.some((p) => p.cmd.includes('bridge.py')), pys.map((p) => `${p.pid} ${p.cmd.slice(-60)}`));
    check('proc.no-ai-cli-spawned', !tree.some((p) => /claude|codex|ollama/i.test(p.name)), tree.map((p) => p.name));
    check('proc.no-dev-server', !tree.some((p) => /node(\.exe)?$/i.test(p.name) || /vite/i.test(p.cmd)), tree.map((p) => p.name));
    const pyPorts = L.listeningPorts(pys.map((p) => p.pid));
    check('ports.python-listen-zero', pyPorts.length === 0, pyPorts);
    const elPorts = L.listeningPorts(tree.filter((p) => /electron/i.test(p.name)).map((p) => p.pid));
    console.log(`  참고: electron 쪽 리슨(Playwright가 붙인 --inspect/--remote-debugging 포함) ${JSON.stringify(elPorts)}`);

    // ── 단일 실행: 같은 데이터 폴더로 두 번째 실행 → 곧바로 종료, 창은 1개 ──
    const second = spawn(L.ELECTRON_EXE, L.APP_ARGS, { cwd: L.APP_CWD, env: ENV, windowsHide: true, stdio: 'ignore' });
    const secondCode = await Promise.race([new Promise((r) => second.once('exit', (c) => r(c))), sleep(20_000).then(() => 'timeout')]);
    if (secondCode === 'timeout') L.killTree(second.pid);
    await sleep(500);
    const winCount = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length);
    check('single-instance', secondCode === 0 && winCount === 1, { secondExit: secondCode, windows: winCount });

    // ── 두 번째 실행의 --open=<대상>: 켜져 있는 창이 그 화면으로 가고, 허용 목록 밖이면 그대로 ──
    const openSecond = async (arg) => {
      const p = spawn(L.ELECTRON_EXE, [...L.APP_ARGS, arg], { cwd: L.APP_CWD, env: ENV, windowsHide: true, stdio: 'ignore' });
      const code = await Promise.race([new Promise((r) => p.once('exit', (c) => r(c))), sleep(20_000).then(() => 'timeout')]);
      if (code === 'timeout') L.killTree(p.pid);
      await sleep(700);
      return { code, hash: await win.evaluate(() => window.location.hash) };
    };
    await win.evaluate(() => { window.location.hash = '#/briefing'; });
    const o1 = await openSecond('--open=ai');
    check('open-arg.second-ai', o1.code === 0 && o1.hash === '#/settings/ai', o1);
    const o2 = await openSecond('--open=channels');
    check('open-arg.second-channels', o2.code === 0 && o2.hash === '#/channels', o2);
    const o3 = await openSecond('--open=display');
    check('open-arg.second-bogus-ignored', o3.code === 0 && o3.hash === '#/channels', o3);

    // ── 설정 > 텔레그램 > 키 초기화: 확인 창 → 테스트 키링 비움 → 키 화면으로 ──
    await win.evaluate(() => { window.location.hash = '#/settings/telegram'; });
    await win.click('#keys-reset');
    const dlg = win.locator('dialog.dlg[open]');
    await dlg.waitFor({ state: 'visible', timeout: 5_000 });
    check('keys.reset-asks-first', /키 초기화/.test(await dlg.innerText()) && /지우기/.test(await dlg.innerText()) && !/지웁니다/.test(await dlg.innerText()) && !!L.keyringTest('get').tg_api_id, (await dlg.innerText()).replace(/\n/g, ' / '));
    await shot(win, 'app-settings-reset-dialog');
    await dlg.getByRole('button', { name: '취소' }).click();
    check('keys.reset-cancel-keeps', !!L.keyringTest('get').tg_api_id && (await win.locator('dialog.dlg[open]').count()) === 0);
    await win.click('#keys-reset');
    await dlg.getByRole('button', { name: '지우기' }).click();
    await go(win, null); // 직접 진입을 풀어 서버 상태대로 보이게 한다
    await waitScreen(win, 'key', 20_000);
    const kr2 = L.keyringTest('get');
    check('keys.reset-clears-keyring', !kr2.tg_api_id && !kr2.tg_api_hash && (await screenOf(win)) === 'key', kr2);

    const hits = BANNED.filter((b) => seenText.some((t) => t.includes(b)));
    check('copy.banned-sentences-absent', hits.length === 0 && seenText.length > 15, { screens: seenText.length, hits });

    // 콘솔 오류는 여기까지(아래 CSP 시험은 일부러 차단 오류를 만든다)
    check('console.errors-zero', consoleErrors.length === 0, consoleErrors);

    // ── CSP: 인라인 스크립트·eval·바깥 요청이 막힌다 ──
    const csp = await win.evaluate(async () => {
      const s = document.createElement('script');
      s.textContent = 'window.__inline = 1';
      document.head.appendChild(s);
      // 디버거(CDP)가 직접 돌리는 코드는 eval 차단을 건너뛰므로, 페이지의 타이머 안에서 시험한다.
      const evalBlocked = await new Promise((resolve) => setTimeout(() => {
        try { new Function('return 1')(); resolve(false); } catch { resolve(true); }
      }, 0));
      let fetchBlocked = false;
      try { await fetch('https://example.com/'); } catch { fetchBlocked = true; }
      const el = document.createElement('div');
      el.setAttribute('style', 'color: rgb(1, 2, 3)');
      document.body.appendChild(el);
      const styleAttrBlocked = getComputedStyle(el).color !== 'rgb(1, 2, 3)';
      el.remove();
      const header = await fetch('./').then((r) => r.headers.get('content-security-policy'));
      return { inlineBlocked: window.__inline === undefined, evalBlocked, fetchBlocked, styleAttrBlocked, header };
    });
    check('csp.blocks-inline-eval-external', csp.inlineBlocked && csp.evalBlocked && csp.fetchBlocked && csp.styleAttrBlocked && /script-src 'self'/.test(csp.header || ''), csp);

    // 주소 이동 시험은 맨 끝에: 앱이 취소한 이동을 Playwright가 '진행 중'으로 여겨 이후 locator가 멈춘다.
    await win.evaluate(() => { location.href = 'https://example.com/nav-test'; });
    await sleep(800);
    let op2 = await opened();
    check('link.navigate-https-external', op2.includes('https://example.com/nav-test') && win.url().startsWith('pfa://app/'), { opened: op2, url: win.url() });
    await win.evaluate(() => { location.href = 'http://example.com/insecure'; });
    await sleep(800);
    op2 = await opened();
    check('link.navigate-http-blocked', !op2.some((u) => u.startsWith('http://')) && win.url().startsWith('pfa://app/'), { opened: op2, url: win.url() });

    // ── 창 닫기 → electron·python 전부 종료 ──
    const before = L.processTree(mainPid);
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
    const code = await Promise.race([exited, sleep(20_000).then(() => 'timeout')]);
    await sleep(1500);
    const left = L.alivePids(before.map((p) => p.pid));
    check('quit.exits', code !== 'timeout', { exitCode: code });
    check('quit.no-leftover-processes', left.length === 0, { started: before.map((p) => `${p.pid}:${p.name}`), alive: left });

    // ── 2부: 진짜 코어 + 가짜 텔레그램(가상 글 200여 건) + 가짜 AI: 첫 실행 → 수집 → 검토 → 첫 브리핑 → 피드백 → 질문 → 재실행 ──
    if (!process.argv.includes('--skip-core-flow')) {
      await require('./core-flow').run({ check, shot, sleep, setSize, waitScreen, BANNED });
    }
    // ── 3부: AI 로그인 없이 요약 담당 'Claude 예약 작업'으로 첫 설정 끝까지(가짜 텔레그램·가짜 디스코드). 2부가 앞에서 멈춰도 돌도록 따로 부른다(--skip-mcp-first 로 뺌) ──
    if (!process.argv.includes('--skip-mcp-first')) {
      await require('./mcp-first').run({ check, shot, sleep, setSize, waitScreen, BANNED });
    }
  } finally {
    if (!closed) { await app.close().catch(() => {}); L.killTree(mainPid); }
    L.keyringTest('delete');
    const homeAfter = HOME_GUARD.map(L.fileFingerprint);
    check('guard.global-ai-login-untouched', JSON.stringify(homeAfter) === JSON.stringify(homeBefore), Object.fromEntries(HOME_GUARD.map((p, i) => [p.replace(os.homedir(), '~'), homeAfter[i]])));
    fs.rmSync(DATA, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
    check('cleanup.temp-data-removed', !fs.existsSync(DATA), DATA);
  }
}

main().catch((e) => { check('run', false, e.stack || String(e)); }).finally(() => {
  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(results, null, 2));
  const n = (s) => results.filter((r) => r.status === s).length;
  console.log(`\n요약: PASS ${n('PASS')}  FAIL ${n('FAIL')}  KNOWN ${n('KNOWN')}\n증거: ${OUT}`);
  process.exit(n('FAIL') ? 1 : 0);
});
