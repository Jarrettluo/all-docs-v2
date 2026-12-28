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

  // 上传面板：手机上只能从底部 tabbar 的「入库」进（顶栏的 #btnUpload 被隐藏），
  // 而这条入口曾经直接写 hidden=false，绕过了 open() 里的「拉专题列表」，
  // 结果「归入专题」下拉永远只有「未归类（待分配）」—— 手机上选不了专题。
  //
  // 这里先建一个专题：UI 用例的播种文档都不属于任何专题（未归类），
  // 不建的话下拉本来就只有一个合法选项，看不出「没刷新列表」这个 bug。
  const mkFam = await s.page.evaluate(async () => {
    const r = await fetch('/api/families', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ name: 'UI手机端专题' }),
    });
    return r.status;
  });
  await s.checkWithShot(mkFam === 200, '预置一个专题（供上传下拉验证）',
    `实际 ${mkFam}`);

  await s.page.evaluate(() => {
    const b = document.querySelector('#tabbar [data-act="upload"]');
    if (b) b.click(); else {
      const b2 = document.getElementById('btnUpload');
      if (b2) b2.click();
    }
  });
  await s.wait(1400);
  const upVisible = await s.visible('#uploadSheet');
  await s.checkWithShot(upVisible, '手机端上传面板可打开');
  if (upVisible) {
    // 归入专题下拉必须有真实专题可选项（不只是「未归类」）
    let famOpts = [];
    for (let i = 0; i < 20; i++) {
      famOpts = await s.page.evaluate(() => {
        const sel = document.getElementById('upFamily');
        if (!sel) return [];
        return Array.from(sel.options).map(o => ({ v: o.value, t: (o.textContent || '').trim() }));
      });
      if (famOpts.length > 1) break;
      await s.wait(400);
    }
    const gotOpts = famOpts.length > 1;
    await s.checkWithShot(gotOpts, '手机端入库可选专题',
      `下拉只有 ${famOpts.length} 项：${JSON.stringify(famOpts.slice(0, 3))}`);
    if (gotOpts) {
      const pickable = famOpts.filter(o => o.v);
      await s.checkWithShot(pickable.length > 0, '专题选项带有效 id（选了能挂上）',
        JSON.stringify(famOpts.slice(0, 3)));
      // 真的选中一个，确认值能写进去（select 被别的层挡住时点不动）
      const picked = await s.page.evaluate(() => {
        const sel = document.getElementById('upFamily');
        const o = Array.from(sel.options).find(x => x.value);
        if (!o) return null;
        sel.value = o.value;
        return { v: sel.value, t: o.textContent.trim() };
      });
      await s.checkWithShot(!!(picked && picked.v), '专题下拉可选中并保持',
        JSON.stringify(picked));
      // 选中后不应被重渲染清掉（open 里会异步再填一次下拉）
      await s.wait(900);
      const stillThere = await s.page.evaluate(() => document.getElementById('upFamily').value);
      await s.checkWithShot(!!stillThere, '异步刷新专题列表后仍保留选择',
        `实际 value=${JSON.stringify(stillThere)}`);
    }

    const tiny2 = await s.smallInputs(16);
    const panelTiny = tiny2.filter(x => ['upFamily', 'upBatch', 'upTags'].includes(x.id));
    await s.checkWithShot(panelTiny.length === 0, '手机端上传输入框字号 >= 16px',
      `实际 ${JSON.stringify(panelTiny)}`);

    // 批次字段要有解释（不然没人知道这框填什么）
    const batchHint = await s.page.evaluate(() => {
      const i = document.getElementById('upBatch');
      if (!i) return '';
      const lab = i.closest('label');
      const sm = lab && lab.querySelector('small');
      return ((i.getAttribute('placeholder') || '') + ' ' + (sm ? sm.textContent : '')).trim();
    });
    await s.checkWithShot(batchHint.length > 0, '批次字段带说明文字',
      `实际 ${JSON.stringify(batchHint)}`);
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

  // 全屏演示：手机上不能只有键盘翻页 —— 左右滑动要能翻，
  // 还要有能点的退出按钮（iOS 没有 Esc 键，元素全屏又常被拒）。
  const multiPdf = ctx.seed.pdfMultiId;
  if (multiPdf) {
    await s.goto('/r/' + multiPdf);
    await s.until('#rdPaper', 12000);
    await s.wait(2500);
    await s.page.evaluate(() => {
      const b = document.querySelector('#rdModebar [data-mode="original"]');
      if (b) b.click();
    });
    await s.wait(2000);
    const playReady = await s.until(() => {
      const b = document.getElementById('btnPlay');
      return b && !b.disabled;
    }, 25000);
    await s.checkWithShot(!!playReady, '多页 PDF 的全屏按钮可用');
    if (playReady) {
      await s.page.evaluate(() => document.getElementById('btnPlay').click());
      const on = await s.until(() => {
        const l = document.getElementById('presentLayer');
        return l && !l.hidden;
      }, 10000);
      await s.checkWithShot(!!on, '手机上进入全屏演示层');

      if (on) {
        // 等第一页画完再滑动，否则 PRES.total 还没定
        await s.wait(1800);
        const pno0 = await s.page.evaluate(() =>
          (document.getElementById('presentPno') || {}).textContent || '');
        const swipe = async (x1, x2) => {
          await s.page.touchscreen.touchStart(x1, 420);
          await s.page.touchscreen.touchMove((x1 + x2) / 2, 420);
          await s.page.touchscreen.touchMove(x2, 420);
          await s.page.touchscreen.touchEnd();
          await s.wait(1400);
        };
        await swipe(320, 80);
        const pno1 = await s.page.evaluate(() =>
          (document.getElementById('presentPno') || {}).textContent || '');
        await s.checkWithShot(pno0 !== pno1, '左滑翻到下一页',
          `${pno0} → ${pno1}`);
        await swipe(80, 320);
        const pno2 = await s.page.evaluate(() =>
          (document.getElementById('presentPno') || {}).textContent || '');
        await s.checkWithShot(pno2 === pno0, '右滑回到上一页',
          `${pno1} → ${pno2}`);

        // 退出按钮：手机上的唯一出口（iOS 无 Esc）
        const exitVisible = await s.visible('#presentExit');
        await s.checkWithShot(exitVisible, '演示层有可点的退出按钮');
        if (exitVisible) {
          const exitBox = await s.page.evaluate(() => {
            const el = document.getElementById('presentExit');
            const r = el.getBoundingClientRect();
            return { w: Math.round(r.width), h: Math.round(r.height) };
          });
          await s.checkWithShot(exitBox.w >= 36 && exitBox.h >= 36,
            '退出按钮触摸目标 >= 36px', JSON.stringify(exitBox));
          await s.page.evaluate(() => document.getElementById('presentExit').click());
          await s.wait(700);
          const gone = await s.page.evaluate(() =>
            document.getElementById('presentLayer').hidden);
          await s.checkWithShot(gone, '点退出按钮能退出演示');
        } else {
          await s.page.keyboard.press('Escape');
          await s.wait(600);
        }
      }
    }
  } else {
    await s.R.ok('没有多页 PDF 种子（跳过滑动翻页用例）');
  }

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
  // 手机端是整页滚动（列表容器不再内部滚，见 admin.css 的 .adm-grow），
  // 所以要滚 window，而不是滚 .adm-table-wrap。
  const before = await adm.count('#docRows tr');
  await adm.page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await adm.wait(300);
  await adm.page.evaluate(() => window.scrollBy(0, -200));
  await adm.wait(300);
  await adm.page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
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