// app.e2e.js 3부: AI 로그인 없이 요약 담당 'Claude 예약 작업'으로 첫 설정을 끝까지(진짜 Python 코어 + 가짜 텔레그램 + 가짜 디스코드, 가짜 AI 는 쓰지 않는다:
// 격리된 전용 계정 폴더라 AI 는 로그인돼 있지 않다).
//   키 → 채널(밖에서 바뀐 선택이 창이 앞에 올 때 보임) → AI 연결(요약 담당 고르기, 계속) → 관심(밖에서 바뀐 값이 보임) → 앱 틀
//   → 첫 수집 → 채널 확인 → 첫 브리핑 = 요약 대기(AI 를 부르지 않음, 디스코드로 보내지 않음) → 설정 > 브리핑의 수집기 줄
// 첫 설정 도중 두 번째 실행의 --open=<대상> 은 마법사의 지금 단계를 그대로 보인다.
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { spawn } = require('node:child_process');
const { _electron: electron } = require('playwright');
const L = require('./lib');

const HOOK = 'https://discord.com/api/webhooks/1000000000000001/FAKE_webhook_token_for_e2e_only_0123456789';

async function run({ check, shot, sleep, setSize, waitScreen, BANNED }) {
  const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'pfa-e2e-mcpfirst-'));
  const env = { ...L.isolatedEnv(DATA), PFA_FAKE_TG: '1', PFA_FAKE_DISCORD: '1', PFA_COLLECT_GAP: '0.2', PFA_TICK_SECONDS: '2' };
  delete env.PFA_FAKE_LLM;
  const TASKS = path.join(DATA, 'fake-taskjob.json');
  const tasks = () => (fs.existsSync(TASKS) ? JSON.parse(fs.readFileSync(TASKS, 'utf8')) : {});
  const HOOK_FILE = path.join(DATA, 'fake-discord.jsonl');
  const hookSent = () => (fs.existsSync(HOOK_FILE) ? fs.readFileSync(HOOK_FILE, 'utf8').split('\n').filter(Boolean).length : 0);
  const api = (win, method, p, body) => win.evaluate(([m, q, b]) => window.pfa.api(m, q, b), [method, p, body ?? null]);
  const seen = [];
  const snap = async (win, name) => { seen.push(await win.evaluate(() => document.body.innerText).catch(() => '')); return shot(win, name); };
  const focus = (win) => win.evaluate(() => window.dispatchEvent(new Event('focus')));
  const REAL_FOLDER = path.join(process.env.LOCALAPPDATA || '', 'PFA-claude'); // 예전 기본 자리: 이제 앱이 만들지 않는다
  const PICK = env.PFA_E2E_PICK_FOLDER;
  fs.mkdirSync(PICK, { recursive: true });
  fs.writeFileSync(path.join(PICK, 'keep.txt'), 'x');
  const realBefore = L.fileFingerprint(REAL_FOLDER);
  const FOPEN = path.join(DATA, 'fake-open.jsonl');
  const fakeOpened = () => (fs.existsSync(FOPEN) ? fs.readFileSync(FOPEN, 'utf8').split(/\r?\n/).filter(Boolean).map((l) => JSON.parse(l).path) : []);
  L.keyringTest('delete');
  let a = null;
  try {
    const app = await electron.launch({ executablePath: L.ELECTRON_EXE, args: L.APP_ARGS, cwd: L.APP_CWD, env: L.assertFakeTaskjob(env), timeout: 60_000 });
    a = { app, pid: app.process().pid };
    await app.evaluate(({ shell }) => { shell.openExternal = async () => {}; });
    const win = await app.firstWindow();
    const errors = [];
    win.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    win.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
    await win.waitForURL((u) => u.toString().startsWith('pfa://app/'), { timeout: 60_000 });
    await setSize(app, 1280, 800);

    await waitScreen(win, 'key', 60_000);
    await win.fill('#api_id', '12345678');
    await win.fill('#api_hash', '0123456789abcdef0123456789abcdef');
    await win.click('#keys-submit');
    await waitScreen(win, 'channels', 60_000);
    await win.locator('.ob-list tbody tr').first().waitFor({ timeout: 30_000 });

    // ── 밖에서 바뀐 채널 선택: 같은 데이터 폴더의 다른 요청(MCP 서버가 하는 것과 같은 저장)으로 바꾸고, 창이 앞에 오면 화면이 따라간다 ──
    const list = (await api(win, 'GET', '/api/channels')).data;
    const names = list.filter((c) => !['수급 체크', '코인 새벽반'].includes(c.title)).slice(0, 2).map((c) => c.title);
    const idsOf = (ts) => list.filter((c) => ts.includes(c.title)).map((c) => c.id);
    const checked = () => win.evaluate(() => Array.from(document.querySelectorAll('.ob-list input.cb')).filter((c) => c.checked).map((c) => c.getAttribute('aria-label')).sort());
    await api(win, 'POST', '/api/channels', { ids: idsOf(names) });
    await focus(win);
    await win.waitForFunction((want) => JSON.stringify(Array.from(document.querySelectorAll('.ob-list input.cb')).filter((c) => c.checked).map((c) => c.getAttribute('aria-label')).sort()) === JSON.stringify(want),
      [...names].sort(), { timeout: 10_000 });
    check('mcpfirst.channels-outside-change-shown-on-focus', JSON.stringify(await checked()) === JSON.stringify([...names].sort()), { names, checked: await checked() });
    // 밖의 변경으로 단계가 저절로 넘어가지 않는다(계속은 사용자가 누른다)
    check('mcpfirst.channels-no-auto-advance', (await win.locator('.ob[data-screen="channels"]').count()) === 1);
    // 고치던 선택은 밖의 값이 덮지 않는다
    const coin = win.getByRole('checkbox', { name: '코인 새벽반' });
    await coin.click();
    await sleep(3200); // 창이 앞에 오는 다시 읽기는 3초에 한 번
    await api(win, 'POST', '/api/channels', { ids: idsOf([names[0]]) });
    await focus(win);
    await sleep(1500);
    check('mcpfirst.channels-user-edit-not-overwritten', (await coin.isChecked()) && JSON.stringify(await checked()) === JSON.stringify([...names, '코인 새벽반'].sort()), await checked());
    await win.getByRole('button', { name: '계속' }).click();

    // ── AI 연결: 로그인이 없으면 앱일 때 계속이 막히고, Claude 예약 작업을 고르면 열린다 ──
    await waitScreen(win, 'ai', 30_000);
    await win.locator('#llm-rows [data-provider]').first().waitFor({ timeout: 30_000 });
    await win.locator('#summarizer button[data-v="mcp"]:not([disabled])').waitFor({ timeout: 15_000 });
    const row = await win.evaluate(() => {
      const g = document.querySelector('#summarizer');
      return { label: g.closest('.srow').querySelector('.l').innerText.trim(), radios: Array.from(g.querySelectorAll('[role="radio"]')).map((b) => `${b.textContent}:${b.getAttribute('aria-checked')}`),
        sameShape: g.closest('.srow').className === 'srow', before: document.querySelector('#llm-rows').compareDocumentPosition(g) & Node.DOCUMENT_POSITION_PRECEDING };
    });
    check('mcpfirst.ai-step-row-two-values', row.label === '요약 담당' && row.radios.join('|') === '앱:true|Claude 예약 작업:false' && row.sameShape && !!row.before, row);
    const loggedIn = await win.locator('#llm-rows [data-phase="ready"], #llm-rows [data-phase="untested"]').count();
    check('mcpfirst.ai-step-no-login-next-disabled', loggedIn === 0 && (await win.isDisabled('#ai-next')), { loggedIn });
    await snap(win, 'mcpfirst-ai-app-1280-light');
    // 첫 설정 도중 두 번째 실행의 --open: 설정 화면이 아니라 마법사의 지금 단계가 그대로 보인다
    const p = spawn(L.ELECTRON_EXE, [...L.APP_ARGS, '--open=interests'], { cwd: L.APP_CWD, env, windowsHide: true, stdio: 'ignore' });
    const code = await Promise.race([new Promise((r) => p.once('exit', (c) => r(c))), sleep(20_000).then(() => 'timeout')]);
    if (code === 'timeout') L.killTree(p.pid);
    await sleep(800);
    const afterOpen = await win.evaluate(() => ({ hash: window.location.hash, screen: document.querySelector('.ob')?.dataset.screen ?? null, app: !!document.querySelector('.app') }));
    check('mcpfirst.open-arg-during-onboarding-shows-wizard-step', code === 0 && afterOpen.screen === 'ai' && !afterOpen.app, { code, ...afterOpen });
    await win.click('#summarizer button[data-v="mcp"]');
    await win.waitForFunction(() => !document.querySelector('#ai-next').disabled, null, { timeout: 15_000 });
    check('mcpfirst.ai-step-mcp-enables-next', (await win.innerText('.ob-foot')).trim() === '계속' && !(await win.isDisabled('#ai-next')));
    await sleep(600);
    check('mcpfirst.ai-step-task-registered-same-save', (await api(win, 'GET', '/api/settings/summarizer')).data.value === 'mcp' && !!tasks()['PFA-collector'], tasks());
    // ── 요약 담당 줄 아래 두 줄(예약 작업 폴더·Claude 데스크톱 채팅 연결). 설치 창 열기 → .mcpb 만 만들어 연다(시험에서는 가짜 열기). 예약 작업 폴더는 고른 뒤에만 생긴다 ──
    await win.waitForFunction(() => document.querySelector('#connect-state')?.innerText === '안 함', null, { timeout: 15_000 });
    const crow = await win.evaluate(() => Array.from(document.querySelectorAll('.ob-main .srow .l b')).map((b) => b.textContent).slice(0, 3));
    check('mcpfirst.connect-rows-under-summarizer-in-ai-step', crow.join() === '요약 담당,예약 작업 폴더,Claude 데스크톱 채팅 연결'
      && (await win.innerText('#connect-folder')) === '없음' && (await win.isDisabled('#connect-copy')) && (await win.isDisabled('#connect-open')), crow);
    await snap(win, 'mcpfirst-ai-mcp-1280-light');
    await win.click('#connect-make');
    await win.waitForFunction(() => /^설치 창 띄움 · \d\d\/\d\d \d\d:\d\d$/.test(document.querySelector('#connect-state').innerText), null, { timeout: 20_000 });
    const mcpbFile = path.join(DATA, 'connect', 'pfa.mcpb');
    check('mcpfirst.connect-makes-bundle-only-fake-open', fs.existsSync(mcpbFile) && !fs.existsSync(path.join(PICK, '.mcp.json'))
      && JSON.stringify(fakeOpened()) === JSON.stringify([mcpbFile]), { opened: fakeOpened() });
    check('mcpfirst.connect-folder-still-none-until-picked', (await win.innerText('#connect-folder')) === '없음' && (await win.innerText('#connect-pick')) === '선택'
      && (await win.isDisabled('#connect-open')), await win.innerText('#connect-folder'));
    await win.click('#connect-pick'); // 시험: 폴더 고르기 창 대신 PFA_E2E_PICK_FOLDER 를 고른 것으로
    await win.waitForFunction((t) => document.querySelector('#connect-folder').innerText === t, PICK, { timeout: 20_000 });
    check('mcpfirst.picked-folder-gets-two-files-only', fs.existsSync(path.join(PICK, '.mcp.json')) && fs.existsSync(path.join(PICK, '.claude', 'settings.json'))
      && fs.readFileSync(path.join(PICK, 'keep.txt'), 'utf8') === 'x' && (await win.innerText('#connect-pick')) === '변경', fs.readdirSync(PICK));
    check('mcpfirst.connect-folder-row-shows-path', (await win.innerText('#connect-folder')) === PICK && !(await win.isDisabled('#connect-open')) && !(await win.isDisabled('#connect-copy')), await win.innerText('#connect-folder'));
    await win.click('#connect-open');
    await sleep(600);
    check('mcpfirst.connect-folder-open-is-fake', fakeOpened().at(-1) === PICK, fakeOpened());
    await snap(win, 'mcpfirst-ai-connected-1280-light');
    await win.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await snap(win, 'mcpfirst-ai-connected-1280-dark');
    await win.evaluate(() => { delete document.documentElement.dataset.theme; });
    await win.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await snap(win, 'mcpfirst-ai-mcp-1280-dark');
    await win.evaluate(() => { delete document.documentElement.dataset.theme; });
    await setSize(app, 640, 800);
    const ov = await win.evaluate(() => ({ w: window.innerWidth, sw: document.documentElement.scrollWidth }));
    check('mcpfirst.ai-step-640-no-overflow', ov.sw <= ov.w, ov);
    await snap(win, 'mcpfirst-ai-mcp-640-light');
    await setSize(app, 1280, 800);
    await win.click('#ai-next');

    // ── 관심: 밖에서 바뀐 종목이 창이 앞에 올 때 보인다 ──
    await waitScreen(win, 'interests', 30_000);
    await win.locator('#int-sectors button.opt').first().waitFor({ timeout: 10_000 });
    await win.fill('#int-stocks', '한빛전자');
    await win.locator('#int-stocks').press('Enter');
    await sleep(3200);
    const cur = (await api(win, 'GET', '/api/interests')).data;
    const macroOpt = await win.locator('#int-macro button.opt').first().getAttribute('data-opt');
    await api(win, 'POST', '/api/interests', { ...cur, macro: [macroOpt] });
    await focus(win);
    await win.locator(`#int-macro button.opt[data-opt="${macroOpt}"][aria-pressed="true"]`).waitFor({ timeout: 10_000 });
    check('mcpfirst.interests-outside-change-shown-on-focus', (await win.locator('.ob[data-screen="interests"]').count()) === 1, macroOpt);
    check('mcpfirst.interests-typed-stock-kept', (await win.locator('#interests-form').innerText()).includes('한빛전자') && (await win.locator('.ob[data-screen="interests"]').count()) === 1);
    await win.locator('#int-sectors button.opt[data-opt="반도체"]').click();
    await win.fill('#int-stocks', '누리배터리');
    await win.locator('#int-stocks').press('Enter');
    // 가짜 디스코드를 미리 연결해 두고(주소는 시험 키링에만), 첫 브리핑이 보내지지 않는지 본다
    await api(win, 'POST', '/api/notify/connect', { url: HOOK });
    const nstate = (await api(win, 'GET', '/api/notify')).data;
    check('mcpfirst.notify-connected-before-first-brief', nstate.enabled === true && hookSent() === 0, nstate);
    await win.click('#int-save');

    // ── 첫 수집 → 채널 확인 → 첫 브리핑(요약 대기) ──
    await waitScreen(win, 'app:briefing', 30_000);
    await win.locator('#ch-review tbody tr').first().waitFor({ timeout: 90_000 });
    await win.click('#rv-save');
    await win.locator('#briefing-doc').waitFor({ timeout: 90_000 });
    await win.evaluate(() => document.fonts.ready);
    const doc = await win.evaluate(() => ({
      status: document.querySelector('#briefing-doc').dataset.status,
      meta: document.querySelector('#brief-meta').innerText.replace(/\n/g, ' · '),
      degraded: document.querySelector('#brief-degraded')?.innerText ?? null,
      btn: !!document.querySelector('#brief-resummarize'), err: !!document.querySelector('#brief-error'),
      items: document.querySelectorAll('[data-item]').length,
    }));
    check('mcpfirst.first-brief-awaiting-summary', doc.status === 'ready_degraded' && doc.degraded === '요약 대기' && doc.items > 0 && !/요약 없음/.test(doc.meta), doc);
    check('mcpfirst.first-brief-no-resummarize-without-ai', !doc.btn && !doc.err, doc);
    const d = (await api(win, 'GET', '/api/diagnostics')).data;
    const bs = (await api(win, 'GET', '/api/briefings')).data;
    check('mcpfirst.first-brief-no-ai-call', d.llm_24h.calls === 0 && bs.runs.length === 1 && bs.runs[0].status === 'ready_degraded', { calls: d.llm_24h, runs: bs.runs });
    await sleep(1500);
    check('mcpfirst.first-brief-not-sent-to-discord', hookSent() === 0, hookSent());
    await snap(win, 'mcpfirst-first-brief-1280-light');
    await win.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await snap(win, 'mcpfirst-first-brief-1280-dark');
    await win.evaluate(() => { delete document.documentElement.dataset.theme; });

    // ── 설정 > 브리핑: 수집기 줄 ──
    await win.evaluate(() => { window.location.hash = '#/settings/brief'; });
    await win.locator('#collector-state').waitFor({ timeout: 15_000 });
    await win.waitForFunction(() => document.querySelector('#collector-state').innerText.length > 0, null, { timeout: 15_000 });
    const rowText = await win.evaluate(() => { const s = document.querySelector('#collector-state'); const r = s.closest('.srow'); return { label: r.querySelector('.l').innerText.trim(), value: s.innerText, cls: r.className }; });
    const sl = await win.locator('#set-brief .srow .l b').allInnerTexts();
    check('mcpfirst.settings-connect-rows-under-collector', sl.slice(-3).join() === '수집기,예약 작업 폴더,Claude 데스크톱 채팅 연결' && /^설치 창 띄움 · /.test(await win.innerText('#connect-state')) && (await win.innerText('#connect-folder')) === PICK, sl);
    // 실제 코어: 고른 폴더를 밖에서 옮기면(지운 것과 같다) 그 줄에 '폴더 없음'. 되돌리면 다시 상태값이 없어진다
    fs.renameSync(PICK, PICK + '-moved');
    await sleep(3200);
    await win.evaluate(() => window.dispatchEvent(new Event('focus')));
    await win.waitForFunction(() => document.querySelector('#connect-folder-state')?.innerText === '폴더 없음', null, { timeout: 15_000 }).catch(() => {});
    check('mcpfirst.settings-folder-gone-shows-state', (await win.locator('#connect-folder-state').innerText().catch(() => '')) === '폴더 없음' && (await win.isDisabled('#connect-open')));
    fs.renameSync(PICK + '-moved', PICK);
    await sleep(3200);
    await win.evaluate(() => window.dispatchEvent(new Event('focus')));
    await win.waitForFunction(() => !document.querySelector('#connect-folder-state'), null, { timeout: 15_000 }).catch(() => {});
    check('mcpfirst.settings-folder-back-clears-state', (await win.locator('#connect-folder-state').count()) === 0 && !(await win.isDisabled('#connect-open')));
    check('mcpfirst.settings-collector-row-registered-not-run', rowText.label === '수집기' && rowText.value === '등록됨 · 아직 안 돎' && rowText.cls === 'srow', rowText);
    await snap(win, 'mcpfirst-settings-collector-1280-light');
    await win.locator('#summarizer button[data-v="app"]').click();
    await win.waitForFunction(() => document.querySelector('#summarizer button[data-v="app"]').getAttribute('aria-checked') === 'true');
    await sleep(600);
    // 앱으로 돌려도 수집기 줄과 작업은 남는다(앱이 꺼져 있을 때 수집기가 요약까지 한다)
    check('mcpfirst.settings-collector-row-stays-for-app', (await win.innerText('#collector-state').catch(() => '')) === '등록됨 · 아직 안 돎' && 'PFA-collector' in tasks(), tasks());
    check('mcpfirst.settings-connect-rows-hidden-for-app', (await win.locator('#connect-state').count()) === 0 && (await win.locator('#connect-folder').count()) === 0);
    check('mcpfirst.console-errors-zero', errors.length === 0, errors);
    const tree = L.processTree(a.pid);
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close()).catch(() => {});
    await sleep(2500);
    L.killTree(a.pid);
    await sleep(500);
    const left = L.alivePids(tree.map((x) => x.pid));
    a = null;
    check('mcpfirst.quit-no-leftover', left.length === 0, left);
    const hits = BANNED.filter((b) => seen.some((t) => t.includes(b)));
    check('mcpfirst.copy.banned-sentences-absent', hits.length === 0 && seen.length >= 5, { screens: seen.length, hits });
  } finally {
    if (a) { await a.app.close().catch(() => {}); L.killTree(a.pid); }
    L.keyringTest('delete');
    await sleep(500);
    fs.rmSync(DATA, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
    check('mcpfirst.real-task-folder-untouched', L.fileFingerprint(REAL_FOLDER) === realBefore, { before: realBefore, after: L.fileFingerprint(REAL_FOLDER) });
    fs.rmSync(PICK, { recursive: true, force: true });
    check('mcpfirst.cleanup.temp-data-removed', !fs.existsSync(DATA), DATA);
  }
}

module.exports = { run };
