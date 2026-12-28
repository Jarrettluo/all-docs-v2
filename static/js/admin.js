/* 全文档 · 系统管理（原生 JS，无框架）
   分页：统计 / 文档 / 审计 / 分享 / 用户 / 令牌
   注意：所有插入 HTML 的地方都过 esc()，这些内容来自用户上传的文件名等，
   不过滤就是 XSS。 */
(function () {
  'use strict';

  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function toast(msg, ms) {
    var t = $('#admToast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { t.classList.remove('show'); }, ms || 2400);
  }

  function api(path, opts) {
    opts = opts || {};
    return fetch(PREFIX + '/api' + path, opts).then(function (r) {
      if (r.status === 401) {
        location.replace(PREFIX + '/login?next=' + encodeURIComponent(location.pathname));
        throw new Error(T("未登录"));
      }
      return r.json().then(function (j) {
        if (r.status === 403 || j.code === 403) {
          throw new Error(j.msg || j.detail || T("没有管理权限"));
        }
        if (!r.ok) throw new Error(j.detail || j.msg || ('HTTP ' + r.status));
        if (j.code !== 0) throw new Error(j.msg || T("请求失败"));
        return j.data;
      });
    });
  }
  function post(path, body) {
    return api(path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    });
  }
  function del(path) { return api(path, { method: 'DELETE' }); }

  // ---- 手机端无限滚动 ----
  //
  // 手机上「上一页/下一页」很难用：一页 50 条要滑很久才到底，
  // 到了底还得再往上找按钮，手指要跑两趟。改成滑到底自动加载。
  // 桌面端保留翻页（表格宽、能一屏看更多，翻页反而更快）。
  var MOBILE_MQ = window.matchMedia('(max-width: 820px)');
  function isMobile() { return MOBILE_MQ.matches; }

  // 给一个表格容器挂上「快到底就加载更多」
  //
  // 用 scrollTop + clientHeight >= scrollHeight - 240 提前触发，
  // 不等真正触底 —— 触底才请求会让用户看到空白等待。
  //
  // 桌面：表格自己滚（.adm-grow 限高），监听容器 scroll。
  // 手机：改成整页滚了（.adm-grow 不限高），容器不再产生 scroll 事件 ——
  //       必须监听 window，并且要判「这张表已经滚进视野底部」，
  //       否则隐藏分页或还没滚到的表也会被别的页面滚动带着触发。
  function onNearBottom(wrap, fn) {
    if (!wrap) return;
    var timer = null;
    function check() {
      if (timer) return;                     // 节流：一次滚动只触发一次
      timer = setTimeout(function () {
        timer = null;
        var left;
        if (isMobile()) {
          var box = wrap.getBoundingClientRect();
          if (!box.height && !box.width) return;        // 隐藏的分页
          var vh = window.innerHeight || document.documentElement.clientHeight;
          if (box.bottom - vh > 400) return;            // 表还没滚到屏幕底部附近
          left = document.documentElement.scrollHeight - (window.scrollY || 0) - vh;
        } else {
          left = wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight;
        }
        if (left < 240) fn();
      }, 120);
    }
    wrap.addEventListener('scroll', function () { if (!isMobile()) check(); }, { passive: true });
    window.addEventListener('scroll', function () { if (isMobile()) check(); }, { passive: true });
  }

  function fmtSize(n) {
    n = Number(n || 0);
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(0) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
    return (n / 1073741824).toFixed(2) + ' GB';
  }
  function fmtDate(s) { return (s || '').slice(0, 16).replace('T', ' '); }

  // 阅读页的「返回」要回到点进来时那一页（管理页的某个 tab）。
  // 用地址上的 ?back= 传，不靠 sessionStorage —— 管理页的文档链接
  // 在新标签页打开时 sessionStorage 是空的（每个标签各一份）。
  function backTo(tab) {
    tab = tab || current || 'stats';
    // 桌面是 /admin#docs；手机分区是真实路径 /admin/docs —— 两种形态都要能回对
    var url = isMobile()
      ? PREFIX + '/admin/' + tab
      : PREFIX + '/admin#' + tab;
    return encodeURIComponent(url);
  }

  var KIND_LABEL = {
    pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel',
    text: T("文本"), markdown: 'Markdown', html: T("网页"),
    image: T("图片"), patent: T("专利"), standard: T("标准"),
    courseware: T("课件"), contract: T("合同"), report: T("报告"), manual: T("手册"), other: T("其他")
  };
  function kindLabel(k) { return KIND_LABEL[k] || (k || '').toUpperCase() || '—'; }

  // 展示用标题（带扩展名）。edTitle 那个 input 必须留着原始 title。
  function dt(x) { return (x && (x.display_title || x.title)) || ''; }

  var STATUS_LABEL = {
    '': T("未解析"), pending: T("排队中"), parsing: T("解析中"), ready: T("就绪"), failed: T("失败")
  };
  function statusBadge(s) {
    var k = s || '';
    var cls = k === 'ready' ? 'ok' : k === 'failed' ? 'bad'
      : (k === 'parsing' || k === 'pending') ? 'warn' : 'mute';
    return '<span class="adm-badge ' + cls + '">' + esc(STATUS_LABEL[k] || k) + '</span>';
  }

  // ---------------- 抽屉 ----------------
  var drawer = {
    open: function (title, html) {
      $('#drawerTitle').textContent = title;
      $('#drawerBody').innerHTML = html;
      $('#drawerWrap').hidden = false;
    },
    close: function () { $('#drawerWrap').hidden = true; $('#drawerBody').innerHTML = ''; }
  };
  $('#drawerWrap').addEventListener('click', function (e) {
    if (e.target === this || e.target.classList.contains('adm-drawer-backdrop')
      || e.target.closest('[data-close]')) {
      drawer.close();
    }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !$('#drawerWrap').hidden) drawer.close();
  });

  // ================= 手机端整页详情 + 会话状态 =================
  //
  // 为什么手机不用抽屉：抽屉会盖住列表上下文，返回时滚动位置会丢。
  // 改成整页 + 顶部返回，history 语义更自然，也能精确恢复滚动位置。
  // 桌面端维持抽屉（不挡列表，能边看边对照）。

  var isMobile = function () {
    return window.matchMedia('(max-width: 820px)').matches;
  };

  var STATE_KEY = 'adm:state';
  var detailFrom = '';        // 从哪个分页进的详情

  // 每个分页要保存的筛选状态（字段名 → DOM id）
  var FILTER_MAP = {
    docs: { q: 'docQ', kind: 'docKind', status: 'docStatus', ocr: 'docOcr', sort: 'docSort' },
    audit: { q: 'audQ', user: 'audUser', action: 'audAction', days: 'audDays' },
    searches: { q: 'srchQ', user: 'srchUser', result: 'srchResult', days: 'srchDays' },
    users: { q: 'usrQ', role: 'usrRole', status: 'usrStatus' },
    tokens: { q: 'tokQ', user: 'tokUser', status: 'tokStatus' }
  };
  // 每个分页的筛选状态存在哪个对象里（上面 FILTER_MAP 的字段名 → 状态对象）
  function filterStateOf(name) {
    if (name === 'docs') return docState;
    if (name === 'tokens') return tokState;
    if (name === 'searches') return srchState;
    if (name === 'users') return usersState;
    return audState;
  }

  // 手机端是整页滚动（表格容器不再滚），所以「滚动位置」要读 window。
  // 桌面仍读表格容器自己的 scrollTop。
  function panelScroll(name) {
    if (isMobile()) return window.scrollY || 0;
    var wrap = $('#panel-' + name + ' .adm-table-wrap');
    return wrap ? wrap.scrollTop : 0;
  }
  function setPanelScroll(name, y) {
    if (!y) return;
    if (isMobile()) { window.scrollTo(0, y); return; }
    var wrap = $('#panel-' + name + ' .adm-table-wrap');
    if (wrap) wrap.scrollTop = y;
  }

  function stateObj() {
    // 把各分页的筛选与页码、以及表格滚动位置一起存
    var o = { tab: current, filters: {}, scroll: {} };
    Object.keys(FILTER_MAP).forEach(function (name) {
      var st = filterStateOf(name);
      var f = {};
      Object.keys(FILTER_MAP[name]).forEach(function (k) { f[k] = st[k]; });
      f.offset = st.offset;
      if (name === 'tokens') { f.sort = tokState.sort; f.dir = tokState.dir; }
      o.filters[name] = f;
      // 手机上 window.scrollY 是所有分页共用的一个值，
      // 只有当前正在看的那一页有意义，其余记 0（免得恢复时乱跳）
      o.scroll[name] = (isMobile() && name !== current) ? 0 : panelScroll(name);
    });
    if (isMobile()) {
      if (current !== 'shares') o.scroll.shares = 0;
      if (current !== 'tokens') o.scroll.tokens = 0;
    } else {
      var sw = $('#panel-shares .adm-table-wrap');
      var tw = $('#panel-tokens .adm-table-wrap');
      o.scroll.shares = sw ? sw.scrollTop : 0;
      o.scroll.tokens = tw ? tw.scrollTop : 0;
    }
    return o;
  }

  function saveState() {
    try { sessionStorage.setItem(STATE_KEY, JSON.stringify(stateObj())); } catch (e) {}
  }

  function clearState() {
    try { sessionStorage.removeItem(STATE_KEY); } catch (e) {}
  }

  function readState() {
    try {
      var raw = sessionStorage.getItem(STATE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) { return null; }
  }

  // 把保存的筛选值写回 state 变量与表单控件，再由 switchTab 触发加载
  function applySavedState(st) {
    if (!st) return null;
    Object.keys(FILTER_MAP).forEach(function (name) {
      var saved = (st.filters || {})[name];
      if (!saved) return;
      var target = filterStateOf(name);
      Object.keys(FILTER_MAP[name]).forEach(function (k) {
        if (saved[k] !== undefined) target[k] = saved[k];
      });
      if (saved.offset !== undefined) target.offset = saved.offset;
      if (name === 'tokens') {
        if (saved.sort) tokState.sort = saved.sort;
        if (saved.dir) tokState.dir = saved.dir;
      }
      // 控件值要在 DOM ready 后写。
      // 文本输入框只在「它还是空的」时才写 —— 否则会把用户已经敲进去的
      // 内容覆盖掉（applySavedState 在 boot 时也会跑一遍）。
      Object.keys(FILTER_MAP[name]).forEach(function (k) {
        var el = document.getElementById(FILTER_MAP[name][k]);
        if (!el || saved[k] === undefined) return;
        if (el.tagName !== 'SELECT' && el.value) return;   // 用户已输入 → 不动
        el.value = saved[k];
      });
    });
    return st;
  }

  // 下拉选项是异步加载的，恢复状态时要等选项存在了再设值。
  // 调用时机：每个 load*() 里把 <option> 填完之后。
  //
  // 【只处理 <select>，绝不碰文本输入框】
  // 踩过：这里原来对所有筛选控件一律 el.value = saved[k]。
  // 而 saveState() 只在「切分页」时调用，saved 里存的是离开时那一刻的值。
  // 于是用户在审计页输入关键词 → 触发 loadAudit() → 回来执行这段
  // → 用离开时的旧值（通常是空串）把刚输入的内容覆盖掉，字就「消失」了。
  // 输入框的 DOM 值才是唯一真相，任何时候都不该被「恢复」逻辑改写。
  function reapplySavedSelects(name) {
    var st = readState();
    var saved = st && st.filters && st.filters[name];
    if (!saved) return;
    Object.keys(FILTER_MAP[name] || {}).forEach(function (k) {
      var el = document.getElementById(FILTER_MAP[name][k]);
      if (!el) return;
      if (el.tagName !== 'SELECT') return;      // 文本输入框跳过
      if (saved[k] === undefined) return;
      // 只有当前值不在可选项里（选项还没加载出来）时才需要恢复
      if (el.value !== saved[k]) el.value = saved[k];
    });
  }

  // ---- 详情页 ----
  function detailRow(label, value, mono) {
    if (value === undefined || value === null || value === '') value = '—';
    return '<dt>' + esc(label) + '</dt><dd' + (mono ? ' class="mono"' : '') + '>' +
      esc(value) + '</dd>';
  }

  // IP 旁边跟一个归属地（离线 ip2region 算好存在 ip_region 里）。
  // 表格里分两行：地址在上，地点在下（列宽有限，横着排会挤掉后面的列）。
  function ipCell(ip, region) {
    if (!ip) return '—';
    var r = (region && region !== '-') ? region : '';
    return '<span class="ip-addr">' + esc(ip) + '</span>' +
      (r ? '<span class="ip-reg">' + esc(r) + '</span>' : '');
  }

  // 详情页是 KV 表，一行写完：1.2.3.4 · 北京
  function ipText(ip, region) {
    if (!ip) return '—';
    var r = (region && region !== '-') ? region : '';
    return r ? ip + ' · ' + r : ip;
  }

  function openDetail(kind, row, extraActions) {
    detailFrom = current;
    // 调用记录是「令牌的下级页面」：panel-calls 显示时 current 还是 tokens，
    // 直接记成 tokens 会让返回键跳去令牌列表，丢掉刚看的调用记录
    if (!$('#panel-calls').hidden) detailFrom = 'calls';
    if (isMobile()) saveState();

    var title = '', kv = '', acts = '';

    if (kind === 'doc') {
      title = row.title || T("文档详情");
      kv = detailRow(T("标题"), row.title) +
        detailRow(T("类型"), kindLabel(row.kind)) +
        detailRow(T("专题"), row.family) +
        detailRow(T("批次"), row.batch) +
        detailRow(T("标准号"), row.doc_no) +
        detailRow(T("年份"), row.year) +
        detailRow(T("上传者"), row.owner_name) +
        detailRow(T("状态"), STATUS_LABEL[row.status || ''] || row.status) +
        detailRow('OCR', row.ocr ? T("是") : T("否")) +
        detailRow(T("大小"), fmtSize(row.size)) +
        detailRow(T("页数"), row.page_count) +
        detailRow(T("字符数"), row.char_count) +
        detailRow(T("标签"), (row.tags || []).join('、')) +
        detailRow(T("入库时间"), fmtDate(row.created_at)) +
        detailRow(T("失败原因"), row.error);
      acts = TH("<button class=\"adm-btn primary\" data-d=\"edit\">编辑属性</button><button class=\"adm-btn\" data-d=\"open\">打开阅读页</button><button class=\"adm-btn\" data-d=\"history\">操作记录</button>");
    } else if (kind === 'audit') {
      title = row.action_label || T("操作详情");
      kv = detailRow(T("时间"), row.created_at) +
        detailRow(T("用户"), row.username) +
        detailRow(T("动作"), row.action_label) +
        detailRow(T("对象类型"), row.target_type) +
        detailRow(T("对象"), row.target_name) +
        detailRow('IP', ipText(row.ip, row.ip_region)) +
        detailRow(T("浏览器"), row.ua) +
        detailRow(T("详情"), row.detail);
      if (row.target_type === 'doc' && row.target_id) {
        acts = TH("<button class=\"adm-btn\" data-d=\"open\">打开该文档</button>");
      }
    } else if (kind === 'share') {
      title = row.title || T("分享详情");
      var st = row.expired ? T("已过期")
        : (row.permanent ? T("永久") : (TF("剩余 {0} 天", row.days_left != null ? row.days_left : '?')));
      kv = detailRow(T("对象"), row.title) +
        detailRow(T("范围"), row.scope === 'family' ? (TF("专题 · {0} 份", row.doc_count || 0)) : T("单份")) +
        detailRow(T("分享人"), row.created_by_name || '—') +
        detailRow(T("状态"), st) +
        detailRow(T("浏览"), row.views) +
        detailRow(T("下载"), row.downloads + (row.max_downloads ? ' / ' + row.max_downloads : '')) +
        detailRow(T("过期时间"), row.permanent ? T("永久") : (row.expires_at_text || row.expires_at)) +
        detailRow(T("创建时间"), row.created_at) +
        detailRow(T("最近访问"), row.last_access) +
        detailRow(T("密码"), row.has_password ? T("有") : T("无")) +
        detailRow(T("备注"), row.note);
      acts = TH("<button class=\"adm-btn\" data-d=\"visits\">访问记录</button><button class=\"adm-btn\" data-d=\"open\">打开分享</button><button class=\"adm-btn danger\" data-d=\"revoke\">撤销分享</button>");
    } else if (kind === 'search') {
      title = row.q || T("检索详情");
      var fl = srchFiltersText(row.filters || {});
      var top = (row.top || []).map(function (d) { return d.title || d.id; }).filter(Boolean);
      kv = detailRow(T("时间"), row.created_at) +
        detailRow(T("用户"), row.who || row.username) +
        detailRow(T("检索词"), row.q) +
        detailRow(T("筛选"), fl.join('、')) +
        detailRow(T("命中"), TF("{0} 份 · {1} 处", row.total || 0, row.hits || 0)) +
        detailRow(T("重复次数"), row.repeats > 1 ? '×' + row.repeats : 1) +
        detailRow(T("耗时"), (row.ms || 0) + ' ms') +
        detailRow('IP', ipText(row.ip, row.ip_region)) +
        detailRow(T("命中前列"), top.join(' / '));
      acts = TH("<button class=\"adm-btn\" data-d=\"rerun\">用这个词再搜一次</button>");
    } else if (kind === 'call') {
      title = CALL_KIND[row.kind] || row.kind || T("调用详情");
      var ctext = row.query || row.detail || row.doc_id || '';
      kv = detailRow(T("时间"), row.created_at) +
        detailRow(T("类型"), CALL_KIND[row.kind] || row.kind) +
        detailRow(T("内容"), ctext) +
        detailRow(T("结果"), row.results) +
        detailRow(T("耗时"), (row.ms || 0) + ' ms') +
        detailRow(T("状态"), row.status) +
        detailRow('IP', ipText(row.ip, row.ip_region)) +
        detailRow(T("智能体"), row.agent) +
        detailRow(T("令牌"), row.token_name);
      if (row.doc_id) {
        acts = TH("<button class=\"adm-btn\" data-d=\"open\">打开该文档</button>");
      }
    } else if (kind === 'trash') {
      title = dt(row) || T("回收站文档");
      kv = detailRow(T("标题"), dt(row)) +
        detailRow(T("类型"), kindLabel(row.kind)) +
        detailRow(T("专题"), row.family) +
        detailRow(T("上传者"), row.owner_name) +
        detailRow(T("大小"), fmtSize(row.size)) +
        detailRow(T("页数"), row.page_count) +
        detailRow(T("删除时间"), fmtDate(row.deleted_at)) +
        detailRow(T("剩余"), TF("{0} 天后自动彻底删除", row.days_left != null ? row.days_left : '?'));
      acts = TH("<button class=\"adm-btn primary\" data-d=\"restore\">恢复</button><button class=\"adm-btn danger\" data-d=\"purge\">彻底删除</button>");
    } else if (kind === 'tag') {
      title = row.name || T("标签详情");
      kv = detailRow(T("名称"), row.name) +
        detailRow(T("文档数"), row.count);
      acts = TH("<button class=\"adm-btn\" data-d=\"rename\">改名 / 合并</button><button class=\"adm-btn danger\" data-d=\"tdel\">从文档上摘掉</button>");
    } else if (kind === 'family') {
      title = row.name || T("专题详情");
      kv = detailRow(T("名称"), row.name) +
        detailRow(T("类型"), FAM_KIND_LABEL[row.kind] || T("其他")) +
        detailRow(T("可见性"), FAM_VIS_LABEL[row.visibility] || T("内部可见")) +
        detailRow(T("份数"), row.count) +
        detailRow(T("状态"), row.status === 'archived' ? T("已归档") : T("进行中")) +
        detailRow(T("讲师 / 主办"), row.lecturer) +
        detailRow(T("简介"), row.description);
      acts = TH("<button class=\"adm-btn primary\" data-d=\"edit\">编辑专题</button><button class=\"adm-btn\" data-d=\"open\">打开专题页</button>");
    } else if (kind === 'user') {
      var m = userMeta || { roles: [], perm_labels: {} };
      var roleLbl2 = (m.roles.filter(function (r) { return r.key === row.role; })[0] || {}).label || row.role;
      var perms2 = (row.perms || []).map(function (p) { return m.perm_labels[p] || p; });
      title = row.nickname || row.username || T("用户详情");
      kv = detailRow(T("账号"), row.username) +
        detailRow(T("昵称"), row.nickname) +
        detailRow(T("角色"), roleLbl2) +
        detailRow(T("权限"), perms2.join('、')) +
        detailRow(T("状态"), row.enabled ? T("已启用") : T("已停用")) +
        detailRow(T("上次登录"), row.last_login) +
        detailRow(T("创建时间"), fmtDate(row.created_at)) +
        detailRow(T("备注"), row.note);
      acts = TH("<button class=\"adm-btn primary\" data-d=\"edit\">编辑用户</button>") +
        (row.id === SELF_ID ? '' : TH("<button class=\"adm-btn\" data-d=\"toggle\">{0}</button><button class=\"adm-btn danger\" data-d=\"udel\">删除用户</button>", row.enabled ? T("停用") : T("启用")));
    } else if (kind === 'token') {
      title = row.name || T("令牌详情");
      var tst = !row.enabled ? T("已停用")
        : (row.expired ? T("已过期")
        : (row.permanent ? T("有效 · 永久")
        : (TF("剩余 {0} 天", row.days_left != null ? row.days_left : '?'))));
      kv = detailRow(T("名称"), row.name) +
        detailRow(T("所属用户"), row.nickname || row.username) +
        detailRow(T("状态"), tst) +
        detailRow(T("调用次数"), row.use_count) +
        detailRow(T("最近使用"), row.last_used) +
        detailRow(T("创建时间"), row.created_at) +
        detailRow(T("过期时间"), row.permanent ? T("永久") : (row.expires_at_text || row.expires_at));
      // 默认令牌的「停用/吊销」是假的：default_token() 每次取提示词都会
      // 把 enabled 拉回 1，吊销后也用同一个派生值重建。给它换成「重置」
      // （rotate_default：版本号 +1，旧值再也派生不出来）。
      // 手机上列表只露「详情」，所以这里必须给对，否则手机端无有效操作。
      acts = TH("<button class=\"adm-btn\" data-d=\"calls\">调用记录</button>") + (row.is_default
        ? TH("<button class=\"adm-btn primary\" data-d=\"rotate\">重置令牌</button>")
        : TH("<button class=\"adm-btn\" data-d=\"toggle\">{0}</button><button class=\"adm-btn danger\" data-d=\"revoke\">吊销令牌</button>", row.enabled ? T("停用") : T("启用")));
    }

    var body = '<dl class="adm-kv">' + kv + '</dl>' +
      '<div class="adm-detail-acts">' + acts + '</div>';

    // 桌面走抽屉、手机走整页。之前这里只写了整页分支：
    // 而 #panel-detail 在桌面是 display:none，于是桌面点「名称」会得到
    // 一片空白（所有 panel 都被隐藏了）。两处都要能落地。
    var box;
    if (isMobile()) {
      $('#detailTitle').textContent = title;
      $('#detailBody').innerHTML = body;
      $$('.adm-panel').forEach(function (x) { x.hidden = x.id !== 'panel-detail'; });
      $('#panel-detail').hidden = false;
      try { document.body.classList.add('adm-detail-open'); } catch (e) {}
      window.scrollTo(0, 0);
      box = $('#detailBody');
    } else {
      drawer.open(title, body);
      box = $('#drawerBody');
    }

    // 按钮各自绑定（用闭包拿到当前行）
    $$('[data-d]', box).forEach(function (b) {
      b.addEventListener('click', function () {
        var act = b.getAttribute('data-d');
        if (act === 'edit') {
          if (kind === 'doc') openDocEditor(row);
          else if (kind === 'family') openFamEditor(row);
          else if (kind === 'user') openUserEditor(row, userMeta);
        }
        else if (act === 'rerun') {
          location.href = PREFIX + '/?q=' + encodeURIComponent(row.q || '');
        }
        else if (act === 'restore') {
          post('/trash/' + row.id + '/restore', {}).then(function () {
            toast(T("已恢复")); closeDetail(); loadTrash();
          }).catch(function (e) { toast(e.message); });
        }
        else if (act === 'purge') {
          if (!confirm(T("彻底删除后无法恢复，原件和阅读记录都会清掉。确定继续？"))) return;
          del('/trash/' + row.id).then(function () {
            toast(T("已彻底删除")); closeDetail(); loadTrash();
          }).catch(function (e) { toast(e.message); });
        }
        else if (act === 'rename') {
          var to = prompt(TF("把「{0}」改成：（输已存在的名字即可合并）", row.name), row.name);
          if (to === null) return;
          to = to.trim();
          if (!to || to === row.name) return;
          post('/admin/tags/rename', { from: row.name, to: to }).then(function (r) {
            toast(TF("已更新 {0} 份文档", r.updated)); closeDetail(); loadTags();
          }).catch(function (e) { toast(e.message); });
        }
        else if (act === 'tdel') {
          if (!confirm(TF("从所有文档上摘掉「{0}」？文档本身不受影响。", row.name))) return;
          del('/admin/tags?name=' + encodeURIComponent(row.name)).then(function (r) {
            toast(TF("已从 {0} 份文档上摘除", r.updated)); closeDetail(); loadTags();
          }).catch(function (e) { toast(e.message); });
        }
        else if (act === 'udel') {
          if (!confirm(TF("删除用户「{0}」？\n他上传的文档会保留。", row.nickname || row.username))) return;
          del('/users/' + row.id).then(function () {
            toast(T("已删除")); closeDetail(); loadUsers();
          }).catch(function (e) { toast(e.message); });
        }
        else if (act === 'open') {
          // 同一标签页跳（不再新开一页）：阅读页左上角返回能回到这里。
          // back= 带上「从哪个 tab 进来的」，回来还是这一屏
          // （管理页的 tab 记在 #hash 里，所以 back 里要带 hash）。
          if (kind === 'doc') location.href = PREFIX + '/r/' + row.id + '?back=' + backTo('docs');
          else if (kind === 'share') window.open(PREFIX + '/s/' + row.token, '_blank');
          else if (kind === 'audit') location.href = PREFIX + '/r/' + row.target_id + '?back=' + backTo(current);
          else if (kind === 'family') location.href = PREFIX + '/?topic=' + encodeURIComponent(row.id);
          else if (kind === 'call' && row.doc_id) location.href = PREFIX + '/r/' + row.doc_id + '?back=' + backTo('tokens');
        } else if (act === 'history') { openDocHistory(row); }
        else if (act === 'visits') { openShareVisits(row); }
        else if (act === 'calls') {
          if (!$('#drawerWrap').hidden) drawer.close();
          if (!$('#panel-detail').hidden) closeDetail();
          enterCalls(row, false);
        }
        else if (act === 'revoke') {
          if (kind === 'share') {
            if (!confirm(T("撤销这个分享链接？撤销后旧链接立即失效。"))) return;
            del('/shares/' + row.id).then(function () {
              toast(T("已撤销")); closeDetail(); loadShares();
            }).catch(function (e) { toast(e.message); });
          } else if (kind === 'token') {
            if (!confirm(T("吊销这个令牌？使用它的智能体会立即失效。"))) return;
            del('/agent/tokens/' + row.id).then(function () {
              toast(T("已吊销")); closeDetail(); loadTokens();
            }).catch(function (e) { toast(e.message); });
          }
        } else if (act === 'rotate') {
          if (!confirm(T("重置默认令牌？\n旧令牌立即失效，下次复制提示词会得到新的。"))) return;
          post('/agent/tokens/rotate', {}).then(function () {
            toast(T("已重置")); closeDetail(); loadTokens();
          }).catch(function (e) { toast(e.message); });
        } else if (act === 'toggle') {
          if (kind === 'user') {
            post('/users/' + row.id + '/update', { enabled: !row.enabled }).then(function () {
              toast(row.enabled ? T("已停用") : T("已启用")); closeDetail(); loadUsers();
            }).catch(function (e) { toast(e.message); });
          } else {
            post('/agent/tokens/' + row.id + '/toggle', { enabled: !row.enabled })
              .then(function () { toast(row.enabled ? T("已停用") : T("已启用")); closeDetail(); loadTokens(); })
              .catch(function (e) { toast(e.message); });
          }
        }
      });
    });
  }

  function closeDetail() {
    $('#panel-detail').hidden = true;
    try { document.body.classList.remove('adm-detail-open'); } catch (e) {}
    // 桌面端用的是抽屉：详情操作（停用/吊销/重置）做完也要把它关掉，
    // 否则抽屉里留着一份过期数据，用户看着像没生效。
    if (!$('#drawerWrap').hidden) drawer.close();
    var back = detailFrom || 'stats';
    $$('.adm-panel').forEach(function (x) { x.hidden = x.id !== 'panel-' + back; });
    // 恢复滚动位置（详情页前存过）
    var st = readState();
    if (st && st.scroll && st.scroll[back] != null) setPanelScroll(back, st.scroll[back]);
    // calls 不是真 tab：回到它时页签高亮仍留在「令牌」上
    current = back === 'calls' ? 'tokens' : back;
    detailFrom = '';
  }

  // 手机端：点整行进整页详情（桌面端不生效，桌面仍走行内按钮/名称）
  function mrowOf(kind, id) {
    var list, key = 'id';
    if (kind === 'doc') list = docState.items;
    else if (kind === 'audit') { list = audState.items; key = 'created_at'; }
    else if (kind === 'search') list = srchState.items;
    else if (kind === 'share') list = shareState.items;
    else if (kind === 'user') list = usersState.items;
    else if (kind === 'token') list = tokState.items;
    else if (kind === 'call') list = callsState.items;
    else if (kind === 'trash') list = trashState.items;
    else if (kind === 'tag') { list = tagState.items; key = 'name'; }
    else if (kind === 'family') list = famState.items;
    if (!list || !list.length) return null;
    for (var i = 0; i < list.length; i++) {
      if (String(list[i][key]) === String(id)) return list[i];
    }
    return null;
  }

  document.addEventListener('click', function (e) {
    if (!isMobile()) return;
    if (!$('#panel-detail').hidden) return;
    var tr = e.target.closest ? e.target.closest('tr[data-mrow]') : null;
    if (!tr) return;
    // 行内还留着可点的东西（名称链接、徽标里的链接）→ 让它们自己处理
    if (e.target.closest('button, a, input, select, label')) return;
    var href = tr.getAttribute('data-href');
    if (href) { location.href = href; return; }
    var kind = tr.getAttribute('data-mrow');
    var row = mrowOf(kind, tr.getAttribute('data-id'));
    if (row) openDetail(kind, row);
  });

  function openDocHistory(row) {
    api('/admin/doc/' + row.id + '/history').then(function (d) {
      var html = '<div class="adm-hist">' + (d.items.length ? d.items.map(function (h) {
        return '<div class="adm-hist-item">' +
          '<span class="adm-hist-time">' + esc(h.created_at) + '</span>' +
          '<span class="adm-hist-who">' + esc(h.username || '—') + '</span>' +
          '<span class="adm-hist-act">' + esc(h.action_label) + '</span>' +
          '<span class="adm-hist-detail">' + esc(h.detail || '') + '</span>' +
          '</div>';
      }).join('') : TH("<p class=\"adm-empty\">还没有操作记录</p>")) + '</div>';
      if (isMobile()) {
        $('#detailTitle').textContent = T("操作记录");
        $('#detailBody').innerHTML =
          '<div class="adm-detail-hist">' + html + '</div>';
      } else {
        drawer.open(TF("操作记录 · {0}", d.doc.title), html);
      }
    }).catch(function (e) { toast(e.message); });
  }

  function openShareVisits(row) {
    api('/shares/' + row.id + '/visits').then(function (d) {
      var srow = d.share;
      var head = TH("<div class=\"adm-note-line\" style=\"margin-bottom:10px\">范围：{0}<br>分享人：{1}<br>浏览 {2} 次 · 下载 {3} 次 · {4}{5}</div>", srow.scope === 'family' ? TF("专题「{0}」共 {1} 份", esc(srow.family), srow.doc_count || 0) : T("单份文档"), esc(srow.created_by_name || '—'), srow.views || 0, srow.downloads || 0, srow.permanent ? T("永久有效") : TF("过期 {0}", esc(srow.expires_at_text || '')), srow.has_password ? T(" · 有密码") : '');
      var list = d.items.length ? d.items.map(function (v) {
        return '<div class="adm-hist-item">' +
          '<span class="adm-hist-time">' + esc(v.created_at) + '</span>' +
          '<span class="adm-hist-who">' + ipCell(v.ip, v.ip_region) + '</span>' +
          '<span class="adm-hist-act">' + (v.action === 'download' ? T("下载") : T("浏览")) + '</span>' +
          '<span class="adm-hist-detail">' + esc(String(v.ua || '').slice(0, 80)) + '</span>' +
          '</div>';
      }).join('') : TH("<p class=\"adm-empty\">还没有人访问</p>");
      if (isMobile()) {
        $('#detailTitle').textContent = T("访问记录");
        $('#detailBody').innerHTML = head + '<div class="adm-detail-hist adm-hist">' + list + '</div>';
      } else {
        drawer.open(TF("访问记录 · {0}", srow.title), head + '<div class="adm-hist">' + list + '</div>');
      }
    }).catch(function (e) { toast(e.message); });
  }

  $('#detailBack').addEventListener('click', closeDetail);
  // 手机返回键 / 浏览器后退
  window.addEventListener('popstate', function () {
    if (!$('#panel-detail').hidden) closeDetail();
  });

  // ---------------- 分页切换 ----------------
  //
  // 两种形态，同一份页面：
  //   · 桌面：11 个页签 + #hash（切页不刷新，能贴链接）
  //   · 手机：没有空间放 11 个页签，改成「目录页 /admin + 每个分区一条
  //     真实路由 /admin/<key>」。带路径的目的：返回键、书签、浏览器历史
  //     都能正常工作，不用靠前端自己记「刚才是从哪进来的」。
  // 手机上用 #hash 进（老书签 / 测试）也认——统一在 boot 里归一成路径。
  var current = 'stats';
  var loaded = {};
  var TABS = ['stats', 'docs', 'families', 'audit', 'searches', 'shares',
              'users', 'tokens', 'tags', 'trash', 'tasks'];
  var TAB_LABEL = {};
  // 目录分组：label 在定义时就过 T()，这样 i18n 抽取脚本能拿到字面量
  var MENU_GROUPS = [
    { label: T('内容'), keys: ['stats', 'docs', 'families', 'tags', 'trash'] },
    { label: T('人与访问'), keys: ['users', 'tokens', 'shares', 'audit', 'searches'] },
    { label: T('系统'), keys: ['tasks'] }
  ];

  function tabLabel(k) {
    if (!TAB_LABEL[k]) {
      var b = document.querySelector('.adm-tab[data-tab="' + k + '"]');
      TAB_LABEL[k] = b ? b.textContent.trim() : k;
    }
    return TAB_LABEL[k];
  }

  // 当前地址要求哪个分区（/admin/docs 或 /admin#docs）。
  function tabFromLocation() {
    var rel = location.pathname;
    if (PREFIX && rel.indexOf(PREFIX) === 0) rel = rel.slice(PREFIX.length);
    var m = rel.match(/^\/admin\/([A-Za-z]+)\/?$/);
    if (m) return m[1];
    return (location.hash || '').replace('#', '');
  }

  function renderMenu() {
    var box = $('#admMenu');
    if (!box) return;
    box.innerHTML = MENU_GROUPS.map(function (g) {
      var btns = g.keys.filter(function (k) { return TABS.indexOf(k) >= 0; });
      if (!btns.length) return '';
      return '<div class="adm-menu-grp"><div class="adm-menu-h">' +
        esc(g.label) + '</div>' + btns.map(function (k) {
          return '<button type="button" class="adm-menu-item" data-mtab="' + esc(k) + '">' +
            '<span>' + esc(tabLabel(k)) + '</span>' +
            '<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">' +
            '<path d="M9.4 4.8 16.8 12l-7.4 7.2" fill="none" stroke="currentColor" ' +
            'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
            '</button>';
        }).join('') + '</div>';
    }).join('');
    $$('#admMenu [data-mtab]').forEach(function (b) {
      b.addEventListener('click', function () {
        var k = b.getAttribute('data-mtab');
        // push 而不是 replace：手机返回键能从分区退回目录
        if (history.pushState) history.pushState(null, '', PREFIX + '/admin/' + k);
        fromMenu = true;
        switchTab(k, { noUrl: true });
      });
    });
  }

  function switchTab(name, opts) {
    opts = opts || {};
    if (name !== 'menu' && TABS.indexOf(name) < 0) name = 'menu';
    // 离开当前分页前，把它的筛选/页码/滚动位置存下来
    if (current && current !== name) saveState();
    current = name;
    $$('.adm-tab').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-tab') === name);
    });
    $$('.adm-panel').forEach(function (p) {
      p.hidden = p.id !== 'panel-' + name;
    });
    // 手机走「目录页 + 独立分区路由」：body 上两个标记
    //   adm-mobile 手机端（页签条整条藏掉）
    //   adm-sub    正在某个分区里（显示「‹ 返回 + 分区名」，藏掉页头的返回）
    var mob = !!isMobile();
    try {
      document.body.classList.toggle('adm-mobile', mob);
      document.body.classList.toggle('adm-sub', mob && name !== 'menu');
      document.body.classList.remove('adm-detail-open');
      document.body.classList.remove('adm-hide-mobbar');
    } catch (e) {}
    var bar = $('#mobBar');
    if (bar) {
      bar.hidden = !mob || name === 'menu';
      $('#mobTitle').textContent = name === 'menu' ? '' : tabLabel(name);
    }
    if (name === 'menu') {
      renderMenu();
      window.scrollTo(0, 0);
    } else if (mob) {
      // 手机整页滚动：换分区要回到顶部（上一个分区的滚动位置不该带过来）
      window.scrollTo(0, 0);
    }
    try { sessionStorage.setItem('adm:tab', name); } catch (e) {}
    // 懒加载：第一次进这个分页才请求
    if (name !== 'menu' && !loaded[name]) {
      loaded[name] = true;
      ({ stats: loadStats, docs: loadDocs, audit: loadAudit, searches: loadSearches,
         shares: loadShares, users: loadUsers, tokens: loadTokens,
         trash: loadTrash, tags: loadTags, families: loadFamilies,
         tasks: loadTasks })[name]();
    }
    if (!opts.noUrl && history.replaceState) {
      // 地址写全：只写 '#docs' 在 /admin/users 这种路径上会变成
      // /admin/users#docs（路径里还留着上一个分区），刷新就不对了。
      if (isMobile()) {
        history.replaceState(null, '', PREFIX + '/admin' + (name === 'menu' ? '' : '/' + name));
      } else {
        history.replaceState(null, '', PREFIX + '/admin#' + name);
      }
    }
  }
  $('#admTabs').addEventListener('click', function (e) {
    var b = e.target.closest('[data-tab]');
    if (b) switchTab(b.getAttribute('data-tab'));
  });
  // 返回目录：从目录点进分区的 → history.back()（浏览历史自然退一步）；
  // 直接深链 /admin/docs 进来的 → replace 成 /admin（history.back 会离开管理页）。
  var fromMenu = false;
  $('#mobBack').addEventListener('click', function (e) {
    e.preventDefault();
    if (fromMenu) {
      fromMenu = false;
      history.back();
      return;
    }
    if (history.replaceState) {
      history.replaceState(null, '', PREFIX + '/admin');
      switchTab('menu', { noUrl: true });
    } else {
      location.href = PREFIX + '/admin';
    }
  });

  // 浏览器前进/后退、或者直接改地址栏 hash 时也要切分页。
  // 之前只监听点击，结果「#docs 改成 #tokens」页面纹丝不动，
  // 用户以为卡住了（书签/分享链接也失效）。
  function onLocationChange() {
    var name = tabFromLocation();
    if (isMobile()) {
      var ok = TABS.indexOf(name) >= 0;
      var want = ok ? name : 'menu';
      if (want !== current) switchTab(want, { noUrl: true });
    } else if (name && name !== current) {
      switchTab(name, { noUrl: true });
    }
  }
  window.addEventListener('hashchange', onLocationChange);
  window.addEventListener('popstate', onLocationChange);

  // ================= 统计 =================
  function barRow(name, count, max, unit, jade) {
    var pct = max > 0 ? Math.max(2, Math.round(count / max * 100)) : 0;
    return '<div class="adm-bar-row">' +
      '<span class="adm-bar-name" title="' + esc(name) + '">' + esc(name) + '</span>' +
      '<span class="adm-bar-track"><i class="adm-bar-fill' + (jade ? ' jade' : '') +
      '" style="width:' + pct + '%"></i></span>' +
      '<span class="adm-bar-num">' + esc(count) + (unit || '') + '</span></div>';
  }

  function loadStats() {
    api('/admin/stats').then(function (d) {
      // 空间量级：小于 1 MB 时不能再显示「0 MB」（854 B → 0 MB 看着像坏了）
      var b = Number(d.bytes || 0);
      var sizeVal, sizeUnit;
      if (b < 1048576) { sizeVal = Math.max(0, Math.round(b / 1024)); sizeUnit = 'KB'; }
      else if (b < 1073741824) { sizeVal = (b / 1048576).toFixed(1); sizeUnit = 'MB'; }
      else { sizeVal = (b / 1073741824).toFixed(2); sizeUnit = 'GB'; }
      if (b < 1024) { sizeVal = b; sizeUnit = 'B'; }

      var cards = [
        [T("文档总数"), d.docs, '', TF("文件 {0} 份", d.docs)],
        [T("占用空间"), sizeVal, sizeUnit, TF("合计 {0}", fmtSize(d.bytes))],
        [T("专题数"), d.families, '', T("按文件夹自动归组")],
        [T("总页数"), d.pages, '', TF("{0} 字符", d.chars)],
        [T("OCR 文档"), d.ocr_docs, '', T("扫描件识别的")],
        [T("用户"), d.users.active, '', TF("共 {0} 个", d.users.total)],
        [T("分享链接"), d.shares.live, '', TF("共 {0} 个，浏览 {1} 次", d.shares.total, d.shares.visits)],
        [T("审计记录"), d.audit.total, '', TF("智能体调用 {0} 次", d.agent.calls)]
      ];
      $('#statCards').innerHTML = cards.map(function (c) {
        return '<div class="adm-card"><p class="adm-card-k">' + esc(c[0]) + '</p>' +
          '<div class="adm-card-v">' + esc(c[1]) +
          (c[2] ? '<small>' + esc(c[2]) + '</small>' : '') + '</div>' +
          '<div class="adm-card-sub">' + esc(c[3]) + '</div></div>';
      }).join('');

      var maxK = Math.max.apply(null, d.by_kind.map(function (x) { return x.count; }).concat([1]));
      $('#statKinds').innerHTML = d.by_kind.length
        ? d.by_kind.map(function (x) {
            var row = barRow(kindLabel(x.key), x.count, maxK, '', false);
            // 条形图右边只放份数，占用空间放 tooltip，避免一行挤太多数字
            return row.replace('class="adm-bar-name"',
              'class="adm-bar-name" title="' + esc(x.mb + ' MB') + '"');
          }).join('')
        : TH("<p class=\"adm-empty\">暂无数据</p>");

      var maxS = Math.max.apply(null, d.by_status.map(function (x) { return x.count; }).concat([1]));
      $('#statStatus').innerHTML = d.by_status.length
        ? d.by_status.map(function (x) {
            return barRow(STATUS_LABEL[x.key] || x.key || T("未知"), x.count, maxS, '', true);
          }).join('')
        : TH("<p class=\"adm-empty\">暂无数据</p>");

      $('#statFamilies').innerHTML = d.top_families.length
        ? d.top_families.map(function (x) {
            return '<tr data-mrow="doc" data-href="' + PREFIX +
              '/?family=' + encodeURIComponent(x.key) + '"><td><a class="adm-title-cell" href="' + PREFIX +
              '/?family=' + encodeURIComponent(x.key) + '">' + esc(x.key) + '</a></td>' +
              '<td class="num">' + x.count + '</td><td class="num">' + x.mb + ' MB</td>' +
              '<td class="m-only"><div class="m-1"><a href="' + PREFIX +
              '/?family=' + encodeURIComponent(x.key) + '">' + esc(x.key) + '</a></div>' +
              '<div class="m-2">' + TF("{0} 份 · {1} MB", x.count, x.mb) + '</div></td></tr>';
          }).join('')
        : TH("<tr><td colspan=\"3\" class=\"adm-empty\">暂无数据</td></tr>");

      $('#statTopDocs').innerHTML = d.top_docs.length
        ? d.top_docs.map(function (x) {
            return '<tr data-mrow="doc" data-href="' + PREFIX + '/r/' + esc(x.id) +
              '?back=' + backTo('stats') + '"><td><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
              '?back=' + backTo('stats') + '">' + esc(dt(x)) + '</a></td>' +
              '<td class="num">' + fmtSize(x.size) + '</td>' +
              '<td class="num">' + (x.page_count || 0) + '</td>' +
              '<td class="m-only"><div class="m-1"><a href="' + PREFIX + '/r/' + esc(x.id) +
              '?back=' + backTo('stats') + '">' + esc(dt(x)) + '</a></div>' +
              '<div class="m-2">' + TF("{0} · {1} 页", fmtSize(x.size), x.page_count || 0) + '</div></td></tr>';
          }).join('')
        : TH("<tr><td colspan=\"3\" class=\"adm-empty\">暂无数据</td></tr>");

      // 阅读统计：来自 audit_logs 聚合，不另建计数表
      api('/admin/popular?days=30&limit=10').then(function (p) {
        $('#statPopularHint').textContent =
          TF("近 30 天 · 阅读 {0} 次 / 下载 {1} 次 / {2} 人", p.total_views, p.total_downloads, p.active_users);
        $('#statPopular').innerHTML = p.items.length
          ? p.items.map(function (x) {
              return '<tr data-mrow="doc" data-href="' + PREFIX + '/r/' + esc(x.id) +
                '?back=' + backTo('stats') + '"><td><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
                '?back=' + backTo('stats') + '">' + esc(dt(x)) + '</a></td>' +
                '<td class="num">' + x.views + '</td>' +
                '<td class="num">' + x.downloads + '</td>' +
                '<td class="m-only"><div class="m-1"><a href="' + PREFIX + '/r/' + esc(x.id) +
                '?back=' + backTo('stats') + '">' + esc(dt(x)) + '</a></div>' +
                '<div class="m-2">' + TF("{0} 阅读 · {1} 下载", x.views, x.downloads) + '</div></td></tr>';
            }).join('')
          : TH("<tr><td colspan=\"3\" class=\"adm-empty\">还没有阅读记录</td></tr>");
      }).catch(function () {
        $('#statPopular').innerHTML =
          TH("<tr><td colspan=\"3\" class=\"adm-empty\">统计加载失败</td></tr>");
      });

      var fb = $('#statFailedBox');
      if (d.failed_docs.length) {
        fb.hidden = false;
        $('#statFailed').innerHTML = d.failed_docs.map(function (x) {
          return '<tr data-mrow="doc" data-href="' + PREFIX + '/r/' + esc(x.id) +
            '?back=' + backTo('stats') + '"><td><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
            '?back=' + backTo('stats') + '">' + esc(dt(x)) + '</a></td>' +
            '<td style="color:var(--ink-4);font-size:12px">' + esc(x.error || '—') + '</td>' +
            '<td class="m-only"><div class="m-1"><a href="' + PREFIX + '/r/' + esc(x.id) +
            '?back=' + backTo('stats') + '">' + esc(dt(x)) + '</a></div>' +
            '<div class="m-2">' + esc((x.error || '—').slice(0, 60)) + '</div></td></tr>';
        }).join('');
      } else {
        fb.hidden = true;
      }
    }).catch(function (e) {
      $('#statCards').innerHTML = '<p class="adm-empty">' + esc(e.message) + '</p>';
    });
  }

  // ================= 文档 =================
  var docState = { q: '', kind: '', status: '', ocr: '', sort: 'new',
                   offset: 0, limit: 50, total: 0, items: [], loading: false,
                   families: [] };

  // append=true 时把新数据追加到现有行后面（手机滚动加载用），
  // 否则整表替换（桌面翻页、改筛选条件）
  function loadDocs(append) {
    if (docState.loading) return;
    if (append && docState.items.length >= docState.total) return;   // 已经到底
    docState.loading = true;
    var qs = ['limit=' + docState.limit, 'offset=' + docState.offset,
      'sort=' + docState.sort];
    if (docState.q) qs.push('q=' + encodeURIComponent(docState.q));
    if (docState.kind) qs.push('kind=' + encodeURIComponent(docState.kind));
    if (docState.status) qs.push('status=' + encodeURIComponent(docState.status));
    if (docState.ocr) qs.push('ocr=' + encodeURIComponent(docState.ocr));

    api('/admin/docs?' + qs.join('&')).then(function (d) {
      docState.total = d.total;
      $('#docCount').textContent = TF("共 {0} 份", d.total);
      docState.families = d.families || [];

      // 首次拿到枚举后填下拉
      var ks = $('#docKind');
      if (ks.options.length <= 1) {
        d.kinds.forEach(function (k) {
          var o = document.createElement('option');
          o.value = k.key; o.textContent = kindLabel(k.key) + '（' + k.count + '）';
          ks.appendChild(o);
        });
      }
      var ss = $('#docStatus');
      if (ss.options.length <= 1) {
        d.statuses.forEach(function (k) {
          var o = document.createElement('option');
          o.value = k.key; o.textContent = (STATUS_LABEL[k.key] || k.key || T("未知")) + '（' + k.count + '）';
          ss.appendChild(o);
        });
      }
      // 下拉选项是接口返回后才有的。恢复会话状态时如果选项还不存在，
      // select.value = "xxx" 会静默失败（选项不存在），刷新后筛选就"丢"了。
      // 所以选项填完后再套用一次。
      reapplySavedSelects('docs');

      // 累积的 items 用于「加载更多后仍能找到某一行的数据」（详情/编辑要按 id 取）
      docState.items = append ? docState.items.concat(d.items) : d.items.slice();

      var rowsHtml = d.items.length ? d.items.map(function (x) {
        return TH("<tr data-mrow=\"doc\" data-id=\"{12}\"><td class=\"col-title\"><a class=\"adm-title-cell\" href=\"{0}/r/{1}?back={2}\" title=\"{3}\">{4}</a></td><td class=\"col-kind\">{5}</td><td class=\"col-family\">{6}</td><td class=\"col-owner\">{7}</td><td class=\"col-status\">{8}</td><td class=\"col-size num\">{9}</td><td class=\"col-pages num\">{10}</td><td class=\"col-time\">{11}</td><td class=\"col-act\"><button class=\"adm-btn sm only-mobile-btn\" data-detail=\"{12}\">详情</button><button class=\"adm-btn sm only-desktop-btn\" data-doc=\"{13}\">编辑</button></td><td class=\"m-only\"><div class=\"m-1\">{4}</div><div class=\"m-2\">{6} · {14} · {15}</div></td></tr>", PREFIX, esc(x.id), backTo('docs'), esc(dt(x)), esc(dt(x)), esc(kindLabel(x.kind)), esc(x.family || '—'), esc(x.owner_name || '—'), statusBadge(x.status), fmtSize(x.size), x.page_count || 0, esc(fmtDate(x.created_at)), esc(x.id), esc(x.id), x.page_count ? TF("{0} 页", x.page_count) : '', statusBadge(x.status));
      }).join('') : TH("<tr><td colspan=\"9\" class=\"adm-empty\">没有符合条件的文档</td></tr>");

      if (append) {
        $('#docRows').insertAdjacentHTML('beforeend', rowsHtml);
      } else {
        $('#docRows').innerHTML = rowsHtml;
      }

      var page = Math.floor(docState.offset / docState.limit) + 1;
      var pages = Math.max(1, Math.ceil(d.total / docState.limit));
      $('#docPageInfo').textContent = page + ' / ' + pages;
      $('#docPrev').disabled = docState.offset <= 0;
      $('#docNext').disabled = docState.offset + docState.limit >= d.total;

      // 绑定事件只绑「新加的行」，避免重复绑定导致一次点击触发多次
      var scope = append ? $('#docRows') : $('#docRows');
      docState.loading = false;

      var findDoc = function (id) {
        return docState.items.filter(function (x) { return x.id === id; })[0];
      };
      // 只在尚未绑定过的按钮上挂事件（用 dataset 标记），
      // 否则每次「加载更多」都会把老行重新绑一遍 → 点一次弹多个抽屉
      $$('#docRows [data-doc]').forEach(function (b) {
        if (b.dataset.bound) return;
        b.dataset.bound = '1';
        b.addEventListener('click', function () {
          openDocEditor(findDoc(b.getAttribute('data-doc')));
        });
      });
      $$('#docRows [data-detail]').forEach(function (b) {
        if (b.dataset.bound) return;
        b.dataset.bound = '1';
        b.addEventListener('click', function () {
          openDetail('doc', findDoc(b.getAttribute('data-detail')));
        });
      });
    }).catch(function (e) {
      docState.loading = false;
      if (!append) {
        $('#docRows').innerHTML = '<tr><td colspan="9" class="adm-empty">' + esc(e.message) + '</td></tr>';
      }
    });
  }

  function openDocEditor(x) {
    if (!x) return;
    var kinds = ['pdf', 'word', 'ppt', 'excel', 'text', 'markdown', 'html',
      'image', 'patent', 'standard', 'courseware', 'contract', 'report',
      'manual', 'other'];
    var statuses = ['', 'pending', 'parsing', 'ready', 'failed'];

    var html =
      TH("<div class=\"adm-form-row\"><label class=\"adm-field\"><span>标题</span><input id=\"edTitle\" value=\"{0}\"></label><label class=\"adm-field\"><span>类型</span><select id=\"edKind\">{1}</select></label></div><div class=\"adm-form-row\"><label class=\"adm-field\"><span>专题</span><select id=\"edFamily\"><option value=\"\">未归类</option>{2}</select></label><label class=\"adm-field\"><span>批次</span><input id=\"edBatch\" value=\"{3}\"></label></div><div class=\"adm-form-row\"><label class=\"adm-field\"><span>标准号 / 专利号</span><input id=\"edDocNo\" value=\"{4}\"></label><label class=\"adm-field\"><span>年份</span><input id=\"edYear\" value=\"{5}\"></label></div><label class=\"adm-field\"><span>标签（逗号分隔）</span><input id=\"edTags\" value=\"{6}\"></label><div class=\"adm-form-row\"><label class=\"adm-field\"><span>解析状态</span><select id=\"edStatus\">{7}</select></label><label class=\"adm-field\"><span>OCR</span><select id=\"edOcr\"><option value=\"0\"{8}>否</option><option value=\"1\"{9}>是</option></select></label></div><label class=\"adm-field\"><span>备注</span><textarea id=\"edNote\">{10}</textarea></label><label class=\"adm-field\"><span>失败原因</span><input id=\"edError\" value=\"{11}\" placeholder=\"解析失败时的原因\"></label><div class=\"adm-note-line\" style=\"margin:4px 0 10px\">文件 {12} · {13} 页 · {14} 字符 · 入库 {15}{16}</div><div class=\"adm-form-actions\"><button class=\"adm-btn primary\" id=\"edSave\">保存</button><button class=\"adm-btn\" id=\"edReparse\">重新解析</button><button class=\"adm-btn\" id=\"edHistory\">操作记录</button><button class=\"adm-btn danger\" id=\"edDelete\">删除</button></div>", esc(x.title), kinds.map(function (k) {
            return '<option value="' + k + '"' + (k === x.kind ? ' selected' : '') + '>' +
              esc(kindLabel(k)) + '</option>';
          }).join(''), (docState.families || []).map(function (f) {
            return '<option value="' + esc(f.id) + '"' +
              (f.id === x.family_id ? ' selected' : '') + '>' +
              esc(f.name) + '（' + f.count + '）</option>';
          }).join(''), esc(x.batch || ''), esc(x.doc_no || ''), esc(x.year || ''), esc((x.tags || []).join(',')), statuses.map(function (k) {
            return '<option value="' + k + '"' + (k === (x.status || '') ? ' selected' : '') + '>' +
              esc(STATUS_LABEL[k] || k) + '</option>';
          }).join(''), !x.ocr ? ' selected' : '', x.ocr ? ' selected' : '', esc(x.note || ''), esc(x.error || ''), fmtSize(x.size), x.page_count || 0, x.char_count || 0, esc(fmtDate(x.created_at)), x.sha256 ? ' · SHA256 ' + esc(String(x.sha256).slice(0, 16)) + '…' : '');

    drawer.open(T("编辑文档"), html);

    $('#edSave').addEventListener('click', function () {
      var body = {
        title: $('#edTitle').value.trim(),
        kind: $('#edKind').value,
        family_id: $('#edFamily').value,
        batch: $('#edBatch').value.trim(),
        doc_no: $('#edDocNo').value.trim(),
        year: $('#edYear').value.trim(),
        tags: $('#edTags').value,
        status: $('#edStatus').value,
        ocr: $('#edOcr').value === '1',
        note: $('#edNote').value,
        error: $('#edError').value
      };
      post('/admin/doc/' + x.id + '/patch', body).then(function () {
        toast(T("已保存"));
        drawer.close();
        loadDocs();
      }).catch(function (e) { toast(e.message); });
    });

    $('#edReparse').addEventListener('click', function () {
      post('/doc/' + x.id + '/reparse', {}).then(function () {
        toast(T("已加入解析队列"));
        loadDocs();
      }).catch(function (e) { toast(e.message); });
    });

    $('#edHistory').addEventListener('click', function () {
      api('/admin/doc/' + x.id + '/history').then(function (d) {
        var html = '<div class="adm-hist">' + (d.items.length ? d.items.map(function (h) {
          return '<div class="adm-hist-item">' +
            '<span class="adm-hist-time">' + esc(h.created_at) + '</span>' +
            '<span class="adm-hist-who">' + esc(h.username || '—') + '</span>' +
            '<span class="adm-hist-act">' + esc(h.action_label) + '</span>' +
            '<span class="adm-hist-detail">' + esc(h.detail || '') + '</span>' +
            '</div>';
        }).join('') : TH("<p class=\"adm-empty\">还没有操作记录</p>")) + '</div>';
        drawer.open(TF("操作记录 · {0}", d.doc.title), html);
      }).catch(function (e) { toast(e.message); });
    });

    $('#edDelete').addEventListener('click', function () {
      if (!confirm(TF("删除「{0}」？\n原文件与索引会一起删除，不可恢复。", x.title))) return;
      del('/doc/' + x.id).then(function () {
        toast(T("已删除"));
        drawer.close();
        loadDocs();
      }).catch(function (e) { toast(e.message); });
    });
  }

  // 筛选事件
  var docTimer = null;
  $('#docQ').addEventListener('input', function () {
    clearTimeout(docTimer);
    docTimer = setTimeout(function () {
      docState.q = $('#docQ').value.trim();
      docState.offset = 0;
      docState.items = [];        // 改筛选就从头来，不能和旧结果混在一起
      loadDocs();
    }, 280);
  });
  ['docKind', 'docStatus', 'docOcr', 'docSort'].forEach(function (id) {
    $('#' + id).addEventListener('change', function () {
      docState.kind = $('#docKind').value;
      docState.status = $('#docStatus').value;
      docState.ocr = $('#docOcr').value;
      docState.sort = $('#docSort').value;
      docState.offset = 0;
      docState.items = [];
      loadDocs();
    });
  });
  $('#docPrev').addEventListener('click', function () {
    docState.offset = Math.max(0, docState.offset - docState.limit);
    docState.items = [];
    loadDocs();
  });
  $('#docNext').addEventListener('click', function () {
    if (docState.offset + docState.limit < docState.total) {
      docState.offset += docState.limit;
      docState.items = [];
      loadDocs();
    }
  });
  // 手机：滑到底自动加载下一批（桌面保留翻页，见 isMobile 的说明）
  onNearBottom($('#panel-docs .adm-table-wrap'), function () {
    if (docState.items.length >= docState.total) return;
    docState.offset += docState.limit;
    loadDocs(true);
  });

  // ================= 审计 =================
  var audState = { q: '', user: '', action: '', days: '7', offset: 0, limit: 100,
                   total: 0, items: [], loading: false };

  function loadAudit(append) {
    if (audState.loading) return;
    if (append && audState.items.length >= audState.total) return;
    audState.loading = true;
    var qs = ['limit=' + audState.limit, 'offset=' + audState.offset];
    if (audState.q) qs.push('q=' + encodeURIComponent(audState.q));
    if (audState.user === '__notme__') qs.push('exclude_user=' + encodeURIComponent(SELF_NAME));
    else if (audState.user) qs.push('user=' + encodeURIComponent(audState.user));
    if (audState.action) qs.push('action=' + encodeURIComponent(audState.action));
    if (audState.days) qs.push('days=' + audState.days);

    api('/admin/audit?' + qs.join('&')).then(function (d) {
      audState.total = d.total;

      // 操作人下拉：带各自条数（管理员一眼看出「谁操作最多」，
      // 不然 577/700 都是自己，翻到第 5 页才发现别人）
      var usel = $('#audUser');
      if (usel && d.users) {
        var want = audState.user;
        var selfCount = 0, allCount = 0;
        d.users.forEach(function (u) {
          allCount += u.count;
          if (u.name === SELF_NAME) selfCount = u.count;
        });
        // 用分面合计算「别人有多少条」，不能用 d.total ——
        // 选了「除我之外」时 d.total 已经是筛后的数，减自己会变负数
        var othersCount = allCount - selfCount;
        usel.innerHTML = TH("<option value=\"\">全部用户</option>") +
          (othersCount > 0 && selfCount > 0
            ? '<option value="__notme__">' + esc(T("除我之外")) + ' (' + othersCount + ')</option>'
            : '') +
          d.users.map(function (u) {
            return '<option value="' + esc(u.name) + '">' + esc(u.name) +
              ' (' + u.count + ')</option>';
          }).join('');
        var hasWant = want === '__notme__' && othersCount > 0 ||
          d.users.some(function (u) { return u.name === want; });
        usel.value = hasWant ? want : '';
      }
      var sel = $('#audAction');
      if (sel.options.length <= 1) {
        d.actions.forEach(function (a) {
          var o = document.createElement('option');
          o.value = a.key; o.textContent = a.label;
          sel.appendChild(o);
        });
      }
      // 同上：选项就绪后重新套用保存的筛选值
      reapplySavedSelects('audit');

      audState.items = append ? audState.items.concat(d.items) : d.items.slice();

      var audHtml = d.items.length ? d.items.map(function (x) {
        var target = x.target_name
          ? (x.target_type === 'doc'
              ? '<a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.target_id) +
                '?back=' + backTo('audit') + '">' + esc(x.target_name) + '</a>'
              : esc(x.target_name))
          : '—';
        // 手机上表格窄，时间用「月-日 时:分」紧凑格式，完整时间放 title
        var shortTime = x.created_at ? x.created_at.slice(5, 16) : '—';
        return TH("<tr data-mrow=\"audit\" data-id=\"{7}\"><td class=\"col-time\" title=\"{0}\">{1}</td><td class=\"col-user\">{2}</td><td class=\"col-kind\"><span class=\"adm-badge info\">{3}</span></td><td class=\"col-title\">{4}</td><td class=\"col-ip\">{5}</td><td class=\"col-detail\" style=\"color:var(--ink-4);font-size:12px\">{6}</td><td class=\"col-act\"><button class=\"adm-btn sm only-mobile-btn\" data-adetail=\"{7}\">详情</button></td><td class=\"m-only\"><div class=\"m-1\">{8}</div><div class=\"m-2\">{9}{2} · {1}</div></td></tr>", esc(x.created_at), esc(shortTime), esc(x.username || '—'), esc(x.action_label), target, ipCell(x.ip, x.ip_region), esc(x.detail || ''), esc(x.created_at), esc(x.target_name || x.detail || x.action_label || '—'), (x.target_name || x.detail) ? esc(x.action_label) + ' · ' : '');
      }).join('') : TH("<tr><td colspan=\"7\" class=\"adm-empty\">这段时间没有记录</td></tr>");

      if (append) {
        $('#audRows').insertAdjacentHTML('beforeend', audHtml);
      } else {
        $('#audRows').innerHTML = audHtml;
      }
      audState.loading = false;

      $$('#audRows [data-adetail]').forEach(function (b) {
        if (b.dataset.bound) return;
        b.dataset.bound = '1';
        b.addEventListener('click', function () {
          var key = b.getAttribute('data-adetail');
          var row = audState.items.filter(function (x) { return x.created_at === key; })[0];
          if (row) openDetail('audit', row);
        });
      });

      var page = Math.floor(audState.offset / audState.limit) + 1;
      var pages = Math.max(1, Math.ceil(d.total / audState.limit));
      // 「共 N 条」后面补上涉及多少位用户 —— 全站 700 条里 577 条是自己时，
      // 用户会以为自己只能看到自己的记录（实际是记录本身就很集中）
      $('#audPageInfo').textContent = (!audState.user && d.users && d.users.length > 1)
        ? TF("{0} / {1}（{2} 条 · {3} 位用户）", page, pages, d.total, d.users.length)
        : TF("{0} / {1}（{2} 条）", page, pages, d.total);
      $('#audPrev').disabled = audState.offset <= 0;
      $('#audNext').disabled = audState.offset + audState.limit >= d.total;
    }).catch(function (e) {
      audState.loading = false;
      if (!append) {
        $('#audRows').innerHTML = '<tr><td colspan="7" class="adm-empty">' + esc(e.message) + '</td></tr>';
      }
    });

    var sq = ['days=' + (audState.days || 7)];
    if (audState.user === '__notme__') sq.push('exclude_user=' + encodeURIComponent(SELF_NAME));
    else if (audState.user) sq.push('user=' + encodeURIComponent(audState.user));
    api('/admin/audit/stats?' + sq.join('&')).then(function (d) {
      $('#audStat').innerHTML = d.by_action.slice(0, 4).map(function (x) {
        return '<span class="adm-badge mute">' + esc(x.label) + ' ' + x.count + '</span>';
      }).join(' ');
    }).catch(function () {});
  }

  var audTimer = null;
  $('#audQ').addEventListener('input', function () {
    clearTimeout(audTimer);
    audTimer = setTimeout(function () {
      audState.q = $('#audQ').value.trim();
      audState.offset = 0;
      audState.items = [];
      loadAudit();
    }, 280);
  });
  $('#audUser').addEventListener('change', function () {
    audState.user = this.value; audState.offset = 0; audState.items = []; loadAudit();
  });
  $('#audAction').addEventListener('change', function () {
    audState.action = this.value; audState.offset = 0; audState.items = []; loadAudit();
  });
  $('#audDays').addEventListener('change', function () {
    audState.days = this.value; audState.offset = 0; audState.items = []; loadAudit();
  });
  $('#audPrev').addEventListener('click', function () {
    audState.offset = Math.max(0, audState.offset - audState.limit);
    audState.items = [];
    loadAudit();
  });
  $('#audNext').addEventListener('click', function () {
    if (audState.offset + audState.limit < audState.total) {
      audState.offset += audState.limit;
      audState.items = [];
      loadAudit();
    }
  });
  onNearBottom($('#panel-audit .adm-table-wrap'), function () {
    if (audState.items.length >= audState.total) return;
    audState.offset += audState.limit;
    loadAudit(true);
  });

  $('#audToTokens').addEventListener('click', function (e) {
    e.preventDefault();
    switchTab('tokens');
  });

  // ================= 检索（用户检索记录） =================
  //
  // 记的是「人在检索框里搜了什么」（智能体的调用记录在令牌页）。
  // 服务端会把连续打字合并成一条（见 app/searchlog.py），所以这里
  // 看到的就是「一次想找什么」，不会是一屏 量子 / 量子通 / 量子通信。
  var srchState = { q: '', user: '', result: '', days: '7', offset: 0, limit: 50,
                    total: 0, items: [], loading: false };

  var SRCH_FILTER_LABEL = {
    kind: T("类型"), family: T("专题"), batch: T("批次"), tag: T("标签"),
    year: T("年份"), month: T("月份"), unfiled: T("未归类"), mode: T("检索方式")
  };

  function srchFiltersText(f) {
    var bits = [];
    Object.keys(f || {}).forEach(function (k) {
      if (f[k] === '' || f[k] === null || f[k] === undefined) return;
      var v = String(f[k]);
      if (k === 'mode') v = v === 'fuzzy' ? T("模糊") : T("精确");
      if (k === 'unfiled') v = T("是");
      bits.push((SRCH_FILTER_LABEL[k] || k) + ': ' + v);
    });
    return bits;
  }

  function loadSearches(append) {
    if (srchState.loading) return;
    if (append && srchState.items.length >= srchState.total) return;
    srchState.loading = true;
    var qs = ['limit=' + srchState.limit, 'offset=' + srchState.offset];
    if (srchState.q) qs.push('q=' + encodeURIComponent(srchState.q));
    if (srchState.user) qs.push('user_id=' + encodeURIComponent(srchState.user));
    if (srchState.result) qs.push('result=' + srchState.result);
    if (srchState.days) qs.push('days=' + srchState.days);

    api('/admin/searches?' + qs.join('&')).then(function (d) {
      srchState.loading = false;
      srchState.total = d.total;
      srchState.items = append ? srchState.items.concat(d.items) : (d.items || []).slice();

      // 用户下拉：只列真搜过的人（没搜过的人放进来全是噪音）
      var sel = $('#srchUser');
      var want = srchState.user;
      sel.innerHTML = TH("<option value=\"\">全部用户</option>") +
        (d.users || []).map(function (u) {
          return '<option value="' + esc(u.id) + '">' + esc(u.name || u.id) +
            ' (' + u.count + ')</option>';
        }).join('');
      sel.value = (d.users || []).some(function (u) { return u.id === want; }) ? want : '';

      var sum = d.summary || {};
      $('#srchCount').textContent = TF("共 {0} 条", srchState.total);
      $('#srchSummary').textContent = TF(
        "共 {0} 次检索 · {1} 人 · {2} 次无结果", sum.n || 0, sum.users || 0, sum.zero || 0) +
        ((sum.top || []).length
          ? ' · ' + T("高频词") + ': ' + sum.top.map(function (t) {
              return t.q + '×' + t.count;
            }).join('、')
          : '');

      var html = (d.items || []).length ? (d.items || []).map(function (x) {
        var fl = srchFiltersText(x.filters);
        var flHtml = fl.length
          ? '<span class="adm-srch-filters">' + fl.map(function (t) {
              return '<span class="adm-badge mute">' + esc(t) + '</span>';
            }).join(' ') + '</span>'
          : '<span style="color:var(--ink-4)">—</span>';
        var total = Number(x.total || 0);
        var resHtml = total > 0
          ? TH("<span class=\"adm-badge ok\">{0}</span> <span class=\"adm-srch-hits\">{1}</span>",
               TF("{0} 份", total), TF("{0} 处命中", x.hits || 0))
          : TH("<span class=\"adm-badge bad\">{0}</span>", T("无结果"));
        var repeat = Number(x.repeats || 1) > 1
          ? TH("<span class=\"adm-badge warn\">×{0}</span>", x.repeats)
          : '';
        return TH("<tr data-mrow=\"search\" data-id=\"{8}\"><td class=\"col-time\">{0}</td><td class=\"col-user\">{1}</td><td class=\"col-title\"><b>{2}</b>{3}</td><td>{4}</td><td>{5}</td><td class=\"col-ip\">{6}</td><td class=\"m-only\"><div class=\"m-1\"><b>{2}</b>{3}</div><div class=\"m-2\">{1} · {0}</div></td></tr>",
          esc(fmtDate(x.created_at)), esc(x.who || x.username || '—'),
          esc(x.q || ''), repeat, flHtml, resHtml, ipCell(x.ip, x.ip_region), esc(x.created_at), esc(x.id || ''));
      }).join('') : TH("<tr><td colspan=\"6\" class=\"adm-empty\">{0}</td></tr>",
        T("这段时间还没有人检索"));

      if (append) $('#srchRows').insertAdjacentHTML('beforeend', html);
      else $('#srchRows').innerHTML = html;

      var page = Math.floor(srchState.offset / srchState.limit) + 1;
      var pages = Math.max(1, Math.ceil(srchState.total / srchState.limit));
      $('#srchPageInfo').textContent = TF("{0} / {1}（{2} 条）", page, pages, srchState.total);
      $('#srchPrev').disabled = srchState.offset <= 0;
      $('#srchNext').disabled = srchState.offset + srchState.limit >= srchState.total;
    }).catch(function (e) {
      srchState.loading = false;
      if (!append) {
        $('#srchRows').innerHTML = '<tr><td colspan="6" class="adm-empty">' + esc(e.message) + '</td></tr>';
      }
    });
  }

  var srchTimer = null;
  $('#srchQ').addEventListener('input', function () {
    clearTimeout(srchTimer);
    srchTimer = setTimeout(function () {
      srchState.q = $('#srchQ').value.trim();
      srchState.offset = 0; srchState.items = [];
      loadSearches();
    }, 280);
  });
  $('#srchUser').addEventListener('change', function () {
    srchState.user = this.value; srchState.offset = 0; srchState.items = [];
    loadSearches();
  });
  $('#srchResult').addEventListener('change', function () {
    srchState.result = this.value; srchState.offset = 0; srchState.items = [];
    loadSearches();
  });
  $('#srchDays').addEventListener('change', function () {
    srchState.days = this.value; srchState.offset = 0; srchState.items = [];
    loadSearches();
  });
  $('#srchPrev').addEventListener('click', function () {
    srchState.offset = Math.max(0, srchState.offset - srchState.limit);
    srchState.items = [];
    loadSearches();
  });
  $('#srchNext').addEventListener('click', function () {
    if (srchState.offset + srchState.limit < srchState.total) {
      srchState.offset += srchState.limit;
      srchState.items = [];
      loadSearches();
    }
  });
  onNearBottom($('#panel-searches .adm-table-wrap'), function () {
    if (srchState.items.length >= srchState.total) return;
    srchState.offset += srchState.limit;
    loadSearches(true);
  });

  // ================= 分享 =================
  var shareState = { items: [] };

  function loadShares() {
    api('/shares?all=1').then(function (d) {
      shareState.items = d.items || [];
      $('#shareCount').textContent = TF("共 {0} 个分享", d.items.length);
      $('#shareRows').innerHTML = d.items.length ? d.items.map(function (x) {
        var state, cls;
        if (x.expired) { state = T("已过期"); cls = 'mute'; }
        else if (!x.permanent && x.expires_at) {
          var days = Math.ceil((new Date(x.expires_at) - Date.now()) / 86400000);
          state = days <= 0 ? T("即将过期") : TF("剩余 {0} 天", days);
          cls = days <= 3 ? 'warn' : 'ok';
        } else { state = T("永久"); cls = 'ok'; }

        return TH("<tr data-mrow=\"share\" data-id=\"{12}\"><td class=\"col-title\"><a class=\"adm-title-cell\" href=\"{0}/s/{1}\" target=\"_blank\" rel=\"noopener\" title=\"{2}\">{3}</a></td><td class=\"col-kind\">{4}</td><td class=\"col-user\">{5}</td><td class=\"col-status\"><span class=\"adm-badge {6}\">{7}</span></td><td class=\"num\">{8}</td><td class=\"num\">{9}{10}</td><td class=\"col-time\">{11}</td><td class=\"col-act\"><button class=\"adm-btn sm only-mobile-btn\" data-sdetail=\"{12}\">详情</button><span class=\"only-desktop-btn\"><button class=\"adm-btn sm\" data-visits=\"{13}\">访问记录</button> <button class=\"adm-btn sm danger\" data-revoke=\"{14}\">撤销</button></span></td><td class=\"m-only\"><div class=\"m-1\">{15}</div><div class=\"m-2\">{4} · {7} · {16}</div></td></tr>", PREFIX, esc(x.token), esc(dt(x)), esc(dt(x)), x.scope === 'family'
              ? TH("<span class=\"adm-badge info\">专题 · {0} 份</span>", x.doc_count || 0)
              : TH("<span class=\"adm-badge mute\">单份</span>"), esc(x.created_by_name || '—'), cls, esc(state), x.views || 0, x.downloads || 0, x.max_downloads ? ' / ' + x.max_downloads : '', x.permanent ? T("永久") : esc(fmtDate(x.expires_at)), esc(x.id), esc(x.id), esc(x.id), esc(dt(x)), TF("{0} 次访问", x.views || 0));
      }).join('') : TH("<tr><td colspan=\"8\" class=\"adm-empty\">还没有分享链接</td></tr>");

      $$('#shareRows [data-sdetail]').forEach(function (b) {
        b.addEventListener('click', function () {
          var sid = b.getAttribute('data-sdetail');
          var row = d.items.filter(function (x) { return x.id === sid; })[0];
          if (row) openDetail('share', row);
        });
      });

      $$('#shareRows [data-visits]').forEach(function (b) {
        b.addEventListener('click', function () {
          var sid = b.getAttribute('data-visits');
          api('/shares/' + sid + '/visits').then(function (d) {
            var s = d.share;
            var head = TH("<div class=\"adm-note-line\" style=\"margin-bottom:10px\">范围：{0}<br>分享人：{1}<br>浏览 {2} 次 · 下载 {3} 次 · {4}{5}</div>", s.scope === 'family' ? TF("专题「{0}」共 {1} 份", esc(s.family), s.doc_count || 0) : T("单份文档"), esc(s.created_by_name || '—'), s.views || 0, s.downloads || 0, s.permanent ? T("永久有效") : TF("过期时间 {0}", esc(fmtDate(s.expires_at))), s.has_password ? T(" · 有密码") : '');
            var list = d.items.length ? d.items.map(function (v) {
              return '<div class="adm-hist-item">' +
                '<span class="adm-hist-time">' + esc(v.created_at) + '</span>' +
                '<span class="adm-hist-who">' + ipCell(v.ip, v.ip_region) + '</span>' +
                '<span class="adm-hist-act">' + (v.action === 'download' ? T("下载") : T("浏览")) + '</span>' +
                '<span class="adm-hist-detail">' + esc(String(v.ua || '').slice(0, 80)) + '</span>' +
                '</div>';
            }).join('') : TH("<p class=\"adm-empty\">还没有人访问</p>");
            drawer.open(TF("访问记录 · {0}", s.title), head + '<div class="adm-hist">' + list + '</div>');
          }).catch(function (e) { toast(e.message); });
        });
      });

      $$('#shareRows [data-revoke]').forEach(function (b) {
        b.addEventListener('click', function () {
          if (!confirm(T("撤销这个分享链接？撤销后旧链接立即失效。"))) return;
          del('/shares/' + b.getAttribute('data-revoke')).then(function () {
            toast(T("已撤销"));
            loadShares();
          }).catch(function (e) { toast(e.message); });
        });
      });
    }).catch(function (e) {
      $('#shareRows').innerHTML = '<tr><td colspan="8" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  // ================= 用户 =================
  //
  // 两种形态：卡片（看权限全貌）/ 列表（人多时扫得快）。视图选择记在
  // localStorage —— 这是「我怎么看这种信息」的偏好，不是一次性筛选。
  // 搜索、角色、状态、分页走服务端（/api/users?q=&role=&status=&offset=），
  // 因为用户数会涨，一次全量拉回来再前端筛不可持续。
  var userMeta = null;
  var SELF_ID = '';
  var SELF_NAME = '';        // 自己的用户名（审计页「除我之外」要用）
  var usersState = { q: '', role: '', status: '', view: 'card', offset: 0, limit: 20,
                     total: 0, items: [], loading: false };

  function usrView() {
    try {
      var v = localStorage.getItem('adm-users-view');
      if (v === 'card' || v === 'list') return v;
    } catch (e) {}
    return 'card';
  }
  function setUsrView(v) {
    usersState.view = v;
    try { localStorage.setItem('adm-users-view', v); } catch (e) {}
    $('#userCards').hidden = v !== 'card';
    $('#userList').hidden = v !== 'list';
    $$('#usrView [data-uview]').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-uview') === v);
    });
  }

  function loadUsers() {
    if (usersState.loading) return;
    usersState.loading = true;
    var p = userMeta ? Promise.resolve(userMeta)
      : api('/users/meta').then(function (m) { userMeta = m; return m; });
    var qs = ['limit=' + usersState.limit, 'offset=' + usersState.offset];
    if (usersState.q) qs.push('q=' + encodeURIComponent(usersState.q));
    if (usersState.role) qs.push('role=' + encodeURIComponent(usersState.role));
    if (usersState.status) qs.push('status=' + encodeURIComponent(usersState.status));

    p.then(function (m) {
      return api('/users?' + qs.join('&')).then(function (r) { return { m: m, r: r }; });
    }).then(function (x) {
      usersState.loading = false;
      SELF_ID = x.r.self_id;
      var m = x.m;
      usersState.items = x.r.items || [];
      usersState.total = Number(x.r.total || usersState.items.length);

      // 角色下拉：填一次就够（选项来自 meta.roles）
      var rsel = $('#usrRole');
      if (rsel.options.length <= 1) {
        rsel.innerHTML = TH("<option value=\"\">全部角色</option>") +
          m.roles.map(function (r) {
            return '<option value="' + esc(r.key) + '">' + esc(r.label) + '</option>';
          }).join('');
      }
      reapplySavedSelects('users');

      $('#userCount').textContent = (usersState.total === (x.r.items || []).length &&
        !usersState.q && !usersState.role && !usersState.status)
        ? TF("共 {0} 个用户", usersState.total)
        : TF("{0} 个用户", usersState.total);

      renderUsers(m);
    }).catch(function (e) {
      usersState.loading = false;
      $('#userCards').innerHTML = '<p class="adm-empty">' + esc(e.message) + '</p>';
      $('#userRows').innerHTML = '<tr><td colspan="7" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  function userPermChips(u, m) {
    return m.all_perms.map(function (p) {
      var on = (u.perms || []).indexOf(p) >= 0;
      return '<span class="adm-perm' + (on ? ' on' : '') + '">' +
        esc(m.perm_labels[p] || p) + '</span>';
    }).join('');
  }

  function usersEmpty() {
    if (usersState.q || usersState.role || usersState.status) return T("没有符合条件的用户");
    return T("还没有用户");
  }

  function renderUsers(m) {
    var items = usersState.items;
    var emptyMsg = usersEmpty();

    // ---- 卡片视图 ----
    $('#userCards').innerHTML = items.length ? items.map(function (u) {
      var isSelf = u.id === SELF_ID;
      var hasNick = u.nickname && u.nickname !== u.username;
      var roleLbl = (m.roles.filter(function (r) { return r.key === u.role; })[0] || {}).label || u.role;

      return TH("<div class=\"adm-usercard{0}\" data-uid=\"{1}\"><div class=\"adm-userhead\"><span class=\"adm-username\">{2}</span>{3}{4}<span class=\"adm-badge{5}\">{6}</span>{7}{8}</div><div class=\"adm-usermeta\">创建 {9} · 上次登录 {10}</div><div class=\"adm-userperms\">{11}</div><div class=\"adm-useracts\"><button class=\"adm-btn sm\" data-uedit=\"{12}\">编辑</button><button class=\"adm-btn sm\" data-utoggle=\"{13}\">{14}</button>{15}</div></div>", u.enabled ? '' : ' off', esc(u.id), esc(hasNick ? u.nickname : u.username), hasNick ? '<span class="adm-useracct">' + esc(u.username) + '</span>' : '', isSelf ? TH("<span class=\"adm-userself\">我</span>") : '', u.role === 'admin' ? ' info' : '', esc(roleLbl), u.enabled ? '' : TH("<span class=\"adm-badge bad\">已停用</span>"), u.own_perms && u.own_perms.length ? TH("<span class=\"adm-badge mute\">自定义权限</span>") : '', esc((u.created_at || '').slice(0, 10)), esc(u.last_login || '—'), userPermChips(u, m), esc(u.id), esc(u.id), u.enabled ? T("停用") : T("启用"), isSelf ? '' : TH("<button class=\"adm-btn sm danger\" data-udel=\"{0}\">删除</button>", esc(u.id)));
    }).join('') : '<p class="adm-empty">' + esc(emptyMsg) + '</p>';

    // ---- 列表视图 ----
    $('#userRows').innerHTML = items.length ? items.map(function (u) {
      var isSelf = u.id === SELF_ID;
      var hasNick = u.nickname && u.nickname !== u.username;
      var roleLbl = (m.roles.filter(function (r) { return r.key === u.role; })[0] || {}).label || u.role;
      var perms = (u.perms || []).map(function (p) {
        return m.perm_labels[p] || p;
      }).join('、');
      return TH("<tr data-mrow=\"user\" data-id=\"{9}\"><td class=\"col-title\">{0}{1}<div class=\"adm-uacct\">{2}</div></td><td class=\"col-kind\"><span class=\"adm-badge{3}\">{4}</span></td><td>{5}</td><td class=\"col-status\">{6}</td><td class=\"col-time\">{7}</td><td class=\"col-time\">{8}</td><td class=\"col-act\"><button class=\"adm-btn sm\" data-uedit=\"{9}\">编辑</button> <button class=\"adm-btn sm\" data-utoggle=\"{9}\">{10}</button>{11}</td><td class=\"m-only\"><div class=\"m-1\">{0}{1}</div><div class=\"m-2\">{2} · {4}</div></td></tr>",
        esc(hasNick ? u.nickname : u.username),
        isSelf ? TH("<span class=\"adm-userself\">我</span>") : '',
        esc(u.username),
        u.role === 'admin' ? ' info' : '', esc(roleLbl),
        esc(perms || '—'),
        u.enabled ? TH("<span class=\"adm-badge ok\">{0}</span>", T("已启用"))
          : TH("<span class=\"adm-badge bad\">{0}</span>", T("已停用")),
        esc(u.last_login || '—'), esc((u.created_at || '').slice(0, 10)),
        esc(u.id), u.enabled ? T("停用") : T("启用"),
        isSelf ? '' : TH(" <button class=\"adm-btn sm danger\" data-udel=\"{0}\">删除</button>", esc(u.id)));
    }).join('') : TH("<tr><td colspan=\"7\" class=\"adm-empty\">{0}</td></tr>", emptyMsg);

    // ---- 分页 ----
    var page = Math.floor(usersState.offset / usersState.limit) + 1;
    var pages = Math.max(1, Math.ceil(usersState.total / usersState.limit));
    $('#usrPageInfo').textContent = TF("{0} / {1}（{2} 条）", page, pages, usersState.total);
    $('#usrPrev').disabled = usersState.offset <= 0;
    $('#usrNext').disabled = usersState.offset + usersState.limit >= usersState.total;

    // ---- 事件（两种视图共用同一批操作）----
    var boxes = [$('#userCards'), $('#userRows')];
    boxes.forEach(function (box) {
      $$('[data-uedit]', box).forEach(function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-uedit');
          openUserEditor(usersState.items.filter(function (x) { return x.id === uid; })[0], m);
        });
      });
      $$('[data-utoggle]', box).forEach(function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-utoggle');
          var u = usersState.items.filter(function (x) { return x.id === uid; })[0];
          post('/users/' + uid + '/update', { enabled: !u.enabled }).then(function () {
            toast(u.enabled ? T("已停用") : T("已启用"));
            loadUsers();
          }).catch(function (e) { toast(e.message); });
        });
      });
      $$('[data-udel]', box).forEach(function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-udel');
          var u = usersState.items.filter(function (x) { return x.id === uid; })[0];
          if (!confirm(TF("删除用户「{0}」？\n他上传的文档会保留。", u.nickname || u.username))) return;
          del('/users/' + uid).then(function () {
            toast(T("已删除"));
            loadUsers();
          }).catch(function (e) { toast(e.message); });
        });
      });
    });
  }

  var usrTimer = null;
  $('#usrQ').addEventListener('input', function () {
    clearTimeout(usrTimer);
    usrTimer = setTimeout(function () {
      usersState.q = $('#usrQ').value.trim();
      usersState.offset = 0;
      loadUsers();
    }, 280);
  });
  $('#usrRole').addEventListener('change', function () {
    usersState.role = this.value; usersState.offset = 0; loadUsers();
  });
  $('#usrStatus').addEventListener('change', function () {
    usersState.status = this.value; usersState.offset = 0; loadUsers();
  });
  $('#usrView').addEventListener('click', function (e) {
    var b = e.target.closest('[data-uview]');
    if (b) setUsrView(b.getAttribute('data-uview'));
  });
  $('#usrPrev').addEventListener('click', function () {
    usersState.offset = Math.max(0, usersState.offset - usersState.limit);
    loadUsers();
  });
  $('#usrNext').addEventListener('click', function () {
    if (usersState.offset + usersState.limit < usersState.total) {
      usersState.offset += usersState.limit;
      loadUsers();
    }
  });

  function openUserEditor(u, m) {
    if (!u) return;
    var roleOpts = m.roles.map(function (r) {
      return '<option value="' + esc(r.key) + '"' + (r.key === u.role ? ' selected' : '') + '>' +
        esc(r.label) + '</option>';
    }).join('');
    var permBoxes = m.all_perms.map(function (p) {
      var on = (u.perms || []).indexOf(p) >= 0;
      return '<label class="adm-perm' + (on ? ' on' : '') + '" style="cursor:pointer" title="' +
        esc(m.perm_desc[p] || '') + '">' +
        '<input type="checkbox" value="' + esc(p) + '"' + (on ? ' checked' : '') +
        ' style="margin-right:5px;width:13px;height:13px;accent-color:var(--cinnabar)">' +
        esc(m.perm_labels[p] || p) + '</label>';
    }).join('');

    var html =
      TH("<label class=\"adm-field\"><span>账号</span><input value=\"{0}\" disabled></label><label class=\"adm-field\"><span>昵称</span><input id=\"euNick\" value=\"{1}\" maxlength=\"40\" placeholder=\"选填，留空则显示账号\"></label><label class=\"adm-field\"><span>角色</span><select id=\"euRole\">{2}</select></label><div class=\"adm-field\"><span>权限</span><div style=\"display:flex;flex-wrap:wrap;gap:8px\">{3}</div></div><label class=\"adm-field\"><span>重置密码</span><input id=\"euPw\" type=\"password\" placeholder=\"留空则不修改\" autocomplete=\"new-password\"></label><label class=\"adm-field\"><span>备注</span><input id=\"euNote\" value=\"{4}\"></label><div class=\"adm-form-actions\"><button class=\"adm-btn primary\" id=\"euSave\">保存</button></div>", esc(u.username), esc(u.nickname || ''), roleOpts, permBoxes, esc(u.note || ''));

    drawer.open(T("编辑用户"), html);

    $$('#drawerBody .adm-perm input').forEach(function (cb) {
      cb.addEventListener('change', function () {
        cb.parentNode.classList.toggle('on', cb.checked);
      });
    });

    $('#euSave').addEventListener('click', function () {
      var checked = $$('#drawerBody .adm-perm input').filter(function (c) { return c.checked; })
        .map(function (c) { return c.value; });
      var role = $('#euRole').value;
      var preset = (m.roles.filter(function (r) { return r.key === role; })[0] || {}).perms || [];
      var same = preset.length === checked.length && preset.every(function (p) {
        return checked.indexOf(p) >= 0;
      });

      var body = {
        nickname: $('#euNick').value.trim(),
        role: role,
        perms: same ? null : checked,
        note: $('#euNote').value.trim()
      };
      var pw = $('#euPw').value;
      if (pw) body.password = pw;

      post('/users/' + u.id + '/update', body).then(function () {
        toast(T("已保存"));
        drawer.close();
        loadUsers();
      }).catch(function (e) { toast(e.message); });
    });
  }

  $('#btnNewUser').addEventListener('click', function () {
    var m = userMeta;
    if (!m) return;
    var roleOpts = m.roles.map(function (r) {
      return '<option value="' + esc(r.key) + '"' +
        (r.key === m.default_role ? ' selected' : '') + '>' + esc(r.label) + '</option>';
    }).join('');
    drawer.open(T("新建用户"),
      TH("<label class=\"adm-field\"><span>账号（手机号或邮箱）</span><input id=\"nuName\" placeholder=\"手机号或邮箱\" autocomplete=\"off\"></label><label class=\"adm-field\"><span>昵称</span><input id=\"nuNick\" placeholder=\"选填，留空则显示账号\" maxlength=\"40\"></label><label class=\"adm-field\"><span>密码</span><input id=\"nuPw\" type=\"password\" placeholder=\"至少 {0} 位\" autocomplete=\"new-password\"></label><label class=\"adm-field\"><span>角色</span><select id=\"nuRole\">{1}</select></label><div class=\"adm-form-actions\"><button class=\"adm-btn primary\" id=\"nuSave\">创建</button></div>", m.min_password, roleOpts));
    var save = function () {
      post('/users', {
        username: $('#nuName').value.trim(),
        nickname: $('#nuNick').value.trim(),
        password: $('#nuPw').value,
        role: $('#nuRole').value
      }).then(function () {
        toast(T("已创建"));
        drawer.close();
        loadUsers();
      }).catch(function (e) { toast(e.message); });
    };
    $('#nuSave').addEventListener('click', save);
    ['nuName', 'nuNick', 'nuPw'].forEach(function (id) {
      $('#' + id).addEventListener('keydown', function (e) {
        if (e.key === 'Enter') save();
      });
    });
    $('#nuName').focus();
  });

  // ================= 令牌 =================
  //
  // 当前就几到几十个令牌，接口一次全给，筛选/排序全在前端做 ——
  // 再给它加一套服务端查询接口是本末倒置（真涨到几百个再挪）。
  // 默认按「最近使用」倒序；从来没使用过的统一沉底（没有时间可比，
  // 放哪儿都是干扰，沉底最不影响读）。
  var tokState = { q: '', user: '', status: '', sort: 'used', dir: 'desc',
                   items: [], legacy: 0 };

  var TOK_SORT_KEY = {
    user: function (t) { return (t.nickname || t.username || '').toLowerCase(); },
    name: function (t) { return (t.name || '').toLowerCase(); },
    calls: function (t) { return Number(t.use_count || 0); },
    expires: function (t) { return t.permanent ? '9999-12-31' : (t.expires_at_text || ''); }
  };
  // 字符串列用中文排序（按拼音），不然「临时」会排在「公司」前面 ——
  // 默认的码点比较对中文完全是乱序，用户没法用。
  function tokCmpStr(a, b) {
    try { return String(a).localeCompare(String(b), 'zh-Hans-CN'); }
    catch (e) { return String(a) < String(b) ? -1 : (String(a) > String(b) ? 1 : 0); }
  }

  function tokCompare(a, b) {
    var k = tokState.sort || 'used';
    var dir = tokState.dir === 'asc' ? 1 : -1;
    // 兜底：同值时按最近使用倒序，顺序稳定，不会每次刷新乱跳
    function byUsed(x, y) {
      var xu = x.last_used || '', yu = y.last_used || '';
      if (!xu && !yu) return 0;
      if (!xu) return 1;
      if (!yu) return -1;
      return xu < yu ? 1 : -1;
    }
    if (k === 'used') {
      var au = a.last_used || '', bu = b.last_used || '';
      if (!au && !bu) return 0;
      if (!au) return 1;              // 从未使用永远沉底，正序倒序都一样
      if (!bu) return -1;
      return au < bu ? -dir : (au > bu ? dir : 0);
    }
    var f = TOK_SORT_KEY[k] || TOK_SORT_KEY.name;
    var av = f(a), bv = f(b);
    if (k === 'user' || k === 'name' || k === 'expires') {
      var c = tokCmpStr(av, bv);
      if (c === 0) return byUsed(a, b);
      return c * dir;
    }
    if (av === bv) return byUsed(a, b);
    return av < bv ? -dir : dir;
  }

  // 一个令牌的「剩余天数」。permanent / 已过期返回 null，调用方自己判断。
  function tokDaysLeft(t) {
    if (t.permanent || !t.expires_at) return null;
    return Math.ceil((new Date(t.expires_at) - Date.now()) / 86400000);
  }

  function tokStatusMeta(t) {
    if (!t.enabled) return { st: T("已停用"), cls: 'mute' };
    if (t.expired) return { st: T("已过期"), cls: 'bad' };
    var days = tokDaysLeft(t);
    if (days === null) return { st: T("有效 · 永久"), cls: 'ok' };
    if (days <= 7) return { st: TF("剩余 {0} 天", days), cls: 'warn' };
    return { st: T("有效"), cls: 'ok' };
  }

  function tokVisible() {
    var q = (tokState.q || '').toLowerCase();
    var uid = tokState.user || '';
    var st = tokState.status || '';
    return tokState.items.filter(function (t) {
      if (q) {
        var hay = ((t.name || '') + ' ' + (t.nickname || '') + ' ' +
          (t.username || '')).toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      if (uid && (t.user_id || '') !== uid) return false;
      if (st === 'permanent') return !!t.permanent;
      if (st === 'disabled') return !t.enabled;
      if (st === 'expired') return !!t.expired;
      if (st === 'expiring') {
        var d = tokDaysLeft(t);
        return !!(t.enabled && !t.expired && d !== null && d <= 7);
      }
      if (st === 'active') return !!(t.enabled && !t.expired);
      return true;
    }).sort(tokCompare);
  }

  function tokTableHead() {
    $$('#panel-tokens .adm-sort').forEach(function (b) {
      var k = b.getAttribute('data-tsort');
      if (k === tokState.sort) b.setAttribute('data-dir', tokState.dir);
      else b.removeAttribute('data-dir');
    });
  }

  function renderTokens() {
    var rows = tokVisible();
    tokTableHead();
    $('#tokenCount').textContent = rows.length === tokState.items.length
      ? TF("共 {0} 个令牌", tokState.items.length)
      : TF("共 {0} 个令牌 · 当前 {1}", tokState.items.length, rows.length);

    $('#tokenRows').innerHTML = rows.length ? rows.map(function (t) {
      var meta = tokStatusMeta(t);
      var cls = meta.cls, st = meta.st;
      // 默认令牌不能「停用/吊销」—— default_token() 每次取提示词都会
      // 把 enabled 拉回 1，吊销后也用同一个派生值重建，按钮是假的。
      // 给它换成「重置」（rotate_default：版本号 +1，旧值再也派生不出来）。
      var acts = t.is_default
        ? TH("<button class=\"adm-btn sm\" data-trotate=\"1\">重置</button>")
        : TH("<button class=\"adm-btn sm\" data-ttoggle=\"{0}\" data-on=\"{1}\">{2}</button> <button class=\"adm-btn sm danger\" data-trevoke=\"{3}\">吊销</button>", esc(t.id), t.enabled ? '1' : '0', t.enabled ? T("停用") : T("启用"), esc(t.id));
      // 名称本身可点：手机上行的按钮只留「调用记录」（要求如此），
      // 详情页（停用/吊销/重置）就从名称进；桌面端点名称也一样会开抽屉。
      return TH("<tr data-mrow=\"token\" data-id=\"{8}\"><td class=\"col-user\">{0}</td><td class=\"col-title\"><button class=\"adm-namebtn\" data-tdetail=\"{8}\">{1}{2}</button></td><td class=\"col-status\"><span class=\"adm-badge {3}\">{4}</span></td><td class=\"num\">{5}</td><td class=\"col-time\">{6}</td><td class=\"col-time\">{7}</td><td class=\"col-act\"><button class=\"adm-btn sm\" data-tcalls=\"{8}\">调用记录</button><span class=\"only-desktop-btn\">{9}</span></td><td class=\"m-only\"><div class=\"m-1\">{1}{2}</div><div class=\"m-2\">{0} · {4} · {10}</div></td></tr>",
        esc(t.nickname || t.username || '—'),
        esc(t.name || T("未命名")),
        t.is_default ? TH("<span class=\"adm-tag-auto\">自动</span>") : '',
        cls, esc(st), t.use_count || 0,
        esc(t.last_used || T("从未")),
        t.permanent ? T("永久") : esc(fmtDate(t.expires_at)),
        esc(t.id), acts, TF("{0} 次", t.use_count || 0));
    }).join('') : TH("<tr><td colspan=\"7\" class=\"adm-empty\">{0}</td></tr>",
      tokState.items.length ? T("没有符合条件的令牌") : T("还没有令牌"));

    // 底部：没归属令牌的历史调用入口。只有真有这类记录时才显示。
    var leg = $('#tokLegacyWrap');
    if (tokState.legacy > 0) {
      leg.hidden = false;
      $('#tokLegacyLink').textContent = TF("未归属令牌的历史调用（{0} 条）", tokState.legacy);
      $('#tokLegacyLink').onclick = function (e) {
        e.preventDefault();
        enterCalls(null, true);
      };
    } else {
      leg.hidden = true;
    }

    $$('#tokenRows [data-tdetail]').forEach(function (b) {
      b.addEventListener('click', function () {
        var tid = b.getAttribute('data-tdetail');
        var row = tokState.items.filter(function (x) { return x.id === tid; })[0];
        if (row) openDetail('token', row);
      });
    });
    $$('#tokenRows [data-tcalls]').forEach(function (b) {
      b.addEventListener('click', function () {
        var tid = b.getAttribute('data-tcalls');
        var row = tokState.items.filter(function (x) { return x.id === tid; })[0];
        if (row) enterCalls(row, false);
      });
    });
    $$('#tokenRows [data-ttoggle]').forEach(function (b) {
      b.addEventListener('click', function () {
        var on = b.getAttribute('data-on') === '1';
        post('/agent/tokens/' + b.getAttribute('data-ttoggle') + '/toggle',
          { enabled: !on }).then(function () {
          toast(on ? T("已停用") : T("已启用"));
          loadTokens();
        }).catch(function (e) { toast(e.message); });
      });
    });
    $$('#tokenRows [data-trotate]').forEach(function (b) {
      b.addEventListener('click', function () {
        if (!confirm(T("重置默认令牌？\n旧令牌立即失效，下次复制提示词会得到新的。"))) return;
        post('/agent/tokens/rotate', {}).then(function () {
          toast(T("已重置"));
          loadTokens();
        }).catch(function (e) { toast(e.message); });
      });
    });
    $$('#tokenRows [data-trevoke]').forEach(function (b) {
      b.addEventListener('click', function () {
        if (!confirm(T("吊销这个令牌？吊销后使用它的智能体会立即失去访问权限。"))) return;
        del('/agent/tokens/' + b.getAttribute('data-trevoke')).then(function () {
          toast(T("已吊销"));
          loadTokens();
        }).catch(function (e) { toast(e.message); });
      });
    });
  }

  function loadTokens() {
    api('/agent/tokens?all=1').then(function (d) {
      tokState.items = d.items || [];
      tokState.legacy = d.legacy_calls || 0;
      // 用户下拉：从令牌里现算（有令牌的用户才值得筛）
      var sel = $('#tokUser');
      var seen = {}, opts = [];
      tokState.items.forEach(function (t) {
        if (!t.user_id || seen[t.user_id]) return;
        seen[t.user_id] = 1;
        opts.push({ id: t.user_id, label: t.nickname || t.username || t.user_id });
      });
      opts.sort(function (a, b) { return a.label.localeCompare(b.label); });
      sel.innerHTML = TH("<option value=\"\">全部用户</option>") + opts.map(function (o) {
        return '<option value="' + esc(o.id) + '">' + esc(o.label) + '</option>';
      }).join('');
      reapplySavedSelects('tokens');
      renderTokens();
    }).catch(function (e) {
      $('#tokenRows').innerHTML = '<tr><td colspan="7" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  var tokTimer = null;
  $('#tokQ').addEventListener('input', function () {
    clearTimeout(tokTimer);
    tokTimer = setTimeout(function () {
      tokState.q = $('#tokQ').value.trim();
      renderTokens();
    }, 200);
  });
  $('#tokUser').addEventListener('change', function () {
    tokState.user = this.value; renderTokens();
  });
  $('#tokStatus').addEventListener('change', function () {
    tokState.status = this.value; renderTokens();
  });
  $$('#panel-tokens .adm-sort').forEach(function (b) {
    b.addEventListener('click', function () {
      var k = b.getAttribute('data-tsort');
      if (tokState.sort === k) {
        tokState.dir = tokState.dir === 'desc' ? 'asc' : 'desc';
      } else {
        tokState.sort = k;
        // 文字列（用户/名称）升序更自然，其余默认倒序
        tokState.dir = (k === 'user' || k === 'name') ? 'asc' : 'desc';
      }
      renderTokens();
    });
  });

  // ================= 调用记录（令牌的下级页面） =================
  //
  // 不进顶部 tab：它是「某个令牌的」调用记录，离开令牌上下文没有意义，
  // 而顶栏已经 10 个 tab 了。入口只有令牌行的按钮 + 令牌详情里的按钮。
  var tokScroll = 0;
  var CALL_KIND = {
    search: T("检索"), read: T("读全文"), download: T("下载"),
    upload: T("上传"), denied: T("拒绝")
  };
  var callsState = { token: null, legacy: false, kind: '', days: '', offset: 0,
                     limit: 50, total: 0, items: [], loading: false };

  function enterCalls(tokenRow, legacy) {
    // 记下从哪来，返回时回到令牌页（而不是 stats）
    detailFrom = 'tokens';
    tokScroll = panelScroll('tokens');
    callsState = { token: tokenRow, legacy: !!legacy, kind: '', days: '',
                   offset: 0, limit: 50, total: 0, items: [], loading: false };
    $('#callKind').value = '';
    $('#callDays').value = '';
    $('#callsTitle').textContent = legacy
      ? T("未归属令牌的历史调用")
      : TF("调用记录 · {0}", (tokenRow && tokenRow.name) || T("未命名"));
    var sub;
    if (legacy) {
      sub = T("这些记录没有令牌归属（旧全局 key 时代，或加令牌字段之前的历史）。");
    } else {
      var meta = tokStatusMeta(tokenRow || {});
      sub = TF("用户：{0} · 状态：{1}", (tokenRow && (tokenRow.nickname || tokenRow.username)) || '—', meta.st);
    }
    $('#callsSub').textContent = sub;
    $$('.adm-panel').forEach(function (p) { p.hidden = p.id !== 'panel-calls'; });
    try { document.body.classList.add('adm-hide-mobbar'); } catch (e) {}
    // 手机是整页滚动：换到调用记录这一页要从头看（不然会停在令牌列表滚到的位置）
    if (isMobile()) window.scrollTo(0, 0);
    loadCalls(false);
  }

  function callsUrl() {
    var base = callsState.legacy
      ? '/admin/calls/legacy'
      : '/agent/tokens/' + encodeURIComponent(callsState.token.id) + '/calls';
    var qs = ['limit=' + callsState.limit, 'offset=' + callsState.offset];
    if (callsState.kind) qs.push('kind=' + encodeURIComponent(callsState.kind));
    if (callsState.days) qs.push('days=' + callsState.days);
    return base + '?' + qs.join('&');
  }

  function loadCalls(append) {
    if (callsState.loading) return;
    if (append && callsState.items.length >= callsState.total) return;
    callsState.loading = true;
    api(callsUrl()).then(function (d) {
      callsState.loading = false;
      callsState.total = d.total;
      // 类型下拉：每次按当前令牌重填（换令牌后旧选项不能留着），
      // 保留用户已选的类型 —— 换令牌时那个类型可能已经不存在，回落到全部。
      var sel = $('#callKind');
      var want = callsState.kind;
      sel.innerHTML = TH("<option value=\"\">全部类型</option>");
      (d.kinds || []).forEach(function (k) {
        var o = document.createElement('option');
        o.value = k.key;
        o.textContent = (CALL_KIND[k.key] || k.key) + ' (' + k.count + ')';
        sel.appendChild(o);
      });
      sel.value = (d.kinds || []).some(function (x) { return x.key === want; }) ? want : '';
      callsState.items = append ? callsState.items.concat(d.calls || []) : (d.calls || []);
      var html = (d.calls || []).length ? (d.calls || []).map(function (c) {
        var kind = c.kind || '';
        var text = c.query || c.detail || c.doc_id || '';
        var n = kind === 'search' ? TF("{0} 命中", c.results)
          : kind === 'read' ? TF("{0} 页", c.results)
          : '';
        var stCls = c.status === 'ok' ? 'ok' : (c.status === 'denied' || c.status === 'error' ? 'bad' : 'mute');
        return TH("<tr data-mrow=\"call\" data-id=\"{9}\"><td class=\"col-time\">{0}</td><td class=\"col-kind\"><span class=\"adm-badge info\">{1}</span></td><td class=\"col-title\">{2}</td><td class=\"num\">{3}</td><td class=\"col-ms num\">{4}</td><td class=\"col-status\"><span class=\"adm-badge {5}\">{6}</span></td><td class=\"col-ip\">{7}</td><td class=\"col-agent\">{8}</td><td class=\"m-only\"><div class=\"m-1\">{2}</div><div class=\"m-2\">{1} · {6} · {0}</div></td></tr>",
          esc(fmtDate(c.created_at)), esc(CALL_KIND[kind] || kind || '—'),
          esc(String(text).slice(0, 200)), esc(n), Number(c.ms || 0),
          stCls, esc(c.status || 'ok'), ipCell(c.ip, c.ip_region), esc(c.agent || '—'), esc(c.id || ''));
      }).join('') : TH("<tr><td colspan=\"8\" class=\"adm-empty\">{0}</td></tr>",
        T("这个令牌还没有调用记录"));
      if (append) $('#callRows').insertAdjacentHTML('beforeend', html);
      else $('#callRows').innerHTML = html;

      $('#callCount').textContent = TF("共 {0} 条", callsState.total);
      var page = Math.floor(callsState.offset / callsState.limit) + 1;
      var pages = Math.max(1, Math.ceil(callsState.total / callsState.limit));
      $('#callPageInfo').textContent = TF("{0} / {1}（{2} 条）", page, pages, callsState.total);
      $('#callPrev').disabled = callsState.offset <= 0;
      $('#callNext').disabled = callsState.offset + callsState.limit >= callsState.total;
    }).catch(function (e) {
      callsState.loading = false;
      if (!append) {
        $('#callRows').innerHTML = '<tr><td colspan="8" class="adm-empty">' + esc(e.message) + '</td></tr>';
      }
    });
  }

  $('#callsBack').addEventListener('click', function () {
    try { document.body.classList.remove('adm-hide-mobbar'); } catch (e) {}
    $$('.adm-panel').forEach(function (p) { p.hidden = p.id !== 'panel-tokens'; });
    current = 'tokens';
    renderTokens();
    setPanelScroll('tokens', tokScroll || 0);
  });
  $('#callKind').addEventListener('change', function () {
    callsState.kind = this.value; callsState.offset = 0; callsState.items = [];
    loadCalls(false);
  });
  $('#callDays').addEventListener('change', function () {
    callsState.days = this.value; callsState.offset = 0; callsState.items = [];
    loadCalls(false);
  });
  $('#callPrev').addEventListener('click', function () {
    callsState.offset = Math.max(0, callsState.offset - callsState.limit);
    callsState.items = [];
    loadCalls(false);
  });
  $('#callNext').addEventListener('click', function () {
    if (callsState.offset + callsState.limit < callsState.total) {
      callsState.offset += callsState.limit;
      loadCalls(true);
    }
  });
  onNearBottom($('#panel-calls .adm-table-wrap'), function () {
    if (callsState.items.length >= callsState.total) return;
    callsState.offset += callsState.limit;
    loadCalls(true);
  });

  $('#btnNewToken').addEventListener('click', function () {
    drawer.open(T("签发令牌"),
      TH("<label class=\"adm-field\"><span>名称（便于区分用途）</span><input id=\"ntName\" placeholder=\"例如：我的笔记本 agent\" maxlength=\"60\"></label><label class=\"adm-field\"><span>有效期</span><select id=\"ntDays\"><option value=\"7\">7 天</option><option value=\"30\">30 天</option><option value=\"90\" selected>90 天（默认）</option><option value=\"180\">180 天</option><option value=\"365\">1 年</option><option value=\"0\">永久（不建议）</option></select></label><div class=\"adm-form-actions\"><button class=\"adm-btn primary\" id=\"ntSave\">生成</button></div>"));

    $('#ntSave').addEventListener('click', function () {
      post('/agent/tokens', {
        name: $('#ntName').value.trim(),
        days: parseInt($('#ntDays').value, 10)
      }).then(function (r) {
        var exp = r.permanent ? T("永久有效") : TF("有效期至 {0}", fmtDate(r.expires_at));
        drawer.open(T("令牌已生成"),
          TH("<div class=\"adm-note-line\">{0}。请立即复制保存。</div><div class=\"adm-token-box\"><div class=\"adm-token-val\" id=\"tokVal\">{1}</div></div><div class=\"adm-token-warn\">这个令牌只会显示这一次，关掉后就查不到了。如果丢失，只能吊销后重新生成。</div><div class=\"adm-form-actions\"><button class=\"adm-btn primary\" id=\"tokCopy\">复制令牌</button><button class=\"adm-btn\" id=\"tokDone\">完成</button></div>", esc(exp), esc(r.token)));
        $('#tokCopy').addEventListener('click', function () {
          var v = $('#tokVal').textContent;
          var done = function () { toast(T("已复制")); };
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(v).then(done).catch(function () { fallback(); });
          } else { fallback(); }
          function fallback() {
            var ta = document.createElement('textarea');
            ta.value = v; ta.style.position = 'fixed'; ta.style.opacity = '0';
            document.body.appendChild(ta); ta.select();
            try { document.execCommand('copy'); done(); } catch (e) { toast(T("请手动复制")); }
            document.body.removeChild(ta);
          }
        });
        $('#tokDone').addEventListener('click', function () {
          drawer.close();
          loadTokens();
        });
      }).catch(function (e) { toast(e.message); });
    });
  });

  // ================= 回收站 =================
  var trashState = { offset: 0, limit: 50, total: 0, loading: false, items: [] };

  function loadTrash(append) {
    if (trashState.loading) return;
    trashState.loading = true;
    api('/trash?limit=' + trashState.limit + '&offset=' + trashState.offset)
      .then(function (d) {
        trashState.total = d.total;
        trashState.items = d.items || [];
        trashState.loading = false;
        // 空的时候这里不再写「回收站是空的」—— 表格空态已经写了一遍，
        // 上下重复两行同样的话很啰嗦
        $('#trashCount').textContent = d.total
          ? TF("共 {0} 份，{1} 天后自动彻底删除", d.total, d.keep_days)
          : '';

        var trashHtml = d.items.length ? d.items.map(function (x) {
          // 剩余天数用后端算好的值：前端自己算会因时区/时钟偏差对不上
          var left = x.days_left;
          var cls = left <= 3 ? 'bad' : (left <= 7 ? 'warn' : 'mute');
          return TH("<tr data-mrow=\"trash\" data-id=\"{8}\"><td class=\"col-title\">{0}</td><td class=\"col-kind\">{1}</td><td class=\"col-family\">{2}</td><td class=\"col-owner\">{3}</td><td class=\"col-size num\">{4}</td><td class=\"col-time\">{5}</td><td class=\"col-left\"><span class=\"adm-badge {6}\">{7} 天</span></td><td class=\"col-act\"><button class=\"adm-btn sm\" data-restore=\"{8}\">恢复</button> <button class=\"adm-btn sm danger\" data-purge=\"{9}\">彻底删除</button></td><td class=\"m-only\"><div class=\"m-1\">{0}</div><div class=\"m-2\">{1} · {2} · 剩余 {7} 天</div></td></tr>", esc(dt(x)), esc(kindLabel(x.kind)), esc(x.family || '—'), esc(x.owner_name || '—'), fmtSize(x.size), esc(fmtDate(x.deleted_at)), cls, left, esc(x.id), esc(x.id));
        }).join('') : TH("<tr><td colspan=\"8\" class=\"adm-empty\">回收站是空的</td></tr>");

        if (append) {
          $('#trashRows').insertAdjacentHTML('beforeend', trashHtml);
        } else {
          $('#trashRows').innerHTML = trashHtml;
        }

        $$('#trashRows [data-restore]').forEach(function (b) {
          if (b.dataset.bound) return;
          b.dataset.bound = '1';
          b.addEventListener('click', function () {
            post('/trash/' + b.getAttribute('data-restore') + '/restore', {})
              .then(function () { toast(T("已恢复")); loadTrash(); })
              .catch(function (e) { toast(e.message); });
          });
        });
        $$('#trashRows [data-purge]').forEach(function (b) {
          if (b.dataset.bound) return;
          b.dataset.bound = '1';
          b.addEventListener('click', function () {
            if (!confirm(T("彻底删除后无法恢复，原件和阅读记录都会清掉。确定继续？"))) return;
            del('/trash/' + b.getAttribute('data-purge'))
              .then(function () { toast(T("已彻底删除")); loadTrash(); })
              .catch(function (e) { toast(e.message); });
          });
        });

        var page = Math.floor(trashState.offset / trashState.limit) + 1;
        var pages = Math.max(1, Math.ceil(d.total / trashState.limit));
        $('#trashPageInfo').textContent = page + ' / ' + pages;
        $('#trashPrev').disabled = trashState.offset <= 0;
        $('#trashNext').disabled = trashState.offset + trashState.limit >= d.total;
      }).catch(function (e) {
        trashState.loading = false;
        if (!append) {
          $('#trashRows').innerHTML =
            '<tr><td colspan="8" class="adm-empty">' + esc(e.message) + '</td></tr>';
        }
      });
  }

  $('#trashPrev').addEventListener('click', function () {
    trashState.offset = Math.max(0, trashState.offset - trashState.limit);
    loadTrash();
  });
  $('#trashNext').addEventListener('click', function () {
    if (trashState.offset + trashState.limit < trashState.total) {
      trashState.offset += trashState.limit;
      loadTrash();
    }
  });
  onNearBottom($('#panel-trash .adm-table-wrap'), function () {
    if (trashState.offset + trashState.limit >= trashState.total) return;
    trashState.offset += trashState.limit;
    loadTrash(true);
  });

  // ================= 定时 =================
  //
  // 回收站过期清理 / 审计过期清理。周期与保留天数都在这儿改，
  // 改完存 app_settings，服务进程下一个 tick 就按新值跑（不用重启）。
  // 「立即执行」是不可逆的清理，所以必须二次确认，且确认框里写明保留天数。
  function loadTasks() {
    api('/admin/tasks').then(function (d) {
      $('#taskCount').textContent = TF("共 {0} 个任务", d.jobs.length);
      $('#taskList').innerHTML = d.jobs.map(function (j) {
        var last = j.last;
        var lastTxt = last
          ? TH("{0} · 处理 {1} {2} · 耗时 {3}ms", esc(last.at), last.n, esc(j.unit),
               last.ms)
          : T("还没跑过");
        var lastCls = last ? (last.ok ? 'ok' : 'bad') : 'mute';
        var off = Number(j.hours) === 0;
        // 状态徽标：关掉的任务要一眼看出来。不能只靠输入框里的 0 ——
        // 那看起来像「周期很短」而不是「停用」。
        var stateBadge = off
          ? TH("<span class=\"adm-badge mute\">已关闭</span>")
          : TH("<span class=\"adm-badge ok\">已启用</span>");
        // 只有周期设成 0 才算「关」。没排期（next_at 空）不能写成已关闭 ——
        // 旁边徽章还写着已启用，两句话互相打脸。
        var nextTxt = off ? T("已关闭")
          : (j.next_at ? TF("下次 {0}", fmtDate(j.next_at)) : '');
        var keep = j.keep ? TH("<label class=\"adm-taskfield\">" +
          "<span>{0}</span>" +
          "<input class=\"adm-input sm\" type=\"number\" min=\"{1}\" max=\"{2}\" " +
          "value=\"{3}\" data-tkeep=\"{4}\"><em>天</em></label>",
          esc(j.keep.label), j.keep.min, j.keep.max, j.keep.value, esc(j.id)) : '';
        return TH("<div class=\"adm-task\" data-task=\"{0}\">" +
          "<div class=\"adm-taskhead\"><span class=\"adm-taskname\">{1}</span>{2}</div>" +
          "<div class=\"adm-taskdesc\">{3}</div>" +
          "<div class=\"adm-taskgrid\">" +
          "<label class=\"adm-taskfield\"><span>周期</span>" +
          "<input class=\"adm-input sm\" type=\"number\" min=\"0\" max=\"720\" " +
          "value=\"{4}\" data-thours=\"{5}\"><em>小时（0 = 关）</em></label>{6}" +
          "</div>" +
          "<div class=\"adm-taskmeta\">" +
          "<span class=\"adm-badge {7}\">{8}</span>" +
          "<span class=\"adm-taskwhen\">{9}</span></div>" +
          "<div class=\"adm-taskacts\">" +
          "<button class=\"adm-btn sm\" data-tsave=\"{10}\">保存</button>" +
          "<button class=\"adm-btn sm danger\" data-trun=\"{11}\">立即执行</button>" +
          "</div></div>",
          esc(j.id), esc(j.label), stateBadge,
          esc(j.desc), j.hours, esc(j.id), keep,
          lastCls, esc(lastTxt), esc(nextTxt), esc(j.id), esc(j.id));
      }).join('') || TH("<p class=\"adm-empty\">没有定时任务</p>");

      $$('#taskList [data-tsave]').forEach(function (b) {
        b.addEventListener('click', function () {
          var id = b.getAttribute('data-tsave');
          var box = b.closest('.adm-task');
          var hours = box.querySelector('[data-thours]').value;
          var keepEl = box.querySelector('[data-tkeep]');
          var body = { hours: Number(hours) };
          if (keepEl) body.keep_days = Number(keepEl.value);
          post('/admin/tasks/' + id, body).then(function () {
            toast(T("已保存")); loadTasks();
          }).catch(function (e) { toast(e.message); });
        });
      });
      $$('#taskList [data-trun]').forEach(function (b) {
        b.addEventListener('click', function () {
          var id = b.getAttribute('data-trun');
          var job = d.jobs.filter(function (x) { return x.id === id; })[0] || {};
          var keep = job.keep ? TF("（保留 {0} 天）", job.keep.value) : '';
          if (!confirm(TF("立即执行「{0}」{1}？\n清理不可恢复。", job.label || id, keep))) return;
          post('/admin/tasks/' + id + '/run', {}).then(function (r) {
            toast(r.skipped ? T("另一个进程正在跑，稍后再试")
              : TF("已执行，处理 {0} 项", r.n));
            loadTasks();
          }).catch(function (e) { toast(e.message); });
        });
      });
    }).catch(function (e) {
      $('#taskList').innerHTML = '<p class="adm-empty">' + esc(e.message) + '</p>';
    });
  }

  // ================= 专题 =================
  //
  // 专题原来是 docs.family 字符串，现在是 families 实体表。
  // 这个分页是「管理员能看到全部专题并管起来」的地方——
  // 之前只有书架侧栏那个列表（点进去是筛选）和专题页（只能改自己看的），
  // 管理员没有一处能总览 + 改名 + 归档 + 删除所有专题。
  var famState = { q: '', items: [] };

  var FAM_KIND_LABEL = {
    course: T("课程"), seminar: T("研讨"), series: T("系列"), project: T("项目"), misc: T("其他")
  };
  var FAM_VIS_LABEL = { internal: T("内部可见"), admin_only: T("仅管理员") };

  function loadFamilies() {
    api('/families?archived=1').then(function (d) {
      famState.items = d.items || [];
      var sum = d.summary || {};
      $('#famSummary').textContent = famState.items.length
        ? TF("{0} 个专题 · {1} 份已归档 · {2} 份未归类", sum.total, sum.docs, sum.unfiled)
        : '';
      renderFamilies();
    }).catch(function (e) {
      $('#famRows').innerHTML =
        '<tr><td colspan="5" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  function renderFamilies() {
    var kw = (famState.q || '').toLowerCase();
    var items = famState.items.filter(function (f) {
      if (!kw) return true;
      return (f.name || '').toLowerCase().indexOf(kw) >= 0 ||
             (f.description || '').toLowerCase().indexOf(kw) >= 0;
    });

    $('#famRows').innerHTML = items.length ? items.map(function (f) {
      var arch = f.status === 'archived';
      return TH("<tr data-mrow=\"family\" data-id=\"{6}\"><td class=\"col-title\">{0}{1}{2}</td><td class=\"col-kind\">{3}</td><td class=\"num\">{4}</td><td class=\"col-status\">{5}</td><td class=\"col-act\"><button class=\"adm-btn sm\" data-famedit=\"{6}\">编辑</button> <a class=\"adm-btn sm\" href=\"{7}/?topic={8}\" target=\"_blank\" rel=\"noopener\">打开</a></td><td class=\"m-only\"><div class=\"m-1\">{0}</div><div class=\"m-2\">{3} · {4} 份</div></td></tr>", esc(f.name), arch ? TH(" <span class=\"adm-badge mute\">已归档</span>") : '', f.auto ? TH(" <span class=\"adm-badge warn\">待归类</span>") : '', esc(FAM_KIND_LABEL[f.kind] || T("其他")), f.count, esc(FAM_VIS_LABEL[f.visibility] || T("内部可见")), esc(f.id), PREFIX, esc(f.id));
    }).join('') : '<tr><td colspan="5" class="adm-empty">' +
      (kw ? T("没有匹配的专题") : T("还没有专题")) + '</td></tr>';

    $$('#famRows [data-famedit]').forEach(function (b) {
      b.addEventListener('click', function () {
        var f = famState.items.filter(function (x) { return x.id === b.getAttribute('data-famedit'); })[0];
        openFamEditor(f);
      });
    });
  }

  function openFamEditor(f) {
    if (!f) return;
    var kindOpts = Object.keys(FAM_KIND_LABEL).map(function (k) {
      return '<option value="' + k + '"' + (k === f.kind ? ' selected' : '') + '>' +
        esc(FAM_KIND_LABEL[k]) + '</option>';
    }).join('');
    var visOpts = Object.keys(FAM_VIS_LABEL).map(function (k) {
      return '<option value="' + k + '"' + (k === f.visibility ? ' selected' : '') + '>' +
        esc(FAM_VIS_LABEL[k]) + '</option>';
    }).join('');

    var html =
      TH("<label class=\"adm-field\"><span>名称</span><input id=\"faName\" value=\"{0}\" maxlength=\"60\"></label><div class=\"adm-form-row\"><label class=\"adm-field\"><span>类型</span><select id=\"faKind\">{1}</select></label><label class=\"adm-field\"><span>可见性</span><select id=\"faVis\">{2}</select></label></div><label class=\"adm-field\"><span>简介</span><textarea id=\"faDesc\" maxlength=\"600\">{3}</textarea></label><label class=\"adm-field\"><span>讲师 / 主办</span><input id=\"faLect\" value=\"{4}\" maxlength=\"80\"></label><div class=\"adm-note-line\" style=\"margin:4px 0 10px\">{5} 份文档 · 排序方式 {6}</div><div class=\"adm-form-actions\"><button class=\"adm-btn primary\" id=\"faSave\">保存</button><button class=\"adm-btn\" id=\"faArch\">{7}</button><button class=\"adm-btn danger\" id=\"faDel\">删除专题</button></div>", esc(f.name), kindOpts, visOpts, esc(f.description || ''), esc(f.lecturer || ''), f.count, esc(f.sort_mode || 'created'), f.status === 'archived' ? T("恢复") : T("归档"));

    drawer.open(T("编辑专题"), html);

    $('#faSave').addEventListener('click', function () {
      post('/families/' + f.id + '/update', {
        name: $('#faName').value.trim(),
        kind: $('#faKind').value,
        visibility: $('#faVis').value,
        description: $('#faDesc').value.trim(),
        lecturer: $('#faLect').value.trim()
      }).then(function () {
        toast(T("已保存"));
        drawer.close();
        loadFamilies();
      }).catch(function (e) { toast(e.message); });
    });

    $('#faArch').addEventListener('click', function () {
      var next = f.status === 'archived' ? 'active' : 'archived';
      post('/families/' + f.id + '/update', { status: next }).then(function () {
        toast(next === 'archived' ? T("已归档") : T("已恢复"));
        drawer.close();
        loadFamilies();
      }).catch(function (e) { toast(e.message); });
    });

    $('#faDel').addEventListener('click', function () {
      var msg = TF("删除专题「{0}」？\n\n里面的 {1} 份文档不会被删除，只会回到「未归类」。", f.name, f.count);
      if (!confirm(msg)) return;
      del('/families/' + f.id).then(function (r) {
        toast(TF("已删除，{0} 份文档回到未归类", r.docs));
        drawer.close();
        loadFamilies();
      }).catch(function (e) { toast(e.message); });
    });
  }

  $('#famQ').addEventListener('input', function () {
    famState.q = $('#famQ').value.trim();
    renderFamilies();
  });

  $('#btnNewFamAdm').addEventListener('click', function () {
    drawer.open(T("新建专题"),
      TH("<label class=\"adm-field\"><span>名称</span><input id=\"faName\" maxlength=\"60\" placeholder=\"如：工业视觉 2026 秋\"></label><label class=\"adm-field\"><span>类型</span><select id=\"faKind\">{0}</select></label><label class=\"adm-field\"><span>简介</span><textarea id=\"faDesc\" maxlength=\"600\" placeholder=\"选填\"></textarea></label><label class=\"adm-field\"><span>讲师 / 主办</span><input id=\"faLect\" maxlength=\"80\" placeholder=\"选填\"></label><div class=\"adm-form-actions\"><button class=\"adm-btn primary\" id=\"faSave\">创建</button></div>", Object.keys(FAM_KIND_LABEL).map(function (k) {
          return '<option value="' + k + '"' + (k === 'course' ? ' selected' : '') + '>' +
            esc(FAM_KIND_LABEL[k]) + '</option>';
        }).join('')));

    $('#faSave').addEventListener('click', function () {
      var name = $('#faName').value.trim();
      if (!name) { toast(T("请填写专题名")); return; }
      post('/families', {
        name: name,
        kind: $('#faKind').value,
        description: $('#faDesc').value.trim(),
        lecturer: $('#faLect').value.trim()
      }).then(function () {
        toast(T("已创建"));
        drawer.close();
        loadFamilies();
      }).catch(function (e) { toast(e.message); });
    });
  });

  // ================= 标签 =================
  var tagState = { q: '', items: [] };

  function loadTags() {
    api('/admin/tags').then(function (d) {
      var kw = (tagState.q || '').toLowerCase();
      var items = d.items.filter(function (x) {
        return !kw || x.name.toLowerCase().indexOf(kw) >= 0;
      });
      tagState.items = items;
      $('#tagCount').textContent = d.total_tags
        ? TF("{0} 个标签，覆盖 {1} 份文档", d.total_tags, d.tagged_docs)
        : T("还没有标签");

      $('#tagRows').innerHTML = items.length ? items.map(function (x) {
        return TH("<tr data-mrow=\"tag\" data-id=\"{2}\"><td class=\"col-title\">{0}</td><td class=\"num\">{1}</td><td class=\"col-act\"><button class=\"adm-btn sm\" data-trename=\"{2}\">改名/合并</button> <button class=\"adm-btn sm danger\" data-tdel=\"{3}\">删除</button></td><td class=\"m-only\"><div class=\"m-1\">{0}</div><div class=\"m-2\">{1} 份文档</div></td></tr>", esc(x.name), x.count, esc(x.name), esc(x.name));
      }).join('') : TH("<tr><td colspan=\"3\" class=\"adm-empty\">没有匹配的标签</td></tr>");

      $$('#tagRows [data-trename]').forEach(function (b) {
        b.addEventListener('click', function () {
          var from = b.getAttribute('data-trename');
          var to = prompt(TF("把「{0}」改成：（输已存在的名字即可合并）", from), from);
          if (to === null) return;
          to = to.trim();
          if (!to || to === from) return;
          post('/admin/tags/rename', { from: from, to: to }).then(function (r) {
            toast(TF("已更新 {0} 份文档", r.updated));
            loadTags();
          }).catch(function (e) { toast(e.message); });
        });
      });
      $$('#tagRows [data-tdel]').forEach(function (b) {
        b.addEventListener('click', function () {
          var name = b.getAttribute('data-tdel');
          if (!confirm(TF("从所有文档上摘掉「{0}」？文档本身不受影响。", name))) return;
          del('/admin/tags?name=' + encodeURIComponent(name)).then(function (r) {
            toast(TF("已从 {0} 份文档上摘除", r.updated));
            loadTags();
          }).catch(function (e) { toast(e.message); });
        });
      });
    }).catch(function (e) {
      $('#tagRows').innerHTML =
        '<tr><td colspan="3" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  $('#tagQ').addEventListener('input', function () {
    tagState.q = $('#tagQ').value.trim();
    loadTags();
  });

  // ---------------- 启动 ----------------
  function boot() {
    // 主题跟随书架页的选择
    var saved = '';
    try { saved = localStorage.getItem('ad-theme') || ''; } catch (e) {}
    if (saved === 'dark') document.documentElement.setAttribute('data-theme', 'dark');

    api('/me').then(function (u) {
      $('#admMe').textContent = (u.nickname || u.username) + ' · ' + u.role_label;
      SELF_NAME = u.username || '';
      if ((u.perms || []).indexOf('manage') < 0) {
        document.querySelector('.adm-main').innerHTML =
          TH("<p class=\"adm-empty\">你没有系统管理权限，请联系管理员。</p>");
        $('#admTabs').hidden = true;
        return;
      }
      var valid = TABS;

      // 先看地址（/admin/docs 或 /admin#docs），再看会话里记的上次分页
      var fromUrl = tabFromLocation();
      var target = valid.indexOf(fromUrl) >= 0 ? fromUrl : '';
      if (!target && !isMobile()) {
        try { target = sessionStorage.getItem('adm:tab') || ''; } catch (e) {}
      }
      // 手机：/admin 就是目录页（不自动跳回上次的分区，
      // 否则「返回目录」会自己又跳回去）；桌面仍然是统计页。
      if (!target) target = isMobile() ? 'menu' : 'stats';

      // 恢复该分页上次的筛选条件与页码（sessionStorage，关掉标签页即清）
      var st = readState();
      if (st) applySavedState(st);

      switchTab(target);

      // 表格滚动位置：要等数据渲染完再恢复
      if (st && st.scroll) {
        setTimeout(function () {
          setPanelScroll(target, st.scroll[target]);
        }, 900);
      }
    }).catch(function () {
      location.replace(PREFIX + '/login?next=' + encodeURIComponent('/admin'));
    });
  }

  // 表格滚动位置：滚动停止后再存，避免每帧都写 sessionStorage
  var scrollTimer = null;
  function bindScrollSave() {
    function onScroll() {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(saveState, 300);
    }
    ['docs', 'audit', 'searches', 'shares', 'tokens'].forEach(function (name) {
      var wrap = $('#panel-' + name + ' .adm-table-wrap');
      if (!wrap) return;
      wrap.addEventListener('scroll', onScroll, { passive: true });
    });
    // 手机整页滚动：window 也要存（表格容器已不滚）。
    // 详情页打开时不要存 —— openDetail 会 scrollTo(0,0)，这一下会触发
    // scroll 事件、300ms 后把「列表的滚动位置」覆写成 0，返回就回不到原处。
    window.addEventListener('scroll', function () {
      if (!isMobile()) return;
      if (!$('#panel-detail').hidden) return;
      onScroll();
    }, { passive: true });
  }
  // 筛选变动立刻存（用户可能直接关页面）
  ['docQ', 'docKind', 'docStatus', 'docOcr', 'docSort',
   'audQ', 'audUser', 'audAction', 'audDays', 'tokQ', 'tokUser', 'tokStatus',
   'srchQ', 'srchUser', 'srchResult', 'srchDays',
   'usrQ', 'usrRole', 'usrStatus'].forEach(function (id) {
    var el = document.getElementById(id);
    if (el) el.addEventListener('change', saveState);
  });
  bindScrollSave();

  // 用户页的卡片/列表偏好是 localStorage（跨会话记住），
  // 所以初始值要在 boot 前就套到 DOM 上 —— loadUsers 渲染时
  // 两个容器都要有内容，切换视图不需要重新请求。
  usersState.view = usrView();
  setTimeout(function () { setUsrView(usrView()); }, 0);

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();