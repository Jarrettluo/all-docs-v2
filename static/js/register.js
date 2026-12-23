(function () {
  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var form = document.getElementById('regForm');
  var closed = document.getElementById('closedCard');
  var username = document.getElementById('username');
  var nickname = document.getElementById('nickname');
  var pw = document.getElementById('pw');
  var pw2 = document.getElementById('pw2');
  var btn = document.getElementById('btnReg');
  var err = document.getElementById('regErr');
  var hint = document.getElementById('regHint');
  var sub = document.getElementById('regSub');

  function fail(msg) {
    err.textContent = msg || T("注册失败");
    btn.disabled = false; btn.textContent = T("注册并登录");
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
        // 首次部署：账户性质提示保留在标题里就够了，
        // 页面上不再堆说明文字（佳瑞要求去掉这类引导语）
        sub.textContent = T("创建第一个账号");
        document.title = T("注册 · 全文档");
      }
      form.hidden = false;
    })
    .catch(function () { form.hidden = false; });

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var u = (username.value || '').trim();
    if (!u || !pw.value) return;
    if (pw.value !== pw2.value) { fail(T("两次输入的密码不一致")); return; }
    if (pw.value.length < 6) { fail(T("密码至少 6 位")); return; }
    // 账号只接受手机号或邮箱，前端先挡一道，省一次往返
    var isPhone = /^1[3-9]\d{9}$/.test(u);
    var isEmail = /^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$/.test(u);
    if (!isPhone && !isEmail) { fail(T("账号请填手机号或邮箱")); return; }

    btn.disabled = true; btn.textContent = T("注册中…");
    err.textContent = '';

    fetch(PREFIX + '/api/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({
        username: u,
        password: pw.value,
        nickname: (nickname && nickname.value || '').trim()
      })
    }).then(function (r) { return r.json().then(function (j) { return { s: r.status, j: j }; }); })
      .then(function (x) {
        if (x.s === 200 && x.j.code === 0) {
          location.replace(PREFIX + '/');
          return;
        }
        fail(x.j.msg || T("注册失败"));
      })
      .catch(function () { fail(T("网络异常，请重试")); });
  });
})();