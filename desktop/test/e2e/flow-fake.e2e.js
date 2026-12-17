// 첫 실행을 끝까지 지나가는 화면 흐름 E2E (가짜 코어).
// 실제 텔레그램·AI 로그인은 할 수 없으므로, 메인 프로세스의 'pfa:api' 처리기를 이 실행에서만 정해 둔 응답으로 바꿔
// 로그인 이후의 화면(QR 대기 → 채널 → AI → 관심 종목 → 앱 틀)을 사용자처럼 클릭해 지나간다.
// 여기서 확인하는 것은 화면의 동작과 모양이다. Python 코어·텔레그램·AI 가 실제로 되는지는 app.e2e.js 와 pytest 가 본다.
// 실행: cd desktop && npm run build && node test/e2e/flow-fake.e2e.js [--out <증거 폴더>]
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const { _electron: electron } = require('playwright');
const L = require('./lib');

const argOut = process.argv.indexOf('--out');
const OUT = path.resolve(argOut > 0 ? process.argv[argOut + 1]
  : path.join(os.tmpdir(), 'pfa-e2e-evidence', 'fake-' + new Date().toISOString().replace(/[:.]/g, '-')));
fs.mkdirSync(OUT, { recursive: true });
const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'pfa-e2e-data-'));
const ENV = L.isolatedEnv(DATA);

const results = [];
function check(id, ok, detail) {
  const status = ok ? 'PASS' : 'FAIL';
  results.push({ id, status, detail });
  console.log(`${status.padEnd(5)} ${id}${detail !== undefined && detail !== '' ? '  — ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) : ''}`);
}
// 사용자가 지목해 지운 문장(화면 어디에도 나오면 안 된다)
const BANNED = ['(풍문)', '글자 수', '/ 32자', '먼저 씀', '먼저 쓰기', '투자 권유가 아닙니다', '이름에 Telegram이라는 단어를 넣으면 오류가 납니다', '전화번호는 +8210', 'ChatGPT 구독 한도 안에서 돌아갑니다',
  '양을 세는 데까지 됩니다', '아직 없는 기능', '아직 만들고 있습니다', '비밀번호와 토큰을 저장하지 않습니다', '인터넷으로 나가지 않습니다'];
const seenText = [];
let shotNo = 0;
async function shot(win, name) {
  seenText.push(await win.evaluate(() => document.body.innerText).catch(() => ''));
  await win.screenshot({ path: path.join(OUT, `${String(++shotNo).padStart(2, '0')}-${name}.png`) }).catch((e) => console.log(`  (스크린샷 실패 ${name}: ${e.message})`));
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const waitScreen = (win, name, timeout = 30_000) => (name.startsWith('app')
  ? win.locator(name === 'app' ? '.app' : `.app[data-view="${name.slice(4)}"]`).waitFor({ state: 'visible', timeout })
  : win.locator(`.ob[data-screen="${name}"]`).waitFor({ state: 'visible', timeout }));
async function setSize(app, w, h) {
  await app.evaluate(({ BrowserWindow }, [cw, chh]) => BrowserWindow.getAllWindows()[0].setContentSize(cw, chh), [w, h]);
  await sleep(400);
}
const overflow = (win) => win.evaluate(() => ({ w: window.innerWidth, sw: document.documentElement.scrollWidth }));

// 가짜 데이터: 채널 이름과 수치는 모두 지어낸 것이다(목업과 같은 이름).
const CHANNELS = [
  ['여의도 아침노트', 41000], ['반도체 공부방', 27000], ['속보 모음 K', 89000], ['매크로 한입', 12000], ['2차전지 스크랩', 18000],
  ['조선·방산 메모', 9400], ['바이오 임상 노트', 6200], ['코인 새벽반', 120000], ['동네 맛집 알림', 830], ['개발자 채용 소식', 22000],
].map(([title, participants], i) => ({ id: 1000 + i, title, username: i === 0 ? 'yeouido_note' : null, selected: false, participants }));
const PROVIDERS = [
  { id: 'claude', name: 'Claude', subscription: 'Claude Pro / Max', installed: true, version: '2.1.0', logged_in: true,
    account: { email: 'h***@example.com', method: 'claude.ai 구독' }, login_expires_at: '2027-01-31T00:00:00Z',
    models: [{ id: 'sonnet', label: 'Sonnet' }, { id: 'opus', label: 'Opus' }, { id: 'haiku', label: 'Haiku' }],
    custom_model_allowed: true, status_error: null, test: null, install: { command: 'irm https://claude.ai/install.ps1 | iex', url: 'https://code.claude.com/docs/en/setup' } },
  { id: 'codex', name: 'ChatGPT (Codex)', subscription: 'ChatGPT Plus / Pro', installed: true, version: '0.144.3', logged_in: false, account: null,
    login_expires_at: null, models: [], custom_model_allowed: true, status_error: null, test: null,
    install: { command: 'irm https://chatgpt.com/codex/install.ps1 | iex', url: 'https://github.com/openai/codex#readme' } },
  { id: 'ollama', name: '로컬 모델 (Ollama)', subscription: '무료', installed: false, running: false, version: null, logged_in: false, account: null,
    login_expires_at: null, models: [], custom_model_allowed: true, status_error: null, test: null, install: {} },
];
// 고른 채널의 읽기 결과(지어낸 수치). 하나는 7일 동안 0건, 하나는 유난히 많다.
const PER_DAY = [38, 24, 142, 11, 0, 17, 9, 5];
const rowsFor = (picked) => picked.map((c, i) => ({ id: c.id, username: c.username, title: c.title, per_day: PER_DAY[i % PER_DAY.length],
  total: PER_DAY[i % PER_DAY.length] * 7, last24h: PER_DAY[i % PER_DAY.length], text: 0, media_only: 0, forwarded: 0, chars: PER_DAY[i % PER_DAY.length] * 2900 }));
const LOGIN_URL = 'https://auth.openai.com/oauth/authorize?fake=PFA-E2E';
const job = (p) => ({ kind: 'login', state: 'running', url: LOGIN_URL, error: null, hint: null, code_input: false, seconds: 2, ...p });
// 브리핑 두 개(이전/다음 이동). 텔레그램·AI 에서 온 글은 HTML 로 그려지면 안 되므로 태그를 섞어 둔다.
const src = (id, channel, excerpt, p = {}) => ({ id, channel, date: '2026-12-02T07:05:00+00:00', excerpt, link: `https://t.me/disclose_bot/${id}`, also: [], ...p });
const itemOf = (id, rank, p) => ({ id, rank, section: 'watch', focus: '가상전자', title: '', summary: '', relevance: '관심 종목', past: '', past_refs: [],
  confidence: 'single', kind: 'llm', mismatch: [], sources: [], channels: 1, feedback: null, ...p });
const BRIEF7 = {
  id: 7, status: 'ready', trigger: 'first', window_start: '2026-12-01T22:00:00+00:00', window_end: '2026-12-02T22:00:00+00:00',
  created_at: '2026-12-02T22:00:00+00:00', backend: 'claude', model: 'sonnet', error: null, stats: { messages: 412, items: 3, clusters: 80 }, quiet: ['가상조선'],
  sections: [
    { key: 'watch', label: '관심 종목', sub: null, items: [itemOf(71, 1, { title: '가상전자, 3분기 잠정 영업이익 1.2조 원 <script>alert(1)</script>',
      summary: '전년 동기 대비 18% 늘었다.', confidence: 'multi', nature: 'disclosure', origins: 1, channels: 2, past: '지난주 실적 개선 전망 보도가 있었다.',
      past_refs: [{ kind: 'message', id: 60, channel: '여의도 아침노트', date: '2026-11-27T01:00:00+00:00', excerpt: '가상전자 실적 개선 전망', link: 'https://t.me/yeouido_note/60' }],
      sources: [src(11, '공시 알리미', '[가상전자] 연결재무제표기준영업(잠정)실적 <b>1.2조 원</b>', { also: [{ channel: '속보 모음 K', link: 'https://t.me/c/1002/5' }] })] }),
      itemOf(72, 2, { section: 'watch', focus: '가람조선', title: '가람조선, LNG선 4척 수주', relevance: '관심 종목',
      summary: '선가 합계 1.2조 원으로 전해졌다.', nature: 'unverified', mismatch: [{ value: '1.2조 원', source: '1조 원' }], sources: [src(12, '조선·방산 메모', '가람조선 LNG선 4척 1조 원 규모 수주')] })] },
    { key: 'topic', label: '관심 밖', sub: null, items: [itemOf(73, 3, { section: 'topic', focus: '변압기', title: '전력기기 북미 변압기 수주 잇따라', relevance: '관심 밖 · 채널 3곳에서 언급',
      summary: '북미 전력망 투자로 변압기 수주가 늘었다.', channels: 3, confidence: 'multi', nature: 'press', source_name: '연합뉴스', origins: 2, sources: [src(13, '속보 모음 K', '변압기 북미 수주 소식')] })] },
  ],
};
const BRIEF6 = { ...BRIEF7, id: 6, created_at: '2026-12-01T22:00:00+00:00', window_start: '2026-11-30T22:00:00+00:00', window_end: '2026-12-01T22:00:00+00:00',
  stats: { messages: 380, items: 1, clusters: 70 }, quiet: [], sections: [{ key: 'watch', label: '관심 종목', sub: null,
    items: [itemOf(61, 1, { title: '가상전자, 자사주 소각 결정', summary: '보통주 200만 주를 소각한다.', sources: [src(9, '공시 알리미', '[가상전자] 주식소각결정')] })] }] };
// 같은 날 저녁에 수동으로 만든 브리핑(지난 브리핑을 보던 중에 생기면 그리로 옮긴다)
const BRIEF8 = { ...BRIEF6, id: 8, trigger: 'manual', created_at: '2026-12-03T09:02:00+00:00', window_start: '2026-12-02T22:00:00+00:00',
  window_end: '2026-12-03T09:00:00+00:00', stats: { messages: 23, items: 1, clusters: 9 }, sections: [{ key: 'watch', label: '관심 종목', sub: null,
    items: [itemOf(81, 1, { title: '가상전자, 화성 연구시설 개소', summary: '가상전자는 화성 R&D 연구시설을 열었다고 밝혔다.', nature: 'announcement', source_name: '가상전자',
      sources: [src(14, '여의도 아침노트', '가상전자, 화성 R&D 연구시설 개소')] })] }] };
const msg = (id, role, text, p = {}) => ({ id, role, text, parts: role === 'assistant' ? [{ text, cites: [] }] : [], sources: [], status: 'done', error: null,
  item_id: null, created_at: '2026-12-02T23:00:00+00:00', mismatch: [], ...p });

// 섹터·매크로 선택지는 코어(core/pfa/catalog.py)에서 그대로 받아 둔다(가짜 코어와 진짜 목록이 어긋나지 않게)
function interestOptions() {
  const code = 'import sys, json\nsys.path.insert(0, sys.argv[1])\nfrom pfa import catalog\nprint(json.dumps(catalog.public()))';
  return JSON.parse(execFileSync(L.PYTHON, ['-c', code, path.join(L.ROOT, 'core')], { encoding: 'utf8', windowsHide: true }));
}

function qrDataUrl() {
  const code = 'import qrcode, io, base64\nb = io.BytesIO()\nqrcode.make("tg://login?token=PFA-E2E-FAKE-NOT-A-REAL-TOKEN").save(b, format="PNG")\nprint("data:image/png;base64," + base64.b64encode(b.getvalue()).decode())';
  return execFileSync(L.PYTHON, ['-c', code], { encoding: 'utf8', windowsHide: true }).trim();
}

async function main() {
  if (!fs.existsSync(path.join(L.DESKTOP, 'renderer', 'dist', 'index.html'))) throw new Error('화면 빌드 결과가 없습니다. npm run build 를 먼저 실행해 주세요.');
  const QR = qrDataUrl();
  const OPTIONS = interestOptions();
  console.log(`증거 폴더: ${OUT}\n임시 데이터: ${DATA}\n(가짜 코어: 화면이 보내는 요청에 정해 둔 응답을 돌려준다)`);

  const app = await electron.launch({ executablePath: L.ELECTRON_EXE, args: L.APP_ARGS, cwd: L.APP_CWD, env: L.assertFakeTaskjob(ENV), timeout: 60_000 });
  const mainPid = app.process().pid;
  fs.writeFileSync(path.join(OUT, 'run.json'), JSON.stringify({ electronPid: mainPid, data: DATA }, null, 2));
  let closed = false;
  app.process().once('exit', () => { closed = true; });

  try {
    const idle = { state: 'idle', done: 0, total: 0, current: null, rows: [], summary: null, error: null, warnings: [] };
    const state = { has_keys: true, logged_in: false, me: null, channels_selected: 0, interests_saved: false, collect: 'idle', review_pending: false };
    const runsNone = { runs: [], job: null, last: null, review_pending: false, brief_time: '07:00', next_at: '2026-12-03T22:00:00+00:00', last_collect_at: null };
    const fake = {
      'GET /api/state': state,
      'POST /api/login/qr/start': { qr_png: QR, expires_in: 30 },
      'GET /api/login/qr/status': { status: 'waiting', qr_png: QR, me: null },
      'GET /api/channels': CHANNELS,
      'POST /api/channels': { ok: true, count: 0 },
      'GET /api/llm/providers': PROVIDERS, 'GET /api/llm/providers?refresh=1': PROVIDERS,
      'GET /api/llm/settings': { order: ['claude', 'codex', 'ollama'], models: { claude: 'sonnet' }, enabled: { claude: true, codex: true, ollama: false } },
      'POST /api/llm/settings': { ok: true },
      'POST /api/llm/claude/test': { ok: true, seconds: 2.1 },
      'GET /api/llm/jobs': { claude: { login: null, install: null }, codex: { login: null, install: null }, ollama: { login: null, install: null } },
      'POST /api/llm/codex/login': { ok: true, job: job() },
      'DELETE /api/llm/codex/login': { ok: true },
      'GET /api/interests': { macro: [], sectors: [], stocks: [], briefing_items: 10 },
      'POST /api/interests': { ok: true },
      'GET /api/interests/options': OPTIONS,
      'GET /api/channels/stats': { counting: false, done: 0, total: 0, stopped: null, rows: [] },
      'POST /api/app/open': { ok: true },
      'POST /api/collect/start': { ok: true },
      'GET /api/collect/status': idle,
      'POST /api/review/done': { ok: true, started: true },
      'GET /api/briefings': runsNone,
      'GET /api/briefings/6': BRIEF6,
      'GET /api/briefings/7': BRIEF7,
      'POST /api/feedback': { ok: true },
      'GET /api/briefings/6/chat': { messages: [], pending: false },
      'GET /api/briefings/7/chat': { messages: [], pending: false },
      'GET /api/briefings/8': BRIEF8, 'GET /api/briefings/8/chat': { messages: [], pending: false },
      'POST /api/briefings/7/chat': { ok: true, message_id: 2 },
      'GET /api/settings/briefing': { time: '07:00', skip_closed: true },
      'GET /api/notify': { hook: null, enabled: false, last: null },
      'GET /api/muted': { items: [] },
      'GET /api/keys': { api_id: '12345678', has_hash: true },
      'POST /api/telegram/reconnect': { telegram: 'ok' },
      'POST /api/settings/briefing': { ok: true },
      'GET /api/settings/summarizer': { value: 'app', options: ['app', 'mcp'] },
      'POST /api/settings/summarizer': { ok: true },
      'GET /api/settings/collector': { registered: false, last: null },
      'GET /api/connect': { mcpb: { made_at: null, opened: null }, folder: { path: null, made_at: null, state: null } },
      'POST /api/connect': { mcpb: { made_at: '2026-12-10T00:30:00+00:00', opened: true }, folder: { path: null, made_at: null, state: null } },
      'POST /api/connect/folder': { mcpb: { made_at: '2026-12-10T00:30:00+00:00', opened: true }, folder: { path: 'D:/claude-tasks/pfa', made_at: '2026-12-10T00:30:00+00:00', state: 'ok' } },
      'POST /api/connect/folder/open': { ok: true },
      'DELETE /api/llm/codex/install': { ok: true },
      'GET /api/diagnostics': { messages: 2140, clusters: 980, db_bytes: 4_300_000, llm_24h: { calls: 1, failed: 0 },
        runs: [{ id: 7, trigger: 'first', status: 'ready', started_at: '2026-12-02T22:00:00+00:00', finished_at: '2026-12-02T22:01:10+00:00', error: null }] },
    };
    await app.evaluate(({ ipcMain, shell }, f) => {
      globalThis.__fake = f; globalThis.__calls = []; globalThis.__opened = [];
      shell.openExternal = async (url) => { globalThis.__opened.push(url); };
      ipcMain.removeHandler('pfa:api');
      ipcMain.handle('pfa:api', async (_e, req) => {
        const key = `${req.method} ${req.path}`;
        globalThis.__calls.push({ key, body: req.body });
        if (key in globalThis.__fake) return { status: 200, data: globalThis.__fake[key] };
        return { status: 404, data: { error: `가짜 코어에 없는 요청입니다: ${key}` } };
      });
    }, fake);
    const patch = (p) => app.evaluate((_x, q) => { Object.assign(globalThis.__fake, q); }, p);
    const calls = () => app.evaluate(() => globalThis.__calls.slice());

    const win = await app.firstWindow();
    const consoleErrors = [];
    win.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
    win.on('pageerror', (e) => consoleErrors.push('pageerror: ' + e.message));
    await win.waitForURL((u) => u.toString().startsWith('pfa://app/'), { timeout: 60_000 });
    await win.reload(); // 처리기를 바꾸기 전에 받은 응답이 섞이지 않게 처음부터 다시 그린다
    await setSize(app, 1280, 800);

    // ── 1. QR 대기 ──
    await waitScreen(win, 'qr');
    await win.locator('#qr-box img').waitFor({ timeout: 15_000 });
    await win.evaluate(() => document.fonts.ready);
    const count1 = await win.locator('.wait').innerText();
    check('qr.code-and-countdown', /\d+초 뒤 새 코드/.test(count1), count1.replace(/\n/g, ' '));
    await shot(win, 'qr-waiting-1280-light');
    await setSize(app, 900, 700);
    check('qr.900-no-overflow', (await overflow(win)).sw <= 900, await overflow(win));
    await shot(win, 'qr-waiting-900-light');
    await setSize(app, 1280, 800);

    // 2단계 인증 비밀번호
    await patch({ 'GET /api/login/qr/status': { status: 'need_password', qr_png: null, me: null }, 'POST /api/login/password': { ok: true, me: { name: '홍길동', username: 'hong' } } });
    await win.locator('#pw-form').waitFor({ timeout: 10_000 });
    check('qr.password-form', await win.locator('#password').evaluate((el) => el.type === 'password' && document.activeElement === el));
    await shot(win, 'qr-password-1280-light');
    await win.fill('#password', 'correct horse');
    state.logged_in = true; state.me = { name: '홍길동', username: 'hong' };
    await patch({ 'GET /api/state': state });
    await win.locator('#password').press('Enter');

    // ── 2. 채널 고르기: 로그인되면 저절로 넘어온다 ──
    await waitScreen(win, 'channels');
    const sent = (await calls()).find((c) => c.key === 'POST /api/login/password');
    check('qr.password-sent-then-advances', sent && sent.body.password === 'correct horse');
    await win.locator('.ob-list tbody tr').first().waitFor();
    const lead = await win.innerText('#ch-lead');
    const pre = await win.evaluate(() => Array.from(document.querySelectorAll('.ob-list input.cb')).filter((c) => c.checked).map((c) => c.getAttribute('aria-label')));
    check('channels.preselected-economic', /구독 10곳 · 경제 채널 \d+곳 미리 고름/.test(lead) && pre.includes('여의도 아침노트') && pre[0] === (await win.locator('.ob-list tbody tr').first().locator('input').getAttribute('aria-label')) && !pre.includes('동네 맛집 알림') && !pre.includes('코인 새벽반'), { lead, pre });
    await shot(win, 'channels-1280-light');
    // 키보드: 체크박스에 초점을 두고 Space 로 고르기
    const box = win.getByRole('checkbox', { name: '동네 맛집 알림' });
    await box.focus();
    await win.keyboard.press('Space');
    check('channels.keyboard-toggle', await box.isChecked());
    await win.keyboard.press('Space');
    await win.fill('input[type="search"]', '반도체');
    check('channels.search-filters', (await win.locator('.ob-list tbody tr').count()) === 1);
    await win.fill('input[type="search"]', '');
    await setSize(app, 900, 700);
    check('channels.900-no-overflow', (await overflow(win)).sw <= 900, await overflow(win));
    await shot(win, 'channels-900-light');
    await setSize(app, 1280, 800);
    const picked = pre.length;
    state.channels_selected = picked;
    await patch({ 'GET /api/state': state, 'GET /api/channels': CHANNELS.map((c) => ({ ...c, selected: pre.includes(c.title) })) });
    await win.getByRole('button', { name: '계속' }).click();

    // ── 3. AI 연결 ──
    await waitScreen(win, 'ai');
    const ids = (await calls()).filter((c) => c.key === 'POST /api/channels').pop();
    check('channels.saved-ids', ids && ids.body.ids.length === picked, ids && ids.body);
    await win.locator('#llm-rows [data-provider]').first().waitFor();
    // 로그인된 AI 가 있으면 시험 전에도 계속(한도·오프라인으로 시험이 실패해도 첫 실행을 끝낼 수 있게)
    check('ai.next-enabled-when-signed-in', !(await win.isDisabled('#ai-next')) && (await win.innerText('.ob-foot')).trim() === '계속', await win.innerText('.ob-foot'));
    check('ai.no-recheck-button', (await win.getByRole('button', { name: '다시 확인' }).count()) === 0
      && (await win.innerText('[data-provider="claude"] [data-act="test"]')) === '연결 시험' && !/v2\.1\.0/.test(await win.innerText('[data-provider="claude"]')));
    check('ai.step-list', (await win.locator('.ob-steps .st.done').count()) === 2 && /곳/.test(await win.innerText('.ob-steps li:nth-child(2)')), (await win.innerText('.ob-steps')).replace(/\n/g, ' / '));
    check('ai.summarizer-row-above-providers', (await win.locator('.ob-main .srow').first().innerText()).replace(/\n/g, ' ') === '요약 담당 앱 Claude 예약 작업'
      && (await win.locator('#summarizer [role="radio"][aria-checked="true"]').innerText()) === '앱', (await win.locator('.ob-main .srow').first().innerText()).replace(/\n/g, ' '));
    check('ai.connect-rows-hidden-for-app', (await win.locator('#connect-state').count()) === 0 && !/Claude 데스크톱 채팅 연결|예약 작업 폴더/.test(await win.innerText('.ob-main')));
    await shot(win, 'ai-untested-1280-light');
    await win.locator('[data-provider="claude"] [data-act="test"]').click(); // 가짜 응답이다. 실제 AI를 부르지 않는다.
    await win.locator('[data-provider="claude"][data-phase="ready"]').waitFor({ timeout: 10_000 });
    check('ai.connected-enables-next', !(await win.isDisabled('#ai-next')) && /연결됨/.test(await win.innerText('[data-provider="claude"]'))
      && !/\d초/.test(await win.innerText('[data-provider="claude"] .st-line'))
      && (await win.locator('[data-provider="claude"] [data-act="test"]').count()) === 0, (await win.innerText('[data-provider="claude"] .st-line')));
    // 로그인(가짜): 창 없이 도는 동안 '로그인 중' + 브라우저 열기 + 취소. 취소하면 '연결 안 됨'으로 돌아온다
    await patch({ 'GET /api/llm/jobs': { codex: { login: job(), install: null } } });
    await win.locator('[data-provider="codex"] [data-act="login"]').click();
    await win.locator('[data-provider="codex"] [data-act="cancel-login"]').waitFor({ timeout: 10_000 });
    const codexRow = await win.innerText('[data-provider="codex"]');
    check('ai.login-running-ui', /로그인 중/.test(codexRow) && /브라우저 열기/.test(codexRow) && /취소/.test(codexRow) && !/코드/.test(codexRow), codexRow.replace(/\n/g, ' / '));
    await shot(win, 'ai-login-running-1280-light');
    await win.locator('[data-provider="codex"] a', { hasText: '브라우저 열기' }).click();
    await sleep(400);
    check('ai.login-url-external', (await app.evaluate(() => globalThis.__opened.slice())).includes(LOGIN_URL) && win.url().startsWith('pfa://app/'));
    await patch({ 'GET /api/llm/jobs': { codex: { login: job({ state: 'cancelled' }), install: null } } });
    await win.locator('[data-provider="codex"] [data-act="cancel-login"]').click();
    await win.locator('[data-provider="codex"] [data-act="login"]').waitFor({ timeout: 10_000 });
    check('ai.login-cancel', (await calls()).some((c) => c.key === 'DELETE /api/llm/codex/login') && /연결 안 됨/.test(await win.innerText('[data-provider="codex"]')));
    // 10분이 지나 멈춘 경우: 사유 한 줄과 다시 로그인
    await patch({ 'GET /api/llm/jobs': { codex: { login: job({ state: 'timeout', error: '10분 초과로 멈춤' }), install: null } } });
    await win.locator('[data-provider="codex"] [data-act="login"]').click();
    await win.locator('[data-provider="codex"] [role="alert"]').waitFor({ timeout: 10_000 });
    check('ai.login-timeout-shown', /10분/.test(await win.innerText('[data-provider="codex"]')) && await win.locator('[data-provider="codex"] [data-act="login"]').isVisible());
    await shot(win, 'ai-connected-1280-light');
    await win.click('#ai-next');

    // ── 4. 관심: 주 단추는 '시작' 하나. 빈 채로 시작하면 저장하지 않는다 ──
    await waitScreen(win, 'interests');
    check('progress.ai-remembered', (await win.evaluate(() => localStorage.getItem('pfa.onboarding'))) === 'ai');
    await win.reload();
    await waitScreen(win, 'interests', 30_000);
    check('restore.reload-returns-to-interests', true);
    await win.locator('#int-sectors button.opt').first().waitFor({ timeout: 10_000 });
    check('interests.title-and-options', (await win.innerText('.ob-main h1')) === '관심' && (await win.locator('#int-sectors .opt-gl').count()) >= 8,
      await win.locator('#int-sectors .opt-gl').allInnerTexts());
    check('interests.single-primary-and-macro', (await win.locator('#int-skip').count()) === 0 && (await win.innerText('.ob-foot')).trim() === '시작'
      && (await win.locator('#int-macro button.opt').count()) > 0);
    await shot(win, 'interests-1280-light');
    await setSize(app, 900, 700);
    check('interests.900-no-overflow', (await overflow(win)).sw <= 900, await overflow(win));
    check('interests.900-start-visible', await win.locator('#int-save').evaluate((el) => { const r = el.getBoundingClientRect(); return r.bottom <= window.innerHeight && r.top >= 0; }));
    await shot(win, 'interests-900-light');
    await setSize(app, 1280, 800);
    const pickedCh = CHANNELS.filter((c) => pre.includes(c.title));
    const ROWS = rowsFor(pickedCh);
    const collectJob = (done) => ({ kind: 'collect', trigger: 'first', phase: 'collect', done, total: picked, current: '매크로 한입', run_id: null, started_at: '2026-12-03T00:59:00+00:00' });
    await patch({ 'GET /api/collect/status': { ...idle, state: 'running', done: 3, total: picked, current: '매크로 한입', rows: ROWS.slice(0, 3) },
      'GET /api/briefings': { ...runsNone, job: collectJob(3) } });
    await win.click('#int-save');

    // ── 5. 앱 틀: 첫 수집(진행 표시) ──
    await waitScreen(win, 'app:briefing');
    const afterSkip = await calls();
    check('finish.app-open-no-interests-write', afterSkip.some((c) => c.key === 'POST /api/app/open') && !afterSkip.some((c) => c.key === 'POST /api/interests'));
    check('shell.nav-three', (await win.locator('.nav a').count()) === 3, await win.locator('.nav a').allInnerTexts());
    await win.locator('#briefing-empty[data-job="collect"]').waitFor({ timeout: 10_000 });
    const side = (await win.innerText('#collect-status')).replace(/\n/g, ' / ');
    check('shell.status-reading', /채널 글 읽는 중/.test(side) && side.includes(`3 / ${picked}곳`), side);
    check('shell.briefing-progress', /3 \/ \d+곳/.test(await win.innerText('#brief-progress')) && /매크로 한입/.test(await win.innerText('#briefing-empty')), (await win.innerText('#briefing-empty')).replace(/\n/g, ' / '));
    const bar = await win.evaluate(() => { const b = document.querySelector('#brief-bar'); return b && { now: b.getAttribute('aria-valuenow'), max: b.getAttribute('aria-valuemax'), w: b.firstElementChild.style.width, h: b.getBoundingClientRect().height }; });
    check('shell.briefing-progress-bar', !!bar && bar.now === '3' && Number(bar.max) === picked && /%$/.test(bar.w) && bar.h >= 3, bar);
    // 첫 수집 중(아직 브리핑 없음)에는 잠긴 '새 글 읽고 만들기'를 보이지 않는다
    check('shell.brief-now-hidden-during-first-collect', (await win.locator('#brief-now').count()) === 0);
    await shot(win, 'app-briefing-reading-1280-light');

    // 수집 끝 → 검토 한 번
    await patch({ 'GET /api/collect/status': { ...idle, state: 'done', done: picked, total: picked, rows: ROWS, summary: { per_day_total: 305, chars_per_day: 884500 },
      finished_at: '2026-12-03T01:00:00+00:00', warnings: ["'바이오 임상 노트' 채널을 읽지 못해 건너뛰었습니다: 텔레그램이 잠시 기다리라고 했습니다."] },
    'GET /api/briefings': { ...runsNone, review_pending: true, last_collect_at: '2026-12-03T01:00:00+00:00',
      last: { kind: 'collect', ok: true, error: null, warnings: [], finished_at: '2026-12-03T01:00:00+00:00', run_id: null } } });
    await win.locator('#ch-review tbody tr').first().waitFor({ timeout: 10_000 });
    check('shell.status-review-pending', /채널 확인 대기/.test(await win.innerText('#collect-status')) && !/다음 브리핑/.test(await win.innerText('#collect-status')), (await win.innerText('#collect-status')).replace(/\n/g, ' / '));
    const review = await win.evaluate(() => Array.from(document.querySelectorAll('#ch-review tbody tr')).map((tr) => ({
      id: Number(tr.dataset.id), zero: tr.dataset.zero === '1', heavy: tr.classList.contains('heavy'), off: !tr.querySelector('input').checked,
      total: Number(tr.children[2].textContent.replace(/,/g, '')), share: tr.children[3].textContent,
    })));
    const zeroRow = review.find((r) => r.zero);
    check('review.sorted-by-total', review.every((r, i) => i === 0 || review[i - 1].total >= r.total), review.map((r) => r.total));
    check('review.zero-suggested-excluded', !!zeroRow && zeroRow.off && review.filter((r) => r.off).length === 1, review);
    check('review.heavy-on-top', review[0].heavy && /%$/.test(review[0].share) && review.filter((r) => r.heavy).length === 1, review[0]);
    // 뺄 수는 위 막대의 주 단추 하나에(제목 '채널 확인')
    const foot = await win.evaluate(() => ({ label: document.querySelector('#rv-save').textContent, top: !!document.querySelector('#rv-save').closest('.topbar'),
      title: document.querySelector('.topbar h1').textContent, buttons: document.querySelectorAll('#ch-review button').length }));
    check('review.count-on-topbar-button', foot.label === '1곳 빼고 첫 브리핑 만들기' && foot.top && foot.title === '채널 확인' && foot.buttons === 0, foot);
    check('review.no-separate-count', (await win.locator('#rv-count').count()) === 0);
    await shot(win, 'app-briefing-review-1280-light');
    await setSize(app, 900, 700);
    check('review.900-no-overflow', (await overflow(win)).sw <= 900, await overflow(win));
    await shot(win, 'app-briefing-review-900-light');
    await setSize(app, 1280, 800);
    await win.locator('#ch-review tbody tr').first().locator('input').click();
    check('review.user-can-exclude-heavy', (await win.innerText('#rv-save')) === '2곳 빼고 첫 브리핑 만들기', await win.innerText('#rv-save'));
    await win.locator('#ch-review tbody tr').first().locator('input').click();
    const keptIds = review.filter((r) => !r.off).map((r) => r.id);
    await patch({ 'GET /api/channels': CHANNELS.map((c) => ({ ...c, selected: keptIds.includes(c.id) })) });
    state.channels_selected = keptIds.length; state.collect = 'done';
    // 확정 → 첫 브리핑(요약 중)
    await patch({ 'GET /api/state': state, 'GET /api/briefings': { ...runsNone, last_collect_at: '2026-12-03T01:00:00+00:00',
      job: { kind: 'brief', trigger: 'first', phase: 'summarize', done: picked, total: picked, current: null, run_id: 7, started_at: '2026-12-03T01:00:05+00:00' } } });
    await win.click('#rv-save');
    await win.locator('#brief-progress[data-phase="summarize"]').waitFor({ timeout: 10_000 });
    const confirmCalls = (await calls()).map((c) => c.key);
    const sentIds = (await calls()).filter((c) => c.key === 'POST /api/channels').pop();
    const sorted = (a) => JSON.stringify([...a].sort((x, y) => x - y));
    check('review.confirm-saves-then-briefs', sentIds && sorted(sentIds.body.ids) === sorted(keptIds)
      && confirmCalls.lastIndexOf('POST /api/review/done') > confirmCalls.lastIndexOf('POST /api/channels'), sentIds && sentIds.body);
    await shot(win, 'app-briefing-summarizing-1280-light');

    // ── 6. 첫 브리핑 ──
    const RUNS = { ...runsNone, last_collect_at: '2026-12-03T01:00:00+00:00', runs: [{ id: 6, status: 'ready', trigger: 'first', created_at: BRIEF6.created_at, items: 1 }, { id: 7, status: 'ready', trigger: 'schedule', created_at: BRIEF7.created_at, items: 3, names: ['가상전자', '반도체', '시장'] }],
      last: { kind: 'brief', ok: true, error: null, warnings: [], finished_at: '2026-12-03T01:01:00+00:00', run_id: 7 } };
    await patch({ 'GET /api/briefings': RUNS });
    await win.locator('#briefing-doc[data-run="7"]').waitFor({ timeout: 10_000 });
    await win.evaluate(() => document.fonts.ready);
    const docInfo = await win.evaluate(() => ({
      secs: Array.from(document.querySelectorAll('.sec-h b')).map((b) => b.textContent),
      html: !!document.querySelector('#briefing-doc script, #briefing-doc .it b'),
      meta: document.querySelector('#brief-meta').innerText,
      flag: document.querySelector('[data-item="72"] .flag')?.textContent,
      quiet: Array.from(document.querySelectorAll('.quiet')).map((e) => e.textContent).join(' | '),
    }));
    check('brief.sections', JSON.stringify(docInfo.secs) === JSON.stringify(['관심 종목', '관심 밖']), docInfo.secs);
    check('brief.text-not-html', !docInfo.html &&(await win.innerText('[data-item="71"]')).includes('<script>alert(1)</script>'));
    check('brief.meta', /글 412건 · 항목 3개/.test(docInfo.meta) && /요약 Claude/.test(docInfo.meta), docInfo.meta.replace(/\n/g, ' '));
    check('brief.number-flag', /요약 1\.2조 원 · 원문 1조 원/.test(docInfo.flag || ''), docInfo.flag);
    check('brief.single-column', (await win.locator('#briefing-doc aside, #briefing-doc .rail').count()) === 0);
    check('brief.quiet-watch', /가상조선/.test(docInfo.quiet || ''), docInfo.quiet);
    const nat = await win.evaluate(() => [71, 72, 73].map((id) => { const e = document.querySelector(`[data-item="${id}"] .nat`); return e ? [e.textContent, e.className] : null; }));
    check('brief.nature-labels', JSON.stringify(nat) === JSON.stringify([['공시', 'nat'], ['미확인', 'nat nat-warn'], ['보도 · 연합뉴스 · 원출처 2곳', 'nat']]), nat);
    check('brief.title-plain', (await win.innerText('#brief-title')).trim() === '12월 3일 목요일 07:00' && !/생성/.test(docInfo.meta)
      && (await win.locator('#brief-title button, #brief-list, .rp-pop').count()) === 0, await win.innerText('#brief-title'));
    // 출처(요약 바로 아래, 성격 + 채널 칩)와 이전 소식(따로 떨어진 묶음: 날짜 · 한 줄 · 채널)이 섞이지 않는다
    const sp = await win.evaluate(() => {
      const it = document.querySelector('[data-item="71"]');
      const past = it.querySelector('.it-past');
      return { first: it.querySelector('.it-sum').nextElementSibling?.querySelector('dt')?.textContent, src: it.querySelector('.it-src')?.innerText.replace(/\s+/g, ' '),
        pastHead: past?.querySelector('h4')?.textContent, rows: Array.from(past?.querySelectorAll('.past-row') ?? []).map((r) => Array.from(r.children).map((c) => c.textContent)),
        chipsInPast: past?.querySelectorAll('.cite').length, noPast72: !document.querySelector('[data-item="72"] .it-past') };
    });
    check('brief.source-and-past-apart', sp.first === '출처' && /^공시 공시 알리미 12\/02 16:05 외 1곳$/.test(sp.src) && sp.pastHead === '이전 소식'
      && JSON.stringify(sp.rows) === JSON.stringify([['11/27', '지난주 실적 개선 전망 보도가 있었다.', '여의도 아침노트']]) && sp.chipsInPast === 0 && sp.noPast72, sp);
    check('shell.brief-now-enabled', !(await win.isDisabled('#brief-now')));
    await shot(win, 'app-briefing-1280-light');
    // 근거 원문(태그는 글자로) → 텔레그램은 바깥 브라우저
    await win.locator('[data-item="71"] .it-src button.cite').first().click();
    const pop = win.locator('.pop[data-pop="11"]');
    await pop.waitFor({ timeout: 5000 });
    check('source.excerpt-as-text', (await pop.innerText()).includes('<b>1.2조 원</b>') && (await pop.locator('b').count()) === 0 && /^출처/.test(await pop.innerText()), (await pop.innerText()).replace(/\n/g, ' / '));
    await shot(win, 'app-briefing-source-1280-light');
    await pop.locator('a', { hasText: '원문 열기' }).click();
    await sleep(400);
    check('source.link-external', (await app.evaluate(() => globalThis.__opened.slice())).includes('https://t.me/disclose_bot/11') && win.url().startsWith('pfa://app/'));
    await win.keyboard.press('Escape');
    check('source.esc-closes', (await win.locator('.pop').count()) === 0);
    // 이전 소식 줄은 그 자리에서 펼친다(떠 있는 팝업이 아니다): 원문 전체 + 원문 열기
    await win.locator('[data-item="71"] .past-row').first().click();
    const pastOpen = win.locator('[data-item="71"] .past-open');
    check('past.opens-inline', (await pastOpen.isVisible()) && (await win.locator('.pop').count()) === 0 && /가상전자 실적 개선 전망/.test(await pastOpen.innerText())
      && (await pastOpen.locator('a', { hasText: '원문 열기' }).getAttribute('href')) === 'https://t.me/yeouido_note/60', await pastOpen.innerText().catch(() => ''));
    await shot(win, 'app-briefing-past-1280-light');
    await win.locator('[data-item="71"] .past-row').first().click();
    // 피드백
    await win.locator('[data-item="71"]').getByRole('button', { name: '유용' }).click();
    await win.locator('[data-item="72"]').getByRole('button', { name: '무관' }).click();
    await sleep(400);
    const fbs = (await calls()).filter((c) => c.key === 'POST /api/feedback').map((c) => c.body);
    check('feedback.sent', fbs.some((b) => b.item_id === 71 && b.value === 'useful') && fbs.some((b) => b.item_id === 72 && b.value === 'irrelevant' && b.reason === null), fbs);
    check('feedback.no-reason-chips', (await win.locator('[data-item="72"] .fb button').count()) === 3 && (await win.locator('.fb .chip').count()) === 0);
    // 평가와 더 알려줘는 따로 남는다(71: 유용 + 물었음)
    const fbItem = (it, fb, more = false) => ({ ...it, feedback: fb, more });
    const BRIEF7fb = { ...BRIEF7, sections: BRIEF7.sections.map((s) => ({ ...s, items: s.items.map((it) => (it.id === 71 ? fbItem(it, { value: 'useful', reason: null }, true)
      : it.id === 72 ? fbItem(it, { value: 'irrelevant', reason: null }) : it)) })) };
    // 더 알려줘 → 아래 대화로(답 쓰는 중 → 출처 칩)
    const q1 = msg(1, 'user', '더 알려줘', { item_id: 71 });
    await patch({ 'GET /api/briefings/7': BRIEF7fb, 'GET /api/briefings/7/chat': { messages: [q1, msg(2, 'assistant', '', { status: 'pending', item_id: 71, parts: [] })], pending: true } });
    await win.locator('[data-item="71"]').getByRole('button', { name: '더 알려줘' }).click();
    await win.locator('#conv .wait').waitFor({ timeout: 10_000 });
    const askSent = (await calls()).filter((c) => c.key === 'POST /api/briefings/7/chat').pop();
    check('chat.more-sends-item', askSent && askSent.body.item_id === 71, askSent && askSent.body);
    await shot(win, 'app-chat-pending-1280-light');
    const a2 = msg(2, 'assistant', '', { item_id: 71, parts: [{ head: '세부', text: '영업이익 1.2조 원은 잠정치 <img src=x onerror=alert(1)>', cites: [11] }, { head: '과거', text: '지난주 실적 개선 전망 보도', cites: [60] }],
      sources: [src(11, '공시 알리미', '[가상전자] 잠정실적'), src(60, '여의도 아침노트', '가상전자 실적 개선 전망', { link: 'https://t.me/yeouido_note/60' })] });
    await patch({ 'GET /api/briefings/7/chat': { messages: [q1, a2], pending: false } });
    await win.locator('#conv .cite').first().waitFor({ timeout: 10_000 });
    const conv = await win.innerText('#conv');
    check('chat.answer-with-cites', /^1\. 가상전자, 3분기/.test(await win.innerText('#conv .q')) && /더 알려줘/.test(await win.innerText('#conv .q')) && (await win.locator('#conv .cite').count()) === 2 && (await win.locator('#conv img').count()) === 0 && conv.includes('<img src=x')
      && (await win.locator('#conv .a-sec h4').allInnerTexts()).join() === '세부,이전 소식' && (await win.locator('#conv .a-sec li').count()) === 2, conv.replace(/\n/g, ' / ').slice(0, 160));
    await win.locator('#conv .cite').first().click();
    check('chat.cite-pop', await win.locator('#conv .pop').isVisible());
    await win.keyboard.press('Escape');
    // 직접 질문(Enter)
    await patch({ 'GET /api/briefings/7/chat': { messages: [q1, a2, msg(3, 'user', '가상전자 다음 일정은?'), msg(4, 'assistant', '저장된 자료에 없습니다.')], pending: false } });
    await win.fill('#ask', '가상전자 다음 일정은?');
    await win.locator('#ask').press('Enter');
    await sleep(300);
    const typed = (await calls()).filter((c) => c.key === 'POST /api/briefings/7/chat').pop();
    check('chat.enter-sends', typed && typed.body.text === '가상전자 다음 일정은?' && typed.body.item_id === null && (await win.inputValue('#ask')) === '', typed && typed.body);
    await win.waitForFunction(() => document.querySelector('#conv')?.innerText.includes('저장된 자료에 없습니다.'), null, { timeout: 10_000 });
    check('chat.none-offers-web-retry', await win.locator('#conv [data-web-retry="4"]').isVisible());
    await win.locator('#conv').scrollIntoViewIfNeeded();
    await shot(win, 'app-chat-1280-light');
    // 웹 검색을 켠 질문: 보낼 때만 web:true, 보낸 뒤 스위치는 꺼진다. 웹 출처는 '사이트 이름 ↗'(https 만 링크), 제목은 글자로
    const webSw = win.getByRole('switch', { name: '웹 검색' });
    check('chat.web-off-by-default', (await webSw.getAttribute('aria-checked')) === 'false');
    await webSw.click();
    await shot(win, 'app-chat-web-on-1280-light');
    const q5 = msg(5, 'user', '가상전자 북미 공장 소식', { web: true });
    const a6 = msg(6, 'assistant', '', { parts: [
      { head: '저장된 글', text: '북미 데이터센터 고객사와 공급계약', cites: [11], web: [] },
      { head: '웹', text: '북미 공장 착공은 내년 상반기로 보도됐다', cites: [], web: [{ url: 'https://news.example.com/a/123', title: '가상전자 북미 공장 <b>착공</b>', site: 'news.example.com' }] },
    ], sources: [src(11, '공시 알리미', '[가상전자] 단일판매·공급계약')] });
    await patch({ 'GET /api/briefings/7/chat': { messages: [q1, a2, msg(3, 'user', '가상전자 다음 일정은?'), msg(4, 'assistant', '저장된 자료에 없습니다.'), q5, a6], pending: false } });
    await win.fill('#ask', '가상전자 북미 공장 소식');
    await win.locator('#ask').press('Enter');
    await win.locator('#conv a.cite-web').first().waitFor({ timeout: 10_000 });
    const webSent = (await calls()).filter((c) => c.key === 'POST /api/briefings/7/chat').pop();
    const plainSent = (await calls()).filter((c) => c.key === 'POST /api/briefings/7/chat').slice(-2)[0];
    check('chat.web-flag-only-when-on', webSent.body.web === true && !('web' in plainSent.body) && (await webSw.getAttribute('aria-checked')) === 'false', [plainSent.body, webSent.body]);
    const wl = win.locator('#conv a.cite-web').first();
    check('chat.web-source-shown', (await wl.innerText()).trim() === 'news.example.com' && (await wl.getAttribute('title')) === '가상전자 북미 공장 <b>착공</b>'
      && (await win.locator('#conv a.cite-web b').count()) === 0 && (await win.locator('#conv .q[data-web] .q-tag').innerText()) === '웹 검색');
    await wl.click();
    await sleep(400);
    check('chat.web-link-external', (await app.evaluate(() => globalThis.__opened.slice())).includes('https://news.example.com/a/123') && win.url().startsWith('pfa://app/'));
    await wl.scrollIntoViewIfNeeded();
    await shot(win, 'app-chat-web-1280-light');
    // 브리핑 기록: 사이드바에 늘 보이는 날짜 묶음 + 시각 · 항목 N, 지금 보는 줄 표시. 제목 목록·‹ › 단추 없음
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 0));
    const rl = () => win.evaluate(() => Array.from(document.querySelectorAll('#runs .rl-g')).map((g) => ({ day: g.getAttribute('aria-label'),
      rows: Array.from(g.querySelectorAll('a.rl-row')).map((r) => [r.innerText.replace(/\s+/g, ' ').trim(), r.getAttribute('aria-current')]) })));
    const rl1 = await rl();
    check('nav.history-list', JSON.stringify(rl1) === JSON.stringify([{ day: '12월 3일 목요일', rows: [['가상전자·반도체 외 1 07:00 · 항목 3', 'true']] }, { day: '12월 2일 수요일', rows: [['07:00 · 항목 1', null]] }])
      && (await win.locator('#day-prev, #day-next, .daynav, #brief-list').count()) === 0 && (await win.locator('#brief-past').count()) === 0, rl1);
    await shot(win, 'app-briefing-history-1280-light');
    await win.click('#runs a[data-run="6"]');
    await win.locator('#briefing-doc[data-run="6"]').waitFor({ timeout: 10_000 });
    check('nav.pick-old', win.url().endsWith('#/briefing/6') && /자사주 소각/.test(await win.innerText('#briefing-doc')) && (await win.locator('#conv .a').count()) === 0
      && (await win.getAttribute('#runs a[data-run="6"]', 'aria-current')) === 'true' && (await win.innerText('#brief-past')) === '지난 브리핑'
      && (await win.locator('#brief-latest').isVisible()), win.url());
    await shot(win, 'app-briefing-old-1280-light');
    await win.click('#brief-latest');
    await win.locator('#briefing-doc[data-run="7"]').waitFor({ timeout: 10_000 });
    check('nav.latest-button', win.url().endsWith('#/briefing') && (await win.locator('#brief-past, #brief-latest').count()) === 0 && (await win.locator('#conv .a').count()) >= 1);
    await win.keyboard.press('[');
    await win.locator('#briefing-doc[data-run="6"]').waitFor({ timeout: 10_000 });
    await win.keyboard.press(']');
    await win.locator('#briefing-doc[data-run="7"]').waitFor({ timeout: 10_000 });
    check('nav.key-next-unpins', win.url().endsWith('#/briefing') && (await win.locator('#conv .a').count()) >= 1);
    await win.keyboard.press('[');
    await win.locator('#briefing-doc[data-run="6"]').waitFor({ timeout: 10_000 });
    // 지난 브리핑을 보던 중에 새 브리핑(같은 날 저녁, 수동)이 생기면 그리로 옮기고 맨 위로. 새 브리핑의 대화는 비어 있다
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 200));
    const RUNS8 = { ...RUNS, runs: [...RUNS.runs, { id: 8, status: 'ready', trigger: 'manual', created_at: BRIEF8.created_at, items: 1, names: ['가상전자'] }] };
    await patch({ 'GET /api/briefings': { ...RUNS, job: { kind: 'brief', trigger: 'manual', phase: 'summarize', done: 0, total: 0, current: null, run_id: 8, started_at: '' } } });
    await win.locator('#brief-running[data-state="running"]').waitFor({ timeout: 35_000 });
    // 위 막대의 진행 표시: 전체 수를 모르는 요약은 움직이기만 하는 막대
    check('shell.running-status-has-bar', (await win.locator('#brief-running .pbar.ind[role="progressbar"]').count()) === 1);
    await patch({ 'GET /api/briefings': RUNS8 });
    await win.locator('#briefing-doc[data-run="8"]').waitFor({ timeout: 10_000 });
    await sleep(300);
    const after8 = await win.evaluate(() => ({ hash: location.hash, conv: document.querySelectorAll('#conv .q, #conv .a').length,
      top: document.querySelector('.main').scrollTop, title: document.querySelector('#brief-title').innerText.trim(), win: document.querySelector('#brief-window').innerText,
      nat: document.querySelector('[data-item="81"] .nat')?.textContent }));
    check('nav.new-briefing-takes-over', after8.hash === '#/briefing' && after8.conv === 0 && after8.top === 0 && after8.title === '12월 3일 목요일 18:02'
      && after8.win === '07:00 – 18:00' && after8.nat === '발표 · 가상전자', after8);
    await shot(win, 'app-briefing-new-same-day-1280-light');
    const rl8 = await rl();
    check('nav.same-day-grouped', JSON.stringify(rl8[0]) === JSON.stringify({ day: '12월 3일 목요일', rows: [['가상전자 18:02 · 항목 1', 'true'], ['가상전자·반도체 외 1 07:00 · 항목 3', null]] }), rl8[0]);
    await shot(win, 'app-briefing-history-same-day-1280-light');
    await patch({ 'GET /api/briefings': RUNS });
    await win.evaluate(() => { window.location.hash = '#/briefing/7'; });
    await win.locator('#briefing-doc[data-run="7"]').waitFor({ timeout: 10_000 });
    await win.evaluate(() => { window.location.hash = '#/briefing'; });
    await setSize(app, 900, 700);
    check('brief.900-no-overflow', (await overflow(win)).sw <= 900, await overflow(win));
    await shot(win, 'app-briefing-900-light');
    // 좁은 창: 사이드바가 접혀도 기록 단추 한 번으로 기록(그리고 상태 글)이 펼쳐진다. 고르면 닫힌다
    const narrow0 = { list: await win.locator('#runs').count(), btn: await win.locator('#side-runs').isVisible(), status: await win.innerText('#collect-status') };
    await win.click('#side-runs');
    await win.locator('#runs').waitFor({ timeout: 5000 });
    const drawer = await win.evaluate(() => ({ open: document.querySelector('.app').hasAttribute('data-drawer'), focus: document.activeElement?.closest('#runs') ? document.activeElement.getAttribute('data-run') : null,
      cur: document.querySelector('#runs a[aria-current]')?.getAttribute('data-run') ?? null,
      status: document.querySelector('#collect-status .txt')?.innerText.replace(/\n/g, ' / ') }));
    await shot(win, 'app-briefing-900-drawer-light');
    await win.click('#runs a[data-run="6"]');
    await win.locator('#briefing-doc[data-run="6"]').waitFor({ timeout: 10_000 });
    const closed = !(await win.evaluate(() => document.querySelector('.app').hasAttribute('data-drawer')));
    check('narrow.history-one-click', narrow0.list === 0 && narrow0.btn && drawer.open && drawer.focus != null && drawer.focus === drawer.cur && /읽기|마지막 읽기/.test(drawer.status || '') && closed
      && /읽기|마지막 읽기/.test(narrow0.status), { narrow0, drawer, closed });
    await win.locator('#side-status').click();
    check('narrow.status-dot-opens', await win.evaluate(() => document.querySelector('.app').hasAttribute('data-drawer')));
    await win.keyboard.press('Escape');
    check('narrow.esc-closes', !(await win.evaluate(() => document.querySelector('.app').hasAttribute('data-drawer'))) && (await win.evaluate(() => document.activeElement?.id)) === 'side-status');
    await win.evaluate(() => { window.location.hash = '#/briefing/7'; });
    await win.locator('#briefing-doc[data-run="7"]').waitFor({ timeout: 10_000 });
    await win.evaluate(() => { window.location.hash = '#/briefing'; });
    await setSize(app, 1280, 800);

    // 다시 켜도(새로고침) 앱 틀, 검토는 다시 안 뜬다
    await win.reload();
    await waitScreen(win, 'app:briefing', 30_000);
    await win.locator('#briefing-doc[data-run="7"]').waitFor({ timeout: 10_000 });
    check('restore.reload-returns-to-briefing', (await win.evaluate(() => localStorage.getItem('pfa.onboarding'))) === 'done' && (await win.locator('#ch-review').count()) === 0
      && (await win.locator('[data-item="72"] .fb button[aria-pressed="true"]').first().innerText()) === '무관');
    check('restore.rating-and-more-apart', JSON.stringify(await win.locator('[data-item="71"] .fb button[aria-pressed="true"]').allInnerTexts()) === JSON.stringify(['유용', '더 알려줘']),
      await win.locator('[data-item="71"] .fb button[aria-pressed="true"]').allInnerTexts());

    // ── 채널 화면: 구독 채널 전체를 표 하나로(체크 = 읽기) ──
    await win.locator('.nav a', { hasText: '채널' }).click();
    await waitScreen(win, 'app:channels');
    await win.locator('#ch-review tbody tr').first().waitFor();
    const zeroTitle = CHANNELS.find((c) => c.id === zeroRow.id).title;
    const zeroCb = win.getByRole('checkbox', { name: `${zeroTitle} 읽기` });
    const onRows = await win.evaluate(() => Array.from(document.querySelectorAll('#ch-review tbody tr')).map((tr) => tr.dataset.on === '1'));
    check('channels-view.one-table', onRows.length === CHANNELS.length && /142/.test(await win.innerText('#ch-review')) && !(await zeroCb.isChecked())
      && (await win.locator('#ch-save').count()) === 0 && await win.locator('#ch-measure').isVisible(), (await win.innerText('#ch-review .sumline')).replace(/\n/g, ' '));
    check('channels-view.reading-first', onRows.every((on, i) => i === 0 || onRows[i - 1] || !on), onRows);
    const head = await win.locator('#ch-review thead th').allInnerTexts();
    check('channels-view.columns', head.join('|') === '읽기|채널|7일 합계|최근 24시간|마지막 읽기', head);
    await shot(win, 'app-channels-1280-light');
    // 뺐던 0건 채널을 다시 넣는다: 위 막대에 바뀐 수 + 취소·저장
    await zeroCb.click();
    check('channels-view.diff-in-topbar', (await win.innerText('#ch-diff')) === '1곳 넣기' && await win.locator('#ch-cancel').isVisible() && await win.locator('#ch-save').isVisible());
    await patch({ 'GET /api/channels': CHANNELS.map((c) => ({ ...c, selected: pre.includes(c.title) })),
      // 읽은 채널은 저장된 글 수, 안 읽은 채널은 글 번호로 어림한 값(≈)
      'GET /api/channels/stats': { counting: false, done: 0, total: 0, stopped: null, rows: CHANNELS.map((c) => {
        const r = ROWS.find((x) => x.id === c.id);
        return r ? { id: c.id, total: r.total, per_day: r.per_day, last24h: r.last24h, source: 'store' } : { id: c.id, total: 63, per_day: 9, last24h: 12, source: 'estimate' };
      }) } });
    await win.click('#ch-save');
    await win.locator('#ch-save').waitFor({ state: 'detached', timeout: 10_000 });
    const back = (await calls()).filter((c) => c.key === 'POST /api/channels').pop();
    check('channels-view.re-include', back && back.body.ids.includes(zeroRow.id) && back.body.ids.length === picked, back && back.body);
    const unread = CHANNELS.find((c) => !pre.includes(c.title));
    await win.locator(`#ch-review tr[data-id="${unread.id}"] td:nth-child(3)`, { hasText: '≈63' }).waitFor({ timeout: 10_000 });
    check('channels-view.estimates', (await win.innerText(`#ch-review tr[data-id="${unread.id}"] td:nth-child(3)`)) === '≈63');
    await win.fill('#pick-tools input[type="search"]', '반도체');
    check('channels-view.search', (await win.locator('#ch-review tbody tr').count()) === 1);
    await win.fill('#pick-tools input[type="search"]', '');
    // 모두 끄면 저장할 수 없다 → 취소로 되돌린다
    while (await win.locator('#ch-review input.cb:checked').count()) await win.locator('#ch-review input.cb:checked').first().click();
    check('channels-view.cannot-save-zero', await win.isDisabled('#ch-save'));
    await shot(win, 'app-channels-edit-1280-light');
    await win.click('#ch-cancel');
    check('channels-view.cancel-restores', (await win.locator('#ch-review input.cb:checked').count()) === picked && (await win.locator('#ch-diff').count()) === 0);
    await setSize(app, 900, 700);
    check('channels-view.900-no-overflow', (await overflow(win)).sw <= 900, await overflow(win));
    await shot(win, 'app-channels-900-light');
    await setSize(app, 1280, 800);

    // ── 설정 ──
    await win.locator('.nav a', { hasText: '설정' }).click();
    await waitScreen(win, 'app:settings');
    await win.locator('#set-ai [data-provider]').first().waitFor();
    check('settings.telegram-account', /홍길동 · 로그인됨/.test(await win.innerText('#set-telegram')));
    await shot(win, 'app-settings-1280-light');
    await win.evaluate(() => { window.location.hash = '#/settings/brief'; });
    await win.locator('#brief-time').waitFor();
    check('settings.brief-time', (await win.innerText('#brief-time')) === '07:00' && (await win.locator('input[type="time"]').count()) === 0);
    const tbox = await win.locator('#brief-time').boundingBox();
    check('settings.brief-time-not-clipped', await win.locator('#brief-time').evaluate((el) => el.scrollWidth <= el.clientWidth) && tbox.width >= 60, tbox);
    await win.click('#brief-time');
    await win.locator('.tp-pop').waitFor();
    await shot(win, 'app-settings-time-1280-light');
    await win.locator('.tp-cell[data-h="6"]').click();
    await win.locator('.tp-cell[data-m="30"]').click();
    await sleep(400);
    check('settings.brief-time-picked', (await win.innerText('#brief-time')) === '06:30' && (await win.locator('.tp-pop').count()) === 0);
    const bt = (await calls()).filter((c) => c.key === 'POST /api/settings/briefing').pop();
    check('settings.brief-time-saved', bt && bt.body.time === '06:30', bt && bt.body);
    check('settings.brief-rows', (await win.locator('#set-brief .l b').allInnerTexts()).join() === '시각,항목 수,휴장일 건너뛰기,요약 담당,수집기', await win.locator('#set-brief .l b').allInnerTexts());
    await win.locator('#summarizer button[data-v="mcp"]:not([disabled])').click();
    await sleep(400);
    const sm = (await calls()).filter((c) => c.key === 'POST /api/settings/summarizer').pop();
    check('settings.summarizer-saved-quiet', sm && sm.body.value === 'mcp' && (await win.locator('#summarizer button[data-v="mcp"]').getAttribute('aria-checked')) === 'true'
      && !/저장 중|저장됨/.test(await win.innerText('#set-brief')), sm && sm.body);
    await patch({ 'GET /api/settings/summarizer': { value: 'mcp', options: ['app', 'mcp'] } }); // 가짜 코어도 저장된 값을 돌려준다(창이 앞에 올 때 다시 읽으므로)
    // 수집기 줄(요약 담당과 관계없이 있다): 등록 안 됨 → 등록됨 · 마지막 만듦 → 실패. 창이 앞에 올 때 다시 읽는다
    const collectorLine = () => win.locator('#collector-state').innerText();
    await win.waitForFunction(() => (document.querySelector('#collector-state')?.innerText ?? '').length > 0, null, { timeout: 10_000 });
    const crow = await win.evaluate(() => { const r = document.querySelector('#collector-state').closest('.srow'); return { label: r.querySelector('.l').innerText.trim(), cls: r.className, sib: r.previousElementSibling.querySelector('.seg') !== null }; });
    check('settings.collector-row-not-registered', crow.label === '수집기' && crow.cls === 'srow' && crow.sib && (await collectorLine()) === '등록 안 됨', { crow, line: await collectorLine() });
    const atNow = new Date().toISOString();
    const hm = new Date(Date.now() + 9 * 3600_000).toISOString().slice(11, 16);
    await sleep(3200);
    await patch({ 'GET /api/settings/collector': { registered: true, last: { at: atNow, result: 'made', run_id: 7 } } });
    await win.evaluate(() => window.dispatchEvent(new Event('focus')));
    await win.waitForFunction((t) => document.querySelector('#collector-state').innerText === t, `등록됨 · 마지막 ${hm} 만듦`, { timeout: 10_000 });
    check('settings.collector-row-made', (await collectorLine()) === `등록됨 · 마지막 ${hm} 만듦`, await collectorLine());
    await shot(win, 'app-settings-collector-made-1280-light');
    await sleep(3200);
    await patch({ 'GET /api/settings/collector': { registered: true, last: { at: atNow, result: 'failed', run_id: null } } });
    await win.evaluate(() => window.dispatchEvent(new Event('focus')));
    await win.waitForFunction((t) => document.querySelector('#collector-state').innerText === t, `등록됨 · 마지막 ${hm} 실패`, { timeout: 10_000 });
    check('settings.collector-row-failed', (await collectorLine()) === `등록됨 · 마지막 ${hm} 실패`, await collectorLine());
    await win.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await shot(win, 'app-settings-collector-failed-1280-dark');
    await win.evaluate(() => { delete document.documentElement.dataset.theme; });
    // 예약 작업 폴더·Claude 데스크톱 채팅 연결 두 줄: 안 함 · 폴더 없음(단추 꺼짐) → 설치 창 열기(가짜 응답) → 설치 창 띄움 · 시각(폴더는 그대로 없음) → 폴더 선택 → 경로 → 열기 → 열지 못함 상태
    await win.waitForFunction(() => (document.querySelector('#connect-state')?.innerText ?? '').length > 0, null, { timeout: 10_000 });
    const lbl = await win.locator('#set-brief .srow .l b').allInnerTexts();
    check('settings.connect-rows-under-collector', lbl.slice(-3).join() === '수집기,예약 작업 폴더,Claude 데스크톱 채팅 연결' && (await win.innerText('#connect-make')) === '설치 창 열기', lbl);
    check('settings.connect-initial-state', (await win.innerText('#connect-state')) === '안 함' && (await win.innerText('#connect-folder')) === '없음'
      && (await win.isDisabled('#connect-copy')) && (await win.isDisabled('#connect-open')) && !(await win.isDisabled('#connect-make')));
    await win.click('#connect-make');
    const hmC = new Date('2026-12-10T00:30:00+00:00').toLocaleString('sv', { timeZone: 'Asia/Seoul' }).slice(5, 16).replace('-', '/');
    await win.waitForFunction((t) => document.querySelector('#connect-state').innerText === t, `설치 창 띄움 · ${hmC}`, { timeout: 10_000 });
    check('settings.connect-made-shows-time-folder-still-none', (await win.innerText('#connect-state')) === `설치 창 띄움 · ${hmC}` && (await win.innerText('#connect-folder')) === '없음'
      && (await win.innerText('#connect-pick')) === '선택' && (await win.isDisabled('#connect-open')), await win.innerText('#connect-folder'));
    // 예약 작업 폴더는 사용자가 고른다: 선택 → (시험에서는 폴더 고르기 창 대신 정해 둔 경로) → 그 경로 · 변경
    await app.evaluate(({ ipcMain }) => { ipcMain.removeHandler('pfa:pick-folder'); ipcMain.handle('pfa:pick-folder', async () => 'D:/claude-tasks/pfa'); });
    await patch({ 'GET /api/connect': { mcpb: { made_at: '2026-12-10T00:30:00+00:00', opened: true }, folder: { path: 'D:/claude-tasks/pfa', made_at: '2026-12-10T00:30:00+00:00', state: 'ok' } } });
    await win.click('#connect-pick');
    await win.waitForFunction(() => document.querySelector('#connect-folder').innerText === 'D:/claude-tasks/pfa', null, { timeout: 10_000 });
    const pickCall = (await calls()).find((c) => c.key === 'POST /api/connect/folder');
    check('settings.connect-pick-sends-picked-path', !!pickCall && JSON.stringify(pickCall.body) === JSON.stringify({ path: 'D:/claude-tasks/pfa' })
      && (await win.innerText('#connect-pick')) === '변경' && !(await win.isDisabled('#connect-copy')) && !(await win.isDisabled('#connect-open')), pickCall);
    await shot(win, 'app-settings-connect-1280-light');
    await win.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await shot(win, 'app-settings-connect-1280-dark');
    await win.evaluate(() => { delete document.documentElement.dataset.theme; });
    await setSize(app, 640, 800);
    check('settings.connect-640-no-overflow', await win.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), await win.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]));
    await shot(win, 'app-settings-connect-640-light');
    await setSize(app, 1280, 800);
    await win.click('#connect-open'); // 가짜 코어: 탐색기를 열지 않는다
    await sleep(300);
    check('settings.connect-open-calls-api', (await calls()).some((c) => c.key === 'POST /api/connect/folder/open'));
    await patch({ 'GET /api/connect': { mcpb: { made_at: '2026-12-10T00:30:00+00:00', opened: false }, folder: { path: 'D:/claude-tasks/pfa', made_at: '2026-12-10T00:30:00+00:00', state: 'ok' } } });
    await sleep(3200);
    await win.evaluate(() => window.dispatchEvent(new Event('focus')));
    await win.waitForFunction((t) => document.querySelector('#connect-state').innerText === t, '열지 못함', { timeout: 10_000 });
    check('settings.connect-open-failed-status', true);
    check('settings.connect-folder-ok-has-no-state', (await win.locator('#connect-folder-state').count()) === 0);
    // 고른 폴더가 지워졌으면 그 줄에 상태값 '폴더 없음', 열기는 잠기고 변경으로 다시 고른다
    await patch({ 'GET /api/connect': { mcpb: { made_at: '2026-12-10T00:30:00+00:00', opened: true }, folder: { path: 'D:/claude-tasks/pfa', made_at: null, state: 'missing_folder' } } });
    await sleep(3200);
    await win.evaluate(() => window.dispatchEvent(new Event('focus')));
    await win.waitForFunction(() => document.querySelector('#connect-folder-state')?.innerText === '폴더 없음', null, { timeout: 10_000 });
    check('settings.connect-missing-folder-state', (await win.isDisabled('#connect-open')) && (await win.innerText('#connect-pick')) === '변경'
      && (await win.innerText('#connect-folder')) === 'D:/claude-tasks/pfa');
    await win.locator('#summarizer button[data-v="app"]').click();
    await sleep(500);
    check('settings.connect-rows-hidden-for-app', (await win.locator('#connect-state').count()) === 0 && (await win.locator('#connect-folder').count()) === 0);
    check('settings.collector-row-stays-for-app', (await win.locator('#collector-state').count()) === 1
      && (await win.locator('#set-brief .l b').allInnerTexts()).join() === '시각,항목 수,휴장일 건너뛰기,요약 담당,수집기', await win.locator('#set-brief .l b').allInnerTexts());
    await win.locator('#summarizer button[data-v="mcp"]:not([disabled])').click();
    await sleep(400);
    await win.locator('#set-brief [role="switch"]').click();
    await sleep(400);
    check('settings.quiet-save', !/저장 중|저장됨/.test(await win.innerText('#set-brief')) && (await win.locator('#set-brief [role="switch"]').getAttribute('aria-checked')) === 'false');
    const sk = (await calls()).filter((c) => c.key === 'POST /api/settings/briefing').pop();
    check('settings.skip-closed-saved', sk && sk.body.skip_closed === false && !('time' in sk.body), sk && sk.body);
    await win.fill('#briefing_items', '12');
    await win.locator('#briefing_items').press('Enter');
    await sleep(400);
    const it12 = (await calls()).filter((c) => c.key === 'POST /api/interests').pop();
    check('settings.items-in-brief-section', it12 && it12.body.briefing_items === 12, it12 && it12.body);
    await win.locator('.set-nav a', { hasText: '관심' }).click();
    await win.locator('#set-sectors button.opt').first().waitFor({ timeout: 10_000 });
    check('settings.interests-names', (await win.innerText('#h-interests')) === '관심'
      && (await win.locator('#set-interests .l b').allInnerTexts()).join() === '관심 종목,섹터,매크로',
      await win.locator('#set-interests .l b').allInnerTexts());
    await shot(win, 'app-settings-interests-1280-light');
    await win.locator('.set-nav a', { hasText: '진단' }).click();
    await win.locator('#diag-runs').waitFor({ timeout: 10_000 });
    check('diagnostics.store-and-llm', /2,140/.test(await win.innerText('#diag-store')) && /최근 24시간 1회/.test(await win.innerText('#diag-llm')), (await win.innerText('#diag-store')).replace(/\n/g, ' '));
    // 채널별 표는 채널 화면에만: 진단은 '채널 N곳 · 하루 N건' 한 줄
    const mRows = await win.locator('#m-rows').count();
    const mText = await win.innerText('#m-text');
    const warn = await win.locator('#diag-measure ~ .note-warn').allInnerTexts();
    check('diagnostics.measure-line', mRows === 0 && /^채널 \d+곳 · 하루 [\d,]+건$/.test(mText) && warn.some((w) => /건너뛰었습니다/.test(w)), { mRows, mText, warn });
    check('diagnostics.no-probe', (await win.locator('#diag-probe').count()) === 0);
    await shot(win, 'app-settings-diagnostics-1280-light');

    // ── 어둡게 ──
    await win.evaluate(() => { window.location.hash = '#/settings/display'; });
    await win.click('#theme [data-v="dark"]');
    check('settings.theme-segmented', (await win.locator('#theme [role="radio"]').allInnerTexts()).join() === '시스템,밝게,어둡게'
      && (await win.evaluate(() => document.documentElement.getAttribute('data-theme'))) === 'dark');
    await win.evaluate(() => { window.location.hash = '#/settings/telegram'; });
    await sleep(300);
    await shot(win, 'app-settings-1280-dark');
    await win.evaluate(() => { window.location.hash = '#/settings/interests'; });
    await win.locator('#set-sectors button.opt').first().waitFor({ timeout: 10_000 });
    await shot(win, 'app-settings-interests-1280-dark');
    await win.evaluate(() => { window.location.hash = '#/settings/brief'; });
    await win.click('#brief-time');
    await win.locator('.tp-pop').waitFor();
    await shot(win, 'app-settings-time-1280-dark');
    await win.keyboard.press('Escape');
    await win.locator('.nav a', { hasText: '채널' }).click();
    await win.locator('.tbl tbody tr').first().waitFor();
    await shot(win, 'app-channels-1280-dark');
    await win.locator('.nav a', { hasText: '브리핑' }).click();
    await waitScreen(win, 'app:briefing');
    await win.locator('#briefing-doc').waitFor();
    await shot(win, 'app-briefing-1280-dark');
    await win.locator('#conv').scrollIntoViewIfNeeded();
    await shot(win, 'app-chat-1280-dark');
    // 로그인이 풀린 경우: 앱 틀은 그대로(지난 브리핑도), 본문 위 띠의 QR 로그인 → 창 안 대화 상자. 로그인되면 띠가 사라진다
    state.logged_in = false; state.me = null; state.telegram = 'logged_out'; state.onboarded = true;
    await patch({ 'GET /api/state': state, 'GET /api/briefings': { ...RUNS, telegram: 'logged_out' }, 'GET /api/login/qr/status': { status: 'waiting', qr_png: QR, me: null } });
    await win.reload();
    await waitScreen(win, 'app', 30_000);
    await win.locator('#tg-band[data-tg="logged_out"]').waitFor({ timeout: 15_000 });
    await win.locator('#briefing-doc').waitFor({ timeout: 10_000 });
    check('relogin.app-stays-with-band', /텔레그램 로그인 필요/.test(await win.innerText('#collect-status')) && (await win.locator('.ob').count()) === 0
      && (await win.locator('#briefing-doc').count()) === 1, (await win.innerText('#tg-band')).replace(/\n/g, ' / '));
    await shot(win, 'app-relogin-band-1280-dark');
    await win.click('#tg-login');
    await win.locator('#tg-qr #qr-box img').waitFor({ timeout: 15_000 });
    await shot(win, 'app-relogin-qr-1280-dark');
    state.logged_in = true; state.me = { name: '홍길동', username: 'hong' }; state.telegram = 'ok';
    await patch({ 'GET /api/state': state, 'GET /api/briefings': RUNS, 'GET /api/login/qr/status': { status: 'done', qr_png: null, me: state.me } });
    await win.locator('#tg-band').waitFor({ state: 'detached', timeout: 15_000 });
    check('relogin.band-clears', (await calls()).some((c) => c.key === 'POST /api/telegram/reconnect') && (await win.locator('#tg-qr').count()) === 0 && (await win.locator('dialog[open]').count()) === 0);
    await win.evaluate(() => { window.location.hash = '#/settings/display'; });
    await waitScreen(win, 'app:settings');
    await win.click('#theme [data-v="system"]');

    // AI 설치(가짜): 창을 따로 띄우지 않고 그 줄에서 돈다. 진행 막대 + 설치 출력의 마지막 줄 + 걸린 시간 + 취소
    const missing = PROVIDERS.map((p) => (p.id === 'codex' ? { ...p, installed: false, version: null, logged_in: false } : p));
    const installing = job({ kind: 'install', url: null, seconds: 42, line: 'Downloading codex 0.144.3' });
    await patch({ 'GET /api/llm/providers': missing, 'GET /api/llm/providers?refresh=1': missing, 'GET /api/llm/jobs': { codex: { login: null, install: installing } },
      'DELETE /api/llm/codex/install': { ok: true } });
    await win.reload();
    await win.evaluate(() => { window.location.hash = '#/settings/ai'; });
    await win.locator('[data-provider="codex"] [data-install="running"]').waitFor({ timeout: 15_000 });
    const instRow = (await win.innerText('[data-provider="codex"]')).replace(/\n/g, ' / ');
    check('ai.install-runs-in-app', /설치 중/.test(instRow) && instRow.includes('Downloading codex 0.144.3') && instRow.includes('0:42') && /취소/.test(instRow)
      && (await win.locator('[data-provider="codex"] [data-install="running"] [role="progressbar"]').count()) === 1
      && (await win.locator('[data-provider="codex"] [data-act="install"]').count()) === 0, instRow);
    await win.locator('[data-provider="codex"]').scrollIntoViewIfNeeded();
    await shot(win, 'app-settings-ai-installing-1280-light');
    await patch({ 'GET /api/llm/jobs': { codex: { login: null, install: { ...installing, state: 'cancelled', line: null } } } });
    await win.locator('[data-provider="codex"] [data-act="cancel-install"]').click();
    await win.locator('[data-provider="codex"] [data-act="install"]').waitFor({ timeout: 10_000 });
    check('ai.install-cancel', (await calls()).some((c) => c.key === 'DELETE /api/llm/codex/install') && /설치 안 됨/.test(await win.innerText('[data-provider="codex"]'))
      && (await win.locator('[data-provider="codex"] [role="alert"]').count()) === 0);

    const unknown = (await calls()).filter((c) => !(c.key in fake) && c.key !== 'POST /api/login/password');
    check('fake.no-unexpected-requests', unknown.length === 0, unknown.map((c) => c.key));
    const hits = BANNED.filter((b) => seenText.some((t) => t.includes(b)));
    check('copy.banned-sentences-absent', hits.length === 0 && seenText.length > 10, { screens: seenText.length, hits });
    check('console.errors-zero', consoleErrors.length === 0, consoleErrors);
  } finally {
    const tree = L.processTree(mainPid);
    await app.close().catch(() => {});
    await sleep(1500);
    if (!closed) L.killTree(mainPid);
    await sleep(500);
    const left = L.alivePids(tree.map((p) => p.pid));
    check('quit.no-leftover-processes', left.length === 0, left);
    fs.rmSync(DATA, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
    check('cleanup.temp-data-removed', !fs.existsSync(DATA), DATA);
  }
}

main().catch((e) => { check('run', false, e.stack || String(e)); }).finally(() => {
  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(results, null, 2));
  const n = (s) => results.filter((r) => r.status === s).length;
  console.log(`\n요약(가짜 코어): PASS ${n('PASS')}  FAIL ${n('FAIL')}\n증거: ${OUT}`);
  process.exit(n('FAIL') ? 1 : 0);
});
