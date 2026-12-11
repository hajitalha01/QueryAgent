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

  await browser.close(); srv.close();
  console.log(`\n${results.pass} checks passed, ${results.fail.length} failed`);
  process.exit(results.fail.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
