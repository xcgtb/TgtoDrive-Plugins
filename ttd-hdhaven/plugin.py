"""栖影 HDHaven 站点适配插件（作者 β）。

影视探索站点接入（与 Re0 并排）+ 每日自动签到（普通/赌狗可选、时间可设、机器人通知）。
每位用户授权自己的栖影账号，积分花自己的。v0.4.4 恢复手动粘贴授权兜底（内网 http 用户用），基础配置 OAuth 为主路。v0.4.0 起适配 TgtoDrive 新插件协议：
基础配置 OAuth 自动授权；检索只读查价、绝不扣分，
付费资源显示积分，用户点转存/复制并确认后才按需解锁扣分；机器人/频道转发
栖影资源链接可识别查价，由本体按单次/每日限额决定是否解锁转存。
应用凭证由分发包内置（栖影应用审核要求），用户 Token 只存本机。
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# 打包时由构建脚本注入真实值；源码仓库里保持占位。
CLIENT_ID = "aeb13342-38f4-447d-aa45-6fad0fc45a21"
APP_KEY = "hda_c1c8ea3ac047f764321213709e827b75ec74feb12a1af12ed63652557b7f4e21"

API = "https://hdhaven.com/api/openapi/v1"
TOKEN_URL = "https://hdhaven.com/api/openapi/oauth/token"
AUTHORIZE_URL = "https://hdhaven.com/oauth/authorize"
# 手动兜底专用：授权后跳到此地址，用户复制地址栏完整链接粘贴回来。
# 基础配置 OAuth 主路不用它，回调地址由本体写入 context。
MANUAL_REDIRECT_URI = "https://example.com/hdhaven-callback"
SCOPES = "account:read checkin:write resources:read resources:unlock"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
PAN_OK = {"115", "光鸭", "guangya"}
PAN_QUERY = {"115": "115", "guangya": "光鸭"}
PAN_PROVIDER = {"115": "115", "光鸭": "guangya", "guangya": "guangya"}
UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
CST = timezone(timedelta(hours=8))


class HavenError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _request(method, url, token=None, body=None, timeout=10):
    headers = {"User-Agent": UA, "Accept": "application/json",
               "X-HDHaven-App-Key": APP_KEY}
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
        code = payload.get("code") or ("HTTP_%s" % e.code)
        msg = payload.get("message") or raw[:200] or ("HTTP %s" % e.code)
        raise HavenError(code, "栖影接口错误 %s：%s" % (code, msg)) from None
    except Exception as e:
        raise HavenError("NETWORK", "连不上栖影：%s" % e) from None


def _data_dir(context):
    d = Path((context or {}).get("data_dir") or ".")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_json(path, obj, mode=0o600):
    path = Path(path)
    tmp = path.with_suffix(".tmp.%s" % secrets.token_hex(4))
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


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


def _require_token(params, context):
    t = _token(_ctx_params(params, context), context)
    if not t:
        raise RuntimeError(
            "栖影未授权：在影视探索基础配置里点栖影「登录/授权」，"
            "跳转栖影确认授权（四项权限全勾）后自动跳回完成。")
    return t


def _api(method, path, token, body=None, timeout=10):
    payload = _request(method, API + path, token=token, body=body, timeout=timeout)
    return payload.get("data", payload)


# ---------- 授权 ----------

def _authorize_link(context, redirect_uri=None, state=None):
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = state or secrets.token_hex(8)
    if not redirect_uri:
        raise RuntimeError(
            "本体未提供 OAuth 回调地址（redirect_uri），无法生成授权链接；"
            "请改用插件设置页「手动授权（内网兜底）」，或升级 TgtoDrive 后重试。")
    _save_json(_data_dir(context) / "oauth_pending.json",
               {"code_verifier": verifier, "state": state,
                "redirect_uri": redirect_uri, "at": int(time.time())})
    qs = urllib.parse.urlencode({
        "response_type": "code", "client_id": CLIENT_ID,
        "redirect_uri": redirect_uri, "scope": SCOPES, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    return AUTHORIZE_URL + "?" + qs


def _exchange_code(code, context, redirect_uri=None):
    pending = _load_json(_data_dir(context) / "oauth_pending.json", {})
    # 换 Token 的 redirect_uri 必须与授权请求时完全一致：优先用生成授权链接时
    # 存下的 pending 值。回调 context 里的地址经反代/frp 后 host 可能不同，
    # 用它换 Token 会被栖影判 INVALID_GRANT（基础配置登录失败根因）。
    redirect_uri = pending.get("redirect_uri") or redirect_uri
    if not redirect_uri:
        raise RuntimeError(
            "缺少 OAuth 回调地址（redirect_uri），无法换 Token；"
            "请重新生成授权链接后再授权。")
    body = {"grant_type": "authorization_code", "code": code,
            "client_id": CLIENT_ID, "redirect_uri": redirect_uri}
    if pending.get("code_verifier"):
        body["code_verifier"] = pending["code_verifier"]
    try:
        payload = _request("POST", TOKEN_URL, body=body, timeout=15)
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
    try:
        (_data_dir(context) / "oauth_pending.json").unlink()
    except OSError:
        pass
    return payload



def _exchange_manual(params, context):
    raw = ((params or {}).get("auth_code") or "").strip()
    m = re.search(r"hdc_[a-f0-9]{64}", raw)
    if not m:
        raise RuntimeError(
            "授权码框里没找到 hdc_ 开头的授权码，请粘贴授权跳转后的完整链接；"
            "若刚粘贴，先点保存设置再点「② 完成授权」。")
    return _exchange_code(m.group(0), context,
                          redirect_uri=MANUAL_REDIRECT_URI)


def _status_payload(me):
    """基础配置账号卡：协议只渲染 username + balance 两字段，
    把等级/ID/签到/每日上限拼进 username 富文本对齐 RE0 富卡片观感；
    另附 detail 等结构化字段，本体若透传可直接用，不透传也无害。
    栖影接口无累计签到天数/分享数/授权过期，不编造。"""
    me = me or {}
    level = (me.get("level") or {}).get("name") if isinstance(me.get("level"), dict) else me.get("level")
    parts = [str(me.get("nickname") or "栖影账号")]
    if level:
        parts.append(str(level))
    if me.get("user_number") is not None:
        parts.append("ID %s" % me.get("user_number"))
    if me.get("checkin_today") is not None:
        parts.append("今日已签" if me.get("checkin_today") else "今日未签")
    if me.get("api_daily_limit") is not None:
        parts.append("每日上限 %s" % me.get("api_daily_limit"))
    detail = " · ".join(parts[1:])
    return {"authorized": True, "username": " · ".join(parts),
            "balance": me.get("points"),
            "nickname": me.get("nickname"), "level": level,
            "user_number": me.get("user_number"),
            "checkin_today": me.get("checkin_today"),
            "api_daily_limit": me.get("api_daily_limit"),
            "detail": detail, "description": detail}


def _account_status(token, context):
    """查 /me 并缓存公开状态到 token.json，不动 access_token。"""
    me = _api("GET", "/me", token, timeout=10) or {}
    saved = _load_json(_data_dir(context) / "token.json", {})
    if saved.get("access_token") == token:
        for k in ("nickname", "points", "level", "user_number",
                  "checkin_today", "api_daily_limit"):
            saved[k] = me.get(k)
        try:
            _save_json(_data_dir(context) / "token.json", saved)
        except OSError:
            pass
    return _status_payload(me)


# ---------- 新协议 OAuth 回调（基础配置登录） ----------

def build_oauth_url(context):
    """dynamic 授权：PKCE challenge 现生成，verifier 存 data_dir。

    state 与 redirect_uri 由本体写入（context 里有就用 context 的，
    本体随后覆盖也一致）；栖影为动态回调，接受本体回调地址。
    """
    context = context or {}
    if not context.get("redirect_uri"):
        raise RuntimeError(
            "本体未提供 OAuth 回调地址（redirect_uri），基础配置登录无法继续；"
            "内网 http 访问请改用插件设置页「手动授权（内网兜底）」。")
    return _authorize_link(context,
                           redirect_uri=context.get("redirect_uri"),
                           state=context.get("state"))


def handle_oauth_callback(code, state, context):
    context = context or {}
    _exchange_code(str(code or "").strip(), context,
                   redirect_uri=context.get("redirect_uri"))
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
    try:
        return _account_status(token, context)
    except HavenError as e:
        if e.code in ("UNAUTHORIZED", "HTTP_401", "HTTP_403") \
                or "401" in str(e) or "授权" in str(e):
            return {"authorized": False}
        saved = _load_json(_data_dir(context) / "token.json", {})
        return _status_payload(saved)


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


def _send_notify(params, text):
    """用本体已配置的 Telegram 通知机器人推送。返回说明，失败不抛错。"""
    if not (params or {}).get("notify_checkin", True):
        return "机器人通知已关闭。"
    ttd = ((params or {}).get("ttd_token") or "").strip()
    if not ttd:
        return "未填 TTD OpenAPI 令牌，未发机器人通知（结果已记运行记录）。"
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:12366/api/notify-bots",
            headers={"Authorization": "Bearer " + ttd,
                     "X-Toolbox-Request": "1"})
        with urllib.request.urlopen(req, timeout=10) as resp:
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
        with urllib.request.urlopen(req, timeout=15) as resp:
            ok = json.loads(resp.read().decode("utf-8", "replace")).get("ok")
        return "机器人通知已发送。" if ok else "机器人通知发送失败。"
    except Exception as e:
        return "机器人通知发送失败：%s" % e


def _checkin(params, context, scheduled=False):
    params = params or {}
    if scheduled and not params.get("auto_checkin", True):
        return "自动签到已关闭，跳过。"
    now = datetime.now(CST)
    today = now.strftime("%Y-%m-%d")
    state_path = _data_dir(context) / "checkin.json"
    state = _load_json(state_path, {})
    if scheduled:
        if state.get("last_date") == today:
            return "今日已签到（%s），跳过。" % today
        hh, mm = _checkin_time(params)
        if (now.hour, now.minute) < (hh, mm):
            return "未到签到时间 %02d:%02d，跳过。" % (hh, mm)
    mode = "gamble" if params.get("checkin_mode") == "gamble" else "normal"
    token = _require_token(params, context)
    path = "/checkin/gamble" if mode == "gamble" else "/checkin"
    data = _api("POST", path, token, body={}, timeout=15)
    already = bool(data.get("already_checked_in"))
    earned = data.get("earned")
    streak = data.get("checkin_streak")
    points = data.get("points")
    _save_json(state_path, {"last_date": today, "points": points,
                            "streak": streak, "mode": mode,
                            "at": int(time.time())})
    if already:
        return "栖影今日已签到，积分余额 %s。" % points
    me = {}
    try:
        me = _api("GET", "/me", token, timeout=10) or {}
    except Exception:
        pass
    label = "赌狗签到" if mode == "gamble" else "签到"
    msg = "栖影%s成功，获得 %s 积分，余额 %s" % (label, earned, points)
    if mode == "gamble" and data.get("outcome"):
        msg += "（%s ×%s）" % (data["outcome"], data.get("multiplier"))
    if streak:
        msg += "，连续签到 %s 天" % streak
    msg += "。"
    msg += _send_notify(params, _notify_text(me, mode, data))
    return msg


def _notify_test(params, context):
    token = _require_token(params, context)
    me = _api("GET", "/me", token, timeout=15)
    mode = "gamble" if (params or {}).get("checkin_mode") == "gamble" else "normal"
    data = {"points": me.get("points")}
    text = _notify_text(me, mode, data, test=True)
    return "通知测试：" + _send_notify(params, text) + "\n" + text


# ---------- 影视探索检索 ----------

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


def _quote_item(r):
    """栖影资源行 -> 新协议 resolve 条目（只读查价，不解锁不扣分）。"""
    pan = (r.get("pan_type") or "").strip()
    provider = PAN_PROVIDER.get(pan)
    slug = (r.get("slug") or "").strip()
    if not provider or not slug:
        return None
    owned = bool(r.get("is_unlocked"))
    try:
        points = int(r.get("unlock_points") or 0)
    except (TypeError, ValueError):
        points = 0
    remark_bits = []
    if owned:
        remark_bits.append("已解锁")
    elif points:
        remark_bits.append("解锁需 %s 积分" % points)
    else:
        remark_bits.append("免费")
    if pan:
        remark_bits.append(pan)
    if r.get("share_size"):
        remark_bits.append(str(r["share_size"]))
    if r.get("episode_range"):
        remark_bits.append(str(r["episode_range"]))
    item = {"title": _title_of(r), "link_type": "resolve", "slug": slug,
            "provider": provider,
            "unlock_points": 0 if owned else points,
            "points_known": True, "is_unlocked": owned,
            "url": "https://hdhaven.com/media/%s/%s" % (
                r.get("media_type") or "movie", r.get("tmdb_id") or ""),
            "remark": " · ".join(remark_bits),
            "sharer": ((r.get("user") or {}).get("nickname") or ""),
            "published_at": r.get("created_at") or ""}
    if r.get("share_size"):
        item["size"] = str(r["share_size"])
    if r.get("video_resolution"):
        item["resolution"] = str(r["video_resolution"][0])
    if r.get("subtitle_language"):
        item["subtitle_languages"] = r["subtitle_language"]
    if r.get("subtitle_type"):
        item["subtitle_types"] = r["subtitle_type"]
    return item


def search_resources(query, params, context):
    """只读检索：返回 resolve 条目带积分报价，绝不调用解锁、绝不扣分。

    用户在影视探索点转存/复制并确认积分后，本体才调 resolve_resource。
    """
    params = _ctx_params(params, context)
    token = _require_token(params, context)
    if not (params.get("enable_115", True) or params.get("enable_guangya", True)):
        return {"items": []}
    provider = (query.get("provider") or "").strip()
    if provider and provider not in PAN_QUERY:
        return {"items": []}
    if provider == "115" and not params.get("enable_115", True):
        return {"items": []}
    if provider == "guangya" and not params.get("enable_guangya", True):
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
    if provider:
        qs["pan"] = PAN_QUERY[provider]
    # 检索缓存+瞬时错误重试：栖影接口偶发快速报错/限流时，
    # 旧版单次请求直接失败、本体显示「站点查询失败」。
    # 同一查询 2 分钟内走缓存；接口报错先重试一次，
    # 仍失败则用 10 分钟内缓存兜底，没有缓存才报错。
    cache_key = json.dumps([qs, bool(params.get("enable_115", True)),
                            bool(params.get("enable_guangya", True))],
                           sort_keys=True, ensure_ascii=False)
    cache_path = _data_dir(context) / "search_cache.json"
    cache = _load_json(cache_path, {})
    hit = cache.get(cache_key) or {}
    if hit.get("items") is not None and time.time() - hit.get("at", 0) < 120:
        return {"items": hit["items"]}
    data = None
    last_err = None
    for attempt, tmo in enumerate((8, 6)):
        try:
            data = _api("GET", "/resources?" + urllib.parse.urlencode(qs),
                        token, timeout=tmo)
            last_err = None
            break
        except HavenError as e:
            last_err = e
            code = str(e.code or "")
            transient = (code == "NETWORK" or "429" in code
                         or code.startswith("HTTP_5"))
            if not transient or attempt:
                break
            time.sleep(0.6)
    if last_err is not None:
        if hit.get("items") is not None and time.time() - hit.get("at", 0) < 600:
            return {"items": hit["items"]}
        raise last_err
    rows = data if isinstance(data, list) else (data.get("items") or [])
    items = []
    for r in rows[:30]:
        pan = (r.get("pan_type") or "").strip()
        if pan and pan not in PAN_OK:
            continue
        if pan == "115" and not params.get("enable_115", True):
            continue
        if pan in ("光鸭", "guangya") and not params.get("enable_guangya", True):
            continue
        if r.get("validate_status") == "invalid":
            continue
        item = _quote_item(r)
        if item:
            items.append(item)
    items = items[:100]
    cache[cache_key] = {"at": time.time(), "items": items}
    # 只保留最近 30 条查询缓存，防文件无限长
    if len(cache) > 30:
        for k in sorted(cache, key=lambda k: cache[k].get("at", 0))[:-30]:
            cache.pop(k, None)
    try:
        _save_json(cache_path, cache)
    except OSError:
        pass
    return {"items": items}


def resolve_resource(item, action, context):
    """点转存/复制确认后才解锁：查最新价，超 max_points 不扣分返回
    price_changed；解锁把 max_points 提交栖影（服务端强制上限），
    已解锁/免费/重复调用不重复扣分。"""
    context = context or {}
    params = _ctx_params(None, context)
    token = _require_token(params, context)
    slug = str((item or {}).get("slug") or "").strip()
    if not slug:
        raise RuntimeError("栖影资源标识缺失，请重新检索后再点转存/复制。")
    try:
        max_points = int(context.get("max_points",
                                     (item or {}).get("max_points", 0)) or 0)
    except (TypeError, ValueError):
        max_points = 0
    cache_path = _data_dir(context) / "unlocked.json"
    cache = _load_json(cache_path, {})
    hit = cache.get(slug)
    if hit and hit.get("url"):
        out = {"share_url": hit["url"], "points_spent": 0}
        if hit.get("access_code"):
            out["password"] = hit["access_code"]
        return out
    detail = _api("GET", "/resources/" + urllib.parse.quote(slug, safe=""),
                  token, timeout=8) or {}
    owned = bool(detail.get("is_unlocked"))
    try:
        price = int(detail.get("unlock_points") or 0)
    except (TypeError, ValueError):
        price = 0
    if not owned and price > max_points:
        return {"error": "price_changed"}
    balance_before = None
    if not owned and price > 0:
        try:
            balance_before = (_api("GET", "/me", token, timeout=8)
                              or {}).get("points")
        except Exception:
            balance_before = None
    try:
        data = _api("POST",
                    "/resources/%s/unlock" % urllib.parse.quote(slug, safe=""),
                    token, body={"max_points": max_points}, timeout=10) or {}
    except HavenError as e:
        if e.code == "PRICE_EXCEEDS_LIMIT":
            return {"error": "price_changed"}
        raise
    url = (data.get("url") or "").strip().splitlines()[0].strip() \
        if data.get("url") else ""
    if not url:
        raise RuntimeError("栖影解锁未返回分享链接，未转存；请查栖影积分流水确认是否扣分。")
    balance = data.get("points_left")
    if data.get("already_owned") or owned or price == 0:
        spent = 0
    elif balance_before is not None and balance is not None:
        spent = max(0, int(balance_before) - int(balance))
    else:
        spent = price
    cache[slug] = {"url": url, "access_code": data.get("access_code") or "",
                   "at": int(time.time())}
    try:
        _save_json(cache_path, cache)
    except OSError:
        pass
    out = {"share_url": url, "points_spent": spent}
    if data.get("access_code"):
        out["password"] = data["access_code"]
    if balance is not None:
        out["balance"] = balance
    return out


def handle_message(message, context):
    """机器人/频道转发栖影资源链接：只识别查价返回 item，不在消息内解锁。

    本体按用户设置的单次/每日积分限额检查后，再调 resolve_resource。
    """
    context = context or {}
    params = _ctx_params(None, context)
    links = (message or {}).get("links") or []
    if not links:
        return None
    m = UUID_RE.search(str(links[0]))
    if not m:
        return None
    slug = m.group(0)
    token = _token(params, context)
    if not token:
        return {"claimed": True,
                "summary": "已识别栖影资源链接，但栖影插件未授权，未解锁未扣分。"}
    try:
        detail = _api("GET", "/resources/" + urllib.parse.quote(slug, safe=""),
                      token, timeout=8) or {}
    except Exception as e:
        return {"claimed": True,
                "summary": "已识别栖影资源链接，查价失败（%s），未解锁未扣分。" % e}
    item = _quote_item(detail)
    if not item:
        return {"claimed": True,
                "summary": "已识别栖影资源，但不是 115/光鸭资源，未解锁未扣分。"}
    if item["provider"] == "115" and not params.get("enable_115", True):
        return {"claimed": True,
                "summary": "已识别栖影 115 资源，但插件设置已关闭 115，未解锁未扣分。"}
    if item["provider"] == "guangya" \
            and not params.get("enable_guangya", True):
        return {"claimed": True,
                "summary": "已识别栖影光鸭资源，但插件设置已关闭光鸭，未解锁未扣分。"}
    want = ((message or {}).get("provider") or "").strip()
    if want and want != item["provider"]:
        return {"claimed": True,
                "summary": "已识别栖影资源，但网盘与频道目标不一致，未解锁未扣分。"}
    return {"claimed": True, "item": item}


# ---------- 插件页运行 ----------

def run(params, context):
    params = params or {}
    action = params.get("action") or "test"
    if action == "authorize":
        link = _authorize_link(context, redirect_uri=MANUAL_REDIRECT_URI)
        msg = ("手动授权（内网兜底）：点下面链接，登录栖影并确认授权（四项权限全勾，"
               "授权码 10 分钟有效）。授权后页面会跳转到 example.com，"
               "把地址栏的完整链接复制，粘贴到本插件「授权码」框，"
               "再点「② 完成授权」。若提示没找到授权码，先点保存设置再点「② 完成授权」。"
               "用 https 域名访问 TgtoDrive 的用户优先用基础配置登录，不用手动。")
        return {"message": msg, "ui": [
            {"type": "alert", "text": msg, "style": {"tone": "warning"}},
            {"type": "link", "href": link, "label": "打开栖影授权页",
             "style": {"tone": "primary", "size": "large"}},
            {"type": "text", "text": "授权链接（点不开时复制到浏览器打开）：\n" + link}]}
    elif action == "exchange":
        _exchange_manual(params, context)
        me = _api("GET", "/me", _require_token(params, context), timeout=15)
        msg = ("手动授权成功：栖影账号 %s，积分 %s，今日%s签到。"
               "现在去影视探索搜片，栖影会和 Re0 并排出现；"
               "记得把「运行动作」改回「定时签到」并保存。" % (
                   me.get("nickname"), me.get("points"),
                   "已" if me.get("checkin_today") else "未"))
    elif action == "checkin":
        msg = _checkin(params, context, scheduled=False)
    elif action == "scheduled":
        msg = _checkin(params, context, scheduled=True)
    elif action == "notify_test":
        msg = _notify_test(params, context)
    else:  # test
        me = _api("GET", "/me", _require_token(params, context), timeout=15)
        level = (me.get("level") or {}).get("name") or ""
        msg = ("连接正常：栖影账号 %s%s，积分 %s，今日%s签到，每日调用上限 %s。" % (
            me.get("nickname"), ("（%s）" % level) if level else "",
            me.get("points"), "已" if me.get("checkin_today") else "未",
            me.get("api_daily_limit") if me.get("api_daily_limit") is not None else "不限"))
    return {"message": msg,
            "ui": [{"type": "alert", "text": msg, "style": {"tone": "success"}}]}
