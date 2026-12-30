"""最近入库抽 8 部上转盘选片。"""
import base64
import io
import json
import os
import random
import sqlite3
import threading
import time
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

DB_CANDIDATES = [
    "/app/db/media_inventory.db",
    "/vol1/1000/TgtoDrive/db/media_inventory.db",
]
DISCOVERY_CANDIDATES = [
    "/app/db/media_discovery.db",
    "/vol1/1000/TgtoDrive/db/media_discovery.db",
]
# 海报缩略图内存缓存：换批重复抽到同一部不重复下载。进程重启即清，不写盘。
POOL_LIMIT = 50  # 片池上限：最近入库最多取这么多，实际数量以返回的 pool_size 为准
PICK_COUNT = 8
POSTER_CACHE_MAX = 64
POSTER_CACHE_TTL = 1800
POSTER_FAIL_TTL = 60
_poster_cache = OrderedDict()  # url -> (expires_at, data_url_or_fallback_url)
_poster_inflight = {}  # url -> threading.Event，并发同图只下载一次
_poster_lock = threading.Lock()


def _candidates(env_name, defaults):
    override = os.environ.get(env_name)
    return ([override] if override else []) + list(defaults)


def _first_existing(candidates):
    return next((p for p in candidates if p and os.path.exists(p)), None)


def _server_id(path):
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        row = conn.execute("SELECT id FROM inventory_servers LIMIT 1").fetchone()
        conn.close()
        return row[0] if row else ""
    except Exception:
        return ""


def _json_object(raw):
    """缓存中的 null、数组和损坏的 JSON 均按缺少元数据处理。"""
    try:
        value = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _tmdb_meta(items):
    """按 (media_type, tmdb_id) 从本体 TMDB 缓存补简介/评分/海报。"""
    path = _first_existing(_candidates("TTD_WHEEL_DISCOVERY_DB", DISCOVERY_CANDIDATES))
    if not path:
        return
    wanted = [(it["media_type"], it["tmdb_id"]) for it in items if it.get("tmdb_id")]
    if not wanted:
        return
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        try:
            marks = ",".join("(?,?)" for _ in wanted)
            args = [v for pair in wanted for v in pair]
            rows = conn.execute(
                "SELECT media_type, tmdb_id, presentation_json FROM media_tmdb_entities "
                "WHERE (media_type, tmdb_id) IN (%s)" % marks, args).fetchall()
        finally:
            conn.close()
    except Exception:
        return
    meta = {}
    for media_type, tmdb_id, payload in rows:
        meta[(media_type, str(tmdb_id))] = _json_object(payload)
    for it in items:
        d = meta.get((it["media_type"], str(it.get("tmdb_id") or "")), {})
        it["overview"] = str(d.get("overview") or "")[:600]
        score = d.get("score")
        it["score"] = round(float(score), 1) if isinstance(score, (int, float)) and score else None
        it["poster_url"] = d["poster_url"] if isinstance(d.get("poster_url"), str) else ""


def _item_key(item):
    """历史排除键：优先媒体类型+TMDB ID（同名翻拍不互排），缺失时片名+年份。"""
    if item.get("tmdb_id"):
        return "%s:%s" % (item.get("media_type") or "movie", item["tmdb_id"])
    return "title:%s|%s" % (item.get("title") or "", item.get("year") or "")


def _parse_exclude(exclude):
    """兼容旧历史：纯片名字符串/只有 title 的记录按片名排；带 key/TMDB 的精确排。"""
    keys, legacy_titles = set(), set()
    for entry in (exclude or [])[:60]:
        if isinstance(entry, dict):
            if entry.get("key"):
                keys.add(str(entry["key"]))
            elif entry.get("tmdb_id"):
                keys.add("%s:%s" % (entry.get("media_type") or "movie", entry["tmdb_id"]))
            elif entry.get("title") and entry.get("year"):
                keys.add("title:%s|%s" % (entry["title"], entry["year"]))
            elif entry.get("title"):
                legacy_titles.add(str(entry["title"]))
        elif isinstance(entry, str) and entry:
            if entry.startswith(("movie:", "tv:", "title:")):
                keys.add(entry)
            else:
                legacy_titles.add(entry)
    return keys, legacy_titles


def _is_excluded(item, keys, legacy_titles):
    return _item_key(item) in keys or item.get("title") in legacy_titles


def _pool():
    path = _first_existing(_candidates("TTD_WHEEL_INVENTORY_DB", DB_CANDIDATES))
    if not path:
        raise RuntimeError("找不到媒体库数据库，请确认在 TgtoDrive 内运行。")
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        rows = conn.execute(
            "SELECT title_sort, type, year, created_at, data, image_id FROM inventory_works "
            "WHERE image_id IS NOT NULL AND image_id!='' ORDER BY created_at DESC LIMIT ?",
            (POOL_LIMIT,)).fetchall()
    finally:
        conn.close()
    default_server_id = _server_id(path)
    pool = []
    for title_sort, typ, year, created_at, data, image_id in rows:
        d = _json_object(data)
        media_type = "tv" if (d.get("type") or typ) == "tv" else "movie"
        pool.append({
            "title": d.get("title") or title_sort or "未命名",
            "type": "剧集" if media_type == "tv" else "电影",
            "media_type": media_type,
            "tmdb_id": str(d.get("tmdb_id") or ""),
            "year": str(d.get("year") or year or ""),
            "genres": d["genres"][:3] if isinstance(d.get("genres"), list) else [],
            "libraries": d.get("libraries") or [],
            "created_at": str(created_at or "")[:10],
            "image_id": d.get("image_id") or image_id or "",
            # 多媒体服务器时优先用作品数据自带的服务器标识，缺失才回退第一条记录
            "server_id": str(d.get("server_id") or d.get("inventory_server_id")
                             or d.get("serverId") or default_server_id or ""),
            "overview": "",
            "score": None,
            "poster_url": "",
        })
    _tmdb_meta(pool)
    return pool


def _small_poster_url(url):
    return url.replace("/t/p/w500/", "/t/p/w185/").replace("/t/p/original/", "/t/p/w185/")


def _fetch_poster(url):
    """下载 TMDB 小图压成 data URL，失败回退小图 URL（前端加载失败仍留文字卡）。"""
    small = _small_poster_url(url)
    try:
        req = urllib.request.Request(small, headers={"User-Agent": "ttd-wheel/0.7.11"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            raw = resp.read(400_000)
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            for width, quality in ((185, 72), (140, 62), (110, 55)):
                buf = io.BytesIO()
                thumb = img.copy()
                thumb.thumbnail((width, width * 3 // 2))
                thumb.save(buf, "JPEG", quality=quality)
                data = buf.getvalue()
                if len(data) <= 90_000:
                    break
            raw = data
        except Exception:
            if len(raw) > 90_000:
                return small
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode()
    except Exception:
        return small


def _poster_data(url):
    """带容量/TTL 的海报缓存；并发同图合并为一次下载，失败短缓存防反复请求。"""
    if not url:
        return ""
    with _poster_lock:
        hit = _poster_cache.get(url)
        if hit and hit[0] > time.time():
            _poster_cache.move_to_end(url)
            return hit[1]
        if hit:
            del _poster_cache[url]
        event = _poster_inflight.get(url)
        leader = event is None
        if leader:
            event = threading.Event()
            _poster_inflight[url] = event
    if not leader:
        event.wait(timeout=10)
        with _poster_lock:
            hit = _poster_cache.get(url)
            if hit and hit[0] > time.time():
                return hit[1]
        return _small_poster_url(url)
    try:
        result = _fetch_poster(url)
    except Exception:
        result = _small_poster_url(url)
    ttl = POSTER_CACHE_TTL if result.startswith("data:") else POSTER_FAIL_TTL
    with _poster_lock:
        _poster_cache[url] = (time.time() + ttl, result)
        _poster_cache.move_to_end(url)
        while len(_poster_cache) > POSTER_CACHE_MAX:
            _poster_cache.popitem(last=False)
        _poster_inflight.pop(url, None)
        event.set()
    return result


def handle_page_action(action, payload, context):
    if action != "pool":
        raise ValueError("未知页面动作")
    payload = payload or {}
    keys, legacy_titles = _parse_exclude(payload.get("exclude"))
    pool = _pool()
    pool_size = len(pool)  # 排除前的实际片池数，前端文案按这个动态显示，不写死上限
    fresh = [p for p in pool if not _is_excluded(p, keys, legacy_titles)]
    if len(fresh) >= PICK_COUNT:
        pool = fresh
    if not pool:
        return {"picks": [], "pool_size": 0, "pool_limit": POOL_LIMIT,
                "source_label": "最近入库", "pick_count": 0}
    picks = random.sample(pool, min(PICK_COUNT, len(pool)))
    # 同批重复海报只请求一次（缓存层另合并跨批/并发重复）
    unique_urls = list(dict.fromkeys(p["poster_url"] for p in picks if p["poster_url"]))
    poster_by_url = {}
    if unique_urls:
        with ThreadPoolExecutor(max_workers=min(8, len(unique_urls))) as ex:
            poster_by_url = dict(zip(unique_urls, ex.map(_poster_data, unique_urls)))
    out = []
    for p in picks:
        out.append({
            "title": p["title"], "type": p["type"], "media_type": p["media_type"],
            "tmdb_id": p["tmdb_id"], "year": p["year"], "genres": p["genres"],
            "libraries": p["libraries"], "created_at": p["created_at"],
            "overview": p["overview"], "score": p["score"],
            "poster": poster_by_url.get(p["poster_url"], ""),
            "key": _item_key(p),
        })
    return {"picks": out, "pool_size": pool_size, "pool_limit": POOL_LIMIT,
            "source_label": "最近入库", "pick_count": len(out)}


def run(params, context):
    pool = _pool()
    if not pool:
        msg = "片池为空，先入库几部再来转。"
        return {"message": msg, "ui": [{"type": "alert", "text": msg, "style": {"tone": "warning"}}]}
    picks = random.sample(pool, min(PICK_COUNT, len(pool)))
    winner = random.choice(picks)
    lines = []
    for i, p in enumerate(picks, 1):
        mark = "👉" if p is winner else "　"
        extra = " · ".join(x for x in [p["type"], p["year"],
                                        "/".join(p["genres"][:2]),
                                        "⭐%.1f" % p["score"] if p["score"] else "",
                                        "入库 " + p["created_at"] if p["created_at"] else ""] if x)
        lines.append("%s %d. %s（%s）" % (mark, i, p["title"], extra))
    msg = "🎡 停在《%s》！\n%s" % (winner["title"], "\n".join(lines))
    ui = [
        {"type": "heading", "text": "🎡 随机选片转盘"},
        *([{"type": "image",
            "src": "/api/media/inventory/servers/%s/images/%s" % (winner["server_id"], winner["image_id"]),
            "alt": winner["title"]}] if winner.get("image_id") and winner.get("server_id") else []),
        {"type": "alert", "text": "今晚推荐：《%s》（%s%s%s）" % (
            winner["title"], winner["type"],
            " · " + winner["year"] if winner["year"] else "",
            " · " + "/".join(winner["genres"][:3]) if winner["genres"] else ""),
         "style": {"tone": "success"}},
        {"type": "text", "text": "本轮 %d 部（👉选中）：\n" % len(picks) + "\n".join(lines)},
        {"type": "text", "text": "海报转盘在侧边栏「随机选片」；再运行可重抽。"},
    ]
    return {"message": msg, "ui": ui}
