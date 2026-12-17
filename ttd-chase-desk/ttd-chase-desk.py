"""TTD 追更订阅。安装操作只管理首页的一对标记和专有静态文件。"""

PLUGIN_MANIFEST = {'schema_version': 1,
 'id': 'ttd-chase-desk',
 'name': '追更订阅 · 安装侧栏',
 'version': '1.5.0',
 'timeout': 300,
 'description': '追更订阅：1先选安装侧栏入口运行一次，重启容器一次，刷新后影视发现出现追更订阅；2切换追更检查转存，填OpenAPI令牌并保存设置；3定时执行设每5分钟（心跳），每部剧按自己设的检查间隔查。网盘可多选（115/光鸭/123同时追），每网盘一条规则分别转存、集数分别去重。识别S01全/更新至X集/1-X集/第X集等写法，集数最新优先，同集数优先已解锁/0分，积分上限每部剧每网盘单独算。',
 'inputs': [{'name': 'action',
             'label': '运行动作',
             'type': 'select',
             'default': 'install',
             'options': [{'label': '安装侧栏入口', 'value': 'install'},
                         {'label': '追更检查转存', 'value': 'fix'}]},
            {'name': 'token',
             'label': 'OpenAPI令牌（追更必填）',
             'type': 'password',
             'help': '系统工具-实用工具-OpenAPI创建，保存在本机settings.json'}],
 'ui': {'layout': 'stack',
        'components': [{'type': 'alert',
                        'text': '追更订阅：1先选安装侧栏入口运行一次，重启容器一次，刷新后影视发现出现追更订阅；2切换追更检查转存，填OpenAPI令牌并保存设置；3定时执行设每5分钟（心跳），每部剧按自己设的检查间隔查。网盘可多选（115/光鸭/123同时追），每网盘一条规则分别转存、集数分别去重。识别S01全/更新至X集/1-X集/第X集等写法，集数最新优先，同集数优先已解锁/0分，积分上限每部剧每网盘单独算。',
                        'style': {'tone': 'warning'}}]},
 'author': 'β'}
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path

REMOVE = False
NAME = "ttd-chase-desk.js"
BEGIN = b"<!-- ttd-chase-desk:start -->"
END = b"<!-- ttd-chase-desk:end -->"
SIGN = b"/* ttd-chase-desk v1 */"
BLOCK = re.compile(re.escape(BEGIN) + rb'.*?' + re.escape(END) + rb'\r?\n?', re.S)


def atomic(path, body, mode=0o644):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            info = path.stat()
            mode = stat.S_IMODE(info.st_mode)
            if hasattr(os, 'chown') and os.geteuid() == 0:
                os.chown(tmp, info.st_uid, info.st_gid)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()


def install(app, package, data, remove):
    index = app / 'templates/index.html'
    client = app / 'static' / NAME
    media = app / 'static/media_discovery.js'
    if not index.is_file() or index.is_symlink() or client.is_symlink():
        raise RuntimeError("未找到兼容的 TTD 首页，或安装目标为符号链接。未修改。")
    before = index.read_bytes()
    if before.count(BEGIN) != before.count(END) or before.count(BEGIN) > 1:
        raise RuntimeError("首页插件标记异常，请核对备份。")
    match = BLOCK.search(before)
    if BEGIN in before and (not match or NAME.encode() not in match.group() or len(match.group()) > 330):
        raise RuntimeError("检测到其他模板改动，已停止。")
    clean = BLOCK.sub(b'', before)
    if NAME.encode() in clean:
        raise RuntimeError("首页已有未受本插件管理的同名引用。")
    prev = client.read_bytes() if client.exists() else None
    if prev is not None and not prev.startswith(SIGN):
        raise RuntimeError("同名静态文件不属于本插件，停止操作。")
    after = clean
    if not remove:
        markers = [b'window.MediaDiscovery', b'function mount(', b'function activate(', b'navBody', b'envSections']
        js = media.read_bytes()
        anchor = re.findall(rb'(?m)^[ \t]*<script src="[^"\n]*media_discovery\.js[^"\n]*"></script>[ \t]*\r?\n', clean)
        if len(anchor) != 1 or not all(k in js for k in markers) or b'id="env-sections"' not in clean:
            raise RuntimeError("当前 TTD 的页面结构不匹配，未安装。适配基线为 v8.10.25。")
        asset = (package / NAME).read_bytes()
        if not asset.startswith(SIGN):
            raise RuntimeError("安装包资源不完整。")
        tag = b'    <script src="/static/' + NAME.encode() + b'?v=' + hashlib.sha256(asset).hexdigest()[:12].encode() + b'"></script>'
        after = clean.replace(anchor[0], anchor[0] + BEGIN + b'\n' + tag + b'\n' + END + b'\n')
    if before != after:
        data.mkdir(parents=True, exist_ok=True)
        backup = data / ('index-' + hashlib.sha256(before).hexdigest()[:16] + '.html.bak')
        if not backup.exists():
            atomic(backup, before, 0o600)
        if backup.read_bytes() != before or index.read_bytes() != before:
            raise RuntimeError("模板已变化或备份校验失败，停止操作。")
    if remove:
        if after != before:
            atomic(index, after)
        if prev is not None:
            client.unlink()
        return "已移除侧栏入口和本插件脚本。已建订阅和定时任务仍需单独管理。"
    if prev != asset:
        atomic(client, asset)
    try:
        if before != after:
            atomic(index, after)
    except Exception:
        if prev is not None:
            atomic(client, prev)
        elif client.exists():
            client.unlink()
        raise
    return "安装完成。请强制刷新 TTD，在影视发现中打开追更订阅。若模板仍缓存，请重启现有容器后刷新。"


def run(params, context):
    if (params or {}).get('action') == 'fix':
        msg = chase_fix(params or {})
        return {"message": msg, "ui": [{"type": "alert", "text": msg, "style": {"tone": "success"}}]}
    try:
        msg = install(Path('/app'), Path(context['plugin_dir']), Path(context['data_dir']), REMOVE)
    except OSError as exc:
        raise RuntimeError("容器目录需要可读写，请检查模板和静态目录权限。%s" % exc) from None
    return {"message": msg, "ui": [{"type": "alert", "text": msg, "style": {"tone": "success"}}]}

def chase_fix(params):
    """追更：识别中文集数，只追新集；115/光鸭/123 多网盘分别转存、分别去重。"""
    import json, urllib.request
    token = (params.get('token') or '').strip()
    if not token:
        raise RuntimeError('请先在系统工具-实用工具-OpenAPI创建令牌，并填到插件的令牌输入框。')
    base = (params.get('base') or 'http://127.0.0.1:12366').rstrip('/')
    max_pts = 10
    def req(path, method='GET', data=None):
        r = urllib.request.Request(base + path, method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token, 'X-Toolbox-Request': '1'})
        return json.load(urllib.request.urlopen(r, timeout=120))
    def ep(text):
        vals = []
        for pat in [r'[Ss]\d{1,2}[Ee](\d{1,3})\s*[-—~]\s*[Ee]?(\d{1,3})', r'(\d{1,3})\s*集全',
                    r'更新至\s*(\d{1,3})\s*集', r'更\s*(\d{1,3})\s*集', r'1\s*[-—~]\s*(\d{1,3})\s*集',
                    r'[Ee](\d{1,3})\b', r'第\s*(\d{1,3})\s*集']:
            for m in re.finditer(pat, text or ''):
                vals += [int(x) for x in m.groups() if x]
        if re.search(r'[Ss]\d{1,2}\s*全|全集|完结', text or ''):
            return 999
        return max(vals) if vals else 0
    try:
        req('/api/media/subscriptions/run-due','POST',{})
    except Exception:
        pass
    cands = req('/api/media/subscriptions/candidates?limit=500')['data']
    subs = {s['id']: s for s in req('/api/media/subscriptions')['data']}
    disk_label = {'115': '115 网盘', 'guangya': '光鸭云盘', '123': '123 云盘'}
    def rules_of(sub):
        rules = [r for r in (sub.get('rules') or []) if r.get('enabled') is not False and r.get('target_provider')]
        if not rules:
            rules = [{'target_provider': sub.get('target_provider') or '115'}]
        # 同网盘多条规则只取第一条，避免重复转存
        seen, out = set(), []
        for r in rules:
            if r['target_provider'] not in seen:
                seen.add(r['target_provider']); out.append(r)
        return out
    def cand_target(c, sub):
        cand = c.get('candidate') or {}
        return cand.get('target_provider') or c.get('target_provider') or cand.get('provider') or c.get('provider') or sub.get('target_provider') or '115'
    # 已有集数按 (订阅, 网盘) 分别算：115 已有 17 集不影响光鸭转 17 集
    have = {}
    for c in cands:
        if c['status'] == 'transferred' and c['subscription_id'] in subs:
            e = ep((c.get('candidate') or {}).get('remark') or c.get('title'))
            key = (c['subscription_id'], cand_target(c, subs[c['subscription_id']]))
            have[key] = max(have.get(key, 0), e)
    best = {}
    for c in cands:
        if c['status'] != 'skipped':
            continue
        sid = c['subscription_id']
        if sid not in subs or not subs[sid].get('enabled'):
            continue
        cand = c.get('candidate') or {}
        e = ep(cand.get('remark') or cand.get('message_body') or c.get('title'))
        pts = cand.get('unlock_points') or 0
        for rule in rules_of(subs[sid]):
            target = rule['target_provider']
            # 候选归属：rule id 匹配优先，其次 target_provider，其次 supported_targets
            rid = cand.get('subscription_rule_id')
            if rid not in (None, '') and rule.get('id') is not None:
                if str(rid) != str(rule['id']):
                    continue
            elif cand.get('target_provider'):
                if cand['target_provider'] != target:
                    continue
            elif cand.get('supported_targets'):
                if target not in cand['supported_targets']:
                    continue
            elif cand_target(c, subs[sid]) != target:
                continue
            pref = {**(subs[sid].get('preferences') or {}), **(rule.get('preferences') or {})}
            sharer = (pref.get('sharer') or '').strip()
            if sharer and sharer not in (cand.get('sharer') or (cand.get('raw') or {}).get('user', {}).get('nickname', '')):
                continue
            kws = pref.get('must_contain') or rule.get('must_contain') or []
            if kws and not all(k.lower() in (cand.get('remark') or '').lower() for k in kws):
                continue
            cap = rule.get('max_points')
            if cap is None:
                cap = pref.get('max_points') or max_pts
            if e <= have.get((sid, target), 0) or pts > cap:
                continue
            key = (-e, pts)
            bkey = (sid, target)
            if bkey not in best or key < best[bkey][0]:
                best[bkey] = (key, c, e, pts)
    lines = []
    for (sid, target), (key, c, e, pts) in sorted(best.items()):
        cand = c.get('candidate') or {}
        try:
            r = req('/api/media/resources/transfer', 'POST',
                    {'source': cand.get('source'), 'provider': cand.get('provider'),
                     'target_provider': target,
                     'slug': cand.get('slug'), 'share_url': cand.get('share_url'),
                     'candidate_item_id': c['id']})
            lines.append('%s→%s 第%s集 %s分 %s' % (subs[sid]['title'], disk_label.get(target, target), e, pts, r.get('message', '已转存')))
        except Exception as exc:
            lines.append('%s→%s 第%s集 转存失败：%s' % (subs[sid]['title'], disk_label.get(target, target), e, exc))
    return '追更完成：' + ('；'.join(lines) if lines else '没有需要补转的新集')
