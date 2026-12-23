(function () {
  'use strict';
  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var TOKEN = document.documentElement.getAttribute('data-token') || '';
  var $ = function (s) { return document.querySelector(s); };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function fmtSize(n) {
    n = Number(n || 0);
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(0) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
    return (n / 1073741824).toFixed(2) + ' GB';
  }
  function msg(t, cls) {
    var m = $('#sMsg'); m.textContent = t || ''; m.className = 'share-msg ' + (cls || '');
  }

  var KIND = {
    pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel', text: T("文本"),
    markdown: 'Markdown', html: T("网页"), image: T("图片"),
    patent: T("专利"), standard: T("标准"), courseware: T("课件"), contract: T("合同"),
    report: T("报告"), manual: T("手册"), other: T("文档")
  };

  function kindLabel(k) { return KIND[k] || k || T("文档"); }

  // 一开头那行「谁 · 什么时候分享的」。
  // 没有 created_by（v1 迁移的老分享）就只显示时间，不编名字。
  function renderBy(info) {
    var box = $('#sBy');
    if (!box) return;
    var name = info.created_by_name || '';
    var t = info.created_at ? String(info.created_at).slice(0, 16) : '';
    if (!name && !t) { box.hidden = true; return; }
    var html = '';
    if (name) {
      // 用小人图标而不是姓名首字：中文名「罗佳瑞」旁边再放一个「罗」圆点
      // 看着像名字重复了一遍（读起来是「罗罗佳瑞」）。
      html += '<span class="share-av" aria-hidden="true">' +
        '<svg viewBox="0 0 24 24" width="12" height="12"><circle cx="12" cy="8" r="3.4" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M5.2 19.4c.9-3.2 3.5-4.9 6.8-4.9s5.9 1.7 6.8 4.9" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>' +
        '</span>';
      html += '<b>' + esc(name) + '</b>';
    }
    if (name && t) html += '<span class="sby-sep">·</span>';
    if (t) html += TH("<span class=\"sby-time\">{0} 分享</span>", esc(t));
    box.innerHTML = html;
    box.hidden = false;
  }

  // 专题分享的每一份文档：点标题进阅读器，右侧箭头单独下载。
  function familyItem(m, i, noDl) {
    var bits = [kindLabel(m.kind), fmtSize(m.size)];
    if (m.page_count) bits.push(TF("{0} 页", m.page_count));
    var viewUrl = PREFIX + '/s/' + TOKEN + '/view?doc=' + encodeURIComponent(m.id);
    var dlUrl = PREFIX + '/api/s/' + TOKEN + '/download?doc=' + encodeURIComponent(m.id);
    return '<li class="sx-item">' +
      '<a class="sx-main" href="' + viewUrl + '">' +
        '<span class="sx-no">' + String(i + 1).padStart(2, '0') + '</span>' +
        '<span class="sx-title">' + esc(m.display_title || m.title) + '</span>' +
        '<span class="sx-meta">' + esc(bits.join(' · ')) + '</span>' +
      '</a>' +
      (noDl ? '' : TH("<a class=\"sx-dl\" href=\"{0}\" title=\"下载这一份\" aria-label=\"下载这一份\"><svg viewBox=\"0 0 24 24\" width=\"16\" height=\"16\"><path d=\"M12 4v10.5m0 0 3.8-3.8M12 14.5 8.2 10.7\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/><path d=\"M4.8 18.6h14.4\" stroke=\"currentColor\" stroke-width=\"1.7\" stroke-linecap=\"round\"/></svg></a>", dlUrl)) + '</li>';
  }

  function bindFamilyList(info, noDl) {
    var list = $('#sxList');
    var filter = $('#sxFilter');
    var count = $('#sxCount');
    var members = info.members || [];
    if (filter) filter.hidden = members.length <= 12;

    function paint(q) {
      q = (q || '').trim().toLowerCase();
      var rows = [];
      for (var i = 0; i < members.length; i++) {
        var m = members[i];
        var t = (m.display_title || m.title || '').toLowerCase();
        if (q && t.indexOf(q) < 0) continue;
        rows.push(familyItem(m, i, noDl));
      }
      if (!rows.length) {
        list.innerHTML = TH("<li class=\"sx-empty\">没有匹配的文档</li>");
      } else {
        list.innerHTML = rows.join('');
      }
      if (count) {
        count.textContent = q
          ? (TF("匹配 {0} / {1} 份", rows.length, members.length))
          : (TF("共 {0} 份", members.length));
      }
    }
    paint('');
    if (filter) {
      filter.addEventListener('input', function () { paint(this.value); });
    }
  }

  function renderFamily(info) {
    renderBy(info);
    var name = info.family || T("专题");
    $('#sTitle').textContent = TF("专题：{0}", name);
    var total = 0;
    (info.members || []).forEach(function (m) { total += Number(m.size || 0); });
    var metaBits = [];
    if (info.member_count) metaBits.push(TF("{0} 份文档", info.member_count));
    if (total) metaBits.push(fmtSize(total));
    $('#sMeta').textContent = metaBits.join(' · ');
    if (info.note) { $('#sNote').hidden = false; $('#sNote').textContent = info.note; }
    if (info.has_password && info.locked) {
      $('#sMeta').textContent = T("需要提取密码");
    }

    if (info.expired) { msg(T("分享链接已过期"), 'err'); return; }
    // 次数用完只禁下载，在线浏览仍可用（后端也是这么判的）
    var exhausted = !!(info.max_downloads && info.downloads >= info.max_downloads);
    if (exhausted) { msg(T("下载次数已用完，仍可在线浏览"), 'err'); }

    // 有密码且尚未校验：只给密码框，不显示内容清单
    if (info.has_password && info.locked) {
      $('#sBody').innerHTML =
        TH("<div class=\"share-field\"><input id=\"pw\" type=\"password\" placeholder=\"请输入提取密码\" autocomplete=\"off\"></div><button class=\"share-btn\" id=\"btnPw\">查看专题内容</button><p class=\"share-meta\" style=\"margin:14px 0 0\">{0}</p>", esc(footLine(info)));
      bindPw('');
      return;
    }

    var html = '';
    html += TH("<div class=\"share-actions\">{0}<a class=\"share-btn ghost\" id=\"btnView\" href=\"{1}/s/{2}/view\">在线浏览</a></div>", exhausted
        ? TH("<span class=\"share-btn is-disabled\" aria-disabled=\"true\">下载次数已用完</span>")
        : TH("<a class=\"share-btn\" id=\"btnZip\" href=\"{0}/api/s/{1}/zip\">下载整个专题</a>", PREFIX, TOKEN), PREFIX, TOKEN);
    html += '<p class="share-meta" style="margin:14px 0 0">' + esc(footLine(info)) + '</p>';
    html += TH("<div class=\"sx-listhead\"><span class=\"sx-count\" id=\"sxCount\"></span><input id=\"sxFilter\" class=\"sx-filter\" type=\"search\" placeholder=\"筛选文档…\" autocomplete=\"off\"></div>");
    html += '<ul class="sx-list" id="sxList"></ul>';
    $('#sBody').innerHTML = html;
    bindFamilyList(info, exhausted);
  }

  function footLine(info) {
    var bits = [];
    bits.push(info.permanent ? T("永久有效") : (TF("有效期至 {0}", (info.expires_at || '').slice(0, 10))));
    if (info.max_downloads) {
      bits.push(TF("剩余 {0} 次下载", Math.max(0, info.max_downloads - info.downloads)));
    }
    return bits.join(' · ');
  }

  function bindPw(goUrl) {
    var btn = $('#btnPw');
    if (!btn) return;
    btn.addEventListener('click', function () {
      var pw = ($('#pw').value || '').trim();
      if (!pw) { msg(T("请输入提取密码"), 'err'); return; }
      btn.disabled = true; btn.textContent = T("校验中…");
      fetch(PREFIX + '/api/s/' + TOKEN + '/verify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pw })
      }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) throw new Error(res.j.detail || res.j.msg || T("密码不正确"));
          // 凭证已种进 cookie，重取一次信息即可拿到内容清单
          return load();
        })
        .catch(function (e) {
          msg(e.message || T("无法打开"), 'err');
          btn.disabled = false; btn.textContent = T("查看专题内容");
        });
    });
  }

  function renderDoc(info) {
    renderBy(info);
    var d = info.doc;
    $('#sTitle').textContent = d ? (d.display_title || d.title) : T("文件已删除");
    if (d) {
      var bits = [kindLabel(d.kind), fmtSize(d.size)];
      if (d.page_count) bits.push(TF("{0} 页", d.page_count));
      $('#sMeta').textContent = bits.join(' · ');
    } else {
      $('#sMeta').textContent = '';
    }
    if (info.note) { $('#sNote').hidden = false; $('#sNote').textContent = info.note; }

    if (!d) { msg(T("该文件已被删除"), 'err'); return; }
    if (info.expired) { msg(T("分享链接已过期"), 'err'); return; }
    var exhausted = !!(info.max_downloads && info.downloads >= info.max_downloads);
    if (exhausted) { msg(T("下载次数已用完，仍可在线浏览"), 'err'); }

    var left = '';
    if (info.max_downloads) {
      left = TF("剩余 {0} 次下载", Math.max(0, info.max_downloads - info.downloads));
    }
    var expiry = info.permanent ? T("永久有效") : (TF("有效期至 {0}", (info.expires_at || '').slice(0, 10)));

    var html = '';
    if (info.has_password) {
      html += TH("<div class=\"share-field\"><input id=\"pw\" type=\"password\" placeholder=\"请输入提取密码\" autocomplete=\"off\"></div>");
    }
    html += TH("<div class=\"share-actions\">{0}<button class=\"share-btn ghost\" id=\"btnView\">在线浏览</button></div>", exhausted
        ? TH("<span class=\"share-btn is-disabled\" aria-disabled=\"true\">下载次数已用完</span>")
        : TH("<button class=\"share-btn\" id=\"btn\">下载文件</button>"));
    html += '<p class="share-meta" style="margin:14px 0 0">' + esc(expiry) + (left ? ' · ' + esc(left) : '') + '</p>';
    $('#sBody').innerHTML = html;

    $('#btnView').addEventListener('click', function () {
      var vb = this;
      var pw = info.has_password ? ($('#pw').value || '') : '';
      if (info.has_password && !pw) { msg(T("请先输入提取密码"), 'err'); return; }
      vb.disabled = true; vb.textContent = T("打开中…");
      var go = function () { window.location.href = PREFIX + '/s/' + TOKEN + '/view'; };
      if (!info.has_password) { go(); return; }
      // 有密码：先过校验（校验成功会给浏览器种下访问凭证），再进阅读页
      fetch(PREFIX + '/api/s/' + TOKEN + '/verify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pw })
      }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) throw new Error((res.j && (res.j.detail || res.j.msg)) || T("密码不正确"));
          go();
        })
        .catch(function (e) {
          msg(e.message || T("无法打开"), 'err');
          vb.disabled = false; vb.textContent = T("在线浏览");
        });
    });

    var dlBtn = $('#btn');
    if (dlBtn) dlBtn.addEventListener('click', function () {
      var btn = this;
      var pw = info.has_password ? ($('#pw').value || '') : '';
      if (info.has_password && !pw) { msg(T("请输入密码"), 'err'); return; }
      btn.disabled = true; btn.textContent = T("准备下载…");
      fetch(PREFIX + '/api/s/' + TOKEN + '/verify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pw })
      }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) throw new Error(res.j.detail || res.j.msg || T("无法下载"));
          msg(T("开始下载…"), 'ok');
          window.location.href = res.j.data.download;
          btn.disabled = false; btn.textContent = T("下载文件");
        })
        .catch(function (e) {
          msg(e.message, 'err');
          btn.disabled = false; btn.textContent = T("下载文件");
        });
    });
  }

  function render(info) {
    if (info.scope === 'family') {
      document.body.classList.add('is-family');
      renderFamily(info);
    } else {
      document.body.classList.remove('is-family');
      renderDoc(info);
    }
  }

  function load() {
    return fetch(PREFIX + '/api/s/' + TOKEN).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, j: j }; });
    }).then(function (res) {
      if (!res.ok) throw new Error(res.j.detail || T("链接不存在或已失效"));
      render(res.j.data);
    }).catch(function (e) {
      $('#sTitle').textContent = T("无法打开");
      msg(e.message, 'err');
    });
  }

  load();
})();
