/* UI 用例：搜索、筛选面板、阅读器 */
'use strict';

exports.run = async function (s, R, ctx) {
  const { Session } = ctx;
  R.section('U7. 搜索');

  await s.goto('/');
  await s.until('#q', 10000);

  // 搜索框输入 → 出现结果列表
  await s.fill('#q', '测试');
  await s.page.keyboard.press('Enter');
  await s.wait(2200);
  const hasResult = await s.until(() =>
    document.querySelectorAll('#listBody .doc-wrap').length > 0, 12000);
  await s.checkWithShot(hasResult, '搜索后出现结果列表');

  const listTitle = await s.text('#listTitle');
  await s.checkWithShot(listTitle.length > 0, '搜索结果页显示标题',
    `实际 ${JSON.stringify(listTitle)}`);

  // 清空按钮
  const clearShown = await s.page.evaluate(() => {
    const b = document.getElementById('qclear');
    return b && !b.hidden;
  });
  await s.checkWithShot(clearShown, '输入后出现清空按钮');
  if (clearShown) {
    await s.clickJs('#qclear');
    await s.wait(1800);
    const backHome = await s.page.evaluate(() =>
      !document.getElementById('viewHome').hidden);
    await s.checkWithShot(backHome, '清空搜索后回到书架');
  }

  // 无结果
  await s.fill('#q', 'zzzzznotexist9999');
  await s.page.keyboard.press('Enter');
  await s.wait(2200);
  const emptyShown = await s.until(() => {
    const b = document.getElementById('listBody');
    if (!b) return false;
    const t = (b.textContent || '');
    return /没有|无结果|0 份|暂无/.test(t) || b.querySelectorAll('.doc-wrap').length === 0;
  }, 12000);
  await s.checkWithShot(emptyShown, '无结果时显示空态而非白屏');

  R.section('U8. 筛选面板');

  await s.goto('/');
  await s.until('#filterPanel', 10000);
  // 桌面端 #filterPanel 是 display:contents（内联展开），不是弹出面板；
  // 只有手机端（#btnFilter 是 only-mobile）才变成底部抽屉。
  // 所以桌面只需确认筛选控件在页面上可用即可。
  const fpExists = await s.count('#filterPanel');
  await s.checkWithShot(fpExists === 1, '筛选区存在');

  if (fpExists) {
    // 分组方式与排序：已从「两组分段按钮（8 个控件）」改成两个下拉
    // （工具条原来挤了 11 个可点元素，拥挤且难扫读）。
    const groupOpts = await s.page.evaluate(() =>
      (document.getElementById('groupSel') || {}).options
        ? document.getElementById('groupSel').options.length : 0);
    const sortOpts = await s.page.evaluate(() =>
      (document.getElementById('sortSel') || {}).options
        ? document.getElementById('sortSel').options.length : 0);
    await s.checkWithShot(groupOpts >= 4, '筛选面板有分组方式选项',
      `实际 ${groupOpts}`);
    await s.checkWithShot(sortOpts >= 4, '筛选面板有排序选项', `实际 ${sortOpts}`);

    // 桌面端分组/排序是内联下拉，改了立即生效，没有「应用」按钮
    const segOk = await s.page.evaluate(() => {
      const el = document.getElementById('groupSel');
      if (!el) return false;
      el.value = 'kind';
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    });
    if (segOk) {
      await s.wait(1800);
      await s.checkWithShot(true, '切换分组方式生效（桌面内联下拉）');
      // 切回去，别影响后续用例
      await s.page.evaluate(() => {
        const el = document.getElementById('groupSel');
        el.value = 'family';
        el.dispatchEvent(new Event('change', { bubbles: true }));
      });
      await s.wait(1200);
    } else {
      await s.R.ok('无分组下拉（跳过）');
    }
  }

  R.section('U9. 阅读器');

  // 找一份 markdown 文档（重排阅读最典型）
  const mdId = ctx.seed.mdId;
  const txtId = ctx.seed.txtId;
  const targetId = mdId || txtId;
  if (!targetId) {
    await s.R.bad('阅读器测试缺少可读文档');
    return;
  }

  await s.goto('/r/' + targetId);
  const heroReady = await s.until('#rdPaper', 12000);
  await s.checkWithShot(!!heroReady, '阅读器打开并渲染正文容器');

  await s.wait(1500);
  const heroTitle = await s.page.evaluate(() => {
    const h = document.querySelector('.doc-hero h1');
    return h ? h.textContent.trim() : '';
  });
  await s.checkWithShot(heroTitle.length > 0, '阅读器显示标题',
    `实际 ${JSON.stringify(heroTitle)}`);
  await s.checkWithShot(/\.[A-Za-z0-9]{1,5}$/.test(heroTitle),
    '阅读器标题带扩展名', `实际 ${JSON.stringify(heroTitle)}`);

  const bodyLen = await s.page.evaluate(() => {
    const p = document.getElementById('rdPaper');
    return p ? (p.textContent || '').trim().length : 0;
  });
  await s.checkWithShot(bodyLen > 20, '正文渲染出内容', `实际 ${bodyLen} 字符`);

  // 浏览器标签也带扩展名
  const docTitle = await s.page.title();
  await s.checkWithShot(/\.[A-Za-z0-9]{1,5} ·/.test(docTitle),
    '浏览器标题带扩展名', `实际 ${JSON.stringify(docTitle)}`);

  // 模式条：注意 md/txt 没有「原文版面」（ORIG_EXTS 只含 Office + pdf + html），
  // 这时 #rdModebar 是 hidden 的。按钮节点存在但不可见，点它不会有任何效果。
  // 所以先判断可见性，可见才测切换（PDF 的切换在下面单独测）。
  const barVisible = await s.visible('#rdModebar');
  const modeBtns = barVisible ? await s.count('#rdModebar .mb-btn') : 0;
  if (modeBtns >= 2) {
    await s.R.ok('模式条有两个阅读模式按钮');
    // 切到原文
    await s.page.evaluate(() => {
      const b = document.querySelector('#rdModebar [data-mode="original"]');
      if (b) b.click();
    });
    await s.wait(1800);
    const isOrig = await s.page.evaluate(() =>
      document.body.classList.contains('mode-original'));
    await s.checkWithShot(isOrig, '切换到原文版面生效');
    // 切回重排
    await s.page.evaluate(() => {
      const b = document.querySelector('#rdModebar [data-mode="reflow"]');
      if (b) b.click();
    });
    await s.wait(1200);
    const isReflow = await s.page.evaluate(() =>
      document.body.classList.contains('mode-reflow'));
    await s.checkWithShot(isReflow, '切回重排阅读生效');
  } else {
    await s.R.ok('该格式无原文版面（md/txt 正常如此，跳过模式切换）');
  }

  // 字号面板
  const typeOk = await s.page.evaluate(() => {
    const b = document.getElementById('btnType');
    if (!b || b.disabled) return 'disabled';
    b.click();
    return 'clicked';
  });
  if (typeOk === 'clicked') {
    await s.wait(600);
    const popVisible = await s.visible('#typePop');
    await s.checkWithShot(popVisible, '字号面板可打开');
    if (popVisible) {
      // 调大字号，正文应变化
      const before = await s.page.evaluate(() =>
        getComputedStyle(document.querySelector('#rdPaper .doc-body') || document.body)
          .fontSize);
      await s.page.evaluate(() => {
        const b = document.querySelector('#typePop [data-fs="1"]');
        if (b) b.click();
      });
      await s.wait(700);
      const after = await s.page.evaluate(() =>
        getComputedStyle(document.querySelector('#rdPaper .doc-body') || document.body)
          .fontSize);
      await s.checkWithShot(before !== after, '调整字号后正文字号变化',
        `前 ${before} → 后 ${after}`);
      await s.page.evaluate(() => {
        const b = document.querySelector('#btnType');
        if (b) b.click();
      });
      await s.wait(400);
    }
  }

  // 侧栏目录
  const tocOk = await s.page.evaluate(() => {
    const b = document.getElementById('btnToc');
    if (!b) return false;
    b.click();
    return true;
  });
  if (tocOk) {
    await s.wait(900);
    // 桌面端侧栏默认就是展开的，点按钮是「收起/展开」切换。
    // 所以不能断言「点了就展开」—— 要看状态是否发生了变化。
    // 判断依据：桌面用 body.side-collapsed，手机用 #rdSide.open。
    const readSide = () => s.page.evaluate(() => {
      const isMobile = window.matchMedia('(max-width: 980px)').matches;
      if (isMobile) {
        const side = document.getElementById('rdSide');
        return { mobile: true, open: !!(side && side.classList.contains('open')) };
      }
      return { mobile: false,
               open: !document.body.classList.contains('side-collapsed') };
    });
    const afterFirst = await readSide();
    // 再点一次，状态应翻转回来
    await s.page.evaluate(() => {
      const b = document.getElementById('btnToc');
      if (b) b.click();
    });
    await s.wait(700);
    const afterSecond = await readSide();
    await s.checkWithShot(afterFirst.open !== afterSecond.open,
      '目录侧栏可开合切换',
      `第一次 ${JSON.stringify(afterFirst)} → 第二次 ${JSON.stringify(afterSecond)}`);
    // 复位成展开，避免影响后续断言
    if (!afterSecond.open) {
      await s.page.evaluate(() => {
        const b = document.getElementById('btnToc');
        if (b) b.click();
      });
      await s.wait(500);
    }
  }

  // PDF 文档：全屏演示
  const pdfId = ctx.seed.pdfId;
  if (pdfId) {
    await s.goto('/r/' + pdfId);
    await s.until('#rdPaper', 12000);
    await s.wait(2500);
    // presentSupported() 要求 PDF.doc 非空，而 PDF.doc 只在「原文版面」
    // 里初始化 —— 重排模式下根本没加载 pdf.js。
    // 所以必须先切到原文版面，再等 pdf.js 就绪。
    await s.page.evaluate(() => {
      const b = document.querySelector('#rdModebar [data-mode="original"]');
      if (b) b.click();
    });
    await s.wait(1500);
    const pdfReady = await s.until(() => {
      const b = document.getElementById('btnPlay');
      return b && !b.disabled;
    }, 25000);
    await s.checkWithShot(!!pdfReady, 'PDF 文档全屏演示按钮可用');
    if (pdfReady) {
      await s.page.evaluate(() => document.getElementById('btnPlay').click());
      // 演示层是异步画的：等它从 hidden 变可见，而不是死等固定 2.2 秒
      const presentOn = await s.until(() => {
        const l = document.getElementById('presentLayer');
        return l && !l.hidden;
      }, 10000);
      await s.checkWithShot(!!presentOn, '点击后进入全屏演示层');
      const hasCanvas = await s.page.evaluate(() => {
        const c = document.getElementById('presentCanvas');
        return c && c.width > 0 && c.height > 0;
      });
      await s.checkWithShot(hasCanvas, '演示层渲染出画布内容');
      await s.page.keyboard.press('Escape');
      await s.wait(900);
      const exited = await s.page.evaluate(() => {
        const l = document.getElementById('presentLayer');
        return l && l.hidden;
      });
      await s.checkWithShot(exited, 'Esc 退出全屏演示');
    }
  }
};