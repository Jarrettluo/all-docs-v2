(function () {
  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var form = document.getElementById('regForm');
  var closed = document.getElementById('closedCard');
  var username = document.getElementById('username');
  var pw = document.getElementById('pw');
  var pw2 = document.getElementById('pw2');
  var btn = document.getElementById('btnReg');
  var err = document.getElementById('regErr');
  var hint = document.getElementById('regHint');
  var sub = document.getElementById('regSub');

  function fail(msg) {
    err.textContent = msg || '注册失败';
    btn.disabled = false; btn.textContent = '注册并登录';
  }

  // 先问服务端开没开注册；首装（无任何用户）时也放行，用来创建管理员
  fetch(PREFIX + '/api/register_state', { credentials: 'same-origin' })
    .then(function (r) { return r.json(); })
    .then(function (j) {
      var d = (j && j.data) || {};
      if (!d.open && !d.needs_bootstrap) {
        form.hidden = true; closed.hidden = false;
        return;
      }
      if (d.needs_bootstrap) {
        sub.textContent = '首次部署 · 这个账号将成为管理员';
        hint.textContent = '第一个账号自动获得管理员权限，可管理用户与角色。';
        document.title = '创建管理员 · 全文档';
      }
      form.hidden = false;
    })
    .catch(function () { form.hidden = false; });

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var u = (username.value || '').trim();
    if (!u || !pw.value) return;
    if (pw.value !== pw2.value) { fail('两次输入的密码不一致'); return; }
    if (pw.value.length < 6) { fail('密码至少 6 位'); return; }

    btn.disabled = true; btn.textContent = '注册中…';
    err.textContent = '';

    fetch(PREFIX + '/api/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ username: u, password: pw.value })
    }).then(function (r) { return r.json().then(function (j) { return { s: r.status, j: j }; }); })
      .then(function (x) {
        if (x.s === 200 && x.j.code === 0) {
          location.replace(PREFIX + '/');
          return;
        }
        fail(x.j.msg || '注册失败');
      })
      .catch(function () { fail('网络异常，请重试'); });
  });
})();