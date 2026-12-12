/* 全文档 · 前端逻辑（无框架，原生 JS） */
(function () {
  'use strict';

  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  var state = {
    q: '', kind: '', family: '', batch: '', year: '', tag: '',
    group: 'family', sort: 'new', view: 'home',
    facets: { kinds: [], families: [], batches: [], years: [], tags: [] },
    collections: [], files: [],
    hitPages: {}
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

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  var KIND_LABEL = {
    pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel',
    text: '文本', image: '图片', patent: '专利', standard: '标准',
    courseware: '课件', contract: '合同', report: '报告', manual: '手册', other: '文档'
  };
  var KIND_COLOR = {
    pdf: '#a8322a', word: '#3a5a7a', ppt: '#96702c', excel: '#3f6a52',
    text: '#7d776a', image: '#8a5a7a', patent: '#a8322a', standard: '#3a5a7a',
    courseware: '#96702c', contract: '#3f6a52', report: '#8a5a7a', manual: '#5a6a7a'
  };
  function kindLabel(k) { return KIND_LABEL[k] || (k || '文档').toUpperCase(); }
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

  // ---------- 文档卡 ----------
  function docCard(d, opts) {
    opts = opts || {};
    var cover = d.thumb
      ? '<img loading="lazy" src="' + PREFIX + '/api/doc/' + d.id + '/thumb" alt="">'
      : '<span class="doc-glyph">' + esc(kindLabel(d.kind)) + '</span>';
    var badge = d.hit_count ? '<span class="doc-badge">' + d.hit_count + ' 处</span>' : '';
    var snip = d.snippet ? '<p class="doc-snip">' + d.snippet + '</p>' : '';
    var prog = '';
    if (d.pct && d.pct > 0) {
      prog = '<div class="doc-progress" title="阅读进度 ' + d.pct + '%"><i style="width:' + Math.min(d.pct, 100) + '%"></i></div>';
    }
    var metaBits = [];
    if (d.page_count) metaBits.push(d.page_count + ' 页');
    metaBits.push(fmtSize(d.size));
    if (d.year) metaBits.push(d.year);
    if (d.doc_no) metaBits.push(d.doc_no);
    var meta = metaBits.map(function (x) { return '<span>' + esc(x) + '</span>'; }).join('<i class="dot"></i>');
    var sel = state.selected && state.selected[d.id];

    return '<div class="doc-wrap' + (sel ? ' sel' : '') + '" data-wrap="' + d.id + '">' +
      '<button class="doc-pick" data-pick="' + d.id + '" aria-label="选择">' +
      '<svg viewBox="0 0 16 16" width="11" height="11"><path d="M3 8.5 6.2 12 13 4.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
      '</button>' +
      '<button class="doc" data-doc="' + d.id + '" aria-label="' + esc(d.title) + '">' +
      '<div class="doc-cover"><span class="doc-kind" style="color:' + (KIND_COLOR[d.kind] || 'var(--ink-2)') + '">' +
      esc(kindLabel(d.kind)) + '</span>' + badge + cover + '</div>' +
      '<div class="doc-body"><div class="doc-title">' + esc(d.title) + '</div>' +
      '<div class="doc-meta">' + meta + '</div>' + snip + prog + '</div></button></div>';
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
      '<button class="btn ghost sm danger" data-bulk="delete">删除</button>' +
      '<button class="btn ghost sm" data-bulk="clear">取消</button>' +
      '</div>';
    document.body.appendChild(bar);
    bar.addEventListener('click', function (e) {
      var b = e.target.closest('[data-bulk]');
      if (!b) return;
      var act = b.getAttribute('data-bulk');
      var ids = Object.keys(state.selected || {}).filter(function (k) { return state.selected[k]; });
      if (act === 'clear') { state.selected = {}; syncSelection(); return; }
      if (!ids.length) return;
      if (act === 'delete') {
        if (!confirm('确定删除选中的 ' + ids.length + ' 份文档？文件与索引都会移除。')) return;
        post('/bulk', { ids: ids, action: 'delete' }).then(function () {
          toast('已删除 ' + ids.length + ' 份');
          state.selected = {}; syncSelection(); loadFacets(); doSearch(false);
        });
        return;
      }
      if (act === 'collection') {
        if (!state.collections.length) {
          var name = prompt('新建合集名称：');
          if (!name) return;
          post('/collections', { name: name }).then(function (r) {
            return post('/bulk', { ids: ids, action: 'collection', value: r.id });
          }).then(function () { toast('已加入合集'); loadCollections(); });
          return;
        }
        var names = state.collections.map(function (c, i) { return (i + 1) + '. ' + c.name; }).join('\n');
        var pick = prompt('加入哪个合集？输入序号\n' + names);
        var idx = parseInt(pick, 10) - 1;
        if (isNaN(idx) || !state.collections[idx]) return;
        post('/bulk', { ids: ids, action: 'collection', value: state.collections[idx].id })
          .then(function () { toast('已加入「' + state.collections[idx].name + '」'); loadCollections(); });
        return;
      }
      var label = act === 'family' ? '专题名' : act === 'batch' ? '批次名' : '标签（逗号分隔）';
      var val = prompt(label);
      if (val == null || !val.trim()) return;
      post('/bulk', { ids: ids, action: act, value: val.trim() }).then(function () {
        toast('已更新 ' + ids.length + ' 份');
        state.selected = {}; syncSelection(); loadFacets(); doSearch(false);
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
    function toggleTheme() {
      var cur = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', cur);
      localStorage.setItem('ad-theme', cur);
      var b2 = $('#btnTheme2');
      if (b2) b2.textContent = cur === 'dark' ? '切换到纸白主题' : '切换到夜读主题';
    }
    $('#btnTheme').addEventListener('click', toggleTheme);
    var b2 = $('#btnTheme2');
    if (b2) {
      b2.addEventListener('click', toggleTheme);
      // 仅移动端显示（顶栏主题按钮隐藏时提供入口）
      if (window.matchMedia('(max-width: 860px)').matches) {
        b2.style.display = 'inline-block';
        b2.textContent = document.documentElement.getAttribute('data-theme') === 'dark'
          ? '切换到纸白主题' : '切换到夜读主题';
      }
    }
  }

  // ---------- 左侧栏 ----------
  function loadFacets() {
    return api('/facets').then(function (f) {
      state.facets = f;
      renderSidebar();
    });
  }

  function renderSidebar() {
    var f = state.facets;
    var total = f.kinds.reduce(function (s, k) { return s + k.count; }, 0);
    var html = '<button data-kind="" class="' + (state.kind ? '' : 'on') + '">' +
      '<span class="n-dot" style="background:var(--cinnabar)"></span>全部文档' +
      '<span class="n-count">' + total + '</span></button>';
    f.kinds.forEach(function (k) {
      html += '<button data-kind="' + esc(k.key) + '" class="' + (state.kind === k.key ? 'on' : '') + '">' +
        '<span class="n-dot" style="background:' + (KIND_COLOR[k.key] || 'var(--ink-4)') + '"></span>' +
        esc(kindLabel(k.key)) + '<span class="n-count">' + k.count + '</span></button>';
    });
    $('#kindnav').innerHTML = html;

    var fams = f.families.slice(0, 16);
    $('#familylist').innerHTML = fams.map(function (x) {
      return '<li><button data-family="' + esc(x.key) + '" class="' + (state.family === x.key ? 'on' : '') + '">' +
        '<span class="f-name">' + esc(x.key) + '</span><span class="f-count">' + x.count + '</span></button></li>';
    }).join('') || '<li style="color:var(--ink-4);font-size:12.5px;padding:4px 10px">入库后自动归组</li>';

    $('#collist').innerHTML = (state.collections || []).map(function (c) {
      return '<li><button class="c-open" data-coll="' + c.id + '">' +
        '<span class="c-name">' + esc(c.name) + '</span>' +
        '<span class="f-count">' + (c.docs ? c.docs.length : c.n || 0) + '</span></button>' +
        '<button class="c-del" data-coll-del="' + c.id + '" aria-label="删除合集">×</button></li>';
    }).join('') || '<li style="color:var(--ink-4);font-size:12.5px;padding:4px 10px">还没有合集</li>';

    var st = state.stats || {};
    $('#sideStats').innerHTML = (st.docs || 0) + ' 份文档 · ' + (st.families || 0) + ' 个专题<br>' +
      (st.pages || 0).toLocaleString() + ' 页 · ' + fmtSize(st.bytes || 0);
  }

  // ---------- 首页 ----------
  function loadHome() {
    state.view = 'home';
    showView('home');
    $('#listEyebrow').textContent = '全部文档';
    return Promise.all([api('/home'), loadCollections()]).then(function (res) {
      var h = res[0];
      state.stats = h.stats;
      $('#heroStats').innerHTML = [
        ['文档', h.stats.docs], ['专题', h.stats.families],
        ['可检索页', (h.stats.pages || 0).toLocaleString()], ['全文规模', (h.stats.chars || 0) > 10000 ? Math.round(h.stats.chars / 10000) + ' 万字' : (h.stats.chars || 0) + ' 字']
      ].map(function (x) {
        return '<div class="hs"><b>' + x[1] + '</b><span>' + x[0] + '</span></div>';
      }).join('');

      var cont = h.progress || [];
      $('#continueBlock').hidden = !cont.length;
      $('#continueRail').innerHTML = cont.map(function (p) {
        return '<button class="doc" data-doc="' + p.doc_id + '">' +
          '<div class="doc-cover"><span class="doc-kind">' + esc(kindLabel(p.kind)) + '</span>' +
          (p.thumb ? '<img loading="lazy" src="' + PREFIX + '/api/doc/' + p.doc_id + '/thumb" alt="">' :
            '<span class="doc-glyph">' + esc(kindLabel(p.kind)) + '</span>') + '</div>' +
          '<div class="doc-body"><div class="doc-title">' + esc(p.title) + '</div>' +
          '<div class="doc-meta"><span>读到 ' + (p.page || 1) + ' / ' + (p.page_count || '?') + ' 页</span></div>' +
          '<div class="doc-progress"><i style="width:' + Math.min(p.pct, 100) + '%"></i></div></div></button>';
      }).join('');

      $('#recentBlock').hidden = !h.recent.length;
      $('#recentRail').innerHTML = h.recent.map(function (d) { return docCard(d); }).join('');

      renderGroups(h.families, h.recent);
      renderSidebar();
    });
  }

  function renderGroups(families, recent) {
    if (!families || !families.length) {
      if (recent.length) {
        families = [{
          key: '最近入库', count: recent.length, kinds: Array.from(new Set(recent.map(function (d) { return d.kind; })))
        }];
        $('#groups').innerHTML = '<div class="group"><div class="group-head"><span class="g-name">最近入库</span>' +
          '<span class="g-count">' + recent.length + '</span></div><div class="group-docs">' +
          recent.map(function (d) { return docCard(d); }).join('') + '</div></div>';
      } else {
        $('#groups').innerHTML = emptyHtml('还没有文档', '点右上角「入库」，把课件、专利、标准批量拖进来。上传后会自动解析并建立全文索引。');
      }
      return;
    }
    // 取每个专题的前 4 篇（需要真实文档），用 recent 无法覆盖，就按专题异步拉
    $('#groups').innerHTML = families.map(function (f) {
      return '<div class="group" data-gfamily="' + esc(f.key) + '">' +
        '<button class="group-head" data-family="' + esc(f.key) + '">' +
        '<span class="g-name">' + esc(f.key) + '</span>' +
        '<span class="g-count">' + f.count + ' 份</span>' +
        '<span class="g-kinds">' + (f.kinds || []).map(function (k) {
          return '<span>' + esc(kindLabel(k)) + '</span>';
        }).join('') + '</span>' +
        '<span class="g-more">查看整组 →</span></button>' +
        '<div class="group-docs" data-gdocs="' + esc(f.key) + '"></div></div>';
    }).join('');
    families.forEach(function (f) {
      api('/docs?family=' + encodeURIComponent(f.key) + '&limit=4').then(function (r) {
        var box = $('[data-gdocs="' + cssEsc(f.key) + '"]');
        if (box) box.innerHTML = r.docs.map(function (d) { return docCard(d); }).join('');
      });
    });
  }

  function cssEsc(s) {
    return String(s).replace(/["\\]/g, '\\$&');
  }

  function emptyHtml(title, desc) {
    return '<div class="empty"><svg viewBox="0 0 48 48" width="54" height="54"><rect x="9" y="6" width="30" height="36" rx="2" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M16 16h16M16 23h16M16 30h10" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>' +
      '<h3>' + esc(title) + '</h3><p>' + esc(desc) + '</p></div>';
  }

  function showView(v) {
    state.view = v;
    $('#viewHome').hidden = v !== 'home';
    $('#viewList').hidden = v !== 'list';
    $$('#tabbar button').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-act') === (v === 'home' ? 'home' : 'search'));
    });
    window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
  }

  // ---------- 列表 / 检索 ----------
  function doSearch(push) {
    showView('list');
    var params = [];
    ['q', 'kind', 'family', 'batch', 'year', 'tag'].forEach(function (k) {
      if (state[k]) params.push(k + '=' + encodeURIComponent(state[k]));
    });
    params.push('group=' + state.group);

    var title = state.q ? '"' + state.q + '"' : '全部文档';
    var eyebrow = state.q ? '全文检索' : '文档库';
    if (state.family && !state.q) { title = state.family; eyebrow = '专题'; }
    if (state.kind && !state.q) { title = kindLabel(state.kind); eyebrow = '类型'; }
    $('#listTitle').textContent = title;
    $('#listEyebrow').textContent = eyebrow;

    if (push !== false) {
      var qs = params.join('&');
      history.replaceState(null, '', PREFIX + '/' + (qs ? '?' + qs : ''));
    }

    $('#listBody').innerHTML = '<div class="resultmeta">检索中…</div>';
    return api('/search?' + params.join('&')).then(function (r) {
      renderList(r);
    }).catch(function (e) {
      $('#listBody').innerHTML = emptyHtml('检索出错了', e.message);
    });
  }

  function renderList(r) {
    state.hitPages = {};
    (r.docs || []).forEach(function (d) {
      if (d.hit_pages && d.hit_pages.length) state.hitPages[d.id] = d.hit_pages;
    });
    // 每次渲染重建批量工具栏
    ensureBulkBar();
    state.selected = state.selected || {};
    var meta = state.q
      ? '命中 <b>' + r.total + '</b> 份文档 · <b>' + r.total_hits + '</b> 处原文'
      : '共 <b>' + r.total + '</b> 份文档';
    if (state.q && r.terms && r.terms.length) {
      meta += '<span style="color:var(--ink-4)">· 关键词：' + r.terms.slice(0, 6).map(esc).join('、') + '</span>';
    }
    var chips = renderFilterChips();
    $('#filters').innerHTML = chips;
    $('#resultMeta').innerHTML = '';

    var html = '<div class="resultmeta">' + meta + '</div>';
    if (!r.total) {
      html += emptyHtml(state.q ? '没有找到匹配内容' : '这里还是空的',
        state.q ? '试试更短的词、同义词，或去掉筛选条件。中文检索会自动拆词匹配。'
          : '入库后即可在这里浏览与检索。');
      $('#listBody').innerHTML = html;
      return;
    }

    if (state.q) {
      // 检索：先成组摘要，再文档网格
      if (r.groups && r.groups.length > 1) {
        html += '<div class="group-block" style="padding-top:8px">' + r.groups.map(function (g) {
          return '<div class="group"><button class="group-head" data-gkey="' + esc(g.key) + '">' +
            '<span class="g-name">' + esc(g.label) + '</span>' +
            '<span class="g-count">' + g.count + ' 份 · ' + g.hit_count + ' 处命中</span>' +
            '<span class="g-kinds">' + g.kinds.map(function (k) { return '<span>' + esc(kindLabel(k)) + '</span>'; }).join('') + '</span>' +
            '<span class="g-more">查看 →</span></button>' +
            '<div class="group-docs">' + g.docs.slice(0, 4).map(function (d) { return docCard(d); }).join('') + '</div></div>';
        }).join('') + '</div>';
      }
      html += '<div class="block-head" style="padding-top:10px"><h2 style="font-size:17px">全部结果</h2></div>';
      html += '<div class="docs-grid">' + r.docs.map(function (d) { return docCard(d); }).join('') + '</div>';
    } else {
      // 浏览：按分组
      if (r.groups && r.groups.length) {
        html += r.groups.map(function (g) {
          return '<div class="group"><button class="group-head" data-gkey="' + esc(g.key) + '">' +
            '<span class="g-name">' + esc(g.label) + '</span>' +
            '<span class="g-count">' + g.count + ' 份</span>' +
            '<span class="g-kinds">' + g.kinds.map(function (k) { return '<span>' + esc(kindLabel(k)) + '</span>'; }).join('') + '</span>' +
            '<span class="g-more">整组查看 →</span></button>' +
            '<div class="group-docs">' + g.docs.slice(0, 8).map(function (d) { return docCard(d); }).join('') + '</div></div>';
        }).join('');
      } else {
        html += '<div class="docs-grid">' + r.docs.map(function (d) { return docCard(d); }).join('') + '</div>';
      }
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
    showView('list');
    $('#listTitle').textContent = c.name;
    $('#listEyebrow').textContent = '合集 · ' + (c.docs || []).length + ' 份';
    $('#filters').innerHTML = '';
    var body = '<div class="resultmeta">' + (c.note ? esc(c.note) + ' · ' : '') +
      '按顺序阅读的成套文档</div>';
    body += '<div class="docs-grid">' + (c.docs || []).map(function (d) { return docCard(d); }).join('') + '</div>';
    $('#listBody').innerHTML = body;
  }

  // ---------- 上传 ----------
  function initUpload() {
    var sheet = $('#uploadSheet');
    function open() { sheet.hidden = false; }
    function close() { sheet.hidden = true; }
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

    function addFiles(list) {
      Array.prototype.forEach.call(list, function (f) {
        if (state.files.some(function (x) { return x.name === f.name && x.size === f.size; })) return;
        state.files.push(f);
      });
      renderUpList();
    }
    function renderUpList() {
      $('#upList').innerHTML = state.files.map(function (f, i) {
        return '<div class="upitem" data-i="' + i + '"><span class="u-name">' + esc(f.name) + '</span>' +
          '<span class="u-bar"><i></i></span>' +
          '<span class="u-size">' + fmtSize(f.size) + '</span>' +
          '<span class="u-state">待上传</span>' +
          '<button class="iconbtn" data-rm="' + i + '" aria-label="移除" style="width:24px;height:24px;font-size:15px">×</button></div>';
      }).join('');
      $('#btnDoUpload').disabled = !state.files.length;
      $('#upHint').textContent = state.files.length ? state.files.length + ' 个文件待入库' : '支持批量拖入';
      $$('[data-rm]', $('#upList')).forEach(function (b) {
        b.addEventListener('click', function () {
          state.files.splice(Number(b.getAttribute('data-rm')), 1);
          renderUpList();
        });
      });
    }

    $('#btnDoUpload').addEventListener('click', function () {
      if (!state.files.length) return;
      var fd = new FormData();
      state.files.forEach(function (f) { fd.append('files', f); });
      fd.append('family', $('#upFamily').value.trim());
      fd.append('batch', $('#upBatch').value.trim());
      fd.append('tags', $('#upTags').value.trim());
      var btn = $('#btnDoUpload');
      btn.disabled = true; btn.textContent = '上传中…';

      var xhr = new XMLHttpRequest();
      xhr.open('POST', PREFIX + '/api/upload');
      xhr.upload.onprogress = function (e) {
        if (e.lengthComputable) {
          $$('.upitem', $('#upList')).forEach(function (el) {
            var bar = el.querySelector('.u-bar i');
            if (bar) bar.style.width = (e.loaded / e.total * 100) + '%';
          });
        }
      };
      xhr.onload = function () {
        btn.textContent = '开始入库'; btn.disabled = false;
        try {
          var j = JSON.parse(xhr.responseText);
          var files = (j.data && j.data.files) || [];
          var ok = 0, dup = 0;
          files.forEach(function (f) { if (f.duplicate) dup++; else if (f.id) ok++; });
          toast('已入库 ' + ok + ' 个' + (dup ? '，跳过重复 ' + dup + ' 个' : ''));
          state.files = [];
          $('#upFamily').value = ''; $('#upBatch').value = ''; $('#upTags').value = '';
          sheet.hidden = true;
          setTimeout(function () {
            loadFacets();
            if (state.view === 'home') loadHome(); else doSearch(false);
          }, 900);
        } catch (err) { toast('上传返回异常'); }
      };
      xhr.onerror = function () {
        btn.textContent = '开始入库'; btn.disabled = false; toast('上传失败，请重试');
      };
      xhr.send(fd);
    });
    renderUpList();
  }

  // ---------- 文档详情抽屉 ----------
  function openDoc(id) {
    var sheet = $('#docSheet');
    sheet.hidden = false;
    $('#docSheetBody').innerHTML = '<div class="detail"><p style="color:var(--ink-4)">加载中…</p></div>';
    api('/doc/' + id).then(function (d) {
      renderDetail(d);
    });
  }
  function closeDoc() { $('#docSheet').hidden = true; }

  function renderDetail(d) {
    var cover = d.thumb
      ? '<img src="' + PREFIX + '/api/doc/' + d.id + '/thumb" alt="">'
      : '<span class="doc-glyph" style="color:' + (KIND_COLOR[d.kind] || 'var(--ink-4)') + '">' + esc(kindLabel(d.kind)) + '</span>';
    var facts = [];
    if (d.page_count) facts.push(d.page_count + ' 页');
    facts.push(fmtSize(d.size));
    facts.push(fmtDate(d.created_at));
    if (d.char_count) facts.push(d.char_count.toLocaleString() + ' 字');
    if (d.ocr) facts.push('OCR');
    if (d.status !== 'ready') facts.push(d.status === 'failed' ? '解析失败' : '解析中…');

    var tags = (d.tags || []).map(function (t) { return '<span class="tag">' + esc(t) + '</span>'; }).join('');
    var sibs = (d.siblings || []).map(function (s, i) {
      return '<button class="sib" data-doc="' + s.id + '"><span class="sib-n">' + (i + 1) + '</span>' +
        '<span class="sib-t">' + esc(s.title) + '</span></button>';
    }).join('');

    var preview = '';
    if (d.blocks && d.blocks.length) {
      var txt = d.blocks.filter(function (b) { return b.text; }).slice(0, 40).map(function (b) { return b.text; }).join('\n');
      preview = '<div class="d-text"><h4>内容预览</h4><div class="d-preview">' + esc(txt.slice(0, 1400)) + '</div></div>';
    } else if (d.status === 'failed') {
      preview = '<div class="d-text"><h4>解析失败</h4><div class="d-preview" style="color:var(--cinnabar)">' + esc(d.error || '未知错误') + '</div></div>';
    }

    var html = '<div class="sheet-head"><h2>文档详情</h2><button class="iconbtn" data-docclose="1" aria-label="关闭">×</button></div>' +
      '<div class="detail">' +
      '<div class="d-head"><div class="d-cover">' + cover + '</div>' +
      '<div class="d-titlewrap"><div class="d-title">' + esc(d.title) + '</div>' +
      '<div class="d-facts">' + facts.map(function (x) { return '<span>' + esc(x) + '</span>'; }).join('') + '</div>' +
      '<div class="d-actions">' +
      '<a class="btn primary sm" href="' + PREFIX + '/r/' + d.id + readerQuery(d.id) + '">沉浸阅读 →</a>' +
      '<a class="btn ghost sm" href="' + PREFIX + '/api/doc/' + d.id + '/download">下载</a>' +
      '<button class="btn ghost sm" data-addcoll="' + d.id + '">加入合集</button>' +
      '</div></div></div>' +
      '<div class="d-grid">' +
      field('标题', 'title', d.title) +
      field('专题', 'family', d.family) +
      field('批次', 'batch', d.batch) +
      field('编号', 'doc_no', d.doc_no) +
      field('年份', 'year', d.year) +
      field('发布方', 'publisher', d.publisher) +
      '</div>' +
      '<div class="d-field" style="margin-bottom:10px"><label>标签（逗号分隔）</label>' +
      '<input id="dTags" value="' + esc((d.tags || []).join(', ')) + '"></div>' +
      (tags ? '<div class="d-tags">' + tags + '</div>' : '') +
      (sibs ? '<div class="d-siblings"><h4>同专题 · ' + (d.siblings.length + 1) + ' 份</h4>' + sibs + '</div>' : '') +
      preview +
      '<div style="display:flex;gap:8px;margin-top:18px">' +
      '<button class="btn primary sm" id="dSave">保存修改</button>' +
      '<button class="btn ghost sm" id="dReparse">重新解析</button>' +
      '<button class="btn ghost sm" id="dDelete" style="margin-left:auto;color:var(--cinnabar)">删除</button>' +
      '</div></div>';

    $('#docSheetBody').innerHTML = html;
    $('#docSheetBody').scrollTop = 0;

    $('[data-docclose]').addEventListener('click', closeDoc);
    $('#dSave').addEventListener('click', function () {
      var payload = {};
      ['title', 'family', 'batch', 'doc_no', 'year', 'publisher'].forEach(function (f) {
        var el = $('#d_' + f);
        if (el) payload[f] = el.value.trim();
      });
      payload.tags = $('#dTags').value;
      post('/doc/' + d.id + '/update', payload).then(function () {
        toast('已保存');
        loadFacets();
        closeDoc();
        if (state.view === 'home') loadHome(); else doSearch(false);
      });
    });
    $('#dReparse').addEventListener('click', function () {
      post('/doc/' + d.id + '/reparse', {}).then(function () { toast('已重新排队解析'); });
    });
    $('#dDelete').addEventListener('click', function () {
      if (!confirm('删除《' + d.title + '》？文件与索引都会移除。')) return;
      del('/doc/' + d.id).then(function () {
        toast('已删除'); closeDoc(); loadFacets();
        if (state.view === 'home') loadHome(); else doSearch(false);
      });
    });
    var addBtn = $('[data-addcoll]');
    if (addBtn) addBtn.addEventListener('click', function () { promptAddToCollection(d.id); });
  }

  function field(label, key, val) {
    return '<div class="d-field"><label>' + esc(label) + '</label>' +
      '<input id="d_' + key + '" value="' + esc(val || '') + '"></div>';
  }

  // 搜索上下文：带到阅读器用于定位到命中页并高亮
  function readerQuery(docId) {
    var pages = state.hitPages[docId];
    var qs = [];
    if (state.q) qs.push('q=' + encodeURIComponent(state.q));
    if (pages && pages.length) qs.push('page=' + pages[0]);
    return qs.length ? '?' + qs.join('&') : '';
  }

  function promptAddToCollection(docId) {
    if (!state.collections.length) {
      var name = prompt('还没有合集。新建一个合集名称：');
      if (!name) return;
      post('/collections', { name: name }).then(function (r) {
        return post('/collections/' + r.id + '/docs', { doc_id: docId });
      }).then(function () { toast('已加入新合集'); loadCollections(); });
      return;
    }
    var names = state.collections.map(function (c, i) { return (i + 1) + '. ' + c.name; }).join('\n');
    var pick = prompt('加入哪个合集？输入序号（留空取消）\n' + names);
    var idx = parseInt(pick, 10) - 1;
    if (isNaN(idx) || !state.collections[idx]) return;
    post('/collections/' + state.collections[idx].id + '/docs', { doc_id: docId })
      .then(function () { toast('已加入「' + state.collections[idx].name + '」'); loadCollections(); });
  }

  // ---------- 事件 ----------
  function bind() {
    // 搜索
    var timer = null;
    var q = $('#q');
    q.addEventListener('input', function () {
      state.q = q.value.trim();
      $('#qclear').hidden = !state.q;
      clearTimeout(timer);
      timer = setTimeout(function () {
        if (state.q) doSearch();
        else if (state.kind || state.family || state.batch || state.year || state.tag) doSearch();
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
      if (e.key === '/' && document.activeElement !== q && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) {
        e.preventDefault(); q.focus();
      }
    });

    // 侧栏
    $('#kindnav').addEventListener('click', function (e) {
      var b = e.target.closest('[data-kind]');
      if (!b) return;
      state.kind = b.getAttribute('data-kind');
      state.family = '';
      renderSidebar();
      doSearch();
      closeSidebar();
    });
    $('#familylist').addEventListener('click', function (e) {
      var b = e.target.closest('[data-family]');
      if (!b) return;
      state.family = b.getAttribute('data-family');
      state.kind = '';
      renderSidebar();
      doSearch();
      closeSidebar();
    });
    $('#collist').addEventListener('click', function (e) {
      var d = e.target.closest('[data-coll-del]');
      if (d) {
        e.stopPropagation();
        var id = d.getAttribute('data-coll-del');
        if (!confirm('删除该合集？（不会删除文档）')) return;
        del('/collections/' + id).then(function () { loadCollections(); });
        return;
      }
      var b = e.target.closest('[data-coll]');
      if (b) { showCollection(b.getAttribute('data-coll')); closeSidebar(); }
    });
    $('#btnNewColl').addEventListener('click', function () {
      var name = prompt('合集名称');
      if (!name) return;
      post('/collections', { name: name }).then(function () { loadCollections(); toast('已创建'); });
    });

    // 列表交互
    $('#groupSeg').addEventListener('click', function (e) {
      var b = e.target.closest('[data-group]');
      if (!b) return;
      state.group = b.getAttribute('data-group');
      $$('#groupSeg button').forEach(function (x) { x.classList.toggle('on', x === b); });
      doSearch(false);
    });
    $('#sortSel').addEventListener('change', function () {
      state.sort = this.value; doSearch(false);
    });
    $('#filters').addEventListener('click', function (e) {
      var b = e.target.closest('[data-clear]');
      if (!b) return;
      state[b.getAttribute('data-clear')] = '';
      renderSidebar(); doSearch();
    });

    // 全局点击：文档卡、分组、合集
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
      if (doc) { openDoc(doc.getAttribute('data-doc')); return; }
      var g = e.target.closest('[data-gkey]');
      if (g) {
        // 组内查看：用当前 group 字段过滤
        var key = g.getAttribute('data-gkey');
        if (state.group === 'family') state.family = key;
        else if (state.group === 'batch') state.batch = key;
        else if (state.group === 'kind') state.kind = key;
        else if (state.group === 'year') state.year = key;
        renderSidebar(); doSearch();
        return;
      }
      var gf = e.target.closest('[data-gfamily]');
      if (gf && !doc) { state.family = gf.getAttribute('data-gfamily'); doSearch(); }
      var closeEl = e.target.closest('[data-close]');
      if (closeEl) { $('#uploadSheet').hidden = true; $('#docSheet').hidden = true; }
    });
    $('#docSheet').addEventListener('click', function (e) {
      if (e.target === this || e.target.classList.contains('sheet-backdrop')) closeDoc();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { closeDoc(); $('#uploadSheet').hidden = true; closeSidebar(); }
    });

    // 移动端
    $('#btnMenu').addEventListener('click', function () { $('#sidebar').classList.toggle('open'); });
    $('#tabbar').addEventListener('click', function (e) {
      var b = e.target.closest('[data-act]');
      if (!b) return;
      var act = b.getAttribute('data-act');
      if (act === 'home') loadHome();
      if (act === 'search') { showView('list'); $('#q').focus(); doSearch(); }
      if (act === 'upload') $('#uploadSheet').hidden = false;
      if (act === 'recent') { state.q = ''; state.kind = ''; state.family = ''; doSearch(); }
    });
  }

  function closeSidebar() { $('#sidebar').classList.remove('open'); }

  // ---------- 启动 ----------
  function boot() {
    initTheme();
    initUpload();
    bind();

    // 从 URL 恢复状态
    var sp = new URLSearchParams(location.search);
    ['q', 'kind', 'family', 'batch', 'year', 'tag', 'group'].forEach(function (k) {
      if (sp.get(k)) state[k] = sp.get(k);
    });
    if (state.q) $('#q').value = state.q;

    loadFacets().then(function () {
      loadCollections();
      if (state.q || state.kind || state.family) { showView('list'); doSearch(false); }
      else loadHome();
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();