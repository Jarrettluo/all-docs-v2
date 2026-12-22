/* PWA 注册：把应用装到主屏幕，弱网/离线时还能打开。
 *
 * 两个注意点（都踩过）：
 * 1. 只在 https 或 localhost 下注册 —— http 页面调 register() 会直接抛错，
 *    而生产环境走 https 反代，本地开发走 127.0.0.1，两种情况都覆盖。
 * 2. 路径要带部署前缀（/docs/sw.js 而不是 /sw.js），
 *    否则子路径部署时 scope 对不上，注册会失败（控制台只报一句
 *    "The path of the provided scope is not under the max scope"）。
 */
(function () {
  if (!('serviceWorker' in navigator)) return;

  var prefix = (document.documentElement.getAttribute('data-prefix') || '').replace(/\/$/, '');
  var secure = location.protocol === 'https:'
    || location.hostname === 'localhost'
    || location.hostname === '127.0.0.1';
  if (!secure) return;

  window.addEventListener('load', function () {
    navigator.serviceWorker.register(prefix + '/sw.js', { scope: prefix + '/' })
      .catch(function () {
        // 注册失败不影响正常使用（只是失去离线能力），静默处理
      });
  });
})();