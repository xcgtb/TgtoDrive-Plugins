"""随机选片转盘 v0.7.1：最近入库 50 部抽 8 部上转盘。只读，不转存，无需令牌。

v8.10.37 自定义侧边栏页面：page.html/css/js 在沙箱 iframe 里渲染，
通过 handle_page_action 的 pool 动作拿数据。海报优先由插件端下载
TMDB w185 小图压缩成 data URL 返回（8 张合计控制在 900KB 内），
下载失败时回退 TMDB HTTPS URL（清单已声明 image_origins）。
简介/评分来自本体 media_discovery.db 的 TMDB 缓存，查不到就留空。
"""
import base64
import io
import json
import os
import random
import sqlite3
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DB_CANDIDATES = [
    "/app/db/media_inventory.db",
    "/vol1/1000/TgtoDrive/db/media_inventory.db",
]
DISCOVERY_CANDIDATES = [
    "/app/db/media_discovery.db",
    "/vol1/1000/TgtoDrive/db/media_discovery.db",
]


def _first_existing(candidates):
    return next((p for p in candidates if os.path.exists(p)), None)


def _server_id(path):
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        row = conn.execute("SELECT id FROM inventory_servers LIMIT 1").fetchone()
        conn.close()
        return row[0] if row else ""
    except Exception:
        return ""


def _tmdb_meta(items):
    """按 (media_type, tmdb_id) 从本体 TMDB 缓存补简介/评分/海报。"""
    path = _first_existing(DISCOVERY_CANDIDATES)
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
        try:
            meta[(media_type, str(tmdb_id))] = json.loads(payload) if payload else {}
        except Exception:
            pass
    for it in items:
        d = meta.get((it["media_type"], str(it.get("tmdb_id") or "")), {})
        it["overview"] = (d.get("overview") or "")[:600]
        score = d.get("score")
        it["score"] = round(float(score), 1) if isinstance(score, (int, float)) and score else None
        it["poster_url"] = d.get("poster_url") or ""


def _pool():
    path = _first_existing(DB_CANDIDATES)
    if not path:
        raise RuntimeError("找不到媒体库数据库 media_inventory.db，请确认插件在 TgtoDrive 容器内运行。")
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        rows = conn.execute(
            "SELECT title_sort, type, year, created_at, data FROM inventory_works "
            "WHERE image_id IS NOT NULL AND image_id!='' ORDER BY created_at DESC LIMIT 50"
        ).fetchall()
    finally:
        conn.close()
    server_id = _server_id(path)
    pool = []
    for title_sort, typ, year, created_at, data in rows:
        try:
            d = json.loads(data) if data else {}
        except Exception:
            d = {}
        media_type = "tv" if (d.get("type") or typ) == "tv" else "movie"
        pool.append({
            "title": d.get("title") or title_sort or "未命名",
            "type": "剧集" if media_type == "tv" else "电影",
            "media_type": media_type,
            "tmdb_id": str(d.get("tmdb_id") or ""),
            "year": str(d.get("year") or year or ""),
            "genres": (d.get("genres") or [])[:3],
            "libraries": d.get("libraries") or [],
            "created_at": (created_at or "")[:10],
            "image_id": d.get("image_id") or "",
            "server_id": server_id,
            "overview": "",
            "score": None,
            "poster_url": "",
        })
    _tmdb_meta(pool)
    return pool


def _poster_data(url):
    """下载 TMDB w185 海报压成 data URL；失败回退原 URL（已声明 image_origins）。"""
    if not url:
        return ""
    small = url.replace("/t/p/w500/", "/t/p/w185/").replace("/t/p/original/", "/t/p/w185/")
    try:
        req = urllib.request.Request(small, headers={"User-Agent": "ttd-wheel/0.7.1"})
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


def handle_page_action(action, payload, context):
    if action != "pool":
        raise ValueError("未知页面动作")
    payload = payload or {}
    exclude = {str(t) for t in (payload.get("exclude") or [])[:60]}
    pool = _pool()
    fresh = [p for p in pool if p["title"] not in exclude]
    if len(fresh) >= 8:
        pool = fresh
    if not pool:
        return {"picks": [], "pool_size": 0}
    picks = random.sample(pool, min(8, len(pool)))
    with ThreadPoolExecutor(max_workers=8) as ex:
        posters = list(ex.map(lambda p: _poster_data(p["poster_url"]), picks))
    out = []
    for p, poster in zip(picks, posters):
        out.append({
            "title": p["title"], "type": p["type"], "media_type": p["media_type"],
            "tmdb_id": p["tmdb_id"], "year": p["year"], "genres": p["genres"],
            "libraries": p["libraries"], "created_at": p["created_at"],
            "overview": p["overview"], "score": p["score"], "poster": poster,
        })
    return {"picks": out, "pool_size": len(pool)}


def run(params, context):
    pool = _pool()
    if not pool:
        msg = "片池是空的：媒体库还没有入库作品，先入库几部再来转。"
        return {"message": msg, "ui": [{"type": "alert", "text": msg, "style": {"tone": "warning"}}]}
    picks = random.sample(pool, min(8, len(pool)))
    winner = random.choice(picks)
    lines = []
    for i, p in enumerate(picks, 1):
        mark = "👉" if p is winner else "　"
        extra = " · ".join(x for x in [p["type"], p["year"],
                                        "/".join(p["genres"][:2]),
                                        "⭐%.1f" % p["score"] if p["score"] else "",
                                        "入库 " + p["created_at"] if p["created_at"] else ""] if x)
        lines.append("%s %d. %s（%s）" % (mark, i, p["title"], extra))
    msg = "🎡 转盘停在《%s》！今晚就看它。\n%s" % (winner["title"], "\n".join(lines))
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
        {"type": "text", "text": "本轮转盘 8 部（最近入库 50 部里抽，👉 为选中）：\n" + "\n".join(lines)},
        {"type": "text", "text": "想要海报转盘动画，点侧边栏「随机选片」。不满意？再运行一次重新转。"},
    ]
    return {"message": msg, "ui": ui}
