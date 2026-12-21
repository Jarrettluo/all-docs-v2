# syntax=docker/dockerfile:1

# ============================================================================
# 全文档 v2 · 应用镜像
#
# 为什么不是纯粹的 python:slim：这个项目的核心能力依赖三个系统组件，
# 缺一个就有一整类文档不可用（不是「降级」，是直接报错）：
#
#   · libreoffice-writer / impress / draw  Word/PPT 转 PDF 预览
#     只装 core 会报 "source file could not be loaded"
#   · tesseract-ocr + chi_sim              扫描件 OCR
#   · 中文字体（Noto CJK）                 否则中文全是方框或错误字形
#
# 所以镜像偏大（约 1.1-1.4 GB）是刻意的取舍：宁可镜像大一点，
# 也不要用户装完发现「Word 打不开」。想瘦身可以用 slim 变体（见文末注释）。
# ============================================================================
FROM python:3.11-slim-bookworm

LABEL org.opencontainers.image.title="All Docs v2" \
      org.opencontainers.image.description="单用户/多用户文档库：中文全文检索 + 沉浸式阅读" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/Jarrettluo/all-docs-v2"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Shanghai

# ---------- 系统依赖 ----------
# 分成两层写：先装「几乎不会变」的重依赖，再装其余，
# 这样改业务代码时能吃到缓存，不用每次重装 LibreOffice。
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        # Office 文档 → PDF（三个组件缺一不可，见文件头说明）
        libreoffice-writer \
        libreoffice-impress \
        libreoffice-draw \
        # 旧版 .doc/.xls/.ppt 兜底解析
        catdoc \
        # 扫描件 OCR
        tesseract-ocr \
        tesseract-ocr-chi-sim \
        tesseract-ocr-chi-tra \
        # 中文字体：文档里声明「宋体/微软雅黑」时靠 fontconfig 映射到 Noto
        fonts-noto-cjk \
        fonts-arphic-ukai \
        fonts-arphic-uming \
        # 运行期小工具
        curl \
        tini; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/*

# 中文字体映射：Office 文档常用 Windows 字体名（宋体、微软雅黑…），
# 容器里没有时 fontconfig 会兜到 DejaVu，靠逐字 fallback 拼出中文，
# 字形、字宽、行高全都不对。这份配置把它们指到 Noto。
COPY deploy/fonts/69-office-cn-fonts.conf /etc/fonts/conf.d/69-office-cn-fonts.conf
RUN fc-cache -f

# ---------- Python 依赖 ----------
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# ---------- 应用代码 ----------
COPY app ./app
COPY static ./static
COPY import.py migrate_sqlite.py run.sh ./

# 运行数据目录（数据库在外部 PostgreSQL；这里只放缓存与 agent key）
RUN mkdir -p /data/cache/files /data/cache/thumbs /data/cache/preview /data/cache/agent \
    && useradd -m -u 10001 -s /bin/bash alldocs \
    && chown -R alldocs:alldocs /app /data

USER alldocs

ENV VAULT_CACHE=/data/cache \
    VAULT_DATA=/data \
    AGENT_KEY_PATH=/data/cache/agent/agent_key.txt \
    HOST=0.0.0.0 \
    PORT=7020 \
    HOME=/home/alldocs

EXPOSE 7020

# tini 做 1 号进程：LibreOffice 转换会 fork 子进程，没有 init 容易留僵尸
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["./run.sh"]

# ---------------------------------------------------------------------------
# 想瘦身？把上面 libreoffice-* 三个包去掉，镜像能小 ~700MB，
# 但 Word/PPT/Excel 的原版面预览会失效（文字检索仍可用）。
# 只在「只收 PDF」的场景这样裁。
# ---------------------------------------------------------------------------