/* UI 用例：系统管理页、分享页 */
'use strict';

exports.run = async function (s, R, ctx) {
  const { Session } = ctx;
  R.section('U10. 系统管理页');

  await s.goto('/admin');
  await s.wait(2000);
  const onAdmin = await s.page.evaluate(() => location.pathname.includes('/admin'));
  await s.checkWithShot(onAdmin, '管理员可进入系统管理页');

  if (!onAdmin) return;

  // 分页标签齐全
  const tabs = await s.page.evaluate(() =>
    Array.from(document.querySelectorAll('.adm-tab')).map(b => ({
      key: b.getAttribute('data-tab'), text: b.textContent.trim() })));
  const wantTabs = ['stats', 'docs', 'audit', 'shares', 'users', 'tokens', 'tags', 'trash'];
  const gotKeys = tabs.map(t => t.key);
  await s.checkWithShot(wantTabs.every(k => gotKeys.includes(k)),
    '管理页八个分页标签齐全', `实际 ${gotKeys.join(',')}`);

  // 统计页有卡片
  await s.wait(1200);
  const cards = await s.count('#statCards .adm-card');
  await s.checkWithShot(cards >= 4, '统计页渲染出概览卡片', `实际 ${cards}`);

  // 逐页切换，每页都要有内容而非白屏
  for (const t of ['docs', 'audit', 'shares', 'users', 'tokens', 'tags', 'trash']) {
    await s.page.evaluate((k) => {
      const b = document.querySelector(`.adm-tab[data-tab="${k}"]`);
      if (b) b.click();
    }, t);
    await s.wait(1500);
    const panelShown = await s.page.evaluate((k) => {
      const p = document.getElementById('panel-' + k);
      return p && !p.hidden;
    }, t);
    // 各分页的容器不统一：文档/审计/分享/令牌/回收站是表格行，
    // 用户是 .adm-usercard 卡片，统计是 .adm-card，标签是表格行。
    // 只数 tbody tr 会把「用户」误判成空（实际有 2 张卡片）。
    const rows = await s.page.evaluate((k) => {
      const p = document.getElementById('panel-' + k);
      if (!p) return -1;
      return p.querySelectorAll(
        'tbody tr, .adm-card, .adm-usercard, .adm-bar-row'
      ).length;
    }, t);
    await s.checkWithShot(panelShown, `切到「${t}」分页`);
    await s.checkWithShot(rows > 0, `「${t}」分页有内容`,
      `实际 ${rows} 行/卡片`);
  }

  // 专题分页：列表里「编辑」是 button、「打开」是 a —— 两者高度必须一致
  // （<a> 默认 inline，height 不生效 → 之前一高一矮、基线也不齐）
  await s.page.evaluate(() => {
    const b = document.querySelector('.adm-tab[data-tab="families"]');
    if (b) b.click();
  });
  await s.wait(1600);
  const famBtns = await s.page.evaluate(() => {
    const cells = Array.from(document.querySelectorAll('#famRows .col-act .adm-btn'));
    return cells.map(el => {
      const r = el.getBoundingClientRect();
      return { tag: el.tagName, h: Math.round(r.height), top: Math.round(r.top) };
    });
  });
  if (famBtns.length >= 2) {
    const heights = famBtns.map(b => b.h);
    const sameH = new Set(heights).size === 1;
    await s.checkWithShot(sameH, '专题列表操作按钮高度一致',
      JSON.stringify(heights));
    // 同一行里两个按钮的 top 相同 = 垂直居中对齐
    const row0 = famBtns.slice(0, 2).map(b => b.top);
    await s.checkWithShot(row0[0] === row0[1], '同一行按钮对齐',
      JSON.stringify(row0));
  } else {
    await s.R.ok('专题列表无操作按钮（跳过对齐检查）');
  }

  // 文档分页：筛选生效
  await s.page.evaluate(() => {
    const b = document.querySelector('.adm-tab[data-tab="docs"]');
    if (b) b.click();
  });
  await s.wait(1500);
  const docRows = await s.count('#docRows tr');
  await s.checkWithShot(docRows > 0, '文档分页列出文档', `实际 ${docRows} 行`);

  // 令牌分页：默认令牌显示「重置」而不是假的停用/吊销
  await s.page.evaluate(() => {
    const b = document.querySelector('.adm-tab[data-tab="tokens"]');
    if (b) b.click();
  });
  await s.wait(1800);
  const tokenInfo = await s.page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('#tokenRows tr'));
    return rows.map(tr => ({
      text: tr.textContent.replace(/\s+/g, ' ').trim().slice(0, 60),
      hasReset: !!tr.querySelector('[data-trotate]'),
      hasFakeToggle: !!tr.querySelector('[data-ttoggle]'),
      autoTag: !!tr.querySelector('.adm-tag-auto'),
    }));
  });
  const def = tokenInfo.find(t => /默认令牌/.test(t.text));
  if (def) {
    await s.checkWithShot(def.hasReset && !def.hasFakeToggle,
      '默认令牌只给「重置」不给假的停用/吊销',
      `实际 ${JSON.stringify(def)}`);
    await s.checkWithShot(def.autoTag, '默认令牌带「自动」标记');
  } else {
    await s.R.ok('令牌分页暂无默认令牌（跳过）');
  }

  // 回收站空态高度（之前塌成 0）
  await s.page.evaluate(() => {
    const b = document.querySelector('.adm-tab[data-tab="trash"]');
    if (b) b.click();
  });
  await s.wait(1600);
  const emptyBox = await s.page.evaluate(() => {
    const td = document.querySelector('#trashRows td.adm-empty');
    if (!td) return { found: false };
    const r = td.getBoundingClientRect();
    return { found: true, h: Math.round(r.height) };
  });
  if (emptyBox.found) {
    await s.checkWithShot(emptyBox.h >= 60, '回收站空态有正常高度',
      `实际 ${emptyBox.h}px（曾塌成 0）`);
  } else {
    await s.R.ok('回收站非空（跳过空态高度检查）');
  }

  // 手机端列表应无翻页按钮
  R.section('U11. 分享页（落地页 + 在线浏览）');

  const tok = ctx.seed.shareToken;
  if (!tok) {
    await s.R.bad('缺少分享 token（跳过分享页测试）');
    return;
  }

  const sp = new Session(await ctx.newPage(), ctx.base, R);
  await sp.goto('/s/' + tok);
  const landReady = await sp.until('#sTitle', 12000);
  await sp.checkWithShot(!!landReady, '分享落地页可打开');

  await sp.wait(1200);
  const sTitle = await sp.text('#sTitle');
  await sp.checkWithShot(sTitle.length > 0 && !/加载中/.test(sTitle),
    '分享页显示文档标题', `实际 ${JSON.stringify(sTitle)}`);
  await sp.checkWithShot(/\.[A-Za-z0-9]{1,5}$/.test(sTitle),
    '分享页标题带扩展名', `实际 ${JSON.stringify(sTitle)}`);

  // 有密码时应有密码框 + 两个按钮
  const hasPw = await sp.count('#pw');
  await sp.checkWithShot(hasPw === 1, '带密码分享显示密码输入框');
  const btnView = await sp.count('#btnView');
  const btnDl = await sp.count('#btn');
  await sp.checkWithShot(btnView === 1 && btnDl === 1,
    '分享页有「下载」与「在线浏览」两个按钮',
    `下载=${btnDl} 浏览=${btnView}`);

  // 不输密码点在线浏览 → 提示
  if (hasPw === 1) {
    await sp.clickJs('#btnView');
    const needPw = await sp.until(() => {
      const m = document.getElementById('sMsg');
      return m && (m.textContent || '').trim().length > 0;
    }, 6000);
    await sp.checkWithShot(needPw, '未输密码点在线浏览给出提示');
  }

  // 输对密码 → 在线浏览能进阅读页（这是之前报的 bug）
  await sp.fill('#pw', ctx.seed.sharePassword);
  await sp.clickJs('#btnView');
  const navOk = await sp.until(() => location.pathname.includes('/view'), 15000);
  await sp.checkWithShot(navOk, '输对密码后进入在线阅读页',
    `实际 ${await sp.page.evaluate(() => location.pathname)}`);

  if (navOk) {
    await sp.wait(3000);
    const readerUp = await sp.page.evaluate(() => !!document.getElementById('rdPaper'));
    await sp.checkWithShot(readerUp, '在线阅读页渲染出阅读器');
    const contentLen = await sp.page.evaluate(() => {
      const p = document.getElementById('rdPaper');
      if (!p) return 0;
      const txt = (p.textContent || '').trim().length;
      const frame = p.querySelector('iframe');
      return txt + (frame ? 1000 : 0);   // HTML 文档正文在 iframe 里，取不到文本
    });
    await sp.checkWithShot(contentLen > 20, '在线阅读有实际内容',
      `实际 ${contentLen}`);
  }
};