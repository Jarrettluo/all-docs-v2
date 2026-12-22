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

  var KIND = { pdf: 'PDF', word: 'Word', ppt: 'PPT', excel: 'Excel', text: '文本', image: '图片', other: '文档' };

  function render(info) {
    var d = info.doc;
    $('#sTitle').textContent = d ? (d.display_title || d.title) : '文件已删除';
    if (d) {
      var bits = [KIND[d.kind] || d.kind, fmtSize(d.size)];
      if (d.page_count) bits.push(d.page_count + ' 页');
      $('#sMeta').textContent = bits.join(' · ');
    } else {
      $('#sMeta').textContent = '';
    }
    if (info.note) { $('#sNote').hidden = false; $('#sNote').textContent = info.note; }

    if (!d) { msg('该文件已被删除', 'err'); return; }
    if (info.expired) { msg('分享链接已过期', 'err'); return; }
    if (info.max_downloads && info.downloads >= info.max_downloads) {
      msg('下载次数已用完', 'err'); return;
    }

    var left = '';
    if (info.max_downloads) {
      left = '剩余 ' + Math.max(0, info.max_downloads - info.downloads) + ' 次下载';
    }
    var expiry = info.permanent ? '永久有效' : ('有效期至 ' + (info.expires_at || '').slice(0, 10));

    var html = '';
    if (info.has_password) {
      html += '<div class="share-field"><input id="pw" type="password" placeholder="请输入提取密码" autocomplete="off"></div>' +
              '<button class="share-btn" id="btn">下载文件</button>';
    } else {
      html += '<button class="share-btn" id="btn">下载文件</button>';
    }
    // 在网页里直接看，不必先下载。复用阅读器（/s/{token}/view）。
    html += '<button class="share-btn ghost" id="btnView">在线浏览</button>';
    html += '<p class="share-meta" style="margin:14px 0 0">' + esc(expiry) + (left ? ' · ' + esc(left) : '') + '</p>';
    $('#sBody').innerHTML = html;

    $('#btnView').addEventListener('click', function () {
      var vb = this;
      var pw = info.has_password ? ($('#pw').value || '') : '';
      if (info.has_password && !pw) { msg('请先输入提取密码', 'err'); return; }
      vb.disabled = true; vb.textContent = '打开中…';
      var go = function () { window.location.href = PREFIX + '/s/' + TOKEN + '/view'; };
      if (!info.has_password) { go(); return; }
      // 有密码：先过校验（校验成功会给浏览器种下访问凭证），再进阅读页
      fetch(PREFIX + '/api/s/' + TOKEN + '/verify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pw })
      }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) throw new Error((res.j && (res.j.detail || res.j.msg)) || '密码不正确');
          go();
        })
        .catch(function (e) {
          msg(e.message || '无法打开', 'err');
          vb.disabled = false; vb.textContent = '在线浏览';
        });
    });

    $('#btn').addEventListener('click', function () {
      var btn = this;
      var pw = info.has_password ? ($('#pw').value || '') : '';
      if (info.has_password && !pw) { msg('请输入密码', 'err'); return; }
      btn.disabled = true; btn.textContent = '准备下载…';
      fetch(PREFIX + '/api/s/' + TOKEN + '/verify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pw })
      }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) throw new Error(res.j.detail || res.j.msg || '无法下载');
          msg('开始下载…', 'ok');
          window.location.href = res.j.data.download;
          btn.disabled = false; btn.textContent = '下载文件';
        })
        .catch(function (e) {
          msg(e.message, 'err');
          btn.disabled = false; btn.textContent = '下载文件';
        });
    });
  }

  fetch(PREFIX + '/api/s/' + TOKEN).then(function (r) {
    return r.json().then(function (j) { return { ok: r.ok, j: j }; });
  }).then(function (res) {
    if (!res.ok) throw new Error(res.j.detail || '链接不存在或已失效');
    render(res.j.data);
  }).catch(function (e) {
    $('#sTitle').textContent = '无法打开';
    msg(e.message, 'err');
  });
})();
