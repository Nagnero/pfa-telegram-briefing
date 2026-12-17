// app.e2e.js 2부: 진짜 Python 코어를 가짜 텔레그램(PFA_FAKE_TG, core/pfa/corpus.py 의 가상 채널 12곳·글 200여 건)과
// 가짜 AI(PFA_FAKE_LLM)로 띄워, 사용자가 처음 켠 것처럼 끝까지 클릭한다.
//   키 저장 → (가짜라 로그인됨) 채널 고르기 → AI 연결(가짜 Claude 연결 시험) → 관심 종목 → 앱 틀
//   → 첫 수집(채널별 7일, 진행 표시) → 채널 확인 한 번(위 막대 단추 'N곳 빼고 첫 브리핑 만들기') → 첫 브리핑 → 근거 원문 → 피드백
//   → 더 알려줘 / 질문 → 시세 질문 거절 → 웹 검색 질문(가짜 AI, https 출처만) → 새 글 읽고 만들기(새 글 0건이면 만들지 않음)
//   → 새 글 넣기(PFA_FAKE_TG_FEED) → 새 글 읽고 만들기(새 브리핑으로 옮김·맨 위·빈 대화, 규칙이 정한 성격 표시) → 첫 브리핑 고르기(대화 그대로)
//   → 그 자리에서 또 만들기(최신으로 옮김)
//   → 알림(가짜 디스코드 PFA_FAKE_DISCORD): 다른 주소·없는 웹훅(404) 거절 → 요청 제한(429) 웹훅 → 끊기 → 정상 웹훅 연결·시험 보내기 → 새 글 없음은 안 보냄
//     → 새 브리핑마다 한 번(제목만, 공시·미확인 표시, 받는 사람 = 로그인한 계정) → 다시 켜도 또 보내지 않음
//   → 채널: 표 하나의 숫자(읽은 채널은 저장된 글, 안 읽은 채널은 글 번호 어림) → 채널 넣기 → 그 채널만 읽기(넣은 채널 읽는 중)
//   → 창 닫기 → 같은 데이터로 다시 켜기 → 첫 실행 없이 브리핑·피드백·대화 복원.
// 실제 텔레그램·AI 계정은 쓰지 않는다. 데이터는 임시 폴더, 키링은 시험용 서비스.
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const { _electron: electron } = require('playwright');
const L = require('./lib');

const INTERESTS = { stocks: ['한빛전자', '누리배터리', '세종바이오', '가람조선'], sectors: ['반도체', '2차전지'] };

async function launch(env) {
  const app = await electron.launch({ executablePath: L.ELECTRON_EXE, args: L.APP_ARGS, cwd: L.APP_CWD, env: L.assertFakeTaskjob(env), timeout: 60_000 });
  await app.evaluate(({ shell }) => { globalThis.__opened = []; shell.openExternal = async (url) => { globalThis.__opened.push(url); }; });
  const win = await app.firstWindow();
  const errors = [];
  win.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  win.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  await win.waitForURL((u) => u.toString().startsWith('pfa://app/'), { timeout: 60_000 });
  return { app, win, errors, pid: app.process().pid };
}

async function close(app, pid, sleep) {
  const tree = L.processTree(pid);
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close()).catch(() => {});
  await sleep(2500);
  L.killTree(pid);
  await sleep(500);
  return L.alivePids(tree.map((p) => p.pid));
}

async function run({ check, shot, sleep, setSize, waitScreen, BANNED }) {
  const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'pfa-e2e-core-'));
  const env = { ...L.isolatedEnv(DATA), PFA_FAKE_TG: '1', PFA_FAKE_LLM: '1', PFA_FAKE_DISCORD: '1', PFA_COLLECT_GAP: '0.4', PFA_FAKE_TG_DELAY: '0.6', PFA_TICK_SECONDS: '2', PFA_FAKE_TG_FEED: path.join(DATA, 'feed.jsonl') };
  const FEED = env.PFA_FAKE_TG_FEED;
  const HOOK_FILE = path.join(DATA, 'fake-discord.jsonl'); // 가짜 디스코드가 '보낸' 글(주소·토큰 없음)
  const hookSent = () => (fs.existsSync(HOOK_FILE) ? fs.readFileSync(HOOK_FILE, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)) : []);
  const HOOK = (n, base = 'https://discord.com') => `${base}/api/webhooks/100000000000000${n}/FAKE_webhook_token_for_e2e_only_0123456789`; // 웹훅 id 끝 세 자리로 가짜 디스코드의 동작을 고른다(404·429·그 밖 정상)
  L.keyringTest('delete');
  const seen = [];
  const snap = async (win, name) => { seen.push(await win.evaluate(() => document.body.innerText).catch(() => '')); return shot(win, name); };
  const api = (win, method, p, body) => win.evaluate(([m, q, b]) => window.pfa.api(m, q, b), [method, p, body ?? null]);
  let a = null;
  try {
    a = await launch(env);
    const { app, win } = a;
    await setSize(app, 1280, 800);
    // ── 첫 실행 ──
    await waitScreen(win, 'key', 60_000);
    await win.fill('#api_id', '12345678');
    await win.fill('#api_hash', '0123456789abcdef0123456789abcdef');
    await win.click('#keys-submit');
    await waitScreen(win, 'channels', 60_000);
    await win.locator('.ob-list tbody tr').first().waitFor({ timeout: 30_000 });
    const picked = await win.evaluate(() => Array.from(document.querySelectorAll('.ob-list input.cb')).filter((c) => c.checked).map((c) => c.getAttribute('aria-label')));
    // 경제 채널은 미리 골라져 있다. 코인 채널도 하나 넣어 두고 검토에서 뺀다
    const coin = win.getByRole('checkbox', { name: '코인 새벽반' });
    if (!(await coin.isChecked())) await coin.click();
    // 한 곳(수급 체크)은 읽지 않는 채널로 남긴다: 채널 화면의 어림값(≈)과 새 채널 넣기 시험에 쓴다
    const flowBox = win.getByRole('checkbox', { name: '수급 체크' });
    if (await flowBox.isChecked()) await flowBox.click();
    check('core.onboarding.channels-preselected', picked.length >= 1, picked);
    await win.getByRole('button', { name: '계속' }).click();
    await waitScreen(win, 'ai', 30_000);
    await win.locator('[data-provider="claude"] [data-act="test"]').click();
    await win.locator('[data-provider="claude"][data-phase="ready"]').waitFor({ timeout: 30_000 });
    check('core.onboarding.no-first-badge', !/먼저 씀|먼저 쓰기/.test(await win.innerText('.ob-main')));
    await snap(win, 'core-ai-1280-light');
    await win.click('#ai-next');
    await waitScreen(win, 'interests', 30_000);
    for (const v of INTERESTS.stocks) { await win.fill('#int-stocks', v); await win.locator('#int-stocks').press('Enter'); }
    for (const v of INTERESTS.sectors) await win.locator(`#int-sectors button.opt[data-opt="${v}"]`).click(); // 섹터는 선택지에서
    await win.click('#int-save');
    // ── 앱 틀: 첫 수집이 저절로 시작된다(진행 표시) ──
    await waitScreen(win, 'app:briefing', 30_000);
    let progressSeen = '';
    const t0 = Date.now();
    while (Date.now() - t0 < 60_000) {
      const t = await win.innerText('#briefing-empty, #briefing-review').catch(() => '');
      if (/채널 글 읽기\s*\d+ \/ \d+곳/.test(t) && !progressSeen) { progressSeen = t; await snap(win, 'core-collecting-1280-light'); }
      if (await win.locator('#ch-review').count()) break;
      await sleep(150);
    }
    check('core.collect.progress-shown', !!progressSeen, progressSeen.replace(/\n/g, ' / ').slice(0, 80));
    await win.locator('#ch-review tbody tr').first().waitFor({ timeout: 60_000 });
    const st = await api(win, 'GET', '/api/collect/status');
    const total = st.data.rows.reduce((n, r) => n + r.total, 0);
    check('core.collect.stored-7-days', total >= 150 && st.data.review_pending === true, { channels: st.data.rows.length, total });
    // ── 채널 확인: 체크 = 읽기. 뺄 수는 위 막대의 주 단추에 ──
    const coinBox = win.getByRole('checkbox', { name: '코인 새벽반 읽기' });
    if (await coinBox.isChecked()) await coinBox.click();
    const btn = await win.innerText('#rv-save');
    check('core.review.button-carries-count', /^\d+곳 빼고 첫 브리핑 만들기$/.test(btn), btn);
    check('core.review.button-in-topbar', (await win.locator('.topbar #rv-save').count()) === 1 && (await win.innerText('.topbar h1')) === '채널 확인');
    await snap(win, 'core-review-1280-light');
    await win.click('#rv-save');
    // ── 첫 브리핑 ──
    await win.locator('#briefing-doc').waitFor({ timeout: 90_000 });
    await win.evaluate(() => document.fonts.ready);
    const doc = await win.evaluate(() => ({
      secs: Array.from(document.querySelectorAll('.sec-h b')).map((b) => b.textContent),
      items: document.querySelectorAll('[data-item]').length,
      meta: document.querySelector('#brief-meta').innerText,
      withSrc: Array.from(document.querySelectorAll('[data-item]')).every((it) => it.querySelector('.it-src button.cite')),
      past: document.querySelectorAll('.it-past .past-row').length,
      pastApart: Array.from(document.querySelectorAll('.it-past')).every((p) => !p.querySelector('.cite') && p.querySelector('h4')?.textContent === '이전 소식'
        && p.closest('[data-item]').querySelector('.it-src').compareDocumentPosition(p) & Node.DOCUMENT_POSITION_FOLLOWING),
      coin: document.body.innerText.includes('코인 새벽반'),
      nats: Array.from(document.querySelectorAll('[data-item]')).map((it) => it.querySelector('.nat')?.textContent || ''),
      raw: document.body.innerText.includes('(풍문)'),
    }));
    // 가짜 AI 는 모든 항목을 '미확인'이라 하고 제목에 '(풍문)'을 붙인다: 화면은 규칙대로, 미확인으로 덮이지 않는다
    check('core.brief.nature-not-flooded', !doc.raw && doc.nats.filter((x) => x === '미확인').length * 2 < doc.nats.length && doc.nats.some((x) => x && x !== '미확인'), doc.nats);
    check('core.brief.sections-order', doc.secs[0] === '관심 종목' && !doc.secs.includes('보유 종목') && doc.secs.at(-1) === '관심 밖', doc.secs);
    check('core.brief.items-with-evidence', doc.items >= 5 && doc.withSrc, doc.items);
    check('core.brief.meta', !/생성/.test(doc.meta) && /글 [\d,]+건 · 항목 \d+개/.test(doc.meta) && /요약 Claude/.test(doc.meta), doc.meta.replace(/\n/g, ' '));
    check('core.brief.past-related', doc.past >= 1 && doc.pastApart, doc);
    check('core.brief.window-in-meta', /^(\d\d\/\d\d )?\d\d:\d\d – (\d\d\/\d\d )?\d\d:\d\d$/.test(await win.innerText('#brief-window')), await win.innerText('#brief-window'));
    check('core.brief.button-says-read-then-make', (await win.innerText('#brief-now')) === '새 글 읽고 만들기');
    check('core.brief.excluded-channel-absent', !doc.coin);
    await snap(win, 'core-briefing-1280-light');
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 99999));
    await snap(win, 'core-briefing-1280-light-bottom');
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 0));
    // 근거 원문 → 텔레그램 링크는 바깥 브라우저로
    const first = win.locator('[data-item]').first();
    await first.locator('.it-src button.cite').first().click();
    const pop = win.locator('.pop').first();
    await pop.waitFor({ timeout: 5000 });
    check('core.source.excerpt', (await pop.innerText()).length > 20, (await pop.innerText()).replace(/\n/g, ' / ').slice(0, 80));
    await snap(win, 'core-source-pop-1280-light');
    await pop.locator('a', { hasText: '원문 열기' }).click();
    await sleep(400);
    const opened = await app.evaluate(() => globalThis.__opened.slice());
    check('core.source.opens-telegram-externally', opened.some((u) => u.startsWith('https://t.me/')) && win.url().startsWith('pfa://app/'), opened);
    await win.keyboard.press('Escape');
    // ── 피드백 ──
    await first.getByRole('button', { name: '유용' }).click();
    const second = win.locator('[data-item]').nth(1);
    await second.getByRole('button', { name: '무관' }).click();
    await sleep(500);
    const firstId = Number(await first.getAttribute('data-item'));
    const secondId = Number(await second.getAttribute('data-item'));
    const runId = Number(await win.getAttribute('#briefing-doc', 'data-run'));
    const v = (await api(win, 'GET', `/api/briefings/${runId}`)).data;
    const fbOf = (id) => v.sections.flatMap((s) => s.items).find((i) => i.id === id).feedback;
    check('core.feedback.saved', fbOf(firstId)?.value === 'useful' && fbOf(secondId)?.value === 'irrelevant' && (await win.locator('.fb .chip').count()) === 0,
      { first: fbOf(firstId), second: fbOf(secondId) });
    // ── 더 알려줘 → 그 항목으로 대화, 출처 칩 ──
    await first.getByRole('button', { name: '더 알려줘' }).click();
    await win.locator('.a .cite').first().waitFor({ timeout: 30_000 });
    check('core.chat.more-opens-with-item', /^1\. [\s\S]+더 알려줘$/.test((await win.innerText('#conv .q')).trim()) && (await win.locator('#conv .a-sec li').count()) >= 1, (await win.innerText('#conv')).replace(/\n/g, ' / ').slice(0, 120));
    // 평가와 더 알려줘는 따로: 유용을 누른 뒤 더 알려줘를 눌러도 유용이 남는다
    const v2 = (await api(win, 'GET', `/api/briefings/${runId}`)).data;
    const it2 = (id) => v2.sections.flatMap((s) => s.items).find((i) => i.id === id);
    check('core.feedback.more-keeps-rating', it2(firstId).feedback?.value === 'useful' && it2(firstId).more === true && it2(secondId).more === false
      && JSON.stringify(await first.locator('.fb button[aria-pressed="true"]').allInnerTexts()) === JSON.stringify(['유용', '더 알려줘']),
      { first: [it2(firstId).feedback, it2(firstId).more], second: [it2(secondId).feedback, it2(secondId).more] });
    await win.locator('.a .cite').first().click();
    check('core.chat.cite-pop', await win.locator('#conv .pop').isVisible());
    await win.keyboard.press('Escape');
    await win.fill('#ask', '세종바이오 톱라인 발표일 알려줘');
    await win.locator('#ask').press('Enter');
    await win.waitForFunction(() => document.querySelectorAll('#conv .a').length >= 2 && !document.querySelector('#conv .wait'), null, { timeout: 30_000 });
    await win.fill('#ask', '한빛전자 지금 주가 얼마야');
    await win.locator('#ask').press('Enter');
    await win.waitForFunction(() => document.body.innerText.includes('시세·매매 판단 없음'), null, { timeout: 30_000 });
    check('core.chat.scope-refused', true);
    await win.locator('#conv').scrollIntoViewIfNeeded();
    await snap(win, 'core-conversation-1280-light');
    const thread = (await api(win, 'GET', `/api/briefings/${runId}/chat`)).data;
    check('core.chat.stored', thread.messages.length === 6 && thread.messages.filter((m) => m.role === 'assistant').every((m) => m.status === 'done'),
      thread.messages.map((m) => `${m.role}:${m.status}`));
    // ── 웹 검색을 켠 질문(가짜 AI): 저장된 글 + 웹 출처. https 만 링크, 보낸 뒤 스위치는 꺼진다 ──
    const sw = win.getByRole('switch', { name: '웹 검색' });
    check('core.chat.web-off-by-default', (await sw.getAttribute('aria-checked')) === 'false');
    await sw.click();
    await win.fill('#ask', '세종바이오 임상 일정');
    await win.locator('#ask').press('Enter');
    await win.locator('#conv a.cite-web').first().waitFor({ timeout: 30_000 });
    const webInfo = await win.evaluate(() => ({
      links: Array.from(document.querySelectorAll('#conv a.cite-web')).map((a) => [a.textContent, a.getAttribute('href')]),
      tag: document.querySelector('#conv .q[data-web="1"] .q-tag')?.textContent,
      bold: document.querySelectorAll('#conv a.cite-web b').length,
    }));
    check('core.chat.web-sources-https-only', JSON.stringify(webInfo.links) === JSON.stringify([['news.example.com', 'https://news.example.com/a/123']]) && webInfo.bold === 0, webInfo);
    check('core.chat.web-question-marked', webInfo.tag === '웹 검색' && (await sw.getAttribute('aria-checked')) === 'false', webInfo.tag);
    await win.locator('#conv a.cite-web').first().click();
    await sleep(400);
    check('core.chat.web-link-external', (await app.evaluate(() => globalThis.__opened.slice())).includes('https://news.example.com/a/123') && win.url().startsWith('pfa://app/'));
    await win.locator('#conv a.cite-web').first().scrollIntoViewIfNeeded();
    await snap(win, 'core-chat-web-1280-light');
    const diag1 = (await api(win, 'GET', '/api/diagnostics')).data;
    check('core.chat.web-call-recorded', diag1.llm_24h.web === 1, diag1.llm_24h);
    // ── 알림: 설정 > 알림에서 웹훅 연결(가짜 디스코드). 다른 주소 → 없는 웹훅(404) → 요청 제한(429) 웹훅 → 끊기 → 정상 웹훅 → 시험 보내기 ──
    await win.locator('.nav a', { hasText: '설정' }).click();
    await waitScreen(win, 'app:settings');
    await win.locator('.set-nav a', { hasText: '알림' }).click();
    const nsec = win.locator('#set-notify');
    await nsec.locator('#hook-url:not([disabled])').waitFor({ timeout: 15_000 });
    check('core.notify.off-state', (await nsec.locator('#notify-hook-name').innerText()) === '연결 안 됨' && (await nsec.locator('[role="switch"]').count()) === 0
      && (await nsec.locator('a').count()) === 0 && (await nsec.locator('#hook-url').getAttribute('type')) === 'password');
    await snap(win, 'core-notify-off-1280-light');
    // 다른 호스트·http 는 앱 안에서 막힌다(가짜 디스코드에 호출조차 가지 않는다)
    await nsec.locator('#hook-url').fill(HOOK('001', 'https://evil.example'));
    await nsec.locator('#notify-connect').click();
    await nsec.locator('#notify-err-hook').waitFor({ timeout: 10_000 });
    check('core.notify.other-host-refused', (await nsec.locator('#notify-err-hook').innerText()) === '웹훅 주소 형식 오류' && !L.keyringTest('get').discord_webhook_url, await nsec.locator('#notify-err-hook').innerText());
    await nsec.locator('#hook-url').fill(HOOK('001', 'http://discord.com'));
    await nsec.locator('#notify-connect').click();
    await nsec.locator('#notify-err-hook', { hasText: '웹훅 주소 형식 오류' }).waitFor({ timeout: 10_000 });
    check('core.notify.http-refused', !L.keyringTest('get').discord_webhook_url && hookSent().length === 0);
    await snap(win, 'core-notify-bad-url-1280-light');
    await nsec.locator('#hook-url').fill(HOOK('404'));
    await nsec.locator('#notify-connect').click();
    await nsec.locator('#notify-err-hook', { hasText: '웹훅 없음' }).waitFor({ timeout: 10_000 });
    check('core.notify.webhook-missing-404', (await nsec.locator('#notify-err-hook').innerText()) === '웹훅 없음' && !L.keyringTest('get').discord_webhook_url
      && (await nsec.locator('#hook-url').inputValue()) !== '', await nsec.locator('#notify-err-hook').innerText());
    await snap(win, 'core-notify-404-1280-light');
    await nsec.locator('#hook-url').fill(HOOK('429'));
    await nsec.locator('#hook-url').press('Enter');
    await nsec.locator('#notify-hook-name', { hasText: 'PFA 시험 웹훅' }).waitFor({ timeout: 10_000 });
    check('core.notify.connect-sends-nothing', hookSent().length === 0 && (await nsec.locator('#hook-url').count()) === 0);
    await nsec.locator('#notify-test').click();
    await nsec.locator('#notify-last', { hasText: '시험 보냄' }).waitFor({ timeout: 15_000 });
    check('core.notify.rate-limit-retried', /^시험 보냄 \d\d:\d\d$/.test(await nsec.locator('#notify-last').innerText()) && hookSent().length === 1,
      await nsec.locator('#notify-last').innerText());
    await nsec.locator('#notify-disconnect').click();
    await nsec.locator('#hook-url').waitFor({ timeout: 10_000 });
    check('core.notify.disconnect-at-once', !L.keyringTest('get').discord_webhook_url && (await win.locator('dialog[open]').count()) === 0);
    await nsec.locator('#hook-url').fill(HOOK('001'));
    await nsec.locator('#notify-connect').click();
    await nsec.locator('#notify-hook-name', { hasText: 'PFA 시험 웹훅' }).waitFor({ timeout: 10_000 });
    const nState = (await api(win, 'GET', '/api/notify')).data;
    check('core.notify.connected', nState.hook === 'PFA 시험 웹훅' && nState.enabled === true && L.keyringTest('get').discord_webhook_url === HOOK('001')
      && !JSON.stringify(nState).includes('FAKE_webhook')
      && (await nsec.getByRole('switch', { name: '브리핑 알림' }).getAttribute('aria-checked')) === 'true', nState);
    await nsec.locator('#notify-test').click();
    await nsec.locator('#notify-last', { hasText: '시험 보냄' }).waitFor({ timeout: 10_000 });
    const sentTest = hookSent();
    check('core.notify.test-sent', /^시험 보냄 \d\d:\d\d$/.test(await nsec.locator('#notify-last').innerText()) && sentTest.length === 2
      && sentTest[1].content === 'PFA 알림 시험' && JSON.stringify(sentTest[1].allowed_mentions) === '{"parse":[]}', sentTest);
    // 화면: 1280·640, 밝게·어둡게(구역을 맨 위로)
    const notifyShots = async (w, h, tag) => {
      await setSize(app, w, h);
      await win.evaluate(() => document.getElementById('set-notify').scrollIntoView({ block: 'start' }));
      await sleep(250);
      const box = await win.evaluate(() => ({ w: window.innerWidth, sw: document.documentElement.scrollWidth,
        out: Array.from(document.querySelectorAll('#set-notify button, #set-notify a, #set-notify input, #set-notify .l span')).filter((e) => {
          const r = e.getBoundingClientRect(); return r.width > 0 && (r.right > window.innerWidth + 0.5 || r.left < -0.5); }).length,
        // 줄 이름(디스코드 웹훅·브리핑 알림)이 한 줄로: 좁은 창에서 이름 칸이 한 글자씩 꺾이던 것
        tall: Array.from(document.querySelectorAll('#set-notify .l b')).filter((b) => b.getBoundingClientRect().height > 26).map((b) => b.textContent) }));
      check(`core.notify.layout-${tag}`, box.sw <= box.w && box.out === 0 && box.tall.length === 0, box);
      await snap(win, `core-notify-${tag}`);
    };
    for (const theme of ['light', 'dark']) {
      await win.evaluate((t) => { if (t === 'dark') document.documentElement.dataset.theme = 'dark'; else delete document.documentElement.dataset.theme; }, theme);
      await notifyShots(1280, 800, `on-1280-${theme}`);
      await notifyShots(640, 700, `on-640-${theme}`);
    }
    await nsec.locator('#notify-disconnect').click(); // 연결 전 칸도 640·어둡게
    await nsec.locator('#hook-url').waitFor({ timeout: 10_000 });
    await notifyShots(640, 700, 'off-640-dark');
    await win.evaluate(() => { delete document.documentElement.dataset.theme; });
    await notifyShots(640, 700, 'off-640-light');
    await nsec.locator('#hook-url').fill(HOOK('001'));
    await nsec.locator('#notify-connect').click();
    await nsec.locator('#notify-hook-name', { hasText: 'PFA 시험 웹훅' }).waitFor({ timeout: 10_000 });
    await setSize(app, 1280, 800);
    await win.evaluate(() => { window.location.hash = '#/briefing'; });
    await win.locator(`#briefing-doc[data-run="${runId}"]`).waitFor({ timeout: 15_000 });
    await win.locator('#conv .a').first().waitFor({ timeout: 15_000 });
    // ── 새 글 읽고 만들기: 새 글을 먼저 읽고(진행이 보인다), 지난 브리핑 뒤로 0건이면 만들지 않는다 ──
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 0));
    const runsBefore = (await api(win, 'GET', '/api/briefings')).data.runs.length;
    await win.click('#brief-now');
    let readSeen = '';
    const t1 = Date.now();
    while (Date.now() - t1 < 30_000) {
      const t = await win.innerText('#brief-running').catch(() => '');
      if (/새 글 읽는 중\s*\d+ \/ \d+곳/.test(t) && !readSeen) { readSeen = t; await snap(win, 'core-brief-now-reading-1280-light'); }
      if (/새 글 없음/.test(t)) break;
      await sleep(100);
    }
    const after = (await api(win, 'GET', '/api/briefings')).data;
    check('core.brief-now.shows-reading', /새 글 읽는 중\s*\d+ \/ \d+곳/.test(readSeen), readSeen);
    const runningText = await win.innerText('#brief-running', { timeout: 3000 }).catch(() => '(#brief-running 없음)');
    check('core.brief-now.no-new-no-briefing', /^새 글 없음 · \d\d:\d\d$/.test(runningText) && after.runs.length === runsBefore && after.last.skipped === 'no_new',
      { status: runningText, runs: after.runs.length, runsBefore, last: after.last, job: after.job, readSeen });
    check('core.brief-now.sidebar-same-words', /읽기 정상/.test(await win.innerText('#collect-status')), (await win.innerText('#collect-status')).replace(/\n/g, ' / '));
    await snap(win, 'core-brief-now-none-1280-light');
    check('core.notify.no-new-not-sent', hookSent().length === 2, hookSent().map((m) => m.content.split('\n')[0]));
    // ── 새 글이 들어온 뒤 새 글 읽고 만들기: 새 브리핑으로 넘어가고(맨 위, 빈 대화), 지난 브리핑의 대화는 그대로 ──
    // 가짜 AI 는 모든 항목에 '미확인'과 '(풍문)'을 붙인다. 화면에는 규칙이 정한 성격만 나와야 한다
    const feed = (rows) => fs.appendFileSync(FEED, rows.map((r) => JSON.stringify(r)).join('\n') + '\n', 'utf8');
    const briefNow = async (fromRun) => {
      await win.click('#brief-now');
      await win.waitForFunction((r) => { const d = document.querySelector('#briefing-doc'); return d && Number(d.dataset.run) !== r; }, fromRun, { timeout: 90_000 });
      await win.evaluate(() => document.fonts.ready);
      await sleep(400);
      return win.evaluate(() => ({
        run: Number(document.querySelector('#briefing-doc').dataset.run), hash: location.hash, top: document.querySelector('.main').scrollTop,
        conv: document.querySelectorAll('#conv .q, #conv .a').length, raw: document.body.innerText.includes('(풍문)'),
        items: Array.from(document.querySelectorAll('[data-item]')).map((it) => ({ t: it.querySelector('h3')?.textContent || '', nat: it.querySelector('.nat')?.textContent || '' })),
      }));
    };
    const convFirst = await win.locator('#conv .q, #conv .a').count();
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 400));
    feed([
      { channel: 'disclose_bot', text: '[공시] 한빛전자 3분기 잠정실적\n한빛전자는 3분기 영업이익이 2조 1천억 원으로 잠정 집계됐다고 공시했다. 전년 동기 대비 35% 늘었다.' },
      { channel: '속보 모음 K', text: '세종바이오 기술수출설\n시장에 도는 얘기로는 세종바이오가 글로벌 제약사와 기술수출 협상 중이라고 함.' },
      { channel: 'semi_study', text: '누리배터리 유럽 공급 계약 보도\n연합뉴스는 누리배터리가 유럽 완성차 업체와 5조 원 규모 배터리 공급 계약을 맺었다고 보도했다.' },
    ]);
    const n1 = await briefNow(runId);
    const natOf = (r, re) => r.items.filter((x) => re.test(x.t)).map((x) => x.nat);
    check('core.new-brief.takes-over-latest', n1.run > runId && n1.hash === '#/briefing' && n1.top === 0 && n1.conv === 0, n1);
    check('core.new-brief.no-rumor-tag', !n1.raw && n1.items.length >= 1, n1.items);
    check('core.new-brief.nature-by-rules', natOf(n1, /세종바이오/).every((x) => x === '미확인') && natOf(n1, /세종바이오/).length === 1
      && natOf(n1, /한빛전자/).every((x) => x === '공시') && natOf(n1, /누리배터리/).every((x) => /^보도 · 연합뉴스/.test(x))
      && n1.items.filter((x) => x.nat === '미확인').length === 1, n1.items);
    await snap(win, 'core-new-brief-1280-light');
    // 새 브리핑이 생기면 웹훅으로 한 번 보낸다: 날짜·시각 한 줄 + 구역 순서의 제목만(공시·미확인 표시, 제목이 이미 그 낱말이면 생략)
    const waitSent = async (n) => { const t = Date.now(); while (Date.now() - t < 15_000 && hookSent().length < n) await sleep(150); return hookSent(); };
    const s1 = await waitSent(3);
    const msg1 = s1[2]?.content ?? '';
    const lines1 = msg1.split('\n');
    const cut = (t) => (t.length <= 40 ? t : t.slice(0, 39).trimEnd() + '…');
    const esc = (s) => s.replace(/([\\*_~`|>#<[\]])/g, '\\$1');
    const word = (n, t) => !n || new RegExp('^[^0-9A-Za-z가-힣]*' + n + '(?![0-9A-Za-z가-힣])').test(t);   // 제목이 이미 그 낱말이면 표시를 붙이지 않는다
    const want1 = n1.items.map((x) => { const t = cut(x.t); const n = x.nat === '공시' || x.nat === '미확인' ? x.nat : ''; return `· ${n && !word(n, t) ? `[${n}] ` : ''}${esc(t)}`; });
    const v1 = (await api(win, 'GET', `/api/briefings/${n1.run}`)).data;
    console.log('  보낸 브리핑 알림(가짜 디스코드):\n    ' + lines1.join('\n    '));
    check('core.notify.briefing-sent', s1.length === 3 && s1[2].flags === 4 && JSON.stringify(s1[2].allowed_mentions) === '{"parse":[]}' && /^PFA 브리핑 \d\d\/\d\d [월화수목금토일] \d\d:\d\d$/.test(lines1[0])
      && lines1.length <= 15, { n: s1.length, head: lines1[0], lines: lines1.length });
    check('core.notify.titles-only-in-order', JSON.stringify(lines1.filter((l) => l.startsWith('· '))) === JSON.stringify(want1.slice(0, lines1.filter((l) => l.startsWith('· ')).length))
      && lines1.some((l) => l.startsWith('· [미확인] ')) && !lines1.some((l) => /^· \[(공시|미확인)\] (공시|미확인)/.test(l))
      && !/https?:|t\.me/.test(msg1) && v1.sections.flatMap((s) => s.items).every((i) => !i.summary || !msg1.includes(i.summary)), { lines1, want1 });
    // 지난 브리핑(첫 브리핑)으로 가면 그 대화가 그대로, 그 자리에서 또 새 브리핑을 만들면 새 것으로 넘어간다
    // 사이드바 기록: 최신 줄이 지금 보는 줄, 첫 브리핑 줄을 한 번 누르면 그 브리핑과 그 대화(위 막대에 지난 브리핑 + 최신으로)
    check('core.history.current-is-latest', (await win.getAttribute(`#runs a[data-run="${n1.run}"]`, 'aria-current')) === 'true'
      && (await win.locator('#runs a.rl-row').count()) === 2, await win.innerText('#runs'));
    // 기록 줄 윗줄은 그 브리핑의 대표 이름(코어 runs[].names 앞 한두 개), 아랫줄은 시각 · 항목 N
    const histRuns = (await api(win, 'GET', '/api/briefings')).data.runs;
    const histRows = await win.evaluate(() => Array.from(document.querySelectorAll('#runs a.rl-row')).map((a) => ({
      id: Number(a.dataset.run), nm: a.querySelector('.rl-nm')?.textContent ?? null, meta: a.querySelector('.rl-meta')?.textContent })));
    check('core.history.names', histRows.every((r) => {
      const n = histRuns.find((x) => x.id === r.id)?.names ?? [];
      return n.length ? !!r.nm && r.nm.split('·').every((x, k) => x === n[k]) : r.nm === null;
    }) && histRows.every((r) => /^\d\d:\d\d · 항목 \d+/.test(r.meta)) && histRows.some((r) => r.nm), { histRows, names: histRuns.map((x) => [x.id, x.names]) });
    await snap(win, 'core-history-1280-light');
    await win.click(`#runs a[data-run="${runId}"]`);
    await win.locator(`#briefing-doc[data-run="${runId}"]`).waitFor({ timeout: 10_000 });
    await win.locator('#conv .a').first().waitFor({ timeout: 10_000 });
    check('core.pick-old.conversation-kept', win.url().endsWith(`#/briefing/${runId}`) && (await win.locator('#conv .q, #conv .a').count()) === convFirst
      && (await win.innerText('#brief-past')) === '지난 브리핑' && (await win.locator('#brief-latest').isVisible()), convFirst);
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 400));
    feed([{ channel: 'yeouido_note', text: '가람조선, LNG선 2척 수주 공시\n가람조선은 LNG 운반선 2척을 6,000억 원에 수주했다고 공시했다.' }]);
    const n2 = await briefNow(runId);
    check('core.new-brief.from-old-moves-to-new', n2.run > n1.run && n2.hash === '#/briefing' && n2.top === 0 && n2.conv === 0 && !n2.raw, n2);
    await snap(win, 'core-new-brief-from-old-1280-light');
    const s2 = await waitSent(4);
    const nLast = (await api(win, 'GET', '/api/notify')).data.last;
    check('core.notify.once-per-briefing', s2.length === 4 && s2.filter((m) => m.content.startsWith('PFA 브리핑 ')).length === 2
      && nLast.ok === true && nLast.test === false && nLast.run_id === n2.run, { n: s2.length, nLast });
    fs.rmSync(FEED, { force: true }); // 다시 켰을 때 같은 글을 또 올리지 않게
    // ── 좁은 폭, 어둡게 ──
    await win.evaluate(() => document.querySelector('.main').scrollTo(0, 0));
    await setSize(app, 900, 700);
    const ov = await win.evaluate(() => ({ w: window.innerWidth, sw: document.documentElement.scrollWidth }));
    check('core.layout.900-no-overflow', ov.sw <= ov.w, ov);
    await snap(win, 'core-briefing-900-light');
    await setSize(app, 1280, 800);
    await win.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await sleep(200);
    await snap(win, 'core-briefing-1280-dark');
    await win.evaluate(() => { delete document.documentElement.dataset.theme; });
    // 채널·진단
    await win.locator('.nav a', { hasText: '채널' }).click();
    await win.locator('#ch-review tbody tr').first().waitFor({ timeout: 30_000 });
    check('core.channels.counts-from-store', /7일 합계/.test(await win.innerText('#ch-review .sumline')), (await win.innerText('#ch-review .sumline')).replace(/\n/g, ' '));
    await snap(win, 'core-channels-1280-light');
    // 표 하나(체크 = 읽기): 읽은 채널은 저장된 글, 안 읽은 채널(수급 체크)은 글 번호로 어림(≈)
    await win.waitForFunction(() => !document.querySelector('#pick-counting'), null, { timeout: 30_000 });
    await win.locator('#ch-review tr', { hasText: '수급 체크' }).locator('td:nth-child(3)', { hasText: '≈' }).waitFor({ timeout: 30_000 });
    const pick = await win.evaluate(() => Array.from(document.querySelectorAll('#ch-review tbody tr')).map((tr) => ({
      name: tr.querySelector('input').getAttribute('aria-label').replace(/ 읽기$/, ''), on: tr.dataset.on === '1', total: tr.children[2].textContent })));
    const flow = pick.find((r) => r.name === '수급 체크');
    const on = pick.filter((r) => r.on);
    check('core.pick.numbers', pick.filter((r) => /^[\d,]+$/.test(r.total)).length >= 10 && flow && !flow.on && /^≈\d+$/.test(flow.total), { flow, n: pick.length });
    check('core.pick.reading-first-sorted', pick.every((r, i) => i === 0 || pick[i - 1].on || !r.on)
      && on.every((r, i) => i === 0 || Number(on[i - 1].total.replace(/[^\d]/g, '')) >= Number(r.total.replace(/[^\d]/g, ''))), pick.map((r) => `${r.on ? '+' : '-'}${r.total}`));
    await snap(win, 'core-channels-pick-1280-light');
    await win.getByRole('checkbox', { name: '수급 체크 읽기' }).click();
    await win.click('#ch-save');
    let chSeen = '';
    const t2 = Date.now();
    while (Date.now() - t2 < 30_000) {
      const t = await win.innerText('#ch-job').catch(() => '');
      if (/넣은 채널 읽는 중\s*\d+ \/ \d+곳/.test(t) && !chSeen) { chSeen = t; chSeen += ' | ' + (await win.innerText('#collect-status')); await snap(win, 'core-channels-reading-1280-light'); }
      if (/채널 1곳 읽음 · 글 \d+건/.test(t)) break;
      await sleep(100);
    }
    check('core.channels.new-channel-read-only', /넣은 채널 읽는 중/.test(chSeen) && /넣은 채널 읽는 중/.test(chSeen.split('|')[1] || ''), chSeen.replace(/\n/g, ' '));
    const chDone = await win.innerText('#ch-job');
    const lastJob = (await api(win, 'GET', '/api/briefings')).data.last;
    check('core.channels.new-channel-done', /^채널 1곳 읽음 · 글 [1-9]\d*건 · 다음 브리핑부터$/.test(chDone) && lastJob.trigger === 'channels' && lastJob.channels === 1, { chDone, lastJob });
    await win.locator('#ch-review tr', { hasText: '수급 체크' }).waitFor({ timeout: 15_000 });
    check('core.channels.new-channel-in-table', /\d/.test(await win.locator('#ch-review tr', { hasText: '수급 체크' }).innerText()));
    await snap(win, 'core-channels-after-add-1280-light');
    await win.evaluate(() => { window.location.hash = '#/settings/diagnostics'; });
    await win.locator('#diag-runs').waitFor({ timeout: 15_000 });
    check('core.diagnostics.llm-calls', /최근 24시간 [1-9]\d*회/.test(await win.innerText('#diag-llm')), await win.innerText('#diag-llm'));
    // ── 프로세스·포트 ──
    const tree = L.processTree(a.pid);
    const pyPorts = L.listeningPorts(tree.filter((p) => /python/i.test(p.name)).map((p) => p.pid));
    check('core.ports.python-listen-zero', pyPorts.length === 0, pyPorts);
    check('core.proc.no-ai-cli', !tree.some((p) => /claude|codex|ollama/i.test(p.name)), tree.map((p) => p.name));
    check('core.console.errors-zero', a.errors.length === 0, a.errors);
    const left = await close(app, a.pid, sleep);
    check('core.quit.no-leftover', left.length === 0, left);
    a = null;

    // ── 다시 켜기: 첫 실행을 다시 묻지 않고, 브리핑·피드백·대화가 그대로 ──
    a = await launch(env);
    await setSize(a.app, 1280, 800);
    await waitScreen(a.win, 'app:briefing', 60_000).catch(() => {});
    const screen = await a.win.evaluate(() => (document.querySelector('.ob') ? 'onboarding' : document.querySelector('.app')?.dataset.view));
    // 새 브리핑 두 개가 뒤에 생겼으므로, 피드백·대화를 남긴 첫 브리핑으로 간다
    await a.win.evaluate((id) => { window.location.hash = '#/briefing/' + id; }, runId);
    await a.win.locator(`#briefing-doc[data-run="${runId}"]`).waitFor({ timeout: 30_000 });
    await a.win.locator('#conv .a').first().waitFor({ timeout: 15_000 });
    const restored = await a.win.evaluate(([i1, i2]) => ({
      // 평가와 더 알려줘는 따로 남는다: 1번은 유용 + 더 알려줘
      first: Array.from(document.querySelectorAll(`[data-item="${i1}"] .fb button[aria-pressed="true"]`)).map((b) => b.textContent).join('+'),
      second: Array.from(document.querySelectorAll(`[data-item="${i2}"] .fb button[aria-pressed="true"]`)).map((b) => b.textContent).join('+'),
      answers: document.querySelectorAll('#conv .a').length,
    }), [firstId, secondId]);
    check('core.restart.no-onboarding', screen === 'briefing', screen);
    check('core.restart.briefing-feedback-chat-restored', restored.first === '유용+더 알려줘' && restored.second === '무관' && restored.answers === 4, restored);
    await snap(a.win, 'core-restart-1280-light');
    check('core.restart.console-errors-zero', a.errors.length === 0, a.errors);
    const left2 = await close(a.app, a.pid, sleep);
    a = null;
    check('core.restart.quit-no-leftover', left2.length === 0, left2);
    check('core.notify.restart-no-resend', hookSent().length === 4, hookSent().length);
    const tokenHits = fs.readdirSync(DATA, { recursive: true }).map((f) => path.join(DATA, String(f)))
      .filter((f) => { try { return fs.statSync(f).isFile() && /FAKE_webhook_token_for_e2e|api\/webhooks\/\d/.test(fs.readFileSync(f, 'latin1')); } catch { return false; } });
    check('core.notify.url-not-in-data-files', tokenHits.length === 0, tokenHits);
    // ── 요약 담당: 설정 > 브리핑의 줄, 작업 등록(가짜 등록기), 요약 대기 브리핑, Claude(MCP) 요약 ──
    const TASKS = path.join(DATA, 'fake-taskjob.json');
    const tasks = () => (fs.existsSync(TASKS) ? JSON.parse(fs.readFileSync(TASKS, 'utf8')) : {});
    a = await launch(env);
    await setSize(a.app, 1280, 800);
    const w3 = a.win;
    await waitScreen(w3, 'app:briefing', 60_000);
    await w3.evaluate(() => { window.location.hash = '#/settings/brief'; });
    await w3.locator('#summarizer').waitFor({ timeout: 15_000 });
    await w3.locator('#summarizer button[data-v="mcp"]:not([disabled])').waitFor({ timeout: 15_000 });
    const row = await w3.evaluate(() => {
      const g = document.querySelector('#summarizer');
      const r = g.closest('.srow');
      return { label: r.querySelector('.l').innerText.trim(), radios: Array.from(g.querySelectorAll('[role="radio"]')).map((b) => `${b.textContent}:${b.getAttribute('aria-checked')}`),
        sameShape: r.className === document.querySelector('#set-brief .srow').className };
    });
    check('core.summarizer.row-two-values-default-app', row.label === '요약 담당' && row.radios.join('|') === '앱:true|Claude 예약 작업:false' && row.sameShape, row);
    // 요약 담당이 앱(기본)이어도 앱 틀이 열릴 때 수집기 작업을 등록한다(앱이 꺼져 있을 때 수집기가 요약까지 한다). 가짜 등록기에만
    for (let i = 0; i < 100 && !('PFA-collector' in tasks()); i++) await sleep(100);
    check('core.summarizer.default-app-registers-task-on-open', tasks()['PFA-collector']?.data_dir === DATA
      && tasks()['PFA-collector']?.time === (await api(w3, 'GET', '/api/settings/briefing')).data.time, tasks());
    await w3.waitForFunction(() => /^등록됨/.test(document.querySelector('#collector-state')?.innerText ?? ''), null, { timeout: 15_000 }).catch(() => {});
    check('core.summarizer.collector-row-shown-for-app', /^등록됨/.test(await w3.innerText('#collector-state').catch(() => '')), await w3.innerText('#collector-state').catch(() => '(없음)'));
    await snap(w3, 'core-summarizer-1280-light');
    await w3.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await snap(w3, 'core-summarizer-1280-dark');
    await w3.evaluate(() => { delete document.documentElement.dataset.theme; });
    await setSize(a.app, 640, 800);
    await snap(w3, 'core-summarizer-640-light');
    await setSize(a.app, 1280, 800);
    await w3.click('#summarizer button[data-v="mcp"]');
    await w3.waitForFunction(() => document.querySelector('#summarizer button[data-v="mcp"]').getAttribute('aria-checked') === 'true');
    await sleep(800);
    const sumNow = (await api(w3, 'GET', '/api/settings/summarizer')).data.value;
    const briefTime = (await api(w3, 'GET', '/api/settings/briefing')).data.time;
    check('core.summarizer.mcp-saved-and-task-registered', sumNow === 'mcp' && tasks()['PFA-collector']?.time === briefTime && tasks()['PFA-collector']?.data_dir === DATA, { sumNow, tasks: tasks() });
    check('core.summarizer.only-fake-registrar-used', env.PFA_TASKJOB === 'fake' && Object.keys(tasks()).every((k) => k === 'PFA-collector'), Object.keys(tasks()));
    check('core.summarizer.no-explanation-text', !/예약 작업이 .*요약|MCP|설명/.test(await w3.innerText('#set-brief')), (await w3.innerText('#set-brief')).replace(/\n/g, ' / ').slice(0, 120));
    await w3.waitForFunction(() => (document.querySelector('#collector-state')?.innerText ?? '').length > 0, null, { timeout: 15_000 });
    check('core.summarizer.collector-row-registered', (await w3.innerText('#collector-state')) === '등록됨 · 아직 안 돎', await w3.innerText('#collector-state'));
    // 브리핑 시각을 바꾸면 작업을 새 시각으로 다시 등록한다
    await api(w3, 'POST', '/api/settings/briefing', { time: '06:15', skip_closed: false });
    check('core.summarizer.time-change-reregisters', tasks()['PFA-collector']?.time === '06:15', tasks());
    // 정한 시각이 되면 앱의 일정이 요약 없는 브리핑을 저장한다(요약 담당 mcp: AI 를 부르지 않는다).
    // 바꾼 시각은 다음 번부터라(바꾼 순간 이미 지난 시각으로는 만들지 않는다) 곧 올 시각(10~70초 뒤의 분)으로 바꾸고 기다린다
    const llmBefore = (await api(w3, 'GET', '/api/diagnostics')).data.llm_24h.calls;
    // 다시 켠 코어의 가짜 텔레그램은 번호를 처음부터 매기므로 앞서 읽은 번호를 넘는 만큼 넣는다(안 그러면 이미 읽은 글로 본다)
    fs.rmSync(FEED, { force: true });
    feed(Array.from({ length: 14 }, (_, i) => ({ channel: 'yeouido_note', text: `가람조선, 도크 증설 공시 ${i + 1}
가람조선은 도크 ${i + 1}기를 ${1000 + i * 10}억 원에 증설한다고 공시했다.` })));
    const kst = new Date(Date.now() + 9 * 3600_000 + 70_000);
    const hhmm = `${String(kst.getUTCHours()).padStart(2, '0')}:${String(kst.getUTCMinutes()).padStart(2, '0')}`;
    await api(w3, 'POST', '/api/settings/briefing', { time: hhmm });
    let awaiting = null;
    const t3 = Date.now();
    while (Date.now() - t3 < 180_000 && !awaiting) {
      const b = (await api(w3, 'GET', '/api/briefings')).data;
      const r = (b.runs || []).find((x) => x.status === 'ready_degraded');
      if (r && !b.job) awaiting = r;
      else await sleep(500);
    }
    check('core.summarizer.awaiting-briefing-made-by-schedule', !!awaiting && tasks()['PFA-collector']?.time === hhmm, { awaiting, task: tasks()['PFA-collector'], now: hhmm, state: (await api(w3, 'GET', '/api/briefings')).data });
    if (awaiting) {
      const d = (await api(w3, 'GET', `/api/briefings/${awaiting.id}`)).data;
      check('core.summarizer.awaiting-flags-no-ai-call', d.status === 'ready_degraded' && d.backend === null
        && d.error === 'Claude 예약 작업의 요약을 기다리는 중' && (await api(w3, 'GET', '/api/diagnostics')).data.llm_24h.calls === llmBefore, { status: d.status, stats: d.stats, error: d.error, llmBefore });
      await w3.evaluate((id) => { window.location.hash = '#/briefing/' + id; }, awaiting.id);
      await w3.locator(`#briefing-doc[data-run="${awaiting.id}"]`).waitFor({ timeout: 30_000 });
      const aw = await w3.evaluate(() => ({ meta: document.querySelector('#brief-meta').innerText.replace(/\n/g, ' · '), err: document.querySelector('#brief-error')?.innerText ?? null,
        btn: document.querySelector('#brief-resummarize')?.innerText ?? null, items: document.querySelectorAll('[data-item]').length }));
      // 요약 대기: 머리말은 '요약 대기'(요약 없음 아님), 설명 문장 없음. 가짜 AI 가 로그인돼 있어 다시 요약 단추는 보인다
      check('core.summarizer.awaiting-view', aw.items > 0 && aw.btn === '다시 요약' && /요약 대기/.test(aw.meta) && !/요약 없음/.test(aw.meta) && aw.err === null, aw);
      await snap(w3, 'core-awaiting-1280-light');
      await w3.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
      await snap(w3, 'core-awaiting-1280-dark');
      await w3.evaluate(() => { delete document.documentElement.dataset.theme; });
      // Claude 예약 작업이 하는 일: 진짜 MCP 서버(제한 모드)로 재료를 읽고 요약을 저장한다. 앱이 켜진 채라 코어 잠금은 MCP 서버가 쓰지 않는다
      const saved = JSON.parse(execFileSync(L.PYTHON, [path.join(__dirname, 'mcp-save.py'), DATA, String(awaiting.id)], { encoding: 'utf8', windowsHide: true, timeout: 120_000 }).trim().split('\n').pop());
      check('core.summarizer.mcp-save-summary-ok', saved.error === false && saved.count === 1 && saved.mode === 'material', saved);
      await w3.evaluate(() => { window.location.hash = '#/briefing'; });
      await w3.evaluate((id) => { window.location.hash = '#/briefing/' + id; }, awaiting.id);
      await w3.reload();
      await w3.locator(`#briefing-doc[data-run="${awaiting.id}"][data-status="ready"]`).waitFor({ timeout: 30_000 });
      const mc = await w3.evaluate(() => ({ meta: document.querySelector('#brief-meta').innerText.replace(/\n/g, ' · '), err: !!document.querySelector('#brief-error'),
        btn: !!document.querySelector('#brief-resummarize'), titles: Array.from(document.querySelectorAll('[data-item] h3, [data-item] h2')).map((h) => h.textContent) }));
      check('core.summarizer.claude-mcp-summary-view', /요약 Claude\(MCP\)/.test(mc.meta) && !mc.err && !mc.btn && mc.titles.includes('예약 요약 시험 항목'), mc);
      await snap(w3, 'core-claude-mcp-1280-light');
    }
    // 되돌리기: 요약 담당을 앱으로 해도 작업은 남는다(앱이 꺼져 있을 때 수집기가 요약까지 한다)
    await w3.evaluate(() => { window.location.hash = '#/settings/brief'; });
    await w3.locator('#summarizer button[data-v="app"]').click();
    await w3.waitForFunction(() => document.querySelector('#summarizer button[data-v="app"]').getAttribute('aria-checked') === 'true');
    await sleep(800);
    check('core.summarizer.app-keeps-task', (await api(w3, 'GET', '/api/settings/summarizer')).data.value === 'app' && tasks()['PFA-collector']?.data_dir === DATA
      && /^등록됨/.test(await w3.innerText('#collector-state').catch(() => '')), tasks());
    check('core.summarizer.console-errors-zero', a.errors.length === 0, a.errors);
    const left3 = await close(a.app, a.pid, sleep);
    a = null;
    check('core.summarizer.quit-no-leftover', left3.length === 0, left3);
    const hits = BANNED.filter((b) => seen.some((t) => t.includes(b)));
    check('core.copy.banned-sentences-absent', hits.length === 0 && seen.length >= 8, { screens: seen.length, hits });
  } finally {
    if (a) { await a.app.close().catch(() => {}); L.killTree(a.pid); }
    L.keyringTest('delete');
    await sleep(500);
    fs.rmSync(DATA, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
    check('core.cleanup.temp-data-removed', !fs.existsSync(DATA), DATA);
  }
}

module.exports = { run };
