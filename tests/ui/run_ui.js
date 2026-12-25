#!/usr/bin/env node
/* UI 全功能自测：跑全部 UI 用例集，输出报告。
 *
 * 用法：
 *   node tests/ui/run_ui.js                      # 默认 http://127.0.0.1:7055
 *   BASE=http://127.0.0.1:7020 node tests/ui/run_ui.js
 *   JSON=report.json node tests/ui/run_ui.js     # 同时导出 JSON
 *   ONLY=mobile node tests/ui/run_ui.js          # 只跑某组
 *
 * 前置：干净实例（tests/lab.sh 会顺带跑本脚本）。
 * 本脚本自己注册管理员、播种文档，所以必须跑在空库上。
 *
 * 与接口测试（run_all.py）的分工：
 *   run_all.py 证明「后端逻辑对」
 *   run_ui.js  证明「人点得动」—— 选择器、事件绑定、CSS 遮挡、
 *              手机端尺寸、错误提示，这些接口全绿也测不出来
 */
'use strict';

const fs = require('fs');
const path = require('path');
const H = require('./harness');

const BASE = (process.env.BASE || 'http://127.0.0.1:7055').replace(/\/$/, '');
const SHOT_DIR = process.env.SHOT_DIR || '/tmp/ui-shots';
const PREFIX = process.env.PREFIX || '';   // 子路径部署时用

const ADMIN_USER = '13800000001';
const NORMAL_USER = '13800000002';
const PW = 'UiTest1234!';
const SHARE_PW = 'ui-share-7788';

const SUITES = [
  ['登录与注册', 'auth', []],
  ['书架与上传', 'shelf', []],
  ['搜索与阅读器', 'search_reader', []],
  ['管理与分享', 'admin_share', []],
  ['桌面端外壳与热榜', 'desktop_chrome', []],
  ['手机端', 'mobile', ['mobile']],
];

/* 最小合法 PDF（手写结构，不依赖库） */
const MIN_PDF = Buffer.from(
  '%PDF-1.4\n'
  + '1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
  + '2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n'
  + '3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R'
  + '/Resources<</Font<</F1 5 0 R>>>>>>endobj\n'
  + '4 0 obj<</Length 60>>stream\n'
  + 'BT /F1 18 Tf 20 100 Td (Hello All Docs UI Test) Tj ET\n'
  + 'endstream endobj\n'
  + '5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n'
  + 'trailer<</Root 1 0 R>>\n%%EOF\n', 'binary');

/* 3 页 PDF：全屏演示的滑动翻页用例需要「真的能翻」，1 页的种子翻不动 */
function multiPagePdf(n) {
  const objs = ['<</Type/Catalog/Pages 2 0 R>>'];
  const kids = [];
  for (let i = 0; i < n; i++) kids.push((3 + i) + ' 0 R');
  objs.push('<</Type/Pages/Kids[' + kids.join(' ') + ']/Count ' + n + '>>');
  for (let i = 0; i < n; i++) {
    objs.push('<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents ' +
      (3 + n + i) + ' 0 R/Resources<</Font<</F1 ' + (3 + 2 * n) + ' 0 R>>>>>>');
  }
  for (let i = 0; i < n; i++) {
    const text = 'BT /F1 16 Tf 30 100 Td (Page ' + (i + 1) + ') Tj ET';
    objs.push('<</Length ' + text.length + '>>stream\n' + text + '\nendstream');
  }
  objs.push('<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>');
  let out = '%PDF-1.4\n';
  objs.forEach((o, i) => { out += (i + 1) + ' 0 obj' + o + 'endobj\n'; });
  out += 'trailer<</Root 1 0 R>>\n%%EOF\n';
  return Buffer.from(out, 'binary');
}
const MULTI_PDF = multiPagePdf(3);

const MD_DOC = [
  '# UI 测试用 Markdown 文档',
  '',
  '这是一份用于界面测试的文档，包含足够的中文内容以便验证渲染。',
  '',
  '## 第二节',
  '',
  '- 列表项甲',
  '- 列表项乙',
  '',
  '正文里出现关键词「界面测试」用于检索验证。',
].join('\n');

const TXT_DOC = '这是一份纯文本界面测试文档，用于验证阅读器的重排渲染与检索。';

const HTML_DOC = [
  '<!DOCTYPE html><html><head><meta charset="utf-8"><title>UI</title>',
  '<style>body{font-family:sans-serif;padding:20px}h1{color:#a8322a}</style>',
  '</head><body><h1>界面测试网页</h1><p>这是 HTML 文档的正文内容。</p>',
  '</body></html>',
].join('');

async function main() {
  console.log('='.repeat(78));
  console.log('全文档 v2 · UI 全功能自测');
  console.log('='.repeat(78));
  console.log(`目标：${BASE}`);
  console.log(`时间：${new Date().toLocaleString('zh-CN', { hour12: false })}`);

  process.env.UI_LOG = process.env.UI_LOG || '/tmp/ui-run.log';
  const R = new H.Report();
  R.logFile = process.env.UI_LOG;
  const browser = await H.launch();
  // 默认 protocolTimeout 对大页面上的 evaluate 偏紧，
  // 个别用例会抛 Runtime.callFunctionOn timed out（不是产品问题）
  try { browser.on; } catch (e) {}
  const seed = {};
  const cred = { adm: { user: ADMIN_USER, pass: PW },
                 usr: { user: NORMAL_USER, pass: PW } };

  /* ctx 提供给各用例集：新建页面、登录、播种 */
  // 每个新页面都开一个独立的浏览器上下文（Cookie 隔离）。
  // 用例里会频繁 newPage() 造「另一个用户/匿名访客」，
  // 共享上下文会导致它们带着管理员的登录态。
  //
  // 【必须记账】每个 context 都记下来，用例集结束时统一关掉。
  // 踩过：只开不关 → auth 用例集开了 5 个上下文，Chrome 在创建
  // 第 6 个时直接卡住（进程 S 状态、无 CPU、日志停在上一行），
  // 整套测试无限挂起。浏览器上下文相当于一个独立 incognito profile，
  // 每个都带一份缓存和渲染进程，不是免费的。
  let extraCtxs = [];
  const ctx = {
    base: BASE,
    cred,
    seed,
    Session: H.Session,
    async newPage() {
      const c = await H.newContext(browser);
      extraCtxs.push(c);
      return H.newPage(c, {});
    },
    async newMobilePage() {
      const c = await H.newContext(browser);
      extraCtxs.push(c);
      return H.newPage(c, { mobile: true });
    },
    // 用例集结束时由 run_ui 调用，清掉本轮开出来的所有额外上下文
    async closeExtras() {
      const list = extraCtxs;
      extraCtxs = [];
      for (const c of list) {
        try { await c.close(); } catch (e) { /* 已关闭 */ }
      }
    },
  };

  try {
    /* ---------- 准备：注册 + 播种 ---------- */
    R.section('U0. 环境准备');
    const setupCtx = await H.newContext(browser);   // setup 独立上下文，不污染用例
    const adminPage = await H.newPage(setupCtx, {});
    const setup = new H.Session(adminPage, BASE, R);
    await setup.goto('/register');
    const regReady = await setup.until('#regForm', 15000);
    if (!regReady) {
      R.bad('注册页不可用，无法准备测试账号');
      throw new Error('setup failed');
    }
    await setup.fill('#username', ADMIN_USER);
    await setup.fill('#nickname', 'UI 管理员');
    await setup.fill('#pw', PW);
    await setup.fill('#pw2', PW);
    await setup.clickJs('#btnReg');
    const registered = await setup.until(() => !location.pathname.includes('/register'), 15000);
    R.check(registered, '首个账号注册成功（管理员）');

    // 第二个普通用户（走 API，界面注册已在 auth 用例里单独验）
    const mkUser = await adminPage.evaluate(async ([u, p]) => {
      const r = await fetch('/api/users', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ username: u, password: p, role: 'user', nickname: 'UI 普通用户' }),
      });
      return r.status;
    }, [NORMAL_USER, PW]);
    R.eq(mkUser, 200, '创建普通用户');

    // 播种文档（走真实上传接口，比 UI 点上传快且稳）
    await setup.goto('/');
    await setup.wait(1200);

    // 注意：函数名不能叫 seed —— 会遮蔽上面的 const seed = {} 对象，
    // 于是 seed.mdId = ... 赋给函数对象，ctx.seed 永远是空，
    // 所有依赖播种文档的用例（阅读器/分享/手机端）全部「缺少文档」。
    // 2026-12-22 实测踩到，5 个用例集因此失败。
    async function seedDoc(name, content, family) {
      return setup.seedUpload(name, content, { family: family || 'UI测试' });
    }

    seed.mdId = await seedDoc('UI测试文档.md', MD_DOC);
    seed.txtId = await seedDoc('UI测试文本.txt', TXT_DOC);
    seed.htmlId = await seedDoc('UI测试网页.html', HTML_DOC);
    seed.pdfId = await adminPage.evaluate(async (arr) => {
      const bytes = new Uint8Array(arr);
      const fd = new FormData();
      fd.append('files', new Blob([bytes], { type: 'application/pdf' }), 'UI测试文档.pdf');
      fd.append('family', 'UI测试');
      const r = await fetch('/api/upload', { method: 'POST', body: fd, credentials: 'same-origin' });
      const j = await r.json();
      return (((j.data || {}).files || [])[0] || {}).id || '';
    }, Array.from(MIN_PDF));

    seed.pdfMultiId = await adminPage.evaluate(async (arr) => {
      const bytes = new Uint8Array(arr);
      const fd = new FormData();
      fd.append('files', new Blob([bytes], { type: 'application/pdf' }), 'UI测试多页.pdf');
      fd.append('family', 'UI测试');
      const r = await fetch('/api/upload', { method: 'POST', body: fd, credentials: 'same-origin' });
      const j = await r.json();
      return (((j.data || {}).files || [])[0] || {}).id || '';
    }, Array.from(MULTI_PDF));

    R.check(!!seed.mdId, '播种 Markdown 文档');
    R.check(!!seed.txtId, '播种纯文本文档');
    R.check(!!seed.htmlId, '播种 HTML 文档');
    R.check(!!seed.pdfId, '播种 PDF 文档');
    R.check(!!seed.pdfMultiId, '播种多页 PDF（滑动翻页用例用）');

    // 等全部解析完成（最多 90 秒）
    const ids = [seed.mdId, seed.txtId, seed.htmlId, seed.pdfId, seed.pdfMultiId,
      seed.familySeedDocId].filter(Boolean);
    const allReady = await setup.until(async (list) => {
      const r = await fetch('/api/doc-status?ids=' + list.join(','), { credentials: 'same-origin' });
      const j = await r.json();
      const items = (j.data || {}).items || [];
      return items.length === list.length && items.every(x => x.done);
    }, 90000, 800, ids);
    R.check(!!allReady, '全部播种文档解析完成');

    // 造一个带密码的分享（给分享页用例用）
    seed.shareToken = await adminPage.evaluate(async ([docId, pw]) => {
      const r = await fetch('/api/doc/' + docId + '/share', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ days: 7, password: pw }),
      });
      const j = await r.json();
      return ((j.data || {}).token) || '';
    }, [seed.mdId, SHARE_PW]);
    seed.sharePassword = SHARE_PW;
    R.check(!!seed.shareToken, '创建带密码分享（供分享页用例）');

    // 再造一个「专题分享」：落地页要能和文档分享对比样式（同宽、都有分享人行）
    // 专题分享要有真实专题 + 至少一份文档：建一个专用的，避免动到通用种子
    // （把 UI测试 的文档挪走会影响别的用例的分组断言）。
    // ⚠️ 内容必须唯一：和已播种的 TXT_DOC 相同会被当重复文件返回旧文档 id，
    // 那份不在新专题里 → 专题分享创建失败（400 该专题下没有文档）。
    // 2026-12-23 实测踩到。
    const UNIQUE_TXT = '专题落地页样式测试文档 ' + Date.now();
    const famSeed = await adminPage.evaluate(async (txt) => {
      const f = await fetch('/api/families', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin', body: JSON.stringify({ name: '落地页样式测试' }),
      });
      const fj = await f.json();
      const fid = ((fj.data || {}).id) || '';
      if (!fid) return { fid: '', docId: '' };
      const fd = new FormData();
      fd.append('files', new Blob([txt], { type: 'text/plain' }), '落地页样式测试.txt');
      fd.append('family_id', fid);
      const r = await fetch('/api/upload', { method: 'POST', body: fd, credentials: 'same-origin' });
      const j = await r.json();
      return { fid: fid, docId: (((j.data || {}).files || [])[0] || {}).id || '' };
    }, UNIQUE_TXT);
    seed.familySeedId = famSeed.fid;
    seed.familySeedDocId = famSeed.docId;
    R.check(!!famSeed.fid && !!famSeed.docId, '预置专题分享用的专题与文档');

    seed.familyShareToken = await adminPage.evaluate(async (fidDoc) => {
      const r = await fetch('/api/doc/' + fidDoc[1] + '/share', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ scope: 'family', family_id: fidDoc[0], days: 7 }),
      });
      const j = await r.json();
      return ((j.data || {}).token) || '';
    }, [famSeed.fid, famSeed.docId]);
    R.check(!!seed.familyShareToken, '创建专题分享（供落地页样式对比）');

    await ctx.closeExtras();
    await setupCtx.close();

    /* ---------- 跑各用例集 ---------- */
    const only = (process.env.ONLY || '').trim();
    for (const [label, mod, flags] of SUITES) {
      if (only && !mod.includes(only) && !label.includes(only)) continue;
      let suite;
      try {
        suite = require('./suites/' + mod);
      } catch (e) {
        R.section(label);
        R.bad(`加载用例集 ${mod}`, `${e.name}: ${e.message}`);
        continue;
      }
      const suiteCtx = await H.newContext(browser);
      const page = await H.newPage(suiteCtx, flags.includes('mobile') ? { mobile: true } : {});
      const sess = new H.Session(page, BASE, R);
      const SUITE_TIMEOUT = Number(process.env.SUITE_TIMEOUT || 180000);   // 3 分钟
      const started = Date.now();
      try {
        const loggedIn = await sess.login(ADMIN_USER, PW);
        if (!loggedIn) throw new Error('登录失败，无法开始该用例集');
        // 硬超时：puppeteer 某些等待（元素永不出现、页面卡死）不会自己结束，
        // 会让整套测试无限挂住。超时就判该用例集失败，继续跑下一个。
        await Promise.race([
          suite.run(sess, R, ctx),
          new Promise((_, rej) => setTimeout(
            () => rej(new Error(`用例集超时（>${SUITE_TIMEOUT / 1000}s，可能卡在某个等待上）`)),
            SUITE_TIMEOUT)),
        ]);
        // 用例集可以额外导出一个补充段（auth 的「我的」路由用例独立成段，
        // 但复用同一个会话与页面，免得再登录一次）
        if (typeof suite.runMeRoutes === 'function') {
          await Promise.race([
            suite.runMeRoutes(sess, R, ctx),
            new Promise((_, rej) => setTimeout(
              () => rej(new Error('我的路由用例超时')), SUITE_TIMEOUT)),
          ]);
        }
      } catch (e) {
        R.section(label);
        R.bad(`用例集 ${mod} 中断`,
          `${e.name}: ${e.message}\n`
          + `耗时 ${((Date.now() - started) / 1000).toFixed(0)}s\n`
          + (e.stack || '').split('\n').slice(1, 5).join('\n'));
        try { await sess.shot('CRASH_' + mod); } catch (_) { /* ignore */ }
      } finally {
        // 先关本轮用例自己开的那些（可能十几个），再关主上下文。
        // 顺序反了会把「还被引用」的上下文一起带走，close 抛错不影响结果。
        await ctx.closeExtras();
        // 关上下文会连带关掉里面所有页面，并清掉它的 Cookie 仓库
        await suiteCtx.close().catch(() => {});
      }
    }
  } catch (e) {
    console.error('\n[致命] ' + e.message);
  } finally {
    await browser.close().catch(() => {});
  }

  const report = R.summary();
  console.log(report);
  console.log(`截图目录：${SHOT_DIR}`);

  const jsonOut = process.env.JSON;
  if (jsonOut) {
    fs.writeFileSync(path.resolve(jsonOut), JSON.stringify({
      base: BASE,
      when: new Date().toISOString(),
      total: R.total,
      passed: R.passed,
      failed: R.failed.length,
      domains: R.byDomain(),
      failures: R.failed.map(x => ({ domain: x.domain, name: x.name, detail: x.detail })),
    }, null, 2), 'utf8');
    console.log(`JSON 报告：${path.resolve(jsonOut)}`);
  }

  process.exit(R.failed.length ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(2);
});