/* 全文档 · Service Worker
 *
 * 目标：弱网/离线时还能打开书架与已读过的页面，不要把「断网」变成「白屏」。
 *
 * 三条原则（都踩过）：
 * 1. 绝不缓存 /api/ —— 响应里带用户数据（阅读记录、令牌、审计），
 *    缓存下来会造成「换个人用同一台设备看到别人的内容」。
 * 2. 静态资源 stale-while-revalidate：先给缓存（快），后台更新（下次新）。
 * 3. 页面导航 network-first：先要最新的，失败才回落到缓存，
 *    避免用户看到几天前的旧书架还以为文档丢了。
 *
 * 版本号变了会全量清旧缓存 —— 改前端后记得改这里，
 * 否则用户会一直用旧 JS（最难排查的一类「bug」）。
 */
const VERSION = 'v4';   // v4: 阅读页返回回来源页（back=），前端 JS 改了要清旧缓存
const PREFIX = '__PREFIX__';
const SHELL = PREFIX + '/';
const OFFLINE_URL = PREFIX + '/offline';

const PRECACHE = [
  PREFIX + '/static/app.css',
  PREFIX + '/static/js/app.js',
  PREFIX + '/static/icon-192.png',
  PREFIX + '/static/icon-512.png',
];

self.addEventListener('install', (e) => {
  // 逐个 add，单个失败不该让整个安装失败（旧版本 Safari 会因某个 404 全挂）
  e.waitUntil(
    caches.open(VERSION).then((c) =>
      Promise.all(PRECACHE.map((u) => c.add(u).catch(() => {})))
    ).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

function isApi(url) {
  return url.pathname.indexOf(PREFIX + '/api/') === 0;
}
function isStatic(url) {
  return url.pathname.indexOf(PREFIX + '/static/') === 0;
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // 接口一律走网络，绝不缓存
  if (isApi(url)) return;

  // 静态资源：先给缓存，后台悄悄更新
  if (isStatic(url)) {
    e.respondWith(
      caches.open(VERSION).then(async (c) => {
        const hit = await c.match(req);
        const fetching = fetch(req).then((res) => {
          if (res && res.ok) c.put(req, res.clone());
          return res;
        }).catch(() => null);
        return hit || (await fetching) || Response.error();
      })
    );
    return;
  }

  // 页面导航：先网络，失败回落缓存，再失败给离线页
  if (req.mode === 'navigate') {
    e.respondWith(
      fetch(req).then((res) => {
        // 只缓存成功的 HTML，登录跳转不缓存
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(VERSION).then((c) => c.put(req, copy)).catch(() => {});
        }
        return res;
      }).catch(async () => {
        const hit = await caches.match(req);
        if (hit) return hit;
        const shell = await caches.match(SHELL);
        if (shell) return shell;
        return (await caches.match(OFFLINE_URL)) || Response.error();
      })
    );
  }
});