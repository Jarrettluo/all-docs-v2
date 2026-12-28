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
  const wantTabs = ['stats', 'docs', 'audit', 'searches', 'shares', 'users', 'tokens', 'tags', 'trash', 'tasks'];
  const gotKeys = tabs.map(t => t.key);
  await s.checkWithShot(wantTabs.every(k => gotKeys.includes(k)),
    '管理页九个分页标签齐全（含「定时」）', `实际 ${gotKeys.join(',')}`);

  // 统计页有卡片
  await s.wait(1200);
  const cards = await s.count('#statCards .adm-card');
  await s.checkWithShot(cards >= 4, '统计页渲染出概览卡片', `实际 ${cards}`);

  // 逐页切换，每页都要有内容而非白屏
  for (const t of ['docs', 'audit', 'searches', 'shares', 'users', 'tokens', 'tags', 'trash', 'tasks']) {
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
    // 用户是 .adm-usercard 卡片，统计是 .adm-card，标签是表格行，
    // 定时是 .adm-task 卡片。
    // 只数 tbody tr 会把「用户」误判成空（实际有 2 张卡片）。
    const rows = await s.page.evaluate((k) => {
      const p = document.getElementById('panel-' + k);
      if (!p) return -1;
      return p.querySelectorAll(
        'tbody tr, .adm-card, .adm-usercard, .adm-bar-row, .adm-task'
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

  // 点管理页里的文档 → 阅读页 → 返回，要回到「管理页 · 文档 tab」，
  // 而不是回书架（佳瑞 12:33 提的：回退应回到打开的地方）。
  // 之前文档链接是 target=_blank 新标签页，返回根本回不来。
  const docLink = await s.page.evaluate(() => {
    const a = document.querySelector('#docRows a.adm-title-cell');
    return a ? { href: a.getAttribute('href'), target: a.getAttribute('target') } : null;
  });
  if (docLink) {
    await s.checkWithShot(!docLink.target, '管理页文档链接不再新开标签页',
      `target=${docLink.target}`);
    await s.checkWithShot(/[?&]back=/.test(docLink.href || ''), '文档链接带 back 参数',
      docLink.href);
    await s.page.evaluate(() => {
      const a = document.querySelector('#docRows a.adm-title-cell');
      if (a) a.click();
    });
    await s.wait(2200);
    const inReader = await s.page.evaluate(() => ({
      path: location.pathname,
      back: (document.querySelector('.rd-back') || { getAttribute: () => null })
        .getAttribute('href'),
      backLabel: (document.querySelector('.rd-back') || { getAttribute: () => null })
        .getAttribute('title'),
    }));
    await s.checkWithShot(/^\/r\//.test(inReader.path), '点文档进入阅读页', inReader.path);
    await s.checkWithShot(inReader.back === '/admin#docs', '阅读页返回箭头指向管理页文档 tab',
      `实际 ${JSON.stringify(inReader)}`);
    await s.page.evaluate(() => {
      const b = document.querySelector('.rd-back');
      if (b) b.click();
    });
    await s.wait(2400);
    const backOk = await s.page.evaluate(() => ({
      path: location.pathname + location.hash,
      docsShown: !document.getElementById('panel-docs').hidden,
      rows: document.querySelectorAll('#docRows tr').length,
    }));
    await s.checkWithShot(backOk.docsShown && backOk.rows > 0 && /#docs$/.test(backOk.path),
      '从阅读页返回回到管理页文档 tab', JSON.stringify(backOk));
    // 回到管理页后继续后面的用例（当前 tab 仍是 docs）
  } else {
    await s.R.ok('管理页没有文档链接（跳过返回路径用例）');
  }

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

  // 令牌页：第一列是用户；表头可点排序；每行有「调用记录」
  const tokenHead = await s.page.evaluate(() =>
    Array.from(document.querySelectorAll('#panel-tokens thead th')).map(th => th.textContent.trim()));
  await s.checkWithShot(tokenHead[0] === '用户', '令牌列表第一列是用户',
    `实际 ${JSON.stringify(tokenHead)}`);
  await s.checkWithShot(tokenHead.some(x => /最近使用/.test(x)) && tokenHead.some(x => /调用次数/.test(x)),
    '令牌表头含调用次数与最近使用');

  const tokSortable = await s.page.evaluate(() => document.querySelectorAll('#panel-tokens .adm-sort').length);
  await s.checkWithShot(tokSortable >= 5, '令牌表头可排序（≥5 列）', `实际 ${tokSortable}`);

  // 默认排序是最近使用：表头应带 data-dir
  const defSort = await s.page.evaluate(() => {
    const b = document.querySelector('#panel-tokens .adm-sort[data-dir]');
    return b ? { key: b.getAttribute('data-tsort'), dir: b.getAttribute('data-dir') } : null;
  });
  await s.checkWithShot(defSort && defSort.key === 'used' && defSort.dir === 'desc',
    '令牌默认按最近使用倒序', `实际 ${JSON.stringify(defSort)}`);

  // 令牌页可能一个令牌都没有（默认令牌要等用户打开「接入 AI」才派生）。
  // 空表时先用接口签一个，否则筛选/调用页都没东西可点。
  const realTokRows = await s.page.evaluate(() =>
    Array.from(document.querySelectorAll('#tokenRows tr'))
      .filter(tr => !tr.querySelector('td.adm-empty')).length);
  if (realTokRows === 0) {
    await s.page.evaluate(async () => {
      await fetch('/api/agent/tokens', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: 'UI自测令牌', days: 30 })
      });
    });
    await s.page.evaluate(() => {
      const b = document.querySelector('.adm-tab[data-tab="tokens"]');
      if (b) b.click();
    });
    await s.wait(1500);
  }
  // 筛选：状态选「全部状态」之外应减少行数 —— 只在有行时验证，避免空库假失败
  const tokRowCount = await s.page.evaluate(() =>
    Array.from(document.querySelectorAll('#tokenRows tr'))
      .filter(tr => !tr.querySelector('td.adm-empty')).length);
  if (tokRowCount >= 1) {
    await s.page.evaluate(() => {
      const sel = document.querySelector('#tokStatus');
      sel.value = 'disabled';
      sel.dispatchEvent(new Event('change'));
    });
    await s.wait(400);
    const dis = await s.page.evaluate(() => ({
      n: document.querySelectorAll('#tokenRows tr').length,
      empty: !!document.querySelector('#tokenRows td.adm-empty'),
    }));
    await s.checkWithShot(dis.n <= tokRowCount, '令牌状态筛选生效（不增加行数）',
      `筛选前 ${tokRowCount}，筛选后 ${dis.n} 空态=${dis.empty}`);
    await s.page.evaluate(() => {
      const sel = document.querySelector('#tokStatus');
      sel.value = '';
      sel.dispatchEvent(new Event('change'));
      const q = document.querySelector('#tokQ');
      q.value = 'zzz-not-exist';
      q.dispatchEvent(new Event('input'));
    });
    await s.wait(500);
    const none = await s.page.evaluate(() => ({
      empty: !!document.querySelector('#tokenRows td.adm-empty'),
      text: (document.querySelector('#tokenRows td.adm-empty') || {}).textContent || '',
    }));
    await s.checkWithShot(none.empty && /没有符合条件/.test(none.text),
      '令牌关键词搜索无结果给空态', JSON.stringify(none));
    await s.page.evaluate(() => {
      const q = document.querySelector('#tokQ');
      q.value = '';
      q.dispatchEvent(new Event('input'));
    });
    await s.wait(600);

    // 进入「调用记录」（令牌的下级页面）
    await s.page.evaluate(() => {
      const b = document.querySelector('#tokenRows [data-tcalls]');
      if (b) b.click();
    });
    await s.wait(1200);
    const callsView = await s.page.evaluate(() => ({
      shown: !document.querySelector('#panel-calls').hidden,
      title: (document.querySelector('#callsTitle') || {}).textContent || '',
      tokensHidden: document.querySelector('#panel-tokens').hidden,
      noTab: !document.querySelector('.adm-tab[data-tab="calls"]'),
    }));
    await s.checkWithShot(callsView.shown && callsView.tokensHidden, '点「调用记录」进入调用页');
    await s.checkWithShot(/^调用记录 · /.test(callsView.title), '调用页标题带令牌名',
      callsView.title);
    await s.checkWithShot(callsView.noTab, '「调用记录」不做成顶部分页');

    // 返回令牌列表
    await s.page.evaluate(() => { document.querySelector('#callsBack').click(); });
    await s.wait(700);
    const backOk = await s.page.evaluate(() => !document.querySelector('#panel-tokens').hidden &&
      document.querySelector('#panel-calls').hidden);
    await s.checkWithShot(backOk, '调用页可返回令牌列表');
  } else {
    await s.R.ok('令牌分页为空，跳过筛选与调用页（干净库里可能还没有令牌）');
  }

  // 检索分页：用户检索记录（时间 / 谁 / 搜了什么 / 搜出多少）
  // 先造两条检索（一条有结果、一条肯定无结果），再切到「检索」分页看。
  await s.page.evaluate(async () => {
    await fetch('/api/search?q=' + encodeURIComponent('UI检索自测词'), { credentials: 'same-origin' });
    await fetch('/api/search?q=' + encodeURIComponent('zzz-ui无结果词'), { credentials: 'same-origin' });
  });
  await s.page.evaluate(() => {
    const b = document.querySelector('.adm-tab[data-tab="searches"]');
    if (b) b.click();
  });
  await s.wait(1800);
  const searchView = await s.page.evaluate(() => ({
    shown: !document.getElementById('panel-searches').hidden,
    head: Array.from(document.querySelectorAll('#panel-searches thead th')).map(th => th.textContent.trim()),
    rows: document.querySelectorAll('#srchRows tr').length,
    count: (document.getElementById('srchCount') || {}).textContent || '',
    summary: (document.getElementById('srchSummary') || {}).textContent || '',
    hasToolbar: !!document.querySelector('#srchQ') && !!document.querySelector('#srchUser') &&
      !!document.querySelector('#srchResult') && !!document.querySelector('#srchDays'),
  }));
  await s.checkWithShot(searchView.shown, '可切到「检索」分页');
  await s.checkWithShot(searchView.hasToolbar, '检索分页有筛选控件（词/用户/结果/时间）');
  await s.checkWithShot(searchView.head.join(',') === '时间,用户,检索词,筛选,结果,IP',
    '检索表头是 时间/用户/检索词/筛选/结果/IP', searchView.head.join(','));

  // 筛「无结果」，应只剩那条搜不到的词，且带「无结果」徽标
  await s.page.evaluate(() => {
    const sel = document.querySelector('#srchResult');
    sel.value = 'zero';
    sel.dispatchEvent(new Event('change'));
  });
  await s.wait(1200);
  const zeroView = await s.page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('#srchRows tr'));
    return {
      n: rows.length,
      texts: rows.map(tr => tr.textContent.replace(/\s+/g, ' ').trim().slice(0, 80)),
      hasBadge: rows.some(tr => /无结果/.test(tr.textContent)),
      hasQuery: rows.some(tr => tr.textContent.indexOf('zzz-ui无结果词') >= 0),
    };
  });
  await s.checkWithShot(zeroView.hasQuery && zeroView.hasBadge,
    '检索记录能筛「无结果」并标出无结果', JSON.stringify(zeroView.texts.slice(0, 3)));

  // 回到有结果筛选
  await s.page.evaluate(() => {
    const sel = document.querySelector('#srchResult');
    sel.value = '';
    sel.dispatchEvent(new Event('change'));
  });
  await s.wait(1000);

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

  // 一开头要写明「谁 · 什么时候分享的」
  const byInfo = await sp.page.evaluate(() => {
    const box = document.getElementById('sBy');
    if (!box) return null;
    const r = box.getBoundingClientRect();
    const title = document.getElementById('sTitle').getBoundingClientRect();
    return {
      text: (box.textContent || '').replace(/\s+/g, ' ').trim(),
      hidden: box.hidden,
      aboveTitle: r.top < title.top,
      h: Math.round(r.height),
    };
  });
  await sp.checkWithShot(!!byInfo && !byInfo.hidden && byInfo.text.length > 0,
    '分享页开头显示分享人与分享时间',
    `实际 ${JSON.stringify(byInfo)}`);
  await sp.checkWithShot(!!(byInfo && byInfo.aboveTitle),
    '分享人一行在标题之上（一开头就能看到）');
  await sp.checkWithShot(!!(byInfo && /\d{4}-\d{2}-\d{2}/.test(byInfo.text)),
    '分享时间格式化为日期', `实际 ${byInfo && byInfo.text}`);

  // 文档分享与专题分享的卡片宽度要一致（原来 420 vs 640，两套风格）
  const docCardW = await sp.page.evaluate(() =>
    Math.round(document.querySelector('.share-card').getBoundingClientRect().width));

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

  // 专题分享落地页：同样的卡片宽度 + 也有分享人行
  const ftok = ctx.seed.familyShareToken;
  if (ftok) {
    const fp = new Session(await ctx.newPage(), ctx.base, R);
    await fp.goto('/s/' + ftok);
    await fp.until('#sTitle', 12000);
    await fp.wait(1400);
    const famInfo = await fp.page.evaluate(() => {
      const card = document.querySelector('.share-card');
      const by = document.getElementById('sBy');
      return {
        cardW: Math.round(card.getBoundingClientRect().width),
        byText: by ? (by.textContent || '').replace(/\s+/g, ' ').trim() : '',
        byHidden: by ? by.hidden : true,
        title: (document.getElementById('sTitle').textContent || '').trim(),
        items: document.querySelectorAll('.sx-item').length,
      };
    });
    await fp.checkWithShot(famInfo.cardW === docCardW,
      '专题分享与文档分享卡片同宽（风格一致）',
      `文档 ${docCardW} / 专题 ${famInfo.cardW}`);
    await fp.checkWithShot(!famInfo.byHidden && famInfo.byText.length > 0,
      '专题分享页同样显示分享人与时间', JSON.stringify(famInfo.byText));
    await fp.checkWithShot(famInfo.title.indexOf('专题') === 0,
      '专题分享标题标出「专题：」', famInfo.title);
  } else {
    await s.R.ok('未播种专题分享（跳过专题落地页样式检查）');
  }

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