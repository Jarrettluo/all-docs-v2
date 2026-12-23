#!/usr/bin/env node
/* 从静态前端（JS 与 HTML）抽出需要翻译的中文原文，输出 JSON 到 stdout。
 *
 * 与服务端 app/i18n.py 的 translate_html 用同一套切分规则：
 *   - HTML 只翻「文本片段」与 aria-label/title/placeholder/alt 的值
 *   - 空白折叠成单个空格并 trim（键就是折叠后的形式）
 * 这样 build_i18n.py 生成的词表才能同时命中服务端渲染与前端 TH() 的查表。
 */
const fs = require('fs');
const path = require('path');
const acorn = require('acorn');

const ROOT = path.resolve(__dirname, '..');
const JS_DIR = path.join(ROOT, 'static', 'js');
const HTML_DIR = path.join(ROOT, 'static');
const CJK = /[\u4e00-\u9fff]/;
const FILES = ['app.js', 'admin.js', 'reader.js', 'share.js', 'login.js', 'register.js', 'pwa.js'];
const TAG = /(<[^>]*>)/;
const ATTR = /\b(aria-label|title|placeholder|alt)="([^"]*)"/g;

const keys = new Set();

function norm(s) {
  return s.replace(/\s+/g, ' ').trim();
}

function addHtml(html) {
  if (!html || !CJK.test(html)) return;
  const raw = html.split(/(<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>|<!--[\s\S]*?-->)/i);
  for (let i = 0; i < raw.length; i++) {
    const seg = raw[i];
    if (!seg) continue;
    if (/^<(script|style)\b/i.test(seg) || seg.startsWith('<!--')) continue;
    const bits = seg.split(TAG);
    for (let j = 0; j < bits.length; j++) {
      const b = bits[j];
      if (!b) continue;
      if (j % 2 === 0) {
        const core = norm(b);
        if (core && CJK.test(core)) keys.add(core);
      } else {
        ATTR.lastIndex = 0;
        let m;
        while ((m = ATTR.exec(b))) {
          const core = norm(m[2]);
          if (core && CJK.test(core)) keys.add(core);
        }
      }
    }
  }
}

// ---- JS：T() / TF() / TH() 的模板参数 ----
function walk(node, cb) {
  if (!node || typeof node !== 'object') return;
  cb(node);
  for (const k of Object.keys(node)) {
    const v = node[k];
    if (Array.isArray(v)) v.forEach((x) => walk(x, cb));
    else if (v && typeof v.type === 'string') walk(v, cb);
  }
}

for (const f of FILES) {
  const full = path.join(JS_DIR, f);
  if (!fs.existsSync(full)) continue;
  const src = fs.readFileSync(full, 'utf8');
  const ast = acorn.parse(src, { ecmaVersion: 2020 });
  walk(ast, (n) => {
    if (n.type !== 'CallExpression') return;
    if (n.callee.type !== 'Identifier') return;
    const name = n.callee.name;
    if (name !== 'T' && name !== 'TF' && name !== 'TH') return;
    const a = n.arguments[0];
    if (!a || a.type !== 'Literal' || typeof a.value !== 'string') return;
    if (name === 'TH') addHtml(a.value);
    else if (a.value && CJK.test(a.value)) keys.add(a.value);
  });
}

// ---- 静态 HTML 页面 ----
for (const f of fs.readdirSync(HTML_DIR)) {
  if (!f.endsWith('.html')) continue;
  addHtml(fs.readFileSync(path.join(HTML_DIR, f), 'utf8'));
}

process.stdout.write(JSON.stringify([...keys].sort()));
