<div align="center">

# 全文档 v2 · All Docs v2

**把成套课件、标准、专利、白皮书收进一处 —— 中文全文检索精确到页，进入沉浸式阅读。**

FastAPI + PostgreSQL 全文检索 + 原生 HTML/CSS/JS（零构建、零 npm、零打包器）

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![No Build Step](https://img.shields.io/badge/frontend-no%20build%20step-brightgreen)]()

</div>

![书架](docs/screenshots/02-shelf.png)

---

## 这是什么

一个**单用户私有文档库**：把 PDF、Word、PPT、Excel、图片、Markdown 全部收进来，
自动归类成专题，中文全文检索能精确定位到「第几页第几行」，点开就直接跳到那一页。

它起源于 [all-docs](https://github.com/Jarrettluo/all-docs)（Spring Boot + Vue2 + MySQL + Redis + Elasticsearch + MinIO 六件套）。
六件套里任何一件挂掉，检索就废了；中文检索还得靠 IK 分词插件版本对齐；Vue2 前端在手机上基本没法用。
v2 用**单进程 + 单数据库**把这套东西重写了一遍，代码量降了一个数量级，纸面性能反而更好。

---

## 功能

### 📚 书架与归档

| 能力 | 说明 |
|---|---|
| **多格式入库** | PDF、Word（doc/docx/wps/rtf）、PPT、Excel、CSV、TXT/Markdown/HTML、图片（OCR） |
| **自动去重** | 按 SHA-256 指纹，重复文件直接跳过，不会出现「同一份课件传三次」 |
| **自动归组** | 从文件名推断专题：`第01讲/第02讲` 聚成一册，`GB/T 35273-2020` 按标准号归组，专利按专利号归组 |
| **元数据抽取** | 自动识别标准号、专利号、年份、出版社；可手工修正 |
| **批量操作** | 多选后统一改专题、设批次、打标签、加入合集、删除 |
| **合集** | 跨专题的自定义清单，比如「2026 新员工必读」 |
| **批量导入 CLI** | `import.py` 递归导入整个目录，子目录名即专题 |

### 🔍 全文检索

- **中文分词 + 二元组双路召回**：短词（`检索`）与长句（`个人信息安全规范`）都能命中，不依赖 ES 和 IK 插件
- **两种模式**：`精确`（整词 AND，按 `ts_rank_cd` 排序）与 `模糊`（`pg_trgm` 相似度，容忍错字漏字）
- **加权重排**：标题命中 > 完整短语命中 > 零散词命中，避免二元组误召回把不相关文档顶到前面
- **结出命中位置**：每份文档显示命中次数、命中页码、原文高亮片段
- **成组展示**：结果按「专题 / 批次 / 类型 / 年份」分组，一眼看到一整批
- **点进去即定位**：打开阅读器自动跳到命中页并高亮

![检索](docs/screenshots/03-search.png)

### 📖 沉浸阅读

三种渲染模式，按文档类型自动选择：

**① 重排模式（文字类）** —— 正文重新排版，像看书一样

- 字号 13–24px、行距 1.4–2.3、版心宽窄可调
- 纸白 / 米黄 / 夜读三套主题
- 按标题层级自动生成目录
- 选中文字可复制，键盘 ←/→ 翻页

![重排阅读](docs/screenshots/04-reader-reflow.png)

**② 原文模式（PDF / Office）** —— 保留原始版面，pdf.js 逐页渲染

- 基于 pdf.js 6.5，**Range 按需取数**：300+ 页的扫描书首屏不到 2 秒
- 支持缩放、捏合、选中文字（官方 TextLayer 对齐真实字形）
- 每页可展开文字层，方便复制
- 目录按页生成，命中页标红

![原文阅读](docs/screenshots/05-reader-original.png)

**③ 全屏演示** —— 投屏讲课时只留页面，其余全隐藏，Esc 退出

![全屏演示](docs/screenshots/10-present.png)

另外：阅读进度自动记忆，「继续阅读」一键续读；同专题的上下篇在文末直接跳转。

### 📄 各格式的还原度

**Word / PPT** —— 用 LibreOffice 转 PDF 再交给 pdf.js，与 PDF 共用同一套能力：
缩放、选字、按需取页、全屏演示。仓库里带了 `deploy/fonts/69-office-cn-fonts.conf`
中文字体映射表，否则 Word 里声明的「宋体/微软雅黑」在这类 Linux 机器上会兜底到 DejaVu，
字形字宽行高全都不对。

![Word](docs/screenshots/07-word.png)

**Excel** —— 不走「转 PDF」这条路，而是用 x-spreadsheet 忠实还原表格本体：
列宽、合并单元格、主题色、数字格式（千分位/百分比/货币）、公式重算、多 sheet 页签。
表格就该是表格，转成 PDF 反而失去了可读性。

![Excel](docs/screenshots/08-excel.png)

**HTML** —— 放进 `sandbox` iframe（**不给 `allow-same-origin`**），拿到不透明源，
读不到本站 cookie 与 localStorage，同时保留它自己的样式与脚本。

### 🤖 智能体接入

内置一套给 AI agent 用的 REST 接口 + 一段可直接复制的提示词：

| 接口 | 作用 |
|---|---|
| `POST /api/agent/search` | 检索（结果已重排，返回命中页与片段） |
| `GET /api/agent/doc/{id}` | 读全文（分页） |
| `GET /api/agent/doc/{id}/download` | 下载原件 |
| `POST /api/agent/upload` | 上传入库（可无人值守） |

认证走 `Authorization: Bearer <key>`，key 首次调用时自动生成到 `data/agent_key.txt`。
每次调用都写进 `agent_calls` 表，页面上的「调用记录」能看到谁在什么时候查了什么。

### 🔗 分享与权限

- 私有库默认单用户，一个口令换一个 HMAC 签名会话 Cookie（PBKDF2 存哈希，明文不落盘）
- 对外分享用临时链接 `/s/{token}`：可设**密码**、**有效期**、**下载次数上限**
- 匿名访客打开分享链接可以**在阅读器里浏览**（不只是下载），只读放行 token 绑定的那一份文档
- 大文件走对象存储预签名直链，不占服务器带宽

---

## 快速开始

### 依赖

```bash
# 系统包
sudo apt-get install -y postgresql-client libreoffice-writer libreoffice-impress \
                        libreoffice-draw tesseract-ocr tesseract-ocr-chi-sim catdoc

# Python
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

> `libreoffice-writer` 缺了会导致**所有** doc/docx 转换失败，`impress` 同理对应 ppt/pptx。
> 只装 `libreoffice-core` 是不够的，会报 `source file could not be loaded`。

### 配置

```bash
cat > .env <<'EOF'
DATABASE_URL=postgresql://alldocs:your-password@127.0.0.1:5432/alldocs

# 对象存储（MinIO / 华为云 OBS / 任意 S3 兼容）
STORAGE_BACKEND=minio
STORAGE_BUCKET=all-docs
S3_ENDPOINT=http://127.0.0.1:9000
S3_REGION=us-east-1
S3_ACCESS_KEY=your-access-key
S3_SECRET_KEY=your-secret-key
S3_PATH_STYLE=true
STORAGE_PUBLIC_ENDPOINT=http://127.0.0.1:9000

# 访问鉴权
SESSION_SECRET=<openssl rand -hex 32>
ADMIN_PASSWORD_HASH=<下面的命令生成>

# 本地缓存（可随时删，删了会自动重建）
VAULT_CACHE=/var/lib/all-docs/cache
EOF
chmod 600 .env

# 生成口令哈希
python3 -c "import sys;sys.path.insert(0,'.');from app import auth;print(auth.hash_password('你的口令'))"
```

数据库需要 `pg_trgm` 与 `pgcrypto` 扩展，表结构在应用启动时**自动创建**（`db.SCHEMA`），不用跑迁移脚本。

### 启动

```bash
./run.sh                      # 默认 127.0.0.1:7020
HOST=0.0.0.0 PORT=8080 ./run.sh
```

打开 <http://127.0.0.1:7020/>，输入口令进入。

### 批量导入

```bash
python3 import.py ~/课件/                              # 子目录名作为专题
python3 import.py ~/标准文件/ --family "国家标准" --batch "2026版"
python3 import.py ~/课件/ --dry-run                    # 只看会导入什么
```

---

## 部署

### systemd

```bash
sudo cp deploy/alldocs-v2.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now alldocs-v2
```

### nginx 子路径反代

挂在 `/docs/` 下（`deploy/nginx/alldocs-443.conf` 是完整示例）：

```nginx
location = /docs { return 301 /docs/$is_args$args; }
location /docs/ {
    proxy_pass http://127.0.0.1:7020/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /docs;   # ← 关键，缺了应用生成的链接会丢前缀
    client_max_body_size 320m;
    proxy_read_timeout 300s;
}
```

前端与后端都读 `X-Forwarded-Prefix`，**同一份代码挂根路径或子路径都行**，不用改配置。
对象存储的预签名直链需要「客户端能访问的地址 + 原始 Host 头」才不破签名，
所以单独开一个端口反代（示例见 `deploy/nginx/alldocs-storage.conf`，只放行 GET/HEAD）。

完整运维笔记见 [`deploy/README.md`](deploy/README.md)。

---

## 架构

```
all-docs-v2/
├── app/
│   ├── main.py      FastAPI 路由：页面 / API / 文件流 / 智能体接口
│   ├── db.py        PostgreSQL 建表与访问（tsvector + pg_trgm 索引）
│   ├── parse.py     各格式解析 → 分页文本 + 结构化块 + 缩略图
│   ├── search.py    检索：切词 / 双路召回 / 加权 / 成组 / 高亮片段
│   ├── service.py   入库流水线：存盘 → 去重 → 解析 → 切片 → 索引 → 推断
│   ├── store.py     对象存储（boto3 统一 MinIO / OBS / S3）
│   ├── auth.py      会话 Cookie 与口令校验
│   ├── share.py     分享链接：token / 密码 / 有效期 / 次数
│   └── agent.py     智能体 key 与调用记录
├── static/
│   ├── index.html   书架
│   ├── reader.html  阅读器
│   ├── share.html   分享落地页
│   ├── app.css     书架样式（纸 · 墨 · 朱砂）
│   ├── reader.css  阅读器样式（三主题 × 三模式）
│   ├── js/         app.js / reader.js / login.js / share.js
│   └── vendor/     pdf.js 6.5 · x-spreadsheet · yue.css（全部本地，无 CDN）
├── deploy/         systemd · nginx · 中文字体映射
├── docs/           产品设计 · 截图
├── import.py       批量导入 CLI
└── run.sh          启动脚本
```

**约 4800 行 Python + 7000 行前端代码**，没有打包器、没有 npm、没有 node_modules。

### 检索是怎么工作的

```
入库：  原文 ──► jieba 搜索模式分词 ──► tokens（空格分隔）
                              └────► tsvector('simple', tokens)  GIN 索引
              └──► 原文全文 ──────► pg_trgm GIN 索引（模糊召回）

查询：  "个人信息安全规范"
          ├─ 精确：jieba 切词 → tsquery AND → ts_rank_cd 排序
          └─ 模糊：拆二元组 → trgm 相似度 OR
        ↓
     加权重排：标题命中 ×N + 完整短语命中 ×M
        ↓
     成组：按专题 / 批次 / 类型 / 年份
        ↓
     返回：命中页码 + 高亮片段
```

为什么不用 Elasticsearch：万级文档量下 PostgreSQL 的 GIN 索引完全够用，
而少一个中间件就少一类「检索突然挂了」的故障。中文分词用 jieba 在写入时做，
查询时用同样规则构造 `tsquery`，两侧一致就不会出现「明明有这个词却搜不到」。

### 解析策略

| 格式 | 做法 |
|---|---|
| PDF | PyMuPDF 抽文字；文字过少的页自动走 tesseract OCR |
| Word | python-docx 按段落样式识别标题层级，表格转 HTML |
| PPT | python-pptx 提取每页文本框与备注，剔除模板噪声 |
| Excel | openpyxl 读单元格样式/合并/数字格式/公式，前端 x-spreadsheet 渲染 |
| 图片 | tesseract OCR（chi_sim + eng） |
| 旧版 doc/xls/ppt | `catdoc` 兜底，或先 LibreOffice 转新格式 |

**Office 的 OOXML 有个坑**：有些文件包里用反斜杠当路径分隔符（`ppt\slideMasters/`），
LibreOffice 会拒绝加载整份文档。`parse.py: repair_office_zip()` 在转换前自动归一化条目名。

**扫描版 PDF 的 OCR**：入库时默认只识别前 30 页（避免大文件卡住上传队列）。
要全文可检索需自己跑全量 OCR 再回填 —— 见 `deploy/README.md`。

---

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/home` | 首页聚合（统计 + 近期 + 继续阅读 + 分组） |
| GET | `/api/docs` | 文档列表（kind/family/batch/year/sort/limit/offset） |
| GET | `/api/doc/{id}` | 文档详情（结构化块 + 同专题 + 阅读进度） |
| GET | `/api/search` | 全文检索（q/kind/family/tag/year/mode/group） |
| GET | `/api/facets` | 侧栏聚合（类型/专题/批次/年份/标签） |
| GET | `/api/doc/{id}/page/{n}` | 第 n 页文本 |
| GET | `/api/doc/{id}/raw` | 原始 PDF 字节（支持 Range，供 pdf.js 分段取数） |
| GET | `/api/doc/{id}/render/{n}` | 第 n 页图片（服务端渲染，用于缩略图/分享） |
| GET | `/api/doc/{id}/thumb` | 缩略图 |
| GET | `/api/doc/{id}/download` | 下载原件（302 到预签名直链） |
| POST | `/api/upload` | 批量上传（multipart，字段 `files`） |
| POST | `/api/doc/{id}/update` | 修改元数据 |
| POST | `/api/doc/{id}/reparse` | 重新解析 |
| POST | `/api/doc/{id}/progress` | 保存阅读进度 |
| POST | `/api/bulk` | 批量改专题/批次/标签/合集/删除 |
| GET/POST/DELETE | `/api/collections…` | 合集管理 |
| POST | `/api/doc/{id}/share` | 创建分享链接 |
| GET | `/s/{token}` | 分享落地页（可选密码） |
| GET | `/api/agent/*` | 智能体接口（Bearer key） |
| GET | `/healthz` | 健康检查（无需鉴权） |

访问 `/api/_swagger` 有内置的接口调试页。

---

## 安全设计

- **会话**：HMAC-SHA256 签名的无状态 Cookie，不落库；密钥换掉即全体登出
- **口令**：PBKDF2-SHA256 / 210k 轮，只存哈希
- **登录限速**：同 IP 10 分钟内 8 次失败即锁，进程内实现（单进程部署够用）
- **CSP**：默认 `script-src 'self'`，无内联脚本；只有用户上传的 HTML 原件在 iframe 里放开 inline（沙箱隔离）
- **上传的 HTML**：`sandbox` iframe 且**不给 `allow-same-origin`** → 不透明源，碰不到父页面与 cookie
- **对象存储**：公网反代只放行 GET/HEAD，写操作走内网
- **智能体 key**：独立于口令，泄露了可以单独重置，不影响登录

---

## 与 v1 的对比

| | v1（all-docs） | v2（本仓库） |
|---|---|---|
| 后端 | Spring Boot（6 个 Maven 模块） | FastAPI（8 个 Python 文件） |
| 中间件 | MySQL + Redis + Elasticsearch + MinIO | PostgreSQL + 对象存储 |
| 中文检索 | IK 分词插件（版本必须对齐） | jieba + pg_trgm（纯 SQL） |
| 前端 | Vue2 + ViewUI + webpack | 原生 HTML/CSS/JS，零构建 |
| 手机 | 基本不可用 | 专门适配（底部 Tab、侧滑、单栏） |
| 预览 | 第三方组件 | pdf.js 6.5 + x-spreadsheet + 重排引擎 |
| 部署 | Docker Compose 四容器 | 单进程 + 单库 + 一个桶 |

v1 的统计、评论、点赞、审核流没有搬过来 —— 个人/小团队文档库用不上，反而拖慢主链路。
v1 仓库已归档，代码仍可查阅。

---

## 已知限制

- **单用户**：没有多租户与 RBAC。要对外分享请用分享链接，或在 nginx 层加 Basic Auth。
- **PostgreSQL 是硬依赖**：早期原型用 SQLite FTS5，但中文检索质量与并发都不够，现已全面改为 PostgreSQL（`pg_trgm` + `tsvector`）。`migrate_sqlite.py` 可把旧的 SQLite 数据搬过来。
- **旧版 `.doc`/`.ppt`/`.xls`** 依赖 `catdoc` 或 LibreOffice，复杂排版可能丢失；建议转成新格式再入库。
- **扫描版 OCR** 质量取决于扫描清晰度，默认只识别前 30 页（见上文）。
- **单写入者**：入库是串行队列（2 线程），大批量导入需要等，但不影响读取。
- **pdf.js 与老浏览器**：需要支持 ES modules 的浏览器（Chrome 90+ / Safari 15+）。

---

## 许可

[MIT](LICENSE)

第三方组件：
- [pdf.js](https://github.com/mozilla/pdf.js) — Apache-2.0
- [x-spreadsheet](https://github.com/myliang/x-spreadsheet) — MIT
- [yue.css](https://github.com/sofish/yue.css) — MIT