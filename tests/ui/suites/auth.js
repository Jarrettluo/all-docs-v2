/* UI 用例：登录、注册、退出（含错误提示与跳转） */
'use strict';

const PW = 'UiTest1234!';

exports.run = async function (s, R, ctx) {
  const { Session } = ctx;

  R.section('U1. 登录页');

  // 错误密码要有明确提示，且按钮要恢复可点（不能一直卡在「登录中…」）
  let s2 = new Session(await ctx.newPage(), ctx.base, R);
  await s2.goto('/login');
  await s2.until('#username');
  await s2.fill('#username', ctx.cred.adm.user);
  await s2.fill('#pw', 'wrong-password-xyz');
  await s2.clickJs('#btnLogin');
  const errShown = await s2.until(() => {
    const e = document.getElementById('loginErr');
    return e && (e.textContent || '').trim().length > 0;
  }, 10000);
  await s2.checkWithShot(errShown, '错误密码显示错误提示');
  const btnText = await s2.text('#btnLogin');
  await s2.checkWithShot(/登录/.test(btnText) && !/中/.test(btnText),
    '登录失败后按钮恢复可点', `按钮文字 ${JSON.stringify(btnText)}`);
  const stillLogin = await s2.page.evaluate(() => location.pathname.includes('/login'));
  await s2.checkWithShot(stillLogin, '错误密码停留在登录页');

  // 空提交不跳转、不报 JS 错
  await s2.goto('/login');
  await s2.until('#btnLogin');
  await s2.clickJs('#btnLogin');
  await s2.wait(600);
  const stillOnLogin = await s2.page.evaluate(() => location.pathname.includes('/login'));
  await s2.checkWithShot(stillOnLogin, '空表单提交不跳转');

  // 未登录访问受保护页 → 跳登录并带 next
  await s2.goto('/admin');
  await s2.wait(900);
  const toLogin = await s2.page.evaluate(() => location.pathname.includes('/login'));
  await s2.checkWithShot(toLogin, '未登录访问 /admin 跳转到登录页');
  const nextParam = await s2.page.evaluate(() => new URLSearchParams(location.search).get('next'));
  await s2.checkWithShot(!!nextParam && String(nextParam).includes('admin'),
    '跳转时带上 next 参数', `实际 ${JSON.stringify(nextParam)}`);

  // 正确登录 → 跳回首页
  const okLogin = await s2.login(ctx.cred.adm.user, PW);
  await s2.checkWithShot(okLogin, '正确密码登录成功并跳出登录页');
  await s2.wait(800);
  const onShelf = await s2.page.evaluate(() =>
    location.pathname === '/' || location.pathname.endsWith('/'));
  await s2.checkWithShot(onShelf, '登录后落到书架页');

  // 带 next 登录后应回原页面
  const s3 = new Session(await ctx.newPage(), ctx.base, R);
  await s3.goto('/login?next=%2Fadmin');
  await s3.until('#username');
  await s3.fill('#username', ctx.cred.adm.user);
  await s3.fill('#pw', PW);
  await s3.clickJs('#btnLogin');
  await s3.until(() => !location.pathname.includes('/login'), 12000);
  await s3.wait(700);
  const landed = await s3.page.evaluate(() => location.pathname);
  await s3.checkWithShot(landed.includes('/admin'),
    '带 next 登录后回到目标页', `实际落在 ${landed}`);

  // 已登录访问 /login → 直接回首页
  const s4 = new Session(await ctx.newPage(), ctx.base, R);
  await s4.login(ctx.cred.adm.user, PW);
  await s4.goto('/login');
  await s4.wait(900);
  const bounced = await s4.page.evaluate(() => !location.pathname.includes('/login'));
  await s4.checkWithShot(bounced, '已登录访问登录页自动跳走');

  R.section('U2. 注册页与退出');

  const s5 = new Session(await ctx.newPage(), ctx.base, R);
  await s5.goto('/register');
  const regReady = await s5.until('#regForm');
  await s5.checkWithShot(regReady, '注册页可打开');

  if (regReady) {
    // 两次密码不一致
    await s5.fill('#username', '13700009999');
    await s5.fill('#pw', 'RegTest123');
    await s5.fill('#pw2', 'RegTest999');
    await s5.clickJs('#btnReg');
    const mismatch = await s5.until(() => {
      const e = document.getElementById('regErr');
      return e && (e.textContent || '').trim().length > 0;
    }, 8000);
    await s5.checkWithShot(mismatch, '两次密码不一致有提示');
    const errTxt = await s5.text('#regErr');
    await s5.checkWithShot(/不一致|相同/.test(errTxt),
      '提示文案说明是密码不一致', `实际 ${JSON.stringify(errTxt)}`);

    // 正常注册
    await s5.goto('/register');
    await s5.until('#regForm');
    await s5.fill('#username', '13700009999');
    await s5.fill('#nickname', 'UI 测试用户');
    await s5.fill('#pw', 'RegTest123');
    await s5.fill('#pw2', 'RegTest123');
    await s5.clickJs('#btnReg');
    const regOk = await s5.until(() => !location.pathname.includes('/register'), 12000);
    await s5.checkWithShot(regOk, '注册成功并跳出注册页');
  }

  // 退出登录
  R.progress('U2 · 打开新页面准备测退出');
  const s6 = new Session(await ctx.newPage(), ctx.base, R);
  R.progress('U2 · 登录管理员');
  await s6.login(ctx.cred.adm.user, PW);
  R.progress('U2 · 打开「我的」');
  // 退出登录已从侧栏底部搬到「我的」页（侧栏是导航区，不放账号入口）
  await s6.goto('/me');
  await s6.wait(1400);
  R.progress('U2 · 等退出按钮');
  const hasSidebar = await s6.until('#btnLogout', 8000);
  R.progress('U2 · 退出按钮 ' + (hasSidebar ? '已出现' : '未出现'));
  if (hasSidebar) {
    R.progress('U2 · 点击退出');
    // 两个坑叠加：
    //  1) 按钮里有 confirm()，没挂 dialog 处理器会阻塞页面（harness 已统一接受）
    //  2) 退出后会立刻 location.replace，evaluate 的返回值可能来不及回来
    // 所以和「等待导航」并行，并容忍 evaluate 抛错（点击已生效）。
    await Promise.all([
      s6.page.waitForNavigation({ waitUntil: 'domcontentloaded', timeout: 20000 })
        .catch(() => {}),
      s6.page.evaluate(() => {
        const b = document.getElementById('btnLogout');
        if (b) b.click();
      }).catch(() => {}),
    ]);
    await s6.wait(1500);
    R.progress('U2 · 检查跳转后的地址');
    const afterLogout = await s6.page.evaluate(() => location.pathname);
    await s6.checkWithShot(afterLogout.includes('/login'),
      '退出登录后跳回登录页', `实际 ${afterLogout}`);
    R.progress('U2 · 访问 /api/me 验证会话已失效');
    await s6.goto('/api/me');
    const meStatus = await s6.page.evaluate(() => document.body.textContent.slice(0, 120));
    R.progress('U2 · /api/me 返回已取到');
    await s6.checkWithShot(/"code"\s*:\s*401/.test(meStatus),
      '退出后会话失效（/api/me 401）', meStatus.slice(0, 80));
  } else {
    await s6.checkWithShot(false, '找到退出登录按钮');
  }
};

/* 「我的」是一组真实页面（/me 与 /me/docs|shares|reading|account）：
   刷新后必须停在原地 —— 此前是页内 tab，一刷新就掉回书架。 */
exports.runMeRoutes = async function (s, R, ctx) {
  R.section('U2b. 我的 · 真实路由');

  await s.goto('/me');
  await s.until('#meMenu .me-row', 10000);
  await s.wait(600);
  const onHub = await s.page.evaluate(() => location.pathname);
  await s.checkWithShot(onHub === '/me', '进入 /me 个人中心', `实际 ${onHub}`);

  // 刷新仍在 /me（关键：不能掉回书架）
  await s.reload();
  await s.wait(1200);
  const afterReload = await s.page.evaluate(() => ({
    p: location.pathname,
    hub: !document.getElementById('viewMe').hidden,
    rows: document.querySelectorAll('#meMenu .me-row').length,
  }));
  await s.checkWithShot(afterReload.p === '/me' && afterReload.hub,
    '刷新后仍停在「我的」', JSON.stringify(afterReload));
  await s.checkWithShot(afterReload.rows >= 3, '「我的」菜单有入口',
    `实际 ${afterReload.rows} 行`);

  // 点进子页（用真实链接，不是 JS 切 tab）
  await s.page.evaluate(() => {
    const a = Array.from(document.querySelectorAll('#meMenu .me-row'))
      .find(x => /我上传的/.test(x.textContent));
    if (a) a.click();
  });
  await s.wait(1500);
  const sub = await s.page.evaluate(() => ({
    p: location.pathname,
    title: (document.getElementById('meSubTitle') || {}).textContent,
    sub: !document.getElementById('viewMeSub').hidden,
  }));
  await s.checkWithShot(sub.p === '/me/docs' && sub.sub,
    '点「我上传的」进入 /me/docs 子页', JSON.stringify(sub));
  await s.checkWithShot((sub.title || '').includes('我上传的'),
    '子页标题正确', `实际 ${sub.title}`);

  // 子页刷新仍在子页
  await s.reload();
  await s.wait(1200);
  const subReload = await s.page.evaluate(() => location.pathname);
  await s.checkWithShot(subReload === '/me/docs',
    '子页刷新仍在子页', `实际 ${subReload}`);

  // 返回箭头统一回 /me
  const backOk = await s.page.evaluate(() => {
    const b = document.getElementById('btnMeBack');
    if (!b) return false;
    b.click();
    return true;
  });
  await s.wait(1500);
  const backTo = await s.page.evaluate(() => location.pathname);
  await s.checkWithShot(backOk && backTo === '/me', '子页返回箭头回到 /me',
    `实际 ${backTo}`);

  // 「我的」里有合集入口（此前只有侧栏有，手机得开抽屉才找得到）
  await s.goto('/me');
  await s.until('#meMenu .me-row', 10000);
  await s.wait(800);
  const collRow = await s.page.evaluate(() => {
    const a = Array.from(document.querySelectorAll('#meMenu .me-row'))
      .find(x => /我的合集/.test(x.textContent));
    return a ? a.getAttribute('href') : null;
  });
  await s.checkWithShot(!!collRow && /\/me\/collections$/.test(collRow || ''),
    '「我的」有合集入口', `href=${collRow}`);
  await s.goto('/me/collections');
  await s.wait(1600);
  const collPage = await s.page.evaluate(() => ({
    p: location.pathname,
    title: (document.getElementById('meSubTitle') || {}).textContent,
    sub: !document.getElementById('viewMeSub').hidden,
  }));
  await s.checkWithShot(collPage.p === '/me/collections' && collPage.sub,
    '/me/collections 是独立子页', JSON.stringify(collPage));
  await s.checkWithShot((collPage.title || '').includes('合集'),
    '合集子页标题正确', `实际 ${collPage.title}`);

  // 我的分享：每行要能点进分享页、要有状态标签（有效/有密码/专题·N 份）、
  // 剩余天数和下载次数要写清楚
  await s.goto('/me/shares');
  await s.wait(1800);
  const sharePage = await s.page.evaluate(() => {
    const rows = [...document.querySelectorAll('.me-share')];
    const first = rows[0];
    return {
      rows: rows.length,
      meta: (document.getElementById('meSubMeta') || {}).textContent || '',
      titleHref: first ? (first.querySelector('.ms-main') || {}).getAttribute('href') : '',
      badges: first ? [...first.querySelectorAll('.ms-badge')].map(x => x.textContent.trim()) : [],
      metaText: first ? (first.querySelector('.ms-meta') || {}).textContent || '' : '',
      copyBtn: !!document.querySelector('[data-mecopy]'),
      delBtn: !!document.querySelector('[data-medel]'),
      dead: document.querySelectorAll('.me-share.is-dead').length,
      sep: document.querySelectorAll('.ms-sep').length,
    };
  });
  await s.checkWithShot(sharePage.rows > 0, '我的分享列出分享',
    `实际 ${sharePage.rows} 行`);
  await s.checkWithShot(/^\/s\/[a-z0-9]+$/.test(sharePage.titleHref || ''),
    '分享标题可点进分享页', `href=${sharePage.titleHref}`);
  await s.checkWithShot(sharePage.badges.some(x => /单份|专题/.test(x)),
    '分享行标出范围（单份 / 专题·N 份）', JSON.stringify(sharePage.badges));
  await s.checkWithShot(sharePage.badges.some(x => /有效|已过期|次数用完/.test(x)),
    '分享行标出状态', JSON.stringify(sharePage.badges));
  await s.checkWithShot(/有效期至|永久有效/.test(sharePage.metaText)
      && /浏览 \d+ 次/.test(sharePage.metaText)
      && /下载 \d+\/\S+/.test(sharePage.metaText),
    '分享行写清有效期 / 浏览 / 下载次数', sharePage.metaText);
  await s.checkWithShot(sharePage.copyBtn && sharePage.delBtn,
    '分享行有复制链接与撤销按钮');
  // 有失效项时必须出现「已失效」分隔（否则失效的混在有效里看不出来）
  await s.checkWithShot(sharePage.dead === 0 ? sharePage.sep === 0 : sharePage.sep === 1,
    '失效分享有独立分组', `dead=${sharePage.dead} sep=${sharePage.sep}`);

  // 账号设置是独立页面（不再是抽屉）
  await s.goto('/me/account');
  await s.wait(1400);
  const acct = await s.page.evaluate(() => ({
    p: location.pathname,
    facts: document.querySelectorAll('#meBody .acct-facts dt').length,
    pw: !!document.getElementById('acctOld'),
    noSheet: document.getElementById('acctSheet') === null,
  }));
  await s.checkWithShot(acct.p === '/me/account' && acct.facts >= 4,
    '账号设置是独立页面，含账号信息', JSON.stringify(acct));
  await s.checkWithShot(acct.pw, '账号页有修改密码表单');
  await s.checkWithShot(acct.noSheet, '账号设置不再是抽屉');
};