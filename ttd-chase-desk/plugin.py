"""TTD 追更订阅。安装操作只管理首页的一对标记和专有静态文件。

v1.6.0 起联动栖影 HDHaven：追更定时按订阅 TMDB 查栖影资源，
与 TG/Re0 候选跨来源集数去重，积分三级上限内自动解锁转存。
栖影授权复用栖影插件已保存的 Token（同机兄弟插件 data 目录），
应用凭证由分发包内置（栖影应用审核要求）；GitHub 源码为占位符，
源码包栖影联动自动停用、追更本体功能不受影响。
"""
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path

# 打包时由构建脚本注入真实值；源码仓库里保持占位。
HDHAVEN_CLIENT_ID = "__HDHAVEN_CLIENT_ID__"
HDHAVEN_APP_KEY = "__HDHAVEN_APP_KEY__"
HDHAVEN_API = "https://hdhaven.com/api/openapi/v1"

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



def run(params, context):
    msg = chase_fix(params or {}, context or {})
    _record_history(context or {}, msg)
    return {"message": msg, "ui": [{"type": "alert", "text": msg, "style": {"tone": "success"}}]}

def chase_fix(params, context=None):
    """追更：识别中文集数，只追新集；115/光鸭/123 多网盘分别转存、分别去重。

    栖影联动：同一轮里 TG/Re0 候选先转，栖影随后按更新后的已有集数
    判断，只解锁更新集，跨来源同一集只解锁一次。执行者唯一：
    本体订阅 manual 只搜候选，栖影插件只做检索/签到，追更统一解锁转存。
    """
    import json, urllib.request
    context = context or {}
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
                    r'全\s*(\d{1,3})\s*集',
                    r'更新至\s*(\d{1,3})\s*集', r'更\s*(\d{1,3})\s*集', r'1\s*[-—~]\s*(\d{1,3})\s*集',
                    r'第\s*(\d{1,3})\s*[-—~、]\s*(\d{1,3})\s*集',
                    r'(\d{1,3})\s*[-—~]\s*(\d{1,3})\s*集',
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
    def cand_ep(c):
        cand = c.get('candidate') or {}
        structured = cand.get('episode') or {}
        vals = [structured.get('end_episode_num'), structured.get('episode_num')]
        vals = [int(v) for v in vals if v]
        if vals:
            return max(vals)
        return ep(cand.get('remark') or cand.get('message_body') or c.get('title'))
    # 已有集数按 (订阅, 网盘) 分别算：115 已有 17 集不影响光鸭转 17 集
    have = {}
    for c in cands:
        if c['status'] == 'transferred' and c['subscription_id'] in subs:
            e = cand_ep(c)
            key = (c['subscription_id'], cand_target(c, subs[c['subscription_id']]))
            have[key] = max(have.get(key, 0), e)
    # 栖影账本：本插件经栖影转存过的集数并入已有集数，跨来源去重
    data_dir = Path(context.get('data_dir') or '.')
    ledger_path = data_dir / 'hdhaven_ledger.json'
    try:
        ledger = json.loads(ledger_path.read_text(encoding='utf-8'))
    except Exception:
        ledger = {}
    if not isinstance(ledger, dict):
        ledger = {}
    for ent in ledger.values():
        if isinstance(ent, dict) and ent.get('transferred'):
            key = (ent.get('subscription_id'), ent.get('target'))
            have[key] = max(have.get(key, 0), int(ent.get('episode') or 0))
    best = {}
    for c in cands:
        if c['status'] != 'skipped':
            continue
        sid = c['subscription_id']
        if sid not in subs or not subs[sid].get('enabled'):
            continue
        cand = c.get('candidate') or {}
        e = cand_ep(c)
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
            have[(sid, target)] = max(have.get((sid, target), 0), e)
        except Exception as exc:
            lines.append('%s→%s 第%s集 转存失败：%s' % (subs[sid]['title'], disk_label.get(target, target), e, exc))
    lines += hdhaven_chase(params, context, subs, have, rules_of, disk_label,
                           ep, req, ledger, ledger_path)
    head = '追更完成：'
    return head + ('；'.join(lines) if lines else '没有需要补转的新集')


def _hdhaven_token(params, context):
    """栖影 Token：设置手填优先，否则复用栖影插件已保存的授权。"""
    import json
    t = (params.get('hdhaven_token') or '').strip()
    if t:
        return t
    data_dir = Path((context or {}).get('data_dir') or '.')
    # data_dir 形如 .../ttd-chase-desk/data，栖影在兄弟目录 ttd-hdhaven
    for cand in (data_dir.parent.parent / 'ttd-hdhaven' / 'data' / 'token.json',
                 data_dir.parent / 'ttd-hdhaven' / 'data' / 'token.json'):
        try:
            tok = (json.loads(cand.read_text(encoding='utf-8'))
                   .get('access_token') or '').strip()
            if tok:
                return tok
        except Exception:
            pass
    try:
        settings = json.loads((data_dir.parent.parent / 'ttd-hdhaven'
                               / 'settings.json').read_text(encoding='utf-8'))
        return ((settings.get('params') or {}).get('user_token') or '').strip()
    except Exception:
        return ''


def hdhaven_chase(params, context, subs, have, rules_of, disk_label,
                  ep, req, ledger, ledger_path):
    """栖影联动：按订阅 TMDB 查栖影，只追新集，积分三级上限内解锁转存。

    积分上限 = min(全局设置, 订阅 preferences.max_points, 规则 max_points)，
    全局默认 0（只转免费/已解锁，不擅自扣分）；无演练模式，真实运行，靠积分上限控制扣分。
    """
    import json, time, urllib.parse, urllib.request
    if params.get('hdhaven_enabled', True) is False:
        return ['栖影联动已关闭，跳过']
    if HDHAVEN_APP_KEY.startswith('__'):
        return ['栖影联动跳过：此包未内置应用凭证（GitHub 源码包），'
                '请用群内完整包；追更本体功能不受影响']
    token = _hdhaven_token(params, context)
    if not token:
        return ['栖影联动跳过：未找到栖影授权，请先安装栖影插件完成授权，'
                '或在本插件设置填栖影 Token']
    try:
        global_cap = int(params.get('hdhaven_global_max_points') or 0)
    except (TypeError, ValueError):
        global_cap = 0

    def haven(path, method='GET', body=None):
        r = urllib.request.Request(
            HDHAVEN_API + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Content-Type': 'application/json',
                     'Authorization': 'Bearer ' + token,
                     'X-HDHaven-App-Key': HDHAVEN_APP_KEY,
                     'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                   'AppleWebKit/537.36 (KHTML, like Gecko) '
                                   'Chrome/131.0 Safari/537.36'})
        with urllib.request.urlopen(r, timeout=20) as resp:
            payload = json.loads(resp.read().decode('utf-8', 'replace'))
        return payload.get('data', payload)

    lines = []
    balance = None
    try:
        me = haven('/me')
        balance = me.get('points')
    except Exception as exc:
        return ['栖影联动跳过：查账号失败（%s），未解锁未扣分' % exc]
    pan_query = {'115': '115', 'guangya': '光鸭'}
    unlocked_this_round = 0
    for sid in sorted(subs):
        sub = subs[sid]
        if not sub.get('enabled'):
            continue
        tmdb = sub.get('tmdb_id') or sub.get('external_id')
        if not tmdb:
            lines.append('栖影·%s 跳过：订阅无 TMDB ID' % sub.get('title'))
            continue
        for rule in rules_of(sub):
            target = rule['target_provider']
            label = disk_label.get(target, target)
            if target not in pan_query:
                lines.append('栖影·%s→%s 跳过：栖影无此网盘资源'
                             % (sub.get('title'), label))
                continue
            pref = {**(sub.get('preferences') or {}),
                    **(rule.get('preferences') or {})}
            caps = [global_cap]
            for v in (pref.get('max_points'), rule.get('max_points')):
                if v is not None:
                    caps.append(int(v))
            cap = min(caps)
            qs = urllib.parse.urlencode(
                {'tmdb_id': tmdb, 'type': sub.get('media_type') or 'tv',
                 'page': 1, 'page_size': 30, 'sort': 'newest',
                 'pan': pan_query[target]})
            try:
                data = haven('/resources?' + qs)
            except Exception as exc:
                lines.append('栖影·%s→%s 查询失败：%s' % (sub.get('title'), label, exc))
                continue
            rows = data if isinstance(data, list) else (data.get('items') or [])
            have_ep = have.get((sid, target), 0)
            cands = []
            for row in rows:
                if row.get('validate_status') == 'invalid':
                    continue
                text = ' '.join(str(row.get(k) or '') for k in
                                ('episode_range', 'title', 'remark'))
                e = ep(text)
                pts = int(row.get('unlock_points') or 0)
                owned = bool(row.get('is_unlocked'))
                sharer = ((row.get('user') or {}).get('nickname') or '')
                want_sharer = (pref.get('sharer') or '').strip()
                if want_sharer and want_sharer not in sharer:
                    continue
                kws = pref.get('must_contain') or rule.get('must_contain') or []
                if kws and not all(k.lower() in text.lower() for k in kws):
                    continue
                cands.append((e, 0 if owned else pts, row))
            # 集数最新优先，同集数已解锁/低分优先
            cands.sort(key=lambda x: (-x[0], x[1]))
            new = [c for c in cands if c[0] > have_ep]
            state = ''
            if not new:
                top = cands[0][0] if cands else 0
                lines.append('栖影·%s→%s 无新集：栖影最新第%s集，已有第%s集%s'
                             % (sub.get('title'), label, top, have_ep,
                                '（%s）' % state if state else ''))
                continue
            e, cost, row = new[0]
            pts = int(row.get('unlock_points') or 0)
            owned = bool(row.get('is_unlocked'))
            desc = ('栖影·%s→%s 第%s集（%s）%s %s分 分享者%s 已有第%s集 上限%s分'
                    % (sub.get('title'), label, e,
                       row.get('episode_range') or '', 
                       ' '.join(row.get('video_resolution') or []),
                       0 if owned else pts,
                       ((row.get('user') or {}).get('nickname') or ''),
                       have_ep, cap))
            if state:
                desc += '（%s）' % state
            if not owned and pts > cap:
                lines.append(desc + ' 跳过：积分超上限，未解锁')
                continue
            if balance is not None and not owned and pts > balance:
                lines.append(desc + ' 跳过：栖影积分余额%s不足，未解锁' % balance)
                continue
            if unlocked_this_round >= 10:
                lines.append(desc + ' 跳过：本轮解锁已达10个上限，下轮再处理')
                continue
            slug = row.get('slug') or ''
            ent = ledger.get(slug) if slug else None
            try:
                if ent and ent.get('share_url') and not ent.get('transferred'):
                    url, code = ent['share_url'], ent.get('access_code') or ''
                    got = {'already_owned': True}
                else:
                    got = haven('/resources/%s/unlock'
                                % urllib.parse.quote(slug, safe=''),
                                method='POST', body={'max_points': cap})
                    url = (got.get('url') or '').strip().splitlines()[0].strip() \
                        if got.get('url') else ''
                    code = got.get('access_code') or ''
                if not url:
                    lines.append(desc + ' 解锁未返回分享链接，未转存')
                    continue
                if code and 'password=' not in url:
                    url += ('&' if '?' in url else '?') + 'password=' + code
                # 先记账本再转存：转存失败下轮只重试转存，不重复解锁
                ledger[slug] = {'subscription_id': sid, 'target': target,
                                'episode': e, 'points': 0 if owned else pts,
                                'share_url': url, 'access_code': code,
                                'transferred': False, 'at': int(time.time())}
                ledger_path.parent.mkdir(parents=True, exist_ok=True)
                ledger_path.write_text(json.dumps(ledger, ensure_ascii=False),
                                       encoding='utf-8')
                os.chmod(ledger_path, 0o600)
                r = req('/api/media/resources/transfer', 'POST',
                        {'source': 'plugin:ttd-hdhaven:hdhaven',
                         'provider': target, 'target_provider': target,
                         'share_url': url})
                ledger[slug]['transferred'] = True
                ledger_path.write_text(json.dumps(ledger, ensure_ascii=False),
                                       encoding='utf-8')
                os.chmod(ledger_path, 0o600)
                unlocked_this_round += 1
                if balance is not None and not owned:
                    balance -= pts
                have[(sid, target)] = max(have_ep, e)
                lines.append(desc + ' 已解锁转存：%s' % r.get('message', '已转存'))
            except Exception as exc:
                lines.append(desc + ' 解锁/转存失败：%s' % exc)
    if balance is not None:
        lines.append('栖影积分余额%s' % balance)
    return lines


# ---------- v1.8.0 自定义页面动作（TTD v8.10.37 sidebar page） ----------
# 沙箱页面无 fetch，只能经 TTD.call 调这里；结果不含令牌/完整设置，
# 单次动作 ≤15 秒：只做本体本地 API 快查，追更运行走原生运行入口。

def _page_req(params, path, method='GET', data=None, timeout=10):
    import json, urllib.request
    token = (params.get('token') or '').strip()
    if not token:
        raise RuntimeError('请先在「追更设置」填 OpenAPI 令牌并保存。')
    base = (params.get('base') or 'http://127.0.0.1:12366').rstrip('/')
    r = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type': 'application/json',
                 'Authorization': 'Bearer ' + token,
                 'X-Toolbox-Request': '1'})
    return json.load(urllib.request.urlopen(r, timeout=timeout))


def _ep_of(text):
    vals = []
    for pat in [r'[Ss]\d{1,2}[Ee](\d{1,3})\s*[-—~]\s*[Ee]?(\d{1,3})',
                r'(\d{1,3})\s*集全', r'全\s*(\d{1,3})\s*集',
                r'更新至\s*(\d{1,3})\s*集', r'更\s*(\d{1,3})\s*集',
                r'1\s*[-—~]\s*(\d{1,3})\s*集',
                r'第\s*(\d{1,3})\s*[-—~、]\s*(\d{1,3})\s*集',
                r'(\d{1,3})\s*[-—~]\s*(\d{1,3})\s*集',
                r'[Ee](\d{1,3})\b', r'第\s*(\d{1,3})\s*集']:
        for m in re.finditer(pat, text or ''):
            vals += [int(x) for x in m.groups() if x]
    if re.search(r'[Ss]\d{1,2}\s*全|全集|完结', text or ''):
        return 999
    return max(vals) if vals else 0


def _cand_ep(c):
    cand = c.get('candidate') or {}
    structured = cand.get('episode') or {}
    vals = [structured.get('end_episode_num'), structured.get('episode_num')]
    vals = [int(v) for v in vals if v]
    if vals:
        return max(vals)
    return _ep_of(cand.get('remark') or cand.get('message_body')
                  or c.get('title'))


def _record_history(context, message):
    """每轮追更结果记进 data_dir 账本，页面「运行记录」读它。"""
    import json, time
    try:
        data_dir = Path((context or {}).get('data_dir') or '.')
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / 'chase_history.json'
        try:
            rows = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            rows = []
        if not isinstance(rows, list):
            rows = []
        rows.insert(0, {'at': int(time.time()), 'drill': False,
                        'message': str(message)[:2000]})
        path.write_text(json.dumps(rows[:50], ensure_ascii=False),
                        encoding='utf-8')
    except Exception:
        pass


def _list_subs(params, context):
    import json
    subs = _page_req(params, '/api/media/subscriptions').get('data') or []
    try:
        cands = _page_req(
            params, '/api/media/subscriptions/candidates?limit=500'
        ).get('data') or []
    except Exception:
        cands = []
    have, pending = {}, {}
    for c in cands:
        sid = c.get('subscription_id')
        cand = c.get('candidate') or {}
        target = (cand.get('target_provider') or c.get('target_provider')
                  or cand.get('provider') or c.get('provider') or '115')
        if c.get('status') == 'transferred':
            key = (sid, target)
            have[key] = max(have.get(key, 0), _cand_ep(c))
        elif c.get('status') == 'skipped':
            pending[sid] = pending.get(sid, 0) + 1
    # 栖影账本已转集数并入已有（不回传分享链接/提取码）
    data_dir = Path((context or {}).get('data_dir') or '.')
    try:
        ledger = json.loads(
            (data_dir / 'hdhaven_ledger.json').read_text(encoding='utf-8'))
    except Exception:
        ledger = {}
    if isinstance(ledger, dict):
        for ent in ledger.values():
            if isinstance(ent, dict) and ent.get('transferred'):
                key = (ent.get('subscription_id'), ent.get('target'))
                have[key] = max(have.get(key, 0),
                                int(ent.get('episode') or 0))
    out = []
    for s in subs:
        rules = [r for r in (s.get('rules') or [])
                 if r.get('enabled') is not False and r.get('target_provider')]
        if not rules:
            rules = [{'target_provider': s.get('target_provider') or '115',
                      'max_points': (s.get('preferences') or {}).get(
                          'max_points')}]
        targets = []
        seen = set()
        for r in rules:
            t = r['target_provider']
            if t in seen:
                continue
            seen.add(t)
            targets.append({'provider': t,
                            'have_ep': have.get((s['id'], t), 0),
                            'max_points': r.get('max_points')})
        poster = s.get('poster_url') or ''
        if not poster.startswith('https://image.tmdb.org/'):
            poster = ''
        out.append({
            'id': s['id'], 'title': s.get('title') or '未命名',
            'enabled': bool(s.get('enabled')), 'status': s.get('status'),
            'media_type': s.get('media_type') or s.get('entity_type'),
            'year': (s.get('metadata') or {}).get('year') or s.get('year'),
            'season': (s.get('metadata') or {}).get('season'),
            'interval_minutes': s.get('interval_minutes'),
            'next_check_at': s.get('next_check_at'),
            'poster_url': poster, 'targets': targets,
            'pending': pending.get(s['id'], 0),
            'max_points': (s.get('preferences') or {}).get('max_points'),
        })
    return {
        'subs': out,
        'settings': {
            'hdhaven_enabled': params.get('hdhaven_enabled', True) is not False,
            'hdhaven_global_max_points': int(
                params.get('hdhaven_global_max_points') or 0),
            'token_saved': bool((params.get('token') or '').strip()),
        },
    }


def _history(params, context):
    import json
    data_dir = Path((context or {}).get('data_dir') or '.')
    try:
        rows = json.loads(
            (data_dir / 'chase_history.json').read_text(encoding='utf-8'))
    except Exception:
        rows = []
    if not isinstance(rows, list):
        rows = []
    ledger_rows = []
    try:
        ledger = json.loads(
            (data_dir / 'hdhaven_ledger.json').read_text(encoding='utf-8'))
    except Exception:
        ledger = {}
    if isinstance(ledger, dict):
        for ent in ledger.values():
            if isinstance(ent, dict):
                ledger_rows.append({
                    'at': ent.get('at'), 'target': ent.get('target'),
                    'episode': ent.get('episode'),
                    'points': ent.get('points'),
                    'transferred': bool(ent.get('transferred')),
                    'subscription_id': ent.get('subscription_id')})
        ledger_rows.sort(key=lambda x: x.get('at') or 0, reverse=True)
    body = []
    try:
        hist = _page_req(
            params, '/api/media/subscriptions/history?limit=20'
        ).get('data') or []
        for h in hist:
            body.append({
                'started_at': h.get('started_at'), 'status': h.get('status'),
                'title': h.get('subscription_title') or h.get('title'),
                'message': str(h.get('message') or '')[:200],
                'transferred_count': h.get('transferred_count'),
                'selected_count': h.get('selected_count'),
                'trigger_type': h.get('trigger_type')})
    except Exception:
        pass
    return {'runs': rows[:30], 'ledger': ledger_rows[:30], 'body': body}


def handle_page_action(action, payload, context):
    params = (context or {}).get('params') or {}
    payload = payload or {}
    if action == 'list_subs':
        return _list_subs(params, context)
    if action == 'toggle_sub':
        sid = payload.get('id')
        if not isinstance(sid, int) or sid <= 0:
            raise ValueError('订阅编号无效，请刷新页面。')
        enabled = bool(payload.get('enabled'))
        _page_req(params, '/api/media/subscriptions/%d' % sid,
                  method='PATCH', data={'enabled': enabled})
        return {'id': sid, 'enabled': enabled,
                'message': '已启用追更' if enabled else '已停用追更'}
    if action == 'run_now':
        # 追更一轮可能耗时数分钟，超过页面动作 15 秒上限，不在这里跑；
        # 页面按钮引导到原生运行入口（追更设置页/插件窗口点运行）。
        return {'message': '追更一轮耗时较长，请点右上角「追更设置」'
                           '在原生运行入口点运行，或等定时心跳自动跑。'}
    if action == 'history':
        return _history(params, context)
    raise ValueError('未知页面动作：%s' % action)
