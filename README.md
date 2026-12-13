# 全文档 v2 · 课件与文档库

> 把成套的课件、专利、标准收进一处，中文全文检索精确到页，进入沉浸式阅读。

这是从 `Jarrettluo/all-docs` 的 `v2/` 目录独立出来的仓库（原版 Spring Boot + Vue2 + ES 四件套仍在旧仓库，不再维护）。
**后端 Python FastAPI，前端原生 HTML/CSS/JS（无框架、无构建、无 npm）**，用单进程栈替掉「MySQL + Redis + ES + MinIO」，解决部署重、检索易挂、移动端不可用的问题。

线上地址：**http://alldocs.tech/docs/**（另可用 https://alldocs.tech:7009/docs/）

## 独立部署

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export VAULT_DATA=/path/to/data   # 数据目录：vault.db + files/ + thumbs/
./run.sh                          # 默认 127.0.0.1:7020
```

systemd 单元见 `deploy/alldocs-v2.service`；nginx 反代到 `/docs/` 时会传 `X-Forwarded-Prefix`，前端自动适配前缀。

---

## 为什么重写

| 痛点（v1） | v2 的做法 |
|---|---|
| 依赖 MySQL + Redis + ES + MinIO 四件套，任一挂掉检索就废 | SQLite 单文件（FTS5 全文索引），零外部依赖 |
| 中文检索依赖 IK 分词插件，版本对不上就建不了索引 | jieba 切词 + 汉字二元组混合召回，短词长词都能命中 |
| 前端 Vue2 + ViewUI，手机上基本没法用 | 原生 HTML/CSS/JS，移动端/平板专门适配 |
| 只能一份份上传，成套课件难管理 | 专题自动归组 + 合集 + 批量导入工具 |
| 预览靠第三方组件，PDF 体验差 | 重排阅读（可调字号/行距/版心/主题）+ 原文逐页渲染双模式 |
| 检索结果只给标题，不知道命中了什么 | 逐页命中定位 + 原文高亮 + 精确到页的跳转 |

---

## 功能

### 文档管理
- **格式**：PDF、Word（doc/docx）、PPT、Excel、CSV、TXT/Markdown、图片（OCR）
- **批量导入**：网页多选拖拽，或 `import.py` 整目录递归导入
- **自动去重**：按 SHA-256，重复文件直接跳过
- **自动归组**：按文件名推断「专题」（`第01讲/第02讲` 自动聚成一组，`GB/T 35273-2020` 按标准号归组，专利按专利号归组）
- **元数据**：自动抽取标准号、专利号、年份；支持手工修正标题/专题/批次/标签
- **批量操作**：多选后统一改专题、设批次、加标签、加入合集、删除

### 全文检索
- 中文分词 + 二元组召回，短词（"检索"）与长句（"个人信息安全规范"）都能命中
- 标题命中加权、短语命中加权，避免二元组误召回把不相关文档排前面
- 结果按「专题 / 批次 / 类型 / 年份」成组，一眼看到一整批
- 每条结果显示命中次数、命中页、原文高亮片段
- 点进阅读器直接定位到命中页并高亮

### 沉浸阅读
- **重排模式**：正文重排，可调字号（13–24px）、行距（1.4–2.3）、版心宽度、纸白/米黄/夜读三主题
- **原文模式**：PDF 逐页高清渲染，保留原始版式；每页可展开文字层
- **目录**：重排模式按标题层级生成；原文模式按页生成，命中页标红
- **同专题上下篇**：文末直接跳转，成套课件可以一路读下去
- **进度记忆**：自动保存阅读位置，首页「继续阅读」一键续读
- 键盘 ←/→ 翻页，`/` 聚焦搜索，Esc 关闭面板

### 响应式
- 桌面：左侧书架 + 主阅读区
- 平板：侧栏收窄，栅格自适应
- 手机：底部 Tab 栏、侧滑菜单、正文单栏、触控友好

---

## 快速开始

```bash
# 1. 依赖
pip3 install -r requirements.txt
# 系统依赖（OCR 与旧版 doc 需要）
apt-get install -y tesseract-ocr tesseract-ocr-chi-sim catdoc

# 2. 启动（默认 127.0.0.1:7020）
./run.sh

# 3. 打开
open http://127.0.0.1:7020/
```

数据目录默认 `~/all-docs-v2/data`，可用 `VAULT_DATA` 覆盖，内含 `vault.db`（SQLite）、`files/`（原文件）、`thumbs/`（缩略图）。

### 批量导入

```bash
# 递归导入整个目录，子目录名作为专题
python3 import.py ~/课件/

# 指定专题与批次
python3 import.py ~/标准文件/ --family "国家标准" --batch "2026版"

# 只看会导入什么
python3 import.py ~/课件/ --dry-run
```

### systemd 部署

```bash
cp deploy/alldocs-v2.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now alldocs-v2
```

nginx 子路径反代（`/docs/`）：

```nginx
location = /docs { return 301 /docs/$is_args$args; }
location /docs/ {
    proxy_pass http://127.0.0.1:7020/;
    proxy_set_header X-Forwarded-Prefix /docs;
    client_max_body_size 320m;
    proxy_read_timeout 300s;
}
```

前端会自动读取 `X-Forwarded-Prefix`，同一份代码既能挂根路径也能挂子路径。

---

## 架构

```
v2/
├── app/
│   ├── main.py       FastAPI 路由（页面 / API / 文件流）
│   ├── db.py         SQLite 建表与访问（含 FTS5 虚表）
│   ├── parse.py      各格式解析 -> 页码文本 + 结构化块 + 缩略图
│   ├── search.py     检索（切词/召回/加权/成组/高亮片段）
│   └── service.py    入库流水线（存盘/去重/解析/索引/元数据推断）
├── static/
│   ├── index.html    书架
│   ├── reader.html   阅读器
│   ├── app.css      书架样式（纸·墨·朱砂）
│   ├── reader.css   阅读器样式（三主题）
│   └── js/
│       ├── app.js   书架逻辑
│       └── reader.js 阅读器逻辑
├── import.py         批量导入 CLI
├── run.sh            启动脚本
└── requirements.txt
```

**检索原理**：入库时把每页文本切成「jieba 搜索模式词 + 汉字二元组」写入 FTS5；
查询时把用户输入同样处理成 FTS5 表达式，先精确召回，无结果再退化为逐词 OR；
最后用「标题命中 + 完整短语命中次数」重新排序，避免纯 bm25 在中文短词上的偏差。

**解析策略**：PDF 用 PyMuPDF 抽文字，文字过少的页自动走 tesseract OCR（默认最多 30 页）；
Word 按段落样式识别标题层级、表格转 HTML；PPT 提取每页文本框与备注，剔除 Markdown 噪声；
Excel/CSV 每个工作表转成一张表 + 一份纯文本。

---

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/docs` | 文档列表（kind/family/batch/year/sort/limit/offset） |
| GET | `/api/doc/{id}` | 文档详情（含结构化块、同专题、阅读进度） |
| POST | `/api/upload` | 批量上传（multipart，字段 `files`） |
| POST | `/api/doc/{id}/update` | 修改元数据 |
| POST | `/api/doc/{id}/reparse` | 重新解析 |
| DELETE | `/api/doc/{id}` | 删除文档 |
| GET | `/api/search` | 全文检索（q/kind/family/batch/tag/year/group） |
| GET | `/api/facets` | 侧栏聚合（类型/专题/批次/年份/标签） |
| GET | `/api/doc/{id}/page/{n}` | 第 n 页文本 |
| GET | `/api/doc/{id}/render/{n}` | 第 n 页图片（仅 PDF） |
| GET | `/api/doc/{id}/thumb` | 缩略图 |
| GET | `/api/doc/{id}/download` | 下载原文件 |
| POST | `/api/doc/{id}/progress` | 保存阅读进度 |
| GET | `/api/home` | 首页聚合 |
| GET/POST/DELETE | `/api/collections...` | 合集管理 |
| POST | `/api/bulk` | 批量改专题/批次/标签/合集/删除 |

---

## 与原版的关系

- 根目录的 Spring Boot 版（`all-docs-*` 模块）**未改动**，仍在原分支上。
- v2 在 `v2/` 目录下，独立进程、独立端口、独立数据目录，互不影响。
- 原版的统计模块、评论、点赞、审核流没有搬到 v2 —— 个人/小团队文档库用不上，反而拖慢主链路。

## 已知限制

- 旧版 `.doc`/`.ppt`/`.xls` 依赖 `catdoc`，复杂排版可能丢失；建议转成新格式再入库。
- 扫描版 PDF 的 OCR 质量取决于扫描清晰度，默认最多识别 30 页（避免大文件卡住）。
- SQLite 单写入者，适合个人与小团队（万级文档无压力）；更大规模建议换 PostgreSQL + pg_jieba。
- 无多用户权限体系，默认单用户使用；如需对外分享，建议在 nginx 层加 Basic Auth。