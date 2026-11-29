// Read-only live capture. Output is confined to this prototype directory.
const path = require('path');
const fs = require('fs');
const root = path.resolve(__dirname, '../..');
const { chromium } = require(path.join(root, 'frontend/node_modules/playwright'));
const targets = require(path.join(root, '.odd-baseline/before/targets.json'));
const baseline = require(path.join(root, '.odd-baseline/before/semantic.json'));
const executablePath = 'C:\\Users\\Administrator\\AppData\\Local\\ms-playwright\\chromium_headless_shell-1254\\chrome-headless-shell-win64\\chrome-headless-shell.exe';
async function settle(page) { await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(800); }
async function semantic(page) { return page.evaluate(() => ({
  text: document.querySelector('main')?.innerText ?? document.body.innerText,
  hrefs: [...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')),
  ids: [...document.querySelectorAll('[id]')].map(e => e.id),
  pressed: [...document.querySelectorAll('[aria-pressed]')].map(e => `${e.dataset.view}:${e.getAttribute('aria-pressed')}`),
  overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
})); }
(async () => {
  const browser = await chromium.launch({ executablePath });
  const report = {};
  try {
    for (const variant of ['variant-a', 'variant-b']) {
      const out = path.join(__dirname, 'shots', variant);
      fs.mkdirSync(out, { recursive: true });
      const snapshot = {}, errors = [], checks = {}, overflow = {};
      for (const theme of ['dark', 'light']) for (const width of [390, 1440]) {
        const context = await browser.newContext({ viewport: { width, height: 900 }, bypassCSP: true });
        await context.addInitScript(t => localStorage.setItem('rtb-final-results-theme', t), theme);
        const page = await context.newPage();
        page.on('console', m => { if (m.type() === 'error') errors.push(`${page.url()} ${m.text()}`); });
        page.on('pageerror', e => errors.push(`${page.url()} ${e.message}`));
        page.on('request', r => { if (!['localhost', '127.0.0.1'].includes(new URL(r.url()).hostname)) errors.push(`EXTERNAL ${r.url()}`); });
        for (const [name, url] of Object.entries(targets)) {
          await page.goto(url); await settle(page);
          await page.addStyleTag({ path: path.join(__dirname, variant, 'overlay.css') });
          await page.addScriptTag({ path: path.join(__dirname, variant, 'overlay.js') });
          await page.waitForTimeout(300);
          const key = name === 'catalogue' ? name : `${name}-oos`;
          const sem = await semantic(page);
          overflow[`${key}-${theme}-${width}`] = sem.overflowX;
          if (theme === 'dark' && width === 1440) {
            snapshot[`${key}@1440`] = sem;
            const before = baseline[`${key}@1440`];
            if (!before || typeof before.text !== 'string') throw new Error(`Missing baseline ${key}@1440`);
            const tokens = [...new Set(before.text.split(/\s+/u).filter(t => /\d/u.test(t)))];
            checks[key] = { total: tokens.length, missing: tokens.filter(t => !sem.text.includes(t)) };
          }
          await page.screenshot({ path: path.join(out, `${key}-${theme}-${width}.png`), fullPage: true });
        }
        await context.close();
      }
      fs.writeFileSync(path.join(out, 'semantic.json'), JSON.stringify(snapshot, null, 2));
      fs.writeFileSync(path.join(out, 'checks.json'), JSON.stringify({ checks, overflow, errors }, null, 2));
      report[variant] = { checks, overflow, errors };
    }
  } finally { await browser.close(); }
  console.log(JSON.stringify(report, null, 2));
  if (Object.values(report).some(r => r.errors.length || Object.values(r.overflow).some(n => n > 0) || Object.values(r.checks).some(c => c.missing.length))) process.exitCode = 1;
})().catch(e => { console.error(e); process.exitCode = 1; });
