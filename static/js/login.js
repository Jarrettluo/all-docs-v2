(function () {
  var PREFIX = document.documentElement.getAttribute('data-prefix') || '';
  var form = document.getElementById('loginForm');
  var pw = document.getElementById('pw');
  var btn = document.getElementById('btnLogin');
  var err = document.getElementById('loginErr');

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    if (!pw.value) return;
    btn.disabled = true;
    btn.textContent = '验证中…';
    err.textContent = '';

    fetch(PREFIX + '/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ password: pw.value })
    }).then(function (r) { return r.json().then(function (j) { return { s: r.status, j: j }; }); })
      .then(function (x) {
        if (x.s === 200 && x.j.code === 0) {
          var next = new URLSearchParams(location.search).get('next');
          location.replace(next || (PREFIX + '/'));
          return;
        }
        err.textContent = x.j.msg || '口令不正确';
        btn.disabled = false; btn.textContent = '进入';
        pw.select();
      })
      .catch(function () {
        err.textContent = '网络异常，请重试';
        btn.disabled = false; btn.textContent = '进入';
      });
  });
})();
