"""聚合热榜：推荐/电视剧/电影/短剧/动漫/综艺分类热播，点选搜资源转存。

数据走本体榜单接口 /api/media/rankings/{provider}（豆瓣/猫眼多榜合并去重），
不用再切来源逐个看。搜资源/转存走本体 resources 接口，积分点转存才扣。
"""
import json
import os
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

VERSION = "0.2.0"
BASE = "http://127.0.0.1:12366"  # 插件在本体里跑，写死本地
CACHE_TTL = 1800  # 榜单缓存 30 分钟，点刷新强制重拉

# 分类 -> [(provider, media_type, 来源标签)]，多榜合并去重；推荐/短剧由其它分类派生
FEEDS = {
    "tv": [("douban", "tv_realtime", "豆瓣实时"), ("douban", "tv_domestic", "豆瓣国产剧"),
           ("maoyan", "tv", "猫眼电视剧"), ("maoyan", "web_tv", "猫眼网络剧"),
           ("tencent", "tv", "腾讯电视剧")],
    "movie": [("douban", "movie_realtime", "豆瓣实时"), ("douban", "movie_hot", "豆瓣热门"),
              ("maoyan", "movie", "猫眼电影"), ("tencent", "movie", "腾讯电影")],
    "anime": [("douban", "tv_animation", "豆瓣动画"), ("tencent", "cartoon", "腾讯动漫")],
    "variety": [("douban", "tv_variety_show", "豆瓣综艺"), ("maoyan", "variety", "猫眼综艺")],
}
CATEGORIES = [("recommend", "推荐"), ("tv", "电视剧"), ("movie", "电影"),
              ("short", "短剧"), ("anime", "动漫"), ("variety", "综艺")]
BOARD_LIMIT = 36
COUNTRY = {"CN": "中国大陆", "HK": "中国香港", "TW": "中国台湾", "US": "美国",
           "GB": "英国", "JP": "日本", "KR": "韩国", "FR": "法国", "DE": "德国",
           "IN": "印度", "TH": "泰国", "ES": "西班牙", "IT": "意大利", "CA": "加拿大",
           "AU": "澳大利亚", "RU": "俄罗斯"}


def _token(params):
    return ((params or {}).get("token") or "").strip()


def _req(token, path, method="GET", body=None, timeout=30):
    req = urllib.request.Request(
        BASE + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _score(it):
    for key in ("douban_rating", "score"):
        v = it.get(key)
        if isinstance(v, (int, float)) and v:
            return round(float(v), 1)
    return None


def _norm_board_item(it, label):
    poster = it.get("poster_url") or ""
    return {
        "title": it.get("title") or "未命名",
        "year": str(it.get("year") or ""),
        "media_type": it.get("media_type") or "tv",
        "tmdb_id": it.get("tmdb_id") or "",
        "score": _score(it),
        "poster": poster.replace("/t/p/w500/", "/t/p/w185/"),
        "overview": (it.get("overview") or "")[:220],
        "genres": (it.get("genres") or [])[:3],
        "rank": it.get("rank") or 999,
        "backdrop": (it.get("backdrop_url") or "").replace("/t/p/w1280/", "/t/p/w780/"),
        "country": COUNTRY.get((it.get("origin_country") or [""])[0],
                               (it.get("origin_country") or [""])[0]),
        "popularity": it.get("popularity") or 0,
        "heat": it.get("maoyan_heat") or 0,
        "release_date": it.get("release_date") or "",
        "episodes": 0, "ep_runtime": 0, "status": "",
        "sources": [label],
    }


def _merge(items):
    """同片（tmdb_id 优先，否则片名+年份）合并，来源标签叠加，名次取最好。"""
    merged = {}
    order = []
    for it in items:
        key = ("tmdb:%s:%s" % (it["media_type"], it["tmdb_id"])) if it["tmdb_id"] \
            else ("title:%s|%s" % (it["title"], it["year"]))
        if key in merged:
            cur = merged[key]
            for s in it["sources"]:
                if s not in cur["sources"]:
                    cur["sources"].append(s)
            cur["rank"] = min(cur["rank"], it["rank"])
            if not cur["score"] and it["score"]:
                cur["score"] = it["score"]
            if not cur["overview"] and it["overview"]:
                cur["overview"] = it["overview"]
            if not cur["poster"] and it["poster"]:
                cur["poster"] = it["poster"]
            if not cur["backdrop"] and it["backdrop"]:
                cur["backdrop"] = it["backdrop"]
            cur["popularity"] = max(cur["popularity"], it["popularity"])
            cur["heat"] = max(cur["heat"], it["heat"])
        else:
            merged[key] = it
            order.append(key)
    out = [merged[k] for k in order]
    # 多榜都上榜的靠前，其次名次、评分
    out.sort(key=lambda x: (-len(x["sources"]), x["rank"], -(x["score"] or 0)))
    return out[:BOARD_LIMIT]


def _fetch_feeds(token, feeds):
    def one(feed):
        provider, mtype, label = feed
        q = urllib.parse.urlencode({"media_type": mtype, "region": "GLOBAL",
                                    "page": 1, "page_size": 20})
        try:
            d = _req(token, "/api/media/rankings/%s?%s" % (provider, q), timeout=25)
            items = ((d.get("data") or {}).get("items")) or []
            return [_norm_board_item(it, label) for it in items if it.get("title")]
        except Exception:
            return []
    with ThreadPoolExecutor(max_workers=len(feeds)) as ex:
        groups = list(ex.map(one, feeds))
    return _merge([it for g in groups for it in g])


def _enrich(token, items):
    """剧集补总集数/集长/状态（本体详情），给海报徽标和短剧筛选；失败留空不编。"""
    tv = [it for it in items if it["media_type"] == "tv" and it["tmdb_id"]]
    def one(it):
        try:
            d = _req(token, "/api/media/details/tmdb/tv/%s" % it["tmdb_id"], timeout=20)
            data = d.get("data") or {}
            it["episodes"] = data.get("number_of_episodes") or 0
            rt = data.get("episode_run_time") or []
            it["ep_runtime"] = min(rt) if rt else 0
            it["status"] = data.get("status") or ""
            if not it["genres"] and data.get("genres"):
                it["genres"] = data["genres"][:3]
            if not it["score"] and data.get("score"):
                it["score"] = round(float(data["score"]), 1)
        except Exception:
            pass
    if tv:
        with ThreadPoolExecutor(max_workers=10) as ex:
            list(ex.map(one, tv))
    return items


def _badge(it):
    """海报底部徽标：集数 · 年份 · 地区（集数是 TMDB 总集数，不冒充更新至）。"""
    parts = []
    if it.get("episodes"):
        parts.append(("全" if it.get("status") == "Ended" else "共")
                     + "%s集" % it["episodes"])
    if it.get("year"):
        parts.append(it["year"])
    if it.get("country"):
        parts.append(it["country"])
    return " · ".join(parts)


def _is_short(it):
    return bool((it.get("ep_runtime") and it["ep_runtime"] <= 20)
                or "短剧" in (it.get("genres") or []))


def _build_categories(token):
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as ex:
        fetched = dict(zip(FEEDS, ex.map(lambda k: _fetch_feeds(token, FEEDS[k]), FEEDS)))
    # 同一片跨分类只补一次详情
    seen, uniq = set(), []
    for items in fetched.values():
        for it in items:
            k = (it["media_type"], str(it["tmdb_id"]), it["title"])
            if k not in seen:
                seen.add(k); uniq.append(it)
    _enrich(token, uniq)
    by_key = {(it["media_type"], str(it["tmdb_id"]), it["title"]): it for it in uniq}
    for key, items in fetched.items():
        fetched[key] = [by_key[(it["media_type"], str(it["tmdb_id"]), it["title"])]
                        for it in items]
    # 推荐：各分类轮流取头部混排，去重
    recommend, used = [], set()
    pools = [fetched[k] for k in ("tv", "variety", "anime", "movie")]
    for i in range(BOARD_LIMIT):
        for pool in pools:
            if i < len(pool):
                it = pool[i]
                k = (it["media_type"], str(it["tmdb_id"]), it["title"])
                if k not in used:
                    used.add(k); recommend.append(it)
    cats = {"recommend": recommend[:BOARD_LIMIT],
            "short": [it for it in fetched["tv"] if _is_short(it)]}
    cats.update(fetched)
    return [{"key": k, "title": t, "items": cats.get(k, [])}
            for k, t in CATEGORIES]


def _cache_path(context):
    d = (context or {}).get("data_dir")
    return os.path.join(d, "boards_cache_v2.json") if d else None


def _boards(params, context, force=False):
    token = _token(params)
    if not token:
        return {"error": "先在插件设置填 OpenAPI 令牌（和追更/盘搜同一个）。"}
    path = _cache_path(context)
    if path and not force:
        try:
            with open(path, encoding="utf-8") as f:
                cache = json.load(f)
            if time.time() - cache.get("at", 0) < CACHE_TTL and cache.get("boards"):
                return {"boards": cache["boards"], "cached": True}
        except Exception:
            pass
    boards = _build_categories(token)
    if not any(b["items"] for b in boards):
        return {"error": "榜单拉不到，检查令牌或本体榜单来源。"}
    if path:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"at": time.time(), "boards": boards}, f, ensure_ascii=False)
        except Exception:
            pass
    return {"boards": boards, "cached": False}


def _norm_resource(it):
    pts = it.get("unlock_points")
    known = bool(it.get("points_known")) and isinstance(pts, (int, float))
    return {
        "source": it.get("source") or "",
        "provider": it.get("provider") or "",
        "provider_label": it.get("provider_label") or it.get("provider") or "",
        "link_type": it.get("link_type") or "",
        "slug": it.get("slug") or "",
        "share_url": it.get("share_url") or "",
        "password": it.get("password") or it.get("access_code") or "",
        "points": int(pts) if known else None,
        "points_known": known,
        "title": it.get("title") or "",
        "remark": (it.get("remark") or "")[:140],
        "size": it.get("size") or "",
        "sharer": it.get("sharer") or "",
        "quality": " ".join(x for x in [
            str(it.get("resolution") or ""),
            " ".join(it.get("resource_spec_tags") or [])] if x).strip()[:60],
    }


def _search(params, payload):
    token = _token(params)
    if not token:
        return {"error": "先在插件设置填 OpenAPI 令牌。"}
    title = (payload.get("title") or "").strip()[:120]
    if not title:
        return {"error": "缺片名"}
    body = {"title": title,
            "media_type": payload.get("media_type") or "tv"}
    if payload.get("tmdb_id"):
        try:
            body["tmdb_id"] = int(payload["tmdb_id"])
        except Exception:
            pass
    d = _req(token, "/api/media/resources/search", "POST", body, timeout=90)
    data = d.get("data") or {}
    items = [_norm_resource(it) for it in (data.get("items") or [])]
    # 零分/低分优先，价格未知垫底
    items.sort(key=lambda x: (0, x["points"]) if x["points_known"] else (1, 0))
    return {"items": items[:30], "title": title}


def _receipt_error(data):
    """本体转存回执判失败（失败优先），认不出成功标志不误报已提交。"""
    if not isinstance(data, dict):
        return "转存回执无法确认，请到本体核对后再重试，避免重复提交"
    msg = str(data.get("message") or data.get("error") or "").strip()
    if data.get("success") is False or data.get("ok") is False:
        return msg or "转存失败"
    code = data.get("code")
    if code is not None:
        try:
            n = int(str(code).strip())
            code_ok = n == 0 or 200 <= n < 300
        except Exception:
            code_ok = str(code).strip().lower() in ("ok", "success")
        if not code_ok:
            return msg or "转存失败（code %s）" % code
    if data.get("error") and data.get("data") is None:
        return msg or "转存失败"
    if data.get("success") is True or data.get("ok") is True or data.get("data") is not None:
        return None
    return "转存回执无法确认，请到本体核对后再重试，避免重复提交"


def _transfer(params, payload):
    token = _token(params)
    if not token:
        return {"error": "先在插件设置填 OpenAPI 令牌。"}
    if not payload.get("points_known"):
        return {"error": "这条价格未知，不转存，去影视探索确认。"}
    provider = payload.get("provider") or "115"
    link_type = payload.get("link_type") or ""
    if link_type in ("magnet", "ed2k") or provider == "offline":
        url = (payload.get("share_url") or "").strip()
        if not url:
            return {"error": "离线链接为空，不提交。"}
        path, body = "/api/media/resources/offline", {
            "source": payload.get("source") or "plugin:ttd-hotboard:hotboard",
            "provider": "115", "link": url}
    else:
        body = {"source": payload.get("source") or "",
                "provider": provider,
                "target_provider": provider,
                "slug": payload.get("slug") or "",
                "max_points": payload.get("points"),
                "confirmed": True}
        if payload.get("share_url"):
            body["share_url"] = payload["share_url"]
        if payload.get("password"):
            body["password"] = payload["password"]
        path = "/api/media/resources/transfer"
    d = _req(token, path, "POST", body, timeout=60)
    err = _receipt_error(d)
    if err:
        return {"error": err}
    return {"ok": True, "message": "已提交转存（%s 分）" % payload.get("points")}


def handle_page_action(action, payload, context):
    payload = payload or {}
    params = (context or {}).get("params") or {}
    if action == "boards":
        return _boards(params, context, force=bool(payload.get("force")))
    if action == "search":
        return _search(params, payload)
    if action == "transfer":
        return _transfer(params, payload)
    raise ValueError("未知页面动作：" + str(action))


def run(params, context):
    r = _boards(params, context)
    if r.get("error"):
        return {"message": r["error"],
                "ui": [{"type": "alert", "text": r["error"],
                        "style": {"tone": "warning"}}]}
    lines = []
    for b in r["boards"]:
        if not b["items"]:
            continue
        lines.append("【%s】%s" % (b["title"], "、".join(
            "%s%s" % (it["title"], "⭐%.1f" % it["score"] if it["score"] else "")
            for it in b["items"][:8])))
    msg = "\n".join(lines)
    return {"message": msg, "ui": [
        {"type": "heading", "text": "🔥 聚合热榜"},
        {"type": "text", "text": msg},
        {"type": "text", "text": "海报榜单在侧边栏「聚合热榜」，分类切换点片搜资源转存。"},
    ]}
