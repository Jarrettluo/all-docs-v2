#!/usr/bin/env node
/**
 * 手机端体检（可重复跑）。
 *
 * 为什么要有：手机端的问题在桌面浏览器里完全看不出来 ——
 * 输入框 12px 在桌面上正常，iOS 上一聚焦就放大整页；
 * 34px 的按钮鼠标点得准，拇指点经常点空。
 * 这些都是「只有真机/真尺寸才暴露」的问题，必须能自动化检查。
 *
 * 用法：
 *   SESSION_COOKIE=... node tests/mobile-audit.js [baseUrl]
 *
 * 需要 puppeteer-core 与 chrome。会打印各项指标与截图路径。
 * 判定标准：
 *   - 横向溢出 = 0（手机端最忌讳左右滑动）
 *   - 输入框字号 < 16px = 0（iOS 聚焦放大）
 *   - 宽高都 < 36px 的触摸目标 = 0（拇指点不准）
 *   - JS 报错 = 0
 */
const puppeteer = require(process.env.PUPPETEER_PATH
  || '/root/.openclaw/workspace/trainning-dev-verify/node_modules/puppeteer-core');
const fs = require('fs');

const BASE = process.argv[2] || 'http://127.0.0.1:7020';
const OUT = process.env.SHOT_DIR || '/tmp/mobile-audit';
const COOKIE = process.env.SESSION_COOKIE || '';
const DOC_ID = process.env.DOC_ID || '';

fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME || '/usr/local/bin/google-chrome',
    headless: 'new',
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
  const page = await browser.newPage();
  // iPhone 14 的视口；DPR 2 才看得出 1px 边框与细线
  await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2,
                           isMobile: true, hasTouch: true });
  await page.setUserAgent('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
    + 'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1');

  const errors = [];
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });

  if (COOKIE) {
    await page.setCookie({ name: 'ad_session', value: COOKIE,
                           domain: new URL(BASE).hostname, path: '/' });
  }

  async function audit(label) {
    const r = await page.evaluate(() => {
      // 触摸目标：宽高都小才是真难点（「宽度充足只有矮」的整行按钮没问题）
      const tiny = [];
      document.querySelectorAll('button, a.btn, .iconbtn, .icon-btn, [role=button]')
        .forEach((el) => {
          const b = el.getBoundingClientRect();
          if (!b.width || getComputedStyle(el).display === 'none') return;
          if (b.height < 36 && b.width < 36) {
            tiny.push({ cls: (el.className || '').toString().slice(0, 24),
                        w: Math.round(b.width), h: Math.round(b.height) });
          }
        });
      // 输入框字号：< 16px 会让 iOS 聚焦放大
      const smallInputs = [];
      document.querySelectorAll('input, select, textarea').forEach((el) => {
        const b = el.getBoundingClientRect();
        if (!b.width) return;
        const fs = parseFloat(getComputedStyle(el).fontSize);
        if (fs < 16) smallInputs.push({ tag: el.tagName, id: el.id || '', fs });
      });
      return {
        overflowX: document.documentElement.scrollWidth > window.innerWidth + 2,
        tinyTotal: tiny.length,
        tinySample: tiny.slice(0, 4),
        smallInputs,
      };
    });
    return { label, ...r };
  }

  const rows = [];

  await page.goto(BASE + '/', { waitUntil: 'networkidle2' });
  await new Promise((r) => setTimeout(r, 2400));
  rows.push(await audit('书架'));
  await page.screenshot({ path: OUT + '/01-shelf.png' });

  await page.evaluate(() => {
    const b = document.querySelector('#btnUpload');
    if (b) b.click();
  });
  await new Promise((r) => setTimeout(r, 900));
  rows.push(await audit('上传面板'));
  await page.screenshot({ path: OUT + '/02-upload.png' });
  await page.evaluate(() => {
    const c = document.querySelector('#uploadSheet [data-close]');
    if (c) c.click();
  });

  await page.goto(BASE + '/?view=search', { waitUntil: 'networkidle2' });
  await new Promise((r) => setTimeout(r, 1800));
  rows.push(await audit('搜索/筛选'));
  await page.screenshot({ path: OUT + '/03-search.png' });

  if (DOC_ID) {
    await page.goto(BASE + '/r/' + DOC_ID, { waitUntil: 'networkidle2' });
    await new Promise((r) => setTimeout(r, 3200));
    rows.push(await audit('阅读器'));
    await page.screenshot({ path: OUT + '/04-reader.png' });
  }

  let fail = 0;
  rows.forEach((r) => {
    const bad = r.overflowX || r.tinyTotal > 0 || r.smallInputs.length > 0;
    if (bad) fail++;
    console.log(`[${bad ? 'FAIL' : 'OK'}] ${r.label}: 横向溢出=${r.overflowX} `
      + `小触摸目标=${r.tinyTotal} 小字号输入框=${r.smallInputs.length}`);
    if (r.tinyTotal) console.log('       ' + JSON.stringify(r.tinySample));
    if (r.smallInputs.length) console.log('       ' + JSON.stringify(r.smallInputs));
  });
  console.log(errors.length ? `[FAIL] JS 错误 ${errors.length}: ${errors[0]}` : '[OK] 无 JS 错误');
  console.log(`截图：${OUT}`);

  await browser.close();
  process.exit(fail || errors.length ? 1 : 0);
})();