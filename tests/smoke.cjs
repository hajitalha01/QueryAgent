/*
 * QueryAgent frontend smoke test.
 *   npm install            (installs Playwright)
 *   npx playwright install chromium
 *   npm test
 * Serves ./frontend on a temporary local port and checks every page for
 * console errors, broken local requests, horizontal overflow (4 viewports),
 * working navigation/sidebar, and the Help & Support chatbot scrolling.
 *
 * This is a layout/navigation test, so it does not need the real backend: the
 * browser requests to /api/v1/** are answered by a small fixture below (a logged-in
 * user and no companies). The application itself never uses fixtures. For the real
 * frontend <-> backend flow see README.md ("Testing").
 */
const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.join(__dirname, '..', 'frontend');
const PAGES = ['login', 'signup', 'forgot-password', 'chat', 'dashboard-templates', 'dashboard-generating',
  'database', 'see-data', 'privacy-permissions', 'settings', 'help-support'];
const APP_PAGES = PAGES.filter((p) => !['login', 'signup', 'forgot-password'].includes(p));
const VIEWPORTS = [[375, 740], [768, 1024], [1024, 768], [1440, 900]];
const MIME = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml', '.ico': 'image/x-icon', '.png': 'image/png' };

const results = { pass: 0, fail: [] };
const ok = (cond, msg) => { if (cond) results.pass++; else { results.fail.push(msg); console.log('  FAIL:', msg); } };

function serve() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const file = path.join(ROOT, decodeURIComponent(req.url.split('?')[0]));
      if (!file.startsWith(ROOT) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); return res.end('nf'); }
      res.writeHead(200, { 'Content-Type': MIME[path.extname(file)] || 'application/octet-stream' });
      fs.createReadStream(file).pipe(res);
    }).listen(0, () => resolve(srv));
  });
}

(async () => {
  const srv = await serve();
  const base = `http://localhost:${srv.address().port}`;
  const browser = await chromium.launch();

  // Test fixture for the API (see the note at the top of this file)
  const FIXTURE_USER = { id: '00000000-0000-0000-0000-000000000001', full_name: 'Test User', email: 'test@example.com', username: 'test_user', is_active: true, is_verified: false };
  const newCtx = async (viewport) => {
    const context = await browser.newContext({ viewport });
    await context.route('**/api/v1/**', (route) => {
      const url = new URL(route.request().url());
      const json = (status, body) => route.fulfill({ status, contentType: 'application/json', headers: { 'Access-Control-Allow-Origin': route.request().headers().origin || '*', 'Access-Control-Allow-Credentials': 'true' }, body: JSON.stringify(body) });
      if (route.request().method() === 'OPTIONS') return json(200, {});
      if (url.pathname.endsWith('/auth/me')) return json(200, FIXTURE_USER);
      if (url.pathname.endsWith('/companies/')) return json(200, []);
      return json(404, { detail: 'Not Found' });
    });
    return context;
  };
  const isExternal = (u) => !u.startsWith(base) && !u.startsWith('data:');

  for (const [w, h] of VIEWPORTS) {
    console.log(`\n== viewport ${w}x${h}`);
    const ctx = await newCtx({ width: w, height: h });
    const page = await ctx.newPage();
    let errors = [];
    page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
    page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|ERR_/.test(m.text())) errors.push(m.text()); });
    page.on('response', (r) => { if (!isExternal(r.url()) && r.status() >= 400) errors.push(`HTTP ${r.status()} ${r.url()}`); });

    for (const name of PAGES) {
      errors = [];
      await page.goto(`${base}/pages/${name}.html`);
      await page.waitForFunction(() => !document.documentElement.classList.contains('qa-auth-pending'));
      await page.waitForTimeout(250);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      ok(overflow <= 1, `${name} @${w}: horizontal overflow ${overflow}px`);
      ok(errors.length === 0, `${name} @${w}: ${errors.join(' | ')}`);
    }
  }

  // ---- Navigation & sidebar (desktop)
  console.log('\n== navigation');
  let ctx = await newCtx({ width: 1440, height: 900 });
  let page = await ctx.newPage();
  for (const name of APP_PAGES) {
    await page.goto(`${base}/pages/${name}.html`);
    ok(await page.locator('.sidebar .nav-item').count() === 2, `${name}: sidebar has 2 nav items`);
    ok(await page.locator('.sidebar .nav-item--active').count() <= 1, `${name}: at most one active nav item`);
  }
  await page.goto(`${base}/pages/chat.html`);
  await page.click('.sidebar .nav-item[data-nav="database"]');
  await page.waitForURL('**/database.html');
  ok(await page.locator('.nav-item--active[data-nav="database"]').count() === 1, 'database nav item is active on database page');
  await page.click('.sidebar .nav-item[data-nav="dashboard"]');
  await page.waitForURL('**/dashboard-templates.html');
  ok(true, 'sidebar navigation works');
  await page.click('#profile-trigger');
  ok(await page.locator('#profile-dropdown').isVisible(), 'profile dropdown opens');
  await page.click('#profile-dropdown a[href="help-support.html"]');
  await page.waitForURL('**/help-support.html');
  ok(true, 'profile menu -> Help & Support');

  // ---- Help chatbot
  console.log('\n== help chatbot');
  const metrics = () => page.evaluate(() => {
    const c = document.getElementById('assistant-conversation');
    const i = document.getElementById('assistant-input').getBoundingClientRect();
    return { docH: document.documentElement.scrollHeight, winH: innerHeight, client: c.clientHeight, scroll: c.scrollHeight, top: c.scrollTop, inputBottom: i.bottom };
  });
  const before = await metrics();
  for (let i = 0; i < 14; i++) {
    await page.fill('#assistant-input', `Test message ${i}`);
    await page.keyboard.press('Enter');
    await page.waitForSelector('.message--typing', { state: 'detached', timeout: 3000 });
  }
  const after = await metrics();
  ok(after.docH === before.docH && after.docH <= after.winH, `page height stays fixed (${before.docH} -> ${after.docH})`);
  ok(after.scroll > after.client, 'conversation area becomes scrollable');
  ok(Math.abs(after.scroll - after.client - after.top) <= 2, 'auto-scrolled to latest message');
  ok(after.inputBottom <= after.winH, 'composer stays inside the viewport');
  // Shift+Enter inserts a newline and does not send
  const msgCount = await page.locator('.assistant-panel .message--user').count();
  await page.fill('#assistant-input', 'line one');
  await page.keyboard.press('Shift+Enter');
  await page.keyboard.type('line two');
  ok((await page.inputValue('#assistant-input')).includes('\n'), 'Shift+Enter adds a new line');
  ok(await page.locator('.assistant-panel .message--user').count() === msgCount, 'Shift+Enter does not send');
  await page.click('#send-btn');
  ok(await page.locator('.assistant-panel .message--user').count() === msgCount + 1, 'send button sends the message');
  await page.waitForSelector('.message--typing', { state: 'detached' });
  await page.click('.suggestion-chip >> nth=0');
  await page.waitForSelector('.message--typing', { state: 'detached' });
  ok(true, 'suggestion chip sends a message');
  await page.click('.faq-question >> nth=0');
  ok(await page.locator('.faq-item--open').count() === 1, 'FAQ item expands');

  // ---- Recent chat menu + collapsible sidebar
  console.log('\n== sidebar features');
  await page.evaluate(() => localStorage.setItem('qa_conversations', JSON.stringify([
    { id: 'a1', title: 'First chat', messages: [], createdAt: 1, updatedAt: Date.now() },
    { id: 'a2', title: 'Second chat', messages: [], createdAt: 1, updatedAt: Date.now() - 1000 }])));
  await page.goto(`${base}/pages/database.html`);
  await page.hover('.recent-chat-row >> nth=1');
  await page.click('.recent-chat-row >> nth=1 >> .recent-chat-menu-btn');
  ok((await page.locator('.chat-menu button').allTextContents()).join() === 'Pin,Rename,Share,Delete', 'chat menu has Pin/Rename/Share/Delete');
  await page.click('.chat-menu [data-act=pin]');
  ok((await page.locator('.recent-chat-item__text').first().textContent()) === 'Second chat', 'pinned chat moves to top');
  await page.hover('.recent-chat-row >> nth=0');
  await page.click('.recent-chat-row >> nth=0 >> .recent-chat-menu-btn');
  await page.click('.chat-menu [data-act=rename]');
  await page.fill('.recent-chat-rename', 'Renamed');
  await page.keyboard.press('Enter');
  ok((await page.locator('.recent-chat-item__text').first().textContent()) === 'Renamed', 'rename works');
  await page.hover('.recent-chat-row >> nth=0');
  await page.click('.recent-chat-row >> nth=0 >> .recent-chat-menu-btn');
  await page.click('.chat-menu [data-act=delete]');
  await page.click('[data-dialog=confirm]');
  ok(await page.locator('.recent-chat-row').count() === 1, 'delete works');
  await page.click('#sidebar-collapse');
  await page.waitForTimeout(400);
  ok(Math.round(await page.locator('.sidebar').evaluate((e) => e.getBoundingClientRect().width)) === 68, 'sidebar collapses to icon rail');
  await page.reload();
  ok(await page.evaluate(() => document.documentElement.classList.contains('sidebar-collapsed')), 'collapsed state persists');
  await page.click('#sidebar-collapse');

  // ---- Mobile drawer + chatbot
  console.log('\n== mobile');
  ctx = await newCtx({ width: 375, height: 740 });
  page = await ctx.newPage();
  await page.goto(`${base}/pages/help-support.html`);
  ok(!(await page.locator('.sidebar').evaluate((el) => el.getBoundingClientRect().right > 0)), 'sidebar hidden on mobile');
  await page.click('.header__mobile-menu');
  await page.waitForTimeout(350);
  ok(await page.locator('.sidebar').evaluate((el) => el.getBoundingClientRect().left >= 0), 'hamburger opens sidebar');
  await page.click('.sidebar-overlay', { position: { x: 360, y: 300 } });
  await page.waitForTimeout(350);
  ok(!(await page.locator('.sidebar').evaluate((el) => el.getBoundingClientRect().right > 0)), 'overlay closes sidebar');
  for (let i = 0; i < 8; i++) { await page.fill('#assistant-input', 'hello ' + i); await page.keyboard.press('Enter'); await page.waitForTimeout(800); }
  const m = await page.evaluate(() => { const c = document.getElementById('assistant-conversation'); return { docH: document.documentElement.scrollHeight, winH: innerHeight, client: c.clientHeight, scroll: c.scrollHeight }; });
  ok(m.docH <= m.winH && m.scroll > m.client, 'mobile chat scrolls internally, page does not grow');

  // ---- Auth forms
  console.log('\n== forms');
  await page.goto(`${base}/pages/login.html`);
  await page.click('button[type="submit"]');
  ok(await page.locator('.field.is-invalid').count() > 0, 'login validates empty form');

  // ---- Chat assistant outcome rendering (C3.4B)
  console.log('\n== chat outcomes');
  const CHAT_COMPANY_ID = '11111111-1111-1111-1111-111111111111';
  const CHAT_POST_ID = '22222222-2222-2222-2222-222222222222';
  const CHAT_HISTORY_ID = '33333333-3333-3333-3333-333333333333';
  const CHAT_NOW = '2026-01-01T12:00:00.000Z';
  const READY_TEXT = 'Understood - I have mapped your question to the selected database schema and it is ready for analysis.';
  const MALICIOUS_ISSUE = 'Unsafe <img src=x onerror="window.__xssIssue=1"> issue';
  const MALICIOUS_QUESTION = 'Which <img src=x onerror="window.__xssHist=1"> column?';
  const MALICIOUS_EXPLANATION = 'Cannot answer <img src=x onerror="window.__xssHist=2"> payroll.';

  const chatRouteState = { historyMessages: [], posts: [] };

  const buildOutcomeMetadata = (spec) => {
    const metadata = {
      question_understanding: { status: spec.understandingStatus || 'ready' }
    };
    if (spec.generationStatus != null) metadata.generation_status = spec.generationStatus;
    if (spec.generationError != null) metadata.generation_error = spec.generationError;
    if (spec.validationStatus != null) metadata.validation_status = spec.validationStatus;
    if (spec.validationIssues != null) metadata.validation_issues = spec.validationIssues;
    if (spec.clarificationQuestion != null) metadata.clarification_question = spec.clarificationQuestion;
    if (spec.explanation != null) metadata.explanation = spec.explanation;
    if (spec.metadataExtra) Object.assign(metadata, spec.metadataExtra);
    return metadata;
  };

  const buildPostFixture = (spec, prompt) => {
    const metadata = buildOutcomeMetadata(spec);
    const assistant = {
      id: 'assistant-' + spec.key,
      conversation_id: CHAT_POST_ID,
      role: 'assistant',
      content: spec.content,
      token_count: null,
      metadata_json: metadata,
      created_at: CHAT_NOW
    };
    return {
      id: 'user-' + spec.key,
      conversation_id: CHAT_POST_ID,
      role: 'user',
      content: prompt,
      token_count: null,
      metadata_json: null,
      created_at: CHAT_NOW,
      assistant_message: assistant,
      understanding_status: spec.understandingStatus || 'ready',
      clarification_question: spec.clarificationQuestion == null ? null : spec.clarificationQuestion,
      explanation: spec.explanation == null ? null : spec.explanation,
      generation_status: spec.generationStatus == null ? null : spec.generationStatus,
      generation_error: spec.generationError == null ? null : spec.generationError,
      validation_status: spec.validationStatus == null ? null : spec.validationStatus,
      validation_issues: spec.validationIssues == null ? null : spec.validationIssues,
      execution_status: spec.executionStatus || 'not_executed',
      execution_error: null,
      query_result: spec.queryResult == null ? null : spec.queryResult
    };
  };

  const validatedQueryResult = {
    columns: ['customer_name'],
    rows: [['Alice'], ['Bob']],
    row_count: 2,
    truncated: false
  };

  const postSpecs = [
    {
      key: 'post_generation_failed',
      prompt: 'Trigger generation failure',
      content: 'I understood your question, but SQL generation failed: The local model is unavailable.',
      understandingStatus: 'ready',
      generationStatus: 'failed',
      generationError: 'The local model is unavailable.',
      expectedOutcome: 'generation_failed',
      expectedLabel: 'Generation failed',
      expectedText: 'SQL generation failed',
      expectedIssues: [],
      expectTable: false
    },
    {
      key: 'post_validation_rejected',
      prompt: 'Trigger validation rejection',
      content: 'I understood your question and generated SQL, but validation rejected the query: SELECT * is not allowed.',
      understandingStatus: 'ready',
      generationStatus: 'completed',
      validationStatus: 'rejected',
      validationIssues: [
        { code: 'select_star', message: 'SELECT * is not allowed.' },
        { code: 'xss_probe', message: MALICIOUS_ISSUE }
      ],
      expectedOutcome: 'validation_rejected',
      expectedLabel: 'Validation rejected',
      expectedText: 'validation rejected',
      expectedIssues: ['SELECT * is not allowed.', MALICIOUS_ISSUE],
      expectTable: false
    },
    {
      key: 'post_validation_pending',
      prompt: 'Trigger pending validation',
      content: 'I understood your question and generated SQL, but validation is pending.',
      understandingStatus: 'ready',
      generationStatus: 'completed',
      validationStatus: 'pending',
      expectedOutcome: 'validation_pending',
      expectedLabel: 'Validation pending',
      expectedText: 'validation is pending',
      expectedIssues: [],
      expectTable: false
    },
    {
      key: 'post_clarification',
      prompt: 'Trigger clarification',
      content: 'Which customer column do you mean?',
      understandingStatus: 'clarification_required',
      clarificationQuestion: 'Which customer column do you mean?',
      expectedOutcome: 'clarification_required',
      expectedLabel: 'Clarification needed',
      expectedExactText: 'Which customer column do you mean?',
      expectedIssues: [],
      expectTable: false
    },
    {
      key: 'post_unsupported',
      prompt: 'Trigger unsupported',
      content: 'I cannot answer questions about payroll from this schema.',
      understandingStatus: 'unsupported',
      explanation: 'I cannot answer questions about payroll from this schema.',
      expectedOutcome: 'unsupported',
      expectedLabel: 'Unsupported',
      expectedExactText: 'I cannot answer questions about payroll from this schema.',
      expectedIssues: [],
      expectTable: false
    },
    {
      key: 'post_validated',
      prompt: 'Trigger validated success',
      content: READY_TEXT,
      understandingStatus: 'ready',
      generationStatus: 'completed',
      validationStatus: 'validated',
      executionStatus: 'success',
      queryResult: validatedQueryResult,
      expectedOutcome: 'validated',
      expectedLabel: 'Understood',
      expectedExactText: READY_TEXT,
      expectedIssues: [],
      expectTable: true
    }
  ];

  const postFixturesByPrompt = {};
  postSpecs.forEach((spec) => {
    postFixturesByPrompt[spec.prompt] = buildPostFixture(spec, spec.prompt);
  });

  const historySpecs = [
    postSpecs[0],
    Object.assign({}, postSpecs[1], { key: 'history_rejected' }),
    postSpecs[2],
    Object.assign({}, postSpecs[3], {
      key: 'history_clarification',
      content: MALICIOUS_QUESTION,
      clarificationQuestion: MALICIOUS_QUESTION,
      expectedExactText: MALICIOUS_QUESTION
    }),
    Object.assign({}, postSpecs[4], {
      key: 'history_unsupported',
      content: MALICIOUS_EXPLANATION,
      explanation: MALICIOUS_EXPLANATION,
      expectedExactText: MALICIOUS_EXPLANATION
    }),
    Object.assign({}, postSpecs[5], {
      key: 'history_validated',
      expectTable: false,
      metadataExtra: {
        execution_status: 'success',
        query_result: {
          columns: ['fabricated'],
          rows: [['must not render']],
          row_count: 1,
          truncated: false
        }
      }
    }),
    {
      key: 'history_legacy_ready',
      content: READY_TEXT,
      understandingStatus: 'ready',
      legacy: true,
      expectedOutcome: 'legacy_ready',
      expectedLabel: 'Understood',
      expectedExactText: READY_TEXT,
      expectedIssues: [],
      expectTable: false
    }
  ];

  historySpecs.forEach((spec, index) => {
    chatRouteState.historyMessages.push({
      id: 'history-user-' + index,
      conversation_id: CHAT_HISTORY_ID,
      role: 'user',
      content: 'History question ' + index,
      token_count: null,
      metadata_json: null,
      created_at: CHAT_NOW
    });
    chatRouteState.historyMessages.push({
      id: 'history-assistant-' + index,
      conversation_id: CHAT_HISTORY_ID,
      role: 'assistant',
      content: spec.content,
      token_count: null,
      metadata_json: spec.legacy
        ? { question_understanding: { status: 'ready' } }
        : buildOutcomeMetadata(spec),
      created_at: CHAT_NOW
    });
  });

  ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.route('**/api/v1/**', (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    const json = (status, body) => route.fulfill({
      status,
      contentType: 'application/json',
      headers: {
        'Access-Control-Allow-Origin': request.headers().origin || '*',
        'Access-Control-Allow-Credentials': 'true'
      },
      body: JSON.stringify(body)
    });
    if (method === 'OPTIONS') return json(200, {});
    if (url.pathname.endsWith('/auth/me')) return json(200, FIXTURE_USER);
    if (url.pathname.endsWith('/companies/')) {
      return json(200, [{ id: CHAT_COMPANY_ID, name: 'Acme Traders' }]);
    }
    if (url.pathname.endsWith('/companies/' + CHAT_COMPANY_ID + '/database')) {
      return json(200, { id: 'connection-1' });
    }
    if (url.pathname.endsWith('/companies/' + CHAT_COMPANY_ID + '/conversations')) {
      return json(200, [
        { id: CHAT_POST_ID, title: 'Outcome tests', created_at: CHAT_NOW, updated_at: CHAT_NOW, last_message_at: CHAT_NOW },
        { id: CHAT_HISTORY_ID, title: 'History tests', created_at: CHAT_NOW, updated_at: CHAT_NOW, last_message_at: CHAT_NOW }
      ]);
    }
    if (method === 'GET' &&
        url.pathname.endsWith('/companies/' + CHAT_COMPANY_ID + '/conversations/' + CHAT_POST_ID + '/messages')) {
      return json(200, []);
    }
    if (method === 'GET' &&
        url.pathname.endsWith('/companies/' + CHAT_COMPANY_ID + '/conversations/' + CHAT_HISTORY_ID + '/messages')) {
      return json(200, chatRouteState.historyMessages);
    }
    if (method === 'POST' &&
        url.pathname.endsWith('/companies/' + CHAT_COMPANY_ID + '/conversations/' + CHAT_POST_ID + '/messages')) {
      const payload = JSON.parse(request.postData() || '{}');
      chatRouteState.posts.push(payload.content);
      const fixture = postFixturesByPrompt[payload.content];
      if (fixture) return json(201, fixture);
      return json(404, { detail: 'Unknown chat fixture' });
    }
    return json(404, { detail: 'Not Found' });
  });
  page = await ctx.newPage();
  const chatErrors = [];
  page.on('pageerror', (e) => chatErrors.push('pageerror: ' + e.message));
  await page.goto(`${base}/pages/chat.html`);
  await page.waitForFunction(() => !document.documentElement.classList.contains('qa-auth-pending'));
  await page.waitForTimeout(250);
  await page.evaluate((id) => sessionStorage.setItem('qa_active_conversation', id), CHAT_POST_ID);
  await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'GET' && r.url().includes('/conversations/' + CHAT_POST_ID + '/messages')),
    page.reload()
  ]);
  await page.waitForFunction(() => !document.documentElement.classList.contains('qa-auth-pending'));
  await page.waitForTimeout(150);

  const assertOutcomeMessage = async (locator, spec, labelPrefix) => {
    const outcome = await locator.getAttribute('data-outcome');
    ok(outcome === spec.expectedOutcome, `${labelPrefix}: outcome ${outcome} === ${spec.expectedOutcome}`);
    const statusText = (await locator.locator('.message-status').textContent() || '').trim();
    ok(statusText === spec.expectedLabel, `${labelPrefix}: status label ${statusText}`);
    const text = await locator.locator('.message-text').textContent() || '';
    if (spec.expectedExactText) {
      ok(text === spec.expectedExactText, `${labelPrefix}: exact message text`);
    }
    if (spec.expectedText) {
      ok(text.toLowerCase().includes(spec.expectedText.toLowerCase()), `${labelPrefix}: message includes ${spec.expectedText}`);
    }
    if (spec.expectedOutcome !== 'validated' && spec.expectedOutcome !== 'legacy_ready') {
      ok(!/ready\s+for\s+analysis/i.test(text), `${labelPrefix}: non-success text is not ready-for-analysis`);
    }
    const issueItems = locator.locator('.message-issues__item');
    const issueCount = await issueItems.count();
    ok(issueCount === spec.expectedIssues.length, `${labelPrefix}: rendered issue count ${issueCount}`);
    for (let i = 0; i < spec.expectedIssues.length; i++) {
      const issueText = await issueItems.nth(i).textContent() || '';
      ok(issueText === spec.expectedIssues[i], `${labelPrefix}: issue ${i} text`);
    }
    const tableCount = await locator.locator('.query-result-table').count();
    ok(tableCount === (spec.expectTable ? 1 : 0), `${labelPrefix}: query table count ${tableCount}`);
    if (spec.expectTable) {
      const rows = await locator.locator('.query-result-table tbody tr').count();
      ok(rows === 2, `${labelPrefix}: immediate table has 2 rows`);
      const firstCell = await locator.locator('.query-result-table tbody tr').first().locator('td').first().textContent();
      ok(firstCell === 'Alice', `${labelPrefix}: immediate table row content preserved`);
    }
    return text;
  };

  const submitChatPrompt = async (prompt) => {
    await page.fill('#composer-input', prompt);
    const postResponse = page.waitForResponse((r) =>
      r.request().method() === 'POST' &&
      r.url().includes('/conversations/' + CHAT_POST_ID + '/messages')
    );
    await page.click('#send-btn');
    const response = await postResponse;
    ok(response.status() === 201, `POST outcome fixture status 201 for ${prompt}`);
    await page.waitForFunction(() => !document.querySelector('.chat-message--loading'));
    await page.waitForTimeout(80);
    return page.locator('.chat-message:not(.chat-message--user)').last();
  };

  for (const spec of postSpecs) {
    const messageLocator = await submitChatPrompt(spec.prompt);
    await assertOutcomeMessage(messageLocator, spec, 'POST ' + spec.key);
  }
  ok(await page.locator('#chat-messages img').count() === 0, 'POST outcome text is escaped (no injected img)');
  ok(await page.evaluate(() => typeof window.__xssIssue === 'undefined'), 'POST issue payload did not execute');

  await page.evaluate((id) => sessionStorage.setItem('qa_active_conversation', id), CHAT_HISTORY_ID);
  await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'GET' && r.url().includes('/conversations/' + CHAT_HISTORY_ID + '/messages')),
    page.reload()
  ]);
  await page.waitForFunction(() => !document.documentElement.classList.contains('qa-auth-pending'));
  await page.waitForFunction(
    (count) => document.querySelectorAll('#chat-messages .chat-message').length === count,
    chatRouteState.historyMessages.length
  );

  for (const spec of historySpecs) {
    const locator = page.locator('.chat-message[data-outcome="' + spec.expectedOutcome + '"]').filter({
      has: page.locator('.message-text', { hasText: spec.expectedExactText })
    }).first();
    ok(await locator.count() === 1, `GET ${spec.key}: outcome message found`);
    if (await locator.count() === 1) {
      await assertOutcomeMessage(locator, spec, 'GET ' + spec.key);
    }
  }
  const legacyLocator = page.locator('.chat-message[data-outcome="legacy_ready"]');
  ok(await legacyLocator.count() === 1, 'GET legacy ready message retains legacy outcome');
  ok(await legacyLocator.getAttribute('data-outcome') !== 'validated', 'GET legacy ready is not inferred as validated');
  ok(await page.locator('#chat-messages .query-result-table').count() === 0, 'GET history fabricates no query-result tables');
  ok(await page.locator('#chat-messages img').count() === 0, 'GET outcome text is escaped (no injected img)');
  ok(await page.locator('#chat-messages script').count() === 0, 'GET outcome text is escaped (no injected script)');
  ok(await page.evaluate(() => typeof window.__xssHist === 'undefined'), 'GET dynamic payload did not execute');
  ok(await page.locator('#chat-messages .retry-btn').count() === 0, 'historical outcome messages have no retry buttons');
  ok(chatErrors.length === 0, 'chat outcome scenario has no page errors: ' + chatErrors.join(' | '));

  await browser.close(); srv.close();
  console.log(`\n${results.pass} checks passed, ${results.fail.length} failed`);
  process.exit(results.fail.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
