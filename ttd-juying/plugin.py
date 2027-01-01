"""聚影（jying.top）站点适配插件。

按《实用工具 · Python 插件开发》与影视站点接入协议实现，结构对齐栖影 HDHaven 现行版（补签兜底/动作纠正/定时自检）：
- 每位用户填自己的聚影个人 X-API-Key，不申请 AppID、不走 OAuth，Key 只存本机 settings.json。
- 影视探索只读检索：/api/read/v1/movies/ + /api/read/v1/movie/<id>/resources/，
  映射 115 / 光鸭分享链接及磁力 / 电驴离线链接，绝不执行上传、发布等写入。
- 转发识别：jying.top/movie/<id> 链接命中后按目标网盘识别公开资源。
- 机器人命令：/juying 片名 只读检索返回待解析条目（link_type=resolve
  + slug + provider + points_known/unlock_points=0/is_unlocked，磁力/ED2K
  provider 填离线目标，夸克/百度不进命令），点选后本体回调顶层同步
  resolve_resource 解 slug 回查直链/离线条目再转存；manifest 声明
  media_sources resolve、heartbeat */5 与基础配置设置卡（同一份设置，
  API Key 不进卡），message_patterns 为完整小写域名+路径末尾 *。
- 每日签到与机器人通知：/api/key/v1/checkin/stats/、POST /api/key/v1/checkin/do/。
公开接口文档：https://jying.top/api-developer-guide
"""
import base64
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

API_BASE = "https://jying.top"
READ_MOVIES = "/api/read/v1/movies/"
READ_MOVIE_RESOURCES = "/api/read/v1/movie/%s/resources/"
KEY_CHECKIN_STATS = "/api/key/v1/checkin/stats/"
KEY_CHECKIN_DO = "/api/key/v1/checkin/do/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
CST = timezone(timedelta(hours=8))
MOVIE_ID_RE = re.compile(r"(?:^|/)movie/(\d+)(?:/|$|[?#])", re.I)
MAGNET_RE = re.compile(r"^magnet:\?.*xt=urn:(?:btih|btmh):", re.I)
ED2K_RE = re.compile(r"^ed2k://\|file\|", re.I)
SEARCH_BUDGET = 11.5  # 本体单站 15 秒上限，留余量；补签/排队/重试共用截止
MAX_MOVIES = 2        # 单次检索最多查几部候选影片的资源，控制请求密度
REQUEST_GAP = 1.0     # 同 Key 相邻请求最小间隔（60 次/分、单并发，见 _request）
CACHE_TTL = 300       # 检索正常缓存 5 分钟
RESOURCE_PAGE_SIZE = 50  # 官方每页上限，实测默认只回 20 条会漏资源
MAX_RESOURCE_PAGES = 4   # 单片最多翻 4 页（200 条），受总预算约束
KEY_HINT = "聚影未配置个人 API Key，请在实用工具「聚影 Juying」填写并保存。"
STALE_TTL = 900       # 接口异常时旧缓存兜底 15 分钟


class JuyingError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _account_scope(api_key=None, params=None, context=None):
    """账号隔离标识：API Key 的哈希（不写明文 Key 到文件名/日志）。

    换 Key 即换 scope，签到/检索缓存/冷静期互不复用；旧版无 scope
    文件归属不明，一律不复用。"""
    if api_key is None:
        api_key = _api_key(params, context)
    api_key = str(api_key or "").strip()
    if not api_key:
        return "anon"
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]


def _scoped_path(context, name, api_key=None, params=None):
    stem, _, ext = name.rpartition(".")
    return _data_dir(context) / ("%s.%s.%s" % (
        stem, _account_scope(api_key, params, context), ext))


def _canonical_provider(v):
    v = re.sub(r"\s+", "", str(v or "").strip()).lower()
    return {"115": "115", "115网盘": "115", "123": "123",
            "123网盘": "123", "123pan": "123", "光鸭": "guangya",
            "光鸭网盘": "guangya", "guangya": "guangya",
            "guangyapan": "guangya", "gy": "guangya"}.get(v, v)


def _cooldown_path(context, api_key=None):
    return _scoped_path(context, "cooldown.json", api_key=api_key)


def _check_cooldown(context, api_key=None):
    """本机冷静期短路：拒绝一切请求，避免叠加聚影的异常暂停处罚。"""
    if not context:
        return
    st = _load_json(_cooldown_path(context, api_key), {})
    if not isinstance(st, dict):
        st = {}
    try:
        left = int(float(st.get("until") or 0) - time.time())
    except (TypeError, ValueError):
        left = 0
    if left > 0:
        raise JuyingError(
            "api_key_cooldown",
            "聚影个人 Key 正处于冷静期，还需等待 %s 秒（约 %s 分钟）。"
            "请停止自动重试，按 Retry-After 等待，到期自动恢复，"
            "可在聚影个人首页查看恢复时间。" % (left, max(1, (left + 59) // 60)))
    if st:
        try:
            _cooldown_path(context, api_key).unlink()
        except OSError:
            pass


def _retry_after_seconds(retry_after, code):
    """Retry-After 可能是秒数或 HTTP 日期，都要认。"""
    if retry_after:
        try:
            return int(float(retry_after))
        except (TypeError, ValueError):
            pass
        try:
            when = parsedate_to_datetime(str(retry_after))
            if when is not None:
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                return int((when - datetime.now(timezone.utc))
                           .total_seconds())
        except (TypeError, ValueError):
            pass
    return 3600 if code == "api_key_cooldown" else 60


def _record_cooldown(context, retry_after, code, api_key=None):
    """记录 Retry-After 到本机（按 Key 隔离），冷静期内该 Key 不再发请求。"""
    if not context:
        return
    try:
        sec = max(1, min(_retry_after_seconds(retry_after, code), 90000))
        path = _cooldown_path(context, api_key)
        old = _load_json(path, {})
        if not isinstance(old, dict):
            old = {}
        until = max(float(old.get("until") or 0), time.time() + sec)
        _save_json(path, {"until": until, "code": code,
                          "at": int(time.time())})
    except (TypeError, ValueError, OSError):
        pass


@contextlib.contextmanager
def _request_slot(context, api_key, deadline=None):
    """同 Key 单并发 + 60 次/分限速：跨进程文件锁串行化真实请求，
    相邻请求至少间隔 REQUEST_GAP 秒；等锁/等间隔超过截止时间就
    放弃发请求（busy），不叠加处罚。无 context 时不限制（单测直调）。"""
    if not context:
        yield
        return
    scope = _account_scope(api_key)
    lock_path = _data_dir(context) / ("request.%s.lock" % scope)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if deadline and time.time() >= deadline:
                    raise JuyingError(
                        "busy", "聚影同 Key 正在请求中，本次跳过防限流。")
                time.sleep(0.05)
        try:
            _check_cooldown(context, api_key)
            state_path = _data_dir(context) / ("request_state.%s.json"
                                               % scope)
            state = _load_json(state_path, {})
            last = float(state.get("last_at") or 0) \
                if isinstance(state, dict) else 0
            wait = last + REQUEST_GAP - time.time()
            if wait > 0:
                if deadline and time.time() + wait > deadline:
                    raise JuyingError(
                        "busy", "聚影请求间隔未到，本次跳过防限流。")
                time.sleep(wait)
            try:
                _save_json(state_path, {"last_at": time.time()})
            except OSError:
                pass
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _request(method, path, api_key, body=None, timeout=8, context=None,
             deadline=None):
    """调用聚影开发者 API；只使用 X-API-Key，不携带站点 Cookie。"""
    with _request_slot(context, api_key, deadline=deadline):
        if deadline:
            timeout = min(timeout, deadline - time.time())
            if timeout <= 0:
                raise JuyingError("busy", "聚影本次查询时间已用完，请重试。")
        return _request_inner(method, path, api_key, body=body,
                              timeout=timeout, context=context)


def _request_inner(method, path, api_key, body=None, timeout=8,
                   context=None):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API_BASE + path, data=data,
                                 headers=headers, method=method)
    req.add_unredirected_header("X-API-Key", api_key)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        code = str(payload.get("code") or ("HTTP_%s" % e.code))
        _m = payload.get("message")
        if isinstance(_m, dict):
            _m = _m.get("message") or _m.get("msg") or ""
        msg = str(_m or raw or ("HTTP %s" % e.code))
        if api_key:  # 上游错误可能带回请求头，凭据绝不进提示/日志
            msg = msg.replace(api_key, "[已隐藏]")
            if api_key in str(code) and code not in (
                    "api_key_cooldown", "api_key_disabled", "invalid_api_key"):
                code = "HTTP_%s" % e.code
        msg = msg[:180]
        retry_after = e.headers.get("Retry-After") \
            if hasattr(e, "headers") and e.headers else None
        if retry_after is None:
            retry_after = payload.get("retry_after")
        if retry_after:
            msg += "（请 %s 秒后重试）" % _retry_after_seconds(
                retry_after, code)
        if code == "api_key_cooldown" or e.code == 429 or str(code) in ("429", "rate_limited", "too_many_requests"):
            _record_cooldown(context, retry_after, code, api_key=api_key)
        raise JuyingError(code, "聚影接口错误 %s：%s" % (code, msg)) from None
    except JuyingError:
        raise
    except Exception as e:
        raise JuyingError("NETWORK", "连不上聚影：%s" % type(e).__name__) from None


def _api(method, path, api_key, body=None, timeout=8, context=None,
         deadline=None):
    return _request(method, path, api_key, body=body, timeout=timeout,
                    context=context, deadline=deadline) or {}

def _data_dir(context):
    d = Path((context or {}).get("data_dir") or ".")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def _save_json(path, obj, mode=0o600):
    path = Path(path)
    tmp = path.with_suffix(".tmp.%s" % secrets.token_hex(4))
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


@contextlib.contextmanager
def _file_lock(path):
    """多入口并发写同一 JSON 时串行化，防读-改-写丢更新。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _update_json(path, default, fn):
    """锁内读-改-写：fn(旧值) 返回新值。"""
    with _file_lock(path):
        new = fn(_load_json(path, default))
        _save_json(path, new)
        return new


def _today():
    return datetime.now(CST).strftime("%Y-%m-%d")


def _ctx_params(params, context):
    # 工具动作可能只传 action。显式清空的 Key 必须覆盖上下文。
    return {**((context or {}).get("params") or {}), **(params or {})}


def _api_key(params, context):
    return str(_ctx_params(params, context).get("api_key") or "").strip()


def _require_key(params, context):
    key = _api_key(params, context)
    if not key:
        raise RuntimeError(KEY_HINT)
    return key


def _transient(code):
    """仅网络与 5xx 可重试；429 / 冷静期一律禁止自动重试。"""
    c = str(code or "")
    return c == "NETWORK" or c.startswith("HTTP_5")


def _retry_api(method, path, key, body=None, timeout=7, context=None,
               deadline=None):
    """瞬时错误（网络/5xx）重试一次；429/冷静期/busy 一律不重试。

    统一截止时间约束单次超时与重试：剩余预算不足就不再重试。"""
    last = None
    for attempt, tmo in enumerate((timeout, max(4, timeout - 2))):
        if deadline:
            tmo = max(0.1, min(tmo, deadline - time.time()))
        try:
            return _api(method, path, key, body=body, timeout=tmo,
                        context=context, deadline=deadline)
        except JuyingError as e:
            last = e
            if not _transient(e.code) or attempt:
                break
            if deadline and deadline - time.time() < 1.5:
                break
            time.sleep(0.5)
    raise last

# ---------- 资源识别与映射 ----------

def _pick(response, *keys):
    if not isinstance(response, dict):
        return None
    for k in keys:
        v = response.get(k)
        if v is not None:
            return v
    data = response.get("data")
    if isinstance(data, dict):
        for k in keys:
            v = data.get(k)
            if v is not None:
                return v
    return None


_FAIL_WORDS = {"error", "fail", "failed", "failure", "denied", "rejected"}


def _business_failure(response):
    """HTTP 200 里的业务失败对象（success/ok/state=false、error、
    code/status>=400 或失败词）返回失败说明，否则 None。
    外层与 data 内层都查，明确失败优先于同时出现的列表字段。"""
    if not isinstance(response, dict):
        return None
    layers = [response]
    if isinstance(response.get("data"), dict):
        layers.append(response["data"])
    for layer in layers:
        failed = any(layer.get(k) is False
                     for k in ("success", "ok", "state"))
        err = layer.get("error")
        if err:
            failed = True
        for k in ("code", "status"):
            v = layer.get(k)
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)) and v >= 400:
                failed = True
            elif isinstance(v, str) and (v.strip().lower() in _FAIL_WORDS
                                         or (v.strip().isdigit()
                                             and int(v) >= 400)):
                failed = True
        if failed:
            msg = layer.get("message") or layer.get("msg") or err
            if isinstance(msg, dict):
                msg = msg.get("message") or json.dumps(msg,
                                                       ensure_ascii=False)
            return str(msg or "上游返回业务失败")[:200]
    return None


def _extract_list(response, *keys):
    """取期望的列表字段，返回 (list, None) 或 (None, 失败说明)。

    R9：业务失败对象、缺期望字段、字段非列表都算失败（不负缓存）；
    只有明确返回合法列表（包括空列表）才算可信结果。"""
    if isinstance(response, list):
        return response, None
    if not isinstance(response, dict):
        return None, "响应格式异常"
    failure = _business_failure(response)
    if failure:
        return None, failure
    if isinstance(response.get("data"), list):
        return response["data"], None
    layers = [response]
    if isinstance(response.get("data"), dict):
        layers.append(response["data"])
    for layer in layers:
        for k in keys:
            if k in layer:
                v = layer[k]
                if isinstance(v, list):
                    return v, None
                return None, "字段 %s 不是列表" % k
    return None, "响应缺少 %s 字段" % "/".join(keys)


def _host_of(url):
    try:
        return urllib.parse.urlsplit(str(url or "")).netloc.lower()
    except Exception:
        return ""


def _pan_of(r):
    """返回 (kind, provider, display)：kind 为 share / offline / None。"""
    if r.get("link_exposed") is False or r.get("is_valid") is False:
        return None  # 站点策略隐藏/打码的链接不可用，不映射假直链
    link = str(_pick(r, "share_link", "link", "url", "share_url") or "").strip()
    if not link:
        return None
    low = link.lower()
    if MAGNET_RE.match(low) or ED2K_RE.match(low):
        return "offline", "", "磁力/电驴"
    rtype = str(r.get("resource_type") or r.get("type") or "").strip().lower()
    display = str(r.get("resource_type_display") or r.get("pan_type") or "").strip()
    host = _host_of(link)
    if "115" in rtype or "115" in display or "115" in host:
        return "share", "115", display or "115网盘"
    if ("guangya" in rtype or "光鸭" in rtype or "光鸭" in display or rtype == "gy"
            or "guangya" in display.lower() or "guangyapan.com" in host):
        return "share", "guangya", display or "光鸭"
    if (rtype == "123" or "123" in display
            or host.endswith(("123pan.com", "123912.com", "123865.com",
                              "123684.com", "123952.com"))):
        return "share", "123", display or "123网盘"
    return None


def _normalize_share(url, provider, code):
    """归一化分享链接与提取码。

    光鸭回裸链接+password（本体拼 code=）；已有 pwd/code/password
    提取为 password 并剥离。115 保持 password 参数。
    """
    url = str(url or "").strip()
    code = str(code or "").strip()
    provider = _canonical_provider(provider)
    if "://" not in url or provider not in ("115", "guangya", "123"):
        return url, code
    parts = urllib.parse.urlsplit(url)
    qs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if provider == "guangya":
        found = next((v for k, v in qs
                      if k in ("code", "pwd", "password") and v), "")
        code = found or code
        qs = [(k, v) for k, v in qs if k not in ("code", "pwd", "password")]
        return (urllib.parse.urlunsplit(parts._replace(
            query=urllib.parse.urlencode(qs))), code)
    found = next((v for k, v in qs if k == "password" and v), "")
    code = found or code
    if code and not found:
        qs = [(k, v) for k, v in qs if k != "password"] + [("password", code)]
        url = urllib.parse.urlunsplit(parts._replace(
            query=urllib.parse.urlencode(qs)))
    return url, code


def _share_url_with_code(url, provider, code):
    return _normalize_share(url, provider, code)[0]

def _share_provider(item, url):
    """分享目标网盘：先认条目 provider（中文也规范化），
    再按链接域名/类型识别，认不出回空、不误默认 115。"""
    provider = _canonical_provider((item or {}).get("provider"))
    if provider in ("115", "guangya", "123"):
        return provider
    pan = _pan_of({**(item or {}), "url": url})
    return pan[1] if pan and pan[0] == "share" else ""


def _bool(params, name, default=True):
    v = (params or {}).get(name, default)
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "on")
    return default if v is None else bool(v)


def _ed2k_target(params):
    """ED2K 离线目标：独立设置 ed2k_offline_target（115/光鸭）。

    旧设置没有该字段时继承原共用目标 ed2k_target（115/光鸭照旧，
    原目标为 123 时 ED2K 本就落 115，保持不变），不写死。
    """
    t = _canonical_provider((params or {}).get("ed2k_offline_target"))
    if t in ("115", "guangya"):
        return t
    legacy = _canonical_provider((params or {}).get("ed2k_target"))
    return legacy if legacy in ("115", "guangya") else "115"


def _offline_target(params, override=None, typ=None):
    """离线目标网盘：指定（频道/检索）优先，否则读设置。

    磁力目标 ed2k_target 可选 115/光鸭/123；ED2K 不支持 123，
    独立目标 ed2k_offline_target 可选 115/光鸭（指定 123 时改落
    该独立目标，不写死 115）。
    """
    override = _canonical_provider(override)
    if typ == "ed2k":
        if override in ("115", "guangya"):
            return override
        return _ed2k_target(params)
    if override in ("115", "guangya", "123"):
        return override
    t = _canonical_provider((params or {}).get("ed2k_target"))
    return t if t in ("115", "guangya", "123") else "115"


def _offline_target_text(params):
    """离线目标文案：磁力/ED2K 目标不同时分开写，相同合并一句。"""
    labels = {"guangya": "光鸭", "123": "123", "115": "115"}
    mag = _offline_enabled(params, "magnet")
    ed = _offline_enabled(params, "ed2k")
    if mag and ed:
        mt, et = _offline_target(params, typ="magnet"), _ed2k_target(params)
        if mt == et:
            return "离线到" + labels[mt]
        return "磁力离线到%s、ED2K离线到%s" % (labels[mt], labels[et])
    if mag:
        return "磁力离线到" + labels[_offline_target(params, typ="magnet")]
    if ed:
        return "ED2K离线到" + labels[_ed2k_target(params)]
    return ""


def _offline_enabled(params, kind):
    # enable_ed2k 为 v1.1.10 新增分开开关；旧设置只有 enable_magnet
    # （原「磁力/电驴」合一）时 ED2K 跟随它，不擅自重新开启。
    if kind == "ed2k" and "enable_ed2k" not in (params or {}):
        return _bool(params, "enable_magnet", True)
    return _bool(params, "enable_" + kind, True)


def _slug_cache_path(params, context):
    return _scoped_path(context, "slug_cache.json", params=params)


def _make_slug(movie_id, resource_id, link, code, params, context):
    """待解析条目 slug（1-160 字符，自包含定位信息）。

    有影片+资源 ID 编码 ID（j1.），resolve 回查资源列表还原直链；
    无 ID 短直链 base64 编码进 slug（j0.），长直链落本地缓存（j2.，
    按 Key 隔离）slug 只带哈希。"""
    if movie_id not in (None, "") and resource_id not in (None, ""):
        slug = "j1.%s.%s" % (movie_id, resource_id)
        if len(slug) <= 160:
            return slug
    raw = json.dumps({"l": link, "c": code or ""},
                     ensure_ascii=False).encode("utf-8")
    slug = "j0." + base64.urlsafe_b64encode(raw).decode().rstrip("=")
    if len(slug) <= 160:
        return slug
    key = hashlib.sha256(link.encode("utf-8")).hexdigest()[:24]
    if not (context or {}).get("data_dir"):
        return "j2." + key  # 无数据目录不落缓存，resolve 回退条目直链
    try:
        def _put(cache):
            if not isinstance(cache, dict):
                cache = {}
            cache[key] = {"l": link, "c": code or ""}
            if len(cache) > 500:
                for k in list(cache)[:100]:
                    cache.pop(k, None)
            return cache
        _update_json(_slug_cache_path(params, context), {}, _put)
    except Exception:
        pass
    return "j2." + key


def _decode_slug(slug, params, context):
    """slug -> (link, code)；解不出返回 ("", "")，由调用方回退条目直链。

    j1. 回查影片资源列表按资源 ID 还原（走 _retry_api，冷静期/429
    不重试的保护照常）；j0. 本地解码；j2. 读本地缓存。"""
    slug = str(slug or "").strip()
    try:
        if slug.startswith("j0."):
            body = slug[3:]
            body += "=" * (-len(body) % 4)
            data = json.loads(base64.urlsafe_b64decode(body))
            return str(data.get("l") or ""), str(data.get("c") or "")
        if slug.startswith("j2."):
            if not (context or {}).get("data_dir"):
                return "", ""
            cache = _load_json(_slug_cache_path(params, context), {})
            data = (cache.get(slug[3:]) or {}) if isinstance(cache, dict) else {}
            return str(data.get("l") or ""), str(data.get("c") or "")
        if slug.startswith("j1."):
            _, movie_id, resource_id = slug.split(".", 2)
            key = _api_key(params, context)
            if not key:
                return "", ""
            resources = _fetch_resources(movie_id, key, context=context,
                                         deadline=time.time() + SEARCH_BUDGET)
            for r in resources:
                if not isinstance(r, dict):
                    continue
                if str(_pick(r, "id", "resource_id", "pk") or "") != resource_id:
                    continue
                if r.get("link_exposed") is False or r.get("is_valid") is False:
                    raise JuyingError("unavailable", "该资源已隐藏或失效，请重新检索。")
                link = str(_pick(r, "share_link", "link", "url",
                                 "share_url") or "").strip()
                code = _clean_text(_pick(
                    r, "extract_code", "extraction_code", "access_code",
                    "code", "password", "pwd", "share_code"), 40)
                return link, code
    except JuyingError as exc:
        if exc.code == "unavailable":
            raise
        return "", ""
    except Exception:
        return "", ""
    return "", ""


def _fetch_resources(movie_id, key, context=None, deadline=None):
    """按需分页，逐条返回资源。够 100 条或已找到指定资源时停止翻页。

    实测默认只回第一页 20 条：87 条的片子 115/123/ED2K 全在
    第二页，只取一页等于漏掉大半可用资源。任一页业务失败抛
    JuyingError，由调用方决定兜底，不把半截结果当全量。"""
    for page in range(1, MAX_RESOURCE_PAGES + 1):
        if deadline and time.time() >= deadline:
            raise JuyingError("busy", "聚影本次查询时间已用完，请重试。")
        path = (READ_MOVIE_RESOURCES % urllib.parse.quote(str(movie_id))
                + "?page=%d&page_size=%d" % (page, RESOURCE_PAGE_SIZE))
        res = _retry_api("GET", path, key, timeout=6,
                         context=context, deadline=deadline)
        rows, failure = _extract_list(res, "resources", "results", "items")
        if failure:
            raise JuyingError("business_error",
                              "聚影资源列表返回失败：%s" % failure)
        yield from (r for r in rows if isinstance(r, dict))
        meta = res if isinstance(res, dict) else {}
        if "has_more" not in meta and isinstance(meta.get("data"), dict):
            meta = meta["data"]
        if str(meta.get("has_more")).lower() not in ("true", "1"):
            break


def _clean_text(v, limit=240):
    return str(v or "").strip().replace("\r", " ").replace("\n", " ")[:limit]


def _clean_list(items, limit=None):
    out = [str(x).strip() for x in (items or []) if str(x or "").strip()]
    return out[:limit] if limit else out


# ---------- 规格解析：分辨率 / 视频效果 / 发布组 ----------
# 字段口径：聚影前端资源展示（title / resolution / source / match.specs / subtitle_*）
# 与 TgtoDrive 结果映射规范（resolution、source_tags、release_group 等）。
RESOLUTION_ENUM = {
    "8k": "8K", "4320p": "8K", "4k": "4K", "2160p": "4K", "uhd": "4K",
    "2k": "2K", "1440p": "2K", "1080p": "1080P", "fhd": "1080P",
    "720p": "720P", "hd": "720P", "480p": "480P",
}
RESOLUTION_PATTERNS = [
    (r"(?:8k|4320p|7680\s*[x×]\s*4320)", "8K"),
    (r"(?:4k|2160p|uhd|ultra\s*hd|3840\s*[x×]\s*2160)", "4K"),
    (r"(?:2k|1440p|2560\s*[x×]\s*1440)", "2K"),
    (r"(?:1080p|fhd|full\s*hd)", "1080P"),
    (r"720p", "720P"),
    (r"480p", "480P"),
]
SOURCE_ENUM = {
    "bluray_iso": "蓝光原盘/ISO", "bluray_remux": "蓝光原盘/REMUX",
    "bdrip": "BDRip", "web_dl": "WEB-DL", "web-dl/webrip": "WEB-DL",
    "web_dl_webrip": "WEB-DL", "hdtv": "HDTV",
}
SPEC_ENUM = {
    "h264": "H.264", "h265": "H.265", "av1": "AV1", "vp9": "VP9",
    "10bit": "10bit", "10-bit": "10bit", "dolby_vision": "杜比视界",
    "hdr_vivid": "HDR Vivid", "hdr10_plus": "HDR10+", "hdr10": "HDR10",
    "hdr": "HDR", "sdr": "SDR", "dts_hd": "DTS-HD", "truehd": "TrueHD",
    "ddp": "DDP 5.1", "ddp_5_1": "DDP 5.1", "atmos": "Atmos",
    "dts": "DTS", "aac": "AAC", "flac": "FLAC", "lpcm": "LPCM",
    "director_cut": "导演剪辑", "extended": "加长版", "unrated": "未分级",
    "uncut": "未删减", "theatrical": "院线版",
}
SUBTITLE_LANG_ENUM = {
    "raw": "生肉", "zh_cn": "简中", "zh_tw": "繁中",
    "zh_cn_ja": "简日双语", "zh_tw_ja": "繁日双语", "zh_cn_en": "简英双语",
}
SUBTITLE_TYPE_ENUM = {"external": "外挂", "internal": "内封", "embedded": "内嵌"}
EFFECT_PATTERNS = [
    (r"web[-\s]?dl|webrip", "WEB-DL"),
    (r"蓝光原盘\s*[\/／]\s*remux|bd[-\s]?remux|\bremux\b", "REMUX"),
    (r"蓝光原盘\s*[\/／]\s*iso|bdmv|bd25|bd50|bd66|bd100", "蓝光原盘"),
    (r"bdrip|blu[-\s]?ray\s*encode|blurayencode|blu[-\s]?ray|bluray", "BDRip"),
    (r"hdtv|hdtvrip", "HDTV"),
    (r"dolby\s*vision|dolbyvision|dolby-vision", "杜比视界"),
    (r"hdr\s*vivid|hdrvivid", "HDR Vivid"),
    (r"hdr10\+|hdr10plus", "HDR10+"),
    (r"hdr10|hdr(?![a-z0-9])", "HDR"),
    (r"sdr(?![a-z0-9])", "SDR"),
    (r"10[-\s]?bit", "10bit"),
    (r"h\.265|hevc|x265|h265", "H.265"),
    (r"h\.264|avc|x264|h264", "H.264"),
    (r"ddp\s*5\.1|dd\s*5\.1|dolby\s*digital\s*plus|e[-\s]?ac[-\s]?3|\bddp\b", "DDP 5.1"),
    (r"atmos|杜比全景声", "Atmos"),
    (r"truehd", "TrueHD"),
    (r"dts[-\s]?hd", "DTS-HD"),
    (r"导演剪辑|director'?s\s*cut", "导演剪辑"),
    (r"加长版|extended", "加长版"),
    (r"未删减|uncut", "未删减"),
]
GROUP_NOISE_RE = re.compile(
    r"^(?:19\d{2}|20\d{2}|4k|8k|2k|1080p|720p|480p|2160p|"
    r"hdr(?:10\+?|vivid)?|sdr|10-?bit|web-?dl|webrip|remux|"
    r"ddp(?:5\.1)?|blu-?ray|bdrip|h\.?26[45]|x26[45]|hevc|avc|"
    r"chs|cht|eng|jpn|中字|简中|繁中|双语|国粤|粤语|国语|"
    r"合集|全集|电影|剧集|ep\d+|s\d+.*|"
    r"已播\d+|已更新\d+|总集数\d+|更新至.*|第\d+季.*|双版本|高码|高码率)$", re.I)
BRACKET_GROUP_RE = re.compile(r"[\[【(（]([^\[\]【】()（）]{2,24})[\]】)）]")
AT_GROUP_RE = re.compile(r"@([A-Za-z0-9_-]{2,24})")


def _spec_dict(r, *keys):
    """取 match.specs / package_metadata / specs 等嵌套规格字典。"""
    for k in keys:
        v = r.get(k)
        if isinstance(v, dict):
            return v
    match = r.get("match")
    if isinstance(match, dict):
        for k in keys:
            v = match.get(k)
            if isinstance(v, dict):
                return v
    return {}


def _match_enum(text, patterns):
    t = unicodedata.normalize("NFKC", str(text or ""))
    for pat, val in patterns:
        if re.search(pat, t, re.I):
            return val
    return ""


def _extract_specs(r):
    """从结构化字段 + 资源名解析分辨率、视频效果、发布组、字幕与季集。"""
    title = _clean_text(_pick(r, "title", "detected_filename", "filename",
                              "file_name", "name"), 240)
    desc = _clean_text(_pick(r, "resource_description", "description"), 200)
    text = " ".join(x for x in (title, desc) if x)
    specs = _spec_dict(r, "specs", "package_metadata", "metadata")
    norm = lambda v: str(v or "").strip().lower()

    res_raw = norm(_pick(r, "resolution_display", "resolution"))
    resolution = RESOLUTION_ENUM.get(res_raw, "")
    if not resolution:
        resolution = RESOLUTION_ENUM.get(norm(specs.get("resolution")), "")
    if not resolution:
        resolution = _match_enum(text, RESOLUTION_PATTERNS)
    if not resolution and res_raw:
        resolution = res_raw.upper()

    effects = []
    src_raw = norm(_pick(r, "source_display", "source")) or norm(specs.get("source"))
    if src_raw:
        effects.append(SOURCE_ENUM.get(src_raw, "") or _clean_text(
            _pick(r, "source_display", "source"), 40))
    for key in ("codec", "hdr", "audio", "edition", "special_labels"):
        val = specs.get(key)
        for v in (val if isinstance(val, list) else [val]):
            label = SPEC_ENUM.get(norm(v), "")
            if label and label not in effects:
                effects.append(label)
    for pat, label in EFFECT_PATTERNS:
        if label in effects:
            continue
        if label == "HDR" and any(x.startswith("HDR") for x in effects):
            continue  # 已有 HDR10 / HDR10+ 时不再叠加泛化 HDR
        if label == "BDRip" and any(x.startswith("蓝光原盘") or x == "REMUX"
                                   for x in effects):
            continue
        if re.search(pat, text, re.I):
            effects.append(label)
    effects = list(dict.fromkeys(x for x in effects if x))
    # 官方 spec_badges 是现成中文规格标签（4K/杜比视界/REMUX/简中…），
    # 结构化字段缺失时用它补齐，大小徽章不算效果
    for badge in (r.get("spec_badges") or []):
        b = _clean_text(badge, 30)
        if (b and b not in effects
                and not any(b in e or e in b for e in effects)
                and b not in ("蓝光压制", "杜比全景声", "杜比音效")
                and not re.search(
                r"\d+(\.\d+)?\s*(GB|TB|MB)$", b, re.I)
                and b.upper() not in ("4K", "8K", "2K", "1080P", "720P", "480P")):
            effects.append(b)
    effects = effects[:8]

    group = _clean_text(_pick(r, "release_group", "group", "group_title"), 40)
    if not group:
        for cand in BRACKET_GROUP_RE.findall(text):
            if not GROUP_NOISE_RE.match(cand.strip()):
                group = cand.strip()
                break
    if not group:
        m = AT_GROUP_RE.search(text)
        if m and not GROUP_NOISE_RE.match(m.group(1)):
            group = m.group(1)

    lang_raw = norm(_pick(r, "subtitle_language_display", "subtitle_language")) \
        or norm(specs.get("subtitle_language"))
    langs = [SUBTITLE_LANG_ENUM[lang_raw]] if lang_raw in SUBTITLE_LANG_ENUM else []
    if not langs:
        for kw, label in (("简英双语", "简英双语"), ("繁日双语", "繁日双语"),
                          ("简日双语", "简日双语"), ("繁中", "繁中"),
                          ("简中", "简中"), ("生肉", "生肉")):
            if kw in text:
                langs.append(label)
                break
    type_raw = norm(_pick(r, "subtitle_type_display", "subtitle_type")) \
        or norm(specs.get("subtitle_type"))
    types = [SUBTITLE_TYPE_ENUM[type_raw]] if type_raw in SUBTITLE_TYPE_ENUM else []
    if not types:
        for kw, label in (("外挂", "外挂"), ("内封", "内封"), ("内嵌", "内嵌")):
            if kw in text:
                types.append(label)
                break

    episode = _clean_text(_pick(r, "episode_range", "season_span"), 40) \
        or _clean_text(specs.get("episode_range") or specs.get("season_span"), 40)
    if not episode:
        # 从标题/说明中解析季集标注，如「更新至 S01E20」「第 1 季 20 集」
        m = re.search(r"更新至\s*S?(\d{1,2})\s*E(\d{1,3})", text, re.I)
        if m:
            episode = "S%02dE%02d" % (int(m.group(1)), int(m.group(2)))
        else:
            m = re.search(r"(?:更新至|已更新)\s*E(\d{1,3})", text, re.I)
            if m:
                episode = "更新至 E%s" % m.group(1)
            else:
                m = re.search(r"第\s*(\d{1,2})\s*季\s*(\d{1,3})\s*集", text)
                if m:
                    episode = "第 %s 季 %s 集" % (m.group(1), m.group(2))
    return {"resolution": resolution, "source_tags": effects[:6],
            "release_group": group, "subtitle_languages": langs,
            "subtitle_types": types, "episode": episode,
            "title": title, "desc": desc}


def _resource_title(movie_title, r, spec=None):
    """保留原始资源名中的季集、分辨率、发布组，并补齐结构化规格。"""
    spec = spec or _extract_specs(r)
    resource_name = spec["title"] or spec["desc"]
    parts = []
    mt = _clean_text(movie_title, 160)
    # 聚影资源标题常自带片名（如「听见你的爱 · 更新至 S01E20 · 2160p · …」），避免重复拼接
    if mt and mt.lower() not in resource_name.lower():
        parts.append(mt)
    if resource_name:
        parts.append(resource_name)
    joined = " ".join(parts)
    # 标题已含等价分辨率（如 2160p 即 4K）时不重复补分辨率标签
    need_res = spec["resolution"] and not _match_enum(joined, RESOLUTION_PATTERNS)
    for bit in ([spec["resolution"] if need_res else "", spec["release_group"],
                 spec["episode"]] + _clean_list(spec["source_tags"], 2)):
        if bit and bit.lower() not in joined.lower():
            parts.append(bit)
            joined = " ".join(parts)
    size = _clean_text(_pick(r, "file_size", "size"), 40)
    if size and size.lower() not in joined.lower():
        parts.append(size)
    return " ".join(parts)[:500] or "聚影资源"


def _map_resource(r, movie_title, params, require_provider=False,
                  movie_id=None, context=None, want_provider="",
                  movie=None):
    """返回 (item, provider)；分享条目写规范 provider，光鸭裸链接+password。

    离线条目 provider 返回空（类型字段标 magnet/ed2k），离线目标写
    target_provider：指定网盘（频道/检索）优先，否则磁力读
    ed2k_target、ED2K 读独立目标 ed2k_offline_target（115/光鸭）。夸克/百度等 _pan_of 认不出直接过滤，不进任何结果。
    item 带 slug 供机器人命令待解析形态用，影视探索返回前剥掉。"""
    pan = _pan_of(r)
    if not pan:
        return None
    kind, provider, _pan_label = pan
    link = str(_pick(r, "share_link", "link", "url", "share_url") or "").strip()
    want = _canonical_provider(want_provider)
    if kind == "offline":
        typ = "ed2k" if ED2K_RE.match(link.lower()) else "magnet"
        if not _offline_enabled(params, typ):
            return None
        if typ == "ed2k" and want == "123":
            return None
    else:
        if provider == "115" and not _bool(params, "enable_115", True):
            return None
        if provider == "guangya" and not _bool(params, "enable_guangya", True):
            return None
        if provider == "123" and not _bool(params, "enable_123", True):
            return None
    if require_provider and not provider:
        return None
    spec = _extract_specs(r)
    code = _clean_text(_pick(r, "extract_code", "extraction_code",
                             "access_code", "code", "password", "pwd",
                             "share_code"), 40)
    if kind == "share":
        link, code = _normalize_share(link, provider, code)
    item = {"title": _resource_title(movie_title, r, spec), "url": link}
    # 类型字段与栖影/盘搜同口径：resource_type/pan_type 标真实类型
    # （115/光鸭/magnet/ed2k），target_provider 标转存/离线目标网盘；
    # 离线直链本体按 link_type/provider=offline 计数，resolve 报价
    # 条目靠这组字段给类型（影巢/Re0 的 provider 即类型）。
    if kind == "share":
        item["provider"] = provider
        item["resource_type"] = provider
        item["pan_type"] = provider
        item["target_provider"] = provider
    else:
        typ = "ed2k" if ED2K_RE.match(link.lower()) else "magnet"
        item["link_type"] = "offline"
        item["resource_type"] = typ
        item["pan_type"] = typ
        item["target_provider"] = _offline_target(params, want or None, typ)
    if movie_id not in (None, ""):
        item["source_url"] = "https://jying.top/movie/%s" % movie_id
    # 条目身份：带影片 TMDB/年份/类型/片名，供追更做精确匹配
    # （TMDB 精确命中免剧名校验、年份冲突拒绝），不靠标题猜。
    if isinstance(movie, dict):
        _tmdb = str(movie.get("tmdb_id") or "").strip()
        if _tmdb.isdigit():
            item["tmdb_id"] = int(_tmdb)
        _year = str(movie.get("release_year")
                    or movie.get("year") or "").strip()
        if _year.isdigit() and len(_year) == 4:
            item["year"] = _year
        _mtype = str(movie.get("movie_type")
                     or movie.get("category") or "").strip().lower()
        if _mtype in ("movie", "film", "电影"):
            item["media_type"] = "movie"
        elif _mtype in ("tv", "series", "电视剧", "剧集",
                        "anime", "variety", "doc"):
            item["media_type"] = "tv"
        _mtitle = _clean_text(movie.get("title"), 160)
        if _mtitle:
            item["movie_title"] = _mtitle
    item["slug"] = _make_slug(
        movie_id, _pick(r, "id", "resource_id", "pk"), link,
        code if kind == "share" else "", params, context)
    if code:
        item["password"] = code
    size = _clean_text(_pick(r, "file_size", "size"), 40)
    if size:
        item["size"] = size
    # 显式输出规范字段，供平台筛选栏（分辨率 / 视频效果 / 发布组）统计
    if spec["resolution"]:
        item["resolution"] = spec["resolution"]
    if spec["source_tags"]:
        item["source_tags"] = spec["source_tags"]
    if spec["release_group"]:
        item["release_group"] = spec["release_group"]
    if spec["subtitle_languages"]:
        item["subtitle_languages"] = spec["subtitle_languages"]
    if spec["subtitle_types"]:
        item["subtitle_types"] = spec["subtitle_types"]
    # 备注只写实质规格，对齐聚影徽章口径（分辨率 · 视频效果 · 字幕 · 发布组 · 季集 · 提取码），
    # 不重复网盘名（平台已在徽章显示网盘）
    remarks = []
    for bit in ([spec["resolution"]] + _clean_list(spec["source_tags"], 4)
                + spec["subtitle_languages"] + spec["subtitle_types"]
                + [spec["release_group"], spec["episode"]]):
        if bit and bit not in remarks:
            remarks.append(bit)
    if remarks:
        item["remark"] = " · ".join(remarks)[:180]
    sharer = _clean_text(_pick(r, "added_by", "uploader", "created_by"), 80)
    if sharer:
        item["sharer"] = sharer
    published = _clean_text(_pick(r, "added_at", "created_at"), 40)
    if published:
        item["published_at"] = published
    return item, provider


def _norm(s):
    return re.sub(r"[\s·•:：\-_()（）\[\]【】.,，]+", "", str(s or "")).lower()


def _rank_movie(m, query, idx):
    """按片名/别名、年份、类型给候选影片打分，优先匹配可信信息。"""
    title = str(m.get("title") or "")
    nt = _norm(title)
    targets = [_norm(query.get("title"))] + [_norm(a) for a in (query.get("aliases") or [])]
    score = 0
    tmdb_q = str(query.get("tmdb_id") or "").strip()
    tmdb_m = str(m.get("tmdb_id") or "").strip()
    if tmdb_q and tmdb_m and tmdb_q == tmdb_m:
        score += 1000  # TMDB 精确命中压过一切同名候选（实测同名错年排第一）
    for i, t in enumerate(targets):
        if not t:
            continue
        if nt == t:
            score += 100 - i * 5
            break
        if t in nt or nt in t:
            score += 60 - i * 5
            break
    year = str(query.get("year") or "").strip()
    myear = str(m.get("release_year") or m.get("year") or "").strip()
    if year and myear:
        if year == myear:
            score += 20
        elif year.isdigit() and myear.isdigit() \
                and abs(int(year) - int(myear)) <= 1:
            score += 8
        elif year.isdigit() and myear.isdigit():
            score -= 40  # 同名翻拍年份明确冲突
    mtype = str(m.get("movie_type") or m.get("category") or "").lower()
    want = query.get("media_type")
    if want == "movie" and mtype in ("movie", "other", ""):
        score += 8
    if want == "tv" and mtype in ("tv", "anime", "variety", "doc"):
        score += 8
    if _type_conflict(m, want):
        score -= 40
    return score - idx * 0.1


def _type_conflict(m, want):
    """媒体类型明确冲突：找电影却给剧集、找剧集却给电影。

    anime/variety/doc/other/未知不判冲突（口径不明，不误杀）。"""
    mtype = str((m or {}).get("tmdb_media_type") or (m or {}).get("movie_type")
                or (m or {}).get("category") or "").strip().lower()
    if want == "movie" and mtype in ("tv", "series", "电视剧", "剧集"):
        return True
    if want == "tv" and mtype in ("movie", "film", "电影"):
        return True
    return False


def _conflict_filtered(rows, query):
    """年份（差 >1 年）或媒体类型明确冲突的候选直接排除，
    不占用有限的资源查询名额；年份/类型未知保留。"""
    year = str((query or {}).get("year") or "").strip()
    want = (query or {}).get("media_type")
    tmdb_id = str((query or {}).get("tmdb_id") or "").strip()
    out = []
    for m in rows:
        if not isinstance(m, dict):
            continue
        other = str(m.get("tmdb_id") or "").strip()
        if tmdb_id and other and other != tmdb_id:
            continue
        myear = str(m.get("release_year") or m.get("year") or "").strip()
        if year.isdigit() and myear.isdigit() \
                and abs(int(year) - int(myear)) > 1:
            continue
        if _type_conflict(m, want):
            continue
        out.append(m)
    return out


def _mode_of(params):
    return ("115" if _bool(params, "enable_115", True) else "") + \
           ("gy" if _bool(params, "enable_guangya", True) else "") + \
           ("123" if _bool(params, "enable_123", True) else "") + \
           ("mag" if _offline_enabled(params, "magnet") else "") + \
           ("ed2k" if _offline_enabled(params, "ed2k") else "") + \
           _offline_target(params, typ="magnet") + _ed2k_target(params)


def search_resources(query, params, context, keep_slug=False):
    """只读检索：先搜影片，再取有效资源列表；不执行任何写入或解锁。

    缓存键含片名/年份/类型/别名/网盘/开关并按 Key 隔离；正常缓存
    5 分钟，异常时 15 分钟内旧缓存兜底（stale 标注）。部分失败
    （某部资源接口失败/预算内没查完）不写缓存，空结果只在全部
    查完确认无资源时才缓存（业务失败对象/缺字段不负缓存，
    仅合法空列表负缓存）。机器人满页（截断）结果按账号文件+
    查询键+页范围（_bot_limit）单独写页缓存，连续同查询直接
    命中不再打上游，且不覆盖影视探索的完整结果缓存。
    补签/请求/重试共用统一截止时间。
    """
    params = _ctx_params(params, context)
    key = _require_key(params, context)
    query = query or {}
    title = str(query.get("title") or "").strip()
    if not title:
        return {"items": []}
    if not (_bool(params, "enable_115", True)
            or _bool(params, "enable_guangya", True)
            or _bool(params, "enable_123", True)
            or _offline_enabled(params, "magnet")
            or _offline_enabled(params, "ed2k")):
        return {"items": []}
    provider = _canonical_provider(query.get("provider"))
    if provider in ("115", "guangya", "123") and not _bool(
            params, "enable_" + provider, True):
        return {"items": []}
    if provider in ("magnet", "ed2k") and not _offline_enabled(
            params, provider):
        return {"items": []}

    def _out(items, **extra):
        # slug 只给机器人命令待解析形态；影视探索条目保持直链形态
        if not keep_slug:
            items = [{k: v for k, v in i.items() if k != "slug"}
                     if isinstance(i, dict) else i for i in items]
        return {"items": items, **extra}
    deadline = (context or {}).get("_bot_deadline") or time.time() + SEARCH_BUDGET
    bot_limit = (context or {}).get("_bot_limit") if keep_slug else None
    try:
        bot_limit = int(bot_limit) if bot_limit else None
    except (TypeError, ValueError):
        bot_limit = None
    if bot_limit is not None and bot_limit <= 0:
        bot_limit = None
    if not (context or {}).get("read_only"):
        _maybe_checkin(params, context, deadline=deadline)

    qs = {"q": title[:100], "page": 1, "page_size": 50}
    aliases = sorted({_norm(a) for a in (query.get("aliases") or []) if a})
    cache_key = json.dumps(
        ["tmdb-v2", qs, str(query.get("year") or ""), query.get("media_type") or "",
         aliases, str(query.get("tmdb_id") or ""), _mode_of(params),
         provider], sort_keys=True, ensure_ascii=False)
    # 页缓存键 = 查询键 + 页范围；账号隔离靠 cache_path 按 Key 分文件
    page_cache_key = ("%s|bot-page:%d" % (cache_key, bot_limit)
                      if bot_limit else None)
    cache_path = _scoped_path(context, "search_cache.json", api_key=key)
    cache = _load_json(cache_path, {})
    if not isinstance(cache, dict):
        cache = {}
    hit = cache.get(cache_key) or {}
    if not isinstance(hit, dict):
        hit = {}
    hit_age = time.time() - hit.get("at", 0)
    if hit.get("items") is not None and hit_age < CACHE_TTL:
        return _out(hit["items"])
    page_hit = cache.get(page_cache_key) or {} if page_cache_key else {}
    if not isinstance(page_hit, dict):
        page_hit = {}
    page_age = time.time() - page_hit.get("at", 0)
    if page_hit.get("items") is not None and page_age < CACHE_TTL:
        return _out(page_hit["items"])  # 满页缓存命中，不重复上游调用
    stale = hit.get("items") if hit.get("items") is not None \
        and hit_age < STALE_TTL else None
    if stale is None and page_hit.get("items") is not None \
            and page_age < STALE_TTL:
        stale = page_hit["items"]

    def _write_cache(key, value):
        def _put(cache):
            if not isinstance(cache, dict):
                cache = {}
            cache[key] = {"at": time.time(), "items": value}
            if len(cache) > 30:
                for k in sorted(
                        cache,
                        key=lambda k: cache[k].get("at", 0)
                        if isinstance(cache[k], dict) else 0)[:-30]:
                    cache.pop(k, None)
            return cache
        try:
            _update_json(cache_path, {}, _put)
        except OSError:
            pass
    try:
        _check_cooldown(context, key)
    except JuyingError:
        if stale is not None:
            return _out(stale, stale=True)  # 冷静期只读缓存不发请求
        raise

    def _fetch_movies(fields):
        data = _retry_api(
            "GET", READ_MOVIES + "?" + urllib.parse.urlencode(fields),
            key, timeout=7, context=context, deadline=deadline)
        rows, failure = _extract_list(data, "results", "items")
        if failure:
            raise JuyingError("business_error",
                              "聚影影片列表返回失败：%s" % failure)
        return _conflict_filtered(rows, query)
    try:
        ident = str(query.get("tmdb_id") or "").strip()
        kind = query.get("media_type")
        rows = []
        if ident.isdecimal() and kind in ("movie", "tv"):
            rows = _fetch_movies({"tmdb_id": ident, "media_type": kind})
        if not rows:
            rows = _fetch_movies(qs)
        # 片名无可信命中时用第一个别名兜底查一次（不常态多打接口）
        if not any(_rank_movie(m, query, i) > 0
                   for i, m in enumerate(rows) if isinstance(m, dict)):
            for alias in (query.get("aliases") or []):
                alias = str(alias or "").strip()
                if alias and _norm(alias) != _norm(title):
                    rows = _fetch_movies({**qs, "q": alias[:100]})
                    break
    except JuyingError:
        if stale is not None:
            return _out(stale, stale=True)
        raise
    ranked = sorted(enumerate(rows),
                    key=lambda pair: _rank_movie(pair[1], query, pair[0]),
                    reverse=True)
    candidates = ranked[:MAX_MOVIES]
    _tmdb_q = str(query.get("tmdb_id") or "").strip()
    if _tmdb_q:
        _exact = [pair for pair in ranked
                  if isinstance(pair[1], dict)
                  and str(pair[1].get("tmdb_id") or "").strip() == _tmdb_q]
        if _exact:
            candidates = _exact[:1]
    items, seen, failures, unfetched = [], set(), 0, 0
    for pos, (_, movie) in enumerate(candidates):
        if time.time() >= deadline:
            unfetched = len(candidates) - pos
            break
        mid = _pick(movie, "id", "movie_id", "pk")
        if mid is None:
            failures += 1
            continue
        mtitle = str(movie.get("title") or title)
        try:
            resources = _fetch_resources(mid, key, context=context,
                                         deadline=deadline)
            for r in resources:
                if not isinstance(r, dict):
                    continue
                mapped = _map_resource(r, mtitle, params, movie_id=mid,
                                       context=context,
                                       want_provider=provider, movie=movie)
                if not mapped:
                    continue
                item, item_provider = mapped
                # 分类口径对齐栖影：网盘分类只回该网盘分享，磁力/ED2K
                # 分类只回该离线类型，离线不混进 115/光鸭/123 分类
                if provider in ("115", "guangya", "123"):
                    if item_provider != provider:
                        continue
                elif provider in ("magnet", "ed2k"):
                    if item.get("resource_type") != provider:
                        continue
                sig = (item["url"], item.get("password") or "")
                if sig in seen:
                    continue
                seen.add(sig)
                items.append(item)
                if bot_limit and len(items) >= bot_limit:
                    # 满页截断结果写独立页缓存（不覆盖探索完整缓存），
                    # 连续同查询同页范围直接命中、不重复上游调用。
                    _write_cache(page_cache_key, items[:bot_limit])
                    return _out(items[:bot_limit])
                if len(items) >= 100:
                    break
        except JuyingError as e:
            if e.code == "api_key_cooldown" or str(e.code) in ("429", "rate_limited"):
                # 限流/冷静期立即停止发请求；已有结果照常返回不缓存
                if items:
                    return _out(items[:100])
                if stale is not None:
                    return _out(stale, stale=True)
                raise
            if bot_limit and not items and stale is None and pos == len(candidates) - 1:
                raise
            failures += 1  # 单部失败不影响剩余候选，但结果不完整
            continue
        if len(items) >= 100:
            break
    items = items[:100]
    if failures or unfetched:
        # 部分成功/全部失败不写缓存：空列表不是可信空结果，
        # 下次重搜能恢复；有旧缓存优先兜底并标注 stale。
        if items:
            return _out(items)
        if stale is not None:
            return _out(stale, stale=True)
        return {"items": []}
    _write_cache(cache_key, items)
    return _out(items)


def _cooldown_left(context, api_key):
    try:
        st = _load_json(_cooldown_path(context, api_key), {})
        if isinstance(st, dict):
            return max(0, int(float(st.get("until") or 0) - time.time()))
    except (TypeError, ValueError):
        pass
    return 0


# ---------- 机器人命令先 TMDB 匹配再搜索 ----------
def _tmdb_host_env(key):
    """读本体 user.env 已配值（TMDB Key 等）：进程环境优先，其次
    /app/db/user.env、/vol1/1000/TgtoDrive/db/user.env。Key 只在
    本机用，不进包、不回显，错误不外带。"""
    v = (os.environ.get(key) or "").strip()
    if v:
        return v
    for p in ("/app/db/user.env", "/vol1/1000/TgtoDrive/db/user.env"):
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.startswith(key + "="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return ""


def _tmdb_norm(s):
    return re.sub(r"[\s·•:：\-_()（）\[\]【】.,，。!！?？'\"“”‘’]+",
                  "", str(s or "")).lower()


def _tmdb_parse_args(args):
    """片名末尾 4 位年份（如「沙丘2 2024」）解析为年份约束并剥离；
    无分隔的数字结尾（如片名本身带数字）不剥。"""
    text = str(args or "").strip()
    m = re.match(r"^(.*?)[\s(（\[【]+((?:19|20)\d{2})[)）\]】]*\s*$", text)
    if m and m.group(1).strip():
        return m.group(1).strip(), m.group(2)
    return text, ""


def _tmdb_candidates(args):
    """命令先 TMDB 候选：/search/multi 只取 movie/tv，按年份吻合、
    标题/原名精确或包含、popularity 排序。无 Key、接口失败/超时
    （5 秒）、无可信命中（无精确/包含命中，或年份明确冲突）一律
    返回空表，调用方回退原片名直搜，绝不报错卡住。每条带 exact
    标记（标题/原名与片名完全一致），供同名多作分组点选。"""
    title, year = _tmdb_parse_args(args)
    if not title:
        return []
    key = _tmdb_host_env("ENV_TMDB_API_KEY")
    if not key:
        return []
    base = (_tmdb_host_env("ENV_TMDB_API_BASE_URL")
            or "https://api.themoviedb.org/3").rstrip("/")
    url = base + "/search/multi?" + urllib.parse.urlencode(
        {"api_key": key, "language": "zh-CN", "query": title[:100],
         "page": 1, "include_adult": "false"})
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0",
                          "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.load(r)
    except Exception:
        return []
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    nq = _tmdb_norm(title)
    found = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        mtype = row.get("media_type")
        if mtype not in ("movie", "tv") or not row.get("id"):
            continue
        name = str(row.get("title") or row.get("name") or "").strip()
        orig = str(row.get("original_title")
                   or row.get("original_name") or "").strip()
        if not name:
            continue
        score = 0
        for cand in (name, orig):
            nc = _tmdb_norm(cand)
            if not nc or not nq:
                continue
            if nc == nq:
                score = max(score, 100)
            elif len(nq) >= 2 and len(nc) >= 2 and (nq in nc or nc in nq):
                score = max(score, 60)
        if not score:
            continue  # 置信不足不硬选
        exact = score >= 100
        date = str(row.get("release_date")
                   or row.get("first_air_date") or "")
        cyear = date[:4] if re.match(r"^(?:19|20)\d{2}", date) else ""
        if year and cyear:
            if cyear == year:
                score += 40
            else:
                continue  # 带年份只选该年作品，相邻年份也不选
        try:
            pop = float(row.get("popularity") or 0)
        except (TypeError, ValueError):
            pop = 0
        score += min(pop, 1000) / 1000.0
        aliases = [a for a in (orig, title)
                   if a and _tmdb_norm(a) != _tmdb_norm(name)]
        try:
            rating = float(row.get("vote_average") or 0)
        except (TypeError, ValueError):
            rating = 0
        found.append((score, {"tmdb_id": row["id"], "media_type": mtype,
                              "title": name, "original_title": orig,
                              "year": cyear or year, "aliases": aliases,
                              "exact": exact, "rating": rating,
                              "popularity": pop}))
    found.sort(key=lambda p: -p[0])
    out, seen = [], set()
    for _score, cand in found:
        k = (cand["media_type"], cand["tmdb_id"])
        if k in seen:
            continue
        seen.add(k)
        out.append(cand)
    return out[:8]


def _tmdb_match(args):
    cands = _tmdb_candidates(args)
    return cands[0] if cands else None


def _tmdb_ambiguous(args, cands):
    """同名多作（≥2 个精确候选且用户没带年份）才分组点选：
    本体机器人协议只有一层按钮（点选直达转存），没有候选→资源
    二级菜单，故按候选分组把各作资源同屏列出、标题带年份/类型，
    用户点哪条就是哪部。带年份已消歧、单精确候选走原单作流程。"""
    title, year = _tmdb_parse_args(args)
    if year:
        return []
    exact = [c for c in (cands or []) if c.get("exact")]
    if len(exact) < 2:
        return []
    # 精确同名占满 3 组会把系列新作挤掉（如搜「蜘蛛侠」只有
    # 2002/2017/1981，热度最高的「蜘蛛侠：崭新之日」是包含命中
    # 进不了分组）。高热度系列作（片名以搜索词开头、热度显著高于
    # 精确候选）一并进池，按精确加成+热度取前 3 组。
    nq = _tmdb_norm(title)
    best_exact_pop = max((float(c.get("popularity") or 0) for c in exact),
                         default=0)
    pool = list(exact)
    for c in (cands or []):
        if c.get("exact"):
            continue
        pop = float(c.get("popularity") or 0)
        if _tmdb_norm(c.get("title")).startswith(nq) and \
                pop >= 50 and pop > best_exact_pop * 2:
            pool.append(c)
    # 精确候选保持原相对顺序（稳定排序），高热系列作按热度插入
    pool.sort(key=lambda c: -(15 if c.get("exact")
                              else min(float(c.get("popularity") or 0), 300) / 10))
    return pool[:3]


def _tmdb_query(args, source_id, match=None):
    """命令检索 query：TMDB 命中带 tmdb_id/类型/年份/规范片名/别名，
    未命中回退原片名直搜（现有行为）。"""
    m = match if match is not None else _tmdb_match(args)
    if m:
        return {"source_id": source_id, "title": m["title"],
                "aliases": m["aliases"], "tmdb_id": m["tmdb_id"],
                "media_type": m["media_type"], "year": m["year"],
                "season": None, "episode": None, "provider": ""}
    return {"source_id": source_id, "title": str(args or "").strip(),
            "aliases": [], "tmdb_id": None, "media_type": "",
            "year": "", "season": None, "episode": None, "provider": ""}



def _bot_args(args):
    """本体仅提供一层点选，原词检索和翻页通过命令参数完成。"""
    text = str(args or "").strip()[:240]
    raw = re.match(r"^原词(?:直搜)?\s*[:：]?\s+", text) or re.match(r"^原词(?:直搜)?\s*[:：]\s*", text)
    if raw:
        text = text[raw.end():]
    page = re.search(r"\s+第\s*([1-5])\s*页$", text)
    return (text[:page.start()].rstrip() if page else text,
            bool(raw), int(page[1]) if page else 1)


def _bot_width(text):
    # Telegram 原生按钮不换行，预留本体「网盘 · 积分」前缀。
    return sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1
               for c in text if not unicodedata.combining(c))


def _bot_episode(text):
    m = re.search(r"第\s*(\d{1,2})\s*季\s*第?\s*(\d{1,4})\s*集", text)
    if m:
        return "S%02dE%02d" % (int(m[1]), int(m[2]))
    match = re.search(
        r"(?<![A-Za-z0-9])(?:S\d{1,2})?E\d{1,4}(?:\s*[-~至]\s*(?:S\d{1,2})?E?\d{1,4})?(?!\d)"
        r"|全\s*\d{1,4}\s*集|(?:第|更新至)\s*\d{1,4}(?:\s*[-~至]\s*\d{1,4})?\s*集",
        text, re.I)
    if match:
        return re.sub(r"\s+", "", match[0]).upper()
    return ""


def _bot_title(item, provider, query_title, media_type="", year="", *, grouped=False):
    """片名与集数在前；离线方式和报价提示始终保留，规格按剩余宽度取舍。"""
    raw = item.get("movie_title") or query_title or "聚影资源"
    clean = "".join(c for c in " ".join(str(raw).split())
                    if unicodedata.category(c) not in ("Cc", "Cf"))
    name, typed_year = _tmdb_parse_args(clean)
    name = name or "资源"
    text = " ".join(str(item.get(k) or "") for k in ("title", "remark"))
    ep = _bot_episode(text)
    kind = str(media_type or item.get("media_type") or "").lower()
    movie = kind in ("movie", "film", "电影")
    tv = kind in ("tv", "series", "电视剧", "剧集")
    y = str(year or item.get("year") or typed_year or "")
    show_year = bool(re.fullmatch(r"(?:19|20)\d{2}", y))
    date = "(%s)" % y if show_year else ""
    rtype = str(item.get("resource_type") or item.get("pan_type") or "").lower()
    route = {"magnet": "磁力", "ed2k": "ED2K"}.get(rtype, "")
    state = ""
    res = str(item.get("resolution") or "").strip().lower()
    if not res:
        match = re.search(r"(?<!\d)(?:[248]k|(?:4320|2160|1080|720|480)p)\b", text, re.I)
        res = match[0].lower() if match else ""
    quality = {"2160p": "4K", "4320p": "8K", "4k": "4K", "8k": "8K",
               "2k": "2K", "1080p": "1080p", "720p": "720p", "480p": "480p"}.get(res, "")
    size = re.sub(r"\s+", "", str(item.get("size") or "")).upper()
    if not re.fullmatch(r"\d+(?:\.\d+)?[KMGT](?:I?B)?", size):
        size = ""
    tags = item.get("source_tags") or []
    if isinstance(tags, str):
        tags = [tags]
    extras = [size] + [str(t) for t in tags if re.fullmatch(
        r"WEB[-.]?DL|WEBRip|BluRay|REMUX|HDR(?:10\+?)?|DV|DoVi|H\.?26[45]|HEVC|AV1", str(t), re.I)]
    media = "电影" if movie else "剧集" if tv else ""
    if not ep and media:
        ep = media

    limit = 28
    hdr = "DV" if re.search(r"(?<![A-Za-z])(?:DV|DoVi)(?![A-Za-z])|杜比视界", text, re.I) else (
        "HDR10+" if re.search(r"HDR10\+", text, re.I) else (
            "HDR" if re.search(r"(?<![A-Za-z])HDR(?![A-Za-z0-9])", text, re.I) else ""))
    def suffix():
        specs = " ".join(v for v in (quality, hdr, route, state) if v)
        sep = " · " if _bot_width(name + date + ep + specs) + 5 <= limit else " "
        return date + (" " + ep if ep else "") + (sep + specs if specs else "")

    # 片名年份集数优先；先舍电影/剧集词、分隔符、画质，年份价态离线不截半。
    if ep in ("电影", "剧集") and _bot_width(name + suffix()) > limit:
        ep = ""
    if _bot_width(name + suffix()) > limit:
        quality = ""
    if _bot_width(suffix()) + min(5, _bot_width(name)) > limit:
        ep = ""
    tail = suffix()
    if _bot_width(name + tail) > limit:
        while name and _bot_width(name + "…" + tail) > limit:
            name = name[:-1]
        name = name.rstrip() + "…"
    label = name + tail
    separator = " " if " · " in tail else " · "
    for value in extras:
        if not value or value.lower() in label.lower():
            continue
        candidate = label + separator + value
        if _bot_width(candidate) <= limit:
            label = candidate
            separator = " "
    return label


def _bot_items(result, query, params, context, title, cap=20, *, grouped=False):
    """命令结果条目：待解析形态+短标题（类型·片名(年份) 集数规格），
    本体机器人只展示前 20 条，故 cap 默认 20；分组时每组限额。"""
    items = []
    for it in ((result or {}).get("items") or []):
        if len(items) >= cap:
            break
        if not isinstance(it, dict):
            continue
        url = str(it.get("url") or "")
        if MAGNET_RE.match(url) or ED2K_RE.match(url):
            provider = _canonical_provider(
                it.get("target_provider") or it.get("provider"))
            if provider not in ("115", "guangya", "123") or (
                    ED2K_RE.match(url) and provider == "123"):
                provider = _offline_target(
                    params, typ="ed2k" if ED2K_RE.match(url) else "magnet")
        else:
            provider = _share_provider(it, url)
        if provider not in ("115", "guangya", "123"):
            continue
        slug = str(it.get("slug") or "")
        if not 1 <= len(slug) <= 160:
            slug = _make_slug(None, None, url,
                              it.get("password") or "", params, context)
        entry = {k: v for k, v in it.items()
                 if k not in ("password", "source_url")}
        entry["url"] = it.get("source_url") or url
        entry["title"] = _bot_title(entry, provider,
                                    query.get("title") or title,
                                    query.get("media_type"),
                                    query.get("year"), grouped=grouped)
        items.append({**entry, "link_type": "resolve", "slug": slug,
                      "provider": provider, "target_provider": provider,
                      "unlock_points": 0, "points_known": True,
                      "price_state": "free", "is_unlocked": True})
    return items


def _bot_numbered(items, keyword, site, cmd, page=1, *, has_next=False,
                  raw=False):
    """按钮标题自带编号+片名年份集数规格（本体不渲染 summary 正文）。

    本体插件协议只有一层资源按钮（点选直达转存），没有正文/网盘
    页签/翻页/关闭按钮通道；summary/message 带盘搜式编号全文，
    按钮编号与正文一一对应。按网盘分组排序、计数写进标题行，
    翻页用命令参数「片名 第2页」；仅确有下一页（has_next 且
    页码 <5，解析器只认第1-5页）才提示翻页，原词模式保留
    「原词 片名 第N页」写法。
    """
    labels = {"115": "115网盘", "guangya": "光鸭云盘", "123": "123网盘",
              "magnet": "磁力", "ed2k": "ED2K"}
    order = {"115": 0, "guangya": 1, "123": 2, "magnet": 3, "ed2k": 4}
    def _pan(it):
        r = str(it.get("resource_type") or it.get("pan_type") or "").lower()
        return r if r in ("magnet", "ed2k") else str(it.get("provider") or "")
    items = sorted(items, key=lambda it: order.get(_pan(it), 9))
    counts = {}
    for it in items:
        counts[_pan(it)] = counts.get(_pan(it), 0) + 1
    tabs = " ".join("%s(%d)" % (labels.get(k, k or "资源"), v)
                    for k, v in sorted(counts.items(),
                                       key=lambda kv: order.get(kv[0], 9)))
    hints = ["💡 点对应编号按钮转存"]
    if has_next and page < 5:
        hints.append("翻页 /%s %s%s 第%d页" % (
            cmd, "原词 " if raw else "", keyword, page + 1))
    hints.append("带年份选片 /%s 片名 2026" % cmd)
    if not raw:
        hints.append("原词直搜 /%s 原词 片名" % cmd)
    lines = ["🔍 %s搜索结果 · %s" % (site, tabs),
             "🎬 关键词：%s" % keyword,
             "📄 第 %d 页 | 显示 1-%d / %d 条" % (page, len(items), len(items)),
             "；".join(hints)]
    for i, it in enumerate(items, 1):
        full = str(it.get("title") or "").strip()
        pts = it.get("unlock_points")
        state = "已解锁" if it.get("is_unlocked") else (
            "价格未知" if it.get("points_known") is False
            else "%s积分" % pts)
        lines.append("%d. [%s] %s · %s" % (
            i, labels.get(_pan(it), "资源"), full, state))
        # 本体只渲染按钮标题+网盘+积分, summary 正文不展示(实测),
        # 按钮必须自带片名年份集数规格, 不能只剩编号规格。
        it["title"] = "%d. %s" % (i, full or "转存")
    return items, "\n".join(lines)


def handle_command(command, args, context):
    """机器人 /juying 片名 只读检索：先 TMDB 匹配再搜索，匹配不到按片名搜。

    context 带 read_only=True、max_points=0：只返回待解析资源条目
    （link_type=resolve+slug+provider，聚影无积分解锁，
    points_known/unlock_points=0/is_unlocked），绝不转存、不顺带补签；
    用户在机器人点选后本体才按条目链接转存/离线。没填 Key 回
    unauthorized+明确提示；冷静期/限流回 rate_limited+retry_after
    不发请求、不重试，现有缓存/间隔/单轮上限保护照常生效。
    """
    if str(command or "").strip().lower() != "juying":
        raise ValueError("未知命令：%s" % command)
    title, raw, page = _bot_args(args)
    if not title:
        hint = "请输入片名，例如 /juying 庆余年。也可加年份或使用 /juying 原词 庆余年。"
        return {"items": [], "message": hint, "summary": hint}
    context = dict(context or {})
    context["read_only"] = True
    context["max_points"] = 0
    params = dict(_ctx_params(None, context))
    params["auto_checkin"] = False  # 命令只读检索，不顺带补签
    if not _api_key(params, context):
        return {"items": [], "error_code": "unauthorized",
                "error": KEY_HINT, "message": KEY_HINT, "summary": KEY_HINT}
    # TMDB、同名候选、翻页与重试共用整条命令的时间预算。
    deadline = time.time() + SEARCH_BUDGET
    cands = [] if raw else _tmdb_candidates(title)
    groups = _tmdb_ambiguous(title, cands)
    show_year = bool(groups or _tmdb_parse_args(title)[1])
    if groups:
        queries = [_tmdb_query(title, context.get("source_id") or "juying",
                               match=g) for g in groups]
    elif cands:
        queries = [_tmdb_query(title, context.get("source_id") or "juying",
                               match=cands[0])]
    else:
        queries = [_tmdb_query(title, context.get("source_id") or "juying",
                               match={})]
    # match={} 表示已查 TMDB 无命中，不再重复打接口、按片名直搜
    items, seen, first_err = [], set(), None
    has_next = False
    per = 20 // len(queries)
    offset = (page - 1) * per
    for pos, query in enumerate(queries):
        now = time.time()
        if now >= deadline:
            break
        context["_bot_deadline"] = now + (deadline - now) / (len(queries) - pos)
        # 多取 1 条探下一页：确有第 offset+per+1 条才提示翻页；
        # 第5页不再探（解析器不认第6页，探了也无法提示）
        probe = 1 if page < 5 else 0
        context["_bot_limit"] = offset + per + probe
        try:
            result = search_resources(query, params, context, keep_slug=True)
        except JuyingError as e:
            if first_err is None:
                first_err = e
            continue
        if isinstance(result, dict) and result.get("error_code"):
            if not items:
                return result
            continue
        entries = _bot_items(result, query, params, context, title,
                             offset + per + probe, grouped=show_year)
        seen_up_to = {(e.get("slug") or e.get("url"))
                      for e in entries[:offset + per]}
        if len(entries) > offset + per:
            probe = entries[offset + per]
            if (probe.get("slug") or probe.get("url")) not in seen_up_to \
                    and (probe.get("slug") or probe.get("url")) not in seen:
                has_next = True
        for entry in entries[offset:offset + per]:
            k = entry.get("slug") or entry.get("url")
            if k in seen:
                continue
            seen.add(k)
            items.append(entry)
    if items:
        # 同一影片多个选项指向相同详情页，避免本体按 URL 合并按钮。
        links = [it.get("url") for it in items]
        for it in items:
            link = it.get("url") or ""
            if link.startswith("https://jying.top/movie/") and links.count(link) > 1:
                it["url"] = link + "#" + hashlib.sha256(it["slug"].encode()).hexdigest()[:16]
        numbered, text = _bot_numbered(items[:20], title, "聚影",
                                       "juying", page,
                                       has_next=has_next, raw=raw)
        return {"items": numbered, "summary": text, "message": text}
    if first_err is not None:
        e = first_err
        code = str(e.code or "")
        if code in ("invalid_api_key", "api_key_disabled",
                    "HTTP_401", "HTTP_403"):
            msg = "聚影 API Key 无效或已停用，请在插件设置里更新 Key。"
            return {"items": [], "error_code": "unauthorized",
                    "error": msg, "message": msg, "summary": msg}
        if code in ("NETWORK", "business_error") or code.startswith("HTTP_5"):
            msg = "聚影暂时未能返回结果，请稍后重试，或用 /juying 原词 " + title[:50]
            return {"items": [], "error_code": "search_failed",
                    "error": msg, "message": msg, "summary": msg}
        if code in ("api_key_cooldown", "busy", "429", "rate_limited", "too_many_requests", "HTTP_429"):
            left = _cooldown_left(context, _api_key(params, context))
            msg = ("聚影正处于冷静期/限流保护，还需等待约 %s 分钟，"
                   "未发请求、未转存。" % max(1, (left + 59) // 60)
                   if left else
                   "聚影请求保护中（限流/间隔），本次未发请求、未转存，"
                   "稍后再试。")
            return {"items": [], "error_code": "rate_limited",
                    "retry_after": max(1, left) if left else 60,
                    "error": msg, "message": msg, "summary": msg}
        raise e
    return {"items": []}

def resolve_resource(item, action, context):
    """顶层同步 resolve（manifest media_sources resolve:true）。

    点选确认后解 slug 回查直链/离线条目（j1. 回查资源列表、j0./j2.
    本地还原，解不出回退条目自带直链）；聚影无积分解锁，
    points_spent 恒 0。磁力/电驴按离线协议交本体提交（provider 为
    离线目标，ED2K 落独立目标 115/光鸭），复制只回链接；分享回 share_url，
    光鸭裸链接+password 本体拼 code=。"""
    item = item or {}
    params = _ctx_params(None, context or {})
    url, slug_code = _decode_slug(item.get("slug"), params, context)
    if not url:
        url = str(item.get("url") or item.get("share_url")
                  or item.get("link") or "").strip()
    if not url or _host_of(url) in ("jying.top", "www.jying.top"):
        # 站内影片页仅用于展示，解析失败时不可把它当作网盘分享。
        if str(item.get("slug") or "").strip().startswith("j1."):
            _require_key(params, context)
        raise RuntimeError("资源链接缺失，重新检索再转存。")
    if MAGNET_RE.match(url) or ED2K_RE.match(url):
        targets = ("115", "guangya") if ED2K_RE.match(url) else ("115", "guangya", "123")
        provider = _canonical_provider(item.get("provider"))
        if provider not in targets:
            provider = _canonical_provider(item.get("target_provider"))
        if provider not in targets:
            provider = _offline_target(
                params, typ="ed2k" if ED2K_RE.match(url) else "magnet")
        kind = "ed2k" if ED2K_RE.match(url) else "magnet"
        return {"link_type": "offline", "provider": provider,
                "target_provider": provider, "resource_type": kind, "pan_type": kind,
                ("share_url" if action == "copy_link" else "link"): url, "points_spent": 0}
    # 分享回传规范 provider；光鸭裸链接+password，本体拼 code=
    provider = _share_provider(item, url)
    code = slug_code or str(item.get("password") or item.get("access_code")
                            or item.get("extraction_code")
                            or item.get("extract_code") or "").strip()
    url, code = _normalize_share(url, provider, code)
    out = {"share_url": url, "points_spent": 0}
    if provider:
        out["provider"] = provider
    if code:
        out["password"] = code
    return out


def handle_message(message, context):
    """机器人/频道转发聚影站内影片链接：只读识别公开资源，不执行写入。"""
    context = context or {}
    params = _ctx_params(None, context)
    links = (message or {}).get("links") or []
    if not links:
        return None
    link = str(links[0] or "")
    host = _host_of(link)
    if host not in ("jying.top", "www.jying.top"):
        return None
    m = MOVIE_ID_RE.search(link)
    if not m:
        return None
    key = _api_key(params, context)
    if not key:
        return {"claimed": True,
                "summary": "已识别聚影影片链接，未转存。" + KEY_HINT}
    deadline = time.time() + SEARCH_BUDGET
    if not (context or {}).get("read_only"):
        _maybe_checkin(params, context, deadline=deadline)
    try:
        resources = list(_fetch_resources(m.group(1), key, context=context,
                                          deadline=deadline))
    except JuyingError as e:
        return {"claimed": True,
                "summary": "已识别聚影影片链接，查询资源失败（%s），未转存。" % e}
    want = _canonical_provider((message or {}).get("provider"))
    chosen = None  # (rank, item, effective_provider) 分享优先于离线
    for r in resources:
        if not isinstance(r, dict):
            continue
        mapped = _map_resource(r, "", params, movie_id=m.group(1),
                               context=context, want_provider=want)
        if not mapped:
            continue
        item, provider = mapped
        effective = provider or item.get("target_provider") or ""
        if want and effective != want:
            continue
        if effective not in ("115", "guangya", "123"):
            continue
        rank = 0 if provider else 1
        if chosen is None or rank < chosen[0]:
            chosen = (rank, item, effective)
            if rank == 0:
                break
    if chosen is not None:
        _rank, item, provider = chosen
        if item.get("link_type") == "offline":
            # 磁力/ED2K 交本体离线提交到目标网盘，统一回执
            out = {"provider": provider, "link_type": "offline",
                   "link": item["url"], "share_url": item["url"],
                   "title": item["title"],
                   "resource_type": item.get("resource_type") or "",
                   "pan_type": item.get("pan_type") or "",
                   "target_provider": provider, "points_spent": 0}
        else:
            # 公开资源直接给出 provider + share_url，无需解锁；
            # 光鸭裸链接+password，本体拼 code=
            share_url, share_code = _normalize_share(
                item["url"], provider, item.get("password") or "")
            out = {"provider": provider, "share_url": share_url,
                   "points_spent": 0,
                   "title": item["title"],
                   "resource_type": item.get("resource_type") or provider,
                   "pan_type": item.get("pan_type") or provider,
                   "target_provider": provider}
            if share_code:
                out["password"] = share_code
        if item.get("size"):
            out["size"] = item["size"]
        if item.get("remark"):
            out["remark"] = item["remark"]
        for field in ("resolution", "source_tags", "release_group",
                      "subtitle_languages", "subtitle_types"):
            if item.get(field):
                out[field] = item[field]
        return {"claimed": True, "item": out}
    return {"claimed": True,
            "summary": "已识别聚影影片链接，没有符合已开启网盘设置的公开资源。"}


# ---------- 签到与通知 ----------

def _checkin_time(params):
    raw = str((params or {}).get("checkin_time") or "00:05").strip()
    m = re.match(r"^(\d{1,2}):(\d{2})$", raw)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return 0, 5
    return int(m.group(1)), int(m.group(2))


def _notify_text(stats, do_data=None, already=False, test=False):
    """样式对齐本体 Re0 签到通知；只写接口实际返回的字段，不编造账号/等级。"""
    stats = stats or {}
    do_data = do_data or {}
    lines = ["聚影签到成功: API Key 授权账号（每日签到）" if not test
             else "聚影签到通知测试: API Key 授权账号"]
    if test:
        resp = "今日%s签到" % ("已" if _truthy(stats.get("checked_today")) else "未")
    elif already:
        resp = "今日已签到"
    else:
        awarded = do_data.get("points_awarded")
        resp = ("签到成功，获得 %s 积分" % awarded
                if awarded is not None else (do_data.get("message") or "签到成功"))
    lines.append("响应: " + resp)
    days = do_data.get("my_total_days", stats.get("my_total_days"))
    if days is not None:
        lines.append("签到: 今日已签，累计 %s 天" % days)
    reward = stats.get("reward_points")
    if reward is not None:
        lines.append("奖励: 每次签到 %s 积分" % reward)
    reset = stats.get("next_reset_at")
    if reset:
        lines.append("重置: %s（%s）" % (reset, stats.get("timezone") or "Asia/Shanghai"))
    return "\n".join(lines)


def _send_notify(params, text, quick=False):
    """用本体已配置的 Telegram 通知机器人推送。返回说明，失败不抛错。"""
    if not _bool(params or {}, "notify_checkin", True):
        return "机器人通知已关闭。"
    ttd = str((params or {}).get("ttd_token") or "").strip()
    if not ttd:
        return "未填 OpenAPI 令牌，未发机器人通知（结果已记运行记录）。"
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:12366/api/notify-bots",
            headers={"Authorization": "Bearer " + ttd,
                     "X-Toolbox-Request": "1"})
        with urllib.request.urlopen(req, timeout=2 if quick else 10) as resp:
            cfg = json.loads(resp.read().decode("utf-8", "replace"))
        bots = cfg.get("bots") or []
        bot = next((b for b in bots if b.get("is_system")), bots[0] if bots else None)
        if not bot or not bot.get("bot_token") or not bot.get("admin_user_id"):
            return "本体未配置通知机器人，未发通知。"
        body = json.dumps({"chat_id": bot["admin_user_id"],
                           "text": text}).encode()
        req = urllib.request.Request(
            "https://api.telegram.org/bot%s/sendMessage" % bot["bot_token"],
            data=body, headers={"Content-Type": "application/json",
                                "User-Agent": UA}, method="POST")
        with urllib.request.urlopen(req, timeout=3 if quick else 15) as resp:
            ok = json.loads(resp.read().decode("utf-8", "replace")).get("ok")
        return "机器人通知已发送。" if ok else "机器人通知发送失败。"
    except Exception as e:
        # 不回显原始异常：Telegram 请求 URL 含 bot_token，避免写进返回结果与日志
        return "机器人通知发送失败：%s" % type(e).__name__


def _unwrap(response, what):
    """签到/状态响应解包：业务失败绝不误报成功，data 信封展开。"""
    if not isinstance(response, dict):
        raise JuyingError("business_error", "聚影%s响应格式异常。" % what)
    failure = _business_failure(response)
    if failure:
        raise JuyingError("business_error",
                          "聚影%s返回失败：%s" % (what, failure))
    data = response.get("data")
    if isinstance(data, dict):
        merged = {**response, **data}
        merged.pop("data", None)
        return merged
    return response


def _truthy(v):
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "on")
    return bool(v)


def _checkin(params, context, scheduled=False, quick=False,
             deadline=None):
    params = params or {}
    if scheduled and not _bool(params, "auto_checkin", True):
        return "自动签到已关闭，跳过。"
    if scheduled and not _api_key(params, context):
        return "跳过自动签到。" + KEY_HINT
    now = datetime.now(CST)
    today = now.strftime("%Y-%m-%d")
    state_path = _scoped_path(context, "checkin.json", params=params)
    state = _load_json(state_path, {})
    if not isinstance(state, dict):
        state = {}
    # 先读本地记录：今天已签直接跳过，不打接口（手动/定时一致）；
    # 有待补发通知时只补发一次（对齐栖影待补发账本）
    if state.get("last_date") == today:
        if state.get("notify_pending_date") == today and scheduled:
            note = _send_notify(
                params, _notify_text(
                    {"checked_today": True,
                     "my_total_days": state.get("total_days")},
                    already=True), quick=quick)
            if "已发送" in note or "已关闭" in note or "未填" in note \
                    or "未配置" in note:
                _update_json(state_path, {}, lambda st: {
                    **(st if isinstance(st, dict) else {}),
                    "notify_pending_date": "", "last_notified_date": today})
            return "聚影今日已签到（本地记录 %s），补发通知：%s" % (today, note)
        return "聚影今日已签到（本地记录 %s），跳过。" % today
    if scheduled:
        hh, mm = _checkin_time(params)
        if (now.hour, now.minute) < (hh, mm):
            return "未到签到时间 %02d:%02d，跳过。" % (hh, mm)
    key = _require_key(params, context)
    def _tmo(default):
        return max(0.1, min(default, deadline - time.time())) \
            if deadline else default
    try:
        stats = _unwrap(_api("GET", KEY_CHECKIN_STATS, key,
                             timeout=_tmo(3 if quick else 8),
                             context=context, deadline=deadline), "签到状态")
    except JuyingError as e:
        if e.code in ("invalid_api_key", "api_key_disabled", "HTTP_401", "HTTP_403"):
            raise RuntimeError("聚影 API Key 无效或已停用，请在插件设置里更新 Key。") from None
        raise
    if _truthy(stats.get("checked_today")):
        _save_json(state_path, {**state, "last_date": today,
                                "at": int(time.time()),
                                "total_days": stats.get("my_total_days")})
        msg = "聚影今日已签到，累计 %s 天。" % stats.get("my_total_days")
        if scheduled and state.get("notify_pending_date") == today:
            note = _send_notify(params, _notify_text(stats, already=True),
                                quick=quick)
            if "已发送" in note or "已关闭" in note or "未填" in note \
                    or "未配置" in note:
                _update_json(state_path, {}, lambda st: {
                    **(st if isinstance(st, dict) else {}),
                    "notify_pending_date": "", "last_notified_date": today})
            msg += " 补发通知：" + note
        return msg
    try:
        do_data = _unwrap(_api("POST", KEY_CHECKIN_DO, key, body={},
                               timeout=_tmo(4 if quick else 10),
                               context=context, deadline=deadline), "签到")
    except JuyingError as e:
        if (e.code in ("HTTP_400", "HTTP_409", "already_checked_in",
                       "already_checkin", "checked_in")
                and ("已签到" in str(e) or "already" in str(e).lower()
                     or "checked" in str(e.code))):
            _save_json(state_path, {**state, "last_date": today,
                                    "at": int(time.time()),
                                    "total_days": stats.get("my_total_days")})
            return "聚影今日已签到，跳过。"
        raise
    _save_json(state_path, {**state, "last_date": today,
                            "at": int(time.time()),
                            "notify_pending_date": today,
                            "total_days": do_data.get("my_total_days", stats.get("my_total_days"))})
    awarded = do_data.get("points_awarded")
    msg = "聚影签到成功，获得 %s 积分，累计 %s 天。" % (
        awarded, do_data.get("my_total_days", stats.get("my_total_days")))
    note = _send_notify(params, _notify_text(stats, do_data), quick=quick)
    if "已发送" in note or "已关闭" in note or "未填" in note \
            or "未配置" in note:
        _update_json(state_path, {}, lambda st: {
            **(st if isinstance(st, dict) else {}),
            "notify_pending_date": "", "last_notified_date": today})
    msg += " " + note
    return msg


def _remember_checkin_today(context, total_days=None, api_key=None,
                            params=None):
    """查到今日已签时同步本地记录，之后先读本地即可跳过。"""
    def _set(state):
        if not isinstance(state, dict):
            state = {}
        state["last_date"] = _today()
        if total_days is not None:
            state["total_days"] = total_days
        return state
    try:
        _update_json(_scoped_path(context, "checkin.json", api_key=api_key,
                              params=params), {}, _set)
    except OSError:
        pass


def _maybe_checkin(params, context, deadline=None):
    """补签兜底：心跳未跑时，到签到时间后检索/转发顺带自动补签。
    失败静默不挡主流程，
    30 分钟内不重试，冷静期内不发请求，并发入口靠本地记录抢占只签一次。"""
    try:
        params = _ctx_params(params, context)
        if not _bool(params, "auto_checkin", True):
            return
        now = datetime.now(CST)
        if (now.hour, now.minute) < _checkin_time(params):
            return
        if not _api_key(params, context):
            return
        if deadline and deadline - time.time() < 1.5:
            return  # 预算不够补签+检索时优先检索，下次入口再补
        cool = _load_json(_cooldown_path(context, _api_key(params, context)), {})
        if isinstance(cool, dict) and float(cool.get("until") or 0) > time.time():
            return
        today = now.strftime("%Y-%m-%d")
        claimed = []

        def _claim(state):
            if not isinstance(state, dict):
                state = {}
            if state.get("last_date") == today:
                return state
            try:
                last_attempt = float(state.get("last_attempt_at") or 0)
            except (TypeError, ValueError):
                last_attempt = 0
            if time.time() - last_attempt < 1800:
                return state
            state["last_attempt_at"] = int(time.time())
            claimed.append(True)
            return state

        _update_json(_scoped_path(context, "checkin.json", params=params), {}, _claim)
        if claimed:
            _checkin(params, context, scheduled=True, quick=True,
                     deadline=deadline)
    except Exception:
        pass


def _heartbeat(context):
    try:
        _save_json(_data_dir(context) / "heartbeat.json",
                   {"at": int(time.time())})
    except Exception:
        pass


def _reset_saved_action(context):
    """保存的运行动作永远纠正回定时签到，防心跳重复执行按钮动作。"""
    try:
        # strict：settings.json 损坏时不写回覆盖原字节，静默跳过纠正
        doc = _page_load_doc(context, strict=True)
        params = dict(doc.get("params") or {})
        if params.get("action") != "scheduled":
            params["action"] = "scheduled"
            doc["params"] = params
            path = _page_settings_path(context)
            tmp = path.with_suffix(".tmp.%s" % secrets.token_hex(4))
            tmp.write_text(json.dumps(doc, ensure_ascii=False),
                           encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
    except Exception:
        pass


def _notify_test(params, context):
    key = _require_key(params, context)
    stats = _unwrap(_api("GET", KEY_CHECKIN_STATS, key, timeout=10,
                         context=context), "签到状态")
    text = _notify_text(stats, test=True)
    return "通知测试：" + _send_notify(params, text) + "\n" + text


# ---------- 插件页运行入口 ----------

def run(params, context):
    params = params or {}
    action = params.get("action") or "scheduled"  # 心跳无 action 按定时签到
    tone = "success"
    try:
        if action == "checkin":
            msg = _checkin(params, context, scheduled=False)
        elif action == "scheduled":
            _heartbeat(context)
            msg = _checkin(params, context, scheduled=True)
        elif action == "notify_test":
            msg = _notify_test(params, context)
        elif action == "test":
            key = _require_key(params, context)
            stats = _unwrap(_api("GET", KEY_CHECKIN_STATS, key, timeout=10,
                                 context=context), "签到状态")
            if _truthy(stats.get("checked_today")):
                _remember_checkin_today(context, stats.get("my_total_days"),
                                        params=params)
            msg = ("连接正常：聚影今日%s签到，累计 %s 天，每次签到奖励 %s 积分，"
                   "全站累计签到 %s 人、今日 %s 次，下次重置 %s（%s）。" % (
                       "已" if _truthy(stats.get("checked_today")) else "未",
                       stats.get("my_total_days"), stats.get("reward_points"),
                       stats.get("total_checkin_users"), stats.get("today_checkin_count"),
                       stats.get("next_reset_at"),
                       stats.get("timezone") or "Asia/Shanghai"))
    except (JuyingError, RuntimeError) as e:
        msg = str(e)
        tone = "warning"
    if action not in ("checkin", "scheduled", "notify_test", "test"):
        msg = "未知运行动作：%s" % action
        tone = "warning"
    if action != "scheduled":
        _reset_saved_action(context)
    return {"message": msg,
            "ui": [{"type": "alert", "text": msg, "style": {"tone": tone}}]}


# ---------- 侧边栏设置页（影视发现，与插件表单同一份 settings.json） ----------
_PAGE_FIELDS = [
    ('action', 'select', 'scheduled', ['test', 'checkin', 'scheduled', 'notify_test']),
    ('api_key', 'secret', '', None),
    ('enable_115', 'boolean', True, None),
    ('enable_guangya', 'boolean', True, None),
    ('enable_123', 'boolean', True, None),
    ('enable_magnet', 'boolean', True, None),
    ('enable_ed2k', 'boolean', True, None),
    ('ed2k_target', 'select', '115', ['115', 'guangya', '123']),
    ('ed2k_offline_target', 'select', '115', ['115', 'guangya']),
    ('auto_checkin', 'boolean', True, None),
    ('checkin_time', 'text', '00:05', None),
    ('notify_checkin', 'boolean', True, None),
    ('ttd_token', 'secret', '', None),
]


def _page_settings_path(context):
    return Path((context or {}).get("data_dir") or ".").parent / "settings.json"


def _page_load_doc(context, strict=False):
    """读 settings.json：utf-8-sig 兼容 BOM。仅文件不存在返回空
    （保存时初始化）；截断/损坏/格式不对 strict 时抛错禁止写回覆盖
    原字节（无旧参数时整份覆盖会丢残存的 Key/令牌），非 strict
    返回空供只读状态页展示（原文件不动）。"""
    try:
        doc = json.loads(_page_settings_path(context).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except Exception as e:
        if strict:
            raise ValueError(
                "设置文件读取失败或已损坏（%s），已保留原文件不覆盖；"
                "请修复或删除 settings.json 后再保存。" % e)
        return {}
    if not isinstance(doc, dict) or (
            "params" in doc and not isinstance(doc["params"], dict)):
        if strict:
            raise ValueError(
                "设置文件格式损坏，已保留原文件不覆盖；"
                "请修复或删除 settings.json 后再保存。")
        return {}
    return doc


def _page_settings_error(context):
    """只读探测设置文件是否损坏，返回提示或空串（不写回）。"""
    try:
        _page_load_doc(context, strict=True)
        return ""
    except Exception as e:
        return str(e)


def _page_params(context):
    saved = _page_load_doc(context).get("params")
    params = dict(saved) if isinstance(saved, dict) else {}
    for k, v in ((context or {}).get("params") or {}).items():
        params.setdefault(k, v)
    return params


def _page_public(params):
    values, saved = {}, {}
    for name, kind, default, _extra in _PAGE_FIELDS:
        if kind == "secret":
            saved[name] = bool(str(params.get(name) or "").strip())
        elif name == "ed2k_offline_target":
            # 旧设置无独立 ED2K 目标：侧栏显示继承值（原共用目标
            # 115/光鸭照旧、123 显示 115），保存即写明，不悄悄改向
            values[name] = _ed2k_target(params)
        elif name in ("enable_magnet", "enable_ed2k"):
            # 旧设置只有合一开关 enable_magnet：侧栏 ED2K 跟随它，
            # 不按新开关默认值显示开、保存时把关掉的 ED2K 写回开
            values[name] = _offline_enabled(params, name[len("enable_"):])
        elif kind == "boolean" and name.startswith("enable_"):
            values[name] = _bool(params, name, default)
        else:
            v = params.get(name)
            values[name] = default if v is None else v
    return values, saved


def _enabled_sources(params):
    """当前开启的来源文案，按开关动态生成，不写死来源清单。"""
    labels = [("enable_115", "115"), ("enable_guangya", "光鸭"),
              ("enable_123", "123"),
              ("enable_magnet", "磁力"), ("enable_ed2k", "ED2K")]
    # 离线开关走 _offline_enabled：旧设置无 enable_ed2k 时跟随合一开关
    on = [label for name, label in labels
          if (_offline_enabled(params, name[len("enable_"):])
              if name in ("enable_magnet", "enable_ed2k")
              else _bool(params, name, True))]
    if not on:
        return "未开启任何来源，在下方设置里打开"
    text = "、".join(on)
    if _offline_enabled(params, "magnet") or _offline_enabled(params, "ed2k"):
        text += "（%s）" % _offline_target_text(params)
    return text



def _page_kpis(params, context):
    """侧栏四 KPI（学栖影布局，数据全读本地真实状态不编造）。"""
    state = _load_json(_scoped_path(context, "checkin.json", params=params), {})
    if not isinstance(state, dict):
        state = {}
    today = datetime.now(CST).strftime("%Y-%m-%d")
    done = state.get("last_date") == today
    days = state.get("total_days")
    hb = _load_json(_data_dir(context) / "heartbeat.json", {})
    at = hb.get("at") if isinstance(hb, dict) else None
    if at and time.time() - at < 660:
        hb_value, hb_sub, hb_cls = "正常", "%d 分钟前跑过" % max(0, int((time.time() - at) // 60)), "ok"
    elif at:
        hb_value, hb_sub, hb_cls = "异常", "%d 分钟没跑" % int((time.time() - at) // 60), "warn"
    else:
        hb_value, hb_sub, hb_cls = "待运行", "启用后等一个心跳周期", "warn"
    labels = [("enable_115", "115"), ("enable_guangya", "光鸭"),
              ("enable_123", "123"), ("enable_magnet", "磁力"),
              ("enable_ed2k", "ED2K")]
    on = [label for name, label in labels
          if (_offline_enabled(params, name[len("enable_"):])
              if name in ("enable_magnet", "enable_ed2k")
              else _bool(params, name, True))]
    target = _offline_target_text(params)
    key_saved = bool(str(params.get("api_key") or "").strip())
    return [
        {"label": "今日签到", "value": "已签" if done else "未签",
         "sub": ("累计 %s 天" % days) if days is not None else "本地记录",
         "cls": "ok" if done else "warn"},
        {"label": "API Key", "value": "已保存" if key_saved else "未填",
         "sub": "个人 Key" if key_saved else "实用工具填写", "cls": "ok" if key_saved else "warn"},
        {"label": "资源来源", "value": "%d/5" % len(on),
         "sub": target if (on and target) else "未开启来源", "cls": "ok" if on else "warn"},
        {"label": "心跳", "value": hb_value, "sub": hb_sub, "cls": hb_cls},
    ]


def _page_status_rows(params, ms=None):
    """侧栏状态绿点行（对齐栖影）：只回布尔/文案，不回显 Key/令牌。"""
    key_ok = bool(str(params.get("api_key") or "").strip())
    token_ok = bool(str(params.get("ttd_token") or "").strip())
    notify = _bool(params, "notify_checkin", True)
    return [
        {"label": "聚影 API Key",
         "value": "已保存" if key_ok else "未填，去实用工具填写",
         "ok": key_ok},
        {"label": "OpenAPI 令牌",
         "value": "已保存（仅签到通知用）" if token_ok else "未填（不发机器人通知）",
         "ok": token_ok},
        {"label": "签到通知", "value": "开" if notify else "关", "ok": notify},
        {"label": "机器人 /juying",
         "value": ("开" if ms["bot"] else "关，在下方设置打开") if ms and ms.get("available")
                  else "未知（需 OpenAPI 令牌）",
         "ok": bool(ms and ms.get("available") and ms["bot"])},
        {"label": "频道监控",
         "value": ("开" if ms["channel"] else "关") if ms and ms.get("available")
                  else "未知（需 OpenAPI 令牌）",
         "ok": bool(ms and ms.get("available") and ms["channel"])},
    ]


def _page_status(params, context):
    lines = []
    # Key/令牌只在实用工具填，侧栏只显性标注已保存/未填，不回显不造假掩码
    lines.append("API Key：" + ("已保存 ✓" if str(params.get("api_key") or "").strip()
                                 else "未填，去实用工具填写并保存"))
    left = _cooldown_left(context, _api_key(params, context)) \
        if _api_key(params, context) else 0
    if left:
        lines.append("冷静期：还需等待约 %s 分钟，期间不发请求。"
                     % max(1, (left + 59) // 60))
    lines.append("OpenAPI 令牌：" + ("已保存（仅签到通知用）" if str(params.get("ttd_token") or "").strip()
                                  else "未填（不发机器人通知）"))
    lines.append("签到通知：" + ("开" if _bool(params, "notify_checkin", True) else "关"))
    lines.append("当前来源：" + _enabled_sources(params))
    state = _load_json(_scoped_path(context, "checkin.json", params=params), {})
    today = datetime.now(CST).strftime("%Y-%m-%d")
    done = isinstance(state, dict) and state.get("last_date") == today
    days = state.get("total_days") if isinstance(state, dict) else None
    lines.append("今日签到：" + ("已签" if done else "未签（本地记录）")
                 + ("，累计 %s 天" % days if days is not None else ""))
    act_ok = params.get("action") in (None, "scheduled")
    lines.append("定时自检 ①运行动作：" + ("定时签到 ✓" if act_ok
                                          else "已自动纠正为定时签到 ✓"))
    lines.append("定时自检 ②自动签到：" + ("开 ✓（%s）" % (params.get("checkin_time") or "00:05")
                                          if params.get("auto_checkin", True)
                                          else "关 ✗ 在下方设置里打开保存"))
    hb = _load_json(_data_dir(context) / "heartbeat.json", {})
    at = hb.get("at") if isinstance(hb, dict) else None
    if at and time.time() - at < 660:
        lines.append("定时自检 ③自动心跳：正常 ✓（%d 分钟前跑过）"
                     % max(0, int((time.time() - at) // 60)))
    elif at:
        lines.append("定时自检 ③自动心跳：%d 分钟没跑 ✗ 确认插件已启用"
                     % int((time.time() - at) // 60))
    else:
        lines.append("定时自检 ③自动心跳：还没跑，启用插件后等一个心跳周期复看")
    return lines


# ---------- 机器人/频道开关（本体站点设置，侧栏读写同步） ----------
_MSG_FIELDS = ("msg_bot", "msg_channel", "msg_max_points", "msg_daily_points")
_MSG_CACHE = {}  # token 哈希 -> (时间, 结果)，5 秒内复用防侧栏多次读本体


def _message_settings(params):
    """读本体站点消息开关。需 OpenAPI 令牌；读不到回 available=False，
    前端禁用该组字段，保存其他设置绝不误关机器人。"""
    token = str((params or {}).get("ttd_token") or "").strip()
    if not token:
        return {"available": False,
                "error": "未填 OpenAPI 令牌，机器人/频道开关去「我的插件」开，或填令牌后在此改。"}
    cache_key = hashlib.sha256(token.encode()).hexdigest()
    hit = _MSG_CACHE.get(cache_key)
    if hit and time.time() - hit[0] < 5:
        return dict(hit[1])
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:12366/api/media/resources/plugins",
            headers={"Authorization": "Bearer " + token,
                     "X-Toolbox-Request": "1"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            doc = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"available": False,
                "error": "读不到本体站点开关（%s），未改动；可去「我的插件」开。"
                         % type(e).__name__}
    data = doc.get("data") if isinstance(doc, dict) else None
    sources = []
    if isinstance(data, dict):
        sources = data.get("sources") or []
    elif isinstance(data, list):
        sources = data
    if not sources and isinstance(doc, dict):
        sources = doc.get("sources") or []
    src = None
    for s in sources if isinstance(sources, list) else []:
        if not isinstance(s, dict):
            continue
        if s.get("key") == "plugin:ttd-juying:juying" or (
                s.get("plugin_id") == "ttd-juying"
                and s.get("source_id", s.get("id")) == "juying"):
            src = s
            break
    if src is None:
        result = {"available": False,
                  "error": "本体未找到本站点开关，未改动；可去「我的插件」开。"}
        _MSG_CACHE[cache_key] = (time.time(), result)
        return dict(result)
    msg = src.get("messages") if isinstance(src.get("messages"), dict) else src

    def _int(*keys, default=0):
        for k in keys:
            try:
                return int(msg.get(k))
            except (TypeError, ValueError):
                continue
        return default

    result = {"available": True, "bot": bool(msg.get("bot")),
            "channel": bool(msg.get("channel")),
            "max_points": _int("max_points", "single", default=0),
            "daily_points": _int("daily_points", "daily", default=0)}
    _MSG_CACHE[cache_key] = (time.time(), result)
    return dict(result)


def _message_values(ms):
    if ms and ms.get("available"):
        return {"msg_bot": ms["bot"], "msg_channel": ms["channel"],
                "msg_max_points": ms["max_points"],
                "msg_daily_points": ms["daily_points"]}
    return {"msg_bot": False, "msg_channel": False,
            "msg_max_points": 0, "msg_daily_points": 0}


def _sync_message_settings(params, payload):
    """侧栏保存时把机器人/频道开关 PATCH 回本体。payload 无该组字段
    （前端读不到时不带）直接跳过；与本体现值相同不发请求。"""
    if not any(k in (payload or {}) for k in _MSG_FIELDS):
        return ""
    cur = _message_settings(params)
    if not cur.get("available"):
        return "机器人/频道开关未同步：" + cur.get("error", "")
    def _num(name, cur_v):
        v = payload.get(name, cur_v)
        if isinstance(v, bool):
            raise ValueError("积分上限填非负整数。")
        try:
            v = int(float(v))
        except (TypeError, ValueError):
            raise ValueError("积分上限填非负整数。")
        if v < 0 or v > 100000:
            raise ValueError("积分上限填 0–100000 的整数。")
        return v
    desired = {"bot": bool(payload.get("msg_bot", cur["bot"])),
               "channel": bool(payload.get("msg_channel", cur["channel"])),
               "max_points": _num("msg_max_points", cur["max_points"]),
               "daily_points": _num("msg_daily_points", cur["daily_points"])}
    if desired == {k: cur[k] for k in desired}:
        return ""
    token = str((params or {}).get("ttd_token") or "").strip()
    body = json.dumps({"messages": desired}).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:12366/api/toolbox/plugins/ttd-juying/media-sources/juying",
        data=body, method="PATCH",
        headers={"Authorization": "Bearer " + token,
                 "Content-Type": "application/json",
                 "X-Toolbox-Request": "1"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read()
    except Exception as e:
        raise ValueError("机器人/频道开关同步本体失败（%s），设置未保存；"
                         "可去「我的插件」开。" % type(e).__name__)
    _MSG_CACHE.clear()
    return "机器人 /juying %s、频道监控 %s，已同步本体。" % (
        "开" if desired["bot"] else "关",
        "开" if desired["channel"] else "关")


def _page_get(context):
    params = _page_params(context)
    values, saved = _page_public(params)
    ms = _message_settings(params)
    values.update(_message_values(ms))
    status = _page_status(params, context)
    if _page_settings_error(context):
        status = ["设置文件损坏：原文件已保留未覆盖，请修复或删除 "
                  "settings.json 后再保存。"] + status
    return {"values": values, "secret_saved": saved, "status": status,
            "status_rows": _page_status_rows(params, ms),
            "message_settings": ms,
            "kpis": _page_kpis(params, context)}


def _page_save(payload, context):
    payload = payload or {}
    doc = _page_load_doc(context, strict=True)  # 损坏时拒绝覆盖原文件
    new = dict(doc.get("params") or {})
    for k, v in ((context or {}).get("params") or {}).items():
        new.setdefault(k, v)
    for name, kind, default, extra in _PAGE_FIELDS:
        if name not in payload:
            continue
        v = payload[name]
        if kind == "secret":
            # Key/令牌只在实用工具改，侧栏带了也忽略、不覆盖已存值
            pass
        elif kind == "boolean":
            if isinstance(v, str):
                v = v.strip().lower() in ("true", "1", "yes", "on")
            new[name] = bool(v)
        elif kind == "select":
            if v not in extra:
                raise ValueError("%s 取值无效。" % name)
            new[name] = v
        else:
            v = str(v or "").strip()
            if name == "checkin_time" and not re.match(
                    r"^([01]?\d|2[0-3]):[0-5]\d$", v):
                raise ValueError("签到时间填 HH:MM，如 00:05。")
            new[name] = v
    new["action"] = "scheduled"
    sync_msg = _sync_message_settings(new, payload)
    doc["params"] = new
    doc["saved_at"] = int(time.time())
    path = _page_settings_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.%s" % secrets.token_hex(4))
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    values, saved = _page_public(new)
    ms = _message_settings(new)
    values.update(_message_values(ms))
    return {"message": "设置已保存" + (sync_msg or ""), "values": values,
            "secret_saved": saved,
            "status": _page_status(new, context),
            "status_rows": _page_status_rows(new, ms),
            "message_settings": ms,
            "kpis": _page_kpis(new, context)}


def handle_page_action(action, payload, context):
    payload = payload or {}
    if action == "get_settings":
        return _page_get(context)
    if action == "save_settings":
        return _page_save(payload, context)
    params = _page_params(context)
    if action == "test":
        key = _require_key(params, context)
        stats = _unwrap(_api("GET", KEY_CHECKIN_STATS, key, timeout=10,
                             context=context), "签到状态")
        if _truthy(stats.get("checked_today")):
            _remember_checkin_today(context, stats.get("my_total_days"),
                                        params=params)
        return {"message": "连接正常：聚影今日%s签到，累计 %s 天，每次签到奖励 %s 积分。"
                % ("已" if _truthy(stats.get("checked_today")) else "未",
                   stats.get("my_total_days"), stats.get("reward_points")),
                "status": _page_status(params, context),
                "status_rows": _page_status_rows(params),
                "kpis": _page_kpis(params, context)}
    if action == "checkin":
        return {"message": _checkin(params, context, scheduled=False),
                "status": _page_status(params, context),
                "status_rows": _page_status_rows(params),
                "kpis": _page_kpis(params, context)}
    if action == "notify_test":
        return {"message": _notify_test(params, context)}
    raise ValueError("未知页面动作：%s" % action)
