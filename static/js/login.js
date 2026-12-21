(function () {
  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var form = document.getElementById('loginForm');
  var username = document.getElementById('username');
  var pw = document.getElementById('pw');
  var btn = document.getElementById('btnLogin');
  var err = document.getElementById('loginErr');
  var regSwitch = document.getElementById('regSwitch');
  var regLink = document.getElementById('regLink');

  function fail(msg) {
    err.textContent = msg || '登录失败';
    btn.disabled = false; btn.textContent = '登录';
  }

  // 注册开关由服务端决定，前端不要写死
  fetch(PREFIX + '/api/register_state', { credentials: 'same-origin' })
    .then(function (r) { return r.json(); })
    .then(function (j) {
      var open = j && j.data && j.data.open;
      var bootstrap = j && j.data && j.data.needs_bootstrap;
      if (open || bootstrap) regSwitch.hidden = false;
      if (bootstrap && regLink) regLink.textContent = '创建第一个账号（管理员）';
      // 首次部署：注册就是入口，直接把焦点给注册链接
      if (bootstrap) document.querySelector('.login-sub').textContent = '首次部署 · 创建管理员账号后即可使用';
    })
    .catch(function () {});

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var u = (username.value || '').trim();
    if (!u || !pw.value) return;
    btn.disabled = true;
    btn.textContent = '登录中…';
    err.textContent = '';

    fetch(PREFIX + '/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ username: u, password: pw.value })
    }).then(function (r) { return r.json().then(function (j) { return { s: r.status, j: j }; }); })
      .then(function (x) {
        if (x.s === 200 && x.j.code === 0) {
          var next = new URLSearchParams(location.search).get('next');
          location.replace(next || (PREFIX + '/'));
          return;
        }
        fail(x.j.msg || '用户名或密码不正确');
        pw.select();
      })
      .catch(function () { fail('网络异常，请重试'); });
  });
})();