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

### 👥 用户与权限

**三种角色**，每种角色有一组默认权限，也可以给单个用户微调：

| 角色 | 查看 | 下载 | 上传 | 分享 | 删除 | 用户管理 |
|---|:--:|:--:|:--:|:--:|:--:|:--:|
| **管理员** `admin` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **普通用户** `user` | ✅ | ✅ | ✅ | ✅ | — | — |
| **只读用户** `viewer` | ✅ | ✅ | — | — | — | — |

六个权限项是**能力**，不是页面开关：

| 权限 | 含义 |
|---|---|
| `view` | 浏览书架、全文检索、进入阅读器 |
| `download` | 下载原文件 |
| `upload` | 上传入库、改元数据、重新解析 |
| `share` | 创建对外分享链接 |
| `delete` | 删除文档（不可恢复，谨慎授予） |
| `manage` | 管理用户与角色 |

**权限的覆盖规则**（这是整套设计的核心，一句话）：

> 角色只决定**默认值**；给某个用户单独勾选过权限后，就以那份清单为准。

举例：把 `carol` 设成 `viewer`（只读），再单独勾上「上传」，
她就变成「能看能下能传、但不能分享不能删」——角色仍是 `viewer`，
只是权限被显式覆盖。想撤销覆盖，把勾选恢复成和角色预设一致即可。

**开放注册**

- 默认开放（`ALLOW_REGISTER=1`），新注册的一律是**普通用户**
- **第一个注册的账号自动成为管理员** —— 新装实例不至于没人能管
- 想关掉自助注册：`ALLOW_REGISTER=0`，之后只能由管理员建号
- 注册有校验：用户名 2–32 位字母数字 `_ . -`，密码至少 6 位，重名直接拒

**账号安全**

- 口令 PBKDF2-SHA256 / 210k 轮，只存哈希，明文不落盘
- 会话是 HMAC 签名的无状态 Cookie（`httponly` + `samesite=lax`）
- **每次请求都读库校验用户状态** —— 停用账号或改权限立即生效，不用等重新登录
- 登录失败限速：同 IP 10 分钟 8 次
- 任何用户都能自己改密码（需验证原密码）

**安全边界（防误操作）**

- 最后一个管理员**不能被降级、停用或删除** —— 否则没人能再进管理页
- 不能删除或停用自己
- **删除用户不删他上传的文档**，只解除归属（变成公共文档）。文档是资产，删人连带删资料不可逆

**权限拦截在哪一层**

集中在 `app/main.py` 的 `_required_perm()`，按「路径 + HTTP 方法」映射到所需能力，
在中间件里统一判定。这样做的好处是**不会漏**——新增路由只要路径落在既有规则里就自动受控，
不需要记得在每个 handler 里手写一遍校验。

前端会按权限隐藏入口（无上传权限就不显示上传按钮、拖拽也不响应），
但那只是「不显示」，**真正的拦截在服务端**。

### 🔗 分享与权限

- 对外分享用临时链接 `/s/{token}`：可设**密码**、**有效期**、**下载次数上限**
- 匿名访客打开分享链接可以**在阅读器里浏览**（不只是下载），只读放行 token 绑定的那一份文档
- 分享链接是公开的，不走登录态 —— 收到链接的人不需要账号
- 大文件走对象存储预签名直链，不占服务器带宽

---

## 快速开始

三种部署方式，按你的场景选一种。**推荐 Docker Compose**：依赖全部打包好，
不用折腾 LibreOffice、Tesseract 和中文字体。

| 方式 | 适合 | 耗时 |
|---|---|---|
| **Docker Compose**（推荐） | 单机部署、想省事 | ~5 分钟（首次要拉镜像） |
| 裸机 + systemd | 已有自己的 PostgreSQL/MinIO，或要接现有的库 | ~15 分钟 |
| 只跑应用（连外部服务） | 云上已有托管数据库与对象存储 | ~10 分钟 |

---

## 🐳 用 Docker Compose 部署（推荐）

一条命令拉起三件套：PostgreSQL + MinIO + 应用，首次启动自动建库建表建桶。

### 1. 准备配置

```bash
git clone https://github.com/Jarrettluo/all-docs-v2.git
cd all-docs-v2

cp .env.example .env
vi .env      # 改掉这 4 个必填项
```

`.env` 里**必须**改的：

```bash
SESSION_SECRET=<openssl rand -hex 32>   # 会话签名密钥
POSTGRES_PASSWORD=<强密码>
MINIO_ROOT_PASSWORD=<至少 8 位>
STORAGE_PUBLIC_ENDPOINT=http://你的地址:9000
```

> **`STORAGE_PUBLIC_ENDPOINT` 是最容易写错的一项。**
> 下载走的是对象存储预签名直链，浏览器直接访问 MinIO，所以这里要写
> **浏览器能访问到的地址**（公网 IP 或域名），不能写容器内的 `minio:9000`。
> 写错的症状是：能浏览文档，但点下载报 `SignatureDoesNotMatch`。

### 2. 启动

```bash
docker compose up -d
docker compose ps          # 等 app 变成 healthy
docker compose logs -f app
```

首次启动大概 30–60 秒（应用要建表）。看到这行就好了：

```
[users] 尚无任何用户…请设置后重启，或通过注册接口创建首个账号
```

### 3. 创建管理员

打开 <http://localhost:7020>，点「注册」。

> **第一个注册的账号自动成为管理员**，之后注册的一律是普通用户。
> 这是为了新装实例不至于没人能管理——不需要预先设置什么口令。

### 4. 三个端口分别是干什么的

| 端口 | 服务 | 说明 |
|---|---|---|
| `7020` | 应用 | 主入口，浏览器访问这个 |
| `9000` | MinIO S3 API | **必须对外**，下载直链用 |
| `9001` | MinIO 控制台 | 可选，管理存储用；不需要就在 compose 里删掉那行 |

### 5. 数据在哪里

| 卷 | 内容 | 删除影响 |
|---|---|---|
| `db-data` | PostgreSQL 数据（文档元数据、全文索引、用户） | **不能删** |
| `minio-data` | 文档原文件、缩略图 | **不能删** |
| `cache-data` | Office→PDF 转换产物、解析缓存 | 可删，会自动重建 |

```bash
# 备份（建议做成定时任务）
docker compose exec db pg_dump -U alldocs -Fc alldocs > backup-$(date +%F).dump
docker run --rm -v all-docs-v2_minio-data:/d -v $PWD:/b alpine \
  tar czf /b/minio-$(date +%F).tar.gz -C /d .
```

### 6. 升级

```bash
git pull
docker compose build app
docker compose up -d app
```

表结构变更由应用启动时自动执行（`CREATE TABLE IF NOT EXISTS` + `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`），
**不需要手工跑迁移**。

---

## 🖥 裸机部署（systemd）

适合已经有 PostgreSQL 与 S3 兼容存储的情况。

### 依赖

```bash
sudo apt-get install -y postgresql-client libreoffice-writer libreoffice-impress \
                        libreoffice-draw tesseract-ocr tesseract-ocr-chi-sim \
                        tesseract-ocr-chi-tra catdoc fonts-noto-cjk

python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

> **三个坑，都踩过：**
> 1. `libreoffice-writer` 缺了会导致**所有** doc/docx 转换失败，`impress` 同理对应 ppt/pptx。
>    只装 `libreoffice-core` 会报 `source file could not be loaded`。
> 2. 没有 `fonts-noto-cjk`，Word 里声明的「宋体/微软雅黑」会兜底到 DejaVu，
>    中文靠逐字拼凑，字形字宽行高全错。把 `deploy/fonts/69-office-cn-fonts.conf`
>    拷到 `/etc/fonts/conf.d/` 再 `fc-cache -f`。
> 3. 旧版 `.doc/.xls/.ppt` 需要 `catdoc` 兜底。

### 配置

```bash
cat > .env <<'EOF'
DATABASE_URL=postgresql://alldocs:your-password@127.0.0.1:5432/alldocs

STORAGE_BACKEND=minio          # minio | obs（华为云）
STORAGE_BUCKET=all-docs
S3_ENDPOINT=http://127.0.0.1:9000
S3_REGION=us-east-1
S3_ACCESS_KEY=your-access-key
S3_SECRET_KEY=your-secret-key
S3_PATH_STYLE=true
STORAGE_PUBLIC_ENDPOINT=http://127.0.0.1:9000   # 浏览器可达的地址

SESSION_SECRET=<openssl rand -hex 32>
ALLOW_REGISTER=1               # 0 = 关闭自助注册，只能管理员建号

VAULT_CACHE=/var/lib/all-docs/cache
EOF
chmod 600 .env
```

数据库需要 `pg_trgm` 与 `pgcrypto` 扩展。表结构在应用启动时**自动创建**，不用跑迁移脚本：

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
```

### 启动

```bash
./run.sh                      # 默认 127.0.0.1:7020
HOST=0.0.0.0 PORT=8080 ./run.sh
```

打开 <http://127.0.0.1:7020/>，**注册第一个账号（自动是管理员）**。

### systemd

```bash
sudo cp deploy/alldocs-v2.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now alldocs-v2
```

### 批量导入

```bash
python3 import.py ~/课件/                              # 子目录名作为专题
python3 import.py ~/标准文件/ --family "国家标准" --batch "2026版"
python3 import.py ~/课件/ --dry-run                    # 只看会导入什么
```

### 定时任务（备份 · 巡检 · 缓存清理）

三个单元都在 `deploy/` 里，装法一致：

```bash
sudo cp deploy/alldocs-{backup,health,cachegc}.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now alldocs-backup.timer alldocs-health.timer alldocs-cachegc.timer
```

| 单元 | 频率 | 做什么 |
|---|---|---|
| `alldocs-backup` | 每天 03:50 | `pg_dump -Fc` + 对象存储清单，保留 14 天 |
| `alldocs-health` | 每 5 分钟 | 依赖连通性、单元状态、磁盘、备份新鲜度、缓存体积 |
| `alldocs-cachegc` | 每周日 04:30 | 清孤儿缓存；preview 超 2GB 或 30 天按时间裁 |

**备份脚本的几个关键点**（都是踩出来的）：

- 备份后必须 `pg_restore --list` 校验，并确认 `docs/pages/chunks/users/collections/shares`
  六张表的数据段都在。否则会出现「文件生成成功但内容是空的」这种最危险的假成功。
- **不要写 `pg_restore ... | grep -q`**：`grep -q` 命中即退出，上游收到 `SIGPIPE(141)`，
  在 `pipefail` 下整条管道判为失败 —— 校验会永远不通过。
- 只备份数据库，不备份原始文件：原件在对象存储里有冗余，几十 GB 每天打包不现实。
  但会记一份对象清单（`objects-*.txt`），用于核对「库里记录的文件是否还在」。

**健康巡检为什么查「备份新鲜度」**：定时器可能因为各种原因静默失效（单元被 mask、
`Persistent=true` 但机器一直没开机）。只看「上次备份是否失败」发现不了，
查「26 小时内有没有新备份」才兜得住。

**缓存为什么要清**：每上传一份 Office 文档，`cache/preview/` 里就多一份 PDF 转换产物，
永不删除。409 份文档已经 300MB+，几千份会直接占满磁盘。清理分主次：`preview/` 可重建
（按大小/时间裁）、`thumbs/` 小且重建贵（只清孤儿）、`files/` 删了要从对象存储重拉（只清孤儿）。

---

## 🔧 反向代理（nginx）

挂在子路径 `/docs/` 下（`deploy/nginx/alldocs-443.conf` 是完整示例）：

```nginx
location = /docs { return 301 /docs/$is_args$args; }
location /docs/ {
    proxy_pass http://127.0.0.1:7020/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /docs;   # ← 关键，缺了链接会丢前缀
    client_max_body_size 320m;
    proxy_read_timeout 300s;
}
```

前端与后端都读 `X-Forwarded-Prefix`，**同一份代码挂根路径或子路径都行**，不用改配置。

对象存储的预签名直链需要「客户端能访问的地址 + 原始 Host 头」才不破签名，
所以单独开一个端口反代（示例见 `deploy/nginx/alldocs-storage.conf`，只放行 GET/HEAD）。

---

## 📦 容器打包说明

给想自己改镜像、或想在 K8s/其他编排上跑的人。

### 镜像里有什么

```dockerfile
FROM python:3.11-slim-bookworm
```

系统层装了四组东西，**每一组都对应一类文档能力**：

| 组件 | 作用 | 不装的后果 |
|---|---|---|
| `libreoffice-writer` / `impress` / `draw` | Word/PPT 转 PDF | doc/docx/ppt/pptx 原版面预览全部失效 |
| `tesseract-ocr` + `chi_sim`/`chi_tra` | 扫描件 OCR | 扫描版 PDF 只能看图片，搜不到字 |
| `fonts-noto-cjk` + 字体映射配置 | 中文字体 | 中文显示为方框或错误字形 |
| `catdoc` | 旧版 .doc/.xls 兜底 | 老文档解析失败 |

### 为什么镜像 1.1–1.4 GB

主要体积在 LibreOffice（约 700 MB）。这是**刻意的取舍**：宁可镜像大，
也不要用户装完发现「Word 打不开」。

**只想收 PDF 的场景**可以瘦身：删掉 Dockerfile 里 `libreoffice-*` 三个包，
镜像能降到 ~400 MB，文字检索仍可用，只是失去 Office 原版面预览。

### 构建

```bash
# 直接用 compose（会读 docker-compose.yml 的 build 配置）
docker compose build app

# 或者手工构建并推到你自己的 registry
docker build -t registry.example.com/alldocs-v2:2.0 .
docker push registry.example.com/alldocs-v2:2.0
```

### 运行时约定

| 项 | 值 | 说明 |
|---|---|---|
| 监听 | `0.0.0.0:7020` | 由镜像 `ENV HOST/PORT` 给 |
| 用户 | `alldocs` (uid 10001) | 非 root 运行 |
| 可写卷 | `/data/cache` | 解析缓存，可随时清空 |
| 健康检查 | `GET /healthz` | 已内置在镜像和 compose 里 |
| init 进程 | `tini` | LibreOffice 会 fork 子进程，没有 init 容易留僵尸 |

### K8s 部署要点

```yaml
# 关键片段
livenessProbe:
  httpGet: { path: /healthz, port: 7020 }
  initialDelaySeconds: 40      # 启动要建表 + 等 DB
readinessProbe:
  httpGet: { path: /healthz, port: 7020 }
resources:
  requests: { memory: 512Mi, cpu: 250m }
  limits:   { memory: 2Gi }    # LibreOffice 单次转换峰值约 500MB
```

- **不要给 replicas > 1**：入库是进程内串行队列，多副本会重复解析同一文件。
  要横向扩，得先把解析队列外置（当前版本没做）。
- `VAULT_CACHE` 建议挂 `emptyDir`，它是纯缓存，丢了只是下次重新转换。
- 数据库与对象存储用外部服务，不要把 PostgreSQL 塞进同一个 Pod。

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

**账号与权限**（新增）：

| 方法 | 路径 | 需要的权限 | 说明 |
|---|---|---|---|
| POST | `/api/register` | 公开 | 注册。首个账号自动成为管理员 |
| GET | `/api/register_state` | 公开 | 是否开放注册 / 是否首装 |
| POST | `/api/login` | 公开 | 登录（用户名 + 密码） |
| POST | `/api/logout` | 公开 | 登出（删 Cookie） |
| GET | `/api/auth/state` | 公开 | 当前登录态与用户权限 |
| GET | `/api/me` | 登录 | 我的资料与有效权限 |
| POST | `/api/me/password` | 登录 | 改自己的密码（需验证原密码） |
| GET | `/api/users/meta` | `manage` | 权限项与角色预设元数据 |
| GET | `/api/users` | `manage` | 用户列表 |
| POST | `/api/users` | `manage` | 新建用户 |
| POST | `/api/users/{id}/update` | `manage` | 改角色/权限/启停/重置密码 |
| DELETE | `/api/users/{id}` | `manage` | 删除用户（保留其文档） |

| GET | `/api/agent/*` | 智能体接口（Bearer key） |
| GET | `/healthz` | 健康检查（无需鉴权） |

访问 `/api/_swagger` 有内置的接口调试页。

---

## 安全设计

- **会话**：HMAC-SHA256 签名的无状态 Cookie（`httponly` + `samesite=lax`），不落库；
  密钥换掉即全体登出
- **会话即时失效**：每次请求都查库校验用户状态，停用账号或改权限**立即生效**，
  不用等 Cookie 过期
- **口令**：PBKDF2-SHA256 / 210k 轮，只存哈希，明文不落盘
- **权限拦截**：集中在中间件 `_required_perm()`，按「路径 + 方法」映射能力，
  新增路由自动受控，不依赖每个 handler 记得写校验
- **最后一个管理员保护**：不能被降级、停用或删除，避免把管理入口锁死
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