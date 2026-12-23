/* 首屏预置：在 CSS 绘制前把「侧栏瘦身 / 深色主题」恢复到 html 上。
 *
 * 为什么单独拆一个小文件、放在 <head> 里同步加载：
 * 这两个状态存在 localStorage，原本要等页面底部的 app.js 跑完才加 class。
 * 中间那一帧是「宽侧栏 + 浅色」，随后才变窄 / 变暗 —— 刷新时侧栏和
 * 收起按钮会明显弹跳一下。放到 head 里同步执行，首帧就是正确状态。
 *
 * 必须走独立文件而不是内联 <script>：CSP 是 script-src 'self'，内联会被拦。
 */
(function () {
  try {
    var mobile = window.matchMedia && window.matchMedia('(max-width: 860px)').matches;
    if (!mobile && localStorage.getItem('ad-slim') === '1') {
      document.documentElement.classList.add('slim-side');
    }
    if (localStorage.getItem('ad-theme') === 'dark') {
      document.documentElement.setAttribute('data-theme', 'dark');
    }
  } catch (e) { /* 隐私模式读 localStorage 会抛错，忽略 */ }
})();
