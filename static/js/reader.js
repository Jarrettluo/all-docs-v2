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

  // 「从哪来的」：从管理页文档 tab / 热榜 / 检索结果点进来时，地址上会带
  // ?back=<来源地址>，返回箭头要回到那一页（而不是永远回书架）。
  // 只接受同源路径：back 是用户可改的参数，放任外部地址就是开放重定向。
  var BACK = '';
  (function () {
    try {
      var raw = new URLSearchParams(location.search).get('back') || '';
      if (!raw || raw.charAt(0) !== '/' || raw.charAt(1) === '/' ||
          raw.indexOf('\\') >= 0) return;
      var u = new URL(raw, location.origin);
      if (u.origin === location.origin) BACK = u.pathname + u.search + u.hash;
    } catch (e) {}
  })();

  // 读另一份文档的地址。分享模式（专题分享 = 压缩包）里，
  // 同专题的每一份都要走 /s/{token}/view?doc=id —— 走 /r/{id} 就是 302 去登录。
  // 非分享模式把 back 一路带下去：看完「下一篇」再点返回，仍回最开始那一页。
  function readHref(id) {
    if (SHARE) return PREFIX + '/s/' + SHARE + '/view?doc=' + encodeURIComponent(id);
    return PREFIX + '/r/' + id + (BACK ? '?back=' + encodeURIComponent(BACK) : '');
  }
  var doc = null;
  var pages = [];
  var curPage = 1;
  var mode = 'reflow';        // reflow | original
  var saveTimer = null;
  var tocObs = null;

  var PREF_KEY = 'ad-reader-pref';
  // mwZoom：重排模式的「版心缩放」，和原文模式的 PDF.zoom 互不相干
  var pref = { fs: 17, lh: 1.9, mw: 2, theme: 'light', mwZoom: 1 };
  var MW_BASE = [30, 34, 40];      // 窄 / 中 / 宽（em）
  var MW_ZOOM_MIN = 0.6, MW_ZOOM_MAX = 1.8;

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
    var base = MW_BASE[pref.mw] || 34;
    var z = pref.mwZoom || 1;
    // 上限要容得下「最宽预设(40em) × 最大缩放(1.8)=72em」，
    // 否则 180% 会被截断成 160%，显示和实际宽度不一致
    var w = Math.max(16, Math.min(80, Math.round(base * z)));
    document.documentElement.style.setProperty('--mw', w + 'em');
    document.body.classList.remove('theme-sepia', 'theme-dark');
    if (pref.theme === 'sepia') document.body.classList.add('theme-sepia');
    if (pref.theme === 'dark') document.body.classList.add('theme-dark');
    $('#fsVal').textContent = pref.fs;
    $('#lhVal').textContent = pref.lh.toFixed(1);
    $('#mwVal').textContent = [T("窄"), T("中"), T("宽")][pref.mw] || T("中");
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
    pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel', text: T("文本"),
    markdown: 'Markdown', html: T("网页"), image: T("图片"),
    patent: T("专利"), standard: T("标准"), courseware: T("课件"), contract: T("合同"),
    report: T("报告"), manual: T("手册"), other: T("文档")
  };

  // ---------- 渲染重排版 ----------
  function renderReflow(d, highlightQ) {
    var blocks = d.blocks && d.blocks.length ? d.blocks : [];
    var xlsxSheets = [];
    var body = document.createElement('div');
    body.className = 'doc-body yue';
    body.lang = 'zh';
    body.id = 'docBody';

    // 文档头部：只留标题（其余信息在顶栏与侧栏）
    var hero = document.createElement('header');
    hero.className = 'doc-hero';
    hero.innerHTML = '<h1>' + esc(d.display_title || d.title) + '</h1>';
    body.appendChild(hero);

    if (!blocks.length) {
      body.insertAdjacentHTML('beforeend',
        '<p class="noindent" style="color:var(--ink-4)">' +
        (d.status === 'failed' ? TF("解析失败：{0}", esc(d.error || '')) : T("暂无可用文本内容。")) + '</p>');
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
      } else if (t === 'xlsx') {
        // 表格交给 x-spreadsheet 渲染（见 renderSheetMode），这里只收集数据
        if (b.xsData) xlsxSheets.push(b.xsData);
        lastHead = '';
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
          im.alt = d.title || T("图片");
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

    if (xlsxSheets.length) {
      // 表格有自己的一整套界面（x-spreadsheet 自带 sheet 页签），
      // 不再套正文纸张、目录、文末导航
      renderSheetMode(d, xlsxSheets);
      return;
    }
    document.body.classList.remove('has-xlsx');
    buildToc(body);
    buildHeroMeta(d);
    appendDocNav(d);
  }

  // ---------- 表格专用模式（x-spreadsheet）----------
  // 布局照抄 Excel / WPS：
  //   - 占满整个内容区（不用正文版心）
  //   - sheet 页签在左下角（库自带的 bottombar，不是我们自己画的）
  //   - 没有"重排阅读 / 原文版面"切换（表格只有一种看法）
  var XS_LOADING = null;
  function ensureXSpreadsheet() {
    if (window.x_spreadsheet) return Promise.resolve(window.x_spreadsheet);
    if (XS_LOADING) return XS_LOADING;
    var base = PREFIX + '/static/vendor/xspreadsheet/';
    XS_LOADING = new Promise(function (resolve, reject) {
      var css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = base + 'xspreadsheet.css';
      document.head.appendChild(css);
      var js = document.createElement('script');
      js.src = base + 'xspreadsheet.js';
      js.onload = function () { resolve(window.x_spreadsheet); };
      js.onerror = function () { XS_LOADING = null; reject(new Error(T("表格组件加载失败"))); };
      document.head.appendChild(js);
    });
    return XS_LOADING;
  }

  function renderSheetMode(d, sheets) {
    document.body.classList.add('has-xlsx');
    var paper = $('#rdPaper');
    paper.innerHTML =
      TH("<div class=\"sheet-mode\" id=\"sheetMode\"><div class=\"sheet-host\" id=\"sheetHost\"><div class=\"sheet-loading\">正在装载表格…</div></div></div>");

    ensureXSpreadsheet().then(function (xs) {
      var host = document.getElementById('sheetHost');
      if (!host) return;
      host.innerHTML = '';
      var measure = function () {
        var r = host.getBoundingClientRect();
        return { w: Math.max(320, r.width), h: Math.max(320, r.height) };
      };
      var box = measure();
      var book = xs(host, {
        mode: 'read',              // 只读：能选中、能滚动、能切 sheet，不能改
        showToolbar: false,
        showContextmenu: false,
        showBottombar: true,       // 左下角的 sheet 页签
        view: {
          height: function () { return measure().h; },
          width: function () { return measure().w; }
        }
      });
      book.loadData(sheets);

      // 窗口尺寸变化 / 侧栏开合 → 重新量一次
      var rt = null;
      window.addEventListener('resize', function () {
        clearTimeout(rt);
        rt = setTimeout(function () { try { book.resize(); } catch (e) {} }, 180);
      });
    }).catch(function (e) {
      var host = document.getElementById('sheetHost');
      if (host) host.innerHTML = TH("<div class=\"sheet-loading\">表格装载失败：{0}</div>", esc(e.message));
    });
  }

  function buildToc(body) {
    var heads = $$('h2[data-lvl], h3[data-lvl], h4[data-lvl]', body).slice(0, 300);
    if (!heads.length) {
      $('#rdToc').innerHTML = TH("<p style=\"font-size:12px;color:var(--ink-4);padding:4px 9px\">无标题结构</p>");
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
      $('#rdToc').innerHTML = TH("<p style=\"font-size:12px;color:var(--ink-4);padding:4px 9px\">无标题结构</p>");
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
      [T("类型"), KIND_LABEL[d.kind] || d.kind],
      [T("页数"), d.page_count ? TF("{0} 页", d.page_count) : '—'],
      [T("入库"), (d.created_at || '').slice(0, 10)]
    ];
    $('#rdFacts').innerHTML = facts.map(function (f) {
      return '<dt>' + esc(f[0]) + '</dt><dd title="' + esc(f[1]) + '">' + esc(f[1]) + '</dd>';
    }).join('');

    var sibs = d.siblings || [];
    $('#sibBlock').hidden = !sibs.length;
    if (sibs.length) {
      $('#rdSibs').innerHTML = sibs.map(function (s, i) {
        return '<a class="sib" href="' + readHref(s.id) + '"><i>' + String(i + 1).padStart(2, '0') + '</i>' +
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
        ? TH("<a class=\"dn dn-prev\" href=\"{0}\"><span class=\"dn-k\">← 上一篇</span><span class=\"dn-t\">{1}</span></a>", readHref(prev.id), esc(prev.title))
        : '<span class="dn dn-empty"></span>') +
      (next
        ? TH("<a class=\"dn dn-next\" href=\"{0}\"><span class=\"dn-k\">下一篇 →</span><span class=\"dn-t\">{1}</span></a>", readHref(next.id), esc(next.title))
        : '<span class="dn dn-empty"></span>');
    paper.appendChild(nav);
  }

  // 由服务端转 PDF 后再交给 pdf.js 的格式。
  // 注意：xlsx/xls/csv 不在这里——表格有原生渲染（HTML 表格 + sheet 页签），
  // 转 PDF 会把 sheet 边界冲散、宽表切成一堆页，反而更差。
  var OFFICE_EXTS = { pptx: 1, ppt: 1, dps: 1, docx: 1, doc: 1 };
  var SHEET_EXTS = { xlsx: 1, xls: 1, csv: 1, et: 1 };
  function isSheetExt(ext) {
    return !!SHEET_EXTS[String(ext || '').toLowerCase()];
  }
  function isOfficeExt(ext) {
    return !!OFFICE_EXTS[String(ext || '').toLowerCase()];
  }

  function isHtmlExt(ext) {
    var e = String(ext || '').toLowerCase();
    return e === 'html' || e === 'htm';
  }

  // ---------- 原文模式（HTML）----------
  // 用户上传的是完整的网页：内联样式、渐变、响应式布局、内联脚本。
  // 转 PDF 会把响应式布局压平成固定宽度，脚本交互也全丢，所以直接跑原页面。
  //
  // 安全边界靠 iframe 的 sandbox：
  //   allow-scripts      → 页面自己的 JS 能跑（模态框之类还能用）
  //   不给 allow-same-origin → 拿到不透明源，读不到本站 cookie / localStorage，
  //                            也碰不到父页面 DOM
  // 再加后端 /raw-html 上的短期签名（绑死 doc_id、30 分钟过期）。
  function renderOriginalHtml(d) {
    var paper = $('#rdPaper');
    if (!d.htmlToken) {
      paper.innerHTML = TH("<div class=\"loading\"><p>缺少预览凭证，请刷新页面重试</p></div>");
      return;
    }
    var src = PREFIX + '/api/doc/' + d.id + '/raw-html?t=' + encodeURIComponent(d.htmlToken);
    paper.innerHTML =
      '<div class="html-wrap" id="htmlWrap">' +
        '<iframe id="htmlFrame" class="html-frame" ' +
          'sandbox="allow-scripts allow-forms allow-popups allow-modals" ' +
          'referrerpolicy="no-referrer" ' +
          'src="' + src + '" title="' + esc(d.display_title || d.title) + '"></iframe>' +
      '</div>';

    var frame = $('#htmlFrame');
    frame.addEventListener('load', function () {
      // 让 iframe 高度贴合内容（同源拿不到，只能给足高度让它内部滚动）
      try {
        var doc2 = frame.contentDocument;
        if (doc2 && doc2.documentElement) {
          var h = doc2.documentElement.scrollHeight;
          if (h > 200) frame.style.minHeight = Math.min(h + 40, 20000) + 'px';
        }
      } catch (e) { /* 跨源时正常抛出，忽略 */ }
    });
  }

  // ---------- 原文模式（PDF）----------
  function renderOriginal(d, jumpQ, jumpPage) {
    var paper = $('#rdPaper');
    var total = d.page_count || 0;
    if (!total) {
      paper.innerHTML = TH("<div class=\"loading\"><p>此文档没有分页原文</p></div>");
      return;
    }

    // HTML 有自己的渲染方式（沙箱 iframe），不走分页那套
    if (isHtmlExt(d.ext)) {
      return renderOriginalHtml(d);
    }

    // 走 pdf.js 的条件：PDF 原件，或 Office（pptx/docx/xlsx）——
    // 后端会把它们转成 PDF，由 /raw 直出，前端就能共用同一套能力
    // （缩放、选字、按需取页）。只有图片还留在旧的服务端渲染路径。
    var pdfLike = (d.ext === 'pdf') || isOfficeExt(d.ext);
    if (!pdfLike) {
      return renderOriginalLegacy(d, jumpQ, jumpPage);
    }

    paper.innerHTML =
      TH("<div class=\"orig-wrap\" id=\"origWrap\"><div class=\"orig-loading\" id=\"origLoading\"><div class=\"spinner\"></div><p>正在装载 PDF…</p></div></div>");
    var wrap = $('#origWrap');

    PDF.docId = d.id;
    PDF.rendered = {};
    PDF.rendering = {};
    PDF.near = {};
    PDF.scrolling = false;
    PDF.pages = [];
    PDF.zoom = PDF.zoom || 1;
    PDF.total = total;
    PDF.jumpQ = jumpQ || '';
    PDF.jumpPage = jumpPage || 0;

    buildPageToc(d, jumpQ, jumpPage);
    appendDocNav(d);

    ensurePdfJs().then(function (lib) {
      var vbase = PREFIX + '/static/vendor/pdfjs/';
      var task = lib.getDocument({
        url: withShare(PREFIX + '/api/doc/' + d.id + '/raw'),
        cMapUrl: vbase + 'cmaps/',
        cMapPacked: true,
        standardFontDataUrl: vbase + 'standard_fonts/',
        wasmUrl: vbase + 'wasm/',      // 6.x 起 JBIG2/JPEG2000/QCMS 走 wasm
        iccUrl: vbase + 'iccs/',
        withCredentials: true
      });
      return task.promise;
    }).then(function (pdf) {
      PDF.doc = pdf;
      var realTotal = pdf.numPages || total;
      PDF.total = realTotal;
      if (realTotal !== d.page_count) {
        // 页数与库记录不一致时以 PDF 为准（继续用真实页数）
        total = realTotal;
      }
      // 取全部页的真实尺寸。
      // 扫描件的每页裁切尺寸往往不一致（实测某书宽 250~683pt、高 388~1004pt，
      // 差 2.7 倍），若统一按第 1 页尺寸占位，canvas 被拉伸而文字层仍按真实
      // 尺寸排版 → 选中高亮和字偏离，越往后越明显。
      // 301 页实测仅 130ms，完全值得。
      return measureAll(pdf).then(function (dims) {
        PDF.dims = dims;
        PDF.blank = { w: dims[0][0], h: dims[0][1] };
        return true;
      });
    }).then(function () {
      buildPlaceholders(wrap, total);
      $('#origLoading') && $('#origLoading').remove();
      bindOriginalIO(wrap);
      syncZoomBar();
      syncTypeBtn();
      curPage = Math.min(curPage, PDF.total || curPage);
      updatePos();          // PDF 的真实页数到手后重算「n / N 页」和进度条
      if (jumpPage > 0) setTimeout(function () { scrollToPage(jumpPage); }, 80);
    }).catch(function (e) {
      var box = $('#origLoading');
      if (box) {
        box.innerHTML = TH("<p style=\"color:#a33\">PDF 装载失败：{0}</p><p style=\"font-size:12px;color:var(--ink-4)\">可尝试切换到「重排阅读」</p>", esc(e && e.message || e));
      }
    });

    // 检索跳转：自动展开命中页文字
    if (jumpQ && jumpPage > 0) {
      setTimeout(function () { expandPageText(jumpPage); }, 1400);
    }
  }

  // ---------- pdf.js 基础设施 ----------
  var PDF = window.__PDF = {   // __PDF 仅用于调试探针，不影响逻辑
    lib: null, doc: null, docId: '', total: 0,
    blank: { w: 595, h: 842 },
    zoom: 1, rendered: {}, rendering: {}, heights: {},
    io: null, jumpQ: '', jumpPage: 0
  };

  // pdf.js 6.x 只发 ESM（.mjs），用动态 import 加载。
  // 好处：TextLayer 类内部会自己回填 PDF 内嵌字体、自己算 --font-height
  // 和 --scale-x，不再需要外部补偿（旧版是靠 sans-serif + scaleX 凑宽度，
  // 标题这种大字一眼就能看出错位）。
  var PDFJS_LOADING = null;
  var PDFJS_VER = '6.5.438';
  function ensurePdfJs() {
    if (window.pdfjsLib) return Promise.resolve(window.pdfjsLib);
    if (PDFJS_LOADING) return PDFJS_LOADING;
    var base = PREFIX + '/static/vendor/pdfjs/';
    PDFJS_LOADING = import(base + 'pdf.min.mjs').then(function (mod) {
      mod.GlobalWorkerOptions.workerSrc = base + 'pdf.worker.min.mjs';
      window.pdfjsLib = mod;
      return mod;
    }).catch(function (e) {
      PDFJS_LOADING = null;
      throw new Error(TF("pdf.js {0} 加载失败：{1}", PDFJS_VER, e && e.message || e));
    });
    return PDFJS_LOADING;
  }

  // 批量取每页 viewport 尺寸（pt），index 0 = 第 1 页
  function measureAll(pdf) {
    var n = pdf.numPages;
    var out = new Array(n);
    var i = 1;
    function step() {
      if (i > n) return Promise.resolve(out);
      return pdf.getPage(i).then(function (pg) {
        var vp = pg.getViewport({ scale: 1 });
        out[i - 1] = [+vp.width.toFixed(2), +vp.height.toFixed(2)];
        i++;
        return step();
      });
    }
    return step();
  }

  // 按「容器可用宽度 / 该页原始宽度」算该页缩放，保证每页都能整幅显示
  function pageScale(pno) {
    var paper = $('#rdPaper');
    var avail = Math.max(240, (paper ? paper.clientWidth : 800) - 2);
    var d = (PDF.dims && PDF.dims[pno - 1]) || PDF.blank;
    return (avail / Math.max(d[0], 1)) * PDF.zoom;
  }

  // 每页自己的尺寸（不是全书统一），占位与渲染都用它
  function pageSize(pno) {
    var d = (PDF.dims && PDF.dims[pno - 1]) || PDF.blank;
    var sc = pageScale(pno);
    return { w: Math.round(d[0] * sc), h: Math.round(d[1] * sc) };
  }

  // 累计偏移表：用于 O(log n) 定位当前页（各页高度不同，不能再用等比除法）
  function rebuildOffsets() {
    var gap = PDF.pageGap || 14;
    var arr = [0];
    var acc = 0;
    for (var i = 1; i <= PDF.total; i++) {
      acc += pageSize(i).h + gap;
      arr.push(acc);
    }
    PDF.offsets = arr;
  }

  function readGap(wrap) {
    try {
      var g = parseFloat(getComputedStyle(wrap).rowGap || getComputedStyle(wrap).gap || '0');
      return isFinite(g) ? g : 14;
    } catch (e) { return 14; }
  }

  function buildPlaceholders(wrap, total) {
    PDF.pageGap = readGap(wrap);
    rebuildOffsets();
    var frag = document.createDocumentFragment();
    for (var i = 1; i <= total; i++) {
      var sz = pageSize(i);
      var div = document.createElement('div');
      div.className = 'orig-page';
      div.id = 'op-' + i;
      div.setAttribute('data-page', i);
      div.style.width = sz.w + 'px';
      div.style.height = sz.h + 'px';
      div.innerHTML =
        TH("<div class=\"pg-skel\"><span>{0}</span></div><span class=\"pno\">{1} / {2}</span><button class=\"ocrbtn\" data-ocr=\"{3}\">查看文字</button><div class=\"ocrtxt\" id=\"ocrtxt-{4}\"></div>", i, i, total, i, i);
      frag.appendChild(div);
    }
    wrap.appendChild(frag);

    wrap.addEventListener('click', function (e) {
      var b = e.target.closest('[data-ocr]');
      if (!b) return;
      expandPageText(Number(b.getAttribute('data-ocr')));
    });
  }

  function bindOriginalIO(wrap) {
    if (PDF.io) PDF.io.disconnect();
    PDF.near = {};
    // 预渲染带宽收窄到 80%：原来是 120%，等于视口外还要多备 2.4 屏，
    // 快速滚动时会被动渲染一大堆马上又要卸载的页。
    var opts = { root: null, rootMargin: '80% 0px 80% 0px', threshold: 0 };
    PDF.io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        var pno = Number(en.target.getAttribute('data-page'));
        PDF.near[pno] = en.isIntersecting;
        // 离开视口立即释放位图（不等渲染完成判断）
        if (!en.isIntersecting && PDF.rendered[pno]) unrenderPage(pno);
      });
      pump();
    }, opts);
    $$('.orig-page', wrap).forEach(function (p) { PDF.io.observe(p); });

    // 位置追踪：不看 intersectionRatio（超高页面在窄带里比例永远很小，
    // 285 页的书 ratio 只有 0.07，用 >0.35 判会永远停在第一页），
    // 改为滚动时找「跨过视口中线」的那一页。
    if (!PDF.trackBound) window.addEventListener('scroll', function () {
      markScrolling();
      trackPage();
    }, { passive: true });
    PDF.trackBound = true;
    setTimeout(trackPage, 120);
  }

  function updateVisiblePage() { /* 交给 trackPage */ }

  // 渲染泵：只在滚动停下来时工作，最多 2 个并发，按离当前页的距离排队。
  // 不做这件事的话，一次快速拖动会把沿途每一页都排进渲染队列，
  // 主线程被 canvas 绘制占满（实测 40 次滚动 25 秒）。
  function pump() {
    if (PDF.scrolling || !PDF.doc) return;
    var active = Object.keys(PDF.rendering).length;
    if (active >= 2) return;
    var cands = Object.keys(PDF.near || {})
      .filter(function (k) { return PDF.near[k] && !PDF.rendered[k] && !PDF.rendering[k]; })
      .map(Number)
      .sort(function (a, b) { return Math.abs(a - curPage) - Math.abs(b - curPage); });
    for (var i = 0; i < cands.length && active < 2; i++) {
      renderPage(cands[i]);
      active = Object.keys(PDF.rendering).length;
    }
  }

  function markScrolling() {
    PDF.scrolling = true;
    clearTimeout(PDF.scrollTimer);
    PDF.scrollTimer = setTimeout(function () {
      PDF.scrolling = false;
      pump();
    }, 140);
  }

  // 页码追踪必须是 O(1)：早期实现遍历全部 285 个 .orig-page 并逐页
  // getBoundingClientRect()，等于每帧强制 285 次同步布局，滚动直接卡死
  // （实测 40 步滚动 23 秒）。页面等高时用偏移量直接算，只有尺寸异常的
  // 少数页才回退到逐页测量。
  var trackRaf = 0;
  function trackPage() {
    if (mode !== 'original') return;
    if (trackRaf) return;
    trackRaf = requestAnimationFrame(function () {
      trackRaf = 0;
      var wrap = $('#origWrap');
      if (!wrap || !wrap.children.length) return;
      var n = wrap.children.length;
      var mid = window.scrollY + window.innerHeight / 2;

      var offs = PDF.offsets;
      var best = 0;
      if (offs && offs.length > n) {
        // 各页高度不同 → 在累计偏移表上二分（O(log n)，仍是常数级开销）
        var lo0 = 0, hi0 = n - 1;
        while (lo0 <= hi0) {
          var m0 = (lo0 + hi0) >> 1;
          if (offs[m0 + 1] <= mid) lo0 = m0 + 1;
          else if (offs[m0] > mid) hi0 = m0 - 1;
          else { best = m0 + 1; break; }
        }
        if (!best) best = Math.min(n, Math.max(1, lo0 + 1));
      } else {
        // 回退路径（极少）：只在高度未知时逐页量
        var lo = 0, hi = n - 1;
        while (lo <= hi) {
          var m = (lo + hi) >> 1;
          var r = wrap.children[m].getBoundingClientRect();
          if (r.bottom < mid) lo = m + 1;
          else if (r.top > mid) hi = m - 1;
          else { best = m + 1; break; }
        }
        if (!best) best = Math.min(n, Math.max(1, lo + 1));
      }
      if (best && best !== curPage) {
        curPage = best;
        updatePos();
      }
    });
  }

  // 真正把某一页画出来（canvas + 文字层）
  function renderPage(pno) {
    if (!PDF.doc || PDF.rendered[pno] || PDF.rendering[pno]) return;
    var el = document.getElementById('op-' + pno);
    if (!el) return;
    PDF.rendering[pno] = 1;

    PDF.doc.getPage(pno).then(function (page) {
      var scale = pageScale(pno);          // 按本页原始尺寸算，不再用第 1 页
      var vp = page.getViewport({ scale: scale });
      var dpr = Math.min(window.devicePixelRatio || 1, 2);

      var canvas = document.createElement('canvas');
      canvas.width = Math.floor(vp.width * dpr);
      canvas.height = Math.floor(vp.height * dpr);
      // 关键：必须用精确 CSS 像素宽高，不能 width:100%。
      // 用 100% 会被容器拉伸，而 pdf.js 的文字层是按 viewport 原尺寸
      // 绝对定位的 → 两者比例不一致，选中高亮就和字错位。
      canvas.style.width = vp.width + 'px';
      canvas.style.height = vp.height + 'px';
      canvas.className = 'pg-canvas';

      // 容器尺寸也按实际 viewport 校正（占位是按 dims 估的，可能有取整误差）
      el.style.width = Math.round(vp.width) + 'px';
      el.style.height = Math.round(vp.height) + 'px';
      // 6.x 的 TextLayer 依赖这个变量算字号与字符宽度
      el.style.setProperty('--total-scale-factor', String(scale));

      var ctx = canvas.getContext('2d', { alpha: false });
      var rt = page.render({
        canvasContext: ctx,
        viewport: vp,
        transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null
      });

      return rt.promise.then(function () {
        var skel = el.querySelector('.pg-skel');
        if (skel) skel.remove();
        var old = el.querySelector('.pg-canvas');
        if (old) old.remove();
        el.insertBefore(canvas, el.firstChild);

        // 文字层：直接用 pdf.js 6.x 的 TextLayer 类（选中/复制/高亮/字体
        // 回填/字符宽度补偿全在它内部完成，外部不要再干预）。
        // 唯一要做的：把 --total-scale-factor 告诉它（6.x 比 3.x 的
        // --scale-factor 多算了 outputScale，所以由容器传下去）。
        return page.getTextContent().then(function (tc) {
          if (!tc.items || !tc.items.length) return;
          var tl = document.createElement('div');
          tl.className = 'textLayer';
          el.insertBefore(tl, canvas.nextSibling);
          var tlTask = new window.pdfjsLib.TextLayer({
            textContentSource: tc,
            container: tl,
            viewport: vp
          });
          return tlTask.render();
        });
      }).then(function () {
        delete PDF.rendering[pno];
        // 渲染是异步的：等画完这一页可能早就滚走了，别再留着占内存
        if (!PDF.near[pno]) { unrenderPage(pno); pump(); return; }
        PDF.rendered[pno] = { canvas: canvas };
        pump();
      });
    }).catch(function (e) {
      delete PDF.rendering[pno];
      PDF.fails = (PDF.fails || 0) + 1;
      if (window.console) console.warn('render page ' + pno + ' failed', e && e.message);
      pump();
    });
  }

  // 卸载：把 canvas 尺寸清零，让浏览器回收位图内存
  function unrenderPage(pno) {
    var el = document.getElementById('op-' + pno);
    if (!el) return;
    var c = el.querySelector('.pg-canvas');
    if (c) { c.width = 0; c.height = 0; c.remove(); }
    var tl = el.querySelector('.textLayer');
    if (tl) tl.remove();
    var skel = el.querySelector('.pg-skel');
    if (!skel) {
      var s = document.createElement('div');
      s.className = 'pg-skel';
      s.innerHTML = '<span>' + pno + '</span>';
      el.insertBefore(s, el.firstChild);
    }
    delete PDF.rendered[pno];
    delete PDF.rendering[pno];
  }

  // 缩放：重算所有占位高度并重绘可见页
  function applyZoom(z) {
    PDF.zoom = Math.min(4, Math.max(0.6, z));
    Object.keys(PDF.rendered).forEach(function (k) { unrenderPage(Number(k)); });
    var wrap = $('#origWrap');
    if (!wrap) return;
    rebuildOffsets();   // 尺寸变了，偏移表要重算
    $$('.orig-page', wrap).forEach(function (el) {
      var sz = pageSize(Number(el.getAttribute('data-page')));
      el.style.aspectRatio = '';
      el.style.width = sz.w + 'px';
      el.style.height = sz.h + 'px';
    });
    syncZoomBar();
    // 缩放会改变每页高度，滚动位置会漂移；锚定回当前页（瞬时）
    var keep = curPage || 1;
    var el2 = document.getElementById('op-' + keep);
    if (el2) {
      var root = document.documentElement;
      var prevBe = root.style.scrollBehavior;
      root.style.scrollBehavior = 'auto';
      el2.scrollIntoView({ behavior: 'instant', block: 'start' });
      root.style.scrollBehavior = prevBe || '';
      // 元素比视口宽时 scrollIntoView 会顺带横向居中，左边缘就滚没了；
      // 放大后应从左边开始看，强制归零。
      document.documentElement.scrollLeft = 0;
    }
    PDF.near = PDF.near || {};
    var vh = window.innerHeight;
    $$('.orig-page', wrap).forEach(function (el) {
      var r = el.getBoundingClientRect();
      PDF.near[Number(el.getAttribute('data-page'))] = (r.bottom > -vh * 0.8 && r.top < vh * 1.8);
    });
    pump();
  }

  function syncZoomBar() {
    var bar = $('#zoomBar');
    if (!bar) return;
    if (mode === 'original' && isHtmlExt(doc && doc.ext)) {
      bar.hidden = true;          // HTML 由页面自身决定布局，缩放无意义
    } else if (mode === 'original') {
      // 原文模式：要有 PDF 才能缩放
      bar.hidden = !PDF.doc;
    } else {
      // 重排模式：手机端 .paper 是满宽（max-width:100%），调版心没有效果，
      // 与其留个按了没反应的按钮，不如直接藏起来
      bar.hidden = isMobileSide();
    }
    var v = $('#zoomVal');
    if (!v) return;
    if (mode === 'original') {
      v.textContent = Math.round(PDF.zoom * 100) + '%';
      v.title = T("点击还原 100%");
    } else {
      v.textContent = Math.round((pref.mwZoom || 1) * 100) + '%';
      v.title = T("版心宽度 · 点击还原 100%");
    }
  }

  // 统一「查看文字」入口（虚拟滚动下每页按钮仍在）
  function expandPageText(pno) {
    var box = document.getElementById('ocrtxt-' + pno);
    var pageEl = document.getElementById('op-' + pno);
    var btn = pageEl && pageEl.querySelector('[data-ocr]');
    if (!box || !pageEl || !btn) return;
    if (pageEl.classList.contains('show-ocr')) {
      pageEl.classList.remove('show-ocr');
      btn.textContent = T("查看文字");
      PDF.offsets = null;   // 高度变了，偏移表作废，回退到 DOM 实测
      return;
    }
    function fill(text) {
      box.innerHTML = '';
      var q = PDF.jumpQ;
      if (q) {
        var terms = [];
        q.split(/[\s,，、]+/).forEach(function (t) {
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
      btn.textContent = T("收起文字");
      PDF.offsets = null;   // 同上：展开后这一页变高，等比偏移不再成立
    }
    if (box.getAttribute('data-loaded')) {
      fill(box.getAttribute('data-text') || '');
      revealOcr(box);
      return;
    }
    box.textContent = T("加载中…");
    api('/doc/' + PDF.docId + '/page/' + pno).then(function (r) {
      box.setAttribute('data-loaded', '1');
      box.setAttribute('data-text', r.text || T("（本页无可提取文字）"));
      fill(r.text || T("（本页无可提取文字）"));
      revealOcr(box);
    });
  }

  // 文字块是接在整页图片下方的：一页图片往往比屏幕还高，
  // 展开后如果停在原处，用户看到的是「点了按钮但什么都没出现」。
  // 这里把文字块顶部带进视口（留一点上下文）。
  function revealOcr(box) {
    if (!box) return;
    var r = box.getBoundingClientRect();
    var vh = window.innerHeight;
    // 已经在视口里就不用动
    if (r.top >= 0 && r.top < vh * 0.75) return;
    var root = document.documentElement;
    var prevBe = root.style.scrollBehavior;
    root.style.scrollBehavior = 'auto';
    window.scrollTo(0, Math.max(0, window.scrollY + r.top - 80));
    root.style.scrollBehavior = prevBe || '';
  }

  // 非 PDF 的原文模式（Office 预览走服务端渲染，逻辑沿用旧实现）
  function renderOriginalLegacy(d, jumpQ, jumpPage) {
    var paper = $('#rdPaper');
    paper.innerHTML = '<div class="orig-wrap" id="origWrap"></div>';
    var wrap = $('#origWrap');
    var total = d.page_count || 0;
    var frag = document.createDocumentFragment();
    for (var i = 1; i <= total; i++) {
      var div = document.createElement('div');
      div.className = 'orig-page';
      div.id = 'op-' + i;
      div.setAttribute('data-page', i);
      div.innerHTML = TH("<img loading=\"lazy\" src=\"{0}\" alt=\"第 {1} 页\"><span class=\"pno\">{2} / {3}</span>", withShare(PREFIX + '/api/doc/' + d.id + '/render/' + i + '?w=1400'), i, i, total);
      frag.appendChild(div);
    }
    wrap.appendChild(frag);
    buildPageToc(d, jumpQ, jumpPage);
    appendDocNav(d);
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
      html += TH("<a href=\"#op-{0}\" class=\"pg{1}\" data-pg=\"{2}\"><span class=\"pg-n\">{3}</span><span class=\"pg-t\">第 {4} 页</span></a>", i, hitSet[i] ? ' hit' : '', i, i, i);
    }
    $('#rdToc').innerHTML = html || TH("<p style=\"font-size:12px;color:var(--ink-4);padding:4px 9px\">无分页</p>");
    $$('#rdToc a').forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        var pg = Number(a.getAttribute('data-pg'));
        if (document.getElementById('op-' + pg)) {
          scrollToPage(pg);
          if (isMobileSide()) closeSide();   // 手机端覆盖式，跳完收起；桌面保持
        }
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
  // HTML 整页渲染时，翻页按钮没有意义，直接藏起来
  function syncPager() {
    var hide = (mode === 'original') && isHtmlExt(doc && doc.ext);
    ['prevPage', 'nextPage'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.hidden = hide;
    });
    var pos = document.querySelector('.rd-pos');
    if (pos) pos.classList.toggle('no-pager', hide);
    // HTML 是整页、自己带滚动：阅读器的浮层底栏会压住原页面底部
    // （实测把原型稿的 tabbar 盖住了），直接整条藏掉。
    document.body.classList.toggle('html-mode', hide);
  }

  function updatePos() {
    if (mode === 'original' && isHtmlExt(doc && doc.ext)) {
      // HTML 是完整网页，页面自身滚动，没有"第 N 页"这回事
      $('#posText').textContent = T("整页");
      $('#miniBar').style.width = '100%';
      $('#rdBar').style.width = '100%';
      scheduleSave();
      return;
    }
    if (mode === 'original') {
      // Office 的页数以转换后的 PDF 为准（库里记的是解析时的旧值，
      // 例如某个 docx 记为 1 页、实际转出 4 页）
      var total = PDF.total || (doc && doc.page_count) || 1;
      $('#posText').textContent = TF("{0} / {1} 页", curPage, total);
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
    if (!el) return;
    // 远距离（跨几十页以上）不能 smooth：虚拟滚动下目标页还没渲染，
    // 平滑滚动会沿占位块一路爬过去，几百页要滚十几秒。
    var r = el.getBoundingClientRect();
    var far = Math.abs(r.top) > window.innerHeight * 3;
    if (far) {
      // 关键：html 上有 scroll-behavior:smooth，behavior:'auto' 也会走动画。
      // 必须临时把 CSS 也关掉，才能真正瞬移。
      var root = document.documentElement;
      var prev = root.style.scrollBehavior;
      root.style.scrollBehavior = 'auto';
      try { el.scrollIntoView({ behavior: 'instant', block: 'start' }); }
      catch (e) { el.scrollIntoView(true); }
      root.style.scrollBehavior = prev || '';
      document.documentElement.scrollLeft = 0;
      curPage = p;
      updatePos();
      return;
    }
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // ---------- 全屏演示 ----------
  // 只显示当前页，翻页交给键盘；点击一次给出 1 秒操作提示。
  // 不复用正文的 .orig-page 虚拟滚动：演示态要独立画布、独立页码，
  // 退出后正文原样还在。
  var PRES = { on: false, html: false, page: 1, total: 0,
               rendering: false, want: 0, hintTimer: null, movingTimer: null };

  function presentSupported() {
    if (!doc) return false;
    // HTML 走另一条路：不画 canvas，直接把原网页铺满（见 presentEnterHtml）
    if (isHtmlExt(doc.ext)) return true;
    return !!(doc.page_count && (doc.ext === 'pdf' || isOfficeExt(doc.ext)));
  }

  function presentEnter() {
    if (!presentSupported()) {
      toast(T("该文档暂不支持全屏演示"));
      return;
    }
    // HTML 文档：直接把原网页全屏，不经过 pdf.js
    if (isHtmlExt(doc.ext)) { presentEnterHtml(); return; }
    if (!PDF.doc) {
      toast(T("该文档暂不支持全屏演示"));
      return;
    }
    PRES.on = true;
    PRES.total = PDF.total || doc.page_count || 1;
    PRES.page = Math.min(PRES.total, Math.max(1, curPage || 1));

    var layer = $('#presentLayer');
    layer.hidden = false;
    document.body.classList.add('presenting');
    // 底层正文有几十万像素高，滚动条是浏览器画在视口边缘的，
    // 覆盖层盖不住它 —— 必须在 html 上也锁死滚动。
    document.documentElement.classList.add('present-root');

    // 真·全屏（浏览器允许时）；被拒绝也只留覆盖层，不影响使用
    var el = document.documentElement;
    var req = el.requestFullscreen || el.webkitRequestFullscreen || el.msRequestFullscreen;
    if (req) {
      try { req.call(el).catch(function () {}); } catch (e) {}
    }

    presentRender().then(function () { presentHint(presentHintText()); });
    presBindKeys(true);
  }

  // 演示模式的提示文案：手机上没有键盘，只说「滑动」；
  // 桌面说键盘。别让手机用户看到「← → 或空格」然后发现划不动。
  function presentHintText(html) {
    if (html) return T("Esc 退出演示");
    var touch = window.matchMedia('(pointer: coarse)').matches
      || ('ontouchstart' in window && window.matchMedia('(max-width: 820px)').matches);
    return touch ? T("左右滑动翻页 · 点左上角退出") : T("← → 或空格翻页 · Esc 退出");
  }

  // ---------- HTML 全屏演示 ----------
  //
  // 为什么不走 canvas 翻页：HTML 是响应式网页，压成固定画布会变形，
  // 而且内联脚本的交互（演示 HTML 通常就是要演示交互）全会丢。
  // 直接把原网页铺满视口，保留一切样式与脚本。
  //
  // iframe 的 sandbox 与原文模式保持一致：给 allow-scripts（页面自己的 JS 能跑），
  // 不给 allow-same-origin（不透明源，碰不到本站 cookie / localStorage / 父页 DOM）。
  function presentEnterHtml() {
    var token = doc.htmlToken;
    if (!token) {
      toast(T("缺少预览凭证，请刷新页面后重试"));
      return;
    }
    PRES.on = true;
    PRES.html = true;

    var layer = $('#presentLayer');
    var box = $('#presentHtml');
    var canvas = $('#presentCanvas');
    layer.hidden = false;
    if (canvas) canvas.style.display = 'none';   // 别让上一位数留下的画布露出来
    box.hidden = false;
    box.innerHTML =
      '<iframe class="present-frame" ' +
        'sandbox="allow-scripts allow-forms allow-popups allow-modals" ' +
        'referrerpolicy="no-referrer" ' +
        'src="' + PREFIX + '/api/doc/' + doc.id + '/raw-html?t=' +
        encodeURIComponent(token) + '" title="' + esc(doc.display_title || doc.title) + '"></iframe>';

    document.body.classList.add('presenting');
    document.documentElement.classList.add('present-root');

    var el = document.documentElement;
    var req = el.requestFullscreen || el.webkitRequestFullscreen || el.msRequestFullscreen;
    if (req) {
      try { req.call(el).catch(function () {}); } catch (e) {}
    }
    // HTML 没有「下一页」，键盘提示也不同
    presentHint(presentHintText(true));
    presBindKeys(true);
    var pno = $('#presentPno');
    if (pno) pno.textContent = '';
  }

  function presentExitHtml() {
    PRES.html = false;
    var box = $('#presentHtml');
    if (box) { box.hidden = true; box.innerHTML = ''; }
    var canvas = $('#presentCanvas');
    if (canvas) canvas.style.display = '';
  }

  function presentExit() {
    if (!PRES.on) return;
    if (PRES.html) presentExitHtml();
    PRES.on = false;
    presBindKeys(false);
    var layer = $('#presentLayer');
    if (layer) layer.hidden = true;
    document.body.classList.remove('presenting');
    document.documentElement.classList.remove('present-root');
    if (document.fullscreenElement || document.webkitFullscreenElement) {
      var ex = document.exitFullscreen || document.webkitExitFullscreen || document.msExitFullscreen;
      if (ex) { try { ex.call(document).catch(function () {}); } catch (e) {} }
    }
    // 回到正文时对齐到演示停留的那一页
    curPage = PRES.page;
    if (mode === 'original') scrollToPage(PRES.page);
    updatePos();
  }

  function presentGo(delta) {
    if (!PRES.on) return;
    var next = Math.min(PRES.total, Math.max(1, PRES.page + delta));
    if (next === PRES.page) return;
    PRES.page = next;
    presentRender();
    presentMoving();
  }

  // 把当前页按「适应屏幕」画到演示画布上
  function presentRender() {
    var pno = PRES.page;
    PRES.want = pno;
    if (PRES.rendering) return Promise.resolve();
    PRES.rendering = true;
    return PDF.doc.getPage(pno).then(function (page) {
      var vw = window.innerWidth, vh = window.innerHeight;
      var base = page.getViewport({ scale: 1 });
      // 留一点边距，页面不顶到屏幕边缘
      var fit = Math.min((vw - 24) / base.width, (vh - 24) / base.height);
      var vp = page.getViewport({ scale: fit });
      var dpr = Math.min(window.devicePixelRatio || 1, 2);

      var canvas = $('#presentCanvas');
      canvas.width = Math.floor(vp.width * dpr);
      canvas.height = Math.floor(vp.height * dpr);
      canvas.style.width = Math.round(vp.width) + 'px';
      canvas.style.height = Math.round(vp.height) + 'px';

      var ctx = canvas.getContext('2d', { alpha: false });
      return page.render({
        canvasContext: ctx,
        viewport: vp,
        transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null
      }).promise;
    }).then(function () {
      PRES.rendering = false;
      // 渲染期间又翻页了 → 补画最新的那页
      if (PRES.want !== PRES.page) return presentRender();
      var pno2 = $('#presentPno');
      if (pno2) pno2.textContent = PRES.page + ' / ' + PRES.total;
    }).catch(function (e) {
      PRES.rendering = false;
      if (window.console) console.warn('present render failed', e && e.message);
    });
  }

  function presentHint(text) {
    var h = $('#presentHint');
    if (!h) return;
    h.textContent = text;
    h.classList.add('show');
    clearTimeout(PRES.hintTimer);
    PRES.hintTimer = setTimeout(function () { h.classList.remove('show'); }, 1000);
  }

  // 翻页时短暂显示页码
  function presentMoving() {
    var layer = $('#presentLayer');
    if (!layer) return;
    layer.classList.add('moving');
    clearTimeout(PRES.movingTimer);
    PRES.movingTimer = setTimeout(function () { layer.classList.remove('moving'); }, 1400);
  }

  function presOnKey(e) {
    if (!PRES.on) return;
    var k = e.key;
    if (k === 'Escape') { e.preventDefault(); presentExit(); return; }
    // HTML 是一整页网页，没有「翻页」概念；方向键应交给页面自己
    // （幻灯片类 HTML 常自己绑了方向键），这里直接放行。
    if (PRES.html) return;
    if (k === 'ArrowRight' || k === 'ArrowDown' || k === 'PageDown' || k === ' ' || k === 'Enter') {
      e.preventDefault(); presentGo(1); return;
    }
    if (k === 'ArrowLeft' || k === 'ArrowUp' || k === 'PageUp' || k === 'Backspace') {
      e.preventDefault(); presentGo(-1); return;
    }
    if (k === 'Home') { e.preventDefault(); PRES.page = 1; presentRender(); presentMoving(); return; }
    if (k === 'End') { e.preventDefault(); PRES.page = PRES.total; presentRender(); presentMoving(); return; }
  }

  function presBindKeys(on) {
    if (on) document.addEventListener('keydown', presOnKey, true);
    else document.removeEventListener('keydown', presOnKey, true);
  }

  function bindPresent() {
    var btn = $('#btnPlay');
    if (btn) btn.addEventListener('click', function (e) {
      e.stopPropagation();
      presentEnter();
    });
    var exitBtn = $('#presentExit');
    if (exitBtn) exitBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      presentExit();
    });
    var layer = $('#presentLayer');
    if (layer) {
      // 单击 → 1 秒提示（不退出；退出只认 Esc 或手机上的返回按钮）
      layer.addEventListener('click', function () {
        presentHint(presentHintText());
      });
      // 双击/双指之类不做额外处理，避免误触
      layer.addEventListener('dblclick', function (e) { e.preventDefault(); });
      // 滚轮也能翻页，演示时更顺手
      var wheelLock = 0;
      layer.addEventListener('wheel', function (e) {
        if (PRES.html) return;   // HTML 演示要让网页自己滚
        e.preventDefault();
        var now = Date.now();
        if (now - wheelLock < 260) return;
        wheelLock = now;
        presentGo(e.deltaY > 0 ? 1 : -1);
      }, { passive: false });

      // 触屏左右滑动翻页（手机上只看得到「← → 或空格」，手指划不动等于没法翻）。
      // 只认横向位移明显大于纵向的滑动：斜着划/上下划不触发，避免误翻。
      // HTML 演示里页面自己可滚可交互，不接管手势。
      var tx = 0, ty = 0, tt = 0, tracking = false;
      layer.addEventListener('touchstart', function (e) {
        if (PRES.html || !e.touches || e.touches.length !== 1) { tracking = false; return; }
        var t = e.touches[0];
        tx = t.clientX; ty = t.clientY; tt = Date.now(); tracking = true;
      }, { passive: true });
      layer.addEventListener('touchend', function (e) {
        if (!tracking) return;
        tracking = false;
        if (PRES.html || !e.changedTouches || !e.changedTouches.length) return;
        var t = e.changedTouches[0];
        var dx = t.clientX - tx, dy = t.clientY - ty;
        var dt = Date.now() - tt;
        // 阈值：横向 > 44px、明显大于纵向、且不是慢拖（>800ms 当成拖拽）
        if (Math.abs(dx) < 44 || Math.abs(dx) < Math.abs(dy) * 1.4 || dt > 800) return;
        presentGo(dx < 0 ? 1 : -1);
      }, { passive: true });
      // 触摸时禁止浏览器把横向滑动当成页面回退/下拉刷新
      layer.addEventListener('touchmove', function (e) {
        if (PRES.html || !tracking) return;
        var t = e.touches && e.touches[0];
        if (!t) return;
        if (Math.abs(t.clientX - tx) > Math.abs(t.clientY - ty)) {
          if (e.cancelable) e.preventDefault();
        }
      }, { passive: false });
    }
    // 用户按浏览器自身的退出全屏（或切走标签）时要同步收掉覆盖层
    document.addEventListener('fullscreenchange', function () {
      if (!document.fullscreenElement && PRES.on) presentExit();
    });
    document.addEventListener('webkitfullscreenchange', function () {
      if (!document.webkitFullscreenElement && PRES.on) presentExit();
    });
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

  // 侧栏状态存 sessionStorage：同一标签页内翻文档保持，关掉标签页就重置
  var SIDE_KEY = 'ad-reader-side';
  function sidePref() {
    try {
      var v = sessionStorage.getItem(SIDE_KEY);
      return v === null ? 'open' : v;   // 默认展开
    } catch (e) { return 'open'; }
  }
  function setSidePref(v) {
    try { sessionStorage.setItem(SIDE_KEY, v); } catch (e) {}
  }

  // 桌面端：body.side-collapsed 控制（侧栏滑出，正文占满）
  // 移动端：.rd-side.open + 遮罩（覆盖式）
  function isMobileSide() {
    return window.matchMedia('(max-width: 820px)').matches;
  }

  function openSide(save) {
    if (isMobileSide()) {
      $('#rdSide').classList.add('open');
      document.body.classList.add('side-open');
      var scrim = $('#rdScrim');
      if (scrim) scrim.hidden = false;
    } else {
      document.body.classList.remove('side-collapsed');
    }
    var b = $('#btnToc');
    if (b) { b.setAttribute('aria-expanded', 'true'); b.classList.add('on'); }
    if (save !== false) setSidePref('open');
  }

  function closeSide(save) {
    if (isMobileSide()) {
      $('#rdSide').classList.remove('open');
      document.body.classList.remove('side-open');
      var scrim = $('#rdScrim');
      if (scrim) scrim.hidden = true;
    } else {
      document.body.classList.add('side-collapsed');
    }
    var b = $('#btnToc');
    if (b) { b.setAttribute('aria-expanded', 'false'); b.classList.remove('on'); }
    if (save !== false) setSidePref('closed');
  }

  function sideIsOpen() {
    if (isMobileSide()) return $('#rdSide').classList.contains('open');
    return !document.body.classList.contains('side-collapsed');
  }

  function toggleSide() {
    if (sideIsOpen()) closeSide(); else openSide();
  }

  // 启动时恢复侧栏状态。
  // 手机端永远默认收起：侧栏是覆盖式的，一进来就展开会直接盖住正文，
  // 而且遮罩会挡住所有点击。桌面端才读 sessionStorage 的偏好。
  function restoreSide() {
    var scrim = $('#rdScrim');
    if (isMobileSide()) {
      closeSide(false);
      if (scrim) scrim.hidden = true;
      return;
    }
    if (sidePref() === 'closed') closeSide(false);
    else openSide(false);
    if (scrim) scrim.hidden = true;   // 桌面端不需要遮罩
  }

  // 跨断点（手机↔桌面）时重置成当前断点该有的样子
  function onSideBreakpoint() {
    document.body.classList.remove('side-open');
    $('#rdSide').classList.remove('open');
    var scrim = $('#rdScrim');
    if (scrim) scrim.hidden = true;
    restoreSide();
  }

  // ---------- 绑定 ----------
  // 窗口尺寸变化：原文模式要重算基准缩放并重绘可见页（重排模式交给 CSS）
  var resizeTimer = null;
  var lastMobile = null;
  function onResize() {
    updatePos();
    // 跨断点（手机 ↔ 桌面）侧栏的交互方式不同，要重置
    var nowMobile = window.matchMedia('(max-width: 820px)').matches;
    if (lastMobile !== null && lastMobile !== nowMobile) onSideBreakpoint();
    lastMobile = nowMobile;
    if (mode !== 'original' || !PDF.doc) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      var keep = curPage;
      Object.keys(PDF.rendered).forEach(function (k) { unrenderPage(Number(k)); });
      var wrap = $('#origWrap');
      if (!wrap) return;
      rebuildOffsets();
      $$('.orig-page', wrap).forEach(function (el) {
        var sz = pageSize(Number(el.getAttribute('data-page')));
        el.style.aspectRatio = '';
        el.style.width = sz.w + 'px';
        el.style.height = sz.h + 'px';
      });
      var vh = window.innerHeight;
      $$('.orig-page', wrap).forEach(function (el) {
        var r = el.getBoundingClientRect();
        if (r.bottom > -vh && r.top < vh * 2) renderPage(Number(el.getAttribute('data-page')));
      });
      scrollToPage(keep);
    }, 220);
  }

  // 只有 PDF 的原文模式需要让 html 可横向滚动（放大后看全页面）
  function syncOrigMode() {
    // Office 现在也走 pdf.js，放大后同样需要横向滚动
    var need = (mode === 'original') && doc &&
               (doc.ext === 'pdf' || isOfficeExt(doc.ext));
    document.documentElement.classList.toggle('orig-mode', !!need);
    if (!need) document.documentElement.scrollLeft = 0;
  }

  // 重排模式：放大/缩小版心（每档 10%）
  function applyMwZoom(z) {
    pref.mwZoom = Math.min(MW_ZOOM_MAX, Math.max(MW_ZOOM_MIN, Math.round(z * 10) / 10));
    applyPref();
    savePref();
    syncZoomBar();
  }

  // 同一个按钮，两种模式各管各的：原文改 PDF.zoom，重排改版心
  function zoomBy(step) {
    if (mode === 'original') {
      applyZoom(Math.round((PDF.zoom + step) * 10) / 10);
    } else {
      applyMwZoom((pref.mwZoom || 1) + step);
    }
  }

  function zoomReset() {
    if (mode === 'original') applyZoom(1);
    else applyMwZoom(1);
  }

  function bind() {
    bindPresent();
    lastMobile = window.matchMedia('(max-width: 820px)').matches;
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onResize);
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

    // 缩放条：两种模式各管各的
    //   原文 → PDF.zoom（页面栅格倍率）
    //   重排 → 版心宽度（--mw），和原文互不影响
    var zi = $('#zoomIn'), zo = $('#zoomOut'), zv = $('#zoomVal');
    if (zi) zi.addEventListener('click', function (e) { e.stopPropagation(); zoomBy(0.2); });
    if (zo) zo.addEventListener('click', function (e) { e.stopPropagation(); zoomBy(-0.2); });
    if (zv) zv.addEventListener('click', function (e) {
      e.stopPropagation();
      zoomReset();
      toast(mode === 'original' ? T("已还原 100%") : T("版心已还原"));
    });
    // 双击原文页面快速切换 100% / 适应宽度
    document.getElementById('rdMain').addEventListener('dblclick', function (e) {
      if (mode !== 'original' || !PDF.doc) return;
      if (!e.target.closest('.orig-page')) return;
      var sel = window.getSelection && window.getSelection();
      if (sel && String(sel).length > 0) return;
      applyZoom(PDF.zoom === 1 ? 1.8 : 1);
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest('#typePop') && !e.target.closest('#btnType')) $('#typePop').hidden = true;

      // 侧栏打开时：点到侧栏与目录按钮之外 → 关闭
      var side = $('#rdSide');
      if (side && side.classList.contains('open')) {
        if (isMobileSide() && !e.target.closest('#rdSide') && !e.target.closest('#btnToc')) closeSide();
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

    syncPager();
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
      if (e.key === '+' || e.key === '=') { e.preventDefault(); zoomBy(0.2); }
      if (e.key === '-' || e.key === '_') { e.preventDefault(); zoomBy(-0.2); }
      if (e.key === '0') { e.preventDefault(); zoomReset(); }
    });
  }

  // 是否支持原文版面（PDF 与图片都有「原样」可看）
  // 能看「原文版面」的格式：
  //   pdf / 图片 → 直接渲染
  //   Office（ppt/doc/xls）→ 服务端先用 LibreOffice 转 PDF 再渲染
  //     文本抽取对 PPT 意义不大（一页几句话、排版全丢），看到原样才有用
  var ORIG_EXTS = {
    pptx: 1, ppt: 1, dps: 1,
    docx: 1, doc: 1
  };
  function hasOriginal(d) {
    if (!d) return false;
    if (d.ext === 'pdf' || d.kind === 'image') return true;
    if (isHtmlExt(d.ext)) return true;
    if (isSheetExt(d.ext)) return false;   // 表格没有「原文版面」可切
    return !!ORIG_EXTS[(d.ext || '').toLowerCase()];
  }

  // 原文模式下字号/版式无意义（那是图片，改不了字），把按钮置灰
  function syncTypeBtn() {
    var b = $('#btnType');
    if (!b) return;
    var off = (mode === 'original');
    b.disabled = off;
    b.classList.toggle('is-disabled', off);
    b.title = off ? T("原文版面不支持调整字号（切到重排阅读可用）") : T("字号与版式");
    if (off) { var pop = $('#typePop'); if (pop) pop.hidden = true; }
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
      toast(T("该格式没有原文版面"));
      return;
    }
    mode = m === 'original' ? 'original' : 'reflow';
    document.body.classList.toggle('mode-original', mode === 'original');
    document.body.classList.toggle('mode-reflow', mode === 'reflow');
    syncOrigMode();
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
    syncTypeBtn();          // 切模式必须同步字号按钮可用性
    syncZoomBar();          // 两种模式的缩放数字不同，要跟着换
    syncPager();
    if (remember) toast(mode === 'original' ? T("原文版面") : T("重排阅读"));
  }

  // ---------- 启动 ----------
  // 当前用户的权限。分享页（data-share）没有登录态，按「只读」处理。
  var MY_PERMS = null;
  function loadPerms() {
    if (document.body.getAttribute('data-share')) return Promise.resolve(null);
    return fetch(PREFIX + '/api/auth/state', { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        var u = (j && j.data && j.data.user) || null;
        MY_PERMS = u ? (u.perms || []) : null;
        return MY_PERMS;
      })
      .catch(function () { return null; });
  }
  function canI(p) {
    if (MY_PERMS === null) return true;   // 未知时不要误藏，服务端仍会挡
    return MY_PERMS.indexOf(p) >= 0;
  }

  function boot() {
    loadPref();
    applyPref();
    bind();
    restoreSide();
    loadPerms().then(function () {
      var dl = $('#btnDl');
      if (dl && !canI('download')) {
        dl.setAttribute('hidden', '');
        dl.setAttribute('aria-hidden', 'true');
      }
    });

    // 手机端：进入即沉浸（无干扰）
    if (isMobile) setChrome(true);
    if (!docId) { $('#rdTitle').textContent = T("缺少文档参数"); return; }

    var sp = new URLSearchParams(location.search);
    var jumpQ = (sp.get('q') || '').trim();
    var jumpPage = parseInt(sp.get('page') || '0', 10);

    api('/doc/' + docId).then(function (d) {
      doc = d;
      // 浏览器标签也用带扩展名的标题，和书架保持一致
      document.title = TF("{0} · 全文档", d.display_title || d.title);
      $('#rdTitle').textContent = d.title;
      var sub = [KIND_LABEL[d.kind] || d.kind, d.page_count ? TF("{0} 页", d.page_count) : '']
        .filter(Boolean).join(' · ');
      $('#rdSub').textContent = sub;
      // 分享模式：下载走 /api/s/{token}/download?doc=…（要过分享凭证，
      // 而且不能把站内的 /api/doc/{id}/download 暴露给未登录访客）
      $('#btnDl').href = SHARE
        ? (PREFIX + '/api/s/' + SHARE + '/download?doc=' + encodeURIComponent(d.id))
        : (PREFIX + '/api/doc/' + d.id + '/download');
      // 返回按钮的去向，优先级：
      //   1) 分享模式 → 回专题清单（书架要登录，回不去）
      //   2) 带了 back → 回来源页（管理页文档 tab / 热榜 / 检索结果…）
      //   3) 默认 → 回书架
      var back = $('.rd-back');
      if (back) {
        if (SHARE) {
          back.href = PREFIX + '/s/' + SHARE;
          back.setAttribute('title', T("返回专题"));
          back.setAttribute('aria-label', T("返回专题"));
        } else if (BACK && BACK !== PREFIX + '/') {
          back.href = BACK;
          back.setAttribute('title', T("返回"));
          back.setAttribute('aria-label', T("返回"));
        }
      }

      // 模式决策：
      // 0) HTML 一律先用原文版面 —— 它就是「网页」，重排出来只是把
      //    HTML 标签剥掉后的纯文本，样式、布局、交互全没了，
      //    打开分享链接的人想看的就是那个页面本身。
      //    （2026-12-22 佳瑞报「分享链接无法预览」，实际是死循环修好后
      //      落在重排模式，看到的是一大段无格式文字。）
      // 1) 带页码/关键词跳转（仅 PDF 拆页有意义）→ 原文
      // 2) 否则沿用上次记住的模式（对所有 PDF / 图片生效）
      // 3) 默认重排
      var savedMode = localStorage.getItem('ad-reader-mode');
      var canOrig = hasOriginal(d);
      if (isHtmlExt(d.ext)) {
        mode = 'original';
        // 不写 localStorage：HTML 默认原文是格式决定的，不是用户偏好，
        // 别让它去影响别的 PDF 的默认模式
      } else if (d.ext === 'pdf' && (jumpPage > 1 || jumpQ)) {
        mode = 'original';
        localStorage.setItem('ad-reader-mode', 'original');
      } else if (savedMode === 'original' && canOrig) {
        mode = 'original';
      } else {
        mode = 'reflow';
      }
      document.body.classList.toggle('mode-original', mode === 'original');
      document.body.classList.toggle('mode-reflow', mode === 'reflow');
      syncOrigMode();

      if (mode === 'original') {
        renderOriginal(d, jumpQ, jumpPage);
      } else {
        renderReflow(d, jumpQ);
      }
      syncModebar();
      syncTypeBtn();
      syncZoomBar();
      syncPager();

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
          var pg = jumpPage > 0 ? (TF("第 {0} 页", jumpPage)) : '';
          if (n) toast(TF("已定位到「{0}」{1} · {2} 处高亮", jumpQ, pg ? ' · ' + pg : '', n));
          else if (pg) toast(TF("已定位到「{0}」{1}", jumpQ, pg));
        }, 1500);
      }
    }).catch(function (e) {
      $('#rdPaper').innerHTML = TH("<div class=\"loading\"><p>加载失败：{0}</p></div>", esc(e.message));
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();