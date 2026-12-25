/* UI 用例：桌面端外壳（顶栏导航、滚动固定、1500px 内外底色、热榜页）
 *
 * 这四条都是「看起来只是 CSS」的改动，但每一条都有真实的失效方式：
 *   · sticky 会因为祖先的 overflow 变成「不 sticky」（本项目就踩过）
 *   · 1500px 内外底色算错 1px 就是一条歪线
 *   · 热榜页的数据依赖接口形状，字段名对不上会静默变成「0 人看过」
 */
'use strict';

exports.run = async function (s, R, ctx) {
  R.section('U16. 桌面端 · 顶栏与热榜');

  await s.goto('/');
  await s.until('#groups', 12000);
  await s.wait(1600);

  // ---- 顶栏主导航 ----
  const nav = await s.page.evaluate(() => {
    const n = document.getElementById('topnav');
    const brand = document.querySelector('.brand');
    if (!n || !brand) return null;
    const nb = n.getBoundingClientRect();
    const bb = brand.getBoundingClientRect();
    return {
      visible: nb.width > 0 && getComputedStyle(n).display !== 'none',
      gap: Math.round(nb.left - bb.right),
      topics: (document.getElementById('navTopics') || {}).getAttribute('href') || '',
      hot: (document.getElementById('navHot') || {}).getAttribute('href') || '',
      text: n.textContent.replace(/\s+/g, ' ').trim(),
    };
  });
  await s.checkWithShot(!!nav && nav.visible, '桌面端顶栏有主导航');
  await s.checkWithShot(!!nav && /专题/.test(nav.text) && /热榜/.test(nav.text),
    '主导航含「专题」「热榜」', `实际 ${JSON.stringify(nav && nav.text)}`);
  await s.checkWithShot(!!nav && nav.gap >= 0 && nav.gap <= 24,
    '主导航紧挨品牌（空隙 ≤ 24px）', `实际空隙 ${nav && nav.gap}px`);
  await s.checkWithShot(!!nav && /\/topics$/.test(nav.topics) && /\/hot$/.test(nav.hot),
    '主导航指向真实路径', `topics=${nav && nav.topics} hot=${nav && nav.hot}`);

  // 顶栏在 1500 版心内要白、两侧要灰：直接量渐变的分界点
  const band = await s.page.evaluate(() => {
    const bg = getComputedStyle(document.body).backgroundImage;
    return {
      hasGradient: /linear-gradient/.test(bg),
      hasOutside: /244,\s*246,\s*249/.test(bg),
      white: /255,\s*255,\s*255/.test(bg),
      topbar: getComputedStyle(document.querySelector('.topbar')).backgroundImage,
      topbarBg: getComputedStyle(document.querySelector('.topbar')).backgroundColor,
    };
  });
  await s.checkWithShot(band.hasGradient && band.hasOutside && band.white,
    '版心外是 #f4f6f9、版心内是白（body 渐变）',
    JSON.stringify(band));
  // 顶栏反过来：通栏一条白（2026-12-25 佳瑞要求「header 占满整个屏幕且都是白色」）
  await s.checkWithShot(band.topbar === 'none' && band.topbarBg === 'rgb(255, 255, 255)',
    '顶栏通栏纯白（不再按 1500 分内外灰）',
    `bg=${band.topbarBg} img=${String(band.topbar).slice(0, 60)}`);

  // ---- 滚动时顶栏不动（sticky 真的生效）----
  // 本用例库里只有 5 份播种文档，1440×900 下一页就占满了，滚不动。
  // 把视口压矮（布局宽度不变）即可造出真实的滚动，不必为了滚动去
  // 多播几十份文档 —— sticky 失效与否和页面内容无关，只和容器有关。
  await s.page.setViewport({ width: 1440, height: 430, deviceScaleFactor: 1 });
  await s.wait(400);
  const before = await s.page.evaluate(() => ({
    y: window.scrollY,
    docH: document.documentElement.scrollHeight,
    winH: window.innerHeight,
    top: Math.round(document.querySelector('.topbar').getBoundingClientRect().top),
  }));
  await s.page.evaluate(() => window.scrollTo(0, 500));
  await s.wait(500);
  const after = await s.page.evaluate(() => ({
    y: window.scrollY,
    top: Math.round(document.querySelector('.topbar').getBoundingClientRect().top),
    sideTop: Math.round(document.querySelector('.sidebar').getBoundingClientRect().top),
  }));
  await s.checkWithShot(after.y > 100, '已经真滚下去了（页面够长）',
    JSON.stringify({ before, after }));
  await s.checkWithShot(after.y > 100 && Math.abs(after.top) <= 1,
    '滚动后顶栏仍贴顶（sticky 未被 overflow 破坏）',
    `scrollY=${after.y} topbar.top=${after.top}`);
  await s.checkWithShot(after.sideTop >= 0 && after.sideTop < 200,
    '侧栏同样贴顶不动', `sidebar.top=${after.sideTop}`);
  await s.page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 });
  await s.wait(300);

  // ---- 检索页也一样（需求里点名首页 + 检索页）----
  await s.goto('/?q=' + encodeURIComponent('测试'));
  await s.until('#listBody .doc-wrap, #listBody .empty', 12000);
  await s.wait(800);
  await s.page.evaluate(() => window.scrollTo(0, 500));
  await s.wait(400);
  const listTop = await s.page.evaluate(() => ({
    y: window.scrollY,
    top: Math.round(document.querySelector('.topbar').getBoundingClientRect().top),
  }));
  await s.checkWithShot(Math.abs(listTop.top) <= 1,
    '检索页滚动时顶栏也不动', JSON.stringify(listTop));
  await s.goto('/');

  // ---- 热榜页 ----
  // 先造几条真实阅读记录：热榜是「按真实打开算」的，空库直接看只会是空态。
  // 这里走的是浏览器自己的 fetch（带 cookie），和用户点开文档记的是同一条路径。
  // 热门专题按 family_id 聚合，而 setup 里那几份种子只填了 family 名字（没有 id），
  // 所以还得读一份「真的挂在专题下」的文档 —— ctx.seed.familySeedDocId 就是。
  const readIds = [ctx.seed.mdId, ctx.seed.txtId, ctx.seed.pdfId,
    ctx.seed.familySeedDocId].filter(Boolean);
  await s.page.evaluate(async (ids) => {
    for (const id of ids) {
      await fetch('/api/doc/' + id, { credentials: 'same-origin' });
      await new Promise(r => setTimeout(r, 120));
    }
  }, readIds);
  await s.wait(600);

  await s.goto('/hot');
  const hotReady = await s.until('#hotBody .hot-sec, #hotBody .empty', 12000);
  await s.checkWithShot(hotReady, '热榜页渲染出内容');

  const hotInfo = await s.page.evaluate(() => ({
    title: document.title,
    meta: (document.getElementById('hotMeta') || {}).textContent || '',
    segs: document.querySelectorAll('#hotSeg button').length,
    segOn: (document.querySelector('#hotSeg button.on') || {}).textContent || '',
    famRows: document.querySelectorAll('#hotBody .hot-sec .topic-row').length,
    docRows: document.querySelectorAll('#hotBody .hot-doc').length,
    heads: [...document.querySelectorAll('#hotBody .tg-name')].map(x => x.textContent.trim()),
    navOn: !!document.querySelector('#navHot.on'),
    ranks: [...document.querySelectorAll('#hotBody .hr-rank')].slice(0, 3)
      .map(x => ({ n: x.textContent.trim(), top: x.classList.contains('top') })),
    readers: [...document.querySelectorAll('#hotBody .hot-n')].length,
    foot: !!document.querySelector('#hotBody .hot-foot'),
    // 热榜整页字体：标题 / 段标题 / 计数都得是系统无衬线（知乎风），
    // 不能漏出 var(--serif) 或等宽体
    fonts: ['#hotBody .dr-title', '#hotBody .tr-name', '#hotBody .tg-name',
            '#hotBody .hot-n', '#hotBody .hr-rank', '#viewHot .page-head h1']
      .map(sel => {
        const el = document.querySelector(sel);
        return el ? getComputedStyle(el).fontFamily : '';
      }),
  }));
  await s.checkWithShot(hotInfo.navOn, '热榜页顶栏高亮「热榜」');
  await s.checkWithShot(hotInfo.segs === 3, '热榜有时间窗切换（3 档）',
    `实际 ${hotInfo.segs}`);
  await s.checkWithShot(/7/.test(hotInfo.segOn), '默认选中 7 天',
    JSON.stringify(hotInfo.segOn));
  await s.checkWithShot(hotInfo.heads.includes('热门专题'), '热榜有「热门专题」段',
    JSON.stringify(hotInfo.heads));
  await s.checkWithShot(hotInfo.heads.includes('热门文档'), '热榜有「热门文档」段',
    JSON.stringify(hotInfo.heads));
  await s.checkWithShot(hotInfo.docRows > 0, '热门文档有行', `实际 ${hotInfo.docRows}`);
  await s.checkWithShot(hotInfo.famRows > 0, '热门专题有行', `实际 ${hotInfo.famRows}`);
  await s.checkWithShot(hotInfo.readers > 0, '每行显示「N 人看过」',
    `实际 ${hotInfo.readers} 个`);
  await s.checkWithShot(hotInfo.ranks.length > 0 && hotInfo.ranks[0].top,
    '第一名用高亮序号', JSON.stringify(hotInfo.ranks));
  await s.checkWithShot(/人/.test(hotInfo.meta) && /浏览/.test(hotInfo.meta),
    '页头给出总览数字（人数 + 浏览）', JSON.stringify(hotInfo.meta));
  await s.checkWithShot(!hotInfo.foot, '页脚口径说明已去掉（佳瑞要求）');
  await s.checkWithShot(hotInfo.fonts.every(f => f.includes('PingFang SC') || f.includes('system-ui')),
    '热榜整页统一系统无衬线字体', JSON.stringify(hotInfo.fonts.map(f => f.slice(0, 42))));
  await s.checkWithShot(hotInfo.fonts.every(f => !/Songti|serif/i.test(f.replace(/sans-serif/g, '')) &&
      !/SF Mono|Menlo|Consolas/.test(f)),
    '热榜没有混进衬线体或等宽体', JSON.stringify(hotInfo.fonts.map(f => f.slice(0, 42))));

  // 切换时间窗：24 小时 → 榜单刷新（页头文字跟着变）
  const before24 = await s.text('#hotMeta');
  await s.page.evaluate(() => {
    const b = [...document.querySelectorAll('#hotSeg button')]
      .find(x => /24/.test(x.textContent || ''));
    if (b) b.click();
  });
  await s.wait(1200);
  const after24 = await s.text('#hotMeta');
  const seg24 = await s.page.evaluate(() =>
    (document.querySelector('#hotSeg button.on') || {}).textContent || '');
  await s.checkWithShot(after24 !== before24 && /24/.test(seg24),
    '切到 24 小时后页头与选中态都跟着变',
    `before=${before24} after=${after24} seg=${seg24}`);

  // 点热门文档 → 进阅读页
  const firstDoc = await s.page.evaluate(() => {
    const a = document.querySelector('#hotBody .hot-doc');
    return a ? { href: a.getAttribute('href'), title: (a.querySelector('.dr-title') || {}).textContent } : null;
  });
  if (firstDoc) {
    await s.page.evaluate(() => {
      const a = document.querySelector('#hotBody .hot-doc');
      if (a) a.click();
    });
    await s.wait(2500);
    const url = await s.page.evaluate(() => location.pathname);
    await s.checkWithShot(/\/r\//.test(url), '点热门文档进入阅读页',
      `url=${url} from=${JSON.stringify(firstDoc)}`);
    await s.goto('/hot');
    await s.until('#hotBody .hot-sec, #hotBody .empty', 12000);
    await s.wait(1000);
  } else {
    R.ok('热榜无热门文档（跳过点击用例）');
  }

  // 点热门专题 → 进专题页
  const firstFam = await s.page.evaluate(() => {
    const b = document.querySelector('#hotBody .topic-row');
    return b ? b.getAttribute('data-topic') : '';
  });
  if (firstFam) {
    await s.page.evaluate(() => {
      const b = document.querySelector('#hotBody .topic-row');
      if (b) b.click();
    });
    await s.wait(2200);
    const st = await s.page.evaluate(() => ({
      topicVisible: !document.getElementById('viewTopic').hidden,
      title: (document.getElementById('topicTitle') || {}).textContent || '',
    }));
    await s.checkWithShot(st.topicVisible, '点热门专题进入专题页', JSON.stringify(st));
  } else {
    R.ok('热榜无热门专题（跳过点击用例）');
  }

  // ---- 手机端：顶栏导航放下，改由侧栏「发现」进 ----
  const m = await ctx.newMobilePage();
  const ms = new ctx.Session(m, ctx.base, R);
  await ms.login(ctx.cred.adm.user, ctx.cred.adm.pass);
  await ms.goto('/');
  await ms.until('#groups', 12000);
  await ms.wait(1200);
  const mobileNav = await m.evaluate(() => ({
    topnav: (() => {
      const n = document.getElementById('topnav');
      return n ? getComputedStyle(n).display : 'missing';
    })(),
    sideHot: !!document.getElementById('sideHot'),
    scrollW: document.documentElement.scrollWidth,
    innerW: window.innerWidth,
  }));
  await s.checkWithShot(mobileNav.topnav === 'none', '手机端隐藏顶栏主导航',
    JSON.stringify(mobileNav));
  await s.checkWithShot(mobileNav.sideHot, '手机端侧栏保留「热榜」入口');
  await s.checkWithShot(mobileNav.scrollW <= mobileNav.innerW + 2,
    '手机端无横向溢出', JSON.stringify(mobileNav));
};
