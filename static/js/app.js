/* 全文档 · 前端逻辑（无框架，原生 JS） */
(function () {
  'use strict';

  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  var state = {
    q: '', kind: '', family: '', batch: '', year: '', tag: '', unfiled: 0,
    group: 'family', sort: 'new', mode: 'exact', view: 'home',
    density: 'card',   // card | list
    facets: { kinds: [], families: [], batches: [], years: [], tags: [] },
    collections: [], files: [], stats: {},
    selected: {}, hitPages: {},
    // 当前正在看的合集 id。切密度/切卡片时会用到：
    // 之前没记这个，导致切一下密度就退回「全部文档」。
    coll: '',
    // 首页每个专题默认显示几份，滚到底再加（持续加载）
    homeLimit: 4,
    homeFamilies: [],
    // 各专题当前展开到多少份，键 = 专题名（未归类用 __orphan__）。
    // 用名字而不是下标：某次上传后专题按份数重排，下标会错位、张冠李戴。
    // 必须记在 state 里，不能去读 DOM —— 重渲染瞬间容器是空的，
    // 读出来全是 0，展开量会被「记忆」成 0 而丢失。
    homeShown: {},
    // 时间序列专题（日报类）当前选中的月份，键=专题名 → 'YYYY-MM'
    // 空值表示「全部月份」。默认只展开最近一个月，避免一个专题就铺几百行。
    homeMonth: {},
    // 侧栏专题目录的搜索词
    famFilter: '',
    // 专题页 / 总览页
    topicId: '',
    topicList: [],
    topicFamily: null,
    topicDocs: [],
    // 侧栏专题高亮用：专题页没有 state.family（它不是筛选条件），
    // 所以单独记一个 id
    activeFamId: '',
    detailDoc: null
  };

  // ---------- 基础 ----------
  function api(path, opts) {
    opts = opts || {};
    return fetch(PREFIX + '/api' + path, opts).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (j) {
      if (j.code !== 0) throw new Error(j.msg || '请求失败');
      return j.data;
    });
  }
  function post(path, body) {
    return api(path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    });
  }
  function del(path) { return api(path, { method: 'DELETE' }); }

  // HTML 元素上 el.hidden 有 setter；但 SVG 元素没有这个属性（SVG 命名空间里
  // 没有 hidden），直接赋值只会挂一个无效的 expando，图标不会隐藏。
  // 统一走属性 + CSS 的 [hidden] 规则，两边都生效。
  function setHidden(el, on) {
    if (!el) return;
    if (on) el.setAttribute('hidden', '');
    else el.removeAttribute('hidden');
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  var KIND_LABEL = {
    pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel',
    text: '文本', markdown: 'Markdown', html: '网页',
    image: '图片', patent: '专利', standard: '标准',
    courseware: '课件', contract: '合同', report: '报告', manual: '手册', other: '文档'
  };
  function kindLabel(k) { return KIND_LABEL[k] || (k || '文档').toUpperCase(); }

  /* 给一组名字生成「短标识」，用于 58px 宽的瘦身侧栏。
   *
   * 为什么需要：瘦身态放不下完整名字，原来只留计数 —— 13 个专题变成
   * 261/74/29… 一串数字，完全分不清哪个是哪个。
   *
   * 规则：
   *   · 纯 ASCII 取前 2 字符大写（PDF→PD、PPT→PP、excel→EX）
   *   · 中文取前 2 字（AI科技日报→AI、股票学习日报→股票）
   *   · 仍冲突就一直加长到 4（数据湖仓日报 / 数据湖仓实战
   *     → 数据湖日 / 数据湖实）
   * 返回与入参等长的数组。
   */
  function shortLabels(names) {
    var src = names.map(function (n) { return String(n || '').trim(); });
    var MAX = 3;          // 58px 侧栏最多放 3 个汉字，再长就被截断

    function cut(str, n) {
      if (/^[\x00-\x7f]/.test(str)) {
        return str.slice(0, Math.max(2, n)).toUpperCase();
      }
      return str.slice(0, Math.max(2, n));
    }

    var out = src.map(function (s) { return cut(s, 2); });

    // 第一轮：逐个加长到 MAX，尽量靠前缀区分
    for (var len = 3; len <= MAX; len++) {
      var seen = {};
      out.forEach(function (o) { seen[o] = (seen[o] || 0) + 1; });
      var changed = false;
      for (var i = 0; i < out.length; i++) {
        if (seen[out[i]] > 1 && src[i].length > out[i].length) {
          out[i] = cut(src[i], len);
          changed = true;
        }
      }
      if (!changed) break;
    }

    // 第二轮：前缀吃满了还撞（如「数据湖仓日报」「数据湖仓实战」
    // 前 3 字完全相同，区别在第 4 字）→ 取「首字 + 第一个不同字」。
    // 结果是「数日」「数实」，两个字就能分辨，而且塞得下 58px。
    var cnt = {};
    out.forEach(function (o) { cnt[o] = (cnt[o] || 0) + 1; });
    for (var i2 = 0; i2 < out.length; i2++) {
      if (cnt[out[i2]] <= 1) continue;
      // 在这一组里找第一个与别人不同的字
      var group = [];
      for (var j = 0; j < out.length; j++) {
        if (out[j] === out[i2]) group.push(j);
      }
      var others = group.filter(function (k) { return k !== i2; });
      var ch = '';
      for (var pos = 1; pos < src[i2].length; pos++) {
        var c = src[i2].charAt(pos);
        var clash = others.some(function (k) { return src[k].charAt(pos) === c; });
        if (!clash) { ch = c; break; }
      }
      if (ch) out[i2] = src[i2].charAt(0) + ch;
    }
    return out;
  }

  // 展示用标题：带扩展名（后端算好的 display_title）。
  // 编辑框仍用原始 title —— 否则保存时会把 .md 写进名字，越叠越长（xxx.md.md）。
  function dt(x) { return (x && (x.display_title || x.title)) || ''; }
  function fmtSize(n) {
    n = Number(n || 0);
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(0) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
    return (n / 1073741824).toFixed(2) + ' GB';
  }
  function fmtDate(s) { return (s || '').slice(0, 10); }
  function toast(msg, ms) {
    var t = $('#toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { t.classList.remove('show'); }, ms || 2200);
  }

  // ---------- 弹窗：输入 / 选择 ----------
  //
  // 替掉浏览器原生 prompt()：原生弹窗在手机上会弹键盘、没有校验、
  // 样式跟全站完全脱节（暗色模式下还是白底黑字）。这里给两个通用件：
  //   askText({title, label, value, placeholder, ok})  → Promise<string|null>
  //   askPick({title, items:[{value,label,note}], ok}) → Promise<string|null>
  // 取消统一返回 null（跟 prompt 的语义对齐，调用方好改）。
  function askModal(opts) {
    return new Promise(function (resolve) {
      var wrap = document.createElement('div');
      wrap.className = 'share-modal';
      wrap.innerHTML =
        '<div class="share-box ask-box" role="dialog" aria-modal="true">' +
        '<div class="share-box-head"><h3>' + esc(opts.title || '') + '</h3>' +
        '<button class="iconbtn" data-askclose="1" aria-label="关闭">×</button></div>' +
        opts.body +
        '<div class="share-actions">' +
        '<button class="btn primary sm" data-askok="1">' + esc(opts.ok || '确定') + '</button>' +
        '<button class="btn ghost sm" data-askclose="1">取消</button></div>' +
        '<p class="acct-err" data-askerr="1"></p></div>';
      document.body.appendChild(wrap);

      var done = false;
      function finish(v) {
        if (done) return;
        done = true;
        document.removeEventListener('keydown', onKey);
        wrap.remove();
        resolve(v);
      }
      function onKey(e) {
        if (e.key === 'Escape') { e.preventDefault(); finish(null); }
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); }
      }
      document.addEventListener('keydown', onKey);
      wrap.addEventListener('click', function (e) { if (e.target === wrap) finish(null); });
      $$('[data-askclose]', wrap).forEach(function (b) {
        b.addEventListener('click', function () { finish(null); });
      });

      function submit() {
        if (opts.onOk) opts.onOk(wrap, finish); else finish(opts.value || true);
      }
      $('[data-askok]', wrap).addEventListener('click', submit);
      if (opts.afterOpen) opts.afterOpen(wrap);
      // 自动聚焦第一个输入框/选中当前值
      setTimeout(function () {
        var inp = wrap.querySelector('input, textarea, select');
        if (inp) { try { inp.focus(); } catch (e) {} }
      }, 60);
    });
  }

  function askText(o) {
    var body = '<div class="fam-form">' +
      (o.label ? '<label>' + esc(o.label) : '') +
      '<input class="ask-input" maxlength="' + (o.max || 60) + '" ' +
      'value="' + esc(o.value || '') + '" placeholder="' + esc(o.placeholder || '') + '">' +
      (o.label ? '</label>' : '') +
      (o.hint ? '<p class="hint">' + esc(o.hint) + '</p>' : '') +
      '</div>';
    return askModal({
      title: o.title, body: body, ok: o.ok || '确定',
      onOk: function (wrap, finish) {
        var v = ($('.ask-input', wrap).value || '').trim();
        if (!v) {
          $('[data-askerr]', wrap).textContent = o.required || '请填写内容';
          $('.ask-input', wrap).focus();
          return;
        }
        finish(v);
      }
    });
  }

  function askPick(o) {
    var body = '<div class="ask-list">' + o.items.map(function (it, i) {
      return '<button class="ask-item' + (i === 0 ? ' on' : '') +
        '" data-pick="' + esc(it.value) + '">' +
        '<span class="ai-main">' + esc(it.label) + '</span>' +
        (it.note ? '<span class="ai-note">' + esc(it.note) + '</span>' : '') +
        '</button>';
    }).join('') + '</div>' +
      (o.hint ? '<p class="hint">' + esc(o.hint) + '</p>' : '');

    return askModal({
      title: o.title, body: body, ok: o.ok || '确定',
      onOk: function (wrap, finish) {
        var sel = wrap.querySelector('.ask-item.on');
        finish(sel ? sel.getAttribute('data-pick') : null);
      },
      // 选中态事件：askModal 拿到 wrap 后再绑（见下方 afterOpen）
      afterOpen: function (wrap) {
        wrap.addEventListener('click', function (e) {
          var it = e.target.closest('.ask-item');
          if (!it) return;
          $$('.ask-item', wrap).forEach(function (x) {
            x.classList.toggle('on', x === it);
          });
        });
      }
    });
  }

  // ---------- 文档卡（只留标题 + 页数/大小）----------
  function docCard(d) {
    if (state.density === 'list') return docRow(d);
    // 无缩略图时：用内容摘录当封面。
    // 原来是一块纯米色 + 居中两个字「文本」—— 一屏 12 张卡长得一模一样，
    // 等于浪费了 142px 高度。摘录能让人一眼认出是哪份文件。
    var cover = d.thumb
      ? '<img loading="lazy" src="' + PREFIX + '/api/doc/' + d.id + '/thumb" alt="">'
      : (d.excerpt
          ? '<span class="doc-excerpt">' + esc(d.excerpt) + '</span>'
          : '<span class="doc-glyph">' + esc(kindLabel(d.kind)) + '</span>');
    var badge = d.hit_count ? '<span class="doc-badge">' + d.hit_count + ' 处</span>' : '';
    var snip = d.snippet ? '<p class="doc-snip">' + d.snippet + '</p>' : '';
    var metaBits = [];
    if (d.page_count) metaBits.push(d.page_count + ' 页');
    metaBits.push(fmtSize(d.size));
    var meta = metaBits.map(function (x) { return '<span>' + esc(x) + '</span>'; }).join('<i class="dot"></i>');
    var sel = state.selected && state.selected[d.id];
    var prog = d.pct && d.pct > 0
      ? '<div class="doc-progress"><i style="width:' + Math.min(d.pct, 100) + '%"></i></div>' : '';

    return '<div class="doc-wrap' + (sel ? ' sel' : '') + '" data-wrap="' + d.id + '">' +
      '<button class="doc-pick" data-pick="' + d.id + '" aria-label="选择">' +
      '<svg viewBox="0 0 16 16" width="11" height="11"><path d="M3 8.5 6.2 12 13 4.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
      '</button>' +
      '<a class="doc" href="' + PREFIX + '/r/' + d.id + readerQuery(d.id) + '" data-read="' + d.id + '" aria-label="阅读：' + esc(dt(d)) + '">' +
      '<div class="doc-cover"><span class="doc-kind">' + esc(kindLabel(d.kind)) + '</span>' + badge + cover + '</div>' +
      '<div class="doc-body"><div class="doc-title">' + esc(dt(d)) + '</div>' +
      '<div class="doc-meta">' + meta + '</div>' + snip + prog + '</div>' +
      '<span class="doc-more" data-doc="' + d.id + '" role="button" tabindex="0"' +
      ' title="详情 / Details" aria-label="查看详情"><svg width="15" height="15" aria-hidden="true"><use href="#i-info"/></svg></span>' +
      '</a></div>';
  }

  // 紧凑列表行：单行 46px，扫读效率优先
  // 文档类型 → 格式图标（Tabler Icons，MIT）
  function fmtIcon(kind) {
    switch (kind) {
      case 'pdf': return 'pdf';
      case 'word': return 'word';
      case 'excel': return 'excel';
      case 'ppt': return 'ppt';
      case 'image': return 'image';
      case 'markdown': return 'markdown';
      case 'html': return 'html';
      case 'text': return 'text';
      default: return 'other';
    }
  }

  function docRow(d) {
    var sel = state.selected && state.selected[d.id];
    var metaBits = [];
    if (d.page_count) metaBits.push(d.page_count + ' 页');
    metaBits.push(fmtSize(d.size));
    var meta = metaBits.join(' · ');
    var hits = d.hit_count ? '<span class="dr-hits">' + d.hit_count + ' 处</span>' : '';
    var snip = d.snippet ? '<span class="dr-snip">' + d.snippet + '</span>' : '';
    var pct = d.pct && d.pct > 0
      ? '<span class="dr-prog"><i style="width:' + Math.min(d.pct, 100) + '%"></i></span>' : '';

    return '<div class="doc-wrap row' + (sel ? ' sel' : '') + '" data-wrap="' + d.id + '">' +
      '<button class="doc-pick" data-pick="' + d.id + '" aria-label="选择">' +
      '<svg viewBox="0 0 16 16" width="11" height="11"><path d="M3 8.5 6.2 12 13 4.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
      '</button>' +
      '<a class="doc-row" href="' + PREFIX + '/r/' + d.id + readerQuery(d.id) + '" data-read="' + d.id + '" aria-label="阅读：' + esc(dt(d)) + '">' +
      '<span class="dr-icon k-' + fmtIcon(d.kind) + '"><svg width="20" height="20" aria-hidden="true"><use href="#i-fmt-' + fmtIcon(d.kind) + '"/></svg></span>' +
      '<span class="dr-main"><span class="dr-title">' + esc(dt(d)) + '</span>' + snip + '</span>' +
      hits +
      '<span class="dr-meta">' + esc(meta) + '</span>' + pct +
      '</a>' +
      '<span class="doc-more" data-doc="' + d.id + '" role="button" tabindex="0"' +
      ' title="详情 / Details" aria-label="查看详情"><svg width="15" height="15" aria-hidden="true"><use href="#i-info"/></svg></span>' +
      '</div>';
  }

  // ---------- 批量操作 ----------
  function ensureBulkBar() {
    if ($('#bulkBar')) return;
    var bar = document.createElement('div');
    bar.id = 'bulkBar';
    bar.className = 'bulkbar';
    bar.hidden = true;
    bar.innerHTML = '<span class="b-count"><b id="bulkCount">0</b> 项已选</span>' +
      '<div class="b-actions">' +
      '<button class="btn ghost sm" data-bulk="family">归入专题</button>' +
      '<button class="btn ghost sm" data-bulk="batch">设批次</button>' +
      '<button class="btn ghost sm" data-bulk="tags">加标签</button>' +
      '<button class="btn ghost sm" data-bulk="collection">加入合集</button>' +
      '<button class="btn ghost sm" data-bulk="zip">打包下载</button>' +
      '<button class="btn ghost sm danger" data-bulk="delete">删除</button>' +
      '<button class="btn ghost sm" data-bulk="clear">取消</button>' +
      '</div>';
    document.body.appendChild(bar);
    bar.addEventListener('click', function (e) {
      var b = e.target.closest('[data-bulk]');
      if (!b) return;
      var act = b.getAttribute('data-bulk');
      var ids = Object.keys(state.selected || {}).filter(function (k) { return state.selected[k]; });
      if (act === 'clear') {
        state.selected = {}; syncSelection();
        document.body.classList.remove('pick-mode');
        var pb = $('#btnPick');
        if (pb) { pb.classList.remove('primary'); pb.title = '批量选择 / Select'; }
        return;
      }
      if (!ids.length) return;
      if (act === 'zip') {
        // 不走 fetch + blob：大包（几百 MB）会把整个 zip 读进内存。
        // 用隐藏表单 POST，浏览器自己接管下载流，边下边落盘。
        if (!ids.length) return;
        var f = document.createElement('form');
        f.method = 'POST';
        f.action = PREFIX + '/api/download-zip';
        f.style.display = 'none';
        var inp = document.createElement('input');
        inp.type = 'hidden'; inp.name = 'ids'; inp.value = ids.join(',');
        f.appendChild(inp);
        document.body.appendChild(f);
        f.submit();
        setTimeout(function () { f.remove(); }, 1000);
        toast('正在打包 ' + ids.length + ' 份…');
        return;
      }
      if (act === 'delete') {
        // 说明「进回收站、可恢复」—— 不写的话用户以为删了就没了，不敢用；
        // 写清楚之后误删也能自己找回，不用来找管理员恢复备份。
        if (!confirm('将 ' + ids.length + ' 份文档移入回收站？\n可在「系统管理 · 回收站」里恢复，30 天后自动彻底删除。')) return;
        post('/bulk', { ids: ids, action: 'delete' }).then(function () {
          toast('已移入回收站 ' + ids.length + ' 份');
          state.selected = {}; syncSelection(); loadFacets(); refresh();
        });
        return;
      }
      if (act === 'collection') {
        if (!state.collections.length) {
          // 还没有合集：先建一个再加进去（一次弹窗做完，不让用户跑两趟）
          askText({ title: '新建合集', label: '合集名称', ok: '创建并加入',
            placeholder: '如：2026 年课件', required: '请输入合集名称' })
            .then(function (name) {
              if (!name) return;
              return post('/collections', { name: name }).then(function (r) {
                return post('/bulk', { ids: ids, action: 'collection', value: r.id });
              }).then(function () { toast('已创建并加入合集'); loadCollections(); });
            });
          return;
        }
        // 改成列表选择：原来让人「输入序号」，序号会看错、合集多了还数不过来
        askPick({
          title: '把这 ' + ids.length + ' 份加入合集',
          items: state.collections.map(function (c) {
            return { value: c.id, label: c.name,
                     note: (c.docs ? c.docs.length : c.n || 0) + ' 份' };
          })
        }).then(function (cid) {
          if (!cid) return;
          post('/bulk', { ids: ids, action: 'collection', value: cid })
            .then(function () { toast('已加入合集'); loadCollections(); });
        });
        return;
      }
      if (act === 'family') {
        openFamPicker(ids);
        return;
      }
      var isBatch = act === 'batch';
      askText({
        title: isBatch ? '设置批次' : '追加标签',
        label: isBatch ? '批次名' : '标签（逗号分隔）',
        placeholder: isBatch ? '如：2026 秋' : '如：专利, 标准',
        hint: isBatch ? '同一批次的文档会在书架里按批次归组。'
                      : '多个标签用逗号分隔；已存在的标签会合并，不会重复。',
        ok: '应用'
      }).then(function (val) {
        if (!val) return;
        return post('/bulk', { ids: ids, action: act, value: val }).then(function () {
          toast('已更新 ' + ids.length + ' 份');
          state.selected = {}; syncSelection(); loadFacets(); refresh();
        });
      });
    });
  }

  function syncSelection() {
    var ids = Object.keys(state.selected || {}).filter(function (k) { return state.selected[k]; });
    $$('.doc-wrap').forEach(function (w) {
      var id = w.getAttribute('data-wrap');
      w.classList.toggle('sel', !!(state.selected && state.selected[id]));
    });
    var bar = $('#bulkBar');
    if (!bar) return;
    bar.hidden = !ids.length;
    var c = $('#bulkCount');
    if (c) c.textContent = ids.length;
    document.body.classList.toggle('has-bulk', !!ids.length);
  }

  // ---------- 主题 ----------
  function initTheme() {
    var saved = localStorage.getItem('ad-theme');
    if (saved) document.documentElement.setAttribute('data-theme', saved);
    var tBtn = $('#btnTheme');
    function syncThemeIcon() {
      var dark = document.documentElement.getAttribute('data-theme') === 'dark';
      var sun = tBtn.querySelector('.ic-sun');
      var moon = tBtn.querySelector('.ic-moon');
      setHidden(sun, dark);
      setHidden(moon, !dark);
      tBtn.title = dark ? '切换明亮 / Light' : '切换夜读 / Dark';
    }
    syncThemeIcon();
    tBtn.addEventListener('click', function () {
      var cur = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', cur);
      localStorage.setItem('ad-theme', cur);
      syncThemeIcon();
    });
  }

  // ---------- 接入 AI ----------
  function initAgent() {
    var sheet = $('#agentSheet');
    if (!sheet) return;

    function open() {
      sheet.hidden = false;
      loadPrompt();
      loadCalls();
    }
    function close() { sheet.hidden = true; }

    $('#btnAgent').addEventListener('click', open);
    $$('[data-close]', sheet).forEach(function (el) {
      el.addEventListener('click', close);
    });
    sheet.addEventListener('click', function (e) {
      if (e.target === this || e.target.classList.contains('sheet-backdrop')) close();
    });

    function loadPrompt() {
      var pre = $('#agentPrompt');
      if (pre.getAttribute('data-loaded') === '1') return;
      api('/agent/prompt').then(function (r) {
        pre.textContent = r.prompt || '';
        pre.setAttribute('data-loaded', '1');
        state.agentPrompt = r.prompt || '';
        // 提示词里已经带好令牌，这里只补一句有效期说明
        var exp = $('#agentExpire');
        if (exp) {
          if (r.token_ready && r.expires_at) {
            exp.textContent = '令牌有效期至 ' + String(r.expires_at).slice(0, 10) +
              '，到期会自动续期。';
          } else if (r.token_ready === false) {
            exp.textContent = '当前账号不可用，无法生成令牌。';
          } else {
            exp.textContent = '';
          }
        }
      }).catch(function (e) {
        pre.textContent = '加载失败：' + e.message;
      });
    }

    function loadCalls() {
      var box = $('#agentCalls');
      api('/agent/calls?limit=40').then(function (r) {
        var calls = r.calls || [];
        if (!calls.length) {
          box.innerHTML = '<p class="agent-empty">还没有调用记录。智能体第一次检索后会出现在这里。</p>';
          return;
        }
        box.innerHTML = calls.map(function (c) {
          var t = (c.created_at || '').slice(5, 16).replace('T', ' ');
          var kind = c.kind || 'call';
          var text = c.query || c.detail || c.doc_id || '';
          var n = kind === 'search' ? (c.results + ' 命中')
                : kind === 'read' ? (c.results + ' 页')
                : (c.status === 'denied' ? '拒绝' : '');
          return '<div class="agent-call k-' + esc(kind) + '">' +
            '<span class="t">' + esc(t) + '</span>' +
            '<span class="k">' + esc(kind) + '</span>' +
            '<span class="q" title="' + esc(text) + '">' + esc(text.slice(0, 60)) + '</span>' +
            '<span class="n">' + esc(n) + '</span></div>';
        }).join('');
      }).catch(function (e) {
        box.innerHTML = '<p class="agent-empty">加载失败：' + esc(e.message) + '</p>';
      });
    }

    $('#btnCopyPrompt').addEventListener('click', function () {
      var txt = state.agentPrompt || $('#agentPrompt').textContent || '';
      var btn = this;
      function done() {
        var span = btn.querySelector('span');
        var old = span.textContent;
        span.textContent = '已复制';
        setTimeout(function () { span.textContent = old; }, 1600);
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(done).catch(fallback);
      } else fallback();

      function fallback() {
        var ta = document.createElement('textarea');
        ta.value = txt;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand('copy'); done(); }
        catch (e) { toast('复制失败，请长按提示词手动选择'); }
        document.body.removeChild(ta);
      }
    });

    // 重置令牌：提示词里的令牌随之作废，重新拉一次提示词就带新的
    var rotBtn = $('#btnRotateToken');
    if (rotBtn) {
      rotBtn.addEventListener('click', function () {
        if (!confirm('重置后旧提示词里的令牌会立即失效。\n' +
                     '已经粘贴给智能体的那段需要换成新的。\n\n确定重置？')) return;
        rotBtn.disabled = true;
        post('/agent/tokens/rotate', {}).then(function () {
          // 清掉缓存标记，强制重新拉带新令牌的提示词
          $('#agentPrompt').setAttribute('data-loaded', '0');
          state.agentPrompt = '';
          return new Promise(function (res) {
            $('#agentPrompt').textContent = '正在生成新令牌…';
            res();
          });
        }).then(function () {
          return api('/agent/prompt');
        }).then(function (r) {
          var pre = $('#agentPrompt');
          pre.textContent = r.prompt || '';
          pre.setAttribute('data-loaded', '1');
          state.agentPrompt = r.prompt || '';
          var exp = $('#agentExpire');
          if (exp && r.expires_at) {
            exp.textContent = '令牌有效期至 ' + String(r.expires_at).slice(0, 10) +
              '，到期会自动续期。';
          }
          toast('已重置，请重新复制提示词');
          rotBtn.disabled = false;
        }).catch(function (e) {
          toast('重置失败：' + e.message);
          rotBtn.disabled = false;
        });
      });
    }

    $('#btnClearCalls').addEventListener('click', function () {
      del('/agent/calls').then(function () {
        toast('调用记录已清空');
        loadCalls();
      }).catch(function (e) { toast('清空失败：' + e.message); });
    });
  }

  // ---------- 左侧栏（只留类型 + 合集）----------
  function loadFacets() {
    return api('/facets').then(function (f) {
      state.facets = f;
      renderSidebar();
    });
  }

  function renderSidebar() {
    var f = state.facets;
    var total = f.kinds.reduce(function (s, k) { return s + k.count; }, 0);
    // 瘦身态要用短标识，按「全部 + 各类型」一起算，保证彼此不重复
    var kindShort = shortLabels(
      ['全部'].concat(f.kinds.map(function (k) { return kindLabel(k.key); })));

    // 「全部」的高亮不能只看 state.kind 为空 —— 专题页 / 专题总览页下 kind 也是空，
    // 那样会出现「全部」和当前专题同时有选中背景，两处高亮互相打架。
    // 专题页不是「类型筛选」态，所以它不该高亮任何类型项。
    var inTopic = state.view === 'topic' || state.view === 'topics'
      || state.view === 'me' || state.view === 'meSub';
    var html = '<button data-kind="" class="' +
      ((!state.kind && !inTopic) ? 'on' : '') + '" title="全部 / All">' +
      '<span class="n-ini" aria-hidden="true">' + esc(kindShort[0]) + '</span>' +
      '<span class="n-dot"></span><span class="nav-text">全部</span>' +
      '<span class="n-count">' + total + '</span></button>';
    f.kinds.forEach(function (k, ki) {
      var label = kindLabel(k.key);
      html += '<button data-kind="' + esc(k.key) + '" class="' + (state.kind === k.key ? 'on' : '') + '"' +
        ' title="' + esc(label) + '（' + k.count + '）">' +
        '<span class="n-ini" aria-hidden="true">' + esc(kindShort[ki + 1]) + '</span>' +
        '<span class="n-dot"></span><span class="nav-text">' + esc(label) + '</span>' +
        '<span class="n-count">' + k.count + '</span></button>';
    });
    $('#kindnav').innerHTML = html;

    renderFamNav();

    $('#collist').innerHTML = (state.collections || []).map(function (c) {
      return '<li><button class="c-open" data-coll="' + c.id + '">' +
        '<span class="c-name">' + esc(c.name) + '</span>' +
        '<span class="f-count">' + (c.docs ? c.docs.length : c.n || 0) + '</span></button>' +
        '<button class="c-del" data-coll-del="' + c.id + '" aria-label="删除合集">×</button></li>';
    }).join('') || '<li class="side-empty">暂无合集</li>';
  }

  // 侧栏「专题」目录：这里是完整清单（/api/facets 返回，最多 300 个），
  // 书架只平铺最近更新的 8 个。专题再多，也只是这个列表变长 + 搜索过滤，
  // 不会把书架撑爆。
  function renderFamNav() {
    var box = $('#famnav');
    if (!box) return;
    var fams = (state.facets && state.facets.families) || [];
    var kw = (state.famFilter || '').trim().toLowerCase();
    var shown = kw
      ? fams.filter(function (f) { return String(f.key).toLowerCase().indexOf(kw) >= 0; })
      : fams;
    $('#famCount').textContent = fams.length ? fams.length : '';

    if (!fams.length) { box.innerHTML = '<p class="side-empty">暂无专题</p>'; return; }
    if (!shown.length) {
      box.innerHTML = '<p class="side-empty">没有匹配「' + esc(state.famFilter) + '」的专题</p>';
      return;
    }
    // 短标识按「当前可见的这批」一起算，同首字会自动加长
    // （数据湖仓日报 / 数据湖仓实战 → 数据湖日 / 数据湖实）
    var famShort = shortLabels(shown.map(function (f) { return f.key; }));
    box.innerHTML = shown.map(function (f, fi) {
      // 选中态：在专题页时看 activeFamId，在检索筛选态时看 family 名字。
      // 只判 family 会漏——专题页根本没设 state.family（它不是筛选）。
      var on = (state.activeFamId && f.id === state.activeFamId) ||
        (!state.activeFamId && state.family === f.key && !state.unfiled) ? ' on' : '';
      // 带 id 就导航到专题页（现在专题是实体，有自己的页面）；
      // 没 id（老接口回退）才退回「按名字筛选」的老行为。
      return '<button data-fam-pick="' + esc(f.key) + '"' +
        (f.id ? ' data-fam-id="' + esc(f.id) + '"' : '') +
        ' class="' + on.trim() +
        '" title="' + esc(f.key) + '（' + f.count + ' 份）">' +
        '<span class="n-ini" aria-hidden="true">' + esc(famShort[fi]) + '</span>' +
        '<span class="n-name">' + esc(f.key) + '</span>' +
        '<span class="n-count">' + f.count + '</span></button>';
    }).join('');
  }

  function pickFamily(key, fid) {
    if (window.matchMedia('(max-width: 860px)').matches) closeSidebar();
    // 专题已实体化 → 优先去专题页（那才是「归档容器」的主场，
    // 能看到简介/讲师/月份折叠/编辑入口，而不是一个干巴巴的筛选结果）
    if (fid) {
      topicMonth = '';
      history.replaceState(null, '', PREFIX + '/?topic=' + fid);
      showTopic(fid);
      return;
    }
    state.activeFamId = '';
    state.family = key;
    state.unfiled = 0;
    state.kind = '';
    renderSidebar();
    doSearch();
  }

  // ---------- 首页 ----------
  function loadHome() {
    showView('home');
    state.coll = '';
    state.activeFamId = '';
    return Promise.all([api('/home'), loadCollections()]).then(function (res) {
      var h = res[0];
      state.stats = h.stats;
      $('#homeMeta').textContent = h.stats.docs + ' 份 · ' +
        (h.stats.pages || 0).toLocaleString() + ' 页 · ' + fmtSize(h.stats.bytes || 0);

      var cont = h.progress || [];
      $('#continueBlock').hidden = !cont.length;
      $('#continueRail').innerHTML = cont.map(function (p) {
        return '<button class="doc" data-doc="' + p.doc_id + '">' +
          '<div class="doc-cover">' + (p.thumb
            ? '<img loading="lazy" src="' + PREFIX + '/api/doc/' + p.doc_id + '/thumb" alt="">'
            : '<span class="doc-glyph">' + esc(kindLabel(p.kind)) + '</span>') + '</div>' +
          '<div class="doc-body"><div class="doc-title">' + esc(dt(p)) + '</div>' +
          '<div class="doc-meta"><span>读到 ' + (p.page || 1) + ' / ' + (p.page_count || '?') + ' 页</span></div>' +
          '<div class="doc-progress"><i style="width:' + Math.min(p.pct, 100) + '%"></i></div></div></button>';
      }).join('');

      renderSidebar();
      return renderGroups(h.families, h.recent, h.families_more);
    });
  }

  function famKey(f) { return f.orphan ? '__orphan__' : f.key; }

  // 单篇专题：不占一整行分组，收成一个紧凑目录块（点进去仍是各自的专题页）
  function moreFamiliesHtml(more) {
    if (!more || !more.length) return '';
    return '<div class="group group-more">' +
      // 这里原来是个 .static 的 div：写着「点开看 →」但没有任何点击行为，
      // 用户点了没反应（2026-12-23 佳瑞报「点开看 点不动」）。
      // 改成真按钮，点了进「专题总览」（单个专题仍点下面的胶囊）。
      '<button class="group-head" data-topics-all="1">' +
      '<span class="g-name">其他专题</span>' +
      '<span class="g-count">' + more.length + '</span>' +
      '<span class="g-more">点开看 →</span></button>' +
      '<div class="more-list">' + more.map(function (f) {
        return '<a class="more-item" href="' + PREFIX + '/?topic=' + esc(f.id) + '">' +
          '<span class="mi-name">' + esc(f.key) + '</span>' +
          '<span class="mi-n">' + f.count + '</span></a>';
      }).join('') + '</div></div>';
  }

  function renderGroups(families, recent, more) {
    state.homeFamilies = families || [];
    if (!families || !families.length) {
      $('#groups').innerHTML = (recent && recent.length
        ? '<div class="group"><div class="group-head"><span class="g-name">最近入库</span>' +
          '<span class="g-count">' + recent.length + '</span></div><div class="group-docs">' +
          recent.map(docCard).join('') + '</div></div>'
        : emptyHtml('还没有文档', '点右上角「入库」，把课件、专利、标准批量拖进来。'))
        + moreFamiliesHtml(more);
      return Promise.resolve();
    }
    groupGen++;
    $('#groups').innerHTML = families.map(function (f, i) {
      var name = f.orphan ? '未归类' : f.key;
      return '<div class="group">' +
        '<button class="group-head" data-family="' + esc(f.key) + '" data-orphan="' + (f.orphan ? 1 : 0) + '">' +
        '<span class="g-name">' + esc(name) + '</span>' +
        '<span class="g-count">' + f.count + '</span>' +
        '<span class="g-more">全部 →</span></button>' +
        monthBar(f, i) +
        '<div class="group-docs" data-gdocs="' + i + '"></div>' +
        '<div class="group-foot" data-gfoot="' + i + '"></div></div>';
    }).join('') + moreFamiliesHtml(more);
    // 每个专题各自决定展开多少份：默认 state.homeLimit（4），
    // 用户点该专题自己的「展开更多」才继续加下一批。
    // 页面高度只会在用户主动点击时增长 —— 不会再出现「滚到底 → 全站专题
    // 被自动连环展开 → 页面暴涨、往上拉不回开头」。
    return Promise.all(families.map(function (f, i) {
      var m = activeMonth(f);
      var want = state.homeShown[famKey(f) + '|' + m] || state.homeLimit;
      return loadGroupDocs(f, i, want, true).then(function () {
        updateGroupFoot(f, i);
      });
    })).catch(function () {});
  }

  // 时间序列专题（日报类）的月份分层：默认最近一个月，可切「全部」
  function activeMonth(f) {
    var m = state.homeMonth[famKey(f)];
    if (!f.months || !f.months.length) return '';
    if (!m) return f.months[0].key;      // 默认最近一个月
    return m === '*' ? '' : m;           // '*' = 全部月份
  }

  // 某一专题在「当前月份」下应该显示多少份
  function monthCount(f) {
    var m = activeMonth(f);
    if (!m || !f.months) return f.count || 0;
    var hit = f.months.filter(function (x) { return x.key === m; })[0];
    return hit ? hit.count : (f.count || 0);
  }

  function monthBar(f, i) {
    if (!f.series || !f.months || !f.months.length) return '';
    var cur = state.homeMonth[famKey(f)] || f.months[0].key;
    var opts = f.months.map(function (m) {
      return '<option value="' + esc(m.key) + '"' + (m.key === cur ? ' selected' : '') + '>' +
        esc(m.key) + '（' + m.count + '）</option>';
    }).join('');
    opts += '<option value="*"' + (cur === '*' ? ' selected' : '') + '>全部月份（' + f.count + '）</option>';
    return '<div class="month-bar"><label>按月份</label>' +
      '<select data-gmonth="' + i + '">' + opts + '</select></div>';
  }

  // 每个专题底部的「展开更多」：只给这一个专题追加，其它专题一动不动
  var GROUP_PAGE = 20;

  function updateGroupFoot(f, i) {
    var foot = $('[data-gfoot="' + i + '"]');
    if (!foot) return;
    var box = $('[data-gdocs="' + i + '"]');
    var shown = box ? box.querySelectorAll('.doc-wrap').length : 0;
    var left = Math.max(monthCount(f) - shown, 0);
    if (!left) { foot.innerHTML = ''; return; }
    foot.innerHTML = '<button class="btn ghost sm group-more" data-gmore="' + i + '">' +
      '展开更多<span class="gm-left">还有 ' + left + ' 份</span></button>';
  }

  function switchMonth(i, val) {
    var f = state.homeFamilies[i];
    if (!f) return;
    state.homeMonth[famKey(f)] = val;
    delete state.homeShown[famKey(f) + '|' + (val === '*' ? '' : val)];
    var bar = $('[data-gmonth="' + i + '"]');
    var host = bar && bar.closest('.group');
    var box = $('[data-gdocs="' + i + '"]');
    if (box) box.innerHTML = '';
    if (host) {
      var old = host.querySelector('.group-docs');
      if (old) old.innerHTML = '';
    }
    groupGen++;    // 让上一批在飞请求作废，不要写进刚清空的容器
    loadGroupDocs(f, i, state.homeLimit, true).then(function () {
      updateGroupFoot(f, i);
    });
  }

  function expandGroup(i) {
    var f = state.homeFamilies[i];
    if (!f) return;
    var foot = $('[data-gfoot="' + i + '"]');
    var btn = foot && foot.querySelector('[data-gmore]');
    if (btn) {
      if (btn.disabled) return;
      btn.disabled = true;
      var lbl = btn.querySelector('.gm-left');
      if (lbl) lbl.textContent = '加载中…';
    }
    loadGroupDocs(f, i, GROUP_PAGE, false).then(function () {
      updateGroupFoot(f, i);
    });
  }

  // 取某专题的前 n 份；append=true 时只追加新增部分（不重排已有卡片，避免滚动跳）
  // 取某专题的文档。
  // reset=true  → 首次渲染，从头取 limit 条
  // reset=false → 继续加载，只取「还没有的」那一段（offset=have）
  //
  // 早先的实现每次都重取全量再靠 slice 丢掉已有部分，导致滚动一次要发
  // 11 次请求、且每次都把已显示的数据重新传一遍（实测滚到底共 88 次
  // /api/docs）。改成 offset 增量后，请求量和流量都大幅下降。
  // 在飞的请求：key = 渲染代际 + ':' + 分组下标。
  // 用代际做 key 是为了让「切密度 / 重载首页」这类整体重渲染天然作废旧请求：
  // 旧请求回来时代际已经变了，直接丢弃不写 DOM（否则会把数据写进已经被
  // 替换掉的旧容器，新容器永远空白 —— 这个坑踩过）。
  // 同一代之内同一个分组仍然只允许一个请求，防止任何并发路径重复追加。
  var groupInFlight = {};
  // 每次重渲染 #groups 就 +1
  var groupGen = 0;

  function loadGroupDocs(f, i, limit, reset) {
    var box = $('[data-gdocs="' + i + '"]');
    if (!box) return Promise.resolve(0);
    var gen = groupGen;
    var key = gen + ':' + i;
    if (groupInFlight[key]) return groupInFlight[key];

    var month = activeMonth(f);
    var have = reset ? 0 : box.querySelectorAll('.doc-wrap').length;
    // 该专题（当前月份下）已经全部加载完，不必再请求
    var cap = monthCount(f);
    if (!reset && cap && have >= cap) return Promise.resolve(have);

    var want = Math.max(limit, 0);
    if (want <= 0) return Promise.resolve(have);

    var base = f.orphan
      ? '/docs?unfiled=1'
      : '/docs?family=' + encodeURIComponent(f.key);
    if (month) base += '&month=' + encodeURIComponent(month);
    var url = base + '&limit=' + want + (have ? '&offset=' + have : '');

    var job = api(url).then(function (r) {
      // 容器已换（切了密度 / 首页重渲染），这批数据无处可写，丢弃
      if (gen !== groupGen) return null;
      var docs = r.docs || [];
      if (!docs.length) return have;
      // 追加前重新量一次实际已渲染数量，避免和别的路径叠加
      var nowHave = reset ? 0 : box.querySelectorAll('.doc-wrap').length;
      var extra = docs.slice(Math.max(0, nowHave - have));
      if (reset) box.innerHTML = docs.map(docCard).join('');
      else if (extra.length) box.insertAdjacentHTML('beforeend', extra.map(docCard).join(''));
      var n = nowHave + (reset ? docs.length : extra.length);
      // 记住这一组（这个月份下）现在展开到多少份
      state.homeShown[famKey(f) + '|' + (month || '')] = n;
      return n;
    }).catch(function () { return have; }).then(function (n) {
      delete groupInFlight[key];
      return n;
    });
    groupInFlight[key] = job;
    return job;
  }

  // 注意：这里原先有个「底部哨兵 + IntersectionObserver」的整页无限加载，已删除。
  // 它在手机上会把页面高度指数级撑大：
  //   滚到底触发一次 → state.homeLimit += 20 → 所有专题各追加 20 份 →
  //   页面瞬间变高、浏览器滚动锚定把你留在底部、重新挂上的哨兵仍在
  //   rootMargin 内 → 立刻再触发……直到全部文档都塞进 DOM 才停。
  // 表现就是「某个专题突然把全部文档展开、往上再也拉不回开头」。
  // 现在改成每个专题各自的「展开更多」，只有用户点那一组才变长。

  function cssEsc(s) { return String(s).replace(/["\\]/g, '\\$&'); }

  function emptyHtml(title, desc) {
    return '<div class="empty"><h3>' + esc(title) + '</h3><p>' + esc(desc) + '</p></div>';
  }

  // 全局拖拽上传用到的入口（由 initUpload 注入）
  var uploadSheetOpen = null;
  var uploadAddFiles = null;
  // ---------- 返回位置记忆 ----------
  // 点开文档 → 阅读页 → 返回书架，应该回到原来那一屏，而不是页首。
  // 阅读页是整页导航（不是 history.back），浏览器不会自动恢复滚动，
  // 所以自己记：导航前存 {y, path, limit}，回到同一状态后滚回去。
  var SCROLL_KEY = 'ad-scroll-restore';

  function saveScrollPos() {
    try {
      sessionStorage.setItem(SCROLL_KEY, JSON.stringify({
        y: Math.round(window.scrollY),
        path: location.pathname + location.search,
        view: state.view,
        coll: state.coll,
        // 记下每个专题已经展开到多少份，返回时按同样的量重渲染；
        // 否则回退后页面变矮，restoreScroll 会被夹到新的底部
        groups: JSON.parse(JSON.stringify(state.homeShown))
      }));
    } catch (e) {}
  }

  function takeScrollPos() {
    try {
      var raw = sessionStorage.getItem(SCROLL_KEY);
      if (!raw) return null;
      sessionStorage.removeItem(SCROLL_KEY);
      return JSON.parse(raw);
    } catch (e) { return null; }
  }

  // 渲染完成后把位置还原（图片/懒加载会改变高度，所以多试几次）
  function restoreScroll(y) {
    var tries = [0, 120, 350, 700];
    tries.forEach(function (delay) {
      setTimeout(function () {
        var max = document.documentElement.scrollHeight - window.innerHeight;
        if (max <= 0) return;
        window.scrollTo(0, Math.min(y, max));
      }, delay);
    });
  }

  // ---- 全局拖拽上传（桌面端）----
  function initGlobalDrop() {
    // 只在「主要输入是触屏」的设备上跳过。
    // 注意不要用 (hover: hover)：部分桌面环境/远程桌面/无头浏览器会误报 false，
    // 导致拖拽彻底失效。以 pointer: coarse 为唯一判据更稳。
    if (window.matchMedia('(pointer: coarse)').matches) return;
    var zone = $('#dropzone');
    if (!zone) return;
    var depth = 0;          // dragenter/leave 会成对冒出，用计数避免闪烁

    function hasFiles(e) {
      var dt = e.dataTransfer;
      if (!dt) return false;
      if (dt.types) {
        for (var i = 0; i < dt.types.length; i++) {
          if (dt.types[i] === 'Files') return true;
        }
      }
      return false;
    }

    window.addEventListener('dragenter', function (e) {
      if (!hasFiles(e)) return;
      if (!can('upload')) return;   // 无上传权限：不弹遮罩、不劫持拖拽
      // 上传抽屉已打开时走抽屉内部拖拽，不弹全屏遮罩
      if (uploadSheetOpen && !$('#uploadSheet').hidden) return;
      e.preventDefault();
      depth++;
      if (depth === 1) zone.hidden = false;
    });

    window.addEventListener('dragover', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();          // 不阻止的话浏览器会直接打开文件
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
    });

    window.addEventListener('dragleave', function (e) {
      if (!hasFiles(e)) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0) zone.hidden = true;
    });

    window.addEventListener('drop', function (e) {
      if (!hasFiles(e)) return;
      if (!can('upload')) { toast('你没有上传权限'); return; }
      e.preventDefault();
      depth = 0;
      zone.hidden = true;
      var files = e.dataTransfer && e.dataTransfer.files;
      if (!files || !files.length) return;
      // 松手后才打开抽屉，并把文件预填进去
      if (uploadSheetOpen) uploadSheetOpen();
      if (uploadAddFiles) uploadAddFiles(files);
      toast('已添加 ' + files.length + ' 个文件，确认后开始入库');
    });

    // Esc 取消拖拽态
    window.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !zone.hidden) { zone.hidden = true; depth = 0; }
    });
  }

  // ---- 键盘导航（桌面端：j/k 移动，Enter 阅读，Space 详情）----
  var cursor = -1;

  function items() {
    // 当前可见的文档项（卡片或列表行都算）
    return $$('.doc-wrap');
  }
  function clearCursor() {
    $$('.doc-wrap.kbd').forEach(function (w) { w.classList.remove('kbd'); });
    cursor = -1;
  }
  function moveCursor(delta) {
    var list = items();
    if (!list.length) return;
    cursor += delta;
    if (cursor < 0) cursor = 0;
    if (cursor >= list.length) cursor = list.length - 1;
    list.forEach(function (w) { w.classList.remove('kbd'); });
    var el = list[cursor];
    el.classList.add('kbd');
    el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  function cursorItem() {
    var list = items();
    if (cursor < 0 || cursor >= list.length) return null;
    return list[cursor];
  }

  // ---- 骨架屏（加载占位，尺寸与真实卡片一致，避免布局跳动）----
  function skeletonHtml(n) {
    n = n || 6;
    var rows = '';
    var isList = state.density === 'list';
    for (var i = 0; i < n; i++) {
      if (isList) {
        rows += '<div class="sk-row">' +
          '<span class="sk-bar" style="width:14px;height:14px;border-radius:3px"></span>' +
          '<span class="sk-bar" style="flex:1 1 auto;max-width:' + (30 + (i % 4) * 12) + '%"></span>' +
          '<span class="sk-bar" style="width:64px"></span></div>';
      } else {
        rows += '<div class="sk-card">' +
          '<div class="sk-cover"></div>' +
          '<div class="sk-body">' +
          '<span class="sk-bar" style="width:' + (72 + (i % 3) * 8) + '%"></span>' +
          '<span class="sk-bar" style="width:44%"></span>' +
          '</div></div>';
      }
    }
    return '<div class="sk-wrap' + (isList ? ' sk-list' : '') + '">' + rows + '</div>';
  }

  // ---- 侧栏瘦身（模块作用域）----
  function applySlim(on) {
    // 手机端（<=860px）侧栏是抽屉，不存在瘦身概念，强制关闭
    if (window.matchMedia('(max-width: 860px)').matches) on = false;
    document.body.classList.toggle('slim-side', !!on);
    var btn = $('#btnSlim');
    if (btn) {
      var isSlim = document.body.classList.contains('slim-side');
      var icC = btn.querySelector('.ic-collapse');
      var icE = btn.querySelector('.ic-expand');
      setHidden(icC, isSlim);
      setHidden(icE, !isSlim);
      btn.title = isSlim ? '展开侧栏 / Expand（[）' : '收起侧栏 / Collapse（[）';
      btn.setAttribute('aria-label', btn.title);
    }
  }

  // ---- 视图密度（模块作用域，boot 与 bind 都可调用）----
  function syncViewBtn() {
    var btn = $('#btnView');
    if (!btn) return;
    var isList = state.density === 'list';
    var icList = btn.querySelector('.ic-list');
    var icGrid = btn.querySelector('.ic-grid');
    setHidden(icList, isList);
    setHidden(icGrid, !isList);
    btn.title = isList ? '切换为卡片 / Cards' : '切换为列表 / List';
    btn.setAttribute('aria-label', btn.title);
  }
  function applyDensity() {
    document.body.classList.toggle('density-list', state.density === 'list');
    syncViewBtn();
  }

  function showView(v) {
    state.view = v;
    $('#viewHome').hidden = v !== 'home';
    $('#viewList').hidden = v !== 'list';
    var vt = $('#viewTopics'); if (vt) vt.hidden = v !== 'topics';
    var v1 = $('#viewTopic'); if (v1) v1.hidden = v !== 'topic';
    var vm = $('#viewMe'); if (vm) vm.hidden = v !== 'me';
    var vms = $('#viewMeSub'); if (vms) vms.hidden = v !== 'meSub';
    // 底栏高亮：书架 / 检索 / 入库（入库是个抽屉，不是页面）/ 我的
    // 专题页与专题总览属于浏览路径的延伸，高亮「书架」；
    // 我的页现在有独立的第四项，不再冒充书架。
    var tabFor = v === 'list' ? 'search'
      : ((v === 'me' || v === 'meSub') ? 'me'
        : (v === 'upload' ? 'upload' : 'home'));
    $$('#tabbar button').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-act') === tabFor);
    });
    window.scrollTo({ top: 0 });
  }

  function refresh() {
    // 切密度会整套重渲染；展开量记在 state.homeShown 里，不会缩回 4 份
    if (state.view === 'home') return loadHome();
    if (state.view === 'topics') return showTopics();
    if (state.view === 'topic') return showTopic(state.topicId);
    if (state.view === 'me') return showMeHub();
    if (state.view === 'meSub') return showMeSub(meRoute() !== null ? meRoute() : 'docs');
    // 正在看某个合集时，切密度要重渲染合集，而不是掉回全量检索
    if (state.coll) return showCollection(state.coll);
    return doSearch(false);
  }

  // ---------- 列表 / 检索 ----------
  function doSearch(push) {
    showView('list');
    state.view = 'list';
    state.coll = '';   // 进入检索/筛选态就不再是「合集视图」了
    var params = [];
    ['q', 'kind', 'family', 'batch', 'year', 'tag'].forEach(function (k) {
      if (state[k]) params.push(k + '=' + encodeURIComponent(state[k]));
    });
    if (state.unfiled) params.push('unfiled=1');
    params.push('group=' + state.group);
    params.push('sort=' + (state.sort || 'new'));
    params.push('mode=' + (state.mode || 'exact'));

    var qs = params.join('&');
    if (push !== false) history.replaceState(null, '', PREFIX + '/' + (qs ? '?' + qs : ''));

    clearCursor();
    $('#listBody').innerHTML = skeletonHtml(state.density === 'list' ? 8 : 6);
    return api('/search?' + qs).then(renderList).catch(function (e) {
      $('#listBody').innerHTML = emptyHtml('检索出错了', e.message);
    });
  }

  function renderList(r) {
    state.hitPages = {};
    (r.docs || []).forEach(function (d) {
      if (d.hit_pages && d.hit_pages.length) state.hitPages[d.id] = d.hit_pages;
    });
    ensureBulkBar();

    var modeSeg = $('#modeSeg');
    if (modeSeg) modeSeg.hidden = !state.q;

    // 标题：搜索词优先，其次当前唯一的筛选条件，最后「全部文档」
    // （只显示单一筛选，多条件同时存在时回到「全部文档」，避免标题过长）
    var activeConds = [
      state.unfiled ? { text: '未归类', label: '专题' } : null,
      state.family ? { text: state.family, label: '专题' } : null,
      state.kind ? { text: kindLabel(state.kind), label: '类型' } : null,
      state.batch ? { text: state.batch, label: '批次' } : null,
      state.year ? { text: state.year, label: '年份' } : null,
      state.tag ? { text: state.tag, label: '标签' } : null,
    ].filter(Boolean);

    var title = '全部文档';
    if (state.q) {
      title = '「' + state.q + '」';
    } else if (activeConds.length === 1) {
      title = activeConds[0].text;
    }

    $('#listTitle').textContent = title;
    $('#listMeta').textContent = state.q
      ? r.total + ' 份 · ' + r.total_hits + ' 处命中'
      : r.total + ' 份';
    $('#filters').innerHTML = renderFilterChips();
    var fpApplyBtn = $('#fpApply');
    if (fpApplyBtn) fpApplyBtn.textContent = '查看 ' + r.total + ' 份';

    if (!r.total) {
      $('#listBody').innerHTML = emptyHtml(state.q ? '没有找到匹配内容' : '这里还是空的',
        state.q ? '试试更短的词或去掉筛选。' : '入库后即可浏览与检索。');
      return;
    }

    // 只有一个分组、且该分组正是当前筛选值 → 省略组头，避免与筛选芯片重复
    var activeFilter = state[state.group] || '';
    var singleGroup = r.groups && r.groups.length === 1 &&
      activeFilter && r.groups[0].key === activeFilter;

    var html = '';
    if (singleGroup) {
      // 用 r.docs（完整页数据）而不是 groups[0].docs（后端截断到 24 条）
      html += '<div class="docs-grid">' + r.docs.map(docCard).join('') + '</div>';
    } else if (r.groups && r.groups.length) {
      html += r.groups.map(function (g) {
        return '<div class="group"><button class="group-head" data-gkey="' + esc(g.key) + '">' +
          '<span class="g-name">' + esc(g.label) + '</span>' +
          '<span class="g-count">' + g.count + '</span>' +
          '<span class="g-more">全部 →</span></button>' +
          '<div class="group-docs">' + g.docs.slice(0, state.q ? 4 : 8).map(docCard).join('') + '</div></div>';
      }).join('');
    } else {
      html += '<div class="docs-grid">' + r.docs.map(docCard).join('') + '</div>';
    }
    $('#listBody').innerHTML = html;
  }

  function renderFilterChips() {
    var out = [];
    if (state.kind) out.push(chip('类型：' + kindLabel(state.kind), 'kind'));
    if (state.family) out.push(chip('专题：' + state.family, 'family'));
    if (state.batch) out.push(chip('批次：' + state.batch, 'batch'));
    if (state.year) out.push(chip('年份：' + state.year, 'year'));
    if (state.tag) out.push(chip('标签：' + state.tag, 'tag'));
    return out.join('');
  }
  function chip(label, key) {
    return '<button class="chip on" data-clear="' + key + '">' + esc(label) + ' <span class="x">×</span></button>';
  }

  // ---------- 合集 ----------
  function loadCollections() {
    return api('/collections').then(function (r) {
      state.collections = r.items || [];
      renderSidebar();
    });
  }

  function showCollection(cid) {
    var c = state.collections.filter(function (x) { return x.id === cid; })[0];
    if (!c) return;
    // 记住当前合集，并清掉检索条件，避免和检索态互相干扰
    state.coll = cid;
    state.q = ''; state.kind = ''; state.family = ''; state.batch = '';
    state.year = ''; state.tag = ''; state.unfiled = 0;
    if ($('#q')) $('#q').value = '';

    showView('list');
    $('#listTitle').textContent = c.name;
    $('#listMeta').textContent = (c.docs || []).length + ' 份';
    $('#filters').innerHTML = '';
    ensureBulkBar();

    var docs = c.docs || [];
    if (!docs.length) {
      $('#listBody').innerHTML = emptyHtml('这个合集还是空的',
        '在文档详情里点书签图标，就能把它收藏进来。');
      return;
    }
    // docCard 内部会按 state.density 决定渲染卡片还是列表行，
    // 所以这里不能写死 docs-grid（列表模式会被套进 grid 里）。
    $('#listBody').innerHTML = state.density === 'list'
      ? '<div class="doc-list">' + docs.map(docCard).join('') + '</div>'
      : '<div class="docs-grid">' + docs.map(docCard).join('') + '</div>';
  }

  // ---------- 专题（总览 + 单专题）----------

  var FAM_KINDS = [
    { key: 'course', label: '课程' },
    { key: 'seminar', label: '研讨' },
    { key: 'series', label: '系列' },
    { key: 'project', label: '项目' },
    { key: 'misc', label: '其他' }
  ];
  function famKindLabel(k) {
    var hit = FAM_KINDS.filter(function (x) { return x.key === k; })[0];
    return hit ? hit.label : '其他';
  }

  // 总览：按类型分组，每组一行目录。
  //
  // 为什么不用卡片网格：书架已经是卡片了，专题页再来一堆卡片会分不清
  // 「我在看内容还是在看目录」。目录行更适合扫读，也更能装下份数与时间。
  function showTopics() {
    showView('topics');
    state.coll = '';
    state.topicId = '';
    state.activeFamId = '';
    // 必须走 renderSidebar 而不是只重绘专题列表：
    // 「全部」的高亮与否取决于当前视图（专题页不该高亮任何类型项），
    // 只调 renderFamNav 的话类型区还是上一次的样式，两处高亮同时亮着。
    renderSidebar();
    var btnNew = $('#btnNewFam');
    if (btnNew) setHidden(btnNew, !(me && can('manage')));
    $('#topicsBody').innerHTML = skeletonHtml(1).replace('sk-wrap', 'sk-wrap sk-list');
    return api('/families').then(function (r) {
      state.topicList = r.items || [];
      renderTopics(r.summary);
    }).catch(function (e) {
      $('#topicsBody').innerHTML = emptyHtml('专题加载失败', e.message);
    });
  }

  function renderTopics(summary) {
    var items = state.topicList || [];
    $('#topicsMeta').textContent = items.length
      ? items.length + ' 个专题 · ' + items.reduce(function (s, f) { return s + f.count; }, 0) + ' 份'
      : '';

    if (!items.length) {
      $('#topicsBody').innerHTML = emptyHtml('还没有专题',
        '专题用来归档一门课程、一次研讨会的材料。上传时选一个，或让管理员创建。');
      return;
    }

    var html = '';
    // 概览数字：只要总数、未归类、可疑 —— 多一个都是干扰
    if (summary) {
      var sum = '<div class="topics-sum">' +
        '<div class="ts-item"><b class="ts-n">' + summary.total + '</b><span class="ts-l">个专题</span></div>' +
        '<div class="ts-item"><b class="ts-n">' + summary.docs + '</b><span class="ts-l">份已归档</span></div>' +
        '<div class="ts-item"><b class="ts-n">' + summary.unfiled + '</b><span class="ts-l">份未归类</span></div>' +
        '</div>';
      html += sum;
    }

    // 按类型分组（课程 / 研讨 / 系列 / 项目 / 其他）
    FAM_KINDS.forEach(function (k) {
      var group = items.filter(function (f) { return (f.kind || 'misc') === k.key; });
      if (!group.length) return;
      html += '<div class="topic-group"><div class="tg-head">' +
        '<span class="tg-name">' + esc(k.label) + '</span>' +
        '<span class="tg-n">' + group.length + '</span></div>' + group.map(function (f) {
        return topicRow(f);
      }).join('') + '</div>';
    });

    $('#topicsBody').innerHTML = html;
  }

  function topicRow(f) {
    var meta = [];
    meta.push('<span class="tr-count"><b>' + f.count + '</b> 份</span>');
    if (f.latest) meta.push('<span>' + esc(fmtDate(f.latest)) + '</span>');
    var suspect = f.auto && f.count <= 1;
    return '<button class="topic-row' + (suspect ? ' is-suspect' : '') + '" data-topic="' + esc(f.id) + '">' +
      '<span class="tr-main">' +
      '<span class="tr-name">' + esc(f.name) +
      (suspect ? ' <span class="tr-flag">待归类</span>' : '') + '</span>' +
      (f.description ? '<span class="tr-desc">' + esc(f.description) + '</span>' : '') +
      '</span>' +
      '<span class="tr-side">' + meta.join('') + '</span>' +
      '</button>';
  }

  var topicSort = 'old';
  var topicMonth = '';

  function showTopic(fid) {
    if (!fid) return Promise.resolve();
    showView('topic');
    state.topicId = fid;
    state.activeFamId = fid;
    // 同上：类型区与专题区的高亮要一起重算，不能只刷一半
    renderSidebar();
    $('#topicTitle').textContent = '专题';
    $('#topicMeta').textContent = '';
    $('#topicDesc').hidden = true;
    $('#topicBody').innerHTML = skeletonHtml(1).replace('sk-wrap', 'sk-wrap sk-list');
    var qs = '?limit=60&sort=' + encodeURIComponent(topicSort || 'old') +
      (topicMonth ? '&month=' + encodeURIComponent(topicMonth) : '');
    return api('/families/' + fid + qs).then(function (r) {
      renderTopic(r);
    }).catch(function (e) {
      $('#topicBody').innerHTML = emptyHtml('打不开这个专题', e.message);
    });
  }

  function renderTopic(r) {
    var f = r.family || {};
    state.topicFamily = f;
    document.title = f.name + ' · 全文档';
    $('#topicTitle').textContent = f.name || '专题';
    $('#topicMeta').textContent = (r.total || 0) + ' 份';

    // 简介与讲师：有才显示，没有就不占位置（空行比没行更难看）
    var descParts = [];
    if (f.description) descParts.push(esc(f.description));
    var facts = [];
    if (f.lecturer) facts.push(f.lecturer);
    facts.push(famKindLabel(f.kind));
    if (f.updated_at) facts.push('更新于 ' + fmtDate(f.updated_at));
    var descBox = $('#topicDesc');
    if (descParts.length || facts.length) {
      descBox.hidden = false;
      descBox.innerHTML = descParts.join(' ') +
        '<span class="topic-facts">' + facts.map(function (x) {
          return '<span>' + esc(x) + '</span>';
        }).join('') + '</span>';
    } else {
      descBox.hidden = true;
    }

    setHidden($('#btnTopicEdit'), !r.can_edit);

    var html = '';
    // 月份折叠：只在确实跨多个月的专题（日报类）出现
    var months = r.months || [];
    if (months.length > 2) {
      html += '<div class="topic-months">' +
        '<button class="tm-btn' + (topicMonth ? '' : ' on') + '" data-tmonth="">全部</button>' +
        months.slice(0, 12).map(function (m) {
          return '<button class="tm-btn' + (topicMonth === m.key ? ' on' : '') +
            '" data-tmonth="' + esc(m.key) + '">' + esc(m.key.slice(2)) + ' · ' + m.count + '</button>';
        }).join('') + '</div>';
    }

    var docs = r.docs || [];
    state.topicDocs = docs;
    state.topicTotal = r.total || docs.length;
    if (!docs.length) {
      html += emptyHtml('这个专题还是空的', '上传时在「归入专题」里选它，就能放进来。');
    } else {
      html += '<div class="topic-docs">' + (state.density === 'list'
        ? '<div class="doc-list">' + docs.map(docCard).join('') + '</div>'
        : '<div class="docs-grid">' + docs.map(docCard).join('') + '</div>') + '</div>';
      // 分页：日报类专题动辄两百多份，一次全渲染既慢又长。
      // 先给 60 份，剩下的按需追加。
      if (state.topicTotal > docs.length) {
        html += '<div class="topic-more" id="topicMore">' +
          '<button class="btn ghost sm" data-topicmore="1">载入更多（已显示 ' +
          docs.length + ' / ' + state.topicTotal + '）</button></div>';
      }
    }
    $('#topicBody').innerHTML = html;
  }

  // 追加下一批专题文档（不重渲染已显示的部分）
  function moreTopic(btn) {
    var fid = state.topicId;
    if (!fid) return;
    var offset = (state.topicDocs || []).length;
    btn.disabled = true;
    btn.textContent = '载入中…';
    var qs = '?limit=60&offset=' + offset + '&sort=' + encodeURIComponent(topicSort || 'old') +
      (topicMonth ? '&month=' + encodeURIComponent(topicMonth) : '');
    api('/families/' + fid + qs).then(function (r) {
      var docs = r.docs || [];
      state.topicDocs = (state.topicDocs || []).concat(docs);
      var box = $('#topicBody .topic-docs .docs-grid') || $('#topicBody .topic-docs .doc-list');
      if (box) box.insertAdjacentHTML('beforeend', docs.map(docCard).join(''));
      var total = r.total || state.topicTotal || 0;
      var shown = state.topicDocs.length;
      if (shown >= total || !docs.length) {
        var wrap = $('#topicMore');
        if (wrap) wrap.remove();
      } else {
        btn.disabled = false;
        btn.textContent = '载入更多（已显示 ' + shown + ' / ' + total + '）';
      }
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = '载入更多';
      toast('加载失败：' + e.message);
    });
  }

  // 专题编辑抽屉：管理员专用。字段少、不折叠 —— 就这几项，藏起来反而难找。
  function openFamEditor(fam) {
    var isNew = !fam;
    fam = fam || { kind: 'course', visibility: 'internal', allow_member_share: true };
    var kinds = FAM_KINDS.map(function (k) {
      return '<button type="button" data-fkind="' + k.key + '"' +
        ((fam.kind || 'misc') === k.key ? ' class="on"' : '') + '>' + k.label + '</button>';
    }).join('');

    var wrap = document.createElement('div');
    wrap.className = 'share-modal';
    wrap.innerHTML =
      '<div class="share-box">' +
      '<div class="share-box-head"><h3>' + (isNew ? '新建专题' : '编辑专题') + '</h3>' +
      '<button class="iconbtn" data-fclose="1" aria-label="关闭">×</button></div>' +
      '<div class="fam-form">' +
      '<label>名称<input id="fName" maxlength="60" value="' + esc(fam.name || '') + '" placeholder="如：工业视觉 2026 秋"></label>' +
      '<label>类型<div class="fam-kinds" id="fKinds">' + kinds + '</div></label>' +
      '<label>简介<textarea id="fDesc" maxlength="600" placeholder="选填，一句话说明这个专题收什么">' + esc(fam.description || '') + '</textarea></label>' +
      '<label>讲师 / 主办<input id="fLect" maxlength="80" value="' + esc(fam.lecturer || '') + '" placeholder="选填"></label>' +
      '<div class="frow"><input type="checkbox" id="fShare"' + (fam.allow_member_share ? ' checked' : '') + '>' +
      '<label for="fShare" style="flex-direction:row;gap:7px;align-items:center">允许成员分享这个专题</label></div>' +
      '</div>' +
      '<div class="share-actions">' +
      '<button class="btn primary sm" id="fSave">' + (isNew ? '创建' : '保存') + '</button>' +
      '<button class="btn ghost sm" id="fCancel">取消</button>' +
      '</div>' +
      (isNew ? '' :
        '<div class="fam-danger">' +
        '<span class="fh">删除专题不会删文档，里面的文档会回到「未归类」。</span>' +
        '<button class="btn ghost sm" id="fArchive">' + (fam.status === 'archived' ? '恢复' : '归档') + '</button>' +
        '<button class="btn ghost sm danger" id="fDelete">删除专题</button>' +
        '</div>') +
      '</div>';
    document.body.appendChild(wrap);

    var pickedKind = fam.kind || 'misc';
    function close() { wrap.remove(); }
    wrap.addEventListener('click', function (e) { if (e.target === wrap) close(); });
    $('[data-fclose]', wrap).addEventListener('click', close);
    $('#fCancel', wrap).addEventListener('click', close);
    $$('[data-fkind]', wrap).forEach(function (b) {
      b.addEventListener('click', function () {
        pickedKind = b.getAttribute('data-fkind');
        $$('[data-fkind]', wrap).forEach(function (x) { x.classList.toggle('on', x === b); });
      });
    });

    $('#fSave', wrap).addEventListener('click', function () {
      var btn = this;
      var name = $('#fName', wrap).value.trim();
      if (!name) { toast('请填写专题名'); return; }
      var payload = {
        name: name, kind: pickedKind,
        description: $('#fDesc', wrap).value.trim(),
        lecturer: $('#fLect', wrap).value.trim(),
        allow_member_share: $('#fShare', wrap).checked
      };
      btn.disabled = true; btn.textContent = '保存中…';
      var p = isNew ? post('/families', payload) : post('/families/' + fam.id + '/update', payload);
      p.then(function (r) {
        toast(isNew ? '已创建' : '已保存');
        close();
        loadFacets();
        if (isNew) { showTopic(r.id); history.replaceState(null, '', PREFIX + '/?topic=' + r.id); }
        else showTopic(fam.id);
      }).catch(function (e) {
        btn.disabled = false; btn.textContent = isNew ? '创建' : '保存';
        toast('保存失败：' + e.message);
      });
    });

    var delBtn = $('#fDelete', wrap);
    if (delBtn) delBtn.addEventListener('click', function () {
      if (!confirm('删除专题「' + fam.name + '」？\n文档不会被删除，只会回到「未归类」。')) return;
      del('/families/' + fam.id).then(function () {
        toast('已删除，文档回到未归类');
        close(); loadFacets(); showTopics();
      }).catch(function (e) { toast('删除失败：' + e.message); });
    });
    var arcBtn = $('#fArchive', wrap);
    if (arcBtn) arcBtn.addEventListener('click', function () {
      var next = fam.status === 'archived' ? 'active' : 'archived';
      post('/families/' + fam.id + '/update', { status: next }).then(function () {
        toast(next === 'archived' ? '已归档' : '已恢复');
        close(); loadFacets(); showTopics();
      }).catch(function (e) { toast('操作失败：' + e.message); });
    });
    setTimeout(function () { var n = $('#fName', wrap); if (n && isNew) n.focus(); }, 60);
  }

  // 批量「归入专题」：下拉选择器，不是自由输入。
  //
  // 为什么不能用 prompt：专题现在是实体，随便输一个名字会造出「文档的 family
  // 叫 X，但没有专题叫 X」的孤儿（专题页看不到、侧栏也看不到）。
  // 选择器从源头上就只能选到真实存在的专题。
  function openFamPicker(ids) {
    var fams = state.topicList && state.topicList.length
      ? state.topicList
      : ((state.facets && state.facets.families) || []).filter(function (f) { return f.id; });

    var wrap = document.createElement('div');
    wrap.className = 'share-modal';
    wrap.innerHTML =
      '<div class="share-box">' +
      '<div class="share-box-head"><h3>把 ' + ids.length + ' 份归入专题</h3>' +
      '<button class="iconbtn" data-pclose="1" aria-label="关闭">×</button></div>' +
      '<div class="fam-form">' +
      '<label>专题<select id="pFam">' +
      '<option value="">取消归类（移到未归类）</option>' +
      fams.map(function (f) {
        return '<option value="' + esc(f.id) + '">' + esc(f.name || f.key) + '</option>';
      }).join('') +
      '</select></label>' +
      (fams.length ? '' : '<p class="hint">还没有专题，先让管理员建一个。</p>') +
      '</div>' +
      '<div class="share-actions">' +
      '<button class="btn primary sm" id="pGo">确定</button>' +
      '<button class="btn ghost sm" data-pclose="1">取消</button></div></div>';
    document.body.appendChild(wrap);

    function close() { wrap.remove(); }
    wrap.addEventListener('click', function (e) { if (e.target === wrap) close(); });
    $$('[data-pclose]', wrap).forEach(function (b) { b.addEventListener('click', close); });

    $('#pGo', wrap).addEventListener('click', function () {
      var btn = this;
      var fid = $('#pFam', wrap).value;
      btn.disabled = true; btn.textContent = '处理中…';
      post('/bulk', { ids: ids, action: 'family', value: fid }).then(function (r) {
        toast('已处理 ' + (r.done || 0) + ' 份');
        state.selected = {}; syncSelection();
        close(); loadFacets(); refresh();
      }).catch(function (e) {
        btn.disabled = false; btn.textContent = '确定';
        toast('失败：' + e.message);
      });
    });
  }

  // 分享整个专题
  function openFamShare(fam) {
    var wrap = document.createElement('div');
    wrap.className = 'share-modal';
    wrap.innerHTML =
      '<div class="share-box">' +
      '<div class="share-box-head"><h3>分享专题「' + esc(fam.name) + '」</h3>' +
      '<button class="iconbtn" data-sclose="1" aria-label="关闭">×</button></div>' +
      '<p class="hint" style="margin:0 0 4px">拿到链接的人能看到这个专题下的全部 ' + fam.count + ' 份文档。</p>' +
      '<div class="share-form">' +
      '<label>有效期<select id="fshDays">' +
      '<option value="0">永久有效</option><option value="1">1 天</option>' +
      '<option value="7" selected>7 天</option><option value="30">30 天</option></select></label>' +
      '<label>提取密码<input id="fshPw" placeholder="留空则无需密码" autocomplete="new-password"></label>' +
      '</div>' +
      '<div class="share-actions">' +
      '<button class="btn primary sm" id="fshGo">生成链接</button>' +
      '<button class="btn ghost sm" data-sclose="1">关闭</button></div>' +
      '<div class="share-result" id="fshResult"></div></div>';
    document.body.appendChild(wrap);
    function close() { wrap.remove(); }
    wrap.addEventListener('click', function (e) { if (e.target === wrap) close(); });
    $$('[data-sclose]', wrap).forEach(function (b) { b.addEventListener('click', close); });

    $('#fshGo', wrap).addEventListener('click', function () {
      var btn = this;
      btn.disabled = true; btn.textContent = '生成中…';
      // doc_id 传专题里第一份（后端也会自己取，这里只是占位）
      var first = (state.topicDocs && state.topicDocs[0]) || {};
      post('/doc/' + (first.id || fam.id) + '/share', {
        scope: 'family', family_id: fam.id, family: fam.name,
        days: parseInt($('#fshDays', wrap).value, 10) || 0,
        password: $('#fshPw', wrap).value.trim()
      }).then(function (r) {
        btn.disabled = false; btn.textContent = '生成链接';
        var url = location.origin + PREFIX + '/s/' + r.token;
        $('#fshResult', wrap).innerHTML =
          '<div class="share-linkbox"><p class="d-label">分享链接</p>' +
          '<div class="share-linkrow"><input id="fshUrl" readonly value="' + esc(url) + '">' +
          '<button class="btn primary sm" id="fshCopy">复制</button></div>' +
          '<p class="share-extra">' +
          esc(($('#fshPw', wrap).value.trim() ? '密码：' + $('#fshPw', wrap).value.trim() + ' · ' : '') +
            (r.expires_at ? '有效期至 ' + r.expires_at.slice(0, 10) : '永久有效')) +
          '</p></div>';
        $('#fshCopy', wrap).addEventListener('click', function () {
          var i = $('#fshUrl', wrap); i.select(); i.setSelectionRange(0, 99999);
          try { document.execCommand('copy'); toast('已复制'); }
          catch (e) { toast('请手动复制'); }
        });
      }).catch(function (e) {
        btn.disabled = false; btn.textContent = '生成链接';
        toast('生成失败：' + e.message);
      });
    });
  }

  // ---------- 我的 ----------
  //
  // ---------- 我的 ----------
  //
  // 路由（真实路径，不是页内 tab）：
  //   /me            → 个人中心：头像 / 统计 / 入口目录
  //   /me/docs       → 我上传的
  //   /me/shares     → 我的分享
  //   /me/reading    → 我读过的
  //   /me/account    → 账号设置（账号信息 + 改密码）
  //
  // 为什么用真实路径而不是页内 tab：
  //   ① 刷新后还在原地（此前一刷新就掉回书架）
  //   ② 浏览器后退/前进符合直觉
  //   ③ 每个子页都有返回箭头，统一回到 /me
  //
  // 子页是 <a href> 直接跳的（本项目是 MPA，全站都这么走），
  // 由 boot() 读 location.pathname 决定渲染哪个子页。

  function meRoute() {
    var rel = location.pathname;
    if (PREFIX && rel.indexOf(PREFIX) === 0) rel = rel.slice(PREFIX.length);
    var m = rel.match(/^\/me(?:\/(docs|shares|reading|account|collections))?\/?$/);
    if (!m) return null;
    return m[1] || '';
  }

  // 个人中心
  function showMeHub() {
    showView('me');
    state.coll = '';
    state.activeFamId = '';
    renderSidebar();
    document.title = '我的 · 全文档';
    var body = $('#meMenu');
    if (body) body.innerHTML = skeletonHtml(1).replace('sk-wrap', 'sk-wrap sk-list');
    return api('/me/overview').then(function (r) {
      state.meStats = r;
      var s = r.stats || {};
      var u = r.user || {};
      var disp = u.display || u.nickname || u.username || '';
      $('#meName').textContent = disp;
      $('#meRole').textContent = u.role_label || '';
      $('#meAvatar').textContent = (disp || '我').slice(0, 1);
      $('#meSum').innerHTML = [
        ['uploads', '上传'],
        ['reading', '读过'],
        ['shares', '分享'],
        ['collections', '合集']
      ].map(function (x) {
        return '<div class="me-stat"><b class="ms-n">' + (s[x[0]] || 0) +
          '</b><span class="ms-l">' + x[1] + '</span></div>';
      }).join('');
      renderMeMenu(r);
    }).catch(function (e) {
      $('#meMenu').innerHTML = emptyHtml('加载失败', e.message);
    });
  }

  function renderMeMenu(ov) {
    var s = ov.stats || {};
    function row(x) {
      var icon = '<svg width="18" height="18" aria-hidden="true"><use href="#i-' +
        x.icon + '"/></svg>';
      var sub = x.sub ? '<span class="mm-sub">' + esc(x.sub) + '</span>'
        : (x.n != null ? '<span class="mm-n">' + x.n + '</span>' : '');
      var arrow = x.arrow === false ? '' :
        '<svg class="mm-arrow" width="15" height="15" aria-hidden="true"><use href="#i-chevron-right"/></svg>';
      return '<a class="me-row" href="' + x.href + '">' + icon +
        '<span class="mr-t">' + esc(x.t) + '</span>' + sub + arrow + '</a>';
    }

    var list = [
      row({ href: PREFIX + '/me/docs', icon: 'folder', t: '我上传的', n: s.uploads || 0 }),
      row({ href: PREFIX + '/me/shares', icon: 'share', t: '我的分享', n: s.shares || 0 }),
      row({ href: PREFIX + '/me/reading', icon: 'read', t: '我读过的', n: s.reading || 0 }),
      // 合集只在家首页侧栏有入口，手机上得先开侧栏抽屉才找得到；
      // 「我的」里补一行，四个统计数字里「合集」也就有了落点。
      row({ href: PREFIX + '/me/collections', icon: 'bookmark', t: '我的合集',
            n: s.collections || 0 }),
    ].join('');

    var acct = [
      row({ href: PREFIX + '/me/account', icon: 'user', t: '账号设置',
            sub: (me && (me.display || me.username)) || '' }),
    ];
    if (can('manage')) {
      acct.push(row({ href: PREFIX + '/admin', icon: 'shield', t: '系统管理',
                      sub: '用户 · 审计 · 回收站' }));
    }
    // 退出不是导航，是动作 —— 单独一个按钮，别混在链接里
    acct.push('<button class="me-row me-row-danger" id="btnLogout">' +
      '<svg width="18" height="18" aria-hidden="true"><use href="#i-logout"/></svg>' +
      '<span class="mr-t">退出登录</span></button>');

    $('#meMenu').innerHTML =
      '<p class="me-sec">内容</p>' + list +
      '<p class="me-sec">账号</p>' + acct.join('');

    var lo = $('#btnLogout');
    if (lo) lo.addEventListener('click', function () {
      if (!confirm('退出登录？')) return;
      post('/logout').then(function () {
        location.replace(PREFIX + '/login');
      }).catch(function () { location.replace(PREFIX + '/login'); });
    });
  }

  // 子页：返回箭头 + 标题 + 内容
  var ME_SUB = {
    docs: { title: '我上传的', render: renderMeDocs },
    shares: { title: '我的分享', render: renderMeShares },
    reading: { title: '我读过的', render: renderMeReading },
    collections: { title: '我的合集', render: renderMeCollections },
    account: { title: '账号设置', render: renderMeAccount }
  };

  function showMeSub(sub) {
    var mb = $('#meBody');
    if (mb) mb.className = (sub === 'account') ? 'me-narrow' : '';
    var conf = ME_SUB[sub] || ME_SUB.docs;
    showView('meSub');
    state.coll = '';
    state.activeFamId = '';
    renderSidebar();
    document.title = conf.title + ' · 全文档';
    $('#meSubTitle').textContent = conf.title;
    $('#meSubMeta').textContent = '';
    $('#meBody').innerHTML = skeletonHtml(1).replace('sk-wrap', 'sk-wrap sk-list');
    return conf.render();
  }

  function renderMeDocs() {
    $('#meSubMeta').textContent = '';
    return api('/me/docs?limit=100').then(function (r) {
      var docs = r.docs || [];
      $('#meSubMeta').textContent = (r.total || docs.length) + ' 份';
      // 存量无归属的提示（仅管理员）
      var btn = $('#btnClaimOrphan');
      var ov = state.meStats || {};
      if (btn) setHidden(btn, !(ov.can_claim && ov.orphan > 0));
      if (!docs.length) {
        if (ov.can_claim && ov.orphan > 0) {
          $('#meBody').innerHTML =
            '<div class="me-note">库里有 <b>' + ov.orphan + '</b> 份早期文档还没有归属人' +
            '（从旧版迁过来的），所以这里看不到它们。' +
            '<button class="btn primary sm" id="meClaim2">认领到我的名下</button></div>';
          var b2 = $('#meClaim2');
          if (b2) b2.addEventListener('click', doClaimOrphans);
          return;
        }
        $('#meBody').innerHTML = emptyHtml('还没有上传过文档', '在右上角点「入库」传第一份。');
        return;
      }
      $('#meBody').innerHTML = state.density === 'list'
        ? '<div class="doc-list">' + docs.map(docCard).join('') + '</div>'
        : '<div class="docs-grid">' + docs.map(docCard).join('') + '</div>';
    }).catch(function (e) {
      $('#meBody').innerHTML = emptyHtml('加载失败', e.message);
    });
  }

  function renderMeReading() {
    return api('/me/reading?limit=100').then(function (r) {
      var items = r.items || [];
      $('#meSubMeta').textContent = (r.total || items.length) + ' 篇';
      if (!items.length) {
        $('#meBody').innerHTML = emptyHtml('还没有阅读记录', '打开一份文档读几页，这里就会记下来。');
        return;
      }
      $('#meBody').innerHTML = items.map(function (p) {
        return '<button class="topic-row" data-doc="' + esc(p.doc_id) + '">' +
          '<span class="tr-main">' +
          '<span class="tr-name">' + esc(dt(p)) + '</span>' +
          '<span class="tr-desc">读到 ' + (p.page || 1) + ' / ' +
          (p.page_count || '?') + ' 页' +
          (p.family_name ? ' · ' + esc(p.family_name) : '') + '</span></span>' +
          '<span class="tr-side"><span class="tr-count"><b>' +
          Math.round(p.pct || 0) + '%</b></span></span></button>';
      }).join('');
    }).catch(function (e) {
      $('#meBody').innerHTML = emptyHtml('加载失败', e.message);
    });
  }

  function renderMeShares() {
    return api('/me/shares?limit=100').then(function (r) {
      var items = r.items || [];
      // 有效的排前面，失效/用完的沉到底并压暗 —— 一眼能看出哪个链接现在还能用
      var alive = [], dead = [];
      items.forEach(function (x) {
        var spent = !!(x.max_downloads && x.downloads >= x.max_downloads);
        if (x.expired || spent) dead.push(x); else alive.push(x);
      });
      $('#meSubMeta').textContent = items.length + ' 个' +
        (dead.length ? '（' + dead.length + ' 个已失效）' : '');
      if (!items.length) {
        $('#meBody').innerHTML = emptyHtml('还没有分享过',
          '在文档详情里点分享图标，就能生成对外链接。');
        return;
      }

      function row(x) {
        var spent = !!(x.max_downloads && x.downloads >= x.max_downloads);
        var deadState = x.expired ? '已过期' : (spent ? '次数用完' : '');
        var url = location.origin + PREFIX + '/s/' + x.token;

        // 标题可点（新窗口打开发分享页）——原来标题是纯文本，想看一眼只能自己拼链接
        var titleHref = PREFIX + '/s/' + x.token;
        var meta = [];
        if (x.permanent) meta.push('<span>永久有效</span>');
        else {
          var left = (x.days_left != null) ? '（剩 ' + x.days_left + ' 天）' : '';
          meta.push('<span>有效期至 ' + ((x.expires_at_text || '').slice(0, 10) || '—') + left + '</span>');
        }
        meta.push('<span>创建 ' + ((x.created_at || '').slice(0, 16) || '—') + '</span>');
        meta.push('<span>浏览 ' + (x.visits || 0) + ' 次</span>');
        meta.push('<span>下载 ' + (x.downloads || 0) + '/' + (x.max_downloads || '∞') + '</span>');

        return '<div class="me-share' + (deadState ? ' is-dead' : '') + '">' +
          '<a class="ms-main" href="' + titleHref + '" target="_blank" rel="noopener">' +
            '<span class="ms-title">' + esc(x.title || x.token) + '</span>' +
            '<span class="ms-badges">' +
              '<span class="ms-badge">' + (x.scope === 'family'
                ? '专题 · ' + (x.doc_count || 0) + ' 份' : '单份') + '</span>' +
              (x.has_password ? '<span class="ms-badge">有密码</span>' : '') +
              (deadState ? '<span class="ms-badge bad">' + esc(deadState) + '</span>'
                : '<span class="ms-badge ok">有效</span>') +
            '</span>' +
            '<span class="ms-meta">' + meta.join(' · ') + '</span>' +
          '</a>' +
          '<span class="ms-act">' +
            '<button class="icon-btn sm" data-mecopy="' + esc(url) + '" title="复制链接" aria-label="复制链接">' +
            '<svg width="15" height="15" aria-hidden="true"><use href="#i-copy"/></svg></button>' +
            '<button class="icon-btn sm danger" data-medel="' + esc(x.id) + '" title="撤销" aria-label="撤销">' +
            '<svg width="15" height="15" aria-hidden="true"><use href="#i-trash"/></svg></button>' +
          '</span>' +
          '</div>';
      }

      var html = alive.map(row).join('');
      if (dead.length) {
        html += '<div class="ms-sep">已失效</div>' + dead.map(row).join('');
      }
      $('#meBody').innerHTML = html;

      $$('[data-mecopy]', $('#meBody')).forEach(function (b) {
        b.addEventListener('click', function () {
          try { navigator.clipboard.writeText(b.getAttribute('data-mecopy')); toast('已复制'); }
          catch (e) { toast('请手动复制'); }
        });
      });
      $$('[data-medel]', $('#meBody')).forEach(function (b) {
        b.addEventListener('click', function () {
          if (!confirm('撤销这个分享链接？拿到链接的人就再也打不开了。')) return;
          del('/shares/' + b.getAttribute('data-medel')).then(function () {
            toast('已撤销'); renderMeShares();
          });
        });
      });
    }).catch(function (e) {
      $('#meBody').innerHTML = emptyHtml('加载失败', e.message);
    });
  }

  // 我的合集：一行一个（名称 + 份数 + 最近几份的名字），点进去是合集视图
  function renderMeCollections() {
    return api('/collections').then(function (r) {
      var items = r.items || [];
      state.collections = items;
      $('#meSubMeta').textContent = items.length + ' 个';
      if (!items.length) {
        $('#meBody').innerHTML = emptyHtml('还没有合集',
          '在文档详情里点书签图标，就能把它收藏进合集。');
        return;
      }
      $('#meBody').innerHTML = items.map(function (c) {
        var docs = c.docs || [];
        var names = docs.slice(0, 3).map(function (d) {
          return esc(d.title || d.name || '');
        }).join('、');
        var more = docs.length > 3 ? ' 等 ' + docs.length + ' 份' : '';
        return '<button class="topic-row" data-mecoll="' + esc(c.id) + '">' +
          '<span class="tr-main">' +
          '<span class="tr-name">' + esc(c.name) + '</span>' +
          '<span class="tr-desc">' +
          (docs.length ? names + more : '还是空的') + '</span></span>' +
          '<span class="tr-side"><span class="tr-count"><b>' +
          docs.length + '</b> 份</span></span></button>';
      }).join('');
      $$('[data-mecoll]', $('#meBody')).forEach(function (b) {
        b.addEventListener('click', function () {
          // 合集视图在主页里（不是子页）：跳回根路径再切过去，
          // 直接调 showCollection 会让地址栏停在 /me/collections。
          var cid = b.getAttribute('data-mecoll');
          try { sessionStorage.setItem('ad-open-coll', cid); } catch (e) {}
          location.href = PREFIX + '/';
        });
      });
    }).catch(function (e) {
      $('#meBody').innerHTML = emptyHtml('加载失败', e.message);
    });
  }

  // 账号设置页：账号信息 + 修改密码
  function renderMeAccount() {
    return api('/me').then(function (u) {
      var labels = u.perm_labels || {};
      $('#meBody').innerHTML =
        '<dl class="acct-facts">' +
        '<dt>用户名</dt><dd>' + esc(u.username || '') + '</dd>' +
        '<dt>昵称</dt><dd>' + esc(u.nickname || '—') + '</dd>' +
        '<dt>角色</dt><dd>' + esc(u.role_label || '') + '</dd>' +
        '<dt>权限</dt><dd>' + esc((u.perms || []).map(function (p) {
          return labels[p] || p;
        }).join('、')) + '</dd>' +
        '<dt>上次登录</dt><dd>' + esc(u.last_login || '—') + '</dd>' +
        '</dl>' +
        '<div class="acct-pw">' + ACCT_PW_HTML + '</div>';

      $('#btnPwSave').addEventListener('click', function () {
        var oldPw = $('#acctOld').value;
        var a = $('#acctNew').value, b = $('#acctNew2').value;
        var errBox = $('#acctErr');
        if (!oldPw) { errBox.textContent = '请输入当前密码'; return; }
        if (a.length < 6) { errBox.textContent = '新密码至少 6 位'; return; }
        if (a !== b) { errBox.textContent = '两次输入的新密码不一致'; return; }
        errBox.textContent = '';
        post('/me/password', { old: oldPw, new: a }).then(function () {
          toast('密码已更新');
          $('#acctOld').value = ''; $('#acctNew').value = ''; $('#acctNew2').value = '';
        }).catch(function (e) {
          errBox.textContent = e.message || '修改失败';
        });
      });
    }).catch(function (e) {
      $('#meBody').innerHTML = emptyHtml('加载失败', e.message);
    });
  }

  function doClaimOrphans() {
    if (!confirm('把这批无归属的早期文档全部划到你名下？\n这会让它们出现在「我的上传」里，以后其他人就不能随便删改它们。')) return;
    post('/me/claim-orphans', {}).then(function (r) {
      toast('已认领 ' + (r.claimed || 0) + ' 份');
      renderMeDocs();
    }).catch(function (e) { toast('失败：' + e.message); });
  }

  // ---------- 上传 ----------
  function initUpload() {
    var sheet = $('#uploadSheet');

    // 上传面板的「归入专题」下拉：只列已有专题 + 未归类。
    // 普通用户看不到「新建专题」入口 —— 这是垃圾专题（单篇的标准号/专利号/
    // 测试文件各自变成一个专题）的根源。要新建专题，找管理员。
    function fillFamilySelect() {
      var sel = $('#upFamily');
      if (!sel) return;
      var keep = sel.value;
      var fams = (state.topicList && state.topicList.length)
        ? state.topicList
        : ((state.facets && state.facets.families) || []);
      var opts = ['<option value="">未归类（待分配）</option>'];
      fams.forEach(function (f) {
        var id = f.id || '';
        if (!id) return;   // 老接口没 id 时不能选（选了也挂不上）
        opts.push('<option value="' + esc(id) + '">' + esc(f.name || f.key) +
          '（' + (f.count || 0) + ' 份）</option>');
      });
      sel.innerHTML = opts.join('');
      if (keep && Array.prototype.some.call(sel.options, function (o) { return o.value === keep; })) {
        sel.value = keep;
      }
    }

    function open() {
      sheet.hidden = false;
      // 每次打开都拉一次最新专题列表：用户可能刚在另一个标签页里建过
      fillFamilySelect();
      api('/families').then(function (r) {
        state.topicList = r.items || [];
        fillFamilySelect();
      }).catch(function () {});
    }
    function close() { sheet.hidden = true; }
    uploadSheetOpen = open;   // 供全局拖拽调用
    $('#btnUpload').addEventListener('click', open);
    $$('[data-close]', sheet).forEach(function (el) { el.addEventListener('click', close); });

    var drop = $('#drop'), input = $('#fileInput');
    drop.addEventListener('click', function () { input.click(); });
    drop.addEventListener('dragover', function (e) { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', function () { drop.classList.remove('over'); });
    drop.addEventListener('drop', function (e) {
      e.preventDefault(); drop.classList.remove('over');
      addFiles(e.dataTransfer.files);
    });
    input.addEventListener('change', function () { addFiles(input.files); input.value = ''; });

    var uidSeq = 0;
    var uploading = false;

    function addFiles(list) {
      Array.prototype.forEach.call(list, function (f) {
        if (state.files.some(function (x) {
          return x.f.name === f.name && x.f.size === f.size;
        })) return;
        // 0 字节 = iOS「文件」App 里的 iCloud 占位符未下载，或本身就是空文件
        var empty = !f.size;
        state.files.push({
          f: f, uid: ++uidSeq, pct: 0,
          status: empty ? 'err' : 'idle',
          msg: empty ? '空文件，先到「文件」App 下载' : ''
        });
      });
      renderUpList();
    }
    uploadAddFiles = addFiles;   // 供全局拖拽调用

    function rowHtml(x, i) {
      var pct = Math.round((x.pct || 0) * 100);
      var stateText = {
        idle: '待上传', busy: '上传中 ' + pct + '%',
        ok: '已入库', dup: '重复，已跳过', err: (x.msg || '失败')
      }[x.status] || '待上传';
      return '<div class="upitem is-' + x.status + '" data-uid="' + x.uid + '">' +
        '<span class="u-name" title="' + esc(x.f.name) + '">' + esc(x.f.name) + '</span>' +
        '<span class="u-bar"><i style="width:' + pct + '%"></i></span>' +
        '<span class="u-size">' + fmtSize(x.f.size) + '</span>' +
        '<span class="u-state">' + esc(stateText) + '</span>' +
        '<button class="iconbtn" data-rm="' + x.uid + '" aria-label="移除" ' +
        'style="width:24px;height:24px;font-size:15px">×</button></div>';
    }

    function renderUpList() {
      $('#upList').innerHTML = state.files.map(rowHtml).join('');
      $('#btnDoUpload').disabled = !state.files.length || uploading;
      var n = state.files.length;
      var bad = state.files.filter(function (x) { return x.status === 'err' && !x.msg.match(/空文件/); }).length;
      $('#upHint').textContent = n ? (n + ' 个文件' + (bad ? '，' + bad + ' 个上次失败可重试' : '')) : '支持批量拖入';
      $$('[data-rm]', $('#upList')).forEach(function (b) {
        b.addEventListener('click', function () {
          if (uploading) return;
          var id = Number(b.getAttribute('data-rm'));
          state.files = state.files.filter(function (x) { return x.uid !== id; });
          renderUpList();
        });
      });
    }

    function setRow(x) {
      var el = $('.upitem[data-uid="' + x.uid + '"]');
      if (!el) return;
      var pct = Math.round((x.pct || 0) * 100);
      el.className = 'upitem is-' + x.status;
      var bar = el.querySelector('.u-bar i');
      if (bar) bar.style.width = pct + '%';
      var st = el.querySelector('.u-state');
      if (st) st.textContent = {
        idle: '待上传', busy: '上传中 ' + pct + '%',
        ok: '已入库', dup: '重复，已跳过', err: (x.msg || '失败')
      }[x.status] || '';
    }

    // 单文件上传：一个失败不影响其他，返回 {id} / {duplicate} / 抛错
    function uploadOne(x) {
      return new Promise(function (resolve, reject) {
        var fd = new FormData();
        fd.append('files', x.f);
        // 归入专题改成下拉选择，传的是 family_id（而不是自由文本）。
        // 这样普通用户只能选已有专题，不会因为随手填个名字就冒出垃圾专题。
        var sel = $('#upFamily');
        if (sel && sel.value) fd.append('family_id', sel.value);
        fd.append('batch', $('#upBatch').value.trim());
        fd.append('tags', $('#upTags').value.trim());
        var xhr = new XMLHttpRequest();
        xhr.open('POST', PREFIX + '/api/upload');
        xhr.timeout = 600000;
        xhr.upload.onprogress = function (e) {
          if (e.lengthComputable) { x.pct = e.loaded / e.total; setRow(x); }
        };
        xhr.onload = function () {
          if (xhr.status < 200 || xhr.status >= 300) {
            return reject(new Error('服务器 ' + xhr.status));
          }
          try {
            var j = JSON.parse(xhr.responseText);
            var r = (j.data && j.data.files && j.data.files[0]) || {};
            if (r.error) return reject(new Error(String(r.error).slice(0, 40)));
            if (!r.id) return reject(new Error('返回异常'));
            resolve(r);
          } catch (e) { reject(new Error('返回异常')); }
        };
        xhr.onerror = function () { reject(new Error('网络中断')); };
        xhr.ontimeout = function () { reject(new Error('超时')); };
        xhr.send(fd);
      });
    }

    $('#btnDoUpload').addEventListener('click', async function () {
      if (!state.files.length || uploading) return;
      uploading = true;
      var btn = $('#btnDoUpload');
      btn.disabled = true; btn.textContent = '上传中…';

      var ok = 0, dup = 0, fail = 0;
      // 逐个上传：iOS 上并发多个大文件容易整批崩，且能逐条报告失败原因
      for (var i = 0; i < state.files.length; i++) {
        var x = state.files[i];
        if (x.status === 'ok' || x.status === 'dup') continue;
        if (!x.f.size) {  // 空文件不再发送，避免拖垮整批
          x.status = 'err'; x.msg = '空文件，先到「文件」App 下载';
          fail++; setRow(x); continue;
        }
        x.status = 'busy'; x.pct = 0; setRow(x);
        try {
          var r = await uploadOne(x);
          if (r.duplicate) {
            x.status = 'dup'; dup++;
          } else {
            x.status = 'ok'; ok++;
            x.docId = r.id;      // 留着做解析进度跟踪
          }
        } catch (e) {
          x.status = 'err'; x.msg = e.message || '失败'; fail++;
        }
        setRow(x);
      }

      uploading = false;
      btn.textContent = '开始入库'; btn.disabled = false;

      var parts = [];
      if (ok) parts.push('已入库 ' + ok + ' 个');
      if (dup) parts.push('跳过重复 ' + dup + ' 个');
      if (fail) parts.push('失败 ' + fail + ' 个');
      toast(parts.join('，') || '没有可上传的文件');

      // 已入库的 id 留着做解析进度跟踪
      var newIds = state.files.filter(function (x) { return x.status === 'ok' && x.docId; })
        .map(function (x) { return x.docId; });

      // 成功的清掉，失败的留在列表里方便重试
      state.files = state.files.filter(function (x) {
        return x.status === 'err';
      });
      renderUpList();
      if (!fail) {
        $('#upFamily').value = ''; $('#upBatch').value = ''; $('#upTags').value = '';
        sheet.hidden = true;
      }
      if (ok || dup) setTimeout(function () { loadFacets(); refresh(); }, 600);

      // 上传完只是「文件进了库」，还要解析才能读。
      // 队列只有 2 个线程，一次传 20 份要排很久 —— 不显示进度的话，
      // 用户回头点开会发现还在解析，不知道要等多久、也不知道有没有失败。
      if (newIds.length) trackParse(newIds);
    });

    renderUpList();
  }

  // ---------- 解析进度跟踪 ----------
  // 上传成功的文档逐个查状态，直到全部 ready/failed。
  // 显示成一个浮在底部的细条，不挡操作；全部完成自动消失。
  var parseTimer = null;

  function trackParse(ids) {
    var pending = ids.slice();
    var total = ids.length;
    var failed = [];
    var done = 0;
    var started = Date.now();

    var el = document.getElementById('parseBar');
    if (!el) {
      el = document.createElement('div');
      el.id = 'parseBar';
      el.className = 'parsebar';
      document.body.appendChild(el);
    }
    el.hidden = false;

    function paint() {
      var left = pending.length;
      var pct = total ? Math.round(done / total * 100) : 100;
      if (!left) {
        el.innerHTML = failed.length
          ? '<span class="pb-text">' + done + ' 份就绪，' + failed.length +
            ' 份解析失败</span><button class="pb-x" aria-label="关闭">×</button>'
          : '<span class="pb-text">' + total + ' 份已就绪</span>' +
            '<button class="pb-x" aria-label="关闭">×</button>';
        el.classList.add('is-done');
        var x = el.querySelector('.pb-x');
        if (x) x.addEventListener('click', function () { el.hidden = true; });
        // 失败的要让用户能立刻看到原因
        if (failed.length) {
          el.querySelector('.pb-text').title = failed.join('\n');
        }
        setTimeout(function () { el.hidden = true; }, failed.length ? 12000 : 3500);
        return;
      }
      // 超过 8 秒还没好，说明在排队（队列只有 2 线程），给个心理预期
      var waiting = Date.now() - started > 8000;
      el.innerHTML = '<span class="pb-text">解析中 ' + done + '/' + total +
        (waiting ? '（队列繁忙，稍候）' : '') + '</span>' +
        '<span class="pb-track"><i style="width:' + pct + '%"></i></span>';
    }

    function poll() {
      if (!pending.length) { paint(); return; }
      // 一次最多查 50 个，多了分批（避免 URL 过长）
      var batch = pending.slice(0, 50);
      api('/doc-status?ids=' + batch.join(',')).then(function (d) {
        var items = (d && d.items) || [];
        items.forEach(function (it) {
          if (!it.done) return;
          var i = pending.indexOf(it.id);
          if (i >= 0) pending.splice(i, 1);
          done++;
          if (it.status === 'failed') {
            failed.push((it.title || it.id) + '：' + (it.error || '解析失败'));
          }
        });
        paint();
        if (pending.length) {
          parseTimer = setTimeout(poll, 2500);
        }
      }).catch(function () {
        // 网络抖动不该让进度条卡住：退避后重试，连续失败才放弃
        parseTimer = setTimeout(poll, 6000);
      });
    }

    paint();
    poll();
  }

  // ---------- 文档详情（重要信息在前，其余折叠）----------
  function openDoc(id) {
    var sheet = $('#docSheet');
    sheet.hidden = false;
    $('#docSheetBody').innerHTML = '<div class="detail"><p class="loadline">加载中…</p></div>';
    api('/doc/' + id).then(renderDetail);
  }
  function closeDoc() { $('#docSheet').hidden = true; }

  function loadVersions(docId) {
    var box = $('#dVer');
    if (!box) return;
    api('/doc/' + docId + '/versions').then(function (d) {
      var items = d.items || [];
      if (!items.length) { box.innerHTML = ''; return; }
      box.innerHTML =
        '<p class="d-label" style="margin-top:18px">历史版本 ' + items.length +
          ' 个<span class="d-ver-hint">最多保留 ' + d.keep + ' 个</span></p>' +
        items.map(function (v) {
          return '<div class="d-ver-row">' +
            '<span class="dv-time">' + esc(fmtDate(v.created_at)) + '</span>' +
            '<span class="dv-size">' + fmtSize(v.size) + ' · ' + (v.page_count || 0) + ' 页</span>' +
            '<span class="dv-note">' + esc(v.note || '') + '</span>' +
            '<button class="btn ghost sm" data-vres="' + esc(v.id) + '">回滚</button>' +
            '</div>';
        }).join('');
      $$('[data-vres]', box).forEach(function (b) {
        b.addEventListener('click', function () {
          if (!confirm('回滚到这个版本？\n当前内容会先自动归档，回滚后需要重新解析。')) return;
          post('/doc/' + docId + '/versions/' + b.getAttribute('data-vres') + '/restore', {})
            .then(function () {
              toast('已回滚，正在重新解析');
              closeDoc();
              setTimeout(function () { loadFacets(); refresh(); }, 1500);
            }).catch(function (e) { toast(e.message); });
        });
      });
    }).catch(function () { box.innerHTML = ''; });
  }

  // 替换内容：保留 id / 归属 / 合集 / 进度 / 分享，只换文件。
  // 「删了重传」会换 id，合集成员、阅读进度、分享链接全断。
  function replaceDoc(docId, file) {
    var fd = new FormData();
    fd.append('files', file);
    toast('正在替换…');
    fetch(PREFIX + '/api/doc/' + docId + '/replace', {
      method: 'POST', body: fd, credentials: 'same-origin'
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (j.code !== 0) throw new Error(j.msg || '替换失败');
      toast('已替换，旧版已归档');
      closeDoc();
      setTimeout(function () { loadFacets(); refresh(); }, 1500);
    }).catch(function (e) { toast(e.message || '替换失败'); });
  }

  function renderDetail(d) {
    state.detailDoc = d;
    var cover = d.thumb
      ? '<img src="' + PREFIX + '/api/doc/' + d.id + '/thumb" alt="">'
      : '<span class="doc-glyph">' + esc(kindLabel(d.kind)) + '</span>';

    var facts = [];
    if (d.page_count) facts.push(d.page_count + ' 页');
    facts.push(fmtSize(d.size));
    if (d.char_count) facts.push(d.char_count.toLocaleString() + ' 字');
    facts.push(fmtDate(d.created_at));
    if (d.status !== 'ready') facts.push(d.status === 'failed' ? '解析失败' : '解析中…');

    var preview = '';
    if (d.blocks && d.blocks.length) {
      var txt = d.blocks.filter(function (b) { return b.text; }).slice(0, 30)
        .map(function (b) { return b.text; }).join('\n');
      preview = '<div class="d-text"><p class="d-label">内容预览</p><div class="d-preview">' +
        esc(txt.slice(0, 900)) + '</div></div>';
    } else if (d.status === 'failed') {
      preview = '<div class="d-text"><p class="d-label">解析失败</p><div class="d-preview d-err">' +
        esc(d.error || '未知错误') + '</div></div>';
    }

    var sibs = (d.siblings || []).map(function (s, i) {
      return '<button class="sib" data-doc="' + s.id + '"><span class="sib-n">' + (i + 1) + '</span>' +
        '<span class="sib-t">' + esc(s.title) + '</span></button>';
    }).join('');

    // 「专题」不再是自由文本框 —— 只能从已有专题里选，或选择未归类。
    //
    // 原来这里是一个 input，随便敲什么名字都能存进 docs.family。
    // 专题实体化之后那么干会造出孤儿（文档的 family 叫 X，但没有专题叫 X），
    // 在专题页与侧栏都看不到。下拉从源头上就选不到不存在的专题。
    var famOpts = ['<option value="">未归类</option>'];
    var curFid = d.family_id || '';
    var famList = (state.topicList && state.topicList.length)
      ? state.topicList
      : ((state.facets && state.facets.families) || []).filter(function (x) { return x.id; });
    var matched = false;
    famList.forEach(function (f) {
      var sel = f.id === curFid ? ' selected' : '';
      if (sel) matched = true;
      famOpts.push('<option value="' + esc(f.id) + '"' + sel + '>' +
        esc(f.name || f.key) + '</option>');
    });
    // 老数据兜底：文档有 family 名字但查不到对应实体（回填前的过渡态），
    // 先把它显示出来、标成「待整理」，不让用户以为它被凭空改了
    if (!matched && d.family) {
      famOpts.splice(1, 0, '<option value="" selected>' + esc(d.family) +
        '（待整理）</option>');
    }
    var famSelect = '<div class="d-field"><label>专题</label>' +
      '<select id="d_family">' + famOpts.join('') + '</select></div>';

    var html = '<div class="sheet-head"><h2>文档详情</h2>' +
      '<button class="iconbtn" data-docclose="1" aria-label="关闭">' +
      '<svg width="18" height="18" aria-hidden="true"><use href="#i-x"/></svg></button></div>' +
      '<div class="detail">' +
      '<div class="d-head"><div class="d-cover">' + cover + '</div>' +
      '<div class="d-titlewrap"><div class="d-title">' + esc(dt(d)) + '</div>' +
      '<div class="d-facts">' + facts.map(function (x) { return '<span>' + esc(x) + '</span>'; }).join('') + '</div>' +
      '<div class="d-actions">' +
      '<a class="icon-btn primary" href="' + PREFIX + '/r/' + d.id + readerQuery(d.id) + '" title="阅读 / Read" aria-label="阅读">' +
      '<svg width="18" height="18" aria-hidden="true"><use href="#i-read"/></svg></a>' +
      '<a class="icon-btn" href="' + PREFIX + '/api/doc/' + d.id + '/download" title="下载 / Download" aria-label="下载">' +
      '<svg width="18" height="18" aria-hidden="true"><use href="#i-download"/></svg></a>' +
      '<button class="icon-btn" data-addcoll="' + d.id + '" title="收藏 / Save" aria-label="收藏">' +
      '<svg width="18" height="18" aria-hidden="true"><use href="#i-bookmark"/></svg></button>' +
      '<button class="icon-btn" data-share="' + d.id + '" title="分享 / Share" aria-label="分享">' +
      '<svg width="18" height="18" aria-hidden="true"><use href="#i-share"/></svg></button>' +
      '</div></div></div>' +
      preview +
      '<details class="d-more"><summary>更多信息与设置</summary>' +
      '<div class="d-grid">' +
      field('标题', 'title', d.title) +
      field('批次', 'batch', d.batch) +
      field('编号', 'doc_no', d.doc_no) +
      field('年份', 'year', d.year) +
      field('发布方', 'publisher', d.publisher) +
      '</div>' +
      famSelect +
      '<div class="d-field"><label>标签（逗号分隔）</label>' +
      '<input id="dTags" value="' + esc((d.tags || []).join(', ')) + '"></div>' +
      (sibs ? '<p class="d-label" style="margin-top:18px">同专题 ' + (d.siblings.length + 1) + ' 份</p>' + sibs : '') +
      '<div class="d-ver" id="dVer"></div>' +
      '<div class="d-more-actions">' +
      '<button class="btn primary sm" id="dSave">保存</button>' +
      '<button class="icon-btn" id="dReplace" title="替换文件（保留阅读进度与分享）" aria-label="替换文件">' +
      '<svg width="17" height="17" aria-hidden="true"><use href="#i-upload"/></svg></button>' +
      '<input type="file" id="dReplaceFile" hidden>' +
      '<button class="icon-btn" id="dReparse" title="重新解析 / Reparse" aria-label="重新解析">' +
      '<svg width="17" height="17" aria-hidden="true"><use href="#i-refresh"/></svg></button>' +
      '<button class="icon-btn danger" id="dDelete" title="删除 / Delete" aria-label="删除">' +
      '<svg width="17" height="17" aria-hidden="true"><use href="#i-trash"/></svg></button>' +
      '</div></details></div>';

    $('#docSheetBody').innerHTML = html;
    $('#docSheetBody').scrollTop = 0;

    $('[data-docclose]').addEventListener('click', closeDoc);
    loadVersions(d.id);
    $('#dSave').addEventListener('click', function () {
      var payload = {};
      ['title', 'batch', 'doc_no', 'year', 'publisher'].forEach(function (f) {
        var el = $('#d_' + f);
        if (el) payload[f] = el.value.trim();
      });
      var famEl = $('#d_family');
      if (famEl) payload.family_id = famEl.value;
      payload.tags = $('#dTags').value;
      post('/doc/' + d.id + '/update', payload).then(function () {
        toast('已保存'); loadFacets(); closeDoc(); refresh();
      });
    });
    $('#dReplace').addEventListener('click', function () { $('#dReplaceFile').click(); });
    $('#dReplaceFile').addEventListener('change', function (e) {
      var f = e.target.files && e.target.files[0];
      if (!f) return;
      if (!confirm('用《' + f.name + '》替换当前内容？\n当前版本会自动归档，可随时回滚。')) return;
      replaceDoc(d.id, f);
    });
    $('#dReparse').addEventListener('click', function () {
      post('/doc/' + d.id + '/reparse', {}).then(function () { toast('已重新排队解析'); });
    });
    $('#dDelete').addEventListener('click', function () {
      if (!confirm('将《' + d.title + '》移入回收站？\n30 天内可在「系统管理 · 回收站」恢复。')) return;
      del('/doc/' + d.id).then(function () {
        toast('已移入回收站'); closeDoc(); loadFacets(); refresh();
      });
    });
    var addBtn = $('[data-addcoll]');
    if (addBtn) addBtn.addEventListener('click', function () { promptAddToCollection(d.id); });
    var shBtn = $('[data-share]');
    if (shBtn) shBtn.addEventListener('click', function () { openShare(d); });
  }

  // ---------- 分享 ----------
  function openShare(d) {
    var wrap = document.createElement('div');
    wrap.className = 'share-modal';
    wrap.innerHTML =
      '<div class="share-box">' +
      '<div class="share-box-head"><h3>分享「' + esc(dt(d)) + '」</h3>' +
      '<button class="iconbtn" data-shareclose="1" aria-label="关闭">×</button></div>' +
      '<div class="share-form">' +
      '<label>有效期<select id="shDays">' +
      '<option value="0">永久有效</option>' +
      '<option value="1">1 天</option>' +
      '<option value="7" selected>7 天</option>' +
      '<option value="30">30 天</option>' +
      '</select></label>' +
      '<label>提取密码<input id="shPw" placeholder="留空则无需密码" autocomplete="new-password"></label>' +
      '<label>下载次数上限<input id="shMax" type="number" min="0" placeholder="0 = 不限" value="0"></label>' +
      '<label>备注<input id="shNote" placeholder="可选，如「给张三的课件」"></label>' +
      '</div>' +
      '<div class="share-actions">' +
      '<button class="btn primary sm" id="shCreate">生成链接</button>' +
      '<button class="btn ghost sm" id="shClose2">关闭</button>' +
      '</div>' +
      '<div class="share-result" id="shResult"></div>' +
      '<div class="share-existing" id="shExisting"></div>' +
      '</div>';
    document.body.appendChild(wrap);

    function close() {
      wrap.remove();
    }
    wrap.addEventListener('click', function (e) {
      if (e.target === wrap) close();
    });
    $('[data-shareclose]').addEventListener('click', close);
    $('#shClose2').addEventListener('click', close);

    loadExistingShares(d.id);

    $('#shCreate').addEventListener('click', function () {
      var btn = this;
      btn.disabled = true; btn.textContent = '生成中…';
      post('/doc/' + d.id + '/share', {
        days: parseInt($('#shDays').value, 10) || 0,
        password: $('#shPw').value.trim(),
        max_downloads: parseInt($('#shMax').value, 10) || 0,
        note: $('#shNote').value.trim(),
      }).then(function (r) {
        btn.disabled = false; btn.textContent = '生成链接';
        showShareLink(r, $('#shPw').value.trim());
        loadExistingShares(d.id);
        toast('分享链接已生成');
      }).catch(function (e) {
        btn.disabled = false; btn.textContent = '生成链接';
        toast('生成失败：' + e.message);
      });
    });

    function showShareLink(r, pw) {
      var url = location.origin + PREFIX + '/s/' + r.token;
      var extra = [];
      if (pw) extra.push('密码：' + pw);
      if (r.expires_at) extra.push('有效期至 ' + r.expires_at.slice(0, 10));
      else extra.push('永久有效');
      $('#shResult').innerHTML =
        '<div class="share-linkbox">' +
        '<p class="d-label">分享链接</p>' +
        '<div class="share-linkrow"><input id="shUrl" readonly value="' + esc(url) + '">' +
        '<button class="btn primary sm" id="shCopy">复制</button></div>' +
        (extra.length ? '<p class="share-extra">' + esc(extra.join(' · ')) + '</p>' : '') +
        '</div>';
      $('#shCopy').addEventListener('click', function () {
        var inp = $('#shUrl');
        inp.select(); inp.setSelectionRange(0, 99999);
        var ok = false;
        try { ok = document.execCommand('copy'); } catch (e) {}
        if (!ok && navigator.clipboard) {
          navigator.clipboard.writeText(url).then(function () { toast('已复制'); });
        } else {
          toast(ok ? '已复制' : '请手动复制');
        }
      });
    }

    function loadExistingShares(docId) {
      api('/doc/' + docId + '/shares').then(function (r) {
        var items = r.items || [];
        if (!items.length) {
          $('#shExisting').innerHTML = '';
          return;
        }
        $('#shExisting').innerHTML =
          '<p class="d-label" style="margin-top:16px">已生成的分享</p>' +
          items.map(function (x) {
            var state = x.expired ? '已过期'
              : (x.max_downloads && x.downloads >= x.max_downloads ? '次数用完' : '有效');
            var exp = x.permanent ? '永久' : (x.expires_at || '').slice(0, 10);
            return '<div class="share-item' + (x.expired ? ' dead' : '') + '">' +
              '<span class="si-token">' + esc(x.token) + '</span>' +
              '<span class="si-meta">' + esc(exp) + (x.has_password ? ' · 密码' : '') +
              ' · ' + x.downloads + '/' + (x.max_downloads || '∞') +
              ' · ' + state + '</span>' +
              '<button class="icon-btn sm" data-sharecopy="' + esc(x.token) + '" title="复制链接 / Copy">' +
              '<svg width="15" height="15" aria-hidden="true"><use href="#i-share"/></svg></button>' +
              '<button class="icon-btn sm danger" data-sharerevoke="' + x.id + '" title="撤销 / Revoke">' +
              '<svg width="15" height="15" aria-hidden="true"><use href="#i-trash"/></svg></button>' +
              '</div>';
          }).join('');
        $$('[data-sharecopy]', $('#shExisting')).forEach(function (b) {
          b.addEventListener('click', function () {
            var t = b.getAttribute('data-sharecopy');
            var u = location.origin + PREFIX + '/s/' + t;
            try { navigator.clipboard.writeText(u); } catch (e) {}
            toast('已复制链接');
          });
        });
        $$('[data-sharerevoke]', $('#shExisting')).forEach(function (b) {
          b.addEventListener('click', function () {
            if (!confirm('撤销这个分享链接？')) return;
            del('/shares/' + b.getAttribute('data-sharerevoke')).then(function () {
              toast('已撤销');
              loadExistingShares(docId);
            });
          });
        });
      }).catch(function () {});
    }
  }

  function field(label, key, val) {
    return '<div class="d-field"><label>' + esc(label) + '</label>' +
      '<input id="d_' + key + '" value="' + esc(val || '') + '"></div>';
  }

  function readerQuery(docId) {
    var pages = state.hitPages[docId];
    var qs = [];
    if (state.q) qs.push('q=' + encodeURIComponent(state.q));
    if (pages && pages.length) qs.push('page=' + pages[0]);
    return qs.length ? '?' + qs.join('&') : '';
  }

  // 收藏到合集：勾选式面板（原先让人「输入序号」，手机上还得调键盘，很难用）
  function promptAddToCollection(docId) {
    var d = state.detailDoc || {};
    var already = (d.collections || []);
    var picked = {};
    already.forEach(function (id) { picked[id] = true; });

    var wrap = document.createElement('div');
    wrap.className = 'coll-modal';
    wrap.innerHTML =
      '<div class="coll-box">' +
        '<div class="coll-head"><h3>收藏到合集</h3>' +
        '<button class="iconbtn" data-collclose="1" aria-label="关闭">' +
        '<svg width="17" height="17" aria-hidden="true"><use href="#i-x"/></svg></button></div>' +
        '<p class="coll-sub">可多选；已在的合集已勾上，取消勾选即移出</p>' +
        '<div class="coll-list" id="collList"></div>' +
        '<div class="coll-new">' +
          '<input id="collNewName" placeholder="新建合集…" maxlength="40">' +
          '<button id="collNewBtn" disabled>创建</button>' +
        '</div>' +
        '<div class="d-more-actions" style="margin-top:14px">' +
          '<button class="btn primary sm" id="collSave" style="flex:1">保存</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(wrap);

    function renderList() {
      var box = $('#collList', wrap);
      if (!state.collections.length) {
        box.innerHTML = '<p class="coll-empty">还没有合集，在下面新建一个吧</p>';
        return;
      }
      box.innerHTML = state.collections.map(function (c) {
        var on = !!picked[c.id];
        return '<button class="coll-row' + (on ? ' on' : '') + '" data-cid="' + c.id + '">' +
          '<span class="coll-check">✓</span>' +
          '<span class="coll-name">' + esc(c.name) + '</span>' +
          '<span class="coll-n">' + ((c.docs || []).length) + '</span></button>';
      }).join('');
    }
    renderList();

    function close() {
      if (wrap.parentNode) document.body.removeChild(wrap);
    }

    wrap.addEventListener('click', function (e) {
      if (e.target === wrap) return close();
      if (e.target.closest('[data-collclose]')) return close();
      var row = e.target.closest('[data-cid]');
      if (row) {
        var cid = row.getAttribute('data-cid');
        picked[cid] = !picked[cid];
        row.classList.toggle('on', picked[cid]);
      }
    });

    var inp = $('#collNewName', wrap);
    var newBtn = $('#collNewBtn', wrap);
    inp.addEventListener('input', function () { newBtn.disabled = !inp.value.trim(); });
    inp.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && inp.value.trim()) newBtn.click();
    });
    newBtn.addEventListener('click', function () {
      var name = inp.value.trim();
      if (!name) return;
      newBtn.disabled = true;
      post('/collections', { name: name }).then(function (r) {
        // 新建后直接勾上，等「保存」一起提交，避免中途产生半成品状态
        return loadCollections().then(function () {
          picked[r.id] = true;
          inp.value = '';
          renderList();
        });
      }).catch(function (e) { toast('创建失败：' + e.message); })
        .then(function () { newBtn.disabled = !inp.value.trim(); });
    });

    $('#collSave', wrap).addEventListener('click', function () {
      var btn = this;
      btn.disabled = true;
      var jobs = [];
      state.collections.forEach(function (c) {
        var want = !!picked[c.id];
        var has = already.indexOf(c.id) >= 0;
        if (want && !has) {
          jobs.push(post('/collections/' + c.id + '/docs', { doc_id: docId }));
        } else if (!want && has) {
          jobs.push(del('/collections/' + c.id + '/docs/' + docId));
        }
      });
      if (!jobs.length) { close(); return; }
      Promise.all(jobs).then(function () {
        toast('已保存');
        close();
        loadCollections();
      }).catch(function (e) {
        toast('保存失败：' + e.message);
        btn.disabled = false;
      });
    });
  }

  // ---------- 当前用户 / 权限 ----------
  // 后端在 /api/auth/state 里给出用户与有效权限；前端据此隐藏无权使用的入口。
  // 注意：这层只是「不显示」，真正的拦截在服务端，别把前端当权限边界。
  var me = null;

  function can(perm) {
    return !!(me && me.perms && me.perms.indexOf(perm) >= 0);
  }

  function loadMe() {
    return api('/auth/state').then(function (r) {
      me = r.user || null;
      applyMe();
      return me;
    }).catch(function () { return null; });
  }

  function applyMe() {
    // 入口按能力显隐
    var up = $('#btnUpload');
    if (up) setHidden(up, !can('upload'));
    var ag = $('#btnAgent');
    if (ag) setHidden(ag, !can('view'));
    var adm = $('#btnAdmin');
    if (adm) setHidden(adm, !can('manage'));
    // 拖拽上传也要跟着关掉
    if (!can('upload')) document.body.classList.add('no-upload');
    else document.body.classList.remove('no-upload');
  }

  // ---------- 账号设置 ----------
  //
  // 密码字段不写在 HTML 里，而是打开抽屉时才注入。
  // 原因：Chrome 的密码管理器看到 type="password"（哪怕整块 hidden）
  // 就把页面当登录页，把保存的用户名自动填进页面上第一个文本输入框
  // —— 也就是侧栏的「查找专题」，用户一进首页就发现框里有自己的账号名。
  // autocomplete="new-password" 也挡不住（实测），只能让字段首屏不存在。
  var ACCT_PW_HTML =
    '<h3 class="acct-h3">修改密码</h3>' +
    '<label class="acct-field"><span>当前密码</span>' +
      '<input type="password" id="acctOld" autocomplete="current-password" placeholder="当前密码"></label>' +
    '<label class="acct-field"><span>新密码</span>' +
      '<input type="password" id="acctNew" autocomplete="new-password" placeholder="至少 6 位"></label>' +
    '<label class="acct-field"><span>确认新密码</span>' +
      '<input type="password" id="acctNew2" autocomplete="new-password" placeholder="再输入一次"></label>' +
    '<p class="acct-err" id="acctErr"></p>' +
    '<button class="btn primary" id="btnPwSave">保存新密码</button>';

  // 账号设置已经搬到 /me/account 页面（renderMeAccount 用上面的 ACCT_PW_HTML）。
  // 这里不再有抽屉 —— 抽屉的问题是要点开才知道里面有什么，
  // 而且手机上是盖在页面上的第三层。

  // ---------- 事件 ----------
  function bind() {
    var timer = null;
    var q = $('#q');
    q.addEventListener('input', function () {
      state.q = q.value.trim();
      $('#qclear').hidden = !state.q;
      clearTimeout(timer);
      timer = setTimeout(function () {
        if (state.q || state.kind || state.family || state.batch || state.year || state.tag) doSearch();
        else loadHome();
      }, 260);
    });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { clearTimeout(timer); doSearch(); }
    });
    $('#qclear').addEventListener('click', function () {
      q.value = ''; state.q = ''; $('#qclear').hidden = true; loadHome();
    });
    document.addEventListener('keydown', function (e) {
      var ae = document.activeElement || {};
      var typing = /INPUT|TEXTAREA|SELECT/.test(ae.tagName || '') || ae.isContentEditable;
      if (typing) return;
      // 有抽屉/弹层打开时不抢键
      if (!$('#docSheet').hidden || !$('#uploadSheet').hidden) return;

      if (e.key === '/') { e.preventDefault(); q.focus(); return; }

      // 仅桌面端启用文档导航
      if (!window.matchMedia('(min-width: 861px)').matches) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === 'j') { e.preventDefault(); moveCursor(1); return; }
      if (e.key === 'k') { e.preventDefault(); moveCursor(-1); return; }
      if (e.key === 'Enter') {
        var it = cursorItem();
        if (!it) return;
        var a = it.querySelector('[data-read]');
        if (a) { e.preventDefault(); saveScrollPos(); location.href = a.getAttribute('href'); }
        return;
      }
      if (e.key === ' ') {
        var it2 = cursorItem();
        if (!it2) return;
        var m = it2.querySelector('[data-doc]');
        if (m) { e.preventDefault(); openDoc(m.getAttribute('data-doc')); }
        return;
      }
    });

    $('#kindnav').addEventListener('click', function (e) {
      var b = e.target.closest('[data-kind]');
      if (!b) return;
      state.kind = b.getAttribute('data-kind');
      state.family = '';
      renderSidebar(); doSearch(); closeSidebar();
    });

    // ---- 专题 ----
    // 侧栏「专题」标题不是一个可点的导航项（它下面就是专题列表），
    // 所以总览入口放在侧栏底部的「专题总览」——见 index.html 里的 #btnTopics
    var btnTopics = $('#btnTopics');
    if (btnTopics) btnTopics.addEventListener('click', function () {
      closeSidebar();
      history.replaceState(null, '', PREFIX + '/');
      showTopics();
    });
    var btnNewFam = $('#btnNewFam');
    if (btnNewFam) btnNewFam.addEventListener('click', function () { openFamEditor(null); });
    var btnTBack = $('#btnTopicBack');
    if (btnTBack) btnTBack.addEventListener('click', function () {
      state.topicId = '';
      topicMonth = '';
      history.replaceState(null, '', PREFIX + '/');
      document.title = '全文档 · 课件与文档库';
      showTopics();
    });
    var btnTEdit = $('#btnTopicEdit');
    if (btnTEdit) btnTEdit.addEventListener('click', function () { openFamEditor(state.topicFamily); });
    var btnTShare = $('#btnTopicShare');
    if (btnTShare) btnTShare.addEventListener('click', function () {
      if (!state.topicFamily) return;
      openFamShare(state.topicFamily);
    });

    var tb = document.body;
    tb.addEventListener('click', function (e) {
      var row = e.target.closest('[data-topic]');
      if (row) {
        topicMonth = '';
        // 专题内默认按时间正序（第01讲 → 第02讲），而不是首页那种最新优先。
        // 首页是「最近发生了什么」，专题是「这门课的内容顺序」，
        // 两者语义相反，用同一个排序会让讲义倒着排。
        topicSort = 'old';
        var id = row.getAttribute('data-topic');
        history.replaceState(null, '', PREFIX + '/?topic=' + id);
        showTopic(id);
        return;
      }
      var mb = e.target.closest('[data-tmonth]');
      if (mb) {
        topicMonth = mb.getAttribute('data-tmonth') || '';
        showTopic(state.topicId);
      }
      var more = e.target.closest('[data-topicmore]');
      if (more) { moreTopic(more); return; }
    });
    $('#collist').addEventListener('click', function (e) {
      var d = e.target.closest('[data-coll-del]');
      if (d) {
        e.stopPropagation();
        if (!confirm('删除该合集？（不会删除文档）')) return;
        del('/collections/' + d.getAttribute('data-coll-del')).then(function () { loadCollections(); });
        return;
      }
      var b = e.target.closest('[data-coll]');
      if (b) {
        // 手机端侧栏是抽屉：先收起再渲染，否则抽屉会盖住刚加载出来的列表
        closeSidebar();
        showCollection(b.getAttribute('data-coll'));
      }
    });
    $('#btnNewColl').addEventListener('click', function () {
      askText({ title: '新建合集', label: '合集名称', ok: '创建',
        placeholder: '如：2026 年课件', required: '请输入合集名称' })
        .then(function (name) {
          if (!name) return;
          post('/collections', { name: name }).then(function () {
            loadCollections(); toast('合集已创建');
          });
        });
    });

    // ---- 我的 ----
    // 走真实导航（不是 history.replaceState）：
    // 这样刷新后还停在 /me，浏览器后退也正常。
    var bme = $('#btnMe');
    if (bme) bme.addEventListener('click', function () {
      closeSidebar();
      location.href = PREFIX + '/me';
    });
    var claimBtn = $('#btnClaimOrphan');
    if (claimBtn) claimBtn.addEventListener('click', doClaimOrphans);

    var modeSeg = $('#modeSeg');
    if (modeSeg) modeSeg.addEventListener('click', function (e) {
      var b = e.target.closest('[data-mode]');
      if (!b) return;
      state.mode = b.getAttribute('data-mode');
      $$('#modeSeg button').forEach(function (x) { x.classList.toggle('on', x === b); });
      doSearch(false);
    });
    // 分组方式 / 排序：下拉（原来是分段按钮，8 个控件把工具条挤满）
    var groupSel = $('#groupSel');
    if (groupSel) groupSel.addEventListener('change', function () {
      state.group = groupSel.value;
      doSearch(false);
    });
    var sortSel = $('#sortSel');
    if (sortSel) sortSel.addEventListener('change', function () {
      state.sort = sortSel.value;
      doSearch(false);
    });
    // ---- 筛选抽屉（手机端） ----
    function openFilter() {
      document.body.classList.add('filter-open');
      var sc = $('#filterScrim');
      if (sc) sc.hidden = false;
      updateFilterCount();
    }
    function closeFilter() {
      document.body.classList.remove('filter-open');
      var sc = $('#filterScrim');
      if (sc) sc.hidden = true;
    }
    function updateFilterCount() {
      var btn = $('#fpApply');
      if (!btn) return;
      var m = /^(\d+)/.exec(($('#listMeta') || {}).textContent || '');
      btn.textContent = m ? ('查看 ' + m[1] + ' 份') : '查看结果';
    }
    var btnFilter = $('#btnFilter');
    if (btnFilter) btnFilter.addEventListener('click', function (e) {
      e.stopPropagation();
      openFilter();
    });
    var fpClose = $('#fpClose');
    if (fpClose) fpClose.addEventListener('click', closeFilter);
    var fpApply = $('#fpApply');
    if (fpApply) fpApply.addEventListener('click', closeFilter);
    var fpReset = $('#fpReset');
    if (fpReset) fpReset.addEventListener('click', function () {
      state.mode = 'exact'; state.group = 'family'; state.sort = 'new';
      $$('#modeSeg button').forEach(function (x) {
        x.classList.toggle('on', x.getAttribute('data-mode') === 'exact');
      });
      var gs = $('#groupSel'); if (gs) gs.value = 'family';
      var ss2 = $('#sortSel'); if (ss2) ss2.value = 'new';
      doSearch(false);
      updateFilterCount();
    });
    var fscrim = $('#filterScrim');
    if (fscrim) fscrim.addEventListener('click', closeFilter);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && document.body.classList.contains('filter-open')) closeFilter();
    });

    // ---- 视图密度切换（卡片 / 列表） ----
    // ---- 侧栏瘦身 ----
    var btnSlim = $('#btnSlim');
    if (btnSlim) btnSlim.addEventListener('click', function () {
      var on = !document.body.classList.contains('slim-side');
      try { localStorage.setItem('ad-slim', on ? '1' : '0'); } catch (e) {}
      applySlim(on);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key !== '[') return;
      if (/INPUT|TEXTAREA|SELECT/.test((document.activeElement || {}).tagName || '')) return;
      if (!window.matchMedia('(min-width: 821px)').matches) return;
      e.preventDefault();
      var on = !document.body.classList.contains('slim-side');
      try { localStorage.setItem('ad-slim', on ? '1' : '0'); } catch (e) {}
      applySlim(on);
    });

    var btnView = $('#btnView');
    if (btnView) btnView.addEventListener('click', function () {
      state.density = state.density === 'list' ? 'card' : 'list';
      try { localStorage.setItem('ad-density', state.density); } catch (e) {}
      applyDensity();
      refresh();   // 卡片与列表是两套 DOM，需重新渲染
    });

    // 月份下拉：必须用 change（click 委托拿到的是切换前的旧值）
    document.addEventListener('change', function (e) {
      var mon = e.target.closest('[data-gmonth]');
      if (!mon) return;
      switchMonth(Number(mon.getAttribute('data-gmonth')), mon.value);
    });

    var famFilter = $('#famFilter');
    if (famFilter) {
      famFilter.addEventListener('input', function () {
        state.famFilter = famFilter.value;
        renderFamNav();
      });
    }

    $('#btnPick').addEventListener('click', function () {
      var on = !document.body.classList.contains('pick-mode');
      document.body.classList.toggle('pick-mode', on);
      this.classList.toggle('primary', on);
      this.title = on ? '完成 / Done' : '批量选择 / Select';
      if (!on) { state.selected = {}; syncSelection(); }
    });
    $('#filters').addEventListener('click', function (e) {
      var b = e.target.closest('[data-clear]');
      if (!b) return;
      state[b.getAttribute('data-clear')] = '';
      renderSidebar(); doSearch();
    });

    document.addEventListener('click', function (e) {
      var pick = e.target.closest('[data-pick]');
      if (pick) {
        e.preventDefault(); e.stopPropagation();
        var pid = pick.getAttribute('data-pick');
        state.selected = state.selected || {};
        state.selected[pid] = !state.selected[pid];
        syncSelection();
        return;
      }
      var doc = e.target.closest('[data-doc]');
      if (doc) {
        e.preventDefault();
        e.stopPropagation();
        openDoc(doc.getAttribute('data-doc'));
        return;
      }
      // 批量模式下点卡片本身 = 选择，而不是跳转阅读
      var readEl = e.target.closest('[data-read]');
      if (readEl && !document.body.classList.contains('pick-mode')) {
        // 即将整页跳到阅读页，先把当前滚动位置记下来，返回时还原
        saveScrollPos();
      }
      if (readEl && document.body.classList.contains('pick-mode')) {
        e.preventDefault();
        var rid = readEl.getAttribute('data-read');
        state.selected = state.selected || {};
        state.selected[rid] = !state.selected[rid];
        syncSelection();
        return;
      }
      var g = e.target.closest('[data-gkey]');
      if (g) {
        var key = g.getAttribute('data-gkey');
        if (state.group === 'family') state.family = key;
        else if (state.group === 'batch') state.batch = key;
        else if (state.group === 'kind') state.kind = key;
        else if (state.group === 'year') state.year = key;
        renderSidebar(); doSearch();
        return;
      }
      var fp = e.target.closest('[data-fam-pick]');
      if (fp) {
        pickFamily(fp.getAttribute('data-fam-pick'), fp.getAttribute('data-fam-id'));
        return;
      }
      var gm = e.target.closest('[data-gmore]');
      if (gm) {
        e.preventDefault();
        expandGroup(Number(gm.getAttribute('data-gmore')));
        return;
      }
      var fam = e.target.closest('[data-family]');
      if (fam) {
        var isOrphan = fam.getAttribute('data-orphan') === '1';
        state.family = isOrphan ? '' : fam.getAttribute('data-family');
        state.unfiled = isOrphan ? 1 : 0;
        state.kind = '';
        renderSidebar(); doSearch();
        return;
      }
      // 「其他专题 · 点开看」→ 专题总览
      var allTopics = e.target.closest('[data-topics-all]');
      if (allTopics) {
        history.replaceState(null, '', PREFIX + '/');
        showTopics();
      }
    });
    $('#docSheet').addEventListener('click', function (e) {
      if (e.target === this || e.target.classList.contains('sheet-backdrop')) closeDoc();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        closeDoc();
        $('#uploadSheet').hidden = true;
        var ag = $('#agentSheet');
        if (ag) ag.hidden = true;
        closeSidebar();
      }
    });
    var sideScrim = $('#sideScrim');
    if (sideScrim) sideScrim.addEventListener('click', closeSidebar);

    $('#btnMenu').addEventListener('click', function (e) {
      e.stopPropagation();
      if ($('#sidebar').classList.contains('open')) closeSidebar();
      else openSidebar();
    });
    $('#tabbar').addEventListener('click', function (e) {
      var b = e.target.closest('[data-act]');
      if (!b) return;
      var act = b.getAttribute('data-act');
      if (act === 'home') loadHome();
      if (act === 'search') { showView('list'); $('#q').focus(); doSearch(); }
      // 必须走 open()（上传面板的初始化入口）：它会重新拉专题列表并
      // 填充「归入专题」下拉。原来直接写 hidden=false，下拉永远停在
      // 初始那一个「未归类」选项 —— 手机上根本选不了专题。
      if (act === 'upload') {
        if (uploadSheetOpen) uploadSheetOpen();
        else $('#uploadSheet').hidden = false;
      }
      if (act === 'me') { location.href = PREFIX + '/me'; }
    });
  }

  function openSidebar() {
    $('#sidebar').classList.add('open');
    document.body.classList.add('side-drawer-open');
    var sc = $('#sideScrim');
    if (sc) sc.hidden = false;
  }
  function closeSidebar() {
    $('#sidebar').classList.remove('open');
    document.body.classList.remove('side-drawer-open');
    var sc = $('#sideScrim');
    if (sc) sc.hidden = true;
  }

  // iOS Safari 的底部悬浮工具栏会盖住 position:fixed 的底栏。
  // 用「布局视口高度 - 可视视口高度」算出被遮挡的像素，补偿给底部栏。
  function syncBottomBars() {
    var de = document.documentElement;
    var covered = 0;
    if (window.visualViewport && de.clientHeight) {
      var vv = window.visualViewport;
      covered = de.clientHeight - (vv.height + vv.offsetTop);
    }
    // 只在明显被遮挡（工具栏展开）时补偿，避免桌面端误判
    if (!(covered > 20 && covered < 130)) covered = 0;
    document.body.style.setProperty('--safe-bottom', Math.round(covered) + 'px');
  }
  var _sbTimer = null;
  function scheduleBottomSync() {
    clearTimeout(_sbTimer);
    _sbTimer = setTimeout(syncBottomBars, 80);
  }

  // iOS/Android 软键盘弹起时隐藏底部 tabbar，避免浮在键盘上挡内容
  function syncKeyboard() {
    var de = document.documentElement;
    var open = false;
    if (window.visualViewport) {
      var vv = window.visualViewport;
      // 可视高度明显小于布局高度 → 键盘占位
      open = de.clientHeight - vv.height > 140;
    }
    // 兜底：有输入框聚焦且设备是触屏
    if (!open) {
      var ae = document.activeElement;
      var typing = ae && /INPUT|TEXTAREA|SELECT/.test(ae.tagName || '');
      open = !!(typing && window.matchMedia('(max-width: 860px)').matches);
    }
    document.body.classList.toggle('keyboard-open', open);
  }
  var _kbTimer = null;
  function scheduleKeyboardSync() {
    clearTimeout(_kbTimer);
    _kbTimer = setTimeout(syncKeyboard, 100);
  }

  // ---------- 启动 ----------
  function boot() {
    initTheme();
    initUpload();
    initAgent();
    loadMe();
    bind();

    // 底栏避让 iOS 悬浮工具栏
    syncBottomBars();
    syncKeyboard();
    window.addEventListener('resize', function () {
      scheduleBottomSync();
      // 跨断点时校正瘦身状态：窄屏一律不瘦身
      if (window.matchMedia('(max-width: 860px)').matches) {
        document.body.classList.remove('slim-side');
        if (!$('#sidebar').classList.contains('open')) closeSidebar();
      } else {
        try {
          if (localStorage.getItem('ad-slim') === '1') applySlim(true);
        } catch (e) {}
      }
    }, { passive: true });
    window.addEventListener('orientationchange', scheduleBottomSync, { passive: true });
    if (window.visualViewport) {
      window.visualViewport.addEventListener('resize', scheduleBottomSync, { passive: true });
      window.visualViewport.addEventListener('scroll', scheduleBottomSync, { passive: true });
      window.visualViewport.addEventListener('resize', scheduleKeyboardSync, { passive: true });
    }
    // 输入框聚焦/失焦（含中文输入法）
    document.addEventListener('focusin', scheduleKeyboardSync, true);
    document.addEventListener('focusout', function () { setTimeout(syncKeyboard, 180); }, true);

    initGlobalDrop();

    // 侧栏瘦身：记住用户选择
    try {
      if (localStorage.getItem('ad-slim') === '1') applySlim(true);
    } catch (e) {}

    // 密度：记住用户选择；手机端首次使用默认列表（窄屏卡片密度太低）
    try {
      var savedDensity = localStorage.getItem('ad-density');
      if (savedDensity === 'card' || savedDensity === 'list') {
        state.density = savedDensity;
      } else if (window.matchMedia('(max-width: 860px)').matches) {
        state.density = 'list';
      }
    } catch (e) {}
    applyDensity();

    var sp = new URLSearchParams(location.search);
    ['q', 'kind', 'family', 'batch', 'year', 'tag', 'group', 'sort', 'mode'].forEach(function (k) {
      if (sp.get(k)) state[k] = sp.get(k);
    });
    if (sp.get('unfiled')) state.unfiled = 1;
    if (state.q) $('#q').value = state.q;
    if (state.sort) {
      var ss3 = $('#sortSel'); if (ss3) ss3.value = state.sort;
    }
    if (state.mode) {
      $$('#modeSeg button').forEach(function (x) {
        x.classList.toggle('on', x.getAttribute('data-mode') === state.mode);
      });
    }
    if (state.group) {
      var gs2 = $('#groupSel'); if (gs2) gs2.value = state.group;
    }

    // 从阅读页返回时，先取出上次的位置（读完即清，只恢复一次）
    var restore = takeScrollPos();
    if (restore && restore.groups && Object.keys(restore.groups).length) {
      // 先把各专题的展开量撑回去，页面高度还原，才能滚回原来那一屏
      state.homeShown = restore.groups;
    }

    loadFacets().then(function () {
      return loadCollections();
    }).then(function () {
      var p;
      // 路由优先级：
      //   1) /me 与 /me/<sub> —— 「我的」是真实路径，刷新任意一页都停在原地
      //      （此前一刷新就掉回书架）
      //   2) ?topic=<id> —— 专题深链（用 id 不用名字，改名后旧链接仍可用）
      //   3) 检索/筛选条件
      //   4) 返回时的合集上下文
      //   5) 默认书架
      var mr = meRoute();
      var deepTopic = new URLSearchParams(location.search).get('topic') || '';
      // 从 /me/collections 点进来：「我的」里没有合集视图，得跳回主页再看，
      // 用一次性 sessionStorage 把目标合集带过去（用完即删）。
      var openColl = '';
      try {
        openColl = sessionStorage.getItem('ad-open-coll') || '';
        if (openColl) sessionStorage.removeItem('ad-open-coll');
      } catch (e) {}
      if (mr !== null) {
        p = mr === '' ? showMeHub() : showMeSub(mr);
      } else if (openColl) {
        p = Promise.resolve(showCollection(openColl));
      } else if (deepTopic) {
        p = showTopic(deepTopic);
      } else if (state.q || state.kind || state.family || state.batch ||
          state.year || state.tag || state.unfiled) {
        p = doSearch(false);
      } else if (restore && restore.coll) {
        // 返回时还在原来那个合集里
        p = Promise.resolve(showCollection(restore.coll));
      } else {
        p = loadHome();
      }
      return Promise.resolve(p).then(function () {
        if (restore && restore.y > 0) restoreScroll(restore.y);
      });
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();