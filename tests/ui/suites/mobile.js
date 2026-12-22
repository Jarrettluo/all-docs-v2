/* UI 用例：手机端（390×844 iPhone 视口）
 *
 * 手机端问题在桌面浏览器里完全看不出来：
 * 12px 输入框在桌面正常，iOS 一聚焦放大整页；
 * 34px 按钮鼠标点得准，拇指经常点空；
 * 抽屉会盖住列表上下文、翻页按钮在触屏上很难点。
 */
'use strict';

exports.run = async function (s, R, ctx) {
  const { Session } = ctx;
  R.section('U12. 手机端 · 书架与导航');

  await s.goto('/');
  await s.until('#groups', 12000);
  await s.wait(1500);

  // 底部 tabbar（手机独有导航）
  const tabbarVisible = await s.visible('#tabbar');
  await s.checkWithShot(tabbarVisible, '手机端显示底部导航栏');

  // 桌面侧栏在手机上应默认隐藏
  const sidebarHidden = await s.page.evaluate(() => {
    const sb = document.getElementById('sidebar');
    if (!sb) return true;
    const r = sb.getBoundingClientRect();
    // 屏外（left 为负）或 display:none 都算隐藏
    return r.right <= 1 || getComputedStyle(sb).display === 'none'
      || sb.classList.contains('side-drawer');
  });
  await s.checkWithShot(sidebarHidden, '手机端侧栏默认收起');

  // 横向溢出
  const hscroll = await s.hasHScroll();
  await s.checkWithShot(!hscroll, '书架无横向溢出');

  // 触摸目标
  const small = await s.smallTargets(36);
  await s.checkWithShot(small.length === 0, '书架触摸目标都 >= 36px',
    `过小的 ${small.length} 个：${JSON.stringify(small.slice(0, 5))}`);

  // 输入框字号
  const tiny = await s.smallInputs(16);
  await s.checkWithShot(tiny.length === 0, '书架输入框字号都 >= 16px',
    `过小的：${JSON.stringify(tiny)}`);

  R.section('U13. 手机端 · 上传与详情');

  // 上传面板
  await s.page.evaluate(() => {
    const b = document.getElementById('btnUpload');
    if (b) b.click();
  });
  await s.wait(800);
  const upVisible = await s.visible('#uploadSheet');
  await s.checkWithShot(upVisible, '手机端上传面板可打开');
  if (upVisible) {
    const tiny2 = await s.smallInputs(16);
    const panelTiny = tiny2.filter(x => ['upFamily', 'upBatch', 'upTags'].includes(x.id));
    await s.checkWithShot(panelTiny.length === 0, '手机端上传输入框字号 >= 16px',
      `实际 ${JSON.stringify(panelTiny)}`);
    // 关闭
    await s.page.evaluate(() => {
      const c = document.querySelector('#uploadSheet [data-close]');
      if (c) c.click();
    });
    await s.wait(500);
  }

  // 详情：手机上应走「整页详情」而不是抽屉
  const opened = await s.page.evaluate(() => {
    const b = document.querySelector('.doc-more');
    if (!b) return false;
    b.click();
    return true;
  });
  if (opened) {
    await s.wait(1200);
    const sheetInfo = await s.page.evaluate(() => {
      const sh = document.getElementById('docSheet');
      if (!sh) return { visible: false };
      const r = sh.getBoundingClientRect();
      // 手机端抽屉应接近全屏宽
      return { visible: !sh.hidden, w: Math.round(r.width), vw: window.innerWidth };
    });
    await s.checkWithShot(sheetInfo.visible, '手机端详情可打开');
    if (sheetInfo.visible) {
      await s.checkWithShot(sheetInfo.w >= sheetInfo.vw * 0.9,
        '手机端详情接近全屏宽（不是窄抽屉）',
        `宽度 ${sheetInfo.w} / 视口 ${sheetInfo.vw}`);
      const h2 = await s.hasHScroll();
      await s.checkWithShot(!h2, '详情面板内无横向溢出');
    }
  }

  R.section('U14. 手机端 · 阅读器');

  const targetId = ctx.seed.mdId || ctx.seed.txtId;
  if (!targetId) {
    await s.R.bad('手机端阅读器测试缺少文档');
    return;
  }

  await s.goto('/r/' + targetId);
  await s.until('#rdPaper', 12000);
  await s.wait(2000);

  const h3 = await s.hasHScroll();
  await s.checkWithShot(!h3, '手机端阅读器无横向溢出');

  const bodyLen = await s.page.evaluate(() => {
    const p = document.getElementById('rdPaper');
    return p ? (p.textContent || '').trim().length : 0;
  });
  await s.checkWithShot(bodyLen > 20, '手机端阅读器渲染出正文',
    `实际 ${bodyLen} 字符`);

  const small2 = await s.smallTargets(36);
  await s.checkWithShot(small2.length === 0, '手机端阅读器触摸目标都 >= 36px',
    `过小的 ${small2.length} 个：${JSON.stringify(small2.slice(0, 5))}`);

  R.section('U15. 手机端 · 系统管理');

  const adm = new Session(await ctx.newPage(), ctx.base, R);
  // 手机 Session 需要单独建（ctx.newPage 每次返回桌面页），这里手动切换视口
  await adm.page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2,
                               isMobile: true, hasTouch: true });
  await adm.page.setUserAgent(
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
    + 'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1');
  await adm.login(ctx.cred.adm.user, ctx.cred.adm.pass);
  await adm.goto('/admin#docs');
  await adm.wait(2600);

  const tabsSmall = await adm.smallTargets(34);
  await adm.checkWithShot(tabsSmall.length === 0, '手机端管理页分页标签可点',
    `过小的 ${tabsSmall.length} 个`);

  // 手机端翻页按钮应隐藏（改用滚动加载）
  const pagerHidden = await adm.page.evaluate(() => {
    const p = document.querySelector('#panel-docs .adm-pager');
    if (!p) return true;
    return getComputedStyle(p).display === 'none';
  });
  await adm.checkWithShot(pagerHidden, '手机端文档列表隐藏翻页按钮');

  // 滚动到底应自动加载更多
  const before = await adm.count('#docRows tr');
  await adm.page.evaluate(() => {
    const w = document.querySelector('#panel-docs .adm-table-wrap');
    if (w) w.scrollTop = w.scrollHeight;
  });
  await adm.wait(2600);
  const after = await adm.count('#docRows tr');
  if (before >= 50) {
    await adm.checkWithShot(after > before, '手机端滚动到底自动加载更多',
      `前 ${before} 行 → 后 ${after} 行`);
  } else {
    await adm.R.ok(`文档不足一页（${before} 行），跳过滚动加载检查`);
  }

  const h4 = await adm.hasHScroll();
  await adm.checkWithShot(!h4, '手机端管理页无横向溢出');
};