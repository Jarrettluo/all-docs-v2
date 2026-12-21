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
    text: '文本', image: '图片', patent: '专利', standard: '标准',
    courseware: '课件', contract: '合同', report: '报告', manual: '手册', other: '其他'
  };
  function kindLabel(k) { return KIND_LABEL[k] || (k || '').toUpperCase() || '—'; }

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

  // ---------------- 分页切换 ----------------
  var current = 'stats';
  var loaded = {};

  function switchTab(name) {
    current = name;
    $$('.adm-tab').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-tab') === name);
    });
    $$('.adm-panel').forEach(function (p) {
      p.hidden = p.id !== 'panel-' + name;
    });
    // 懒加载：第一次进这个分页才请求
    if (!loaded[name]) {
      loaded[name] = true;
      ({ stats: loadStats, docs: loadDocs, audit: loadAudit,
         shares: loadShares, users: loadUsers, tokens: loadTokens })[name]();
    }
    if (history.replaceState) {
      history.replaceState(null, '', '#' + name);
    }
  }
  $('#admTabs').addEventListener('click', function (e) {
    var b = e.target.closest('[data-tab]');
    if (b) switchTab(b.getAttribute('data-tab'));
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
      var cards = [
        ['文档总数', d.docs, '', '文件 ' + d.docs + ' 份'],
        ['占用空间', d.mb >= 1024 ? (d.mb / 1024).toFixed(2) : d.mb,
          d.mb >= 1024 ? 'GB' : 'MB', '合计 ' + fmtSize(d.bytes)],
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
              '" target="_blank" rel="noopener">' + esc(x.title) + '</a></td>' +
              '<td class="num">' + fmtSize(x.size) + '</td>' +
              '<td class="num">' + (x.page_count || 0) + '</td></tr>';
          }).join('')
        : '<tr><td colspan="3" class="adm-empty">暂无数据</td></tr>';

      var fb = $('#statFailedBox');
      if (d.failed_docs.length) {
        fb.hidden = false;
        $('#statFailed').innerHTML = d.failed_docs.map(function (x) {
          return '<tr><td><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
            '" target="_blank" rel="noopener">' + esc(x.title) + '</a></td>' +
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
  var docState = { q: '', kind: '', status: '', ocr: '', sort: 'new', offset: 0, limit: 50, total: 0 };

  function loadDocs() {
    var qs = ['limit=' + docState.limit, 'offset=' + docState.offset,
      'sort=' + docState.sort];
    if (docState.q) qs.push('q=' + encodeURIComponent(docState.q));
    if (docState.kind) qs.push('kind=' + encodeURIComponent(docState.kind));
    if (docState.status) qs.push('status=' + encodeURIComponent(docState.status));
    if (docState.ocr) qs.push('ocr=' + encodeURIComponent(docState.ocr));

    api('/admin/docs?' + qs.join('&')).then(function (d) {
      docState.total = d.total;
      $('#docCount').textContent = '共 ' + d.total + ' 份';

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

      $('#docRows').innerHTML = d.items.length ? d.items.map(function (x) {
        return '<tr>' +
          '<td class="col-title"><a class="adm-title-cell" href="' + PREFIX + '/r/' + esc(x.id) +
            '" target="_blank" rel="noopener" title="' + esc(x.title) + '">' + esc(x.title) + '</a></td>' +
          '<td class="col-kind">' + esc(kindLabel(x.kind)) + '</td>' +
          '<td class="col-family">' + esc(x.family || '—') + '</td>' +
          '<td class="col-owner">' + esc(x.owner_name || '—') + '</td>' +
          '<td class="col-status">' + statusBadge(x.status) + '</td>' +
          '<td class="col-size num">' + fmtSize(x.size) + '</td>' +
          '<td class="col-pages num">' + (x.page_count || 0) + '</td>' +
          '<td class="col-time">' + esc(fmtDate(x.created_at)) + '</td>' +
          '<td class="col-act"><button class="adm-btn sm" data-doc="' + esc(x.id) + '">编辑</button></td>' +
          '</tr>';
      }).join('') : '<tr><td colspan="9" class="adm-empty">没有符合条件的文档</td></tr>';

      var page = Math.floor(docState.offset / docState.limit) + 1;
      var pages = Math.max(1, Math.ceil(d.total / docState.limit));
      $('#docPageInfo').textContent = page + ' / ' + pages;
      $('#docPrev').disabled = docState.offset <= 0;
      $('#docNext').disabled = docState.offset + docState.limit >= d.total;

      $$('#docRows [data-doc]').forEach(function (b) {
        b.addEventListener('click', function () {
          var id = b.getAttribute('data-doc');
          var row = d.items.filter(function (x) { return x.id === id; })[0];
          openDocEditor(row);
        });
      });
    }).catch(function (e) {
      $('#docRows').innerHTML = '<tr><td colspan="9" class="adm-empty">' + esc(e.message) + '</td></tr>';
    });
  }

  function openDocEditor(x) {
    if (!x) return;
    var kinds = ['pdf', 'word', 'ppt', 'excel', 'text', 'image',
      'patent', 'standard', 'courseware', 'contract', 'report', 'manual', 'other'];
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
        '<label class="adm-field"><span>专题</span>' +
          '<input id="edFamily" value="' + esc(x.family || '') + '" placeholder="留空=未归类"></label>' +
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
        family: $('#edFamily').value.trim(),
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
      loadDocs();
    });
  });
  $('#docPrev').addEventListener('click', function () {
    docState.offset = Math.max(0, docState.offset - docState.limit);
    loadDocs();
  });
  $('#docNext').addEventListener('click', function () {
    if (docState.offset + docState.limit < docState.total) {
      docState.offset += docState.limit;
      loadDocs();
    }
  });

  // ================= 审计 =================
  var audState = { q: '', action: '', days: '7', offset: 0, limit: 100, total: 0 };

  function loadAudit() {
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

      $('#audRows').innerHTML = d.items.length ? d.items.map(function (x) {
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
          '<td style="color:var(--ink-4);font-size:12px">' + esc(x.detail || '') + '</td>' +
          '</tr>';
      }).join('') : '<tr><td colspan="6" class="adm-empty">这段时间没有记录</td></tr>';

      var page = Math.floor(audState.offset / audState.limit) + 1;
      var pages = Math.max(1, Math.ceil(d.total / audState.limit));
      $('#audPageInfo').textContent = page + ' / ' + pages + '（' + d.total + ' 条）';
      $('#audPrev').disabled = audState.offset <= 0;
      $('#audNext').disabled = audState.offset + audState.limit >= d.total;
    }).catch(function (e) {
      $('#audRows').innerHTML = '<tr><td colspan="6" class="adm-empty">' + esc(e.message) + '</td></tr>';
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
      loadAudit();
    }, 280);
  });
  $('#audAction').addEventListener('change', function () {
    audState.action = this.value; audState.offset = 0; loadAudit();
  });
  $('#audDays').addEventListener('change', function () {
    audState.days = this.value; audState.offset = 0; loadAudit();
  });
  $('#audPrev').addEventListener('click', function () {
    audState.offset = Math.max(0, audState.offset - audState.limit);
    loadAudit();
  });
  $('#audNext').addEventListener('click', function () {
    if (audState.offset + audState.limit < audState.total) {
      audState.offset += audState.limit;
      loadAudit();
    }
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
            esc(x.token) + '" target="_blank" rel="noopener" title="' + esc(x.title) + '">' +
            esc(x.title) + '</a></td>' +
          '<td class="col-kind">' +
            (x.scope === 'family'
              ? '<span class="adm-badge info">专题 · ' + (x.doc_count || 0) + ' 份</span>'
              : '<span class="adm-badge mute">单份</span>') + '</td>' +
          '<td class="col-status"><span class="adm-badge ' + cls + '">' + esc(state) + '</span></td>' +
          '<td class="num">' + (x.views || 0) + '</td>' +
          '<td class="num">' + (x.downloads || 0) +
            (x.max_downloads ? ' / ' + x.max_downloads : '') + '</td>' +
          '<td class="col-time">' + (x.permanent ? '永久' : esc(fmtDate(x.expires_at))) + '</td>' +
          '<td class="col-act">' +
            '<button class="adm-btn sm" data-visits="' + esc(x.id) + '">访问记录</button> ' +
            '<button class="adm-btn sm danger" data-revoke="' + esc(x.id) + '">撤销</button>' +
          '</td></tr>';
      }).join('') : '<tr><td colspan="7" class="adm-empty">还没有分享链接</td></tr>';

      $$('#shareRows [data-visits]').forEach(function (b) {
        b.addEventListener('click', function () {
          var sid = b.getAttribute('data-visits');
          api('/shares/' + sid + '/visits').then(function (d) {
            var s = d.share;
            var head = '<div class="adm-note-line" style="margin-bottom:10px">' +
              '范围：' + (s.scope === 'family' ? '专题「' + esc(s.family) + '」共 ' +
                (s.doc_count || 0) + ' 份' : '单份文档') + '<br>' +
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
      $('#shareRows').innerHTML = '<tr><td colspan="7" class="adm-empty">' + esc(e.message) + '</td></tr>';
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
        return '<tr>' +
          '<td>' + esc(t.name || '未命名') + '</td>' +
          '<td class="col-user">' + esc(t.nickname || t.username || '—') + '</td>' +
          '<td class="col-status"><span class="adm-badge ' + cls + '">' + esc(st) + '</span></td>' +
          '<td class="num">' + (t.use_count || 0) + '</td>' +
          '<td class="col-time">' + esc(t.last_used || '从未') + '</td>' +
          '<td class="col-time">' + (t.permanent ? '永久' : esc(fmtDate(t.expires_at))) + '</td>' +
          '<td class="col-act">' +
            '<button class="adm-btn sm" data-ttoggle="' + esc(t.id) + '" data-on="' +
              (t.enabled ? '1' : '0') + '">' + (t.enabled ? '停用' : '启用') + '</button> ' +
            '<button class="adm-btn sm danger" data-trevoke="' + esc(t.id) + '">吊销</button>' +
          '</td></tr>';
      }).join('') : '<tr><td colspan="7" class="adm-empty">还没有令牌</td></tr>';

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
      var hash = (location.hash || '').replace('#', '');
      var valid = ['stats', 'docs', 'audit', 'shares', 'users', 'tokens'];
      switchTab(valid.indexOf(hash) >= 0 ? hash : 'stats');
    }).catch(function () {
      location.replace(PREFIX + '/login?next=' + encodeURIComponent('/admin'));
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();