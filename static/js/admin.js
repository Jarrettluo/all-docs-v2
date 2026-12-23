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
        throw new Error('未登录');
      }
      return r.json().then(function (j) {
        if (r.status === 403 || j.code === 403) {
          throw new Error(j.msg || j.detail || '没有管理权限');
        }
        if (!r.ok) throw new Error(j.detail || j.msg || ('HTTP ' + r.status));
        if (j.code !== 0) throw new Error(j.msg || '请求失败');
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
  function onNearBottom(wrap, fn) {
    if (!wrap) return;
    var timer = null;
    wrap.addEventListener('scroll', function () {
      if (!isMobile()) return;
      if (timer) return;                     // 节流：一次滚动只触发一次
      timer = setTimeout(function () {
        timer = null;
        var left = wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight;
        if (left < 240) fn();
      }, 120);
    }, { passive: true });
  }

  function fmtSize(n) {
    n = Number(n || 0);
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(0) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
    return (n / 1073741824).toFixed(2) + ' GB';
  }
  function fmtDate(s) { return (s || '').slice(0, 16).replace('T', ' '); }

  var KIND_LABEL = {
    pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel',
    text: '文本', markdown: 'Markdown', html: '网页',
    image: '图片', patent: '专利', standard: '标准',
    courseware: '课件', contract: '合同', report: '报告', manual: '手册', other: '其他'
  };
  function kindLabel(k) { return KIND_LABEL[k] || (k || '').toUpperCase() || '—'; }

  // 展示用标题（带扩展名）。edTitle 那个 input 必须留着原始 title。
  function dt(x) { return (x && (x.display_title || x.title)) || ''; }

  var STATUS_LABEL = {
    '': '未解析', pending: '排队中', parsing: '解析中', ready: '就绪', failed: '失败'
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
    audit: { q: 'audQ', action: 'audAction', days: 'audDays' }
  };

  function stateObj() {
    // 把各分页的筛选与页码、以及表格滚动位置一起存
    var o = { tab: current, filters: {}, scroll: {} };
    Object.keys(FILTER_MAP).forEach(function (name) {
      var st = (name === 'docs') ? docState : audState;
      var f = {};
      Object.keys(FILTER_MAP[name]).forEach(function (k) { f[k] = st[k]; });
      f.offset = st.offset;
      o.filters[name] = f;
      var wrap = $('#panel-' + name + ' .adm-table-wrap');
      o.scroll[name] = wrap ? wrap.scrollTop : 0;
    });
    var sw = $('#panel-shares .adm-table-wrap');
    var tw = $('#panel-tokens .adm-table-wrap');
    o.scroll.shares = sw ? sw.scrollTop : 0;
    o.scroll.tokens = tw ? tw.scrollTop : 0;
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
      var target = (name === 'docs') ? docState : audState;
      Object.keys(FILTER_MAP[name]).forEach(function (k) {
        if (saved[k] !== undefined) target[k] = saved[k];
      });
      if (saved.offset !== undefined) target.offset = saved.offset;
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

  function openDetail(kind, row, extraActions) {
    detailFrom = current;
    if (isMobile()) saveState();

    var title = '', kv = '', acts = '';

    if (kind === 'doc') {
      title = row.title || '文档详情';
      kv = detailRow('标题', row.title) +
        detailRow('类型', kindLabel(row.kind)) +
        detailRow('专题', row.family) +
        detailRow('批次', row.batch) +
        detailRow('标准号', row.doc_no) +
        detailRow('年份', row.year) +
        detailRow('上传者', row.owner_name) +
        detailRow('状态', STATUS_LABEL[row.status || ''] || row.status) +
        detailRow('OCR', row.ocr ? '是' : '否') +
        detailRow('大小', fmtSize(row.size)) +
        detailRow('页数', row.page_count) +
        detailRow('字符数', row.char_count) +
        detailRow('标签', (row.tags || []).join('、')) +
        detailRow('入库时间', fmtDate(row.created_at)) +
        detailRow('失败原因', row.error);
      acts = '<button class="adm-btn primary" data-d="edit">编辑属性</button>' +
        '<button class="adm-btn" data-d="open">打开阅读页</button>' +
        '<button class="adm-btn" data-d="history">操作记录</button>';
    } else if (kind === 'audit') {
      title = row.action_label || '操作详情';
      kv = detailRow('时间', row.created_at) +
        detailRow('用户', row.username) +
        detailRow('动作', row.action_label) +
        detailRow('对象类型', row.target_type) +
        detailRow('对象', row.target_name) +
        detailRow('IP', row.ip) +
        detailRow('浏览器', row.ua) +
        detailRow('详情', row.detail);
      if (row.target_type === 'doc' && row.target_id) {
        acts = '<button class="adm-btn" data-d="open">打开该文档</button>';
      }
    } else if (kind === 'share') {
      title = row.title || '分享详情';
      var st = row.expired ? '已过期'
        : (row.permanent ? '永久' : ('剩余 ' + (row.days_left != null ? row.days_left : '?') + ' 天'));
      kv = detailRow('对象', row.title) +
        detailRow('范围', row.scope === 'family' ? ('专题 · ' + (row.doc_count || 0) + ' 份') : '单份') +
        detailRow('分享人', row.created_by_name || '—') +
        detailRow('状态', st) +
        detailRow('浏览', row.views) +
        detailRow('下载', row.downloads + (row.max_downloads ? ' / ' + row.max_downloads : '')) +
        detailRow('过期时间', row.permanent ? '永久' : (row.expires_at_text || row.expires_at)) +
        detailRow('创建时间', row.created_at) +
        detailRow('最近访问', row.last_access) +
        detailRow('密码', row.has_password ? '有' : '无') +
        detailRow('备注', row.note);
      acts = '<button class="adm-btn" data-d="visits">访问记录</button>' +
        '<button class="adm-btn" data-d="open">打开分享</button>' +
        '<button class="adm-btn danger" data-d="revoke">撤销分享</button>';
    } else if (kind === 'token') {
      title = row.name || '令牌详情';
      var tst = !row.enabled ? '已停用'
        : (row.expired ? '已过期'
        : (row.permanent ? '有效 · 永久'
        : ('剩余 ' + (row.days_left != null ? row.days_left : '?') + ' 天')));
      kv = detailRow('名称', row.name) +
        detailRow('所属用户', row.nickname || row.username) +
        detailRow('状态', tst) +
        detailRow('调用次数', row.use_count) +
        detailRow('最近使用', row.last_used) +
        detailRow('创建时间', row.created_at) +
        detailRow('过期时间', row.permanent ? '永久' : (row.expires_at_text || row.expires_at));
      // 默认令牌的「停用/吊销」是假的：default_token() 每次取提示词都会
      // 把 enabled 拉回 1，吊销后也用同一个派生值重建。给它换成「重置」
      // （rotate_default：版本号 +1，旧值再也派生不出来）。
      // 手机上列表只露「详情」，所以这里必须给对，否则手机端无有效操作。
      acts = row.is_default
        ? '<button class="adm-btn primary" data-d="rotate">重置令牌</button>'
        : '<button class="adm-btn" data-d="toggle">' + (row.enabled ? '停用' : '启用') + '</button>' +
          '<button class="adm-btn danger" data-d="revoke">吊销令牌</button>';
    }

    $('#detailTitle').textContent = title;
    $('#detailBody').innerHTML =
      '<dl class="adm-kv">' + kv + '</dl>' +
      '<div class="adm-detail-acts">' + acts + '</div>';

    $$('.adm-panel').forEach(function (x) { x.hidden = x.id !== 'panel-detail'; });
    $('#panel-detail').hidden = false;
    window.scrollTo(0, 0);

    // 按钮各自绑定（用闭包拿到当前行）
    $$('#detailBody [data-d]').forEach(function (b) {
      b.addEventListener('click', function () {
        var act = b.getAttribute('data-d');
        if (act === 'edit') { openDocEditor(row); }
        else if (act === 'open') {
          if (kind === 'doc') window.open(PREFIX + '/r/' + row.id, '_blank');
          else if (kind === 'share') window.open(PREFIX + '/s/' + row.token, '_blank');
          else if (kind === 'audit') window.open(PREFIX + '/r/' + row.target_id, '_blank');
        } else if (act === 'history') { openDocHistory(row); }
        else if (act === 'visits') { openShareVisits(row); }
        else if (act === 'revoke') {
          if (kind === 'share') {
            if (!confirm('撤销这个分享链接？撤销后旧链接立即失效。')) return;
            del('/shares/' + row.id).then(function () {
              toast('已撤销'); closeDetail(); loadShares();
            }).catch(function (e) { toast(e.message); });
          } else if (kind === 'token') {
            if (!confirm('吊销这个令牌？使用它的智能体会立即失效。')) return;
            del('/agent/tokens/' + row.id).then(function () {
              toast('已吊销'); closeDetail(); loadTokens();
            }).catch(function (e) { toast(e.message); });
          }
        } else if (act === 'rotate') {
          if (!confirm('重置默认令牌？\n旧令牌立即失效，下次复制提示词会得到新的。')) return;
          post('/agent/tokens/rotate', {}).then(function () {
            toast('已重置'); closeDetail(); loadTokens();
          }).catch(function (e) { toast(e.message); });
        } else if (act === 'toggle') {
          post('/agent/tokens/' + row.id + '/toggle', { enabled: !row.enabled })
            .then(function () { toast(row.enabled ? '已停用' : '已启用'); closeDetail(); loadTokens(); })
            .catch(function (e) { toast(e.message); });
        }
      });
    });
  }

  function closeDetail() {
    $('#panel-detail').hidden = true;
    var back = detailFrom || 'stats';
    $$('.adm-panel').forEach(function (x) { x.hidden = x.id !== 'panel-' + back; });
    // 恢复滚动位置（详情页前存过）
    var st = readState();
    if (st && st.scroll && st.scroll[back] != null) {
      var wrap = $('#panel-' + back + ' .adm-table-wrap');
      if (wrap) wrap.scrollTop = st.scroll[back];
    }
    current = back;
    detailFrom = '';
  }

  function openDocHistory(row) {
    api('/admin/doc/' + row.id + '/history').then(function (d) {
      var html = '<div class="adm-hist">' + (d.items.length ? d.items.map(function (h) {
        return '<div class="adm-hist-item">' +
          '<span class="adm-hist-time">' + esc(h.created_at) + '</span>' +
          '<span class="adm-hist-who">' + esc(h.username || '—') + '</span>' +
          '<span class="adm-hist-act">' + esc(h.action_label) + '</span>' +
          '<span class="adm-hist-detail">' + esc(h.detail || '') + '</span>' +
          '</div>';
      }).join('') : '<p class="adm-empty">还没有操作记录</p>') + '</div>';
      if (isMobile()) {
        $('#detailTitle').textContent = '操作记录';
        $('#detailBody').innerHTML =
          '<div class="adm-detail-hist">' + html + '</div>';
      } else {
        drawer.open('操作记录 · ' + d.doc.title, html);
      }
    }).catch(function (e) { toast(e.message); });
  }

  function openShareVisits(row) {
    api('/shares/' + row.id + '/visits').then(function (d) {
      var srow = d.share;
      var head = '<div class="adm-note-line" style="margin-bottom:10px">' +
        '范围：' + (srow.scope === 'family' ? '专题「' + esc(srow.family) + '」共 ' +
          (srow.doc_count || 0) + ' 份' : '单份文档') + '<br>' +
        '分享人：' + esc(srow.created_by_name || '—') + '<br>' +
        '浏览 ' + (srow.views || 0) + ' 次 · 下载 ' + (srow.downloads || 0) + ' 次 · ' +
        (srow.permanent ? '永久有效' : '过期 ' + esc(srow.expires_at_text || '')) +
        (srow.has_password ? ' · 有密码' : '') + '</div>';
      var list = d.items.length ? d.items.map(function (v) {
        return '<div class="adm-hist-item">' +
          '<span class="adm-hist-time">' + esc(v.created_at) + '</span>' +
          '<span class="adm-hist-who">' + esc(v.ip || '—') + '</span>' +
          '<span class="adm-hist-act">' + (v.action === 'download' ? '下载' : '浏览') + '</span>' +
          '<span class="adm-hist-detail">' + esc(String(v.ua || '').slice(0, 80)) + '</span>' +
          '</div>';
      }).join('') : '<p class="adm-empty">还没有人访问</p>';
      if (isMobile()) {
        $('#detailTitle').textContent = '访问记录';
        $('#detailBody').innerHTML = head + '<div class="adm-detail-hist adm-hist">' + list + '</div>';
      } else {
        drawer.open('访问记录 · ' + srow.title, head + '<div class="adm-hist">' + list + '</div>');
      }
    }).catch(function (e) { toast(e.message); });
  }

  $('#detailBack').addEventListener('click', closeDetail);
  // 手机返回键 / 浏览器后退
  window.addEventListener('popstate', function () {
    if (!$('#panel-detail').hidden) closeDetail();
  });

  // ---------------- 分页切换 ----------------
  var current = 'stats';
  var loaded = {};

  function switchTab(name) {
    // 离开当前分页前，把它的筛选/页码/滚动位置存下来
    if (current && current !== name) saveState();
    current = name;
    $$('.adm-tab').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-tab') === name);
    });
    $$('.adm-panel').forEach(function (p) {
      p.hidden = p.id !== 'panel-' + name;
    });
    try { sessionStorage.setItem('adm:tab', name); } catch (e) {}
    // 懒加载：第一次进这个分页才请求
    if (!loaded[name]) {
      loaded[name] = true;
      ({ stats: loadStats, docs: loadDocs, audit: loadAudit,
         shares: loadShares, users: loadUsers, tokens: loadTokens,
         trash: loadTrash, tags: loadTags, families: loadFamilies })[name]();
    }
    if (history.replaceState) {
      history.replaceState(null, '', '#' + name);
    }
  }
  $('#admTabs').addEventListener('click', function (e) {
    var b = e.target.closest('[data-tab]');
    if (b) switchTab(b.getAttribute('data-tab'));
  });

  // 浏览器前进/后退、或者直接改地址栏 hash 时也要切分页。
  // 之前只监听点击，结果「#docs 改成 #tokens」页面纹丝不动，
  // 用户以为卡住了（书签/分享链接也失效）。
  window.addEventListener('hashchange', function () {
    var name = (location.hash || '').replace('#', '');
    if (name && name !== current) switchTab(name);
  });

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
        ['文档总数', d.docs, '', '文件 ' + d.docs + ' 份'],
        ['占用空间', sizeVal, sizeUnit, '合计 ' + fmtSize(d.bytes)],
        ['专题数', d.families, '', '按文件夹自动归组'],
        ['总页数', d.pages, '', d.chars + ' 字符'],
        ['OCR 文档', d.ocr_docs, '', '扫描件识别的'],
        ['用户', d.users.active, '', '共 ' + d.users.total + ' 个'],
        ['分享链接', d.shares.live, '', '共 ' + d.shares.total + ' 个，浏览 ' + d.shares.visits + ' 次'],
        ['审计记录', d.audit.total, '', '智能体调用 ' + d.agent.calls + ' 次']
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
        : '<p class="adm-empty">暂无数据</p>';

      var maxS = Math.max.apply(null, d.by_status.map(function (x) { return x.count; }).concat([1]));
      $('#statStatus').innerHTML = d.by_status.length
        ? d.by_status.map(function (x) {
            return barRow(STATUS_LABEL[x.key] || x.key || '未知', x.count, maxS, '', true);
          }).join('')
        : '<p class="adm-empty">暂无数据</p>';

      $('#statFamilies').innerHTML = d.top_families.length
        ? d.top_families.map(function (x) {
            return '<tr><td><a class="adm-title-cell" href="' + PREFIX +
              '/?family=' + encodeURIComponent(x.key) + '">' + esc(x.key) + '</a></td>' +
              '<td class="num">' + x.count + '</td><td class="num">' + x.mb + ' MB</td></tr>';
          }).join('')
        : '<tr><td colspan="3" class="adm-empty">暂无数据</td></tr>';

      $('#statTopDocs').innerHTML = d.top_docs.length
        ? d.top_docs.map(function (x) {
            return '<tr><td><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
              '" target="_blank" rel="noopener">' + esc(dt(x)) + '</a></td>' +
              '<td class="num">' + fmtSize(x.size) + '</td>' +
              '<td class="num">' + (x.page_count || 0) + '</td></tr>';
          }).join('')
        : '<tr><td colspan="3" class="adm-empty">暂无数据</td></tr>';

      // 阅读统计：来自 audit_logs 聚合，不另建计数表
      api('/admin/popular?days=30&limit=10').then(function (p) {
        $('#statPopularHint').textContent =
          '近 30 天 · 阅读 ' + p.total_views + ' 次 / 下载 ' + p.total_downloads +
          ' 次 / ' + p.active_users + ' 人';
        $('#statPopular').innerHTML = p.items.length
          ? p.items.map(function (x) {
              return '<tr><td><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
                '" target="_blank" rel="noopener">' + esc(dt(x)) + '</a></td>' +
                '<td class="num">' + x.views + '</td>' +
                '<td class="num">' + x.downloads + '</td></tr>';
            }).join('')
          : '<tr><td colspan="3" class="adm-empty">还没有阅读记录</td></tr>';
      }).catch(function () {
        $('#statPopular').innerHTML =
          '<tr><td colspan="3" class="adm-empty">统计加载失败</td></tr>';
      });

      var fb = $('#statFailedBox');
      if (d.failed_docs.length) {
        fb.hidden = false;
        $('#statFailed').innerHTML = d.failed_docs.map(function (x) {
          return '<tr><td><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
            '" target="_blank" rel="noopener">' + esc(dt(x)) + '</a></td>' +
            '<td style="color:var(--ink-4);font-size:12px">' + esc(x.error || '—') + '</td></tr>';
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
      $('#docCount').textContent = '共 ' + d.total + ' 份';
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
          o.value = k.key; o.textContent = (STATUS_LABEL[k.key] || k.key || '未知') + '（' + k.count + '）';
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
        return '<tr>' +
          '<td class="col-title"><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
            '" target="_blank" rel="noopener" title="' + esc(dt(x)) + '">' + esc(dt(x)) + '</a></td>' +
          '<td class="col-kind">' + esc(kindLabel(x.kind)) + '</td>' +
          '<td class="col-family">' + esc(x.family || '—') + '</td>' +
          '<td class="col-owner">' + esc(x.owner_name || '—') + '</td>' +
          '<td class="col-status">' + statusBadge(x.status) + '</td>' +
          '<td class="col-size num">' + fmtSize(x.size) + '</td>' +
          '<td class="col-pages num">' + (x.page_count || 0) + '</td>' +
          '<td class="col-time">' + esc(fmtDate(x.created_at)) + '</td>' +
          // 手机显示「详情」（进整页），桌面显示「编辑」（开抽屉）。
          // 两个按钮都在 DOM 里，由 CSS 按断点显隐，避免 JS 判断断点。
          '<td class="col-act">' +
            '<button class="adm-btn sm only-mobile-btn" data-detail="' + esc(x.id) + '">详情</button>' +
            '<button class="adm-btn sm only-desktop-btn" data-doc="' + esc(x.id) + '">编辑</button>' +
          '</td>' +
          '</tr>';
      }).join('') : '<tr><td colspan="9" class="adm-empty">没有符合条件的文档</td></tr>';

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
      '<div class="adm-form-row">' +
        '<label class="adm-field"><span>标题</span>' +
          '<input id="edTitle" value="' + esc(x.title) + '"></label>' +
        '<label class="adm-field"><span>类型</span><select id="edKind">' +
          kinds.map(function (k) {
            return '<option value="' + k + '"' + (k === x.kind ? ' selected' : '') + '>' +
              esc(kindLabel(k)) + '</option>';
          }).join('') + '</select></label>' +
      '</div>' +
      '<div class="adm-form-row">' +
        // 专题必须是已存在的（families 表），所以用下拉而不是自由输入。
        // 原来是个文本框，管理员改一个字就造出孤儿：
        // docs.family 叫 X 但 families 里没有 X —— 这份文档在专题页与侧栏都看不到。
        '<label class="adm-field"><span>专题</span>' +
          '<select id="edFamily"><option value="">未归类</option>' +
          (docState.families || []).map(function (f) {
            return '<option value="' + esc(f.id) + '"' +
              (f.id === x.family_id ? ' selected' : '') + '>' +
              esc(f.name) + '（' + f.count + '）</option>';
          }).join('') +
          '</select></label>' +
        '<label class="adm-field"><span>批次</span>' +
          '<input id="edBatch" value="' + esc(x.batch || '') + '"></label>' +
      '</div>' +
      '<div class="adm-form-row">' +
        '<label class="adm-field"><span>标准号 / 专利号</span>' +
          '<input id="edDocNo" value="' + esc(x.doc_no || '') + '"></label>' +
        '<label class="adm-field"><span>年份</span>' +
          '<input id="edYear" value="' + esc(x.year || '') + '"></label>' +
      '</div>' +
      '<label class="adm-field"><span>标签（逗号分隔）</span>' +
        '<input id="edTags" value="' + esc((x.tags || []).join(',')) + '"></label>' +
      '<div class="adm-form-row">' +
        '<label class="adm-field"><span>解析状态</span><select id="edStatus">' +
          statuses.map(function (k) {
            return '<option value="' + k + '"' + (k === (x.status || '') ? ' selected' : '') + '>' +
              esc(STATUS_LABEL[k] || k) + '</option>';
          }).join('') + '</select></label>' +
        '<label class="adm-field"><span>OCR</span><select id="edOcr">' +
          '<option value="0"' + (!x.ocr ? ' selected' : '') + '>否</option>' +
          '<option value="1"' + (x.ocr ? ' selected' : '') + '>是</option>' +
        '</select></label>' +
      '</div>' +
      '<label class="adm-field"><span>备注</span>' +
        '<textarea id="edNote">' + esc(x.note || '') + '</textarea></label>' +
      '<label class="adm-field"><span>失败原因</span>' +
        '<input id="edError" value="' + esc(x.error || '') + '" placeholder="解析失败时的原因"></label>' +

      '<div class="adm-note-line" style="margin:4px 0 10px">' +
        '文件 ' + fmtSize(x.size) + ' · ' + (x.page_count || 0) + ' 页 · ' +
        (x.char_count || 0) + ' 字符 · 入库 ' + esc(fmtDate(x.created_at)) +
        (x.sha256 ? ' · SHA256 ' + esc(String(x.sha256).slice(0, 16)) + '…' : '') +
      '</div>' +

      '<div class="adm-form-actions">' +
        '<button class="adm-btn primary" id="edSave">保存</button>' +
        '<button class="adm-btn" id="edReparse">重新解析</button>' +
        '<button class="adm-btn" id="edHistory">操作记录</button>' +
        '<button class="adm-btn danger" id="edDelete">删除</button>' +
      '</div>';

    drawer.open('编辑文档', html);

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
        toast('已保存');
        drawer.close();
        loadDocs();
      }).catch(function (e) { toast(e.message); });
    });

    $('#edReparse').addEventListener('click', function () {
      post('/doc/' + x.id + '/reparse', {}).then(function () {
        toast('已加入解析队列');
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
        }).join('') : '<p class="adm-empty">还没有操作记录</p>') + '</div>';
        drawer.open('操作记录 · ' + d.doc.title, html);
      }).catch(function (e) { toast(e.message); });
    });

    $('#edDelete').addEventListener('click', function () {
      if (!confirm('删除「' + x.title + '」？\n原文件与索引会一起删除，不可恢复。')) return;
      del('/doc/' + x.id).then(function () {
        toast('已删除');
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
  var audState = { q: '', action: '', days: '7', offset: 0, limit: 100,
                   total: 0, items: [], loading: false };

  function loadAudit(append) {
    if (audState.loading) return;
    if (append && audState.items.length >= audState.total) return;
    audState.loading = true;
    var qs = ['limit=' + audState.limit, 'offset=' + audState.offset];
    if (audState.q) qs.push('q=' + encodeURIComponent(audState.q));
    if (audState.action) qs.push('action=' + encodeURIComponent(audState.action));
    if (audState.days) qs.push('days=' + audState.days);

    api('/admin/audit?' + qs.join('&')).then(function (d) {
      audState.total = d.total;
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
                '" target="_blank" rel="noopener">' + esc(x.target_name) + '</a>'
              : esc(x.target_name))
          : '—';
        // 手机上表格窄，时间用「月-日 时:分」紧凑格式，完整时间放 title
        var shortTime = x.created_at ? x.created_at.slice(5, 16) : '—';
        return '<tr>' +
          '<td class="col-time" title="' + esc(x.created_at) + '">' + esc(shortTime) + '</td>' +
          '<td class="col-user">' + esc(x.username || '—') + '</td>' +
          '<td class="col-kind"><span class="adm-badge info">' + esc(x.action_label) + '</span></td>' +
          '<td class="col-title">' + target + '</td>' +
          '<td class="col-ip">' + esc(x.ip || '—') + '</td>' +
          '<td class="col-detail" style="color:var(--ink-4);font-size:12px">' +
            esc(x.detail || '') + '</td>' +
          '<td class="col-act"><button class="adm-btn sm only-mobile-btn" data-adetail="' +
            esc(x.created_at) + '">详情</button></td>' +
          '</tr>';
      }).join('') : '<tr><td colspan="7" class="adm-empty">这段时间没有记录</td></tr>';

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
      $('#audPageInfo').textContent = page + ' / ' + pages + '（' + d.total + ' 条）';
      $('#audPrev').disabled = audState.offset <= 0;
      $('#audNext').disabled = audState.offset + audState.limit >= d.total;
    }).catch(function (e) {
      audState.loading = false;
      if (!append) {
        $('#audRows').innerHTML = '<tr><td colspan="7" class="adm-empty">' + esc(e.message) + '</td></tr>';
      }
    });

    api('/admin/audit/stats?days=' + (audState.days || 7)).then(function (d) {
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

  // ================= 分享 =================
  function loadShares() {
    api('/shares?all=1').then(function (d) {
      $('#shareCount').textContent = '共 ' + d.items.length + ' 个分享';
      $('#shareRows').innerHTML = d.items.length ? d.items.map(function (x) {
        var state, cls;
        if (x.expired) { state = '已过期'; cls = 'mute'; }
        else if (!x.permanent && x.expires_at) {
          var days = Math.ceil((new Date(x.expires_at) - Date.now()) / 86400000);
          state = days <= 0 ? '即将过期' : '剩余 ' + days + ' 天';
          cls = days <= 3 ? 'warn' : 'ok';
        } else { state = '永久'; cls = 'ok'; }

        return '<tr>' +
          '<td class="col-title"><a class="adm-title-cell" href="' + PREFIX + '/s/' +
            esc(x.token) + '" target="_blank" rel="noopener" title="' + esc(dt(x)) + '">' +
            esc(dt(x)) + '</a></td>' +
          '<td class="col-kind">' +
            (x.scope === 'family'
              ? '<span class="adm-badge info">专题 · ' + (x.doc_count || 0) + ' 份</span>'
              : '<span class="adm-badge mute">单份</span>') + '</td>' +
          '<td class="col-user">' + esc(x.created_by_name || '—') + '</td>' +
          '<td class="col-status"><span class="adm-badge ' + cls + '">' + esc(state) + '</span></td>' +
          '<td class="num">' + (x.views || 0) + '</td>' +
          '<td class="num">' + (x.downloads || 0) +
            (x.max_downloads ? ' / ' + x.max_downloads : '') + '</td>' +
          '<td class="col-time">' + (x.permanent ? '永久' : esc(fmtDate(x.expires_at))) + '</td>' +
          '<td class="col-act">' +
            '<button class="adm-btn sm only-mobile-btn" data-sdetail="' + esc(x.id) + '">详情</button>' +
            '<span class="only-desktop-btn">' +
              '<button class="adm-btn sm" data-visits="' + esc(x.id) + '">访问记录</button> ' +
              '<button class="adm-btn sm danger" data-revoke="' + esc(x.id) + '">撤销</button>' +
            '</span>' +
          '</td></tr>';
      }).join('') : '<tr><td colspan="8" class="adm-empty">还没有分享链接</td></tr>';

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
            var head = '<div class="adm-note-line" style="margin-bottom:10px">' +
              '范围：' + (s.scope === 'family' ? '专题「' + esc(s.family) + '」共 ' +
                (s.doc_count || 0) + ' 份' : '单份文档') + '<br>' +
              '分享人：' + esc(s.created_by_name || '—') + '<br>' +
              '浏览 ' + (s.views || 0) + ' 次 · 下载 ' + (s.downloads || 0) + ' 次 · ' +
              (s.permanent ? '永久有效' : '过期时间 ' + esc(fmtDate(s.expires_at))) +
              (s.has_password ? ' · 有密码' : '') + '</div>';
            var list = d.items.length ? d.items.map(function (v) {
              return '<div class="adm-hist-item">' +
                '<span class="adm-hist-time">' + esc(v.created_at) + '</span>' +
                '<span class="adm-hist-who">' + esc(v.ip || '—') + '</span>' +
                '<span class="adm-hist-act">' + (v.action === 'download' ? '下载' : '浏览') + '</span>' +
                '<span class="adm-hist-detail">' + esc(String(v.ua || '').slice(0, 80)) + '</span>' +
                '</div>';
            }).join('') : '<p class="adm-empty">还没有人访问</p>';
            drawer.open('访问记录 · ' + s.title, head + '<div class="adm-hist">' + list + '</div>');
          }).catch(function (e) { toast(e.message); });
        });
      });

      $$('#shareRows [data-revoke]').forEach(function (b) {
        b.addEventListener('click', function () {
          if (!confirm('撤销这个分享链接？撤销后旧链接立即失效。')) return;
          del('/shares/' + b.getAttribute('data-revoke')).then(function () {
            toast('已撤销');
            loadShares();
          }).catch(function (e) { toast(e.message); });
        });
      });
    }).catch(function (e) {
      $('#shareRows').innerHTML = '<tr><td colspan="8" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  // ================= 用户 =================
  var userMeta = null;
  var SELF_ID = '';

  function loadUsers() {
    var p = userMeta ? Promise.resolve(userMeta)
      : api('/users/meta').then(function (m) { userMeta = m; return m; });
    p.then(function (m) {
      return api('/users').then(function (r) { return { m: m, r: r }; });
    }).then(function (x) {
      SELF_ID = x.r.self_id;
      var m = x.m, items = x.r.items;
      $('#userCount').textContent = '共 ' + items.length + ' 个用户';

      $('#userCards').innerHTML = items.map(function (u) {
        var isSelf = u.id === SELF_ID;
        var hasNick = u.nickname && u.nickname !== u.username;
        var chips = m.all_perms.map(function (p) {
          var on = (u.perms || []).indexOf(p) >= 0;
          return '<span class="adm-perm' + (on ? ' on' : '') + '">' +
            esc(m.perm_labels[p] || p) + '</span>';
        }).join('');
        var roleLbl = (m.roles.filter(function (r) { return r.key === u.role; })[0] || {}).label || u.role;

        return '<div class="adm-usercard' + (u.enabled ? '' : ' off') + '" data-uid="' + esc(u.id) + '">' +
          '<div class="adm-userhead">' +
            '<span class="adm-username">' + esc(hasNick ? u.nickname : u.username) + '</span>' +
            (hasNick ? '<span class="adm-useracct">' + esc(u.username) + '</span>' : '') +
            (isSelf ? '<span class="adm-userself">我</span>' : '') +
            '<span class="adm-badge' + (u.role === 'admin' ? ' info' : '') + '">' + esc(roleLbl) + '</span>' +
            (u.enabled ? '' : '<span class="adm-badge bad">已停用</span>') +
            (u.own_perms && u.own_perms.length ? '<span class="adm-badge mute">自定义权限</span>' : '') +
          '</div>' +
          '<div class="adm-usermeta">创建 ' + esc((u.created_at || '').slice(0, 10)) +
            ' · 上次登录 ' + esc(u.last_login || '—') + '</div>' +
          '<div class="adm-userperms">' + chips + '</div>' +
          '<div class="adm-useracts">' +
            '<button class="adm-btn sm" data-uedit="' + esc(u.id) + '">编辑</button>' +
            '<button class="adm-btn sm" data-utoggle="' + esc(u.id) + '">' +
              (u.enabled ? '停用' : '启用') + '</button>' +
            (isSelf ? '' : '<button class="adm-btn sm danger" data-udel="' + esc(u.id) + '">删除</button>') +
          '</div></div>';
      }).join('');

      $$('#userCards [data-uedit]').forEach(function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-uedit');
          openUserEditor(items.filter(function (x) { return x.id === uid; })[0], m);
        });
      });
      $$('#userCards [data-utoggle]').forEach(function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-utoggle');
          var u = items.filter(function (x) { return x.id === uid; })[0];
          post('/users/' + uid + '/update', { enabled: !u.enabled }).then(function () {
            toast(u.enabled ? '已停用' : '已启用');
            loadUsers();
          }).catch(function (e) { toast(e.message); });
        });
      });
      $$('#userCards [data-udel]').forEach(function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-udel');
          var u = items.filter(function (x) { return x.id === uid; })[0];
          if (!confirm('删除用户「' + (u.nickname || u.username) + '」？\n他上传的文档会保留。')) return;
          del('/users/' + uid).then(function () {
            toast('已删除');
            loadUsers();
          }).catch(function (e) { toast(e.message); });
        });
      });
    }).catch(function (e) {
      $('#userCards').innerHTML = '<p class="adm-empty">' + esc(e.message) + '</p>';
    });
  }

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
      '<label class="adm-field"><span>账号</span>' +
        '<input value="' + esc(u.username) + '" disabled></label>' +
      '<label class="adm-field"><span>昵称</span>' +
        '<input id="euNick" value="' + esc(u.nickname || '') + '" maxlength="40" ' +
        'placeholder="选填，留空则显示账号"></label>' +
      '<label class="adm-field"><span>角色</span><select id="euRole">' + roleOpts + '</select></label>' +
      '<div class="adm-field"><span>权限</span>' +
        '<div style="display:flex;flex-wrap:wrap;gap:8px">' + permBoxes + '</div></div>' +
      '<label class="adm-field"><span>重置密码</span>' +
        '<input id="euPw" type="password" placeholder="留空则不修改" autocomplete="new-password"></label>' +
      '<label class="adm-field"><span>备注</span>' +
        '<input id="euNote" value="' + esc(u.note || '') + '"></label>' +
      '<div class="adm-form-actions">' +
        '<button class="adm-btn primary" id="euSave">保存</button>' +
      '</div>';

    drawer.open('编辑用户', html);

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
        toast('已保存');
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
    drawer.open('新建用户',
      '<label class="adm-field"><span>账号（手机号或邮箱）</span>' +
        '<input id="nuName" placeholder="手机号或邮箱" autocomplete="off"></label>' +
      '<label class="adm-field"><span>昵称</span>' +
        '<input id="nuNick" placeholder="选填，留空则显示账号" maxlength="40"></label>' +
      '<label class="adm-field"><span>密码</span>' +
        '<input id="nuPw" type="password" placeholder="至少 ' + m.min_password +
        ' 位" autocomplete="new-password"></label>' +
      '<label class="adm-field"><span>角色</span><select id="nuRole">' + roleOpts + '</select></label>' +
      '<div class="adm-form-actions">' +
        '<button class="adm-btn primary" id="nuSave">创建</button></div>');
    var save = function () {
      post('/users', {
        username: $('#nuName').value.trim(),
        nickname: $('#nuNick').value.trim(),
        password: $('#nuPw').value,
        role: $('#nuRole').value
      }).then(function () {
        toast('已创建');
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
  function loadTokens() {
    api('/agent/tokens?all=1').then(function (d) {
      $('#tokenCount').textContent = '共 ' + d.items.length + ' 个令牌';
      $('#tokenRows').innerHTML = d.items.length ? d.items.map(function (t) {
        var st, cls;
        if (!t.enabled) { st = '已停用'; cls = 'mute'; }
        else if (t.expired) { st = '已过期'; cls = 'bad'; }
        else {
          var days = t.permanent ? null
            : Math.ceil((new Date(t.expires_at) - Date.now()) / 86400000);
          st = days === null ? '有效 · 永久' : (days <= 7 ? '剩余 ' + days + ' 天' : '有效');
          cls = days !== null && days <= 7 ? 'warn' : 'ok';
        }
        // 默认令牌不能「停用/吊销」—— default_token() 每次取提示词都会
        // 把 enabled 拉回 1，吊销后也用同一个派生值重建，按钮是假的。
        // 给它换成「重置」（rotate_default：版本号 +1，旧值再也派生不出来）。
        var acts = t.is_default
          ? '<button class="adm-btn sm" data-trotate="1">重置</button>'
          : '<button class="adm-btn sm" data-ttoggle="' + esc(t.id) + '" data-on="' +
              (t.enabled ? '1' : '0') + '">' + (t.enabled ? '停用' : '启用') + '</button> ' +
            '<button class="adm-btn sm danger" data-trevoke="' + esc(t.id) + '">吊销</button>';
        return '<tr>' +
          '<td>' + esc(t.name || '未命名') +
            (t.is_default ? '<span class="adm-tag-auto">自动</span>' : '') + '</td>' +
          '<td class="col-user">' + esc(t.nickname || t.username || '—') + '</td>' +
          '<td class="col-status"><span class="adm-badge ' + cls + '">' + esc(st) + '</span></td>' +
          '<td class="num">' + (t.use_count || 0) + '</td>' +
          '<td class="col-time">' + esc(t.last_used || '从未') + '</td>' +
          '<td class="col-time">' + (t.permanent ? '永久' : esc(fmtDate(t.expires_at))) + '</td>' +
          '<td class="col-act">' +
            '<button class="adm-btn sm only-mobile-btn" data-tdetail="' + esc(t.id) + '">详情</button>' +
            '<span class="only-desktop-btn">' + acts + '</span>' +
          '</td></tr>';
      }).join('') : '<tr><td colspan="7" class="adm-empty">还没有令牌</td></tr>';

      $$('#tokenRows [data-tdetail]').forEach(function (b) {
        b.addEventListener('click', function () {
          var tid = b.getAttribute('data-tdetail');
          var row = d.items.filter(function (x) { return x.id === tid; })[0];
          if (row) openDetail('token', row);
        });
      });

      $$('#tokenRows [data-ttoggle]').forEach(function (b) {
        b.addEventListener('click', function () {
          var on = b.getAttribute('data-on') === '1';
          post('/agent/tokens/' + b.getAttribute('data-ttoggle') + '/toggle',
            { enabled: !on }).then(function () {
            toast(on ? '已停用' : '已启用');
            loadTokens();
          }).catch(function (e) { toast(e.message); });
        });
      });
      $$('#tokenRows [data-trotate]').forEach(function (b) {
        b.addEventListener('click', function () {
          if (!confirm('重置默认令牌？\n旧令牌立即失效，下次复制提示词会得到新的。')) return;
          post('/agent/tokens/rotate', {}).then(function () {
            toast('已重置');
            loadTokens();
          }).catch(function (e) { toast(e.message); });
        });
      });
      $$('#tokenRows [data-trevoke]').forEach(function (b) {
        b.addEventListener('click', function () {
          if (!confirm('吊销这个令牌？吊销后使用它的智能体会立即失去访问权限。')) return;
          del('/agent/tokens/' + b.getAttribute('data-trevoke')).then(function () {
            toast('已吊销');
            loadTokens();
          }).catch(function (e) { toast(e.message); });
        });
      });
    }).catch(function (e) {
      $('#tokenRows').innerHTML = '<tr><td colspan="7" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  $('#btnNewToken').addEventListener('click', function () {
    drawer.open('签发令牌',
      '<label class="adm-field"><span>名称（便于区分用途）</span>' +
        '<input id="ntName" placeholder="例如：我的笔记本 agent" maxlength="60"></label>' +
      '<label class="adm-field"><span>有效期</span><select id="ntDays">' +
        '<option value="7">7 天</option>' +
        '<option value="30">30 天</option>' +
        '<option value="90" selected>90 天（默认）</option>' +
        '<option value="180">180 天</option>' +
        '<option value="365">1 年</option>' +
        '<option value="0">永久（不建议）</option>' +
      '</select></label>' +
      '<div class="adm-form-actions">' +
        '<button class="adm-btn primary" id="ntSave">生成</button></div>');

    $('#ntSave').addEventListener('click', function () {
      post('/agent/tokens', {
        name: $('#ntName').value.trim(),
        days: parseInt($('#ntDays').value, 10)
      }).then(function (r) {
        var exp = r.permanent ? '永久有效' : '有效期至 ' + fmtDate(r.expires_at);
        drawer.open('令牌已生成',
          '<div class="adm-note-line">' + esc(exp) + '。请立即复制保存。</div>' +
          '<div class="adm-token-box"><div class="adm-token-val" id="tokVal">' +
            esc(r.token) + '</div></div>' +
          '<div class="adm-token-warn">这个令牌只会显示这一次，关掉后就查不到了。' +
            '如果丢失，只能吊销后重新生成。</div>' +
          '<div class="adm-form-actions">' +
            '<button class="adm-btn primary" id="tokCopy">复制令牌</button>' +
            '<button class="adm-btn" id="tokDone">完成</button></div>');
        $('#tokCopy').addEventListener('click', function () {
          var v = $('#tokVal').textContent;
          var done = function () { toast('已复制'); };
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(v).then(done).catch(function () { fallback(); });
          } else { fallback(); }
          function fallback() {
            var ta = document.createElement('textarea');
            ta.value = v; ta.style.position = 'fixed'; ta.style.opacity = '0';
            document.body.appendChild(ta); ta.select();
            try { document.execCommand('copy'); done(); } catch (e) { toast('请手动复制'); }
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
  var trashState = { offset: 0, limit: 50, total: 0, loading: false };

  function loadTrash(append) {
    if (trashState.loading) return;
    trashState.loading = true;
    api('/trash?limit=' + trashState.limit + '&offset=' + trashState.offset)
      .then(function (d) {
        trashState.total = d.total;
        trashState.loading = false;
        // 空的时候这里不再写「回收站是空的」—— 表格空态已经写了一遍，
        // 上下重复两行同样的话很啰嗦
        $('#trashCount').textContent = d.total
          ? '共 ' + d.total + ' 份，' + d.keep_days + ' 天后自动彻底删除'
          : '';

        var trashHtml = d.items.length ? d.items.map(function (x) {
          // 剩余天数用后端算好的值：前端自己算会因时区/时钟偏差对不上
          var left = x.days_left;
          var cls = left <= 3 ? 'bad' : (left <= 7 ? 'warn' : 'mute');
          return '<tr>' +
            '<td class="col-title">' + esc(dt(x)) + '</td>' +
            '<td class="col-kind">' + esc(kindLabel(x.kind)) + '</td>' +
            '<td class="col-family">' + esc(x.family || '—') + '</td>' +
            '<td class="col-owner">' + esc(x.owner_name || '—') + '</td>' +
            '<td class="col-size num">' + fmtSize(x.size) + '</td>' +
            '<td class="col-time">' + esc(fmtDate(x.deleted_at)) + '</td>' +
            '<td class="col-left"><span class="adm-badge ' + cls + '">' +
              left + ' 天</span></td>' +
            '<td class="col-act">' +
              '<button class="adm-btn sm" data-restore="' + esc(x.id) + '">恢复</button> ' +
              '<button class="adm-btn sm danger" data-purge="' + esc(x.id) + '">彻底删除</button>' +
            '</td></tr>';
        }).join('') : '<tr><td colspan="8" class="adm-empty">回收站是空的</td></tr>';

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
              .then(function () { toast('已恢复'); loadTrash(); })
              .catch(function (e) { toast(e.message); });
          });
        });
        $$('#trashRows [data-purge]').forEach(function (b) {
          if (b.dataset.bound) return;
          b.dataset.bound = '1';
          b.addEventListener('click', function () {
            if (!confirm('彻底删除后无法恢复，原件和阅读记录都会清掉。确定继续？')) return;
            del('/trash/' + b.getAttribute('data-purge'))
              .then(function () { toast('已彻底删除'); loadTrash(); })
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

  // ================= 专题 =================
  //
  // 专题原来是 docs.family 字符串，现在是 families 实体表。
  // 这个分页是「管理员能看到全部专题并管起来」的地方——
  // 之前只有书架侧栏那个列表（点进去是筛选）和专题页（只能改自己看的），
  // 管理员没有一处能总览 + 改名 + 归档 + 删除所有专题。
  var famState = { q: '', items: [] };

  var FAM_KIND_LABEL = {
    course: '课程', seminar: '研讨', series: '系列', project: '项目', misc: '其他'
  };
  var FAM_VIS_LABEL = { internal: '内部可见', admin_only: '仅管理员' };

  function loadFamilies() {
    api('/families?archived=1').then(function (d) {
      famState.items = d.items || [];
      var sum = d.summary || {};
      $('#famSummary').textContent = famState.items.length
        ? sum.total + ' 个专题 · ' + sum.docs + ' 份已归档 · ' + sum.unfiled + ' 份未归类'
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
      return '<tr>' +
        '<td class="col-title">' + esc(f.name) +
          (arch ? ' <span class="adm-badge mute">已归档</span>' : '') +
          (f.auto ? ' <span class="adm-badge warn">待归类</span>' : '') + '</td>' +
        '<td class="col-kind">' + esc(FAM_KIND_LABEL[f.kind] || '其他') + '</td>' +
        '<td class="num">' + f.count + '</td>' +
        '<td class="col-status">' + esc(FAM_VIS_LABEL[f.visibility] || '内部可见') + '</td>' +
        '<td class="col-act">' +
          '<button class="adm-btn sm" data-famedit="' + esc(f.id) + '">编辑</button> ' +
          '<a class="adm-btn sm" href="' + PREFIX + '/?topic=' + esc(f.id) +
            '" target="_blank" rel="noopener">打开</a>' +
        '</td></tr>';
    }).join('') : '<tr><td colspan="5" class="adm-empty">' +
      (kw ? '没有匹配的专题' : '还没有专题') + '</td></tr>';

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
      '<label class="adm-field"><span>名称</span>' +
        '<input id="faName" value="' + esc(f.name) + '" maxlength="60"></label>' +
      '<div class="adm-form-row">' +
        '<label class="adm-field"><span>类型</span><select id="faKind">' + kindOpts + '</select></label>' +
        '<label class="adm-field"><span>可见性</span><select id="faVis">' + visOpts + '</select></label>' +
      '</div>' +
      '<label class="adm-field"><span>简介</span>' +
        '<textarea id="faDesc" maxlength="600">' + esc(f.description || '') + '</textarea></label>' +
      '<label class="adm-field"><span>讲师 / 主办</span>' +
        '<input id="faLect" value="' + esc(f.lecturer || '') + '" maxlength="80"></label>' +
      '<div class="adm-note-line" style="margin:4px 0 10px">' +
        f.count + ' 份文档 · 排序方式 ' + esc(f.sort_mode || 'created') +
      '</div>' +
      '<div class="adm-form-actions">' +
        '<button class="adm-btn primary" id="faSave">保存</button>' +
        '<button class="adm-btn" id="faArch">' + (f.status === 'archived' ? '恢复' : '归档') + '</button>' +
        '<button class="adm-btn danger" id="faDel">删除专题</button>' +
      '</div>';

    drawer.open('编辑专题', html);

    $('#faSave').addEventListener('click', function () {
      post('/families/' + f.id + '/update', {
        name: $('#faName').value.trim(),
        kind: $('#faKind').value,
        visibility: $('#faVis').value,
        description: $('#faDesc').value.trim(),
        lecturer: $('#faLect').value.trim()
      }).then(function () {
        toast('已保存');
        drawer.close();
        loadFamilies();
      }).catch(function (e) { toast(e.message); });
    });

    $('#faArch').addEventListener('click', function () {
      var next = f.status === 'archived' ? 'active' : 'archived';
      post('/families/' + f.id + '/update', { status: next }).then(function () {
        toast(next === 'archived' ? '已归档' : '已恢复');
        drawer.close();
        loadFamilies();
      }).catch(function (e) { toast(e.message); });
    });

    $('#faDel').addEventListener('click', function () {
      var msg = '删除专题「' + f.name + '」？\n\n' +
        '里面的 ' + f.count + ' 份文档不会被删除，只会回到「未归类」。';
      if (!confirm(msg)) return;
      del('/families/' + f.id).then(function (r) {
        toast('已删除，' + r.docs + ' 份文档回到未归类');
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
    drawer.open('新建专题',
      '<label class="adm-field"><span>名称</span>' +
        '<input id="faName" maxlength="60" placeholder="如：工业视觉 2026 秋"></label>' +
      '<label class="adm-field"><span>类型</span><select id="faKind">' +
        Object.keys(FAM_KIND_LABEL).map(function (k) {
          return '<option value="' + k + '"' + (k === 'course' ? ' selected' : '') + '>' +
            esc(FAM_KIND_LABEL[k]) + '</option>';
        }).join('') + '</select></label>' +
      '<label class="adm-field"><span>简介</span>' +
        '<textarea id="faDesc" maxlength="600" placeholder="选填"></textarea></label>' +
      '<label class="adm-field"><span>讲师 / 主办</span>' +
        '<input id="faLect" maxlength="80" placeholder="选填"></label>' +
      '<div class="adm-form-actions">' +
        '<button class="adm-btn primary" id="faSave">创建</button></div>');

    $('#faSave').addEventListener('click', function () {
      var name = $('#faName').value.trim();
      if (!name) { toast('请填写专题名'); return; }
      post('/families', {
        name: name,
        kind: $('#faKind').value,
        description: $('#faDesc').value.trim(),
        lecturer: $('#faLect').value.trim()
      }).then(function () {
        toast('已创建');
        drawer.close();
        loadFamilies();
      }).catch(function (e) { toast(e.message); });
    });
  });

  // ================= 标签 =================
  var tagState = { q: '' };

  function loadTags() {
    api('/admin/tags').then(function (d) {
      var kw = (tagState.q || '').toLowerCase();
      var items = d.items.filter(function (x) {
        return !kw || x.name.toLowerCase().indexOf(kw) >= 0;
      });
      $('#tagCount').textContent = d.total_tags
        ? d.total_tags + ' 个标签，覆盖 ' + d.tagged_docs + ' 份文档'
        : '还没有标签';

      $('#tagRows').innerHTML = items.length ? items.map(function (x) {
        return '<tr>' +
          '<td class="col-title">' + esc(x.name) + '</td>' +
          '<td class="num">' + x.count + '</td>' +
          '<td class="col-act">' +
            '<button class="adm-btn sm" data-trename="' + esc(x.name) + '">改名/合并</button> ' +
            '<button class="adm-btn sm danger" data-tdel="' + esc(x.name) + '">删除</button>' +
          '</td></tr>';
      }).join('') : '<tr><td colspan="3" class="adm-empty">没有匹配的标签</td></tr>';

      $$('#tagRows [data-trename]').forEach(function (b) {
        b.addEventListener('click', function () {
          var from = b.getAttribute('data-trename');
          var to = prompt('把「' + from + '」改成：（输已存在的名字即可合并）', from);
          if (to === null) return;
          to = to.trim();
          if (!to || to === from) return;
          post('/admin/tags/rename', { from: from, to: to }).then(function (r) {
            toast('已更新 ' + r.updated + ' 份文档');
            loadTags();
          }).catch(function (e) { toast(e.message); });
        });
      });
      $$('#tagRows [data-tdel]').forEach(function (b) {
        b.addEventListener('click', function () {
          var name = b.getAttribute('data-tdel');
          if (!confirm('从所有文档上摘掉「' + name + '」？文档本身不受影响。')) return;
          del('/admin/tags?name=' + encodeURIComponent(name)).then(function (r) {
            toast('已从 ' + r.updated + ' 份文档上摘除');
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
      if ((u.perms || []).indexOf('manage') < 0) {
        document.querySelector('.adm-main').innerHTML =
          '<p class="adm-empty">你没有系统管理权限，请联系管理员。</p>';
        $('#admTabs').hidden = true;
        return;
      }
      var valid = ['stats', 'docs', 'families', 'audit', 'shares', 'users',
                   'tokens', 'tags', 'trash'];

      // 优先用 URL hash（用户手输/书签），其次会话里记的上次分页
      var hash = (location.hash || '').replace('#', '');
      var target = valid.indexOf(hash) >= 0 ? hash : '';
      if (!target) {
        try { target = sessionStorage.getItem('adm:tab') || ''; } catch (e) {}
      }
      if (valid.indexOf(target) < 0) target = 'stats';

      // 恢复该分页上次的筛选条件与页码（sessionStorage，关掉标签页即清）
      var st = readState();
      if (st) applySavedState(st);

      switchTab(target);

      // 表格滚动位置：要等数据渲染完再恢复
      if (st && st.scroll) {
        setTimeout(function () {
          var wrap = $('#panel-' + target + ' .adm-table-wrap');
          if (wrap && st.scroll[target]) wrap.scrollTop = st.scroll[target];
        }, 900);
      }
    }).catch(function () {
      location.replace(PREFIX + '/login?next=' + encodeURIComponent('/admin'));
    });
  }

  // 表格滚动位置：滚动停止后再存，避免每帧都写 sessionStorage
  var scrollTimer = null;
  function bindScrollSave() {
    ['docs', 'audit', 'shares', 'tokens'].forEach(function (name) {
      var wrap = $('#panel-' + name + ' .adm-table-wrap');
      if (!wrap) return;
      wrap.addEventListener('scroll', function () {
        clearTimeout(scrollTimer);
        scrollTimer = setTimeout(saveState, 300);
      });
    });
  }
  // 筛选变动立刻存（用户可能直接关页面）
  ['docQ', 'docKind', 'docStatus', 'docOcr', 'docSort',
   'audQ', 'audAction', 'audDays'].forEach(function (id) {
    var el = document.getElementById(id);
    if (el) el.addEventListener('change', saveState);
  });
  bindScrollSave();

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();