# -*- coding: utf-8 -*-
"""触发已保存的手动增量组同步 STRM。"""

import os
import json
import time
import requests
from pathlib import Path

PLUGIN_MANIFEST = {
    "schema_version": 1,
    "id": "strm-incremental-sync",
    "name": "STRM 增量同步触发",
    "version": "1.2.3",
    "description": "触发已保存的手动增量组同步 STRM。",
    "author": "β",
    "timeout": 600,
    "sidebar": {
        "label": "增量同步", "icon": "🔄", "group": "影视发现", "order": 14,
        "page_js": "page.js", "page_html": "page.html", "page_css": "page.css",
        "actions": ["get_settings", "save_settings", "run_now"],
    },
    "inputs": [
        {
            "name": "provider",
            "label": "网盘类型",
            "type": "select",
            "default": "115",
            "options": [
                {"label": "115 网盘", "value": "115"},
                {"label": "123 云盘", "value": "123"},
                {"label": "光鸭云盘", "value": "guangya"},
            ],
        },
        {
            "name": "only",
            "label": "只同步这个目录（可留空）",
            "type": "text",
            "default": "",
            "help": "空=全部组，填关键词只同步匹配组。",
        },
        {
            "name": "token",
            "label": "OpenAPI 令牌（可留空）",
            "type": "password",
            "default": "",
            "help": "OpenAPI 页创建，空则读环境变量。",
        },
        {
            "name": "wait_seconds",
            "label": "等待同网盘任务结束上限（秒）",
            "type": "number",
            "default": 300,
            "help": "同网盘有任务时最多等几秒，0=不等待。",
        },
    ],
}

POLL_INTERVAL = 3
DEFAULT_WAIT_SECONDS = 300


def _call(method, path, base_url, token, payload=None):
    """发请求并返回 (status_code, json_or_None, text)。"""
    url = base_url.rstrip("/") + path
    headers = {"Authorization": "Bearer " + token}
    if method == "GET":
        resp = requests.get(url, headers=headers, timeout=(5, 120), allow_redirects=False)
    else:
        headers["Content-Type"] = "application/json"
        resp = requests.post(url, headers=headers, json=payload, timeout=(5, 120), allow_redirects=False)
    try:
        data = resp.json()
    except ValueError:
        data = None
    return resp.status_code, data, resp.text


def _request(method, path, base_url, token, payload=None):
    status, data, text = _call(method, path, base_url, token, payload)
    if not (200 <= status < 300):
        raise RuntimeError("TTD 接口调用失败：HTTP %s %s" % (status, text[:300]))
    if data is None:
        raise RuntimeError("TTD 返回非 JSON：%s" % text[:300])
    if isinstance(data, dict) and data.get("success") is False:
        raise RuntimeError(
            "TTD 接口返回失败：%s"
            % (data.get("message") or data.get("error") or json.dumps(data, ensure_ascii=False))
        )
    return data


def _running_tasks(base_url, token, provider):
    """查询该网盘正在运行的任务列表；查询失败返回 None。"""
    status, data, _ = _call("GET", "/api/manual-strm-groups?provider=" + provider, base_url, token)
    if not (200 <= status < 300) or not isinstance(data, dict):
        return None
    tasks = data.get("tasks") or {}
    if isinstance(tasks, dict):
        tasks = list(tasks.values())
    if not isinstance(tasks, list):
        return []
    return [t for t in tasks if isinstance(t, dict) and str(t.get("status") or "").lower() == "running"]


def _trigger(base_url, token, provider, group_id, deadline):
    """触发一个组的同步；遇到 409（同网盘已有任务）就等任务结束再重试。"""
    waited = 0
    while True:
        status, data, text = _call("POST", "/api/manual-strm-groups/run", base_url, token,
                                   {"provider": provider, "id": group_id})
        if 200 <= status < 300:
            data = data if isinstance(data, dict) else {}
            msg = data.get("message") or "已触发"
            if waited:
                msg = "等待 %d 秒后触发：%s" % (waited, msg)
            return True, msg, data.get("task_id", "")
        if status != 409:
            msg = ""
            if isinstance(data, dict):
                msg = data.get("message") or data.get("error") or ""
            return False, "HTTP %s %s" % (status, (msg or text)[:200]), ""
        # 409：该配置或同网盘已有任务在跑，轮询等它结束再重试
        while True:
            if time.time() >= deadline:
                return False, "等待同网盘已有任务结束超时（已等 %d 秒），未触发" % waited, ""
            time.sleep(POLL_INTERVAL)
            waited += POLL_INTERVAL
            running = _running_tasks(base_url, token, provider)
            if running is None:
                continue  # 查询失败，继续等
            if not running:
                break


def run(params, context):
    token = (params.get("token") or "").strip() or (os.environ.get("TGTO_OPENAPI_TOKEN") or "").strip()
    if not token:
        raise ValueError(
            "未配置令牌：请在插件表单「OpenAPI 令牌」里填写，"
            "或在 TTD 容器环境变量 TGTO_OPENAPI_TOKEN 中设置。"
        )

    provider = (params.get("provider") or "115").strip()
    only = (params.get("only") or "").strip()
    try:
        raw_wait = params.get("wait_seconds")
        wait_seconds = DEFAULT_WAIT_SECONDS if raw_wait in (None, "") else int(float(raw_wait))
    except (TypeError, ValueError):
        wait_seconds = DEFAULT_WAIT_SECONDS
    if wait_seconds < 0:
        wait_seconds = 0
    base_url = (os.environ.get("TGTO_OPENAPI_BASE_URL") or "").strip() or "http://127.0.0.1:12366"

    # 1) 自动发现该网盘已保存的手动增量组
    data = _request("GET", "/api/manual-strm-groups?provider=" + provider, base_url, token)
    groups = data.get("groups", [])
    if not groups:
        return {
            "success": False,
            "message": "当前网盘(%s)没有已保存的「手动增量同步」目录，请先到 TTD「STRM 生成 → 手动增量同步」里添加。" % provider,
        }

    # 2) 可选：按目录名 / 源目录 ID / STRM 路径关键词过滤
    if only:
        kw = only.lower()
        matched = [
            g for g in groups
            if kw in (g.get("folder_name") or "").lower()
            or kw in str(g.get("folder_id") or "").lower()
            or kw in (g.get("strm_dir") or "").lower()
        ]
        if not matched:
            names = "、".join(g.get("folder_name") or str(g.get("folder_id") or "") for g in groups)
            return {"success": False, "message": "没有名字/ID/路径里含「%s」的组。当前已有的组：%s" % (only, names)}
        groups = matched

    # 3) 逐个触发（同网盘同一时间只能跑一个任务，遇到 409 等它结束再继续）
    deadline = time.time() + wait_seconds
    results = []
    ok_count = 0
    for g in groups:
        gid = g.get("id")
        ok, msg, task_id = _trigger(base_url, token, provider, gid, deadline)
        if ok:
            ok_count += 1
        results.append({
            "目录": g.get("folder_name") or str(g.get("folder_id") or ""),
            "组ID": gid,
            "结果": msg,
            "task_id": task_id,
        })

    success = ok_count == len(groups)
    out = {
        "success": success,
        "已触发组数": ok_count,
        "总组数": len(groups),
        "结果": results,
    }
    if not success:
        out["message"] = "有 %s 个组未触发（成功 %s/%s），详见「结果」。" % (
            len(groups) - ok_count, ok_count, len(groups))
    return out


def _page_status(params, context):
    has = bool((params.get("token") or "").strip()
               or (os.environ.get("TGTO_OPENAPI_TOKEN") or "").strip())
    return ["网盘 %s · 令牌%s" % (params.get("provider") or "115",
                                   "已配置" if has else "未配置")]


def _page_extra(action, payload, context):
    if action != "run_now":
        return None
    params = _page_params(context)
    token = (params.get("token") or "").strip() or \
        (os.environ.get("TGTO_OPENAPI_TOKEN") or "").strip()
    if not token:
        raise ValueError("先填 OpenAPI 令牌并保存。")
    base_url = (os.environ.get("TGTO_OPENAPI_BASE_URL") or "").strip() \
        or "http://127.0.0.1:12366"
    _request("POST", "/api/toolbox/plugins/strm-incremental-sync/run",
             base_url, token, {"params": params, "save_settings": False})
    return {"message": "已提交增量同步，稍后在插件运行记录看结果。"}


# ---------- 侧边栏设置页（与插件表单同一份 settings.json） ----------
_PAGE_FIELDS = [('provider', 'select', '115', ['115', '123', 'guangya']), ('only', 'text', '', None), ('token', 'secret', '', None), ('wait_seconds', 'number', 300, (0, 86400))]


def _page_settings_path(context):
    return Path((context or {}).get("data_dir") or ".").parent / "settings.json"


def _page_load_doc(context):
    try:
        doc = json.loads(_page_settings_path(context).read_text(encoding="utf-8"))
    except Exception:
        doc = {}
    return doc if isinstance(doc, dict) else {}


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


def _page_get(context):
    params = _page_params(context)
    values, saved = _page_public(params)
    return {"values": values, "secret_saved": saved,
            "status": _page_status_lines(params, context)}


def _page_save(payload, context):
    payload = payload or {}
    doc = _page_load_doc(context)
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
    doc["params"] = new
    doc["saved_at"] = int(time.time())
    path = _page_settings_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.%s" % os.getpid())
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    values, saved = _page_public(new)
    return {"message": "设置已保存", "values": values, "secret_saved": saved,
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
