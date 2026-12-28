import json, urllib.request

def run(params, context):
    return "盘搜已接入影视探索，打开作品详情即可检索。"

def search_resources(query, params, context):
    base = (params.get("api_base") or "https://pansou.259952.xyz").rstrip("/")
    types = []
    if params.get("enable_115", True): types.append("115")
    if params.get("enable_123", True): types.append("123")
    if params.get("enable_magnet", True): types.append("magnet")
    if params.get("enable_ed2k", True): types.append("ed2k")
    if not types: return {"items": []}
    body = json.dumps({"kw": query["title"], "res": "merged_by_type", "cloud_types": types}).encode()
    req = urllib.request.Request(base + "/api/search", data=body, headers={"Content-Type": "application/json", "User-Agent": "ttd-pansou/0.1.0"})
    with urllib.request.urlopen(req, timeout=12) as r:
        data = json.load(r)
    merged = (data.get("data") or {}).get("merged_by_type") or {}
    items, seen = [], set()
    for t in types:
        for it in merged.get(t) or []:
            url = it.get("url") or ""
            if not url or url in seen: continue
            seen.add(url)
            item = {"title": (it.get("note") or query["title"])[:500], "url": url}
            if it.get("password"): item["password"] = it["password"]
            if it.get("datetime"): item["published_at"] = it["datetime"]
            items.append(item)
            if len(items) >= 60: return {"items": items}
    return {"items": items}
