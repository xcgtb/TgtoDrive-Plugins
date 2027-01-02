"""多路检索，自动补集追新并转存到所选网盘。"""

__version__ = "2.1.11"
import contextlib
import fcntl
import logging
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path

# HDHAVEN_CLIENT_ID 是公开标识，打包时由构建脚本注入；源码仓库里保持占位。
# 真实密钥只存中转服务端，插件不持有、不注入，请求不再带密钥头。
HDHAVEN_CLIENT_ID = "__HDHAVEN_CLIENT_ID__"
# 中转域名暂定，改域名只改这一处；HDHAVEN_API 由它派生。
HDHAVEN_RELAY_BASE = "https://relay.xclogc.top"
HDHAVEN_API = HDHAVEN_RELAY_BASE + "/api/openapi/v1"


def _hdhaven_relay_available():
    """中转可用判断：中转地址已配置即视为可用，不再因插件无凭证跳过
    栖影联动（真实密钥在中转服务端注入）。地址被清空/改坏时才跳过。"""
    return HDHAVEN_RELAY_BASE.startswith("https://") and bool(
        HDHAVEN_API)

REMOVE = False
NAME = "ttd-chase-desk.js"
BEGIN = b"<!-- ttd-chase-desk:start -->"
END = b"<!-- ttd-chase-desk:end -->"
SIGN = b"/* ttd-chase-desk v1 */"
BLOCK = re.compile(re.escape(BEGIN) + rb'.*?' + re.escape(END) + rb'\r?\n?', re.S)



def _ep_int(value, limit=9999):
    """结构化季/集号校验：本体协议季 0-999、集 0-9999 整数，
    非法值（布尔/小数/越界/非数字）返回 None 按缺失处理。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        if isinstance(value, float) and not value.is_integer():
            return None
        v = int(str(value).strip()) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        return None
    return v if 0 <= v <= limit else None


def _structured_episode(*objs):
    """读本体 v8.10.38 结构化集数，返回 {season,start,end,is_complete}
    或 None（无可用集数）。

    每个对象先看嵌套 episode 对象（season_num/episode_num/
    end_episode_num），再看顶层 season/episode_start/
    episode_end/is_complete。字段为 None/非法视为缺失；只知最新集
    （只有 episode_end）也认；is_complete 且集数未知用内部哨兵
    999 标记全集（集数未知），不显示、不写进度、不参与集数比较。"""
    season = start = end = None
    complete = False
    siblings = []
    for obj in objs:
        if not isinstance(obj, dict):
            continue
        for src in (obj.get('episode'), obj):
            if not isinstance(src, dict):
                continue
            if season is None:
                for k in ('season_num', 'season', 'season_number'):
                    v = _ep_int(src.get(k), 999)
                    if v is not None:
                        season = v
                        break
            if start is None:
                for k in ('episode_start', 'episode_num'):
                    v = _ep_int(src.get(k))
                    if v:
                        start = v
                        break
            if end is None:
                for k in ('episode_end', 'end_episode_num'):
                    v = _ep_int(src.get(k))
                    if v:
                        end = v
                        break
            flag = src.get('is_complete')
            if flag is True or flag == 1 or (
                    isinstance(flag, str) and flag.lower() == 'true'):
                complete = True
            sib = src.get('sibling_episode_numbers')
            if isinstance(sib, list):
                siblings += [v for v in (_ep_int(x) for x in sib) if v]
    if end is None and siblings:
        end = max(siblings)
    if end is None and start:
        end = start
    if end is None and complete:
        end = 999
    if end is None:
        return None
    if start and start > end:
        start = None  # 终点小于起点是坏数据，追更只信终点
    return {'season': season, 'start': start, 'end': end,
            'is_complete': complete, 'structured': True,
            'siblings': sorted(set(siblings))}



COMPLETE_UNKNOWN_EP = 999
# 等待落地宽限：115 分享转存异步物化实测约45分钟才落地
# （19:45回执成功、20:25-20:30落地），宽限2小时覆盖延迟
# 物化+本体5分钟整理扫描，又不让真虚标包拖太久才挂缺口。
LANDING_GRACE_SECONDS = 2 * 3600
# 缺集立即补查冷却：同订阅同缺口集集合 30 分钟内只触发
# 一次（心跳 5 分钟不反复检索同一缺口），缺口变化可再触发。
GAP_TRIGGER_COOLDOWN_SECONDS = 30 * 60
# 同批转存判定窗：同包一次转存各集记账时间戳相同/相近，
# 同批其他集已落地销等待、唯独中间集缺失时提前结束宽限。
LANDING_BATCH_WINDOW_SECONDS = 120


def _is_complete_unknown(info):
    """全集但本体没给终点集数：内部哨兵，不是真集数。"""
    return bool(info and info.get('is_complete')
                and info.get('end') == COMPLETE_UNKNOWN_EP)


def _known_end(info):
    """可参与比较/写进度的真实集数；全集哨兵返回 0。"""
    return 0 if _is_complete_unknown(info) else ((info or {}).get('end') or 0)


def _ep_text(season, e, complete_unknown=False, movie=False):
    """集数文案：电影显示正片；哨兵显示全集（集数未知），不漏 999。"""
    if movie:
        return '正片'
    if complete_unknown or e == COMPLETE_UNKNOWN_EP:
        return ('S%02d全集（集数未知）' % season
                if season is not None else '全集（集数未知）')
    return ('S%02d第%s集' % (season, e)) if season is not None \
        else '第%s集' % e


def _range_text(info, text=''):
    """候选实际覆盖范围文案（全局适用任意剧/季/集范围）：
    整包显示起止集（如 S02E03-E10整包），单集显示该集，
    多季分段逐段列，全集未知不漏哨兵。记录标题与候选明细
    共用同一口径，不再只拿最新集冒充整包。"""
    info = info or {}
    if info.get('movie'):
        return '正片'
    parts = []
    for seg in _segments_of(info, text):
        if not isinstance(seg, dict):
            continue
        season = _season_key(seg.get('season'))
        start = _ep_int(seg.get('start'))
        end = _ep_int(seg.get('end')) or 0
        prefix = 'S%02d' % season if season is not None else ''
        if end == COMPLETE_UNKNOWN_EP:
            parts.append(prefix + '全集（集数未知）' if prefix
                         else '全集（集数未知）')
        elif end and start and start < end:
            parts.append('%sE%02d-E%02d%s' % (
                prefix, start, end,
                '整包' if seg.get('is_complete') else ''))
        elif end:
            parts.append('%sE%02d' % (prefix, end) if prefix
                         else '第%d集' % end)
    if parts:
        return '、'.join(dict.fromkeys(parts))
    if _is_complete_unknown(info):
        return _ep_text(_season_key(info.get('season')),
                        COMPLETE_UNKNOWN_EP, True)
    if info.get('end'):
        return _ep_text(_season_key(info.get('season')), info['end'])
    return '集数未知'


def _cand_episode(c):
    """候选集数：本体结构化字段优先，标题/备注多季分段兜底
    （跨季合包本体只给单季字段，如「S01全 S02更新到E07」
    本体标 S01E07；分段解析纠正主季为最新分段）。
    返回 {season,start,end,is_complete,structured,segments}，
    end=0 表示未知。"""
    c = c if isinstance(c, dict) else {}
    cand = c.get('candidate') or {}
    info = _structured_episode(cand, c) or {
        'season': None, 'start': None, 'end': 0,
        'is_complete': False, 'structured': False, 'siblings': []}
    return _merge_segments(info, _candidate_text(cand)
                           or _candidate_text(c))


def _row_episode(row):
    """栖影/盘搜条目集数：本体结构化优先，标题/备注分段兜底。"""
    row = row if isinstance(row, dict) else {}
    info = _structured_episode(row) or {
        'season': None, 'start': None, 'end': 0,
        'is_complete': False, 'structured': False, 'siblings': []}
    return _merge_segments(info, _candidate_text(row))


def _is_movie_sub(sub):
    return str((sub or {}).get('media_type')
               or (sub or {}).get('entity_type') or '').lower() == 'movie'


def _movie_info(info, sub):
    """电影无集数：合成单段正片（end=1、全集）复用记账/洗版；
    转成功记完结，完结自动停止默认开（可关，关后继续洗版）。"""
    info = dict(info or {})
    if not _is_movie_sub(sub):
        return info
    info['movie'] = True
    if info.get('segments') and not _is_complete_unknown(info):
        info['is_complete'] = True
        for _sg in info['segments']:
            if isinstance(_sg, dict):
                _sg['is_complete'] = True
        return info
    if info.get('end') and not _is_complete_unknown(info):
        info['is_complete'] = True
        return info
    info.update({'season': None, 'start': 1, 'end': 1,
                 'is_complete': True,
                 'segments': [_seg(None, 1, 1, complete=True)]})
    return info


def _season_mismatch(sub, season):
    """订阅明确指定了季、资源季号已知且不一致时才算不匹配；
    订阅没指定季（跟最新季）或资源季号未知都不拦，维持旧行为。"""
    try:
        want = int((sub.get('metadata') or {}).get('season') or 0)
    except (TypeError, ValueError):
        want = 0
    return bool(want > 0 and season and int(season) != want)


def _season_key(season):
    """进度季键：已知季号 int，识别不到为 None 独立存放，
    不归入当前季（跨季不互挡）。"""
    return _ep_int(season, 999)


def _have_key(sid, target, season):
    return (sid, target, _season_key(season))


def _have_map(have, sid, target):
    """某订阅某网盘各季已有集数 {季或None: 集}。"""
    return {k[2]: v for k, v in (have or {}).items()
            if len(k) == 3 and k[0] == sid and k[1] == target and v
            and v != COMPLETE_UNKNOWN_EP}


def _complete_map(complete, sid, target):
    """某订阅某网盘完结标记 {季或None: 已知终点集或None}。"""
    return {k[2]: v for k, v in (complete or {}).items()
            if len(k) == 3 and k[0] == sid and k[1] == target}


def _effective_have(have, sid, target, season):
    """跨桶已有集数：季未知进度挡已知季低集数候选。

    未知季整包多为第一季（本体没给季号），S01 候选按未知桶
    已有集数去重，防盘搜 S01 低集数被当新集误转；S02+ 候选
    不被未知桶挡（未知可能是上一季，S02E01 不能误杀）。
    季未知候选反看 S01 桶在 _classify_have 按集号精准判，
    不在这里全挡（未知季 E01 可能是新季首集）。"""
    season = _season_key(season)
    exact = (have or {}).get(_have_key(sid, target, season), 0) or 0
    if season == 1:
        return max(exact, (have or {}).get(
            _have_key(sid, target, None), 0) or 0)
    return exact


def _classify_have(have, sid, target, season, end):
    """分类用已有终点：季未知候选集号 >1 且已被 S01 桶覆盖
    时按 S01 终点判（盘搜 S01E30 先转、Re0 同集季未知不能
    再判新集付费重复转，广州风云 30 集实况）；未知季 E01
    可能是新季首集，不被 S01 旧进度挡。"""
    have_end = _effective_have(have, sid, target, season)
    if _season_key(season) is None and end \
            and end != COMPLETE_UNKNOWN_EP and end > 1:
        s01 = (have or {}).get(_have_key(sid, target, 1), 0) or 0
        if end <= s01:
            have_end = max(have_end, s01)
    return have_end


def _has_complete(complete, sid, target, season):
    """完结标记跨桶：S01 与季未知双向互看，防同季全集包
    换个季号写法重复转；S02+ 只看本季。"""
    season = _season_key(season)
    if _have_key(sid, target, season) in (complete or {}):
        return True
    return season in (1, None) and any(
        _have_key(sid, target, s) in (complete or {})
        for s in (1, None))


def _best_quality(ents):
    """一组画质账取最高一份：按洗版阶梯两两比，与入账/重放
    顺序无关；同规格取体积大者。低画质旧包重放不能把基准
    降档（哈利·波特连环误洗根因）。"""
    best = None
    for ent in ents or []:
        if not isinstance(ent, dict):
            continue
        if best is None or _quality_better(ent, best) or (
                not _quality_better(best, ent)
                and (ent.get('res') or 0, ent.get('tag') or 0)
                >= (best.get('res') or 0, best.get('tag') or 0)
                and (ent.get('size') or 0) > (best.get('size') or 0)):
            best = ent
    return best


def _effective_quality(quality, sid, target, season):
    """洗版画质基准跨桶取最高：S01/季未知互看，顶层与按集账
    一起比取画质更高一份。存量账本顶层已被低画质重放降档
    时，按集账里的高画质仍能把基准撑住、自愈误洗。"""
    season = _season_key(season)
    keys = [_have_key(sid, target, season)]
    if season in (1, None):
        keys.append(_have_key(sid, target, None))
        keys.append(_have_key(sid, target, 1))
    ents = []
    for k in dict.fromkeys(keys):
        ent = (quality or {}).get(k)
        if not isinstance(ent, dict):
            continue
        ents.append(ent)
        per_ep = ent.get('eps') if isinstance(ent.get('eps'), dict) \
            else {}
        ents.extend(q for q in per_ep.values()
                    if isinstance(q, dict))
    return _best_quality(ents)


def _effective_episode_quality(quality, sid, target, season):
    """按集画质账本 {集: 画质}：S01/季未知跨桶合并，同集取
    画质更高一份。旧账本只有每季最新一集（顶层 episode 字段）
    时迁移为该集一条回退，防升级后旧账认不出、洗版漏判。"""
    season = _season_key(season)
    keys = [_have_key(sid, target, season)]
    if season in (1, None):
        keys += [_have_key(sid, target, None),
                 _have_key(sid, target, 1)]
    out = {}
    for k in dict.fromkeys(keys):
        ent = (quality or {}).get(k)
        if not isinstance(ent, dict):
            continue
        per_ep = ent.get('eps') if isinstance(ent.get('eps'), dict) \
            else {}
        items = []
        for ep, q in per_ep.items():
            ep = _ep_int(ep)
            if ep and isinstance(q, dict):
                items.append((ep, q))
        top_ep = _ep_int(ent.get('episode'))
        if top_ep and top_ep not in per_ep \
                and str(top_ep) not in per_ep:
            items.append((top_ep, ent))
        for ep, q in items:
            out[ep] = _best_quality([out.get(ep), q])
    return out


def _have_text(have, sid, target, complete=None, sub=None):
    m = _have_map(have, sid, target)
    cm = _complete_map(complete, sid, target)
    if not m and not cm:
        return '暂无'
    if _is_movie_sub(sub):
        return '正片'
    parts = []
    for season in sorted(m, key=lambda s: (s is None, s or 0)):
        if season is None:
            parts.append('第%s集（季未知）' % m[season])
        else:
            parts.append('S%02d第%s集' % (season, m[season]))
    for season in sorted(cm, key=lambda s: (s is None, s or 0)):
        ep = cm[season]
        if ep and m.get(season, 0) >= ep:
            continue  # 已知终点已含在已有集数里，不重复报
        if ep:
            parts.append(('S%02d全集第%s集' % (season, ep))
                         if season is not None else '全集第%s集' % ep)
        else:
            parts.append(_ep_text(season, COMPLETE_UNKNOWN_EP, True))
    return '、'.join(parts) or '暂无'


def _latest_text(st, sub=None):
    """追更记录最新集文案：电影正片，不写第1集/全集未知。"""
    _ls, _le = (st or {}).get('latest') or (-1, 0)
    if _is_movie_sub(sub):
        return '正片' if (_le or (st or {}).get('latest_complete')) \
            else '集数未知'
    latest = _ep_text(_ls if _ls >= 0 else None, _le) if _le else '集数未知'
    if (st or {}).get('latest_complete'):
        latest = (latest + '、全集（集数未知）'
                  if _le else '全集（集数未知）')
    return latest


def _pref_rank(obj, pref):
    """画质偏好序（4K/1080P 优先真生效）：按本体结构化规格
    识别分辨率，命中偏好列表越靠前越优先，未命中排最后；
    4320p 算 4K 档。无偏好（跟随洗版策略）恒 0，不干预洗版阶梯。"""
    want = [str(x).lower() for x in ((pref or {}).get('resolutions')
                                     or []) if x]
    if not want:
        return 0
    res = _quality_attrs(obj).get('resolution') or 'other'
    if res == '4320p' and '2160p' in want:
        res = '2160p'
    return want.index(res) if res in want else len(want)


def _sharer_mode(pref):
    """分享者绑定模式：global=全局优先（默认，绑定者加权、他人更新集
    照样转），exclusive=独占巡检（只认绑定者硬过滤）。
    存量订阅只有 sharer 没 mode 时按独占保旧行为，不静默放宽。"""
    pref = pref or {}
    mode = str(pref.get('sharer_mode') or '').strip().lower()
    if mode in ('global', 'exclusive'):
        return mode
    return 'exclusive' if str(pref.get('sharer') or '').strip() else 'global'


def _sharer_match(row, pref):
    sharer = str((pref or {}).get('sharer') or '').strip()
    if not sharer:
        return True
    import unicodedata
    # 区分大小写与内部空格，避免同名片段或相近昵称冒充绑定者。
    return (unicodedata.normalize('NFC', sharer)
            == unicodedata.normalize('NFC', _resource_sharer(row, limit=None)))


def _sharer_rank(row, pref):
    """全局优先排序档：绑定分享者 0、他人/字段缺失 1；没绑恒 0。
    只排同集数先后，追新集数仍在前面，他人更新集照样先转。"""
    if not str((pref or {}).get('sharer') or '').strip():
        return 0
    return 0 if _sharer_match(row, pref) else 1


def _sharer_blocked(row, pref):
    """独占模式才硬过滤；全局模式字段缺失不误杀。"""
    return _sharer_mode(pref) == 'exclusive' and not _sharer_match(row, pref)


def _size_bytes(obj):
    """候选体积（字节）：结构化 size/size_bytes/file_size。本体
    size 常见写法「128.08G」「165.9」「34」「1.11 GB」：带 G/M/K/T
    按 GB/MB/KB/TB，无单位小数字按 GB（本体口径），大数字
    （>1e6）按字节；拿不到返回 0（未知，不参与洗版判断）。"""
    obj = obj if isinstance(obj, dict) else {}
    for k in ('size_bytes', 'file_size', 'size'):
        v = obj.get(k)
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)) and v > 0:
            return int(v) if v > 1000000 else int(v * 1024 ** 3)
        if isinstance(v, str):
            m = re.fullmatch(
                r'\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*([KMGT]B?|B)?\s*',
                v, re.I)
            if m:
                num = float(m.group(1).replace(',', ''))
                unit = (m.group(2) or '').upper()
                if not unit:
                    return int(num * 1024 ** 3) if num <= 1000000 \
                        else int(num)
                mult = {'B': 1, 'K': 1024, 'KB': 1024,
                        'M': 1024 ** 2, 'MB': 1024 ** 2,
                        'G': 1024 ** 3, 'GB': 1024 ** 3,
                        'T': 1024 ** 4, 'TB': 1024 ** 4}[unit]
                return int(num * mult)
    return 0


# 本体 115 整理画质洗版策略（用户当前设置，2026-12-28 实读
# /api/env ENV_115_ORGANIZE_WASH_STRATEGY_JSON）：mode=overwrite，
# order=release_group(off)→source_type(off)→resolution→
# dynamic_range→frame_rate→bit_depth→audio→release_version→
# video_codec→file_size；resolution 4320p>2160p>1440p>1080p>
# >720p>sd，dynamic dovi_p7>p5>p8>dovi>hdr10_plus>hdr_vivid
# >hdr10>hdr>sdr。追更每轮经 OpenAPI /api/env 读实际设置复用
# （按网盘取各自策略），读不到用下面照抄的 115 设置兜底。
_WASH_FALLBACK = {
    'order': ['resolution', 'dynamic_range', 'frame_rate',
              'bit_depth', 'audio', 'video_codec', 'file_size'],
    'rules': {
        'resolution': {'enabled': True, 'priorities': [
            '4320p', '2160p', '1440p', '1080p', '720p', 'sd',
            'other']},
        'dynamic_range': {'enabled': True, 'priorities': [
            'dovi_p7', 'dovi_p5', 'dovi_p8', 'dovi', 'hdr10_plus',
            'hdr_vivid', 'hdr10', 'hdr', 'sdr', 'other']},
        'frame_rate': {'enabled': True, 'priorities': [
            '240', '165', '144', '120', '100', '90', '72', '60',
            '50', '48', '30', '25', '24', 'other']},
        'bit_depth': {'enabled': True, 'priorities': [
            '12bit', '10bit', '8bit', 'other']},
        'audio': {'enabled': True, 'priorities': [
            'lossless_immersive', 'lossless_hd', 'lossless_pcm',
            'audio_vivid', 'ddp_atmos', 'ddp', 'dts', 'ac3', 'aac',
            'other']},
        'video_codec': {'enabled': True, 'priorities': [
            'av1', 'h265', 'h264', 'other']},
        'file_size': {'enabled': True,
                      'priorities': ['larger', 'smaller']},
    }}


def _wash_strategy(params, target):
    """当前网盘洗版策略：params 里本轮 /api/env 读到的实际设置，
    没有就用照抄的 115 设置兜底。"""
    doc = (params or {}).get('_wash_strategies') or {}
    strat = doc.get(target) or doc.get('115')
    return strat if isinstance(strat, dict) and strat.get('rules') \
        else _WASH_FALLBACK


def _fetch_wash_strategies(req):
    """经本体 OpenAPI 读整理洗版策略（/api/env），按网盘返回
    {115/guangya/123: strategy}；读不到返回 {} 走兜底阶梯。"""
    import json as _json
    try:
        data = req('/api/env')
    except Exception:
        return {}
    items = {}

    def walk(o):
        if isinstance(o, dict):
            if 'key' in o and 'value' in o:
                items[o['key']] = o['value']
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(data.get('data', data) if isinstance(data, dict) else data)
    out = {}
    for target, key in (
            ('115', 'ENV_115_ORGANIZE_WASH_STRATEGY_JSON'),
            ('guangya', 'ENV_GUANGYA_ORGANIZE_WASH_STRATEGY_JSON'),
            ('123', 'ENV_123_ORGANIZE_WASH_STRATEGY_JSON')):
        raw = items.get(key)
        try:
            strat = _json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            strat = None
        if isinstance(strat, dict) and strat.get('rules'):
            out[target] = strat
    return out


def _spec_parts(obj):
    """本体结构化规格透传：technical_tags/resource_spec_tags/
    resolution_tags/resource_specs 等现成标签（2160p/杜比视界
    HDR/H.265/DDP/HDR10+），优先于备注文本。"""
    parts = []
    for k in ('technical_tags', 'resource_spec_tags',
              'resolution_tags', 'source_tags', 'tags'):
        v = obj.get(k)
        if isinstance(v, list):
            parts += [str(x) for x in v]
        elif v:
            parts.append(str(v))
    for k in ('resource_specs', 'resource_specification'):
        v = obj.get(k)
        if isinstance(v, dict):
            parts += [str(x) for x in v.values() if x]
        elif isinstance(v, list):
            parts += [str(x) for x in v]
        elif v:
            parts.append(str(v))
    if obj.get('dolby_vision'):
        parts.append('dolby vision')
    return parts


def _quality_attrs(obj):
    """候选画质属性（照本体洗版维度识别）：分辨率/动态范围/
    帧率/色深/音频/编码/资源类型/发布组。先读本体结构化规格
    透传（technical_tags/resource_specs 等），备注文本兜底补
    结构化没给的维度（如杜比视界 P8 档位、60fps）。"""
    obj = obj if isinstance(obj, dict) else {}
    spec_text = ' '.join(_spec_parts(obj)).lower()
    parts = []
    for k in ('resolution', 'resolutions', 'quality', 'title',
              'remark', 'release_group'):
        v = obj.get(k)
        if isinstance(v, list):
            parts += [str(x) for x in v]
        elif v:
            parts.append(str(v))
    text = (spec_text + ' ' + ' '.join(parts)).lower()
    # 分辨率结构化优先：备注提一句对比版 1080p 不干扰
    resolution = 'other'
    for src in (spec_text, text):
        for name, words in (('4320p', ('4320', '8k')),
                            ('2160p', ('2160', '4k', 'uhd')),
                            ('1440p', ('1440', '2k')),
                            ('1080p', ('1080',)), ('720p', ('720',)),
                            ('sd', ('480', '576', '540'))):
            if any(w in src for w in words):
                resolution = name
                break
        if resolution != 'other':
            break
    dynamic = 'other'
    _dv = r'(?:dolby\s*vision|dovi|\bdv\b|杜比(?:视界|世界)?)'
    for name, pat in (
            ('dovi_p7', _dv + r'[\s.\-_]*p7|profile\s*7'),
            ('dovi_p5', _dv + r'[\s.\-_]*p5|profile\s*5'),
            ('dovi_p8', _dv + r'[\s.\-_]*p8|profile\s*8'),
            # 杜比/DV/杜比视界/杜比世界(误写)/杜比视界HDR 都认；
            # 杜比数字/杜比全景声是音频，不误判动态范围
            ('dovi', r'dolby\s*vision|dovi|\bdv\b|杜比视界|杜比世界'
                     r'|杜比(?!\s*(?:数字|全景声|音效))'),
            ('hdr10_plus', r'hdr10\s*\+|hdr10plus|hdr10\s*plus'),
            ('hdr_vivid', r'hdr[\s.\-_]*vivid|菁彩(?!声)'),
            ('hdr10', r'hdr10'),
            ('hdr', r'hdr|高动态'),
            ('sdr', r'sdr')):
        if re.search(pat, text):
            dynamic = name
            break
    m = re.search(r'(\d{2,3})\s*(?:fps|帧)', text)
    frame_rate = m.group(1) if m else 'other'
    bit_depth = 'other'
    for name in ('12bit', '10bit', '8bit'):
        if name in text.replace('-', '').replace(' ', ''):
            bit_depth = name
            break
    audio = 'other'
    for name, words in (
            ('lossless_immersive', ('truehd atmos', 'dts:x', 'dtsx')),
            ('lossless_hd', ('truehd', 'dts-hd', 'dtshd')),
            ('lossless_pcm', ('pcm', 'flac', 'lpcm')),
            ('audio_vivid', ('audio vivid', '菁彩声')),
            ('ddp_atmos', ('ddp atmos', 'dd+ atmos', 'atmos',
                           '全景声')),
            ('ddp', ('ddp', 'dd+', 'eac3', 'e-ac-3', '杜比数字+',
                     '杜比数字＋', '杜比数字plus')),
            ('dts', ('dts',)),
            ('ac3', ('ac3', 'ac-3', 'dd5', 'dd 5', '杜比数字')),
            ('aac', ('aac',))):
        if any(w in text for w in words):
            audio = name
            break
    codec = 'other'
    for name, words in (('av1', ('av1',)),
                        ('h265', ('h.265', 'h265', 'hevc', 'x265')),
                        ('h264', ('h.264', 'h264', 'avc', 'x264'))):
        if any(w in text for w in words):
            codec = name
            break
    source_type = 'other'
    for name, words in (
            ('uhd_remux', ('uhd remux', '2160p remux', '4k remux')),
            ('remux', ('remux', '原盘')),
            ('uhd_bluray', ('uhd bluray', 'uhd blu-ray', 'bdmv')),
            ('bluray', ('bluray', 'blu-ray')),
            ('web_dl', ('web-dl', 'webdl')),
            ('web_rip', ('webrip', 'web-rip')),
            ('hdtv', ('hdtv',)), ('dvd', ('dvd',))):
        if any(w in text for w in words):
            source_type = name
            break
    return {'resolution': resolution, 'dynamic_range': dynamic,
            'frame_rate': frame_rate, 'bit_depth': bit_depth,
            'audio': audio, 'video_codec': codec,
            'source_type': source_type,
            'release_group': str(obj.get('release_group') or ''),
            'file_size': _size_bytes(obj)}


def _quality_rank(attrs, strategy):
    """按洗版策略 order+enabled+priorities 算画质排序元组
    （越大越好）；file_size larger 时体积越大越好。"""
    strat = strategy if isinstance(strategy, dict) \
        and strategy.get('rules') else _WASH_FALLBACK
    rank = []
    for rule_key in strat.get('order') or []:
        rule = (strat.get('rules') or {}).get(rule_key) or {}
        if not rule.get('enabled'):
            continue
        if rule_key == 'file_size':
            rank.append(attrs.get('file_size') or 0)
            continue
        priorities = rule.get('priorities') or []
        value = attrs.get(rule_key) or 'other'
        rank.append(len(priorities) - priorities.index(value)
                    if value in priorities else 0)
    return tuple(rank)


def _quality_of(obj, strategy=None):
    """候选画质：res/tag 兼容旧账本，rank 照本体 115 整理
    洗版策略（实际设置优先、兜底照抄）算排序元组。"""
    obj = obj if isinstance(obj, dict) else {}
    attrs = _quality_attrs(obj)
    res = {'4320p': 5, '2160p': 4, '1440p': 4, '1080p': 3,
           '720p': 2, 'sd': 1}.get(attrs['resolution'], 0)
    tag = {'dovi_p7': 5, 'dovi_p5': 5, 'dovi_p8': 5, 'dovi': 5,
           'hdr10_plus': 4, 'hdr_vivid': 4, 'hdr10': 3,
           'hdr': 3}.get(attrs['dynamic_range'], 0)
    if attrs['source_type'] in ('uhd_remux', 'remux'):
        tag = max(tag, 5)
    label = attrs['resolution'] if attrs['resolution'] != 'other' \
        else ''
    return {'res': res, 'tag': tag, 'size': attrs['file_size'],
            'label': label, 'attrs': attrs,
            'rank': _quality_rank(attrs, strategy)}


def _quality_better(new, old):
    """洗版判断：能识别出更好才 True。两边都有洗版 rank 时按
    本体阶梯比（同阶梯体积明显更大才洗，防同规格反复洗）；
    旧账本无 rank 退回 res/tag 口径。旧版没记录不洗。"""
    if not isinstance(new, dict) or not isinstance(old, dict):
        return False
    if not old.get('res') and not old.get('tag') and not old.get('size') \
            and not any(old.get('rank') or []):
        # 旧账画质全未知但记了 rank（电影首转识别不出）：
        # 新版能识别即洗；无 rank 旧账维持不洗
        return bool(old.get('rank') and (new.get('res')
                    or new.get('tag') or any(new.get('rank') or [])))
    if new.get('rank') and old.get('rank'):
        nr, orr = tuple(new['rank']), tuple(old['rank'])
        # 末位可能是体积：规格部分先比，规格同再看体积倍数
        if nr[:-1] != orr[:-1]:
            return nr[:-1] > orr[:-1]
        # 旧账本体积极小（旧版无单位体积误记字节）视为未知，
        # 不因体积解析修复触发同规格洗版
        return bool(orr[-1] and orr[-1] >= 1024 ** 2
                    and nr[-1] >= orr[-1] * 1.5)
    if new.get('res', 0) < old.get('res', 0):
        return False
    if old.get('res') and new.get('res', 0) > old['res']:
        return True
    if new.get('res', 0) == old.get('res', 0) and old.get('res'):
        if new.get('tag', 0) > old.get('tag', 0):
            return True
        if new.get('tag', 0) == old.get('tag', 0) and old.get('size') \
                and new.get('size', 0) >= old['size'] * 1.5:
            return True
    return False


def _quality_path(context):
    return Path((context or {}).get('data_dir') or '.') \
        / 'chase_quality.json'


def _load_quality(context):
    """已转存版本画质账本 {(订阅,网盘,季): {episode,res,tag,size,
    source,complete_unknown}}：洗版只跟它比，没记录不洗。"""
    import json
    try:
        doc = json.loads(_quality_path(context).read_text(
            encoding='utf-8'))
    except Exception:
        return {}
    out = {}
    if isinstance(doc, dict):
        for key, ent in doc.items():
            k = _parse_ledger_key(key)
            if k and isinstance(ent, dict):
                out[k] = ent
    return out


def _save_quality(context, quality):
    import json
    doc = {'%s|%s|%s' % (sid, target, '' if season is None else season): ent
           for (sid, target, season), ent in (quality or {}).items()}
    path = _quality_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_json_locked(path, doc)


def _quality_ent(qual, source):
    return {'res': qual.get('res', 0), 'tag': qual.get('tag', 0),
            'size': qual.get('size', 0), 'source': source,
            'rank': list(qual.get('rank') or []),
            'attrs': qual.get('attrs') or {}}


def _record_quality(context, quality, key, ep, qual, source,
                    complete_unknown=False, eps=None):
    """转存成功记画质账：按集记（eps 覆盖集逐集入账），顶层
    保留最新一集兼容旧读法。旧账只有顶层最新一集时先迁移进
    按集账本再合并，防进度涨过低画质集后那集账被覆盖丢失
    （如 E33 1080p 入账、E34 入库后 E33 再也洗不掉）。
    按集只升不降：低画质合包覆盖已记高画质集不回写降档，
    防本体整理保留高画质、账本却降档触发连环洗版花分。

    未知全集 ep=0 洗版时用旧账终点集记账：旧账 30 集不能因
    ep=0 被挡下不更新，否则每轮心跳都判更好、连环洗版花分。"""
    old = quality.get(key) or {}
    if not ep and (old.get('episode') or 0):
        ep = old['episode']
    per_ep = {}
    if isinstance(old.get('eps'), dict):
        for k, q in old['eps'].items():
            k = _ep_int(k)
            if k and isinstance(q, dict):
                per_ep[str(k)] = q
    top_ep = _ep_int(old.get('episode'))
    if top_ep and str(top_ep) not in per_ep:
        per_ep[str(top_ep)] = _quality_ent(old, old.get('source', ''))
    covered = {x for x in (_ep_int(x) for x in (eps or []))
               if x and x != COMPLETE_UNKNOWN_EP}
    if not covered and ep:
        covered = {ep}
    ent = _quality_ent(qual, source)
    for x in covered:
        # 同规格取较大版本。1.5 倍是触发洗版的门槛，不能用它允许账本降档。
        per_ep[str(x)] = _best_quality([per_ep.get(str(x)), ent])
    new_top = max([ep or 0] + list(covered))
    # 顶层基准只升不降、与重放顺序无关：每轮重放已转候选时
    # 低画质旧包最后入账也不能覆盖高画质基准。顶层由按集账
    # 最高一份派生，存量降档账本下一次记账即自愈校正。
    best = _best_quality([old, ent] + list(per_ep.values())) or ent
    merged = dict(best)
    merged.pop('eps', None)
    merged['episode'] = max(new_top, old.get('episode') or 0)
    merged['complete_unknown'] = bool(
        complete_unknown if best is ent
        else best.get('complete_unknown'))
    merged['eps'] = per_ep
    quality[key] = merged
    try:
        _save_quality(context, quality)
    except Exception:
        pass


def _haven_pref_match(row, pref, rule):
    if _sharer_blocked(row, pref):
        return False
    words = pref.get('must_contain') or rule.get('must_contain') or []
    text = ' '.join(str(row.get(k) or '') for k in ('title', 'remark')).lower()
    return all(word.lower() in text for word in words)


def _parse_source_order(value, strict=False):
    """空串沿用原算法；非空必须是所有来源的排列，不能借排序开关来源。"""
    if value is None or value == '':
        return ()
    parts = tuple(value.split(',')) if isinstance(value, str) else ()
    if len(parts) == len(SOURCE_LABELS) and set(parts) == set(SOURCE_LABELS):
        return parts
    if strict:
        raise ValueError('来源顺序无效，请刷新后重新排列。')
    return ()


def _source_priority(params, sub, target, source):
    order = _parse_source_order(sub.get('source_order') or params.get('source_order'))
    if not order or source not in order:
        return None
    # 体积不是画质档位。自定义排序时只用于同档、同站、同价的决胜。
    strategy = _wash_strategy(params, target)
    enabled = [k for k in strategy.get('order', [])
               if (strategy['rules'].get(k) or {}).get('enabled')]
    return (order.index(source),
            enabled.index('file_size') if 'file_size' in enabled else None)


def _pool_key(season, info, pts, qual, pref_rank=0, gap=False, offline=False,
              movie=False, priority=None, sharer_rank=0):
    """多路统一排序：补缺口优先于追新、集数优先于画质（高画质
    落后集数不选）；同集数按本体洗版画质阶梯（分辨率→动态
    范围杜比/HDR→帧率→色深→音频→编码→体积），再比积分。
    订阅选了 4K/1080P 优先时 pref_rank 排在洗版阶梯前，同集
    先按所选分辨率分档，档内再按洗版阶梯。"""
    s = _season_key(season)
    rank = (qual or {}).get('rank') or (
        (qual or {}).get('res', 0), (qual or {}).get('tag', 0))
    prefix = () if movie else (0 if gap else 1,
                                -(-1 if s is None else s),
                                1 if _is_complete_unknown(info) else 0,
                                -_known_end(info))
    prefix += (sharer_rank, 1 if offline else 0, pref_rank)
    score = tuple(-x for x in rank)
    price = pts if pts is not None else 10 ** 9
    if priority is None:
        return prefix + (score, price)
    position, size_index = priority
    size = 0
    if size_index is not None and size_index < len(score):
        size = score[size_index]
        score = score[:size_index] + score[size_index+1:]
    # 同档先用免费/已解锁，付费按站点、再按价格，未知价格排最后。
    tier = 2 if pts is None else (0 if pts == 0 else 1)
    return prefix + (score, tier, position, price, size)


def _normalize_share(url, target, code=''):
    """分享链接归一化对齐本体契约：光鸭裸链接+password 字段
    （本体拼 code=），链接已有 pwd/code/password 提取并剥离；
    115 保持 password 参数、123 保持 pwd 参数。返回 (url, code)。"""
    import urllib.parse
    url = str(url or '').strip()
    code = str(code or '').strip()
    target = str(target or '').strip().lower()
    if target == '光鸭':
        target = 'guangya'
    if '://' not in url or target not in ('115', '123', 'guangya'):
        return url, code
    parts = urllib.parse.urlsplit(url)
    qs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if target == 'guangya':
        found = next((v for k, v in qs
                      if k in ('code', 'pwd', 'password') and v), '')
        code = found or code
        qs = [(k, v) for k, v in qs
              if k not in ('code', 'pwd', 'password')]
        return (urllib.parse.urlunsplit(parts._replace(
            query=urllib.parse.urlencode(qs))), code)
    key = 'pwd' if target == '123' else 'password'
    found = next((v for k, v in qs if k == key and v), '')
    code = found or code
    if code and not found:
        qs = [(k, v) for k, v in qs if k != key] + [(key, code)]
        url = urllib.parse.urlunsplit(parts._replace(
            query=urllib.parse.urlencode(qs)))
    return url, code


def _unlock_url_code(raw_url, code=''):
    """解锁返回解析：首行链接，提取码优先 access_code 字段，
    缺失时从后续行「提取码: xxxx」兜底，避免第二行提取码丢失。"""
    text = str(raw_url or '').strip()
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    url = lines[0] if lines else ''
    code = str(code or '').strip()
    if not code and len(lines) > 1:
        m = re.search(r'(?:提取码|access_code|password|code)'
                      r'\s*[:：]?\s*([A-Za-z0-9]{4,})',
                      ' '.join(lines[1:]), re.I)
        if m:
            code = m.group(1)
    return url, code


def _offline_on(params):
    return _source_enabled(params, 'offline_enabled', False)


def _offline_target_ok(url, target):
    """离线目标支持：磁力 115/123/光鸭，ED2K 仅 115/光鸭。"""
    low = str(url or '').strip().lower()
    if low.startswith('magnet:'):
        return target in ('115', '123', 'guangya')
    if low.startswith('ed2k:'):
        return target in ('115', 'guangya')
    return False


def _haven_offline_kind(row):
    """栖影离线条目类型：magnet/ed2k，认不出返回空。
    本体归一化会剥 resource_type/pan_type，备注「ED2K离线到115」
    「磁力离线到115」是主要判据，字段在时优先。"""
    row = row if isinstance(row, dict) else {}
    for k in ('resource_type', 'pan_type', 'link_type', 'provider'):
        v = str(row.get(k) or '').strip().lower()
        if v in ('magnet', 'ed2k'):
            return v
    remark = str(row.get('remark') or '')
    if '离线到' in remark:
        low = remark.lower()
        if 'ed2k' in low:
            return 'ed2k'
        if '磁力' in remark or 'magnet' in low:
            return 'magnet'
    return ''


def _haven_offline_row(row):
    row = row if isinstance(row, dict) else {}
    return bool(_haven_offline_kind(row)) or '离线到' in (row.get('remark') or '')


def _haven_offline_target_ok(row, target):
    """栖影离线可进目标：磁力 115/123/光鸭、ED2K 115/光鸭
    （本体 preview 实测 supported_targets）；类型认不出时只放
    115/光鸭，123 不赌（可能是 ED2K），解锁后按真实链接校验。"""
    kind = _haven_offline_kind(row)
    if kind == 'magnet':
        return target in ('115', '123', 'guangya')
    if kind == 'ed2k':
        return target in ('115', 'guangya')
    return target in ('115', 'guangya')


def _url_ledger_key(sid, target, url):
    """盘搜/聚影账本键：订阅+目标网盘+链接分别记账，
    同一磁力切网盘/换订阅不误判已转存。"""
    return '%s|%s|%s' % (sid, target, url)


def _normalize_url_ledger(ledger):
    """旧账本只按链接记账：带订阅/网盘的按原 target 迁移到
    复合键；归属不明的保留原键，查询时保守防重复。"""
    out = {}
    for key, ent in (ledger or {}).items():
        if not isinstance(ent, dict):
            out[key] = ent
            continue
        sid, target = ent.get('subscription_id'), ent.get('target')
        if sid in (None, '') or not target:
            out.setdefault(key, ent)
            continue
        prefix = '%s|%s|' % (sid, target)
        new_key = key if str(key).startswith(prefix) \
            else prefix + str(key)
        old = out.get(new_key)
        if not isinstance(old, dict) or ent.get('transferred'):
            out[new_key] = ent
    return out


def _url_ledger_transferred(ledger, sid, target, url):
    ent = (ledger or {}).get(_url_ledger_key(sid, target, url))
    if isinstance(ent, dict) and ent.get('transferred'):
        return True
    # 旧记录兜底：网盘/订阅对得上（或不明）才算已转，
    # 已转 115 的链接切到 123 不再被误跳。
    ent = (ledger or {}).get(url)
    if not isinstance(ent, dict) or not ent.get('transferred'):
        return False
    old_target, old_sid = ent.get('target'), ent.get('subscription_id')
    return (not old_target or str(old_target) == str(target)) and \
        (old_sid in (None, '') or str(old_sid) == str(sid))


def _is_offline_row(row):
    row = row if isinstance(row, dict) else {}
    url = str(row.get('share_url') or row.get('url') or row.get('link') or '').strip().lower()
    return (url.startswith(('magnet:', 'ed2k:'))
            or str(row.get('link_type') or '').lower() == 'offline'
            or str(row.get('provider') or '').strip().lower() in ('magnet', 'ed2k')
            or str(row.get('resource_type') or '').strip().lower() in ('magnet', 'ed2k')
            or '离线到' in (row.get('remark') or ''))


def _progress_path(context):
    return Path((context or {}).get('data_dir') or '.') \
        / 'chase_progress.json'


def _load_progress(context):
    """本地进度账本 {(订阅,网盘,季): 已有集}：候选历史只读最近
    200 条，已转记录掉出窗口后靠它防重复转存。"""
    import json
    try:
        doc = json.loads(_progress_path(context).read_text(
            encoding='utf-8'))
    except Exception:
        return {}
    out = {}
    if isinstance(doc, dict):
        for key, ep in doc.items():
            parts = str(key).split('|')
            if len(parts) != 3:
                continue
            try:
                sid = int(parts[0])
            except ValueError:
                sid = parts[0]
            season = _season_key(parts[2]) if parts[2] else None
            ep = _ep_int(ep)
            # 存量哨兵 999 不是真集数：不进进度，改由完结标记承接
            if ep and ep != COMPLETE_UNKNOWN_EP:
                out[(sid, parts[1], season)] = ep
    return out


def _save_progress(context, progress):
    import json
    doc = {'%s|%s|%s' % (sid, target, '' if season is None else season): ep
           for (sid, target, season), ep in (progress or {}).items()
           if ep and ep != COMPLETE_UNKNOWN_EP}
    path = _progress_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_json_locked(path, doc)


def _complete_path(context):
    return Path((context or {}).get('data_dir') or '.') \
        / 'chase_complete.json'


def _parse_ledger_key(key):
    parts = str(key).split('|')
    if len(parts) != 3:
        return None
    try:
        sid = int(parts[0])
    except ValueError:
        sid = parts[0]
    season = _season_key(parts[2]) if parts[2] else None
    return (sid, parts[1], season)


def _load_complete(context):
    """完结标记账本 {(订阅,网盘,季): 已知终点集或None}：全集包
    转过一次就记标记防重复转整包，不占已有集数；存量进度里的
    哨兵 999 在此迁移成集数未知标记。"""
    import json
    out = {}
    try:
        doc = json.loads(_complete_path(context).read_text(
            encoding='utf-8'))
    except Exception:
        doc = {}
    if isinstance(doc, dict):
        for key, ep in doc.items():
            k = _parse_ledger_key(key)
            if k:
                ep = _ep_int(ep)
                out[k] = ep if ep and ep != COMPLETE_UNKNOWN_EP else None
    try:
        raw = json.loads(_progress_path(context).read_text(
            encoding='utf-8'))
    except Exception:
        raw = {}
    if isinstance(raw, dict):
        for key, ep in raw.items():
            if _ep_int(ep) == COMPLETE_UNKNOWN_EP:
                k = _parse_ledger_key(key)
                if k and k not in out:
                    out[k] = None
    return out


def _save_complete(context, complete):
    import json
    doc = {'%s|%s|%s' % (sid, target, '' if season is None else season): ep
           for (sid, target, season), ep in (complete or {}).items()}
    path = _complete_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_json_locked(path, doc)


def _mark_complete(complete, key, ep):
    """记完结标记；已知终点优先于集数未知，返回是否变化。"""
    ep = ep if ep and ep != COMPLETE_UNKNOWN_EP else None
    if key in complete and (complete[key] or 0) >= (ep or 0):
        return False
    complete[key] = ep
    return True

# ---------- 已转集数集合/缺口（v1.10.23） ----------
# 进度只记终点会漏集：转了 27-28 后 25-26 终点更低被跳过，
# 缺口永远补不回。改记已转集数集合，候选覆盖缺口即使终点
# 低于已有也允许转，排序补缺口优先于追新。

def _episodes_path(context):
    return Path((context or {}).get('data_dir') or '.') \
        / 'chase_episodes.json'


def _load_episodes(context):
    """{(订阅,网盘,季): {'eps':set,'floor':int,'baseline':bool}}

    floor 以下集数视为存量已假设拥有、不算缺口（旧账本只有
    终点、集数集合不全时防把已拥有的低集误判缺口重复花分）；
    baseline 表示集合由明确区间从第1集起记，缺口可信。"""
    import json
    out = {}
    try:
        doc = json.loads(_episodes_path(context).read_text(
            encoding='utf-8'))
    except Exception:
        doc = {}
    if isinstance(doc, dict):
        for key, ent in doc.items():
            k = _parse_ledger_key(key)
            if not k or not isinstance(ent, dict):
                continue
            eps = {v for v in (_ep_int(x) for x in
                               ent.get('eps') or [])
                   if v and v != COMPLETE_UNKNOWN_EP}
            pending = {}
            if isinstance(ent.get('pending'), dict):
                for pk, pv in ent['pending'].items():
                    pe = _ep_int(pk)
                    try:
                        pt = float(pv)
                    except (TypeError, ValueError):
                        pt = 0
                    if pe and pt:
                        pending[pe] = pt
            out[k] = {'eps': eps,
                      'floor': _ep_int(ent.get('floor')) or 0,
                      'baseline': bool(ent.get('baseline')),
                      'pending': pending}
    return out


def _save_episodes(context, episodes):
    doc = {'%s|%s|%s' % (sid, target, '' if season is None else season):
           {'eps': sorted(ent.get('eps') or []),
            'floor': ent.get('floor') or 0,
            'baseline': bool(ent.get('baseline')),
            'pending': {str(k): v for k, v in
                        (ent.get('pending') or {}).items()}}
           for (sid, target, season), ent in (episodes or {}).items()
           if ent.get('eps') or ent.get('floor')
           or ent.get('pending')}
    path = _episodes_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_json_locked(path, doc)


def _missing_from_text(text):
    """备注明说缺的集：缺15/缺第15集/缺15、16集。"""
    out = set()
    for m in re.finditer(r'缺\s*第?\s*(\d{1,4}(?:\s*[、,，]\s*\d{1,4})*)\s*集?',
                         text or ''):
        out |= {int(x) for x in re.findall(r'\d+', m.group(1))}
    return {x for x in out if 0 < x < COMPLETE_UNKNOWN_EP}


def _parse_episode_text(text):
    """备注/标题里的明确集数区间集合（只用于缺口记账，不替代
    本体结构化终点）：第1-14、16-24集 / E25-26 / S01E15 /
    第15集 / 25、26集。明说缺的集不算拥有。解析不到返回空，
    调用方保守只记结构化明确集数，绝不把终点扩成 1..终点。"""
    text = text or ''
    missing = _missing_from_text(text)
    # 去掉「缺15」片段，防把缺集解析成拥有
    text = re.sub(r'缺\s*第?\s*\d{1,4}(?:\s*[、,，]\s*\d{1,4})*\s*集?',
                  ' ', text)
    out = set()
    # S01E15 / E25-26 / E25-E26
    for m in re.finditer(r'[Ee](\d{1,4})\s*[-~～]\s*[Ee]?(\d{1,4})',
                         text):
        a, b = int(m.group(1)), int(m.group(2))
        if 0 < a <= b < COMPLETE_UNKNOWN_EP and b - a <= 2000:
            out |= set(range(a, b + 1))
    for m in re.finditer(r'[Ss]\d{1,3}[Ee](\d{1,4})', text):
        out.add(int(m.group(1)))
    # 第1-14、16-24集 / 1-14、16-24集 / 第25-26集
    for m in re.finditer(
            r'(?:第\s*)?(\d{1,4}\s*[-~～]\s*\d{1,4}'
            r'(?:\s*[、,，]\s*\d{1,4}\s*[-~～]\s*\d{1,4})*)\s*集',
            text):
        for a, b in re.findall(r'(\d{1,4})\s*[-~～]\s*(\d{1,4})',
                               m.group(1)):
            a, b = int(a), int(b)
            if 0 < a <= b < COMPLETE_UNKNOWN_EP and b - a <= 2000:
                out |= set(range(a, b + 1))
    # 25、26集 / 第25和26集
    for m in re.finditer(
            r'(?:第\s*)?(\d{1,4}(?:\s*[、,，和]\s*\d{1,4})+)\s*集',
            text):
        out |= {int(x) for x in re.findall(r'\d+', m.group(1))}
    # 第15集（单集；更至28集/更新到18集只记该集，不扩区间）
    for m in re.finditer(r'第\s*(\d{1,4})\s*集', text):
        out.add(int(m.group(1)))
    return {x for x in out
            if 0 < x < COMPLETE_UNKNOWN_EP} - missing


def _candidate_episodes(info, text=''):
    """候选实际覆盖集数集合：本体 sibling 集数优先，其次备注
    明确区间，再次结构化起止区间；只知终点时保守只记终点一集
    （栖影「1-14、16-24」本体只给终点24，靠备注区间记，
    不把 15 误记已有；备注也解析不到就不扩区间）。"""
    info = info or {}
    if _is_complete_unknown(info):
        return set()
    sib = {v for v in (_ep_int(x) for x in info.get('siblings') or [])
           if v and v != COMPLETE_UNKNOWN_EP}
    if sib:
        return sib - _missing_from_text(text)
    parsed = _parse_episode_text(text)
    end = _known_end(info)
    if parsed:
        # 备注区间与结构化终点明显矛盾（解析到年份等）时不信
        if end and max(parsed) > end + 2:
            parsed = {x for x in parsed if x <= end}
        if parsed:
            return parsed
    start = info.get('start')
    if start and end and start <= end and end - start <= 2000:
        return set(range(start, end + 1)) - _missing_from_text(text)
    return {end} if end else set()


def _effective_episodes(episodes, sid, target, season):
    """跨桶已转集数：S01 与季未知互看（同 _effective_have 口径），
    S02+ 只看本季。返回 (eps, floor, baseline)。"""
    season = _season_key(season)
    keys = [_have_key(sid, target, season)]
    if season in (1, None):
        keys += [_have_key(sid, target, None),
                 _have_key(sid, target, 1)]
    eps, floors, baseline = set(), [], False
    for k in dict.fromkeys(keys):
        ent = (episodes or {}).get(k) or {}
        eps |= set(ent.get('eps') or [])
        if ent.get('floor'):
            floors.append(ent['floor'])
        baseline = baseline or bool(ent.get('baseline'))
    if baseline or 1 in eps:
        return eps, 0, True
    return eps, (min(floors) if floors else 0), False


def _gap_eps(episodes, sid, target, season, have_end):
    """已知缺口：floor 以上、已有终点以下、集合里没有的集。
    集合为空且无 baseline 时缺口未知，返回空（走旧终点逻辑，
    防存量只有终点时把整段误判缺口重复花分）。"""
    eps, floor, baseline = _effective_episodes(
        episodes, sid, target, season)
    if not eps and not baseline:
        return set()
    top = max([have_end or 0] + list(eps))
    return {x for x in range(floor + 1, top + 1) if x not in eps}


def _waiting_eps(episodes, sid, target, season, now=None):
    """等待落地集：已记账转存、库存未认到、转存时间在宽限窗
    内。跨桶口径同 _effective_episodes。"""
    import time as _time
    now = _time.time() if now is None else now
    season = _season_key(season)
    keys = [_have_key(sid, target, season)]
    if season in (1, None):
        keys += [_have_key(sid, target, None),
                 _have_key(sid, target, 1)]
    out = set()
    for k in dict.fromkeys(keys):
        ent = (episodes or {}).get(k) or {}
        for ep, ts in (ent.get('pending') or {}).items():
            if ep in (ent.get('eps') or set()) and \
                    now - float(ts) <= LANDING_GRACE_SECONDS:
                out.add(ep)
    return out


def _record_episodes(context, episodes, key, cand_eps,
                     stock_floor=0, transferred_at=None,
                     landed=False, persist=True):
    """转存成功记集数集合。首次记账且非从第1集起的明确区间：
    floor 设为已有终点（stock_floor）或最小集-1，其下不算缺口；
    含第1集的明确区间 baseline=True，区间内缺口可信。"""
    cand_eps = {x for x in (cand_eps or set())
                if x and x != COMPLETE_UNKNOWN_EP}
    if not cand_eps:
        return False
    ent = episodes.get(key)
    if ent is None:
        baseline = 1 in cand_eps
        ent = {'eps': set(), 'baseline': baseline, 'pending': {},
               'floor': 0 if baseline else max(
                   stock_floor or 0, min(cand_eps) - 1)}
        episodes[key] = ent
    ent.setdefault('pending', {})
    before = (set(ent['eps']), ent.get('floor'), ent.get('baseline'),
              dict(ent['pending']))
    ent['eps'] |= cand_eps
    if landed:
        # 库存认到即落地，销等待状态
        for x in cand_eps:
            ent['pending'].pop(x, None)
    elif transferred_at:
        # 转存成功记账带时间戳：库存未认到前是「等待落地」，
        # 宽限内不撤销、不挂缺口、不重复转同集同画质
        for x in cand_eps:
            ent['pending'][x] = max(
                float(transferred_at), ent['pending'].get(x, 0))
    if 1 in ent['eps']:
        ent['baseline'] = True
        ent['floor'] = 0
    changed = before != (set(ent['eps']), ent.get('floor'),
                         ent.get('baseline'), dict(ent['pending']))
    if changed and persist:
        try:
            _save_episodes(context, episodes)
        except Exception:
            pass
    return changed


def _classify_episode(info, text, episodes, sid, target, have_end,
                      qual, old_qual, has_complete, ep_quality=None):
    """候选分类：gap 补缺口 / new 追新 / wash 洗版 / skip。
    覆盖缺口即使终点低于已有也转；同集无更好画质不洗。
    洗版按集判：候选覆盖的任一集画质优于该集画质账本即洗，
    不只看终点集==当前进度（如进度已涨到34，E33 单集 4K
    仍洗掉 1080p 的 E33）；账本没记的集不猜、不洗。"""
    cand_eps = _candidate_episodes(info, text)
    gaps = _gap_eps(episodes, sid, target, info.get('season'),
                    have_end)
    if _is_complete_unknown(info):
        if gaps and not has_complete:
            return 'gap', cand_eps, gaps
        if not has_complete and not have_end:
            return 'new', cand_eps, gaps
        if _quality_better(qual, old_qual):
            return 'wash', cand_eps, gaps
        return 'skip', cand_eps, gaps
    e = _known_end(info)
    if not e:
        return 'skip', cand_eps, gaps
    if cand_eps & gaps:
        return 'gap', cand_eps, gaps
    if e > (have_end or 0):
        return 'new', cand_eps, gaps
    if ep_quality:
        for x in cand_eps:
            prev = ep_quality.get(x)
            if prev is not None and _quality_better(qual, prev):
                return 'wash', cand_eps, gaps
        if cand_eps and all(x in ep_quality for x in cand_eps):
            # 按集账覆盖候选全部集数：以按集判定为准，不再
            # 回退顶层基准。候选差于已转最好版本、只优于最旧
            # 版本时必须 skip，防逐个往下洗花分。
            return 'skip', cand_eps, gaps
    if e == (have_end or 0) and _quality_better(qual, old_qual):
        return 'wash', cand_eps, gaps
    return 'skip', cand_eps, gaps


# ---------- 跨季合包多季分段（v1.10.26） ----------
# 本体结构化集数只有单季字段，跨季合包（S01全+S02更新到E07、
# 全2季、全剧S01-S09）会被标成单季甚至错季。标题/备注分段
# 解析兜底：任一分段有新集/缺口整包转一次，各分段分别记账，
# 停止按分段走，跨季「全集」字样不误停新季。

_CN_NUM = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
           '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}


def _cn_num(text):
    text = str(text or '').strip()
    if text.isdigit():
        return int(text)
    if text in _CN_NUM:
        return _CN_NUM[text]
    if text.startswith('十') and len(text) == 2:
        return 10 + _CN_NUM.get(text[1], 0)
    if text.endswith('十') and len(text) == 2:
        return _CN_NUM.get(text[0], 0) * 10
    return None


def _seg(season, start, end, complete=False, explicit=False):
    return {'season': _season_key(season), 'start': start,
            'end': end, 'is_complete': bool(complete),
            'explicit': bool(explicit), 'siblings': []}


def _parse_season_segments(text):
    """标题/备注多季分段：[{season,start,end,is_complete,explicit}]

    认的真实写法：全剧 S01-S09 / 全2季 / S01全 S02更新到E07 /
    S02E01-E10 全10集 / 第1季已完结 / 第二季·全 / S01全 /
    S02全 / S02E01-E05 / S02更新到E07。解析不到返回 []，
    调用方走本体结构化单季。explicit=该分段自带全/完结字样，
    停止判定只认分段自己的 explicit，不借整包文案。"""
    text = str(text or '')
    if not text:
        return []
    found = {}

    def add(seg):
        season = seg['season']
        old = found.get(season)
        if old is None:
            found[season] = seg
            return
        # 同季多写法合并：已知终点优先、起点取小、完结/明确取或
        if old['end'] == COMPLETE_UNKNOWN_EP \
                and seg['end'] != COMPLETE_UNKNOWN_EP:
            old['end'] = seg['end']
        elif seg['end'] != COMPLETE_UNKNOWN_EP:
            old['end'] = max(old['end'] or 0, seg['end'] or 0)
        starts = [x for x in (old['start'], seg['start']) if x]
        old['start'] = min(starts) if starts else None
        old['is_complete'] = old['is_complete'] or seg['is_complete']
        old['explicit'] = old['explicit'] or seg['explicit']

    work = text
    # 全剧 S01-S09 / S01~S09：每季全集（集数未知）
    for m in re.finditer(r'[Ss](\d{1,3})\s*[-~～]\s*[Ss](\d{1,3})',
                         work):
        a, b = int(m.group(1)), int(m.group(2))
        if 0 < a <= b <= 99:
            for season in range(a, b + 1):
                add(_seg(season, 1, COMPLETE_UNKNOWN_EP,
                         complete=True, explicit=True))
    work = re.sub(r'[Ss]\d{1,3}\s*[-~～]\s*[Ss]\d{1,3}', ' ', work)
    # 全2季 / 全二季：第1..N季全集
    for m in re.finditer(r'全\s*(\d{1,2}|[一二两三四五六七八九十]{1,3})'
                         r'\s*季', work):
        n = _cn_num(m.group(1))
        if n and 0 < n <= 99:
            for season in range(1, n + 1):
                add(_seg(season, 1, COMPLETE_UNKNOWN_EP,
                         complete=True, explicit=True))
    work = re.sub(r'全\s*(?:\d{1,2}|[一二两三四五六七八九十]{1,3})'
                  r'\s*季', ' ', work)
    # S02E01-E10（可带 全10集）/ S02E01-10
    for m in re.finditer(
            r'[Ss](\d{1,3})\s*[Ee](\d{1,4})\s*[-~～]\s*[Ee]?(\d{1,4})'
            r'(\s*全\s*(\d{1,4})\s*集)?', work):
        season, a, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (0 < a <= b < COMPLETE_UNKNOWN_EP):
            continue
        total = int(m.group(5)) if m.group(5) else None
        complete = bool(total and a == 1
                        and (total == b or total == b - a + 1))
        add(_seg(season, a, b, complete=complete,
                 explicit=complete))
    work = re.sub(r'[Ss]\d{1,3}\s*[Ee]\d{1,4}\s*[-~～]\s*[Ee]?\d{1,4}'
                  r'(\s*全\s*\d{1,4}\s*集)?', ' ', work)
    # S02更新到E07 / S02更新至第7集 / S02更至E07
    for m in re.finditer(
            r'[Ss](\d{1,3})\s*(?:更新到|更新至|更至|更新|到)\s*'
            r'(?:[Ee]|第)?\s*(\d{1,4})\s*集?', work):
        season, b = int(m.group(1)), int(m.group(2))
        if 0 < b < COMPLETE_UNKNOWN_EP:
            add(_seg(season, 1, b))
    # 第1季已完结 / 第二季·全 / 第2季全集
    for m in re.finditer(
            r'第\s*(\d{1,3}|[一二两三四五六七八九十]{1,3})\s*季'
            r'\s*[·・]?\s*(已完结|完结|全集|全)', work):
        season = _cn_num(m.group(1))
        if season:
            add(_seg(season, 1, COMPLETE_UNKNOWN_EP,
                     complete=True, explicit=True))
    # S01全 / [S02全]（全后不跟数字/季，防「全2季」重复）
    for m in re.finditer(r'[Ss](\d{1,3})\s*全(?![\d季])', work):
        add(_seg(int(m.group(1)), 1, COMPLETE_UNKNOWN_EP,
                 complete=True, explicit=True))
    # S02E01 单集分段（与其它分段并存时才有意义，合并时处理）
    for m in re.finditer(r'[Ss](\d{1,3})\s*[Ee](\d{1,4})', work):
        season, ep = int(m.group(1)), int(m.group(2))
        if season not in found and 0 < ep < COMPLETE_UNKNOWN_EP:
            add(_seg(season, ep, ep))
    # 「全10集」写在区间前面也认：分段起点1、终点=全集数
    for m in re.finditer(r'全\s*(\d{1,4})\s*集', text):
        total = int(m.group(1))
        for seg in found.values():
            if seg['start'] == 1 and seg['end'] == total:
                seg['is_complete'] = True
                seg['explicit'] = True
    if not found and re.search(r'全剧|全集|已完结', text):
        # 无季号全集包：季未知分段，整停与否由 TMDB 把关
        return [_seg(None, 1, COMPLETE_UNKNOWN_EP,
                     complete=True, explicit=True)]
    return [found[k] for k in sorted(
        found, key=lambda x: (x is None, x or 0))]


def _merge_segments(info, text):
    """结构化 info + 文本分段合并：分段纠正主季为最新分段，
    结构化已知终点填进对应分段（S01全+本体 end30 不丢集数）；
    单分段可继承本体 is_complete，多分段不继承（防跨季包
    「全集」误停新季）。无分段原样返回。"""
    info = dict(info or {})
    segs = _parse_season_segments(text)
    if not segs:
        info.setdefault('segments', [])
        return info
    known = _known_end(info)
    primary_season = max(segs, key=lambda x: (
        -1 if x['season'] is None else x['season']))['season']
    for seg in segs:
        if seg['season'] is not None \
                and seg['season'] == _season_key(info.get('season')):
            # 多分段只给最新分段填结构化终点：跨季包本体终点
            # 属于最新季（如 S01全+S02到E07 本体标 S01E07，
            # 7 是 S02 的，不能记到 S01）
            if seg['end'] == COMPLETE_UNKNOWN_EP and known \
                    and (len(segs) == 1
                         or seg['season'] == primary_season):
                seg['end'] = known
                seg['start'] = info.get('start') or seg['start'] or 1
            if len(segs) == 1 and info.get('is_complete'):
                seg['is_complete'] = True
    # 单分段且与结构化季号冲突、结构化集数明确：信结构化，
    # 文本多半在提别的季（如备注对比上一季全集）
    if len(segs) == 1 and known and info.get('season') is not None \
            and segs[0]['season'] is not None \
            and segs[0]['season'] != _season_key(info.get('season')):
        info.setdefault('segments', [])
        return info
    primary = max(segs, key=lambda x: (
        -1 if x['season'] is None else x['season'], x['end'] or 0))
    info.update({'season': primary['season'],
                 'start': primary['start'], 'end': primary['end'],
                 'is_complete': primary['is_complete'],
                 'segments': segs})
    return info


def _segments_of(info, text=''):
    """候选分段列表：info 已带 segments 用它，否则文本解析，
    再否则结构化单季一段。"""
    info = info or {}
    segs = info.get('segments')
    if segs:
        return segs
    segs = _parse_season_segments(text)
    if segs:
        return _merge_segments(info, text).get('segments') or segs
    if info.get('end'):
        return [_seg(info.get('season'), info.get('start'),
                     info['end'], complete=info.get('is_complete'))]
    return []


def _flatten_eps(cand_by_season):
    out = set()
    if isinstance(cand_by_season, dict):
        for eps in cand_by_season.values():
            out |= set(eps or [])
    elif cand_by_season:
        out |= set(cand_by_season)
    return out


def _ledger_eps_by_season(ent):
    """账本条目集数按季：episodes_by_season 优先，其次
    segments 区间，旧账本退回单季 episodes。"""
    ent = ent or {}
    raw = ent.get('episodes_by_season')
    if isinstance(raw, dict) and raw:
        return {_season_key(k) if k else None:
                {v for v in (_ep_int(x) for x in v or [])
                 if v and v != COMPLETE_UNKNOWN_EP}
                for k, v in raw.items()}
    segs = ent.get('segments') or []
    if segs:
        out = {}
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            end = _ep_int(seg.get('end')) or 0
            start = _ep_int(seg.get('start')) or end
            out[_season_key(seg.get('season'))] = (
                set(range(start, end + 1))
                if end and end != COMPLETE_UNKNOWN_EP else set())
        if out:
            return out
    eps = {v for v in (_ep_int(x) for x in ent.get('episodes') or [])
           if v and v != COMPLETE_UNKNOWN_EP}
    return {_season_key(ent.get('season')): eps}


def _classify_segments(info, text, episodes, sid, target, have,
                       qual, quality, complete, stopped=None,
                       auto_stop=False, sub=None):
    """逐分段分类：任一分段补缺口/追新/洗版整包就转一次。
    返回 (kind, {季: 覆盖集数}, 缺口集数并集)；已停止/季不符
    分段跳过不挡其它分段（S01 已停、S02 新集照常追）。"""
    segs = _segments_of(info, text)
    if not segs:
        return 'skip', {}, set()
    kinds, cand_by_season, gaps_all = [], {}, set()
    for seg in segs:
        season = seg['season']
        if sub is not None and _season_mismatch(sub, season):
            continue
        if auto_stop and stopped is not None \
                and _season_stopped(stopped, sid, season):
            continue
        seg_info = {'season': season, 'start': seg['start'],
                    'end': seg['end'],
                    'is_complete': seg['is_complete'],
                    'siblings': (info.get('siblings')
                                 if len(segs) == 1 else [])}
        kind, cand_eps, gaps = _classify_episode(
            seg_info, text if len(segs) == 1 else '', episodes,
            sid, target,
            _classify_have(have, sid, target, season, seg['end']),
            qual, _effective_quality(quality, sid, target, season),
            _has_complete(complete, sid, target, season),
            ep_quality=_effective_episode_quality(
                quality, sid, target, season))
        kinds.append(kind)
        cand_by_season[season] = cand_eps
        gaps_all |= gaps
    if not kinds:
        return 'skip', {}, set()
    for want in ('gap', 'new', 'wash'):
        if want in kinds:
            return want, cand_by_season, gaps_all
    return 'skip', cand_by_season, gaps_all


def _all_segments_blocked(info, text, sub, stopped, auto_stop):
    """全部分段都季不符/已停止才整包跳过；有一段能追就放行。"""
    segs = _segments_of(info, text)
    if not segs:
        return False
    for seg in segs:
        if sub is not None and _season_mismatch(sub, seg['season']):
            continue
        if auto_stop and _season_stopped(
                stopped, (sub or {}).get('id'), seg['season']):
            continue
        return False
    return True


def _record_segments(context, episodes, have, progress, complete,
                     quality, sid, target, info, text,
                     cand_by_season, qual=None, source='',
                     transferred_at=None, persist=True):
    """转存成功逐分段记账：进度/集数集合/完结标记/画质基准
    各季分开，跨季合包 S01、S02 都记，不串账。"""
    segs = _segments_of(info, text)
    if isinstance(cand_by_season, (set, list)):
        cand_by_season = {info.get('season'): set(cand_by_season)}
    cand_by_season = cand_by_season or {}
    progress_dirty = complete_dirty = False
    for seg in segs:
        season = seg['season']
        key = _have_key(sid, target, season)
        before = _effective_have(have, sid, target, season)
        known = 0 if seg['end'] == COMPLETE_UNKNOWN_EP \
            else (seg['end'] or 0)
        if seg['is_complete']:
            if _mark_complete(complete, key, known or None):
                complete_dirty = True
        if known > have.get(key, 0):
            have[key] = known
            progress[key] = known
            progress_dirty = True
        _record_episodes(
            context, episodes, key,
            cand_by_season.get(season) or set(),
            stock_floor=before, transferred_at=transferred_at, persist=persist)
        if persist and qual and (qual.get('res') or qual.get('tag')
                     or qual.get('size') or info.get('movie')):
            _record_quality(
                context, quality, key,
                (_effective_have(have, sid, target, season)
                 or complete.get(key) or 0)
                if seg['end'] == COMPLETE_UNKNOWN_EP else known,
                qual, source,
                seg['end'] == COMPLETE_UNKNOWN_EP,
                eps=cand_by_season.get(season) or set())
    if persist and progress_dirty:
        try:
            _save_progress(context, progress)
        except Exception:
            pass
    if persist and complete_dirty:
        try:
            _save_complete(context, complete)
        except Exception:
            pass
    return progress_dirty, complete_dirty


def _segment_strict(seg, info, text, sub, single):
    """分段完结从严：分段自带全/完结 explicit，或单分段走
    原 _strict_complete；分段包起点>1 不算完结。"""
    if not seg.get('is_complete'):
        return False
    if seg.get('start') and seg['start'] > 1:
        return False
    if sub is not None and _season_mismatch(sub, seg['season']):
        return False
    if seg.get('explicit'):
        return True
    return bool(single and _strict_complete(info, text, sub))


def _stop_segments(context, stopped, sid, sub, info, text,
                   episodes, target, have, fetch=None,
                   auto_stop=True, persist=True):
    """转存成功逐分段记停止：该季真全集才停该季，跨季包
    全集字样不误停新季；季未知全集整停先过 TMDB 把关——
    多季未完结不整停（TMDB 明确多季未完结才拦，读不到保持原行为；
    无 fetch 的旧调用保持原行为）。缺口未补齐不停止。"""
    if not auto_stop:
        return False
    segs = _segments_of(info, text)
    want = _season_key(((sub or {}).get('metadata') or {})
                       .get('season'))
    changed = False
    for seg in segs:
        if not _segment_strict(seg, info, text, sub, len(segs) == 1):
            continue
        season = seg['season']
        known = 0 if seg['end'] == COMPLETE_UNKNOWN_EP \
            else (seg['end'] or 0)
        if episodes is not None and _gap_eps(
                episodes, sid, target, season,
                max(_effective_have(have or {}, sid, target, season),
                    known)):
            continue
        # 等待落地暂缓判停：全集包刚转存、库存还没认到时先停，
        # 超宽限未落地就成了已停止的缺集剧，再也补不回来。
        # 防重账本保留，落地销等待后下一轮派生再停。
        if episodes is not None and _waiting_blocks_stop(
                context, episodes, sid, target, season,
                known or None):
            continue
        # 多目标盘齐套才整停（不按盘独立停，账本结构不变）：
        # 一个盘全集、另一启用盘还缺集时不记停止，继续追缺的盘；
        # 卡片逐盘徽章会显示哪盘全集、哪盘还缺。无法证明其他盘
        # 齐套（无集数账本/终点未知且集数集合对不上）也不整停。
        _enabled = [r['target_provider'] for r in _rules_of(sub)] \
            if sub else [target]
        if len(_enabled) > 1:
            _all_done = True
            for _other in _enabled:
                if _other == target:
                    continue
                if episodes is None:
                    _all_done = False
                    break
                if _waiting_blocks_stop(context, episodes, sid,
                                        _other, season,
                                        known or None):
                    _all_done = False
                    break
                _oeps, _ofloor, _obase = _effective_episodes(
                    episodes, sid, _other, season)
                if known:
                    if set(range(1, known + 1)) <= _oeps:
                        continue
                    _ohave = _effective_have(
                        have or {}, sid, _other, season)
                    if _ohave >= known and (_oeps or _obase) and not \
                            _gap_eps(episodes, sid, _other, season,
                                     max(_ohave, known)):
                        continue
                    _all_done = False
                    break
                _ceps, _cf, _cb = _effective_episodes(
                    episodes, sid, target, season)
                if not _ceps or not _ceps <= _oeps:
                    _all_done = False
                    break
            if not _all_done:
                continue
        if season is None and want:
            season = want  # 指定季订阅：停该季，不整停
        if fetch is not None and sub is not None:
            # 全集标记压不过 TMDB：带明确季号也把关。假全集包
            # （如标全集实际只到 E115、TMDB 该季共 125 集且
            # E116 已排期）不记停止；TMDB 读不到保持原行为，
            # 已 Ended 时 TMDB 集数可能多记，不拦真全集包。
            detail = _tmdb_detail(context, sub, fetch)
            total = _ep_int(detail.get('number_of_seasons')) or 0
            ended = str(detail.get('status') or '').strip(
            ).lower() in ('ended', 'canceled', 'cancelled')
            if season is None and total > 1 and not ended:
                continue
            if season is not None and not ended:
                count = _tmdb_season_counts(detail).get(season) or 0
                nxt = _next_episode(detail)
                if nxt and nxt.get('season') == season \
                        and nxt['air_date'] >= _today_cst():
                    continue
                if count and known and known < count:
                    continue
                if count and not known and episodes is not None \
                        and not _tmdb_covered(
                            episodes, sid, season, count,
                            _enabled, context=context):
                    continue
        if _mark_stopped(stopped, sid, season, known or None):
            changed = True
    if persist and changed:
        try:
            _save_stopped(context, stopped)
        except Exception:
            pass
    return changed



def _complete_auto_stop(params):
    """完结自动停止：默认开；只有明确关才继续追更洗版。"""
    value = (params or {}).get('complete_auto_stop', True)
    if value is None:
        return True
    return not (value is False or value == 0
                and not isinstance(value, bool)
                or (isinstance(value, str)
                    and value.strip().lower()
                    in ('false', '0', 'no', 'off', 'disabled')))


def _stopped_path(context):
    return Path((context or {}).get('data_dir') or '.') \
        / 'chase_stopped.json'


def _load_stopped(context):
    """完结停止账本 {(订阅,季或None): {ep,at}}：按季记完结，
    一季全集不误停整部；季未知全集/指定季全集才停整部。"""
    import json
    out = {}
    try:
        doc = json.loads(_stopped_path(context).read_text(
            encoding='utf-8'))
    except Exception:
        doc = {}
    if isinstance(doc, dict):
        for key, ent in doc.items():
            parts = str(key).split('|')
            if len(parts) != 2:
                continue
            try:
                sid = int(parts[0])
            except ValueError:
                sid = parts[0]
            season = _season_key(parts[1]) if parts[1] else None
            out[(sid, season)] = ent if isinstance(ent, dict) else {}
    return out


def _save_stopped(context, stopped):
    path = _stopped_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_json_locked(path, {
        '%s|%s' % (sid, '' if season is None else season): ent
        for (sid, season), ent in (stopped or {}).items()})


def _candidate_text(obj):
    obj = obj if isinstance(obj, dict) else {}
    parts = [str(obj.get(k) or '') for k in
             ('title', 'remark', 'name', 'source_text')]
    ep = obj.get('episode')
    if isinstance(ep, dict):
        parts.append(str(ep.get('source_text') or ''))
    return ' '.join(parts)


def _strict_complete(info, text='', sub=None):
    """完结判定从严，拿不准不停止：本体明确 is_complete、分段包
    （起点>1，如 27-30 集）不算、指定季不匹配不算；终点已知须
    起点为 1 或标题/备注明确全集/完结；终点未知须明确全集/
    已完结。只判候选本身，转存成功后调用方才记停止。"""
    if not info or not info.get('is_complete'):
        return False
    start = info.get('start')
    if start and start > 1:
        return False
    if sub is not None and _season_mismatch(sub, info.get('season')):
        return False
    explicit = bool(re.search(r'全集|已完结|完结|集全', text or ''))
    if _is_complete_unknown(info):
        return explicit
    end = _known_end(info)
    if not end:
        return False
    return start == 1 or explicit


def _mark_stopped(stopped, sid, season, ep=None):
    import time
    key = (sid, _season_key(season))
    if key in stopped:
        if ep and ep > (_ep_int((stopped[key] or {}).get('ep')) or 0):
            stopped[key] = {**(stopped[key] or {}), 'ep': ep}
            return True
        return False
    stopped[key] = {'ep': ep or None, 'at': int(time.time())}
    return True


def _stopped_seasons(stopped, sid):
    return {season for (s, season) in (stopped or {}) if s == sid}


def _stop_whole(sub, stopped):
    """整部停止：季未知全集，或订阅指定季已完结。全季订阅只
    一季完结不整停（按季跳过该季，继续查下一季）。"""
    seasons = _stopped_seasons(stopped, (sub or {}).get('id'))
    if None in seasons:
        return True
    want = _season_key(((sub or {}).get('metadata') or {}).get('season'))
    return bool(want and want in seasons)


def _season_stopped(stopped, sid, season):
    return _season_key(season) in _stopped_seasons(stopped, sid)


def _card_complete(comp_ep, sub, stopped, have_season, auto_stop=True):
    """卡片全集字样自动识别：包带完结标记，或已完结停止
    （含 TMDB 交叉验证停的，如九门包没标记）都显示全集，
    不靠包标记；完结自动停止关时只认包标记。"""
    if comp_ep is not False:
        return True
    if not auto_stop:
        return False
    if _stop_whole(sub, stopped):
        return True
    return have_season is not None and _season_stopped(
        stopped, (sub or {}).get('id'), have_season)


def _derive_stopped(context, subs_by_id, cands, stopped,
                    episodes=None, have=None, fetch=None, persist=True):
    """存量派生：已成功转存且从严判定完结的候选逐分段记停止。
    仅标全集未转/转失败/分段包都不记；已知缺口未补齐不算
    完结停止（补齐后下一轮派生再停）；季未知全集整停过
    TMDB 把关（多季未完结不整停）。返回是否变化并落盘。"""
    changed = False
    memo = (context or {}).get('_chase_details', {})
    for c in cands or []:
        if not isinstance(c, dict) or c.get('status') != 'transferred':
            continue
        sid = c.get('subscription_id')
        sub = (subs_by_id or {}).get(sid)
        if sub is None:
            continue
        cand = c.get('candidate') or {}
        info = _normalize_candidate(
            context, sub, _movie_info(_cand_episode(c), sub),
            fetch, memo)
        target = (cand.get('target_provider')
                  or c.get('target_provider')
                  or cand.get('provider') or c.get('provider')
                  or sub.get('target_provider') or '115')
        if not _identity_ok(sub, cand, c)[0] or _episode_issue(
                context, sub, info, target, fetch, memo):
            continue
        if _stop_segments(context, stopped, sid, sub, info,
                          _candidate_text(cand), episodes, target,
                          have or {}, fetch=fetch, persist=persist):
            changed = True
    return changed


def _tmdb_season_counts(detail):
    """TMDB 每季集数 {季: 集数}：seasons[].episode_count，
    第0季（特别篇）不算；兼容缓存里的 season_episode_counts。"""
    detail = detail if isinstance(detail, dict) else {}
    out = {}
    raw = detail.get('season_episode_counts')
    if isinstance(raw, dict):
        for k, v in raw.items():
            season, count = _ep_int(k, 999), _ep_int(v)
            if season and count:
                out[season] = count
    for ent in detail.get('seasons') or []:
        if not isinstance(ent, dict):
            continue
        season = _ep_int(ent.get('season_number', ent.get('seasonNumber')), 999)
        count = _ep_int(ent.get('episode_count', ent.get('episodeCount')))
        if season and count:
            out[season] = count
    return out


def _tmdb_total_counts(detail):
    """TMDB 总季数/每季集数/最后一季集数。读不到总季数返回
    (0, {}, 0)，调用方原样不归一。单季详情常只有总集数，
    用它兜底最后一季集数（护栏判定要用）。"""
    counts = _tmdb_season_counts(detail)
    total = _ep_int((detail or {}).get('number_of_seasons'), 999) \
        or (max(counts) if counts else 0)
    if total == 1 and not counts.get(1):
        eps = _ep_int((detail or {}).get('number_of_episodes'))
        if eps:
            counts = {1: eps}
    return total, counts, (counts.get(total) or 0) if total else 0


def _suspected_new_season(start, end, last):
    """疑似 TMDB 未收录真新季：集号重新计数才跳过归一。
    长篇国漫绝对集数包起始集高（S03E81-110、单集 S03E110
    起始即 110）或整包跨度大且终点高（S03E01-110），即使
    终点不超过 TMDB 单季总集数也不是新季重排，必须归一；
    只有起始集小、跨度小的 S03E01-10 这类才疑似真新季。"""
    end = _ep_int(end) or 0
    if not end or end == COMPLETE_UNKNOWN_EP:
        return False
    start = _ep_int(start) or end
    # TMDB 末季的集数可能滞后，低集号不能仅因超过末季集数就并季。
    if end <= 30:
        return True
    if last and end > last:
        return False
    if start > 30:
        return False
    if end - start >= 30 and end > 60:
        return False
    return True


def _range_season(season, start, end, total, last):
    if not total or not season or season <= total:
        return season
    return season if _suspected_new_season(start, end, last) else total


def _normalize_season_info(info, detail):
    """季号乱标归一化：候选季号超过 TMDB 总季数时归到最后一
    季，集号绝对保留（S03E110 -> S01E110，TMDB 只有 1 季）。
    护栏：集号重新计数疑似 TMDB 还没收录的真新季才跳过
    不归一（见 _suspected_new_season），绝对集数包照常归一；
    TMDB 读不到/总季数未知原样返回；真多季（季号不超总季数）
    与跨季包各分段逐段判，不受影响。归一后分段写回 info，
    后续分类/记账/文案都用归一季号，不再被标题文本季号带偏。"""
    info = dict(info or {})
    if info.get('movie'):
        return info
    total, _counts, last = _tmdb_total_counts(detail)
    if not total:
        return info
    segs = _segments_of(info)
    if not segs:
        return info
    merged, changed = {}, False
    for seg in segs:
        seg = dict(seg)
        season = _season_key(seg.get('season'))
        end = _ep_int(seg.get('end')) or 0
        mapped = _range_season(season, seg.get('start'), end, total, last)
        if mapped != season:
            seg['season'] = season = mapped
            changed = True
        old = merged.get(season)
        if old is None:
            merged[season] = seg
            continue
        starts = [x for x in (old.get('start'), seg.get('start')) if x]
        old['start'] = min(starts) if starts else None
        ends = [x for x in (old.get('end'), seg.get('end')) if x]
        known = [x for x in ends if x != COMPLETE_UNKNOWN_EP]
        old['end'] = max(known) if known else (
            COMPLETE_UNKNOWN_EP if ends else 0)
        old['is_complete'] = bool(old.get('is_complete')
                                  or seg.get('is_complete'))
        old['explicit'] = bool(old.get('explicit')
                               or seg.get('explicit'))
        old['siblings'] = sorted(set(old.get('siblings') or [])
                                 | set(seg.get('siblings') or []))
    if not changed:
        return info
    new_segs = [merged[k] for k in sorted(
        merged, key=lambda x: (x is None, x or 0))]
    # 保留原始段。待核对的转存需在 TMDB 缓存命中和未命中时均能匹配。
    info['_original_segments'] = segs
    primary = max(new_segs, key=lambda x: (
        -1 if x['season'] is None else x['season'], x['end'] or 0))
    info.update({'season': primary['season'],
                 'start': primary['start'], 'end': primary['end'],
                 'is_complete': primary['is_complete'],
                 'segments': new_segs, 'season_normalized': True})
    return info


def _detail_for(context, sub, fetch, memo=None):
    """取 TMDB 详情（带本轮 memo）：读不到返回 {}，不抛错。
    同轮多候选/多账本共用一份，TMDB 不可达时也不反复打接口。"""
    key = (str((sub or {}).get('id')),
           str((sub or {}).get('tmdb_id')
               or (sub or {}).get('external_id') or ''))
    if memo is not None and key in memo:
        return memo[key]
    try:
        detail = _tmdb_detail(context, sub, fetch) or {}
    except Exception:
        detail = {}
    if memo is not None:
        memo[key] = detail
    return detail


def _normalize_candidate(context, sub, info, fetch, memo=None):
    """新候选与已转回执使用相同的季号保护。"""
    if not info or info.get('movie') or _is_movie_sub(sub) \
            or fetch is None:
        return info
    seasons = [_season_key(seg.get('season'))
               for seg in _segments_of(info)]
    seasons.append(_season_key(info.get('season')))
    if not any(season and season >= 2 for season in seasons):
        return info
    return _normalize_season_info(
        info, _detail_for(context, sub, fetch, memo))


def _episode_issue(context, sub, info, target, fetch, memo):
    """转存前校验整包。异常仅本轮跳过，不能用来源自己的进度或回执作证。"""
    if not sub or not info or _is_movie_sub(sub) or fetch is None:
        return ''
    segments = info.get('_original_segments') or _segments_of(info)
    if not segments:
        return ''
    detail = _detail_for(context, sub, fetch, memo)
    total, counts, last = _tmdb_total_counts(detail)
    want = _season_key((sub.get('metadata') or {}).get('season') or sub.get('season'))
    stock = (context or {}).get('_landed') or {}
    nxt = _next_episode(detail) or {}
    for seg in segments:
        sn = _season_key(seg.get('season'))
        end = _ep_int(_known_end(seg)) or 0
        if len(segments) == 1:
            end = max([end] + [_ep_int(x) or 0 for x in info.get('siblings') or []])
        mapped = _range_season(sn, seg.get('start'), end, total, last)
        if total and sn and sn > total and (not end or mapped == sn):
            # 重新编号或无集数的超季包不能仅凭自己的标题证明有新季。
            if sn != want and sn != nxt.get('season') and not _stock_anchor(
                    stock.get((sub.get('id'), target, sn))):
                return '季号异常：TMDB 仅收录 %d 季，第 %d 季待核实' % (total, sn)
        if not end:
            continue
        season = mapped or want or (1 if total == 1 else None)
        limit = counts.get(season) or (max(counts.values(), default=0) if not season else 0)
        anchor = _stock_anchor(stock.get((sub.get('id'), target, season)))
        if not limit and season == nxt.get('season'):
            anchor = max(anchor, nxt.get('episode') or 0)
        if not limit and end >= 1000 and (not anchor or end > anchor + 12):
            return '集号异常：四位集号缺少分季资料或连续库存佐证，待核实'
        if _episode_outlier(end, limit, anchor):
            return '集号异常：第 %d 集超出已知范围，待核实' % end
    return ''


def _stock_anchor(eps):
    """至少两集连续落地才可佐证进度，孤立错号文件不能给自己放行。"""
    eps = eps or set()
    return max((e for e in eps if e > 1 and e - 1 in eps), default=0)


def _episode_outlier(end, count, anchor):
    # 不按已播集数卡提前放出的整季。季总集数允许少量滞后，连续库存可佐证长篇。
    if count:
        return end > max(count + min(12, max(4, count // 10)), anchor + 4)
    # 无分季资料时，仅拦相对可靠库存的大幅跳号，不设长篇总集数上限。
    return bool(anchor and end > max(anchor * 3, anchor + 100))


def _ledger_issue(context, sub, ent, fetch, memo):
    if not sub or _is_movie_sub(sub):
        return ''
    by_season = _ledger_eps_by_season(ent)
    segments = [_seg(sn, min(eps) if eps else None, max(eps) if eps else 0)
                for sn, eps in by_season.items() if eps]
    ep = _ep_int(ent.get('episode'))
    if ep and ep != COMPLETE_UNKNOWN_EP:
        segments.append(_seg(ent.get('season'), ep, ep))
    if not segments:
        segments = ent.get('segments') or [_seg(ent.get('season'), None, 0)]
    return _episode_issue(context, sub, {'segments': segments}, ent.get('target'), fetch, memo)


def _map_ledger_season(context, sub, season, fetch, memo=None, entry=None):
    season = _season_key(season)
    if not sub or not season or season < 2 or fetch is None:
        return season
    total, _, last = _tmdb_total_counts(_detail_for(context, sub, fetch, memo))
    entry = entry or {}
    eps = entry.get('episodes') or []
    end = _ep_int(entry.get('end') or entry.get('episode')) or 0
    start = _ep_int(entry.get('start'))
    if eps:
        numbers = [e for e in map(_ep_int, eps) if e]
        if numbers:
            start, end = min(numbers), max(numbers)
    return _range_season(season, start, end, total, last)


def _map_ledger_seasons(context, sub, by_season, fetch, memo=None, entry=None):
    """按实际覆盖的集号判断，旧账本只有 episode 时与主段一致。"""
    out = {}
    for season, eps in (by_season or {}).items():
        meta = {'episodes': eps} if eps else entry
        mapped = _map_ledger_season(context, sub, season, fetch, memo, meta)
        out.setdefault(mapped, set()).update(eps or set())
    return out


def _enabled_targets(sub):
    return [r['target_provider'] for r in _rules_of(sub or {})]


_INVENTORY_RELIABLE = {}


def _inventory_reliable(context, sid, target):
    """本进程最近一次库存扫描对该订阅/网盘是否可靠（扫描
    完整、无挂载断/映射不完整）。没扫过返回 None：纯判定
    调用按保守暂缓，正式轮次先合并库存再判停、必有结论。"""
    if context is None:
        return None
    key = (str((context or {}).get('data_dir') or '.'), sid, target)
    return _INVENTORY_RELIABLE.get(key)


def _waiting_blocks_stop(context, episodes, sid, target, season,
                        upto=None):
    """等待落地是否暂缓判停：有可靠库存映射才暂缓（落地
    能被库存认到/超宽限能撤销挂缺口）；无映射/挂载断时
    等下去也证明不了，保持原判停，映射恢复后存量核实兜底。"""
    if _inventory_reliable(context, sid, target) is False:
        return False
    return bool(_waiting_within(episodes, sid, target, season, upto))


def _waiting_within(episodes, sid, target, season, upto=None):
    """宽限期内等待落地的集（upto 给定时只看该集号以内）：
    已记账但库存还没认到，判停必须暂缓——落地失败超宽限后
    库存对账撤销记账挂缺口，届时才按真实缺口继续追。"""
    waiting = _waiting_eps(episodes, sid, target, season)
    if upto:
        waiting = {e for e in waiting if e <= upto}
    return waiting


def _tmdb_covered(episodes, sid, season, count, targets=None,
                  context=None):
    """某季已转集数是否无缺口覆盖 1..count。

    targets 给定时要求全部启用目标盘各自齐套才算覆盖（多盘
    一盘齐、一盘缺不整停）；不给时兼容旧调用任一网盘齐套。
    宽限期内有等待落地集不算齐套：转存回执成功不等于已落地，
    先停了超宽限发现缺集就再也追不回来。"""
    if targets is None:
        targets = {t for (s_, t, _season) in (episodes or {})
                   if s_ == sid}
        return any(set(range(1, count + 1)) <= _effective_episodes(
            episodes, sid, t, season)[0]
            and not _waiting_blocks_stop(
                context, episodes, sid, t, season, count)
            for t in targets)
    if not targets:
        return False
    return all(set(range(1, count + 1)) <= _effective_episodes(
        episodes, sid, t, season)[0]
        and not _waiting_blocks_stop(
                context, episodes, sid, t, season, count)
        for t in targets)


def _tmdb_last_episode(detail):
    """TMDB 末集归一化 {air_date,season,episode}：认
    last_episode_to_air/last_episode/last_air_date，缺失返回 None。"""
    detail = detail if isinstance(detail, dict) else {}
    # 季集表末集优先：last_episode_to_air 常滞后（如总集36仍停E30），
    # 季集表里最后一集的 air_date 才是真完结判定依据。
    final = detail.get('season_final_episode')
    if isinstance(final, dict) and final.get('air_date'):
        got = _next_episode({'next_episode_to_air': {
            'air_date': final.get('air_date'),
            'season_number': final.get('season'),
            'episode_number': final.get('episode')}})
        if got:
            return got
    for key in ('last_episode_to_air', 'last_episode'):
        raw = detail.get(key)
        if isinstance(raw, dict):
            got = _next_episode({'next_episode_to_air': raw})
            if got:
                full = str(raw.get('air_date')
                           or raw.get('airDate') or '')
                if 'T' in full or ' ' in full:
                    got['air_date'] = full
                return got
    air = str(detail.get('last_air_date') or '')[:10]
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', air):
        return {'air_date': air, 'season': None, 'episode': None}
    return None


def _tmdb_air_age_hours(detail, today=None):
    """末集播出距今小时数；无日期/解析不了返回 None。
    TMDB 只给日期时按保守口径：播出日次日还不能保证过 24
    小时（可能昨晚刚播），隔两日才保证过 24 小时。"""
    import datetime
    last = _tmdb_last_episode(detail)
    if not last:
        return None
    air_raw = str(last['air_date'])
    try:
        if 'T' in air_raw or ' ' in air_raw:
            # 带偏移/Z 的播出时间统一转 UTC 再相减，不剥时区硬减
            # （剥掉 -05:00 会把 23 小时算成 28 小时误判完结）。
            air = datetime.datetime.fromisoformat(
                air_raw.replace('Z', '+00:00'))
            if today is None:
                now = datetime.datetime.now(datetime.timezone.utc) \
                    if air.tzinfo else datetime.datetime.now()
            elif isinstance(today, datetime.datetime):
                now = today
            elif isinstance(today, str) and ('T' in today
                                              or ' ' in today):
                now = datetime.datetime.fromisoformat(
                    today.replace('Z', '+00:00'))
            else:
                # 今天只有日期精度：保守取该日最早时刻（播出
                # 时区零点），算出的年龄是下限，过 24 才算数。
                day = datetime.date.fromisoformat(str(today)[:10]) \
                    if isinstance(today, str) else today
                now = datetime.datetime.combine(
                    day, datetime.time.min, tzinfo=air.tzinfo)
            if air.tzinfo and now.tzinfo:
                air = air.astimezone(datetime.timezone.utc)
                now = now.astimezone(datetime.timezone.utc)
            elif air.tzinfo:
                now = now.replace(tzinfo=air.tzinfo).astimezone(
                    datetime.timezone.utc)
                air = air.astimezone(datetime.timezone.utc)
            elif now.tzinfo:
                air = air.replace(tzinfo=now.tzinfo).astimezone(
                    datetime.timezone.utc)
                now = now.astimezone(datetime.timezone.utc)
            return (now - air).total_seconds() / 3600
        air = datetime.date.fromisoformat(air_raw[:10])
        if today is None:
            now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
            return ((now.date() - air).days * 24
                    + now.hour + now.minute / 60 - 24)
        if isinstance(today, datetime.datetime):
            return ((today.date() - air).days * 24
                    + today.hour + today.minute / 60 - 24)
        if isinstance(today, str) and ('T' in today or ' ' in today):
            now = datetime.datetime.fromisoformat(
                today.replace('Z', '+00:00')).replace(tzinfo=None)
            return ((now.date() - air).days * 24
                    + now.hour + now.minute / 60 - 24)
        day = datetime.date.fromisoformat(str(today)[:10]) \
            if isinstance(today, str) else today
        return (day - air).days * 24
    except Exception:
        return None


def _tmdb_air_age_days(detail, today=None):
    hours = _tmdb_air_age_hours(detail, today)
    return None if hours is None else int(hours // 24)


def _tmdb_true_finished(detail, season=None, count=None, today=None):
    """TMDB 未标 Ended 的真完结：末集就是该季/整剧最后一集、
    播出已过 24 小时、且没有下一集排期。拿不准一律 False。"""
    detail = detail if isinstance(detail, dict) else {}
    nxt = _next_episode(detail)
    if nxt:
        import datetime
        try:
            _today = today if isinstance(today, datetime.date) \
                else datetime.date.fromisoformat(str(today)[:10]) \
                if today else datetime.date.fromisoformat(_today_cst())
        except Exception:
            _today = datetime.date.fromisoformat(_today_cst())
        if nxt['air_date'] >= _today.isoformat():
            return False
        if count and (nxt.get('episode') or 0) > count:
            return False
    last = _tmdb_last_episode(detail)
    if not last:
        return False
    if season and last.get('season') and last['season'] != season:
        return False
    if count and last.get('episode') and last['episode'] < count:
        return False
    age = _tmdb_air_age_hours(detail, today)
    return age is not None and age > 24


def _tmdb_all_covered(sub, episodes, detail, context=None):
    """各季（或指定季）是否无缺口集齐 TMDB 集数；返回总集数或 0。"""
    counts = _tmdb_season_counts(detail)
    total_seasons = _ep_int(detail.get('number_of_seasons')) or (
        max(counts) if counts else 0)
    eps_total = _ep_int(detail.get('number_of_episodes')) or (
        sum(counts.values()) if counts else 0)
    want = _season_key(((sub or {}).get('metadata') or {}).get('season'))
    sid = (sub or {}).get('id')
    if counts and total_seasons:
        seasons = [want] if want else list(range(1, total_seasons + 1))
        if all(x in counts and _tmdb_covered(
                episodes, sid, x, counts[x],
                _enabled_targets(sub), context=context)
                for x in seasons):
            return counts[want] if want else eps_total
        return 0
    if eps_total and _tmdb_covered(
            episodes, sid, want or 1, eps_total,
            _enabled_targets(sub), context=context):
        return eps_total
    return 0


def _tmdb_pending_finish(sub, episodes, detail, today=None,
                         context=None):
    """已集齐但 TMDB 未标完结、末集播出未过 24 小时：卡片明示
    「已集齐，待 TMDB 标完结」，不提前停、也不装作还在追新。"""
    detail = detail if isinstance(detail, dict) else {}
    if str(detail.get('status') or '').strip().lower() in (
            'ended', 'canceled', 'cancelled'):
        return False
    if not _tmdb_all_covered(sub, episodes, detail, context):
        return False
    counts = _tmdb_season_counts(detail)
    total_seasons = _ep_int(detail.get('number_of_seasons')) or (
        max(counts) if counts else 0)
    want = _season_key(((sub or {}).get('metadata') or {}).get('season'))
    season = want or total_seasons or None
    count = counts.get(season) or _ep_int(
        detail.get('number_of_episodes')) or None
    if _tmdb_true_finished(detail, season, count, today):
        return False
    nxt = _next_episode(detail)
    if nxt and nxt['air_date'] >= (
            str(today)[:10] if today else
            _today_cst()):
        return False
    return True


def _reactivate_stopped(sub, stopped, detail):
    """TMDB 总集/该季集数变大（加集/新季）自动恢复追更：
    停止账本记的 ep 是停止时总集数，现集数更大就删该停止项。
    返回是否变化。"""
    sid = (sub or {}).get('id')
    counts = _tmdb_season_counts(detail)
    total = _ep_int((detail or {}).get('number_of_episodes')) or (
        sum(counts.values()) if counts else 0)
    changed = False
    for key in [k for k in (stopped or {}) if k[0] == sid]:
        season = key[1]
        recorded = _ep_int((stopped.get(key) or {}).get('ep'))
        if not recorded:
            # 存量自愈：终点未知记的停止（假全集包 ep=null）
            # 若 TMDB 显示未完结且该季还有下一集排期，撤销；
            # 读不到/已 Ended 不乱撤销。
            ended = str((detail or {}).get('status') or '').strip(
            ).lower() in ('ended', 'canceled', 'cancelled')
            nxt = _next_episode(detail)
            if not ended and nxt and (
                    season is None or nxt.get('season') == season) \
                    and nxt['air_date'] >= _today_cst():
                stopped.pop(key, None)
                changed = True
            continue
        now_total = total if season is None else counts.get(season, 0)
        if now_total and now_total > recorded:
            stopped.pop(key, None)
            changed = True
    return changed


def _tmdb_stops(sub, episodes, detail, today=None, context=None):
    """TMDB 每季对账停止清单 [(季或None整部, 集数)]：每季
    集数以 TMDB seasons[].episode_count 为权威，已转无缺口
    齐到该季集数、且该季已是过去季（或整剧 Ended/末集播出
    过 24 小时真完结）才停该季；最新季刚播完未过 24 小时不误停
    （TMDB 可能再加集，加集后 _reactivate_stopped 恢复）；
    整剧 Ended/真完结且各季全齐才整停。无每季数据退回总集对账。"""
    sub = sub or {}
    detail = detail if isinstance(detail, dict) else {}
    counts = _tmdb_season_counts(detail)
    ended = str(detail.get('status') or '').strip(
    ).lower() in ('ended', 'canceled', 'cancelled')
    total_seasons = _ep_int(detail.get('number_of_seasons')) or (
        max(counts) if counts else 0)
    want = _season_key((sub.get('metadata') or {}).get('season'))
    sid = sub.get('id')
    if not counts:
        ep = _tmdb_ended_ep(sub, episodes, detail, today=today,
                            context=context)
        return [(None, ep)] if ep else []
    stops = []
    for season in sorted(counts):
        if want and season != want:
            continue
        if not (ended or season < total_seasons or (
                season == total_seasons and _tmdb_true_finished(
                    detail, season, counts[season], today))):
            continue
        if _tmdb_covered(episodes, sid, season, counts[season],
                         _enabled_targets(sub), context=context):
            stops.append((season, counts[season]))
    true_done = ended or _tmdb_true_finished(
        detail, total_seasons, counts.get(total_seasons), today)
    if true_done and not want and total_seasons \
            and all(season in counts
                    and _tmdb_covered(episodes, sid, season,
                                      counts[season],
                                      _enabled_targets(sub),
                                      context=context)
                    for season in range(1, total_seasons + 1)):
        total_eps = _ep_int(detail.get('number_of_episodes')) \
            or sum(counts.values())
        return [(None, total_eps)] + stops
    return stops


def _tmdb_ended_ep(sub, episodes, detail, today=None,
                   context=None):
    """TMDB 完结交叉验证（纯判定）：TMDB status=Ended，或末集
    播出过 24 小时且无下一集（Returning 未标 Ended 的真完结），
    且已转集数无缺口齐到 TMDB 总集数才算整部完结，返回总集数；
    拿不准返回 None 继续追。有每季集数时逐季对账（各季
    覆盖 1..该季集数）；无每季数据单季覆盖 1..总集数、多季
    每季连续且最高集之和等于总集数；指定季订阅只在单季
    时判整部（多季指定季走 _tmdb_stops 停该季）。"""
    sub = sub or {}
    detail = detail if isinstance(detail, dict) else {}
    ended = str(detail.get('status') or '').strip().lower() in (
        'ended', 'canceled', 'cancelled')
    seasons_total = _ep_int(detail.get('number_of_seasons')) or 0
    eps_total = _ep_int(detail.get('number_of_episodes')) or 0
    counts = _tmdb_season_counts(detail)
    if counts and not seasons_total:
        seasons_total = max(counts)
    if not seasons_total:
        return None
    if counts and not eps_total:
        eps_total = sum(counts.values())
    if not eps_total:
        return None
    if not ended and not _tmdb_true_finished(
            detail, seasons_total,
            counts.get(seasons_total) or eps_total, today):
        return None
    want = _season_key((sub.get('metadata') or {}).get('season'))
    if want and not (seasons_total == 1 and want == 1):
        return None
    sid = sub.get('id')
    if counts:
        if all(season in counts
               and _tmdb_covered(episodes, sid, season,
                                 counts[season],
                                 _enabled_targets(sub),
                                 context=context)
               for season in range(1, seasons_total + 1)):
            return eps_total
        return None
    # 无每季数据同样要求全部启用目标盘各自齐套，一盘齐不整停
    targets = _enabled_targets(sub)
    if not targets:
        return None
    for target in targets:
        if seasons_total == 1:
            eps, _floor, _base = _effective_episodes(
                episodes, sid, target, 1)
            if not set(range(1, eps_total + 1)) <= eps:
                return None
            if _waiting_blocks_stop(context, episodes, sid,
                                    target, 1, eps_total):
                return None
            continue
        total = 0
        for season in range(1, seasons_total + 1):
            ent = (episodes or {}).get(
                _have_key(sid, target, season)) or {}
            eps = set(ent.get('eps') or [])
            if not eps or eps != set(range(1, max(eps) + 1)):
                return None
            if _waiting_blocks_stop(context, episodes, sid,
                                    target, season):
                return None
            total += max(eps)
        if total != eps_total:
            return None
    return eps_total


def _next_episode(detail):
    """TMDB next_episode_to_air 归一化：只留官方播出日期/季/集，
    无日期返回 None（卡片不显示、不编造）。"""
    raw = (detail or {}).get('next_episode_to_air') \
        or (detail or {}).get('next_episode')
    if not isinstance(raw, dict):
        return None
    air = str(raw.get('air_date') or raw.get('airDate') or '')[:10]
    from datetime import date
    try:
        if date.fromisoformat(air).isoformat() != air:
            return None
    except ValueError:
        return None
    season = raw.get('season_number', raw.get('season', raw.get('seasonNumber')))
    if season is not None and not _ep_int(season, 999):
        return None  # 特别篇不并到第一季
    return {'air_date': air, 'season': _ep_int(season, 999) or None,
            'episode': _ep_int(raw.get('episode_number')
                               or raw.get('episode') or raw.get('episodeNumber')) or None}


def _card_total(detail, season, progress):
    """仅展示。单季剧有明确季数时才可借用整剧总集数。"""
    count = _tmdb_season_counts(detail).get(season)
    if not count and season == 1 and _ep_int(detail.get('number_of_seasons')) == 1:
        count = _ep_int(detail.get('number_of_episodes'))
    return count if count and count >= progress else None


def _card_schedule(sub, detail, episodes, have, today):
    sid = sub['id']
    want = _season_key((sub.get('metadata') or {}).get('season') or sub.get('season'))
    active = set(_enabled_targets(sub))
    seen = _have_by_season(episodes, sid, active)
    for target in active:
        for season, ep in _have_map(have, sid, target).items():
            if ep and ep != COMPLETE_UNKNOWN_EP:
                seen.setdefault(season or 1, set()).add(ep)
    upcoming = []
    scheduled = set()
    # 季集表可能只剩过期条目，仍考虑合法的 next_episode；同集以季集表为准。
    for raw in [*(detail.get('upcoming') or []), _next_episode(detail)]:
        item = _next_episode({'next_episode': raw})
        if not item or not item['episode']:
            continue
        season = item['season']
        if not season:
            if _ep_int(detail.get('number_of_seasons')) != 1:
                continue
            item['season'] = season = 1
        if (want and want != season) or (not want and season < max(seen, default=0)):
            continue
        count = _card_total(detail, season, 0)
        if count and item['episode'] > count:
            continue
        key = (season, item['episode'])
        if item['air_date'] < today or key in scheduled:
            continue
        scheduled.add(key)
        upcoming.append(item)
    return _pick_next_episode(upcoming, seen, today)


def _pick_next_episode(upcoming, have_by_season, today):
    """下次更新判定（纯函数）：TMDB 季集表 upcoming（air_date>=今天）
    结合真实已入库集数。已入库集跳过；同日多集未入库合并区间；
    缺口集（集号低于已入库最大集且播出日不晚于今天）不算下次
    更新（归缺口账本）。TMDB 排期滞后实际播出时（已入库集在
    TMDB 里还是未来日期）排期不可信，返回 None 不显示，宁可
    不显示也不显示已知错误的日期/集数，不编造播出日期。"""
    have_by_season = have_by_season or {}
    cands = []
    for c in upcoming or []:
        if not isinstance(c, dict):
            continue
        if not _next_episode({'next_episode': c}):
            continue
        air = str(c.get('air_date') or '')[:10]
        ep = _ep_int(c.get('episode'))
        season = _ep_int(c.get('season'), 999) or 1
        if not ep or air < today:
            continue
        cands.append({'air_date': air, 'season': season, 'episode': ep})
    cands.sort(key=lambda c: (c['air_date'], c['season'], c['episode']))
    for c in cands:
        if c['air_date'] > today and \
                c['episode'] in (have_by_season.get(c['season']) or set()):
            return None  # 排期滞后：未来日期的集已入库，日期不可信
    for i, c in enumerate(cands):
        have = have_by_season.get(c['season']) or set()
        if c['episode'] in have:
            continue
        if have and c['episode'] < max(have):
            continue  # 缺口集，不算下次更新
        end = c['episode']
        for nxt in cands[i + 1:]:
            if nxt['air_date'] == c['air_date'] \
                    and nxt['season'] == c['season'] \
                    and nxt['episode'] == end + 1 \
                    and nxt['episode'] not in have:
                end = nxt['episode']
            elif nxt['air_date'] == c['air_date']:
                continue
            else:
                break
        out = dict(c)
        if end > c['episode']:
            out['episode_end'] = end
        return out
    return None


def _have_by_season(episodes, sid, active=None):
    """某订阅已入库/已转集数按季并集（跨网盘）；季未知桶并入
    第1季参与下次更新判定（已转未入库也防显示已转集）。"""
    out = {}
    for (s_, _t, season), ent in (episodes or {}).items():
        if s_ != sid or (active is not None and _t not in active) or not isinstance(ent, dict):
            continue
        eps = {e for e in ent.get('eps') or []
               if e and e != COMPLETE_UNKNOWN_EP}
        if eps:
            out.setdefault(season or 1, set()).update(eps)
    return out


_STRM_BASES = ('/app/strm', '/vol1/1000/TgtoDrive/strm')
_STRM_SKIP_DIRS = {'分享strm待整理', '分享strm未识别', 'porn'}
_TMDB_DIR_RE = re.compile(r'\{tmdb-(\d+)\}')
_STRM_EP_RE = re.compile(r'[Ss](\d{1,2})[Ee](\d{1,4})')


_inventory_log = logging.getLogger(__name__)


def _inventory_roots(subs, bases, params):
    """本体的本地 STRM 映射。远端转存路径不能直接当成本地扫描入口。"""
    roots, reasons = {}, set()
    providers = ('115', 'guangya', '123')

    def bind(provider, item):
        if provider not in providers or not isinstance(item, dict):
            return
        local = item.get('strm_dir') or item.get('strm_root') or item.get('strm_path')
        raw = (local or item.get('target_path') or item.get('save_path')
               or item.get('folder_path') or item.get('path'))
        if not isinstance(raw, str) or not raw or '\x00' in raw:
            return
        root = Path(raw)
        if not root.is_absolute() or '..' in root.parts or root == Path(root.anchor):
            return
        folder = item.get('folder_name')
        if item.get('strm_dir') and folder:
            if (not isinstance(folder, str) or Path(folder).name != folder
                    or folder in ('.', '..')):
                return
            root /= folder
        if any(part in _STRM_SKIP_DIRS for part in root.parts):
            return
        # 本体转存目标也可能是网盘内的 /电影 等路径，仅接受库内的本地路径。
        if not local and not any(b in root.parents for b in bases):
            return
        roots.setdefault(root, set()).add(provider)

    for sub in subs:
        rules = _rules_of(sub)
        for rule in rules:
            bind(rule['target_provider'], rule)
        if len(rules) == 1:
            bind(rules[0]['target_provider'], sub)

    def get(path):
        try:
            result = _page_req(params, path, timeout=1)
            data = result.get('data') or result
            if isinstance(data, dict):
                return data, None
            return {}, '返回格式异常'
        except Exception as exc:
            return {}, type(exc).__name__

    if params and params.get('token'):
        # 同时查询，服务离线时避免顺序等待四次超时。
        from concurrent.futures import ThreadPoolExecutor
        paths = ['/api/media/providers'] + [
            '/api/manual-strm-groups?provider=' + t for t in providers]
        with ThreadPoolExecutor(max_workers=len(paths)) as pool:
            responses = list(pool.map(get, paths))
        reasons.update(err for _, err in responses if err)
        transfer = responses[0][0].get('transfer')
        targets = transfer.get('targets') if isinstance(transfer, dict) else None
        for provider, (data, _) in zip(providers, responses[1:]):
            if isinstance(targets, dict):
                bind(provider, targets.get(provider))
            groups = data.get('groups')
            if isinstance(groups, list):
                for group in groups:
                    bind(provider, group)
    else:
        reasons.add('未提供本体令牌')
    mapped = {t for ids in roots.values() for t in ids}
    needed = {r['target_provider'] for s in subs for r in _rules_of(s)}
    if needed - mapped:
        _inventory_log.warning('库存对账：%s 无本地 STRM 映射（%s），回退精确匹配上级目录名',
                               ','.join(sorted(needed - mapped)),
                               '、'.join(sorted(reasons)) or '本体未配置本地路径')
    if any(len(ids) > 1 for ids in roots.values()):
        _inventory_log.warning('库存对账：同一路径映射多个网盘，跳过归属不明的片目')
    return roots, mapped, reasons


_INVENTORY_CACHE = {}


def _inventory_eps(subs, bases=None, *, params=None, incomplete=None,
                   cache_ttl=0, context=None):
    """真实库存扫描：strm 目录（分享影视库+网盘侧影视媒体库都算）
    按片目目录名 {tmdb-id} 定位订阅，解析 .strm 文件名季集。
    返回 {(tmdb_id, target或None): {季: {集}}}。只扫目录名定位
    片目（深度<=5），目录失败时保留其他已确认的落地记录，
    通过 incomplete 通知调用方禁止用部分库存撤账。"""
    import time as _time
    want, shows = set(), []
    for sub in subs or []:
        if not isinstance(sub, dict):
            continue
        if _is_movie_sub(sub):
            continue
        try:
            tmdb = int(sub.get('tmdb_id') or sub.get('external_id'))
        except (TypeError, ValueError):
            tmdb = None
        if tmdb:
            want.add(tmdb)
            shows.append(sub)
    if not want:
        return {}
    bases = [Path(b) for b in (bases or _STRM_BASES)]
    roots, mapped, reasons = _inventory_roots(shows, bases, params)
    # 库存缓存 TTL：列表补丁短时间内重复打开不重扫；追更轮次
    # cache_ttl=0 永远现扫现算，防重/扣分/完结/撤账不依赖
    # 页面缓存。页面动作各自独立进程，进程内缓存之外再用
    # data_dir 快照（带时间+映射版本、原子写入）跨进程复用。
    import time as _ct
    _cache_key = (tuple(sorted(want)),
                  tuple(sorted((str(r), tuple(sorted(ids)))
                               for r, ids in roots.items())),
                  tuple(sorted(str(b) for b in bases)))
    _map_version = hashlib.sha256(
        repr(_cache_key).encode()).hexdigest()[:16]
    # 即便目录离线，正式对账也绝不能把上次展示结果当作本轮落地。
    _snap = _inventory_snapshot_read(context) if context and cache_ttl else None
    if _snap and _snap.get('version') != _map_version:
        _snap = None  # 映射变了，旧快照不复用
    if cache_ttl:
        _hit = _INVENTORY_CACHE.get(_cache_key)
        if _hit and _ct.time() - _hit[0] < cache_ttl:
            if incomplete is not None:
                incomplete.update(_hit[2])
            return {k: {sn: set(es) for sn, es in v.items()}
                    for k, v in _hit[1].items()}
        if _snap and _ct.time() - (_snap.get('at') or 0) < cache_ttl:
            if incomplete is not None:
                incomplete.update(_snap.get('failures') or [])
            return {k: {sn: set(es) for sn, es in v.items()}
                    for k, v in _snap['found'].items()}
    found = {}
    failures = incomplete if incomplete is not None else set()

    if reasons and params and params.get('token'):
        failures.update(reasons)
        _inventory_log.warning('库存目录配置查询不完整（%s），本轮仅补记已落地集数',
                               '、'.join(sorted(reasons)))

    def _failed(path, exc):
        if type(exc).__name__ not in failures:
            _inventory_log.warning('库存扫描不完整（%s，%s），继续其他目录，本轮不撤账',
                                   path, type(exc).__name__)
        failures.add(type(exc).__name__)

    def _target_of(path):
        # 配置最长前缀优先；同一映射根绑多个网盘才算冲突。
        # 映射根之外的精确网盘目录（如 115网盘/分享影视库 与
        # 映射的影视媒体库并列）是合法入口，按目录名归属，
        # 不因该盘已有映射就当冲突丢弃。
        for parent in Path(path).parents:
            if parent in roots:
                ids = roots[parent]
                return next(iter(ids)) if len(ids) == 1 else False
        target = _exact_target(path)
        if target is None and any('分享' in seg
                                  for seg in Path(path).parent.parts):
            return '115'  # 分享影视库是 115 分享 strm，归 115
        return target

    def _exact_target(path):
        # 片名和 TMDB 编号可能含 115；只看片目上层的网盘目录。
        for seg in reversed(Path(path).parent.parts):
            if re.fullmatch(r'115(?:网盘|云盘|云)?', seg):
                return '115'
            if seg in ('光鸭', '光鸭网盘', '光鸭云盘', 'guangya'):
                return 'guangya'
            if seg in ('123', '123网盘', '123云盘'):
                return '123'
        return None

    def _scan_error(error):
        raise error

    def _parse_title(title_dir, tmdb):
        seasons = {}
        count = 0
        for dp, _dn, fn in os.walk(title_dir, onerror=_scan_error):
            if _time.monotonic() > deadline:
                raise TimeoutError
            for f in fn:
                if not f.lower().endswith('.strm'):
                    continue
                count += 1
                if count > 5000 or _time.monotonic() > deadline:
                    raise TimeoutError
                hits = _STRM_EP_RE.findall(f)
                if hits:
                    for season, ep in hits:
                        seasons.setdefault(int(season), set()).add(int(ep))
                    continue
                sm = re.search(r'(?:Season\s*|S)(\d{1,2})$',
                               Path(dp).name, re.I)
                em = re.search(r'第\s*(\d{1,4})\s*集', f) \
                    or re.search(r'[Ee](\d{1,4})', f)
                if sm and em:
                    seasons.setdefault(int(sm.group(1)), set()).add(
                        int(em.group(1)))
        if seasons:
            target = _target_of(title_dir)
            if target is False:
                if '映射冲突' not in failures:
                    _inventory_log.warning('库存归属与本体配置冲突，跳过未确认的目录，本轮不撤账')
                failures.add('映射冲突')
                return
            key = (tmdb, target)
            slot = found.setdefault(key, {})
            for season, eps in seasons.items():
                slot.setdefault(season, set()).update(eps)

    def _walk(path, depth):
        if depth > 5:
            return
        if _time.monotonic() > deadline:
            raise TimeoutError
        with os.scandir(path) as scan:
            entries = list(scan)
        for e in entries:
            if _time.monotonic() > deadline:
                raise TimeoutError
            if e.name in _STRM_SKIP_DIRS:
                continue
            try:
                if not e.is_dir(follow_symlinks=False):
                    continue
                if Path(e.path) in roots:
                    continue  # 每个映射目录单独给扫描预算，也能发现失效的挂载点
                try:
                    _est = e.stat(follow_symlinks=False)
                    if (_est.st_dev, _est.st_ino) in _root_inodes:
                        continue  # 别名入口下的同一映射根，不重复扫
                except OSError:
                    pass
                m = _TMDB_DIR_RE.search(e.name)
                if m and int(m.group(1)) in want:
                    _parse_title(e.path, int(m.group(1)))
                else:
                    _walk(e.path, depth + 1)
            except OSError as exc:
                _failed(e.path, exc)

    # 混合映射补扫：映射根之外还要扫合法入口（分享影视库、
    # 未映射盘都在入口下），只扫映射根会漏扫并误撤账。
    # /app/strm 与 /vol1/.../strm 是同一挂载双入口，同设备
    # 同 inode 的别名只扫一个；入口在映射根内已被根覆盖则
    # 不重复扫，入口走查时跳过映射根（按路径+inode）。
    _root_inodes = set()
    for _r in roots:
        try:
            _rst = _r.stat()
            _root_inodes.add((_rst.st_dev, _rst.st_ino))
        except OSError:
            pass
    candidates = []  # [(路径, 是否合法入口)]
    _seen_alias = set()
    base_covered = False
    for base, is_base in [(r, False) for r in dict.fromkeys(roots)] \
            + [(b, True) for b in dict.fromkeys(bases)]:
        try:
            _st = base.stat()
            if not stat.S_ISDIR(_st.st_mode) or base.is_symlink():
                raise NotADirectoryError
            _alias = (_st.st_dev, _st.st_ino)
            if _alias in _seen_alias:
                if is_base:
                    base_covered = True  # 别名入口已被先扫的覆盖
                continue
            if is_base and (base in roots or any(
                    r in base.parents for r in roots)
                    or _alias in _root_inodes):
                base_covered = True  # 入口在映射根内，根扫描已覆盖
                continue
            _seen_alias.add(_alias)
            candidates.append((base, is_base))
        except FileNotFoundError as exc:
            if base in roots:
                _failed(base, exc)
        except OSError as exc:
            _failed(base, exc)
    scanned = False
    end = _time.monotonic() + 5
    for i, (base, is_base) in enumerate(candidates):
        try:
            now = _time.monotonic()
            deadline = now + max(0, end - now) / (len(candidates) - i)
            _walk(base, 0)
            scanned = True
            if is_base:
                base_covered = True
        except OSError as exc:
            _failed(base, exc)
    # 无法证明完整时只补记不撤账：合法入口一个都没扫到
    # （分享库/未映射盘可能在里面），或多盘订阅在未映射
    # 入口认到归属不明的集数，都禁止用部分库存撤账。
    if bases and not base_covered:
        failures.add('合法入口未覆盖')
    _multi_tmdb = set()
    for _sub in shows:
        if len(_rules_of(_sub)) > 1:
            try:
                _multi_tmdb.add(int(_sub.get('tmdb_id')
                                    or _sub.get('external_id')))
            except (TypeError, ValueError):
                pass
    if any(t is None and tmdb in _multi_tmdb
           for tmdb, t in found):
        failures.add('未映射入口归属不明')
    if failures and _snap:
        # 目录故障/扫描不完整：保留上次有效快照并标待核对，
        # 只补记不撤账；不拿部分结果覆盖好快照。
        for _k, _seasons in _snap['found'].items():
            _slot = found.setdefault(_k, {})
            for _sn, _eps in _seasons.items():
                _slot.setdefault(_sn, set()).update(_eps)
        failures.add('库存待核对')
    if not scanned or (failures and not found):
        _inventory_log.warning('库存扫描未取得可用结果，跳过本轮对账（%s）',
                               '、'.join(sorted(failures)) or '候选目录均不存在')
    if scanned and not failures:
        _INVENTORY_CACHE[_cache_key] = (
            _ct.time(),
            {k: {sn: set(es) for sn, es in v.items()}
             for k, v in found.items()}, set())
        if context:
            # 本轮可信扫描结果入快照（追更轮次也写，页面先读）
            _inventory_snapshot_write(
                context, _map_version, found, set())
    elif cache_ttl and scanned:
        _INVENTORY_CACHE[_cache_key] = (
            _ct.time(),
            {k: {sn: set(es) for sn, es in v.items()}
             for k, v in found.items()}, set(failures))
    return found


def _landing_evidence_missing(inv_eps, pending_before, now):
    """等待落地提前挂缺口的实证：同包/同季其他集已整理入库
    （库存有该季更高集、同批 pending 其他集已落地），唯独
    中间集缺失——如 E05 pending 未超 2 小时宽限，但同批
    E06-E11 已落地销等待、库存只缺 E05，此时不再等宽限
    到期，提前认定缺口立即补。无此证据（整批未落地、库存
    无更高集、无同批已落地集、或库存还有其他说不清的空洞）
    仍走宽限防重复转。pending_before 是落地销等待前的
    {集: 转存时间戳} 快照。"""
    inv = {e for e in (inv_eps or set())
           if e and e != COMPLETE_UNKNOWN_EP}
    if not inv or not pending_before:
        return set()
    top, low = max(inv), min(inv)
    holes = {e for e in range(low, top) if e not in inv}
    if not holes:
        return set()
    candidates = set()
    for ep in holes:
        try:
            ts = float(pending_before.get(ep))
        except (TypeError, ValueError):
            continue
        if now - ts > LANDING_GRACE_SECONDS:
            continue  # 已超宽限走原撤销逻辑，不靠实证
        # 同批须整批已落地（除缺失集外同批 pending 全在
        # 库存）：只落地一集、其余同批还在整理（如转
        # 31-36 只先落地 33）是物化进行中，不算实证。
        batch = set()
        for other, other_ts in pending_before.items():
            try:
                if abs(float(other_ts) - ts) \
                        <= LANDING_BATCH_WINDOW_SECONDS:
                    batch.add(other)
            except (TypeError, ValueError):
                continue
        if len(batch) >= 2 and batch - {ep} <= inv:
            candidates.add(ep)
    # 唯独中间集缺失：库存空洞必须全部有同批落地实证，
    # 还有说不清的空洞说明整理可能未完，仍宽限不提前。
    return candidates if holes <= candidates else set()


def _merge_inventory(context, subs, have, episodes, progress=None,
                     now=None, persist=True, params=None, cache_ttl=0,
                     scan_issues=None, landed=None):
    """库存同步：真实库存集数并入 have/episodes（及 progress 落盘），
    进度与下次更新以库存为准；集数集合最大值也并入 have，防卡片
    进度只认进度桶、漏了集数集合里已有的集（如已到E33显30）。"""
    for key, ent in list((episodes or {}).items()):
        if isinstance(ent, dict) and ent.get('eps'):
            top = max(e for e in ent['eps']
                      if e != COMPLETE_UNKNOWN_EP) \
                if any(e != COMPLETE_UNKNOWN_EP for e in ent['eps']) else 0
            if top:
                have[key] = max(have.get(key, 0), top)
    subs = list(subs.values()) if isinstance(subs, dict) else list(subs or [])
    try:
        incomplete = set()
        inventory = _inventory_eps(subs, params=params,
                                   incomplete=incomplete,
                                   cache_ttl=0 if persist else cache_ttl,
                                   context=context)
    except Exception as exc:
        _inventory_log.warning('库存对账异常，跳过本轮（%s）', type(exc).__name__)
        incomplete.add(type(exc).__name__)
        inventory = {}
    if scan_issues is not None:
        scan_issues.update(incomplete)
    for sub in subs:
        if isinstance(sub, dict) and not _is_movie_sub(sub):
            for rule in _rules_of(sub):
                _INVENTORY_RELIABLE[(
                    str((context or {}).get('data_dir') or '.'),
                    sub.get('id'),
                    rule['target_provider'])] = not incomplete
    if not inventory:
        return inventory
    dirty = False
    _inv_memo = (context or {}).get('_chase_details', {})
    cache_context = dict(context or {}, _tmdb_cache_only=True)
    if '_tmdb_batch' not in cache_context:
        cache_context['_tmdb_batch'] = _read_tmdb_batch(context)
    # TMDB 电影和剧集的数字 ID 可相同，同一部剧也可以有多条订阅。
    for sub in subs:
        if not isinstance(sub, dict) or _is_movie_sub(sub):
            continue
        try:
            tmdb = int(sub.get('tmdb_id') or sub.get('external_id'))
        except (TypeError, ValueError):
            continue
        targets = [r['target_provider'] for r in _rules_of(sub)]
        for t in targets:
            seasons = {}
            for target in ([t, None] if len(targets) == 1 else [t]):
                for sn, es in inventory.get((tmdb, target), {}).items():
                    seasons.setdefault(sn, set()).update(es)
            # 库存季号乱标与候选同口径归一：S03E110 文件名在
            # TMDB 只有 1 季时记到 S01，与候选归一记账一致，
            # 不另建 S03 桶；集号重新计数疑似真新季保留原季，
            # 绝对集数（最小集高/整包跨度大）照常归一。
            # TMDB 读不到原样。
            if seasons:
                # 单季库存只用已有缓存，不为每个文件另发详情请求。
                inv_context = context if any(sn and sn >= 2 for sn in seasons) else cache_context
                _total, _counts, _last = _tmdb_total_counts(
                    _detail_for(
                        inv_context, sub,
                        lambda path: _page_req(
                            params or {}, path, timeout=3),
                        _inv_memo))
                if _total:
                    _mapped = {}
                    for _sn, _eps in seasons.items():
                        if not _eps:
                            continue
                        # 孤立的异常文件不抬高整个季的进度，也不删除原文件。
                        count = _counts.get(min(_sn or 1, _total))
                        anchor = _stock_anchor(_eps)
                        if _sn and _sn > _total and not anchor and _suspected_new_season(
                                min(_eps), max(_eps), _last) and _season_key(
                                    (sub.get('metadata') or {}).get('season') or sub.get('season')) != _sn:
                            continue
                        _eps = {e for e in _eps if not _episode_outlier(e, count, anchor)}
                        if not _eps:
                            continue
                        _ns = _range_season(_sn, min(_eps), max(_eps), _total, _last)
                        _mapped.setdefault(_ns, set()).update(_eps)
                    seasons = _mapped
            for season, eps in seasons.items():
                if not eps:
                    continue
                if landed is not None:
                    landed[(sub['id'], t, season)] = set(eps)
                # 落地销等待前先快照 pending 并判实证：同批
                # 其他集已落地、唯独中间集缺失靠它判定，
                # 记账销掉后就分不清同批已落地集
                import time as _time
                _now = _time.time() if now is None else now
                _buckets = [season] + ([None] if season == 1 else [])
                _pending_before = {}
                for _bk in _buckets:
                    _be = episodes.get(
                        _have_key(sub.get('id'), t, _bk))
                    if isinstance(_be, dict):
                        _pending_before.update(
                            _be.get('pending') or {})
                _evidence = set() if incomplete else \
                    _landing_evidence_missing(
                        eps, _pending_before, _now)
                key = _have_key(sub.get('id'), t, season)
                before = have.get(key, 0)
                have[key] = max(before, max(eps))
                _record_episodes(context, episodes, key, set(eps),
                                 stock_floor=before, landed=True, persist=persist)
                if progress is not None and \
                        max(eps) > progress.get(key, 0):
                    progress[key] = max(eps)
                    dirty = True
                # 库存对账（防虚标/未落地包漏集）：已记账转存但
                # 库存里没有、且低于库存最新集的集，超等待落地
                # 宽限（2小时）仍未落地才撤销记账挂回缺口优先补
                # （如标题写31-36集实际只落地E33），不许静默漏
                # 集；宽限内是115异步物化等待中，不撤销不挂缺口
                # 不重复转——除非同批其他集已落地销等待、库存
                # 有更高集且唯独中间集缺失（实证提前挂缺口，
                # 见 _landing_evidence_missing）。旧账无时间戳
                # 按超宽限处理。高于库存
                # 最新集的记账保留（可能还在整理/未播，不误杀）。
                _top = max(eps)
                _reconciled = False
                # 落地销等待：跨桶（季未知桶记的集库存认到也销）
                for _bk in _buckets:
                    _be = episodes.get(_have_key(sub.get('id'), t, _bk))
                    if isinstance(_be, dict):
                        for _e in eps:
                            if (_be.get('pending') or {}).pop(_e, None) is not None:
                                _reconciled = True
                for _bucket in ([] if incomplete else _buckets):
                    _bkey = _have_key(sub.get('id'), t, _bucket)
                    _ent = episodes.get(_bkey)
                    if not isinstance(_ent, dict):
                        continue
                    _pend = _ent.setdefault('pending', {})
                    _false = {e for e in _ent.get('eps') or []
                              if e and e != COMPLETE_UNKNOWN_EP
                              and e < _top and e not in eps
                              and (e in _evidence
                                   or not (_pend.get(e) and
                                           _now - float(_pend[e])
                                           <= LANDING_GRACE_SECONDS))}
                    if _false:
                        _ent['eps'] = set(_ent.get('eps') or []) - _false
                        for e in _false:
                            _pend.pop(e, None)
                        _reconciled = True
                if _reconciled and persist:
                    try:
                        _save_episodes(context, episodes)
                    except Exception:
                        pass
    if persist and dirty:
        try:
            _save_progress(context, progress)
        except Exception:
            pass
    return inventory



def _host_env(key):
    """读本体 user.env 已配值（TMDB Key 等）：只在容器内用、
    不写进插件包、不回显。"""
    v = os.environ.get(key) or ''
    if v:
        return v.strip()
    for p in ('/app/db/user.env', '/vol1/1000/TgtoDrive/db/user.env'):
        try:
            for line in Path(p).read_text(
                    encoding='utf-8', errors='ignore').splitlines():
                if line.startswith(key + '='):
                    return line.split('=', 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return ''


def _tmdb_direct(tmdb):
    """本体详情接口剥掉 next_episode_to_air/seasons（实测只回
    status/总季/总集），读本体已配 TMDB Key 直连 TMDB 补齐。
    next_episode_to_air 常滞后于实际播出（如已播 E30 仍指
    E29 昨天），过期/缺失时查当季集表，取首个 air_date>=今天
    的集作下次更新。拿不到返回 None，不编造、不抛错（错误体
    可能含 Key，绝不外带）。"""
    import datetime, json, urllib.parse, urllib.request
    key = _host_env('ENV_TMDB_API_KEY')
    if not key:
        return None
    base = (_host_env('ENV_TMDB_API_BASE_URL')
            or 'https://api.themoviedb.org/3').rstrip('/')

    def _get(path):
        url = '%s%s?api_key=%s&language=zh-CN' % (
            base, path, urllib.parse.quote(key))
        req = urllib.request.Request(
            url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.load(r)

    try:
        d = _get('/tv/%d' % tmdb)
    except Exception:
        return None
    if not isinstance(d, dict) or not d.get('status'):
        return None
    today = _today_cst()
    nxt = _next_episode(d)
    # 常查当季集表拿 upcoming 全表：下次更新要结合已入库进度
    # 跳过已入库集、同日多集合并，只靠 next_episode_to_air 单集
    # 会把已入库的今天集（如E31）当下次更新显示。
    season = (nxt or {}).get('season') or _ep_int(
        (d.get('last_episode_to_air') or {}).get('season_number')) \
        or _ep_int(d.get('number_of_seasons')) or 1
    upcoming = []
    season_final = None
    for _season in dict.fromkeys(
            [season, (nxt or {}).get('season')]):
        if not _season or (upcoming and _season == season):
            continue
        if upcoming:
            break
        try:
            eps = (_get('/tv/%d/season/%d' % (tmdb, _season))
                   or {}).get('episodes') or []
        except Exception:
            eps = []
        for e in eps:
            if not isinstance(e, dict):
                continue
            cand = _next_episode({'next_episode_to_air': {
                'air_date': e.get('air_date'),
                'season_number': e.get('season_number', _season),
                'episode_number': e.get('episode_number')}})
            if cand and cand['air_date'] >= today:
                upcoming.append(cand)
            # 季集表末集（集号最大且有播出日）：完结判定用它，
            # 不信滞后的 last_episode_to_air。
            if cand and (season_final is None or (
                    (cand['season'] or 0, cand['episode'] or 0)
                    > (season_final['season'] or 0,
                       season_final['episode'] or 0))):
                season_final = cand
    upcoming.sort(key=lambda c: (c['air_date'], c['season'] or 0,
                                 c['episode'] or 0))
    if not upcoming and nxt and nxt['air_date'] >= today:
        upcoming = [nxt]
    nxt = upcoming[0] if upcoming else None
    seasons = [
        {'season_number': _ep_int(e.get('season_number'), 999),
         'episode_count': _ep_int(e.get('episode_count'))}
        for e in d.get('seasons') or []
        if isinstance(e, dict) and _ep_int(e.get('season_number'), 999)
        and _ep_int(e.get('episode_count'))]
    return {'status': d.get('status'),
            'number_of_seasons': d.get('number_of_seasons'),
            'number_of_episodes': d.get('number_of_episodes'),
            'next_episode': nxt, 'upcoming': upcoming,
            'last_episode': _tmdb_last_episode(d),
            'season_final_episode': season_final,
            'last_air_date': d.get('last_air_date'),
            'seasons': seasons, 'direct': True}

_TMDB_MEMO = {}


def _merge_tmdb_cache(path, updates):
    """仅在提交时锁定，避免并行详情查询写回各自的过期副本。"""
    import json
    if not updates:
        return
    try:
        with _file_lock(path):
            try:
                current = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                current = {}
            if not isinstance(current, dict):
                current = {}
            for key, entry in updates.items():
                old = current.get(key)
                if not isinstance(old, dict) or (old.get('at') or 0) <= entry['at']:
                    current[key] = entry
            atomic(path, json.dumps(current, ensure_ascii=False).encode(), 0o600)
    except OSError:
        pass  # 详情缓存写失败不影响本轮使用



def _read_tmdb_batch(context):
    import json
    path = Path((context or {}).get('data_dir') or '.') / 'chase_tmdb.json'
    try:
        cached = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        cached = {}
    return {'cache': cached if isinstance(cached, dict) else {}, 'updates': {}, 'misses': set()}


def _tmdb_detail(context, sub, fetch):
    """经本体详情接口读 TMDB 状态/总季/总集，缓存 6 小时到
    data_dir（列表页/心跳不反复打接口）；读不到用旧缓存，
    都没有返回 {}（不停止、继续追）。"""
    import json, time
    tmdb = (sub or {}).get('tmdb_id') or (sub or {}).get('external_id')
    try:
        tmdb = int(tmdb)
    except (TypeError, ValueError):
        return {}
    media_type = (sub or {}).get('media_type') \
        or (sub or {}).get('entity_type') or 'tv'
    if media_type != 'tv':
        return {}
    path = Path((context or {}).get('data_dir') or '.') \
        / 'chase_tmdb.json'
    key = 'tv:%d' % tmdb
    memo = _TMDB_MEMO.get((str(path), key))
    if memo and time.time() - memo[0] < 600:
        return memo[1]
    batch = (context or {}).get('_tmdb_batch')
    if batch is not None and key in batch['misses']:
        return {}
    if batch is None:
        try:
            cache = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            cache = {}
    else:
        cache = batch['cache']
    ent = cache.get(key) if isinstance(cache, dict) else None
    if not isinstance(ent, dict):
        ent = {}

    def remember(value):
        stamp = time.time()
        _TMDB_MEMO[(str(path), key)] = (stamp, value)
        update = {'at': int(stamp), 'detail': value}
        if batch is None:
            _merge_tmdb_cache(path, {key: update})
        else:
            batch['updates'][key] = update
        return value

    # season_final_episode 显式空值=已尝试直连未拿到末集：
    # 1 小时内认缓存不反复打本体，超 1 小时重试、直连恢复
    # 能补全；有末集的完整缓存仍用 6 小时。
    if not isinstance(ent.get('detail'), dict):
        ent = {}
    _cached_detail = ent.get('detail') or {}
    _cache_ttl = 21600 if (_cached_detail.get(
        'season_final_episode')
        and _tmdb_season_counts(_cached_detail)) else 3600
    if _cached_detail.get('status') not in ('Ended', 'Canceled'):
        _cache_ttl = min(_cache_ttl, 3600)
        if (_next_episode(_cached_detail) or {}).get('air_date') == _today_cst():
            _cache_ttl = 900
    if ent.get('detail') and ent['detail'].get('status') \
            and 'upcoming' in ent['detail'] \
            and 'last_episode' in ent['detail'] \
            and 'season_final_episode' in ent['detail'] \
            and time.time() - (ent.get('at') or 0) < _cache_ttl:
        _TMDB_MEMO[(str(path), key)] = (time.time(), ent['detail'])
        return ent['detail']
    if (context or {}).get('_tmdb_cache_only'):
        return {}
    try:
        payload = fetch('/api/media/details/tmdb/tv/%d' % tmdb)
        detail = (payload.get('data') if isinstance(payload, dict)
                  else None) or {}
    except Exception:
        detail = {}
    if not isinstance(detail, dict) or not detail.get('status'):
        direct = _tmdb_direct(tmdb)
        if direct:
            return remember(direct)
        if batch is not None and not ent.get('detail'):
            batch['misses'].add(key)
        return ent.get('detail') or {}
    keep = {k: detail.get(k) for k in (
        'status', 'number_of_seasons', 'number_of_episodes')}
    keep['next_episode'] = _next_episode(detail)
    host_schedule = [item for raw in detail.get('upcoming') or []
                     if (item := _next_episode({'next_episode': raw})) and item.get('episode')]
    keep['last_episode'] = _tmdb_last_episode(detail)
    keep['last_air_date'] = detail.get('last_air_date')
    keep['seasons'] = [{'season_number': k, 'episode_count': v}
                       for k, v in _tmdb_season_counts(detail).items()]
    direct = _tmdb_direct(tmdb)
    if direct:
        # 直连偶尔只有当前季，保留本体提供的其它季集数。
        counts = {**_tmdb_season_counts(keep), **_tmdb_season_counts(direct)}
        keep = {**keep, **{k: v for k, v in direct.items()
                            if v not in (None, [], '')}}
        keep['seasons'] = [{'season_number': k, 'episode_count': v}
                           for k, v in sorted(counts.items())]
        if direct.get('status') in ('Ended', 'Canceled') and not direct.get('next_episode'):
            keep['next_episode'] = None
        keep['season_final_episode'] = direct.get(
            'season_final_episode')
        keep['upcoming'] = direct.get('upcoming') or (
            host_schedule if keep.get('status') not in ('Ended', 'Canceled') else []) or (
            [keep['next_episode']] if keep.get('next_episode') else [])
        keep['direct'] = True
    else:
        keep['upcoming'] = host_schedule or ([keep['next_episode']]
                            if keep.get('next_episode') else [])
        # 仅本体取数：末集显式记空值进缓存，跨进程不再每开
        # 一次页面就重打本体详情（1 小时后重试直连补全）。
        keep['season_final_episode'] = None
    return remember(keep)


def _derive_stopped_tmdb(context, subs_by_id, stopped, episodes,
                         fetch, persist=True):
    """存量派生（TMDB 路）：本体没标完结的全集包靠 TMDB
    权威状态对账——每季集数 seasons[].episode_count 逐季
    核，已转无缺口齐集的过去季停该季，整剧 Ended/末集播出
    过 24 小时真完结各季全齐才整停。已停止的也查：TMDB 总集
    变大自动恢复追更。读不到 TMDB 不停止不恢复。"""
    changed = False
    for sid, sub in (subs_by_id or {}).items():
        has_eps = any(s_ == sid and (ent or {}).get('eps')
                      for (s_, _t, _season), ent
                      in (episodes or {}).items())
        has_stop = any(k[0] == sid for k in (stopped or {}))
        if not has_eps and not has_stop:
            continue
        detail = _tmdb_detail(context, sub, fetch)
        if not detail:
            continue
        if _reactivate_stopped(sub, stopped, detail):
            changed = True
        # 存量误停自愈：多盘时一盘齐就记的停止，若 TMDB 集数
        # 能证明还有启用盘未齐套，撤销停止继续追缺的盘；
        # 集数证明不了（无每季/总集数据）不乱撤销。手动暂停
        # 的订阅不撤销自动停止，暂停状态原样保留。
        if sub.get('enabled') is False:
            continue
        _counts = _tmdb_season_counts(detail)
        _total_eps = _ep_int(detail.get('number_of_episodes')) or (
            sum(_counts.values()) if _counts else 0)
        for _key in [k for k in stopped if k[0] == sid]:
            _season = _key[1]
            if _season is not None and _counts.get(_season):
                if not _tmdb_covered(episodes, sid, _season,
                                     _counts[_season],
                                     _enabled_targets(sub),
                                     context=context):
                    stopped.pop(_key, None)
                    changed = True
            elif _season is None and _counts:
                if not all(_tmdb_covered(
                        episodes, sid, _sn, _counts[_sn],
                        _enabled_targets(sub), context=context)
                        for _sn in _counts):
                    stopped.pop(_key, None)
                    changed = True
            elif _season is None and _total_eps:
                _want = _season_key(
                    (sub.get('metadata') or {}).get('season')) or 1
                if not _tmdb_covered(episodes, sid, _want,
                                     _total_eps,
                                     _enabled_targets(sub),
                                     context=context):
                    stopped.pop(_key, None)
                    changed = True
        for season, ep in _tmdb_stops(sub, episodes, detail,
                                      context=context):
            if _mark_stopped(stopped, sid, season, ep):
                changed = True
    if persist and changed:
        try:
            _save_stopped(context, stopped)
        except Exception:
            pass
    return changed


def _season_moves(context, subs, progress, episodes, complete, quality, stopped,
                  fetch, memo):
    """先算完整迁移计划，避免改写 progress 后又拿新值判定其它账本。"""
    if fetch is None:
        return {}
    by_id = {str(k): v for k, v in subs.items()}
    keys = set(progress) | set(episodes) | set(complete) | set(quality)
    memo = {} if memo is None else memo
    plans = {}
    for key in keys:
        sid, target, season = key
        sub = by_id.get(str(sid))
        if not season or season < 2 or not sub or _is_movie_sub(sub):
            continue
        total, counts, last = _tmdb_total_counts(_detail_for(context, sub, fetch, memo))
        if not total or season <= total:
            continue
        eps = set((episodes.get(key) or {}).get('eps') or [])
        eps.update(x for x in map(_ep_int, (
            progress.get(key), complete.get(key), (quality.get(key) or {}).get('episode')))
                   if x and x != COMPLETE_UNKNOWN_EP)
        if not eps or _episode_outlier(max(eps), counts.get(total), 0) \
                or _range_season(season, min(eps), max(eps), total, last) == season:
            continue
        plans.setdefault(str(sid), (sub, total, set()))[2].add(key)
    # 停止状态没有网盘维度，同季多盘必须一致且不能与小集号证据冲突。
    for key, state in stopped.items():
        sid, season = key
        if str(sid) not in plans or not season:
            continue
        sub, total, move = plans[str(sid)]
        affected = {k for k in keys if str(k[0]) == str(sid) and k[2] == season}
        ep = _ep_int((state or {}).get('ep'))
        if affected and affected <= move and (not ep or ep > 30):
            move.add(key)
    return plans


def _heal_season_buckets(context, subs_by_id, progress, episodes,
                         complete, quality, stopped, fetch, memo=None, *, display=False):
    """确认绝对集号后合并；页面只改内存，检查轮先备份再落盘。"""
    plans = _season_moves(context, subs_by_id, progress, episodes, complete,
                          quality, stopped, fetch, memo)
    if not plans:
        return []
    data_dir = Path((context or {}).get('data_dir') or '.')
    files = [_progress_path(context), _episodes_path(context),
             _complete_path(context), _quality_path(context),
             _stopped_path(context)]
    existing = [f for f in files if f.exists()]
    if existing and not display:
        import shutil, time
        stamp = time.strftime('%Y%m%d%H%M%S')
        backup = data_dir / ('season_heal_backup_' + stamp)
        suffix = 1
        while backup.exists():
            suffix += 1
            backup = data_dir / ('season_heal_backup_%s_%d'
                                 % (stamp, suffix))
        try:
            backup.mkdir(parents=True)
            for f in existing:
                shutil.copy2(f, backup / f.name)
        except Exception:
            return ['季号账本自愈已暂停：合并前备份失败，未改账本']
    notes = []
    for sid_key, (sub, total, move) in sorted(plans.items()):
        for key in [k for k in progress
                    if k in move]:
            new_key = (key[0], key[1], total)
            progress[new_key] = max(progress.get(new_key, 0),
                                    progress.pop(key))
        for key in [k for k in episodes
                    if k in move]:
            ent = episodes.pop(key) or {}
            new_key = (key[0], key[1], total)
            old = episodes.get(new_key)
            if old is None:
                episodes[new_key] = ent
                continue
            old['eps'] = set(old.get('eps') or []) \
                | set(ent.get('eps') or [])
            pending = dict(old.get('pending') or {})
            for ep, ts in (ent.get('pending') or {}).items():
                pending[ep] = max(float(ts), pending.get(ep, 0))
            old['pending'] = pending
            if old.get('baseline') or ent.get('baseline') \
                    or 1 in old['eps']:
                old['baseline'] = True
                old['floor'] = 0
            else:
                # floor 取大：防合并后把存量已假设拥有的低集
                # 误判缺口重复花分
                old['floor'] = max(old.get('floor') or 0,
                                   ent.get('floor') or 0)
        for key in [k for k in complete
                    if k in move]:
            ep = complete.pop(key)
            new_key = (key[0], key[1], total)
            if new_key not in complete \
                    or (ep or 0) > (complete[new_key] or 0):
                complete[new_key] = ep
        for key in [k for k in quality
                    if k in move]:
            ent = quality.pop(key) or {}
            new_key = (key[0], key[1], total)
            old = quality.get(new_key)
            if old is None:
                quality[new_key] = ent
                continue
            per_ep = {}
            for src in (old, ent):
                for ep, qual in (src.get('eps') or {}).items() \
                        if isinstance(src.get('eps'), dict) else []:
                    ep_int = _ep_int(ep)
                    if ep_int and isinstance(qual, dict):
                        per_ep[str(ep_int)] = _best_quality(
                            [per_ep.get(str(ep_int)), qual])
                top_ep = _ep_int(src.get('episode'))
                if top_ep and str(top_ep) not in per_ep:
                    per_ep[str(top_ep)] = _quality_ent(
                        src, src.get('source', ''))
            best = _best_quality(
                [old, ent] + list(per_ep.values())) or old
            merged = dict(best)
            merged.pop('eps', None)
            merged['episode'] = max(old.get('episode') or 0,
                                    ent.get('episode') or 0)
            merged['complete_unknown'] = bool(
                best.get('complete_unknown'))
            merged['eps'] = per_ep
            quality[new_key] = merged
        for key in [k for k in stopped
                    if k in move]:
            ent = stopped.pop(key) or {}
            new_key = (key[0], total)
            old = stopped.get(new_key)
            if old is None:
                stopped[new_key] = ent
            else:
                ep = max(_ep_int(old.get('ep')) or 0,
                         _ep_int(ent.get('ep')) or 0)
                stopped[new_key] = {
                    **old, 'ep': ep or None,
                    'at': min([x for x in (old.get('at'),
                                           ent.get('at')) if x]
                              or [old.get('at')])}
        notes.append(
            '《%s》季号账本已自愈：已确认的绝对集号已合并'
            '到 S%02d（集数/进度/画质不丢，合并前已备份）'
            % (sub.get('title'), total))
    if display:
        return notes
    for save, store in ((_save_progress, progress),
                        (_save_episodes, episodes),
                        (_save_complete, complete),
                        (_save_quality, quality),
                        (_save_stopped, stopped)):
        try:
            save(context, store)
        except Exception:
            pass
    return notes



def _display_map_over_season(context, subs_by_id, progress, episodes,
                             complete, stopped, fetch, memo=None):
    """与任务使用相同的合并规则，只更新页面局部数据。"""
    _heal_season_buckets(context, subs_by_id, progress, episodes,
                         complete, {}, stopped, fetch, memo, display=True)


def _clear_sub_records(context, sid, *, cancelled=False):
    """纠错只清可重建记录，保留不确定的转存和未完成的栖影解锁。
    仅在确认取消订阅后清理该订阅的在途记录。始终先备份再改写。
    """
    import json, shutil, time
    data_dir = Path((context or {}).get('data_dir') or '.')
    ledger_files = [data_dir / name for name in (
        'hdhaven_ledger.json', 'pansou_ledger.json',
        'juying_ledger.json')]
    if cancelled:
        ledger_files.append(data_dir / 'transfer_checks.json')
    files = [_progress_path(context), _episodes_path(context),
             _complete_path(context), _quality_path(context),
             _stopped_path(context)] + ledger_files
    existing = [f for f in files if f.exists()]
    if existing:
        stamp = time.strftime('%Y%m%d%H%M%S')
        backup = data_dir / ('clear_records_backup_' + stamp)
        suffix = 1
        while backup.exists():
            suffix += 1
            backup = data_dir / ('clear_records_backup_%s_%d'
                                 % (stamp, suffix))
        backup.mkdir(parents=True)
        for f in existing:
            shutil.copy2(f, backup / f.name)
    removed = 0
    for load, save in ((_load_progress, _save_progress),
                       (_load_episodes, _save_episodes),
                       (_load_complete, _save_complete),
                       (_load_quality, _save_quality)):
        store = load(context)
        keys = [k for k in store if str(k[0]) == str(sid)]
        if keys:
            for k in keys:
                store.pop(k, None)
            save(context, store)
            removed += len(keys)
    stopped = _load_stopped(context)
    keys = [k for k in stopped if str(k[0]) == str(sid)]
    if keys:
        for k in keys:
            stopped.pop(k, None)
        _save_stopped(context, stopped)
        removed += len(keys)
    for path in ledger_files:
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            continue
        if not isinstance(doc, dict):
            continue
        field = 'sid' if path.name == 'transfer_checks.json' \
            else 'subscription_id'
        keys = [k for k, ent in doc.items()
                if isinstance(ent, dict)
                and str(ent.get(field)) == str(sid)
                and (cancelled or path.name != 'hdhaven_ledger.json'
                     or ent.get('transferred') is True)]
        if keys:
            for k in keys:
                doc.pop(k, None)
            _save_json_locked(path, doc)
            removed += len(keys)
    return removed


def _reactivate_stopped_early(context, subs_by_id, stopped, fetch):
    """追更开轮前先查已停止订阅的 TMDB 总集：变大先恢复，
    否则整停订阅根本进不了本轮、加集永远追不回来。"""
    changed = False
    for sid, sub in (subs_by_id or {}).items():
        if not any(k[0] == sid for k in (stopped or {})):
            continue
        detail = _tmdb_detail(context, sub, fetch)
        if detail and _reactivate_stopped(sub, stopped, detail):
            changed = True
    if changed:
        try:
            _save_stopped(context, stopped)
        except Exception:
            pass
    return changed


def _refresh_gaps(context, subs, episodes, landed, earlier, fetch):
    """本轮最终扫描优先。初查缺失、复查落地的集不得再次撤账。"""
    gaps = {}
    for key, previous in earlier.items():
        sid, target, season = key
        if sid not in subs or not _inventory_reliable(context, sid, target):
            continue
        seen = landed.get(key)
        if not seen:
            continue
        missing = previous - seen - _waiting_eps(episodes, sid, target, season)
        if missing:
            gaps[key] = missing

    if fetch is None:
        return gaps
    # 末集没有更高集可作参照。只处理明确超时且其余各集均已落地、
    # 官方已确认结束的季。普通最高集、未播集和不完整扫描继续保留。
    import time
    now = time.time()
    for key, seen in landed.items():
        sid, target, season = key
        sub = subs.get(sid) or {}
        if not (season and seen and sub.get('enabled')
                and _inventory_reliable(context, sid, target)):
            continue
        wanted = _season_key((sub.get('metadata') or {}).get('season'))
        if wanted and wanted != season:
            continue
        end = max(seen) + 1
        if end != len(seen) + 1 or end >= COMPLETE_UNKNOWN_EP:
            continue
        timestamps = [
            ((episodes.get((sid, target, sn)) or {}).get('pending') or {}).get(end)
            for sn in ([1, None] if season == 1 else [season])]
        stamp = max((float(v) for v in timestamps if v), default=0)
        if not stamp or now - stamp <= LANDING_GRACE_SECONDS:
            continue
        detail = _tmdb_detail(context, sub, fetch) or {}
        if _tmdb_season_counts(detail).get(season) != end:
            continue
        if (season, end) in _tmdb_stops(sub, episodes, detail, context=context):
            gaps.setdefault(key, set()).add(end)
    return gaps


def _apply_confirmed_missing(context, episodes, complete,
                             missing_map, persist=True):
    """库存确认缺集后清假记账：集数集合/等待/完结标记一并清，
    缺口账本才认得到、候选才按补缺口转，不被旧账当已齐跳过。
    本轮候选/账本重记会把假集加回来，调用方合并库存后再调
    一次兜底。返回是否变化。"""
    changed = False
    for (sid, target, season), missing in (missing_map or {}).items():
        if not missing:
            continue
        buckets = [season] + ([None] if season == 1 else [])
        for bucket in buckets:
            key = _have_key(sid, target, bucket)
            ent = (episodes or {}).get(key)
            if isinstance(ent, dict):
                before = set(ent.get('eps') or [])
                ent['eps'] = before - set(missing)
                for ep in missing:
                    (ent.get('pending') or {}).pop(ep, None)
                if ent['eps'] != before:
                    changed = True
            if complete is not None and key in complete:
                complete.pop(key, None)
                changed = True
    if changed and persist:
        try:
            _save_episodes(context, episodes)
        except Exception:
            pass
        if complete is not None:
            try:
                _save_complete(context, complete)
            except Exception:
                pass
    return changed


def _verify_stopped(context, subs, stopped, params, state,
                    state_path, fetch, manual, only_sub, now):
    """旧版误停存量核实：已整停订阅按间隔（或手动/单部显式
    请求）做一次只读库存核对，确认缺集才撤销对应季与整部
    自动停止、恢复追更补集；手动暂停（enabled 关）不碰。
    映射不完整/挂载断/无库存条目不撤账，等待落地宽限内
    不算缺集。核实时间记账本，心跳 5 分钟不反复全扫。
    返回 (提示行, 确认缺集 {(订阅,网盘,季): 集集合})。"""
    lines, missing_map = [], {}
    verify = state.get('stop_verify') if isinstance(
        state.get('stop_verify'), dict) else {}
    due_subs = []
    for sid in sorted(subs or {}):
        sub = subs[sid]
        if not sub.get('enabled') or _is_movie_sub(sub):
            continue
        if not _stop_whole(sub, stopped):
            continue
        try:
            iv = max(30, min(int(
                sub.get('interval_minutes') or 360), 10080))
        except (TypeError, ValueError):
            iv = 360
        last = int(verify.get(str(sid)) or 0)
        if manual or only_sub is not None or not last \
                or now - last >= iv * 60:
            due_subs.append(sub)
    if not due_subs:
        return lines, missing_map
    episodes = _load_episodes(context)
    progress = _load_progress(context)
    have = dict(progress)
    scan_issues = set()
    inventory = _merge_inventory(
        context, due_subs, have, episodes, progress=progress,
        params=params, scan_issues=scan_issues)
    for sub in due_subs:
        verify[str(sub['id'])] = int(now)
    state['stop_verify'] = verify
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        _save_json_locked(state_path, state)
    except Exception:
        pass
    if scan_issues:
        return lines, missing_map
    complete = _load_complete(context)
    stopped_changed = False
    for sub in due_subs:
        sid = sub['id']
        try:
            tmdb = int(sub.get('tmdb_id') or sub.get('external_id'))
        except (TypeError, ValueError):
            continue
        targets = _enabled_targets(sub)
        want = _season_key(
            (sub.get('metadata') or {}).get('season'))
        season_eps = {season: _ep_int((ent or {}).get('ep'))
                      for (s_, season), ent in stopped.items()
                      if s_ == sid and season is not None}
        whole_ep = _ep_int(
            (stopped.get((sid, None)) or {}).get('ep'))
        detail = {}
        if fetch is not None:
            try:
                detail = _tmdb_detail(context, sub, fetch) or {}
            except Exception:
                detail = {}
        counts = _tmdb_season_counts(detail)
        gap_seasons = set()
        for target in targets:
            inv = {}
            found = False
            keys = [(tmdb, target)] + (
                [(tmdb, None)] if len(targets) == 1 else [])
            for key in keys:
                if key in inventory:
                    found = True
                    for sn, eps in inventory[key].items():
                        inv.setdefault(sn, set()).update(eps)
            if not found:
                continue  # 无可靠库存映射，不凭空撤账
            if want:
                scopes = {want: whole_ep or season_eps.get(want)}
            elif counts:
                scopes = dict(counts)
            else:
                scopes = dict(season_eps)
                for (s_, t_, season), ent in episodes.items():
                    if s_ == sid and t_ == target \
                            and season is not None \
                            and (ent or {}).get('eps'):
                        scopes.setdefault(season, None)
            for season, expected_end in scopes.items():
                inv_eps = inv.get(season) or set()
                if not inv_eps:
                    continue  # 该季库存无条目，映射证明不了缺集
                ledger, floor, baseline = _effective_episodes(
                    episodes, sid, target, season)
                expected = (set(range(1, expected_end + 1))
                            if expected_end else set(ledger))
                if not baseline and floor:
                    expected = {e for e in expected if e > floor}
                missing = expected - inv_eps - _waiting_within(
                    episodes, sid, target, season)
                missing = {e for e in missing
                           if e and e != COMPLETE_UNKNOWN_EP}
                if missing:
                    missing_map.setdefault(
                        (sid, target, season), set()).update(missing)
                    gap_seasons.add(season)
        if gap_seasons:
            # 确认缺集本轮就补：清上次检查时间让到期门放行，
            # 不等下一个间隔（手动/单部本来就直达）
            last_check = state.get('last_check')
            if isinstance(last_check, dict):
                last_check.pop(str(sid), None)
            for key in [(sid, None)] + [
                    (sid, season) for season in gap_seasons] + (
                    [(sid, want)] if want else []):
                if stopped.pop(key, None) is not None:
                    stopped_changed = True
            eps_txt = '、'.join(
                'S%02dE%s' % (season, '、E'.join(
                    str(e) for e in sorted(missing_map.get(
                        (sid, t, season), []))))
                for season in sorted(gap_seasons) for t in targets
                if missing_map.get((sid, t, season)))
            lines.append(
                '《%s》库存核对发现缺集 %s，已撤销完结停止、'
                '恢复追更补集' % (sub.get('title'), eps_txt))
    if missing_map:
        _apply_confirmed_missing(
            context, episodes, complete, missing_map)
    if stopped_changed:
        try:
            _save_stopped(context, stopped)
        except Exception:
            pass
    return lines, missing_map


def _verify_not_due_missing(context, not_due_subs, stopped, params,
                            state, state_path, now):
    """未到期缺集立即补查（心跳正式轮）：未到间隔的启用剧集
    订阅也做库存对账，确认中间缺集（库存映射可靠、缺集低于
    库存最新集、不在等待落地宽限内）后不等间隔纳入本轮补查。
    手动暂停/已完结停止/电影不触发；扫描不完整或无库存条目
    不触发不撤账。只扫未到期订阅，无未到期不扫。同订阅同
    缺口集集合 30 分钟冷却（记 chase_state.json gap_trigger），
    缺口变化可再触发。页面展示不走这里、不写正式账本。
    返回 (提示行, 确认缺集 {(订阅,网盘,季): 集集合}, 触发订阅)。"""
    lines, missing_map, triggered = [], {}, []
    candidates = [
        sub for sub in (not_due_subs or [])
        if isinstance(sub, dict) and sub.get('enabled')
        and not _is_movie_sub(sub)
        and not _stop_whole(sub, stopped)]
    if not candidates:
        return lines, missing_map, triggered
    episodes = _load_episodes(context)
    progress = _load_progress(context)
    have = dict(progress)
    scan_issues = set()
    inventory = _merge_inventory(
        context, candidates, have, episodes, progress=progress,
        params=params, scan_issues=scan_issues, now=now)
    if scan_issues:
        return lines, missing_map, triggered
    complete = _load_complete(context)
    confirmed = {}
    records = state.get('gap_trigger') if isinstance(
        state.get('gap_trigger'), dict) else {}
    records_dirty = False
    for sub in candidates:
        sid = sub['id']
        try:
            tmdb = int(sub.get('tmdb_id') or sub.get('external_id'))
        except (TypeError, ValueError):
            continue
        targets = _enabled_targets(sub)
        want = _season_key(
            (sub.get('metadata') or {}).get('season'))
        stopped_seasons = _stopped_seasons(stopped, sid)
        per_sub = {}
        for target in targets:
            inv, found = {}, False
            keys = [(tmdb, target)] + (
                [(tmdb, None)] if len(targets) == 1 else [])
            for key in keys:
                if key in inventory:
                    found = True
                    for sn, eps in inventory[key].items():
                        inv.setdefault(sn, set()).update(eps)
            if not found:
                continue  # 无可靠库存映射，不凭空触发
            for season, inv_eps in inv.items():
                if not season:
                    continue  # S00 特别篇缺集不触发立即补查
                if want and season != want:
                    continue
                if season in stopped_seasons:
                    continue  # 该季已完结停止，不触发
                inv_eps = {e for e in inv_eps
                           if e and e != COMPLETE_UNKNOWN_EP}
                if not inv_eps:
                    continue
                # 中间缺集：库存集数跨度内、低于最新集的空洞；
                # 等待落地宽限内的集不算缺集
                missing = {e for e in range(min(inv_eps),
                                            max(inv_eps))
                           if e not in inv_eps}
                missing -= _waiting_eps(
                    episodes, sid, target, season, now=now)
                if missing:
                    per_sub.setdefault(
                        (sid, target, season), set()).update(missing)
        if not per_sub:
            continue
        for key, eps in per_sub.items():
            confirmed.setdefault(key, set()).update(eps)
        sig = ';'.join(
            '%s|%s|%s' % (target, season, ','.join(
                str(e) for e in sorted(eps)))
            for (_s, target, season), eps in sorted(
                per_sub.items(),
                key=lambda kv: (str(kv[0][1]), kv[0][2] or 0)))
        prev = records.get(str(sid))
        if isinstance(prev, dict) and prev.get('sig') == sig:
            try:
                prev_at = int(prev.get('at') or 0)
            except (TypeError, ValueError):
                prev_at = 0
            if prev_at and now - prev_at \
                    < GAP_TRIGGER_COOLDOWN_SECONDS:
                continue  # 同缺口冷却内，不重复触发
        records[str(sid)] = {'sig': sig, 'at': int(now)}
        records_dirty = True
        triggered.append(sid)
        for key, eps in per_sub.items():
            missing_map.setdefault(key, set()).update(eps)
        eps_txt = '、'.join(
            'S%02dE%s' % (season, '、E'.join(
                str(e) for e in sorted(per_sub.get(
                    (sid, t, season), []))))
            for season in sorted({k[2] for k in per_sub})
            for t in targets if per_sub.get((sid, t, season)))
        lines.append(
            '《%s》发现缺集 %s，立即补查（不等检查间隔）'
            % (sub.get('title'), eps_txt))
    if confirmed:
        # 清假记账（集数集合/等待/完结标记），候选按补缺口转
        _apply_confirmed_missing(
            context, episodes, complete, confirmed)
    if records_dirty:
        state['gap_trigger'] = records
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            _save_json_locked(state_path, state)
        except Exception:
            pass
    return lines, missing_map, triggered


def _manual_flag_path(context):
    return Path((context or {}).get('data_dir') or '.') \
        / 'manual_force.json'


def _peek_manual(context):
    """页面「立即追更」标记（10 分钟内有效）：手动全量与定时心跳区分，
    手动不受栖影间隔限制、也不冒充心跳。"""
    import json, time
    try:
        doc = json.loads(_manual_flag_path(context).read_text(
            encoding='utf-8'))
        return int(time.time()) - int(doc.get('at') or 0) < 600
    except Exception:
        return False


def _consume_manual(context):
    manual = _peek_manual(context)
    try:
        _manual_flag_path(context).unlink()
    except Exception:
        pass
    return manual


def _resolve_manual(params, context):
    """任务入口只消费一次手动标记，返回 (是否手动, 传给 chase_fix 的 params)。

    任务级 manual_force 参数优先于标记；无论用哪边，标记都在入口
    消费掉，不留给下一轮定时。run() 消费后带 _manual_flag_consumed
    内部标记调 chase_fix，chase_fix 不再二次消费（期间新点的
    「立即追更」留给下一轮）；直接调 chase_fix 时由它消费一次。"""
    params = dict(params or {})
    if params.get('_manual_flag_consumed'):
        return bool(params.get('manual_force')), params
    consumed = _consume_manual(context)
    if params.get('manual_force') is not None:
        manual = bool(params.get('manual_force'))
    else:
        manual = consumed
    params['manual_force'] = manual
    params['_manual_flag_consumed'] = True
    return manual, params


def _nonneg_int(value):
    """非负整数解析：合法返回 int，缺失/非法/负数/布尔/小数返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if value >= 0 and value.is_integer() else None
    if isinstance(value, str) and re.fullmatch(r'\+?\d+', value.strip()):
        return int(value.strip())
    return None


def _cap_value(value):
    """积分上限单级解析：未设置（None/空串）返回 None 不参与取最小；
    显式 0 保持 0；非法值返回 0（禁止付费，只放已确认免费/已解锁）。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    parsed = _nonneg_int(value)
    return parsed if parsed is not None else 0


def _effective_cap(values, default=10):
    """多级上限取最小：只有全部未设置才用默认值，任一级 0/非法即为 0。"""
    caps = [c for c in (_cap_value(v) for v in values) if c is not None]
    return min(caps) if caps else default


def _pref_dict(obj):
    pref = (obj or {}).get('preferences') if isinstance(obj, dict) else None
    return pref if isinstance(pref, dict) else {}


def _pref_cap(obj):
    """preferences 里的上限原值；preferences 本身畸形按非法值处理（禁付费）。"""
    if not isinstance(obj, dict):
        return None
    pref = obj.get('preferences')
    if pref is None:
        return None
    if not isinstance(pref, dict):
        return 'invalid'
    return pref.get('max_points')


def _rule_enabled(rule):
    if not isinstance(rule, dict):
        return False
    enabled = rule.get('enabled')
    if enabled is None:
        return True
    if enabled is False or enabled == 0 and not isinstance(enabled, bool):
        return False
    if isinstance(enabled, str) and enabled.strip().lower() in (
            'false', '0', 'no', 'off'):
        return False
    return True


def _rules_of(sub):
    """启用中的网盘规则（同网盘只取第一条）。

    区分旧订阅无规则与已有规则全部停用：rules 缺失/为空才补默认网盘
    （target_provider 或 115）；rules 非空但全部停用/无目标网盘时返回
    空列表，绝不补默认网盘转存。"""
    sub = sub if isinstance(sub, dict) else {}
    raw = sub.get('rules')
    if raw is None or raw == []:
        return [{'target_provider': sub.get('target_provider') or '115'}]
    if not isinstance(raw, list):
        return []
    seen, out = set(), []
    for rule in raw:
        if not _rule_enabled(rule):
            continue
        target = rule.get('target_provider')
        if not target or target in seen:
            continue
        seen.add(target)
        out.append(rule)
    return out


def _cap_for(sub, rule, global_cap=None):
    """有效积分上限 = min(全局, 订阅偏好, 网盘规则, 网盘偏好)，
    未设置的层级不参与；全未设置默认 10（全局未设置亦默认 10）。"""
    return _effective_cap([
        global_cap, _pref_cap(sub),
        (rule or {}).get('max_points') if isinstance(rule, dict) else None,
        _pref_cap(rule)])


# 分来源积分上限字段：留空继承该路原有效上限，填了只压该路
# （有效 = min(原有效上限, 分来源上限)，0 只放免费/已解锁）。
# 盘搜零分不设字段。字段用文本存留空，避免本体把空数字 coercion 成 0。
SOURCE_CAP_FIELDS = {'re0': 're0_max_points',
                     'hdhaven': 'hdhaven_max_points',
                     'juying': 'juying_max_points'}


def _source_cap(params, source):
    """分来源上限原值解析：留空/未设置返回 None（继承），
    显式 0 返回 0，非法值返回 0（禁止付费）。"""
    field = SOURCE_CAP_FIELDS.get(source)
    if not field:
        return None
    return _cap_value((params or {}).get(field))


def _cap_for_source(params, source, sub, rule, global_cap=None):
    """该路有效上限 = min(原有效上限, 分来源上限)；分来源留空
    不参与，原有效上限口径不变（栖影含全局，Re0/聚影为订阅/规则）。"""
    base = _cap_for(sub, rule, global_cap)
    own = _source_cap(params, source)
    return base if own is None else min(base, own)


def _truthy_flag(value):
    return value is True or value == 1 and not isinstance(value, bool) \
        or (isinstance(value, str)
            and value.strip().lower() in ('true', '1', 'yes'))


def _falsy_flag(value):
    return value is False or value == 0 and not isinstance(value, bool) \
        or (isinstance(value, str)
            and value.strip().lower() in ('false', '0', 'no'))


def _source_enabled(params, name, default):
    """来源开关归一：栖影/盘搜默认开、聚影/离线默认关；
    本体/旧设置可能存字符串 'true'/'false' 或 1/0，一律按
    真假标记判，不因类型不是 bool 就把已开的聚影当关闭
    （此前聚影 is not True、栖影 is False 判断不对称）。"""
    value = (params or {}).get(name, default)
    if value is None:
        return bool(default)
    if _truthy_flag(value):
        return True
    if _falsy_flag(value):
        return False
    return bool(default)


def _price_of(obj):
    """候选价格：返回 (标价或 None, 是否已解锁, 实际成本或 None)。

    价格未知标记优先于数值占位：points_known=false、price_state=unknown
    或备注「价格未知」时，哪怕 unlock_points 被序列化/裁剪成 0 也算未知
    （成本 None），须先查详情确认、仍未知不自动解锁。明确免费/付费
    标记与数值矛盾同样按未知处理。只有显式 unlock_points=0（且无未知
    标记）才算已确认免费，is_unlocked/price_state=owned 才算已解锁。"""
    obj = obj if isinstance(obj, dict) else {}
    state = str(obj.get('price_state') or '').strip().lower()
    owned = _truthy_flag(obj.get('is_unlocked')) or state == 'owned'
    price = _nonneg_int(obj.get('unlock_points')) \
        if 'unlock_points' in obj else None
    if owned:
        return price, True, 0
    remark = str(obj.get('remark') or '')
    if _falsy_flag(obj.get('points_known')) or state == 'unknown' \
            or '价格未知' in remark:
        return None, False, None
    if state == 'free':
        return (0, False, 0) if price in (None, 0) else (None, False, None)
    if state == 'paid':
        return (price, False, price) if price else (None, False, None)
    return price, False, price


def _haven_account_scope(token):
    """栖影账号隔离标识：与栖影插件 _account_scope 同算法
    （有效 Token 的 sha256 前 16 位，不落明文）。无 Token 返回 ''，
    表示无法确认账号，旧账本/队列一律不自动复用。"""
    token = str(token or '').strip()
    if not token:
        return ''
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _ledger_key(scope, slug):
    return '%s:%s' % (scope, slug) if scope else str(slug)


def _ledger_entry_scope(key, ent):
    """账本条目归属：条目 account_scope 优先，其次 scoped 键前缀；
    都没有是旧账本，归属不明返回 ''。"""
    if isinstance(ent, dict):
        scope = str(ent.get('account_scope') or '').strip()
        if scope:
            return scope
    prefix, sep, _rest = str(key or '').partition(':')
    if sep and re.fullmatch(r'[0-9a-f]{16}', prefix):
        return prefix
    return ''


def _ledger_entry_slug(key, ent):
    if isinstance(ent, dict) and ent.get('slug'):
        return str(ent['slug'])
    prefix, sep, rest = str(key or '').partition(':')
    if sep and re.fullmatch(r'[0-9a-f]{16}', prefix):
        return rest
    return str(key or '')


def _find_ledger(ledger, scope, slug):
    """按账号找账本条目：返回 (mine_key, mine_ent, foreign_ent)。

    mine 是当前账号条目（scoped 键或条目带当前 account_scope）；
    foreign 是同 slug 的归属不明旧条目或其它账号条目，只用于
    暂停自动复用/防重复扣分判断，绝不复用其链接。"""
    mine_key, mine_ent = None, None
    foreign_ent, foreign_scope = None, ''
    for key, ent in (ledger or {}).items():
        if not isinstance(ent, dict):
            continue
        if _ledger_entry_slug(key, ent) != str(slug):
            continue
        ent_scope = _ledger_entry_scope(key, ent)
        if scope and ent_scope == scope:
            mine_key, mine_ent = key, ent
        elif foreign_ent is None or (foreign_scope and not ent_scope):
            # 归属不明旧条目优先于已知其它账号，防重复扣分判断更严
            foreign_ent, foreign_scope = ent, ent_scope
    return mine_key, mine_ent, foreign_ent, foreign_scope


def _first_nonneg(payload, keys, nested_user=False):
    if not isinstance(payload, dict):
        return None
    for key in keys:
        value = _nonneg_int(payload.get(key))
        if value is not None:
            return value
    if nested_user and isinstance(payload.get('user'), dict):
        return _first_nonneg(payload['user'], keys)
    return None


def _balance_of(payload, include_points=False):
    """接口返回的实际余额；字段缺失/非法返回 None（不冒充 0）。"""
    keys = ['balance', 'points_balance', 'remaining_points',
            'points_remaining', 'user_points']
    if include_points:
        keys.append('points')
    return _first_nonneg(payload, keys, nested_user=True)


def _charged_of(payload):
    """接口确认的实际扣分；未返回返回 None（未确认，不拿标价冒充）。"""
    return _first_nonneg(payload, ['points_used', 'used_points',
                                   'charged_points', 'points_charged', 'points_spent',
                                   'deducted_points', 'cost_points'])


class _HavenError(RuntimeError):
    """栖影接口错误：definite=True 表示服务端明确拒绝（未扣分，可重试）；
    超时/断连/5xx/格式异常为结果不明，禁止盲目重新解锁。"""
    def __init__(self, message, status=None, definite=False):
        super().__init__(message)
        self.status = status
        self.definite = definite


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



@contextlib.contextmanager
def _file_lock(path):
    """账本/状态/历史并发写串行化，防读-改-写丢更新。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _save_json_locked(path, obj):
    import json
    with _file_lock(path):
        atomic(Path(path), json.dumps(obj, ensure_ascii=False).encode(), 0o600)


def _bad_code(code):
    """数值型业务码非 0/200 即失败（无 message 也算）；非数值码不臆断。"""
    if isinstance(code, bool):
        return False
    if isinstance(code, (int, float)):
        return code not in (0, 200)
    if isinstance(code, str) and code.strip().lstrip('-').isdigit():
        return code.strip() not in ('0', '200')
    return False


def _err_text(err):
    if isinstance(err, dict):
        return str(err.get('message') or err.get('error')
                   or err.get('code') or '')
    return str(err or '')


def _error_detail(doc, depth=0):
    """优先采用具体内层回执，不把整个响应或请求参数拼入日志。"""
    if depth > 4:
        return ''
    if isinstance(doc, str):
        return ' '.join(doc.split())
    if not isinstance(doc, dict):
        return ''
    for key in ('data', 'error', 'detail', 'message'):
        msg = _error_detail(doc.get(key), depth + 1)
        if msg and msg.lower() not in ('error', 'failed', '转存失败', '请求失败'):
            return msg
    return ''


def _http_error_text(exc, transfer=False):
    import json
    try:
        raw = exc.read(16385)
        if len(raw) > 16384:
            return ''
        text = raw.decode('utf-8', 'replace').strip()
        if text.startswith('<'):
            return ''
        if text.startswith(('{', '[', '"')):
            text = _error_detail(json.loads(text))
    except Exception:
        return ''
    if transfer:
        return _transfer_reason(text)
    if _is_dead_share_error(text):
        return _dead_reason(text)
    if re.search(r'<|authorization|cookie|secret|token|令牌|密钥', text, re.I):
        return ''
    return _display_text(text, 120)


# 分享本身已死（转存再试多少次都一样）才拉黑；超时/队列满/限流/
# 网络等临时失败不在此列，下轮照常重试。
_DEAD_SHARE_MARKERS = (
    '分享已取消', '已取消分享', '分享已失效', '分享失效',
    '分享不存在', '分享已删除', '分享已过期', '分享过期',
    '链接已失效', '链接不存在', '资源已删除', '文件已删除',
    'share cancelled', 'share canceled', 'share expired',
    'share not found')


def _dead_reason(exc):
    text = str(exc or '').lower()
    # 先去掉回执里附带的链接，防止 URL 里的失效字样或口令改变分类。
    text = re.sub(r'(?:https?://|magnet:|ed2k:|www\.)\S+', '', text)
    # 只认可明确的业务结论。口令、权限或连接异常不能证明链接失效。
    if re.search(r'或|可能|疑似|是否|无法|不能|未确认|不确定|并非|未必|不是|不代表|'
                 r'超时|网络|令牌|权限|鉴权|未授权|提取码错误|密码错误|'
                 r'\b(?:or|not sure|unknown|timeout|maybe|possibly)\b', text):
        return ''
    for marker in _DEAD_SHARE_MARKERS:
        if marker in text:
            return marker
    return ''


def _is_dead_share_error(exc):
    return bool(_dead_reason(exc))


class _TransferUnknown(RuntimeError):
    """请求可能已被本体接收，未获得明确结果。"""


def _transfer_reason(exc):
    # 只输出标准原因，禁止把上游拼接的链接、口令或请求头带入记录。
    text = str(exc or '')
    dead = _dead_reason(text)
    if dead:
        return dead
    for label in ('队列已满', '队列忙', '离线链接不支持', '不支持', '积分不足',
                  '余额不足', '空间不足', '容量不足', '提取码错误', '密码错误'):
        if label in text:
            return label
    reason = _issue_reason(text)
    return '' if reason == '请查看本体任务记录' else reason


def _transfer_unknown(exc):
    import http.client, json, urllib.error
    return (isinstance(exc, (_TransferUnknown, TimeoutError, ConnectionError,
                             urllib.error.URLError, json.JSONDecodeError,
                             http.client.IncompleteRead, http.client.RemoteDisconnected))
            or bool(re.search(r'超时|timed? ?out|bad gateway|gateway timeout|'
                              r'连接中断|连接重置|本体接口返回 5\d\d', str(exc), re.I)))


_DEAD_LINK_TTL = 30 * 86400  # 死链退避 30 天，过期自动放行复查
_DEAD_LINK_MAX = 500


def _dead_link_key(url):
    value = _dead_link_identity(url)
    return 'sha256:' + hashlib.sha256(value.encode()).hexdigest() if value else ''


def _dead_link_identity(url):
    """死链键：归一化分享链接（去提取码参数/尾斜杠，主机小写），
    同一分享换提取码写法也认得出。磁力按 infohash 归一。"""
    import urllib.parse
    text = str(url or '').strip()
    if not text:
        return ''
    low = text.lower()
    if low.startswith('magnet:'):
        m = re.search(r'btih:([a-z0-9]+)', low)
        return 'magnet:' + m.group(1) if m else low.split('&')[0]
    try:
        u = urllib.parse.urlsplit(text)
    except Exception:
        return low.rstrip('/')
    if not u.netloc:
        return low.rstrip('/')
    query = urllib.parse.urlencode([
        (k, v) for k, v in urllib.parse.parse_qsl(u.query)
        if k.lower() not in ('password', 'pwd', 'code', 'access_code')])
    return urllib.parse.urlunsplit(
        (u.scheme.lower(), u.netloc.lower(),
         u.path.rstrip('/'), query, ''))


def _dead_links_path(context):
    return Path((context or {}).get('data_dir') or '.') \
        / 'chase_dead_links.json'


def _load_dead_links(context, now=None):
    """读死链黑名单 {键: {at, reason}}，顺手清过期/超量旧条目；
    文件不存在/损坏/旧格式一律当空，不挡追更。"""
    import json, time
    now = int(now or time.time())
    try:
        doc = json.loads(_dead_links_path(context).read_text(
            encoding='utf-8'))
    except Exception:
        return {}
    if not isinstance(doc, dict):
        return {}
    out = {}
    for key, ent in doc.items():
        at = ent.get('at') if isinstance(ent, dict) else ent
        try:
            at = int(at or 0)
        except (TypeError, ValueError):
            continue
        if key and at and now - at < _DEAD_LINK_TTL:
            reason = _dead_reason(ent.get('reason')) if isinstance(ent, dict) else ''
            if isinstance(ent, dict) and ent.get('reason') and not reason:
                continue  # 老版本误判的超时、提取码等不再拦截
            if not re.fullmatch(r'sha256:[0-9a-f]{64}', key):
                key = _dead_link_key(key)
            out[key] = {'at': at, 'reason': reason}
    if len(out) > _DEAD_LINK_MAX:
        out = dict(sorted(out.items(),
                          key=lambda kv: kv[1]['at'],
                          reverse=True)[:_DEAD_LINK_MAX])
    # 旧版键是明文链接。仅在内容未被其他任务更新时迁移。
    if doc != out:
        path = _dead_links_path(context)
        try:
            with _file_lock(path):
                if json.loads(path.read_text(encoding='utf-8')) == doc:
                    atomic(path, json.dumps(out).encode(), 0o600)
        except (OSError, ValueError):
            pass
    return out


def _dead_link_blocked(dead, url):
    return bool(url) and _dead_link_key(url) in (dead or {})


def _mark_dead_link(context, dead, url, reason):
    """分享已死才记黑名单并落盘；返回是否已记。dead 为本轮
    内存副本，同步更新免得同轮重复试同一条。"""
    import time
    key = _dead_link_key(url)
    if not key or not _dead_reason(reason):
        return False
    dead[key] = {'at': int(time.time()), 'reason': _dead_reason(reason)}
    if len(dead) > _DEAD_LINK_MAX:
        for old in sorted(dead, key=lambda k: dead[k]['at'])[
                :len(dead) - _DEAD_LINK_MAX]:
            dead.pop(old, None)
    try:
        path = _dead_links_path(context)
        path.parent.mkdir(parents=True, exist_ok=True)
        _save_json_locked(path, dead)
    except Exception:
        pass
    return True


def _transfer_ranges(info, text=''):
    # (季, 起, 止)，季未知与第一季互认。未知全集覆盖本季，电影只按订阅。
    ranges = []
    segments = _segments_of(info, text)
    if len(segments) == 1 and segments[0].get('end') != COMPLETE_UNKNOWN_EP:
        season = _season_key(segments[0].get('season'))
        for ep in sorted(_candidate_episodes(info, text)):
            if ranges and ranges[-1][2] + 1 == ep:
                ranges[-1][2] = ep
            else:
                ranges.append([1 if season is None else season, ep, ep])
        if ranges:
            return ranges
    for seg in segments:
        end = _ep_int(seg.get('end')) or 0
        if end == COMPLETE_UNKNOWN_EP:
            end = 0
        start = (_ep_int(seg.get('start')) or end) if end else 0
        season = _season_key(seg.get('season'))
        ranges.append([1 if season is None else season, start, end])
    return ranges or [[1, 0, 0]]


def _original_ranges(info, text):
    original = (info or {}).get('_original_segments')
    if not original:
        return []
    return _transfer_ranges(dict(info, segments=original), text)


class _TransferChecks:
    """结果不明只暂停相交集数。真实库存补齐或用户核实失败后解除。"""
    def __init__(self, context, landed=None, subs=None, fetch=None, memo=None):
        self.path = Path((context or {}).get('data_dir') or '.') / 'transfer_checks.json'
        self.rows = self.read()
        self.mapped = {}
        # 旧版待核对只存当时的季号。运行时用本轮 TMDB 补一个映射，
        # 不覆写原始记录，也不把待核对当成已转存。
        if subs and fetch:
            for key, row in self.rows.items():
                sub = subs.get(row['sid'])
                ranges = row.get('original') or row['ranges']
                if not sub or not any(sn >= 2 for sn, _, _ in ranges):
                    continue
                total, _, last = _tmdb_total_counts(_detail_for(context, sub, fetch, memo))
                if total:
                    self.mapped[key] = [[_range_season(sn, a, b, total, last), a, b]
                                        for sn, a, b in ranges]
        if landed and self.rows:
            for key, row in list(self.rows.items()):
                if row.get('wash'):
                    continue  # 原版已在库，不能用集数判定洗版结果
                def covered(season, start, end):
                    k = (row['sid'], row['target'], season)
                    seen = landed.get(k, set())
                    if season == 1:
                        seen = seen | landed.get((*k[:2], None), set())
                    return end >= start > 0 and end - start < len(seen) and all(
                        e in seen for e in range(start, end + 1))
                if all(covered(*seg) for seg in self.mapped.get(key, row['ranges'])):
                    self.release(key)

    def read(self):
        import json
        try:
            rows = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}
        if not isinstance(rows, dict):
            raise ValueError('转存核对记录异常，请检查后重试')
        return rows

    def release(self, key):
        import json
        with _file_lock(self.path):
            rows = self.read()
            if key not in rows:
                return False
            rows.pop(key)
            atomic(self.path, json.dumps(rows).encode(), 0o600)
            self.rows.pop(key, None)
            return True

    def hold(self, sid, target, info, text, title, source, wash=False, *, url='', slug=''):
        import json, time, uuid
        item = dict(sid=sid, target=target, title=_display_text(title),
                    source=source, at=int(time.time()), wash=bool(wash),
                    ranges=_transfer_ranges(info, text), original=_original_ranges(info, text),
                    link_key=_dead_link_key(url),
                    haven_key=hashlib.sha256(str(slug).encode()).hexdigest() if slug else '',
                    episode=_range_text(info, text))
        key = uuid.uuid4().hex
        with _file_lock(self.path):
            rows = self.read()
            rows[key] = self.rows[key] = item
            atomic(self.path, json.dumps(rows).encode(), 0o600)

    def blocked(self, sid, target, info, text='', *, url='', slug=''):
        ranges = None
        for key, row in self.rows.items():
            if row['sid'] != sid or row['target'] != target:
                continue
            if url and row.get('link_key') and row['link_key'] == _dead_link_key(url):
                return True
            if slug and row.get('haven_key') == hashlib.sha256(str(slug).encode()).hexdigest():
                return True
            if ranges is None:
                ranges = _transfer_ranges(info, text) + _original_ranges(info, text)
            pending = row['ranges'] + (row.get('original') or []) + self.mapped.get(key, [])
            for season, start, end in ranges:
                for other, a, b in pending:
                    if season == other and (not end or not b or start <= b and a <= end):
                        return True
        return False


def _check_envelope(payload):
    """本体接口错误信封（HTTP 200 + success:false/code/message）必须抛错，
    不能被 .get('data') or [] 吞成空列表——否则令牌失效/无权限时
    追更页会误报「还没有订阅」。嵌套 data 里的 success/code/error
    同样是错误回执，不能当成功。成功信封原样返回。"""
    if isinstance(payload, dict):
        for node in (payload, payload.get('data')):
            if not isinstance(node, dict):
                continue
            if node.get('success') is False or node.get('ok') is False:
                raise RuntimeError(str(node.get('message')
                                       or _err_text(node.get('error'))
                                       or '本体接口返回失败，请检查令牌后刷新'))
            if _bad_code(node.get('code')):
                raise RuntimeError(str(node.get('message')
                                       or _err_text(node.get('error'))
                                       or '本体接口返回失败（code=%s）'
                                       % node.get('code')))
            err = node.get('error')
            # error 非空就是失败回执，带 data:{} / data:{...} 也一样，
            # 不能因 data 存在就当成功推进进度；仅 success:true 的
            # 警告型 error 放行。error 为空/None/0 不算。
            if _err_text(err) and node.get('success') is not True:
                raise RuntimeError(_err_text(err))
    return payload


def _check_transfer_receipt(payload):
    """转存/离线回执校验：HTTP 200 不等于转存成功。status=failed/
    error、transferred=false、message 明写失败的回执必须抛错，
    否则会记账已转存、以后永不重试。无错误标记的回执按成功。"""
    _check_envelope(payload)
    if isinstance(payload, dict):
        for node in (payload, payload.get('data')):
            if not isinstance(node, dict):
                continue
            st = str(node.get('status') or node.get('state')
                     or '').strip().lower()
            if st in ('failed', 'failure', 'error', 'err', 'rejected',
                      'cancelled', 'canceled', 'timeout'):
                raise RuntimeError(str(node.get('message')
                                       or _err_text(node.get('error'))
                                       or '转存失败（status=%s）' % st))
            if node.get('transferred') is False:
                raise RuntimeError(str(node.get('message')
                                       or '转存失败（transferred=false）'))
            msg = str(node.get('message') or '')
            if ('失败' in msg or '错误' in msg) and not any(
                    k in msg for k in ('已转存', '转存成功', '提交成功',
                                       '已提交')):
                raise RuntimeError(msg)
    return payload


def _search_left(params):
    """整轮检索剩余秒数；没设时限返回 None（单测/直调不限）。"""
    import time
    try:
        dl = float((params or {}).get('_search_deadline') or 0)
    except (TypeError, ValueError):
        dl = 0
    return (dl - time.time()) if dl else None


def _rows(payload, *keys):
    """从本体列表接口响应里取列表，兼容 data:[...] / data:{items:[...]} /
    {items:[...]} / 裸列表。取不到列表就抛错说明格式异常，
    不再静默当空列表（真空列表仍返回 []）。"""
    _check_envelope(payload)
    keys = keys or ('items', 'list', 'subscriptions', 'rows')
    data = payload.get('data') if isinstance(payload, dict) else payload
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
    if isinstance(payload, dict):
        for k in keys:
            if isinstance(payload.get(k), list):
                return payload[k]
    raise RuntimeError('本体接口返回格式异常（未找到订阅列表），'
                       '请刷新；仍异常请检查实用工具「追更订阅」里的令牌和本体版本')


def _today_cst():
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d')


def _sibling_haven_data_dirs(context):
    data_dir = Path((context or {}).get('data_dir') or '.')
    return (data_dir.parent.parent / 'ttd-hdhaven' / 'data',
            data_dir.parent / 'ttd-hdhaven' / 'data')


def _sibling_quota_exceeded(context, token=None, scope=None):
    """读栖影插件按账号额度熔断标记 quota.<scope>.json（与栖影
    _scoped_path 同一状态）：同账号今天额度满就整轮停计费接口；
    换号读新账号自己的标记，互不影响；旧无 scope 的 quota.json
    归属不明不复用。次日 date 不符自动恢复。"""
    import json
    if scope is None:
        scope = _haven_account_scope(token)
    if not scope:
        return False
    for haven_dir in _sibling_haven_data_dirs(context):
        cand = haven_dir / ('quota.%s.json' % scope)
        try:
            if json.loads(cand.read_text(
                    encoding='utf-8')).get('date') == _today_cst():
                return True
        except Exception:
            pass
    return False


def _mark_sibling_quota(context, scope):
    """追更撞到日额度时回写同一份按账号标记，栖影插件同账号
    随后也停计费。只写已存在的栖影 data 目录，不凭空建目录。"""
    import json, time
    if not scope:
        return
    for haven_dir in _sibling_haven_data_dirs(context):
        if haven_dir.is_dir():
            try:
                _save_json_locked(
                    haven_dir / ('quota.%s.json' % scope),
                    {'date': _today_cst(), 'at': int(time.time())})
            except Exception:
                pass
            return


def install_detail(app, package, data, remove):
    """把详情页按钮脚本注入本体首页；返回 (是否改动, 说明)。

    只动一对标记块和专有静态文件，改前备份首页到 data_dir。
    结构对不上就抛错且不修改，避免本体升级后注入到错误位置。
    """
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
    asset = None
    if not remove:
        asset = (package / NAME).read_bytes()
        if not asset.startswith(SIGN):
            raise RuntimeError("安装包资源不完整（缺详情页脚本）。")
        tag = (b'    <script src="/static/' + NAME.encode() + b'?v='
               + hashlib.sha256(asset).hexdigest()[:12].encode()
               + b'"></script>')
        # 快路：已注入且脚本未变，心跳每 5 分钟检查也不重写文件
        if prev == asset and match and tag in match.group():
            return False, "详情页「追更订阅」按钮已就绪。"
        markers = [b'media-work-detail-section', b'md-work-detail-actions',
                   b'data-md-action="monitor"']
        js = media.read_bytes() if media.is_file() else b''
        anchor = re.findall(
            rb'(?m)^[ \t]*<script src="[^"\n]*media_discovery\.js[^"\n]*"></script>[ \t]*\r?\n',
            clean)
        if len(anchor) != 1 or not all(k in js for k in markers) \
                or b'id="env-sections"' not in clean:
            raise RuntimeError(
                "当前 TTD 的详情页结构不匹配，未注入。适配基线为 v8.10.37；"
                "追更仍可在侧栏「追更订阅」页搜索添加。")
        after = clean.replace(
            anchor[0], anchor[0] + BEGIN + b'\n' + tag + b'\n' + END + b'\n')
    else:
        after = clean
    if before != after:
        data.mkdir(parents=True, exist_ok=True)
        backup = data / ('index-' + hashlib.sha256(before).hexdigest()[:16]
                         + '.html.bak')
        if not backup.exists():
            atomic(backup, before, 0o600)
        if backup.read_bytes() != before or index.read_bytes() != before:
            raise RuntimeError("模板已变化或备份校验失败，停止操作。")
    if remove:
        if after != before:
            atomic(index, after)
        if prev is not None:
            client.unlink()
        return (after != before or prev is not None), \
            "已移除详情页「追更订阅」按钮。订阅和定时任务不受影响。"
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
    return True, ("详情页「追更订阅」按钮已安装。请刷新 TTD 后打开任意"
                  "作品详情查看；若刷新后仍没有（模板缓存），重启 "
                  "TgtoDrive 容器一次再刷新。")


def ensure_detail(context, remove=False):
    """幂等注入详情页按钮；失败只返回说明，不挡追更主流程。"""
    context = context or {}
    if not context.get('plugin_dir') or not context.get('data_dir'):
        return False, ''
    try:
        return install_detail(Path('/app'), Path(context['plugin_dir']),
                              Path(context['data_dir']), remove)
    except Exception as exc:
        return False, '详情页按钮注入失败：%s' % exc


def _reset_saved_action(context):
    """手动跑完安装/移除后把保存的运行动作切回追更，防定时心跳跑错。"""
    import json
    try:
        path = _settings_path(context)
        doc = json.loads(path.read_text(encoding='utf-8'))
        params = doc.get('params') or {}
        if params.get('action') in ('install_detail', 'remove_detail'):
            params['action'] = 'fix'
            doc['params'] = params
            atomic(path, json.dumps(doc, ensure_ascii=False).encode(), 0o600)
    except Exception:
        pass


def _plugin_enabled(params):
    """追更总开关：默认开；只有明确关（false/0/no/off）才停。

    关掉后心跳与手动都不查不转：不调本体检索/栖影/解锁/转存。
    旧设置没有 enabled 字段按开处理，升级不改变原行为。"""
    value = (params or {}).get('enabled', True)
    if value is None:
        return True
    return not _falsy_flag(value) and not (
        isinstance(value, str)
        and value.strip().lower() in ('off', 'disabled'))


def _guard_path(context):
    return Path((context or {}).get('data_dir') or '.') / 'body_guard.json'


def _load_guard(context):
    """本体护栏账本：{订阅id: {enabled: 用户 intended 状态,
    caps: 原始积分上限快照}}。本体 transfer_mode 写 manual 会被
    服务端覆写成 auto 且 PATCH 改不回（2026-12-28 实测），只能
    把本体订阅停用（挡定时/run-due）+ 本体上限压 0（挡手动
    run 付费转存、仍产候选），原始上限和 intended 状态存这里，
    转存统一由插件按集数去重和原始上限执行。"""
    import json
    try:
        doc = json.loads(_guard_path(context).read_text(encoding='utf-8'))
    except Exception:
        doc = {}
    if not isinstance(doc, dict) or not isinstance(doc.get('subs'), dict):
        return {'subs': {}}
    return doc


def _save_guard(context, doc):
    path = _guard_path(context)
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_json_locked(path, doc)


def _cap_snapshot(sub):
    """原始上限快照：订阅偏好 + 各网盘规则顶层/偏好，原值保留
    （None=未设置走默认，非法值保留让上限解析禁付费）。"""
    def keep(v):
        return v if v is None or isinstance(v, (int, float, str)) \
            and not isinstance(v, bool) else str(v)
    rules = {}
    for r in (sub.get('rules') or []):
        if isinstance(r, dict) and r.get('target_provider'):
            rules[r['target_provider']] = {
                'top': keep(r.get('max_points')),
                'pref': keep(_pref_dict(r).get('max_points'))}
    return {'sub': keep(_pref_dict(sub).get('max_points')),
            'rules': rules}


def _snap_has_paid(snap):
    vals = [snap.get('sub')] + [
        v for r in (snap.get('rules') or {}).values()
        for v in (r.get('top'), r.get('pref'))]
    return any(v not in (None, 0, '0', '') for v in vals)


def _restore_caps(sub, snap):
    sub = dict(sub)
    pref = dict(_pref_dict(sub))
    if snap.get('sub') is None:
        pref.pop('max_points', None)
    else:
        pref['max_points'] = snap['sub']
    sub['preferences'] = pref
    rules = []
    for r in (sub.get('rules') or []):
        if not isinstance(r, dict):
            rules.append(r)
            continue
        r = dict(r)
        saved = (snap.get('rules') or {}).get(r.get('target_provider'))
        if saved:
            if saved.get('top') is None:
                r.pop('max_points', None)
            else:
                r['max_points'] = saved['top']
            rp = dict(_pref_dict(r))
            if saved.get('pref') is None:
                rp.pop('max_points', None)
            else:
                rp['max_points'] = saved['pref']
            r['preferences'] = rp
        rules.append(r)
    if rules:
        sub['rules'] = rules
    return sub


def _needs_guard(sub):
    if sub.get('enabled') is not False:
        return True
    if _pref_dict(sub).get('max_points') != 0:
        return True
    return any(isinstance(r, dict) and (
        r.get('max_points') != 0
        or _pref_dict(r).get('max_points') != 0)
        for r in (sub.get('rules') or []))


def _guard_patch_body(sub):
    """护栏 PATCH 体：只写需要改的字段。preferences 上限已 0
    不重写、rules 全部已 0 不带 rules——带 rules 重建规则会
    清掉本体去重基线，本体随后把已转集当新集 0 分重复转。"""
    body = {'enabled': False}
    if _pref_dict(sub).get('max_points') != 0:
        body['preferences'] = {**_pref_dict(sub), 'max_points': 0}
    raw_rules = [r for r in (sub.get('rules') or [])
                 if isinstance(r, dict)]
    if any(r.get('max_points') != 0
           or _pref_dict(r).get('max_points') != 0
           for r in raw_rules):
        body['rules'] = [{**r, 'max_points': 0,
                          'preferences': {**_pref_dict(r),
                                          'max_points': 0}}
                         for r in raw_rules]
    return body


def _enforce_guard(subs, patch, context, intended=None, caps=None, orders=None):
    """把本体订阅压成停用+上限0，返回内存里恢复 intended 状态
    与原始上限的订阅列表。patch(sid, body) 由调用方提供；
    intended/caps 为 {sid: 值} 显式覆盖（新增/编辑/暂停时）。
    护栏 PATCH 失败直接抛错：调用方不得在本体可能自动转存时
    继续检索转存。"""
    doc = _load_guard(context)
    store = doc['subs']
    out, updates, changes = [], {}, []
    for sub in subs or []:
        if not isinstance(sub, dict) or sub.get('id') is None:
            continue
        sid = sub['id']
        ent = store.get(str(sid)) or {}
        if intended is not None and sid in intended:
            want = bool(intended[sid])
        elif 'enabled' in ent:
            want = bool(ent['enabled'])
        else:
            want = bool(sub.get('enabled'))
        if caps is not None and sid in caps:
            snap = caps[sid]
        else:
            cur = _cap_snapshot(sub)
            # 本体现有非零上限（存量/用户在本体改过）以现值为准；
            # 本体已压 0 时用账本原始值，不把 0 当用户上限
            snap = cur if _snap_has_paid(cur) or not ent.get('caps') \
                else ent['caps']
        if _needs_guard(sub):
            changes.append((sid, _guard_patch_body(sub)))
        # 站点偏好只跟随本地订阅保存，不写入本体网盘规则。
        order = (orders or {}).get(sid, ent.get('source_order', ''))
        updated = dict(ent, enabled=want, caps=snap)
        if order:
            updated['source_order'] = order
        else:
            updated.pop('source_order', None)
        if updated != ent:
            updates[str(sid)] = updated
        fixed = _restore_caps(sub, snap)
        fixed['enabled'] = want
        fixed['source_order'] = order
        out.append(fixed)
    if updates:
        # 先记原始上限和启用状态。批量迁移中途断线时，已压成 0 的
        # 项目下一次仍能恢复原设置。并发修改相同订阅时停止并重新读取。
        import json
        path = _guard_path(context)
        with _file_lock(path):
            current = _load_guard(context)
            for key, val in updates.items():
                if current['subs'].get(key) not in (store.get(key), val):
                    raise RuntimeError('订阅设置已变化，请刷新后重试')
            current['subs'].update(updates)
            atomic(path, json.dumps(current, ensure_ascii=False).encode(), 0o600)
    if len(changes) >= 8:
        # 仅不同订阅的护栏写入有限并行，同一批失败后不再发下一批。
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i in range(0, len(changes), 4):
                jobs = [pool.submit(patch, sid, body) for sid, body in changes[i:i+4]]
                for job in jobs:
                    job.result()
    else:
        for sid, body in changes:
            patch(sid, body)
    return out


def _sub_due(sub, now=None):
    """本体 next_check_at 到期判断；缺失/解析不了按到期处理。"""
    import time
    from datetime import datetime, timezone
    raw = str(sub.get('next_check_at') or '').strip()
    if not raw:
        return True
    try:
        at = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.timestamp() <= (now or time.time())
    except Exception:
        return True


def _parse_at(raw):
    """时间转 epoch 秒：ISO 字符串或 epoch 秒/毫秒数字都认，
    解析不了返回 None。记录倒序/归轮统一用它，不因格式不同乱序。"""
    from datetime import datetime, timezone
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        v = float(raw)
        return v / 1000 if v >= 10 ** 12 else (v or None)
    raw = str(raw or '').strip()
    if not raw:
        return None
    if raw.replace('.', '', 1).isdigit():
        v = float(raw)
        return v / 1000 if v >= 10 ** 12 else (v or None)
    try:
        at = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.timestamp()
    except Exception:
        return None


def _write_heartbeat(context):
    """定时心跳时间戳：只证明定时计划在跑，不代表查过新集。"""
    try:
        import json as _j, time as _t
        _dd = Path((context or {}).get('data_dir') or '.')
        _dd.mkdir(parents=True, exist_ok=True)
        atomic(_dd / 'heartbeat.json',
               _j.dumps({'at': int(_t.time())}).encode())
    except Exception:
        pass



# 工具箱与侧栏共用持久化设置，宿主传入的默认值/旧快照不能冲掉
# 刚保存的显式 False、0 或留空继承。任务动作和临时标志仍按本次调用。
_SIDEBAR_KEYS = (
    'enabled', 'complete_auto_stop', 'offline_enabled', 'pansou_enabled',
    'juying_enabled', 'hdhaven_enabled', 're0_max_points',
    'juying_max_points', 'hdhaven_max_points', 'source_order')


def _settings_doc(context):
    import json
    try:
        doc = json.loads(_settings_path(context).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as exc:
        raise RuntimeError('设置文件读取失败，请检查 settings.json') from exc
    if not isinstance(doc, dict) or not isinstance(doc.get('params', {}), dict):
        raise RuntimeError('设置文件格式异常，请检查 settings.json')
    return doc


def _merged_params(params, context):
    doc = _settings_doc(context)
    saved = doc.get('params', {})
    merged = dict(saved)
    for k, v in (params or {}).items():
        if k in _SIDEBAR_KEYS and k in saved:
            continue
        if v not in (None, '') or k not in merged:
            merged[k] = v
    return merged


def _run_impl(params, context):
    context = context or {}
    params = _merged_params(params, context)
    action = params.get('action')
    if action in ('install_detail', 'remove_detail'):
        changed, msg = ensure_detail(context, remove=action == 'remove_detail')
        _reset_saved_action(context)
        if '注入失败' in msg or not msg:
            raise RuntimeError(msg or '详情页按钮操作失败：缺少插件目录信息。')
        return {"message": msg, "ui": [{"type": "alert", "text": msg, "style": {"tone": "success"}}]}
    _expire_stale_history(context)
    manual, params = _resolve_manual(params, context)
    # 先恢复详情页按钮注入，再判总开关/令牌：注入只是本地文件幂等
    # 修复、不发任何检索/解锁/转存请求；总开关关着或没填令牌时
    # 心跳也要把本体升级冲掉的按钮补回来，否则详情页入口一直没。
    changed, note = ensure_detail(context)
    if not _plugin_enabled(params):
        # 总开关关：零检索/解锁/转存请求。心跳只写时间戳证明
        # 定时在跑、不写追更记录冒充查过；手动明确提示已关闭。
        msg = '追更总开关已关闭，未查未转（到追更页「设置」打开总开关）'
        if changed and note:
            msg = msg + '\n' + note
        if manual:
            _record_history(context, msg,
                            run_id=params.get('_history_run_id'))
        else:
            _write_heartbeat(context)
        return {"message": msg, "ui": [{"type": "alert", "text": msg,
                                        "style": {"tone": "warning"}}]}
    if not str(params.get('token') or '').strip():
        # 心跳自动启用后未填令牌：只写心跳跳过，不每 5 分钟报错；
        # 手动立即追更明确提示填令牌。零检索/解锁/转存请求。
        msg = '未填 OpenAPI 令牌，心跳跳过（到实用工具「追更订阅」填令牌保存）'
        if changed and note:
            msg = msg + '\n' + note
        if manual:
            _record_history(context, msg,
                            run_id=params.get('_history_run_id'))
        else:
            _write_heartbeat(context)
        return {"message": msg, "ui": [{"type": "alert", "text": msg,
                                        "style": {"tone": "warning"}}]}
    try:
        msg = chase_fix(params, context)
    except Exception as exc:
        # 定时到期真检查后失败也落 1 条失败记录（未到期不落）；
        # 手动失败由 run() 带 run_id 写回同一条，不重复记。
        if not manual and params.get('_chase_ran'):
            _record_history(context, '检查失败：%s' % exc,
                            status='failed')
        raise
    if params.get('_source_timeouts'):
        msg += '\n' + '、'.join('%s部分查询超时' % x for x in params['_source_timeouts'])
    if changed and note:
        msg = msg + '\n' + note
    if not manual and not params.get('_due_check'):
        # 只有定时运行写心跳，手动检查不冒充定时自检
        _write_heartbeat(context)
    # 心跳未到期（本轮没有真检查的订阅）不写追更记录，
    # 只写心跳时间戳；手动/到期真检查/转存/失败照常记。
    if manual or params.get('_chase_ran'):
        # 定时混合轮次：记录里剔掉未到期/已停止行，只留真检查
        rec = msg if manual else '\n'.join(
            x for x in msg.splitlines()
            if '未到检查间隔' not in x and '已完结已停止' not in x)
        _record_history(context, rec, run_id=params.get('_history_run_id'),
                        groups=params.pop('_history_groups', None))
    _tone = 'warning' if _history_status(msg) in ('failed', 'partial') \
        else 'success'
    return {"message": msg, "ui": [{"type": "alert", "text": msg, "style": {"tone": _tone}}]}


def _acquire_run_lock(context, name='chase_run.lock'):
    """整轮追更跨进程互斥（flock）：心跳/手动/全部检查同时只跑
    一轮，防并发重复检索、重复解锁、重复转存。进程死了锁自动
    释放，不留僵尸锁。拿到返回 fd，被占返回 None。"""
    try:
        data_dir = Path((context or {}).get('data_dir') or '.')
        data_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(data_dir / name),
                     os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return None
        return fd
    except Exception:
        return -1  # 锁文件都建不了时不挡追更（退回旧行为）


_BULK_THRESHOLD = 32  # 仅决定执行方式，不限制订阅数量


def _can_detach(context):
    directory = context.get('plugin_dir')
    return bool(os.name == 'posix' and directory and context.get('data_dir')
                and (Path(directory) / 'plugin.py').is_file())


def _start_bulk_worker(params, context, fd, task):
    """一次性任务，继承 flock 文件描述符。参数不进命令行和持久文件。"""
    import json, subprocess, sys, tempfile
    boot = """
import importlib.util, json, signal, sys
signal.alarm(295)
spec = importlib.util.spec_from_file_location('chase_plugin', sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
params, ctx, task = json.load(sys.stdin)
if task == 'display':
    mod._refresh_display(params, ctx)
else:
    mod._run_impl(params, ctx)
"""
    ctx = {k: str(context[k]) for k in ('plugin_dir', 'data_dir')}
    with tempfile.TemporaryFile() as stream:
        stream.write(json.dumps([params, ctx, task]).encode())
        stream.seek(0)
        return subprocess.Popen(
            [sys.executable, '-c', boot, str(Path(ctx['plugin_dir']) / 'plugin.py')],
            stdin=stream, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, close_fds=True, pass_fds=(fd,))


def run(params, context):
    """入口：先抢整轮锁再跑；手动检查带心跳续命 running 记录；
    异常先把失败写回同一条记录再抛，不显示成完成/不丢记录。"""
    context = context or {}
    params = _merged_params(params, context)
    if params.get('action') in ('install_detail', 'remove_detail'):
        return _run_impl(params, context)
    fd = _acquire_run_lock(context)
    if fd is None:
        msg = '已有追更检查正在运行，本次未重复跑（结果看追更记录）'
        if params.get('_history_run_id'):
            _record_history(context, msg,
                            run_id=params.get('_history_run_id'),
                            status='skipped')
        elif not params.get('manual_force') and not _peek_manual(context):
            # 定时轮撞上手动检查：写心跳证明定时在跑；手动轮
            # 被挡不冒充心跳，手动标记留给下一轮消费
            _write_heartbeat(context)
        return {"message": msg, "ui": [{"type": "alert", "text": msg,
                                        "style": {"tone": "warning"}}]}
    # 大批量心跳不长占宿主的单操作锁。手动任务已有独立进程，
    # 不二次派发。父进程仅关闭自身副本，子进程退出时自动释放整轮锁。
    if (isinstance(fd, int) and fd >= 0 and _can_detach(context) and not params.get('_history_run_id')
            and not params.get('manual_force') and not params.get('_only_sub')
            and _plugin_enabled(params) and params.get('token')
            and len(_load_guard(context)['subs']) >= _BULK_THRESHOLD):
        try:
            _start_bulk_worker(params, context, fd, 'check')
        except (OSError, TypeError, ValueError, RuntimeError):
            pass  # 宿主不支持时保留当前锁，直接执行
        else:
            os.close(fd)
            return {'message': '定时检查已在后台启动，结果见追更记录'}
    stop = None
    try:
        rid = params.get('_history_run_id')
        if rid:
            import threading
            stop = threading.Event()
            _touch_running(context, rid)

            def _beat():
                while not stop.wait(20):
                    _touch_running(context, rid)
            threading.Thread(target=_beat, daemon=True,
                             name='chase-heartbeat').start()
        try:
            return _run_impl(params, context)
        except Exception as exc:
            if rid:
                _record_history(context, '检查失败：%s' % exc,
                                run_id=rid, status='failed')
            raise
    finally:
        if stop is not None:
            stop.set()
        if isinstance(fd, int) and fd >= 0:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except Exception:
                pass
            os.close(fd)

def _norm_title(text):
    return re.sub(r'[^0-9a-z\u4e00-\u9fff]+', '',
                  str(text or '').lower())


def _sub_year(sub):
    md = (sub or {}).get('metadata') or {}
    y = str(md.get('year') or (sub or {}).get('year') or '').strip()
    return y if re.fullmatch(r'\d{4}', y) else ''


def _sub_aliases(sub):
    md = (sub or {}).get('metadata') or {}
    out = []
    for v in (md.get('original_title'), (sub or {}).get('original_title'),
              md.get('aliases'), (sub or {}).get('aliases')):
        for a in (v if isinstance(v, (list, tuple)) else [v]):
            a = str(a or '').strip()
            if a and a != str((sub or {}).get('title') or '').strip() \
                    and a not in out:
                out.append(a)
    return out[:5]


_PANSOU_NON_VIDEO = re.compile(
    r'有[声聲](?:小[说說]|[书書劇剧]|版)|[广廣]播[剧劇]|[听聽][书書]|'
    r'[电電]子[书書]|音[频頻]版|(?<![a-z])audio[\s_-]*books?(?![a-z])|'
    r'\.(?:mp3|m4b|epub|azw3)(?![a-z0-9])', re.I)
_PANSOU_EP_MARK = re.compile(
    r'(?:更新?[至到]?)?第?(?:(?:S\d{1,3})?EP?\d{1,4}(?!\d)|\d{1,4}[集话話])', re.I)


def _pansou_mixed_titles(text, title):
    # 片名只在附带清单中命中，或另一个片名也标了集号。
    head, *rest = re.split(r'包含|包括|收录|收錄|附赠|附贈|合集|合輯', text, maxsplit=1)
    if rest and title not in _norm_title(head) and re.search(
            r'[\u4e00-\u9fff]{2,}[、,，/][\u4e00-\u9fff]{2,}', rest[0]):
        return True
    works = {_norm_title(t) for t in re.findall(r'《([^《》]+)》', text)}
    if any(title in w for w in works) and any(w and title not in w for w in works):
        return True
    parts = re.split(r'[、,，;；|｜+＋]', text)
    if len(parts) > 1:
        for part in parts:
            if title in _norm_title(part):
                continue
            marker = _PANSOU_EP_MARK.search(part)
            if not marker:
                continue
            prefix = part[:marker.start()].strip('【】[]《》:：.- ')
            if re.fullmatch(r'[\u4e00-\u9fff]{2,}', prefix) and not re.fullmatch(
                    r'(?:更新|连载|全集|共计|已更|最新|全季|完结|国漫|国语|中字)+', prefix):
                return True
    return False


def _pansou_skip_reason(sub, row, outer=None):
    """盘搜是全文命中，结构化集号可能属于合集里另一部作品。
    只筛待选资源；本体裁剪过的候选可能只剩 ID 和集号。"""
    title = _norm_title(sub.get('title'))
    if outer is None and (not title or title not in _norm_title(row.get('title'))):
        return '剧名不符'
    for item in (row, row.get('raw'), outer):
        if not isinstance(item, dict):
            continue
        if str(item.get('media_type') or '').lower() in ('audio', 'audiobook', 'ebook'):
            return '非视频资源'
        episode = item.get('episode')
        texts = [item.get(k) for k in ('title', 'name', 'remark', 'source_text', 'note')]
        if isinstance(episode, dict):
            texts.append(episode.get('source_text'))
        for value in texts:
            if not isinstance(value, str) or not value:
                continue
            text = re.sub(r'\s+', '', value)
            if _PANSOU_NON_VIDEO.search(text) or (text != value and _PANSOU_NON_VIDEO.search(value)):
                return '非视频资源'
            if title and title in _norm_title(text) and _pansou_mixed_titles(text, title):
                return '多部合集，集数归属不明'
    return ''


def _identity_sources(row, outer=None):
    """候选身份字段来源：条目本身、raw/metadata 嵌套、本体候选
    外层与 candidate 嵌套。只读 dict，缺失跳过。"""
    out = []
    for obj in (row, outer):
        if not isinstance(obj, dict):
            continue
        out.append(obj)
        for key in ('raw', 'metadata', 'candidate'):
            nested = obj.get(key)
            if isinstance(nested, dict):
                out.append(nested)
                meta = nested.get('metadata')
                if isinstance(meta, dict):
                    out.append(meta)
    return out


def _identity_field(sources, names):
    for src in sources:
        for name in names:
            value = src.get(name)
            if value not in (None, '', [], {}):
                return value
    return None


def _identity_year(sources):
    value = _identity_field(
        sources, ('year', 'release_year', 'first_air_year'))
    text = str(value or '').strip()
    if re.fullmatch(r'\d{4}', text):
        return text
    for name in ('release_date', 'first_air_date', 'air_date'):
        text = str(_identity_field(sources, (name,)) or '')
        if re.match(r'\d{4}', text):
            return text[:4]
    return ''


def _category_text(value):
    parts = []
    for item in value if isinstance(value, (list, tuple)) else [value]:
        if isinstance(item, dict):
            parts.append(str(item.get('name') or item.get('id')
                             or ''))
        elif item not in (None, ''):
            parts.append(str(item))
    return ' '.join(parts)


def _animation_state(sources, text=''):
    """动画/真人判定：True 动画、False 真人/电视剧、None 不明。
    结构化分类/类型/genre 优先；自由文本只认明确的真人版/
    电视剧版/动画版等标记，字段缺失返回 None 不误杀。"""
    for src in sources:
        for name in ('is_animation', 'is_anime', 'anime'):
            if isinstance(src.get(name), bool):
                return src[name]
    genre_ids = _identity_field(sources, ('genre_ids', 'genre_id'))
    if isinstance(genre_ids, (list, tuple)) and 16 in genre_ids:
        return True
    genre = ' '.join(_category_text(_identity_field(
        sources, (name,))) for name in ('genres', 'genre'))
    category = genre + ' ' + ' '.join(_category_text(
        _identity_field(sources, (name,))) for name in (
            'category', 'categories', 'media_category', 'tags'))
    if re.search(r'动画|動畫|动漫|動漫|番剧|番劇|animation|anime',
                 category, re.I):
        return True
    if re.search(r'真人|电视剧|電視劇|live[\s_-]*action',
                 category, re.I):
        return False
    if genre.strip():
        # 有明确 genre 且不含动画：按真人作品看。分类字段
        # （如电视剧/国产剧站点分类）不单独定性，防误杀动画。
        return False
    if re.search(r'真人版|真人剧|真人劇|电视剧版|電視劇版', text):
        return False
    if re.search(r'动画版|動畫版|动漫版|動漫版|番剧版|番劇版'
                 r'|动画剧|動畫劇', text):
        return True
    return None


def _identity_ok(sub, row, outer=None, require_title=False):
    """四路候选身份校验：返回 (ok, reason)，防同名串剧。
    候选 TMDB 与订阅明确不同直接拒；无 TMDB 精确命中时年份
    差>1 拒（防同名翻拍）；动画订阅候选明确带电视剧/真人版
    标记、或真人订阅候选明确带动画版标记拒。字段缺失不误杀：
    require_title 时（聚影全文命中）退回剧名/别名包含校验，
    其余来源（本体/Re0/栖影/盘搜已按订阅或剧名检索）只拦
    明确冲突，不因标题写法不同误杀。TMDB 精确命中免其余校验
    （繁简/别名写法不同不误杀）。"""
    row = row if isinstance(row, dict) else {}
    sources = _identity_sources(row, outer)
    want_tmdb = str((sub or {}).get('tmdb_id')
                    or (sub or {}).get('external_id') or '').strip()
    row_tmdb = str(_identity_field(
        sources, ('tmdb_id', 'tmdbId')) or '').strip()
    if want_tmdb.isdigit() and row_tmdb.isdigit():
        if want_tmdb == row_tmdb:
            return True, ''
        return False, 'TMDB不符'
    want_year, row_year = _sub_year(sub), _identity_year(sources)
    if want_year.isdigit() and row_year.isdigit() \
            and abs(int(want_year) - int(row_year)) > 1:
        return False, '年份不符'
    sub_state = _animation_state(_identity_sources(sub))
    if sub_state is not None:
        cand_state = _animation_state(
            sources, _candidate_text(row)
            + ' ' + _candidate_text(outer or {}))
        if cand_state is not None and cand_state != sub_state:
            return False, '动画/真人版不符'
    if not require_title:
        return True, ''
    title = _norm_title((sub or {}).get('title'))
    hay = ''.join(_norm_title(_identity_field(sources, (name,)))
                  for name in ('title', 'movie_title', 'name',
                               'original_title'))
    if title and title in hay:
        return True, ''
    for alias in _sub_aliases(sub):
        if _norm_title(alias) and _norm_title(alias) in hay:
            return True, ''
    return False, '剧名不符'


def _juying_identity_ok(sub, row):
    """聚影条目身份校验（兼容旧入口）：聚影是全文命中，
    无身份字段时退回剧名/别名包含校验。"""
    return _identity_ok(sub, row, require_title=True)


def _ledger_identity(sub, ent):
    """存量账本串剧核对：返回 (可否重放记账, 提示)。
    账本 TMDB 与订阅明确不同是串剧账，不重放污染进度、只
    提示人工核对，不自动猜归属；只有标题对不上（可能是改名/
    别名）只提示、照常重放，不自动删账。"""
    if not sub or not isinstance(ent, dict):
        return True, ''
    want_tmdb = str(sub.get('tmdb_id')
                    or sub.get('external_id') or '').strip()
    ent_tmdb = str(ent.get('tmdb_id') or '').strip()
    title = str(ent.get('subscription_title') or '').strip()
    if want_tmdb.isdigit() and ent_tmdb.isdigit() \
            and want_tmdb != ent_tmdb:
        return False, ('《%s》发现疑似串剧账（账本 TMDB 与订阅'
                       '不符%s），未自动处理，请人工核对'
                       % (sub.get('title'),
                          '，账本标题《%s》' % title if title else ''))
    if title:
        names = {_norm_title(sub.get('title'))} | {
            _norm_title(a) for a in _sub_aliases(sub)}
        if _norm_title(title) not in names and not any(
                name and name in _norm_title(title)
                for name in names):
            return True, ('《%s》账本标题《%s》与订阅对不上，'
                          '疑似串剧账，未自动处理，请人工核对'
                          % (sub.get('title'), title))
    return True, ''


def _search_timeout():
    return {'rows': [], 'skipped': '查询超时，等待续查', 'resume': True}


def _search_error(exc, params):
    if isinstance(exc, TimeoutError) or isinstance(getattr(exc, 'reason', None), TimeoutError):
        if (_search_left(params) or 0) <= 1:
            return dict(_search_timeout(), sent=True)
    return {'rows': [], 'error': str(exc)}


def _collect_search(parts, ids, deadline, labels):
    """慢路只跳过还没交付的订阅。快照之后的迟到结果不能修改本轮。"""
    import time
    from concurrent.futures import TimeoutError
    result = {}
    for key, (future, partial, closed) in parts.items():
        try:
            rows = future.result(timeout=max(0.1, deadline - time.time()))
        except Exception as exc:
            closed.set()
            rows = partial.copy()
            for sid in ids[key]:
                rows.setdefault(sid, _search_timeout() if isinstance(exc, TimeoutError)
                                else {'rows': [], 'error': '检索任务异常'})
        if any(v.get('resume') for v in rows.values()):
            labels.append(SOURCE_LABELS[key])
        result[key] = rows
    return result


def _search_closed(params):
    event = params.get('_closed')
    return event is not None and event.is_set()


def _pansou_fetch(params, context, subs, req, manual):
    """盘搜检索（与 Re0/栖影同轮并行）：经本体 resources/search
    查 plugin:ttd-pansou:pansou，集数由本体结构化返回。
    按订阅间隔到期才查、30 分钟缓存，手动强制；报错只记
    该部失败，不影响其他来源。返回 {sid: {rows,error,skipped}}。"""
    import json, time
    from concurrent.futures import ThreadPoolExecutor, as_completed
    if not _source_enabled(params, 'pansou_enabled', True):
        return {}
    data_dir = Path((context or {}).get('data_dir') or '.')
    state_path = data_dir / 'pansou_state.json'
    try:
        state = json.loads(state_path.read_text(encoding='utf-8'))
    except Exception:
        state = {}
    if not isinstance(state, dict):
        state = {}
    last_check = state.get('last_check') if isinstance(
        state.get('last_check'), dict) else {}
    cache = state.get('cache') if isinstance(
        state.get('cache'), dict) else {}
    now = int(time.time())
    out = params.get('_partial', {})
    todo = []
    for sid in subs:
        sub = subs[sid]
        if not sub.get('enabled'):
            continue
        if not any(r['target_provider'] in ('115', '123', 'guangya')
                   for r in _rules_of(sub)):
            out[sid] = {'rows': [], 'skipped': '盘搜只查 115/123/光鸭，'
                        '本订阅网盘不在内'}
            continue
        try:
            interval = max(30, min(int(
                sub.get('interval_minutes') or 360), 10080))
        except (TypeError, ValueError):
            interval = 360
        force_search = (manual or sid in params.get('_resume', ())
                        or sid in params.get('_gap_recheck', ()))
        hit = {} if force_search else cache.get(str(sid)) or {}
        if not manual and hit.get('rows') is not None and now - int(
                hit.get('at') or 0) < 1800:
            out[sid] = {'rows': hit['rows'], 'cached': True}
            continue
        if not force_search and now - int(last_check.get(str(sid)) or 0) \
                < interval * 60:
            out[sid] = {'rows': [], 'skipped':
                        '未到检查间隔（每%d分钟查），本轮未查' % interval}
            continue
        todo.append(sid)

    def fetch(sid):
        sub = subs[sid]
        _left = _search_left(params)
        if _left is not None and _left <= 0:
            return sid, _search_timeout()
        body = {'title': sub.get('title') or '',
                'media_type': sub.get('media_type') or 'tv',
                'sources': ['plugin:ttd-pansou:pansou']}
        tmdb = sub.get('tmdb_id') or sub.get('external_id')
        try:
            body['tmdb_id'] = int(tmdb)
        except (TypeError, ValueError):
            pass
        try:
            resp = req('/api/media/resources/search', 'POST', body)
        except Exception as exc:
            return sid, _search_error(exc, params)
        data = resp.get('data') if isinstance(resp, dict) else None
        if not isinstance(data, dict):
            return sid, {'rows': [], 'error': '盘搜返回格式异常'}
        errs = data.get('errors') or []
        if errs:
            err = errs[0] if isinstance(errs[0], dict) else {}
            return sid, {'rows': [], 'error': str(
                err.get('error') or err.get('code') or errs)}
        return sid, {'rows': data.get('items') or []}

    if todo:
        with ThreadPoolExecutor(max_workers=min(4, len(todo))) as ex:
            futures = [ex.submit(fetch, sid) for sid in todo]
            for future in as_completed(futures):
                sid, res = future.result()
                out[sid] = res
                if not res.get('error') and not res.get('skipped'):
                    last_check[str(sid)] = now
                    cache[str(sid)] = {'at': now, 'rows': res['rows']}
        if _search_closed(params):
            return out
        if len(cache) > 30:
            for k in sorted(cache, key=lambda k: cache[k].get(
                    'at', 0))[:-30]:
                cache.pop(k, None)
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            _save_json_locked(state_path, {
                'last_check': last_check, 'cache': cache})
        except Exception:
            pass
    return out


def _juying_provider(row):
    """聚影条目网盘：本体补齐的 provider 优先，否则按链接域名判
    115/123/光鸭；磁力/电驴返回 offline，认不出返回空。"""
    row = row if isinstance(row, dict) else {}
    url = str(row.get('share_url') or row.get('url')
              or row.get('link') or '').strip()
    low = url.lower()
    if low.startswith(('magnet:', 'ed2k:')):
        return 'offline', url
    prov = str(row.get('provider') or row.get('target_provider')
               or '').strip().lower()
    if prov in ('115', '123', 'guangya'):
        return prov, url
    host = low.split('/')[2] if '://' in low else ''
    if '115.com' in host or '115cdn' in host:
        return '115', url
    if 'guangyapan.com' in host or 'guangya' in host:
        return 'guangya', url
    if any(d in host for d in ('123pan.com', '123pan.cn',
                               '123865.com', '123912.com',
                               '123952.com')):
        return '123', url
    return '', url


def _juying_fetch(params, context, subs, req, manual):
    """聚影检索：经本体 resources/search 查
    plugin:ttd-juying:juying，串行单并发防限流（聚影规范
    同时最多 1 请求）；按订阅间隔到期才查、30 分钟缓存，
    手动强制。没填 Key（未配置/unauthorized）记跳过不刷屏，
    报错只记该部，不影响其他来源。接 115/123/光鸭。"""
    import json, time
    if not _source_enabled(params, 'juying_enabled', False):
        return {}
    data_dir = Path((context or {}).get('data_dir') or '.')
    state_path = data_dir / 'juying_state.json'
    try:
        state = json.loads(state_path.read_text(encoding='utf-8'))
    except Exception:
        state = {}
    if not isinstance(state, dict):
        state = {}
    last_check = state.get('last_check') if isinstance(
        state.get('last_check'), dict) else {}
    cache = state.get('cache') if isinstance(
        state.get('cache'), dict) else {}
    now = int(time.time())
    out, todo = params.get('_partial', {}), []
    for sid in subs:
        sub = subs[sid]
        if not sub.get('enabled'):
            continue
        if not any(r['target_provider'] in ('115', '123', 'guangya')
                   for r in _rules_of(sub)):
            out[sid] = {'rows': [], 'skipped': '聚影只查 115/123/光鸭，'
                        '本订阅网盘不在内'}
            continue
        try:
            interval = max(30, min(int(
                sub.get('interval_minutes') or 360), 10080))
        except (TypeError, ValueError):
            interval = 360
        force_search = (manual or sid in params.get('_resume', ())
                        or sid in params.get('_gap_recheck', ()))
        hit = {} if force_search else cache.get(str(sid)) or {}
        if not manual and hit.get('rows') is not None and now - int(
                hit.get('at') or 0) < 1800:
            out[sid] = {'rows': hit['rows'], 'cached': True}
            continue
        if not force_search and now - int(last_check.get(str(sid)) or 0) \
                < interval * 60:
            out[sid] = {'rows': [], 'skipped':
                        '未到检查间隔（每%d分钟查），本轮未查' % interval}
            continue
        todo.append(sid)
    # 串行逐部查，绝不并发（聚影单并发规范）；整轮检索时限
    # 到期就停，剩余部记超时跳过，不串行拖过时限
    started = time.monotonic()
    for _i, sid in enumerate(todo):
        _left = _search_left(params)
        # 根据已经完成的串行请求估时，不在最后半个请求时强行发起。
        mean = (time.monotonic() - started) / _i if _i else 0
        if _search_closed(params) or (_left is not None and _left <= mean):
            for _sid in todo[_i:]:
                out[_sid] = _search_timeout()
            break
        sub = subs[sid]
        body = {'title': sub.get('title') or '',
                'media_type': sub.get('media_type') or 'tv',
                'sources': ['plugin:ttd-juying:juying']}
        tmdb = sub.get('tmdb_id') or sub.get('external_id')
        try:
            body['tmdb_id'] = int(tmdb)
        except (TypeError, ValueError):
            pass
        # 年份+别名（原名）一并传，聚影据此打分/排除同名翻拍；
        # 本体不透传时聚影条目身份校验仍兜底
        if _sub_year(sub):
            body['year'] = _sub_year(sub)
        if _sub_aliases(sub):
            body['aliases'] = _sub_aliases(sub)
        try:
            resp = req('/api/media/resources/search', 'POST', body)
        except Exception as exc:
            out[sid] = _search_error(exc, params)
            continue
        data = resp.get('data') if isinstance(resp, dict) else None
        if not isinstance(data, dict):
            out[sid] = {'rows': [], 'error': '聚影返回格式异常'}
            continue
        errs = data.get('errors') or []
        if errs:
            err = errs[0] if isinstance(errs[0], dict) else {}
            text = str(err.get('error') or err.get('message') or err.get('code')
                       or err.get('error_code') or errs)
            low = ('%s %s %s %s' % (text, err.get('code'), err.get('error_code'),
                                    err.get('message'))).lower()
            limit = _limit_kind(low)
            if limit:
                out[sid] = {'rows': [], 'error': limit,
                            'retry_after': _nonneg_int(err.get('retry_after'))}
                continue
            if any(k in low for k in ('unauthorized', 'api_key',
                   'api key', 'not_configured', '未配置', '未填',
                   'no_key', 'missing_key')):
                out[sid] = {'rows': [], 'skipped':
                            '聚影未填 Key，跳过'}
            else:
                out[sid] = {'rows': [], 'error': text}
            continue
        rows = data.get('items') or []
        out[sid] = {'rows': rows}
        last_check[str(sid)] = now
        cache[str(sid)] = {'at': now, 'rows': rows}
    if todo:
        if _search_closed(params):
            return out
        if len(cache) > 30:
            for k in sorted(cache, key=lambda k: cache[k].get(
                    'at', 0))[:-30]:
                cache.pop(k, None)
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            _save_json_locked(state_path, {
                'last_check': last_check, 'cache': cache})
        except Exception:
            pass
    return out


def _hdhaven_prefetch(params, context, subs, req, manual):
    """栖影预取：与 Re0/盘搜同轮并行查栖影候选，供多路统一排序
    （补缺口优先、最新集优先、同集高画质优先），避免串行先转付费/旧集。
    只预取到期订阅，子预算/额度口径与 hdhaven_chase 一致并
    先行计数；预取不到返回 {}，由 hdhaven_chase 原路报告。"""
    import json, time
    from concurrent.futures import ThreadPoolExecutor, as_completed
    if not _source_enabled(params, 'hdhaven_enabled', True):
        return {}
    if not _hdhaven_relay_available():
        return {}
    token = _hdhaven_token(params, context)
    if not token:
        return {}
    scope = _haven_account_scope(token)
    if _sibling_quota_exceeded(context, scope=scope):
        return {}
    try:
        budget = int(params.get('hdhaven_daily_budget') or 100)
    except (TypeError, ValueError):
        budget = 100
    if budget <= 0:
        budget = 100
    data_dir = Path((context or {}).get('data_dir') or '.')
    state_path = data_dir / 'hdhaven_state.json'
    try:
        state_doc = json.loads(state_path.read_text(encoding='utf-8'))
    except Exception:
        state_doc = {}
    if not isinstance(state_doc, dict):
        state_doc = {}
    accounts = state_doc.get('accounts')
    if not isinstance(accounts, dict):
        accounts = {}
        state_doc['accounts'] = accounts
    state = accounts.get(scope)
    if not isinstance(state, dict):
        state = {}
        accounts[scope] = state
    if state.get('quota_date') != _today_cst():
        state['quota_date'] = _today_cst()
        state['quota_used'] = 0
    if not isinstance(state.get('last_check'), dict):
        state['last_check'] = {}
    if not isinstance(state.get('cache'), dict):
        state['cache'] = {}
    now = int(time.time())
    todo = []
    _cached = {}
    for sid in subs:
        sub = subs[sid]
        if not sub.get('enabled'):
            continue
        if not (sub.get('tmdb_id') or sub.get('external_id')):
            continue
        if not any(r['target_provider'] in ('115', '123', 'guangya')
                   for r in _rules_of(sub)):
            continue
        try:
            interval = max(30, min(int(
                sub.get('interval_minutes') or 360), 10080))
        except (TypeError, ValueError):
            interval = 360
        force = (manual or sid in params.get('_resume', ())
                 or sid in params.get('_gap_recheck', ()))
        if not force and now - int(
                state['last_check'].get(str(sid)) or 0) < interval * 60:
            continue
        _ck = 'v2:%s:%s' % (sub.get('tmdb_id') or sub.get('external_id'),
                             sub.get('media_type') or 'tv')
        # 手动检查不复用栖影缓存：新集不能被缓存挡住，额度由子预算守
        todo.append(sid)
    if not todo:
        return _cached
    # 大批量时优先轮到此前没有查过或等待最久的订阅。
    # 留出部分预算给查详情和解锁，跳过的明确标记，防止退回串行重查。
    left = max(0, budget - state.get('quota_used', 0))
    if len(todo) > left:
        todo.sort(key=lambda sid: int(state['last_check'].get(str(sid)) or 0))
        take = left - min(10, left // 5)
        for sid in todo[take:]:
            _cached[sid] = {'skipped': '联动子预算不足，本轮未查', 'rows': []}
        todo = todo[:take]
        if not todo:
            return _cached
    state['quota_used'] = state.get('quota_used', 0) + len(todo)
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        _save_json_locked(state_path, state_doc)
    except Exception:
        return {**_cached, **{sid: {'skipped': '子预算记录失败，本轮未查', 'rows': []}
                             for sid in todo}}

    def fetch(sid):
        sub = subs[sid]
        _left = _search_left(params)
        if _left is not None and _left <= 0:
            return sid, _search_timeout()
        try:
            resp = req('/api/media/resources/search', 'POST', {
                'title': sub.get('title') or '',
                'media_type': sub.get('media_type') or 'tv',
                'tmdb_id': int(sub.get('tmdb_id')
                               or sub.get('external_id')),
                'sources': ['plugin:ttd-hdhaven:hdhaven']})
        except Exception as exc:
            return sid, _search_error(exc, params)
        data = resp.get('data') if isinstance(resp, dict) else None
        if not isinstance(data, dict):
            return sid, {'rows': [], 'error': '栖影返回格式异常'}
        errs = data.get('errors') or []
        if errs:
            err = errs[0] if isinstance(errs[0], dict) else {}
            if err.get('error_code') == 'quota_exceeded' or \
                    'DAILY_QUOTA' in str(err.get('error') or ''):
                return sid, {'rows': [], 'error': 'DAILY_QUOTA'}
            return sid, {'rows': [], 'error': str(
                err.get('error') or err.get('code') or errs)}
        return sid, {'rows': data.get('items') or []}

    out = params.get('_partial', {})
    out.update(_cached)
    with ThreadPoolExecutor(max_workers=min(4, len(todo))) as ex:
        futures = [ex.submit(fetch, sid) for sid in todo]
        for future in as_completed(futures):
            sid, res = future.result()
            out[sid] = res
    if _search_closed(params):
        return out
    # 时限内没发出的查询退回子预算计数，不白扣额度
    _refund = sum(1 for sid in todo
                  if (out.get(sid) or {}).get('skipped') and not out[sid].get('sent'))
    if _refund:
        state['quota_used'] = max(0, state.get('quota_used', 0) - _refund)
        try:
            _save_json_locked(state_path, state_doc)
        except Exception:
            pass
    if any(r.get('error') == 'DAILY_QUOTA' for r in out.values()):
        state['quota_used'] = budget
        _mark_sibling_quota(context, scope)
        try:
            _save_json_locked(state_path, state_doc)
        except Exception:
            pass
    return out


def _candidate_source_kind(cand, c=None):
    """本体候选来源归类：plugin:ttd-hdhaven:hdhaven 归栖影、
    plugin:ttd-juying:juying 归聚影、盘搜归盘搜，其余 Re0。
    分来源上限/标签/kind 都按这个归类，不固定走 Re0。"""
    cand = cand if isinstance(cand, dict) else {}
    c = c if isinstance(c, dict) else {}
    src = ' '.join(str(x or '') for x in (
        cand.get('source'), c.get('source'),
        cand.get('provider'), c.get('provider'))).lower()
    if 'hdhaven' in src:
        return 'hdhaven'
    if 'juying' in src:
        return 'juying'
    if 'pansou' in src:
        return 'pansou'
    return 're0'


SOURCE_LABELS = {'re0': 'Re0', 'hdhaven': '栖影',
                 'juying': '聚影', 'pansou': '盘搜'}


def _candidate_cap(params, kind, sub, rule):
    """本体候选有效上限按来源归类：栖影含全局上限，聚影/Re0
    按订阅/规则，盘搜零分；分来源上限只压对应那一路。"""
    if kind == 'pansou':
        return 0
    if kind == 'hdhaven':
        return _cap_for_source(params, 'hdhaven', sub, rule,
                               _global_cap(params))
    return _cap_for_source(params, kind, sub, rule)


def _wait_body_settle(req, sids, started_at, wait_seconds=90,
                      poll_interval=2.0, sleep=None, now_fn=None):
    """Re0 run 超时后等本体后台落定再汇总：轮询候选，本轮新
    候选出现且签名连续两次不变算落定（多条转存一起等齐）；
    超时仍没落定返回 pending，调用方本轮不重复转、下轮对账，
    不报「已跳过」假装本体没在转。返回 (cands, settled, pending)。"""
    import time as _time
    sleep = sleep or _time.sleep
    now_fn = now_fn or _time.time
    want = set(sids or [])
    deadline = now_fn() + max(0, wait_seconds)
    cands, settled, last_sig, stable = [], set(), {}, {}
    # 回执累积：候选窗口 limit=300 会滑动，第一部已确认转存
    # 可能被新候选挤出窗口；累积本轮已确认成功候选（按订阅/
    # 网盘/候选ID去重），窗口变化不丢第一部回执。
    confirmed = {}

    def _cand_key(c):
        cand = c.get('candidate') or {}
        target = (cand.get('target_provider')
                  or c.get('target_provider')
                  or cand.get('provider') or c.get('provider')
                  or '115')
        cid = c.get('id') or cand.get('id') or cand.get('url') \
            or cand.get('title') or ''
        return (c.get('subscription_id'), target, str(cid))

    def _is_round(c):
        return isinstance(c, dict) and \
            (_parse_at(c.get('transferred_at'))
             or _parse_at(c.get('updated_at'))
             or _parse_at(c.get('created_at')) or 0) \
            >= started_at - 5

    while True:
        try:
            cands = _rows(req(
                '/api/media/subscriptions/candidates?limit=300'))
        except Exception:
            cands = cands or []
        for c in cands:
            if isinstance(c, dict) \
                    and c.get('status') == 'transferred' \
                    and _is_round(c):
                confirmed[_cand_key(c)] = c
        for sid in list(want - settled):
            mine = [c for c in cands if isinstance(c, dict)
                    and c.get('subscription_id') == sid
                    and _is_round(c)]
            _seen = {_cand_key(c) for c in mine}
            mine += [c for k, c in confirmed.items()
                     if k[0] == sid and k not in _seen]
            if not mine:
                continue
            sig = tuple(sorted(
                (str(c.get('id')), str(c.get('status')),
                 str(c.get('transferred_at') or ''))
                for c in mine))
            if last_sig.get(sid) == sig:
                stable[sid] = stable.get(sid, 0) + 1
            else:
                last_sig[sid], stable[sid] = sig, 0
            if stable[sid] >= 1:
                settled.add(sid)
        if want <= settled or now_fn() >= deadline:
            break
        sleep(min(poll_interval, max(0.01, deadline - now_fn())))
    _seen = {_cand_key(c) for c in cands if isinstance(c, dict)}
    cands = list(cands) + [c for k, c in confirmed.items()
                           if k not in _seen]
    return cands, settled, want - settled


class _ReportLine(str):
    """保留实际订阅 ID，文本只供任务日志和旧版解析器使用。"""


def _report(lines, sid, text):
    line = _ReportLine(text)
    line.sid = sid
    lines.append(line)


def _report_groups(lines, subs):
    groups = {}
    for line in lines:
        sid = getattr(line, 'sid', None)
        if sid is None or sid not in subs:
            continue
        group = groups.setdefault(str(sid), {
            'title': subs[sid].get('title') or '订阅 #%s' % sid, 'lines': []})
        group['lines'].append(str(line))
    return groups


def chase_fix(params, context=None):
    """追更：集数由本体识别；115/光鸭/123 多网盘分别转存、分别去重。

    多路来源 Re0/栖影/盘搜/聚影同轮检索（聚影串行）、汇总排序：补缺口优先、追新其次
    （最新集优先），同集先比画质，自定义顺序时再比免费、站点、积分；
    完结自动停止默认开（从严判定，全集成功转存
    才停），关掉后集齐继续追更洗版。
    执行者唯一：本体订阅只搜候选，追更统一解锁转存。
    """
    import json, urllib.error, urllib.request
    context = context or {}
    params = params or {}
    _params_in = params if isinstance(params, dict) else None
    manual, params = _resolve_manual(params, context)
    if not _plugin_enabled(params):
        return '追更总开关已关闭，未查未转（到追更页「设置」打开总开关）'
    token = (params.get('token') or '').strip()
    if not token:
        raise RuntimeError('请先创建 OpenAPI 令牌并填到实用工具「追更订阅」。')
    base = (params.get('base') or 'http://127.0.0.1:12366').rstrip('/')
    def req(path, method='GET', data=None):
        r = urllib.request.Request(base + path, method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token, 'X-Toolbox-Request': '1'})
        _timeout = 15 if ('/resources/search' in path
                          or path.endswith('/run')) else 20
        if path.startswith(_CANDIDATES):
            _timeout = 4
        # 检索类请求受整轮时限约束：在途请求也不拖过时限
        if '/resources/search' in path or path.endswith('/run'):
            _left = _search_left(params)
            if _left is not None:
                if _left <= 0:
                    raise TimeoutError('查询超时，已跳过该路')
                _timeout = min(_timeout, max(1, _left))
        writing = path.endswith(('/resources/transfer', '/resources/offline'))
        try:
            payload = json.load(urllib.request.urlopen(r, timeout=_timeout))
        except urllib.error.HTTPError as exc:
            reason = _http_error_text(exc, writing)
            if writing and (exc.code >= 500 or exc.code == 408) and (
                    not reason or reason.startswith(('请求超时', '网络异常'))):
                raise _TransferUnknown('本体接口返回 %d' % exc.code) from None
            raise RuntimeError(reason or '本体接口返回 %d' % exc.code) from None
        if writing:
            if not isinstance(payload, dict):
                raise _TransferUnknown('转存回执格式异常')
            try:
                _check_transfer_receipt(payload)
            except RuntimeError as exc:
                reason = _transfer_reason(_error_detail(payload)) or _transfer_reason(exc)
                if not reason and (_transfer_unknown(exc) or
                        re.search(r'code=5\d\d', str(exc))):
                    raise _TransferUnknown('转存回执不明确') from None
                raise RuntimeError(reason or '转存失败') from None
            reason = _error_detail(payload)
            if _is_dead_share_error(reason):
                raise RuntimeError(_dead_reason(reason))
            if _transfer_unknown(reason):
                raise _TransferUnknown('转存回执不明确')
            return payload
        return _check_envelope(payload)
    # 先压本体护栏（停用+上限0）再检索：本体 auto 会按候选条目
    # 抢先转存整包、绕过插件集数去重和积分上限。护栏失败整轮
    # 停，不在本体可能自动转存时继续。
    import time as _time
    search_started = _time.time()
    raw_subs = _rows(req('/api/media/subscriptions'))
    guarded = _enforce_guard(
        raw_subs,
        lambda sid, body: req('/api/media/subscriptions/%d' % sid,
                              'PATCH', body),
        context)
    only_sub = params.get('_only_sub')
    subs = {s['id']: s for s in guarded
            if only_sub is None or s['id'] == only_sub}
    # 到期门（v1.10.21）：间隔管住检索+转存+洗版全部。未到期
    # 心跳整部不判不转，不拿旧候选池重判洗版连环花分；手动
    # 立即检查/立即追更除外。插件自记上次检查时间，本体
    # next_check_at 不更新/被改也不能让心跳每 5 分钟重跑。
    _state_path = Path(context.get('data_dir') or '.') / 'chase_state.json'
    try:
        _state = json.loads(_state_path.read_text(encoding='utf-8'))
    except Exception:
        _state = {}
    if not isinstance(_state, dict):
        _state = {}
    _last = _state.get('last_check') if isinstance(
        _state.get('last_check'), dict) else {}
    stopped = _load_stopped(context)
    auto_stop = _complete_auto_stop(params)
    if auto_stop:
        _reactivate_stopped_early(context, subs, stopped, req)
    not_due_lines = []
    _verify_missing = {}
    if auto_stop:
        # 旧版误停存量：按间隔/显式请求核实库存，确认缺集
        # 撤销自动停止并入本轮补集；页面不写正式账本。
        _verify_lines, _verify_missing = _verify_stopped(
            context, subs, stopped, params, _state, _state_path,
            req, manual, only_sub, search_started)
        not_due_lines += _verify_lines
    params['_stop_verify_missing'] = _verify_missing
    # 排队只保存订阅 ID 和待查来源，不保存解锁、转存操作或付费参数。
    _enabled = {k for k, label in SOURCE_LABELS.items() if label in _enabled_sources(params)}
    _queue = _state.get('pending_checks')
    if not isinstance(_queue, dict):
        _queue = {}
    pending = {}
    for s in guarded:
        key = str(s['id'])
        if not s.get('enabled') or (auto_stop and _stop_whole(s, stopped)):
            continue
        kinds = _queue.get(key)
        if isinstance(kinds, list):
            valid = sorted(k for k in _enabled if k in kinds)
            if valid:
                pending[key] = valid
    _queue = pending
    _resume = {sid: set(_queue[str(sid)]) for sid in subs
               if str(sid) in _queue and only_sub is None}
    _active = {}
    _gap_triggered = []
    _not_due_subs = []
    _not_due_line_by_sid = {}
    for _sid in sorted(subs):
        _sub = subs[_sid]
        if auto_stop and _sub.get('enabled') \
                and _stop_whole(_sub, stopped):
            not_due_lines.append(
                '《%s》已完结已停止，本轮未查未转'
                '（关掉完结自动停止或手动恢复才继续）'
                % _sub.get('title'))
            continue
        if manual and _resume and _sid not in _resume:
            continue  # 再次全部检查先接完上轮，已查完的部不重新 run
        if not _sub.get('enabled') or manual or only_sub is not None:
            _active[_sid] = _sub
            continue
        try:
            _iv = max(30, min(int(
                _sub.get('interval_minutes') or 360), 10080))
        except (TypeError, ValueError):
            _iv = 360
        _own = int(_last.get(str(_sid)) or 0)
        _due = (search_started - _own >= _iv * 60) if _own \
            else _sub_due(_sub, search_started)
        if _due or _sid in _resume:
            # 已到下一正常周期时重新查所有来源，慢路不能长期挤掉其它来源。
            if _due and _own and 're0' not in _resume.get(_sid, ()):
                _resume.pop(_sid, None)
            _active[_sid] = _sub
        else:
            _left = max(1, int((_iv * 60 - (
                search_started - _own)) // 60)) if _own else None
            _line = (
                '《%s》未到检查间隔（每%d分钟查%s），本轮未查未转'
                % (_sub.get('title'), _iv,
                   '，约%d分钟后再查' % _left if _left else ''))
            not_due_lines.append(_line)
            _not_due_subs.append(_sub)
            _not_due_line_by_sid[_sid] = _line
    if not manual and only_sub is None and _not_due_subs:
        # 心跳缺集立即补查：只扫未到期启用订阅，确认中间
        # 缺集的本轮纳入多路检索转存（积分上限不变），
        # 不等间隔；同缺口 30 分钟冷却防每 5 分钟重查。
        _gap_lines, _gap_missing, _gap_triggered = \
            _verify_not_due_missing(
                context, _not_due_subs, stopped, params,
                _state, _state_path, search_started)
        if _gap_triggered:
            for _sid in _gap_triggered:
                _active[_sid] = subs[_sid]
                _drop = _not_due_line_by_sid.get(_sid)
                if _drop in not_due_lines:
                    not_due_lines.remove(_drop)
            not_due_lines += _gap_lines
            for _key, _eps in _gap_missing.items():
                _verify_missing.setdefault(
                    _key, set()).update(_eps)
            params['_stop_verify_missing'] = _verify_missing
    # 本轮实际处理的启用订阅先记检查时间（检索失败也记，防
    # 心跳每 5 分钟重试同一批候选反复花分；手动可随时再查）
    _ran = [_sid for _sid in sorted(_active)
            if _active[_sid].get('enabled')]
    _prev_last = {str(_sid): _last.get(str(_sid)) for _sid in _ran}
    if _ran:
        for _sid in _ran:
            if _sid not in _resume or 're0' in _resume[_sid]:
                _last[str(_sid)] = int(search_started)
        _state['last_check'] = _last
        try:
            _state_path.parent.mkdir(parents=True, exist_ok=True)
            _save_json_locked(_state_path, _state)
        except Exception:
            pass
    subs = _active
    params['_chase_ran'] = bool(_ran)
    # _resolve_manual 拷贝了 params：到期/超时结果必须写回调用方
    # 的 dict，否则 _run_impl 看不到——定时到期不落历史、单剧
    # 超时摘要不标未查全。_source_timeouts 共用同一 list，
    # 后续 append 调用方同步可见。
    if _params_in is not None:
        _params_in['_chase_ran'] = params['_chase_ran']
    params['_not_due_sids'] = [
        _g['id'] for _g in guarded
        if _g['id'] not in _active] if only_sub is None else []
    # 检索走逐部手动 run（本体停用时 run-due 不产候选，手动 run
    # 产候选且上限0挡付费转存）：手动/单部全查，定时只查到期。
    # 盘搜/栖影与 Re0 同轮并行检索，不串行等一路没新集才查
    # 下一路；结果汇总后统一排序，来源先后不决定谁先转。
    # 护栏/库存核对有独立耗时。检索窗口从实际开始检索起算，
    # 避免大量订阅每轮都在前置核对中耗光窗口，连第一部也无法启动。
    search_started = _time.time()
    # 整轮检索时限30秒（含Re0逐部串行检索）：
    # 到期停发新检索、在途请求超时截断，慢路跳过先返回
    _deadline = search_started + 30
    params['_search_deadline'] = _deadline
    params['_source_timeouts'] = []
    if _params_in is not None:
        _params_in['_source_timeouts'] = params['_source_timeouts']
    from concurrent.futures import ThreadPoolExecutor as _Pool
    _bg = _Pool(max_workers=3)
    import threading
    _order = sorted(_ran, key=lambda sid: (sid not in _resume, sid))
    _targets = {kind: {sid: subs[sid] for sid in _order
                       if kind in _resume.get(sid, _enabled)}
                for kind in SOURCE_LABELS}
    _parts = {}
    for kind, fetch in (('pansou', _pansou_fetch), ('juying', _juying_fetch),
                        ('hdhaven', _hdhaven_prefetch)):
        if not _targets[kind]:
            continue
        partial, closed = {}, threading.Event()
        # 已通过库存复核和缺口冷却的补查只跳过来源间隔和旧缓存。
        # 不改手动状态、来源选择、预算和转存护栏。
        worker = dict(params, _partial=partial, _closed=closed, _resume=_resume,
                      _gap_recheck=frozenset(_gap_triggered))
        future = _bg.submit(fetch, worker, context, _targets[kind], req, manual)
        _parts[kind] = future, partial, closed
    run_due_errors = {}
    _re0_ok = set()
    _re0_skipped = []
    _re0_timeout = []  # run 已发出但超时：本体后台可能还在转
    # 候选池跨订阅滚动，按实际返回密度调整取样间隔。先少量试读，
    # 边跑边保存候选，统一选片和转存仍在所有检索结束后进行。
    _batch, _captured, _previous = [], {}, []
    _step = 4 if len(_targets['re0']) >= 8 else len(_targets['re0']) + 1
    for _sid in _targets['re0']:
        _sub = subs[_sid]
        if not _sub.get('enabled'):
            continue
        # 到期只判一次（开轮统一到期门）：插件有 last_check 以
        # 插件时钟为准、首次无记录沿用本体计划，都已在 _active
        # 定版；这里再按本体 next_check_at 拦会把已到期剧的
        # Re0 跳过、再等一个间隔。手动/单部同样直达。
        _left = _search_left(params)
        if _left is not None and _left <= 0:
            _re0_skipped.append(_sid)
            continue
        try:
            req('/api/media/subscriptions/%d/run' % _sid, 'POST', {})
            _re0_ok.add(_sid)
        except TimeoutError:
            _re0_timeout.append(_sid)
        except Exception as exc:
            # 检索失败不吞：下面只是已有候选，不冒充本轮已检索
            run_due_errors[_sid] = exc
        _batch.append(_sid)
        if len(_batch) >= _step and _sid != _order[-1] and _search_left(params) > 0:
            try:
                window = req(_CANDIDATES)
                page = _rows(window)
            except Exception:
                continue  # 最后统一补查，不复发 run
            counts = {}
            for c in page:
                sid = c.get('subscription_id')
                if sid in _batch:
                    counts[sid] = counts.get(sid, 0) + 1
            batch_keys = [_candidate_key(c) for c in page]
            if _previous and len(page) >= 300:
                # 全局窗口前插的新条目与上一页连续衔接，保留本批已读结果。
                covered = _overlapping_titles(_previous, batch_keys)
            else:
                covered = set() if _window_full(window, page) else set(counts)
            for c in page:
                if c.get('subscription_id') in covered and c.get('subscription_id') in counts:
                    _captured[_candidate_key(c)] = c
            _previous = batch_keys
            _step = max(1, min(20, 180 // max(counts.values(), default=1)))
            _batch.clear()
    if _re0_skipped:
        # 没查到的部恢复上次检查时间，下轮心跳继续查，
        # 不因时限跳过被记成已查而漏新集一整个间隔
        for _sid in _re0_skipped:
            _prev = _prev_last.get(str(_sid))
            if _prev:
                _last[str(_sid)] = _prev
            else:
                _last.pop(str(_sid), None)
        _state['last_check'] = _last
        try:
            _save_json_locked(_state_path, _state)
        except Exception:
            pass
    _results = _collect_search(_parts, _targets, _deadline, params['_source_timeouts'])
    _bg.shutdown(wait=False)
    pansou_rows = _results.get('pansou', {})
    juying_rows = _results.get('juying', {})
    haven_prefetch = _results.get('hdhaven', {})
    _body_pending = set()
    _incomplete = set()
    if _re0_timeout:
        cands, _settled, _body_pending = _wait_body_settle(
            req, _re0_timeout, search_started,
            wait_seconds=params.get('_body_settle_seconds', 90))
        if len(cands) >= 300:
            more, _incomplete = _round_candidates(req, _ran, _captured, _previous)
            seen = {_candidate_key(c) for c in more}
            cands = more + [c for c in cands if _candidate_key(c) not in seen]
    else:
        cands, _incomplete = _round_candidates(req, _ran, _captured, _previous)
    # 早期明确转存的回执优先保留，即使最后窗口已滚走。
    if _re0_timeout and _captured:
        seen = {_candidate_key(c) for c in cands}
        cands += [c for k, c in _captured.items() if k not in seen and c.get('status') == 'transferred']
    # 不完整回执不等于没有转存。保留已收到的成功回执，本轮不再付费/转存。
    _body_pending.update(_incomplete)
    for sid in _ran:
        todo = {key for key, rows in _results.items()
                if (rows.get(sid) or {}).get('resume')}
        if sid in _re0_skipped:
            todo.add('re0')
        if todo and sid not in _re0_timeout:
            _queue[str(sid)] = sorted(todo)
        else:
            _queue.pop(str(sid), None)
    if _queue or _state.get('pending_checks'):
        _state['pending_checks'] = _queue
        _save_json_locked(_state_path, _state)
    # 续查只重取缺少的来源。已完成的本体候选只用于核对回执，不重放。
    _re0_checked = set(_targets['re0']).difference(_re0_skipped)
    cands = [c for c in cands if c.get('status') != 'skipped'
             or c.get('subscription_id') in _re0_checked]
    # 本体本轮已转的（已解锁免费包上限0也可能被本体转）同部同
    # 网盘本轮不再转第二份，防整包重复
    body_done = set()
    for c in cands:
        if c.get('status') != 'transferred':
            continue
        at = _parse_at(c.get('transferred_at'))
        if at is not None and at >= search_started - 5:
            cand0 = c.get('candidate') or {}
            body_done.add((c.get('subscription_id'),
                           cand0.get('target_provider')
                           or c.get('target_provider') or '115'))
    params['_body_done'] = ['%s|%s' % kv for kv in body_done]
    params['_body_pending'] = sorted(_body_pending)
    _round_done = set()
    params['_round_done'] = _round_done
    disk_label = {'115': '115 网盘', 'guangya': '光鸭云盘', '123': '123 云盘'}
    def cand_target(c, sub):
        cand = c.get('candidate') or {}
        return cand.get('target_provider') or c.get('target_provider') or cand.get('provider') or c.get('provider') or sub.get('target_provider') or '115'
    # 已有集数按 (订阅, 网盘, 季) 分别算：S01E24 不挡 S02E01，
    # 115 已有不影响光鸭；季号未知独立一桶，不归入当前季。
    # 集数只读本体结构化字段（_cand_episode），识别由本体做。
    # 本地进度账本先并入：已转记录掉出最近 200 条候选也不重复转。
    progress = _load_progress(context)
    complete = _load_complete(context)
    quality = _load_quality(context)
    episodes = _load_episodes(context)
    _detail_memo = {}
    # 存量季号乱标自愈：旧季桶先合并到最后一季再重放记账，
    # 后面候选/库存归一与账本口径一致，不再各记一桶
    for _note in _heal_season_buckets(
            context, subs, progress, episodes, complete, quality,
            stopped, req, _detail_memo):
        if _note not in not_due_lines:
            not_due_lines.append(_note)
    have = dict(progress)
    # 复用本体整理画质洗版设置（按网盘），读不到照抄115阶梯兜底
    params['_wash_strategies'] = _fetch_wash_strategies(req)
    progress_dirty = False
    complete_dirty = False
    for c in cands:
        if c['status'] == 'transferred' and c['subscription_id'] in subs:
            _sub_c = subs[c['subscription_id']]
            _id_ok_c, _id_why_c = _identity_ok(
                _sub_c, c.get('candidate') or {}, c)
            if not _id_ok_c:
                _note_c = ('《%s》已转回执身份不符（%s），疑似'
                           '串剧，未并入进度，请人工核对'
                           % (_sub_c.get('title'), _id_why_c))
                if _note_c not in not_due_lines:
                    not_due_lines.append(_note_c)
                continue
            info = _normalize_candidate(
                context, _sub_c,
                _movie_info(_cand_episode(c), _sub_c), req,
                _detail_memo)
            _tgt_c = cand_target(c, _sub_c)
            issue = _episode_issue(context, _sub_c, info, _tgt_c, req, _detail_memo)
            if issue:
                note = '《%s》已转回执未并入进度：%s' % (_sub_c.get('title'), issue)
                if note not in not_due_lines:
                    not_due_lines.append(note)
                continue
            _txt_c = _candidate_text(c.get('candidate') or {})
            if _all_segments_blocked(info, _txt_c, _sub_c,
                                     stopped, False):
                continue
            # 已转逐分段重建：进度/集数集合/完结标记/画质基准
            # 各季分开，跨季合包不串账
            _kind_c, _eps_c, _gaps_c = _classify_segments(
                info, _txt_c, episodes, c['subscription_id'],
                _tgt_c, have, None, quality, complete, sub=_sub_c)
            _q = _quality_of(c.get('candidate') or {},
                             _wash_strategy(params, _tgt_c))
            _pd, _cd = _record_segments(
                context, episodes, have, progress, complete,
                quality, c['subscription_id'], _tgt_c, info,
                _txt_c, _eps_c, qual=_q,
                source=_source_label(
                    (c.get('candidate') or {}).get('source')),
                transferred_at=_parse_at(
                    c.get('transferred_at')
                    or c.get('updated_at')))
            progress_dirty = progress_dirty or _pd
            complete_dirty = complete_dirty or _cd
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
            # 旧账本无季号 -> 未知季桶，不挡已知季新集；
            # 跨季合包账本按分段各季并入
            _sub_l = subs.get(ent.get('subscription_id'))
            _replay_l, _note_l = _ledger_identity(_sub_l, ent)
            if _note_l and _note_l not in not_due_lines:
                not_due_lines.append(_note_l)
            if not _replay_l or _ledger_issue(context, _sub_l, ent, req, _detail_memo):
                continue
            _ent_season_l = _map_ledger_season(
                context, _sub_l, ent.get('season'), req,
                _detail_memo, ent)
            _lep = _ep_int(ent.get('episode')) or 0
            for _lseason, _leps in _map_ledger_seasons(
                    context, _sub_l, _ledger_eps_by_season(ent),
                    req, _detail_memo, ent).items():
                key = _have_key(ent.get('subscription_id'),
                                ent.get('target'), _lseason)
                _seg_complete = any(
                    isinstance(sg, dict)
                    and _map_ledger_season(
                        context, _sub_l, sg.get('season'), req,
                        _detail_memo, sg) == _lseason
                    and sg.get('is_complete')
                    for sg in ent.get('segments') or [])
                if _seg_complete or (
                        _lseason == _ent_season_l
                        and (_lep == COMPLETE_UNKNOWN_EP
                             or ent.get('complete_unknown'))):
                    if _mark_complete(
                            complete, key,
                            max(_leps) if _leps else None):
                        complete_dirty = True
                if _leps:
                    have[key] = max(have.get(key, 0), max(_leps))
                elif _lseason == _ent_season_l \
                        and _lep and _lep != COMPLETE_UNKNOWN_EP:
                    have[key] = max(have.get(key, 0), _lep)
                _record_episodes(
                    context, episodes, key,
                    _leps or ({_lep} if _lep
                              and _lep != COMPLETE_UNKNOWN_EP
                              and _lseason == _ent_season_l
                              else set()),
                    stock_floor=progress.get(key, 0),
                    transferred_at=ent.get('at'))
    # 盘搜账本已转集数并入集合（分类前，跨来源补缺口去重）
    pansou_ledger_path = data_dir / 'pansou_ledger.json'
    try:
        pansou_ledger = json.loads(
            pansou_ledger_path.read_text(encoding='utf-8'))
    except Exception:
        pansou_ledger = {}
    if not isinstance(pansou_ledger, dict):
        pansou_ledger = {}
    pansou_ledger = _normalize_url_ledger(pansou_ledger)
    for ent in pansou_ledger.values():
        if isinstance(ent, dict) and ent.get('transferred'):
            _sub_p = subs.get(ent.get('subscription_id'))
            _replay_p, _note_p = _ledger_identity(
                _sub_p, ent)
            if _note_p and _note_p not in not_due_lines:
                not_due_lines.append(_note_p)
            if not _replay_p or _ledger_issue(context, _sub_p, ent, req, _detail_memo):
                continue
            _ent_season_p = _map_ledger_season(
                context, _sub_p, ent.get('season'), req,
                _detail_memo, ent)
            _pep = _ep_int(ent.get('episode')) or 0
            for _pseason, _peps in _map_ledger_seasons(
                    context, _sub_p,
                    _ledger_eps_by_season(ent), req,
                    _detail_memo, ent).items():
                key = _have_key(ent.get('subscription_id'),
                                ent.get('target'), _pseason)
                if _peps:
                    have[key] = max(have.get(key, 0), max(_peps))
                elif _pseason == _ent_season_p \
                        and _pep and _pep != COMPLETE_UNKNOWN_EP:
                    have[key] = max(have.get(key, 0), _pep)
                _record_episodes(
                    context, episodes, key,
                    _peps or ({_pep} if _pep
                              and _pep != COMPLETE_UNKNOWN_EP
                              and _pseason == _ent_season_p
                              else set()),
                    stock_floor=progress.get(key, 0),
                    transferred_at=ent.get('at'))
    # 聚影账本已转集数并入集合（分类前，跨来源补缺口去重）
    juying_ledger_path = data_dir / 'juying_ledger.json'
    try:
        juying_ledger = json.loads(
            juying_ledger_path.read_text(encoding='utf-8'))
    except Exception:
        juying_ledger = {}
    if not isinstance(juying_ledger, dict):
        juying_ledger = {}
    juying_ledger = _normalize_url_ledger(juying_ledger)
    for ent in juying_ledger.values():
        if isinstance(ent, dict) and ent.get('transferred'):
            _sub_j = subs.get(ent.get('subscription_id'))
            _replay_j, _note_j = _ledger_identity(
                _sub_j, ent)
            if _note_j and _note_j not in not_due_lines:
                not_due_lines.append(_note_j)
            if not _replay_j or _ledger_issue(context, _sub_j, ent, req, _detail_memo):
                continue
            _ent_season_j = _map_ledger_season(
                context, _sub_j, ent.get('season'), req,
                _detail_memo, ent)
            _jep = _ep_int(ent.get('episode')) or 0
            for _jseason, _jeps in _map_ledger_seasons(
                    context, _sub_j,
                    _ledger_eps_by_season(ent), req,
                    _detail_memo, ent).items():
                key = _have_key(ent.get('subscription_id'),
                                ent.get('target'), _jseason)
                if _jeps:
                    have[key] = max(have.get(key, 0), max(_jeps))
                elif _jseason == _ent_season_j \
                        and _jep and _jep != COMPLETE_UNKNOWN_EP:
                    have[key] = max(have.get(key, 0), _jep)
                _record_episodes(
                    context, episodes, key,
                    _jeps or ({_jep} if _jep
                              and _jep != COMPLETE_UNKNOWN_EP
                              and _jseason == _ent_season_j
                              else set()),
                    stock_floor=progress.get(key, 0),
                    transferred_at=ent.get('at'))
    # 真实库存同步：分享库+网盘侧 strm 已入库集并入进度/集数，
    # 外部入库（手动转存等）不再被当新集重复转花积分
    landed = {}
    _merge_inventory(dict(context, _chase_details=dict(_detail_memo)), subs, have, episodes, progress=progress,
                     params=params, landed=landed)
    context = dict(context, _landed=landed, _chase_details=_detail_memo)
    current_gaps = _refresh_gaps(context, subs, episodes, landed,
                                 _verify_missing, req if auto_stop else None)
    if current_gaps:
        _apply_confirmed_missing(context, episodes, complete, current_gaps)
    if auto_stop:
        # 存量已转全集从严派生停止（缺口未补齐不停止）；
        # 本体漏标完结的包再用 TMDB 权威状态交叉验证
        _derive_stopped(context, subs, cands, stopped,
                        episodes=episodes, have=have, fetch=req)
        _derive_stopped_tmdb(context, subs, stopped, episodes, req)
    if progress_dirty:
        try:
            _save_progress(context, progress)
        except Exception:
            pass
    if complete_dirty:
        try:
            _save_complete(context, complete)
        except Exception:
            pass
    dead_links = _load_dead_links(context)
    checks = _TransferChecks(context, landed, subs, req, _detail_memo)
    pool = {}  # (sid,target) -> [候选条目]，多路统一排序
    # 追更记录详细明细：每部剧每个网盘查了多少候选、最新集、跳过原因、积分
    detail = {}
    for _sid, _sub in subs.items():
        if not _sub.get('enabled'):
            continue
        for _rule in _rules_of(_sub):
            _cap = _cap_for_source(params, 're0', _sub, _rule)
            detail[(_sid, _rule['target_provider'])] = {
                'count': 0, 'latest': (-1, 0), 'sources': set(),
                'reasons': {}, 'min_pts': None, 'cap': _cap,
                'have': _have_text(have, _sid, _rule['target_provider'],
                                   complete, sub=_sub)}
    def _reason(st, why):
        st['reasons'][why] = st['reasons'].get(why, 0) + 1
    for c in cands:
        if c['status'] != 'skipped':
            continue
        sid = c['subscription_id']
        if sid not in subs or not subs[sid].get('enabled'):
            continue
        cand = c.get('candidate') or {}
        # 本体候选可能来自其他插件。只过滤待提交条目，不影响已转存回执对账。
        _src_kind = _candidate_source_kind(cand, c)
        if _src_kind not in _enabled:
            continue
        _reject = (_pansou_skip_reason(subs[sid], cand, c)
                   if _src_kind == 'pansou' else '')
        if not _reject:
            _id_ok, _id_why = _identity_ok(subs[sid], cand, c)
            if not _id_ok:
                _reject = _id_why
        info = None if _reject else _normalize_candidate(
            context, subs[sid],
            _movie_info(_cand_episode(c), subs[sid]), req,
            _detail_memo)
        _price, _owned, pts = _price_of(cand)
        for rule in _rules_of(subs[sid]):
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
            st = detail.setdefault((sid, target), {
                'count': 0, 'latest': (-1, 0), 'sources': set(),
                'reasons': {}, 'min_pts': None,
                'cap': _cap_for_source(params, 're0', subs[sid], rule),
                'have': _have_text(have, sid, target, complete,
                                   sub=subs[sid])})
            st['count'] += 1
            cap = _candidate_cap(params, _src_kind, subs[sid], rule)
            label = SOURCE_LABELS[_src_kind]
            st['sources'].add(label)
            st.setdefault('caps', {}).setdefault(label, set()).add(cap)
            issue = _reject or _episode_issue(context, subs[sid], info, target, req, _detail_memo)
            if issue:
                _reason(st, issue)
                continue
            if _dead_link_blocked(
                    dead_links,
                    cand.get('share_url') or cand.get('url')):
                _reason(st, '分享已失效，已跳过')
                continue
            e = info['end']
            _season = _season_key(info['season'])
            if _is_complete_unknown(info):
                st['latest_complete'] = True
            else:
                st['latest'] = max(st['latest'],
                                   (-1 if _season is None else _season, e))
            if _all_segments_blocked(info, _candidate_text(cand),
                                     subs[sid], stopped, auto_stop):
                _reason(st, '该季已完结已停止'
                        if auto_stop else '季号不符')
                continue
            pref = {**_pref_dict(subs[sid]), **_pref_dict(rule)}
            if _sharer_blocked(cand, pref):
                _reason(st, '分享者不符（独占）')
                continue
            kws = pref.get('must_contain') or rule.get('must_contain') or []
            if kws and not all(k.lower() in (cand.get('remark') or '').lower() for k in kws):
                _reason(st, '必含关键词不符')
                continue
            _qual = _quality_of(cand, _wash_strategy(params, target))
            _kind, _cand_eps, _gaps = _classify_segments(
                info, _candidate_text(cand), episodes, sid, target,
                have, _qual, quality, complete, stopped=stopped,
                auto_stop=auto_stop, sub=subs[sid])
            _wash = _kind == 'wash'
            if _kind == 'skip':
                _reason(st, '已有全集（集数未知），无更好版本不重复转整包'
                        if _is_complete_unknown(info) else
                        '已有同集/缺口外集数，无更好版本不洗版'
                        if e == _effective_have(have, sid, target,
                                                info['season'])
                        else '已有集数高于候选且不覆盖缺口')
                continue
            if sid in _body_pending:
                _reason(st, '本体后台转存未落定，本轮不重复转')
                continue
            if (sid, target) in body_done and _kind != 'gap':
                _reason(st, '本体本轮已转存，不重复转')
                continue
            if pts is None:
                _reason(st, '价格未知')
                continue
            if st['min_pts'] is None or pts < st['min_pts']:
                st['min_pts'] = pts
            if pts > cap:
                # 先过滤超限再选集：最新集超限不挡可用新集
                _reason(st, '积分超上限')
                continue
            _season = _season_key(info['season'])
            pool.setdefault((sid, target), []).append({
                'kind': _src_kind,
                'source_label': SOURCE_LABELS[_src_kind],
                'key': _pool_key(_season, info, pts, _qual,
                                 _pref_rank(cand, pref),
                                 sharer_rank=_sharer_rank(cand, pref),
                                 priority=_source_priority(params, subs[sid], target, _src_kind),
                                 gap=_kind == 'gap',
                                 movie=bool(info.get('movie'))),
                'c': c, 'cand': cand, 'e': e, 'pts': pts,
                'season': _season, 'gap': _kind == 'gap',
                'cand_eps': _cand_eps,
                'comp_unknown': _is_complete_unknown(info),
                'wash': _wash, 'qual': _qual, 'info': info})
    # ---- 盘搜候选入池（115/123/光鸭分享，离线开关开才进）----
    pansou_detail = {}
    if not _source_enabled(params, 'pansou_enabled', True):
        pansou_lines = ['盘搜联动已关闭，跳过']
    else:
        pansou_lines = []
        for sid in sorted(subs):
            sub = subs[sid]
            if not sub.get('enabled'):
                continue
            got = pansou_rows.get(sid)
            if got is None:
                continue
            if got.get('error'):
                _report(pansou_lines, sid, '盘搜·《%s》查询失败：%s'
                                    % (sub.get('title'), got['error']))
                continue
            if got.get('skipped'):
                _report(pansou_lines, sid, '盘搜·《%s》跳过：%s'
                                    % (sub.get('title'), got['skipped']))
                continue
            rows = got.get('rows') or []
            for rule in _rules_of(sub):
                target = rule['target_provider']
                if target not in ('115', '123', 'guangya'):
                    continue
                st = {'count': 0, 'latest': (-1, 0), 'reasons': {},
                      'have': _have_text(have, sid, target, complete, sub=sub)}
                pansou_detail[(sid, target)] = st
                pref = {**_pref_dict(sub), **_pref_dict(rule)}
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    _off = _is_offline_row(row)
                    url = str(row.get('share_url') or row.get('url') or '').strip()
                    if _off:
                        if not _offline_on(params) or \
                                not _offline_target_ok(url, target):
                            continue
                    elif (row.get('provider') or '').strip() != target:
                        continue
                    if not url or (_off and not url.lower().startswith(('magnet:', 'ed2k:'))):
                        continue
                    st['count'] += 1
                    _reject = _pansou_skip_reason(sub, row)
                    if not _reject:
                        _id_ok, _id_why = _identity_ok(sub, row)
                        if not _id_ok:
                            _reject = _id_why
                    if _reject:
                        _reason(st, _reject)
                        continue
                    info = _normalize_candidate(
                        context, sub,
                        _movie_info(_row_episode(row), sub), req,
                        _detail_memo)
                    issue = _episode_issue(context, sub, info, target, req, _detail_memo)
                    if issue:
                        _reason(st, issue)
                        continue
                    e = info['end']
                    _season = _season_key(info['season'])
                    if _is_complete_unknown(info):
                        st['latest_complete'] = True
                    elif e:
                        st['latest'] = max(
                            st['latest'],
                            (-1 if _season is None else _season, e))
                    if _all_segments_blocked(
                            info, _candidate_text(row), sub,
                            stopped, auto_stop):
                        _reason(st, '该季已完结已停止'
                                if auto_stop else '季号不符')
                        continue
                    if _url_ledger_transferred(pansou_ledger, sid, target, url):
                        _reason(st, '该链接已转存')
                        continue
                    if _dead_link_blocked(dead_links, url):
                        _reason(st, '分享已失效，已跳过')
                        continue
                    if _sharer_blocked(row, pref):
                        _reason(st, '分享者不符（独占）')
                        continue
                    kws = pref.get('must_contain') or \
                        rule.get('must_contain') or []
                    text = ' '.join(str(row.get(k) or '') for k in
                                    ('title', 'remark'))
                    if kws and not all(k.lower() in text.lower()
                                       for k in kws):
                        _reason(st, '必含关键词不符')
                        continue
                    if not e:
                        _reason(st, '集数未知')
                        continue
                    _qual = _quality_of(row, _wash_strategy(params, target))
                    _kind, _cand_eps, _gaps = _classify_segments(
                        info, _candidate_text(row), episodes, sid,
                        target, have, _qual, quality, complete,
                        stopped=stopped, auto_stop=auto_stop,
                        sub=sub)
                    _wash = _kind == 'wash'
                    if _kind == 'skip':
                        _reason(st, '已有集数高于候选且不覆盖缺口')
                        continue
                    if sid in _body_pending:
                        _reason(st, '本体后台转存未落定，本轮不重复转')
                        continue
                    if (sid, target) in body_done and _kind != 'gap':
                        _reason(st, '本体本轮已转存，不重复转')
                        continue
                    pool.setdefault((sid, target), []).append({
                        'kind': 'pansou', 'source_label': '盘搜',
                        'key': _pool_key(_season, info, 0, _qual,
                                         _pref_rank(row, pref),
                                         sharer_rank=_sharer_rank(row, pref),
                                         priority=_source_priority(params, sub, target, 'pansou'),
                                         gap=_kind == 'gap', offline=_off,
                                         movie=bool(info.get('movie'))),
                        'row': row, 'url': url, 'e': e, 'pts': 0, 'offline': _off,
                        'season': _season, 'gap': _kind == 'gap',
                        'cand_eps': _cand_eps,
                        'comp_unknown': _is_complete_unknown(info),
                        'wash': _wash, 'qual': _qual, 'info': info})
    # ---- 聚影候选入池（115/123/光鸭分享；离线兜底开时磁力
    # 可离线到三网盘、ED2K 仅 115/光鸭）----
    juying_detail = {}
    if not _source_enabled(params, 'juying_enabled', False):
        juying_lines = ['聚影联动已关闭，跳过']
    else:
        juying_lines = []
        for sid in sorted(subs):
            sub = subs[sid]
            if not sub.get('enabled'):
                continue
            got = juying_rows.get(sid)
            if got is None:
                continue
            if got.get('error'):
                _record_issue(context, '聚影', sid, got['error'], title=sub.get('title'),
                              retry_after=got.get('retry_after'))
                _report(juying_lines, sid, '聚影·《%s》查询失败：%s'
                                    % (sub.get('title'), got['error']))
                continue
            if got.get('skipped'):
                _report(juying_lines, sid, '聚影·《%s》跳过：%s'
                                    % (sub.get('title'), got['skipped']))
                continue
            rows = got.get('rows') or []
            for rule in _rules_of(sub):
                target = rule['target_provider']
                if target not in ('115', '123', 'guangya'):
                    continue
                st = {'count': 0, 'latest': (-1, 0), 'reasons': {},
                      'have': _have_text(have, sid, target, complete, sub=sub)}
                st['min_pts'] = None
                juying_detail[(sid, target)] = st
                pref = {**_pref_dict(sub), **_pref_dict(rule)}
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    prov, url = _juying_provider(row)
                    _off = prov == 'offline'
                    if _off:
                        if not _offline_on(params) or not url or \
                                not _offline_target_ok(url, target):
                            continue
                    elif prov != target or not url:
                        continue
                    st['count'] += 1
                    _ok, _why = _identity_ok(
                        sub, row, require_title=True)
                    if not _ok:
                        _reason(st, _why)
                        continue
                    info = _normalize_candidate(
                        context, sub,
                        _movie_info(_row_episode(row), sub), req,
                        _detail_memo)
                    issue = _episode_issue(context, sub, info, target, req, _detail_memo)
                    if issue:
                        _reason(st, issue)
                        continue
                    e = info['end']
                    _season = _season_key(info['season'])
                    if _is_complete_unknown(info):
                        st['latest_complete'] = True
                    elif e:
                        st['latest'] = max(
                            st['latest'],
                            (-1 if _season is None else _season, e))
                    if _all_segments_blocked(
                            info, _candidate_text(row), sub,
                            stopped, auto_stop):
                        _reason(st, '该季已完结已停止'
                                if auto_stop else '季号不符')
                        continue
                    if _url_ledger_transferred(juying_ledger, sid, target, url):
                        _reason(st, '该链接已转存')
                        continue
                    if _dead_link_blocked(dead_links, url):
                        _reason(st, '分享已失效，已跳过')
                        continue
                    if _sharer_blocked(row, pref):
                        _reason(st, '分享者不符（独占）')
                        continue
                    kws = pref.get('must_contain') or \
                        rule.get('must_contain') or []
                    text = ' '.join(str(row.get(k) or '') for k in
                                    ('title', 'remark'))
                    if kws and not all(k.lower() in text.lower()
                                       for k in kws):
                        _reason(st, '必含关键词不符')
                        continue
                    if not e:
                        _reason(st, '集数未知')
                        continue
                    _qual = _quality_of(row, _wash_strategy(params, target))
                    _kind, _cand_eps, _gaps = _classify_segments(
                        info, _candidate_text(row), episodes, sid,
                        target, have, _qual, quality, complete,
                        stopped=stopped, auto_stop=auto_stop,
                        sub=sub)
                    _wash = _kind == 'wash'
                    if _kind == 'skip':
                        _reason(st, '已有集数高于候选且不覆盖缺口')
                        continue
                    if sid in _body_pending:
                        _reason(st, '本体后台转存未落定，本轮不重复转')
                        continue
                    if (sid, target) in body_done and _kind != 'gap':
                        _reason(st, '本体本轮已转存，不重复转')
                        continue
                    # 分来源上限入池过滤：聚影直链无价格字段按免费，
                    # 带价格字段才按价判；价格未知不自动转。
                    if any(k in row for k in (
                            'unlock_points', 'points_known',
                            'price_state', 'is_unlocked')) or \
                            '价格未知' in str(row.get('remark') or ''):
                        _jcost = _price_of(row)[2]
                    else:
                        _jcost = 0
                    if _jcost is None:
                        _reason(st, '价格未知')
                        continue
                    if _jcost > _cap_for_source(params, 'juying',
                                                 sub, rule):
                        _reason(st, '积分超上限')
                        continue
                    if st.get('min_pts') is None or \
                            _jcost < st['min_pts']:
                        st['min_pts'] = _jcost
                    pool.setdefault((sid, target), []).append({
                        'kind': 'juying', 'source_label': '聚影',
                        'key': _pool_key(_season, info, _jcost, _qual,
                                         _pref_rank(row, pref),
                                         sharer_rank=_sharer_rank(row, pref),
                                         priority=_source_priority(params, sub, target, 'juying'),
                                         gap=_kind == 'gap', offline=_off,
                                         movie=bool(info.get('movie'))),
                        'row': row, 'url': url, 'e': e, 'pts': _jcost,
                        'quote_pts': _jcost, 'offline': _off,
                        'season': _season, 'gap': _kind == 'gap',
                        'cand_eps': _cand_eps,
                        'comp_unknown': _is_complete_unknown(info),
                        'wash': _wash, 'qual': _qual, 'info': info})
    for entries in pool.values():
        entries.sort(key=lambda x: x['key'])

    # 栖影单独解锁，预判和实际选择共用同一套排序。
    haven_best = {}
    for sid, got in (haven_prefetch or {}).items():
        sub = subs.get(sid)
        if not sub or got.get('error'):
            continue
        for rule in _rules_of(sub):
            target = rule['target_provider']
            if target not in ('115', '123', 'guangya'):
                continue
            cap = _cap_for_source(params, 'hdhaven', sub, rule,
                                   _global_cap(params))
            for row in got.get('rows') or []:
                if not isinstance(row, dict):
                    continue
                _off = _haven_offline_row(row)
                if _off:
                    # 离线条目 provider 是离线目标 115，光鸭订阅
                    # 不能按 provider 过滤，离线可提交到光鸭
                    if not _offline_on(params) or \
                            not _haven_offline_target_ok(row, target):
                        continue
                elif (row.get('provider') or '').strip() != target:
                    continue
                if not _identity_ok(sub, row)[0]:
                    continue
                info = _normalize_candidate(
                    context, sub,
                    _movie_info(_row_episode(row), sub), req,
                    _detail_memo)
                if _episode_issue(context, sub, info, target, req, _detail_memo):
                    continue
                if _all_segments_blocked(info, _candidate_text(row),
                                         sub, stopped, auto_stop):
                    continue
                _qual = _quality_of(row, _wash_strategy(params, target))
                _kind, _cand_eps, _gaps = _classify_segments(
                    info, _candidate_text(row), episodes, sid, target,
                    have, _qual, quality, complete, stopped=stopped,
                    auto_stop=auto_stop, sub=sub)
                if _kind == 'skip':
                    continue
                _price, _owned, cost = _price_of(row)
                if cost is not None and cost > cap:
                    continue
                _hpref = {**_pref_dict(sub), **_pref_dict(rule)}
                if not _haven_pref_match(row, _hpref, rule):
                    continue
                cand_key = _pool_key(info['season'], info, cost,
                                     _qual, _pref_rank(row, _hpref),
                                     sharer_rank=_sharer_rank(row, _hpref),
                                     priority=_source_priority(params, sub, target, 'hdhaven'),
                                     gap=_kind == 'gap', offline=_off,
                                     movie=bool(info.get('movie')))
                bkey = (sid, target)
                if bkey not in haven_best or \
                        cand_key < haven_best[bkey][0]:
                    haven_best[bkey] = (cand_key, info, cost)
    defer = {}
    # 一轮可能既补缺又追新。栖影排在中间时，先转比它靠前的候选，
    # 其余等栖影处理后按实际库存重新判断，防止后面的付费候选抢跑。
    for bkey, entries in pool.items():
        hb = haven_best.get(bkey)
        if not hb or not entries:
            continue
        if hb[0] < entries[0]['key']:
            defer[bkey] = entries
        elif _source_priority(params, subs[bkey[0]], bkey[1], 'hdhaven') is not None:
            later = [e for e in entries if hb[0] < e['key']]
            if later:
                defer[bkey] = later
    params['_alternate_keys'] = {
        key: later[0]['key'] for key, later in defer.items()
        if _source_priority(params, subs[key[0]], key[1], 'hdhaven') is not None}

    lines = list(not_due_lines)
    if _queue and _ran:
        _left_count = sum(str(sid) in _queue for sid in _ran)
        lines.append('本轮 %d 部，%d 部待续查' % (len(_ran), _left_count))
    for sid in sorted(_incomplete.difference(_re0_skipped)):
        _report(lines, sid, 'Re0·《%s》→本体：查询失败，候选未查全，本轮未重复转'
                     % subs[sid].get('title'))
    if not subs and only_sub is None:
        # 无订阅/全未到期/全完结停止：各路都没查，明说原因，
        # 不只剩「栖影联动已关闭」一行让人以为只查栖影不查聚影
        _srcs = '/'.join(_enabled_sources(params))
        if not guarded:
            lines.append('没有订阅，本轮未查%s（先在追更页添加订阅）'
                         % _srcs)
        else:
            lines.append('本轮无到期启用订阅，%s均未查'
                         '（未到检查间隔/已完结停止，点立即检查可强制查）'
                         % _srcs)
    # Re0 逐部执行，超时只属于本轮没查到的订阅。
    for sid in _re0_skipped:
        _report(lines, sid, '《%s》Re0查询超时，已跳过该路' % subs[sid].get('title'))
    for sid in _re0_timeout:
        if sid in _body_pending:
            _report(lines, sid, '《%s》Re0查询超时，本体后台仍在处理，'
                         '本轮未重复转，下轮对账'
                         % subs[sid].get('title'))
        else:
            _report(lines, sid, '《%s》Re0查询超时，已等本体落定后汇总'
                         % subs[sid].get('title'))
    if manual:
        lines.append('手动立即追更：栖影/盘搜/聚影不受检查间隔限制，'
                     '积分/额度/暂停/去重照常')
    for pending in checks.rows.values():
        if pending['sid'] in subs:
            _report(lines, pending['sid'], '%s·《%s》→%s：%s 转存待核对，请查看资源账本'
                    % (pending['source'], pending['title'], disk_label.get(pending['target'],
                       pending['target']), pending['episode']))
    for sid, exc in run_due_errors.items():
        _report(lines, sid, 'Re0·《%s》→本体：本体检索失败（%s）：以下为已有候选结果，'
                '不代表本轮已检索到最新集' % (subs[sid].get('title'), exc))
    transfer_result = {}
    pool_counts = {}

    def transfer_pool(bkey, entries):
        """按统一排序顺位转存：补缺口优先、再追新/洗版；同轮
        最多成功 4 份（缺口+新集同轮补齐），每份成功后按集数
        集合重判，后续已覆盖的不重复转；首选失败试下一个。"""
        sid, target = bkey
        fails, results = [], []
        _round_eps = set()  # 本轮已转 (季,集)，季未知按 S01 归一

        def _ent_round_eps(ent, eps_by_season):
            out = set()
            if isinstance(eps_by_season, dict):
                for _s, _eps in eps_by_season.items():
                    _ns = 1 if _season_key(_s) is None \
                        else _season_key(_s)
                    out |= {(_ns, int(x)) for x in _eps or []
                            if x and x != COMPLETE_UNKNOWN_EP}
            if not out and ent.get('comp_unknown'):
                _ns = 1 if ent.get('season') is None else ent['season']
                out = {(_ns, 0)}  # 未知全集包同季只转一份
            elif not out and ent.get('e'):
                _ns = 1 if ent.get('season') is None else ent['season']
                out = {(_ns, int(ent['e']))}
            return out

        for ent in entries:
            if pool_counts.get(bkey, 0) >= 4:
                break
            # 成功一份后重判：已覆盖且非更好画质洗版的跳过
            _kind, _eps, _gaps = _classify_segments(
                ent['info'],
                _candidate_text(ent.get('cand') or ent.get('row')
                                or {}),
                episodes, sid, target, have, ent['qual'], quality,
                complete, stopped=stopped, auto_stop=auto_stop,
                sub=subs.get(sid))
            if results and _kind == 'skip':
                continue
            _this_eps = _ent_round_eps(ent, _eps)
            if _round_eps and _this_eps \
                    and _this_eps <= _round_eps:
                continue  # 本轮同集已转一份，跨路/换季号写法不重复
            if results and _kind == 'wash' and any(
                    not r.startswith('洗版') for r in results):
                continue  # 本轮已补缺口/追新，不再叠加洗版花分
            ent = {**ent, 'gap': _kind == 'gap',
                   'wash': _kind == 'wash', 'cand_eps': _eps}
            ep_txt = _range_text(
                ent['info'],
                _candidate_text(ent.get('cand') or ent.get('row')
                                or {}))
            if ent['gap'] and _eps:
                _miss = sorted(_flatten_eps(_eps) & _gaps)
                if _miss:
                    ep_txt += '（补缺口第%s集）' % '、'.join(
                        str(x) for x in _miss[:10])
            wash_txt = '洗版' if ent['wash'] else ''
            _ent_url = ent.get('url') or (
                (ent.get('cand') or {}).get('share_url')
                or (ent.get('cand') or {}).get('url'))
            _txt = _candidate_text(ent.get('cand') or ent.get('row') or {})
            if checks.blocked(sid, target, ent['info'], _txt, url=_ent_url):
                continue
            if _dead_link_blocked(dead_links, _ent_url):
                continue  # 本轮刚拉黑的死链不重复试，顺位试下一条
            if ent['kind'] in ('pansou', 'juying') and \
                    ent.get('url') and _url_ledger_transferred(
                        pansou_ledger if ent['kind'] == 'pansou'
                        else juying_ledger, sid, target, ent['url']):
                continue  # 本轮同订阅同网盘同链接已提交，不重复
            try:
                if ent.get('cand') is not None:
                    cand = ent['cand']
                    _url, _code = _normalize_share(
                        cand.get('share_url'), target,
                        cand.get('password')
                        or cand.get('access_code') or '')
                    body = {'source': cand.get('source'),
                            'provider': cand.get('provider'),
                            'target_provider': target,
                            'slug': cand.get('slug'),
                            'share_url': _url or cand.get('share_url'),
                            'candidate_item_id': ent['c']['id']}
                    if _code and _url:
                        body['password'] = _code
                    r = req('/api/media/resources/transfer', 'POST',
                            body)
                elif ent['kind'] in ('pansou', 'juying') and ent.get('offline'):
                    r = req('/api/media/resources/offline', 'POST',
                            {'source': 'plugin:ttd-%s:%s' % (
                                ent['kind'], ent['kind']),
                             'provider': target, 'link': ent['url']})
                elif ent['kind'] in ('pansou', 'juying'):
                    _url, _code = _normalize_share(
                        ent['url'], target,
                        ent['row'].get('password')
                        or ent['row'].get('access_code') or '')
                    body = {'source': 'plugin:ttd-%s:%s' % (
                                ent['kind'], ent['kind']),
                            'provider': target,
                            'target_provider': target,
                            'share_url': _url}
                    if _code:
                        body['password'] = _code
                    r = req('/api/media/resources/transfer',
                            'POST', body)
                else:
                    cand = ent['cand']
                    _url, _code = _normalize_share(
                        cand.get('share_url'), target,
                        cand.get('password')
                        or cand.get('access_code') or '')
                    body = {'source': cand.get('source'),
                            'provider': cand.get('provider'),
                            'target_provider': target,
                            'slug': cand.get('slug'),
                            'share_url': _url or cand.get('share_url'),
                            'candidate_item_id': ent['c']['id']}
                    if _code and _url:
                        body['password'] = _code
                    r = req('/api/media/resources/transfer', 'POST',
                            body)
                _check_transfer_receipt(r)
            except Exception as exc:
                if _transfer_unknown(exc):
                    checks.hold(sid, target, ent['info'], _txt, subs[sid].get('title'),
                                ent['source_label'], ent.get('wash'), url=_ent_url)
                    fails.append('%s%s%s转存待核对，请查看资源账本'
                                 % (ent['source_label'], wash_txt, ep_txt))
                    continue
                exc = _transfer_reason(exc) or '请查看本体任务记录'
                if _is_dead_share_error(exc):
                    _mark_dead_link(context, dead_links,
                                    _ent_url, exc)
                if ent['kind'] in ('pansou', 'juying') and ent.get('row'):
                    _record_issue(context, ent['source_label'], sid, exc, title=subs[sid].get('title'),
                                  target=target, entry=ent)
                fails.append('%s%s%s转存失败（%s分）：%s'
                             % (ent['source_label'], wash_txt, ep_txt,
                                ent['pts'], exc))
                continue
            _charged = _charged_of(r) if isinstance(r, dict) else None
            if _charged is None and isinstance(r, dict) and \
                    isinstance(r.get('data'), dict):
                _charged = _charged_of(r['data'])
            _txt_ent = _candidate_text(ent.get('cand')
                                       or ent.get('row') or {})
            _record_segments(
                context, episodes, have, progress, complete,
                quality, sid, target, ent['info'], _txt_ent,
                ent.get('cand_eps') or {}, qual=ent['qual'],
                source=ent['source_label'],
                transferred_at=_time.time())
            if ent['kind'] in ('pansou', 'juying') and ent.get('row'):
                _led = (pansou_ledger if ent['kind'] == 'pansou'
                        else juying_ledger)
                _led_path = (pansou_ledger_path
                             if ent['kind'] == 'pansou'
                             else juying_ledger_path)
                _led[_url_ledger_key(sid, target, ent['url'])] = {
                    'subscription_title': subs[sid].get('title'),
                    'sharer': _resource_sharer(ent['row']),
                    'resource_meta': _resource_meta(ent['row']),
                    'wash': ent.get('wash'), 'gap': ent.get('gap'),
                    'at': int(_time.time()), 'quality': (ent.get('qual') or {}).get('label'),
                    'movie': bool(ent['info'].get('movie')),
                    'complete_unknown': bool(ent['comp_unknown']),
                    'transferred': True, 'subscription_id': sid,
                    'target': target, 'season': ent['season'],
                    'episodes': sorted(_flatten_eps(
                        ent.get('cand_eps'))),
                    'segments': ent['info'].get('segments') or [],
                    'episode': 0 if ent['comp_unknown'] else ent['e'], 'offline': bool(ent.get('offline')),
                    'points_listed': ent.get('quote_pts', ent['pts']),
                    'points_charged': _charged,
                    'charge_confirmed': _charged is not None,
                    'points': _charged if _charged is not None else ent['pts']}
                try:
                    _led_path.parent.mkdir(
                        parents=True, exist_ok=True)
                    _save_json_locked(_led_path, _led)
                except Exception:
                    pass
            _stopped_now = _stop_segments(
                context, stopped, sid, subs.get(sid), ent['info'],
                _txt_ent, episodes, target, have, fetch=req,
                auto_stop=auto_stop)
            msg = _display_text(r.get('message'), 180) if isinstance(r, dict) else ''
            msg = msg or '已转存'
            if ent['kind'] == 'juying':
                _pts_txt = ('%s分（实扣，报价%s分）' % (_charged, ent['pts'])
                            if _charged is not None else
                            '%s分（报价，实扣未确认）' % ent['pts'])
            else:
                _pts_txt = '%s分' % ent['pts']
            result = ('%s已%s%s%s，%s：%s'
                      % (ent['source_label'], wash_txt,
                         ('离线提交到' + target) if ent.get('offline') else '转存', ep_txt,
                         _pts_txt, msg))
            _whole_now = _stopped_now and (
                _stop_whole(subs.get(sid) or {}, stopped)
                or _season_stopped(stopped, sid, ent['season']))
            if _whole_now:
                result += '；已完结，自动停止追更'
            results.append(result)
            pool_counts[bkey] = pool_counts.get(bkey, 0) + 1
            _round_eps |= _this_eps
            _round_done.add((sid, target))
            if _whole_now:
                break
        out = results + (['顺位兜底，前选失败：%s' % '；'.join(fails)]
                         if fails and results else fails)
        if out:
            transfer_result[bkey] = '；'.join(out)
        return transfer_result.get(bkey)

    for bkey in sorted(pool):
        first = len(pool[bkey]) - len(defer.get(bkey, []))
        if first:
            transfer_pool(bkey, pool[bkey][:first])
    for sid in sorted(subs):
        sub = subs[sid]
        if not sub.get('enabled'):
            _report(lines, sid, '《%s》已暂停，跳过（未查 Re0、栖影、盘搜、聚影）'
                         % sub.get('title'))
            continue
        if sid not in _re0_checked or sid in _incomplete:
            continue
        if not _rules_of(sub):
            _report(lines, sid, 'Re0·《%s》跳过：网盘规则全部停用，未转存'
                         % sub.get('title'))
            continue
        for rule in _rules_of(sub):
            target = rule['target_provider']
            st = detail.get((sid, target)) or {
                'count': 0, 'latest': (-1, 0), 'sources': set(),
                'reasons': {}, 'min_pts': None,
                'cap': _cap_for_source(params, 're0', sub, rule),
                'have': _have_text(have, sid, target, complete, sub=sub)}
            latest = _latest_text(st, sub)
            src = '、'.join(sorted(st['sources'])) or 'Re0'
            caps = st.get('caps') or {'Re0': {st['cap']}}
            cap_txt = '、'.join(
                '%s上限%s分' % (label, '/'.join(map(str, sorted(caps[label]))))
                for label in sorted(caps))
            pts_txt = (('新集候选最低%s分，' % st['min_pts'])
                       if st['min_pts'] is not None else '') + cap_txt
            if (sid, target) in transfer_result:
                result = transfer_result[(sid, target)]
            elif (sid, target) in defer:
                result = '按资源排序，本轮先由栖影转'
            elif not st['count']:
                result = '无候选，跳过'
            else:
                why = '、'.join(
                    '%s%s' % (k, '×%d' % v if v > 1 else '')
                    for k, v in st['reasons'].items()) or '无新集'
                result = '无新集，跳过：' + why
            _report(lines, sid,
                'Re0·《%s》→%s：来源%s，候选%d条，最新%s，已有%s，'
                '%s；%s' % (sub.get('title'), disk_label.get(target, target),
                            src, st['count'], latest, st['have'],
                            pts_txt, result))
    # 盘搜明细行
    for (sid, target) in sorted(pansou_detail):
        sub = subs[sid]
        st = pansou_detail[(sid, target)]
        latest = _latest_text(st, sub)
        if (sid, target) in transfer_result and \
                transfer_result[(sid, target)].startswith('盘搜'):
            result = transfer_result[(sid, target)]
        elif (sid, target) in defer:
            result = '按资源排序，本轮先由栖影转'
        elif not st['count']:
            result = '无候选，跳过'
        else:
            why = '、'.join(
                '%s%s' % (k, '×%d' % v if v > 1 else '')
                for k, v in st['reasons'].items()) or '无新集'
            result = '无新集，跳过：' + why
        _report(pansou_lines, sid,
            '盘搜·《%s》→%s：来源盘搜，候选%d条，最新%s，已有%s，'
            '0分；%s' % (sub.get('title'),
                         disk_label.get(target, target),
                         st['count'], latest, st['have'], result))
    lines += pansou_lines
    for (sid, target) in sorted(juying_detail):
        sub = subs[sid]
        st = juying_detail[(sid, target)]
        latest = _latest_text(st, sub)
        if (sid, target) in transfer_result and \
                transfer_result[(sid, target)].startswith('聚影'):
            result = transfer_result[(sid, target)]
        elif (sid, target) in defer:
            result = '按资源排序，本轮先由栖影转'
        elif not st['count']:
            result = '无候选，跳过'
        else:
            why = '、'.join(
                '%s%s' % (k, '×%d' % v if v > 1 else '')
                for k, v in st['reasons'].items()) or '无新集'
            result = '无新集，跳过：' + why
        _jpts = ('候选最低报价%s分' % st['min_pts']
                 if st.get('min_pts') is not None else '报价未知')
        _report(juying_lines, sid,
            '聚影·《%s》→%s：来源聚影，候选%d条，最新%s，已有%s，'
            '%s；%s' % (sub.get('title'),
                        disk_label.get(target, target),
                        st['count'], latest, st['have'], _jpts, result))
    lines += juying_lines
    # 不让栖影的兜底检索或旧待转存队列在其他来源的续查中重新执行。
    params['_not_due_sids'] += list(_body_pending)
    _haven_subs = subs
    if _resume:
        _haven_subs = {sid: sub for sid, sub in subs.items()
                       if sid not in _resume or 'hdhaven' in _resume[sid]}
        params['_not_due_sids'] += list(set(subs) - set(_haven_subs))
    lines += hdhaven_chase(params, context, _haven_subs, have, _rules_of,
                           disk_label, req, ledger, ledger_path,
                           complete, quality=quality,
                           prefetched=haven_prefetch,
                           stopped=stopped, episodes=episodes,
                           checks=checks, dead_links=dead_links)
    # 栖影让位兜底：栖影没转成（失败/跳过）时顺位转 Re0/盘搜候选
    for bkey in sorted(defer):
        sid, target = bkey
        entries = [e for e in defer[bkey]
                   if _classify_segments(
                       e['info'],
                       _candidate_text(e.get('cand')
                                       or e.get('row') or {}),
                       episodes, sid, target, have, e['qual'],
                       quality, complete, stopped=stopped,
                       auto_stop=auto_stop,
                       sub=subs.get(sid))[0] != 'skip'
                   and not (bkey in _round_done
                            and _classify_segments(
                                e['info'],
                                _candidate_text(e.get('cand')
                                                or e.get('row') or {}),
                                episodes, sid, target, have,
                                e['qual'], quality, complete,
                                stopped=stopped,
                                auto_stop=auto_stop,
                                sub=subs.get(sid))[0] == 'wash')]
        if entries:
            result = transfer_pool(bkey, entries)
            if result:
                _report(lines, sid, '顺位兜底·《%s》→%s：%s'
                             % (subs[sid].get('title'),
                                disk_label.get(target, target), result))
    # 仅在检查结束时记跨来源的有效观察，页面刷新绝不增加次数。
    try:
        _track_idle(context, subs, _ran, _re0_ok, _results, _resume, _queue,
                    _body_pending, body_done | _round_done, have, episodes, int(search_started))
    except (OSError, TypeError, ValueError):
        pass  # 展示统计异常不阻断已完成的检查
    # 本轮核对结果入只读快照，页面打开先读快照显示已核对
    # 进度，不等耗时补充；快照只供展示，防重/扣分/完结/
    # 撤账仍用本轮可信数据，不依赖页面缓存。
    try:
        _entries = {}
        for _sid, _sub in subs.items():
            _tgts = []
            for _rule in _rules_of(_sub):
                _t = _rule['target_provider']
                _seasons = _have_map(have, _sid, _t)
                _cmap = _complete_map(complete, _sid, _t)
                _hs = _season_key((_sub.get('metadata') or {}).get('season'))
                if not _hs and _seasons:
                    _hs = max(_seasons, key=lambda x: (
                        -1 if x is None else x, _seasons[x]))
                _tgts.append({
                    'provider': _t,
                    'have_ep': _seasons.get(_hs, 0) if _hs is not None
                    else 0,
                    'have_season': _hs,
                    'have_seasons': {str(k): v
                                     for k, v in _seasons.items()},
                    'have_complete': _hs in _cmap,
                    'have_complete_ep': _cmap.get(_hs),
                    'missing_eps': sorted(_gap_eps(
                        episodes, _sid, _t, _hs,
                        _seasons.get(_hs, 0) if _hs is not None
                        else 0))[:20],
                    'waiting_eps': sorted(_waiting_eps(
                        episodes, _sid, _t, _hs))[:20],
                    'max_points': _rule.get('max_points')})
            _entries[_sid] = {
                'rule_version': _rule_version(
                    {**_sub, 'targets': _tgts}),
                'targets': _tgts,
                'finished_confirmed': False,
                'finished_stopped': bool(
                    auto_stop and _stop_whole(_sub, stopped)),
                'finished_seasons': sorted(
                    x for x in _stopped_seasons(stopped, _sid)
                    if x is not None)}
        if _entries:
            _verified_snapshot_write(context, _entries, merge=True)
    except Exception:
        pass
    if _params_in is not None:
        _params_in['_history_groups'] = _report_groups(lines, subs)
    return '追更完成：\n' + '\n'.join(lines)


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


def _global_cap(params):
    """全局上限：未设置默认 10，显式 0 保留 0，非法值按 0 不扣分。"""
    return _effective_cap(
        [(params or {}).get('hdhaven_global_max_points')])


def hdhaven_chase(params, context, subs, have, rules_of, disk_label,
                  req, ledger, ledger_path, complete=None,
                  quality=None, prefetched=None, stopped=None, episodes=None,
                  checks=None, dead_links=None):
    """栖影联动：按订阅 TMDB 查栖影，只追新集，积分三级上限内解锁转存。

    额度优化：按订阅 interval_minutes 到期才查（心跳 5 分钟只扫到期），
    一部剧一次查询本地分网盘，结果缓存 30 分钟；读栖影插件额度熔断，
    每日联动子预算（默认 100 次计额度调用）本地计数，满了停联动保频道。
    积分上限 = min(全局, 订阅, 网盘规则, 网盘偏好, 栖影分来源上限)，
    全局默认 10，分来源留空不参与；
    发给服务端的 max_points = min(上限, 已确认价格)，免费/已解锁
    只授权 0；价格未知先查详情，仍未知跳过。解锁发请求前预留
    本轮名额（≤10）并落账尝试，成功立即保存链接并按接口实际
    余额更新，结果不明先核对不盲目重解锁，已有链接重试不占名额。
    待转存队列/已解锁链接/检索与详情缓存/联动子预算/额度熔断
    全部按当前栖影账号隔离；旧账本归属不明暂停自动复用。
    """
    import json, time, urllib.error, urllib.parse, urllib.request
    if not _source_enabled(params, 'hdhaven_enabled', True):
        return ['栖影联动已关闭，跳过']
    manual_force = bool(params.get('manual_force'))
    if complete is None:
        complete = _load_complete(context)
    if stopped is None:
        stopped = _load_stopped(context)
    auto_stop = _complete_auto_stop(params)
    if quality is None:
        quality = _load_quality(context)
    if episodes is None:
        episodes = _load_episodes(context)
    prefetched = prefetched or {}
    lines = []
    token = _hdhaven_token(params, context)
    scope = _haven_account_scope(token)

    if dead_links is None:
        dead_links = _load_dead_links(context)
    if checks is None:
        checks = _TransferChecks(context, subs=subs, fetch=req, memo={})

    def save_ledger():
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        _save_json_locked(ledger_path, ledger)

    def do_transfer(desc, sid, target, e, slug, url, code, reused,
                    season=None, ledger_key=None, qual=None,
                    info=None, text='', sub=None, wash=False):
        """转存并记账；已有链接复用不解锁、不占本轮解锁名额。
        失败进待转存队列退避重试（5/15/30/60 分钟），不依赖
        候选再次出现或检查间隔到期。账本条目带当前账号 scope。"""
        ent = ledger.get(ledger_key) if ledger_key else None
        if not isinstance(ent, dict):
            _k, ent, _f, _fs = _find_ledger(ledger, scope, slug)
            ledger_key = _k or _ledger_key(scope, slug)
            if not isinstance(ent, dict):
                ent = {}
                ledger[ledger_key] = ent
        if checks.blocked(sid, target, info, text, url=url, slug=slug):
            return
        _comp_unknown = (e == COMPLETE_UNKNOWN_EP)
        _segs = _segments_of(info, text) if info is not None else []
        _eps_by_season = {}
        for _sg in _segs:
            if _sg['end'] and _sg['end'] != COMPLETE_UNKNOWN_EP:
                _eps_by_season[_sg['season']] = set(range(
                    _sg['start'] or _sg['end'], _sg['end'] + 1)) \
                    if _sg['start'] else {_sg['end']}
            else:
                _eps_by_season[_sg['season']] = set()
        if len(_segs) <= 1 and info is not None:
            _eps_by_season = {season: _candidate_episodes(info, text)}
        _cand_eps = _flatten_eps(_eps_by_season) or (
            {e} if e and not _comp_unknown else set())
        ent.update({'slug': slug, 'account_scope': scope,
                    'subscription_id': sid, 'target': target,
                    'season': _season_key(season),
                    'episode': 0 if _comp_unknown else e,
                    'episodes': sorted(_cand_eps),
                    'episodes_by_season': {
                        '' if k is None else str(k): sorted(v)
                        for k, v in _eps_by_season.items()},
                    'segments': _segs,
                    'complete_unknown': _comp_unknown,
                    'movie': bool((info or {}).get('movie')
                                  or _is_movie_sub(sub)),
                    'share_url': url, 'access_code': code,
                    'at': int(time.time())})
        if wash:
            ent['wash'] = True
        if sub and sub.get('title'):
            ent['subscription_title'] = sub['title']
        if qual and qual.get('label'):
            ent['quality'] = qual['label']
        ent['transfer_attempts'] = (
            _nonneg_int(ent.get('transfer_attempts')) or 0) + 1
        # 光鸭裸链接+password 字段（本体拼 code=），旧账本
        # password=/pwd= 链接在此归一化；115 保持 password 参数
        url, code = _normalize_share(url, target, code)
        ent['share_url'] = url
        ent['access_code'] = code
        try:
            if _dead_link_blocked(dead_links, url):
                raise RuntimeError('分享已失效')
            if str(url).lower().startswith(('magnet:', 'ed2k:')):
                if not _offline_target_ok(url, target):
                    raise RuntimeError(
                        '离线链接不支持提交到%s' % target)
                r = req('/api/media/resources/offline', 'POST',
                        {'source': 'plugin:ttd-hdhaven:hdhaven',
                         'provider': target, 'link': url})
            else:
                body = {'source': 'plugin:ttd-hdhaven:hdhaven',
                        'provider': target, 'target_provider': target,
                        'share_url': url}
                if code:
                    body['password'] = code
                r = req('/api/media/resources/transfer', 'POST', body)
            _check_transfer_receipt(r)
        except Exception as exc:
            ent['transferred'] = False
            if _transfer_unknown(exc):
                checks.hold(sid, target, info, text, ent.get('subscription_title'),
                            '栖影', ent.get('wash'), url=url, slug=slug)
                ent['transfer_state'] = 'unknown'
                ent.pop('next_retry_at', None)
                ent.pop('transfer_reason', None)
                save_ledger()
                _report(lines, sid, desc + ' 转存待核对，请查看资源账本')
                return
            exc = _transfer_reason(exc) or '请查看本体任务记录'
            ent['transfer_reason'] = _issue_reason(exc)
            if _is_dead_share_error(exc):
                # 分享已死：拉黑且不再进待转存重试，免得每轮刷屏；
                # 临时失败（超时/队列满等）仍走下面退避重试。
                ent['transfer_state'] = 'dead'
                ent.pop('next_retry_at', None)
                if not _dead_link_blocked(dead_links, url):
                    _mark_dead_link(context, dead_links, url, exc)
                try:
                    save_ledger()
                except Exception:
                    pass
                _report(lines, sid, desc
                        + ' 转存失败，分享已失效不再重试：%s' % exc)
                return
            ent['transfer_state'] = 'failed'
            backoff = (300, 900, 1800, 3600)[
                min(ent['transfer_attempts'] - 1, 3)]
            ent['next_retry_at'] = int(time.time()) + backoff
            try:
                save_ledger()
            except Exception:
                pass
            _report(lines, sid, desc + (
                ' 复用已解锁链接转存失败（未重复解锁，约%d分钟后重试）：%s'
                % (backoff // 60, exc) if reused else
                ' 已解锁但转存失败，链接已保存进待转存队列'
                '（约%d分钟后重试，不重复解锁）：%s' % (backoff // 60, exc)))
            return
        ent['transferred'] = True
        ent['transfer_state'] = 'transferred'
        ent.pop('transfer_reason', None)
        _rd = params.get('_round_done')
        if isinstance(_rd, set):
            _rd.add((sid, target))
        ent.pop('next_retry_at', None)
        # 同资源同订阅/网盘/集数的归属不明旧条目已被当前账号
        # 确认并转存，标记 superseded，免得每轮重复报暂停复用
        for _k, _other in ledger.items():
            if _other is ent or not isinstance(_other, dict):
                continue
            if _ledger_entry_scope(_k, _other):
                continue
            if _ledger_entry_slug(_k, _other) == str(slug) \
                    and _other.get('subscription_id') == sid \
                    and _other.get('target') == target \
                    and (_ep_int(_other.get('episode')) or 0) == e \
                    and _other.get('share_url') \
                    and not _other.get('transferred'):
                _other['transfer_state'] = 'superseded'
        saved = True
        try:
            save_ledger()
        except Exception:
            saved = False
        _progress_h = _load_progress(context)
        _record_segments(
            context, episodes, have, _progress_h, complete,
            quality, sid, target,
            info or {'season': season, 'start': None, 'end': e,
                     'is_complete': _comp_unknown},
            text, _eps_by_season, qual=qual, source='栖影',
            transferred_at=time.time())
        stop_txt = ''
        if info is not None and _stop_segments(
                context, stopped, sid, sub, info, text, episodes,
                target, have, fetch=req, auto_stop=auto_stop) \
                and (_stop_whole(sub or {}, stopped)
                     or _season_stopped(stopped, sid, season)):
            stop_txt = '；已完结，自动停止追更'
        _report(lines, sid, desc + (
            ' 已复用已解锁链接转存：%s' if reused else ' 已解锁转存：%s')
            % ((_display_text(r.get('message'), 180) if isinstance(r, dict)
                else '') or '已转存') + ('' if saved else '（账本保存失败）')
            + stop_txt)

    # 待转存队列先行：当前账号已解锁链接重试不受检查间隔/候选
    # 消失/栖影额度影响（转存只走本体）；暂停/删除/目标停用/季
    # 不符不转。其它账号或旧账本归属不明的链接暂停自动复用，
    # 保留不动，切回原账号（或确认归属）再处理。
    _now = int(time.time())
    attempted_pending = set()
    _haven_memo = (context or {}).get('_chase_details', {})
    for _key in sorted(ledger):
        _ent = ledger.get(_key)
        if not isinstance(_ent, dict) or not _ent.get('share_url') \
                or _ent.get('transferred') \
                or _ent.get('unlock_state') not in (None, 'unlocked') \
                or _ent.get('transfer_state') == 'superseded' \
                or _dead_link_blocked(dead_links, _ent.get('share_url')):
            continue
        _slug = _ledger_entry_slug(_key, _ent)
        _sid, _target = _ent.get('subscription_id'), _ent.get('target')
        _sub = subs.get(_sid)
        _ep = _ep_int(_ent.get('episode')) or 0
        _season = _season_key(_ent.get('season'))
        _ep_unknown = (_ep == COMPLETE_UNKNOWN_EP
                       or bool(_ent.get('complete_unknown')))
        if _ep_unknown:
            _ep = COMPLETE_UNKNOWN_EP
        _pend_info = _normalize_candidate(
            context, _sub,
            {'season': _season, 'start': None,
             'end': _ep, 'is_complete': _ep_unknown,
             'siblings': _ent.get('episodes') or [],
             'segments': _ent.get('segments') or [],
             'movie': _is_movie_sub(_sub)},
            req, _haven_memo)
        _season = _season_key(_pend_info.get('season'))
        _ep_txt = _range_text(_pend_info)
        _desc = ('栖影·《%s》→%s：待转存%s（已解锁链接）'
                 % ((_sub or {}).get('title') or '订阅',
                    disk_label.get(_target, _target), _ep_txt))
        if _sid in (params.get('_not_due_sids') or []):
            continue  # 未到期整轮不判不转，待转存等到期/手动
        _replay_pend, _note_pend = _ledger_identity(_sub, _ent)
        if not _replay_pend:
            _report(lines, _sid, _desc + ' 跳过：' + _note_pend)
            continue
        issue = _episode_issue(context, _sub, _pend_info, _target, req, _haven_memo)
        if issue:
            _report(lines, _sid, _desc + ' 跳过：' + issue)
            continue
        if checks.blocked(_sid, _target, _pend_info,
                          url=_ent.get('share_url'), slug=_slug):
            continue
        if _all_segments_blocked(_pend_info, '', _sub, stopped,
                                 auto_stop):
            continue  # 全部分段已完结停止，待转存不再转
        _ent_scope = _ledger_entry_scope(_key, _ent)
        if not scope or _ent_scope != scope:
            _report(lines, _sid, _desc + (
                ' 跳过：旧账本账号归属不明，暂停自动复用，链接保留'
                if not _ent_scope else
                ' 跳过：非当前栖影账号的已解锁链接，暂停自动复用，链接保留'))
            continue
        if not _sub or not _sub.get('enabled'):
            _report(lines, _sid, _desc + ' 跳过：订阅已暂停或已删除，链接保留')
            continue
        if _target not in ('115', '123', 'guangya') or _target not in [
                r['target_provider'] for r in rules_of(_sub)]:
            _report(lines, _sid, _desc + ' 跳过：目标网盘规则已停用，链接保留')
            continue
        current_rule = next(r for r in rules_of(_sub) if r['target_provider'] == _target)
        if _sharer_blocked(_ent, {**_pref_dict(_sub), **_pref_dict(current_rule)}):
            _report(lines, _sid, _desc + ' 跳过：待转存分享者不符合独占设置，链接保留')
            continue
        if _all_segments_blocked(_pend_info, '', _sub, stopped,
                                 False):
            _report(lines, _sid, _desc + ' 跳过：季号与订阅不符，链接保留')
            continue
        if _ep_unknown and _has_complete(complete, _sid, _target,
                                         _season):
            _ent['transfer_state'] = 'superseded'
            try:
                save_ledger()
            except Exception:
                pass
            _report(lines, _sid, _desc + ' 跳过：已有全集（集数未知），不再重复转存')
            continue
        _pend_eps = {v for v in (_ep_int(x) for x in
                                 _ent.get('episodes') or [])
                     if v and v != COMPLETE_UNKNOWN_EP} or \
            ({_ep} if _ep and not _ep_unknown else set())
        if not _ep_unknown and _ep and _ep <= _effective_have(
                have, _sid, _target, _season) and not (
                    _pend_eps & _gap_eps(
                        episodes, _sid, _target, _season,
                        _effective_have(have, _sid, _target,
                                        _season))):
            _ent['transfer_state'] = 'superseded'
            try:
                save_ledger()
            except Exception:
                pass
            _report(lines, _sid, _desc + ' 跳过：已有同集，不再重复转存')
            continue
        if int(_ent.get('next_retry_at') or 0) > _now and not manual_force:
            _report(lines, _sid, _desc + ' 退避中，约%d分钟后重试'
                         % max(1, (int(_ent['next_retry_at']) - _now) // 60))
            continue
        _url = str(_ent['share_url'])
        _code = _ent.get('access_code') or ''
        attempted_pending.add(_slug)
        do_transfer(_desc, _sid, _target, _ep, _slug, _url, _code, True,
                    season=_season, ledger_key=_key,
                    info={**_pend_info,
                          'start': min(_pend_eps) if _pend_eps
                          else _pend_info.get('start'),
                          'siblings': sorted(_pend_eps)},
                    text='', sub=_sub)
    if not _hdhaven_relay_available():
        return lines + ['栖影联动跳过：中转未配置']
    if not token:
        return lines + ['栖影联动跳过：未找到栖影授权，请先在栖影插件授权']
    if _sibling_quota_exceeded(context, scope=scope):
        # 同账号今日额度已满：检索/详情/解锁等计费接口整轮不发
        # （待转存已在上面处理，只走本体不计栖影额度）
        return lines + ['栖影联动跳过：今日额度已用完（零点重置）']
    global_cap = _global_cap(params)
    try:
        budget = int(params.get('hdhaven_daily_budget') or 100)
    except (TypeError, ValueError):
        budget = 100
    if budget <= 0:
        budget = 100
    data_dir = Path((context or {}).get('data_dir') or '.')
    state_path = data_dir / 'hdhaven_state.json'
    try:
        state_doc = json.loads(state_path.read_text(encoding='utf-8'))
    except Exception:
        state_doc = {}
    if not isinstance(state_doc, dict):
        state_doc = {}
    # 检索/详情缓存、检查间隔、联动子预算按账号分桶；旧版顶层
    # 状态归属不明不复用（保留在文件里不动，新状态写 accounts）。
    accounts = state_doc.get('accounts')
    if not isinstance(accounts, dict):
        accounts = {}
        state_doc['accounts'] = accounts
    state = accounts.get(scope)
    if not isinstance(state, dict):
        state = {}
        accounts[scope] = state
    if state.get('quota_date') != _today_cst():
        state['quota_date'] = _today_cst()
        state['quota_used'] = 0
    if not isinstance(state.get('last_check'), dict):
        state['last_check'] = {}
    if not isinstance(state.get('cache'), dict):
        state['cache'] = {}
    if not isinstance(state.get('detail_cache'), dict):
        state['detail_cache'] = {}
    now = int(time.time())

    def save_state():
        try:
            _save_json_locked(state_path, state_doc)
        except Exception:
            pass

    def haven(path, method='GET', body=None, counted=True):
        if counted:
            if state.get('quota_used', 0) >= budget:
                raise RuntimeError('联动子预算已用完（%d/%d）'
                                   % (state['quota_used'], budget))
            state['quota_used'] = state.get('quota_used', 0) + 1
        r = urllib.request.Request(
            HDHAVEN_API + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Content-Type': 'application/json',
                     'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                   'AppleWebKit/537.36 (KHTML, like Gecko) '
                                   'Chrome/131.0 Safari/537.36'})
        r.add_unredirected_header('Authorization', 'Bearer ' + token)
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                payload = json.loads(resp.read().decode('utf-8', 'replace'))
        except urllib.error.HTTPError as exc:
            raw = ''
            try:
                raw = exc.read().decode('utf-8', 'replace')
            except Exception:
                pass
            msg = ''
            try:
                doc = json.loads(raw)
                if isinstance(doc, dict):
                    msg = str(doc.get('message') or doc.get('error')
                              or doc.get('code') or '')
            except Exception:
                pass
            if 'DAILY_QUOTA' in msg or 'DAILY_QUOTA' in raw:
                state['quota_used'] = budget
                _mark_sibling_quota(context, scope)
            # 4xx 明确拒绝（未扣分）与超时/5xx 结果不明分开记账
            raise _HavenError(
                msg or '栖影接口返回 %d' % exc.code, status=exc.code,
                definite=exc.code in (400, 401, 403, 404, 409, 422, 429))
        except Exception as exc:
            if 'DAILY_QUOTA' in str(exc):
                state['quota_used'] = budget
                _mark_sibling_quota(context, scope)
            raise _HavenError(str(exc) or '栖影接口请求失败')
        if isinstance(payload, dict) and (
                payload.get('success') is False
                or payload.get('ok') is False
                or (payload.get('code') not in (None, 0, 200, '0', '200')
                    and (payload.get('message') or payload.get('error')))):
            msg = str(payload.get('message') or payload.get('error')
                      or payload.get('code') or '栖影接口返回失败')
            if 'DAILY_QUOTA' in msg:
                state['quota_used'] = budget
                _mark_sibling_quota(context, scope)
            raise _HavenError(msg, status=200, definite=True)
        return payload.get('data', payload) \
            if isinstance(payload, dict) else payload

    def confirm_price(slug, target):
        """价格未知先查详情确认（计额度、按账号缓存 30 分钟）。

        返回 (标价, 已解锁, 成本, 失败说明)；详情仍未知/查不到
        成本为 None，调用方跳过不解锁。手动轮不读详情缓存。"""
        hit = state['detail_cache'].get(slug) or {}
        if not manual_force and isinstance(hit, dict) \
                and now - int(hit.get('at') or 0) < 1800 \
                and 'cost' in hit:
            return (hit.get('price'), bool(hit.get('owned')),
                    hit.get('cost'), '')
        if state.get('quota_used', 0) >= budget:
            return None, False, None, '联动子预算已用完'
        try:
            detail = haven('/resources/%s'
                           % urllib.parse.quote(slug, safe=''))
        except Exception as exc:
            save_state()
            return None, False, None, (
                '今日额度已用完' if 'DAILY_QUOTA' in str(exc)
                else '查详情失败')
        if not isinstance(detail, dict):
            detail = {}
        detail_slug = str(detail.get('slug') or '')
        _pan_raw = str(detail.get('pan_type') or '').strip().lower()
        pan = {'115': '115', '123': '123', 'guangya': 'guangya',
               '光鸭': 'guangya'}.get(_pan_raw)
        if _pan_raw in ('magnet', 'ed2k') or \
                '离线到' in str(detail.get('remark') or ''):
            pan = None  # 离线条目按类型提交三网盘，不按 pan 拦
        if (detail_slug and detail_slug != slug) \
                or (pan and pan != target):
            price, owned, cost = None, False, None
        else:
            price, owned, cost = _price_of(detail)
        state['detail_cache'][slug] = {
            'at': int(time.time()), 'price': price,
            'owned': owned, 'cost': cost}
        if len(state['detail_cache']) > 200:
            for k in sorted(state['detail_cache'],
                            key=lambda k: state['detail_cache'][k].get(
                                'at', 0))[:-200]:
                state['detail_cache'].pop(k, None)
        save_state()
        return price, owned, cost, ''

    # 无到期订阅整轮零接口（含 /me）
    _due = False
    for _sid, _sub in subs.items():
        if not _sub.get('enabled') or not (_sub.get('tmdb_id') or _sub.get('external_id')):
            continue
        if not any(r['target_provider'] in ('115', '123', 'guangya')
                   for r in rules_of(_sub)):
            continue
        try:
            _iv = max(30, min(int(_sub.get('interval_minutes') or 360), 10080))
        except (TypeError, ValueError):
            _iv = 360
        if manual_force or _sid in prefetched or now - int(state['last_check'].get(str(_sid)) or 0) >= _iv * 60:
            _due = True
            break
    if not _due:
        out = list(lines)
        for _sid in sorted(subs):
            _sub = subs[_sid]
            if not _sub.get('enabled'):
                continue
            try:
                _iv = max(30, min(int(_sub.get('interval_minutes') or 360),
                                  10080))
            except (TypeError, ValueError):
                _iv = 360
            _left = max(0, _iv - (now - int(
                state['last_check'].get(str(_sid)) or 0)) // 60)
            if not rules_of(_sub):
                out.append('栖影·《%s》跳过：网盘规则全部停用，未解锁'
                           % _sub.get('title'))
            elif not any(r['target_provider'] in ('115', '123', 'guangya')
                         for r in rules_of(_sub)):
                out.append('栖影·《%s》跳过：栖影联动只查 115/123/光鸭，'
                           '本订阅网盘不在内' % _sub.get('title'))
            else:
                out.append('栖影·《%s》跳过：未到检查间隔（每%d分钟查，'
                           '约%d分钟后再查），本轮未查最新集'
                           % (_sub.get('title'), _iv, _left))
        out.append('栖影联动子预算 %d/%d'
                   % (state.get('quota_used', 0), budget))
        return out
    balance = None
    try:
        me = haven('/me', counted=False)
        balance = _balance_of(me, include_points=True)
    except Exception as exc:
        return lines + ['栖影联动跳过：查账号失败（%s），未解锁未扣分' % exc]
    pan_of = {'115': '115', '123': '123', 'guangya': 'guangya'}
    unlocked_this_round = 0

    skipped_not_due = 0
    for sid in sorted(subs):
        sub = subs[sid]
        if not sub.get('enabled'):
            continue
        tmdb = sub.get('tmdb_id') or sub.get('external_id')
        if not tmdb:
            _report(lines, sid, '栖影·%s 跳过：订阅无 TMDB ID' % sub.get('title'))
            continue
        all_rules = rules_of(sub)
        if not all_rules:
            _report(lines, sid, '栖影·《%s》跳过：网盘规则全部停用，未解锁'
                         % sub.get('title'))
            continue
        rules = [r for r in all_rules if r['target_provider'] in pan_of]
        if not rules:
            _report(lines, sid, '栖影·《%s》跳过：栖影联动只查 115/123/光鸭，'
                         '本订阅网盘不在内' % sub.get('title'))
            continue
        try:
            interval = int(sub.get('interval_minutes') or 360)
        except (TypeError, ValueError):
            interval = 360
        interval = max(30, min(interval, 10080))
        last = int(state['last_check'].get(str(sid)) or 0)
        if not manual_force and sid not in prefetched and now - last < interval * 60:
            skipped_not_due += 1
            _report(lines, sid, '栖影·《%s》跳过：未到检查间隔（每%d分钟查，'
                         '约%d分钟后再查），本轮未查最新集'
                         % (sub.get('title'), interval,
                            max(0, interval - (now - last) // 60)))
            continue
        # 一部剧一次查询（不带 pan），本地分网盘；30 分钟缓存。
        # 同轮预取到的直接用（已计数，不重复查栖影刷额度）。
        cache_key = 'v2:%s:%s' % (tmdb, sub.get('media_type') or 'tv')
        hit = state['cache'].get(cache_key) or {}
        pre = prefetched.get(sid)
        if pre is not None and pre.get('skipped'):
            _report(lines, sid, '栖影·《%s》跳过：%s'
                         % (sub.get('title'), pre['skipped']))
            continue
        if pre is not None and pre.get('error'):
            if pre['error'] == 'DAILY_QUOTA':
                _report(lines, sid, '栖影·%s 跳过：今日额度已用完（零点重置）'
                             % sub.get('title'))
            else:
                _report(lines, sid, '栖影·%s 查询失败：%s'
                             % (sub.get('title'), pre['error']))
            save_state()
            continue
        if pre is not None:
            rows = pre.get('rows') or []
            state['cache'][cache_key] = {'at': now, 'rows': rows}
        elif not manual_force and hit.get('rows') is not None and now - int(hit.get('at') or 0) < 1800:
            rows = hit['rows']
        else:
            # 经本体检索栖影：集数由本体解析成结构化字段，插件不解析文本
            if state.get('quota_used', 0) >= budget:
                _report(lines, sid, '栖影·%s 跳过：联动子预算已用完' % sub.get('title'))
                save_state()
                continue
            state['quota_used'] = state.get('quota_used', 0) + 1
            try:
                resp = req('/api/media/resources/search', 'POST', {
                    'title': sub.get('title') or '',
                    'media_type': sub.get('media_type') or 'tv',
                    'tmdb_id': int(tmdb),
                    'sources': ['plugin:ttd-hdhaven:hdhaven']})
            except Exception as exc:
                _report(lines, sid, '栖影·%s 查询失败：%s' % (sub.get('title'), exc))
                save_state()
                continue
            data = resp.get('data') or {}
            errs = data.get('errors') or []
            if errs:
                err = errs[0] if isinstance(errs[0], dict) else {}
                if err.get('error_code') == 'quota_exceeded' or \
                        'DAILY_QUOTA' in str(err.get('error') or ''):
                    state['quota_used'] = budget
                    _mark_sibling_quota(context, scope)
                    _report(lines, sid, '栖影·%s 跳过：今日额度已用完（零点重置）'
                                 % sub.get('title'))
                else:
                    _report(lines, sid, '栖影·%s 查询失败：%s'
                                 % (sub.get('title'),
                                    err.get('error') or err.get('code') or errs))
                save_state()
                continue
            rows = data.get('items') or []
            state['cache'][cache_key] = {'at': now, 'rows': rows}
            if len(state['cache']) > 30:
                for k in sorted(state['cache'],
                                key=lambda k: state['cache'][k].get('at', 0))[:-30]:
                    state['cache'].pop(k, None)
        state['last_check'][str(sid)] = now
        for rule in rules:
            target = rule['target_provider']
            label = disk_label.get(target, target)
            if sid in (params.get('_body_pending') or []):
                _report(lines, sid, '栖影·《%s》→%s：本体后台转存未落定，'
                             '本轮不重复解锁转存'
                             % (sub.get('title'), label))
                continue
            if '%s|%s' % (sid, target) in (
                    params.get('_body_done') or []):
                _report(lines, sid, '栖影·《%s》→%s：本体本轮已转存，'
                             '不重复解锁转存'
                             % (sub.get('title'), label))
                continue
            pref = {**_pref_dict(sub), **_pref_dict(rule)}
            cap = _cap_for_source(params, 'hdhaven', sub, rule,
                                   global_cap)
            cands = []
            issue = ''
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if _haven_offline_row(row):
                    if not _offline_on(params) or \
                            not _haven_offline_target_ok(row, target):
                        continue  # 离线开关关/目标不支持不进联动
                elif (row.get('provider') or '').strip() != pan_of[target]:
                    continue
                if not _identity_ok(sub, row)[0]:
                    continue
                # 只读本体结构化集数；订阅指定季且季号不符跳过
                info = _normalize_candidate(
                    context, sub,
                    _movie_info(_row_episode(row), sub), req,
                    _haven_memo)
                risk = _episode_issue(context, sub, info, target, req, _haven_memo)
                if risk:
                    issue = risk
                    continue
                if _all_segments_blocked(info, _candidate_text(row),
                                         sub, stopped, auto_stop):
                    continue
                e = info['end']
                price, owned, cost = _price_of(row)
                if not _haven_pref_match(row, pref, rule):
                    continue
                season = _season_key(info['season'])
                cands.append((season, e, _pref_rank(row, pref),
                              cost if cost is not None else 10 ** 9,
                              row, info, price, owned, cost))
            # 排序：补缺口优先、再追新；同集数高画质优先、再比积分
            def _kind_of(c):
                return _classify_segments(
                    c[5], _candidate_text(c[4]), episodes, sid, target,
                    have,
                    _quality_of(c[4], _wash_strategy(params, target)),
                    quality, complete, stopped=stopped,
                    auto_stop=auto_stop, sub=sub)[0]
            def _haven_key(x):
                return _pool_key(
                    x[0], x[5], x[8], _quality_of(x[4], _wash_strategy(params, target)), x[2],
                    sharer_rank=_sharer_rank(x[4], pref),
                    priority=_source_priority(params, sub, target, 'hdhaven'),
                    gap=_kind_of(x) == 'gap',
                    offline=_haven_offline_row(x[4]),
                    movie=bool(x[5].get('movie')))
            cands.sort(key=_haven_key)
            def _is_new(c):
                _k = _kind_of(c)
                # 同轮已转一份（盘搜/Re0/聚影先转）：栖影不再叠加洗版
                if _k == 'wash' and isinstance(
                        params.get('_round_done'), set) and \
                        (sid, target) in params['_round_done']:
                    return False
                return _k != 'skip'
            new = [c for c in cands if _is_new(c)]
            have_txt = _have_text(have, sid, target, complete, sub=sub)
            if issue:
                _report(lines, sid, '栖影·《%s》→%s：跳过，%s' % (sub.get('title'), label, issue))
            if not new:
                if issue and not cands:
                    continue
                top = cands[0] if cands else None
                top_txt = (_ep_text(top[0], top[1],
                                    _is_complete_unknown(top[5]),
                                    movie=bool(top[5].get('movie')))
                           if top else '第0集')
                _report(lines, sid, '栖影·《%s》→%s：来源栖影，候选%d条，'
                             '最新%s，已有%s，上限%s分；无新集，跳过'
                             % (sub.get('title'), label, len(cands),
                                top_txt, have_txt, cap))
                continue
            chosen = None
            skip_reasons = []
            detail_checks = 0
            for cand in new:
                # 首选栖影不可用时，不能让低顺位的付费候选抢在别站免费资源前。
                alternate = (params.get('_alternate_keys') or {}).get((sid, target))
                if alternate is not None and alternate < _haven_key(cand):
                    skip_reasons.append('其他来源顺位更高')
                    break
                season, e, _qr, _sc, row, info, price, owned, cost = cand
                ep_txt = _range_text(info, _candidate_text(row))
                slug = str(row.get('slug') or '')
                ent_key, ent, foreign, foreign_scope = \
                    _find_ledger(ledger, scope, slug) if slug \
                    else (None, None, None, '')
                if (ent and ent.get('share_url') and _sharer_blocked(ent, pref)):
                    skip_reasons.append(ep_txt + '旧链接分享者不符合独占设置')
                    continue
                if checks.blocked(sid, target, info, _candidate_text(row),
                                  url=(ent or {}).get('share_url') or row.get('share_url'), slug=slug):
                    skip_reasons.append(ep_txt + '转存待核对')
                    continue
                if (_dead_link_blocked(dead_links, (ent or {}).get('share_url'))
                        or _dead_link_blocked(dead_links, row.get('share_url'))):
                    skip_reasons.append(ep_txt + '分享已失效')
                    continue
                if slug in attempted_pending:
                    skip_reasons.append(ep_txt + '待转存本轮已重试')
                    continue
                if ent and ent.get('share_url') \
                        and not ent.get('transferred'):
                    if int(ent.get('next_retry_at') or 0) > int(time.time()) \
                            and not manual_force:
                        skip_reasons.append(ep_txt + '待转存退避中')
                        continue
                    chosen = (cand, slug, ent_key, ent, False)
                    break
                if cost is None and slug and detail_checks < 3:
                    if unlocked_this_round >= 10:
                        skip_reasons.append(
                            ep_txt + '本轮解锁已达10个上限')
                        continue
                    if state.get('quota_used', 0) + 2 > budget:
                        # 详情+解锁各计 1 次子预算，不够就不查详情，
                        # 把剩余额度留给已知价候选
                        skip_reasons.append(
                            ep_txt + '价格未知（子预算不足查详情+解锁）')
                        continue
                    # 价格未知先查详情确认，仍未知跳过；每网盘每轮
                    # 最多查 3 个详情，防未知价候选刷额度
                    detail_checks += 1
                    price, owned, cost, detail_err = \
                        confirm_price(slug, target)
                    cand = (season, e, _qr, _sc, row, info,
                            price, owned, cost)
                    if cost is None:
                        skip_reasons.append(
                            ep_txt + '价格未知（已查详情仍未知%s）'
                            % (('：' + detail_err) if detail_err else ''))
                        continue
                if cost is None:
                    skip_reasons.append(ep_txt + '价格未知')
                elif foreign is not None and not foreign_scope \
                        and not owned and (
                            foreign.get('share_url')
                            or foreign.get('unlock_state')
                            in ('unknown', 'attempting')):
                    # 旧账本归属不明且已有链接/解锁尝试：可能是当前
                    # 账号升级前付的，暂停自动复用也不重复付费解锁
                    skip_reasons.append(
                        ep_txt + '旧账本账号归属不明，暂停自动复用')
                elif cost > cap:
                    skip_reasons.append(ep_txt + '%s分超上限%s分'
                                        % (cost, cap))
                elif balance is not None and cost > balance:
                    skip_reasons.append(ep_txt + '余额%s不足' % balance)
                elif not slug:
                    skip_reasons.append(ep_txt + '资源标识缺失')
                elif ent and ent.get('unlock_state') in ('unknown',
                                                          'attempting') \
                        and not owned:
                    skip_reasons.append(ep_txt + '上次解锁结果不明')
                elif unlocked_this_round >= 10:
                    skip_reasons.append(ep_txt + '本轮解锁已达10个上限')
                elif state.get('quota_used', 0) >= budget:
                    skip_reasons.append(ep_txt + '联动子预算已用完')
                else:
                    unknown_retry = bool(
                        ent and ent.get('unlock_state')
                        in ('unknown', 'attempting') and owned)
                    chosen = (cand, slug, ent_key, ent, unknown_retry)
                    break
            if chosen is None:
                season, e = new[0][0], new[0][1]
                _report(lines, sid,
                    '栖影·《%s》→%s：来源栖影，候选%d条，已有%s，'
                    '上限%s分 跳过：%s，未解锁'
                    % (sub.get('title'), label, len(cands), have_txt, cap,
                       '、'.join(skip_reasons) or '无可用新集'))
                continue
            (season, e, _qr, _sc, row, info, price, owned, cost), \
                slug, ent_key, ent, unknown_retry = chosen
            ep_txt = _range_text(info, _candidate_text(row))
            desc = ('栖影·《%s》→%s：来源栖影，候选%d条，最新%s（%s）'
                    '%s %s分 分享者%s 已有%s 上限%s分'
                    % (sub.get('title'), label, len(cands), ep_txt,
                       row.get('title') or '',
                       row.get('resolution') if isinstance(
                           row.get('resolution'), str) else ' '.join(
                           row.get('resolution') or []),
                       0 if owned else (price if price is not None
                                        else '未知'),
                       _resource_sharer(row),
                       have_txt, cap))
            if skip_reasons:
                desc += '（%s，改选%s）' % ('、'.join(skip_reasons), ep_txt)
            if ent and ent.get('share_url'):
                # 已有链接：只重试转存，不重复解锁、不占名额、不受上限/余额拦
                if not ent.get('sharer'):
                    ent['sharer'] = _resource_sharer(row)
                if not ent.get('resource_meta'):
                    ent['resource_meta'] = _resource_meta(row)
                url = str(ent['share_url'])
                code = ent.get('access_code') or ''
                do_transfer(desc, sid, target, e, slug, url, code, True,
                            season=season, ledger_key=ent_key,
                            qual=_quality_of(row, _wash_strategy(params, target)), info=info,
                            text=_candidate_text(row), sub=sub, wash=_kind_of(cand) == 'wash')
                continue
            # 发请求前预留本轮名额与子预算，并落账解锁尝试：
            # 转存失败/进程中断也不丢计数，结果不明下轮先核对。
            unlocked_this_round += 1
            state['quota_used'] = state.get('quota_used', 0) + 1
            ledger_key = ent_key or _ledger_key(scope, slug)
            ledger[ledger_key] = {
                **(ent or {}), 'slug': slug, 'account_scope': scope,
                'sharer': _resource_sharer(row) or (ent or {}).get('sharer', ''),
                'resource_meta': _resource_meta(row),
                'subscription_title': sub.get('title'), 'already_owned': owned,
                'quality': _quality_of(row)['label'],
                'subscription_id': sid, 'target': target,
                'season': season,
                'episode': 0 if _is_complete_unknown(info) else e,
                'episodes': sorted(_flatten_eps(
                    _classify_segments(
                        info, _candidate_text(row), episodes, sid,
                        target, have, None, quality, complete,
                        sub=sub)[1])),
                'segments': info.get('segments') or [],
                'complete_unknown': _is_complete_unknown(info),
                'movie': bool(info.get('movie')),
                'points': (ent or {}).get('points') or 0,
                'points_listed': price, 'share_url': '', 'access_code': '',
                'transferred': False, 'unlock_state': 'attempting',
                'unlock_attempts': (
                    _nonneg_int((ent or {}).get('unlock_attempts')) or 0) + 1,
                'transfer_state': 'pending', 'at': int(time.time())}
            try:
                save_ledger()
            except Exception as exc:
                # 尝试记账落不了盘就不发请求，避免扣分后无账可核对
                unlocked_this_round -= 1
                state['quota_used'] -= 1
                _report(lines, sid, desc + ' 跳过：账本保存失败，未解锁（%s）' % exc)
                continue
            save_state()
            try:
                got = haven('/resources/%s/unlock'
                            % urllib.parse.quote(slug, safe=''),
                            method='POST',
                            # 授权上限 = min(有效上限, 已确认价格)；免费/已解锁只授权 0，
                            # 报价后涨价由服务端拒超价，不多扣
                            body={'max_points': 0 if (unknown_retry or owned)
                                  else min(cap, cost)},
                            counted=False)
            except _HavenError as exc:
                unknown = unknown_retry or not exc.definite
                ledger[ledger_key]['unlock_state'] = \
                    'unknown' if unknown else 'failed'
                ledger[ledger_key]['last_error'] = str(exc)[:200]
                ledger[ledger_key]['at'] = int(time.time())
                save_ledger()
                save_state()
                _report(lines, sid, desc + (
                    ' 解锁结果不明（%s），未转存，下轮先核对不盲目重解锁' % exc
                    if unknown else ' 解锁失败（%s），未转存' % exc))
                continue
            got = got if isinstance(got, dict) else {}
            raw_url = got.get('url') or got.get('share_url') or ''
            url, code = _unlock_url_code(
                raw_url, got.get('access_code') or '')
            if not url:
                ledger[ledger_key]['unlock_state'] = 'unknown'
                ledger[ledger_key]['last_error'] = '解锁未返回分享链接'
                ledger[ledger_key]['at'] = int(time.time())
                save_ledger()
                save_state()
                _report(lines, sid, desc + ' 解锁未返回分享链接，结果不明，未转存，'
                             '下轮先核对不盲目重解锁')
                continue
            # 成功后立即保存链接，并按接口实际余额更新（转存成败不影响记账）
            charged = _charged_of(got)
            resp_balance = _balance_of(got)
            balance_estimated = False
            if resp_balance is not None:
                balance = resp_balance
            else:
                refreshed = None
                try:
                    refreshed = _balance_of(
                        haven('/me', counted=False), include_points=True)
                except Exception:
                    refreshed = None
                if refreshed is not None:
                    balance = refreshed
                elif balance is not None:
                    balance = max(0, balance - (
                        charged if charged is not None else cost))
                    balance_estimated = True
                else:
                    balance_estimated = True
            ledger[ledger_key].update({
                'share_url': url, 'access_code': code,
                'unlock_state': 'unlocked',
                'points': charged if charged is not None else cost,
                'points_listed': price, 'points_charged': charged,
                'charge_confirmed': charged is not None,
                'balance_after': balance,
                'balance_estimated': balance_estimated,
                'transferred': False, 'transfer_state': 'pending',
                'at': int(time.time())})
            try:
                save_ledger()
            except Exception:
                pass  # 已扣分，先转存；do_transfer 会再尝试落账
            save_state()
            do_transfer(desc, sid, target, e, slug, url, code, False,
                        season=season, ledger_key=ledger_key,
                        qual=_quality_of(row, _wash_strategy(params, target)), info=info,
                        text=_candidate_text(row), sub=sub, wash=_kind_of(cand) == 'wash')
    save_state()
    used = state.get('quota_used', 0)
    if used >= budget:
        lines.append('栖影联动子预算已用完（%d/%d），今日停联动保频道额度'
                     % (used, budget))
    elif used >= budget * 0.8:
        lines.append('栖影联动子预算已用 %d/%d（超80%%）' % (used, budget))
    else:
        lines.append('栖影联动子预算 %d/%d' % (used, budget))
    if balance is not None:
        lines.append('栖影积分余额%s' % balance)
    return lines


# ---------- v1.8.0 自定义页面动作（TTD v8.10.37 sidebar page） ----------
# 沙箱页面无 fetch，只能经 TTD.call 调这里；结果不含令牌/完整设置，
# 单次动作 ≤15 秒：只做本体本地 API 快查，追更运行走原生运行入口。

class _HttpError(RuntimeError):
    """本体接口 HTTP 错误（带状态码，页面动作可按码兜底，如删除 404）。"""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _page_req(params, path, method='GET', data=None, timeout=10):
    import json, urllib.error, urllib.request
    token = (params.get('token') or '').strip()
    if not token:
        raise RuntimeError('请先在实用工具「追更订阅」填 OpenAPI 令牌并保存。')
    base = (params.get('base') or 'http://127.0.0.1:12366').rstrip('/')
    r = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type': 'application/json',
                 'Authorization': 'Bearer ' + token,
                 'X-Toolbox-Request': '1'})
    try:
        return _check_envelope(
            json.load(urllib.request.urlopen(r, timeout=timeout)))
    except urllib.error.HTTPError as e:
        # 不让 HTTPError 裸抛成本体 502「页面动作失败」：带上本体原话
        msg = ''
        try:
            body = json.loads(e.read().decode('utf-8', 'replace'))
            msg = str(body.get('message') or body.get('error') or '')
        except Exception:
            pass
        raise _HttpError(e.code, msg or '本体接口返回 %d，请刷新后重试。' % e.code)




def _cand_ep(c):
    """页面已有集数：只读本体结构化字段（见 _cand_episode）。"""
    return _known_end(_cand_episode(c))


def _enabled_sources(params):
    """实际启用来源：Re0 恒开，栖影/盘搜默认开，聚影默认关。"""
    params = params or {}
    out = ['Re0']
    if _source_enabled(params, 'hdhaven_enabled', True):
        out.append('栖影')
    if _source_enabled(params, 'pansou_enabled', True):
        out.append('盘搜')
    if _source_enabled(params, 'juying_enabled', False):
        out.append('聚影')
    return out


def _checking_text(params):
    src = _enabled_sources(params)
    return '正在查%d路来源（%s）…' % (len(src), '/'.join(src))

def _expire_stale_running(rows, now=None):
    """检查中超过5分钟无心跳（多为服务重启打断后台进程）自动标
    失败中断，避免记录永久卡在检查中。活任务每20秒续心跳
    （updated_at），跑多久都不误判。返回是否改动。"""
    import time
    now = int(now or time.time())
    changed = False
    for row in rows or []:
        if not isinstance(row, dict) or row.get('status') != 'running':
            continue
        at = 0
        for _k in ('updated_at', 'heartbeat_at', 'at'):
            try:
                at = max(at, int(row.get(_k) or 0))
            except (TypeError, ValueError):
                pass
        if at and now - at > 300:
            row['status'] = 'failed'
            row['finished_at'] = now
            row['timed_out'] = True
            msg = str(row.get('message') or '')
            if '已中断' not in msg:
                row['message'] = (msg + '\n检查失败：超过5分钟无心跳，'
                                  '已中断（可能因服务重启），请重新检查')[:8000]
            changed = True
    return changed


def _history_path(context):
    return Path((context or {}).get('data_dir') or '.') / 'chase_history.json'


def _read_history_rows(path):
    import json
    try:
        rows = json.loads(Path(path).read_text(encoding='utf-8'))
    except Exception:
        return []
    return rows if isinstance(rows, list) else []


def _write_history_rows(path, rows):
    import json
    atomic(Path(path), json.dumps(rows[:50], ensure_ascii=False).encode(),
           0o600)


def _expire_stale_history(context):
    """锁内读-改-写：与并发 _record_history 串行，不互相覆盖丢记录。"""
    try:
        path = _history_path(context)
        path.parent.mkdir(parents=True, exist_ok=True)
        with _file_lock(path):
            rows = _read_history_rows(path)
            if _expire_stale_running(rows):
                _write_history_rows(path, rows)
    except Exception:
        pass


def _touch_running(context, run_id):
    """活任务心跳：刷新 running 记录 updated_at，防被判中断。"""
    if not run_id:
        return
    import time
    try:
        path = _history_path(context)
        with _file_lock(path):
            rows = _read_history_rows(path)
            for row in rows:
                if isinstance(row, dict) and row.get('id') == run_id \
                        and row.get('status') == 'running':
                    row['updated_at'] = int(time.time())
                    _write_history_rows(path, rows)
                    return
    except Exception:
        pass


def _history_status(message):
    """一轮结果状态：有失败无成功=failed，部分成功=partial，
    其余 done。失败不能显示成完成。"""
    try:
        st = _run_stats(message)
    except Exception:
        return 'done'
    if not st.get('failed'):
        return 'done'
    ok_rows = [r for r in st.get('rows') or []
               if r.get('result') not in ('失败',)]
    if st.get('transferred') or ok_rows:
        return 'partial'
    return 'failed'


def _record_history(context, message, run_id=None, status=None, groups=None, sid=None):
    """每轮追更结果记进 data_dir 账本，页面「追更记录」读它。
    手动检查先以 status=running 立即落一条「检查中」，跑完带
    同一 run_id 原地更新为结果，不重复新增。整段读-改-写在
    文件锁内，多进程并发不丢记录；status 不传时按结果推导，
    失败记 failed/partial 不冒充完成。"""
    import time, uuid
    try:
        path = _history_path(context)
        path.parent.mkdir(parents=True, exist_ok=True)
        rid = run_id or uuid.uuid4().hex[:16]
        final = status or _history_status(message)
        text = str(message)
        stats = _run_stats(text) if len(text) > 8000 and not groups else None
        by_sub = {}
        for key, group in (groups or {}).items():
            parsed = _run_stats('\n'.join(group['lines']))
            if not _heartbeat_only_stats(parsed):
                by_sub[str(key)] = {'title': group['title'], 'rows': parsed['rows'],
                                    'notes': parsed['notes'], 'timeout': bool(parsed['timeout_titles'])}
        with _file_lock(path):
            rows = _read_history_rows(path)
            _expire_stale_running(
                [r for r in rows
                 if not (isinstance(r, dict) and r.get('id') == rid)])
            now = int(time.time())
            for row in rows:
                if isinstance(row, dict) and row.get('id') == rid:
                    row['message'] = text[:8000]
                    if by_sub:
                        row['by_sub'] = by_sub
                    if stats is not None:
                        row['stats'] = stats
                    else:
                        row.pop('stats', None)
                    row['status'] = final
                    row['updated_at'] = now
                    if final != 'running':
                        row['finished_at'] = now
                    _write_history_rows(path, rows)
                    return rid
            rows.insert(0, {'id': rid, 'at': now, 'updated_at': now,
                            'drill': False, 'status': final,
                            'message': text[:8000]})
            if sid is not None:
                rows[0]['subscription_id'] = sid
            if by_sub:
                rows[0]['by_sub'] = by_sub
            if stats is not None:
                rows[0]['stats'] = stats
            _write_history_rows(path, rows)
            return rid
    except Exception:
        return run_id


def _norm_poster(value):
    """海报地址归一化：只放行 TMDB 图片域，相对路径补全。"""
    v = str(value or '').strip()
    if v.startswith('https://image.tmdb.org/'):
        return v
    if v.startswith('/t/p/'):
        return 'https://image.tmdb.org' + v
    if v.startswith('/') and v.rsplit('.', 1)[-1].lower() in (
            'jpg', 'jpeg', 'png', 'webp'):
        return 'https://image.tmdb.org/t/p/w185' + v
    return ''


def _sub_poster(params, s, cache, cache_path):
    """订阅海报：优先订阅记录；记录为空（旧订阅/外部创建没带海报）时
    按 TMDB 编号向本体详情接口补齐并缓存到 data_dir，下次直接用。"""
    import json
    md = s.get('metadata') or {}
    for v in (s.get('poster_url'), s.get('poster_path'), s.get('poster'),
              md.get('poster_url'), md.get('poster_path')):
        poster = _norm_poster(v)
        if poster:
            return poster
    tmdb = s.get('tmdb_id') or s.get('external_id')
    try:
        tmdb = int(tmdb)
    except (TypeError, ValueError):
        return ''
    media_type = s.get('media_type') or s.get('entity_type') or 'tv'
    key = '%s:%d' % (media_type, tmdb)
    if cache.get(key):
        return cache[key]
    paths = (['/api/media/details/tmdb/tv/%d' % tmdb]
             if media_type == 'tv'
             else ['/api/media/details/tmdb/%d' % tmdb,
                   '/api/media/details/tmdb/movie/%d' % tmdb])
    for path in paths:
        try:
            detail = _page_req(params, path, timeout=3).get('data') or {}
        except Exception:
            continue
        poster = _norm_poster(detail.get('poster_url')
                              or detail.get('poster_path'))
        if poster:
            cache[key] = poster
            return poster
    return ''


def _settings_dict(params, context):
    params = params or {}
    return {
        'enabled': _plugin_enabled(params),
        'hdhaven_enabled': _source_enabled(params, 'hdhaven_enabled', True),
        'pansou_enabled': _source_enabled(params, 'pansou_enabled', True),
        'juying_enabled': _source_enabled(params, 'juying_enabled', False),
        'offline_enabled': _source_enabled(params, 'offline_enabled', False),
        'complete_auto_stop': _complete_auto_stop(params),
        'hdhaven_global_max_points': _global_cap(params),
        'source_order': ','.join(_parse_source_order(params.get('source_order'))),
        're0_max_points': _source_cap(params, 're0'),
        'hdhaven_max_points': _source_cap(params, 'hdhaven'),
        'juying_max_points': _source_cap(params, 'juying'),
        'token_saved': bool(str(params.get('token') or '').strip()),
        'hdhaven_token_saved': bool(
            str(params.get('hdhaven_token') or '').strip()),
        'action': params.get('action') or 'fix',
        'heartbeat_at': _heartbeat_at(context),
    }


def _get_settings(params, context):
    """只读本地设置：不联网、不回令牌值。首次安装未填令牌、
    令牌失效或本体离线时设置页也能打开填令牌。"""
    return {'settings': _settings_dict(params, context)}


def _quality_value(resolutions):
    """resolutions 偏好归一成画质值：2160p/1080p/keep。"""
    first = (resolutions or [None])[0] if isinstance(
        resolutions, (list, tuple)) else None
    return first if first in ('2160p', '1080p') else 'keep'


def _quality_display(sub):
    """订阅画质显示：订阅级+各启用规则画质不一致为混合状态。
    返回 (mixed, resolutions, values)；混合时 resolutions 为空、
    values 逐网盘标明，不拿首规则冒充整部设置。"""
    sub = sub or {}
    values = {'订阅': _quality_value(
        _pref_dict(sub).get('resolutions'))}
    for rule in _rules_of(sub):
        values[rule['target_provider']] = _quality_value(
            _pref_dict(rule).get('resolutions'))
    distinct = set(values.values())
    if len(distinct) > 1:
        return True, [], values
    only = distinct.pop() if distinct else 'keep'
    return False, ([] if only == 'keep' else
                   [only, '1080p' if only == '2160p' else '2160p']), values


def _candidate_key(c):
    cand = c.get('candidate') or {}
    target = (cand.get('target_provider') or c.get('target_provider')
              or cand.get('provider') or c.get('provider') or '115')
    cid = c.get('id') or cand.get('id') or cand.get('url') \
        or cand.get('title') or ''
    return (c.get('subscription_id'), target, str(cid),
            str(c.get('status') or ''))



# ---------- 跨进程只读快照（页面动作各自独立进程） ----------
def _snapshot_path(context, name):
    return Path((context or {}).get('data_dir') or '.') / name


def _inventory_snapshot_read(context):
    """data_dir 内库存快照（按实例隔离）：{at, version, found,
    failures}；读不到/坏文件返回 None。"""
    import json
    try:
        doc = json.loads(_snapshot_path(
            context, 'inventory_snapshot.json').read_text(
                encoding='utf-8'))
    except Exception:
        return None
    if not isinstance(doc, dict) or not isinstance(
            doc.get('found'), dict):
        return None
    found = {}
    for key, seasons in doc['found'].items():
        tmdb, _, target = str(key).partition('|')
        try:
            tmdb = int(tmdb)
        except ValueError:
            continue
        slot = {}
        for sn, eps in (seasons or {}).items():
            try:
                slot[int(sn)] = {int(e) for e in eps or []}
            except (TypeError, ValueError):
                continue
        if slot:
            found[(tmdb, target or None)] = slot
    return {'at': doc.get('at') or 0, 'version': doc.get('version'),
            'found': found, 'failures': set(doc.get('failures') or [])}


def _inventory_snapshot_write(context, version, found, failures):
    """原子写入库存快照（带时间与映射版本）。"""
    import json, time
    try:
        path = _snapshot_path(context, 'inventory_snapshot.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = {'at': int(time.time()), 'version': version,
               'failures': sorted(failures or []),
               'found': {'%s|%s' % (tmdb, target or ''): {
                   str(sn): sorted(eps) for sn, eps in seasons.items()}
                   for (tmdb, target), seasons in (found or {}).items()}}
        _save_json_locked(path, doc)
    except Exception:
        pass


def _rule_version(sub):
    """规则版本：TMDB/季/目标盘任一变更，旧核对快照不继承。"""
    sub = sub or {}
    targets = [t.get('provider') for t in sub.get('targets') or []] \
        or _enabled_targets(sub)
    return '%s|%s|%s|%s' % (
        sub.get('tmdb_id') or sub.get('external_id') or '',
        sub.get('season') or (sub.get('metadata') or {}).get('season')
        or '', sub.get('media_type') or sub.get('entity_type') or '',
        ','.join(sorted(str(t) for t in targets if t)))


# next_check_at/next_check_due 不进核对快照：下次检查每次按
# 当前账本现算，旧快照的已到期标记覆盖回来会首屏误报。
_VERIFIED_FIELDS = ('targets', 'next_episode', 'pending',
                    'finished_stopped', 'finished_confirmed', 'pending_finish',
                    'finished_seasons', 'status')


def _display_target(current, previous, season):
    """轻量列表按季、集顺序保留已核对进度，积分限制始终用新配置。"""
    if not previous:
        return current
    old_season = _season_key(previous.get('have_season'))
    wanted = _season_key(season)
    if wanted and old_season != wanted:
        return current
    def position(t):
        return (_season_key(t.get('have_season')) or 0,
                _ep_int(t.get('have_ep')) or 0)
    if position(previous) == position(current) and current.get('season_total'):
        return current
    if position(previous) > position(current) or (
            position(previous) == position(current)
            and (not current.get('have_ep') or previous.get('have_complete'))):
        return {**previous, 'max_points': current.get('max_points')}
    if position(previous) == position(current) \
            and previous.get('season_total') \
            and not current.get('season_total'):
        # 轻量列表不查 TMDB：继承已核对的季总集数，
        # 不让「全集（集数未知）」盖掉已知的 E9/10。
        return {**current,
                'season_total': previous.get('season_total'),
                'have_complete': previous.get('have_complete'),
                'have_complete_ep': previous.get('have_complete_ep'),
                'have_complete_unknown': False}
    return current


def _idle_read(context):
    import json
    try:
        doc = json.loads(_snapshot_path(context, 'idle_checks.json').read_text(encoding='utf8'))
        return doc if isinstance(doc, dict) else {}
    except (ValueError, OSError):
        return {}


def _idle_window(sub):
    try:
        interval = min(max(int(sub.get('interval_minutes') or 360), 30), 10080)
    except (ValueError, TypeError):
        interval = 360
    return max(36 * 3600, interval * 90)


def _track_idle(context, subs, ran, re0, results, resume, queue, pending, done,
                have, episodes, now):
    """每部只存计数、进度及时间。续查合并为一轮，至少两路真实查完才计数。"""
    import json
    if not ran and not done:
        return
    progress = {}
    for (sid, target, season), ep in have.items():
        if sid in subs:
            progress.setdefault(sid, {})[f'{target}|{season}'] = [
                ep, len((episodes.get((sid, target, season)) or {}).get('eps') or [])]
    moved = {sid for sid, _ in done}
    path = _snapshot_path(context, 'idle_checks.json')
    with _file_lock(path):
        doc = _idle_read(context)
        for sid in moved:
            doc.pop(str(sid), None)
        for sid in ran:
            sub, key = subs[sid], str(sid)
            if sid in moved or not sub.get('enabled'):
                continue
            old = doc.get(key) or {}
            rule, stock = _rule_version(sub), progress.get(sid, {})
            if (old.get('rule') != rule or old.get('stock') != stock
                    or now - old.get('observed', 0) > _idle_window(sub)):
                old = {'rule': rule, 'stock': stock}
            good = set(old.get('partial', [])) if sid in resume else set()
            if sid in re0 and sid not in pending:
                good.add('re0')
            for name, group in results.items():
                r = group.get(sid) or {}
                if isinstance(r.get('rows'), list) and not (
                        r.get('cached') or r.get('skipped') or r.get('error') or r.get('resume')):
                    good.add(name)
            if key in queue:
                old['partial'] = sorted(good)
                old['observed'] = now
            else:
                old.pop('partial', None)
                if len(good) >= 2 and sid not in pending:
                    if now - old.get('last', 0) > _idle_window(sub):
                        old = {'rule': rule, 'stock': stock}
                    old.setdefault('since', now)
                    old.update(last=now, observed=now, count=old.get('count', 0) + 1,
                               sources=sorted(good))
            doc[key] = old
        atomic(path, json.dumps(doc).encode(), 0o600)


def _idle_summary(doc, sub, now):
    entry = doc.get(str(sub['id']))
    if not isinstance(entry, dict) or entry.get('rule') != _rule_version(sub):
        return None
    try:
        last = int(entry.get('last') or 0)
        count = int(entry.get('count') or 0)
        days = (last - int(entry.get('since') or last)) // 86400
        if days < 7 or count < 2 or now - last > _idle_window(sub) or last > now:
            return None
        return {'days': days, 'count': count, 'last': last,
                'sources': [SOURCE_LABELS[k] for k in entry.get('sources', []) if k in SOURCE_LABELS]}
    except (TypeError, ValueError):
        return None


def _verified_snapshot_read(context):
    import json
    try:
        doc = json.loads(_snapshot_path(
            context, 'verified_snapshot.json').read_text(
                encoding='utf-8'))
    except Exception:
        return None
    return doc if isinstance(doc, dict) and isinstance(
        doc.get('subs'), dict) else None


def _snapshot_stamp(context):
    try:
        return _snapshot_path(context, 'verified_snapshot.json').stat().st_mtime_ns
    except OSError:
        return 0


def _verified_snapshot_write(context, entries, merge=True):
    """核对过程中追更任务有更新时，丢弃旧核对结果。"""
    import json, time
    path = _snapshot_path(context, 'verified_snapshot.json')
    try:
        with _file_lock(path):
            expected = (context or {}).get('_snapshot_start')
            if expected is not None and expected != _snapshot_stamp(context):
                return False
            doc = _verified_snapshot_read(context) if merge else None
            subs = dict((doc or {}).get('subs') or {})
            for sid, ent in (entries or {}).items():
                old = subs.get(str(sid)) or {}
                subs[str(sid)] = {**old, **ent} if old.get(
                    'rule_version') == ent.get('rule_version') else ent
            atomic(path, json.dumps({'at': int(time.time()), 'subs': subs},
                                    ensure_ascii=False).encode(), 0o600)
            return True
    except Exception:
        return None


def _verified_snapshot_invalidate(context, sid=None):
    import json
    idle = _snapshot_path(context, 'idle_checks.json')
    try:
        with _file_lock(idle):
            prior = _idle_read(context)
            if sid is None or prior.pop(str(sid), None) is not None:
                atomic(idle, json.dumps(prior if sid is not None else {}).encode(), 0o600)
    except OSError:
        pass
    path = _snapshot_path(context, 'verified_snapshot.json')
    try:
        with _file_lock(path):
            doc = _verified_snapshot_read(context) or {'subs': {}}
            if sid is None:
                doc['subs'] = {}
            else:
                doc['subs'].pop(str(sid), None)
            atomic(path, json.dumps(doc, ensure_ascii=False).encode(), 0o600)
    except Exception:
        pass


def _guard_restore_readonly(subs, context):
    """护栏只读恢复（页面补充用）：按账本恢复 intended 状态与
    原始上限显示，不 PATCH、不写账本。护栏维护收敛到创建/
    编辑/迁移（轻量列表）及检查前校验；补充紧跟轻量列表，
    不重复整套护栏。无法保证本体等待期不自行转存时，轻量
    列表与检查前仍全量压护栏，不削弱保护。"""
    store = _load_guard(context)['subs']
    out = []
    for sub in subs or []:
        if not isinstance(sub, dict) or sub.get('id') is None:
            continue
        ent = store.get(str(sub['id'])) or {}
        fixed = _restore_caps(sub, ent['caps']) if ent.get('caps') \
            else dict(sub)
        if 'enabled' in ent:
            fixed['enabled'] = bool(ent['enabled'])
        fixed['source_order'] = ent.get('source_order', '')
        out.append(fixed)
    return out


_CANDIDATES = '/api/media/subscriptions/candidates?limit=300'


def _window_full(payload, rows):
    inner = payload.get('data') if isinstance(payload, dict) else None
    for doc in (inner, payload):
        if isinstance(doc, dict):
            total = _nonneg_int(doc.get('total'))
            if doc.get('has_more') or (total is not None and total > len(rows)):
                return True
    return len(rows) >= 300


def _overlapping_titles(previous, current):
    # 只认新前缀 + 上一页前段的精确衔接。顺序变更、混排或窗口断开时定向查。
    if not previous or previous[0] not in current:
        return set()
    start = current.index(previous[0])
    if current[start:] != previous[:len(current)-start]:
        return set()
    return {k[0] for k in current[:start]}


def _round_candidates(req, ids, captured=None, previous=None):
    """全局窗口触顶时按订阅重新取。数据可能混排，出现过不等于查全。"""
    from concurrent.futures import ThreadPoolExecutor
    if not ids:
        return [], set()
    payload = req(_CANDIDATES)
    rows = _rows(payload)
    if not _window_full(payload, rows):
        if captured:
            # 即使最终快照缩小，也保留先前观察到的成功回执。
            seen = {_candidate_key(c) for c in rows}
            rows = rows + [c for k, c in captured.items()
                           if c.get('status') == 'transferred' and k not in seen]
        return rows, set()
    merged = dict(captured or {})
    covered = {k[0] for k in merged}
    page = {_candidate_key(c): c for c in rows if isinstance(c, dict)}
    if len(page) == len(rows) and len(rows) >= 300:
        covered.update(_overlapping_titles(previous, list(page)))
    merged.update(page)
    missing = set(ids) - covered
    if not missing:
        return list(merged.values()), set()

    # 不能让大量定向补读串成数分钟。超出预算的只标记未核实。
    import time
    deadline = time.monotonic() + 10

    def one(sid):
        if time.monotonic() >= deadline:
            return sid, None
        try:
            doc = req(_CANDIDATES + '&subscription_id=%d' % sid)
            part = _rows(doc)
            if any(not isinstance(c, dict) or c.get('subscription_id') != sid
                   for c in part) or _window_full(doc, part):
                return sid, None
            return sid, part
        except Exception:
            return sid, None

    incomplete = set()
    with ThreadPoolExecutor(max_workers=min(4, len(missing))) as pool:
        for sid, part in pool.map(one, sorted(missing)):
            if part is None:
                incomplete.add(sid)
            else:
                merged.update((_candidate_key(c), c) for c in part)
    return list(merged.values()), incomplete


def _candidates_for_subs(params, subs):
    """小列表按订阅并行读取，大列表先试一次全量再
    本地筛。本体忽略 subscription_id（回他人候选）、子查询
    失败、或某部未被覆盖（零条）时，补拉一次全量合并去重，
    不只剩第一部（准确性优先）。补拉失败保留已拉到的。"""
    from concurrent.futures import ThreadPoolExecutor
    ids = [s.get('id') for s in subs or [] if s.get('id') is not None]
    if not ids:
        return []

    # 大列表先读一页，完整时不再为每部空候选发请求。仅用于页面。
    full = None
    wanted = set(ids)
    if len(ids) >= 8:
        try:
            doc = _page_req(params, _CANDIDATES)
            full = _rows(doc)
            if not _window_full(doc, full):
                return list({_candidate_key(c): c for c in full
                             if isinstance(c, dict) and c.get('subscription_id') in wanted}.values())
        except Exception:
            pass

    def one(sid):
        try:
            rows = _rows(_page_req(
                params,
                '/api/media/subscriptions/candidates'
                '?limit=50&subscription_id=%s' % sid))
        except Exception:
            return sid, [], True
        rows = [c for c in rows if isinstance(c, dict)]
        # 本体忽略过滤且窗口打满 limit=50 才可能漏本部旧候选；
        # 窗口未满说明全量都在里面，本地过滤已完整，不补拉。
        ignored = len(rows) >= 50 and any(
            c.get('subscription_id') != sid for c in rows)
        return sid, [c for c in rows
                     if c.get('subscription_id') == sid], ignored

    with ThreadPoolExecutor(max_workers=min(4, len(ids))) as ex:
        results = list(ex.map(one, ids))
    out, seen = [], set()
    for _sid, rows, _bad in results:
        for c in rows:
            if _candidate_key(c) not in seen:
                seen.add(_candidate_key(c))
                out.append(c)
    covered = {c.get('subscription_id') for c in out}
    need_full = any(bad for _sid, _rows_, bad in results) \
        or any(sid not in covered for sid in ids)
    if need_full or full is not None:
        try:
            rows = full if full is not None else _rows(_page_req(params, _CANDIDATES))
            for c in rows:
                if isinstance(c, dict) \
                        and c.get('subscription_id') in wanted \
                        and _candidate_key(c) not in seen:
                    seen.add(_candidate_key(c))
                    out.append(c)
        except Exception:
            pass
    return out


def _list_subs(params, context, light=False):
    import json
    from concurrent.futures import ThreadPoolExecutor
    def _subs():
        # 接口报错/格式异常直接抛错给页面显示，不吞成「还没有订阅」
        return _rows(_page_req(params, '/api/media/subscriptions'))
    # 轻量列表先返回账本进度：不拉候选、不扫库存。
    # 只用本地有效 TMDB 缓存做显示归一和排期，冷缓存等待后台补丁，
    # 库存对账/下次更新/完结派生走 list_subs_patch 异步补。
    if not light:
        context = dict(context or {}, _snapshot_start=_snapshot_stamp(context))
    batch = _read_tmdb_batch(context)
    context = dict(context or {}, _tmdb_cache_only=light, _tmdb_batch=batch)
    subs = _subs()
    cands = [] if light else _candidates_for_subs(params, subs)
    # 护栏维护收敛：轻量列表（打开页面/迁移）全量压护栏，
    # 无法保证本体等待期不自行转存，不削弱保护；页面补充
    # (list_subs_patch)紧跟轻量列表，只读恢复显示，不重复
    # 整套护栏账本。展示查询不触发转存、不消费 pending。
    # 创建/编辑/暂停与实际检查前仍各自全量校验护栏。
    if light:
        try:
            subs = _enforce_guard(
                subs,
                lambda sid, body: _page_req(
                    params, '/api/media/subscriptions/%d' % sid,
                    method='PATCH', data=body),
                context)
        except Exception:
            subs = _guard_restore_readonly(subs, context)
    else:
        subs = _guard_restore_readonly(subs, context)
    _progress0 = _load_progress(context)
    complete = _load_complete(context)
    stopped = _load_stopped(context)
    episodes = _load_episodes(context)
    sub_by_id = {s.get('id'): s for s in subs}
    _list_memo = {}
    _list_fetch = lambda path: _page_req(params, path, timeout=3)
    if not light:
        path = Path((context or {}).get('data_dir') or '.') / 'chase_tmdb.json'
        def warm(sub):
            if not _is_movie_sub(sub):
                _detail_for(context, sub, _list_fetch, _list_memo)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(warm, subs))
    # 显示兜底：超季旧桶只读映射归一，更新后没跑检查卡片
    # 也不再显 S03/S06 错季（正式自愈落盘仍在检查轮）
    _display_map_over_season(context, sub_by_id, _progress0,
                             episodes, complete, stopped,
                             _list_fetch, _list_memo)
    have, pending = dict(_progress0), {}
    for c in cands:
        sid = c.get('subscription_id')
        cand = c.get('candidate') or {}
        target = (cand.get('target_provider') or c.get('target_provider')
                  or cand.get('provider') or c.get('provider') or '115')
        if c.get('status') == 'transferred':
            if not _identity_ok(sub_by_id.get(sid) or {}, cand, c)[0]:
                continue
            info = _normalize_candidate(
                context, sub_by_id.get(sid) or {},
                _movie_info(_cand_episode(c),
                            sub_by_id.get(sid) or {}),
                _list_fetch, _list_memo)
            if _episode_issue(context, sub_by_id.get(sid), info, target, _list_fetch, _list_memo):
                continue
            _txt_l = _candidate_text(cand)
            if _all_segments_blocked(info, _txt_l,
                                     sub_by_id.get(sid) or {},
                                     stopped, False):
                continue
            _kind_l, _eps_l, _gaps_l = _classify_segments(
                info, _txt_l, episodes, sid, target, have, None,
                {}, complete, sub=sub_by_id.get(sid) or {})
            _prog_l = dict(_progress0)
            _record_segments(context, episodes, have, _prog_l,
                             complete, {}, sid, target, info,
                             _txt_l, _eps_l, persist=False)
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
                _sub_l = sub_by_id.get(ent.get('subscription_id'))
                if (not _ledger_identity(_sub_l, ent)[0] or
                        _ledger_issue(context, _sub_l, ent, _list_fetch, _list_memo)):
                    continue
                _ent_season_l = _map_ledger_season(
                    context, _sub_l, ent.get('season'),
                    _list_fetch, _list_memo, ent)
                _lep = _ep_int(ent.get('episode')) or 0
                for _lseason, _leps in _map_ledger_seasons(
                        context, _sub_l,
                        _ledger_eps_by_season(ent), _list_fetch,
                        _list_memo, ent).items():
                    key = _have_key(ent.get('subscription_id'),
                                    ent.get('target'), _lseason)
                    _seg_complete = any(
                        isinstance(sg, dict)
                        and _map_ledger_season(
                            context, _sub_l, sg.get('season'),
                            _list_fetch, _list_memo, sg) == _lseason
                        and sg.get('is_complete')
                        for sg in ent.get('segments') or [])
                    if _seg_complete or (
                            _lseason == _ent_season_l
                            and (_lep == COMPLETE_UNKNOWN_EP
                                 or ent.get('complete_unknown'))):
                        _mark_complete(
                            complete, key,
                            max(_leps) if _leps else None)
                    if _leps:
                        have[key] = max(have.get(key, 0), max(_leps))
                    elif _lseason == _ent_season_l \
                            and _lep and _lep != COMPLETE_UNKNOWN_EP:
                        have[key] = max(have.get(key, 0), _lep)
                    _record_episodes(
                        context, episodes, key,
                        _leps or ({_lep} if _lep
                                  and _lep != COMPLETE_UNKNOWN_EP
                                  and _lseason == _ent_season_l
                                  else set()),
                        stock_floor=_progress0.get(key, 0),
                        transferred_at=ent.get('at'), persist=False)
    scan_issues = set()
    if not light:
        landed = {}
        _merge_inventory(dict(context, _chase_details=_list_memo), subs, have, episodes, persist=False,
                         params=params, cache_ttl=60, scan_issues=scan_issues,
                         landed=landed)
    if not light and not scan_issues and _complete_auto_stop(params):
        gaps = _refresh_gaps(context, sub_by_id, episodes, landed, {},
                             lambda path: _page_req(params, path, timeout=3))
        _apply_confirmed_missing(context, episodes, complete, gaps, persist=False)
        # 存量已转全集从严派生（缺口未补齐不停止）；
        # 本体漏标完结的包再用 TMDB 权威状态交叉验证
        _derive_stopped(
            dict(context, _landed=landed, _chase_details=_list_memo), sub_by_id, cands, stopped,
            episodes=episodes, have=have,
            fetch=lambda p: _page_req(params, p, timeout=3), persist=False)
        _derive_stopped_tmdb(
            context, sub_by_id, stopped, episodes,
            lambda p: _page_req(params, p, timeout=3), persist=False)
    cache_path = data_dir / 'poster_cache.json'
    try:
        poster_cache = json.loads(cache_path.read_text(encoding='utf-8'))
        if not isinstance(poster_cache, dict):
            poster_cache = {}
    except Exception:
        poster_cache = {}
    # 海报补齐并行（仅缺海报的订阅），不串行拖慢列表
    from concurrent.futures import ThreadPoolExecutor as _TPE
    def _poster_of(s):
        try:
            if light:
                md = s.get('metadata') or {}
                for v in (s.get('poster_url'), s.get('poster_path'),
                          s.get('poster'), md.get('poster_url'),
                          md.get('poster_path')):
                    poster = _norm_poster(v)
                    if poster:
                        return s['id'], poster
                tmdb = s.get('tmdb_id') or s.get('external_id')
                media_type = s.get('media_type') or s.get('entity_type') or 'tv'
                return s['id'], poster_cache.get(
                    '%s:%s' % (media_type, tmdb), '')
            return s['id'], _sub_poster(params, s, poster_cache, cache_path)
        except Exception:
            return s['id'], ''
    with _TPE(max_workers=4) as ex:
        posters = dict(ex.map(_poster_of, subs))
    if not light:
        # 轻量列表只展示不落盘：海报缓存只读，补丁才写
        try:
            _save_json_locked(cache_path, poster_cache)
        except Exception:
            pass
    # 下次官方更新：TMDB 季集表 upcoming（6 小时缓存）结合真实
    # 已入库进度判定，每次列表现算（进度涨了立刻失效旧显示）；
    # 已入库集跳过、同日多集合并、TMDB 排期滞后实际播出时
    # 不显示（不误导）；读不到不挡列表
    _floor = _today_cst()
    def _next_of(s):
        try:
            if _is_movie_sub(s):
                return s['id'], (None, {})
            if light:
                tmdb = _ep_int(s.get('tmdb_id') or s.get('external_id'), 2**31 - 1)
                if not tmdb or 'tv:%d' % tmdb not in batch['cache']:
                    return s['id'], (None, {})
            detail = _detail_for(context, s, _list_fetch, _list_memo)
            ne = _card_schedule(s, detail, episodes, have, _floor)
            return s['id'], (ne, detail)
        except Exception:
            pass
        return s['id'], (None, {})
    with _TPE(max_workers=4) as ex:
        _next_map = dict(ex.map(_next_of, subs))
    if not light:
        _merge_tmdb_cache(path, batch['updates'])
    next_eps = {k: v[0] for k, v in _next_map.items()}
    tmdb_details = {k: v[1] for k, v in _next_map.items()}
    try:
        _state_doc = json.loads(
            (data_dir / 'chase_state.json').read_text(encoding='utf-8'))
    except Exception:
        _state_doc = {}
    if not isinstance(_state_doc, dict):
        _state_doc = {}
    _pending = _state_doc.get('pending_checks')
    if not isinstance(_pending, dict):
        _pending = {}
    _last_check = _state_doc.get('last_check') if isinstance(
        _state_doc.get('last_check'), dict) else {}
    import time
    idle, now = _idle_read(context), int(time.time())
    out = []
    for s in subs:
        # 与追更一致：旧订阅无规则才补默认网盘，全停用不显示假目标
        targets = []
        for r in _rules_of(s):
            t = r['target_provider']
            mp = r.get('max_points')
            if mp is None:
                mp = _pref_dict(s).get('max_points')
            seasons = _have_map(have, s['id'], t)
            cmap = _complete_map(complete, s['id'], t)
            want = _season_key((s.get('metadata') or {}).get('season') or s.get('season'))
            if want:
                have_season, have_ep = want, seasons.get(want, 0)
            elif seasons:
                # 显示最新季进度（S02E01 优先于 S01E24），未知季垫底
                have_season = max(
                    seasons, key=lambda x: (-1 if x is None else x,
                                            seasons[x]))
                have_ep = seasons[have_season]
            elif cmap:
                have_season = max(
                    cmap, key=lambda x: -1 if x is None else x)
                have_ep = 0
            else:
                have_season, have_ep = None, 0
            comp_ep = cmap.get(have_season, False)
            _detail = tmdb_details.get(s['id']) or {}
            if not have_season and (
                    _ep_int(_detail.get('number_of_seasons')) == 1
                    or (not _detail.get('number_of_seasons')
                        and set(_tmdb_season_counts(_detail)) == {1})):
                have_season = 1
            season_total = _card_total(_detail, have_season, have_ep)
            _complete = _card_complete(
                comp_ep, s, stopped, have_season,
                _complete_auto_stop(params))
            if season_total:
                # TMDB 季总集数是权威：未集齐（如 S02E9/10）
                # 不显示全集/集数未知，包的全集标记压不过它；
                # 集齐覆盖 1..总集数才显示全集。
                _complete = _tmdb_covered(
                    episodes, s['id'], have_season, season_total,
                    [t], context=context)
            targets.append({'provider': t, 'have_ep': have_ep,
                            'season_total': season_total,
                            'missing_eps': sorted(_gap_eps(
                                episodes, s['id'], t, have_season,
                                have_ep))[:20],
                            'waiting_eps': sorted(_waiting_eps(
                                episodes, s['id'], t,
                                have_season))[:20],
                            'have_season': have_season,
                            'have_seasons': {str(k): v for k, v
                                             in seasons.items()},
                            'have_complete': _complete,
                            'have_complete_ep': comp_ep
                            or season_total or None,
                            'have_complete_unknown': comp_ep is None
                            and not season_total,
                            'max_points': mp})
        poster = posters.get(s['id'], '')
        _next_at, _next_due = _next_check_display(s, _last_check)
        # 关闭自动停更时仍可筛选已完结的剧，不能因此暂停洗版。
        confirmed = False
        if not light and not scan_issues and not _complete_auto_stop(params):
            stops = _tmdb_stops(s, episodes, tmdb_details.get(s['id']) or {}, context=context)
            confirmed = _stop_whole(s, {(s['id'], season): count for season, count in stops})
        out.append({
            'idle_checks': _idle_summary(idle, s, now),
            'finished_confirmed': confirmed,
            'id': s['id'], 'title': s.get('title') or '未命名',
            'enabled': bool(s.get('enabled')), 'status': s.get('status'),
            'media_type': s.get('media_type') or s.get('entity_type'),
            'year': (s.get('metadata') or {}).get('year') or s.get('year'),
            'season': (s.get('metadata') or {}).get('season') or s.get('season'),
            'interval_minutes': s.get('interval_minutes'),
            'next_check_at': _next_at,
            'next_check_due': _next_due,
            'pending_sources': [v for k, v in SOURCE_LABELS.items()
                                if isinstance(_pending.get(str(s['id'])), list)
                                and k in _pending[str(s['id'])]],
            'next_episode': next_eps.get(s['id']),
            'poster_url': poster, 'targets': targets,
            'pending': pending.get(s['id'], 0),
            'finished_stopped': bool(
                _complete_auto_stop(params)
                and _stop_whole(s, stopped)),
            'pending_finish': bool(
                _complete_auto_stop(params)
                and not _stop_whole(s, stopped)
                and _tmdb_pending_finish(
                    s, episodes, tmdb_details.get(s['id']) or {},
                    context=context)),
            'finished_seasons': sorted(
                x for x in _stopped_seasons(stopped, s['id'])
                if x is not None) if _complete_auto_stop(params)
            else [],
            'max_points': (s.get('preferences') or {}).get('max_points'),
            'tmdb_id': s.get('tmdb_id') or s.get('external_id'),
            'transfer_mode': s.get('transfer_mode'),
            'sharer': ((s.get('rules') or [{}])[0].get('preferences') or
                       s.get('preferences') or {}).get('sharer') or '',
            'sharer_mode': _sharer_mode(
                ((s.get('rules') or [{}])[0].get('preferences')
                 or s.get('preferences') or {})),
            'must_contain': ((s.get('rules') or [{}])[0].get('preferences') or
                             s.get('preferences') or {}).get('must_contain') or [],
            'resolutions': _quality_display(s)[1],
            'source_order': s.get('source_order', ''),
            'quality_mixed': _quality_display(s)[0],
            'quality_values': _quality_display(s)[2],
            'rule_version': _rule_version(
                {**s, 'targets': targets}),
            'progress_pending': bool(light),
            'verified_at': None,
        })
    # pending 待添加只由 pending_add 明确入口取走：列表/补丁
    # (list_subs_patch)都不消费，避免补丁先取走、页面没弹就丢。
    import time as _time
    checked_at = None
    if light:
        # 先读追更轮次/上次补充产出的只读核对快照：规则版本
        # 一致才继承已核对字段；无快照显示「进度核对中」。
        snap = _verified_snapshot_read(context)
        if snap:
            checked_at = snap.get('at') or None
            for sub in out:
                ent = (snap.get('subs') or {}).get(str(sub['id']))
                if not ent or ent.get('rule_version') != \
                        sub.get('rule_version'):
                    continue
                for k in _VERIFIED_FIELDS:
                    if k == 'targets':
                        old_t = {t.get('provider'): t
                                 for t in ent.get('targets') or []}
                        sub['targets'] = [
                            _display_target(t, old_t.get(t['provider']), sub.get('season'))
                            for t in sub['targets']]
                    elif k == 'next_episode' and tmdb_details.get(sub['id']):
                        continue  # 有效缓存已结合当前进度计算，不能再覆盖成旧排期
                    elif k == 'status':
                        continue  # 状态以本体当前值为准
                    elif ent.get(k) not in (None, '', [], False):
                        sub[k] = ent.get(k)
                sub['progress_pending'] = False
                sub['verified_at'] = checked_at
    elif not scan_issues:
        checked_at = int(_time.time())
        for sub in out:
            sub['progress_pending'] = False
            sub['verified_at'] = checked_at
        committed = _verified_snapshot_write(context, {
            sub['id']: {'rule_version': sub.get('rule_version'),
                        **{k: sub.get(k) for k in _VERIFIED_FIELDS}}
            for sub in out}, merge=False)
        if committed is False:
            return {'stale': True, 'subs': []}
    for sub in out:
        if _complete_auto_stop(params):
            sub['finished_confirmed'] = sub.get('finished_stopped', False)
        else:
            sub.update(finished_stopped=False, pending_finish=False, finished_seasons=[])
        if any((t.get('waiting_eps') or t.get('missing_eps'))
               for t in sub.get('targets') or []):
            # 有待落地/缺口就不显示已完结停止（旧快照/旧账本
            # 误停存量在正式核实前也不自相矛盾）
            sub['finished_confirmed'] = False
            sub['finished_stopped'] = False
            sub['pending_finish'] = False
    return {
        'pending': None,
        'subs': out,
        'settings': _settings_dict(params, context),
        'light': bool(light),
        'background_patch': bool(light and len(out) >= _BULK_THRESHOLD and _can_detach(context)),
        'patch_pending': bool(light),
        'verified': not light and not scan_issues,
        'inventory_incomplete': bool(scan_issues),
        'checked_at': checked_at,
    }


def _history_source_lines(msg):
    """将多路汇总的同一回执还给实际来源，保留各自候选数和同轮多笔转存。"""
    import re
    header = re.compile(r'^(Re0|栖影|盘搜|聚影|顺位兜底)·《(.+?)》\s*→\s*(.+?)：(.*)$')
    success = re.compile(r'^(Re0|栖影|盘搜|聚影)已(?:洗版)?(?:转存|离线提交到)')
    failure = re.compile(r'^(Re0|栖影|盘搜|聚影)([^；：]{0,128}?)转存(?:失败|待核对)')
    emitted = {}
    for line in msg.splitlines():
        line = line.strip()
        if not line:
            continue
        match = header.match(line)
        if not match:
            yield line
            continue
        source, title, disk, rest = match.groups()
        head, _, tail = rest.partition('；')
        fallback = source == '顺位兜底'
        if fallback:
            head, tail = '顺位兜底', rest
        if not (success.match(tail) or failure.match(tail)):
            yield line
            continue
        # Re0 行记录全来源结果，独立盘搜/聚影行可能复述完全相同的结果。
        # 只去除不同来源行的镜像，不去除同一行内的多笔回执。
        key = (title, disk, tail)
        if key in emitted and emitted[key] != source:
            if not fallback:
                yield f'{source}·《{title}》→{disk}：{head}；其他来源已处理'
            continue
        emitted[key] = source
        own = False
        for part in tail.split('；'):
            part = part.removeprefix('顺位兜底，前选失败：')
            hit = success.match(part) or failure.match(part)
            if not hit:
                if '失败' in part:
                    yield f'《{title}》{part}'
                continue
            actual = hit[1]
            prefix = head if actual == source and not own else '同轮转存'
            own |= actual == source
            yield f'{actual}·《{title}》→{disk}：{prefix}；{part}'
        if not own and not fallback:
            yield f'{source}·《{title}》→{disk}：{head}；其他来源已处理'


def _run_stats(message):
    """追更一轮消息拆成优雅记录：概览一行 + 每来源一行表格 +
    去重备注。只数消息里明写的，不编；跳过原因里的「已转存」
    不误计为本轮转存。"""
    import re as _re
    msg = str(message or '').replace('追更完成：', '').strip()

    def _ep(t):
        t = _re.sub(r'S(\d+)第(\d+)集',
                    lambda m: 'S%02dE%s' % (int(m.group(1)), m.group(2)),
                    str(t or ''))
        t = _re.sub(r'第(\d+)集', r'E\1', t)
        parts = []
        for x in _re.split(r'[、,，]', t):
            x = _re.split(r'[（(：:；]|\s+(?:已有|上限|分享者|已解锁|已复用)', x.strip(), maxsplit=1)[0].strip()
            if x and x not in parts and not any(
                    x == y[-len(x):] and y != x for y in parts):
                parts.append(x)
        return '、'.join(parts)

    def _reason(t):
        t = str(t or '').strip(' ：:；。')
        for a, b in (('已有集数高于候选且不覆盖缺口', '候选集数更低'),
                     ('已有同集/缺口外集数，无更好版本不洗版',
                      '同集无更好版不洗版'),
                     ('已有同集', '同集已有'),
                     ('本体本轮已转存，不重复转', '本体已转'),
                     ('本体本轮已转存，不重复解锁转存', '本体已转')):
            t = t.replace(a, b)
        return t[:90]

    rows, notes = [], []
    timeout_titles = []
    for line in _history_source_lines(msg):
        # 在备注截短前保留剧名。旧版栖影的跳过消息没有书名号。
        if '查询超时' in line:
            hit = (_re.search(r'《(.+?)》', line)
                   or _re.match(r'^栖影·(.+?) 跳过', line))
            if hit and hit[1] not in timeout_titles:
                timeout_titles.append(hit[1])
        m = _re.match(r'^(Re0|栖影|盘搜|聚影)·《(.+?)》\s*→\s*(.+?)：(.*)$',
                      line)
        if not m:
            query = _re.match(r'^(Re0|栖影|盘搜|聚影)·(?:《(.+?)》|(.+?)\s+)查询失败[：:](.*)', line)
            if query:
                rows.append({'source': query[1], 'title': query[2] or query[3],
                             'target': '', 'candidates': 0, 'latest': '', 'have': '',
                             'result': '失败', 'operation': '查询', 'reason': _reason(query[4]),
                             'points': 0})
            else:
                notes.append(line)
            continue
        source, title, target, rest = m.groups()
        if source == '栖影':
            rest = rest.removesuffix('；已完结，自动停止追更')
        cand_m = _re.search(r'候选(\d+)条', rest)
        # 栖影在集号后直接拼接资源名、分享者、上限和网盘回执。
        latest_m = _re.search(r'最新([^，；（(]+)', rest)
        have_m = _re.search(r'已有([^，；]+?)(?=[，；]|\s+上限|$)', rest)
        # 结果段：分号后半，或栖影「上限N分 跳过：…」
        tail = rest.split('；', 1)[1] if '；' in rest else rest
        row = {'source': source, 'title': title,
               'target': target.strip(),
               'candidates': int(cand_m.group(1)) if cand_m else 0,
               'latest': _ep(latest_m.group(1)) if latest_m else '',
               'have': _ep(have_m.group(1)) if have_m else '',
               'result': '', 'reason': '', 'points': 0}
        done = _re.search(
            r'已(洗版)?(转存|离线提交到(?:115|123|guangya)|解锁转存|复用已解锁链接转存)'
            r'([^，；：:]*)', tail)
        failed_transfer = _re.match(r'^(?:Re0|栖影|盘搜|聚影)([^；：]{0,128}?)转存失败', tail)
        if failed_transfer:
            row['result'] = '失败'
            row['operation'] = '转存'
            row['episode'] = _ep(failed_transfer[1].removeprefix('洗版'))
            row['reason'] = _reason(_re.sub(r'^（[^）]*分）', '', tail[failed_transfer.end():]))
        elif done and '无新集' not in tail and '本体本轮已转存' not in tail \
                and '本体后台转存未落定' not in tail and '跳过' not in tail.split(
                done.group(0))[0]:
            ep = _ep(done.group(3).split('（补缺口', 1)[0].strip()) or row['latest']
            if source == '栖影' and '；' not in rest:
                detail = _re.search(r'(\d+|未知)分 分享者(.*?) 已有', rest)
                if detail:
                    row['sharer'] = _display_text(detail[2], 48)
                receipt = _display_text(tail[done.end():].lstrip('：: '), 280)
                if receipt:
                    row['receipt'] = receipt
            row['result'] = ('洗版 ' if done.group(1) else '转存 ') + ep
            pts = (_re.search(r'(\d+)分 分享者', rest)
                   if source == '栖影' and '；' not in rest
                   else _re.search(r'(\d+)分', tail))
            row['points'] = int(pts.group(1)) if pts else 0
            row['points_known'] = bool(pts)
            row['actual'] = bool(pts and '分（实扣，' in tail)
            row['gap_fill'] = '（补缺口' in tail
            row['offline'] = '离线提交' in done.group(0)
        elif '本体本轮已转存' in tail or \
                '本体后台转存未落定' in tail:
            # 本体已转/未落定不是栖影转存：来源标本体、不计栖影
            # 候选与积分（栖影行候选0曾被误读成栖影转了0分）
            row['source'] = '本体'
            row['candidates'] = 0
            row['points'] = 0
            row['result'] = ('本体已转' if '本体本轮已转存' in tail
                             else '本体处理中')
        elif '转存待核对' in tail:
            row['result'] = '待核对'
            row['reason'] = '请核实本体任务后查看资源账本'
        elif '失败' in tail:
            row['result'] = '失败'
            if '查询失败' in tail or '检索失败' in tail:
                row['operation'] = '查询'
            row['reason'] = _reason(_re.sub(r'^.*?失败[：:]?', '', tail))
        elif '无候选' in tail:
            row['result'] = '无候选'
        elif '无新集' in tail:
            row['result'] = '无新集'
            why = tail.split('跳过', 1)[1] if '跳过' in tail else ''
            row['reason'] = _reason(why)
        elif '跳过' in tail or '跳过' in rest:
            row['result'] = '跳过'
            why = _re.split(r'跳过', tail)[-1]
            row['reason'] = _reason(why)
        elif '先由栖影转' in tail:
            row['result'] = '栖影优先'
        else:
            row['result'] = _reason(tail)[:24] or '已检查'
        rows.append(row)

    # 汇总行先于来源行出现：候选数仍以该来源的独立记录为准。
    winners = {}
    for row in rows:
        if row.get('operation') == '转存' or row['result'].startswith(('转存 ', '洗版 ')):
            winners.setdefault((row['title'], row['target'], row['source']), row)
    compact = []
    for row in rows:
        winner = winners.get((row['title'], row['target'], row['source']))
        if winner and row['result'] in ('无候选', '无新集', '栖影优先', '其他来源已处理'):
            for field in ('candidates', 'latest', 'have'):
                winner[field] = winner[field] or row[field]
            continue
        compact.append(row)
    rows = compact
    # 备注：短句化 + 去重，不与表格重复
    clean_notes = []
    for n in notes:
        if n.startswith('手动立即追更') or n.startswith('手动'):
            n = '手动检查'
        elif '聚影联动已关闭' in n:
            n = '聚影未开启'
        elif '栖影联动已关闭' in n:
            n = '栖影未开启'
        else:
            mm = _re.match(r'《(.+?)》未到检查间隔.*?约(\d+)分钟', n)
            if mm:
                n = '《%s》未到期 · 约%s分钟后查' % mm.groups()
            else:
                n = _re.sub(r'栖影联动子预算', '栖影预算', n)
                n = _re.sub(r'栖影积分余额(\d+)', r'栖影余额 \1 分', n)
                n = n.replace('，跳过', '').replace('，本轮未查未转', '')
                n = n[:70]
        if n and n not in clean_notes:
            clean_notes.append(n)

    transferred = sum(1 for r in rows
                      if r['result'].startswith(('转存', '洗版')))
    timeout_notes = [n for n in clean_notes if '查询超时' in n]
    failed = sum(1 for r in rows if r['result'] == '失败')
    failed += sum(1 for n in clean_notes if '失败' in n)
    spent = sum(r['points'] for r in rows)
    cand = sum(r['candidates'] for r in rows)
    skipped = sum(1 for r in rows
                  if r['result'] in ('无新集', '无候选', '跳过'))
    skipped += sum(1 for n in clean_notes if '未开启' in n)
    sources = [x for x in ('Re0', '栖影', '盘搜', '聚影')
               if any(r['source'] == x for r in rows)
               or (x == '聚影' and '聚影未开启' in clean_notes)]
    titles = []
    for r in rows:
        if r['title'] not in titles:
            titles.append(r['title'])
    for title in timeout_titles:
        if title not in titles:
            titles.append(title)
    # 只有整轮超时提示的历史记录，单剧时才能确定对应剧目。
    if timeout_notes and not timeout_titles and len(titles) == 1:
        timeout_titles = titles[:]
    who = ('《%s》' % titles[0] + ('等%d部' % len(titles)
           if len(titles) > 1 else '')) if titles else ''
    if transferred:
        done_rows = [r for r in rows
                     if r['result'].startswith(('转存', '洗版'))]
        summary = '%s%s · %d分' % (
            who, '、'.join(dict.fromkeys(r['result'] for r in done_rows)), spent)
    elif any(r['result'] == '待核对' for r in rows):
        summary = '%s转存待核对 · 请查看资源账本' % who
    elif any(r['result'] in ('本体已转', '本体处理中') for r in rows):
        summary = '%s%s · 0分' % (who, next(
            r['result'] for r in rows
            if r['result'] in ('本体已转', '本体处理中')))
    elif failed:
        summary = '%s检查失败 · 候选%d' % (who, cand)
        if timeout_notes:
            summary += ' · 部分来源超时未查全'
    elif rows:
        summary = '%s无新集 · 候选%d · 0分' % (who, cand)
        if timeout_notes:
            # 超时跳过的来源没查，不能假装查全无新集
            summary = '%s暂无新集 · 候选%d · 部分来源超时未查全' % (
                who, cand)
    elif clean_notes:
        summary = clean_notes[0]
    else:
        summary = '暂无新集'
    segs = [{'kind': ('转存' if r['result'].startswith(('转存', '洗版'))
                      else '失败' if r['result'] == '失败'
                      else '跳过'),
             'text': '%s %s' % (r['source'], r['result'])} for r in rows]
    return {'candidates': cand, 'transferred': transferred,
            'failed': failed + len(timeout_notes), 'skipped': skipped,
            'points_spent': spent, 'sources': sources,
            'rows': rows, 'notes': clean_notes,
            'summary': summary, 'titles': titles, 'timeout_titles': timeout_titles,
            'segments': segs}

_HEARTBEAT_FILLER = ('未到期', '未到检查间隔', '已完结已停止',
                     '已暂停', '栖影预算', '栖影余额',
                     '栖影联动子预算', '栖影积分余额',
                     '聚影未开启', '栖影未开启',
                     '聚影联动已关闭', '栖影联动已关闭', '详情页',
                     '均未查', '没有订阅')


def _heartbeat_only_stats(st):
    """存量纯心跳记录：没有真检查行、没转存没失败，
    备注全是未到期/已停止/预算余额这类填充。展示时隐藏，
    只留真检查/转存/失败。"""
    if not isinstance(st, dict) or st.get('rows'):
        return False
    if st.get('transferred') or st.get('failed') \
            or st.get('points_spent'):
        return False
    notes = [n for n in (st.get('notes') or []) if n]
    if not notes or any(n == '手动检查' or '失败' in n for n in notes):
        return False
    return all(any(k in n for k in _HEARTBEAT_FILLER) for n in notes)

def _history_items(rows, ledger_rows, body, titles):
    """本体+追更+栖影账本合并一条倒叙时间线，分类标注。"""
    items = []
    for r in rows or []:
        st = r.get('stats') or _run_stats(r.get('message'))
        if _heartbeat_only_stats(st):
            continue  # 存量未到期心跳记录折叠隐藏，不刷屏
        # 混合存量：真检查记录里剔掉未到期填充备注
        st['notes'] = [n for n in st.get('notes') or []
                       if not any(k in n for k in
                                  ('未到期', '未到检查间隔',
                                   '已完结已停止'))]
        items.append({
            'kind': 'chase', 'category': '演练' if r.get('drill')
            else '追更检查', 'at': r.get('at'), 'id': r.get('id'),
            'finished_at': r.get('finished_at'),
            'updated_at': r.get('updated_at'),
            'status': r.get('status') or 'done',
            'title': '追更检查', 'message': r.get('message') or '',
            'stats': st,
            'changed': bool(r.get('status') in ('running', 'failed',
                                                'partial')
                            or st['transferred'] or st['failed']
                            or any(x['result'] in ('本体已转', '本体处理中')
                                   for x in st['rows'])
                            or st['points_spent'])})
    for b in body or []:
        details = b.get('details') or []
        spent = sum(d.get('points_num') or 0 for d in details
                    if d.get('status_raw') == 'transferred')
        items.append({
            'kind': 'body', 'category': '本体检查', 'id': b.get('id'),
            'at': _parse_at(b.get('started_at')),
            'started_at': b.get('started_at'),
            'subscription_id': b.get('subscription_id'),
            # 到期检查是假标题：按订阅归到对应剧，不单独分组
            'title': (b.get('title')
                      if b.get('title') not in (None, '', '到期检查')
                      else titles.get(b.get('subscription_id'))
                      or b.get('title') or '到期检查'),
            'status': b.get('status'), 'message': b.get('message') or '',
            'trigger_type': b.get('trigger_type'),
            'details': details,
            'stats': {
                'candidates': b.get('selected_count')
                if b.get('selected_count') is not None
                else len(details),
                'transferred': b.get('transferred_count') or 0,
                'failed': sum(1 for d in details
                              if d.get('status_raw') == 'failed'),
                'skipped': sum(1 for d in details
                               if d.get('status_raw') == 'skipped'),
                'points_spent': spent,
                'sources': sorted({d.get('source') for d in details
                                   if d.get('source')})},
            'changed': bool(b.get('transferred_count') or b.get('status') == 'failed'
                            or any(d.get('status_raw') in ('transferred', 'failed') for d in details))})
    for e in ledger_rows or []:
        items.append({
            'kind': 'ledger', 'category': '栖影解锁',
            'at': e.get('at'),
            'title': titles.get(_nonneg_int(e.get('subscription_id'))) or e.get('subscription_title') or
                     ('订阅 #%s' % e['subscription_id'] if e.get('subscription_id') else '栖影解锁'),
            'ledger': e,
            'stats': {'candidates': 1,
                      'transferred': 1 if e.get('transferred') else 0,
                      'failed': 0,
                      'skipped': 0 if e.get('transferred') else 1,
                      'points_spent': e.get('points') or 0,
                      'sources': ['栖影']},
            'changed': True})
    def _at_num(x):
        v = _parse_at(x.get('at'))
        return v if v is not None else 0
    # 全局倒序：最新在上；同秒以完成时间再排，避免串轮乱序
    items.sort(key=lambda x: (_at_num(x),
                              _parse_at(x.get('finished_at')) or 0),
               reverse=True)
    return items[:60]


def _limit_kind(message):
    text = str(message).lower()
    if 'cooldown' in text or '冷静' in text:
        return '冷静期'
    if any(s in text for s in ('429', 'rate_limit', 'too many requests', '限流')):
        return '限流'
    return ''


def _issue_reason(message):
    # 上游错误可能带原链接、提取码或请求头，只输出分类。
    text = str(message or '').lower()
    for keys, reason in (
        (('超时', 'timeout', 'timed out'), '请求超时，请核对任务状态'),
        (('401', '403', 'unauthorized', '未授权', '权限', '鉴权'), '授权或权限异常'),
        (('令牌', 'token', '登录过期', '授权或权限异常'), '授权或权限异常'),
        (('提取码', '密码'), '提取码异常'),
        (('队列已满', '队列忙'), '转存队列繁忙'),
        (('空间不足', '容量不足'), '网盘空间不足'),
        (('积分不足', '余额不足'), '积分不足'),
        (('额度', 'quota'), '额度不足'),
        (('不支持',), '目标不支持该资源'),
        (('网络', '连接', 'network'), '网络异常'),
    ):
        if any(k in text for k in keys):
            return reason
    if _is_dead_share_error(text) or text == '资源失效或已取消':
        return '资源失效或已取消'
    return _limit_kind(text) or '请查看本体任务记录'


def _display_text(value, limit=80):
    """只接收可展示的短文本，拒绝链接、凭据、序列化对象。"""
    if isinstance(value, (tuple, list)):
        return ' · '.join(dict.fromkeys(filter(None, (
            _display_text(v, 32) for v in value[:8] if isinstance(v, str)))))[:limit]
    if not isinstance(value, str) or value.lstrip().startswith('{'):
        return ''
    text = ' '.join(value.split())
    if re.search(r'://|magnet:|www\.|提取码|访问码|口令|密码|bearer\s|(?:token|api[_-]?key|pwd|password|access_code)\s*[:=]', text, re.I):
        return ''
    return text[:limit]


def _resource_meta(row):
    """仅保留资源公开描述，不复制链接、账号对象、原始响应和备注。"""
    if not isinstance(row, dict):
        return {}
    raw = row.get('raw') if isinstance(row.get('raw'), dict) else {}
    def get(*keys, limit=72):
        for obj in (row, raw):
            for key in keys:
                val = _display_text(obj.get(key), limit)
                if val:
                    return val
        return ''
    size = get('size', 'file_size', 'share_size', limit=24)
    unit = re.fullmatch(r'([\d,.]+)\s*([kmgt])(i?b)?', size, re.I)
    if unit:
        size = unit[1] + ' ' + unit[2].upper() + ('iB' if len(unit[3] or '') == 2 else 'B')
    else:
        try:
            n = _size_bytes(row) or _size_bytes(raw)
            size = ('%.2f GB' % (n / 1024**3) if n >= 1024**3 else
                    '%.1f MB' % (n / 1024**2) if n else '')
        except (OverflowError, ValueError):
            size = ''
    fps = get('frame_rate', 'fps')
    if not fps:
        for obj in (row, raw):
            rate = obj.get('frame_rate') or obj.get('fps')
            if type(rate) in (float, int) and 0 < rate <= 1000:
                fps = '%g fps' % rate
                break
    valid = {'valid': '有效', 'invalid': '失效', 'expired': '已过期', 'dead': '失效'}.get(
        get('validate_status').lower(), '')
    origin = row.get('source') if isinstance(row.get('source'), list) else []
    fields = {
        'validation': valid, 'files': _nonneg_int(row.get('file_count', raw.get('file_count'))) or None,
        'name': get('resource_name', 'title', limit=150),
        'size': size, 'resolution': get('resolution', 'video_resolution'),
        'edition': get('source_tags', 'source_type', 'version') or _display_text(origin),
        'video': get('video_codec', 'codec'), 'hdr': get('dynamic_range', 'hdr'),
        'audio': get('audio', 'audio_codec'), 'fps': fps, 'tags': get('technical_tags', limit=120),
        'subtitle': get('subtitle_languages', 'subtitle_language'),
        'subtitle_type': get('subtitle_types', 'subtitle_type'),
        'group': get('release_group'), 'published': _ledger_time(
            row.get('published_at') or raw.get('published_at') or raw.get('created_at')
            or (row.get('created_at') if row.get('slug') else None)),
        'unlocks': _nonneg_int(row.get('unlocked_users_count', raw.get('unlocked_users_count'))),
        'tmdb_id': _nonneg_int(row.get('tmdb_id')),
    }
    return {k: v for k, v in fields.items() if v is not None and v != ''}


def _public_resource_meta(meta):
    if not isinstance(meta, dict):
        return {}
    result = {key: _display_text(meta.get(key), 150) for key in (
        'name', 'size', 'resolution', 'edition', 'video', 'hdr', 'audio',
        'fps', 'subtitle', 'subtitle_type', 'group', 'purpose', 'validation', 'tags')}
    for key in ('attempts', 'unlocks', 'tmdb_id', 'files'):
        result[key] = _nonneg_int(meta.get(key))
    result['published'] = _ledger_time(meta.get('published'))
    return {k: v for k, v in result.items() if v is not None and v != ''}


def _resource_sharer(row, limit=48):
    """只提取公开昵称，避免把用户对象、分享链接或提取码拼进账本。"""
    if not isinstance(row, dict):
        return ''
    for obj in (row, row.get('raw')):
        if not isinstance(obj, dict):
            continue
        for field in ('sharer', 'user', 'uploader', 'added_by', 'created_by'):
            val = obj.get(field)
            if isinstance(val, dict):
                val = val.get('nickname') or val.get('display_name') or val.get('name')
            if not isinstance(val, str) or val.lstrip().startswith(('{', '[')):
                continue
            name = _display_text(val, limit)
            if name:
                return name
    return ''


def _record_issue(context, source, sid, error, target='', entry=None, retry_after=None, title=''):
    """失败记录单独限量保存，不进入已转存去重、补集和重试判断。"""
    import json, time
    if not (context or {}).get('data_dir'):
        return
    path = Path(context['data_dir']) / 'resource_issues.json'
    try:
        now = int(time.time())
        state = _limit_kind(error) or ('转存失败' if entry else '查询失败')
        issue = {'at': now, 'source': source, 'subscription_id': sid, 'subscription_title': title,
                 'target': target, 'status': state, 'reason': _issue_reason(error)}
        if retry_after and 0 < retry_after <= 90000:
            issue['retry_at'] = now + retry_after
        if entry:
            issue.update(season=entry['season'], episode=entry['e'],
                         sharer=_resource_sharer(entry.get('row')),
                         resource_meta=_resource_meta(entry.get('row')),
                         movie=bool(entry['info'].get('movie')),
                         quality=(entry.get('qual') or {}).get('label'),
                         method=_resource_method(entry['url'], entry.get('offline')))
        with _file_lock(path):
            old = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
            if isinstance(old, list):
                atomic(path, json.dumps([issue] + old[:79], ensure_ascii=False).encode(), 0o600)
    except (OSError, ValueError, TypeError, KeyError):
        pass  # 日志写入异常不能改变转存结果


def _resource_method(url, offline=False):
    url = str(url or '').strip().lower()
    if url.startswith('magnet:'):
        return '磁力离线'
    if url.startswith('ed2k:'):
        return 'ED2K 离线'
    if offline:
        return '离线'
    return '分享转存' if url.startswith(('https://', 'http://')) else ''


def _ledger_time(value):
    stamp = _nonneg_int(value)
    if stamp is None:
        return (value if isinstance(value, float) and 0 < value < 10**12
                else _parse_at(value))
    return stamp / 1000 if stamp >= 10**12 else stamp


def _ledger_episode(ent, movie):
    if movie:
        return '正片'
    season, ep = _season_key(ent.get('season')), _ep_int(ent.get('episode'))
    if ent.get('complete_unknown') or ep == COMPLETE_UNKNOWN_EP:
        return _ep_text(season, ep, True)
    # 合集中的缺口不能用首尾集号直接拼成连续区间。
    parts = []
    for sn, eps in _ledger_eps_by_season(ent).items():
        ranges = []
        for num in sorted(eps):
            if ranges and num == ranges[-1][1] + 1:
                ranges[-1][1] = num
            else:
                ranges.append([num, num])
        if ranges:
            parts.append(('S%02d' % sn if sn is not None else '') +
                         '、'.join('E%02d' % a + ('–%02d' % b if b != a else '')
                                  for a, b in ranges))
    return ' / '.join(parts)[:96] or (_ep_text(season, ep) if ep else '集数未知')


def _ledger_status(ent):
    if ent.get('transferred'):
        return '已提交离线' if ent.get('offline') or str(ent.get('share_url') or '').lower().startswith(
            ('magnet:', 'ed2k:')) else '已转存'
    unlock = ent.get('unlock_state')
    if unlock in ('unknown', 'attempting'):
        return '解锁待核对'
    if unlock == 'failed':
        return '解锁失败'
    return {'failed': '转存失败', 'superseded': '已替代',
            'dead': '分享已失效', 'unknown': '转存待核对'}.get(
        ent.get('transfer_state'), '待转存')


def _ledger_points(ent):
    charged = _nonneg_int(ent.get('points_charged'))
    if charged is not None:
        return '实扣 %d 分' % charged
    if ent.get('unlock_state') in ('unknown', 'attempting', 'failed'):
        return '扣分未确认'
    if ent.get('already_owned'):
        return '已解锁'
    cost = _nonneg_int(ent.get('points'))
    if cost is None:
        return '积分未知'
    if cost == 0 and ent.get('charge_confirmed') is False:
        return '扣分未确认'
    if ent.get('charge_confirmed') is False:
        return '报价 %d 分（实扣未确认）' % cost
    return '记录 %d 分' % cost


def _history_placeholder(name):
    return not name or bool(re.fullmatch(
        r'(?:订阅(?:\s*#?\s*\d+)?|本体检查|追更检查|到期检查|全局检查|其他记录|栖影解锁)',
        str(name).strip()))


def _history_names(history, candidates, titles, movie_ids):
    """订阅已删除时仅按精确 ID 补片名，不使用候选文件名推断。"""
    for rec in [*history, *candidates]:
        if not isinstance(rec, dict):
            continue
        sid = _nonneg_int(rec.get('subscription_id'))
        if sid is None:
            continue
        name = _display_text(rec.get('subscription_title'), 100)
        if name and not _history_placeholder(name):
            titles.setdefault(sid, name.strip()[:100])
        if rec.get('media_type') == 'movie':
            movie_ids[sid] = True


def _cached_resources(state, source):
    """旧账本按栖影账号和资源 ID，或订阅 ID 和完整链接精确匹配。"""
    buckets = state.get('accounts') if source == '栖影' else {'': state}
    matches = {}
    if not isinstance(buckets, dict):
        return matches
    for scope, bucket in buckets.items():
        cache = bucket.get('cache') if isinstance(bucket, dict) else None
        if not isinstance(cache, dict):
            continue
        for sid, block in cache.items():
            rows = block.get('rows') if isinstance(block, dict) else None
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if source == '栖影':
                    ident = (scope, str(row.get('slug') or ''))
                else:
                    ident = (str(sid), str(row.get('share_url') or row.get('url') or row.get('link') or '').strip())
                if all(ident):
                    prev = matches.setdefault(ident, row)
                    if prev is not None and _resource_sharer(prev) != _resource_sharer(row):
                        matches[ident] = None
    return matches


def _resource_ledger(data_dir, haven, candidates, history, titles, movie_ids):
    """只读投影。每个来源独立取最近 40 条，不受检查时间线的 60 条截断影响。"""
    import json
    by_source = {name: [] for name in ('Re0', '栖影', '聚影', '盘搜')}
    def read(name, cls):
        try:
            value = json.loads((data_dir / name).read_text(encoding='utf-8'))
            if isinstance(value, cls):
                return value
        except (OSError, ValueError):
            pass
        return cls()

    def add(source, sid, at, status, target, episode='', quality='', method='',
            points='', reason='', retry_at=None, title='', sharer='', listed=None, meta=None):
        sid = _nonneg_int(sid)
        name = _display_text(title) or titles.get(sid) or titles.get(str(sid)) or (
            '订阅 #%s' % sid if sid is not None else '未知订阅')
        by_source[source].append({
            'source': source, 'subscription_id': sid, 'title': str(name)[:100],
            'at': _ledger_time(at), 'status': status,
            'target': target if target in ('115', 'guangya', '123') else '',
            'episode': episode, 'quality': _display_text(quality, 48), 'method': method,
            'sharer': sharer, 'listed_points': _nonneg_int(listed), 'meta': _public_resource_meta(meta),
            'points': points, 'reason': reason, 'retry_at': _ledger_time(retry_at)})

    runs = {str(r.get('id')): r for r in history if isinstance(r, dict) and r.get('id') is not None}
    for c in candidates:
        if not isinstance(c, dict) or c.get('status') not in ('transferred', 'failed'):
            continue
        cand = c.get('candidate') or {}
        if not isinstance(cand, dict) or _source_label(cand.get('source') or c.get('source')) != 'Re0':
            continue
        run = runs.get(str(c.get('run_id')), {})
        sid = c.get('subscription_id') or run.get('subscription_id') or cand.get('subscription_id')
        d = _cand_detail(c, movie=bool(movie_ids.get(sid) or movie_ids.get(_nonneg_int(sid))))
        actual = d['actual_points']
        listed = d['listed_points']
        pts = ('实扣 %d 分' % actual if actual is not None else
               '已解锁' if d['owned'] else '扣分未确认' if listed is not None else '积分未知')
        method = _resource_method(cand.get('share_url') or cand.get('url') or
                                  cand.get('link'), d['link_type'] == 'offline')
        status = ('已提交离线' if d['status_raw'] == 'transferred' and '离线' in method
                  else d['status'])
        add('Re0', sid, c.get('transferred_at') or c.get('updated_at') or
            run.get('started_at') or c.get('created_at'), status,
            d['target'] or d['provider'], d['episode'], d['quality'],
            method or '分享转存', pts, _issue_reason(d['reason']) if d['status_raw'] == 'failed' else '',
            title=c.get('subscription_title') or run.get('subscription_title'),
            sharer=d['sharer'], listed=listed, meta=d['meta'])

    for source, prefix in (('栖影', 'hdhaven'), ('聚影', 'juying'), ('盘搜', 'pansou')):
        ledger = haven if source == '栖影' else read(prefix + '_ledger.json', dict)
        cached = None
        if source != '栖影':
            ledger = _normalize_url_ledger(ledger)
        for key, ent in ledger.items():
            if not isinstance(ent, dict):
                continue
            sid = ent.get('subscription_id')
            try:
                movie = ent.get('movie') or movie_ids.get(sid) or movie_ids.get(_nonneg_int(sid))
                url = ent.get('share_url') if source == '栖影' else key.split('|', 2)[-1]
                sharer = _resource_sharer(ent)
                meta = dict(ent['resource_meta']) if isinstance(ent.get('resource_meta'), dict) else {}
                if not sharer or not meta:
                    if cached is None:
                        cached = _cached_resources(read(prefix + '_state.json', dict), source)
                    ident = ((_ledger_entry_scope(key, ent), _ledger_entry_slug(key, ent))
                             if source == '栖影' else (str(sid), url))
                    match = cached.get(ident)
                    sharer = sharer or _resource_sharer(match)
                    meta = meta or _resource_meta(match)
                if ent.get('transfer_attempts'):
                    meta['attempts'] = _nonneg_int(ent['transfer_attempts'])
                if ent.get('wash') or ent.get('gap'):
                    meta['purpose'] = '洗版' if ent.get('wash') else '补缺'
                status = _ledger_status(ent)
                method = _resource_method(url, ent.get('offline'))
                if status == '已转存' and '离线' in method:
                    status = '已提交离线'
                reason = ''
                if status in ('转存失败', '解锁失败', '解锁待核对'):
                    reason = _issue_reason(ent.get('transfer_reason') or ent.get('last_error'))
                add(source, sid, ent.get('at'), status, ent.get('target'),
                    _ledger_episode(ent, movie), ent.get('quality'),
                    method,
                    _ledger_points(ent) if source in ('栖影', '聚影')
                    and (ent.get('points') is not None
                         or ent.get('points_charged') is not None)
                    else '免费', reason, ent.get('next_retry_at'),
                    title=ent.get('subscription_title'), sharer=sharer,
                    listed=ent.get('points_listed'), meta=meta)
            except (TypeError, ValueError):
                continue
    for issue in read('resource_issues.json', list):
        if not isinstance(issue, dict) or issue.get('source') not in ('聚影', '盘搜'):
            continue
        sid = issue.get('subscription_id')
        add(issue['source'], sid, issue.get('at'), issue.get('status'), issue.get('target'),
            _ledger_episode(issue, issue.get('movie')) if issue.get('target') else '',
            issue.get('quality'), issue.get('method') or '', reason=issue.get('reason') or '',
            retry_at=issue.get('retry_at'), title=issue.get('subscription_title'),
            sharer=_resource_sharer(issue), meta=issue.get('resource_meta'))
    def newest(row):
        return row.get('at') or 0
    return sorted([r for group in by_source.values()
                   for r in sorted(group, key=newest, reverse=True)[:40]], key=newest, reverse=True)


def _body_details(batch, run, movie_ids, sid):
    """本体一轮候选明细：只认本轮转存。候选行状态会被后轮
    更新（发现轮与转存轮不是同一轮时 run_id 不变），转存时间
    明显在本轮窗口外的标「已转存（其他轮次）」，不叠进本轮
    计数/标题。候选条数照实保留，不因显示字段相同而合并。"""
    start = _parse_at((run or {}).get('started_at'))
    end = (_parse_at((run or {}).get('finished_at'))
           or _parse_at((run or {}).get('updated_at'))
           or _parse_at((run or {}).get('completed_at')))
    if start and (not end or end < start):
        end = start + 600
    out = []
    for c in sorted(batch or [],
                    key=lambda c: (c.get('status') != 'transferred',
                                   c.get('status') != 'failed')):
        d = _cand_detail(c, movie=bool(
            movie_ids.get(_nonneg_int(c.get('subscription_id')))
            or movie_ids.get(sid)))
        if d['status_raw'] == 'transferred' and start and d.get('at') \
                and not (start - 120 <= d['at'] <= end + 120):
            d = {**d, 'status': '已转存（其他轮次）',
                 'status_raw': 'transferred_other'}
        out.append(d)
    return out


def _round_items(record, ids_by_name):
    """逐订阅拆分；未携带 ID 的旧记录只在名称唯一时关联。"""
    import re
    groups = record.get('by_sub')
    if not groups:
        # 旧版长消息可能已截断，优先用原有的完整统计重建。
        text = str(record.get('message') or '')
        old = record.get('stats') or {}
        st = _run_stats(text) if not old or len(text) < 8000 else old
        if _heartbeat_only_stats(st):
            return
        names = list(dict.fromkeys(st.get('titles') or re.findall(r'《(.+?)》', text)))
        for note in st.get('notes') or []:
            hit = re.search(r'《(.+?)》.*失败', note)
            if hit and hit[1] not in names:
                names.append(hit[1])
        groups = {}
        for i, name in enumerate(names or ['']):
            matches = ids_by_name.get(name, [])
            sid = record.get('subscription_id') or (matches[0] if len(matches) == 1 else None)
            rows = [r for r in st.get('rows', []) if r.get('title') == name]
            notes = [n for n in st.get('notes', []) if not name or '《%s》' % name in n
                     or (len(names) == 1 and '《' not in n)]
            # 旧统计可能同时保留汇总和来源两份失败，不能证明同笔时不猜来源。
            if old and len(text) >= 8000:
                for r in rows:
                    if r.get('result') == '失败' and r.get('source') == 'Re0' and any(
                            x.get('source') != 'Re0' and x.get('target') == r.get('target')
                            and x.get('result') == '失败' and x.get('reason') == r.get('reason')
                            for x in rows):
                        r['source'] = '来源待核对'
            groups[str(sid) if sid else 'legacy:%d' % i] = {
                'title': name, 'rows': rows, 'notes': notes,
                'timeout': name in (st.get('timeout_titles') or [])}
    for key, group in groups.items():
        title = group.get('title') or ''
        sid = int(key) if key.isdigit() else None
        series = 's%d' % sid if sid else ('name:' + title if title else 'global')
        notes = group.get('notes') or []
        rows = group.get('rows') or []
        bad = any(r.get('result') == '失败' for r in rows) or any('失败' in n for n in notes)
        status = record.get('status', 'done')
        if status != 'running' and (record.get('by_sub') or len(groups) > 1):
            status = 'failed' if bad else 'done'
        yield {'kind': 'chase', 'series': series, 'id': record.get('id') or str(record.get('at')),
               'subscription_id': sid, 'title': title, 'at': record.get('at'),
               'message': (record.get('message') or '')[:240] if not record.get('by_sub') and len(groups) == 1 else '',
               'status': status, 'changed': bool(bad or group.get('timeout') or status != 'done'),
               'stats': {'titles': [title] if title else [], 'rows': rows, 'notes': notes,
                         'timeout_titles': [title] if group.get('timeout') else []}}


def _history_slice(items, cursor, limit):
    """使用稳定键翻页，预留宿主包装空间。游标失效时让页面刷新。"""
    import json
    page, size = [], 0
    found = not cursor
    for item in items:
        if not found:
            found = item['cursor'] == cursor
            continue
        cost = len(json.dumps(item, ensure_ascii=True).encode())
        if page and (len(page) >= limit or size + cost > 640 * 1024):
            return {'items': page, 'next': page[-1]['cursor']}
        if cost > 640 * 1024:
            raise ValueError('单条记录过大，请查看本体任务记录')
        page.append(item)
        size += cost
    if not found:
        raise ValueError('记录已滚动更新，请刷新后重试')
    return {'items': page, 'next': ''}


def _history_page(params, context, payload):
    """侧栏只取每部最近一轮，展开按订阅取历史；账本单独读取。"""
    import json
    view = payload.get('view') or 'overview'
    cursor = payload.get('cursor') or ''
    if view in ('ledger', 'candidates'):
        history = _history(params, context, resources_only=True)
        if view == 'candidates':
            sid = str(payload.get('sid') or '')
            rows = []
            for b in history['body']:
                if not sid or str(b.get('subscription_id')) != sid:
                    continue
                details = b.get('details') or []
                for start in range(0, max(1, len(details)), 50):
                    part = details[start:start + 50]
                    span = (' %d–%d / %d' % (start + 1, start + len(part), len(details))
                            if len(details) > 50 else '')
                    key = '%s:%s' % (b['id'] or b['started_at'], start)
                    rows.append(dict(b, kind='body', at=_parse_at(b.get('started_at')),
                                     cursor=key, details=part, range=span))
            result = _history_slice(rows, cursor, 5)
        else:
            rows = []
            counts = {}
            for row in history['resource_ledger']:
                key = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]
                counts[key] = counts.get(key, 0) + 1
                rows.append(dict(row, cursor='%s:%d' % (key, counts[key])))
            result = _history_slice(rows, cursor, 160)
            result['resource_ledger'] = result.pop('items')
            if not cursor:
                result['transfer_checks'] = [
                    dict(id=k, **{field: row[field] for field in
                         ('source', 'sid', 'episode', 'title', 'target', 'at')})
                    for k, row in _TransferChecks(context).rows.items()]
        result['body_history_unavailable'] = history['body_history_unavailable']
        return result
    _expire_stale_history(context)
    records = [r for r in _read_history_rows(_history_path(context)) if isinstance(r, dict)]
    records.sort(key=lambda r: _parse_at(r.get('at')) or 0, reverse=True)
    ids = {}
    if any(not r.get('by_sub') for r in records):
        try:
            for sub in _rows(_page_req(params, '/api/media/subscriptions', timeout=4)):
                if sub.get('id') and sub.get('title'):
                    ids.setdefault(sub['title'], []).append(sub['id'])
        except Exception:
            ids = {}  # 缺少映射时只标旧片名，不猜订阅。
    wanted = payload.get('series') if view == 'series' else None
    def entries():
        seen = set()
        for record in records:
            if wanted and wanted.startswith('s') and record.get('by_sub') and wanted[1:] not in record['by_sub']:
                continue
            for item in _round_items(record, ids):
                key = item['series']
                if wanted:
                    if key != wanted:
                        continue
                    item['cursor'] = str(item['id'])
                else:
                    if key in seen:
                        continue
                    seen.add(key)
                    item['cursor'] = key
                    # 详情按需加载，摘要只带显示所需的结构化字段。
                    for row in item['stats']['rows']:
                        for field in ('receipt', 'sharer', 'latest', 'have'):
                            row.pop(field, None)
                yield item
    return _history_slice(entries(), cursor, 10 if wanted else 100)


def _history(params, context, resources_only=False):
    import json
    data_dir = Path((context or {}).get('data_dir') or '.')
    rows = []
    if not resources_only:
        _expire_stale_history(context)
        rows = _read_history_rows(data_dir / 'chase_history.json')
        rows = sorted([r for r in rows if isinstance(r, dict)],
                      key=lambda r: _parse_at(r.get('at')) or 0, reverse=True)
    movie_ids, titles = {}, {}
    try:
        for _s in _rows(_page_req(params, '/api/media/subscriptions')):
            sid = _nonneg_int(_s.get('id'))
            if sid is None:
                continue
            if _s.get('title'):
                titles[sid] = _s['title']
            if _is_movie_sub(_s):
                movie_ids[sid] = True
    except Exception:
        movie_ids, titles = {}, {}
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
                    'at': _ledger_time(ent.get('at')), 'target': ent.get('target'),
                    'subscription_title': _display_text(ent.get('subscription_title')),
                    'sharer': _resource_sharer(ent), 'quality': ent.get('quality'),
                    'state': _ledger_status(ent), 'charge': _ledger_points(ent),
                    'season': _season_key(ent.get('season')),
                    'episode_text': _ledger_episode(
                        ent, bool(ent.get('movie'))),
                    'episode': (None if _ep_int(ent.get('episode'))
                                == COMPLETE_UNKNOWN_EP or ent.get(
                                    'complete_unknown')
                                else ent.get('episode')),
                    'complete_unknown': bool(
                        _ep_int(ent.get('episode'))
                        == COMPLETE_UNKNOWN_EP
                        or ent.get('complete_unknown')),
                    'points': ent.get('points'),
                    'transferred': bool(ent.get('transferred')),
                    'movie': bool(ent.get('movie') or movie_ids.get(
                        ent.get('subscription_id'))),
                    'subscription_id': ent.get('subscription_id')})
        ledger_rows.sort(key=lambda x: x.get('at') or 0, reverse=True)
    body, hist, candidates = [], [], []
    history_unavailable = False
    try:
        hist = _rows(_page_req(
            params, '/api/media/subscriptions/history?limit=30'))
    except Exception:
        history_unavailable = True
    try:
        # 本体检查记录只有计数和一句 message，来源/集数/积分在
        # 候选记录里，按 run_id=history id 拼回逐条明细
        by_run = {}
        try:
            candidates = _rows(_page_req(
                params, '/api/media/subscriptions/candidates?limit=300'))
            for c in candidates:
                if isinstance(c, dict) and c.get('run_id') is not None:
                    by_run.setdefault(str(c['run_id']), []).append(c)
        except Exception:
            history_unavailable = True
            by_run = {}
        _history_names(hist, candidates, titles, movie_ids)
        for e in ledger_rows:
            sid = _nonneg_int(e.get('subscription_id'))
            if sid is not None and not _history_placeholder(e['subscription_title']):
                titles.setdefault(sid, e['subscription_title'])
            if movie_ids.get(sid):
                e['movie'] = True
        for h in hist:
            if not isinstance(h, dict):
                continue
            batch = by_run.get(str(h['id']), []) if h.get('id') is not None else []
            sid = _nonneg_int(h.get('subscription_id'))
            if not sid and batch:
                ids = {_nonneg_int(c.get('subscription_id')) for c in batch} - {None, 0}
                if len(ids) == 1:
                    sid = ids.pop()
            name = titles.get(sid)
            if _history_placeholder(name):
                name = next((n for n in (h.get('subscription_title'), h.get('title'))
                             if not _history_placeholder(n)), '')
            details = _body_details(batch, h, movie_ids, sid)
            body.append({
                'id': h.get('id'),
                'started_at': h.get('started_at'), 'status': h.get('status'),
                'subscription_id': sid, 'title': name,
                'message': str(h.get('message') or '')[:2000],
                'transferred_count': h.get('transferred_count'),
                'selected_count': h.get('selected_count'),
                'trigger_type': h.get('trigger_type'),
                'details': details})
    except Exception:
        pass
    body.sort(key=lambda b: _parse_at(b.get('started_at')) or 0,
              reverse=True)
    return {'runs': [{k: v for k, v in r.items() if k != 'stats'}
                     for r in rows[:30]], 'ledger': ledger_rows[:30],
            'resource_ledger': _resource_ledger(
                data_dir, ledger if isinstance(ledger, dict) else {},
                candidates, hist, titles, movie_ids),
            'body_history_unavailable': history_unavailable,
            'body': body,
            'items': [] if resources_only else _history_items(rows[:30], ledger_rows[:30],
                                    body, titles)}


def _source_label(source):
    s = str(source or '').strip()
    if s.lower() in ('hdhive', 're0'):
        return 'Re0'
    if 'hdhaven' in s:
        return '栖影'
    if 'juying' in s:
        return '聚影'
    if 'pansou' in s:
        return '盘搜'
    return s or '未知来源'


def _cand_detail(c, movie=False):
    """候选逐条明细（追更记录显示）：来源/集数/积分/状态，
    拼不到的如实未知，不编跳过原因。"""
    cand = c.get('candidate') or {}
    info = _movie_info(_cand_episode(c), {'media_type': 'movie'}
                       ) if movie else _cand_episode(c)
    ep = _range_text(info, _candidate_text(cand))
    listed, owned, cost = _price_of(cand)
    raw = cand.get('raw') if isinstance(cand.get('raw'), dict) else {}
    if (_falsy_flag(cand.get('points_known')) or cand.get('price_state') == 'unknown'
            or '价格未知' in str(cand.get('remark') or '')):
        listed = None
    elif owned or listed is None:
        # 已解锁候选有时只提供当前成本 0，优先使用明确的标价。
        for obj, field in ((c, 'points_listed'), (cand, 'points_listed'),
                           (raw, 'points_listed'), (raw, 'unlock_points')):
            original = _nonneg_int(obj.get(field))
            if original is not None and (field == 'points_listed' or not listed):
                listed = original
                break
    actual = next((v for obj in (c, cand) for key in ('points_spent', 'points_charged', 'charged_points')
                   if (v := _nonneg_int(obj.get(key))) is not None), None)
    points = ('实扣%d分' % actual if actual is not None else '已解锁0分' if owned else
              '%d分' % cost if cost is not None else '积分未知')
    status = {'transferred': '已转存', 'skipped': '已跳过',
              'failed': '转存失败'}.get(c.get('status'),
                                        str(c.get('status') or '未知'))
    attrs = _quality_attrs(cand)
    qbits = [attrs.get('resolution') if attrs.get('resolution') != 'other' else '',
             {'dovi_p7': '杜比视界P7', 'dovi_p5': '杜比视界P5',
              'dovi_p8': '杜比视界P8', 'dovi': '杜比视界',
              'hdr10_plus': 'HDR10+', 'hdr_vivid': 'HDR Vivid',
              'hdr10': 'HDR10', 'hdr': 'HDR'}.get(
                  attrs.get('dynamic_range'), ''),
             str(cand.get('source_type') or '').upper()
             if cand.get('source_type') else '']
    meta = _resource_meta(cand)
    size = attrs.get('file_size') or 0
    size_txt = ('%.2fGB' % (size / 1e9) if size >= 1e9 else
                '%.0fMB' % (size / 1e6) if size >= 1e6 else '')
    reason = str(c.get('skip_reason') or c.get('reason')
                 or cand.get('skip_reason') or c.get('error')
                 or '').replace('\n', ' ')[:160]
    return {
        'status': status, 'status_raw': str(c.get('status') or ''),
        'at': (_parse_at(c.get('transferred_at'))
               or _parse_at(c.get('updated_at'))
               or _parse_at(c.get('created_at'))),
        'source': _source_label(cand.get('source') or c.get('source')),
        'episode': ep, 'points': points, 'points_num': actual if actual is not None else cost,
        'listed_points': listed, 'actual_points': actual, 'meta': meta,
        'owned': bool(owned),
        'target': cand.get('target_provider')
        or c.get('target_provider') or '',
        'provider': str(cand.get('provider') or c.get('provider') or ''),
        'link_type': str(cand.get('link_type') or c.get('link_type') or ''),
        'quality': _display_text(' '.join(x for x in qbits if x)),
        'size': meta.get('size') or size_txt, 'reason': _display_text(reason, 160),
        'title': _display_text(cand.get('title')),
        'sharer': _resource_sharer(cand) or _resource_sharer(c),
        'remark': _display_text(cand.get('remark'), 120)}


def _heartbeat_at(context):
    import json
    try:
        return json.loads((Path((context or {}).get('data_dir') or '.')
                           / 'heartbeat.json').read_text(encoding='utf-8')).get('at')
    except Exception:
        return None


def _settings_path(context):
    return Path((context or {}).get('data_dir') or '.').parent / 'settings.json'


def _save_settings(params, payload, context):
    import json, time
    before = _settings_doc(context)
    new = {k: v for k, v in (params or {}).items() if not k.startswith('_')}
    new.update(before.get('params', {}))
    # 总开关：payload 带 enabled 才改，没带保留原值（默认开）
    if 'enabled' in payload:
        new['enabled'] = _plugin_enabled(
            {'enabled': payload.get('enabled')})
    else:
        new['enabled'] = _plugin_enabled(new)
    token = str(payload.get('token') or '').strip()
    if token:
        # 先用新令牌验证，通了才落盘，避免把好令牌覆盖坏
        _page_req({**new, 'token': token}, '/api/media/subscriptions')
        new['token'] = token
    elif new['enabled'] and not str(new.get('token') or '').strip():
        # 总开关关着时允许先保存关闭状态，不逼填令牌
        raise ValueError('OpenAPI 令牌必填，请先到实用工具「追更订阅」填写并保存。')
    if payload.get('clear_hdhaven_token'):
        new['hdhaven_token'] = ''
    elif str(payload.get('hdhaven_token') or '').strip():
        new['hdhaven_token'] = str(payload['hdhaven_token']).strip()
    new['hdhaven_enabled'] = _source_enabled(
        payload, 'hdhaven_enabled', _source_enabled(new, 'hdhaven_enabled', True))
    if 'pansou_enabled' in payload:
        new['pansou_enabled'] = _source_enabled(payload, 'pansou_enabled', False)
    if 'juying_enabled' in payload:
        new['juying_enabled'] = _source_enabled(payload, 'juying_enabled', False)
    if 'source_order' in payload:
        new['source_order'] = ','.join(_parse_source_order(payload['source_order'], strict=True))
    if 'offline_enabled' in payload:
        new['offline_enabled'] = _source_enabled(payload, 'offline_enabled', False)
    if 'complete_auto_stop' in payload:
        new['complete_auto_stop'] = _complete_auto_stop(payload)
    try:
        _pts = payload.get('hdhaven_global_max_points', new.get('hdhaven_global_max_points'))
        if isinstance(_pts, bool) or (
                isinstance(_pts, float) and not _pts.is_integer()) or (
                isinstance(_pts, str) and _pts.strip()
                and not re.fullmatch(r'\d+', _pts.strip())):
            raise ValueError('栖影全局积分上限必须是整数。')
        pts = 10 if _pts is None or (
            isinstance(_pts, str) and not _pts.strip()) else int(_pts)
    except (TypeError, ValueError):
        raise ValueError('栖影全局积分上限必须是整数。')
    if pts < 0 or pts > 100000:
        raise ValueError('栖影全局积分上限超出范围。')
    new['hdhaven_global_max_points'] = pts
    # 分来源上限：payload 带字段才改（留空存空串=继承，0=只免费），
    # 没带保留原值，旧客户端/基础配置保存不冲掉已设分来源上限。
    for _src, _field, _label in (
            ('re0', 're0_max_points', 'Re0积分上限'),
            ('hdhaven', 'hdhaven_max_points', '栖影积分上限'),
            ('juying', 'juying_max_points', '聚影积分上限')):
        if _field not in payload:
            continue
        _v = payload.get(_field)
        if _v is None or (isinstance(_v, str) and not _v.strip()):
            new[_field] = ''
            continue
        # 只认真空值继承；负号/不完整指数等坏输入前端以空串
        # 发来时靠 badInput 拦截，后端再挡字符串形态（-1/1e/1e3/+5）
        if isinstance(_v, bool) or (
                isinstance(_v, float) and not _v.is_integer()) or (
                isinstance(_v, str)
                and not re.fullmatch(r'\d+', _v.strip())):
            raise ValueError(_label + '必须是整数。')
        try:
            _n = int(str(_v).strip())
        except (TypeError, ValueError):
            raise ValueError(_label + '必须是整数。')
        if _n < 0 or _n > 100000:
            raise ValueError(_label + '超出范围。')
        new[_field] = _n
    new['action'] = 'fix'  # 动作自动纠正，保存永远是追更检查
    path = _settings_path(context)
    with _file_lock(path):
        if _settings_doc(context) != before:
            raise RuntimeError('配置已在其他页面更改，请刷新后重新保存')
        doc = dict(before, params=new, saved_at=int(time.time()))
        atomic(path, json.dumps(doc, ensure_ascii=False).encode(), 0o600)
        saved = _settings_doc(context).get('params', {})
        if saved != new:
            raise RuntimeError('设置回读不一致，请刷新核对')
    ensure_detail(context)
    return {'message': '设置已保存', 'settings': _settings_dict(saved, context)}


def _sub_payload(payload, current=None):
    """按旧版编辑规则组装订阅 payload；current 为现有订阅（编辑）或 None（新增）。"""
    disks = [d for d in (payload.get('disks') or [])
             if d in ('115', 'guangya', '123')]
    disks = list(dict.fromkeys(disks))
    if not disks:
        raise ValueError('至少选一个转存网盘。')
    try:
        points = int(payload.get('points') or 0)
        interval = int(payload.get('interval') or 360)
        season = int(payload.get('season') or 0)
    except (TypeError, ValueError):
        raise ValueError('积分上限/检查间隔/季必须是整数。')
    if points < 0 or points > 100000:
        raise ValueError('积分上限超出范围。')
    if interval < 5 or interval > 10080:
        raise ValueError('检查间隔需在 5 分钟到 7 天之间。')
    if season < 0 or season > 100:
        raise ValueError('季数超出范围。')
    cur = current or {}
    metadata = dict(cur.get('metadata') or {})
    media_type = cur.get('media_type') or cur.get('entity_type') or payload.get('media_type') or 'tv'
    if media_type == 'tv':
        old_season = int(metadata.get('season') or 0)
        metadata['season'] = season or None
        if season != old_season:
            metadata['episode'] = None
    # 编辑时只更新用户明确改过的字段（payload.changed），未改的
    # 积分/画质/分享者/关键词按网盘保留原设置，不拿第一条覆盖全部；
    # 新增订阅或旧客户端没带 changed 时按表单值全量设置。
    changed = payload.get('changed')
    changed = set(changed) if current and isinstance(changed, list) else None
    def _changed(field):
        return changed is None or field in changed
    quality = payload.get('quality') or 'keep'
    sharer = str(payload.get('sharer') or '').strip()
    sharer_mode = str(payload.get('sharer_mode') or '').strip().lower()
    if sharer_mode not in ('global', 'exclusive'):
        sharer_mode = 'global'
    kw = payload.get('keywords')
    if isinstance(kw, str):
        kw = [x.strip() for x in kw.replace('，', ',').split(',') if x.strip()]
    keywords = [str(x).strip() for x in (kw or []) if str(x).strip()]
    resolutions = (['2160p', '1080p'] if quality == '2160p'
                   else ['1080p', '2160p'] if quality == '1080p' else None)
    sub_pref = dict(cur.get('preferences') or {})
    if _changed('points'):
        sub_pref['max_points'] = points
    if _changed('sharer'):
        sub_pref['sharer'] = sharer
        sub_pref['sharer_mode'] = sharer_mode if sharer else 'global'
    if _changed('keywords'):
        sub_pref['must_contain'] = keywords
    # 明确改画质选「跟随洗版策略」(keep)：清掉旧 resolutions 偏好，
    # 回到按整理洗版；未改画质项（changed 没带 quality）不误清，
    # 旧客户端没带 changed 也不清（分不清明确选与没改）。
    _quality_explicit = changed is not None and 'quality' in changed \
        and quality != 'mixed'
    if _quality_explicit:
        if resolutions:
            sub_pref['resolutions'] = resolutions
        else:
            sub_pref.pop('resolutions', None)
    elif _changed('quality') and resolutions:
        sub_pref['resolutions'] = resolutions
    names = {'115': '115', 'guangya': '光鸭', '123': '123'}
    rules = []
    for k in disks:
        old = next((r for r in (cur.get('rules') or [])
                    if r.get('target_provider') == k), {})
        kept = bool(old) and _rule_enabled(old) and changed is not None
        rule = {'name': '自动追更 ' + names[k], 'enabled': True,
                'message_keywords': [], 'must_contain': [],
                'must_not_contain': []}
        rule.update(old)
        rule['target_provider'] = k
        pref = dict(old.get('preferences') or {})
        if not kept or _changed('points'):
            rule['max_points'] = points
            pref['max_points'] = points
        if not kept or _changed('sharer'):
            pref['sharer'] = sharer
            pref['sharer_mode'] = sharer_mode if sharer else 'global'
        if not kept or _changed('keywords'):
            pref['must_contain'] = keywords
        if _quality_explicit:
            if resolutions:
                pref['resolutions'] = resolutions
            else:
                pref.pop('resolutions', None)
        elif resolutions and (not kept or _changed('quality')):
            pref['resolutions'] = resolutions
        rule['preferences'] = pref
        if not kept:
            rule['enabled'] = True
        rules.append(rule)
    out = {'metadata': metadata, 'interval_minutes': interval,
           'target_provider': disks[0], 'preferences': sub_pref,
           'rules': rules, 'enabled': bool(payload.get('enabled', True))}
    return out

def _get_sub(params, sid):
    subs = _rows(_page_req(params, '/api/media/subscriptions'))
    return next((s for s in subs if s.get('id') == sid), None)


def _edit_sub(params, payload, context=None):
    sid = payload.get('id')
    if not isinstance(sid, int) or sid <= 0:
        raise ValueError('订阅编号无效，请刷新页面。')
    orders = None
    if 'source_order' in payload:
        orders = {sid: ','.join(_parse_source_order(payload['source_order'], strict=True))}
    cur = _get_sub(params, sid)
    if not cur:
        raise ValueError('订阅不存在，请刷新页面。')
    # 只改站点顺序时不重建本体规则、不覆盖上限或启停状态。
    only_order = orders is not None and payload.get('changed') == ['source_order']

    def patch(i, body):
        return _page_req(params, '/api/media/subscriptions/%d' % i,
                         method='PATCH', data=body)

    if context is not None:
        cur = _enforce_guard([cur], patch, context,
                             orders=orders if only_order else None)[0]
    if only_order:
        after = cur
    else:
        body = _sub_payload(payload, cur)
        snap = _cap_snapshot(body)
        patch_body = dict(body)
        patch_body.update(_guard_patch_body(body))
        patch(sid, patch_body)
        after = _get_sub(params, sid)
        if not after:
            raise ValueError('保存后未找到订阅，请刷新页面。')
        if context is not None:
            after = _enforce_guard(
                [after], patch, context,
                intended={sid: bool(cur.get('enabled'))}, caps={sid: snap},
                orders=orders)[0]
    disks = [r.get('target_provider') for r in (after.get('rules') or [])
             if r.get('enabled') is not False]
    return {'message': '已保存修改', 'id': sid,
            'source_order': after.get('source_order', ''),
            'enabled': bool(after.get('enabled')),
            'interval_minutes': after.get('interval_minutes'),
            'disks': disks,
            'max_points': (after.get('preferences') or {}).get('max_points')}


def _add_sub(params, payload, context=None):
    order = ','.join(_parse_source_order(payload.get('source_order'), strict=True))
    item = payload.get('item') or {}
    tmdb = item.get('tmdb_id')
    if not isinstance(tmdb, int) or tmdb <= 0:
        raise ValueError('作品编号无效。')
    subs = _rows(_page_req(params, '/api/media/subscriptions'))
    media_type = item.get('media_type') or 'tv'
    if any(str(s.get('tmdb_id') or s.get('external_id')) == str(tmdb)
           and (s.get('media_type') or s.get('entity_type')) == media_type
           for s in subs):
        raise ValueError('此作品已订阅，请刷新后查看。')
    body = _sub_payload({**payload, 'media_type': media_type})
    body.update({'source': 'tmdb', 'entity_type': media_type,
                 'media_type': media_type, 'external_id': str(tmdb),
                 'tmdb_id': tmdb, 'title': item.get('title') or '未命名',
                 'original_title': item.get('original_title') or '',
                 'poster_url': item.get('poster_url') or '',
                 'year': item.get('year') or '',
                 'transfer_mode': 'manual'})
    # 本体 auto 会抢先转存：创建即停用+上限0，原始上限/intended
    # 状态存护栏账本，转存只由插件统一执行
    want = bool(body.get('enabled', True))
    snap = _cap_snapshot(body)
    body.update(_guard_patch_body(body))
    r = _page_req(params, '/api/media/subscriptions', method='POST', data=body)
    created = r.get('data') or {}
    sid = created.get('id')
    if sid is None:
        created = next((s for s in _rows(_page_req(
            params, '/api/media/subscriptions'))
            if str(s.get('tmdb_id') or s.get('external_id')) == str(tmdb)
            and (s.get('media_type') or s.get('entity_type')) == media_type),
            {})
        sid = created.get('id')
    if sid is not None and context is not None:
        _enforce_guard(
            [created],
            lambda i, b: _page_req(
                params, '/api/media/subscriptions/%d' % i,
                method='PATCH', data=b),
            context, intended={sid: want}, caps={sid: snap}, orders={sid: order})
    return {'message': '已加入追更', 'result': created}


def _search_media(params, payload):
    import urllib.parse
    q = str(payload.get('q') or '').strip()
    if not q:
        raise ValueError('请输入片名。')
    media_type = payload.get('media_type') if payload.get('media_type') in ('tv', 'movie') else 'tv'
    qs = urllib.parse.urlencode({'q': q, 'media_type': media_type, 'page': '1'})
    r = _page_req(params, '/api/media/search?' + qs)
    rows = (r.get('data') or {}).get('items') or r.get('data') or []
    if isinstance(rows, dict):
        rows = rows.get('items') or []
    out = []
    for x in rows:
        tmdb = x.get('tmdb_id') or (x.get('external_id') if x.get('source') == 'tmdb' else None)
        try:
            tmdb = int(tmdb)
        except (TypeError, ValueError):
            continue
        if x.get('entity_type') == 'person':
            continue
        poster = _norm_poster(x.get('poster_url') or x.get('poster_path'))
        out.append({'tmdb_id': tmdb, 'title': x.get('title') or '未命名',
                    'original_title': x.get('original_title') or '',
                    'year': x.get('year') or (x.get('metadata') or {}).get('year') or '',
                    'media_type': x.get('entity_type') or x.get('media_type') or media_type,
                    'poster_url': poster})
    return {'items': out[:30]}


_WASH_LABELS = {
    'resolution': '分辨率', 'dynamic_range': '动态范围',
    'frame_rate': '帧率', 'bit_depth': '色深', 'audio': '音频',
    'video_codec': '编码', 'file_size': '体积',
    'source_type': '资源类型', 'release_group': '发布组',
    'release_version': '版本新旧'}
_WASH_VALUES = {
    'dovi_p7': '杜比P7', 'dovi_p5': '杜比P5', 'dovi_p8': '杜比P8',
    'dovi': '杜比视界', 'hdr10_plus': 'HDR10+', 'hdr_vivid': 'HDR Vivid',
    'hdr10': 'HDR10', 'hdr': 'HDR', 'sdr': 'SDR', 'sd': 'SD',
    'other': '其他', 'larger': '大优先', 'smaller': '小优先',
    'lossless_immersive': '无损沉浸', 'lossless_hd': '无损HD',
    'lossless_pcm': 'PCM', 'audio_vivid': '菁彩声',
    'ddp_atmos': 'DDP全景声', 'ddp': 'DDP', 'dts': 'DTS',
    'ac3': 'AC3', 'aac': 'AAC', 'av1': 'AV1', 'h265': 'H.265',
    'newer': '新优先', 'older': '旧优先',
    'h264': 'H.264'}


def _wash_summary(strategy):
    """本体整理洗版策略摘要（确认/编辑页「跟随洗版策略」显示
    实际阶梯）：按 order 只列启用维度，值阶梯照 priorities。"""
    strat = strategy if isinstance(strategy, dict) \
        and strategy.get('rules') else _WASH_FALLBACK
    parts = []
    for key in strat.get('order') or []:
        rule = (strat.get('rules') or {}).get(key) or {}
        if not rule.get('enabled'):
            continue
        vals = [_WASH_VALUES.get(str(v), str(v))
                for v in rule.get('priorities') or []
                if str(v) != 'other']
        if key == 'frame_rate':
            vals = [v + 'fps' for v in vals[:3]] + ['…']
        elif len(vals) > 6:
            vals = vals[:6] + ['…']
        if vals:
            parts.append('%s %s' % (
                _WASH_LABELS.get(key, key), '>'.join(vals)))
    return ' → '.join(parts)


def _season_options(detail):
    """TMDB 季下拉选项 [{season, episode_count}]：每季集数
    优先，只有总季数时按 1..N 生成；读不到返回 [] 回退手填。"""
    counts = _tmdb_season_counts(detail)
    total = _ep_int((detail or {}).get('number_of_seasons')) or (
        max(counts) if counts else 0)
    if not total:
        return []
    # 本体详情接口常不给 seasons[]：单季用总集数兜底填集数
    if total == 1 and not counts.get(1):
        eps = _ep_int((detail or {}).get('number_of_episodes'))
        if eps:
            counts = {1: eps}
    return [{'season': n, 'episode_count': counts.get(n) or None}
            for n in range(1, total + 1)]


def _edit_meta(params, payload, context):
    """确认/编辑订阅页真读取：TMDB 季数 + 本体 115 整理
    洗版实际阶梯。任一读不到回空，前端回退手填/原标签。"""
    media_type = payload.get('media_type') or 'tv'
    # 季数（本体详情+TMDB直连）与洗版策略（/api/env）互不依赖，
    # 并行读：串行等完是编辑弹窗慢 2-3 秒的主因之一。
    from concurrent.futures import ThreadPoolExecutor

    def _seasons():
        if media_type != 'tv':
            return []
        sub = {'tmdb_id': payload.get('tmdb_id'),
               'media_type': 'tv'}
        detail = _tmdb_detail(
            context, sub,
            lambda p: _page_req(params, p, timeout=5))
        return _season_options(detail)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_seasons = pool.submit(_seasons)
        fut_strategies = pool.submit(
            _fetch_wash_strategies,
            lambda p: _page_req(params, p, timeout=5))
        seasons = fut_seasons.result()
        strategies = fut_strategies.result()
    strat = strategies.get('115')
    return {'seasons': seasons,
            'wash_summary': _wash_summary(strat),
            'wash_source': '115' if strat else 'fallback'}


def _providers(params):
    r = _page_req(params, '/api/media/providers')
    targets = ((r.get('data') or {}).get('transfer') or {}).get('targets') or {}
    return {'targets': {k: {'configured': bool((targets.get(k) or {}).get('configured')),
                             'path': (targets.get(k) or {}).get('path') or
                             (targets.get(k) or {}).get('folder_name') or ''}
                        for k in ('115', 'guangya', '123')}}


def _pending_add(payload, context):
    """详情页按钮与追更页之间的片名交接（沙箱页读不到宿主 DOM）。

    带 title 调用 = 详情页记录待添加作品；空调用 = 追更页取走并清除，
    超过 10 分钟的记录作废，避免隔天打开页面突然弹搜索。
    """
    import json, time
    data_dir = Path((context or {}).get('data_dir') or '.')
    path = data_dir / 'pending_add.json'
    title = str(payload.get('title') or '').strip()[:120]
    if title:
        year = str(payload.get('year') or '')
        year = year if re.fullmatch(r'\d{4}', year) else ''
        doc = {'title': title, 'year': year,
               'media_type': payload.get('media_type')
               if payload.get('media_type') in ('tv', 'movie') else 'tv',
               'entity_key': str(payload.get('entity_key') or '')[:200],
               'sharer': str(payload.get('sharer') or '').strip()[:80],
               'source': str(payload.get('source') or '').strip()[:40],
               'at': int(time.time())}
        data_dir.mkdir(parents=True, exist_ok=True)
        atomic(path, json.dumps(doc, ensure_ascii=False).encode(), 0o600)
        return {'message': '已记录《%s》，正在打开追更订阅' % title}
    try:
        doc = json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        doc = None
    try:
        path.unlink()
    except Exception:
        pass
    if isinstance(doc, dict) and doc.get('title') \
            and int(time.time()) - int(doc.get('at') or 0) < 600:
        return {'pending': {k: doc.get(k) for k in
                            ('title', 'year', 'media_type', 'entity_key',
                             'sharer', 'source')}}
    return {'pending': None}


def _next_check_display(sub, last_check, now=None):
    """卡片下次检查按插件自己的 last_check+interval 算，不用本体
    next_check_at（两套时钟不一致会显示已过期时间）。返回
    (ISO时间或None, 是否已到期等待心跳)。无 last_check 时退回
    本体时间；本体时间也过期同样标已到期，不原样显示。"""
    import time
    from datetime import datetime, timezone
    now = time.time() if now is None else now
    try:
        iv = max(30, min(int(
            (sub or {}).get('interval_minutes') or 360), 10080))
    except (TypeError, ValueError):
        iv = 360
    own = int((last_check or {}).get(str((sub or {}).get('id'))) or 0)
    if own:
        nxt = own + iv * 60
    else:
        nxt = _parse_at((sub or {}).get('next_check_at'))
        if not nxt:
            return None, False
    if nxt <= now:
        return None, True
    return datetime.fromtimestamp(
        nxt, timezone.utc).isoformat(), False


def _due_status(params, context):
    """检查到期预判：只读订阅+上次检查账本，不检索不转存。
    返回 (到期订阅数, 没到期提示或 '')。本体订阅被护栏停用，
    enabled 以 guard intended 为准。"""
    import json, time
    raw = _rows(_page_req(params, '/api/media/subscriptions'))
    subs = _enforce_guard(
        raw,
        lambda sid, body: _page_req(
            params, '/api/media/subscriptions/%d' % sid,
            method='PATCH', data=body),
        context)
    stopped = _load_stopped(context)
    auto_stop = _complete_auto_stop(params)
    try:
        state = json.loads(
            (Path((context or {}).get('data_dir') or '.')
             / 'chase_state.json').read_text(encoding='utf-8'))
    except Exception:
        state = {}
    last = state.get('last_check') if isinstance(
        state.get('last_check'), dict) else {}
    now = time.time()
    due, waiting, active = 0, [], 0
    for sub in subs:
        if not sub.get('enabled'):
            continue
        if auto_stop and _stop_whole(sub, stopped):
            continue
        active += 1
        try:
            iv = max(30, min(int(
                sub.get('interval_minutes') or 360), 10080))
        except (TypeError, ValueError):
            iv = 360
        own = int(last.get(str(sub.get('id'))) or 0)
        if own:
            left = iv * 60 - (now - own)
        else:
            nxt = _parse_at(sub.get('next_check_at'))
            left = (nxt - now) if nxt else 0
        if left <= 0:
            due += 1
        else:
            waiting.append((left, sub.get('title') or '未命名', iv))
    if due or not active:
        return due, ('' if due else
                     '暂无追更中的订阅，未查未转'
                     '（已暂停/已完结停止的不查）')
    waiting.sort()
    left, title, iv = waiting[0]
    mins = max(1, int(left // 60) + (1 if left % 60 else 0))
    when = ('约%d分钟后' % mins if mins < 120
            else '约%.1f小时后' % (mins / 60))
    return 0, ('暂无到期订阅，未查未转：《%s》%s到期'
               '（每%d分钟查），共%d部未到期；'
               '想马上查点卡片「立即检查」'
               % (title, when, iv, len(waiting)))


_ALL_CHECK_LOCK = None
_ALL_CHECK_STARTED = 0



def _has_recent_running(context, within=300):
    """跨进程防重复：页面动作在子进程里跑，进程内锁跨轮次无效，
    以历史里 running 记录的心跳为准——活任务跑超5分钟心跳仍
    新鲜，照样挡重复提交；无心跳超5分钟才算中断放行。"""
    import time
    try:
        rows = _read_history_rows(_history_path(context))
        now = int(time.time())
        for r in rows:
            if not isinstance(r, dict) or r.get('status') != 'running':
                continue
            last = 0
            for _k in ('updated_at', 'heartbeat_at', 'at'):
                try:
                    last = max(last, int(r.get(_k) or 0))
                except (TypeError, ValueError):
                    pass
            if last and now - last <= within:
                return True
        return False
    except Exception:
        return False


@contextlib.contextmanager
def _submit_claim(context):
    """提交占位跨进程原子化：查 running + 写 running 占位在同一
    把文件锁内，两个页面进程同时点也不会都通过检查重复提交。"""
    data_dir = Path((context or {}).get('data_dir') or '.')
    data_dir.mkdir(parents=True, exist_ok=True)
    with _file_lock(data_dir / 'chase_submit.lock'):
        yield


def _spawn_detached(job_params, context, fail_label):
    """检查改独立子进程跑：页面动作 runner 返回后子进程退出，
    进程内 daemon 线程会被杀（23:41 实测零检索请求卡检查中）。
    脱离会话 spawn，runner 退出不影响；失败写回同一条记录。"""
    import json, os, subprocess, sys
    data_dir = Path((context or {}).get('data_dir') or '.')
    data_dir.mkdir(parents=True, exist_ok=True)
    rid = job_params.get('_history_run_id') or 'job'
    job_path = data_dir / ('chase_job_%s.json' % rid)
    ctx = {k: (context or {}).get(k) for k in ('data_dir', 'plugin_dir')}
    plugin_py = Path((context or {}).get('plugin_dir') or '/nonexistent') / 'plugin.py'
    if not plugin_py.is_file():
        raise RuntimeError('插件目录无 plugin.py，回退线程')
    atomic(job_path, json.dumps(
        {'params': job_params, 'context': ctx, 'fail_label': fail_label},
        ensure_ascii=False).encode(), 0o600)
    # boot 全程兜底：导入 plugin.py 本身失败（语法/顶层异常）时
    # mod 不可用，也要把 running 记录改失败并清 job 文件，
    # 不能卡检查中到 5 分钟过期、job 残留。导入失败走内联写历史。
    boot = (
        "import importlib.util, json, sys, pathlib, time\n"
        "job_path = pathlib.Path(sys.argv[2])\n"
        "job = {}\n"
        "mod = None\n"
        "try:\n"
        "    job = json.loads(job_path.read_text(encoding='utf-8'))\n"
        "    spec = importlib.util.spec_from_file_location('chase_plugin', sys.argv[1])\n"
        "    mod = importlib.util.module_from_spec(spec)\n"
        "    spec.loader.exec_module(mod)\n"
        "    mod.run(job['params'], job['context'])\n"
        "except Exception as exc:\n"
        "    label = job.get('fail_label') or '检查失败'\n"
        "    rid = (job.get('params') or {}).get('_history_run_id')\n"
        "    done = False\n"
        "    if mod is not None and hasattr(mod, '_record_history'):\n"
        "        try:\n"
        "            mod._record_history(job.get('context') or {},"
        " label + '：%s' % exc, run_id=rid, status='failed')\n"
        "            done = True\n"
        "        except Exception:\n"
        "            pass\n"
        "    if not done:\n"
        "        try:\n"
        "            import fcntl, os\n"
        "            ctx = job.get('context') or {}\n"
        "            data_dir = pathlib.Path(ctx.get('data_dir') or job_path.parent)\n"
        "            data_dir.mkdir(parents=True, exist_ok=True)\n"
        "            hist = data_dir / 'chase_history.json'\n"
        "            fd = os.open(str(hist) + '.lock',"
        " os.O_CREAT | os.O_RDWR, 0o600)\n"
        "            try:\n"
        "                fcntl.flock(fd, fcntl.LOCK_EX)\n"
        "                try:\n"
        "                    rows = json.loads(hist.read_text(encoding='utf-8'))\n"
        "                except Exception:\n"
        "                    rows = []\n"
        "                if not isinstance(rows, list):\n"
        "                    rows = []\n"
        "                now = int(time.time())\n"
        "                msg = (label + '：%s' % exc)[:8000]\n"
        "                hit = False\n"
        "                for row in rows:\n"
        "                    if isinstance(row, dict) and rid and row.get('id') == rid:\n"
        "                        row.update(message=msg, status='failed',"
        " updated_at=now, finished_at=now)\n"
        "                        hit = True\n"
        "                        break\n"
        "                if not hit:\n"
        "                    rows.insert(0, {'id': rid or 'job-%d' % now,"
        " 'at': now, 'updated_at': now, 'finished_at': now,"
        " 'drill': False, 'status': 'failed', 'message': msg})\n"
        "                hist.write_text(json.dumps(rows[:50],"
        " ensure_ascii=False), encoding='utf-8')\n"
        "            finally:\n"
        "                fcntl.flock(fd, fcntl.LOCK_UN)\n"
        "                os.close(fd)\n"
        "        except Exception:\n"
        "            pass\n"
        "finally:\n"
        "    job_path.unlink(missing_ok=True)\n")
    subprocess.Popen(
        [sys.executable, '-c', boot, str(plugin_py), str(job_path)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def _submit_all(params, context):
    """全部检查：所有追更中订阅（暂停/完结停止不查）后台
    线程跑，页面秒回防请求超时；结果写追更记录。重复点击
    不重复跑（占位原子化，见 _submit_claim）。"""
    global _ALL_CHECK_LOCK, _ALL_CHECK_STARTED
    import threading, time
    with _submit_claim(context):
        _expire_stale_history(context)
        if _has_recent_running(context):
            return '全部检查正在运行，请稍后看追更记录（不会重复跑）'
        if _ALL_CHECK_LOCK is None:
            _ALL_CHECK_LOCK = threading.Lock()
        if not _ALL_CHECK_LOCK.acquire(blocking=False):
            if time.time() - _ALL_CHECK_STARTED <= 300:
                return '全部检查正在运行，请稍后看追更记录（不会重复跑）'
            _ALL_CHECK_LOCK = threading.Lock()  # 旧线程超5分钟视为中断，换锁放行
            _ALL_CHECK_LOCK.acquire()
        _all_lock = _ALL_CHECK_LOCK
        _ALL_CHECK_STARTED = time.time()
        rid = _record_history(
            context, '全部检查中，%s' % _checking_text(params),
            status='running')
    try:
        # 先数追更中部数：暂停/完结停止不查；没有就秒回不跑
        raw = _rows(_page_req(params, '/api/media/subscriptions'))
        # 这里只数在追数量。实际检查仍在检索前强制完成全部护栏。
        subs = _guard_restore_readonly(raw, context) if len(raw) >= 32 else _enforce_guard(
            raw,
            lambda sid, body: _page_req(
                params, '/api/media/subscriptions/%d' % sid,
                method='PATCH', data=body),
            context)
        stopped = _load_stopped(context)
        auto_stop = _complete_auto_stop(params)
        active = [s for s in subs if s.get('enabled')
                  and not (auto_stop and _stop_whole(s, stopped))]
        if not active:
            msg = '暂无追更中的订阅，未查未转（已暂停/已完结停止的不查）'
            _record_history(context, msg, run_id=rid, status='done')
            _all_lock.release()
            return msg
    except Exception as exc:
        _record_history(context, '全部检查失败：%s' % exc,
                        run_id=rid, status='failed')
        _all_lock.release()
        raise
    job_params = dict(params or {})
    job_params['manual_force'] = True
    job_params['_manual_flag_consumed'] = True
    titles = '、'.join('《%s》' % (x.get('title') or '未命名')
                       for x in active[:8])
    if len(active) > 8:
        titles += '等%d部' % len(active)
    job_params['_history_run_id'] = rid
    _record_history(
        context, '全部检查中：%s，%s' % (titles, _checking_text(params)),
        run_id=rid, status='running')
    try:
        _spawn_detached(job_params, context, '全部检查失败')
        _all_lock.release()
    except Exception:
        def _bg():
            try:
                run(job_params, context)
            except Exception as exc:
                _record_history(context, '全部检查失败：%s' % exc,
                                run_id=rid, status='failed')
            finally:
                _all_lock.release()
        threading.Thread(target=_bg, daemon=True,
                         name='chase-all-check').start()
    return ('已开始全部检查：%d部追更中（暂停/完结停止不查），'
            '后台运行中，结果看追更记录' % len(active))


_CHECK_LOCKS = {}
_CHECK_STARTED = {}
_CHECK_LOCKS_GUARD = None


def _submit_manual(params, context, only_sub=None, title=''):
    """单部立即检查后台跑，页面秒回短提示防卡顿；完整明细
    （候选/来源/积分/跳过）由 run 写追更记录。同一部重复
    点击不重复跑（占位原子化，见 _submit_claim）。"""
    global _CHECK_LOCKS_GUARD
    import threading, time
    name = '《%s》' % title if title else '这部'
    with _submit_claim(context):
        _expire_stale_history(context)
        if _has_recent_running(context):
            return '检查正在运行，结果看追更记录（不会重复跑）'
        if _CHECK_LOCKS_GUARD is None:
            _CHECK_LOCKS_GUARD = threading.Lock()
        with _CHECK_LOCKS_GUARD:
            lock = _CHECK_LOCKS.setdefault(only_sub, threading.Lock())
        if not lock.acquire(blocking=False):
            if time.time() - _CHECK_STARTED.get(only_sub, 0) <= 300:
                return '%s正在检查中，结果看追更记录（不会重复跑）' % name
            lock = threading.Lock()  # 旧线程超5分钟视为中断，换锁放行
            with _CHECK_LOCKS_GUARD:
                _CHECK_LOCKS[only_sub] = lock
            lock.acquire()
        _CHECK_STARTED[only_sub] = time.time()
        rid = _record_history(
            context, '%s检查中，%s' % (name, _checking_text(params)),
            status='running', sid=only_sub)
    job_params = dict(params or {})
    job_params['manual_force'] = True
    job_params['_manual_flag_consumed'] = True
    if only_sub is not None:
        job_params['_only_sub'] = only_sub
    job_params['_history_run_id'] = rid
    try:
        _spawn_detached(job_params, context, '立即检查%s失败' % name)
        lock.release()
    except Exception:
        def _bg():
            try:
                run(job_params, context)
            except Exception as exc:
                _record_history(context, '立即检查%s失败：%s' % (name, exc),
                                run_id=rid, status='failed')
            finally:
                lock.release()
        threading.Thread(target=_bg, daemon=True,
                         name='chase-check-%s' % only_sub).start()
    return '已开始检查%s，后台运行中，结果看追更记录' % name


def _display_revision(context):
    def stamp(path):
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0
    return [stamp(p) for p in (_settings_path(context), _guard_path(context),
                               _progress_path(context), _episodes_path(context),
                               _stopped_path(context))]


def _refresh_display(params, context):
    """只算展示补丁，绝不调用检查、解锁或转存。"""
    import time
    rev = _display_revision(context)
    try:
        patch = _list_subs(params, context, light=False)
        if rev != _display_revision(context):
            patch = {'stale': True}
        else:
            patch.pop('settings', None)
            fields = ('id', 'rule_version', 'poster_url') + _VERIFIED_FIELDS
            patch['subs'] = [{k: s.get(k) for k in fields} for s in patch.get('subs', [])]
    except Exception:
        patch = {'failed': True}
    _save_json_locked(_snapshot_path(context, 'display_patch.json'), {
        'at': time.time(), 'rev': rev, 'stamp': _snapshot_stamp(context), 'patch': patch})


def _bulk_patch(params, context):
    """多窗口共享一个核对任务。补丁期间页面只短暂读文件，避免长占操作锁。"""
    import time, json
    fd = _acquire_run_lock(context, 'display_refresh.lock')
    if fd is None:
        return {'waiting': True}
    if fd < 0:
        return None
    try:
        try:
            doc = json.loads(_snapshot_path(context, 'display_patch.json').read_text(encoding='utf8'))
            if (isinstance(doc, dict) and isinstance(doc.get('patch'), dict)
                    and doc.get('stamp') == _snapshot_stamp(context)
                    and doc.get('rev') == _display_revision(context)
                    and 0 <= time.time() - float(doc.get('at', 0)) < 40):
                return doc['patch']
        except (ValueError, OSError, TypeError):
            pass
        _start_bulk_worker(params, context, fd, 'display')
        return {'waiting': True}
    except (OSError, TypeError, ValueError, RuntimeError):
        return None
    finally:
        os.close(fd)


def _check_finished_cancel(params, context, sub, payload):
    """批量取消按次确认身份和最近核对状态。列表过期时拒绝误删。"""
    sid = sub['id']
    snap = _verified_snapshot_read(context) or {}
    entry = (snap.get('subs') or {}).get(str(sid)) or {}
    rule = _rule_version(sub)
    current = _guard_restore_readonly([sub], context)[0]
    stopped = _complete_auto_stop(params) and entry.get('finished_stopped')
    washing = (not _complete_auto_stop(params) and entry.get('finished_confirmed')
               and current.get('enabled'))
    targets = entry.get('targets') or []
    if (payload.get('expected_rule') != rule or entry.get('rule_version') != rule
            or payload.get('expected_title') != (sub.get('title') or '未命名')
            or not (stopped or washing) or not targets
            or any(t.get('waiting_eps') or t.get('missing_eps') for t in targets)):
        raise ValueError('订阅或完结状态有变化，请刷新并核对后再取消。')


def handle_page_action(action, payload, context):
    params = _merged_params((context or {}).get('params'), context)
    payload = payload or {}
    if action == 'release_transfer_check':
        key = payload.get('id')
        if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{32}', key) \
                or payload.get('confirmed_failed') is not True:
            raise ValueError('请先核实本体任务确实没有转存')
        if not _TransferChecks(context).release(key):
            raise ValueError('记录已更新，请刷新资源账本')
        return {'message': '已解除暂停，下次检查时重新判断'}
    if action == 'pending_add':
        return _pending_add(payload, context)
    if action in ('list_subs', 'list_subs_patch'):
        # 打开追更页也自愈注入（本体升级后不必等心跳）；失败不挡列表
        ensure_detail(context)
        if action == 'list_subs_patch' and payload.get('background') and _can_detach(context):
            patch = _bulk_patch(params, context)
            if patch is not None:
                return patch
        return _list_subs(params, context,
                          light=bool(payload.get('light'))
                          and action == 'list_subs')
    if action == 'toggle_sub':
        sid = payload.get('id')
        if not isinstance(sid, int) or sid <= 0:
            raise ValueError('订阅编号无效，请刷新页面。')
        enabled = bool(payload.get('enabled'))
        if enabled:
            # 手动恢复：清完结停止记录，继续追更
            stopped = _load_stopped(context)
            keys = [k for k in stopped if k[0] == sid]
            if keys:
                for k in keys:
                    stopped.pop(k, None)
                try:
                    _save_stopped(context, stopped)
                except Exception:
                    pass
        cur = _get_sub(params, sid)
        if not cur:
            raise ValueError('订阅不存在，请刷新页面。')
        # 暂停/继续只改 intended 状态，本体保持护栏停用+上限0
        after = _enforce_guard(
            [cur],
            lambda i, b: _page_req(
                params, '/api/media/subscriptions/%d' % i,
                method='PATCH', data=b),
            context, intended={sid: enabled})[0]
        _verified_snapshot_invalidate(context, sid)
        return {'id': sid, 'enabled': bool(after.get('enabled')),
                'message': '已继续追更' if enabled else '已暂停追更'}
    if action == 'edit_sub':
        result = _edit_sub(params, payload, context)
        if payload.get('changed') != ['source_order'] or 'source_order' not in payload:
            _verified_snapshot_invalidate(context, payload.get('id'))
        return result
    if action == 'add_sub':
        result = _add_sub(params, payload, context)
        sid = (result.get('result') or {}).get('id')
        if sid is not None:
            _verified_snapshot_invalidate(context, sid)
        return result
    if action == 'clear_records':
        sid = payload.get('id')
        if type(sid) is not int or sid <= 0:
            raise ValueError('订阅编号无效，请刷新页面。')
        lock = _acquire_run_lock(context)
        if lock is None:
            raise RuntimeError('后台检查正在运行，请等本轮结束再清除记录')
        if lock < 0:
            raise RuntimeError('无法锁定追更账本，请检查数据目录权限')
        try:
            cur = _get_sub(params, sid)
            if not cur:
                raise ValueError('订阅不存在，请刷新页面。')
            removed = _clear_sub_records(context, sid)
            _verified_snapshot_invalidate(context, sid)
        finally:
            os.close(lock)
        return {'id': sid, 'removed': removed,
                'message': '已清除《%s》的本地转存记录，待核对及未完成任务已保留'
                           % (cur.get('title') or '该剧')}
    if action == 'delete_sub':
        sid = payload.get('id')
        if not isinstance(sid, int) or sid <= 0:
            raise ValueError('订阅编号无效，请刷新页面。')
        # 取消订阅顺带清该 sid 全部账本防孤儿堆积；与检查轮
        # 互斥，防运行中轮次把刚清的账写回。幂等：订阅已
        # 不存在也清孤儿账，直接报已取消不报错。
        bulk_lock = _acquire_run_lock(context)
        if bulk_lock is None:
            raise RuntimeError('后台检查正在运行，请等本轮结束再取消订阅')
        try:
            current = _get_sub(params, sid)
            if current:
                if payload.get('finished_only'):
                    if bulk_lock < 0:
                        raise RuntimeError(
                            '后台检查尚未结束，请核对完结状态后再操作')
                    _check_finished_cancel(
                        params, context, current, payload)
                try:
                    _page_req(
                        params,
                        '/api/media/subscriptions/%d' % sid,
                        method='DELETE')
                except _HttpError as e:
                    if e.code != 404:
                        raise
                if _get_sub(params, sid):
                    raise RuntimeError(
                        '删除后仍能读到该订阅，请刷新确认。')
            _clear_sub_records(context, sid, cancelled=True)
            try:
                import json
                path = _guard_path(context)
                with _file_lock(path):
                    doc = _load_guard(context)
                    if doc['subs'].pop(str(sid), None) is not None:
                        atomic(path, json.dumps(
                            doc, ensure_ascii=False).encode(), 0o600)
            except Exception:
                pass
        finally:
            if bulk_lock is not None and bulk_lock >= 0:
                os.close(bulk_lock)
        _verified_snapshot_invalidate(context, sid)
        return {'id': sid, 'message': '已取消订阅'}
    if action == 'check_sub':
        sid = payload.get('id')
        if not isinstance(sid, int) or sid <= 0:
            raise ValueError('订阅编号无效，请刷新页面。')
        if not _plugin_enabled(params):
            return {'message': '追更总开关已关闭，未查未转'
                               '（到追更页「设置」打开总开关）'}
        cur = _get_sub(params, sid)
        if not cur:
            raise ValueError('订阅不存在，请刷新页面。')
        cur = _enforce_guard(
            [cur],
            lambda i, b: _page_req(
                params, '/api/media/subscriptions/%d' % i,
                method='PATCH', data=b),
            context)[0]
        if not cur.get('enabled'):
            return {'message': '这部已暂停追更，未查未转'
                               '（先点继续追更）'}
        # 已完结停止也放行单部检查：正式任务先只读核实库存，
        # 确认缺集撤销自动停止补集，真齐套才报已完结已停止。
        msg = _submit_manual(params, context, only_sub=sid,
                             title=cur.get('title') or '')
        return {'message': msg}
    if action == 'search_media':
        return _search_media(params, payload)
    if action == 'providers':
        return _providers(params)
    if action == 'edit_meta':
        return _edit_meta(params, payload, context)
    if action == 'get_settings':
        return _get_settings(params, context)
    if action == 'save_settings':
        return _save_settings(params, payload, context)
    if action == 'run_now':
        if not _plugin_enabled(params):
            return {'message': '追更总开关已关闭，未查未转'
                               '（到追更页「设置」打开总开关）'}
        msg = _submit_all(params, context)
        return {'message': msg}
    if action == 'history':
        return _history_page(params, context, payload)
    raise ValueError('未知页面动作：%s' % action)
