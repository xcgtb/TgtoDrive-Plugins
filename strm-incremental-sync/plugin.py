# -*- coding: utf-8 -*-
"""触发已保存的手动增量组同步 STRM。"""

import copy
import os
import json
import threading
import time
import requests
from pathlib import Path

PLUGIN_MANIFEST = {
    "schema_version": 1,
    "id": "strm-incremental-sync",
    "name": "STRM 增量同步触发",
    "version": "1.2.21",
    "description": "触发已保存的手动增量组同步 STRM。",
    "author": "β",
    "timeout": 600,
    "inputs": [
        {
            "name": "provider",
            "label": "网盘类型",
            "type": "select",
            "default": "115",
            "options": [
                {
                    "label": "115",
                    "value": "115"
                },
                {
                    "label": "123",
                    "value": "123"
                },
                {
                    "label": "光鸭",
                    "value": "guangya"
                }
            ]
        },
        {
            "name": "only",
            "label": "只同步目录（可留空）",
            "type": "text",
            "default": "",
            "help": "空=全部，填关键词只同步匹配组。"
        },
        {
            "name": "token",
            "label": "OpenAPI 令牌（必填）",
            "type": "password",
            "default": "",
            "help": "实用工具 → OpenAPI 创建。"
        },
        {
            "name": "wait_seconds",
            "label": "等待上限（秒）",
            "type": "number",
            "default": 300,
            "help": "同网盘任务最多等几秒，0=不等待。"
        }
    ],
    "entry": "plugin.py",
    "ui": {
        "layout": "stack",
        "components": [
            {
                "type": "alert",
                "style": {
                    "tone": "warning"
                },
                "text": "令牌只在这里填，侧边栏只看已保存/未填状态。"
            },
            {
                "type": "grid",
                "columns": 2,
                "children": [
                    {
                        "type": "field",
                        "name": "provider"
                    },
                    {
                        "type": "field",
                        "name": "only"
                    },
                    {
                        "type": "field",
                        "name": "token"
                    },
                    {
                        "type": "field",
                        "name": "wait_seconds"
                    }
                ]
            }
        ]
    },
    "sidebar": {
        "label": "增量同步",
        "icon": "plugin://icons/sidebar.svg",
        "assets": ["icons/sidebar.svg"],
        "group": "影视发现",
        "order": 16,
        "page_js": "page.js",
        "page_html": "page.html",
        "page_css": "page.css",
        "actions": [
            "get_settings",
            "save_settings",
            "run_now"
        ]
    }
}

POLL_INTERVAL = 3
DEFAULT_WAIT_SECONDS = 300
MAX_WAIT_SECONDS = 420      # 等待上限（整轮共用）：插件超时600秒，留触发与返回余量
RUN_BUDGET_SECONDS = 540    # 整轮软预算：首轮+合并补跑共享，超限后未触发组列为待续
REQUEST_TIMEOUT = (5, 30)   # 单次请求超时（连接, 读取）
BUDGET_RESERVE_SECONDS = REQUEST_TIMEOUT[1]  # 剩余预算不足一次请求上限就不再新发
_monotonic = time.monotonic
_sleep = time.sleep


def _call(method, path, base_url, token, payload=None):
    """发请求并返回 (status_code, json_or_None, text)。"""
    url = base_url.rstrip("/") + path
    headers = {"Authorization": "Bearer " + token}
    if method == "GET":
        resp = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT, allow_redirects=False)
    else:
        headers["Content-Type"] = "application/json"
        resp = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT, allow_redirects=False)
    try:
        data = resp.json()
    except ValueError:
        data = None
    return resp.status_code, data, resp.text


_FAIL_WORDS = {"error", "fail", "failed", "failure", "denied", "rejected"}
_SUCCESS_CODES = {0, 200, 201, 202, "0", "200", "201", "202",
                  "ok", "success", "succeeded", "true"}


def _explicit_failure(data):
    """本体可能用 data 包装任务结果，任一层明确拒绝均优先于成功码。"""
    failure = _layer_failure(data)
    if failure or not isinstance(data, dict):
        return failure
    return _layer_failure(data.get("data"))


def _layer_failure(data):
    """R10：回执里的明确失败（success/ok/state=false、error 非空、
    code/status>=400 或失败词）返回失败说明，否则 None。
    明确失败优先于同时出现的 message/task_id/success=true。"""
    if not isinstance(data, dict):
        return None
    failed = any(data.get(k) is False for k in (
        "success", "ok", "state", "status", "code", "data"))
    err = data.get("error")
    if err:
        failed = True
    for k in ("code", "status"):
        v = data.get(k)
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (int, float)) and v >= 400:
            failed = True
        elif isinstance(v, str) and (v.strip().lower() in _FAIL_WORDS
                                     or (v.strip().isdigit()
                                         and int(v) >= 400)):
            failed = True
    if not failed:
        return None
    msg = data.get("message") or data.get("msg") or err
    if isinstance(msg, dict):
        msg = msg.get("message") or json.dumps(msg, ensure_ascii=False)
    return str(msg or json.dumps(data, ensure_ascii=False))[:200]


def _confirmed_success(data):
    """明确成功确认：success/ok/state=true、task_id、成功 code/status。
    仅 message 非空不算确认（结果不明，不盲目重发）。"""
    if not isinstance(data, dict):
        return False
    if any(data.get(k) is True for k in ("success", "ok", "state")):
        return True
    if data.get("task_id"):
        return True
    for k in ("code", "status"):
        v = data.get(k)
        if isinstance(v, str):
            v = v.strip().lower()
        if type(v) in (str, int, float) and v in _SUCCESS_CODES:
            return True
    return False


def _request(method, path, base_url, token, payload=None):
    status, data, text = _call(method, path, base_url, token, payload)
    if not (200 <= status < 300):
        raise RuntimeError("TTD 接口调用失败：HTTP %s %s" % (status, text[:300]))
    if data is None:
        raise RuntimeError("TTD 返回非 JSON（空回执或格式异常）：%s"
                           % (text[:300] or "无内容"))
    failure = _explicit_failure(data)
    if failure:
        raise RuntimeError("TTD 接口返回失败：%s" % failure)
    return data


def _running_tasks(base_url, token, provider):
    """查询该网盘正在运行的任务列表；查询失败/业务失败返回 None（未知，
    不能当作无任务在跑）。"""
    status, data, _ = _call("GET", "/api/manual-strm-groups?provider=" + provider, base_url, token)
    if not (200 <= status < 300) or not isinstance(data, dict):
        return None
    if _explicit_failure(data):
        return None
    tasks = data.get("tasks") or {}
    if isinstance(tasks, dict):
        tasks = list(tasks.values())
    if not isinstance(tasks, list):
        return None
    return [t for t in tasks if isinstance(t, dict) and str(t.get("status") or "").lower() == "running"]


def _trigger(base_url, token, provider, group_id, deadline,
             budget_deadline=None):
    """触发一个组的同步；遇到 409（同网盘已有任务）就等任务结束再重试。
    deadline 为等待截止，budget_deadline 为首轮+补跑共享的总预算截止
    （均为单调时钟）。返回 (状态, 说明, task_id)，状态 ok=已确认接受 /
    fail=明确失败 / unknown=无有效确认（不盲目重发）/
    pending=预算不足未发出（或 409 未被接受），下一轮优先续跑。"""
    waited = 0.0
    while True:
        if budget_deadline is not None and \
                budget_deadline - _monotonic() < BUDGET_RESERVE_SECONDS:
            return "pending", "整轮预算不足，未触发，下一轮优先续跑", ""
        status, data, text = _call("POST", "/api/manual-strm-groups/run", base_url, token,
                                   {"provider": provider, "id": group_id})
        if 200 <= status < 300:
            # S1/R10：HTTP 成功不等于任务提交成功；明确失败优先，
            # 仅 message 非空不算确认，结果不明不盲目重发本组。
            if not isinstance(data, dict):
                return "unknown", "本体返回非 JSON，结果未知，未计成功、未重发：%s" % text[:200], ""
            failure = _explicit_failure(data)
            if failure:
                return "fail", "本体拒绝触发：%s" % failure, ""
            if not _confirmed_success(data):
                return "unknown", "本体回执无明确确认，结果未知，未计成功、未重发：%s" % text[:200], ""
            msg = data.get("message") or "已触发"
            if waited:
                msg = "等待 %d 秒后触发：%s" % (waited, msg)
            return "ok", msg, data.get("task_id", "")
        if status != 409:
            msg = ""
            if isinstance(data, dict):
                msg = _explicit_failure(data) or data.get("message") or ""
            return "fail", "HTTP %s %s" % (status, (msg or text)[:200]), ""
        # 409：该配置或同网盘已有任务在跑，轮询等它结束再重试；
        # 等待同时受等待上限与共享总预算约束（留一次请求余量）。
        wait_deadline = deadline
        if budget_deadline is not None:
            wait_deadline = min(wait_deadline,
                                budget_deadline - BUDGET_RESERVE_SECONDS)
        while True:
            remaining = wait_deadline - _monotonic()
            if remaining <= 0:
                if budget_deadline is not None and \
                        budget_deadline - _monotonic() < BUDGET_RESERVE_SECONDS:
                    return "pending", "整轮预算不足，未触发，下一轮优先续跑", ""
                return "fail", "等待同网盘已有任务结束超时（已等 %d 秒），未触发" % waited, ""
            step = min(POLL_INTERVAL, remaining)
            _sleep(step)
            waited += step
            try:
                running = _running_tasks(base_url, token, provider)
            except Exception:
                running = None  # 查询异常按未知处理，继续等到截止
            if running is None:
                continue
            if not running:
                break

# S3 同网盘+同过滤条件的高频重复触发合并：运行中收到新请求只记一次补跑，
# 结束后补跑一轮；不同网盘互不影响。跨进程重复靠本体 409 等待串行化，
# 增量同步本身幂等，最多顺序多跑一轮。
# R11：首轮与合并补跑共享外层统一截止时间（总预算 RUN_BUDGET_SECONDS，
# 等待上限同样整轮共用），不再各轮重置；预算不足未触发的组持久化，
# 下一轮排在最前优先续跑，避免末尾组反复被跳过。
_MAX_RERUNS = 2
_run_registry = {}
_run_registry_lock = threading.Lock()
_pending_memory = {}          # 无 data_dir 时的进程内兜底
_pending_lock = threading.Lock()


def _wait_seconds(params):
    try:
        raw = (params or {}).get("wait_seconds")
        wait = DEFAULT_WAIT_SECONDS if raw in (None, "") else int(float(raw))
    except (TypeError, ValueError):
        wait = DEFAULT_WAIT_SECONDS
    # 等待为整轮共用预算，钳制在插件超时内并留触发/返回余量
    return max(0, min(wait, MAX_WAIT_SECONDS))


def _pending_path(context):
    data_dir = (context or {}).get("data_dir")
    return Path(data_dir) / "pending_groups.json" if data_dir else None


def _load_pending(context, key):
    """读上轮预算不足未触发的组 ID（按网盘+过滤条件隔离）。"""
    path = _pending_path(context)
    if path is None:
        with _pending_lock:
            return list(_pending_memory.get(key) or [])
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    entry = doc.get("%s\x00%s" % key) if isinstance(doc, dict) else None
    ids = entry.get("group_ids") if isinstance(entry, dict) else None
    return [str(i) for i in ids] if isinstance(ids, list) else []


def _save_pending(context, key, group_ids):
    """持久化未完成组（仅预算不足未发出/409 未被接受的组；
    明确失败与结果未知的组不写入，不自动重发）。空列表清除记录。"""
    path = _pending_path(context)
    if path is None:
        with _pending_lock:
            if group_ids:
                _pending_memory[key] = list(group_ids)
            else:
                _pending_memory.pop(key, None)
        return
    with _pending_lock:
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {}
        if not isinstance(doc, dict):
            doc = {}
        doc_key = "%s\x00%s" % key
        if group_ids:
            doc[doc_key] = {"provider": key[0], "only": key[1],
                            "group_ids": list(group_ids),
                            "updated_at": int(time.time())}
        else:
            doc.pop(doc_key, None)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp.%s" % os.getpid())
            tmp.write_text(json.dumps(doc, ensure_ascii=False),
                           encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except OSError:
            pass  # 持久化失败不影响本轮结果，下轮仍按全部组触发


def _collect_unknown(out, unknown_records):
    """把一轮结果里的未知组记入 unknown_records（组ID -> 原始记录，
    只记第一次，后续轮次不覆盖）。"""
    for rec in (out or {}).get("结果") or []:
        gid = rec.get("组ID")
        if gid and rec.get("状态") == "未知" \
                and str(gid) not in unknown_records:
            unknown_records[str(gid)] = copy.deepcopy(rec)


def _combine_rounds(rounds, reruns, extra_note=""):
    """汇总同一次外层 run 的各轮结果（复查 D）。

    顶层「结果」按组取最新一轮记录，但未知组粘性保留首次未知记录、
    不被后续轮次覆盖；多轮时另附「各轮结果」保留每轮原始汇总。
    未知组在汇总里提示可能已提交、手动重跑可能重复触发。"""
    if len(rounds) == 1 and "结果" not in rounds[0]:
        out = copy.deepcopy(rounds[0])
        if extra_note:
            out["message"] = (out.get("message") or "") + extra_note
        return out
    union = {}
    for round_out in rounds:
        occurrence = {}
        for rec in round_out.get("结果") or []:
            gid = rec.get("组ID")
            base = ("id", str(gid)) if gid else ("name", rec.get("目录") or "")
            nth = occurrence.get(base, 0)
            occurrence[base] = nth + 1
            key = (base, nth)
            existing = union.get(key)
            if existing is not None and existing.get("状态") == "未知":
                # 未知记录不被覆盖；只补上补跑跳过说明
                if rec.get("合并补跑") and not existing.get("合并补跑"):
                    existing = dict(existing)
                    existing["合并补跑"] = rec["合并补跑"]
                    union[key] = existing
                continue
            union[key] = copy.deepcopy(rec)
    results = list(union.values())
    ok_count = sum(1 for r in results if r.get("状态") == "已触发")
    unknown_count = sum(1 for r in results if r.get("状态") == "未知")
    pending_count = sum(1 for r in results if r.get("状态") == "待续")
    # 补跑轮在列组前就失败（无逐组结果）时，整体不能报成功
    rerun_failed = [r for r in rounds[1:]
                    if not r.get("success") and not r.get("结果")]
    success = bool(results) and ok_count == len(results) \
        and not rerun_failed
    out = {
        "success": success,
        "已触发组数": ok_count,
        "未知组数": unknown_count,
        "待续组数": pending_count,
        "总组数": len(results),
        "结果": results,
    }
    if len(rounds) > 1:
        out["各轮结果"] = [copy.deepcopy(r) for r in rounds]
    parts = []
    if reruns and not rerun_failed:
        parts.append("合并补跑第%d轮完成。" % reruns)
    for failed in rerun_failed:
        if failed.get("message"):
            parts.append(failed["message"])
    if not success and results:
        parts.append("有 %s 个组未确认触发（成功 %s/%s，未知 %s，待续 %s），详见「结果」。" % (
            len(results) - ok_count, ok_count, len(results),
            unknown_count, pending_count))
    if unknown_count:
        parts.append("未知组回执不明确，可能已提交；已跳过自动重发，"
                     "手动重跑可能重复触发，请先核对本体任务。")
    if extra_note:
        parts.append(extra_note)
    if parts:
        out["message"] = "".join(parts)
    return out


def run(params, context):
    provider = ((params or {}).get("provider") or "115").strip()
    only = ((params or {}).get("only") or "").strip()
    key = (provider, only)
    with _run_registry_lock:
        entry = _run_registry.get(key)
        if entry is not None:
            if not entry["accepting"]:
                return {"success": False,
                        "message": "增量同步正在收尾，本次未合并，请稍后重新触发。"}
            entry["pending"] = True
            return {"success": True,
                    "message": "同网盘已有增量同步正在运行，本次已合并，剩余时间足够时补跑。"}
        entry = {"pending": False, "accepting": True}
        _run_registry[key] = entry
    # R11：外层统一截止，首轮与补跑共享总预算与等待预算
    started = _monotonic()
    budget_deadline = started + RUN_BUDGET_SECONDS
    wait_deadline = started + _wait_seconds(params)
    try:
        # 复查 D：同一次外层 run 保留每轮结果；任一轮回执未知的组
        # 在后续合并补跑中跳过重发（可能已提交，重发可能重复触发），
        # 其他已确认组按原合并规则补跑。
        rounds = []
        unknown_records = {}
        out = _run_once(params, context, budget_deadline, wait_deadline,
                        skip_unknown=unknown_records)
        rounds.append(copy.deepcopy(out))
        _collect_unknown(out, unknown_records)
        reruns = 0
        extra_note = ""
        while reruns < _MAX_RERUNS:
            with _run_registry_lock:
                # 决定收尾与关闭合并入口必须在同一锁内，避免回执成功但无人补跑。
                if not entry["pending"]:
                    entry["accepting"] = False
                    break
                if budget_deadline - _monotonic() < BUDGET_RESERVE_SECONDS:
                    entry["accepting"] = False
                    extra_note = "合并补跑因剩余时间不足未执行，请稍后重新触发。"
                    break
                entry["pending"] = False
                reruns += 1
                entry["accepting"] = reruns < _MAX_RERUNS
            try:
                out = _run_once(params, context, budget_deadline,
                                wait_deadline,
                                skip_unknown=unknown_records)
            except Exception as e:
                # 补跑轮失败不丢首轮结果（含未知记录），汇总里说明
                out = {"success": False,
                       "message": "合并补跑第%d轮失败：%s" % (reruns, e),
                       "结果": []}
            rounds.append(copy.deepcopy(out))
            _collect_unknown(out, unknown_records)
        return _combine_rounds(rounds, reruns, extra_note)
    finally:
        with _run_registry_lock:
            _run_registry.pop(key, None)


def _run_once(params, context, budget_deadline=None, wait_deadline=None,
              skip_unknown=None):
    token = (params.get("token") or "").strip()
    if not token:
        raise ValueError("OpenAPI 令牌未填：请到实用工具填写保存。")

    provider = (params.get("provider") or "115").strip()
    only = (params.get("only") or "").strip()
    started = _monotonic()
    if budget_deadline is None:
        budget_deadline = started + RUN_BUDGET_SECONDS
    if wait_deadline is None:
        wait_deadline = started + _wait_seconds(params)
    base_url = (os.environ.get("TGTO_OPENAPI_BASE_URL") or "").strip() or "http://127.0.0.1:12366"

    # 1) 自动发现该网盘已保存的手动增量组
    data = _request("GET", "/api/manual-strm-groups?provider=" + provider, base_url, token)
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list) or not all(isinstance(g, dict) for g in groups):
        raise RuntimeError("TTD 手动增量组返回格式异常，未触发任何组。")
    if not groups:
        return {
            "success": False,
            "message": "当前网盘（%s）没有已保存的「手动增量同步」目录，请先到 TTD「STRM 生成 → 手动增量同步」里添加。" % _provider_label(provider),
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

    # R11：上轮未完成组排最前优先续跑，其余保持原顺序
    key = (provider, only)
    pending_before = _load_pending(context, key)
    if pending_before:
        rank = {gid: i for i, gid in enumerate(pending_before)}
        groups = sorted(groups,
                        key=lambda g: rank.get(str(g.get("id")),
                                               len(rank)))

    # 3) 逐个触发（同网盘同一时间只能跑一个任务，遇到 409 等它结束再继续）。
    # S2：逐组隔离异常，单组失败/超时不中断后续组，汇总覆盖全部组。
    results = []
    ok_count = 0
    unknown_count = 0
    pending_ids = []
    for g in groups:
        gid = g.get("id")
        name = g.get("folder_name") or str(g.get("folder_id") or "")
        if not gid:
            results.append({"目录": name, "组ID": gid, "状态": "失败",
                            "结果": "组缺少 ID，未触发", "task_id": ""})
            continue
        if skip_unknown and str(gid) in skip_unknown:
            # 复查 D：本外层 run 前轮回执未知，可能已提交，
            # 合并补跑跳过重发，保留首次未知记录原样。
            unknown_count += 1
            rec = copy.deepcopy(skip_unknown[str(gid)])
            rec["合并补跑"] = "已跳过重发：前轮回执未知，可能已提交，重发可能重复触发"
            results.append(rec)
            continue
        if budget_deadline - _monotonic() < BUDGET_RESERVE_SECONDS:
            pending_ids.append(str(gid))
            results.append({"目录": name, "组ID": gid, "状态": "待续",
                            "结果": "整轮预算不足，未触发，下一轮优先续跑",
                            "task_id": ""})
            continue
        try:
            state, msg, task_id = _trigger(
                base_url, token, provider, gid, wait_deadline,
                budget_deadline=budget_deadline)
        except Exception as e:
            # 提交请求异常：可能已到达本体，按结果未知处理，不盲目重发本组
            state, task_id = "unknown", ""
            msg = "触发请求异常，结果未知（可能已提交）：%s" % e
            try:
                running = _running_tasks(base_url, token, provider)
            except Exception:
                running = None
            if running:
                msg += "；同网盘已有任务运行中"
        if state == "ok":
            ok_count += 1
        elif state == "unknown":
            unknown_count += 1
        elif state == "pending":
            pending_ids.append(str(gid))
        results.append({
            "目录": name,
            "组ID": gid,
            "状态": {"ok": "已触发", "fail": "失败", "unknown": "未知",
                     "pending": "待续"}[state],
            "结果": msg,
            "task_id": task_id,
        })

    _save_pending(context, key, pending_ids)
    success = ok_count == len(groups)
    out = {
        "success": success,
        "已触发组数": ok_count,
        "未知组数": unknown_count,
        "待续组数": len(pending_ids),
        "总组数": len(groups),
        "结果": results,
    }
    if not success:
        out["message"] = "有 %s 个组未确认触发（成功 %s/%s，未知 %s，待续 %s），详见「结果」。" % (
            len(groups) - ok_count, ok_count, len(groups), unknown_count,
            len(pending_ids))
    return out


def _provider_label(provider):
    """网盘文案按 manifest 选项动态取，不写死来源名。"""
    for field in PLUGIN_MANIFEST["inputs"]:
        if field.get("name") == "provider":
            for opt in field.get("options") or []:
                if opt.get("value") == provider:
                    return opt.get("label") or provider
    return provider or "115"


def _token_saved(params):
    return bool(str((params or {}).get("token") or "").strip())


def _page_status(params, context):
    # 令牌只在实用工具配，侧栏只显性标注已保存/未填，不回显值
    return ["网盘 %s · 令牌%s" % (
        _provider_label(params.get("provider") or "115"),
        "已保存 ✓" if _token_saved(params)
        else "未填 ✗，到实用工具填写")]


def _page_extra(action, payload, context):
    if action != "run_now":
        return None
    params = _page_params(context)
    token = str(params.get("token") or "").strip()
    if not token:
        raise ValueError("OpenAPI 令牌未填：请到实用工具填写保存。")
    base_url = (os.environ.get("TGTO_OPENAPI_BASE_URL") or "").strip() \
        or "http://127.0.0.1:12366"
    data = _request("POST", "/api/toolbox/plugins/strm-incremental-sync/run",
                    base_url, token, {"params": params, "save_settings": False})
    if not _confirmed_success(data):
        # 空回执/仅 message 不算确认：不误报已提交，也不盲目重发
        raise RuntimeError("本体回执无明确确认（空回执或格式异常），"
                           "结果未知，未计已提交，请到插件运行记录核对后再重试。")
    return {"message": "已提交%s增量同步，稍后在插件运行记录看结果。"
            % _provider_label(params.get("provider") or "115"),
            "token_saved": True,
            "status": _page_status(params, context)}


# ---------- 侧边栏设置页（与插件表单同一份 settings.json） ----------
# 令牌不在侧栏重复映射：只在实用工具配（password+default 空+无
# placeholder，本体回显小眼睛），侧栏保存不接受 token/clear_token。
_PAGE_FIELDS = [('provider', 'select', '115', ['115', '123', 'guangya']), ('only', 'text', '', None), ('wait_seconds', 'number', 300, (0, 420))]


def _page_settings_path(context):
    return Path((context or {}).get("data_dir") or ".").parent / "settings.json"


def _page_load_doc(context, strict=False):
    """读 settings.json：utf-8-sig 兼容 BOM。仅文件不存在返回空
    （保存时初始化）；截断/损坏/格式不对 strict 时抛错禁止写回覆盖
    原字节（无旧参数时整份覆盖会丢残存的令牌），非 strict 返回空
    供只读状态页展示（原文件不动）。"""
    try:
        doc = json.loads(_page_settings_path(context).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except Exception as e:
        if strict:
            raise ValueError(
                "设置文件读取失败或已损坏（%s），已保留原文件不覆盖；"
                "请修复或删除 settings.json 后再保存。" % e)
        return {}
    if not isinstance(doc, dict) or (
            "params" in doc and not isinstance(doc["params"], dict)):
        if strict:
            raise ValueError(
                "设置文件格式损坏，已保留原文件不覆盖；"
                "请修复或删除 settings.json 后再保存。")
        return {}
    return doc


def _page_settings_error(context):
    """只读探测设置文件是否损坏，返回提示或空串（不写回）。"""
    try:
        _page_load_doc(context, strict=True)
        return ""
    except Exception as e:
        return str(e)


def _page_params(context):
    saved = _page_load_doc(context).get("params")
    params = dict(saved) if isinstance(saved, dict) else {}
    for k, v in ((context or {}).get("params") or {}).items():
        params.setdefault(k, v)
    return params


def _page_public(params):
    values = {}
    for name, _kind, default, _extra in _PAGE_FIELDS:
        v = params.get(name)
        values[name] = default if v is None else v
    return values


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
    status = _page_status_lines(params, context)
    if _page_settings_error(context):
        status = ["设置文件损坏：原文件已保留未覆盖，请修复或删除 "
                  "settings.json 后再保存。"] + status
    return {"values": _page_public(params),
            "token_saved": _token_saved(params),
            "status": status}


def _page_save(payload, context):
    payload = payload or {}
    doc = _page_load_doc(context, strict=True)  # 损坏时拒绝覆盖原文件
    new = dict(doc.get("params") or {})
    for k, v in ((context or {}).get("params") or {}).items():
        new.setdefault(k, v)
    # payload 里的 token/clear_token 一律忽略，保留实用工具已保存值
    for name, kind, default, extra in _PAGE_FIELDS:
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
            new[name] = str(v or "").strip()
    # 未填令牌也可先存网盘等配置；真正同步时 run/run_now 再拦
    doc["params"] = new
    doc["saved_at"] = int(time.time())
    path = _page_settings_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.%s" % os.getpid())
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return {"message": "设置已保存", "values": _page_public(new),
            "token_saved": _token_saved(new),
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
