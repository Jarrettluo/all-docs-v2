-- 全文档 v2 · 首次建库时执行（PostgreSQL 官方镜像会跑这个目录下的 .sql）
--
-- 只做一件事：装扩展。
--   pg_trgm  —— 中文模糊检索（子串/相似度召回）的 GIN 索引基础
--   pgcrypto —— gen_random_uuid() 等函数
--
-- 表结构不在这里建：应用启动时会执行 app/db.py 的 SCHEMA（CREATE TABLE IF NOT EXISTS），
-- 这样升级版本新增字段不用手工写迁移脚本。这里的扩展装不上，应用启动会直接报错，
-- 也比"能启动但搜索悄悄失效"要好。
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
