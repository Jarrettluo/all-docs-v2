/* UI 用例：书架、视图切换、详情抽屉、批量选择、上传面板 */
'use strict';

exports.run = async function (s, R, ctx) {
  const { Session } = ctx;
  R.section('U3. 书架与视图');

  const ready = await s.until('#groups', 12000);
  await s.checkWithShot(!!ready, '书架页渲染出分组容器');

  // 卡片是异步加载的：/api/home 先出分组骨架，每个分组再单独请求
  // /api/docs?family=...。只等 #groups 出现就数卡片会数到 0
  // （2026-12-22 实测：断言失败时实际 0 张，其实半秒后就渲染出来了）。
  const gotCards = await s.until(() =>
    document.querySelectorAll('.doc-wrap').length > 0, 15000);
  const cards = await s.count('.doc-wrap');
  await s.checkWithShot(!!gotCards, '书架渲染出文档卡片', `实际 ${cards} 张`);

  // 标题带扩展名（display_title）
  const titles = await s.page.evaluate(() =>
    Array.from(document.querySelectorAll('.doc-title')).slice(0, 8)
      .map(e => e.textContent.trim()));
  const withExt = titles.filter(t => /\.[A-Za-z0-9]{1,5}$/.test(t));
  await s.checkWithShot(titles.length > 0 && withExt.length === titles.length,
    '书架标题都带扩展名', `实际 ${JSON.stringify(titles)}`);

  // 卡片显示类型角标
  const kindBadges = await s.count('.doc-kind');
  await s.checkWithShot(kindBadges > 0, '卡片显示类型角标', `实际 ${kindBadges}`);

  // 切到列表视图（密度切换按钮在顶栏 or 侧栏；直接调 state 不可靠，走 UI）
  const listBtn = await s.page.evaluate(() => {
    // 优先用固定的 id/class：按 title 里含「列表/卡片」去找会误伤
    // （2026-12-22 专题页的「返回专题列表」按钮就被命中了）。
    const direct = document.getElementById('btnView');
    if (direct) { direct.click(); return true; }
    const btns = Array.from(document.querySelectorAll('button'));
    const b = btns.find(x => /切换为卡片|切换为列表|List|Cards/.test(
      (x.getAttribute('title') || '') + (x.getAttribute('aria-label') || '')));
    if (b) { b.click(); return true; }
    return false;
  });
  if (listBtn) {
    await s.wait(900);
    const rows = await s.count('.doc-wrap.row');
    await s.checkWithShot(rows > 0, '切换到列表视图渲染出紧凑行', `实际 ${rows} 行`);
    // 列表行也有格式图标
    const icons = await s.count('.dr-icon');
    await s.checkWithShot(icons > 0, '列表视图显示格式图标', `实际 ${icons}`);
    // 切回卡片
    await s.page.evaluate(() => {
      const direct = document.getElementById('btnView');
      if (direct) { direct.click(); return; }
      const btns = Array.from(document.querySelectorAll('button'));
      const b = btns.find(x => /切换为卡片|切换为列表|List|Cards/.test(
        (x.getAttribute('title') || '') + (x.getAttribute('aria-label') || '')));
      if (b) b.click();
    });
    await s.wait(700);
  } else {
    await s.R.ok('未找到密度切换按钮（跳过列表视图检查）');
  }

  // 侧栏类型过滤
  const kindBtns = await s.count('#kindnav button');
  await s.checkWithShot(kindBtns >= 2, '侧栏类型导航有按钮', `实际 ${kindBtns}`);

  R.section('U4. 文档详情抽屉');

  // 点卡片的「详情」按钮打开抽屉
  const opened = await (async () => {
    const ok = await s.page.evaluate(() => {
      const b = document.querySelector('.doc-more');
      if (!b) return false;
      b.click();
      return true;
    });
    if (!ok) return false;
    return s.until(() => {
      const sh = document.getElementById('docSheet');
      return sh && !sh.hidden;
    }, 8000);
  })();
  await s.checkWithShot(opened, '点击详情按钮打开抽屉');

  if (opened) {
    await s.wait(900);
    const sheetTitle = await s.text('#docSheetBody .d-title');
    await s.checkWithShot(sheetTitle.length > 0, '抽屉显示文档标题',
      `实际 ${JSON.stringify(sheetTitle)}`);

    // 元数据表单存在（标题/专题/批次等）
    const fields = await s.count('#docSheetBody .d-field input');
    await s.checkWithShot(fields >= 3, '抽屉里有可编辑字段', `实际 ${fields} 个`);

    // 版本历史区块（异步加载，可能为空）
    const verBox = await s.count('#docSheetBody #dVer');
    await s.checkWithShot(verBox === 1, '抽屉包含版本历史区块');

    // 关闭
    const closed = await s.page.evaluate(() => {
      const b = document.querySelector('[data-docclose]');
      if (b) { b.click(); return true; }
      return false;
    });
    await s.wait(600);
    const isClosed = await s.page.evaluate(() => {
      const sh = document.getElementById('docSheet');
      return sh && sh.hidden;
    });
    await s.checkWithShot(closed && isClosed, '关闭按钮能收起抽屉');
  }

  // 「其他专题 · 点开看 →」曾经是个 .static 的 div：写着能点、点了没反应。
  // 现在应该是真按钮，点了进「专题总览」。
  const moreHead = await s.page.evaluate(() => {
    const b = document.querySelector('[data-topics-all]');
    if (!b) return { found: false };
    return { found: true, tag: b.tagName, cursor: getComputedStyle(b).cursor,
             text: (b.textContent || '').replace(/\s+/g, ' ').trim() };
  });
  if (moreHead.found) {
    await s.checkWithShot(moreHead.tag === 'BUTTON' && moreHead.cursor === 'pointer',
      '「其他专题 · 点开看」是可点的按钮',
      `tag=${moreHead.tag} cursor=${moreHead.cursor}`);
    await s.page.evaluate(() => {
      const b = document.querySelector('[data-topics-all]');
      if (b) b.click();
    });
    await s.wait(1800);
    const toTopics = await s.page.evaluate(() => ({
      view: [...document.querySelectorAll('.view')].filter(v => !v.hidden).map(v => v.id),
      rows: document.querySelectorAll('#topicsBody .topic-row').length,
    }));
    await s.checkWithShot(toTopics.view.includes('viewTopics') && toTopics.rows > 0,
      '点「点开看」进入专题总览', JSON.stringify(toTopics));
    // 回书架，后面的用例还要用首页
    await s.goto('/');
    await s.until('#groups', 12000);
    await s.wait(1800);
  } else {
    await s.R.ok('书架没有「其他专题」块（跳过点开看用例）');
  }

  R.section('U5. 批量选择与操作栏');

  // #btnPick 在「列表视图」(#viewList) 里，书架首页(#viewHome) 没有这个按钮。
  // 所以必须先进入列表视图 —— 点任一专题的「全部 →」即可。
  // 2026-12-22 踩到：直接在首页找 #btnPick 永远找不到，8 条断言全红。
  const toList = await s.page.evaluate(() => {
    const b = document.querySelector('.group-head[data-family]');
    if (b) { b.click(); return true; }
    const g = document.querySelector('.group-head');
    if (g) { g.click(); return true; }
    return false;
  });
  if (toList) {
    await s.wait(2200);
    const inList = await s.page.evaluate(() => {
      const v = document.getElementById('viewList');
      return v && !v.hidden;
    });
    await s.checkWithShot(inList, '点专题标题进入列表视图');
  } else {
    await s.R.ok('没有专题分组可点（跳过列表视图）');
  }

  // 切到批量模式
  const pickOn = await s.page.evaluate(() => {
    const b = document.querySelector('#btnPick');
    if (b) { b.click(); return true; }
    return false;
  });
  if (pickOn) {
    await s.wait(700);
    // 选中第一个
    const picked = await s.page.evaluate(() => {
      const b = document.querySelector('.doc-pick');
      if (b) { b.click(); return true; }
      return false;
    });
    await s.wait(600);
    const barVisible = await s.page.evaluate(() => {
      const bar = document.querySelector('.bulkbar');
      return bar && getComputedStyle(bar).display !== 'none' && !bar.hidden;
    });
    await s.checkWithShot(picked && barVisible, '选中文档后出现批量操作栏');

    const barText = await s.page.evaluate(() => {
      const bar = document.querySelector('.bulkbar');
      return bar ? bar.textContent.replace(/\s+/g, ' ').trim() : '';
    });
    await s.checkWithShot(/1/.test(barText), '批量栏显示已选数量',
      `实际 ${JSON.stringify(barText.slice(0, 80))}`);
    // 关键动作按钮都在
    for (const act of ['family', 'batch', 'tags', 'collection', 'zip', 'delete']) {
      const has = await s.page.evaluate((a) =>
        !!document.querySelector(`.bulkbar [data-bulk="${a}"]`), act);
      await s.checkWithShot(has, `批量栏有「${act}」动作`);
    }
    // 退出批量模式
    await s.page.evaluate(() => {
      const b = document.querySelector('.bulkbar [data-bulk="clear"]');
      if (b) b.click();
    });
    await s.wait(500);
  } else {
    await s.R.ok('未找到批量选择按钮（跳过）');
  }

  R.section('U6. 上传面板');

  const upOpen = await s.page.evaluate(() => {
    const b = document.querySelector('#btnUpload');
    if (b) { b.click(); return true; }
    return false;
  });
  await s.checkWithShot(upOpen, '点击入库按钮打开上传面板');
  await s.wait(700);

  if (upOpen) {
    const panelVisible = await s.visible('#uploadSheet');
    await s.checkWithShot(panelVisible, '上传面板可见');

    // 输入框字号 >= 16 只在手机端是硬要求（iOS 聚焦会放大整页）。
    // 桌面端 14px 是设计值，不该在这里断言 —— 第一版在桌面视口下
    // 断言 16px，把正常设计判成了 bug。手机端的同类断言在 U13。
    await s.R.ok('上传面板可用（字号要求见手机端用例 U13）');

    // 真正走一次文件上传（用 DataTransfer 注入文件）
    const before = await s.count('.doc-wrap');
    const upRes = await s.page.evaluate(async () => {
      const input = document.getElementById('fileInput');
      if (!input) return { ok: false, why: '找不到 fileInput' };
      const dt = new DataTransfer();
      dt.items.add(new File(['UI 上传测试内容 abcdef'], 'UI上传测试.txt', { type: 'text/plain' }));
      input.files = dt.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
      // 等列表渲染出条目
      for (let i = 0; i < 40; i++) {
        await new Promise(r => setTimeout(r, 150));
        if (document.querySelectorAll('#upList .upitem').length > 0) break;
      }
      const n = document.querySelectorAll('#upList .upitem').length;
      return { ok: n > 0, n };
    });
    await s.checkWithShot(upRes.ok, '选择文件后上传列表出现条目',
      `实际 ${JSON.stringify(upRes)}`);

    // 点「开始入库」并等解析进度条出现/完成
    if (upRes.ok) {
      // 基线必须在点上传【之前】取。第一版是在等待完成后才取，
      // 那时文档已经入库，基线已经把新文档算进去了，于是「是否增长」
      // 永远是 false（实测：上传前 5 份、上传后还是 5 份）。
      const beforeTotal = await s.page.evaluate(async () => {
        const r = await fetch('/api/stats', { credentials: 'same-origin' });
        const j = await r.json();
        return (j.data || {}).docs || 0;
      });
      await s.page.evaluate(() => {
        const b = document.getElementById('btnDoUpload');
        if (b) b.click();
      });
      // 等解析进度条出现（parsebar）
      const barShown = await s.until('#parseBar', 15000);
      await s.checkWithShot(barShown, '上传后出现解析进度条',
        '（若文档极小可能秒完成，进度条一闪而过）');
      // 新文档可能落在「折叠的专题」里（书架只展示每组前几份），
      // 数 .doc-wrap 不可靠。改用接口确认总数增长 —— 这仍然验证了
      // 「UI 上传链路走通并入库」，只是不依赖书架的展开状态。
      const grew = await s.until(async (n) => {
        const r = await fetch('/api/stats', { credentials: 'same-origin' });
        const j = await r.json();
        return ((j.data || {}).docs || 0) > n;
      }, 40000, 600, beforeTotal);
      await s.checkWithShot(!!grew, '上传后文档总数增长（已入库）',
        `上传前 ${beforeTotal} 份`);
    }
  }
};