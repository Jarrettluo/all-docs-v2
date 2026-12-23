/* UI 测试台架（puppeteer-core + 真实 Chrome）
 *
 * 为什么需要：接口测试（tests/run_all.py，355 项）能证明「后端正确」，
 * 但证明不了「页面能用」—— 装饰器挂错对象、选择器改坏、
 * 事件没绑上、CSS 把按钮盖住，这些接口全绿而用户点不动。
 * 2026-12-22 那个「合集加文档 422」就是接口层能测出来的，
 * 但「点了没反应」这类只能靠 UI 层。
 *
 * 设计取舍：
 * - 不引 Playwright（要下载浏览器）。复用机器上已有的 chrome + puppeteer-core。
 * - 断言即记录：每个 ok/bad 进结果表，报告由结果表生成。
 * - 失败自动截图，路径写进报告 —— 光看文字描述定位太慢。
 * - 收集 console error 与 pageerror：前端抛异常往往不体现在 DOM 上，
 *   但页面其实已经坏了。
 */
'use strict';

const path = require('path');
const fs = require('fs');

const PUPPETEER = process.env.PUPPETEER_PATH
  || '/root/.openclaw/workspace/trainning-dev-verify/node_modules/puppeteer-core';
const puppeteer = require(PUPPETEER);

const CHROME = process.env.CHROME || '/usr/local/bin/google-chrome';

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

class Report {
  constructor() {
    this.rows = [];
    this.domain = '未分组';
    this.t0 = Date.now();
    this.domainStart = Date.now();
    this.domainTimes = {};
    this.shotDir = process.env.SHOT_DIR || '/tmp/ui-shots';
    this.logFile = process.env.UI_LOG || '';
    fs.mkdirSync(this.shotDir, { recursive: true });
  }

  section(name) {
    if (this.domain) this.domainTimes[this.domain] = Date.now() - this.domainStart;
    this.domain = name;
    this.domainStart = Date.now();
    const head = '\n' + '─'.repeat(78) + '\n▌ ' + name + '\n' + '─'.repeat(78);
    console.log(head);
    if (this.logFile) {
      try { fs.appendFileSync(this.logFile, head + '\n'); } catch (e) { /* ignore */ }
    }
  }

  _add(ok, name, detail) {
    this.rows.push({ domain: this.domain, ok, name, detail: detail || '' });
    const line = `  ${ok ? '✓' : '✗'} ${name}`
      + (ok || !detail ? '' : '\n      → ' + detail);
    console.log(line);
    // Node 往文件写是块缓冲的：重定向到文件时看不到实时进度，
    // 一旦卡住就完全不知道卡在哪（实测等了 5 分钟一片空白）。
    // 每行同步 append，保证任何时候 tail 都能看到最新进度。
    if (this.logFile) {
      try { fs.appendFileSync(this.logFile, line + '\n'); } catch (e) { /* ignore */ }
    }
  }

  /* 记一条进度（不算断言），用于定位「卡在哪一步」 */
  progress(text) {
    const line = `  · ${text}`;
    console.log(line);
    if (this.logFile) {
      try { fs.appendFileSync(this.logFile, line + '\n'); } catch (e) { /* ignore */ }
    }
  }

  ok(name, detail) { this._add(true, name, detail); }
  bad(name, detail) { this._add(false, name, detail); }

  check(cond, name, detail) {
    if (cond) this.ok(name); else this.bad(name, detail);
    return !!cond;
  }

  eq(got, want, name) {
    return this.check(got === want, name, `期望 ${JSON.stringify(want)}，实际 ${JSON.stringify(got)}`);
  }

  get total() { return this.rows.length; }
  get passed() { return this.rows.filter(r => r.ok).length; }
  get failed() { return this.rows.filter(r => !r.ok); }

  byDomain() {
    const out = {};
    for (const r of this.rows) {
      const d = out[r.domain] || (out[r.domain] = { ok: 0, bad: 0 });
      if (r.ok) d.ok++; else d.bad++;
    }
    return out;
  }

  summary() {
    const dur = ((Date.now() - this.t0) / 1000).toFixed(1);
    const L = [];
    L.push('');
    L.push('═'.repeat(78));
    L.push('UI 测试报告');
    L.push('═'.repeat(78));
    L.push('功能域'.padEnd(30) + '通过'.padStart(6) + '失败'.padStart(6) + '合计'.padStart(6) + '耗时'.padStart(10));
    L.push('─'.repeat(78));
    const bd = this.byDomain();
    for (const k of Object.keys(bd)) {
      const d = bd[k];
      const t = (this.domainTimes[k] || 0) / 1000;
      L.push(k.padEnd(30) + String(d.ok).padStart(6) + String(d.bad).padStart(6)
        + String(d.ok + d.bad).padStart(6) + (t.toFixed(1) + 's').padStart(10));
    }
    L.push('─'.repeat(78));
    L.push('合计'.padEnd(30) + String(this.passed).padStart(6)
      + String(this.failed.length).padStart(6) + String(this.total).padStart(6)
      + (dur + 's').padStart(10));
    L.push('═'.repeat(78));
    if (this.failed.length) {
      L.push('');
      L.push(`失败明细（${this.failed.length} 项）：`);
      for (const r of this.failed) {
        L.push(`  [${r.domain}] ${r.name}`);
        if (r.detail) {
          String(r.detail).split('\n').slice(0, 8).forEach(x => L.push('      ' + x));
        }
      }
    } else {
      L.push('');
      L.push('全部通过。');
    }
    L.push('');
    return L.join('\n');
  }
}

/* 一个页面会话：封装常用动作与断言 */
class Session {
  constructor(page, base, R) {
    this.page = page;
    this.base = base.replace(/\/$/, '');
    this.R = R;
    this.consoleErrors = [];
    // 自动接受所有原生对话框（confirm/alert/prompt）。
    // 踩过：退出登录按钮里有 confirm('退出登录？')，测试没挂 dialog 处理器时
    // 页面会被模态框阻塞，`evaluate(() => b.click())` 的返回值永远不回来，
    // 最后抛 ProtocolError: Runtime.callFunctionOn timed out —— 看起来像
    // 浏览器卡死，其实是等一个人去点「确定」。
    page.on('dialog', async (d) => {
      try { await d.accept(); } catch (e) { /* 可能已自动关闭 */ }
    });
    page.on('pageerror', e => this.consoleErrors.push('pageerror: ' + e.message));
    page.on('console', m => {
      if (m.type() === 'error') this.consoleErrors.push('console: ' + m.text());
    });
  }

  async goto(p, opts) {
    const url = p.startsWith('http') ? p : this.base + p;
    // 用 domcontentloaded 而不是 networkidle2：
    // 页面有轮询（解析进度）、SW 注册等持续网络活动时，
    // networkidle2 可能永远不满足。真正的就绪由后续 until(selector) 判断。
    await this.page.goto(url, Object.assign(
      { waitUntil: 'domcontentloaded', timeout: 30000 }, opts || {}));
    return this;
  }

  async reload() {
    await this.page.reload({ waitUntil: 'networkidle2' });
    return this;
  }

  async wait(ms) { await sleep(ms); return this; }

  /* 等到某个选择器出现/满足条件；超时返回 false 而不是抛错。
     arg 会透传给函数，用于「等待某个值变化」这类断言
     （如「卡片数超过上传前的数量」）。 */
  async until(selectorOrFn, timeout = 8000, interval = 120, arg) {
    const t0 = Date.now();
    while (Date.now() - t0 < timeout) {
      try {
        const v = typeof selectorOrFn === 'function'
          ? await this.page.evaluate(selectorOrFn, arg)
          : await this.page.evaluate((s) => !!document.querySelector(s), selectorOrFn);
        if (v) return v;
      } catch (e) { /* 页面可能正在导航 */ }
      await sleep(interval);
    }
    return false;
  }

  async click(sel, opts) {
    const el = await this.page.$(sel);
    if (!el) throw new Error(`点击失败：找不到 ${sel}`);
    await el.click(opts || {});
    return this;
  }

  /* 元素被遮挡时 mouse.click 会点错目标；用 evaluate 直接派发 click 更稳 */
  async clickJs(sel) {
    const ok = await this.page.evaluate((s) => {
      const el = document.querySelector(s);
      if (!el) return false;
      el.click();
      return true;
    }, sel);
    if (!ok) throw new Error(`点击失败：找不到 ${sel}`);
    return this;
  }

  async fill(sel, value) {
    const el = await this.page.$(sel);
    if (!el) throw new Error(`填写失败：找不到 ${sel}`);
    await el.click({ clickCount: 3 }).catch(() => {});
    await el.evaluate((n) => { n.value = ''; });
    await el.type(String(value), { delay: 12 });
    return this;
  }

  async text(sel) {
    return this.page.evaluate((s) => {
      const el = document.querySelector(s);
      return el ? (el.textContent || '').trim() : '';
    }, sel);
  }

  async count(sel) {
    return this.page.evaluate((s) => document.querySelectorAll(s).length, sel);
  }

  async visible(sel) {
    return this.page.evaluate((s) => {
      const el = document.querySelector(s);
      if (!el) return false;
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && cs.display !== 'none'
        && cs.visibility !== 'hidden' && !el.hidden;
    }, sel);
  }

  async attr(sel, name) {
    return this.page.evaluate(([s, n]) => {
      const el = document.querySelector(s);
      return el ? el.getAttribute(n) : null;
    }, [sel, name]);
  }

  async shot(tag) {
    const p = path.join(this.R.shotDir, tag.replace(/[^\w一-龥-]+/g, '_') + '.png');
    await this.page.screenshot({ path: p, fullPage: false });
    return p;
  }

  /* 断言失败时自动截图，把路径塞进 detail —— 文字描述定位太慢 */
  async checkWithShot(cond, name, detail) {
    if (cond) { this.R.ok(name); return true; }
    let shot = '';
    try { shot = await this.shot('FAIL_' + name); } catch (e) { /* ignore */ }
    this.R.bad(name, (detail || '') + (shot ? `\n[截图] ${shot}` : ''));
    return false;
  }

  /* 页面是否出现横向滚动条（手机端最忌讳） */
  async hasHScroll() {
    return this.page.evaluate(() =>
      document.documentElement.scrollWidth > window.innerWidth + 2);
  }

  /* 触摸目标过小检查：返回宽高都 < min 的元素摘要 */
  async smallTargets(min = 36) {
    return this.page.evaluate((m) => {
      const out = [];
      document.querySelectorAll('button, a.btn, .iconbtn, .icon-btn, [role=button]')
        .forEach((el) => {
          const b = el.getBoundingClientRect();
          const cs = getComputedStyle(el);
          if (!b.width || cs.display === 'none' || cs.visibility === 'hidden') return;
          if (b.height < m && b.width < m) {
            out.push({
              cls: (el.className || '').toString().slice(0, 30),
              txt: (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 16),
              w: Math.round(b.width), h: Math.round(b.height),
            });
          }
        });
      return out;
    }, min);
  }

  /* 输入框字号 < 16px 会让 iOS 聚焦时放大整页 */
  async smallInputs(min = 16) {
    return this.page.evaluate((m) => {
      const out = [];
      document.querySelectorAll('input, select, textarea').forEach((el) => {
        const b = el.getBoundingClientRect();
        if (!b.width) return;
        const fs = parseFloat(getComputedStyle(el).fontSize);
        if (fs < m) out.push({ tag: el.tagName, id: el.id || '', fs });
      });
      return out;
    }, min);
  }

  /* 登录（走真实表单，验证登录页本身可用） */
  async login(username, password, expectOk = true) {
    await this.goto('/login');
    await this.until('#username');
    await this.fill('#username', username);
    await this.fill('#pw', password);
    await this.clickJs('#btnLogin');
    if (expectOk) {
      const ok = await this.until(() => !location.pathname.startsWith('/login'), 12000);
      return ok;
    }
    // 期望失败：等错误提示出现
    return this.until(() => {
      const e = document.getElementById('loginErr');
      return e && (e.textContent || '').trim().length > 0;
    }, 8000);
  }

  /* 通过真实 API 播种数据（比走 UI 上传快且稳），返回 doc_id */
  async seedUpload(name, content, opts) {
    opts = opts || {};
    const r = await this.page.evaluate(async ([nm, ct, fm]) => {
      const prefix = document.documentElement.getAttribute('data-prefix') || '';
      const fd = new FormData();
      fd.append('files', new Blob([ct], { type: 'application/octet-stream' }), nm);
      fd.append('family', fm || '');
      const res = await fetch(prefix + '/api/upload', {
        method: 'POST', body: fd, credentials: 'same-origin',
      });
      const j = await res.json();
      const f = ((j.data || {}).files || [])[0] || {};
      return f.id || '';
    }, [name, content, opts.family || '']);
    return r;
  }
}

async function launch() {
  return puppeteer.launch({
    executablePath: CHROME,
    headless: 'new',
    // protocolTimeout：DevTools 协议单次调用的上限。
    // 必须**明显小于**用例集超时（180s），否则某个 evaluate 卡住时，
    // 用例集超时虽然能触发，但那条 pending 的 CDP 调用仍然挂着，
    // 后续 close 上下文 / 关闭浏览器都会一起阻塞 —— 整套测试永久挂死。
    // 60s 足够大页面（几百张卡片）跑完一次 evaluate。
    protocolTimeout: 60000,
    args: [
      '--no-sandbox', '--disable-dev-shm-usage',
      '--disable-gpu', '--font-render-hinting=none',
      // 禁用 Service Worker。
      // 踩过：页面注册了 sw.js 之后，PWA 的 install/activate 与缓存
      // 预取会让「网络空闲」这个条件长期不满足，goto(waitUntil:'networkidle2')
      // 一直挂到超时（实测卡 4 分钟没动静）。
      // 而且 SW 会把静态资源塞进 Cache Storage，导致测试读到旧版 JS ——
      // 测试必须看到磁盘上真实的文件，不能走缓存。
      '--disable-features=ServiceWorker',
      '--disable-background-networking',
      '--disable-component-update',
    ],
  });
}

const UA_DESKTOP = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
  + 'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';
const UA_MOBILE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
  + 'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1';

/* 每个用例集必须用独立的浏览器上下文。
 *
 * 踩过：同一个 browser 直接 newPage() 是**共享 Cookie 的**，
 * 于是 setup 阶段登录过管理员之后，后续用例集一访问 /login
 * 就被服务端 302 回首页（已登录），fill('#username') 找不到元素，
 * 5 个用例集全部「中断」。看起来像产品坏了，其实是测试隔离没做好。
 *
 * incognito 上下文之间 Cookie / localStorage 完全隔离，
 * 分享页「匿名访问」这类断言也只有这样才能测准。
 */
async function newContext(browser) {
  return browser.createBrowserContext();
}

async function newPage(browserOrCtx, opts) {
  opts = opts || {};
  // 传上下文 → 隔离 Cookie；传 browser → 共享 Cookie（仅 setup 用）
  const page = await browserOrCtx.newPage();
  if (opts.mobile) {
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2,
                             isMobile: true, hasTouch: true });
    await page.setUserAgent(UA_MOBILE);
  } else {
    await page.setViewport({ width: opts.width || 1440, height: opts.height || 900,
                             deviceScaleFactor: 1 });
    await page.setUserAgent(UA_DESKTOP);
  }
  page.setDefaultTimeout(15000);
  // 固定界面语言为简体中文：用例断言的是中文文案（如「我上传的」「合集」），
  // 浏览器默认 Accept-Language 是 en-US，会把界面切成英文。
  await page.setExtraHTTPHeaders({ 'Accept-Language': 'zh-CN,zh;q=0.9' });

  // 双保险：即使浏览器没拦住 SW 注册，也在页面脚本执行前把
  // navigator.serviceWorker.register 变成空函数。
  // 目的同上 —— 测试必须看到磁盘上的真实资源，不能走 SW 缓存。
  await page.evaluateOnNewDocument(() => {
    try {
      if (navigator.serviceWorker) {
        navigator.serviceWorker.register = () => Promise.resolve();
      }
    } catch (e) { /* ignore */ }
  });

  return page;
}

module.exports = {
  Report, Session, launch, newContext, newPage, sleep, UA_DESKTOP, UA_MOBILE,
};