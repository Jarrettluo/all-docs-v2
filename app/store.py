"""对象存储层：统一用 boto3（S3 协议），MinIO / 华为云 OBS 二选一。

配置（.env 或环境变量）：
  STORAGE_BACKEND=minio | obs            # 二选一，默认 minio
  STORAGE_BUCKET=all-docs                # 桶名
  STORAGE_PREFIX=                        # 对象前缀（默认空）

  # MinIO / 任意 S3 兼容
  S3_ENDPOINT=http://127.0.0.1:9000
  S3_REGION=us-east-1
  S3_ACCESS_KEY=...
  S3_SECRET_KEY=...
  S3_PATH_STYLE=true                     # MinIO 需要，OBS 也支持

  # 华为云 OBS（同样走 S3 协议）
  OBS_ENDPOINT=https://obs.cn-north-9.myhuaweicloud.com
  OBS_REGION=cn-north-9
  OBS_ACCESS_KEY=...
  OBS_SECRET_KEY=...
  OBS_PATH_STYLE=false
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass

_lock = threading.RLock()
_client = None
_cfg: dict | None = None
_presign_cache: dict = {}


class StorageError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def config() -> dict:
    """读取当前后端配置（不建连接）。"""
    global _cfg
    if _cfg is not None:
        return _cfg
    backend = (os.environ.get("STORAGE_BACKEND") or "minio").strip().lower()
    if backend == "obs":
        cfg = {
            "backend": "obs",
            "label": "华为云 OBS",
            "endpoint": os.environ.get("OBS_ENDPOINT", ""),
            "region": os.environ.get("OBS_REGION", "cn-north-9"),
            "access_key": os.environ.get("OBS_ACCESS_KEY", ""),
            "secret_key": os.environ.get("OBS_SECRET_KEY", ""),
            "path_style": (os.environ.get("OBS_PATH_STYLE", "false").lower() == "true"),
        }
    else:
        cfg = {
            "backend": "minio",
            "label": "MinIO",
            "endpoint": os.environ.get("S3_ENDPOINT", "http://127.0.0.1:9000"),
            "region": os.environ.get("S3_REGION", "us-east-1"),
            "access_key": os.environ.get("S3_ACCESS_KEY", ""),
            "secret_key": os.environ.get("S3_SECRET_KEY", ""),
            "path_style": (os.environ.get("S3_PATH_STYLE", "true").lower() == "true"),
        }
    cfg["bucket"] = os.environ.get("STORAGE_BUCKET", "all-docs")
    cfg["prefix"] = (os.environ.get("STORAGE_PREFIX", "") or "").strip("/")
    # 对外暴露的地址：预签名 URL 必须用「客户端能访问」的 endpoint 生成，
    # 否则签名里 host 是 127.0.0.1，手机/Safari 根本连不上。
    # 内网读写（上传/下载/复制）仍走 endpoint，不绕公网。
    # 仅对 MinIO 生效：OBS 的 endpoint 本身就在公网，无需反代
    cfg["public_endpoint"] = ((os.environ.get("STORAGE_PUBLIC_ENDPOINT", "") or "").rstrip("/")
                              if backend == "minio" else "")
    _cfg = cfg
    return cfg


def client():
    """惰性创建 boto3 客户端。"""
    global _client
    with _lock:
        if _client is not None:
            return _client
        import boto3
        from botocore.client import Config

        c = config()
        if not c["access_key"] or not c["secret_key"]:
            raise StorageError(f"{c['label']} 凭据未配置（access_key/secret_key）", 500)
        _client = boto3.client(
            "s3",
            endpoint_url=c["endpoint"],
            region_name=c["region"],
            aws_access_key_id=c["access_key"],
            aws_secret_access_key=c["secret_key"],
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path" if c["path_style"] else "virtual"},
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=8,
                read_timeout=60,
                # 华为云 OBS 需要按需计算校验和，boto3 新版默认 CRC32 会报错
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        return _client


def _build_client(endpoint: str):
    """按指定 endpoint 创建 boto3 客户端（预签名专用）。"""
    import boto3
    from botocore.client import Config

    c = config()
    if not c["access_key"] or not c["secret_key"]:
        raise StorageError(f"{c['label']} 凭据未配置（access_key/secret_key）", 500)
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=c["region"],
        aws_access_key_id=c["access_key"],
        aws_secret_access_key=c["secret_key"],
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path" if c["path_style"] else "virtual"},
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=8,
            read_timeout=60,
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def _presign_client():
    """预签名用的客户端：有 public_endpoint 就用它，否则回落内网客户端。"""
    pub = config().get("public_endpoint") or ""
    if not pub:
        return client()
    with _lock:
        cached = _presign_cache.get(pub)
        if cached is not None:
            return cached
        cli = _build_client(pub)
        _presign_cache[pub] = cli
        return cli


def key_for(name: str) -> str:
    """拼接对象键：<prefix>/<name>"""
    p = config()["prefix"]
    name = (name or "").lstrip("/")
    return f"{p}/{name}" if p else name


def bucket() -> str:
    return config()["bucket"]


def ensure_bucket() -> bool:
    """确保桶存在（不存在则创建）。返回是否新建。"""
    from botocore.exceptions import ClientError

    c = client()
    b = bucket()
    try:
        c.head_bucket(Bucket=b)
        return False
    except ClientError as e:
        code = str(e.response.get("Error", {}).get("Code", ""))
        if code not in ("404", "NoSuchBucket", "NotFound"):
            raise StorageError(f"无法访问桶 {b}: {e}", 502)
    try:
        if c["region"] if False else True:  # noqa: SIM108 - 保持显式
            pass
        kwargs = {"Bucket": b}
        # us-east-1 以外需要指定 LocationConstraint；OBS 不接受
        if config()["backend"] == "minio" and config()["region"] not in ("us-east-1", ""):
            kwargs["CreateBucketConfiguration"] = {"LocationConstraint": config()["region"]}
        c.create_bucket(**kwargs)
        return True
    except ClientError as e:
        raise StorageError(f"创建桶 {b} 失败: {e}", 502)


@dataclass
class ObjectInfo:
    key: str
    size: int
    etag: str
    last_modified: object = None


def put_file(local_path: str, name: str, content_type: str = "application/octet-stream") -> str:
    """上传本地文件，返回对象键。"""
    k = key_for(name)
    try:
        client().upload_file(local_path, bucket(), k,
                             ExtraArgs={"ContentType": content_type} if content_type else None)
    except Exception as e:
        raise StorageError(f"上传失败 {name}: {e}", 502)
    return k


def put_bytes(data: bytes, name: str, content_type: str = "application/octet-stream") -> str:
    k = key_for(name)
    try:
        client().put_object(Bucket=bucket(), Key=k, Body=data, ContentType=content_type)
    except Exception as e:
        raise StorageError(f"上传失败 {name}: {e}", 502)
    return k


def get_bytes(key: str, max_bytes: int | None = None) -> bytes:
    k = key_for(key)
    try:
        r = client().get_object(Bucket=bucket(), Key=k)
        if max_bytes:
            return r["Body"].read(max_bytes)
        return r["Body"].read()
    except Exception as e:
        raise StorageError(f"读取失败 {key}: {e}", 404)


def download_to(key: str, local_path: str) -> str:
    k = key_for(key)
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    try:
        client().download_file(bucket(), k, local_path)
    except Exception as e:
        raise StorageError(f"下载失败 {key}: {e}", 404)
    return local_path


def exists(key: str) -> bool:
    from botocore.exceptions import ClientError

    try:
        client().head_object(Bucket=bucket(), Key=key_for(key))
        return True
    except ClientError:
        return False


def delete(key: str) -> None:
    try:
        client().delete_object(Bucket=bucket(), Key=key_for(key))
    except Exception:
        pass


def copy(src_key: str, dst_key: str) -> None:
    """桶内复制（服务端复制，不走本地带宽）。

    版本历史要把旧文件留一份。如果「下载到本地再上传」，
    一本 300MB 的书就要来回搬 600MB；S3 的 CopyObject 由服务端做，
    快得多也不占出口带宽。

    MinIO / AWS S3 都支持，但 Key 里如果有特殊字符要 URL 编码
    放在 CopySource 里（这里拼的是 URL 形式，不是纯 key）。
    """
    from urllib.parse import quote

    src = f"{bucket()}/{key_for(src_key)}"
    # CopySource 必须是 URL 编码的 path，中文/空格不转义会 400
    safe = "/".join(quote(seg) for seg in src.split("/"))
    client().copy_object(Bucket=bucket(), Key=key_for(dst_key), CopySource=safe)


def presign_get(key: str, expires: int = 900, filename: str | None = None,
                content_type: str | None = None, inline: bool = False) -> str:
    """生成下载/预览直链（浏览器直连对象存储，不占服务器带宽）。"""
    from urllib.parse import quote

    params = {"Bucket": bucket(), "Key": key_for(key)}
    if filename:
        disp = "inline" if inline else "attachment"
        params["ResponseContentDisposition"] = f"{disp}; filename*=UTF-8''{quote(filename)}"
    if content_type:
        params["ResponseContentType"] = content_type
    try:
        return _presign_client().generate_presigned_url(
            "get_object", Params=params, ExpiresIn=expires)
    except Exception as e:
        raise StorageError(f"生成直链失败: {e}", 500)


def presign_put(key: str, content_type: str, expires: int = 3600) -> str:
    """生成上传直链（浏览器/客户端直接传对象存储）。"""
    try:
        return _presign_client().generate_presigned_url(
            "put_object",
            Params={"Bucket": bucket(), "Key": key_for(key), "ContentType": content_type},
            ExpiresIn=expires,
        )
    except Exception as e:
        raise StorageError(f"生成上传直链失败: {e}", 500)


def health() -> dict:
    """健康检查：返回后端、桶、连通性。"""
    c = config()
    out = {"backend": c["backend"], "label": c["label"], "bucket": c["bucket"],
           "endpoint": c["endpoint"], "ok": False, "error": ""}
    try:
        client().head_bucket(Bucket=c["bucket"])
        out["ok"] = True
    except Exception as e:
        out["error"] = str(e)[:200]
    return out


def reset() -> None:
    """测试/切换配置后重建客户端。"""
    global _client, _cfg
    with _lock:
        _client = None
        _cfg = None
        _presign_cache.clear()