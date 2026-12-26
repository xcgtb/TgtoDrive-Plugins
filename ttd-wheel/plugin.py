"""随机选片转盘：从最近入库新片随机抽 8 部，选定一部今晚看。只读，不转存。"""
import json
import os
import random
import sqlite3

DB_CANDIDATES = [
    "/app/db/media_inventory.db",
    "/vol1/1000/TgtoDrive/db/media_inventory.db",
]


def _server_id(path):
    try:
        conn=sqlite3.connect("file:%s?mode=ro"%path,uri=True)
        row=conn.execute("SELECT id FROM inventory_servers LIMIT 1").fetchone(); conn.close()
        return row[0] if row else ""
    except Exception:
        return ""


def _pool():
    path = next((p for p in DB_CANDIDATES if os.path.exists(p)), None)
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
    pool = []
    for title_sort, typ, year, created_at, data in rows:
        try:
            d = json.loads(data) if data else {}
        except Exception:
            d = {}
        pool.append({
            "title": d.get("title") or title_sort or "未命名",
            "type": "剧集" if (d.get("type") or typ) == "tv" else "电影",
            "year": str(d.get("year") or year or ""),
            "genres": d.get("genres") or [],
            "libraries": d.get("libraries") or [],
            "created_at": (created_at or "")[:10],
            "image_id": d.get("image_id") or "",
            "server_id": _server_id(path),
        })
    return pool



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
                                        "入库 " + p["created_at"] if p["created_at"] else ""] if x)
        lines.append("%s %d. %s（%s）" % (mark, i, p["title"], extra))
    msg = "🎡 转盘停在《%s》！今晚就看它。\n%s" % (winner["title"], "\n".join(lines))
    ui = [
        {"type": "heading", "text": "🎡 随机选片转盘"},
        *([{"type":"image","src":"/api/media/inventory/servers/%s/images/%s"%(winner["server_id"],winner["image_id"]),"alt":winner["title"]}] if winner.get("image_id") and winner.get("server_id") else []),
        {"type": "alert", "text": "今晚推荐：《%s》（%s%s%s）" % (
            winner["title"], winner["type"],
            " · " + winner["year"] if winner["year"] else "",
            " · " + "/".join(winner["genres"][:3]) if winner["genres"] else ""),
         "style": {"tone": "success"}},
        {"type": "text", "text": "本轮转盘 8 部（最近入库 50 部里抽，👉 为选中）：\n" + "\n".join(lines)},
        {"type": "text", "text": "不满意？再运行一次重新转。"},
    ]
    return {"message": msg, "ui": ui}
