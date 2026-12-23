<div align="center">

# All Docs v2

**A self-hosted document library: multi-format ingestion · page-level full-text search · immersive reading · collections · multi-user · public sharing**

FastAPI · PostgreSQL (tsvector + pg_trgm) · plain HTML/CSS/JS (no build step, no bundler)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![No Build Step](https://img.shields.io/badge/frontend-no%20build%20step-brightgreen)]()

**Read this in:** English · [简体中文](README.zh-CN.md) · [Français](README.fr.md) · [Español](README.es.md) · [Русский](README.ru.md) · [العربية](README.ar.md)

</div>

![Shelf](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/02-shelf.png)

---

## Overview

A self-hosted document library. PDF, Word, PPT, Excel, Markdown, HTML and images are ingested
through one pipeline, organized into collections, searchable in Chinese and English with results
that land on a specific page, and opened straight in the reader at the matching page.

- **Ingest** — multi-format parsing, SHA-256 deduplication, automatic grouping, metadata extraction, bulk import CLI
- **Search** — jieba segmentation + PostgreSQL full-text index + pg_trgm fuzzy recall; results grouped by collection / batch / type / year
- **Reading** — reflow / original / full-screen presentation modes; Word, PPT and Excel each have their own rendering path
- **Organization** — collections (first-class entities), cross-collection lists, batches, tags
- **Multi-user** — three roles + six capability permissions with per-user overrides; registration, login, user management
- **Sharing** — public links for one document or a whole collection, with optional password, expiry and download cap; per-file browsing plus zip download
- **Governance** — trash (30 days), version history, audit log, statistics
- **Agents** — REST endpoints + personal access tokens so AI agents can search and upload

Code base: about 10k lines of Python and 13k lines of frontend (JS/CSS/HTML). No npm, no bundler.

---

## Features

### 📚 Shelf and ingestion

| Capability | Details |
|---|---|
| **Formats** | PDF, Word (doc/docx/wps/rtf), PPT (ppt/pptx/dps), Excel (xls/xlsx/csv/et), TXT / Markdown / HTML, images (OCR) |
| **Validation** | Extension whitelist plus magic-byte check; default 200 MB per file (`MAX_UPLOAD_MB`) |
| **Deduplication** | SHA-256 fingerprint; duplicates are skipped |
| **Auto-grouping** | Series names (`第01讲/第02讲`), standard numbers (`GB/T 35273-2020`) and patent numbers are detected in filenames and attached to an **existing** collection of that name; otherwise the document stays unfiled |
| **Metadata** | Standard number, patent number and year are detected automatically; collection, batch, tags, publisher and notes are editable |
| **Bulk actions** | Select many documents to set collection, batch, tags, add to a list, zip them, or move to trash |
| **Zip download** | Up to 200 documents per archive |
| **Lists** | Custom cross-collection lists, kept in insertion order |
| **Batches** | A free-text label shared by documents ingested together; group, filter and bulk-edit by batch |
| **Import CLI** | `import.py` walks a directory tree; each subdirectory becomes a collection |

### 🗂 Collections

A collection is an entity (`families` table). Documents belong to it through `family_id`; one document belongs to exactly one collection.

- **Types** — course / seminar / series / project / other
- **Attributes** — name, description, lecturer, cover, visibility (internal / admins only), member-sharing switch, status (active / archived)
- **Ordering** — manual or by time; time-series collections (daily digests) are grouped by month on the home page
- **Pages** — the shelf groups documents by collection (6 per collection by default, expandable); a collections index lists all of them; each collection page lists its documents
- **Lists** — unfiled documents form their own group; empty legacy collections can be archived or deleted (deleting only unfiles documents, it never deletes them)

### 🔍 Full-text search

- **Chinese segmentation + bigram dual recall** — short terms (`检索`) and long phrases (`个人信息安全规范`) both match, with no Elasticsearch or search plugin
- **Two modes** — `exact` (term AND, ranked by `ts_rank_cd`) and `fuzzy` (`pg_trgm` similarity, tolerant of typos and missing characters); an empty exact result falls back to fuzzy automatically
- **Query syntax** — `"数据 仓房"` quotes a phrase; `-废弃` excludes a term
- **Weighted ranking** — title hit > exact phrase hit > scattered term hits
- **Hit locations** — hit count, matching page numbers, highlighted snippets
- **Grouped results** — by collection / batch / type / year
- **Open at the hit** — the reader jumps to the matching page and highlights it

![Search](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/03-search.png)

### 📖 Reading

Three rendering modes, chosen automatically by document type.

**① Reflow (text documents)** — the body text is re-typeset

- Font size 13–24px, line height 1.4–2.3, three measure widths (narrow / medium / wide)
- Paper white / cream / night themes
- Table of contents generated from heading levels, current section highlighted while scrolling
- Selectable text; ←/→ to turn pages

![Reflow](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/04-reader-reflow.png)

**② Original layout (PDF / Office)** — the original page is preserved, rendered page by page with pdf.js

- pdf.js 6.5, range requests on demand, large files load only the current page
- Zoom, text selection aligned to real glyphs (`TextLayer`); scanned pages offer a "show text" switch for the OCR result
- Page-based outline; the hit page is marked in red

![Original layout](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/05-reader-original.png)

**③ Full-screen presentation** — only the page remains

- Keyboard (←/→/space/Home/End), mouse wheel, touch swipe
- Exit with Esc or the button in the top-left corner
- HTML documents are displayed as real web pages (their own styles and scripts keep working)

![Presentation](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/10-present.png)

Also: reading progress is saved per user ("continue reading" resumes in one click); previous/next in the same collection at the end of a document; HTML originals render inside a sandboxed iframe.

![Typography](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/06-reader-typography.png)

### 📄 Format fidelity

**Word / PPT** — converted to PDF with LibreOffice, then handed to pdf.js, sharing zoom, text selection, on-demand paging and presentation with PDFs.
The repository ships `deploy/fonts/69-office-cn-fonts.conf`, which maps Chinese font names declared in documents ("SimSun", "Microsoft YaHei", …) to Noto CJK so glyph shapes, widths and line heights stay correct.

![Word](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/07-word.png)

**Excel** — not converted to PDF; x-spreadsheet renders the sheet itself: column widths, merged cells, theme colours, number formats, formulas, multiple sheets.

![Excel](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/08-excel.png)

**PPT** — same path as Word (PDF conversion, then page-by-page rendering).

![PPT](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/09-ppt.png)

**HTML** — rendered in a `sandbox` iframe without `allow-same-origin`. The page keeps its own styles and scripts, but cannot reach the site's cookies or localStorage.

### 📤 Sharing

Public links live at `/s/{token}` and need no account.

| Aspect | Behaviour |
|---|---|
| **Scope** | A single document, or an entire collection |
| **Collection shares** | A manifest of every member: each can be browsed and downloaded individually, or the whole collection downloaded as a zip |
| **Password** | Optional; a successful check sets a 12-hour access cookie |
| **Expiry** | 1 day / 7 days / 30 days / never |
| **Download cap** | Optional. Per-file and whole-archive downloads both count; once used up, browsing only |
| **Anonymous browsing** | Visitors read authorized documents in the reader, read-only |
| **Access log** | IP, user agent, time and action (view / download), aggregated per share |
| **Landing page** | One layout for documents and collections: sharer nickname and share time on top, link back to the site at the bottom |

A collection share keeps archive semantics: every listed member is reachable, and anything outside the
scope returns 404 whatever the `doc` parameter says. Moving a shared document to the trash invalidates
its shares immediately.

### 🗑 Trash and version history

- **Trash** — deletion is soft, kept for 30 days (`TRASH_KEEP_DAYS`), restorable; permanent deletion is also supported
- **Versions** — replacing a document's content archives the previous file; the last 10 are kept (`VERSION_KEEP`) and can be restored

### 🧾 Audit and statistics

- **Audit log** — records login / logout / registration, upload, download, view, metadata edits, reparse, delete, share creation and revocation, share visits, user and token create / update / delete, and bulk actions. Filterable by action, user and time; records older than 180 days can be purged
- **Statistics** — document count, type distribution, collection / batch counts, pages and characters, popular documents (views / downloads), failed parses

### 🤖 Agent access

REST endpoints plus a copyable prompt (the "Connect AI" panel in the app):

| Endpoint | Purpose |
|---|---|
| `POST /api/agent/search` | Search (re-ranked, returns matching pages and snippets) |
| `GET /api/agent/doc/{id}` | Read the full text (paged) |
| `GET /api/agent/doc/{id}/download` | Download the original file |
| `POST /api/agent/upload` | Upload a document |

- Auth: `Authorization: Bearer <token>`
- Tokens are issued per user, valid for 90 days by default, stored only as hashes; they can be disabled, revoked or rotated. Every user also has a "default token" copied together with the prompt
- Legacy global keys are still accepted (`AGENT_API_KEY` env var or `data/agent_key.txt`)
- Every call is recorded in `agent_calls` and visible under "Call log"

### 👥 Users and permissions

**Three roles**, each with default permissions; individual users can be given their own list:

| Role | View | Download | Upload | Share | Delete | Manage users |
|---|:--:|:--:|:--:|:--:|:--:|:--:|
| **Admin** `admin` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **User** `user` | ✅ | ✅ | ✅ | ✅ | — | — |
| **Viewer** `viewer` | ✅ | ✅ | — | — | — | — |

Six capability permissions:

| Permission | Meaning |
|---|---|
| `view` | Browse the shelf, search, open the reader |
| `download` | Download original files |
| `upload` | Upload, edit metadata, reparse |
| `share` | Create and revoke public shares |
| `delete` | Delete documents |
| `manage` | Manage users, collections and system settings |

**Override rule** — the role only sets defaults; once a user has an explicit permission list, that list wins.

**Registration and accounts**

- Open registration by default (`ALLOW_REGISTER=1`, set `0` to close); new accounts are ordinary users
- With no users in the database, the first registered account becomes admin
- Accounts are 11-digit mobile numbers or email addresses; passwords are at least 6 characters
- Passwords are PBKDF2-SHA256 / 210k rounds, stored only as hashes
- Sessions are HMAC-signed stateless cookies (`httponly`, `samesite=lax`, 30 days)
- Every request re-reads the user row: disabling an account or changing permissions takes effect immediately
- Rate limits: 10 failed logins per IP per 5 minutes; 6 failed registrations per IP per 5 minutes
- Users can change their own password (old password required)

**Boundary protections**

- The last admin cannot be demoted, disabled or deleted
- You cannot delete or disable yourself
- Deleting a user does not delete their documents; ownership is cleared (they become public)
- Ownership: you can manage your own documents; other people's documents need `manage` or the matching capability

**Where checks happen**

Everything is enforced in `_required_perm()` in `app/main.py`, mapping path + HTTP method to a
capability, evaluated in one middleware; bulk actions are checked again inside the handler. The
frontend hides entry points by permission, but the server is the actual enforcement point.

### 📱 Mobile and PWA

- Four bottom tabs: shelf / search / upload / profile; the sidebar becomes a drawer
- On desktop the sidebar collapses to an icon rail; the collapsed state survives reloads
- Upload panel: multi-file picker, upload progress, parse status
- Document details are a full page on mobile
- Reader: tap to toggle the toolbar, immersive mode; the original-layout mode supports swipe paging and an exit button in presentation
- PWA: `manifest.webmanifest` + service worker (network-first for pages, stale-while-revalidate for static assets, `/api/` never cached) + offline page

<table>
  <tr>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/11-mobile-shelf.png" width="240" alt="Mobile shelf"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/12-mobile-reader.png" width="240" alt="Mobile reflow reader"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/13-mobile-original.png" width="240" alt="Mobile original reader"></td>
  </tr>
</table>

---

## Quick start

| Path | Best for | Time |
|---|---|---|
| **Docker Compose** (recommended) | Single-host deployment | ~5 minutes (first image pull) |
| Bare metal + systemd | Existing PostgreSQL / S3-compatible storage | ~15 minutes |
| App only | Managed database and object storage | ~10 minutes |

**Resources:** the three containers sit at about 400 MB of RAM. Give the host at least 2 GB of
available memory (LibreOffice briefly takes a few hundred MB more while converting Word / PPT).
Disk is mostly the image (~1 GB) plus your documents.

---

## 🐳 Docker Compose deployment (recommended)

One command brings up PostgreSQL + MinIO + the app. The database, tables and bucket are created on first start.

### 1. Configuration

```bash
git clone https://github.com/Jarrettluo/all-docs-v2.git
cd all-docs-v2

cp .env.example .env
vi .env
```

Required in `.env`:

```bash
SESSION_SECRET=***                       # session signing key, openssl rand -hex 32
POSTGRES_PASSWORD=***                    # PostgreSQL password
MINIO_ROOT_USER=alldocs
MINIO_ROOT_PASSWORD=***                  # MinIO password (8+ characters)
STORAGE_PUBLIC_ENDPOINT=http://your-host:9000
```

`STORAGE_PUBLIC_ENDPOINT` is the address browsers use for download links: downloads go through
presigned object-storage URLs, so the browser talks to MinIO directly. Put an address the browser
can reach (public IP or domain), never the in-container `minio:9000`. If it is wrong, browsing
still works but downloads fail with `SignatureDoesNotMatch`.

### 2. Start

```bash
docker compose up -d
docker compose ps          # wait until app is healthy
docker compose logs -f app
```

First start takes 30–60 seconds (schema creation). The log line `[users] 尚无任何用户…` means it is ready.

### 3. Create the admin

Open <http://localhost:7020> and click "Register". The first account becomes admin automatically.

Use an 11-digit mobile number or an email address (e.g. `admin@example.com`), with a password of at
least 6 characters. Plain usernames are rejected.

### 4. Ports

| Port | Service | Notes |
|---|---|---|
| `7020` | App | Main entry point |
| `9000` | MinIO S3 API | Must be reachable; download links use it |
| `9001` | MinIO console | Optional |

### 5. Volumes

| Volume | Contents | If deleted |
|---|---|---|
| `db-data` | PostgreSQL data (metadata, full-text index, users) | Do not delete |
| `minio-data` | Original files, thumbnails | Do not delete |
| `cache-data` | Office→PDF conversions, parse cache | Safe to delete; rebuilt automatically |

```bash
# Backup example
docker compose exec db pg_dump -U alldocs -Fc alldocs > backup-$(date +%F).dump
docker run --rm -v all-docs-v2_minio-data:/d -v $PWD:/b alpine \
  tar czf /b/minio-$(date +%F).tar.gz -C /d .
```

### 6. Upgrading

```bash
git pull
docker compose build app
docker compose up -d app
```

Schema changes are applied automatically at startup (`CREATE TABLE IF NOT EXISTS` and
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`).

---

## 🖥 Bare-metal deployment (systemd)

### Dependencies

```bash
sudo apt-get install -y postgresql-client libreoffice-writer libreoffice-impress \
                        libreoffice-draw tesseract-ocr tesseract-ocr-chi-sim \
                        tesseract-ocr-chi-tra catdoc fonts-noto-cjk

python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

- `libreoffice-writer` handles doc/docx, `libreoffice-impress` handles ppt/pptx, `libreoffice-draw` handles drawing objects; `libreoffice-core` alone fails with `source file could not be loaded`
- Without `fonts-noto-cjk`, Chinese font names declared in Word files fall back to DejaVu; copy `deploy/fonts/69-office-cn-fonts.conf` into `/etc/fonts/conf.d/` and run `fc-cache -f`
- Legacy `.doc/.xls/.ppt` are handled by `catdoc` as a fallback

### Configuration

```bash
cat > .env <<'EOF'
DATABASE_URL=postgresql://alldocs:***@127.0.0.1:5432/alldocs

STORAGE_BACKEND=minio          # minio | obs (Huawei Cloud)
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

The database needs two extensions; tables are created automatically at startup:

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
```

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | — | PostgreSQL connection string (required) |
| `SESSION_SECRET` | — | Session and token signing key (required) |
| `STORAGE_BACKEND` | `minio` | `minio` (any S3-compatible store) or `obs` |
| `STORAGE_BUCKET` | `all-docs` | Bucket name |
| `S3_ENDPOINT` / `S3_REGION` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_PATH_STYLE` | — | Object storage connection |
| `STORAGE_PUBLIC_ENDPOINT` | — | Address browsers use for presigned links |
| `VAULT_CACHE` | `/home/ubuntu/all-docs-v2/cache` | Parse cache directory |
| `VAULT_PREFIX` | empty | Sub-path deployment prefix (usually from `X-Forwarded-Prefix`) |
| `MAX_UPLOAD_MB` | `200` | Per-file upload limit |
| `TRASH_KEEP_DAYS` | `30` | Trash retention |
| `VERSION_KEEP` | `10` | Versions kept per document |
| `ALLOW_REGISTER` | `1` | Open self-registration |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH` | — | Bootstrap first admin when the database is empty |
| `PUBLIC_HOST` | `alldocs.tech` | External host used when generating prompts behind a proxy |
| `APP_TZ` | `Asia/Shanghai` | Display time zone |
| `AGENT_API_KEY` / `AGENT_KEY_PATH` | — | Legacy global agent key |

### Start

```bash
./run.sh                      # defaults to 127.0.0.1:7020
HOST=0.0.0.0 PORT=8080 ./run.sh
```

Open <http://127.0.0.1:7020/> and register the first account (admin automatically).

### systemd

```bash
sudo cp deploy/alldocs-v2.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now alldocs-v2
```

### Bulk import

```bash
python3 import.py ~/courses/                           # subdirectory names become collections
python3 import.py ~/standards/ --family "National standards" --batch "2026"
python3 import.py ~/courses/ --dry-run                 # list what would be imported
```

### Scheduled tasks

```bash
sudo cp deploy/alldocs-{backup,health,cachegc}.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now alldocs-backup.timer alldocs-health.timer alldocs-cachegc.timer
```

| Unit | Schedule | What it does |
|---|---|---|
| `alldocs-backup` | daily 03:50 | `pg_dump -Fc` plus an object listing, kept 14 days |
| `alldocs-health` | every 5 minutes | dependency reachability, unit state, disk, backup freshness, cache size |
| `alldocs-cachegc` | Sundays 04:30 | prune orphan cache; trim `preview` by size (2 GB) or age (30 days) |

- The backup script validates with `pg_restore --list` after `pg_dump` and checks that the data sections of `docs/pages/chunks/users/collections/shares` exist
- Databases only; original files are not archived, but an object listing `objects-*.txt` is exported to verify records against object storage
- Health checks include "was a backup created in the last 26 hours", which catches a silently failing timer
- Cache pruning covers three areas: `preview/` (rebuildable, trimmed by size/age), `thumbs/` (orphans only), `files/` (orphans only)

---

## 🔧 Reverse proxy (nginx)

Mounted under `/docs/` (`deploy/nginx/alldocs-443.conf` is the full example):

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

Both server and client read `X-Forwarded-Prefix`, so root and sub-path deployments share one code base.

Presigned object-storage links need a client-reachable address and the original Host, so they are
proxied on a separate port (`deploy/nginx/alldocs-storage.conf`, GET/HEAD only).

---

## 📦 Container image

### Contents

```dockerfile
FROM python:3.11-slim-bookworm
```

| Component | Purpose |
|---|---|
| `libreoffice-writer` / `impress` / `draw` | Word / PPT → PDF |
| `tesseract-ocr` + `chi_sim` / `chi_tra` | OCR for scanned pages |
| `fonts-noto-cjk` + font mapping | Chinese fonts |
| `catdoc` | Legacy .doc / .xls fallback |
| `tini` | PID 1, reaps LibreOffice child processes |

The image is about 1.1–1.4 GB, mostly LibreOffice. For PDF-only deployments the three `libreoffice-*`
packages can be dropped: the image shrinks to ~400 MB, text search still works, and only the
original-layout preview of Office files is lost.

### Build

```bash
docker compose build app
docker build -t registry.example.com/alldocs-v2:2.0 .
```

### Runtime conventions

| Item | Value | Notes |
|---|---|---|
| Listen | `0.0.0.0:7020` | Set by image `ENV HOST/PORT` |
| User | `alldocs` (uid 10001) | Non-root |
| Writable volume | `/data/cache` | Parse cache |
| Health check | `GET /healthz` | Configured in both image and compose |

### Kubernetes notes

- **Set replicas to 1**: ingestion is an in-process queue; replicas would parse the same file twice
- `VAULT_CACHE` can be an `emptyDir`
- Use external services for database and object storage
- `livenessProbe` / `readinessProbe` on `GET /healthz` with `initialDelaySeconds: 40`

---

## Architecture

```
all-docs-v2/
├── app/
│   ├── main.py      FastAPI routes: pages / API / file streaming / agent endpoints
│   ├── db.py        Schema and access (tsvector + pg_trgm indexes)
│   ├── parse.py     Format parsers → paged text + structured blocks + thumbnails
│   ├── search.py    Search: tokenizing / dual recall / weighting / grouping / highlighting
│   ├── service.py   Ingest pipeline: store → dedupe → parse → chunk → index → infer
│   ├── store.py     Object storage (boto3; MinIO / OBS / S3)
│   ├── auth.py      Session cookies, password hashing, login rate limits
│   ├── users.py     Users, roles, permissions
│   ├── families.py  Collections
│   ├── share.py     Share links: token / password / expiry / download cap
│   ├── tokens.py    Agent tokens (default token / rotation)
│   ├── agent.py     Agent authentication and call logging
│   ├── audit.py     Audit log
│   ├── ratelimit.py Request rate limiting
│   ├── cachegc.py   Cache pruning (scheduled task entry point)
│   ├── timeutil.py  Time zone and formatting helpers
│   └── __init__.py
├── static/
│   ├── index.html   Shelf / search / collections / profile
│   ├── reader.html  Reader
│   ├── share.html   Share landing page
│   ├── admin.html   Administration
│   ├── login.html · register.html · offline.html
│   ├── app.css · reader.css · admin.css
│   ├── js/          boot.js · app.js · reader.js · admin.js · share.js · login.js · register.js · pwa.js
│   ├── sw.js · manifest.webmanifest · favicon.ico · icon-192.png · icon-512.png
│   └── vendor/      pdf.js 6.5 · x-spreadsheet · yue.css (local files, no CDN)
├── deploy/          systemd · nginx · CJK font mapping · initdb
├── docs/            Product notes · screenshots
├── scripts/         Backup and health check scripts
├── tests/           API and UI tests
├── import.py        Bulk import CLI
├── migrate_sqlite.py / migrate_v1_mongo.py
└── run.sh
```

Fifteen tables: `docs`, `pages`, `chunks`, `collections`, `collection_docs`, `progress`, `jobs`,
`users`, `doc_versions`, `shares`, `share_visits`, `families`, `agent_tokens`, `agent_calls`,
`audit_logs`.

### Search implementation

```
ingest: source ──► jieba search-mode segmentation ──► tokens (space separated)
                                     └────► tsvector('simple', tokens)  GIN index
        └───► raw text ──────► pg_trgm GIN index (fuzzy recall)

query:  "个人信息安全规范"
          ├─ exact: jieba tokens → tsquery AND → ts_rank_cd ordering
          └─ fuzzy: bigrams → trgm similarity OR
        ↓
     weighting: title hit + exact phrase hit + scattered terms
        ↓
     grouping: collection / batch / type / year
        ↓
     result: hit pages + highlighted snippets
```

Chinese segmentation happens at write time; queries build `tsquery` with the same rules, so both
sides agree.

### Parsing strategy

| Format | Approach |
|---|---|
| PDF | PyMuPDF text extraction; pages with too little text go through tesseract OCR |
| Word | python-docx walks paragraph styles to recover heading levels; tables become HTML |
| PPT | python-pptx extracts text frames and notes per slide |
| Excel | openpyxl reads cell styles / merges / number formats / formulas; x-spreadsheet renders in the browser |
| Images | tesseract OCR (chi_sim + eng) |
| Legacy doc / xls / ppt | `catdoc` fallback, or convert to the new format |
| Markdown / HTML | parsed directly into blocks; HTML keeps its original rendering |

- If an Office OOXML package uses backslashes as path separators (e.g. `ppt\slideMasters/`), `repair_office_zip()` in `parse.py` normalizes entry names before conversion
- Scanned PDFs are OCR'd on the first 30 pages by default (`parse_pdf(ocr_limit=30)`), so large files do not block the upload queue

---

## API

### Pages

| Path | Description |
|---|---|
| `GET /` | Shelf (also hosts search, collections, profile views) |
| `GET /login` · `GET /register` | Login / registration |
| `GET /r/{doc_id}` | Reader |
| `GET /me` · `GET /me/{sub}` | Profile and sub-pages (docs / shares / reading / collections / account) |
| `GET /admin` | Administration |
| `GET /s/{token}` · `GET /s/{token}/view` | Share landing page / shared reading |
| `GET /offline` · `GET /sw.js` · `GET /manifest.webmanifest` | PWA |

### Documents

| Method | Path | Description |
|---|---|---|
| GET | `/api/home` | Home aggregate (stats, recent, continue reading, collection groups) |
| GET | `/api/docs` | Document list (kind / family / batch / year / sort / limit / offset) |
| GET | `/api/doc-status` | Parse progress for a batch of ids |
| GET | `/api/doc/{id}` | Document detail (blocks, siblings, reading progress) |
| DELETE | `/api/doc/{id}` | Move to trash |
| POST | `/api/doc/{id}/update` | Edit metadata |
| POST | `/api/doc/{id}/reparse` | Reparse |
| POST | `/api/doc/{id}/replace` | Replace content (previous version archived) |
| GET | `/api/doc/{id}/versions` · POST `/api/doc/{id}/versions/{vid}/restore` | Versions / restore |
| GET | `/api/doc/{id}/page/{n}` · `/api/doc/{id}/text` | Page n text / full text |
| GET | `/api/doc/{id}/raw` | Raw PDF bytes (range supported) |
| GET | `/api/doc/{id}/raw-html` | HTML original (short-lived signature) |
| GET | `/api/doc/{id}/file` · `/api/doc/{id}/download` | Presigned links (inline / attachment) |
| GET | `/api/doc/{id}/thumb` · `/api/doc/{id}/render/{page}` | Thumbnail / page n image |
| POST | `/api/doc/{id}/progress` · GET `/api/progress` | Save / read reading progress |
| POST | `/api/upload` | Batch upload (multipart, field `files`) |
| POST | `/api/bulk` | Bulk collection / batch / tag / list / delete |
| POST | `/api/download-zip` | Zip several documents |

### Search and facets

| Method | Path | Description |
|---|---|---|
| GET | `/api/search` | Full-text search (q / kind / family / batch / tag / year / group / mode) |
| GET | `/api/facets` | Sidebar aggregates (type / collection / batch / year / tag) |
| GET | `/api/stats` | Library statistics |

### Lists and collections

| Method | Path | Description |
|---|---|---|
| GET / POST | `/api/collections` | List / create a list |
| POST | `/api/collections/{cid}/docs` · DELETE `/api/collections/{cid}/docs/{doc_id}` | Add / remove a document |
| DELETE | `/api/collections/{cid}` | Delete a list |
| GET / POST | `/api/families` | List / create a collection |
| GET | `/api/families/{fid}` | Collection detail with paged documents |
| POST | `/api/families/{fid}/update` · DELETE `/api/families/{fid}` | Update / delete (unfiles documents by default) |
| POST | `/api/families/{fid}/bind` · `/reorder` | Add documents / manual ordering |

### Trash

| Method | Path | Description |
|---|---|---|
| GET | `/api/trash` | Trash list |
| POST | `/api/trash/{doc_id}/restore` | Restore |
| DELETE | `/api/trash/{doc_id}` | Permanent delete (trashed documents only) |

### Sharing

| Method | Path | Description |
|---|---|---|
| POST | `/api/doc/{id}/share` | Create a share (`scope=doc|family`) |
| GET | `/api/doc/{id}/shares` · `/api/shares` | Shares of a document / shares I created |
| GET | `/api/shares/{sid}/visits` | Access log |
| DELETE | `/api/shares/{sid}` | Revoke |
| GET | `/api/s/{token}` | Share info (document or member manifest) |
| POST | `/api/s/{token}/verify` | Check password, return the download endpoint and set an access cookie |
| GET | `/api/s/{token}/download?doc=` | Per-file download (counted) |
| GET | `/api/s/{token}/zip` | Whole-collection zip (counted) |

### Accounts, users and permissions

| Method | Path | Permission | Description |
|---|---|---|---|
| POST | `/api/register` | public | Register (first account becomes admin) |
| GET | `/api/register_state` | public | Whether registration is open / first-run |
| POST | `/api/login` · `/api/logout` | public | Login / logout |
| GET | `/api/auth/state` | public | Current session and permissions |
| GET | `/api/me` · `/api/me/overview` | signed in | Profile / statistics |
| GET | `/api/me/docs` · `/api/me/reading` · `/api/me/shares` | signed in | My uploads / my reading / my shares |
| POST | `/api/me/password` | signed in | Change password |
| POST | `/api/me/claim-orphans` | `manage` | Claim documents without an owner |
| GET | `/api/users/meta` | `manage` | Permission items and role presets |
| GET / POST | `/api/users` | `manage` | List / create users |
| POST | `/api/users/{id}/update` · DELETE `/api/users/{id}` | `manage` | Update (role / permissions / enabled / password) / delete |

### Administration

| Method | Path | Description |
|---|---|---|
| GET | `/api/admin/docs` | All documents (owner, status, failure reason) |
| POST | `/api/admin/doc/{id}/patch` | Change attributes / transfer ownership / reset status |
| GET | `/api/admin/doc/{id}/history` | Operation history of a document |
| GET | `/api/admin/audit` · `/api/admin/audit/stats` · POST `/api/admin/audit/purge` | Audit query / stats / purge |
| GET | `/api/admin/tags` · POST `/rename` · DELETE | Tag management |
| GET | `/api/admin/popular` | Popular documents (views / downloads) |
| GET | `/api/admin/stats` | System statistics |

### Agent

| Method | Path | Description |
|---|---|---|
| GET | `/api/agent/ping` | Connectivity probe (no auth) |
| GET | `/api/agent/info` · `/api/agent/key` · `/api/agent/prompt` | API notes / legacy key / prompt |
| POST | `/api/agent/search` | Search |
| GET | `/api/agent/doc/{id}` · `/download` | Full text / original file |
| POST | `/api/agent/upload` | Upload |
| GET / DELETE | `/api/agent/calls` | Call log / clear |
| GET / POST | `/api/agent/tokens` | Token list / issue |
| DELETE | `/api/agent/tokens/{tid}` · POST `/toggle` | Revoke / enable or disable |
| POST | `/api/agent/tokens/rotate` | Rotate the default token |

Also: `GET /healthz`, `GET /api/_swagger` (API playground).

---

## Security design

- **Sessions** — HMAC-SHA256 signed stateless cookies (`httponly`, `samesite=lax`); rotating `SESSION_SECRET` logs everyone out
- **Immediate revocation** — every request re-reads the user row; disabling or changing permissions takes effect at once
- **Passwords** — PBKDF2-SHA256 / 210k rounds, hash only
- **Permissions** — centralized in `_required_perm()`, mapping path and method; bulk actions re-checked by action
- **Admin protection** — the last admin cannot be demoted, disabled or deleted; nobody can delete themselves
- **Rate limits** — login 10 / 5 min / IP; register 6 / 5 min / IP; reads 600 / min; writes 120 / min; share password checks 20 / min
- **CSP** — `script-src 'self'` by default, no inline scripts; uploaded HTML runs in a sandboxed iframe without `allow-same-origin`
- **Upload validation** — extension whitelist, magic bytes, size limit, SHA-256 dedupe
- **Object storage** — the public proxy allows GET / HEAD only; writes stay internal
- **Shares** — password credentials are HMAC-signed cookies bound to a token (12 hours); download counts are enforced server-side; collection shares validate membership by `family_id`
- **Agent tokens** — per user, hash only, disable / revoke / rotate
- **Headers** — `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`

---

## Tests

`tests/` contains two suites. Both run against an isolated instance (own database, bucket and port),
never against production data:

```bash
bash tests/lab.sh               # start isolated env → API tests + UI tests → clean up
KEEP=1 bash tests/lab.sh        # keep the environment for debugging
SKIP_UI=1 bash tests/lab.sh     # API tests only
```

- **API tests** `tests/run_all.py`: 401 checks — auth and permissions, documents and parsing, search, sharing, collections, trash and versions, administration and agent endpoints
- **UI tests** `tests/ui/run_ui.js`: 165 checks in real Chrome — login and registration, shelf, upload, search, reader, administration, share page and mobile

---

## Compared with v1

| | v1 | v2 (this repository) |
|---|---|---|
| Backend | Spring Boot (multi-module Maven) | FastAPI (17 Python modules) |
| Middleware | MySQL + Redis + Elasticsearch + MinIO | PostgreSQL + object storage |
| Chinese search | IK analyzer plugin | jieba + pg_trgm |
| Frontend | Vue2 + webpack | plain HTML/CSS/JS, no build |
| Mobile | desktop layout | dedicated adaptation (bottom tabs, drawer, single column, swipe paging) |
| Preview | third-party widget | pdf.js 6.5 + x-spreadsheet + reflow engine |
| Deployment | four-container Docker Compose | one process + one database + one bucket |
| Users | single user | multi-user, roles and permissions, registration and user management |

---

## Known limitations

- **Single process** — ingestion is an in-process queue (2 threads); replicas are not supported; horizontal scaling needs an external job queue
- **PostgreSQL is a hard dependency** — full-text and fuzzy recall rely on `tsvector` and `pg_trgm`; `migrate_sqlite.py` migrates old SQLite data
- **Legacy .doc / .ppt / .xls** — handled by `catdoc` or LibreOffice; complex layouts may be lost
- **OCR** — quality depends on scan clarity; scanned PDFs default to the first 30 pages
- **Large files** — default 200 MB per file; conversion and OCR run asynchronously after upload
- **Browsers** — requires ES module support (Chrome 90+ / Safari 15+)

---

## License

[MIT](LICENSE)

Third-party components:

- [pdf.js](https://github.com/mozilla/pdf.js) — Apache-2.0
- [x-spreadsheet](https://github.com/myliang/x-spreadsheet) — MIT
- [yue.css](https://github.com/sofish/yue.css) — MIT
