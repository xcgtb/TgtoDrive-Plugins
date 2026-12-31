"""栖影资源检索转存与每日自动签到。"""
import base64
import concurrent.futures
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
from pathlib import Path

# CLIENT_ID 是公开标识，打包时由构建脚本注入；源码仓库里保持占位。
# 真实密钥只存中转服务端，插件不持有、不注入，请求不再带密钥头。
CLIENT_ID = "__HDHAVEN_CLIENT_ID__"

# 中转域名暂定，改域名只改这一处；API/TOKEN_URL 由它派生。
# 授权页仍走原站，用户在原站登录授权。
RELAY_BASE = "https://relay.xclogc.top"
API = RELAY_BASE + "/api/openapi/v1"
TOKEN_URL = RELAY_BASE + "/api/openapi/oauth/token"
AUTHORIZE_URL = "https://hdhaven.com/oauth/authorize"
SCOPES = "account:read checkin:write resources:read resources:unlock"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
PAN_OK = {"115", "光鸭", "guangya", "ed2k", "magnet"}
PAN_QUERY = {"115": "115", "guangya": "光鸭", "ed2k": "ed2k",
             "magnet": "magnet"}
PAN_PROVIDER = {"115": "115", "光鸭": "guangya", "guangya": "guangya"}
PAN_ALIASES = {"115": "115", "115网盘": "115", "115pan": "115",
               "光鸭": "guangya", "光鸭网盘": "guangya", "guangya": "guangya",
               "guangyapan": "guangya", "gy": "guangya",
               "ed2k": "ed2k", "电驴": "ed2k",
               "magnet": "magnet", "磁力": "magnet", "磁力链接": "magnet"}
PAN_LABEL = {"115": "115", "guangya": "光鸭", "ed2k": "ED2K",
             "magnet": "磁力"}


def _canonical_pan(pan):
    """网盘/离线类型统一内部标识：光鸭/guangya/GuangYa/光鸭网盘 同一网盘，
    ED2K/Magnet 大小写与中文别名同理；未知值原样（小写）返回。"""
    v = re.sub(r"\s+", "", str(pan or "").strip()).lower()
    return PAN_ALIASES.get(v, v)
# ED2K/磁力不是网盘分享：v8.10.38 起 resolve 解锁后返回
# link_type="offline"+provider+link，由本体提交离线到目标网盘并统一回执
# （磁力支持 115/123/光鸭，ED2K 仅 115/光鸭；复制返回 share_url+
# link_type="offline"）。报价条目 provider 填离线目标网盘，resolve
# 返回的 provider 必须与报价一致。插件不再自调离线 API、不自发回执，
# 离线不再需要 TTD OpenAPI 令牌（令牌仅签到通知/旧队列排空用）。
ED2K_TARGETS = ("115", "guangya")
OFFLINE_PANS = ("ed2k", "magnet")
OFFLINE_LABEL = {"ed2k": "ED2K", "magnet": "磁力"}


def _offline_enabled(params, pan):
    return bool((params or {}).get("enable_" + pan, True))


def _any_offline_enabled(params):
    return any(_offline_enabled(params, pan) for pan in OFFLINE_PANS)


def _offline_kind(url):
    url = str(url or "")
    if url.startswith("ed2k://"):
        return "ed2k"
    if url.startswith("magnet:"):
        return "magnet"
    return ""


def _ed2k_target(params, override=None):
    if override in ED2K_TARGETS:
        return override
    t = str((params or {}).get("ed2k_target") or "115").strip()
    return t if t in ED2K_TARGETS else "115"
UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
CST = timezone(timedelta(hours=8))


class HavenError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _request(method, url, token=None, body=None, timeout=10):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {}
        # OAuth 令牌接口用标准 error/error_description，非 code/message；
        # 不解析会被吞成 HTTP_400，页面只剩通用「站点拒绝换取令牌」。
        code = (payload.get("code") or payload.get("error")
                or ("HTTP_%s" % e.code))
        msg = (payload.get("message") or payload.get("error_description")
               or payload.get("error") or raw[:200] or ("HTTP %s" % e.code))
        raise HavenError(code, "栖影接口错误 %s：%s" % (code, msg)) from None
    except Exception as e:
        raise HavenError("NETWORK", "连不上栖影：%s" % e) from None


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
    """同机多入口（频道/转发/探索/心跳）并发写同一 JSON 时串行化，
    防读-改-写丢更新。锁文件与目标同目录。"""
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
    """锁内读-改-写：fn(旧值) 返回新值，返回新值。"""
    with _file_lock(path):
        new = fn(_load_json(path, default))
        _save_json(path, new)
        return new


def _token(params, context):
    t = ((params or {}).get("user_token") or "").strip()
    if t:
        return t
    saved = _load_json(_data_dir(context) / "token.json", {})
    return (saved.get("access_token") or "").strip()


def _ctx_params(params, context):
    """扩展回调（resolve/消息/OAuth）的已保存设置在 context['params']。"""
    if params:
        return params
    return (context or {}).get("params") or {}


def _account_scope(token=None, params=None, context=None):
    """账号隔离标识：有效 Token 的哈希（不写明文令牌到文件名/日志）。

    换账号即换 scope，旧账号的解锁/搜索/详情/签到/额度/旧队列状态
    不会被新账号复用；同一 Token 切回仍读自己的状态。重新授权拿到
    新 Token 时旧缓存不复用（归属无法确认，宁可重新查）。"""
    if token is None:
        token = _token(_ctx_params(params, context), context)
    token = str(token or "").strip()
    if not token:
        return "anon"
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _scoped_path(context, name, token=None, params=None):
    """按账号隔离的状态文件路径，如 unlocked.<scope>.json。

    旧版无 scope 的同名文件归属不明，一律不复用。"""
    stem, _, ext = name.rpartition(".")
    return _data_dir(context) / ("%s.%s.%s" % (
        stem, _account_scope(token, params, context), ext))


def _require_token(params, context):
    t = _token(_ctx_params(params, context), context)
    if not t:
        raise RuntimeError(
            "栖影未授权：去基础配置点栖影「登录/授权」（四项全勾）。")
    return t


def _api(method, path, token, body=None, timeout=10, context=None):
    # 计额度接口（资源检索/详情/解锁）每次调用本地计数，供账号卡显示
    # 今日用量；/me、签到不计额度不计数。计数失败不挡接口调用。
    if context is not None and _is_counted_path(path):
        _count_quota_use(context, token)
    payload = _request(method, API + path, token=token, body=body, timeout=timeout)
    return payload.get("data", payload)


# ---------- 每日调用额度（DAILY_QUOTA_EXCEEDED）----------
# 口径：账号每日调用上限按等级（/me 的 api_daily_limit，如观影爱好者 300）；
# 签到与查账户（/me）不计日额度，其余计入：资源检索、资源详情、解锁等。
# 每分钟另有 60 次、解锁每分钟 10 次限流。额度北京时间零点重置。
# 一旦撞到日额度，当天熔断：不再发计额度请求（检索走缓存）。
# v8.10.38 起额度拒绝返回 error_code="quota_exceeded"+retry_after，
# 机器人/频道由本体存本地队列、重置后按当前授权/目录/限额自动重试一次；
# 插件不再自排队（仅排空 v0.6.1 以前存量队列，见 _retry_pending）。
# 已扣费或扣费不明绝不返回额度拒绝触发自动重试：本插件额度拒绝只发生在
# 检索/详情/解锁接口明确报 DAILY_QUOTA_EXCEEDED（未扣分）或本地熔断未发请求时。

QUOTA_MSG = "栖影今日额度用完，零点重置"


def _today():
    return datetime.now(CST).strftime("%Y-%m-%d")


def _is_quota_err(e):
    return isinstance(e, HavenError) and (
        e.code == "DAILY_QUOTA_EXCEEDED" or "DAILY_QUOTA" in str(e))


def _quota_state(context, token=None):
    return _load_json(_scoped_path(context, "quota.json", token=token), {})


def _quota_exceeded_today(context, token=None):
    return _quota_state(context, token).get("date") == _today()


def _mark_quota(context, token=None):
    try:
        _save_json(_scoped_path(context, "quota.json", token=token),
                   {"date": _today(), "at": int(time.time())})
    except OSError:
        pass
    # 服务端已报额度满：本地计数若因他处调用少计，补到已知上限，
    # 账号卡显示 已用/上限 不自相矛盾（上限未知则不动计数）。
    def _bump(state):
        if not isinstance(state, dict) or state.get("date") != _today():
            state = {"date": _today(), "count": 0,
                     "limit": (state or {}).get("limit")
                     if isinstance(state, dict) else None}
        if state.get("limit"):
            state["count"] = max(int(state.get("count") or 0),
                                  int(state["limit"]))
        return state
    try:
        _update_json(_scoped_path(context, "quota_usage.json", token=token), {}, _bump)
    except OSError:
        pass


def _is_counted_path(path):
    """计日额度的接口：资源检索/详情/解锁（/me、签到不计）。"""
    p = str(path or "")
    return p == "/resources" or p.startswith("/resources?") \
        or p.startswith("/resources/")


def _quota_usage_state(context, token=None):
    state = _load_json(_scoped_path(context, "quota_usage.json", token=token), {})
    if not isinstance(state, dict):
        state = {}
    if state.get("date") != _today():
        # 按日重置计数；上限是等级属性，跨日保留作兜底显示
        return {"date": _today(), "count": 0, "limit": state.get("limit")}
    return state


def _count_quota_use(context, token=None):
    def _inc(state):
        if not isinstance(state, dict) or state.get("date") != _today():
            state = {"date": _today(), "count": 0,
                     "limit": (state or {}).get("limit")
                     if isinstance(state, dict) else None}
        state["count"] = int(state.get("count") or 0) + 1
        return state
    try:
        _update_json(_scoped_path(context, "quota_usage.json", token=token), {}, _inc)
    except OSError:
        pass


def _remember_quota_limit(context, limit, token=None):
    """把 /me 返回的 api_daily_limit 存本地，账号卡用量显示用。"""
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        return
    if limit <= 0:
        return
    if _quota_usage_state(context, token).get("limit") == limit:
        return

    def _set(state):
        if not isinstance(state, dict) or state.get("date") != _today():
            state = {"date": _today(), "count": 0}
        state["limit"] = limit
        return state
    try:
        _update_json(_scoped_path(context, "quota_usage.json", token=token), {}, _set)
    except OSError:
        pass


def _quota_usage(context, limit=None, token=None):
    """(今日已用, 上限或 None)：上限优先用接口返回值，缺失用本地存的。"""
    state = _quota_usage_state(context, token)
    used = int(state.get("count") or 0)
    if limit is None:
        limit = state.get("limit")
    try:
        limit = int(limit) if limit is not None else None
    except (TypeError, ValueError):
        limit = None
    if limit is not None and limit <= 0:
        limit = None
    return used, limit


def _quota_usage_text(context, limit=None, token=None):
    used, limit = _quota_usage(context, limit, token)
    if limit is not None:
        return "今日额度 %s/%s" % (used, limit)
    return "今日额度已用 %s" % used


def _retry_after_seconds():
    """距北京时间次日零点（额度重置）的秒数，钳在协议 1–86400。"""
    now = datetime.now(CST)
    nxt = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return max(1, min(86400, int((nxt - now).total_seconds()) or 1))


def _quota_errors():
    return [{"source": "hdhaven", "code": "quota_exceeded",
             "error_code": "quota_exceeded",
             "retry_after": _retry_after_seconds(),
             "error": QUOTA_MSG, "message": QUOTA_MSG}]


def _quota_search_result():
    """检索撞额度（明确未扣分）：按 v8.10.38 返回 error_code=
    quota_exceeded+retry_after，本体把错误放进 data.errors；
    附明确文案供手动检索界面显示，不附链接/余额/原始异常。"""
    return {"items": [], "error_code": "quota_exceeded",
            "retry_after": _retry_after_seconds(),
            "error": QUOTA_MSG, "message": QUOTA_MSG,
            "summary": QUOTA_MSG, "errors": _quota_errors()}


def _quota_resolve_result():
    """详情/解锁撞额度（明确未扣分）：error_code=quota_exceeded+
    retry_after，确认解锁接口由本体转 HTTP 429+Retry-After。"""
    return {"error_code": "quota_exceeded",
            "retry_after": _retry_after_seconds(),
            "error": QUOTA_MSG, "message": QUOTA_MSG,
            "summary": QUOTA_MSG, "errors": _quota_errors(),
            "points_spent": 0}


def _quota_message_result():
    """机器人/频道撞额度（明确未扣分）：只回 error_code+retry_after，
    本体存本地队列、重置后自动重试一次，回执以本体实际排队结果为准；
    不带 summary，避免短路成本体只回执不排队。插件不再自排队。"""
    return {"claimed": True, "error_code": "quota_exceeded",
            "retry_after": _retry_after_seconds()}


def _retry_pending(params, context, budget=45):
    """仅排空 v0.6.1 以前插件自排队的存量队列（v0.7.0 起新额度拒绝
    交本体排队，插件不再入队）。存量消息从未交给本体，零点后重新投递
    本体消息接口按机器人限额处理，投完队列自然清空、不与本体队列重复；
    message_id 带队列 key+日期，本体消息去重兜底。无存量直接返回，
    不依赖令牌；有存量才需 TTD OpenAPI 令牌投递。
    """
    acct_token = _token(params, context)
    path = _scoped_path(context, "pending_queue.json", token=acct_token)
    queue = _load_json(path, [])
    if not isinstance(queue, list) or not queue:
        return ""
    if _quota_exceeded_today(context, acct_token):
        return ""
    # 防重入：投递会触发 handle_message，10 分钟内只跑一轮重试
    guard = _scoped_path(context, "retry_state.json", token=acct_token)
    if time.time() - int(_load_json(guard, {}).get("at") or 0) < 600:
        return ""
    ttd = ((params or {}).get("ttd_token") or "").strip()
    if not ttd:
        return "旧版排队 %d 条待重试，未填 TTD 令牌。" % len(queue)
    try:
        _save_json(guard, {"at": int(time.time())})
    except OSError:
        pass
    cutoff = int(time.time()) - 3 * 86400
    expired = [q for q in queue if int(q.get("at") or 0) < cutoff]
    queue = [q for q in queue if int(q.get("at") or 0) >= cutoff]
    # 只在定时动作排空：尝试次数与总时长双限，单次投递短超时，
    # 一直失败也不会拖住搜索/签到（搜索路径不再调用本函数）。
    done, remain, attempts = 0, [], 0
    deadline = time.time() + max(0, budget)
    for idx, q in enumerate(queue):
        if q.get("queued_date", "") >= _today():
            remain.append(q)
            continue
        if attempts >= 20 or time.time() >= deadline:
            remain.extend(queue[idx:])
            break
        attempts += 1
        text = q.get("text") or ""
        for link in q.get("links") or []:
            if link not in text:
                text = (text + "\n" + link).strip()
        body = json.dumps({"text": text, "confirmed": True,
                           "message_id": "hdhaven-retry-%s-%s" % (
                               q.get("key"), _today())}).encode()
        req = urllib.request.Request(
            "http://127.0.0.1:12366/api/media/plugins/messages", data=body,
            headers={"Authorization": "Bearer " + ttd,
                     "Content-Type": "application/json",
                     "X-Toolbox-Request": "1"}, method="POST")
        try:
            with urllib.request.urlopen(
                    req, timeout=max(0.1, min(10, deadline - time.time()))) as resp:
                json.loads(resp.read().decode("utf-8", "replace"))
            done += 1
        except Exception:
            remain.append(q)
    try:
        with _file_lock(path):
            # 投递期间新排队的消息保留，不被本轮覆盖
            cur = _load_json(path, [])
            known = {q.get("key") for q in queue} | {
                q.get("key") for q in expired}
            extra = [q for q in cur if isinstance(q, dict)
                     and q.get("key") not in known]
            _save_json(path, remain + extra)
    except OSError:
        pass
    if done or expired:
        return "旧版排队已重试 %d 条%s%s。" % (
            done, ("，仍有 %d 条待重试" % len(remain)) if remain else "",
            ("，过期清理 %d 条" % len(expired)) if expired else "")
    return ""


# ---------- 授权 ----------

def _authorize_link(context, redirect_uri=None, state=None):
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = state or secrets.token_hex(8)
    if not redirect_uri:
        raise RuntimeError(
            "无 OAuth 回调地址：请升级本体后在基础配置登录授权。")
    # 按 state 存多份 pending：连点两次/开两个标签时后一次不能覆盖前一次的
    # verifier 与 redirect_uri，否则前一个授权码换令牌必被站点拒绝。
    # 只留 30 分钟内最近 5 次；顶层字段保留最新一份兼容旧版读取。
    def _add(old):
        attempts = {}
        if isinstance(old, dict):
            if isinstance(old.get("attempts"), dict):
                attempts = {k: v for k, v in old["attempts"].items()
                            if isinstance(v, dict)}
            elif old.get("state"):
                attempts[str(old["state"])] = {
                    k: old.get(k) for k in
                    ("code_verifier", "state", "redirect_uri", "at")}
        now = int(time.time())
        attempts = {k: v for k, v in attempts.items()
                    if now - int(v.get("at") or 0) < 1800}
        attempts[str(state)] = {"code_verifier": verifier, "state": state,
                                "redirect_uri": redirect_uri, "at": now}
        for k in sorted(attempts, key=lambda k: attempts[k].get("at") or 0)[:-5]:
            attempts.pop(k, None)
        return {"code_verifier": verifier, "state": state,
                "redirect_uri": redirect_uri, "at": now,
                "attempts": attempts}
    _update_json(_data_dir(context) / "oauth_pending.json", {}, _add)
    qs = urllib.parse.urlencode({
        "response_type": "code", "client_id": CLIENT_ID,
        "redirect_uri": redirect_uri, "scope": SCOPES, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    return AUTHORIZE_URL + "?" + qs


def _pending_attempt(context, state=None):
    """按回调 state 取发起授权时存下的 pending（verifier+redirect_uri）。

    state 对不上（本体改写 state 等）时退回最近一次；一份都没有返回 {}。
    """
    saved = _load_json(_data_dir(context) / "oauth_pending.json", {})
    if not isinstance(saved, dict):
        return {}
    attempts = saved.get("attempts") if isinstance(
        saved.get("attempts"), dict) else {}
    attempts = {k: v for k, v in attempts.items() if isinstance(v, dict)}
    if state and str(state) in attempts:
        return attempts[str(state)]
    if not attempts and saved.get("code_verifier"):
        return saved
    if attempts:
        return max(attempts.values(), key=lambda v: v.get("at") or 0)
    return {}


def _exchange_code(code, context, redirect_uri=None, state=None):
    pending = _pending_attempt(context, state)
    # 换 Token 的 redirect_uri 必须与授权请求时完全一致：用生成授权链接时
    # 按 state 存下的 pending 值原样复用。回调 context 里的地址经反代/frp
    # 后 host 可能不同，用它换 Token 会被栖影拒绝。
    # pending 已丢（重启/重装/重复回调）时 verifier 也没了，拿回调地址硬换
    # 只会吃掉一次性授权码并报通用错误，直接提示重新授权。
    if not pending.get("code_verifier") or not pending.get("redirect_uri"):
        raise HavenError(
            "code_expired",
            "授权状态已失效（可能重复回调或中途重启），请重新登录授权。")
    callback_uri = redirect_uri
    redirect_uri = pending["redirect_uri"]

    def _try(uri):
        body = {"grant_type": "authorization_code", "code": code,
                "client_id": CLIENT_ID, "redirect_uri": uri,
                "code_verifier": pending["code_verifier"]}
        return _request("POST", TOKEN_URL, body=body, timeout=15)

    try:
        try:
            payload = _try(redirect_uri)
        except Exception as first:
            # 本体在授权 URL 上始终写入 redirect_uri，可能与 build 时
            # context 里的 host 不同（反代/域名与 IP 混用）。发起地址被
            # 站点拒绝且回调 context 地址不同时，用回调地址再试一次；
            # redirect 校验失败通常不消耗一次性授权码。
            code_l = str(getattr(first, "code", "") or "").lower()
            if callback_uri and callback_uri != redirect_uri and (
                    code_l in ("invalid_grant", "redirect_uri_mismatch")
                    or "redirect" in str(first).lower()):
                payload = _try(callback_uri)
            else:
                raise
    except Exception as e:
        try:
            host = urllib.parse.urlparse(redirect_uri).netloc
            with open(_data_dir(context) / "oauth_debug.log", "a", encoding="utf-8") as f:
                f.write("%s exchange failed redirect_host=%s err=%s\n" % (
                    datetime.now(CST).isoformat(timespec="seconds"), host, e))
        except OSError:
            pass
        raise
    token = payload.get("access_token") or (payload.get("data") or {}).get("access_token")
    if not token:
        raise RuntimeError("换 Token 失败：栖影没有返回 access_token。")
    _save_json(_data_dir(context) / "token.json",
               {"access_token": token, "user_number": payload.get("user_number"),
                "scope": payload.get("scope"), "at": int(time.time())})
    def _drop(old):
        if isinstance(old, dict) and isinstance(old.get("attempts"), dict):
            old["attempts"].pop(str(pending.get("state")), None)
            if old["attempts"]:
                return old
        return {}
    try:
        _update_json(_data_dir(context) / "oauth_pending.json", {}, _drop)
        if not _load_json(_data_dir(context) / "oauth_pending.json", {}):
            (_data_dir(context) / "oauth_pending.json").unlink()
    except OSError:
        pass
    return payload




def _status_payload(me, context=None, token=None):
    """基础配置账号卡六宫格（v8.10.38）：authorized/username/balance/
    level/daily_quota/checked_in/expires_at，缺失项本体自动隐藏、不编造。
    daily_quota=账号每日调用上限（/me 的 api_daily_limit，本地存值兜底）；
    checked_in=/me 的 checkin_today；expires_at 仅接口给了到期字段才带
    （栖影 /me 目前无此字段则省略）。今日额度已用为本地计数（计额度接口
    每次调用 +1、按日重置），放 detail/quota_used 附加字段，测试连接也显示。
    """
    me = me or {}
    level_obj = me.get("level") if isinstance(me.get("level"), dict) else {}
    level = level_obj.get("name") if level_obj else me.get("level")
    used = limit = None
    if context is not None:
        used, limit = _quota_usage(context, me.get("api_daily_limit"), token)
    elif me.get("api_daily_limit") is not None:
        try:
            limit = int(me["api_daily_limit"])
        except (TypeError, ValueError):
            limit = None
    expires = None
    for src in (me, level_obj):
        for key in ("expires_at", "expire_at", "membership_expires_at",
                    "vip_expires_at", "level_expires_at", "valid_until"):
            if src.get(key):
                expires = str(src[key])[:10]
                break
        if expires:
            break
    parts = []
    if level:
        parts.append(str(level))
    if me.get("user_number") is not None:
        parts.append("ID %s" % me.get("user_number"))
    if me.get("checkin_today") is not None:
        parts.append("今日已签" if me.get("checkin_today") else "今日未签")
    if used is not None:
        parts.append("今日额度 %s/%s" % (used, limit) if limit is not None
                     else "今日额度已用 %s" % used)
    elif limit is not None:
        parts.append("每日上限 %s" % limit)
    detail = " · ".join(parts)
    try:
        balance = int(me["points"]) if me.get("points") is not None else None
    except (TypeError, ValueError):
        balance = me.get("points")
    out = {"authorized": True,
           "username": str(me.get("nickname") or "栖影账号"),
           "balance": balance,
           "nickname": me.get("nickname"),
           "user_number": me.get("user_number"),
           "checkin_today": me.get("checkin_today"),
           "api_daily_limit": limit,
           "quota_used": used, "api_quota_used": used,
           "quota_limit": limit,
           "detail": detail, "description": detail}
    if level:
        out["level"] = str(level)
    if limit is not None and limit >= 0:
        out["daily_quota"] = int(limit)
    if me.get("checkin_today") is not None:
        out["checked_in"] = bool(me.get("checkin_today"))
    if expires:
        out["expires_at"] = expires
    elif used is not None:
        # 栖影无到期字段，第六格（到期时间）改显示今日已用额度凑六宫格
        out["expires_at"] = "今日已用 %s 次" % used
    return out


def _account_status(token, context):
    """查 /me 并缓存公开状态到 token.json，不动 access_token。

    /me 不计日额度，但本体频繁刷新状态时仍走 2 分钟缓存少打接口。
    """
    saved0 = _load_json(_data_dir(context) / "token.json", {})
    if saved0.get("access_token") == token and saved0.get("status_at") \
            and time.time() - saved0["status_at"] < 120 \
            and saved0.get("points") is not None:
        # /me 走缓存，但今日额度用量每次读本地计数文件，保持实时
        return _status_payload(saved0, context, token)
    me = _api("GET", "/me", token, timeout=10) or {}
    _remember_quota_limit(context, me.get("api_daily_limit"), token)
    if me.get("checkin_today"):
        _remember_checkin_today(context, token=token)
    saved = _load_json(_data_dir(context) / "token.json", {})
    if saved.get("access_token") == token:
        for k in ("nickname", "points", "level", "user_number",
                  "checkin_today", "api_daily_limit", "expires_at",
                  "expire_at", "membership_expires_at",
                  "vip_expires_at", "level_expires_at", "valid_until"):
            if me.get(k) is not None:
                saved[k] = me.get(k)
        saved["status_at"] = int(time.time())
        try:
            _save_json(_data_dir(context) / "token.json", saved)
        except OSError:
            pass
    return _status_payload(me, context, token)


# ---------- 新协议 OAuth 回调（基础配置登录） ----------

def build_oauth_url(context):
    """dynamic 授权：PKCE challenge 现生成，verifier 存 data_dir。

    state 与 redirect_uri 由本体写入（context 里有就用 context 的，
    本体随后覆盖也一致）；栖影为动态回调，接受本体回调地址。
    """
    context = context or {}
    if not context.get("redirect_uri"):
        raise RuntimeError(
            "无 OAuth 回调地址：请升级本体后在基础配置登录授权。")
    return _authorize_link(context,
                           redirect_uri=context.get("redirect_uri"),
                           state=context.get("state"))


def _oauth_error_code(exc):
    """授权换 Token 失败映射本体已知 error_code（v8.10.39）。

    只回分类码、不带原始异常/授权码/令牌；页面据此给重新登录建议。
    """
    code = str(getattr(exc, "code", "") or "").strip().lower()
    msg = str(exc or "").lower()
    if code in ("code_expired", "expired_code", "authorization_code_expired",
                "invalid_code", "code_invalid") or "code expired" in msg \
            or "授权码" in msg and ("过期" in msg or "失效" in msg):
        return "code_expired"
    if code in ("redirect_uri_mismatch",) or "redirect_uri" in msg:
        return "redirect_uri_mismatch"
    if code in ("invalid_grant",) or "invalid_grant" in msg:
        return "invalid_grant"
    if code in ("access_denied",) or "access_denied" in msg:
        return "access_denied"
    if code in ("invalid_client",) or "invalid_client" in msg:
        return "invalid_client"
    if code == "network" or code in ("http_429", "http_503") \
            or code == "temporarily_unavailable":
        return "temporarily_unavailable"
    if code.startswith("http_5") or code == "server_error":
        return "server_error"
    return "token_exchange_failed"


def handle_oauth_callback(code, state, context):
    context = context or {}
    if not str(code or "").strip():
        return {"authorized": False, "error_code": "code_expired"}
    try:
        _exchange_code(str(code or "").strip(), context,
                       redirect_uri=context.get("redirect_uri"), state=state)
    except Exception as e:
        # 重复回调（刷新回调页/双击）：令牌已存下就按已授权回，不拿已用过的
        # 一次性授权码再换一次报「授权未完成」。
        if _token(_ctx_params(None, context), context) and not \
                _pending_attempt(context, state):
            try:
                return _account_status(
                    _token(_ctx_params(None, context), context), context)
            except Exception:
                return {"authorized": True}
        # 带出站点原始 error（如 invalid_grant+说明）方便排查，不含授权码/令牌。
        detail = str(e or "")[:200]
        return {"authorized": False, "error_code": _oauth_error_code(e),
                "message": detail, "detail": detail}
    token = _require_token(None, context)
    try:
        return _account_status(token, context)
    except Exception:
        return {"authorized": True}


def get_oauth_status(context):
    context = context or {}
    token = _token(_ctx_params(None, context), context)
    if not token:
        return {"authorized": False}
    _maybe_checkin(None, context)
    try:
        return _account_status(token, context)
    except HavenError as e:
        if e.code in ("UNAUTHORIZED", "HTTP_401", "HTTP_403") \
                or "401" in str(e) or "授权" in str(e):
            return {"authorized": False}
        saved = _load_json(_data_dir(context) / "token.json", {})
        return _status_payload(saved, context, token)


def logout_oauth(context):
    context = context or {}
    for name in ("token.json", "oauth_pending.json"):
        try:
            (_data_dir(context) / name).unlink()
        except FileNotFoundError:
            pass
    return {"authorized": False}


# ---------- 签到 ----------

def _checkin_time(params):
    raw = str((params or {}).get("checkin_time") or "00:05").strip()
    m = re.match(r"^(\d{1,2}):(\d{2})$", raw)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return 0, 5
    return int(m.group(1)), int(m.group(2))


def _notify_text(me, mode, data, already=False, test=False):
    # 样式与本体 Re0 签到机器人通知完全对齐（半角冒号、分行口径一致）：
    # 栖影签到成功: OAuth授权账号（每日签到）
    # 响应: 签到成功，获得 X 积分
    # 账号: 昵称（@id，ID 编号）/ 等级 / 积分 / 签到 / 额度
    # 栖影无邮箱、累计签到天数、分享数字段，不编造：账号用 @id，
    # 签到行只写今日已签（接口给了连续天数才附），额度用每日调用上限。
    me = me or {}
    earned = data.get("earned")
    points = data.get("points", me.get("points"))
    streak = data.get("checkin_streak")
    kind = "赌狗签到" if mode == "gamble" else "每日签到"
    lines = ["栖影签到成功: OAuth授权账号（%s）" % kind]
    if test:
        resp = "签到通知测试，今日%s签到" % ("已" if me.get("checkin_today") else "未")
    elif already:
        resp = "今日已签到"
    elif earned is None:
        resp = "签到成功"
    elif earned >= 0:
        resp = "签到成功，获得 %s 积分" % earned
    else:
        resp = "签到成功，扣除 %s 积分" % abs(earned)
    if not test and not already and mode == "gamble" and data.get("outcome"):
        resp += "（%s" % data["outcome"]
        if data.get("multiplier") is not None:
            resp += " ×%s" % data["multiplier"]
        if data.get("base") is not None:
            resp += "，基础 %s" % data["base"]
        resp += "）"
    lines.append("响应: " + resp)
    nickname = me.get("nickname") or ""
    uid = me.get("id") or ""
    number = me.get("user_number")
    account = nickname
    extra = []
    if uid and uid != nickname:
        extra.append("@" + str(uid))
    elif uid:
        extra.append("@" + str(uid))
    if number is not None:
        extra.append("ID %s" % number)
    if extra:
        account += "（%s）" % "，".join(extra)
    if account:
        lines.append("账号: " + account)
    level = (me.get("level") or {}).get("name")
    if level:
        lines.append("等级: %s" % level)
    if points is not None:
        lines.append("积分: {:,}".format(points) if isinstance(points, (int, float))
                     else "积分: %s" % points)
    checkin = "签到: 今日已签"
    if streak:
        checkin += "，连续 %s 天" % streak
    lines.append(checkin)
    limit = me.get("api_daily_limit")
    if limit is not None:
        lines.append("额度: 每日调用上限 %s" % limit)
    return "\n".join(lines)


def _send_notify(params, text, force=False, quick=False):
    """用本体已配置的 Telegram 通知机器人推送。返回说明，失败不抛错。"""
    if not force and not (params or {}).get("notify_checkin", True):
        return "机器人通知已关闭。"
    ttd = ((params or {}).get("ttd_token") or "").strip()
    if not ttd:
        return "未填 TTD 令牌，未发通知（已记运行记录）。"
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
        return "机器人通知发送失败：%s" % e


def _remember_checkin_today(context, token=None, params=None):
    """把今日已签记进本地 checkin.json（/me 查到已签时同步，
    之后 _checkin 先读本地日期即可跳过，不再打接口）。"""
    path = _scoped_path(context, "checkin.json", token=token, params=params)
    state = _load_json(path, {})
    if isinstance(state, dict) and (
            state.get("last_checkin_date") == _today()
            or state.get("last_date") == _today()):
        return

    def _set(state):
        if not isinstance(state, dict):
            state = {}
        state["last_checkin_date"] = _today()
        state["last_date"] = _today()
        return state
    try:
        _update_json(path, {}, _set)
    except OSError:
        pass


def _notify_pending(state, today):
    """今日有待补发通知：签到请求超时/通知发送失败时记下，
    且今天还没成功通知过。已通知日期单独记账，补发只发一次。"""
    return (isinstance(state, dict)
            and state.get("notify_pending_date") == today
            and state.get("last_notified_date") != today)


def _notify_done(result):
    """通知已了结：发送成功，或通知关/未填令牌/未配置机器人
    （这类重试也不会成功，不记待补发免得每轮心跳反复试）。
    只有真发送失败才保留待补发。"""
    return ("已发送" in result or "已关闭" in result
            or "未填" in result or "未配置" in result)


def _mark_notified(state_path, state, today, sent):
    """通知发送成功记已通知日期并清待补发；失败/未发保留待补发，
    下轮心跳确认已签后补发。返回更新后的 state。"""
    merged = dict(state) if isinstance(state, dict) else {}
    if sent:
        merged["last_notified_date"] = today
        merged.pop("notify_pending_date", None)
    else:
        merged["notify_pending_date"] = today
    try:
        _save_json(state_path, merged)
    except OSError:
        pass
    return merged


def _checkin(params, context, scheduled=False, quick=False):
    params = params or {}
    if scheduled and not params.get("auto_checkin", True):
        return "自动签到已关闭，跳过。"
    now = datetime.now(CST)
    today = now.strftime("%Y-%m-%d")
    state_path = _scoped_path(context, "checkin.json", params=params)
    state = _load_json(state_path, {})
    if not isinstance(state, dict):
        state = {}
    mode = "gamble" if params.get("checkin_mode") == "gamble" else "normal"
    # 先读本地签到日期：今天已签直接跳过，不打签到接口也不打 /me
    # （手动立即签到与定时心跳一致；旧版字段 last_date 兼容读）。
    # 例外：有待补发通知（上次签到超时/通知失败）时先补发再跳过，
    # 补发只读 /me 拼文案、不重复签到；已通知过的不再发。
    if state.get("last_checkin_date") == today \
            or state.get("last_date") == today:
        if _notify_pending(state, today):
            me = {}
            try:
                token = _require_token(params, context)
                me = _api("GET", "/me", token,
                          timeout=2 if quick else 10) or {}
            except Exception:
                pass
            data = {"points": me.get("points", state.get("points")),
                    "checkin_streak": state.get("streak")}
            result = _send_notify(
                params, _notify_text(me, state.get("mode") or mode, data,
                                     already=True), quick=quick)
            _mark_notified(state_path, state, today,
                           _notify_done(result))
            return "栖影今日已签到（本地记录 %s），补发通知：%s" % (today, result)
        return "栖影今日已签到（本地记录 %s），跳过。" % today
    if scheduled:
        hh, mm = _checkin_time(params)
        if (now.hour, now.minute) < (hh, mm):
            return "未到签到时间 %02d:%02d，跳过。" % (hh, mm)
    token = _require_token(params, context)
    path = "/checkin/gamble" if mode == "gamble" else "/checkin"
    try:
        data = _api("POST", path, token, body={}, timeout=3 if quick else 15)
    except Exception:
        # 请求超时/网络错误：服务端可能已签成功只是响应没回来。
        # 记待补发，下轮心跳重试确认已签（already）时补发通知；
        # 若其实没签成，下轮正常签到成功发通知并清待补发。
        _mark_notified(state_path, state, today, sent=False)
        raise
    already = bool(data.get("already_checked_in"))
    earned = data.get("earned")
    streak = data.get("checkin_streak")
    points = data.get("points")
    # 签到成功（含服务端报今日已签）写本地日期，下次先读本地跳过；
    # 合并旧记录，保留补签兜底的尝试时间等字段
    merged = dict(state)
    merged.update({"last_checkin_date": today, "last_date": today,
                   "points": points, "streak": streak, "mode": mode,
                   "at": int(time.time())})
    _save_json(state_path, merged)
    if already:
        # 上次请求超时待补发、这轮确认已签：补发一次通知。
        # 没有待补发标记（站内手动签的）保持原样不通知。
        if _notify_pending(merged, today):
            me = {}
            try:
                me = _api("GET", "/me", token,
                          timeout=2 if quick else 10) or {}
            except Exception:
                pass
            result = _send_notify(
                params, _notify_text(me, mode, data, already=True),
                quick=quick)
            _mark_notified(state_path, merged, today, _notify_done(result))
            return "栖影今日已签到，积分余额 %s。补发通知：%s" % (points, result)
        return "栖影今日已签到，积分余额 %s。" % points
    me = {}
    try:
        me = _api("GET", "/me", token, timeout=2 if quick else 10) or {}
    except Exception:
        pass
    label = "赌狗签到" if mode == "gamble" else "签到"
    msg = "栖影%s成功，获得 %s 积分，余额 %s" % (label, earned, points)
    if mode == "gamble" and data.get("outcome"):
        msg += "（%s ×%s）" % (data["outcome"], data.get("multiplier"))
    if streak:
        msg += "，连续签到 %s 天" % streak
    msg += "。"
    result = _send_notify(params, _notify_text(me, mode, data), quick=quick)
    # 正常签到通知不变；发送成功记已通知日期，失败记待补发下轮补
    _mark_notified(state_path, merged, today, _notify_done(result))
    msg += result
    return msg


def _maybe_checkin(params, context):
    """补签兜底：v8.10.39 起声明 heartbeat 每 5 分钟自动跑定时签到，
    本兜底保留给心跳被暂停/插件刚启用等情况：到签到时间后
    检索/转发/查账号顺带自动补签（命令只读检索不走这里）。
    失败静默不挡主流程，30 分钟内不重试，并发入口靠本地记录抢占只签一次。"""
    try:
        params = _ctx_params(params, context)
        if not params.get("auto_checkin", True):
            return
        now = datetime.now(CST)
        if (now.hour, now.minute) < _checkin_time(params):
            return
        if not _token(params, context):
            return
        today = now.strftime("%Y-%m-%d")
        claimed = []

        def _claim(state):
            if not isinstance(state, dict):
                state = {}
            if (state.get("last_checkin_date") == today
                    or state.get("last_date") == today) \
                    and not _notify_pending(state, today):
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
            _checkin(params, context, scheduled=True, quick=True)
    except Exception:
        pass


def _notify_test(params, context):
    token = _require_token(params, context)
    me = _api("GET", "/me", token, timeout=15)
    mode = "gamble" if (params or {}).get("checkin_mode") == "gamble" else "normal"
    data = {"points": me.get("points")}
    text = _notify_text(me, mode, data, test=True)
    return "通知测试：" + _send_notify(params, text) + "\n" + text


# ---------- 影视探索检索 ----------

# 原站校验失效集合：搜索过滤与解锁前拦截共用同一判定，
# 去全部空白并统一小写（" Invalid "、"EXPIRED"、" dead" 都算失效）。
INVALID_VALIDATE_STATUSES = frozenset(("invalid", "expired", "dead"))


def _validate_status(r):
    value = r.get("validate_status") if isinstance(r, dict) else r
    return "".join(str(value or "").split()).lower()


def _is_invalid_validate(r):
    return _validate_status(r) in INVALID_VALIDATE_STATUSES


def _canonical_media_type(v):
    s = "".join(str(v or "").split()).lower()
    if s in ("movie", "film", "电影"):
        return "movie"
    if s in ("tv", "series", "剧集", "电视剧", "电视"):
        return "tv"
    return ""


def _row_year_value(r):
    """作品年份：优先结构化年份/日期字段，其次作品名、资源名里的年份。"""
    r = r or {}
    for key in ("year", "release_year", "release_date", "first_air_date",
                "media_title", "title"):
        m = re.search(r"(?:19|20)\d{2}", str(r.get(key) or ""))
        if m:
            return m.group(0)
    return ""


def _title_of(r):
    parts = []
    base = (r.get("title") or "").strip()
    media = (r.get("media_title") or "").strip()
    if base:
        parts.append(base)
    elif media:
        parts.append(media)
    ep = (r.get("episode_range") or "").strip()
    if ep and ep not in " ".join(parts):
        parts.append(ep)
    for key in ("video_resolution", "source", "version_tags"):
        for v in (r.get(key) or []):
            if v and v not in " ".join(parts):
                parts.append(str(v))
    return " ".join(parts) or media or "栖影资源"


def _parse_points_value(v):
    """积分值严格解析：合法非负整数返回 int，其余（缺失/非法/负数/
    小数/布尔）返回 None 表示未知，绝不兜底成 0 免费。"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    if isinstance(v, float):
        return int(v) if v >= 0 and v.is_integer() else None
    if isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"\d+", s):
            return int(s)
        if re.fullmatch(r"\d+\.0+", s):
            return int(float(s))
    return None


def _is_owned(r):
    """已解锁严格判定：只有明确真值算已解锁，字符串 "false" 不算。"""
    v = (r or {}).get("is_unlocked")
    if v is True or v == 1 and not isinstance(v, bool):
        return True
    return isinstance(v, str) and v.strip().lower() in ("true", "1", "yes")


def _price_state(r):
    """报价四态：(owned/free/paid/unknown, 积分或 None)。

    已解锁与明确 0 分才可按 0 分处理；缺失/非法/负数价格是未知，
    不得标免费，解锁前须查详情、仍未知停止自动解锁。未知标记
    （points_known=false、price_state=unknown、备注「价格未知」）
    优先于数值占位：标志被本体裁剪、unlock_points 误读成 0 时
    仍按未知处理。明确免费/付费标记与数值矛盾同样按未知。"""
    r = r or {}
    state = str(r.get("price_state") or "").strip().lower()
    if _is_owned(r) or state == "owned":
        return "owned", 0
    known = r.get("points_known")
    if known is False or (isinstance(known, str)
                          and known.strip().lower() in ("false", "0", "no")) \
            or state == "unknown" \
            or "价格未知" in str(r.get("remark") or ""):
        return "unknown", None
    points = _parse_points_value(r.get("unlock_points"))
    if state == "free":
        return ("free", 0) if points in (None, 0) else ("unknown", None)
    if state == "paid":
        return ("paid", points) if points else ("unknown", None)
    if points is None:
        return "unknown", None
    return ("free", 0) if points == 0 else ("paid", points)


def _quote_item(r, params=None, target_override=None):
    """栖影资源行 -> 新协议 resolve 条目（只读查价，不解锁不扣分）。

    ED2K/磁力资源 provider 填离线目标网盘（默认 115，可在设置改光鸭；
    频道监控按频道目标网盘），备注标明离线类型。
    """
    if _is_invalid_validate(r):
        return None  # 校验失效不报价：搜索/认领/详情统一过滤
    pan = _canonical_pan(r.get("pan_type"))
    if pan in OFFLINE_PANS:
        provider = _ed2k_target(params, target_override)
    else:
        provider = PAN_PROVIDER.get(pan)
    slug = (r.get("slug") or "").strip()
    if not provider or not slug:
        return None
    price_state, points = _price_state(r)
    owned = price_state == "owned"
    remark_bits = []
    if owned:
        remark_bits.append("已解锁")
    elif price_state == "paid":
        remark_bits.append("解锁需 %s 积分" % points)
    elif price_state == "free":
        remark_bits.append("免费")
    else:
        remark_bits.append("价格未知，确认前需复查")
    if pan in OFFLINE_PANS:
        remark_bits.append("%s离线到%s" % (
            OFFLINE_LABEL[pan], "115" if provider == "115" else "光鸭"))
    elif pan:
        remark_bits.append(PAN_LABEL.get(pan, pan))
    if r.get("share_size"):
        remark_bits.append(str(r["share_size"]))
    if r.get("episode_range"):
        remark_bits.append(str(r["episode_range"]))
    # 原站校验状态：本体暂不收插件的 validate_status（平台控制，
    # 界面校验行恒未知），先透传占位，备注里标明给用户看
    validate = _validate_status(r)
    if validate == "valid":
        remark_bits.append("校验有效")
    try:
        file_count = int(r.get("file_count") or 0)
    except (TypeError, ValueError):
        file_count = 0
    if file_count > 1:
        remark_bits.append("%d 个文件" % file_count)
    # 原站备注（多为原始文件名/规格）透传，本体据此解析规格集数
    upstream_remark = str(r.get("remark") or "").strip()
    if upstream_remark and upstream_remark not in " · ".join(remark_bits):
        remark_bits.append(upstream_remark[:300])
    item = {"title": _title_of(r), "link_type": "resolve", "slug": slug,
            "provider": provider,
            # 资源类型与离线目标分开：provider 是本体要求的目标网盘，
            # resource_type/pan_type 标真实类型（磁力/ED2K 不归 115 分类）
            "resource_type": pan, "pan_type": pan,
            "target_provider": provider,
            "points_known": price_state != "unknown",
            "price_state": price_state, "is_unlocked": owned,
            # url 带 slug 锚点逐条唯一：同片多条资源共用同一
            # /media 链接时，机器人选项易撞键误报已处理/过期；
            # 锚点不影响打开站内详情页。
            "url": "https://hdhaven.com/media/%s/%s#%s" % (
                r.get("media_type") or "movie", r.get("tmdb_id") or "",
                slug),
            "remark": " · ".join(remark_bits),
            "sharer": ((r.get("user") or {}).get("nickname") or ""),
            "published_at": r.get("created_at") or ""}
    if points is not None:
        # 价格未知不序列化 unlock_points，免得本体裁剪价格标志后
        # 被下游误读成 0 分免费；明确免费/已解锁才写 0
        item["unlock_points"] = points
    if validate:
        item["validate_status"] = validate
    # 实际作品身份逐条透传：原词检索按钮按作品名+年份+类型命名，
    # 不拿搜索词给所有结果起名；追更等下游也可按身份精确匹配。
    media_title = str(r.get("media_title") or "").strip()
    if media_title:
        item["media_title"] = media_title
        item["movie_title"] = media_title
    media_type = _canonical_media_type(r.get("media_type"))
    if media_type:
        item["media_type"] = media_type
    year = _row_year_value(r)
    if year:
        item["year"] = year
    tmdb_id = str(r.get("tmdb_id") or "").strip()
    if tmdb_id.isdigit():
        item["tmdb_id"] = int(tmdb_id)
    if r.get("share_size"):
        item["size"] = str(r["share_size"])
    if r.get("video_resolution"):
        item["resolution"] = str(r["video_resolution"][0])
    if r.get("source"):
        item["source_tags"] = [str(v) for v in r["source"] if v]
    if r.get("subtitle_language"):
        item["subtitle_languages"] = r["subtitle_language"]
    if r.get("subtitle_type"):
        item["subtitle_types"] = r["subtitle_type"]
    if r.get("unlocked_users_count") is not None:
        item["unlocked_users_count"] = r["unlocked_users_count"]
    # 集数不本地解析：标题/备注保留 episode_range 原文，
    # 本体 v8.10.38 统一解析成结构化集数
    return item


def _raw_rows(qs, token, context):
    """原始检索行缓存：按 TMDB/片名+类型+季集缓存 30 分钟，
    网盘筛选/开关在本地过滤，换筛选不重复打计额度接口。
    报错用 1 小时内缓存兜底；额度满只走缓存。"""
    cache_key = json.dumps(qs, sort_keys=True, ensure_ascii=False)
    cache_path = _scoped_path(context, "search_cache.json", token=token)
    cache = _load_json(cache_path, {})
    hit = cache.get(cache_key) or {}
    rows = hit.get("rows")
    if rows is None and hit.get("items") is not None:
        rows = None  # 旧版 items 缓存不可复用为原始行
    if rows is not None and time.time() - hit.get("at", 0) < 1800:
        return rows
    if _quota_exceeded_today(context, token):
        if rows is not None:
            return rows
        raise HavenError("DAILY_QUOTA_EXCEEDED",
                         QUOTA_MSG + "；检索暂停，未扣分。")
    data, last_err = None, None
    deadline = (context or {}).get("_bot_deadline")
    for attempt, tmo in enumerate((8, 6)):
        if deadline:
            left = deadline - time.time()
            if left < 0.1:
                last_err = last_err or HavenError("NETWORK", "栖影本轮检索超时")
                break
            tmo = min(tmo, left)
        try:
            data = _api("GET", "/resources?" + urllib.parse.urlencode(qs),
                        token, timeout=tmo, context=context)
            last_err = None
            break
        except HavenError as e:
            last_err = e
            code = str(e.code or "")
            transient = (code == "NETWORK" or "429" in code
                         or code.startswith("HTTP_5"))
            if not transient or attempt or (deadline and (
                    "429" in code or deadline - time.time() < 1.5)):
                break
            time.sleep(0.6)
    if last_err is not None:
        if _is_quota_err(last_err):
            _mark_quota(context, token)
            if rows is not None:
                return rows  # 额度满仍返回缓存，不报失败
        if rows is not None and time.time() - hit.get("at", 0) < 3600:
            return rows
        raise last_err
    rows = data if isinstance(data, list) else (data.get("items") or [])

    def _put(cache):
        if not isinstance(cache, dict):
            cache = {}
        cache[cache_key] = {"at": time.time(), "rows": rows}
        if len(cache) > 30:
            for k in sorted(cache, key=lambda k: cache[k].get("at", 0))[:-30]:
                cache.pop(k, None)
        return cache

    try:
        _update_json(cache_path, {}, _put)
    except OSError:
        pass
    return rows


def search_resources(query, params, context):
    """只读检索：返回 resolve 条目带积分报价，绝不调用解锁、绝不扣分。

    用户在影视探索点转存/复制并确认积分后，本体才调 resolve_resource。
    原始行按 TMDB 缓存 30 分钟本地过滤，换网盘筛选不重复打接口。
    """
    params = _ctx_params(params, context)
    token = _require_token(params, context)
    if not (params.get("enable_115", True) or params.get("enable_guangya", True)
            or _any_offline_enabled(params)):
        return {"items": []}
    provider = _canonical_pan(query.get("provider"))
    if provider and provider not in PAN_QUERY:
        return {"items": []}
    if provider == "115" and not params.get("enable_115", True) \
            and not _any_offline_enabled(params):
        return {"items": []}
    if provider == "guangya" and not params.get("enable_guangya", True) \
            and not _any_offline_enabled(params):
        return {"items": []}
    if provider in OFFLINE_PANS and not _offline_enabled(params, provider):
        return {"items": []}
    qs = {"page": 1, "page_size": 30, "sort": "newest"}
    if query.get("tmdb_id"):
        qs["tmdb_id"] = str(query["tmdb_id"])
    elif query.get("title"):
        qs["q"] = str(query["title"])[:100]
    else:
        return {"items": []}
    if query.get("media_type") in ("movie", "tv"):
        qs["type"] = query["media_type"]
    if query.get("season"):
        qs["season"] = int(query["season"])
    if query.get("episode"):
        qs["episode"] = int(query["episode"])
    if not (context or {}).get("read_only"):
        _maybe_checkin(params, context)
    # 搜索路径只做检索：旧队列排空只在定时动作跑，不拖慢搜索响应。
    # 不带 pan 拉全部原始行缓存，本地按网盘/开关过滤
    try:
        rows = _raw_rows(qs, token, context)
    except HavenError as e:
        if _is_quota_err(e):
            return _quota_search_result()
        raise
    items = []
    seen_slugs = set()
    for r in rows[:30]:
        if not isinstance(r, dict):
            continue
        pan = _canonical_pan(r.get("pan_type"))
        if pan not in ("115", "guangya") + OFFLINE_PANS:
            continue
        if pan == "115" and not params.get("enable_115", True):
            continue
        if pan == "guangya" and not params.get("enable_guangya", True):
            continue
        if pan in OFFLINE_PANS and not _offline_enabled(params, pan):
            continue
        if provider in ED2K_TARGETS and pan in OFFLINE_PANS:
            continue  # 离线归磁力/ED2K 分类，不混入 115/光鸭筛选
        if provider in ED2K_TARGETS and pan not in OFFLINE_PANS \
                and PAN_PROVIDER.get(pan) != provider:
            continue
        if provider in OFFLINE_PANS and pan != provider:
            continue
        if _is_invalid_validate(r):
            continue
        item = _quote_item(r, params,
                           target_override=provider if provider in ED2K_TARGETS else None)
        if item and item["slug"] not in seen_slugs:
            # 同 slug 重复行只留一条：slug 须站点内唯一，
            # 重复条目会让机器人选项互相顶掉误报过期。
            seen_slugs.add(item["slug"])
            items.append(item)
    return {"items": items[:100]}


def _offline_result(url, provider, action, spent, balance=None):
    """磁力/ED2K 解锁结果（v8.10.38 原生离线）。

    点转存/机器人转发/频道监控：返回 link_type="offline"+provider+link，
    本体提交离线到 provider 网盘相应目录并统一回执（成功=网盘已接收任务）。
    复制：仅返回 share_url+link_type="offline"，本体只复制不提交。
    provider 必须与报价一致（ED2K 仅 115/光鸭，报价时已选支持目标）。
    插件不再自调离线 API、不自发回执、不需要 TTD OpenAPI 令牌。
    """
    if action == "copy_link":
        out = {"share_url": url, "link_type": "offline",
               "points_spent": spent}
    else:
        out = {"link_type": "offline", "provider": provider,
               "link": url, "points_spent": spent}
    if balance is not None:
        out["balance"] = balance
    return out


def _share_result(url, provider, spent, code="", balance=None):
    """分享解锁结果：光鸭回裸链接+password，本体拼 code=。

    链接已有 pwd/code/password 时提取为 password 并剥离参数，
    避免 pwd 与本体 code 规范冲突；115 保持 password 参数。
    """
    code = str(code or "").strip()
    if "://" in url:
        parts = urllib.parse.urlsplit(url)
        qs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if provider == "guangya":
            found = next((v for k, v in qs
                          if k in ("code", "pwd", "password") and v), "")
            code = found or code
            qs = [(k, v) for k, v in qs
                  if k not in ("code", "pwd", "password")]
            url = urllib.parse.urlunsplit(parts._replace(
                query=urllib.parse.urlencode(qs)))
        else:
            qd = dict(qs)
            effective = qd.get("password") or code
            if effective and not qd.get("password"):
                qd["password"] = effective
                url = urllib.parse.urlunsplit(parts._replace(
                    query=urllib.parse.urlencode(qd)))
                code = code or effective
    out = {"share_url": url, "provider": provider, "points_spent": spent}
    if code:
        out["password"] = code
    if balance is not None:
        out["balance"] = balance
    return out

def _unlock_url_code(raw_url, code=""):
    """解锁返回解析：首行链接，提取码优先 access_code 字段，
    缺失时从后续行「提取码: xxxx」兜底，避免第二行提取码丢失。"""
    text = str(raw_url or "").strip()
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    url = lines[0] if lines else ""
    code = str(code or "").strip()
    if not code and len(lines) > 1:
        m = re.search(r"(?:提取码|access_code|password|code)"
                      r"\s*[:：]?\s*([A-Za-z0-9]{4,})",
                      " ".join(lines[1:]), re.I)
        if m:
            code = m.group(1)
    return url, code


def _detail_cached(slug, token, context):
    """资源详情 30 分钟缓存：查价/认领重复点不重复打计额度接口。"""
    path = _scoped_path(context, "detail_cache.json", token=token)
    cache = _load_json(path, {})
    if not isinstance(cache, dict):
        cache = {}
    hit = cache.get(slug) or {}
    if not isinstance(hit, dict):
        hit = {}
    if isinstance(hit.get("detail"), dict) \
            and time.time() - hit.get("at", 0) < 1800:
        return hit["detail"]
    if _quota_exceeded_today(context, token):
        if isinstance(hit.get("detail"), dict):
            return hit["detail"]
        raise HavenError("DAILY_QUOTA_EXCEEDED",
                         QUOTA_MSG + "，未解锁未扣分。")
    try:
        detail = _api("GET", "/resources/" + urllib.parse.quote(slug, safe=""),
                      token, timeout=8, context=context) or {}
        if not isinstance(detail, dict):
            detail = {}
    except HavenError as e:
        if _is_quota_err(e):
            _mark_quota(context, token)
            if isinstance(hit.get("detail"), dict):
                return hit["detail"]  # 额度满仍返回缓存
        raise
    def _put(cache):
        if not isinstance(cache, dict):
            cache = {}
        cache[slug] = {"at": time.time(), "detail": detail}
        if len(cache) > 200:
            for k in sorted(cache, key=lambda k: cache[k].get("at", 0))[:-200]:
                cache.pop(k, None)
        return cache
    try:
        _update_json(path, {}, _put)
    except OSError:
        pass
    return detail


def resolve_resource(item, action, context):
    """点转存/复制确认后才解锁：查最新价，超 max_points 不扣分返回
    price_changed；解锁把 max_points 提交栖影（服务端强制上限），
    已解锁/免费/重复调用不重复扣分。"""
    context = context or {}
    params = _ctx_params(None, context)
    token = _require_token(params, context)
    slug = str((item or {}).get("slug") or "").strip()
    if not slug:
        raise RuntimeError("资源标识缺失，重新检索再转存。")
    if _is_invalid_validate(item or {}):
        # 与搜索过滤同一判定：失效条目解锁前直接拦，不发解锁请求不扣分
        return {"error": "resource_invalid", "points_spent": 0,
                "message": "栖影资源校验失效，未解锁未扣分；重新检索再选。"}
    # 最高允许积分：非法/负数按 0（只许已解锁/明确免费），不放大授权
    max_points = _parse_points_value(
        context.get("max_points", (item or {}).get("max_points", 0)))
    if max_points is None:
        max_points = 0
    cache_path = _scoped_path(context, "unlocked.json", token=token)
    cache = _load_json(cache_path, {})
    provider = _canonical_pan((item or {}).get("provider")) or "115"
    if provider not in ED2K_TARGETS:
        provider = "115"
    hit = cache.get(slug)
    if hit and hit.get("url"):
        # 已解锁缓存命中：0 分返回同一链接；离线类交本体提交/复制，
        # 重复提交由本体按相同链接去重，插件不再记 offline_submitted
        if _offline_kind(hit["url"]):
            return _offline_result(hit["url"], provider, action, 0)
        return _share_result(hit["url"], provider, 0,
                             hit.get("access_code") or "")
    # 检索报价明确（已解锁/免费/付费且积分合法）时跳过详情直解锁
    # （省 1 次计额度调用）；价格未知或报价字段非法先查详情，
    # 详情仍未知停止自动解锁，绝不按免费发解锁请求。
    item_state, item_points = _price_state(item or {})
    if item_state == "owned" or ((item or {}).get("points_known")
                                  and item_state != "unknown"):
        remark = str((item or {}).get("remark") or "")
        pan_guess = ""
        for kind_name in OFFLINE_PANS:
            if OFFLINE_LABEL[kind_name] in remark:
                pan_guess = kind_name
                break
        detail = {"pan_type": pan_guess,
                  "is_unlocked": item_state == "owned",
                  "unlock_points": item_points,
                  "title": (item or {}).get("title") or ""}
    else:
        try:
            detail = _detail_cached(slug, token, context)
        except HavenError as e:
            if _is_quota_err(e):
                return _quota_resolve_result()
            raise
    if _is_invalid_validate(detail):
        return {"error": "resource_invalid", "points_spent": 0,
                "message": "栖影资源校验失效，未解锁未扣分；重新检索再选。"}
    # 磁力/ED2K 与分享同路解锁：转存交本体离线、复制只回链接，
    # 不再要求 TTD OpenAPI 令牌，复制也不再报错
    price_state, price = _price_state(detail)
    owned = price_state == "owned"
    if price_state == "unknown":
        return {"error": "price_changed",
                "message": "栖影价格未知，未解锁未扣分；重新检索确认价格。"}
    if not owned and price > max_points:
        return {"error": "price_changed"}
    # 服务端授权上限取最高允许积分与已确认报价的较小者：
    # 确认前涨价（哪怕仍在限额内）由服务端拒超价，不多扣。
    cap = 0 if owned else min(max_points, price)
    if _quota_exceeded_today(context, token):
        return _quota_resolve_result()
    balance_before = None  # 不再为算扣分多打一次 /me，按报价计
    try:
        data = _api("POST",
                    "/resources/%s/unlock" % urllib.parse.quote(slug, safe=""),
                    token, body={"max_points": cap}, timeout=10,
                    context=context) or {}
    except HavenError as e:
        if e.code == "PRICE_EXCEEDS_LIMIT":
            return {"error": "price_changed"}
        if _is_quota_err(e):
            _mark_quota(context, token)
            return _quota_resolve_result()
        raise
    url, unlock_code = _unlock_url_code(
        data.get("url") or data.get("share_url") or "",
        data.get("access_code") or "")
    if not url:
        raise RuntimeError("解锁未返回链接，未转存；查积分流水确认扣分。")
    balance = data.get("points_left")
    if _is_owned({"is_unlocked": data.get("already_owned")}) \
            or owned or price == 0:
        spent = 0
    elif balance_before is not None and balance is not None:
        spent = max(0, int(balance_before) - int(balance))
    else:
        spent = price
    entry = {"url": url, "title": _title_of(detail) if detail else "",
             "access_code": unlock_code,
             "at": int(time.time())}
    try:
        _update_json(cache_path, {},
                     lambda c: {**(c if isinstance(c, dict) else {}),
                                slug: entry})
    except OSError:
        pass
    if _offline_kind(url):
        return _offline_result(url, provider, action, spent,
                               balance=balance)
    return _share_result(url, provider, spent,
                         unlock_code, balance=balance)


HEX32_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])")
MEDIA_LINK_RE = re.compile(r"/media/(movie|tv)/(\d+)")


def _slug_from_link(link):
    """从栖影链接提取资源 slug。

    频道「直达链接」形如 hdhaven.com/resource/115/<32位hex>，
    32 位 hex 是 slug（UUID）去掉横线，必须补回横线接口才认；
    网页复制的链接可能直接带带横线 UUID。
    """
    link = str(link or "")
    m = UUID_RE.search(link)
    if m:
        return m.group(0).lower()
    m = HEX32_RE.search(link)
    if m:
        h = m.group(0).lower()
        return "%s-%s-%s-%s-%s" % (h[:8], h[8:12], h[12:16], h[16:20], h[20:])
    return ""


_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _season_from_text(s):
    """从正文/集数串提取季号集合：第2季 / S02E01 / Season 2。"""
    s = str(s or "")
    seasons = set()
    for m in re.finditer(r"第\s*(\d+|[一二三四五六七八九十]+)\s*季", s):
        v = m.group(1)
        if v.isdigit():
            seasons.add(int(v))
        elif v in _CN_NUM:
            seasons.add(_CN_NUM[v])
        elif v.startswith("十") and len(v) == 2 and v[1] in _CN_NUM:
            seasons.add(10 + _CN_NUM[v[1]])
        elif v.endswith("十") and len(v) == 2 and v[0] in _CN_NUM:
            seasons.add(_CN_NUM[v[0]] * 10)
    for m in re.finditer(r"(?i)(?:^|[^a-z0-9])S(\d{1,2})(?:E\d|[^0-9]|$)", s):
        seasons.add(int(m.group(1)))
    for m in re.finditer(r"(?i)season\s*(\d{1,2})", s):
        seasons.add(int(m.group(1)))
    return seasons


def _normalize_media_type(v):
    s = str(v or "").strip().lower()
    if s in ("movie", "film", "电影"):
        return "movie"
    if s in ("tv", "series", "剧集", "电视剧", "电视"):
        return "tv"
    return ""


def _norm_title(s):
    return re.sub(r"[\s·・:：,，.。\-_/\\|()（）\[\]【】《》'\"“”‘’]+",
                  "", str(s or "")).lower()


def _row_tmdb(r):
    v = (r or {}).get("tmdb_id")
    if isinstance(v, bool) or v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s if s.isdigit() else ""


def _row_seasons(r):
    seasons = set()
    for key in ("season", "season_number", "season_num"):
        v = _parse_points_value((r or {}).get(key))
        if v:
            seasons.add(v)
    for key in ("episode_range", "title", "remark"):
        seasons |= _season_from_text((r or {}).get(key))
    return seasons


def _row_years(r):
    years = set()
    for key in ("year", "release_year", "first_air_date", "release_date",
                "title", "media_title"):
        for m in re.finditer(r"(?:19|20)\d{2}", str((r or {}).get(key) or "")):
            years.add(m.group(0))
    return years


def _identity_check(info, r, strict_missing=True):
    """正文已知标识作硬条件核对候选行。

    TMDB/媒体类型/季号已知时，候选缺失或冲突直接排除（strict_missing
    为假时只排除明确冲突，供 slug 精确链接路径用）；年份、片名明确
    冲突同样排除。返回 (是否通过, 匹配分, 依据标记 dict)。
    """
    flags = {"title": False, "year": False, "size": False,
             "sharer": False, "episodes": False, "tmdb": False}
    score = 0
    if info.get("tmdb_id"):
        row_tmdb = _row_tmdb(r)
        if row_tmdb != str(info["tmdb_id"]):
            if row_tmdb or strict_missing:
                return False, 0, flags
        else:
            flags["tmdb"] = True
            score += 4
    if info.get("media_type"):
        row_type = _normalize_media_type((r or {}).get("media_type"))
        if row_type != info["media_type"]:
            if row_type or strict_missing:
                return False, 0, flags
    if info.get("season"):
        row_seasons = _row_seasons(r)
        if int(info["season"]) not in row_seasons:
            if row_seasons or strict_missing:
                return False, 0, flags
    if info.get("title"):
        want = _norm_title(info["title"])
        titles = [_norm_title((r or {}).get(k))
                  for k in ("media_title", "title")]
        titles = [t for t in titles if t]
        if want and any(want in t or t in want for t in titles):
            flags["title"] = True
            score += 2
        elif titles:
            return False, 0, flags  # 片名明确对不上，不认领
    if info.get("year"):
        row_years = _row_years(r)
        if str(info["year"]) in row_years:
            flags["year"] = True
            score += 1
        elif row_years:
            return False, 0, flags  # 同名不同年份不认领
    a, b = _size_gb(info.get("size")), _size_gb((r or {}).get("share_size"))
    if a and b and abs(a - b) <= max(0.05, a * 0.02):
        flags["size"] = True
        score += 3
    if info.get("sharer") and \
            (((r or {}).get("user") or {}).get("nickname") or "") \
            == info["sharer"]:
        flags["sharer"] = True
        score += 2
    if info.get("episodes") and (r or {}).get("episode_range") and \
            str(r["episode_range"]) in info["episodes"]:
        flags["episodes"] = True
        score += 1
    return True, score, flags


def _parse_channel_text(text):
    """解析栖影频道消息正文（HDHaven115 等）：片名/TMDB/网盘/大小/分享人。

    转发消息的资源 URL 在 TG 文字链接实体和按钮里，正文只有
    「直达链接」字样；本体若没把实体 URL 交给插件，就靠正文这些
    字段回站内检索认领。只认带频道特征的消息，避免误认领普通聊天。
    """
    text = str(text or "")
    info = {}
    low = text.lower()
    info["feature"] = ("直达链接" in text or "查看资源详情" in text
                       or ("《" in text and "TMDB" in text
                           and ("115网盘" in text or "光鸭" in text
                                or "guangya" in low or "ed2k" in low
                                or "磁力" in text or "magnet" in low)))
    m = re.search(r"《([^》]{1,80})》", text)
    if m:
        title = m.group(1).strip()
        ym = re.search(r"^(.*?)\s*[（(](\d{4})[）)]\s*$", title)
        if ym:
            info["title"] = ym.group(1).strip()
            info["year"] = ym.group(2)
        else:
            info["title"] = title
    m = re.search(r"TMDB\s*[:：]?\s*(\d{2,10})", text)
    if m:
        info["tmdb_id"] = m.group(1)
    head = text[:200]
    head_low = head.lower()
    if "ed2k" in head_low or "电驴" in head:
        info["provider"] = "ed2k"
    elif "磁力" in head or "magnet" in head_low:
        info["provider"] = "magnet"
    elif "115网盘" in head or "[115" in head:
        info["provider"] = "115"
    elif "光鸭" in head or "guangya" in head_low:
        info["provider"] = "guangya"
    m = re.search(r"大小\s*[:：]\s*([\d.]+)\s*(TB|GB|MB)", text, re.I)
    if m:
        info["size"] = "%s %s" % (m.group(1), m.group(2).upper())
    m = re.search(r"分享人\s*[:：]\s*([^\s#,，]+)", text)
    if m:
        info["sharer"] = m.group(1)
    m = re.search(r"集数\s*[:：]\s*([^\n]{1,40})", text)
    if m:
        info["episodes"] = m.group(1).strip()
    m = re.search(r"类型\s*[:：]\s*(电影|剧集|电视剧|movie|tv)",
                  text, re.I)
    if m:
        info["media_type"] = _normalize_media_type(m.group(1))
    seasons = _season_from_text(text)
    if len(seasons) == 1:
        info["season"] = seasons.pop()
        if not info.get("media_type"):
            info["media_type"] = "tv"  # 有季号必是剧集
    if not info.get("year"):
        m = re.search(r"年份\s*[:：]\s*((?:19|20)\d{2})", text)
        if m:
            info["year"] = m.group(1)
    return info


def _size_gb(s):
    m = re.match(r"\s*([\d.]+)\s*(TB|GB|MB)", str(s or ""), re.I)
    if not m:
        return None
    v = float(m.group(1))
    return v * {"TB": 1024, "GB": 1, "MB": 1 / 1024}[m.group(2).upper()]


def _claim_item(item, message, params, pan=""):
    """认领前统一校验：网盘开关与频道目标网盘。返回回执或 item 结果。

    ED2K/磁力条目 provider 是离线目标：频道监控时按频道目标网盘离线
    （115 频道离线到 115、光鸭频道离线到光鸭），机器人转发按设置。
    """
    if not item:
        return {"claimed": True,
                "summary": "栖影资源类型不支持，未解锁未扣分。"}
    want = _canonical_pan((message or {}).get("provider"))
    pan = _canonical_pan(pan)
    if pan in OFFLINE_PANS:
        label = OFFLINE_LABEL[pan]
        if not _offline_enabled(params, pan):
            return {"claimed": True,
                    "summary": "栖影 %s 已在设置关闭，未解锁未扣分。"
                               % (label, label)}
        if want in ED2K_TARGETS:
            item = dict(item, provider=want,
                        remark=(item.get("remark") or "").replace(
                            "%s离线到115" % label,
                            "%s离线到%s" % (label, "115" if want == "115" else "光鸭")).replace(
                            "%s离线到光鸭" % label,
                            "%s离线到%s" % (label, "115" if want == "115" else "光鸭")))
        return {"claimed": True, "item": item}
    if item["provider"] == "115" and not params.get("enable_115", True):
        return {"claimed": True,
                "summary": "栖影 115 已在设置关闭，未解锁未扣分。"}
    if item["provider"] == "guangya" \
            and not params.get("enable_guangya", True):
        return {"claimed": True,
                "summary": "栖影光鸭已在设置关闭，未解锁未扣分。"}
    if want and want != item["provider"]:
        return {"claimed": True,
                "summary": "栖影资源与频道目标网盘不一致，未解锁未扣分。"}
    return {"claimed": True, "item": item}


def _fallback_by_text(message, params, token, context=None):
    """链接拿不到 slug 时，按正文片名/TMDB 回栖影检索认领（只查价）。

    已知 TMDB/类型/季号/目标网盘作硬条件，标识冲突直接排除；
    唯一且依据可靠、明显最佳、价格明确才返回 item 交本体按限额
    解锁；同分、低匹配度或价格未知只回执提示人工确认，不解锁。
    """
    info = _parse_channel_text((message or {}).get("text"))
    name = info.get("title") or "栖影资源"
    # /media/<type>/<tmdb_id> 链接提供 TMDB 编号与媒体类型；
    # 正文、链接、本体结构化字段之间标识冲突时不自动认领。
    conflict = False
    for link in (message or {}).get("links") or []:
        m = MEDIA_LINK_RE.search(str(link))
        if not m:
            continue
        info["feature"] = True
        if info.get("tmdb_id") and info["tmdb_id"] != m.group(2):
            conflict = True
        if info.get("media_type") and info["media_type"] != m.group(1):
            conflict = True
        info.setdefault("tmdb_id", m.group(2))
        info.setdefault("media_type", m.group(1))
    for key, val in (("tmdb_id", str((message or {}).get("tmdb_id") or "")),
                     ("media_type", _normalize_media_type(
                         (message or {}).get("media_type"))),
                     ("season", _parse_points_value(
                         (message or {}).get("season")) or ""),
                     ("year", str((message or {}).get("year") or ""))):
        if not val:
            continue
        if info.get(key) and str(info[key]) != str(val):
            conflict = True
        info.setdefault(key, val)
    if conflict:
        return {"claimed": True,
                "summary": "栖影《%s》正文与链接标识冲突，未解锁未扣分；"
                           "请人工确认后去影视探索手动选。" % name}
    if not info.get("feature") or not (info.get("tmdb_id") or info.get("title")):
        return None
    if info.get("provider") in OFFLINE_PANS \
            and not _offline_enabled(params, info["provider"]):
        return {"claimed": True,
                "summary": "栖影《%s》%s 已在设置关闭，"
                           "未解锁未扣分。"
                           % (name, OFFLINE_LABEL[info["provider"]])}
    # want=频道目标网盘（115/光鸭）或正文网盘；离线类正文时只找该类型，
    # 离线目标由频道目标/设置决定。
    want = _canonical_pan((message or {}).get("provider")) \
        or info.get("provider") or ""
    text_pan = info.get("provider") or ""
    qs = {"page": 1, "page_size": 30, "sort": "newest"}
    if info.get("tmdb_id"):
        qs["tmdb_id"] = info["tmdb_id"]
    else:
        qs["q"] = info["title"][:100]
    if info.get("media_type"):
        qs["type"] = info["media_type"]
    if info.get("season"):
        qs["season"] = int(info["season"])
    if text_pan in OFFLINE_PANS:
        qs["pan"] = text_pan
    elif want in PAN_QUERY and not _any_offline_enabled(params):
        qs["pan"] = PAN_QUERY[want]
    # 正文认领检索走与影视探索同一缓存，重复消息不重复打接口
    cache_path = _scoped_path(context, "fallback_cache.json", token=token)
    cache = _load_json(cache_path, {})
    ckey = json.dumps(qs, sort_keys=True, ensure_ascii=False)
    chit = cache.get(ckey) or {}
    if chit.get("rows") is not None and time.time() - chit.get("at", 0) < 1800:
        data = {"items": chit["rows"]}
    elif _quota_exceeded_today(context, token):
        return _quota_message_result()
    else:
        try:
            data = _api("GET", "/resources?" + urllib.parse.urlencode(qs),
                        token, timeout=8, context=context)
        except Exception as e:
            if _is_quota_err(e):
                _mark_quota(context, token)
                return _quota_message_result()
            return {"claimed": True,
                    "summary": "栖影《%s》站内检索失败（%s），"
                               "未解锁未扣分。" % (name, e)}
        rows0 = data if isinstance(data, list) else (data.get("items") or [])
        def _put_fb(cache):
            if not isinstance(cache, dict):
                cache = {}
            cache[ckey] = {"at": time.time(), "rows": rows0}
            if len(cache) > 50:
                for k in sorted(cache, key=lambda k: cache[k].get("at", 0))[:-50]:
                    cache.pop(k, None)
            return cache
        try:
            _update_json(cache_path, {}, _put_fb)
        except OSError:
            pass
    rows = data if isinstance(data, list) else (data.get("items") or [])
    scored = []
    for r in rows:
        if not isinstance(r, dict) or _is_invalid_validate(r):
            continue
        pan = _canonical_pan(r.get("pan_type"))
        # 正文写了网盘就只认该网盘（光鸭/guangya 同一网盘）；
        # 正文 115/光鸭时 ED2K/磁力同片不顶替，避免频道 115
        # 消息转成离线下载。目标网盘不一致同样排除。
        if text_pan and _canonical_pan(pan) != _canonical_pan(text_pan):
            continue
        if pan in OFFLINE_PANS and not _offline_enabled(params, pan):
            continue
        item = _quote_item(r, params,
                           target_override=want if want in ED2K_TARGETS else None)
        if not item:
            continue
        if want in ED2K_TARGETS and pan not in OFFLINE_PANS \
                and item["provider"] != want:
            continue
        # 已知 TMDB/类型/季号/目标网盘作硬条件，标识冲突直接排除，
        # 唯一候选也不能认领错误作品。
        ok, score, flags = _identity_check(info, r)
        if not ok:
            continue
        scored.append((score, item, pan, flags))
    if not scored:
        return {"claimed": True,
                "summary": "栖影《%s》站内没找到标识一致的对应资源，"
                           "未解锁未扣分；请人工确认后去影视探索手动选。"
                           % name}
    scored.sort(key=lambda x: -x[0])
    best = scored[0]
    # 同分/接近同分分不清是哪条，只提示人工确认，不交本体解锁。
    if len(scored) > 1 and best[0] - scored[1][0] < 2:
        return {"claimed": True,
                "summary": "栖影《%s》有多条接近匹配，未解锁未扣分；"
                           "请人工确认后去影视探索手动选。" % name}
    # 缺少可靠依据（低匹配度）同样不自动认领：有 TMDB 须另有
    # 片名/大小/分享人佐证；无 TMDB 须片名对上且有年份/大小/
    # 分享人之一佐证。
    flags = best[3]
    if info.get("tmdb_id"):
        # 纯 /media 链接只有 TMDB+类型：候选唯一时标识已定死可认领，
        # 多条同片资源分不清版本/价格时仍要片名/大小/分享人佐证。
        reliable = flags["tmdb"] and (flags["title"] or flags["size"]
                                      or flags["sharer"]
                                      or len(scored) == 1)
    else:
        reliable = flags["title"] and (flags["year"] or flags["size"]
                                        or flags["sharer"]) \
            and best[0] >= 4
    if not reliable:
        return {"claimed": True,
                "summary": "栖影《%s》匹配依据不足，未解锁未扣分；"
                           "请人工确认后去影视探索手动选。" % name}
    item, pan = best[1], best[2]
    # 价格未知先查详情确认，仍未知或详情标识对不上不交本体解锁。
    if not item.get("points_known"):
        try:
            detail = _detail_cached(item["slug"], token, context)
        except Exception as e:
            if _is_quota_err(e):
                _mark_quota(context, token)
                return _quota_message_result()
            return {"claimed": True,
                    "summary": "栖影《%s》价格未知且详情查询失败（%s），"
                               "未解锁未扣分；请人工确认。" % (name, e)}
        if _is_invalid_validate(detail):
            return {"claimed": True,
                    "summary": "栖影《%s》资源校验失效，未解锁未扣分；"
                               "重新检索再选。" % name}
        ok, _score, _flags = _identity_check(info, detail)
        detail_item = _quote_item(
            detail, params,
            target_override=want if want in ED2K_TARGETS else None)
        if not ok or not detail_item \
                or _canonical_pan(detail.get("pan_type")) \
                != _canonical_pan(pan) \
                or not detail_item.get("points_known"):
            return {"claimed": True,
                    "summary": "栖影《%s》价格未知，未解锁未扣分；"
                               "请人工确认后去影视探索手动选。" % name}
        item = detail_item
    return _claim_item(item, message, params, pan=pan)


def _supported_links(message):
    """收集栖影站内链接：links 字段 + 正文里粘贴的 URL。

    只认 hdhaven.com（或相对路径）的 /resource/ 与 /media/ 链接，
    外站 UUID 不误认领。返回 (slug 列表, [(media_type, tmdb_id)], 全部链接)。"""
    links = [str(x) for x in ((message or {}).get("links") or []) if x]
    for url in re.findall(r"https?://[^\s<>\"']+", str((message or {}).get("text") or "")):
        if url not in links:
            links.append(url)
    slugs, medias = [], []
    for link in links:
        host = urllib.parse.urlsplit(link).netloc.lower()
        if host and host not in ("hdhaven.com", "www.hdhaven.com"):
            continue
        if "/resource" in link or "/resources" in link:
            slug = _slug_from_link(link)
            if slug and slug not in slugs:
                slugs.append(slug)
        m = MEDIA_LINK_RE.search(link)
        if m and (m.group(1), m.group(2)) not in medias:
            medias.append((m.group(1), m.group(2)))
    return slugs, medias, links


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


def _bot_actual_name(item):
    """条目实际作品名：优先 media_title/movie_title，缺失时从资源名
    剥掉集数与规格词兜底（原词检索逐条命名，不全用搜索词）。"""
    for key in ("media_title", "movie_title"):
        name = " ".join(str((item or {}).get(key) or "").split()).strip()
        if name:
            return name
    name = " ".join(str((item or {}).get("title") or "").split()).strip()
    name = re.sub(r"第\s*\d{1,2}\s*季\s*第?\s*\d{1,4}\s*集", " ", name)
    name = re.sub(
        r"(?<![A-Za-z0-9])(?:S\d{1,2})?E\d{1,4}"
        r"(?:\s*[-~至]\s*(?:S\d{1,2})?E?\d{1,4})?(?!\d)"
        r"|全\s*\d{1,4}\s*集|(?:第|更新至)\s*\d{1,4}"
        r"(?:\s*[-~至]\s*\d{1,4})?\s*集", " ", name, flags=re.I)
    name = re.sub(
        r"(?<![A-Za-z0-9])(?:4320p|2160p|1080p|720p|480p|[248]k|DV|DoVi|"
        r"HDR(?:10\+?)?|WEB[-.]?DL|WEBRip|BluRay|REMUX|HEVC|AV1|"
        r"H\.?26[45])(?![A-Za-z0-9])|杜比视界", " ", name, flags=re.I)
    name = re.sub(r"(?<![\d.])(?:\d+(?:\.\d+)?)\s*(?:TB|GB|MB)(?![A-Za-z])",
                  " ", name, flags=re.I)
    return " ".join(name.split()).strip(" ·-_/|")


def _bot_title(item, query_title, media_type="", year="", *, grouped=False,
               raw=False):
    """片名与集数在前；离线方式和报价提示始终保留，规格按剩余宽度取舍。

    原词检索（raw=True）逐条用实际作品名+年份+类型命名，不全用
    搜索词；TMDB 匹配模式仍用规范片名。"""
    item = item or {}
    source = (_bot_actual_name(item) if raw else "") or query_title \
        or _bot_actual_name(item) or "栖影资源"
    clean = "".join(c for c in " ".join(str(source).split())
                    if unicodedata.category(c) not in ("Cc", "Cf"))
    name, typed_year = _tmdb_parse_args(clean)
    name = name or "资源"
    text = " ".join(str(item.get(k) or "") for k in ("title", "remark"))
    ep = _bot_episode(text)
    kind = _canonical_media_type(
        item.get("media_type") if raw and item.get("media_type")
        else media_type or item.get("media_type"))
    movie = kind == "movie"
    tv = kind == "tv"
    y = str((item.get("year") or typed_year or year) if raw
            else (year or item.get("year") or typed_year) or "")
    show_year = bool(re.fullmatch(r"(?:19|20)\d{2}", y))
    date = "(%s)" % y if show_year else ""
    rtype = str(item.get("resource_type") or item.get("pan_type") or "").lower()
    route = {"magnet": "磁力", "ed2k": "ED2K"}.get(rtype, "")
    state = "价格未知" if item.get("points_known") is False else (
        "✓" if _is_owned(item) else "")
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
    if not ep and media and not raw:
        ep = media

    limit = 28
    hdr = "DV" if re.search(r"(?<![A-Za-z])(?:DV|DoVi)(?![A-Za-z])|杜比视界", text, re.I) else (
        "HDR10+" if re.search(r"HDR10\+", text, re.I) else (
            "HDR" if re.search(r"(?<![A-Za-z])HDR(?![A-Za-z0-9])", text, re.I) else ""))
    def suffix():
        # 原词模式类型词进规格段：集数/画质被宽度挤掉时类型仍保留
        bits = ((media,) if raw and media else ()) \
            + (quality, hdr, route, state)
        specs = " ".join(v for v in bits if v)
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
    """机器人 /hdhaven 片名 只读检索：先 TMDB 匹配再搜索，匹配不到按片名搜。

    context 带 read_only=True、max_points=0：只查价返回 resolve
    条目（title/slug/provider/unlock_points/points_known），绝不
    解锁、绝不扣分、不顺带补签；用户在机器人点选后本体才按
    消息限额调 resolve_resource。额度满走 error_code=
    quota_exceeded+retry_after（未扣分）；未授权回 unauthorized。
    """
    if str(command or "").strip().lower() != "hdhaven":
        raise ValueError("未知命令：%s" % command)
    title, raw, page = _bot_args(args)
    if not title:
        hint = "请输入片名，例如 /hdhaven 庆余年。也可加年份或使用 /hdhaven 原词 庆余年。"
        return {"items": [], "message": hint, "summary": hint}
    context = dict(context or {})
    context["read_only"] = True
    context["max_points"] = 0
    params = _ctx_params(None, context)
    # TMDB、同名候选、翻页与重试共用整条命令的时间预算。
    deadline = time.time() + 11.5
    cands = [] if raw else _tmdb_candidates(title)
    groups = _tmdb_ambiguous(title, cands)
    show_year = bool(groups or _tmdb_parse_args(title)[1])
    if groups:
        queries = [_tmdb_query(title, context.get("source_id") or "hdhaven",
                               match=g) for g in groups]
    elif cands:
        queries = [_tmdb_query(title, context.get("source_id") or "hdhaven",
                               match=cands[0])]
    else:
        queries = [_tmdb_query(title, context.get("source_id") or "hdhaven",
                               match={})]
    deduped, seen, first_err, error_result = [], set(), None, None
    group_rows = []  # (该组全部条目, 本页实际消费到的下标) 判下一页用
    per = 20 // len(queries)
    offset = (page - 1) * per
    # 同名多组并行查：协议一层按钮须一次回全部组，串行三组
    # 每组一个外部请求约 1 秒叠加；并行后只剩最慢一组。
    # 每组独立 context 副本共用整条 deadline，结果按组序合并，
    # 错误/额度语义与串行一致。缓存与额度计数均有文件锁。
    def _fetch(query):
        ctx = dict(context)
        ctx["_bot_deadline"] = deadline
        try:
            return search_resources(query, params, ctx), None
        except (HavenError, RuntimeError) as e:
            return None, e

    if len(queries) > 1 and time.time() < deadline:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=len(queries)) as pool:
            fetched = list(pool.map(_fetch, queries))
    else:
        fetched = [_fetch(q) for q in queries]
    for query, (result, err) in zip(queries, fetched):
        if err is not None:
            # 并行分组一撞额度不整轮空错误：先记下，保留其他组
            # 已成功的只读结果合并；全组无结果才回额度错误。
            # 不为补齐失败组新增任何付费/计额度调用。
            if first_err is None and error_result is None:
                if _is_quota_err(err):
                    error_result = _quota_search_result()
                else:
                    first_err = err
            continue
        if isinstance(result, dict) and result.get("error_code"):
            if first_err is None and error_result is None:
                error_result = result
            continue
        rows = list((result or {}).get("items") or [])
        taken, consumed = 0, offset
        for idx in range(offset, len(rows)):
            if taken >= per:
                break
            consumed = idx + 1
            it = rows[idx]
            slug = str((it or {}).get("slug") or "")
            if slug and slug in seen:
                continue
            seen.add(slug)
            entry = dict(it)
            entry["title"] = _bot_title(entry, query.get("title") or title,
                                        query.get("media_type"),
                                        query.get("year"), grouped=show_year,
                                        raw=raw)
            deduped.append(entry)
            taken += 1
        group_rows.append((rows, consumed))
    if deduped:
        has_next = False
        if page < 5:
            seen_up_to = {str((it or {}).get("slug") or "")
                          for rows, consumed in group_rows
                          for it in rows[:consumed]}
            has_next = any(
                str((it or {}).get("slug") or "") not in seen_up_to
                for rows, _consumed in group_rows
                for it in rows[offset + per:offset + 2 * per])
        items, text = _bot_numbered(deduped[:20], title, "栖影",
                                    "hdhaven", page, has_next=has_next,
                                    raw=raw)
        if error_result is not None and \
                error_result.get("error_code") == "quota_exceeded":
            text += "\n⚠️ 部分分组今日额度用完，结果可能不全，未扣分。"
        return {"items": items, "summary": text, "message": text}
    if error_result is not None:
        return error_result
    if first_err is not None:
        e = first_err
        if isinstance(e, HavenError):
            if str(e.code or "").upper() in ("UNAUTHORIZED", "HTTP_401",
                                             "HTTP_403"):
                return {"items": [], "error_code": "unauthorized"}
            raise e
        if "未授权" in str(e):
            return {"items": [], "error_code": "unauthorized"}
        raise e
    return {"items": []}

def handle_message(message, context):
    """机器人/频道转发栖影资源：只识别查价返回 item，不在消息内解锁。

    本体按用户设置的单次/每日积分限额检查后，再调 resolve_resource。
    先识别站内链接（/resource/<slug> 精确资源、/media/<类型>/<TMDB>
    纯链接也能进检索），再决定是否需要正文兜底；多链接标识冲突
    不自动认领。链接缺失时按正文片名+TMDB 回站内检索认领。
    """
    context = context or {}
    params = _ctx_params(None, context)
    slugs, medias, links = _supported_links(message)
    info = _parse_channel_text((message or {}).get("text"))
    if not slugs and not medias and not info.get("feature"):
        return None
    token = _token(params, context)
    if not token:
        return {"claimed": True,
                "summary": "栖影未授权，未解锁未扣分。"}
    _maybe_checkin(params, context)
    message = dict(message or {}, links=links)
    # 多链接标识冲突（两个不同资源 / 两个不同作品）不自动认领
    if len(slugs) > 1 or len(medias) > 1:
        return {"claimed": True,
                "summary": "栖影消息里有多个不同资源链接，未解锁未扣分；"
                           "请人工确认后去影视探索手动选。"}
    slug = slugs[0] if slugs else ""
    if slug:
        try:
            detail = _detail_cached(slug, token, context)
            if _is_invalid_validate(detail):
                return {"claimed": True,
                        "summary": "栖影资源校验失效，未解锁未扣分；"
                                   "重新检索再选。"}
            item = _quote_item(detail, params)
            # 价格未知（详情已查仍未知）或与正文/链接标识明确冲突时，
            # 不交本体自动解锁，只回执提示人工确认。
            if item and not item.get("points_known"):
                return {"claimed": True,
                        "summary": "栖影资源价格未知，未解锁未扣分；"
                                   "请人工确认后去影视探索手动选。"}
            hard = {k: info[k] for k in
                    ("tmdb_id", "media_type", "season") if info.get(k)}
            if medias:
                if hard.get("tmdb_id") and hard["tmdb_id"] != medias[0][1] \
                        or hard.get("media_type") \
                        and hard["media_type"] != medias[0][0]:
                    return {"claimed": True,
                            "summary": "栖影资源与链接标识冲突，"
                                       "未解锁未扣分；请人工确认。"}
                hard.setdefault("tmdb_id", medias[0][1])
                hard.setdefault("media_type", medias[0][0])
            if item and hard:
                # slug 本身是精确标识，只拦 TMDB/类型/季号的明确
                # 冲突，不因详情标题/年份写法不同误拦。
                ok, _s, _f = _identity_check(hard, detail,
                                             strict_missing=False)
                if not ok:
                    return {"claimed": True,
                            "summary": "栖影资源与正文标识冲突，"
                                       "未解锁未扣分；请人工确认。"}
            return _claim_item(item, message, params,
                               pan=_canonical_pan(detail.get("pan_type")))
        except Exception as e:
            if _is_quota_err(e):
                return _quota_message_result()
            fb = _fallback_by_text(message, params, token, context)
            if fb:
                return fb
            return {"claimed": True,
                    "summary": "栖影查价失败（%s），未解锁未扣分。" % e}
    return _fallback_by_text(message, params, token, context)


# ---------- 插件页运行 ----------

def _heartbeat(context):
    try: _save_json(_data_dir(context) / "heartbeat.json", {"at": int(time.time())})
    except Exception: pass

def _reset_saved_action(context):
    """保存的运行动作永远纠正回定时签到，防心跳重复执行按钮动作。

    返回是否已确认纠正（写后读回核对）；失败返回 False，调用方
    必须如实提示，不能假装已纠正。"""
    try:
        doc = _page_load_doc(context, strict=True)
        params = dict(doc.get("params") or {})
        if params.get("action") == "scheduled":
            return True
        params["action"] = "scheduled"
        doc["params"] = params
        path = _page_settings_path(context)
        tmp = path.with_suffix(".tmp.%s" % os.getpid())
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        saved = (_page_load_doc(context, strict=True)
                 .get("params") or {}).get("action")
        return saved == "scheduled"
    except Exception:
        return False

def run(params, context):
    params = params or {}
    action = params.get("action") or "scheduled"
    result = None
    try:
        result = _run_inner(params, context, action)
    finally:
        if action != "scheduled" and not _reset_saved_action(context):
            warn = "（保存的运行动作未能自动纠正，请手动改回「定时签到」保存。）"
            if isinstance(result, dict) and result.get("message"):
                result["message"] += warn
                for ui in result.get("ui") or []:
                    if isinstance(ui, dict) and ui.get("text"):
                        ui["text"] += warn
                        break
    return result


def _run_inner(params, context, action):
    if action == "checkin":
        msg = _checkin(params, context, scheduled=False)
    elif action == "scheduled":
        _heartbeat(context)
        if not _token(params, context):
            return {"message": "栖影未授权，心跳跳过（去基础配置登录）。",
                    "ui": [{"type": "alert",
                            "text": "栖影未授权，心跳跳过（去基础配置登录）。",
                            "style": {"tone": "warning"}}]}
        msg = _checkin(params, context, scheduled=True)
        try:
            retry_msg = _retry_pending(params, context)
        except Exception:
            retry_msg = ""
        if retry_msg:
            msg = retry_msg + msg
    elif action == "notify_test":
        msg = _notify_test(params, context)
    else:  # test
        me = _api("GET", "/me", _require_token(params, context), timeout=15)
        _remember_quota_limit(context, me.get("api_daily_limit"),
                              _token(params, context) or None)
        if me.get("checkin_today"):
            _remember_checkin_today(context, params=params)
        level = (me.get("level") or {}).get("name") or ""
        msg = ("连接正常：栖影账号 %s%s，积分 %s，今日%s签到，%s。" % (
            me.get("nickname"), ("（%s）" % level) if level else "",
            me.get("points"), "已" if me.get("checkin_today") else "未",
            _quota_usage_text(context, me.get("api_daily_limit"),
                              _token(params, context) or None)))
    return {"message": msg,
            "ui": [{"type": "alert", "text": msg, "style": {"tone": "success"}}]}


def _page_status(params, context):
    lines = []
    lines.append("栖影授权：" + ("已授权" if _token(params, context) else "未授权，去基础配置登录"))
    state = _load_json(_scoped_path(context, "checkin.json", params=params), {})
    done = isinstance(state, dict) and (
        state.get("last_checkin_date") == _today() or state.get("last_date") == _today())
    lines.append("今日签到：" + ("已签" if done else "未签（本地记录）"))
    lines.append(_quota_usage_text(
        context, token=_token(params, context) or None))
    pans = [label for name, label in (("enable_115", "115"),
            ("enable_guangya", "光鸭"), ("enable_ed2k", "ED2K"),
            ("enable_magnet", "磁力")) if params.get(name, True)]
    if pans:
        extra = ""
        if params.get("enable_ed2k", True) or params.get("enable_magnet", True):
            extra = "（离线到 %s）" % ("光鸭" if _ed2k_target(params) == "guangya" else "115")
        lines.append("资源启用：" + " · ".join(pans) + extra)
    else:
        lines.append("资源启用：全部关闭，去设置开启")
    lines.append("OpenAPI 令牌：" + (
        "已保存（仅签到通知用）" if str(params.get("ttd_token") or "").strip()
        else "未填（签到不发机器人通知，去「我的插件 → 栖影」填）"))
    ms = _message_settings(params)
    if ms.get("available"):
        lines.append("机器人 /hdhaven：" + ("开" if ms["bot"] else "关，在下方设置打开")
                     + " · 频道监控：" + ("开" if ms["channel"] else "关")
                     + "（单条 %d / 每日 %d）" % (ms["max_points"], ms["daily_points"]))
    else:
        lines.append("机器人 /hdhaven：未知（" + ms.get("error", "") + "）")
    act_ok = params.get("action") in (None, "scheduled")
    lines.append("定时自检 ①运行动作：" + ("定时签到 ✓" if act_ok
                 else "✗ 当前为「%s」，未能自动纠正，请手动改回定时签到保存"
                      % params.get("action")))
    lines.append("定时自检 ②自动签到：" + ("开 ✓" if params.get("auto_checkin", True) else "关 ✗ 去基础配置栖影设置卡或「我的插件→栖影」打开保存"))
    hb = _load_json(_data_dir(context) / "heartbeat.json", {})
    at = hb.get("at") if isinstance(hb, dict) else None
    if at and time.time() - at < 660:
        lines.append("定时自检 ③心跳计划：定时动作 %d 分钟前跑过 ✓" % max(0,int((time.time()-at)//60)))
    elif at:
        lines.append("定时自检 ③心跳计划：%d 分钟没跑 ✗ 检查插件是否启用、定时计划是否暂停" % int((time.time()-at)//60))
    else:
        lines.append("定时自检 ③心跳计划：还没跑过，启用后每 5 分钟自动跑（已有同周期手动计划自动沿用）")
    return lines


def _page_extra_inner(action, payload, context):
    params = _page_params(context)
    if action == "test":
        me = _api("GET", "/me", _require_token(params, context), timeout=12)
        _remember_quota_limit(context, me.get("api_daily_limit"),
                              _token(params, context) or None)
        if me.get("checkin_today"):
            _remember_checkin_today(context, params=params)
        level = (me.get("level") or {}).get("name") or ""
        return {"message": "连接正常：栖影账号 %s%s，积分 %s，今日%s签到，%s。"
                % (me.get("nickname"), ("（%s）" % level) if level else "",
                   me.get("points"), "已" if me.get("checkin_today") else "未",
                   _quota_usage_text(context, me.get("api_daily_limit"),
                              _token(params, context) or None)),
                "status": _page_status_lines(params, context)}
    if action == "checkin":
        return {"message": _checkin(params, context, scheduled=False),
                "status": _page_status_lines(params, context)}
    if action == "notify_test":
        return {"message": _notify_test(params, context)}
    return None


def _page_extra(action, payload, context):
    result = None
    try:
        result = _page_extra_inner(action, payload, context)
    finally:
        if not _reset_saved_action(context) \
                and isinstance(result, dict) and result.get("message"):
            result["message"] += \
                "（保存的运行动作未能自动纠正，请手动改回「定时签到」保存。）"
    return result


# ---------- 侧边栏设置页（与插件表单同一份 settings.json） ----------
_PAGE_FIELDS = [('action', 'select', 'scheduled', ['test', 'checkin', 'scheduled', 'notify_test']), ('enable_115', 'boolean', True, None), ('enable_guangya', 'boolean', True, None), ('enable_ed2k', 'boolean', True, None), ('enable_magnet', 'boolean', True, None), ('ed2k_target', 'select', '115', ['115', 'guangya']), ('auto_checkin', 'boolean', True, None), ('checkin_mode', 'select', 'normal', ['normal', 'gamble']), ('checkin_time', 'text', '00:05', None), ('notify_checkin', 'boolean', True, None), ('ttd_token', 'secret', '', None)]


def _page_settings_path(context):
    return Path((context or {}).get("data_dir") or ".").parent / "settings.json"


def _page_load_doc(context, strict=False):
    """读 settings.json：utf-8-sig 兼容带/不带 BOM（第五轮复查 E）。
    文件不存在返回空；读取/格式错误 strict 时抛错禁止写回覆盖原文件，
    非 strict 返回空供只读状态页展示（原文件不动）。"""
    path = _page_settings_path(context)
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except Exception as e:
        if strict:
            raise ValueError(
                "设置文件读取失败或已损坏（%s），已保留原文件不覆盖；"
                "请修复或删除 settings.json 后再保存。" % e)
        return {}
    if not isinstance(doc, dict):
        if strict:
            raise ValueError(
                "设置文件格式损坏（不是对象），已保留原文件不覆盖；"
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
    params = dict((_page_load_doc(context).get("params") or {}))
    for k, v in ((context or {}).get("params") or {}).items():
        params.setdefault(k, v)
    return params


def _page_public(params):
    values, saved = {}, {}
    for name, kind, default, _extra in _PAGE_FIELDS:
        if kind == "secret":
            saved[name] = bool(str(params.get(name) or "").strip())
        else:
            v = params.get(name)
            values[name] = default if v is None else v
    return values, saved


def _page_status_lines(params, context):
    fn = globals().get("_page_status")
    if not fn:
        return []
    try:
        return fn(params, context) or []
    except Exception:
        return []


def _page_panel(params, context):
    """侧栏结构化面板数据：全读本地真实状态，不打接口、不编造。

    账号昵称/等级/积分来自 /me 缓存（token.json，须与当前令牌同账号，
    带 status_at 供前端标注更新时间）；额度为本地计数+已知上限；
    签到为本地 checkin.json；心跳为 heartbeat.json。缺失项给 None，
    前端隐藏对应元素，不拿占位值凑数。令牌只回已保存布尔，不回真值。
    """
    token = _token(params, context)
    saved = _load_json(_data_dir(context) / "token.json", {})
    if not isinstance(saved, dict) or not token \
            or saved.get("access_token") != token:
        saved = {}
    level_obj = saved.get("level") if isinstance(saved.get("level"), dict) else {}
    level = level_obj.get("name") if level_obj else saved.get("level")
    try:
        points = int(saved["points"]) if saved.get("points") is not None else None
    except (TypeError, ValueError):
        points = None
    state = _load_json(_scoped_path(context, "checkin.json", params=params), {})
    if not isinstance(state, dict):
        state = {}
    last = state.get("last_checkin_date") or state.get("last_date") or None
    try:
        streak = int(state["streak"]) if state.get("streak") is not None else None
    except (TypeError, ValueError):
        streak = None
    used, limit = _quota_usage(context, token=token or None)
    hb = _load_json(_data_dir(context) / "heartbeat.json", {})
    hb_at = hb.get("at") if isinstance(hb, dict) else None
    try:
        hb_at = int(hb_at) if hb_at else None
    except (TypeError, ValueError):
        hb_at = None
    return {
        "authorized": bool(token),
        "nickname": saved.get("nickname") or None,
        "level": str(level) if level else None,
        "points": points,
        "account_at": saved.get("status_at") or None,
        "checkin": {
            "done": last == _today(),
            "last_date": last,
            "streak": streak,
            "auto": bool(params.get("auto_checkin", True)),
            "mode": "gamble" if params.get("checkin_mode") == "gamble" else "normal",
            "time": params.get("checkin_time") or "00:05",
            "notify": bool(params.get("notify_checkin", True)),
        },
        "quota": {
            "used": used,
            "limit": limit,
            "remaining": max(0, limit - used) if limit is not None else None,
            "exceeded": bool(token) and _quota_exceeded_today(context, token),
        },
        "resources": [
            {"label": label, "on": bool(params.get(name, True))}
            for name, label in (("enable_115", "115"),
                                ("enable_guangya", "光鸭"),
                                ("enable_ed2k", "ED2K"),
                                ("enable_magnet", "磁力"))],
        "offline_target": ("光鸭" if _ed2k_target(params) == "guangya" else "115"),
        "token_saved": bool(str(params.get("ttd_token") or "").strip()),
        "message_settings": _message_settings(params),
        "heartbeat_at": hb_at,
    }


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
        if s.get("key") == "plugin:ttd-hdhaven:hdhaven" or (
                s.get("plugin_id") == "ttd-hdhaven"
                and s.get("source_id", s.get("id")) == "hdhaven"):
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
            "max_points": _int("max_points", "single", default=10),
            "daily_points": _int("daily_points", "daily", default=500)}
    _MSG_CACHE[cache_key] = (time.time(), result)
    return dict(result)


def _message_values(ms):
    if ms and ms.get("available"):
        return {"msg_bot": ms["bot"], "msg_channel": ms["channel"],
                "msg_max_points": ms["max_points"],
                "msg_daily_points": ms["daily_points"]}
    return {"msg_bot": False, "msg_channel": False,
            "msg_max_points": 10, "msg_daily_points": 500}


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
        "http://127.0.0.1:12366/api/toolbox/plugins/ttd-hdhaven/media-sources/hdhaven",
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
    return "机器人 /hdhaven %s、频道监控 %s，已同步本体。" % (
        "开" if desired["bot"] else "关",
        "开" if desired["channel"] else "关")


def _page_get(context):
    # 第五轮复查 E：状态查询只读，不纠正动作、不写回 settings.json
    params = _page_params(context)
    values, saved = _page_public(params)
    ms = _message_settings(params)
    values.update(_message_values(ms))
    status = _page_status_lines(params, context)
    err = _page_settings_error(context)
    if err:
        status = ["设置文件读取失败/损坏：原文件已保留未覆盖，请修复后"
                  "再保存。"] + status
    try:
        panel = _page_panel(params, context)
    except Exception:
        panel = None
    return {"values": values, "secret_saved": saved, "status": status,
            "message_settings": ms, "panel": panel}


def _page_save(payload, context):
    payload = payload or {}
    doc = _page_load_doc(context, strict=True)  # 损坏时拒绝覆盖原文件
    new = dict(doc.get("params") or {})
    for k, v in ((context or {}).get("params") or {}).items():
        new.setdefault(k, v)
    for name, kind, default, extra in _PAGE_FIELDS:
        if kind == "secret":
            if payload.get("clear_" + name):
                new[name] = ""
            elif str(payload.get(name) or "").strip():
                new[name] = str(payload[name]).strip()
            continue
        if name not in payload:
            continue
        v = payload[name]
        if kind == "boolean":
            if isinstance(v, str):
                v = v.strip().lower() in ("true", "1", "yes", "on")
            new[name] = bool(v)
        elif kind == "number":
            try:
                v = default if v in (None, "") else int(float(v))
            except (TypeError, ValueError):
                raise ValueError("%s 必须是数字。" % name)
            lo, hi = extra
            if v < lo or v > hi:
                raise ValueError("%s 超出范围（%d–%d）。" % (name, lo, hi))
            new[name] = v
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
    sync_msg = _sync_message_settings(new, payload)
    new["action"] = "scheduled"  # 动作自动纠正，保存永远是定时签到
    doc["params"] = new
    doc["saved_at"] = int(time.time())
    path = _page_settings_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.%s" % os.getpid())
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    values, saved = _page_public(new)
    ms = _message_settings(new)
    values.update(_message_values(ms))
    try:
        panel = _page_panel(new, context)
    except Exception:
        panel = None
    return {"message": "设置已保存" + (sync_msg or ""), "values": values,
            "secret_saved": saved, "message_settings": ms, "panel": panel,
            "status": _page_status_lines(new, context)}


def handle_page_action(action, payload, context):
    payload = payload or {}
    if action == "get_settings":
        return _page_get(context)
    if action == "save_settings":
        return _page_save(payload, context)
    fn = globals().get("_page_extra")
    if fn:
        r = fn(action, payload, context)
        if r is not None:
            return r
    raise ValueError("未知页面动作：%s" % action)
