import json, re, urllib.request
from datetime import datetime

VERSION = "0.2.0"
DEFAULT_BASE = "https://pansou.259952.xyz"
TYPE_LABEL = {"115": "115", "123": "123", "magnet": "磁力", "ed2k": "ED2K"}

def _types(params, wanted=None):
    out = []
    for t in ("115", "123", "magnet", "ed2k"):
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

def _fetch(params, kw, wanted=None):
    base = (params.get("api_base") or DEFAULT_BASE).rstrip("/")
    types = _types(params, wanted)
    if not types or not kw:
        return []
    body = json.dumps({"kw": kw, "res": "merged_by_type", "cloud_types": types}).encode()
    req = urllib.request.Request(base + "/api/search", data=body,
        headers={"Content-Type": "application/json", "User-Agent": "ttd-pansou/" + VERSION})
    with urllib.request.urlopen(req, timeout=12) as r:
        data = json.load(r)
    merged = (data.get("data") or {}).get("merged_by_type") or {}
    items, seen_url, seen_title = [], set(), set()
    for t in types:
        for it in merged.get(t) or []:
            url = (it.get("url") or "").strip()
            if not url:
                continue
            key = re.sub(r"[?#].*$", "", url).rstrip("/").lower()
            title = _clean_title(it.get("note"), kw)
            tkey = (t, re.sub(r"[\s【】\[\]()（）·・\-_]", "", title).lower())
            if key in seen_url or tkey in seen_title:
                continue
            seen_url.add(key); seen_title.add(tkey)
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
    def score(it):
        s = 0
        if it["type"] == "115":
            s += 40
        elif it["type"] == "123":
            s += 30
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
    items.sort(key=score, reverse=True)
    return items[:60]

def run(params, context):
    return "打开侧边栏「盘搜」搜索，或在影视探索作品详情里看盘搜资源。"

def search_resources(query, params, context):
    items = _fetch(params, query.get("title") or "")
    for it in items:
        it.pop("type", None); it.pop("_coll", None); it.pop("_gb", None)
    return {"items": items}

def handle_page_action(action, payload, context):
    payload = payload or {}
    params = (context or {}).get("params") or {}
    if action == "search":
        kw = (payload.get("kw") or "").strip()[:120]
        if not kw:
            return {"items": [], "error": "先输入关键词"}
        wanted = [t for t in (payload.get("types") or []) if t in TYPE_LABEL] or None
        items = _fetch(params, kw, wanted)
        for it in items:
            it["collection"] = it.pop("_coll"); it.pop("_gb", None)
            it["type_label"] = TYPE_LABEL[it["type"]]
        return {"items": items, "kw": kw}
    if action == "transfer":
        token = (params.get("token") or "").strip()
        if not token:
            return {"error": "先在插件设置填 OpenAPI 令牌才能侧边栏转存，或复制链接到影视探索转存。"}
        url = (payload.get("url") or "").strip()
        provider = payload.get("type") or "115"
        if provider in ("magnet", "ed2k"):
            path, body = "/api/media/resources/offline", {
                "source": "plugin:ttd-pansou:pansou", "provider": "115", "link": url}
        else:
            path, body = "/api/media/resources/transfer", {
                "source": "plugin:ttd-pansou:pansou", "provider": provider, "share_url": url}
            if payload.get("password"):
                body["password"] = payload["password"]
        base = (params.get("base") or "http://127.0.0.1:12366").rstrip("/")
        req = urllib.request.Request(base + path, method="POST",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        if data.get("success") is False:
            return {"error": str(data.get("message") or data.get("error") or "转存失败")}
        return {"ok": True, "message": "已提交转存"}
    raise ValueError("未知页面动作：" + str(action))
