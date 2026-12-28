"""离线 IP 归属地（ip2region v4 xdb）。

为什么离线：
- 这些 IP 写在审计/检索/调用/访问记录里，写入频次高，在线接口有额度、有延迟，
  而且把访客 IP 发给第三方本身不必要；
- 这个站跑在境内机器上，查个归属地不该被网络抖动拖慢主流程。

数据文件：app/geoip_data/ip2region_v4.xdb.gz
  来自 https://github.com/lionsoul2014/ip2region （Apache-2.0），压缩后 4.1MB，
  随仓库/镜像一起走，部署零配置。文件缺失或损坏时 region() 返回空串，
  绝不影响审计写入（调用方只把它当"附带的说明"）。

xdb 结构（v3 / IPv4）：
  [0,256)            头：version, policy, created_at, start_index, end_index, ip_version
  [256, 256+524288)  向量索引：256×256 格，每格 8 字节（起止段索引指针各 4 字节），
                     直接用 IP 前两段定位
  [start_index,end)  段索引：每段 14 字节 = start(4) + end(4) + data_len(2) + data_ptr(4)
  其余               数据区：UTF-8 的 "国家|省份|城市|ISP|ISO"

对外只暴露 region(ip) -> str，返回短地名（"四川成都"、"北京"、"美国"）。
"""
from __future__ import annotations

import gzip
import os
import struct
import threading

_HEADER_LEN = 256
_VECTOR_LEN = 256 * 256 * 8
_SEG_LEN = 14
# IP 前两段 → 段索引起止指针的格子
_EXPECTED_VERSION = 3

_DATA: bytes | None = None
_START = _END = 0
_LOCK = threading.Lock()
_CACHE: dict[str, str] = {}

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "geoip_data", "ip2region_v4.xdb.gz")

# 外国国家名：库里是英文（"Japan"），这里按 ISO 码换成中文。
# 只列常见来源国，没列到的原样显示英文，不会变成空。
_COUNTRY_ZH = {
    "US": "美国", "JP": "日本", "KR": "韩国", "SG": "新加坡", "GB": "英国",
    "DE": "德国", "FR": "法国", "CA": "加拿大", "AU": "澳大利亚", "RU": "俄罗斯",
    "IN": "印度", "NL": "荷兰", "SE": "瑞典", "FI": "芬兰", "CH": "瑞士",
    "IT": "意大利", "ES": "西班牙", "BR": "巴西", "TR": "土耳其",
    "ID": "印度尼西亚", "TH": "泰国", "VN": "越南", "MY": "马来西亚",
    "PH": "菲律宾", "AE": "阿联酋", "SA": "沙特阿拉伯", "ZA": "南非",
    "MX": "墨西哥", "AR": "阿根廷", "PL": "波兰", "IE": "爱尔兰",
    "BE": "比利时", "AT": "奥地利", "DK": "丹麦", "NO": "挪威",
    "CZ": "捷克", "PT": "葡萄牙", "GR": "希腊", "UA": "乌克兰",
    "IL": "以色列", "NZ": "新西兰", "EG": "埃及", "NG": "尼日利亚",
    "KE": "肯尼亚", "CL": "智利", "CO": "哥伦比亚", "PE": "秘鲁",
}

# 省级后缀：显示时去掉，「四川省成都市」→「四川成都」
_PROVINCE_SUFFIX = ("特别行政区", "自治区", "省", "市")


def _load() -> bytes:
    """读 xdb（gzip 解压后常驻内存，约 11MB）。失败返回空字节串。"""
    global _DATA, _START, _END
    if _DATA is not None:
        return _DATA
    with _LOCK:
        if _DATA is not None:
            return _DATA
        try:
            with gzip.open(_PATH, "rb") as f:
                buf = f.read()
        except Exception:
            _DATA = b""
            return _DATA
        if len(buf) < _HEADER_LEN + _VECTOR_LEN:
            _DATA = b""
            return _DATA
        ver = struct.unpack_from("<H", buf, 0)[0]
        start, end = struct.unpack_from("<II", buf, 8)
        if ver != _EXPECTED_VERSION or start < _HEADER_LEN or end <= start \
                or end > len(buf):
            _DATA = b""
            return _DATA
        _START, _END = start, end
        _DATA = buf
        return _DATA


def _ipv4_int(ip: str) -> int | None:
    """点分十进制 → 32 位无符号整数；不是 IPv4 返回 None。"""
    parts = ip.split(".")
    if len(parts) != 4:
        return None
    n = 0
    for p in parts:
        if not p.isdigit() or len(p) > 3:
            return None
        v = int(p)
        if v > 255:
            return None
        n = (n << 8) | v
    return n


def _raw_region(ip: str) -> str:
    """查原始 region 串（"中国|四川省|成都市|移动|CN"）。查不到返回 ""。"""
    buf = _load()
    if not buf:
        return ""
    n = _ipv4_int(ip)
    if n is None:
        return ""
    vi = _HEADER_LEN + ((n >> 24) & 0xFF) * 256 * 8 + ((n >> 16) & 0xFF) * 8
    s_ptr, e_ptr = struct.unpack_from("<II", buf, vi)
    if not s_ptr or not e_ptr or s_ptr < _HEADER_LEN or e_ptr > _END:
        return ""
    lo, hi = 0, (e_ptr - s_ptr) // _SEG_LEN - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        off = s_ptr + mid * _SEG_LEN
        s, e, dlen, dptr = struct.unpack_from("<IIHI", buf, off)
        if n < s:
            hi = mid - 1
        elif n > e:
            lo = mid + 1
        else:
            if not dlen or dptr + dlen > len(buf):
                return ""
            return buf[dptr:dptr + dlen].decode("utf-8", "replace")
    return ""


def _short(raw: str) -> str:
    """原始 region → 短地名。"""
    if not raw:
        return ""
    parts = raw.split("|")
    parts += [""] * (5 - len(parts))
    country, prov, city, _isp, iso = (p.strip() for p in parts[:5])

    if country.lower() == "reserved" or iso in ("Reserved", ""):
        # 私有地址段、回环等：xdb 统一标成 Reserved
        if country and country != "0":
            pass  # 由上层按 IP 判"本机/内网"
        return ""
    if country == "中国" or iso == "CN":
        p = _trim_province(prov)
        c = _trim_city(city)
        if p and c and c != p:
            return p + c
        return p or c or "中国"
    name = _COUNTRY_ZH.get(iso.upper()) or country
    return name


def _trim_province(s: str) -> str:
    s = (s or "").strip()
    if not s or s == "0":
        return ""
    for suf in _PROVINCE_SUFFIX:
        if s.endswith(suf) and len(s) > len(suf):
            return s[:-len(suf)]
    return s


def _trim_city(s: str) -> str:
    s = (s or "").strip()
    if not s or s == "0":
        return ""
    if s.endswith("市") and len(s) > 1:
        return s[:-1]
    return s


def region(ip: str) -> str:
    """IP → 短地名（"四川成都"）。查不到 / 非法 / 内网 → ""。

    结果按 IP 缓存（审计列表里同一个 IP 会反复出现）。
    """
    ip = (ip or "").strip()
    if not ip:
        return ""
    if ip.count(":") == 1:          # 带端口的 IPv4（"1.2.3.4:5678"）
        ip = ip.split(":")[0]
    hit = _CACHE.get(ip)
    if hit is not None:
        return hit
    try:
        if ip in ("::1", "localhost") or ip.startswith("127."):
            val = "本机"
        elif _is_private(ip):
            val = "内网"
        else:
            val = _short(_raw_region(ip))
    except Exception:
        val = ""
    if len(_CACHE) < 4096:          # 小缓存，别让它长成内存泄漏
        _CACHE[ip] = val
    return val


def _is_private(ip: str) -> bool:
    n = _ipv4_int(ip)
    if n is None:
        return False
    a, b = n >> 24, (n >> 16) & 0xFF
    if a == 10:
        return True
    if a == 192 and b == 168:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 169 and b == 254:
        return True
    return False


def label(ip: str) -> str:
    """落库用：查不到也返回 "-"（表示「已尝试、无结果」）。

    为什么要区分 "" 和 "-"：
      ""   = 这条记录根本没有 IP（不该再回填）
      "-"  = 有 IP 但离线库查不到（回填过，别再重复扫）
    两者在界面上都显示成「—」。
    """
    if not (ip or "").strip():
        return ""
    return region(ip) or "-"
