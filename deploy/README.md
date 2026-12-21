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

## Office 文档（doc/docx/ppt/pptx/xls/xlsx）的阅读链路

Office 文件不走自研渲染，而是先用 LibreOffice 转成 PDF，再交给 pdf.js
逐页渲染 —— 这样它们和 PDF 共用同一套能力：缩放、选字、按需取页、全屏演示。

### 必需组件

```bash
# 只装 core+impress 是不够的：docx 会报 "source file could not be loaded"
sudo apt-get install -y libreoffice-writer libreoffice-impress libreoffice-draw
```

Writer 缺了会导致**所有** doc/docx 转换失败（Impress 同理对应 ppt/pptx）。

### 中文字体映射（关键，否则中文全变成西文字体的 fallback）

Office 文档通常声明「宋体 / 微软雅黑 / 思源黑体」这类 Windows 字体，
本机没有时 fontconfig 会兜到 DejaVu，中文靠逐字 fallback 拼出来，
字形、字宽、行高全都不对。

仓库里带了映射表 `deploy/fonts/69-office-cn-fonts.conf`：

```bash
sudo cp deploy/fonts/69-office-cn-fonts.conf /etc/fonts/conf.d/
sudo fc-cache -f
# 验证（应指向 Noto，而不是 DejaVu）
fc-match "宋体"; fc-match "微软雅黑"; fc-match "思源黑体"
```

映射关系：

| 文档里的字体 | 实际使用 |
|---|---|
| 宋体 / SimSun / 新宋体 / 仿宋 / 思源宋体 | Noto Serif CJK SC |
| 微软雅黑 / 黑体 / SimHei / 思源黑体 / 等线 | Noto Sans CJK SC |
| 楷体 / KaiTi | AR PL KaitiM GB |
| Consolas | Noto Sans Mono CJK SC |

### 两个已知坑

1. **OOXML 包里用反斜杠当路径分隔符**（`ppt\slideMasters/`）时
   LibreOffice 会拒绝加载整份文档。`app/parse.py: repair_office_zip()`
   会在转换前自动归一化条目名，无需手工处理。
2. **`page_count` 可能过期**：解析时按文本块估的页数，与转换后的实际
   页数常常不一致（某 docx 记 1 页、实际 4 页）。前端已改为以
   `PDF.total`（pdf.js 读到的真实页数）为准。

### 转换产物缓存

- PDF 落在 `cache/preview/{doc_id}.pdf`
- 预览接口 `GET /api/doc/{id}/raw` 同源直出 + Range，供 pdf.js 分段取数
- 原文件或字体变化后，删掉 `cache/preview/{doc_id}*` 即会重新转换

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