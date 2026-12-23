/* 全文档 · 界面语言（前端）
 *
 * 三个函数：
 *   T(text)               纯文本，整串查表
 *   TF(tpl, a, b, ...)    带 {0} {1} 占位符的模板
 *   TH(html, a, b, ...)   含标签的片段：只翻文本片段与 aria-label/title/placeholder/alt，
 *                         标签结构原样保留（机器翻译会把 class 名也翻掉，所以标签不送翻）
 *
 * 词表由服务端按当前语言注入（static/js/i18n.<lang>.js → window.__I18N__，
 * 由 scripts/build_i18n.py 生成）：键是中文原文。没有词条时原样返回 ——
 * 不会出现空白，最差是中文。
 *
 * 这个文件同时也负责给同源请求带上 X-Timezone，
 * 这样服务端所有时间都按用户所在地显示，不用每个 fetch 点都改。
 */
(function () {
  'use strict';

  var DICT = window.__I18N__ || {};
  var TAG = /(<[^>]*>)/;
  var ATTR = /\b(aria-label|title|placeholder|alt)="([^"]*)"/g;

  function pick(s) {
    if (!s || !DICT) return s;
    var v = DICT[s];
    return typeof v === 'string' && v ? v : s;
  }

  // 文本片段：保留首尾空白，只换中间的正文
  function textRun(chunk) {
    var core = chunk.replace(/\s+/g, ' ').trim();
    if (!core) return chunk;
    var got = pick(core);
    if (got === core) return chunk;
    var lead = chunk.match(/^\s*/)[0];
    var tail = chunk.match(/\s*$/)[0];
    return lead + got + tail;
  }

  function attrs(tag) {
    return tag.replace(ATTR, function (all, name, val) {
      var core = String(val).replace(/\s+/g, ' ').trim();
      if (!core) return all;
      var got = pick(core);
      if (got === core) return all;
      return name + '="' + got + '"';
    });
  }

  function translateHtml(html) {
    if (!html || typeof html !== 'string') return html;
    if (html.indexOf('<') < 0) return pick(html);
    var out = [];
    var raw = html.split(/(<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>)/);
    for (var i = 0; i < raw.length; i++) {
      var seg = raw[i];
      if (!seg) continue;
      if (i % 2 === 1) { out.push(seg); continue; }
      var bits = seg.split(TAG);
      for (var j = 0; j < bits.length; j++) {
        if (!bits[j]) continue;
        if (j % 2 === 0) out.push(textRun(bits[j]));
        else out.push(attrs(bits[j]));
      }
    }
    return out.join('');
  }

  function fill(tpl, args) {
    return tpl.replace(/\{(\d+)\}/g, function (all, n) {
      var v = args[+n];
      return v === undefined || v === null ? '' : String(v);
    });
  }

  window.T = function (text) { return pick(text); };

  window.TF = function (tpl) {
    var args = Array.prototype.slice.call(arguments, 1);
    return fill(pick(tpl), args);
  };

  window.TH = function (tpl) {
    var args = Array.prototype.slice.call(arguments, 1);
    return fill(translateHtml(tpl), args);
  };

  // 设置页的语言下拉用
  window.I18N_LANGS = [
    ['zh-CN', '简体中文'],
    ['zh-TW', '繁體中文'],
    ['en', 'English'],
    ['ja', '日本語'],
    ['ko', '한국어'],
    ['ru', 'Русский']
  ];

  // ---- 时区：同源 API 请求自动带上浏览器时区 ----
  window.APP_TZ = (function () {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    } catch (e) { return ''; }
  })();

  if (window.fetch && !window.__tzPatched) {
    window.__tzPatched = true;
    var origFetch = window.fetch.bind(window);
    window.fetch = function (url, opts) {
      try {
        var u = typeof url === 'string' ? url : (url && url.url) || '';
        // 只给同源 /api 请求加，跨域与静态资源不动
        if (window.APP_TZ && u.indexOf('/api/') >= 0 && u.indexOf('//') !== 0) {
          opts = opts ? Object.assign({}, opts) : {};
          var h = new Headers(opts.headers || {});
          if (!h.has('X-Timezone')) h.set('X-Timezone', window.APP_TZ);
          opts.headers = h;
        }
      } catch (e) { /* 加头失败不该影响请求本身 */ }
      return origFetch(url, opts);
    };
  }
})();
