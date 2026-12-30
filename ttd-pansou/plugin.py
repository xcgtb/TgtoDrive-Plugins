import base64, hashlib, json, os, re, urllib.error, urllib.parse, urllib.request
from datetime import datetime

VERSION = "0.2.24"
DEFAULT_BASE = "https://pansou.259952.xyz"
TYPE_LABEL = {"115": "115", "123": "123", "guangya": "光鸭", "magnet": "磁力", "ed2k": "ED2K"}
SHARE_TYPES = ("115", "123", "guangya")

OLD_DEFAULTS = {DEFAULT_BASE, "https://so.252035.xyz"}

def _body_env(context=None):
    """读本体盘搜聚合配置：进程环境 + /app/db/user.env 的 ENV_PANSOU_*。"""
    env = {k: v for k, v in os.environ.items() if k.startswith("ENV_PANSOU_")}
    paths = ["/app/db/user.env", "db/user.env", "/app/user.env"]
    for start in ((context or {}).get("data_dir"), (context or {}).get("plugin_dir"),
                  os.path.dirname(os.path.abspath(__file__))):
        if start:
            p = os.path.abspath(start)
            for _ in range(6):
                paths.append(os.path.join(p, "user.env"))
                p = os.path.dirname(p)
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("ENV_PANSOU_") and "=" in line:
                        k, v = line.split("=", 1)
                        env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            break
        except Exception:
            continue
    return env

def _resolve_base(params, context=None):
    """插件设置手填地址优先；留空/旧默认则读本体配置；读不到用公共实例。"""
    custom = (params.get("api_base") or "").strip().rstrip("/")
    if custom and custom not in OLD_DEFAULTS:
        return custom
    body = (_body_env(context).get("ENV_PANSOU_API_URL") or "").strip().rstrip("/")
    return body or DEFAULT_BASE


def _types(params, wanted=None):
    out = []
    for t in ("115", "123", "guangya", "magnet", "ed2k"):
        if wanted is not None and t not in wanted:
            continue
        if params.get("enable_" + t, True):
            out.append(t)
    return out

def _clean_title(note, fallback):
    t = re.sub(r"\s+", " ", (note or "").strip())
    t = re.sub(r"^[\U0001F300-\U0001FAFF⭐️✨📌]+", "", t).strip()
    t = re.sub(r"^(?:名称|标题|资源名)[:：]\s*", "", t)
    return (t or fallback)[:500]

def _size_of(text):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(TB|GB|MB|T|G)(?![A-Za-z])", text or "", re.I)
    if not m:
        return "", 0
    num, unit = float(m.group(1)), m.group(2).upper()
    unit = {"T": "TB", "G": "GB"}.get(unit, unit)
    gb = num * {"TB": 1024, "GB": 1, "MB": 1 / 1024}[unit]
    return ("%g %s" % (num, unit)), gb

def _specs(text):
    t = text or ""
    specs = []
    for pat, label in [(r"2160p|4K|UHD", "2160p"), (r"1080p", "1080p"), (r"720p", "720p"),
                       (r"BluRay\s*REMUX|REMUX", "BluRay REMUX"), (r"BluRay|蓝光原盘", "BluRay"),
                       (r"WEB[- ]?DL", "WEB-DL"), (r"HDR10\+?", "HDR"),
                       (r"杜比视界|Dolby\s*Vision", "杜比视界"),
                       (r"H\.?265|HEVC", "H.265"), (r"H\.?264|AVC", "H.264"),
                       (r"简繁|中字|字幕", "中字"), (r"国语|国配", "国语")]:
        if re.search(pat, t, re.I) and label not in specs:
            specs.append(label)
    return specs

def _is_collection(text, size_gb):
    return bool(re.search(r"合集|全集|系列|三部曲|全\d+集|\d+部|大包|打包", text or "")) or size_gb >= 100

def _channel(source):
    s = (source or "").strip()
    if s.startswith("tg:"):
        return "TG @" + s[3:]
    if s.startswith("plugin:"):
        return s[7:]
    return s

def _date_key(s):
    try:
        return datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0

def _dedup_key(url, typ=None):
    """按协议生成去重键：磁力按 xt 标识（tracker/dn 不同仍同条，
    不同哈希绝不合并）、ED2K 按大小+哈希、分享链接只剥提取码参数
    保留其余 query。解析不了保留原链接，避免误合并。"""
    u = str(url or "").strip()
    low = u.lower()
    if low.startswith("magnet:"):
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
        except Exception:
            qs = {}
        xts = []
        for v in qs.get("xt") or []:
            v = v.strip().lower()
            if v.startswith("urn:btih:"):
                h = v[len("urn:btih:"):]
                if len(h) == 32:  # base32 与 hex 是同一哈希，统一成 hex
                    try:
                        import base64
                        h = base64.b32decode(h.upper()).hex()
                    except Exception:
                        pass
                v = "urn:btih:" + h
            if v:
                xts.append(v)
        return "magnet:" + "&".join(sorted(xts)) if xts else u
    if low.startswith("ed2k:"):
        parts = u.split("|")
        # ed2k://|file|名称|大小|哈希|...
        if len(parts) >= 6 and parts[1].lower() == "file" and parts[4]:
            return "ed2k:%s:%s" % (parts[3], parts[4].lower())
        return u
    if "://" in u:
        try:
            p = urllib.parse.urlsplit(u)
            qs = sorted((k, v) for k, v in
                        urllib.parse.parse_qsl(p.query, keep_blank_values=True)
                        if k not in ("password", "pwd", "code", "access_code"))
            return urllib.parse.urlunsplit(
                (p.scheme.lower(), p.netloc.lower(),
                 p.path.rstrip("/") or "/", urllib.parse.urlencode(qs), ""))
        except Exception:
            return u
    return u

_FAIL_WORDS = {"error", "fail", "failed", "failure", "denied", "rejected"}

def _receipt_error(data):
    """本体转存回执判失败（与增量/聚影明确失败同口径，失败优先）：
    外层与 data 内层的 success/ok/state=false、error 非空、
    code/status 非成功都算失败，哪怕同时带 data/success=true；
    认不出成功标志时返回待核对提示，不误报已提交。成功返回 None。"""
    if not isinstance(data, dict):
        return "转存回执无法确认，请到本体核对后再重试，避免重复提交"
    layers = [data]
    if isinstance(data.get("data"), dict):
        layers.append(data["data"])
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
            if isinstance(v, (int, float)):
                # code 沿用本体信封口径（0/2xx 成功）；status 数字只认 >=400 失败
                if (k == "code" and not (v == 0 or 200 <= v < 300)) \
                        or (k == "status" and v >= 400):
                    failed = True
            elif isinstance(v, str):
                s = v.strip().lower()
                if s in _FAIL_WORDS:
                    failed = True
                elif s.isdigit():
                    n = int(s)
                    if (k == "code" and not (n == 0 or 200 <= n < 300)) \
                            or (k == "status" and n >= 400):
                        failed = True
                elif k == "code" and s not in ("ok", "success", "succeeded"):
                    failed = True
        if failed:
            msg = layer.get("message") or layer.get("msg") or err
            if isinstance(msg, dict):
                msg = msg.get("message") or json.dumps(msg, ensure_ascii=False)
            return str(msg or "转存失败")[:200]
    code = data.get("code")
    status = data.get("status")
    if (data.get("success") is True or data.get("ok") is True
            or data.get("state") is True
            or code is not None
            or (isinstance(status, str)
                and status.strip().lower() in ("ok", "success", "succeeded"))
            or data.get("data") is not None):
        return None
    return "转存回执无法确认，请到本体核对后再重试，避免重复提交"

def _fetch(params, kw, wanted=None, context=None):
    types = _types(params, wanted)
    if not types or not kw:
        return []
    custom = (params.get("api_base") or "").strip().rstrip("/")
    base = _resolve_base(params, context)
    try:
        items = _fetch_base(base, params, kw, types, context)
    except Exception:
        if base == DEFAULT_BASE or (custom and custom not in OLD_DEFAULTS):
            raise
        items = []
    # 本机盘搜常因 TG 不可达只有零星结果：读本体地址时与公共实例合并，
    # 手填地址只用手填的。合并去重在 _fetch_base 返回后统一做。
    if not (custom and custom not in OLD_DEFAULTS) and base != DEFAULT_BASE and len(items) < 20:
        try:
            seen = {_dedup_key(it["url"], it.get("type")) for it in items}
            for it in _fetch_base(DEFAULT_BASE, params, kw, types, context):
                key = _dedup_key(it["url"], it.get("type"))
                if key not in seen:
                    seen.add(key); items.append(it)
            items.sort(key=_score, reverse=True)
            items = items[:60]
        except Exception:
            if not items:
                raise
    return items

def _score(it):
    s = 0
    if it["type"] == "115":
        s += 40
    elif it["type"] == "123":
        s += 30
    elif it["type"] == "guangya":
        s += 35
    elif it["type"] == "magnet":
        s += 10
    tags = it.get("source_tags") or []
    if "2160p" in tags:
        s += 20
    elif "1080p" in tags:
        s += 12
    if "BluRay REMUX" in tags:
        s += 8
    if it["_coll"]:
        s -= 15
    return (s, _date_key(it.get("published_at")))

def _fetch_base(base, params, kw, types, context=None):
    payload = {"kw": kw, "res": "merged_by_type", "cloud_types": types}
    benv = _body_env(context)
    if base != DEFAULT_BASE and benv.get("ENV_PANSOU_ENABLE_CUSTOM_CHANNEL_PLUGIN") == "1":
        for key, field in (("ENV_PANSOU_CHANNELS", "channels"), ("ENV_PANSOU_PLUGINS", "plugins")):
            vals = [x.strip() for x in (benv.get(key) or "").split(",") if x.strip()]
            if vals:
                payload[field] = vals
    body = json.dumps(payload).encode()
    req = urllib.request.Request(base + "/api/search", data=body,
        headers={"Content-Type": "application/json", "User-Agent": "ttd-pansou/" + VERSION})
    with urllib.request.urlopen(req, timeout=12) as r:
        data = json.load(r)
    merged = (data.get("data") or {}).get("merged_by_type") or {}
    items, seen_url = [], set()
    for t in types:
        for it in merged.get(t) or []:
            url = (it.get("url") or "").strip()
            if not url:
                continue
            # 只按链接标识去重，不凭标题吞掉不同资源（同名不同链是备选）
            key = _dedup_key(url, t)
            title = _clean_title(it.get("note"), kw)
            if key in seen_url:
                continue
            seen_url.add(key)
            size, size_gb = _size_of(title)
            coll = _is_collection(title, size_gb)
            chan = _channel(it.get("source"))
            remark_bits = [TYPE_LABEL[t]]
            if coll:
                remark_bits.append("合集大包")
            if chan:
                remark_bits.append(chan)
            item = {"title": title, "url": url, "type": t,
                    "remark": " · ".join(remark_bits), "_coll": coll, "_gb": size_gb}
            if it.get("password"):
                item["password"] = it["password"]
            if it.get("datetime"):
                item["published_at"] = it["datetime"]
            if size:
                item["size"] = size
            specs = _specs(title)
            if specs:
                item["source_tags"] = specs
            if chan:
                item["sharer"] = chan
            items.append(item)
    items.sort(key=_score, reverse=True)
    return items[:60]

def _normalize_share(url, typ, code):
    """归一化分享链接与提取码：光鸭裸链接+password（本体拼 code=），
    已有 pwd/code/password 提取并剥离；115 password、123 pwd 保持。"""
    url = str(url or "").strip(); code = str(code or "").strip()
    if "://" not in url or typ not in SHARE_TYPES:
        return url, code
    parts = urllib.parse.urlsplit(url)
    qs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if typ == "guangya":
        found = next((v for k, v in qs
                      if k in ("code", "pwd", "password") and v), "")
        code = found or code
        qs = [(k, v) for k, v in qs if k not in ("code", "pwd", "password")]
        return (urllib.parse.urlunsplit(parts._replace(
            query=urllib.parse.urlencode(qs))), code)
    key = "pwd" if typ == "123" else "password"
    found = next((v for k, v in qs if k == key and v), "")
    code = found or code
    if code and not found:
        qs = [(k, v) for k, v in qs if k != key] + [(key, code)]
        url = urllib.parse.urlunsplit(parts._replace(
            query=urllib.parse.urlencode(qs)))
    return url, code

def _share_url_with_code(url, typ, code):
    return _normalize_share(url, typ, code)[0]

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


def _tmdb_match(args):
    """命令先 TMDB 匹配：/search/multi 只取 movie/tv，按年份吻合、
    标题/原名精确或包含、popularity 选最佳。无 Key、接口失败/超时
    （5 秒）、无可信命中（无精确/包含命中，或年份明确冲突）一律
    返回 None，调用方回退原片名直搜，绝不报错卡住。"""
    title, year = _tmdb_parse_args(args)
    if not title:
        return None
    key = _tmdb_host_env("ENV_TMDB_API_KEY")
    if not key:
        return None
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
        return None
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    nq = _tmdb_norm(title)
    best = None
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
        date = str(row.get("release_date")
                   or row.get("first_air_date") or "")
        cyear = date[:4] if re.match(r"^(?:19|20)\d{2}", date) else ""
        if year and cyear:
            if cyear == year:
                score += 40
            elif abs(int(cyear) - int(year)) <= 1:
                score += 10
            else:
                continue  # 年份明确冲突，同名翻拍不误选
        try:
            pop = float(row.get("popularity") or 0)
        except (TypeError, ValueError):
            pop = 0
        score += min(pop, 1000) / 1000.0
        if best is None or score > best[0]:
            aliases = [a for a in (orig, title)
                       if a and _tmdb_norm(a) != _tmdb_norm(name)]
            best = (score, {"tmdb_id": row["id"], "media_type": mtype,
                            "title": name, "original_title": orig,
                            "year": cyear or year, "aliases": aliases})
    return best[1] if best else None


def _tmdb_query(args, source_id):
    """命令检索 query：TMDB 命中带 tmdb_id/类型/年份/规范片名/别名，
    未命中回退原片名直搜（现有行为）。"""
    m = _tmdb_match(args)
    if m:
        return {"source_id": source_id, "title": m["title"],
                "aliases": m["aliases"], "tmdb_id": m["tmdb_id"],
                "media_type": m["media_type"], "year": m["year"],
                "season": None, "episode": None, "provider": ""}
    return {"source_id": source_id, "title": str(args or "").strip(),
            "aliases": [], "tmdb_id": None, "media_type": "",
            "year": "", "season": None, "episode": None, "provider": ""}


def run(params, context):
    return "打开侧边栏「盘搜资源」搜索，或在影视探索作品详情里看盘搜资源。"

def search_resources(query, params, context):
    items = _fetch(params, query.get("title") or "", context=context)
    want = str((query or {}).get("provider") or "").strip().lower()
    out = []
    for it in items:
        typ = it.pop("type", None); it.pop("_coll", None); it.pop("_gb", None)
        # 分类字段：分享 provider=真实网盘（115/123/光鸭），离线 provider=
        # 离线目标 115、resource_type 标磁力/ED2K，不混入网盘分类
        if typ in SHARE_TYPES:
            it["provider"] = typ
            it["target_provider"] = typ
            it["url"], code = _normalize_share(
                it.get("url"), typ, it.get("password"))
            if code:
                it["password"] = code
        elif typ in ("magnet", "ed2k"):
            it["provider"] = "115"; it["link_type"] = "offline"
            it["target_provider"] = "115"
            if "离线到" not in (it.get("remark") or ""):
                it["remark"] = ((it.get("remark") or "") +
                                " · %s离线到115" % TYPE_LABEL[typ]).strip(" ·")
        it["resource_type"] = typ; it["pan_type"] = typ
        if want:
            if want in SHARE_TYPES + ("magnet", "ed2k") and typ != want:
                continue
            if want not in SHARE_TYPES + ("magnet", "ed2k"):
                continue
        out.append(it)
    return {"items": out}

def _slug_cache_path(context):
    base = (context or {}).get("data_dir") or os.path.dirname(
        os.path.abspath(__file__))
    return os.path.join(base, "slug_cache.json")


def _make_slug(typ, url, code, context):
    """命令待解析 slug（1-160 字符）：短链接自包含编码（p0.），
    长链接落本地缓存 slug 只带哈希（p1.）；提取码只进 slug，
    不进条目备注/链接。"""
    raw = json.dumps({"t": typ, "l": url, "c": code or ""},
                     ensure_ascii=False).encode("utf-8")
    slug = "p0." + base64.urlsafe_b64encode(raw).decode().rstrip("=")
    if len(slug) <= 160:
        return slug
    key = hashlib.sha256(raw).hexdigest()[:24]
    try:
        path = _slug_cache_path(context)
        try:
            with open(path, encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}
        if not isinstance(cache, dict):
            cache = {}
        cache[key] = {"t": typ, "l": url, "c": code or ""}
        if len(cache) > 500:
            for k in list(cache)[:100]:
                cache.pop(k, None)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass
    return "p1." + key


def _decode_slug(slug, context):
    """slug -> (type, url, code)；解不出返回 ("", "", "")。"""
    slug = str(slug or "").strip()
    try:
        if slug.startswith("p0."):
            body = slug[3:]
            body += "=" * (-len(body) % 4)
            data = json.loads(base64.urlsafe_b64decode(body))
        elif slug.startswith("p1."):
            with open(_slug_cache_path(context), encoding="utf-8") as f:
                cache = json.load(f)
            data = (cache.get(slug[3:]) or {}) if isinstance(cache, dict) else {}
        else:
            return "", "", ""
        return (str(data.get("t") or ""), str(data.get("l") or ""),
                str(data.get("c") or ""))
    except Exception:
        return "", "", ""


def _strip_code_params(url):
    if "://" not in url:
        return url
    parts = urllib.parse.urlsplit(url)
    qs = [(k, v) for k, v in urllib.parse.parse_qsl(
        parts.query, keep_blank_values=True)
        if k not in ("password", "pwd", "code", "access_code")]
    return urllib.parse.urlunsplit(
        parts._replace(query=urllib.parse.urlencode(qs)))


def handle_command(command, args, context):
    """机器人 /pansou 片名 只读检索：先 TMDB 匹配再搜索，匹配不到
    按片名搜。命中用规范片名（带年份）作关键词，搜不到回退原片名
    再搜一次。只回待解析条目（link_type=resolve+slug+provider，
    分享 provider 为真实网盘、磁力/ED2K provider 填离线目标 115，
    unlock_points=0/is_unlocked），不转存、不扣分；点选后本体调
    resolve_resource 解 slug 回直链/离线条目。"""
    if str(command or "").strip().lower() != "pansou":
        raise ValueError("未知命令：%s" % command)
    title = str(args or "").strip()[:240]
    if not title:
        return {"items": []}
    context = dict(context or {})
    context["read_only"] = True
    context["max_points"] = 0
    params = dict(context.get("params") or {})
    match = _tmdb_match(title)
    keywords = []
    if match:
        kw = match["title"] + (" " + match["year"] if match["year"] else "")
        keywords.append(kw)
    if title not in keywords:
        keywords.append(title)
    items = []
    for kw in keywords:
        result = search_resources(
            {"source_id": context.get("source_id") or "pansou",
             "title": kw, "provider": ""}, params, context)
        items = (result or {}).get("items") or []
        if items:
            break
    out = []
    for it in items[:100]:
        if not isinstance(it, dict):
            continue
        typ = it.get("resource_type") or it.get("pan_type") or ""
        url = str(it.get("url") or "")
        if not url or typ not in SHARE_TYPES + ("magnet", "ed2k"):
            continue
        provider = typ if typ in SHARE_TYPES else "115"
        entry = {k: v for k, v in it.items() if k != "password"}
        entry["url"] = _strip_code_params(url)
        entry.pop("link_type", None)
        out.append({**entry, "link_type": "resolve",
                    "slug": _make_slug(typ, url, it.get("password") or "",
                                       context),
                    "provider": provider, "target_provider": provider,
                    "unlock_points": 0, "points_known": True,
                    "price_state": "free", "is_unlocked": True})
    return {"items": out}


def resolve_resource(item, action, context):
    """顶层同步 resolve（manifest media_sources resolve:true）。

    点选确认后解 slug 回直链/离线条目（解不出回退条目自带链接）；
    盘搜无积分解锁，points_spent 恒 0。磁力/ED2K 按离线协议交本体
    提交到 115，复制只回链接；分享回 share_url，光鸭裸链接+
    password 本体拼 code=。"""
    item = item or {}
    typ, url, code = _decode_slug(item.get("slug"), context)
    if not url:
        url = str(item.get("url") or item.get("share_url")
                  or item.get("link") or "").strip()
        typ = typ or str(item.get("resource_type")
                         or item.get("pan_type") or "")
        code = code or str(item.get("password") or "")
    if not url:
        raise RuntimeError("资源链接缺失，重新检索再转存。")
    if typ in ("magnet", "ed2k") or url.lower().startswith(
            ("magnet:", "ed2k:")):
        if action == "copy_link":
            return {"share_url": url, "link_type": "offline",
                    "points_spent": 0}
        return {"link_type": "offline", "provider": "115",
                "link": url, "points_spent": 0}
    provider = typ if typ in SHARE_TYPES else str(
        item.get("provider") or "")
    if provider not in SHARE_TYPES:
        raise RuntimeError("资源类型不支持转存，复制链接手动处理。")
    url, code = _normalize_share(url, provider, code)
    out = {"share_url": url, "provider": provider, "points_spent": 0}
    if code:
        out["password"] = code
    return out


def handle_page_action(action, payload, context):
    payload = payload or {}
    params = (context or {}).get("params") or {}
    if action == "status":
        # 只回状态不回令牌值：侧栏据此显性标注已保存/未填，令牌只在实用工具配
        return {"token_saved": bool((params.get("token") or "").strip()),
                "enabled_types": _types(params),
                "base": _resolve_base(params, context)}
    if action == "search":
        kw = (payload.get("kw") or "").strip()[:120]
        if not kw:
            return {"items": [], "error": "先输入关键词"}
        raw_types = payload.get("types")
        wanted = [t for t in (raw_types or []) if t in TYPE_LABEL] or None
        if raw_types and not wanted:
            return {"items": [], "error": "来源选择无效，重新勾选再搜"}
        effective = _types(params, wanted)
        if not effective:
            return {"items": [], "error": "所选来源已在实用工具关闭，换个来源或去实用工具打开"}
        items = _fetch(params, kw, wanted, context=context)
        for it in items:
            it["collection"] = it.pop("_coll"); it.pop("_gb", None)
            it["type_label"] = TYPE_LABEL[it["type"]]
            if it["type"] in SHARE_TYPES:
                # 侧栏与探索同口径：光鸭裸链接+password（本体拼 code=）
                it["url"], _code = _normalize_share(
                    it.get("url"), it["type"], it.get("password"))
                if _code:
                    it["password"] = _code
                else:
                    it.pop("password", None)
        return {"items": items, "kw": kw, "types": effective,
                "token_saved": bool((params.get("token") or "").strip()),
                "base": _resolve_base(params, context)}
    if action == "transfer":
        token = (params.get("token") or "").strip()
        if not token:
            return {"error": "未填令牌：到实用工具「盘搜 PanSou」填 OpenAPI 令牌保存后再转存，或复制链接到影视探索转存。"}
        url = (payload.get("url") or "").strip()
        if not url:
            return {"error": "链接为空，重新搜索再转存"}
        provider = {"光鸭": "guangya"}.get(payload.get("type"), payload.get("type") or "115")
        if provider not in SHARE_TYPES + ("magnet", "ed2k"):
            return {"error": "资源类型不支持转存，复制链接手动处理"}
        if provider in ("magnet", "ed2k"):
            path, body = "/api/media/resources/offline", {
                "source": "plugin:ttd-pansou:pansou", "provider": "115", "link": url}
        else:
            share_url, code = _normalize_share(
                url, provider, payload.get("password"))
            path, body = "/api/media/resources/transfer", {
                "source": "plugin:ttd-pansou:pansou", "provider": provider,
                "share_url": share_url}
            if code:
                body["password"] = code
        base = "http://127.0.0.1:12366"  # 插件在本体里跑，写死本地
        req = urllib.request.Request(base + path, method="POST",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            # 不让 HTTPError 裸抛成本体 502「页面动作失败」：带上本体原话
            msg = ""
            try:
                body = json.loads(e.read().decode("utf-8-sig", "replace"))
                if isinstance(body, dict):
                    raw = body.get("message") or body.get("msg") \
                        or body.get("error") or ""
                    msg = raw if isinstance(raw, str) else str(raw)
            except Exception:
                pass
            return {"error": msg or "转存失败：本体返回 HTTP %s，请核对令牌后重试" % e.code}
        except Exception:
            # 超时/断连/非 JSON：可能已提交，结果未知，不误报成功也不盲目重试
            return {"error": "转存回执无法确认，请到本体核对后再重试，避免重复提交"}
        err = _receipt_error(data)
        if err:
            return {"error": err}
        return {"ok": True, "message": "已提交转存"}
    raise ValueError("未知页面动作：" + str(action))
