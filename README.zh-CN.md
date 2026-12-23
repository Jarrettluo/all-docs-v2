<div align="center">

# 全文档 v2 · All Docs v2

**中文文档库：多格式入库 · 全文检索定位到页 · 沉浸式阅读 · 专题归档 · 多用户协作 · 对外分享**

FastAPI · PostgreSQL（tsvector + pg_trgm）· 原生 HTML/CSS/JS（零构建、零打包器）

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![No Build Step](https://img.shields.io/badge/frontend-no%20build%20step-brightgreen)]()

**阅读语言：** [English](README.md) · 简体中文 · [Français](README.fr.md) · [Español](README.es.md) · [Русский](README.ru.md) · [العربية](README.ar.md)

</div>

![书架](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/02-shelf.png)

---

## 概述

一个自托管的文档库：PDF、Word、PPT、Excel、Markdown、HTML、图片统一入库，
按专题归档，中文全文检索可定位到具体页码，点开即在阅读器中打开并跳到命中页。

- **入库**：多格式解析、SHA-256 去重、自动归组、元数据抽取、批量导入 CLI
- **检索**：jieba 分词 + PostgreSQL 全文索引 + pg_trgm 模糊召回，结果按专题/批次/类型/年份成组
- **阅读**：重排 / 原文 / 全屏演示三种模式，Word、PPT、Excel 有各自的还原方式
- **归档**：专题（实体容器）、合集（跨专题清单）、批次、标签
- **多人**：三种角色 + 六项能力权限，按用户覆盖；注册、登录、用户管理页
- **分享**：单文档或整个专题的对外链接，可设密码、有效期、下载次数，支持逐份浏览与整包下载
- **治理**：回收站（30 天）、版本历史、审计日志、统计页
- **智能体**：REST 接口 + 个人访问令牌，供 AI agent 检索与入库

代码规模：约 1 万行 Python、约 1.3 万行前端（JS/CSS/HTML），没有 npm、没有打包器。

---

## 功能

### 📚 书架与归档

| 能力 | 说明 |
|---|---|
| **多格式入库** | PDF、Word（doc/docx/wps/rtf）、PPT（ppt/pptx/dps）、Excel（xls/xlsx/csv/et）、TXT / Markdown / HTML、图片（OCR） |
| **文件校验** | 扩展名白名单 + 文件头魔数校验；默认单文件上限 200 MB（`MAX_UPLOAD_MB` 可调） |
| **自动去重** | 按 SHA-256 指纹，重复文件直接跳过 |
| **自动归组** | 从文件名识别系列（`第01讲/第02讲`）、标准号（`GB/T 35273-2020`）、专利号，挂到**已存在**的同名专题；不存在则留在「未归类」 |
| **元数据抽取** | 自动识别标准号、专利号、年份；专题、批次、标签、出版社、备注可手工修改 |
| **批量操作** | 多选后统一归入专题、设批次、加标签、加入合集、打包下载、移入回收站 |
| **打包下载** | 选中多份打成 zip（单次最多 200 份） |
| **合集** | 跨专题的自定义清单，按加入顺序排列 |
| **批次** | 同一批入库的文档打同一个自由文本标签，可按批次分组、筛选、批量修改 |
| **批量导入 CLI** | `import.py` 递归导入整个目录，子目录名作为专题 |

### 🗂 专题

专题是实体（`families` 表），文档通过 `family_id` 归属，一份文档只属于一个专题。

- **类型**：课程 / 研讨 / 系列 / 项目 / 其他
- **属性**：名称、简介、讲师、封面、可见性（内部可见 / 仅管理员）、成员分享开关、状态（正常 / 归档）
- **排序**：手动排序或按时间；时间序列专题（日报类）在首页按月份分层
- **页面**：书架按专题分组展示（每个专题默认展示 6 份，可展开）；专题总览页列出全部专题；专题页列出该专题全部文档
- **列表**：未归类的文档单独成组；历史遗留的空专题可在专题页归档或删除（删除只解绑文档，不删文档）

### 🔍 全文检索

- **中文分词 + 二元组双路召回**：短词（`检索`）与长句（`个人信息安全规范`）都能命中，不依赖 ES 或分词插件
- **两种模式**：`精确`（整词 AND，按 `ts_rank_cd` 排序）与 `模糊`（`pg_trgm` 相似度，容忍错字漏字）；精确无结果时自动降级到模糊
- **查询语法**：`"数据 仓房"` 引号表示短语，`-废弃` 减号表示排除
- **加权重排**：标题命中 > 完整短语命中 > 零散词命中
- **命中定位**：返回命中次数、命中页码、原文高亮片段
- **成组展示**：按专题 / 批次 / 类型 / 年份分组
- **点开即定位**：打开阅读器自动跳到命中页并高亮

![检索](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/03-search.png)

### 📖 沉浸阅读

三种渲染模式，按文档类型自动选择。

**① 重排模式（文字类）**：正文重新排版

- 字号 13–24px、行距 1.4–2.3、版心宽窄（窄/中/宽）可调
- 纸白 / 米黄 / 夜读三套主题
- 按标题层级生成目录，滚动时高亮当前章节
- 选中文字可复制；键盘 ←/→ 翻页

![重排阅读](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/04-reader-reflow.png)

**② 原文模式（PDF / Office）**：保留原始版面，pdf.js 逐页渲染

- pdf.js 6.5，Range 按需取数，大文件首屏只加载当前页
- 缩放、选中文字（TextLayer 对齐真实字形）；扫描页可点「查看文字」展开 OCR 结果
- 目录按页生成，命中页标红

![原文阅读](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/05-reader-original.png)

**③ 全屏演示**：只显示页面，其余界面隐藏

- 键盘（←/→/空格/Home/End）、滚轮、触屏左右滑动翻页
- Esc 或左上角按钮退出
- HTML 文档以原网页形式铺满展示（保留其样式与脚本）

![全屏演示](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/10-present.png)

其他阅读器能力：阅读进度按用户保存，「继续阅读」一键续读；同专题上下篇在文末跳转；HTML 原件在沙箱 iframe 中渲染。

![字号与版式](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/06-reader-typography.png)

### 📄 各格式的还原度

**Word / PPT**：LibreOffice 转 PDF，再交给 pdf.js，与 PDF 共用缩放、选字、按需取页、全屏演示。
仓库内提供 `deploy/fonts/69-office-cn-fonts.conf` 中文字体映射，将文档声明的「宋体 / 微软雅黑」等映射到 Noto CJK，避免字形、字宽、行高偏差。

![Word](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/07-word.png)

**Excel**：不转 PDF，用 x-spreadsheet 还原表格本体：列宽、合并单元格、主题色、数字格式、公式、多 sheet 页签。

![Excel](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/08-excel.png)

**PPT**：与 Word 同一条链路（转 PDF 后逐页渲染）。

![PPT](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/09-ppt.png)

**HTML**：放在 `sandbox` iframe（不含 `allow-same-origin`）中渲染，页面自带样式与脚本照常运行，无法访问本站 Cookie 与 localStorage。

### 📤 分享

对外链接 `/s/{token}`，不需要账号即可打开。

| 维度 | 说明 |
|---|---|
| **范围** | 单份文档，或整个专题 |
| **专题分享** | 以清单形式展示全部成员：每份可在线浏览、可单独下载，也可「下载整个专题」（zip） |
| **密码** | 可选；校验通过后种下 12 小时的访问凭证 Cookie |
| **有效期** | 1 天 / 7 天 / 30 天 / 永久 |
| **下载次数** | 可选上限。逐份下载与整包下载都计数；次数用完后仅可在线浏览 |
| **在线浏览** | 匿名访客在阅读器中只读浏览授权范围内的文档 |
| **访问记录** | 记录 IP、UA、时间、动作（浏览 / 下载），按分享汇总 |
| **落地页** | 文档与专题同一版式：顶部显示分享人昵称与分享时间，底部为本站链接 |

专题分享保持「压缩包」语义：清单内的每一份都可访问，范围外的文档无论怎样改 `doc` 参数都返回 404。
被分享的文档进入回收站时，相关分享立即失效。

### 🗑 回收站与版本历史

- **回收站**：删除为软删，保留 30 天（`TRASH_KEEP_DAYS`），可恢复；也支持彻底删除
- **版本历史**：替换文档内容时自动归档原版本，保留最近 10 个（`VERSION_KEEP`），可回滚

### 🧾 审计与统计

- **审计日志**：记录登录 / 登出 / 注册、上传、下载、查看、修改属性、重新解析、删除、创建与撤销分享、访问分享、用户与令牌的新建 / 修改 / 删除、批量操作。管理页可按动作、用户、时间筛选；另提供「清理 180 天前记录」操作
- **统计页**：文档总数、类型分布、专题 / 批次数量、页数与字符数、热门文档（浏览 / 下载）、解析失败清单

### 🤖 智能体接入

给 AI agent 用的 REST 接口与一段可直接复制的提示词（页面内「接入 AI」）：

| 接口 | 作用 |
|---|---|
| `POST /api/agent/search` | 检索（结果已重排，返回命中页与片段） |
| `GET /api/agent/doc/{id}` | 读全文（分页） |
| `GET /api/agent/doc/{id}/download` | 下载原件 |
| `POST /api/agent/upload` | 上传入库 |

- 认证：`Authorization: Bearer <token>`
- 令牌按用户签发，默认有效期 90 天，库里只存哈希；可停用、吊销、轮换。每个用户有一个「默认令牌」随提示词一起复制
- 兼容旧的全局 key（`AGENT_API_KEY` 环境变量或 `data/agent_key.txt`）
- 每次调用写入 `agent_calls`，页面「调用记录」可查

### 👥 用户与权限

**三种角色**，各有默认权限，也可给单个用户单独勾选：

| 角色 | 查看 | 下载 | 上传 | 分享 | 删除 | 用户管理 |
|---|:--:|:--:|:--:|:--:|:--:|:--:|
| **管理员** `admin` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **普通用户** `user` | ✅ | ✅ | ✅ | ✅ | — | — |
| **只读用户** `viewer` | ✅ | ✅ | — | — | — | — |

六项能力：

| 权限 | 含义 |
|---|---|
| `view` | 浏览书架、全文检索、进入阅读器 |
| `download` | 下载原文件 |
| `upload` | 上传入库、修改元数据、重新解析 |
| `share` | 创建与撤销对外分享 |
| `delete` | 删除文档 |
| `manage` | 管理用户、专题与系统设置 |

**覆盖规则**：角色只决定默认值；对某个用户单独勾选过权限后，以那份清单为准。

**注册与账号**

- 默认开放注册（`ALLOW_REGISTER=1`，可用 `0` 关闭）；新注册账号为普通用户
- 库内没有任何用户时，第一个注册的账号自动成为管理员
- 账号为手机号（11 位）或邮箱；密码至少 6 位
- 口令 PBKDF2-SHA256 / 210k 轮，只存哈希
- 会话为 HMAC 签名的无状态 Cookie（`httponly` + `samesite=lax`，30 天）
- 每次请求都读库校验用户状态：停用账号或修改权限立即生效
- 登录失败限速：同一 IP 5 分钟内 10 次；注册失败限速：5 分钟内 6 次
- 用户可自行修改密码（需验证原密码）

**边界保护**

- 最后一个管理员不能被降级、停用或删除
- 不能删除或停用自己
- 删除用户不删除其上传的文档，只解除归属（成为公共文档）
- 文档归属：本人可管理自己的文档；他人的文档需要 `manage` 或对应能力

**拦截位置**

集中在 `app/main.py` 的 `_required_perm()`，按「路径 + HTTP 方法」映射到能力，在中间件统一判定；批量操作等按 body 区分的动作在 handler 内再判一次。前端按权限隐藏入口，服务端为实际拦截点。

### 📱 手机端与 PWA

- 底部四个入口：书架 / 检索 / 入库 / 我的；侧栏为抽屉式
- 桌面端侧栏可收起为图标栏，收起状态跨刷新保留
- 上传面板：多文件选择、上传进度、解析进度跟踪
- 文档详情在手机上为整页
- 阅读器：点击屏幕切换工具栏、沉浸模式；原文模式支持全屏演示的滑动翻页与退出按钮
- PWA：`manifest.webmanifest` + Service Worker（页面 network-first、静态资源 stale-while-revalidate、`/api/` 不缓存）+ 离线页

<table>
  <tr>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/11-mobile-shelf.png" width="240" alt="手机书架"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/12-mobile-reader.png" width="240" alt="手机重排阅读"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/13-mobile-original.png" width="240" alt="手机原文阅读"></td>
  </tr>
</table>

---

## 快速开始

| 方式 | 适合 | 耗时 |
|---|---|---|
| **Docker Compose**（推荐） | 单机部署 | 约 5 分钟（首次拉镜像） |
| 裸机 + systemd | 已有 PostgreSQL / S3 兼容存储 | 约 15 分钟 |
| 只跑应用 | 使用托管数据库与对象存储 | 约 10 分钟 |

**资源**：三个容器常驻约 400 MB 内存，建议单机至少 2 GB 可用内存（Word / PPT 转换时 LibreOffice 会短时占用数百 MB）；磁盘主要是镜像（约 1 GB）与文档本身。

---

## 🐳 Docker Compose 部署（推荐）

一条命令拉起 PostgreSQL + MinIO + 应用，首次启动自动建库建表建桶。

### 1. 准备配置

```bash
git clone https://github.com/Jarrettluo/all-docs-v2.git
cd all-docs-v2

cp .env.example .env
vi .env
```

`.env` 必填项：

```bash
SESSION_SECRET=***                       # 会话签名密钥，openssl rand -hex 32
POSTGRES_PASSWORD=***                    # PostgreSQL 口令
MINIO_ROOT_USER=alldocs
MINIO_ROOT_PASSWORD=***                  # MinIO 口令（至少 8 位）
STORAGE_PUBLIC_ENDPOINT=http://你的地址:9000
```

`STORAGE_PUBLIC_ENDPOINT` 是浏览器访问下载直链的地址：下载走对象存储预签名 URL，浏览器直接连 MinIO，
所以要写**浏览器可达的地址**（公网 IP 或域名），不能写容器内的 `minio:9000`。
写错时表现为能浏览文档，但点下载报 `SignatureDoesNotMatch`。

### 2. 启动

```bash
docker compose up -d
docker compose ps          # 等 app 变成 healthy
docker compose logs -f app
```

首次启动约 30–60 秒（建表）。日志出现 `[users] 尚无任何用户…` 即就绪。

### 3. 创建管理员

打开 <http://localhost:7020>，点「注册」；第一个注册的账号自动成为管理员。

账号填 11 位手机号或邮箱（如 `admin@example.com`），密码至少 6 位；填纯用户名会被拒绝。

### 4. 端口

| 端口 | 服务 | 说明 |
|---|---|---|
| `7020` | 应用 | 主入口 |
| `9000` | MinIO S3 API | 必须对外，下载直链用 |
| `9001` | MinIO 控制台 | 可选 |

### 5. 数据卷

| 卷 | 内容 | 删除影响 |
|---|---|---|
| `db-data` | PostgreSQL 数据（元数据、全文索引、用户） | 不能删 |
| `minio-data` | 文档原文件、缩略图 | 不能删 |
| `cache-data` | Office→PDF 转换产物、解析缓存 | 可删，自动重建 |

```bash
# 备份示例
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

表结构变更由应用启动时自动执行（`CREATE TABLE IF NOT EXISTS` + `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`）。

---

## 🖥 裸机部署（systemd）

### 依赖

```bash
sudo apt-get install -y postgresql-client libreoffice-writer libreoffice-impress \
                        libreoffice-draw tesseract-ocr tesseract-ocr-chi-sim \
                        tesseract-ocr-chi-tra catdoc fonts-noto-cjk

python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

- `libreoffice-writer` 对应 doc/docx，`libreoffice-impress` 对应 ppt/pptx，`libreoffice-draw` 对应图形对象；只装 `libreoffice-core` 会报 `source file could not be loaded`
- 缺少 `fonts-noto-cjk` 时，Word 里声明的中文字体名会回退到 DejaVu；将 `deploy/fonts/69-office-cn-fonts.conf` 复制到 `/etc/fonts/conf.d/` 并执行 `fc-cache -f`
- 旧版 `.doc/.xls/.ppt` 由 `catdoc` 兜底

### 配置

```bash
cat > .env <<'EOF'
DATABASE_URL=postgresql://alldocs:***@127.0.0.1:5432/alldocs

STORAGE_BACKEND=minio          # minio | obs（华为云）
STORAGE_BUCKET=all-docs
S3_ENDPOINT=http://127.0.0.1:9000
S3_REGION=us-east-1
S3_ACCESS_KEY=***
S3_SECRET_KEY=***
S3_PATH_STYLE=true
STORAGE_PUBLIC_ENDPOINT=http://127.0.0.1:9000

SESSION_SECRET=***             # openssl rand -hex 32
ALLOW_REGISTER=1

VAULT_CACHE=/var/lib/all-docs/cache
EOF
chmod 600 .env
```

数据库需要两个扩展；表结构在应用启动时自动创建：

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
```

### 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `DATABASE_URL` | — | PostgreSQL 连接串（必填） |
| `SESSION_SECRET` | — | 会话与令牌签名密钥（必填） |
| `STORAGE_BACKEND` | `minio` | `minio`（含 S3 兼容）或 `obs` |
| `STORAGE_BUCKET` | `all-docs` | 桶名 |
| `S3_ENDPOINT` / `S3_REGION` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_PATH_STYLE` | — | 对象存储连接 |
| `STORAGE_PUBLIC_ENDPOINT` | — | 浏览器访问预签名直链的地址 |
| `VAULT_CACHE` | `/home/ubuntu/all-docs-v2/cache` | 解析缓存目录 |
| `VAULT_PREFIX` | 空 | 子路径部署前缀（通常由反代 `X-Forwarded-Prefix` 提供） |
| `MAX_UPLOAD_MB` | `200` | 单文件上传上限 |
| `TRASH_KEEP_DAYS` | `30` | 回收站保留天数 |
| `VERSION_KEEP` | `10` | 每份文档保留的历史版本数 |
| `ALLOW_REGISTER` | `1` | 是否开放自助注册 |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH` | — | 无用户时用来引导首个管理员的备用方式 |
| `PUBLIC_HOST` | `alldocs.tech` | 反代后内网 Host 时用于生成提示词里的外链 |
| `APP_TZ` | `Asia/Shanghai` | 展示时区 |
| `AGENT_API_KEY` / `AGENT_KEY_PATH` | — | 兼容旧版的全局智能体 key |

### 启动

```bash
./run.sh                      # 默认 127.0.0.1:7020
HOST=0.0.0.0 PORT=8080 ./run.sh
```

打开 <http://127.0.0.1:7020/>，注册第一个账号（自动为管理员）。

### systemd

```bash
sudo cp deploy/alldocs-v2.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now alldocs-v2
```

### 批量导入

```bash
python3 import.py ~/课件/                              # 子目录名作为专题
python3 import.py ~/标准文件/ --family "国家标准" --batch "2026版"
python3 import.py ~/课件/ --dry-run                    # 只列出待导入文件
```

### 定时任务

```bash
sudo cp deploy/alldocs-{backup,health,cachegc}.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now alldocs-backup.timer alldocs-health.timer alldocs-cachegc.timer
```

| 单元 | 频率 | 做什么 |
|---|---|---|
| `alldocs-backup` | 每天 03:50 | `pg_dump -Fc` + 对象存储清单，保留 14 天 |
| `alldocs-health` | 每 5 分钟 | 依赖连通性、单元状态、磁盘、备份新鲜度、缓存体积 |
| `alldocs-cachegc` | 每周日 04:30 | 清理孤儿缓存；preview 超 2GB 或超过 30 天按时间裁剪 |

- 备份脚本在 `pg_dump` 后用 `pg_restore --list` 校验，并确认 `docs/pages/chunks/users/collections/shares` 六张表的数据段存在
- 只备份数据库，不打包原始文件；同时导出对象清单 `objects-*.txt`，用于核对库里记录与对象存储是否一致
- 健康巡检包含「26 小时内是否有新备份」，可以发现定时器静默失效
- 缓存清理分三类：`preview/` 可重建（按大小/时间裁剪）、`thumbs/`（只清孤儿）、`files/`（只清孤儿）

---

## 🔧 反向代理（nginx）

挂在子路径 `/docs/` 下（`deploy/nginx/alldocs-443.conf` 为完整示例）：

```nginx
location = /docs { return 301 /docs/$is_args$args; }
location /docs/ {
    proxy_pass http://127.0.0.1:7020/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /docs;
    client_max_body_size 320m;
    proxy_read_timeout 300s;
}
```

前后端都读 `X-Forwarded-Prefix`，根路径与子路径部署使用同一份代码。

对象存储的预签名直链需要客户端能访问的地址与原 Host，因此单独用一个端口反代（见 `deploy/nginx/alldocs-storage.conf`，只放行 GET/HEAD）。

---

## 📦 容器镜像

### 镜像内容

```dockerfile
FROM python:3.11-slim-bookworm
```

| 组件 | 作用 |
|---|---|
| `libreoffice-writer` / `impress` / `draw` | Word / PPT → PDF |
| `tesseract-ocr` + `chi_sim` / `chi_tra` | 扫描件 OCR |
| `fonts-noto-cjk` + 字体映射配置 | 中文字体 |
| `catdoc` | 旧版 .doc / .xls 兜底 |
| `tini` | 1 号进程，回收 LibreOffice 子进程 |

镜像约 1.1–1.4 GB，主要体积在 LibreOffice。只收 PDF 的场景可删掉 `libreoffice-*` 三个包，镜像约 400 MB，文字检索仍可用，失去 Office 原版面预览。

### 构建

```bash
docker compose build app
docker build -t registry.example.com/alldocs-v2:2.0 .
```

### 运行时约定

| 项 | 值 | 说明 |
|---|---|---|
| 监听 | `0.0.0.0:7020` | 由镜像 `ENV HOST/PORT` 设定 |
| 用户 | `alldocs` (uid 10001) | 非 root |
| 可写卷 | `/data/cache` | 解析缓存 |
| 健康检查 | `GET /healthz` | 镜像与 compose 均已配置 |

### K8s 要点

- **replicas 设为 1**：入库是进程内队列，多副本会重复解析同一文件
- `VAULT_CACHE` 可挂 `emptyDir`
- 数据库与对象存储使用外部服务
- `livenessProbe` / `readinessProbe` 用 `GET /healthz`，`initialDelaySeconds: 40`

---

## 架构

```
all-docs-v2/
├── app/
│   ├── main.py      FastAPI 路由：页面 / API / 文件流 / 智能体接口
│   ├── db.py        建表与访问（tsvector + pg_trgm 索引）
│   ├── parse.py     各格式解析 → 分页文本 + 结构化块 + 缩略图
│   ├── search.py    检索：切词 / 双路召回 / 加权 / 成组 / 高亮
│   ├── service.py   入库流水线：存盘 → 去重 → 解析 → 切片 → 索引 → 推断
│   ├── store.py     对象存储（boto3，支持 MinIO / OBS / S3）
│   ├── auth.py      会话 Cookie、口令哈希、登录限速
│   ├── users.py     用户、角色、权限
│   ├── families.py  专题
│   ├── share.py     分享链接：token / 密码 / 有效期 / 次数
│   ├── tokens.py    智能体令牌（默认令牌 / 轮换）
│   ├── agent.py     智能体接口鉴权与调用记录
│   ├── audit.py     审计日志
│   ├── ratelimit.py 请求限流
│   ├── cachegc.py   缓存清理（定时任务入口）
│   ├── timeutil.py  时区与时间格式化
│   └── __init__.py
├── static/
│   ├── index.html   书架 / 检索 / 专题 / 我的
│   ├── reader.html  阅读器
│   ├── share.html   分享落地页
│   ├── admin.html   系统管理
│   ├── login.html · register.html · offline.html
│   ├── app.css · reader.css · admin.css
│   ├── js/          boot.js · app.js · reader.js · admin.js · share.js · login.js · register.js · pwa.js
│   ├── sw.js · manifest.webmanifest · favicon.ico · icon-192.png · icon-512.png
│   └── vendor/      pdf.js 6.5 · x-spreadsheet · yue.css（本地文件，无 CDN）
├── deploy/          systemd · nginx · 中文字体映射 · initdb
├── docs/            产品设计 · 截图
├── scripts/         备份与健康巡检脚本
├── tests/           接口测试与 UI 测试
├── import.py        批量导入 CLI
├── migrate_sqlite.py / migrate_v1_mongo.py
└── run.sh
```

数据库共 15 张表：`docs`、`pages`、`chunks`、`collections`、`collection_docs`、`progress`、`jobs`、`users`、`doc_versions`、`shares`、`share_visits`、`families`、`agent_tokens`、`agent_calls`、`audit_logs`。

### 检索实现

```
入库：  原文 ──► jieba 搜索模式分词 ──► tokens（空格分隔）
                              └────► tsvector('simple', tokens)  GIN 索引
              └──► 原文全文 ──────► pg_trgm GIN 索引（模糊召回）

查询：  "个人信息安全规范"
          ├─ 精确：jieba 切词 → tsquery AND → ts_rank_cd 排序
          └─ 模糊：二元组 → trgm 相似度 OR
        ↓
     加权重排：标题命中 + 完整短语命中 + 零散词命中
        ↓
     成组：按专题 / 批次 / 类型 / 年份
        ↓
     返回：命中页码 + 高亮片段
```

中文分词在写入时完成，查询时用同一规则构造 `tsquery`，两侧一致。

### 解析策略

| 格式 | 做法 |
|---|---|
| PDF | PyMuPDF 抽取文字；文字过少的页走 tesseract OCR |
| Word | python-docx 按段落样式识别标题层级，表格转 HTML |
| PPT | python-pptx 提取每页文本框与备注 |
| Excel | openpyxl 读单元格样式 / 合并 / 数字格式 / 公式，前端 x-spreadsheet 渲染 |
| 图片 | tesseract OCR（chi_sim + eng） |
| 旧版 doc / xls / ppt | `catdoc` 兜底，或转新格式 |
| Markdown / HTML | 直接解析为文档块；HTML 保留原文渲染 |

- Office 的 OOXML 包内若使用反斜杠作为路径分隔符（如 `ppt\slideMasters/`），`parse.py` 的 `repair_office_zip()` 会在转换前归一化条目名
- 扫描版 PDF 默认只对前 30 页做 OCR（`parse_pdf(ocr_limit=30)`），避免大文件阻塞上传队列

---

## API

### 页面

| 路径 | 说明 |
|---|---|
| `GET /` | 书架（也承载检索、专题、我的等视图） |
| `GET /login` · `GET /register` | 登录 / 注册 |
| `GET /r/{doc_id}` | 阅读器 |
| `GET /me` · `GET /me/{sub}` | 个人中心与子页（docs / shares / reading / collections / account） |
| `GET /admin` | 系统管理 |
| `GET /s/{token}` · `GET /s/{token}/view` | 分享落地页 / 分享在线阅读 |
| `GET /offline` · `GET /sw.js` · `GET /manifest.webmanifest` | PWA |

### 文档

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/home` | 首页聚合（统计、近期、继续阅读、专题分组） |
| GET | `/api/docs` | 文档列表（kind / family / batch / year / sort / limit / offset） |
| GET | `/api/doc-status` | 解析进度（按 id 批量查询） |
| GET | `/api/doc/{id}` | 文档详情（结构化块、同专题、阅读进度） |
| DELETE | `/api/doc/{id}` | 移入回收站 |
| POST | `/api/doc/{id}/update` | 修改元数据 |
| POST | `/api/doc/{id}/reparse` | 重新解析 |
| POST | `/api/doc/{id}/replace` | 替换内容（原版本归档） |
| GET | `/api/doc/{id}/versions` · POST `/api/doc/{id}/versions/{vid}/restore` | 版本历史 / 回滚 |
| GET | `/api/doc/{id}/page/{n}` · `/api/doc/{id}/text` | 第 n 页文本 / 全文文本 |
| GET | `/api/doc/{id}/raw` | 原始 PDF 字节（支持 Range） |
| GET | `/api/doc/{id}/raw-html` | HTML 原件（短期签名） |
| GET | `/api/doc/{id}/file` · `/api/doc/{id}/download` | 预签名直链（内联 / 附件） |
| GET | `/api/doc/{id}/thumb` · `/api/doc/{id}/render/{page}` | 缩略图 / 第 n 页图片 |
| POST | `/api/doc/{id}/progress` · GET `/api/progress` | 保存 / 读取阅读进度 |
| POST | `/api/upload` | 批量上传（multipart，字段 `files`） |
| POST | `/api/bulk` | 批量改专题 / 批次 / 标签 / 合集 / 删除 |
| POST | `/api/download-zip` | 多份打包下载 |

### 检索与聚合

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/search` | 全文检索（q / kind / family / batch / tag / year / group / mode） |
| GET | `/api/facets` | 侧栏聚合（类型 / 专题 / 批次 / 年份 / 标签） |
| GET | `/api/stats` | 库统计 |

### 合集与专题

| 方法 | 路径 | 说明 |
|---|---|---|
| GET / POST | `/api/collections` | 合集列表 / 新建 |
| POST | `/api/collections/{cid}/docs` · DELETE `/api/collections/{cid}/docs/{doc_id}` | 加入 / 移出文档 |
| DELETE | `/api/collections/{cid}` | 删除合集 |
| GET / POST | `/api/families` | 专题列表 / 新建 |
| GET | `/api/families/{fid}` | 专题详情与分页文档 |
| POST | `/api/families/{fid}/update` · DELETE `/api/families/{fid}` | 修改 / 删除（默认只解绑文档） |
| POST | `/api/families/{fid}/bind` · `/reorder` | 移入文档 / 手动排序 |

### 回收站

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/trash` | 回收站列表 |
| POST | `/api/trash/{doc_id}/restore` | 恢复 |
| DELETE | `/api/trash/{doc_id}` | 彻底删除（仅回收站内文档） |

### 分享

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/doc/{id}/share` | 创建分享（`scope=doc|family`） |
| GET | `/api/doc/{id}/shares` · `/api/shares` | 某文档的分享 / 我创建的分享 |
| GET | `/api/shares/{sid}/visits` | 访问记录 |
| DELETE | `/api/shares/{sid}` | 撤销分享 |
| GET | `/api/s/{token}` | 分享信息（文档 / 成员清单） |
| POST | `/api/s/{token}/verify` | 校验密码，返回下载端点并种访问凭证 |
| GET | `/api/s/{token}/download?doc=` | 单份下载（计数） |
| GET | `/api/s/{token}/zip` | 专题整包下载（计数） |

### 账号、用户与权限

| 方法 | 路径 | 需要的权限 | 说明 |
|---|---|---|---|
| POST | `/api/register` | 公开 | 注册（首个账号为管理员） |
| GET | `/api/register_state` | 公开 | 是否开放注册 / 是否首装 |
| POST | `/api/login` · `/api/logout` | 公开 | 登录 / 登出 |
| GET | `/api/auth/state` | 公开 | 当前登录态与权限 |
| GET | `/api/me` · `/api/me/overview` | 登录 | 我的资料 / 统计 |
| GET | `/api/me/docs` · `/api/me/reading` · `/api/me/shares` | 登录 | 我上传的 / 我读过的 / 我的分享 |
| POST | `/api/me/password` | 登录 | 修改密码 |
| POST | `/api/me/claim-orphans` | `manage` | 认领无归属的存量文档 |
| GET | `/api/users/meta` | `manage` | 权限项与角色预设 |
| GET / POST | `/api/users` | `manage` | 用户列表 / 新建 |
| POST | `/api/users/{id}/update` · DELETE `/api/users/{id}` | `manage` | 修改（角色/权限/启停/重置密码） / 删除 |

### 管理

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/admin/docs` | 全部文档（含归属、状态、失败原因） |
| POST | `/api/admin/doc/{id}/patch` | 修改属性 / 转移归属 / 重置状态 |
| GET | `/api/admin/doc/{id}/history` | 该文档的操作记录 |
| GET | `/api/admin/audit` · `/api/admin/audit/stats` · POST `/api/admin/audit/purge` | 审计查询 / 统计 / 清理 |
| GET | `/api/admin/tags` · POST `/rename` · DELETE | 标签管理 |
| GET | `/api/admin/popular` | 热门文档（浏览 / 下载） |
| GET | `/api/admin/stats` | 系统统计 |

### 智能体

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/agent/ping` | 连通性探针（免鉴权） |
| GET | `/api/agent/info` · `/api/agent/key` · `/api/agent/prompt` | 接口说明 / 兼容 key / 提示词 |
| POST | `/api/agent/search` | 检索 |
| GET | `/api/agent/doc/{id}` · `/download` | 读全文 / 下载原件 |
| POST | `/api/agent/upload` | 上传入库 |
| GET / DELETE | `/api/agent/calls` | 调用记录 / 清空 |
| GET / POST | `/api/agent/tokens` | 令牌列表 / 签发 |
| DELETE | `/api/agent/tokens/{tid}` · POST `/toggle` | 吊销 / 启用停用 |
| POST | `/api/agent/tokens/rotate` | 轮换默认令牌 |

其他：`GET /healthz`、`GET /api/_swagger`（接口调试页）。

---

## 安全设计

- **会话**：HMAC-SHA256 签名的无状态 Cookie（`httponly`、`samesite=lax`）；更换 `SESSION_SECRET` 即全体登出
- **即时失效**：每次请求读库校验用户状态，停用或改权限立即生效
- **口令**：PBKDF2-SHA256 / 210k 轮，只存哈希
- **权限**：集中在中间件 `_required_perm()`，按路径与方法映射；批量操作按动作二次判定
- **管理员保护**：最后一个管理员不可降级、停用、删除；不能操作自己
- **限速**：登录 10 次 / 5 分钟 / IP；注册 6 次 / 5 分钟 / IP；读接口 600 次 / 分钟；写接口 120 次 / 分钟；分享口令校验 20 次 / 分钟
- **CSP**：默认 `script-src 'self'`，无内联脚本；上传的 HTML 在无 `allow-same-origin` 的 sandbox iframe 中运行
- **上传校验**：扩展名白名单 + 魔数校验 + 大小上限；按 SHA-256 去重
- **对象存储**：公网反代只放行 GET / HEAD，写入走内网
- **分享**：密码凭证为 HMAC 签名 Cookie（绑定 token，12 小时）；下载次数在服务端计数；专题分享按 `family_id` 校验成员范围
- **智能体令牌**：按用户签发，库内只存哈希，可停用、吊销、轮换
- **安全头**：`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Permissions-Policy`

---

## 测试

`tests/` 内含两套测试，均在隔离实例上运行（独立数据库、独立桶、独立端口），不接触生产数据：

```bash
bash tests/lab.sh               # 起隔离环境 → 跑接口测试 + UI 测试 → 清理
KEEP=1 bash tests/lab.sh        # 保留环境用于调试
SKIP_UI=1 bash tests/lab.sh     # 只跑接口测试
```

- **接口测试** `tests/run_all.py`：401 项，覆盖认证与权限、文档与解析、检索、分享、专题、回收站与版本、管理与智能体
- **UI 测试** `tests/ui/run_ui.js`：165 项，基于真实 Chrome，覆盖登录注册、书架、上传、检索、阅读器、系统管理、分享页与手机端

---

## 与 v1 的对比

| | v1 | v2（本仓库） |
|---|---|---|
| 后端 | Spring Boot（多模块 Maven） | FastAPI（17 个 Python 模块） |
| 中间件 | MySQL + Redis + Elasticsearch + MinIO | PostgreSQL + 对象存储 |
| 中文检索 | IK 分词插件 | jieba + pg_trgm |
| 前端 | Vue2 + webpack | 原生 HTML/CSS/JS，零构建 |
| 手机 | 桌面布局 | 独立适配（底部导航、抽屉侧栏、单栏、滑动翻页） |
| 预览 | 第三方组件 | pdf.js 6.5 + x-spreadsheet + 重排引擎 |
| 部署 | Docker Compose 四容器 | 单进程 + 单库 + 一个桶 |
| 用户 | 单用户 | 多用户、角色与权限、注册与用户管理 |

---

## 已知限制

- **单进程**：入库为进程内队列（2 线程），不支持多副本；横向扩展需把解析队列外置
- **PostgreSQL 为硬依赖**：全文检索与模糊召回依赖 `tsvector` 与 `pg_trgm`；`migrate_sqlite.py` 可迁移旧 SQLite 数据
- **旧版 .doc / .ppt / .xls**：依赖 `catdoc` 或 LibreOffice，复杂排版可能丢失
- **OCR**：质量取决于扫描清晰度；扫描版 PDF 默认只识别前 30 页
- **大文件**：单文件默认上限 200 MB；转换与 OCR 在上传后异步进行
- **浏览器**：需要支持 ES modules（Chrome 90+ / Safari 15+）

---

## 许可

[MIT](LICENSE)

第三方组件：

- [pdf.js](https://github.com/mozilla/pdf.js) — Apache-2.0
- [x-spreadsheet](https://github.com/myliang/x-spreadsheet) — MIT
- [yue.css](https://github.com/sofish/yue.css) — MIT
