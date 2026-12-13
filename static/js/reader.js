/* 全文档 · 沉浸阅读器逻辑 */
(function () {
  'use strict';

  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  // 分享浏览模式：路径是 /s/{token}/view，文档 id 由页面 data-doc 传进来，
  // 且后续所有只读接口都要带 ?share=<token> 才被放行（见 app._authed）。
  var SHARE = document.documentElement.getAttribute('data-share') || '';
  var docId = SHARE
    ? (document.documentElement.getAttribute('data-doc') || '')
    : location.pathname.replace(/\/+$/, '').split('/').pop();

  // 给 URL 追加 share 参数（没有则在末尾加 ?，有则用 &）
  function withShare(url) {
    if (!SHARE) return url;
    return url + (url.indexOf('?') >= 0 ? '&' : '?') + 'share=' + encodeURIComponent(SHARE);
  }
  var doc = null;
  var pages = [];
  var curPage = 1;
  var mode = 'reflow';        // reflow | original
  var saveTimer = null;
  var tocObs = null;

  var PREF_KEY = 'ad-reader-pref';
  var pref = { fs: 17, lh: 1.9, mw: 2, theme: 'light' };

  function loadPref() {
    try {
      var p = JSON.parse(localStorage.getItem(PREF_KEY) || '{}');
      Object.keys(pref).forEach(function (k) { if (p[k] != null) pref[k] = p[k]; });
    } catch (e) {}
  }
  function savePref() { localStorage.setItem(PREF_KEY, JSON.stringify(pref)); }

  function applyPref() {
    document.documentElement.style.setProperty('--fs', pref.fs + 'px');
    document.documentElement.style.setProperty('--lh', pref.lh);
    var widths = ['30em', '34em', '40em'];
    document.documentElement.style.setProperty('--mw', widths[pref.mw] || '34em');
    document.body.classList.remove('theme-sepia', 'theme-dark');
    if (pref.theme === 'sepia') document.body.classList.add('theme-sepia');
    if (pref.theme === 'dark') document.body.classList.add('theme-dark');
    $('#fsVal').textContent = pref.fs;
    $('#lhVal').textContent = pref.lh.toFixed(1);
    $('#mwVal').textContent = ['窄', '中', '宽'][pref.mw] || '中';
  }

  function api(p) {
    return fetch(withShare(PREFIX + '/api' + p)).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (j) { if (j.code !== 0) throw new Error(j.msg); return j.data; });
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function toast(m) {
    var t = $('#toast'); t.textContent = m; t.classList.add('show');
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.remove('show'); }, 1800);
  }

  var KIND_LABEL = {
    pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel', text: '文本', image: '图片',
    patent: '专利', standard: '标准', courseware: '课件', contract: '合同',
    report: '报告', manual: '手册', other: '文档'
  };

  // ---------- 渲染重排版 ----------
  function renderReflow(d, highlightQ) {
    var blocks = d.blocks && d.blocks.length ? d.blocks : [];
    var body = document.createElement('div');
    body.className = 'doc-body yue';
    body.lang = 'zh';
    body.id = 'docBody';

    // 文档头部：只留标题（其余信息在顶栏与侧栏）
    var hero = document.createElement('header');
    hero.className = 'doc-hero';
    hero.innerHTML = '<h1>' + esc(d.title) + '</h1>';
    body.appendChild(hero);

    if (!blocks.length) {
      body.insertAdjacentHTML('beforeend',
        '<p class="noindent" style="color:var(--ink-4)">' +
        (d.status === 'failed' ? '解析失败：' + esc(d.error || '') : '暂无可用文本内容。') + '</p>');
    }

    // 去重：同一页重复的“第 N 页”小标题只保留一个，且与后文合并为锚点
    var h1n = 0, h2n = 0, lastHead = '';
    var hlTerms = (function (q) {
      var out = [];
      String(q || '').split(/[\s,，、]+/).forEach(function (t) {
        if (!t) return;
        if (t.length >= 2) out.push(t);
        // 中文长词补充二元组，保证跨行/分隔也能高亮
        if (/[\u4e00-\u9fff]/.test(t) && t.length > 2) {
          for (var i = 0; i < t.length - 1; i++) out.push(t.slice(i, i + 2));
        }
      });
      return out.filter(function (v, i, a) { return a.indexOf(v) === i; }).slice(0, 12);
    })(highlightQ);
    function highlight(text) {
      var frag = document.createDocumentFragment();
      if (!hlTerms.length) {
        frag.appendChild(document.createTextNode(String(text == null ? '' : text)));
        return frag;
      }
      var re = new RegExp('(' + hlTerms.map(function (t) {
        return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      }).join('|') + ')', 'gi');
      var parts = String(text).split(re);
      parts.forEach(function (part, i) {
        if (i % 2 === 1) {
          var m = document.createElement('mark');
          m.textContent = part;
          frag.appendChild(m);
        } else if (part) {
          frag.appendChild(document.createTextNode(part));
        }
      });
      return frag;
    }
    blocks.forEach(function (b) {
      var t = b.type || 'p';
      if (t === 'h1' || t === 'h2' || t === 'h3' || t === 'h4') {
        var txt = (b.text || '').trim();
        if (!txt) return;
        if (txt === lastHead) return;
        lastHead = txt;

        // 页锚点：不渲染成可见标题，只插入不可见的定位点
        var pm = txt.match(/^第\s*(\d+)\s*页$/);
        if (pm || b._page) {
          var pgNo = b._page || (pm && pm[1]);
          var anchor = document.createElement('span');
          anchor.id = 'pg-' + pgNo;
          anchor.className = 'pg-anchor';
          anchor.setAttribute('data-page', pgNo);
          anchor.setAttribute('aria-hidden', 'true');
          body.appendChild(anchor);
          return;
        }

        var lvl = t === 'h1' ? 1 : t === 'h2' ? 2 : 3;
        var el = document.createElement('h' + Math.min(lvl + 1, 4));
        var id = 'sec-' + (h1n + 1) + '-' + (h2n + 1);
        if (lvl === 1) h1n++;
        if (lvl === 2) h2n++;
        el.id = id;
        el.textContent = txt;
        el.setAttribute('data-lvl', lvl);
        body.appendChild(el);
      } else if (t === 'table') {
        var holder = document.createElement('div');
        holder.innerHTML = b.html || '';
        var tbl = holder.querySelector('table');
        if (tbl) {
          var wrap = document.createElement('div');
          wrap.className = 'block-table';
          wrap.appendChild(tbl);
          body.appendChild(wrap);
        }
        lastHead = '';
      } else if (t === 'quote') {
        var bq = document.createElement('blockquote');
        String(b.text || '').split('\n').forEach(function (line) {
          line = line.trim();
          if (!line) return;
          var qp = document.createElement('p');
          qp.appendChild(highlight(line));
          bq.appendChild(qp);
        });
        if (bq.firstChild) body.appendChild(bq);
        lastHead = '';

      } else if (t === 'list') {
        var items = b.items || [];
        if (!items.length) return;
        var lst = document.createElement(b.ordered ? 'ol' : 'ul');
        items.forEach(function (it) {
          var li = document.createElement('li');
          li.appendChild(highlight(it));
          lst.appendChild(li);
        });
        body.appendChild(lst);
        lastHead = '';

      } else if (t === 'code') {
        var pre = document.createElement('pre');
        var codeEl = document.createElement('code');
        if (b.lang) codeEl.className = 'lang-' + b.lang;
        codeEl.textContent = b.text || '';
        pre.appendChild(codeEl);
        if (b.lang) pre.setAttribute('data-lang', b.lang);
        body.appendChild(pre);
        lastHead = '';

      } else if (t === 'hr') {
        body.appendChild(document.createElement('hr'));
        lastHead = '';

      } else if (t === 'img') {
        // 图片类文档：重排模式下也要能看到原图，否则只剩 OCR 文字
        if (d.kind === 'image') {
          var fig = document.createElement('figure');
          fig.className = 'doc-figure';
          var im = document.createElement('img');
          im.loading = 'lazy';
          im.src = withShare(PREFIX + '/api/doc/' + d.id + '/render/1');
          im.alt = d.title || '图片';
          fig.appendChild(im);
          body.appendChild(fig);
        }
        lastHead = '';
      } else {
        var txtp = (b.text || '').trim();
        if (!txtp) return;
        if (txtp === lastHead) return;
        var p = document.createElement('p');
        // 条目前已自带符号（✅ ✔ → 等）时不再补小圆点，避免双重符号
        var hasOwnMark = /^[\u2705\u2714\u2611\u274c\u26a0\u2192\u25b8\u2022\u00b7\u25cf\u25cb\u25aa\u2713\u2717\u2b50\u2728]/.test(txtp);
        if (b._list && !hasOwnMark) p.className = 'li';
        p.appendChild(highlight(txtp));
        body.appendChild(p);
        lastHead = '';
      }
    });

    // 页锚点已在上面直接写入，这里只需补漏
    $$('[data-page]', body).forEach(function (h) {
      var pg = h.getAttribute('data-page');
      if (pg && !document.getElementById('pg-' + pg)) h.id = 'pg-' + pg;
    });

    var paper = $('#rdPaper');
    paper.innerHTML = '';
    paper.appendChild(body);

    buildToc(body);
    buildHeroMeta(d);
    appendDocNav(d);
  }

  function buildToc(body) {
    var heads = $$('h2[data-lvl], h3[data-lvl], h4[data-lvl]', body).slice(0, 300);
    if (!heads.length) {
      $('#rdToc').innerHTML = '<p style="font-size:12px;color:var(--ink-4);padding:4px 9px">无标题结构</p>';
      return;
    }
    // 同名标题只保留首个（PPT 多页常见同名）
    var seen = {};
    var items = [];
    heads.forEach(function (h) {
      var txt = h.textContent.trim().slice(0, 80);
      var key = txt.replace(/^\d+[.、\s]*/, '');
      if (!key || seen[key]) return;
      seen[key] = 1;
      items.push({ id: h.id, lvl: Number(h.getAttribute('data-lvl')), txt: txt });
    });
    if (!items.length) {
      $('#rdToc').innerHTML = '<p style="font-size:12px;color:var(--ink-4);padding:4px 9px">无标题结构</p>';
      return;
    }
    $('#rdToc').innerHTML = items.map(function (it) {
      return '<a href="#' + it.id + '" class="lv' + it.lvl + '" data-toc="' + it.id + '">' + esc(it.txt) + '</a>';
    }).join('');

    $$('#rdToc a').forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        var el = document.getElementById(a.getAttribute('data-toc'));
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
          if (window.matchMedia('(max-width: 820px)').matches) closeSide();
        }
      });
    });

    if (tocObs) tocObs.disconnect();
    tocObs = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        var id = en.target.id;
        $$('#rdToc a').forEach(function (a) {
          a.classList.toggle('on', a.getAttribute('data-toc') === id);
        });
      });
    }, { rootMargin: '-15% 0px -70% 0px' });
    heads.forEach(function (h) { tocObs.observe(h); });
  }

  function buildHeroMeta(d) {
    var facts = [
      ['类型', KIND_LABEL[d.kind] || d.kind],
      ['页数', d.page_count ? d.page_count + ' 页' : '—'],
      ['入库', (d.created_at || '').slice(0, 10)]
    ];
    $('#rdFacts').innerHTML = facts.map(function (f) {
      return '<dt>' + esc(f[0]) + '</dt><dd title="' + esc(f[1]) + '">' + esc(f[1]) + '</dd>';
    }).join('');

    var sibs = d.siblings || [];
    $('#sibBlock').hidden = !sibs.length;
    if (sibs.length) {
      $('#rdSibs').innerHTML = sibs.map(function (s, i) {
        return '<a class="sib" href="' + PREFIX + '/r/' + s.id + '"><i>' + String(i + 1).padStart(2, '0') + '</i>' +
          '<span>' + esc(s.title) + '</span></a>';
      }).join('');
    }
  }

  // 文末「同专题上下篇」导航，便于成套连续阅读
  function appendDocNav(d) {
    var paper = $('#rdPaper');
    if (!paper) return;
    var old = $('#docNav');
    if (old) old.remove();

    var all = [{ id: d.id, title: d.title, created_at: d.created_at || '' }]
      .concat((d.siblings || []).map(function (s) {
        return { id: s.id, title: s.title, created_at: s.created_at || '' };
      }));
    // 同批入库时间常相同，以标题数字序为稳定次序（第01讲 → 第02讲 → …）
    var nat = function (x) { return String(x).replace(/(\d+)/g, function (m) { return String(m).padStart(6, '0'); }); };
    all.sort(function (a, b) {
      var t = String(a.created_at).localeCompare(String(b.created_at));
      return t !== 0 ? t : nat(a.title).localeCompare(nat(b.title));
    });
    var idx = all.findIndex(function (x) { return x.id === d.id; });
    var prev = idx > 0 ? all[idx - 1] : null;
    var next = idx >= 0 && idx < all.length - 1 ? all[idx + 1] : null;
    if (!prev && !next) return;

    var nav = document.createElement('nav');
    nav.id = 'docNav';
    nav.className = 'doc-nav';
    nav.innerHTML =
      (prev
        ? '<a class="dn dn-prev" href="' + PREFIX + '/r/' + prev.id + '">' +
          '<span class="dn-k">← 上一篇</span><span class="dn-t">' + esc(prev.title) + '</span></a>'
        : '<span class="dn dn-empty"></span>') +
      (next
        ? '<a class="dn dn-next" href="' + PREFIX + '/r/' + next.id + '">' +
          '<span class="dn-k">下一篇 →</span><span class="dn-t">' + esc(next.title) + '</span></a>'
        : '<span class="dn dn-empty"></span>');
    paper.appendChild(nav);
  }

  // ---------- 原文模式（PDF）----------
  function renderOriginal(d, jumpQ, jumpPage) {
    var paper = $('#rdPaper');
    paper.innerHTML = '<div class="orig-wrap" id="origWrap"></div>';
    var wrap = $('#origWrap');
    var total = d.page_count || 0;
    if (!total) {
      paper.innerHTML = '<div class="loading"><p>此文档没有分页原文</p></div>';
      return;
    }
    var frag = document.createDocumentFragment();
    for (var i = 1; i <= total; i++) {
      var div = document.createElement('div');
      div.className = 'orig-page';
      div.id = 'op-' + i;
      div.setAttribute('data-page', i);
      div.innerHTML = '<img loading="lazy" src="' +
        withShare(PREFIX + '/api/doc/' + d.id + '/render/' + i + '?w=1400') +
        '" alt="第 ' + i + ' 页">' +
        '<span class="pno">' + i + ' / ' + total + '</span>' +
        '<button class="ocrbtn" data-ocr="' + i + '">查看文字</button>' +
        '<div class="ocrtxt" id="ocrtxt-' + i + '"></div>';
      frag.appendChild(div);
    }
    wrap.appendChild(frag);

    function expandText(pno) {
      var box = document.getElementById('ocrtxt-' + pno);
      var pageEl = document.getElementById('op-' + pno);
      var btn = pageEl.querySelector('[data-ocr]');
      if (!box || !pageEl) return;
      if (pageEl.classList.contains('show-ocr')) {
        pageEl.classList.remove('show-ocr');
        btn.textContent = '查看文字';
        return;
      }
      function fill(text) {
        box.innerHTML = '';
        if (jumpQ) {
          var terms = [];
          jumpQ.split(/[\s,，、]+/).forEach(function (t) {
            if (!t) return;
            terms.push(t);
            if (/[\u4e00-\u9fff]/.test(t) && t.length > 2) {
              for (var k = 0; k < t.length - 1; k++) terms.push(t.slice(k, k + 2));
            }
          });
          terms = terms.filter(function (v, i, a) { return v.length >= 2 && a.indexOf(v) === i; });
          var re = terms.length ? new RegExp('(' + terms.map(function (t) {
            return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
          }).join('|') + ')', 'gi') : null;
          if (re) {
            String(text).split(re).forEach(function (part, i) {
              if (i % 2 === 1) {
                var m = document.createElement('mark'); m.textContent = part; box.appendChild(m);
              } else if (part) box.appendChild(document.createTextNode(part));
            });
          } else {
            box.textContent = text;
          }
        } else {
          box.textContent = text;
        }
        pageEl.classList.add('show-ocr');
        btn.textContent = '收起文字';
      }
      if (box.getAttribute('data-loaded')) {
        fill(box.getAttribute('data-text') || '');
        return;
      }
      box.textContent = '加载中…';
      api('/doc/' + d.id + '/page/' + pno).then(function (r) {
        box.setAttribute('data-loaded', '1');
        box.setAttribute('data-text', r.text || '（本页无可提取文字）');
        fill(r.text || '（本页无可提取文字）');
      });
    }

    wrap.addEventListener('click', function (e) {
      var b = e.target.closest('[data-ocr]');
      if (!b) return;
      expandText(b.getAttribute('data-ocr'));
    });

    // 检索跳转：自动展开命中页文字
    if (jumpQ && jumpPage > 0) {
      setTimeout(function () { expandText(jumpPage); }, 900);
    }

    // 原文模式的页目录：按页列出，命中页标红
    buildPageToc(d, jumpQ, jumpPage);
    appendDocNav(d);

    // 页面位置追踪
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting && en.intersectionRatio > .4) {
          curPage = Number(en.target.getAttribute('data-page'));
          updatePos();
        }
      });
    }, { rootMargin: '-45% 0px -45% 0px' });
    $$('.orig-page', wrap).forEach(function (p) { io.observe(p); });
  }

  function buildPageToc(d, jumpQ, jumpPage) {
    var total = d.page_count || 0;
    var hitSet = {};
    if (jumpPage > 0) hitSet[jumpPage] = 1;
    var html = '';
    for (var i = 1; i <= total; i++) {
      html += '<a href="#op-' + i + '" class="pg' + (hitSet[i] ? ' hit' : '') + '" data-pg="' + i + '">' +
        '<span class="pg-n">' + i + '</span><span class="pg-t">第 ' + i + ' 页</span></a>';
    }
    $('#rdToc').innerHTML = html || '<p style="font-size:12px;color:var(--ink-4);padding:4px 9px">无分页</p>';
    $$('#rdToc a').forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        var el = document.getElementById('op-' + a.getAttribute('data-pg'));
        if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); closeSide(); }
      });
    });
    // 同步高亮当前页
    var tocTimer = setInterval(function () {
      if (mode !== 'original' || !document.body.contains($('#rdToc'))) { clearInterval(tocTimer); return; }
      $$('#rdToc a').forEach(function (a) {
        a.classList.toggle('on', Number(a.getAttribute('data-pg')) === curPage);
      });
    }, 600);
  }

  // ---------- 位置与进度 ----------
  function updatePos() {
    if (mode === 'original') {
      var total = (doc && doc.page_count) || 1;
      $('#posText').textContent = curPage + ' / ' + total + ' 页';
      $('#miniBar').style.width = (curPage / total * 100) + '%';
      $('#rdBar').style.width = (curPage / total * 100) + '%';
    } else {
      var main = $('#rdMain');
      var h = document.documentElement.scrollHeight - window.innerHeight;
      var pct = h > 0 ? Math.min(window.scrollY / h, 1) : 0;
      $('#posText').textContent = Math.round(pct * 100) + '%';
      $('#miniBar').style.width = (pct * 100) + '%';
      $('#rdBar').style.width = (pct * 100) + '%';
      // 估算页
      var tp = (doc && doc.page_count) || 0;
      if (tp) curPage = Math.max(1, Math.min(tp, Math.round(pct * (tp - 1)) + 1));
    }
    scheduleSave();
  }

  function scheduleSave() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(function () {
      var pct = mode === 'original'
        ? curPage / Math.max((doc && doc.page_count) || 1, 1)
        : (function () {
          var h = document.documentElement.scrollHeight - window.innerHeight;
          return h > 0 ? Math.min(window.scrollY / h, 1) : 0;
        })();
      fetch(withShare(PREFIX + '/api/doc/' + docId + '/progress'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ page: curPage, pct: pct, scroll: window.scrollY })
      });
    }, 1200);
  }

  function scrollToPage(p) {
    if (mode !== 'original') return;
    var el = document.getElementById('op-' + p);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // ---------- 沉浸式 / 自动隐藏 UI ----------
  var lastY = 0, hideTimer = null;
  var isMobile = window.matchMedia('(max-width: 820px)').matches;

  function chromeHidden() {
    var top = $('#rdTop');
    return !!(top && top.classList.contains('hide'));
  }
  function setChrome(hidden) {
    var top = $('#rdTop'), foot = $('#rdFoot');
    if (top) top.classList.toggle('hide', hidden);
    if (foot) foot.classList.toggle('hide', hidden);
    document.body.classList.toggle('chrome-hidden', hidden);
  }
  function toggleChrome() { setChrome(!chromeHidden()); }

  function onScroll() {
    updatePos();
    // 手机端用点屏切换，不跟随滚动（避免阅读时工具栏忽隐忽现）
    if (isMobile) return;
    var top = $('#rdTop'), foot = $('#rdFoot');
    var y = window.scrollY;
    if (mode === 'original') return;
    if (y > lastY + 40 && y > 220) { top.classList.add('hide'); foot.classList.add('hide'); }
    else if (y < lastY - 20 || y < 120) { top.classList.remove('hide'); foot.classList.remove('hide'); }
    lastY = y;
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () {
      if (window.scrollY > 300) { top.classList.add('hide'); }
    }, 4000);
  }

  // 手机端点屏幕中央 → 切换工具栏
  function onContentTap(e) {
    if (!isMobile) return;
    // 点在交互元素上不切换
    if (e.target.closest('a, button, input, select, textarea, .rd-side, .pop, .toast, .doc-nav')) return;
    // 有选中文字时不切换（用户在做选择）
    var sel = window.getSelection && window.getSelection();
    if (sel && String(sel).length > 0) return;
    // 侧栏/字号面板打开时不切换
    if (document.body.classList.contains('side-open')) return;
    var pop = $('#typePop');
    if (pop && !pop.hidden) return;

    // 只在中间 70% 区域响应，避开顶部状态栏与底部安全区
    var vh = window.innerHeight;
    if (e.clientY < vh * 0.15 || e.clientY > vh * 0.85) return;

    toggleChrome();
  }

  function openSide() {
    $('#rdSide').classList.add('open');
    document.body.classList.add('side-open');
    var scrim = $('#rdScrim');
    if (scrim) scrim.hidden = false;
  }
  function closeSide() {
    $('#rdSide').classList.remove('open');
    document.body.classList.remove('side-open');
    var scrim = $('#rdScrim');
    if (scrim) scrim.hidden = true;
  }
  function toggleSide() {
    if ($('#rdSide').classList.contains('open')) closeSide(); else openSide();
  }

  // ---------- 绑定 ----------
  function bind() {
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', updatePos);
    document.getElementById('rdMain').addEventListener('click', onContentTap);

    $('#btnToc').addEventListener('click', function (e) {
      e.stopPropagation();
      toggleSide();
    });
    var sideClose = $('#btnSideClose');
    if (sideClose) sideClose.addEventListener('click', function (e) {
      e.stopPropagation();
      closeSide();
    });
    var scrim = $('#rdScrim');
    if (scrim) scrim.addEventListener('click', closeSide);

    $('#btnType').addEventListener('click', function (e) {
      e.stopPropagation();
      $('#typePop').hidden = !$('#typePop').hidden;
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest('#typePop') && !e.target.closest('#btnType')) $('#typePop').hidden = true;

      // 侧栏打开时：点到侧栏与目录按钮之外 → 关闭
      var side = $('#rdSide');
      if (side && side.classList.contains('open')) {
        if (!e.target.closest('#rdSide') && !e.target.closest('#btnToc')) closeSide();
      }
    });

    $('#typePop').addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      if (b.hasAttribute('data-fs')) {
        pref.fs = Math.min(24, Math.max(13, pref.fs + Number(b.getAttribute('data-fs'))));
      } else if (b.hasAttribute('data-lh')) {
        pref.lh = Math.min(2.3, Math.max(1.4, +(pref.lh + 0.1 * Number(b.getAttribute('data-lh'))).toFixed(1)));
      } else if (b.hasAttribute('data-mw')) {
        pref.mw = Math.min(2, Math.max(0, pref.mw + Number(b.getAttribute('data-mw'))));
      } else if (b.hasAttribute('data-th')) {
        pref.theme = b.getAttribute('data-th');
      }
      applyPref(); savePref();
    });

    // 顶栏图标：在两种模式间切换
    $('#btnMode').addEventListener('click', function () {
      if (!doc) return;
      setMode(mode === 'reflow' ? 'original' : 'reflow', true);
    });

    // 正文顶部模式条：直接点选
    var modebar = $('#rdModebar');
    if (modebar) {
      modebar.addEventListener('click', function (e) {
        var b = e.target.closest('[data-mode]');
        if (!b || !doc) return;
        var m = b.getAttribute('data-mode');
        if (m === mode) return;
        setMode(m, true);
      });
    }

    $('#prevPage').addEventListener('click', function () {
      if (mode === 'original') { scrollToPage(Math.max(1, curPage - 1)); }
      else window.scrollBy({ top: -window.innerHeight * .85, behavior: 'smooth' });
    });
    $('#nextPage').addEventListener('click', function () {
      if (mode === 'original') { scrollToPage(Math.min((doc && doc.page_count) || 1, curPage + 1)); }
      else window.scrollBy({ top: window.innerHeight * .85, behavior: 'smooth' });
    });

    document.addEventListener('keydown', function (e) {
      if (/INPUT|TEXTAREA/.test((document.activeElement || {}).tagName || '')) return;
      if (e.key === 'ArrowLeft' || e.key === 'PageUp') { if (mode === 'original') $('#prevPage').click(); }
      if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') {
        if (mode === 'original') { e.preventDefault(); $('#nextPage').click(); }
      }
      if (e.key === 'Escape') closeSide();
    });
  }

  // 是否支持原文版面（PDF 与图片都有「原样」可看）
  // 能看「原文版面」的格式：
  //   pdf / 图片 → 直接渲染
  //   Office（ppt/doc/xls）→ 服务端先用 LibreOffice 转 PDF 再渲染
  //     文本抽取对 PPT 意义不大（一页几句话、排版全丢），看到原样才有用
  var ORIG_EXTS = {
    pptx: 1, ppt: 1, dps: 1,
    docx: 1, doc: 1,
    xlsx: 1, xls: 1, csv: 1
  };
  function hasOriginal(d) {
    if (!d) return false;
    if (d.ext === 'pdf' || d.kind === 'image') return true;
    return !!ORIG_EXTS[(d.ext || '').toLowerCase()];
  }

  // 同步模式条的可见性与选中态
  function syncModebar() {
    var bar = $('#rdModebar');
    if (!bar) return;
    var show = hasOriginal(doc);
    bar.hidden = !show;
    $$('.mb-btn', bar).forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-mode') === mode);
    });
  }

  // 统一切换入口：remember=true 时记住偏好，之后所有 PDF/图片默认沿用
  function setMode(m, remember) {
    if (!doc) return;
    if (!hasOriginal(doc)) {
      toast('该格式没有原文版面');
      return;
    }
    mode = m === 'original' ? 'original' : 'reflow';
    document.body.classList.toggle('mode-original', mode === 'original');
    document.body.classList.toggle('mode-reflow', mode === 'reflow');
    if (remember) localStorage.setItem('ad-reader-mode', mode);

    if (mode === 'original') {
      renderOriginal(doc);
      setTimeout(function () { scrollToPage(curPage); }, 60);
    } else {
      renderReflow(doc);
      var h = document.documentElement.scrollHeight - window.innerHeight;
      if (h > 0) window.scrollTo(0, h * (curPage / Math.max(doc.page_count || 1, 1)));
    }
    syncModebar();
    if (remember) toast(mode === 'original' ? '原文版面' : '重排阅读');
  }

  // ---------- 启动 ----------
  function boot() {
    loadPref();
    applyPref();
    bind();

    // 手机端：进入即沉浸（无干扰）
    if (isMobile) setChrome(true);
    if (!docId) { $('#rdTitle').textContent = '缺少文档参数'; return; }

    var sp = new URLSearchParams(location.search);
    var jumpQ = (sp.get('q') || '').trim();
    var jumpPage = parseInt(sp.get('page') || '0', 10);

    api('/doc/' + docId).then(function (d) {
      doc = d;
      document.title = d.title + ' · 全文档';
      $('#rdTitle').textContent = d.title;
      var sub = [KIND_LABEL[d.kind] || d.kind, d.page_count ? d.page_count + ' 页' : '']
        .filter(Boolean).join(' · ');
      $('#rdSub').textContent = sub;
      $('#btnDl').href = PREFIX + '/api/doc/' + d.id + '/download';

      // 模式决策：
      // 1) 带页码/关键词跳转（仅 PDF 拆页有意义）→ 原文
      // 2) 否则沿用上次记住的模式（对所有 PDF / 图片生效）
      // 3) 默认重排
      var savedMode = localStorage.getItem('ad-reader-mode');
      var canOrig = hasOriginal(d);
      if (d.ext === 'pdf' && (jumpPage > 1 || jumpQ)) {
        mode = 'original';
        localStorage.setItem('ad-reader-mode', 'original');
      } else if (savedMode === 'original' && canOrig) {
        mode = 'original';
      } else {
        mode = 'reflow';
      }
      document.body.classList.toggle('mode-original', mode === 'original');
      document.body.classList.toggle('mode-reflow', mode === 'reflow');

      if (mode === 'original') {
        renderOriginal(d, jumpQ, jumpPage);
      } else {
        renderReflow(d, jumpQ);
      }
      syncModebar();

      // 恢复阅读进度 / 跳转到命中页
      var p = d.progress || {};
      curPage = jumpPage > 0 ? jumpPage : (p.page || 1);

      if (jumpPage > 0) {
        setTimeout(function () {
          if (mode === 'original') scrollToPage(jumpPage);
          else {
            var el = document.getElementById('pg-' + jumpPage);
            if (el) el.scrollIntoView({ block: 'start' });
          }
        }, mode === 'original' ? 700 : 150);
      } else if (mode === 'original' && curPage > 1) {
        setTimeout(function () { scrollToPage(curPage); }, 220);
      } else if (p.pct > 0.02) {
        setTimeout(function () {
          var h = document.documentElement.scrollHeight - window.innerHeight;
          if (h > 0) window.scrollTo(0, h * p.pct);
        }, 120);
      }
      updatePos();

      // 关键词提示
      if (jumpQ) {
        setTimeout(function () {
          var n = $$('#docBody mark, .ocrtxt mark').length;
          var pg = jumpPage > 0 ? ('第 ' + jumpPage + ' 页') : '';
          if (n) toast('已定位到「' + jumpQ + '」' + (pg ? ' · ' + pg : '') + ' · ' + n + ' 处高亮');
          else if (pg) toast('已定位到「' + jumpQ + '」' + pg);
        }, 1500);
      }
    }).catch(function (e) {
      $('#rdPaper').innerHTML = '<div class="loading"><p>加载失败：' + esc(e.message) + '</p></div>';
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();