# 部署与运维

本目录记录生产环境的部署配置，便于服务器故障时快速恢复。

## 服务

`alldocs-v2.service` —— systemd 单元，监听 `127.0.0.1:7020`。

```bash
sudo cp deploy/alldocs-v2.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now alldocs-v2
```

## nginx

三个站点配置，对应 `/etc/nginx/sites-available/`：

| 文件 | 作用 |
|---|---|
| `nginx/vibecoding.conf` | 80 端口。`/docs/` 反代到 7020（`X-Forwarded-Prefix /docs`）；另有本站其他项目 |
| `nginx/alldocs-443.conf` | 443 端口 HTTPS。复用 `alldocs.tech` 证书，`/docs/` 反代到 7020 |
| `nginx/alldocs-storage.conf` | 7010 端口。MinIO 只读反代，供预签名直链下载使用（`limit_except GET HEAD { deny all; }`） |

```bash
sudo cp deploy/nginx/*.conf /etc/nginx/sites-available/
# 注意：vibecoding.conf 含本站其他项目的配置，覆盖前务必先 diff
sudo ln -sf /etc/nginx/sites-available/alldocs-443 /etc/nginx/sites-enabled/
sudo nginx -t && sudo nginx -s reload
```

### 两个坑

1. **nginx 1.18 不支持 `http2 on;`**（那是 1.25+ 语法），必须写成 `listen 443 ssl http2;`
2. **反代必须带 `X-Forwarded-Prefix /docs`**，否则应用生成的链接会丢前缀；
   Swagger 页用相对地址 `./openapi.json` 也是为了适配前缀

## 环境变量

`.env`（chmod 600）不入库，需要的键：

```
DATABASE_URL=postgresql://...@127.0.0.1:5433/alldocs
STORAGE_BACKEND=minio
STORAGE_BUCKET=all-docs
S3_ENDPOINT=http://127.0.0.1:9000
S3_ACCESS_KEY=...
S3_SECRET_KEY=...
STORAGE_PUBLIC_ENDPOINT=http://alldocs.tech:7010

# 访问鉴权
SESSION_SECRET=...            # 会话 Cookie 的 HMAC 密钥
ADMIN_PASSWORD_HASH=...       # 口令的 PBKDF2 哈希，明文不落盘

# 可选
MAX_UPLOAD_MB=200
PUBLIC_HOST=alldocs.tech
```

生成口令哈希：

```bash
python3 -c "import sys;sys.path.insert(0,'.');from app import auth;print(auth.hash_password('你的口令'))"
```

改 `SESSION_SECRET` 会让所有已登录会话失效。

## 智能体 Key

首次调用 `app.agent.api_key()` 时自动生成，落在 `data/agent_key.txt`（600 权限）。
`data/` 已在 `.gitignore` 中，**不要提交**。

定时任务（如股票日报归档）走 `POST /api/agent/upload` + `Authorization: Bearer <key>`，
从该文件读取即可。

## 安全检查清单

- [ ] 外网只开放必要端口（当前：80 / 443 / 7001 / 7009 / 7010 / 6006 / 6008）
- [ ] MinIO(9000/9001)、Redis(6380)、MySQL(3306)、alist(5244) 均只绑 `127.0.0.1`
- [ ] `/old-docs/` 已关闭（内容已导入库内「历史资料」专题）
- [ ] `.env` 权限 600，且 `git status` 里看不到
- [ ] `data/agent_key.txt` 不在版本库中