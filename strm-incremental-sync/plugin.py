# -*- coding: utf-8 -*-
"""
TTD「手动增量同步」触发插件：自动发现已保存组逐个触发，冲突（409）等待重试。
用法见 README.md。
"""

import os
import json
import time
import requests

PLUGIN_MANIFEST = {
    "schema_version": 1,
    "id": "strm-incremental-sync",
    "name": "STRM 增量同步触发",
    "version": "1.2.1",
    "description": "触发全部已保存的手动增量组，冲突自动等待；可配 mdc webhook。",
    "author": "β",
    "timeout": 600,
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
            "help": "空=全部组；填目录名/ID/STRM路径关键词只同步匹配组。",
        },
        {
            "name": "token",
            "label": "OpenAPI 令牌（可留空）",
            "type": "password",
            "default": "",
            "help": "OpenAPI 页创建；空则读环境变量 TGTO_OPENAPI_TOKEN。",
        },
        {
            "name": "wait_seconds",
            "label": "等待同网盘任务结束上限（秒）",
            "type": "number",
            "default": 300,
            "help": "同网盘已有任务时最多等几秒；0=不等待，勿超600。",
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
