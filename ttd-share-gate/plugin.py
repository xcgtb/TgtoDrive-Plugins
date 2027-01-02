"""剧集按季集齐后生成分享 STRM。"""
__version__ = "0.3.52"
LOGIC_VERSION = __version__ + "-tmdb-status-first"  # 状态/next直连TMDB优先覆盖本体旧Returning，旧stay缓存自动重判
COMPATIBLE_JUDGMENTS = (LOGIC_VERSION, "0.3.48-fpfix", "0.3.47-fpfix", "0.3.46-merged-share", "0.3.43-merged-share", "0.3.42-perf", "0.3.41-redundant-cleanup")
import copy, fcntl, glob, hashlib, json, os, re, shutil, time, urllib.request, urllib.parse
from pathlib import Path
from datetime import datetime, timezone, timedelta

BASE = "http://127.0.0.1:12366"
VIDEO_EXTS = {"mp4","mkv","avi","mov","rmvb","wmv","ts","m2ts","flv","webm"}
SUB_EXTS = {"ass","srt","ssa","sub","vtt"}
# 无视频时可随空文件夹一起清理的附属扩展名；出现未知扩展名不动
AUX_EXTS = SUB_EXTS | {"nfo","jpg","jpeg","png","webp","gif","bmp","json","txt","xml","md","url","ico"}
ENDED = {"ended","canceled","cancelled"}
TZ = timezone(timedelta(hours=8))
TMDB_RE = re.compile(r"[{\[]tmdb-\d+[}\]]")
TMDB_ID_RE = re.compile(r"[{\[]tmdb-(\d+)[}\]]")
SEASON_RE = re.compile(r"^(season\s*\d+|s\d{1,2}|第\s*\d+\s*季|specials?|extras?)$", re.I)
MAX_DEPTH = 4            # 片目收集下钻深度上限（监控目录为0层）
JUDGE_PER_ROUND = 60     # 每轮最多新判定片目数
RELEASE_PER_ROUND = 20   # 每轮最多放行（移动/演练放行）片目数
ROUND_BUDGET_SECONDS = 360  # 单轮时间预算（插件超时600秒）：到点停本轮剩余判定/放行，下轮继续，防整轮被杀账本不落盘
PRE_JUDGE_BUDGET_SECONDS = 150  # 判定前阶段（确认清理/空壳）预算：超了先判定放行，剩余下轮，防判定饿死
SHELL_SWEEP_INTERVAL_SECONDS = 3600  # 空壳清理降频：每小时最多一次
TRANSIT_RETRIGGER_SECONDS = 900  # 中转扫描未清空时重新触发本体的最小间隔
MAX_VIDEOS = 1000        # 单片目视频数超过此值疑似分类层/合集，护栏跳过
CACHE_TTL = 24*3600      # 指纹未变且留监控的判定缓存有效期（秒）
OK_CACHE_TTL = 24*3600   # 已判可放行缓存有效期（秒），过期重新判定；未过期放行前也复核
STAY_COMPLETE_CACHE_TTL = 3600  # 已集齐却留监控（多为TMDB滞后）只缓存1小时
STAY_INCOMPLETE_CACHE_TTL = 3600  # 未集齐stay也只缓存1小时：新集落地靠quick_fp即时失效，TTL只作深层嵌套兜底，guard仍24小时

class List115Error(RuntimeError):
    """115 目录读取结果不可信（失败/格式异常/分页不完整）：本次未知，禁止移动删除。"""

class RelationError(RuntimeError):
    """监控目录与中转目录相同或互为祖先：拒绝本轮。"""

def now_str():
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")

class Ctx:
    def __init__(self, params, context):
        self.p = params or {}
        self.data_dir = Path(context["data_dir"]); self.data_dir.mkdir(parents=True, exist_ok=True)
        self.token = (self.p.get("token") or "").strip()
        self.cookie = None
    def api(self, method, path, body=None, timeout=60):
        req = urllib.request.Request(BASE+path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type":"application/json","Authorization":"Bearer "+self.token})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    def get_cookie(self):
        if not self.cookie:
            r = self.api("POST","/api/115/openapi-cookie",{})
            self.cookie = r.get("cookie") or ""
            if not self.cookie: raise RuntimeError("115 Cookie 不可用，请检查 TgtoDrive 的115登录状态")
        return self.cookie
    def api115(self, method, url, data=None, timeout=60):
        req = urllib.request.Request(url, method=method,
            data=urllib.parse.urlencode(data, doseq=True).encode() if data else None,
            headers={"Cookie":self.get_cookie(),"User-Agent":"Mozilla/5.0","Referer":"https://115.com/"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    def list115(self, cid, *, probe=None):
        """列目录并验证可信：成功标志、列表类型、每项 ID、分页完整性。
        任一不满足抛 List115Error（未知），绝不当空目录。"""
        out, offset, seen = [], 0, set()
        for _page in range(10000):
            url = "https://webapi.115.com/files?aid=1&cid=%s&offset=%d&limit=1000&show_dir=1&format=json" % (cid, offset)
            if probe is None:
                r = self.api115("GET", url)
            else:
                r = self.api115("GET", url, timeout=probe.take())
            if not isinstance(r, dict):
                raise List115Error("115列目录响应不是对象（cid尾号%s）" % str(cid)[-4:])
            state = r.get("state")
            if state not in (True, 1, "true", "1"):
                raise List115Error("115列目录失败（cid尾号%s）：%s" % (
                    str(cid)[-4:], r.get("error") or r.get("message") or "state=%r" % (state,)))
            data = r.get("data")
            if not isinstance(data, list):
                raise List115Error("115列目录 data 不是列表（cid尾号%s）" % str(cid)[-4:])
            for it in data:
                if not isinstance(it, dict) or not (it.get("fid") or it.get("cid")):
                    raise List115Error("115列目录含无ID项目（cid尾号%s）" % str(cid)[-4:])
                iid = str(it.get("fid") or it.get("cid"))
                if iid in seen:
                    raise List115Error("115列目录分页重复项目（cid尾号%s）" % str(cid)[-4:])
                seen.add(iid)
            out += data
            count = r.get("count")
            if count is not None:
                try:
                    count = int(count)
                except (TypeError, ValueError):
                    raise List115Error("115列目录 count 不可信（cid尾号%s）" % str(cid)[-4:])
                if count < 0 or len(out) > count:
                    raise List115Error("115列目录条数与 count 不符（cid尾号%s）" % str(cid)[-4:])
                if len(out) >= count:
                    return out
                if len(data) < 1000:
                    raise List115Error("115列目录分页不完整：已得%d/%d（cid尾号%s）" % (
                        len(out), count, str(cid)[-4:]))
            elif len(data) < 1000:
                return out
            offset += len(data)
        raise List115Error("115列目录分页过多（cid尾号%s）" % str(cid)[-4:])
    def walk(self, cid, prefix=""):
        files = []
        for it in self.list115(cid):
            name = it.get("n") or ""
            is_dir = not it.get("fid")  # 文件夹只有cid，文件有fid
            fid = str(it.get("fid") or it.get("cid") or "")
            mtime = it.get("t") or it.get("te") or it.get("tu") or it.get("tp") or ""
            if is_dir:
                files.append({"fid":fid,"name":name,"size":it.get("s"),"path":prefix+name,
                              "mtime":mtime,"is_dir":True,"parent_id":str(cid)})
                files += self.walk(fid, prefix+name+"/")
            else:
                # 115 files 列表项带 sha 字段（文件 SHA1），保留供画质洗版判重复
                files.append({"fid":fid,"name":name,"size":it.get("s"),"path":prefix+name,
                              "sha":it.get("sha") or it.get("sha1") or "",
                              "mtime":mtime,"is_dir":False,"parent_id":str(cid)})
        return files

def target_folder(params):
    v = (params.get("target_folder_id") or "").strip()
    if v: return v, "插件设置"
    for p in ("/app/db/user.env","/vol1/1000/TgtoDrive/db/user.env"):
        try:
            for line in Path(p).read_text(encoding="utf-8",errors="ignore").splitlines():
                if line.startswith("ENV_115_SHARE_STRM_SELF_TRANSFER_FOLDER_ID="):
                    v = line.split("=",1)[1].strip().strip('"')
                    if v: return v, "本体自建分享设置"
        except Exception:
            pass
    return "", ""

def resolve_staging(ctx, raw, led):
    """监控目录可填路径名（如 影视媒体库/剧集/日韩剧集）或纯数字ID。
    路径名从115根逐层按名匹配；同名歧义/找不到报错列候选，不猜。解析结果缓存账本，
    接口临时失败时用缓存兜底。返回 (folder_id, 说明)。"""
    raw=(raw or "").strip().strip("/")
    if not raw:
        raise RuntimeError("请填监控目录（路径如 影视媒体库/剧集/日韩剧集，或 ID）并保存。")
    if raw.isdigit():
        return raw, "监控目录ID尾号%s" % raw[-4:]
    parts=[x.strip() for x in re.split(r"[/\\]", raw) if x.strip()]
    if not parts:
        raise RuntimeError("监控目录路径为空，请填如 影视媒体库/剧集/日韩剧集。")
    path="/".join(parts)
    cache=led.setdefault("staging_path_cache",{})
    try:
        parent="0"
        for i,part in enumerate(parts):
            r=ctx.api("GET","/api/directory-selector/list?provider=115&parent_id=%s" % parent)
            items=r.get("items") or []
            hits=[it for it in items if (it.get("name") or "")==part]
            if not hits:
                names="、".join(it.get("name") or "?" for it in items) or "（空）"
                raise RuntimeError("监控目录找不到「%s」（在「%s」下，该层有：%s），请核对路径。" % (
                    part, "/".join(parts[:i]) or "根目录", names))
            if len(hits)>1:
                cands="；".join("%s（ID尾号%s）" % (h.get("name"), str(h.get("id"))[-4:]) for h in hits)
                raise RuntimeError("监控目录「%s」在「%s」下有%d个同名（%s），请改填 ID。" % (
                    part, "/".join(parts[:i]) or "根目录", len(hits), cands))
            parent=str(hits[0].get("id") or "")
            if not parent:
                raise RuntimeError("监控目录「%s」解析无ID，下一轮重试。" % part)
    except RuntimeError:
        raise
    except Exception as e:
        if cache.get(path):
            return cache[path], "监控目录「%s」解析失败，用缓存尾号%s（%s）" % (path, cache[path][-4:], e)
        raise RuntimeError("监控目录路径解析失败：%s，下一轮重试。" % e)
    cache[path]=parent
    return parent, "监控目录「%s」解析ID尾号%s" % (path, parent[-4:])

def ep_of(name):
    """返回 (季号或None, 集号) 或 None。无季号标记（第x集/EPx）季号为 None，不默认第1季。"""
    m = re.search(r"[Ss](\d{1,2})[Ee](\d{1,3})", name)
    if m: return int(m.group(1)), int(m.group(2))
    m = re.search(r"第\s*(\d{1,3})\s*集", name)
    if m: return None, int(m.group(1))
    m = re.search(r"\b[Ee][Pp]?(\d{1,3})\b", name)
    if m: return None, int(m.group(1))
    return None

def season_of_path(path):
    """从相对路径的目录段认季号（Season 2/S02/第2季/Specials），认不出返回 None。
    正斜杠与反斜杠都认（Windows 路径兼容）。"""
    parts = [p for p in re.split(r"[/\\]", path or "") if p][:-1]
    for part in reversed(parts):
        p = part.strip()
        m = re.match(r"(?i)season\s*(\d{1,2})$", p) or re.match(r"(?i)s(\d{1,2})$", p) \
            or re.match(r"第\s*(\d{1,2})\s*季$", p)
        if m: return int(m.group(1))
        if re.match(r"(?i)specials?$", p): return 0
    return None

def eps_set_of(name):
    """多集标记完整集合（第三/四/五轮复查）：逐段消费文件名里全部季集
    标记并合并，如 S01E01E02 / S01E01-E02 / S01E01-02 / S01E01-S01E02 /
    S01E01-E02.S01E03 / E01-E02.E03 / 第1-2集第3集。单集返回单元素
    集合，无集号返回 None；范围异常（倒置/跨度>60/跨季区间）、带季号
    与无季号标记混排、或消费后仍残留任何季集标记（不只一种格式）一律
    返回 "invalid" 待复核，不丢弃尾部标记、不缩成第一集。区间终点
    数字须有边界：-10bit/-4K/-1080p 等画质后缀不是范围终点。"""
    name = name or ""
    eps = set()
    kinds = set()  # "season" 带季号 / "unknown" 无季号，混排待复核
    spans = []

    def add_range(season, a, b):
        if b < a or b - a > 60:
            return False
        eps.update((season, n) for n in range(a, b + 1))
        return True

    # 带季号标记段：S01E01 后可跟区间（-S01E02/-E02/-02）或连写集号
    for m in re.finditer(r"[Ss](\d{1,2})[Ee](\d{1,3})", name):
        if any(a <= m.start() < b for a, b in spans):
            continue  # 已被前一段区间消费（如 S01E01-S01E02 的终点）
        season, first = int(m.group(1)), int(m.group(2))
        rest = name[m.end():]
        tail = re.match(r"\s*[-~～]\s*[Ss](\d{1,2})[Ee](\d{1,3})"
                        r"(?![0-9A-Za-z])", rest)
        if tail:
            if int(tail.group(1)) != season or \
                    not add_range(season, first, int(tail.group(2))):
                return "invalid"
            spans.append((m.start(), m.end() + tail.end()))
        else:
            tail = re.match(r"\s*[-~～]\s*[Ee](\d{1,3})(?![0-9A-Za-z])",
                            rest) or re.match(
                                r"\s*[-~～]\s*(\d{1,3})(?![0-9A-Za-z])", rest)
            if tail:
                if not add_range(season, first, int(tail.group(1))):
                    return "invalid"
                spans.append((m.start(), m.end() + tail.end()))
            else:
                tail = re.match(r"((?:[Ee]\d{1,3})+)(?![0-9A-Za-z])", rest)
                eps.add((season, first))
                if tail:
                    eps.update((season, int(x)) for x in
                               re.findall(r"[Ee](\d{1,3})", tail.group(1)))
                    spans.append((m.start(), m.end() + tail.end()))
                else:
                    spans.append((m.start(), m.end()))
        kinds.add("season")
    # 无季号标记段：第a-b集/第a集、E/EP 连写与区间（跳过已消费区间）
    def _free(pos):
        return not any(a <= pos < b for a, b in spans)

    for m in re.finditer(r"第\s*(\d{1,3})\s*[-~～]\s*(\d{1,3})\s*集", name):
        if not _free(m.start()):
            continue
        if not add_range(None, int(m.group(1)), int(m.group(2))):
            return "invalid"
        spans.append((m.start(), m.end()))
        kinds.add("unknown")
    for m in re.finditer(r"第\s*(\d{1,3})\s*集", name):
        if not _free(m.start()):
            continue
        eps.add((None, int(m.group(1))))
        spans.append((m.start(), m.end()))
        kinds.add("unknown")
    for m in re.finditer(r"\b[Ee][Pp]?(\d{1,3})", name):
        if not _free(m.start()):
            continue
        first = int(m.group(1))
        rest = name[m.end():]
        tail = re.match(r"\s*[-~～]\s*[Ee][Pp]?(\d{1,3})\b", rest)
        if tail:
            if not add_range(None, first, int(tail.group(1))):
                return "invalid"
            spans.append((m.start(), m.end() + tail.end()))
        else:
            tail = re.match(r"((?:[Ee][Pp]?\d{1,3})+)\b", rest)
            eps.add((None, first))
            if tail:
                eps.update((None, int(x)) for x in
                           re.findall(r"[Ee][Pp]?(\d{1,3})", tail.group(1)))
                spans.append((m.start(), m.end() + tail.end()))
            else:
                spans.append((m.start(), m.end()))
        kinds.add("unknown")
    if not eps:
        return None
    if len(kinds) > 1:
        # S01E01.第1集 同集双标记是常见命名：无季号集号与带季号集号
        # 完全重合时合并；无季号集号不在带季号集合内（如 S01E01.第2集）
        # 季号归属不明，待复核不丢弃。
        known_nums = {e for s, e in eps if s is not None}
        unknown_nums = {e for s, e in eps if s is None}
        if not unknown_nums <= known_nums:
            return "invalid"
        eps = {(s, e) for s, e in eps if s is not None}
    if len({s for s, _ in eps if s is not None}) > 1:
        return "invalid"  # 跨季多标记无法完整归属，待复核
    # 通用残留检查：挖掉已消费标记段后，剩余文本不得再含任何季集标记
    residual = []
    pos = 0
    for a, b in sorted(spans):
        residual.append(name[pos:a])
        pos = max(pos, b)
    residual.append(name[pos:])
    residual = " ".join(residual)
    if re.search(r"[Ss]\d{1,2}[Ee]\d{1,3}|第\s*\d{1,3}\s*集|"
                 r"\b[Ee][Pp]?\d{1,3}\b", residual):
        return "invalid"
    return eps

def _parse_main_file(name, rel_path, kind="main"):
    """主文件完整解析（第三轮复查）：保留相对路径、规范化片名、
    完整季集集合，供清理前逐个对应确认。返回 dict：
    cat=ep/ep_unknown/movie/extra/invalid，eps={(季,集)}，
    unknown={集号}（无季号），prefix=规范化作品名（通用名为空），
    rel=相对路径，reason=invalid 原因。"""
    out = {"cat": "movie", "eps": set(), "unknown": set(),
           "prefix": _prefix_of(name), "rel": rel_path or name or "",
           "name": name or "", "reason": ""}
    if kind == "extra":
        out["cat"] = "extra"
        return out
    eps = eps_set_of(name)
    dir_season = season_of_path(rel_path)
    if eps == "invalid":
        out["cat"] = "invalid"
        out["reason"] = "主文件「%s」多集范围异常，待复核不自动清理" % name
        return out
    if eps:
        seasons = {s for s, _ in eps if s is not None}
        if len(seasons) > 1:
            out["cat"] = "invalid"
            out["reason"] = "主文件「%s」含多个季号，无法归属" % name
            return out
        season = seasons.pop() if seasons else None
        if season is not None and dir_season is not None and season != dir_season:
            out["cat"] = "invalid"
            out["reason"] = ("主文件「%s」文件名季号S%02d与所在季目录S%02d冲突，无法归属"
                             % (name, season, dir_season))
            return out
        if season is None:
            season = dir_season
        if season is None:
            out["cat"] = "ep_unknown"
            out["unknown"] = {n for _, n in eps}
            return out
        out["cat"] = "ep"
        out["eps"] = {(season, n) for _, n in eps}
        return out
    if dir_season is not None:
        stem = re.sub(r"\.[^.]+$", "", name or "").strip()
        if re.fullmatch(r"\d{1,3}", stem) and int(stem) >= 1:
            out["cat"] = "ep"
            out["eps"] = {(dir_season, int(stem))}
            out["prefix"] = ""
            return out
        if kind != "special":
            out["cat"] = "invalid"
            out["reason"] = ("季目录S%02d内主文件「%s」无法识别集号，不按电影计数"
                             % (dir_season, name))
            return out
    return out

def _parse_main_strm(name, rel_path, kind="main"):
    """兼容旧调用：返回 (类别, 值, 原因)，值取完整集合首集。
    清理确认走 _parse_main_file 逐个对应，不只看首集。"""
    f = _parse_main_file(name, rel_path, kind)
    if f["cat"] == "ep":
        return "ep", sorted(f["eps"])[0], ""
    if f["cat"] == "ep_unknown":
        return "ep_unknown", sorted(f["unknown"])[0], ""
    if f["cat"] == "invalid":
        return "invalid", None, f["reason"]
    return f["cat"], None, ""

def video_eps(videos):
    """视频清单 -> [(季号或None, 集号)]，与清理共用完整季集解析
    （第四轮复查 D）：合集文件记全部集号，账本 eps 不只记首集；
    文件名无季号时用所在季目录补；范围异常不计集号（完整性判定
    会因缺集留监控，不误放行）。"""
    out = []
    for v in videos:
        eps = eps_set_of(v.get("name") or "")
        if not eps or eps == "invalid":
            continue
        dir_season = season_of_path(v.get("path") or "")
        for season, num in sorted(eps):
            out.append((season if season is not None else dir_season, num))
    return out

# R4 预告/花絮/特别篇明确规则：这些不算主视频、不计集齐；
# 归属只认同目录主视频作品名（或通用名/随片目位置），作品名冲突留复核。
EXTRA_DIR_RE = re.compile(
    r"^(trailers?|teasers?|featurettes?|extras?|behind[ ._-]*the[ ._-]*scenes|"
    r"deleted[ ._-]*scenes|预告|预告片|花絮|特辑|幕后|幕后花絮|删减片段)$", re.I)
EXTRA_NAME_RE = re.compile(
    r"(?i)(?<![a-z])(trailer|teaser|featurette)(?![a-z])|预告片?|花絮|特辑|幕后花絮|删减片段")
SPECIAL_NAME_RE = re.compile(
    r"(?i)(?<![a-z])(ova|oad)(?![a-z])|剧场版|特别篇|番外篇?|特典映像?")
_GENERIC_TOKENS = {
    "movie", "video", "film", "main", "index", "episode", "ep", "part", "cd",
    "disc", "disk", "season", "complete", "trailer", "teaser", "featurette",
    "ova", "oad", "web", "dl", "webdl", "bluray", "bdrip", "hdrip", "dvdrip",
    "hdtv", "remux", "proper", "repack", "x264", "x265", "h264", "h265",
    "hevc", "avc", "aac", "dts", "truehd", "atmos", "预告", "预告片", "花絮",
    "特辑", "幕后", "剧场版", "特别篇", "番外", "番外篇", "特典",
}

def _prefix_of(name):
    """作品名归一化：集号/预告等标记前部分，去年份/画质/来源/通用词。
    认不出（纯集号、Movie.mkv、S01E01.mkv）返回空串=通用名，靠位置归属。"""
    base = re.sub(r"\.[^.]+$", "", name or "")
    base = TMDB_ID_RE.sub(" ", base)
    cut = re.split(r"[Ss]\d{1,2}[Ee]\d{1,3}|第\s*\d+\s*集|\b[Ee][Pp]?\d{1,3}\b", base)[0]
    cut = re.sub(r"(?i)第\s*\d+\s*季|season\s*\d+", " ", cut)
    cut = EXTRA_NAME_RE.split(cut)[0]
    cut = SPECIAL_NAME_RE.split(cut)[0]
    raw = [t for t in re.split(r"[^0-9a-z\u4e00-\u9fff]+", cut.lower())
           if t and t not in _GENERIC_TOKENS
           and not re.fullmatch(r"(2160|1080|720|480|360)p|4k|8k|s\d{1,2}", t)
           and not re.fullmatch(r"(cd|part|disc|disk)\d+", t)]
    # 年份只在还有其他作品名时才去掉（《2046》这类纯年份片名保留）
    has_title = any(not re.fullmatch(r"(19|20)\d{2}", t) for t in raw)
    tokens = []
    for tok in raw:
        if has_title and re.fullmatch(r"(19|20)\d{2}", tok):
            continue
        tok = re.sub(r"(2160|1080|720|480)p$", "", tok)
        stripped = re.sub(r"(19|20)\d{2}$", "", tok)
        if stripped:
            tok = stripped
        if tok and tok not in _GENERIC_TOKENS:
            tokens.append(tok)
    return "".join(tokens)

def _work_prefix(name):
    return _prefix_of(name)

def _video_kind(v):
    """主视频/特别篇/预告花絮分类（R4 明确规则，见 EXTRA/SPECIAL 正则）。"""
    path = v.get("path") or v.get("name") or ""
    dirs = [p for p in re.split(r"[/\\]", path) if p][:-1]
    name = v.get("name") or ""
    if any(EXTRA_DIR_RE.match(d.strip()) for d in dirs) or EXTRA_NAME_RE.search(name):
        return "extra"
    ep = ep_of(name)
    if (ep and ep[0] == 0) or any(re.match(r"(?i)specials?$", d.strip()) for d in dirs) \
            or SPECIAL_NAME_RE.search(name):
        return "special"
    return "main"

def _attribution(videos, top_name):
    """R4 每个主视频验归属。返回 (冲突说明或空串, 主视频, 特别篇, 预告花絮, 视频内tmdb编号集)。
    规则：①视频路径/文件名 tmdb 编号与片目编号冲突、或多个编号混放→留复核；
    ②主视频作品名（去年份画质）不一致→疑似混片留复核（中英文名无法字面核对，
    以同目录主视频彼此一致为准，通用名靠位置归属）；③已有带集号主视频时，
    无集号主视频无法归属→留复核（预告/花絮/特别篇按标记豁免，见 _video_kind）；
    ④文件名季号与所在季目录冲突→留复核；⑤预告/花絮/特别篇作品名与主视频
    不一致→留复核，主视频为通用名时随片目位置归属；⑥只有预告/花絮/特别篇
    无主视频→不放行。整目录移动不能只看抽出的集号集合。"""
    top_m = TMDB_ID_RE.search(top_name or "")
    top_tag = top_m.group(1) if top_m else ""
    video_tags = set()
    for v in videos:
        for seg in re.split(r"[/\\]", v.get("path") or v.get("name") or ""):
            video_tags.update(TMDB_ID_RE.findall(seg))
    if top_tag and video_tags - {top_tag}:
        return ("目录内视频含其他tmdb编号（%s），与片目编号%s冲突，疑似混片留监控待复核"
                % ("、".join(sorted(video_tags - {top_tag})[:5]), top_tag),
                [], [], [], video_tags)
    if len(video_tags) > 1:
        return ("目录内视频含多个tmdb编号（%s），疑似混合目录，留监控待复核"
                % "、".join(sorted(video_tags)[:5]), [], [], [], video_tags)
    main = [v for v in videos if _video_kind(v) == "main"]
    specials = [v for v in videos if _video_kind(v) == "special"]
    extras = [v for v in videos if _video_kind(v) == "extra"]
    # 第五轮复查 D：解析失败（跨季区间/标记残留等）传到目录级判定，
    # 整目录拦截零移动零触发，完整性检查开/关都走本归属护栏；
    # 不再跳过异常文件只看其余集齐部分。
    for v in videos:
        if eps_set_of(v.get("name") or "") == "invalid":
            return ("目录内视频「%s」季集标记异常（跨季区间或标记残留"
                    "无法完整解析），整目录留监控待复核，不移动不触发"
                    % (v.get("name") or "?"),
                    main, specials, extras, video_tags)
    if not main:
        what = "特别篇" if specials and not extras else "预告/花絮/特别篇"
        return ("只有%s、没有主视频，不放行留监控待复核" % what,
                main, specials, extras, video_tags)
    for v in main + specials:
        dir_season = season_of_path(v.get("path") or "")
        if dir_season is None:
            continue
        file_eps = eps_set_of(v.get("name") or "")
        file_seasons = {s for s, _ in file_eps or ()
                        if s is not None} if file_eps != "invalid" else set()
        bad = sorted(s for s in file_seasons if s != dir_season)
        if bad:
            return ("视频「%s」文件名季号S%02d与所在季目录S%02d冲突，无法归属留监控待复核"
                    % (v.get("name"), bad[0], dir_season),
                    main, specials, extras, video_tags)
    ep_main = [v for v in main if ep_of(v.get("name") or "")]
    noep_main = [v for v in main if not ep_of(v.get("name") or "")]
    if ep_main and noep_main:
        return ("目录内有无集号主视频（%s），无法归属到本剧集号，疑似混入其他作品，留监控待复核"
                % "、".join(v.get("name") or "?" for v in noep_main[:3]),
                main, specials, extras, video_tags)
    main_prefixes = {_prefix_of(v.get("name") or "") for v in main}
    main_prefixes.discard("")
    if len(main_prefixes) > 1:
        return ("目录内主视频作品名不一致（%s），疑似混合目录，留监控待复核"
                % "、".join(sorted(main_prefixes)[:5]),
                main, specials, extras, video_tags)
    folder_prefix = _prefix_of(TMDB_ID_RE.sub("", top_name or ""))
    for v in specials + extras:
        p = _prefix_of(v.get("name") or "")
        if p and main_prefixes and p not in main_prefixes and p != folder_prefix:
            return ("%s「%s」作品名与主视频不一致，无法归属留监控待复核"
                    % ("特别篇" if v in specials else "预告/花絮", v.get("name")),
                    main, specials, extras, video_tags)
    return "", main, specials, extras, video_tags

def _empty_ledger():
    return {"records":[],"released":{},"last_check":0,"last_trigger":0,
            "no_video_state":{},"cleaned_local":{},"cleaned_115":{},
            "judge_cache":{},"pending_moves":{},"pending_deletes":{},"own_share_codes":{},
            "skipped_complete":{}}

def _parse_ledger(text):
    """解析并校验账本结构；不合法抛 ValueError。缺失字段补默认（旧账本兼容）。"""
    led = json.loads(text)
    if not isinstance(led, dict):
        raise ValueError("账本不是对象")
    for k in ("released","no_video_state","cleaned_local","cleaned_115",
              "judge_cache","pending_moves","pending_deletes"):
        if k in led and not isinstance(led[k], dict):
            raise ValueError("账本字段 %s 不是对象" % k)
    if "records" in led and not isinstance(led["records"], list):
        raise ValueError("账本字段 records 不是列表")
    base = _empty_ledger(); base.update(led)
    return base

def load_ledger(ctx):
    """读账本。文件不存在=新账本；损坏先试上一版备份 ledger.json.bak，
    备份也坏则带 _corrupt 标记返回（调用方停本轮，绝不覆盖损坏文件）。"""
    f = ctx.data_dir/"ledger.json"
    if not f.exists():
        return _empty_ledger()
    try:
        return _parse_ledger(f.read_text(encoding="utf-8"))
    except Exception as e:
        bak = ctx.data_dir/"ledger.json.bak"
        try:
            led = _parse_ledger(bak.read_text(encoding="utf-8"))
            led["_recovered_from_backup"] = str(e)
            return led
        except Exception:
            led = _empty_ledger()
            led["_corrupt"] = str(e)
            return led

def save_ledger(ctx, led):
    """原子写账本：临时文件写满+fsync 后 os.replace；替换前把当前可解析的
    主账本轮转为 ledger.json.bak（主账本已损坏时不覆盖好备份）。"""
    led = dict(led)
    led.pop("_corrupt", None); led.pop("_recovered_from_backup", None)
    led["records"] = led.get("records",[])[-1000:]
    data = json.dumps(led, ensure_ascii=False, indent=1)
    f = ctx.data_dir/"ledger.json"
    tmp = ctx.data_dir/("ledger.json.tmp.%s" % os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(data); fh.flush(); os.fsync(fh.fileno())
    try:
        if f.exists():
            _parse_ledger(f.read_text(encoding="utf-8"))  # 只备份可解析的旧账本
            bak_tmp = ctx.data_dir/("ledger.json.bak.tmp.%s" % os.getpid())
            bak_tmp.write_bytes(f.read_bytes())
            os.replace(bak_tmp, ctx.data_dir/"ledger.json.bak")
    except Exception:
        pass  # 备份失败不挡主账本原子替换
    os.replace(tmp, f)
    try:
        dfd = os.open(ctx.data_dir, os.O_RDONLY)
        try: os.fsync(dfd)
        finally: os.close(dfd)
    except Exception:
        pass

class _LedgerLock:
    """整轮运行互斥锁（非阻塞）：定时与手动撞车时后到的一轮直接跳过，
    避免两轮同时移动/删除、账本读改写互相覆盖。"""
    def __init__(self, ctx):
        self.path = ctx.data_dir/"ledger.lock"
        self.fd = None
    def acquire(self):
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            os.close(self.fd); self.fd = None
            return False
    def release(self):
        if self.fd is not None:
            try: fcntl.flock(self.fd, fcntl.LOCK_UN)
            except Exception: pass
            os.close(self.fd); self.fd = None

def _path_type_hint(path):
    """从片目所在目录判类型：电影目录只查 movie、剧集目录只查 tv，不双查。
    取离片目最近的分类层；认不出返回空（双查兜底）。纪录片/动画等
    电影剧集都可能有的分类不猜。"""
    segs = [s.strip() for s in re.split(r"[/\\]", path or "") if s.strip()]
    for seg in reversed(segs[:-1]):
        low = seg.lower()
        if low in ("movie", "movies", "film", "films") or seg.endswith("电影"):
            return "movie"
        if low in ("tv", "television") or seg in ("动漫", "综艺", "短剧", "儿童节目") \
                or seg.endswith(("剧集", "电视剧", "综艺")) \
                or (seg.endswith("剧") and len(seg) <= 4):
            return "tv"
    return ""

def judge(ctx, top_name, videos, is_root=False, path_hint=""):
    """返回 (放行bool, 说明, 识别信息)。仅明确电影直接放行；
    剧集按季核对期望集号集合，季号不明/元数据不足/混合目录留监控待复核。"""
    if not videos:
        return False, "没有视频文件，等待", {}
    # R4：带 tmdb 编号的子目录同样逐个主视频验归属，不再跳过作品名检查；
    # 预告/花絮/特别篇不计集号，归属冲突同样留复核。
    conflict, main_videos, specials, _extras, video_tags = _attribution(videos, top_name)
    if conflict:
        return False, conflict, {}
    sample = main_videos[0]["name"]
    eps = video_eps(main_videos + specials)
    has_season_eps = any(s is not None and s > 0 for s, _ in eps)
    m = TMDB_ID_RE.search(top_name or "")
    # 文件夹名带 tmdb 编号优先：按编号查详情判电影/剧集，不依赖文件名识别
    # （文件名带间隔号等特殊字符时本体识别会失败，如《熊出没·重返地球》）
    if m:
        tmdb_id = m.group(1)
        folder_title = TMDB_ID_RE.sub("", top_name).strip()
        found, errors = {}, []
        # 目录/类型明确只查对应 TMDB，不双查：季集标记→tv，电影目录→movie，
        # 剧集目录→tv；都不明确才双查（同编号两边都有时留复核）。
        hint = _path_type_hint(path_hint or top_name)
        if has_season_eps or hint == "tv":
            kinds = ("tv",)
        elif hint == "movie":
            kinds = ("movie",)
        else:
            kinds = ("tv", "movie")
        for k in kinds:
            try:
                data = ctx.api("GET","/api/media/details/tmdb/%s/%s" % (k, tmdb_id)).get("data") or {}
            except Exception as e:
                # 404 是该类型下确无此编号（如电影编号查 tv），不是临时失败：
                # 不能拿它挡另一类型已查到的放行（如沙丘2 movie 有、tv 404）。
                # 本体把上游 TMDB 404 包成 502 TMDB_REQUEST_FAILED，错误体里
                # 带「404 Client Error: Not Found」；只判存在、不记录错误体
                # （里面含本体 TMDB Key）。
                if getattr(e, "code", None) == 404 or "404" in str(e):
                    continue
                try:
                    body = e.read().decode("utf-8", "ignore") if hasattr(e, "read") else ""
                except Exception:
                    body = ""
                if "404 Client Error" in body or "Not Found for url" in body:
                    continue
                errors.append(e); continue
            if data.get("title") or data.get("name"):
                found[k] = data
        if has_season_eps or hint == "tv":
            if "tv" in found:
                d = found["tv"]
                return _judge_tv(d.get("title") or d.get("name") or folder_title, tmdb_id, d, eps)
            if errors:
                return False, "TMDB详情失败，下一轮重试：%s" % errors[0], {"title":folder_title}
            return False, "文件夹tmdb编号查不到剧集详情，留监控待复核", {"title":folder_title}
        if hint == "movie" and "movie" not in found and not errors:
            return False, "目录为电影但文件夹tmdb编号查不到电影详情，留监控待复核", {"title":folder_title}
        if len(found) > 1:
            return False, "文件夹tmdb编号同编号电影/剧集都存在且无季集标记，类型不明留监控待复核", {"title":folder_title}
        if errors and not found:
            return False, "TMDB详情失败，下一轮重试：%s" % errors[0], {"title":folder_title}
        if "movie" in found:
            if eps:
                return False, "有集号标记但tmdb编号只查到电影，类型冲突留监控待复核", {"title":folder_title}
            if errors:
                return False, "TMDB详情失败，下一轮重试：%s" % errors[0], {"title":folder_title}
            d = found["movie"]
            title = d.get("title") or d.get("name") or folder_title
            return True, "电影《%s》直接放行（文件夹tmdb编号）" % title, {"title":title,"tmdb_id":tmdb_id,"type":"电影","eps":[]}
        if "tv" in found:
            d = found["tv"]
            return _judge_tv(d.get("title") or d.get("name") or folder_title, tmdb_id, d, eps)
        # 编号查不到详情：落回文件名识别，不直接判死
    try:
        rec = ctx.api("POST","/api/ai-media-parser/recognize",
                      {"filename":sample,"parent_name":top_name})
    except Exception as e:
        return False, "识别接口失败，下一轮重试：%s" % e, {}
    if not rec.get("recognized"):
        if rec.get("upstream_failure"):
            return False, "识别上游失败，下一轮重试", {}
        return False, "未识别，留监控（改标准命名后自动再判）", {}
    tmdb_id, mtype = str(rec.get("tmdb_id") or ""), (rec.get("media_type") or "").upper()
    title = rec.get("standard_title") or top_name
    if tmdb_id and video_tags and video_tags != {tmdb_id}:
        return False, "视频内tmdb编号（%s）与识别结果%s冲突，疑似混片留监控待复核" % (
            "、".join(sorted(video_tags)[:5]), tmdb_id), {"title": title}
    if mtype == "MOVIE":
        if eps:
            return False, "识别为电影但文件带集号标记，类型冲突留监控待复核", {"title":title}
        return True, "电影《%s》直接放行" % title, {"title":title,"tmdb_id":tmdb_id,"type":"电影","eps":[]}
    if mtype != "TV":
        return False, "识别类型不明（%s），留监控待复核" % (mtype or "空"), {"title":title}
    if not tmdb_id:
        return False, "识别为剧集但无tmdb编号，留监控待复核", {"title":title}
    try:
        d = ctx.api("GET","/api/media/details/tmdb/tv/%s" % tmdb_id).get("data") or {}
    except Exception as e:
        return False, "TMDB详情失败，下一轮重试：%s" % e, {"title":title}
    if not (d.get("title") or d.get("name")):
        return False, "TMDB剧集详情为空，留监控待复核", {"title":title}
    return _judge_tv(title, tmdb_id, d, eps)

def _positive_count(value):
    try:
        count = int(str(value))
        return count if count > 0 else 0
    except (TypeError, ValueError):
        return 0


def _season_counts(rows):
    counts = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            counts[int(row.get("season_number"))] = _positive_count(row.get("episode_count"))
        except (TypeError, ValueError):
            continue
    return counts


_TMDB_CACHE = {}
def tmdb_tv_seasons(tmdb_id):
    """本体详情接口不给季数据：读本体 user.env 已配的 TMDB Key 直连 TMDB 拿每季集数/下一集。
    Key 只从本体配置读、不写进插件包。返回 dict 或 None（拿不到不猜，退回旧判定）。"""
    if not tmdb_id:
        return None
    if tmdb_id in _TMDB_CACHE:
        return _TMDB_CACHE[tmdb_id]
    key = _env_value("ENV_TMDB_API_KEY")
    if not key:
        return None
    base = (_env_value("ENV_TMDB_API_BASE_URL") or "https://api.themoviedb.org/3").rstrip("/")
    url = "%s/tv/%s?api_key=%s&language=zh-CN" % (base, tmdb_id, urllib.parse.quote(key))
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
    except Exception:
        return None
    if not isinstance(d, dict) or d.get("success") is False or not isinstance(d.get("status") or "", str):
        return None
    if d.get("id") is not None and str(d["id"]) != str(tmdb_id):
        return None
    out = {"seasons": _season_counts(d.get("seasons")),
           "last_episode_to_air": d.get("last_episode_to_air"),
           "status": d.get("status") or "", "number_of_episodes": d.get("number_of_episodes"),
           "number_of_seasons": d.get("number_of_seasons")}
    # 缺字段不等同于明确返回 null，前者必须保留本体已有的下一集。
    if "next_episode_to_air" in d:
        out["next_episode_to_air"] = d["next_episode_to_air"]
    if not (out["seasons"] or out["status"]):
        return None
    _TMDB_CACHE[tmdb_id] = out
    return out

_TMDB_SEASON_CACHE = {}
def tmdb_season_final_episode(tmdb_id, season):
    """直连 TMDB 季集表取该季末集 {season,episode,air_date}；拿不到返回 None。
    Key 读本体 user.env，不写进插件包；错误体可能含 Key，绝不外带。"""
    if not tmdb_id or not season:
        return None
    cache_key = (str(tmdb_id), int(season))
    if cache_key in _TMDB_SEASON_CACHE:
        return _TMDB_SEASON_CACHE[cache_key]
    key = _env_value("ENV_TMDB_API_KEY")
    if not key:
        return None
    base = (_env_value("ENV_TMDB_API_BASE_URL") or "https://api.themoviedb.org/3").rstrip("/")
    url = "%s/tv/%s/season/%d?api_key=%s&language=zh-CN" % (
        base, tmdb_id, int(season), urllib.parse.quote(key))
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.load(r)
    except Exception:
        return None
    final = None
    for e in (d or {}).get("episodes") or []:
        if not isinstance(e, dict):
            continue
        try: ep = int(e.get("episode_number"))
        except (TypeError, ValueError): continue
        if final is None or ep > final["episode"]:
            final = {"season": int(season), "episode": ep,
                     "air_date": str(e.get("air_date") or "")[:10]}
    _TMDB_SEASON_CACHE[cache_key] = final
    return final

def _air_date_over_24h(air_date, today=None):
    """末集播出是否已过 24 小时。TMDB 只有日期时保守判：与今天（CST）
    差 >=2 天才算过（差 1 天可能不足 24 小时）；带时刻的按时刻差判。"""
    raw = str(air_date or "").strip()
    if not raw:
        return False
    if "T" in raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=TZ)
            return datetime.now(TZ) - dt >= timedelta(hours=24)
        except ValueError:
            return False
    try:
        aired = datetime.strptime(raw[:10], "%Y-%m-%d").date()
    except ValueError:
        return False
    if today is None:
        today = datetime.now(TZ).date()
    elif isinstance(today, str):
        try: today = datetime.strptime(today[:10], "%Y-%m-%d").date()
        except ValueError: return False
    return (today - aired).days >= 2

def _lagging_next_finished(tmdb_id, season, want, last_episode=None, today=None):
    """季已集齐但 next_episode_to_air 仍指本季内集号（滞后数据）时，
    以季集表末集 air_date 为准：末集恰为该季总集数且播出过 24 小时
    才算季完结。季集表拿不到/无日期时 fallback last_episode_to_air
    （集号==总集数且日期过 24 小时）；其余一律不放行。"""
    final = None
    try:
        final = tmdb_season_final_episode(tmdb_id, season)
    except Exception:
        final = None
    if final and final.get("episode") == want and final.get("air_date"):
        return _air_date_over_24h(final.get("air_date"), today)
    if final and final.get("episode") and final.get("episode") != want:
        # 季集表末集与总集数对不上（元数据不一致），不猜、不 fallback
        return False
    last = last_episode or {}
    try:
        last_season = int(last.get("season_number"))
        last_ep = int(last.get("episode_number"))
    except (TypeError, ValueError, AttributeError):
        return False
    if last_season == season and last_ep == want:
        return _air_date_over_24h(last.get("air_date"), today)
    return False

def _stay_cache_ttl(info):
    """留监控缓存时长：已集齐（have==total>0 或已入库季全集齐）多为
    TMDB 滞后，只压 1 小时尽快重判；其余 stay 仍 24 小时。"""
    info = info or {}
    try:
        have = int(info.get("have") or 0); total = int(info.get("total") or 0)
    except (TypeError, ValueError):
        have = total = 0
    if (have > 0 and have == total) or info.get("season_complete"):
        return STAY_COMPLETE_CACHE_TTL
    return STAY_INCOMPLETE_CACHE_TTL

def _season_conflict(rel, release_seasons):
    """整夹移动/按季清理前，逐层检查目录与文件，不能只看最近的季目录。"""
    parts = re.split(r"[/\\]", rel or "")
    seasons = {season_of_path(part + "/x") for part in parts[:-1]}
    seasons.discard(None)
    eps = eps_set_of(parts[-1])
    if eps == "invalid":
        return bool(seasons & release_seasons) or bool(
            ep_of(parts[-1]) and ep_of(parts[-1])[0] in release_seasons)
    seasons.update(sn for sn, _ in eps or () if sn is not None)
    return len(seasons) > 1 and bool(seasons & release_seasons)


def _partial_seasons(info):
    """按季拆分放行的放行季集合；非拆分返回空集。"""
    info = info or {}
    if not info.get("partial"):
        return set()
    out = set()
    for x in info.get("release_seasons") or []:
        try: out.add(int(x))
        except (TypeError, ValueError): pass
    return out

def _local_eps_for(info, local):
    """本地集号按本次放行范围过滤：拆分放行只认放行季，未集齐季不算目标。"""
    eps = set((local or {}).get("eps") or set())
    seasons = _partial_seasons(info)
    if seasons:
        eps = {(s, e) for s, e in eps if s in seasons}
    return eps

def _judge_tv(title, tmdb_id, d, eps):
    """剧集按季核对：已入库每一季集号集合必须恰为 1..该季总集数，
    缺号/越界/季号不明/无每季集数元数据一律留监控。单季完整可放行，不要求整部完结。"""
    status = str(d.get("status") or "")
    total = _positive_count(d.get("number_of_episodes"))
    seasons = _season_counts(d.get("seasons"))
    nxt = d.get("next_episode_to_air")
    last = d.get("last_episode_to_air")
    # 状态/next/季数据直连TMDB优先（Key读本体user.env，不写进插件包）：
    # 本体详情可能缓存旧Returning与滞后next，盖住TMDB已完结（新聊斋40/40仍留监控）；
    # 直连拿得到就覆盖本体，拿不到（无Key/网络失败）才退回本体判定，不猜。
    td = tmdb_tv_seasons(tmdb_id)
    if td:
        if td.get("seasons"): seasons = td["seasons"]
        if td.get("status"): status = td["status"]
        direct_next = td.get("next_episode_to_air")
        if "next_episode_to_air" in td and direct_next is None and td.get("status") and td.get("seasons"):
            nxt = None
        elif (isinstance(direct_next, dict) and _positive_count(direct_next.get("season_number"))
              and _positive_count(direct_next.get("episode_number"))):
            nxt = direct_next
        if isinstance(td.get("last_episode_to_air"), dict) and td["last_episode_to_air"]:
            last = td["last_episode_to_air"]
        total = _positive_count(td.get("number_of_episodes")) or total
    info = {"title":d.get("title") or d.get("name") or title,"tmdb_id":tmdb_id,"type":"剧集",
            "status":status,"total":total,"have":len(set(eps)),
            "eps":[[s,e] for s,e in sorted(set(eps), key=lambda x:(x[0] is None, x[0] or 0, x[1]))]}
    if not eps:
        return False, "《%s》识别为剧集但文件无季集标记，留监控待复核" % info["title"], info
    # 季号不明：仅当元数据确认全剧只有一季时才可归入该季，否则留复核
    if any(s is None for s, _ in eps):
        real_seasons = sorted(s for s, c in seasons.items() if s >= 1 and c > 0)
        if len(real_seasons) == 1:
            eps = [(real_seasons[0] if s is None else s, e) for s, e in eps]
            info["eps"] = [[s,e] for s,e in sorted(set(eps))]
        else:
            return False, "《%s》集号无季号且全剧不止一季/季数据不足，季号不明留监控待复核" % info["title"], info
    if not seasons:
        return False, "《%s》拿不到每季集数元数据，留监控待复核（不按总集数猜）" % info["title"], info
    by_season = {}
    for s,e in set(eps):
        if s >= 1:
            by_season.setdefault(s,set()).add(e)
    if not by_season:
        return False, "《%s》只有特别篇（S00），留监控待复核" % info["title"], info
    present = sorted(by_season)
    complete, incomplete = [], []
    for s in present:
        want = seasons.get(s) or 0
        if not want:
            return False, "《%s》S%02d在TMDB无该季集数，留监控待复核" % (info["title"],s), info
        have_set = by_season[s]
        missing = sorted(set(range(1,want+1)) - have_set)
        extra = sorted(e for e in have_set if e < 1 or e > want)
        if extra:
            return False, "《%s》S%02d集号越界：%s超出该季%d集，留监控待复核" % (
                info["title"],s,",".join(str(x) for x in extra[:20]),want), info
        if missing:
            incomplete.append((s, missing, want))
        else:
            complete.append(s)
    nxt = nxt if isinstance(nxt, dict) else {}
    try: nxt_season = int(nxt.get("season_number")) if nxt else None
    except (TypeError,ValueError): nxt_season = None
    try: nxt_ep = int(nxt.get("episode_number")) if nxt else None
    except (TypeError,ValueError): nxt_ep = None
    # 集齐季逐季过 next 滞后关：被真未完结 next 拦下的季不放行，
    # 不连累其他已集齐季（按季拆分放行）。
    release, blocked = [], []
    ended = status.strip().lower() in ENDED
    for s in complete:
        if nxt_season == s and not ended:
            want = seasons.get(s) or 0
            # next集号<=该季总集数（已有集数）是滞后数据，不按真未完结拦，
            # 但Returning仍须末集播出满24小时；next>总集数才是真有下一集。
            lagging_ok = (nxt_ep is not None and 1 <= nxt_ep <= want
                          and _lagging_next_finished(tmdb_id, s, want, last))
            if not lagging_ok:
                blocked.append(s)
                continue
        release.append(s)
    if not release:
        if blocked:
            s = blocked[0]
            return False, "《%s》S%02d还在播（下一集E%s），季未完结留监控目录" % (
                info["title"],s,nxt.get("episode_number") or "?"), info
        s, missing, want = incomplete[0]
        return False, "《%s》S%02d未集齐：缺%s（已有%d/%d集），留监控目录" % (
            info["title"],s,",".join(str(x) for x in missing[:20]),
            len(by_season[s]),want), info
    info["season_complete"] = True
    stay_seasons = sorted([s for s, _, _ in incomplete] + blocked)
    info["release_seasons"] = release
    info["stay_seasons"] = stay_seasons
    info["partial"] = bool(stay_seasons)
    info["all_eps"] = info["eps"]
    info["eps"] = [[s, e] for s in release for e in sorted(by_season[s])]
    detail = "《%s》已入库季集齐（%s，共%d集），按季放行" % (
        info["title"],
        "、".join("S%02d %d/%d集" % (s,len(by_season[s]),seasons[s]) for s in release),
        sum(len(by_season[s]) for s in release))
    if stay_seasons:
        detail += "；%s未集齐留监控" % "、".join("S%02d" % s for s in stay_seasons)
    return True, detail, info

# 分享strm固定目录名（本体写死在 strm/115网盘 下），永不进入删除搜索根
SHARE_DIR_NAMES = {"分享影视库","分享strm待整理","分享strm未识别"}

def _env_value(key):
    for p in ("/app/db/user.env","/vol1/1000/TgtoDrive/db/user.env"):
        try:
            for line in Path(p).read_text(encoding="utf-8",errors="ignore").splitlines():
                if line.startswith(key+"="):
                    return line.split("=",1)[1].strip().strip('"')
        except Exception:
            pass
    return ""

def _is_share_path(path):
    return any(part in SHARE_DIR_NAMES for part in Path(path).parts)

def _is_mediainfo(name):
    """本体刮削生成的媒体信息文件：mediainfo.json 或 <片名>-mediainfo.json。
    分享strm入库会重新读取媒体信息，网盘侧旧文件留着只会留空壳，随本地strm一起带走。
    只在网盘侧普通strm库内删除，分享侧同名文件绝不碰。"""
    n=(name or "").lower()
    return n=="mediainfo.json" or n.endswith("-mediainfo.json")

def local_strm_roots(ctx, params):
    """本地普通strm库是映射性目录，不写死名字。返回 (roots, 来源说明)。
    顺序：①设置手动填覆盖；②本体 ENV_115_STRM_FOLDER_ID 源目录逐个解析目录名，
    普通strm镜像生成在 /app/strm/115网盘/<源目录名>（别人叫什么名就跟什么名）；
    ③manual-strm-groups 的 strm_dir+folder_name。
    分享影视库/分享strm待整理/未识别一律排除，永不作为搜索根。"""
    v=(params.get("local_strm_root") or "").strip()
    if v:
        if _is_share_path(v):
            return [], "本地 strm 路径指向分享目录（%s），拒绝删除" % v
        return [Path(v)], "本地普通strm库=设置手动填 %s" % v
    roots, srcs = [], []
    def add(path, src):
        path=Path(path)
        if _is_share_path(path): return
        if path not in roots:
            roots.append(path); srcs.append(src)
    # ②本体115普通strm源目录映射
    folder_ids=[x.strip() for x in re.split(r"[,，\s]+", _env_value("ENV_115_STRM_FOLDER_ID")) if x.strip().isdigit()]
    for fid in folder_ids:
        try:
            r=ctx.api("GET","/api/directory-selector/resolve?provider=115&folder_id=%s" % fid)
            name=((r.get("item") or {}).get("name") or "").strip()
        except Exception:
            name=""
        if not name: continue
        for base in ("/app/strm/115网盘","/vol1/1000/TgtoDrive/strm/115网盘"):
            if Path(base).is_dir():
                add(Path(base)/name, "本体ENV_115_STRM_FOLDER_ID源目录「%s」→%s/%s" % (name,base,name))
                break
    # ③manual strm groups 映射
    try:
        r=ctx.api("GET","/api/manual-strm-groups?provider=115")
        for g in r.get("groups") or []:
            strm_dir=(g.get("strm_dir") or "").strip()
            folder_name=(g.get("folder_name") or "").strip()
            if strm_dir and folder_name:
                add(Path(strm_dir)/folder_name,
                    "manual组「%s」strm_dir=%s" % (folder_name,strm_dir))
    except Exception:
        pass
    if not roots:
        return [], "找不到本地普通 strm 库映射，跳过本地清理（可在设置手动填路径）"
    return roots, "本地普通strm库映射："+"；".join(srcs)

def build_local_index(roots):
    """一次遍历普通strm库建 {tmdb-id}/同名索引，供本轮多个片目联动清理复用，
    避免每个片目都全库 os.walk。分享目录不进索引。"""
    index={"tag":{},"name":{}}
    for root in roots:
        if not root.is_dir(): continue
        for dp,dn,fn in os.walk(root):
            # 季目录/已定位片目目录不下钻：索引只需片目层，防全库深走
            dn[:]=[d for d in dn if d not in SHARE_DIR_NAMES
                   and not SEASON_RE.match(d.strip())]
            base=os.path.basename(dp)
            if base in SHARE_DIR_NAMES: continue
            index["name"].setdefault(base,[]).append(Path(dp))
            m=TMDB_RE.search(base)
            if m:
                index["tag"].setdefault(m.group(0),[]).append(Path(dp))
                dn[:]=[]  # 片目内部不再索引
    return index

def find_local_dirs(roots, name, index=None):
    """在映射出的普通strm库里按 {tmdb-id}（优先）或同名找项目目录。
    分享影视库/分享strm待整理/未识别不在搜索根内，绝不会匹配到。"""
    m=TMDB_ID_RE.search(name)
    tag="{tmdb-%s}"%m.group(1) if m else None
    if index is not None:
        return list(index["tag"].get(tag,[])) if tag else list(index["name"].get(name,[]))
    hits=[]
    for root in roots:
        if not root.is_dir(): continue
        for dp,dn,fn in os.walk(root):
            dn[:]=[d for d in dn if d not in SHARE_DIR_NAMES]
            base=os.path.basename(dp)
            if base in SHARE_DIR_NAMES: continue
            if (tag and tag in base) or (not tag and base==name):
                hits.append(Path(dp)); dn[:]=[]
        if hits: break
    return hits

LOCAL_CLEAN_EXTS = SUB_EXTS | {"nfo","jpg","jpeg","png","webp","gif","bmp"}

def _within_library(d, roots):
    """d 规范化后必须严格位于某个普通库根之内（库根本身不算）。"""
    try:
        rd = Path(d).resolve()
    except Exception:
        return False
    for root in roots:
        try:
            rr = Path(root).resolve()
        except Exception:
            continue
        if rd != rr and rr in rd.parents:
            return True
    return False

def _file_identity(path, rel):
    """文件身份+内容依据：相对路径、大小、修改时间、inode 与内容哈希。
    同名替换（inode/内容变）、改内容、新增字幕都会让清单核对失败。"""
    st = os.lstat(path)
    item = {"rel": rel, "size": st.st_size, "mtime_ns": st.st_mtime_ns,
            "ino": st.st_ino, "dev": st.st_dev, "sha256": "",
            "link": os.readlink(path) if os.path.islink(path) else ""}
    if not item["link"]:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        item["sha256"] = h.hexdigest()
    return item

def _snapshot_dir(d, only_ext=None):
    """目录清单快照：全部文件（或指定扩展名）的相对路径+身份/内容依据
    与子目录相对路径。读取异常抛错，调用方保留目录重试。"""
    d = Path(d)
    files, dirs = [], []
    def _onerror(e):
        raise e
    for dp, dn, fn in os.walk(d, onerror=_onerror):
        for sub in dn:
            dirs.append(os.path.relpath(Path(dp) / sub, d))
        for fn_ in fn:
            f = Path(dp) / fn_
            if only_ext and f.suffix.lower().lstrip(".") != only_ext:
                continue
            files.append(_file_identity(f, os.path.relpath(f, d)))
    files.sort(key=lambda x: x["rel"])
    return {"dir": str(d), "files": files, "dirs": sorted(dirs)}

def _manifest_diff(old, new):
    """清单核对：返回变化说明（新增/消失/替换）或空串（完全一致）。"""
    old_map = {f["rel"]: f for f in (old or {}).get("files") or []}
    new_map = {f["rel"]: f for f in (new or {}).get("files") or []}
    added = sorted(set(new_map) - set(old_map))
    gone = sorted(set(old_map) - set(new_map))
    changed = sorted(r for r in set(old_map) & set(new_map)
                     if old_map[r] != new_map[r])
    parts = []
    if added:
        parts.append("清单外新增%s" % "、".join(added[:5]))
    if gone:
        parts.append("清单文件消失%s" % "、".join(gone[:5]))
    if changed:
        parts.append("清单文件被替换/改动%s" % "、".join(changed[:5]))
    old_dirs = set((old or {}).get("dirs") or [])
    new_dirs = set((new or {}).get("dirs") or [])
    if old_dirs != new_dirs:
        parts.append("子目录变化（新增%s/消失%s）" % (
            "、".join(sorted(new_dirs - old_dirs)[:3]) or "无",
            "、".join(sorted(old_dirs - new_dirs)[:3]) or "无"))
    return "；".join(parts)

def _verify_manifest(manifest, only_ext=None):
    """删除前核对整个确认清单：目录现状与清单完全一致才返回空串。"""
    try:
        current = _snapshot_dir(manifest["dir"], only_ext=only_ext)
    except Exception as e:
        return "清单目录读取失败（%s）" % e
    return _manifest_diff(manifest, current)

def clean_local(roots, name, dry, index=None, changed=None,
                protected_names=None, protected_tags=None,
                manifest=None, share_manifest=None, only_seasons=None):
    """删已放行/已清理项目对应的本地普通strm+字幕+附属。返回说明或None(无本地目录)。
    白名单制：至少一个已确认属于该片目的普通115 STRM；真实视频/未知/不可读/
    分享STRM/链接/多目录歧义/库外路径/库根一律整目录跳过。演练与正式同一判定。
    第五轮复查 A 清单制：确认阶段返回的 manifest（相对路径+身份/内容依据）
    是唯一删除范围，删除前核对整个清单与分享产物清单，清单外新增、同名
    替换、新增字幕或分享产物变化一律保留整目录下轮重试，禁止重扫扩大
    删除范围。无确认清单的内部清理（无视频/已清115重试）先冻结清单、
    删除前复核，只删清单内文件。"""
    if not roots:
        return "无本地普通strm库映射，跳过不删"
    m = TMDB_ID_RE.search(name or "")
    tag = m.group(1) if m else None
    if name in (protected_names or set()) or (tag and tag in (protected_tags or set())):
        return "同名/同tmdb片目仍在监控（可能重新入库），本地目录跳过不删"
    hits=find_local_dirs(roots,name,index)
    if not hits: return None
    if len(hits)>1:
        return "本地普通strm匹配到%d个目录不确定，跳过不删：%s"%(len(hits),"；".join(str(h) for h in hits))
    d=hits[0]
    if _is_share_path(d):
        return "本地目录在分享侧，整目录跳过不删：%s"%d
    if d.is_symlink():
        return "本地目录是链接，整目录跳过不删：%s"%d
    if not _within_library(d, roots):
        return "本地目录不在普通库内或就是库根，跳过不删：%s"%d
    if manifest is not None:
        try:
            same_dir = Path(manifest.get("dir") or "").resolve() == d.resolve()
        except Exception:
            same_dir = False
        if not same_dir:
            return "确认清单目录与本地目录不一致，整目录保留不清理，下轮重试：%s"%d
    if only_seasons:
        # 按季拆分：只清放行季本地 strm/附属，未集齐季整目录保留。
        # 删除范围只认确认清单内放行季文件，逐个复核身份不变。
        if manifest is None:
            return "按季清理缺确认清单，整目录保留不清理：%s" % d
        for it in manifest.get("files") or []:
            if _season_conflict(it.get("rel"), only_seasons):
                return "清单季号冲突（%s），保留不清理，待复核" % it["rel"]
        def _in_seasons(rel):
            sn = season_of_path(rel)
            if sn is not None:
                return sn in only_seasons
            ep = ep_of(os.path.basename(rel))
            return bool(ep and ep[0] in only_seasons)
        items = [it for it in manifest.get("files") or []
                 if _in_seasons(it.get("rel") or "")]
        if not any((it.get("rel") or "").lower().endswith(".strm")
                   for it in items):
            return "按季清理清单内无放行季普通strm，保留不清理：%s" % d
        for it in items:
            target = d / it["rel"]
            try:
                cur = _file_identity(target, it["rel"])
            except Exception:
                return "按季清理清单文件已变化（%s），保留不清理" % it["rel"]
            if cur != it:
                return "按季清理清单文件被替换/改动（%s），保留不清理" % it["rel"]
        if share_manifest:
            for sm in share_manifest:
                sdiff = _verify_manifest(sm, only_ext="strm")
                if sdiff:
                    return ("确认后分享产物有变化（%s），本地保留"
                            "不清理，下轮重新确认重试：%s" % (sdiff, d))
        desc = "、".join("S%02d" % s for s in sorted(only_seasons))
        if dry:
            return "[演练] 将删本地普通strm放行季（%s）%d个文件，未集齐季保留：%s" % (
                desc, len(items), d)
        for it in items:
            target = d / it["rel"]
            if d.resolve() not in target.resolve().parents:
                return "清单路径越界（%s），保留不清理：%s" % (it["rel"], d)
            target.unlink()
        for rel in sorted(manifest.get("dirs") or [],
                          key=lambda r: -r.count(os.sep)):
            if season_of_path(rel + "/x") in only_seasons:
                try: os.rmdir(d / rel)
                except OSError: pass
        if changed is not None:
            changed.append((str(d), "Deleted"))
        return "已删本地普通strm放行季（%s）%d个文件，未集齐季保留：%s" % (
            desc, len(items), d)
    files=[]; subdirs=[]
    for dp,dn,fn in os.walk(d):
        for sub in dn:
            sp=Path(dp)/sub
            if sub in SHARE_DIR_NAMES or sp.is_symlink():
                return "本地目录含分享子目录/链接子目录，整目录跳过不删：%s"%sp
            subdirs.append(sp)
        for fn_ in fn:
            files.append(Path(dp)/fn_)
    if not files:
        return "本地目录为空且无普通strm，跳过不删（空壳另行处理）：%s"%d
    ordinary=0
    for f in files:
        if f.is_symlink():
            return "本地目录含链接文件，整目录跳过不删：%s"%f
        rel_parts=f.relative_to(d).parts
        if tag:
            for part in rel_parts:
                mm=TMDB_ID_RE.search(part)
                if mm and mm.group(1)!=tag:
                    return "本地目录含其他tmdb项目文件，整目录跳过不删：%s"%f
        ext=f.suffix.lower().lstrip(".")
        if ext=="strm":
            try: txt=f.read_text(encoding="utf-8",errors="strict")
            except Exception:
                return "本地strm不可读，整目录跳过不删：%s"%f
            if "play115share" in txt:
                return "本地目录含分享strm，整目录跳过不删：%s"%d
            if "play115" not in txt:
                return "本地strm内容无法确认是普通play115，整目录跳过不删：%s"%f
            ordinary+=1
        elif _is_mediainfo(f.name) or ext in LOCAL_CLEAN_EXTS:
            try:
                with open(f,"rb") as fh: fh.read(1)
            except Exception:
                return "本地文件不可读，整目录跳过不删：%s"%f
        else:
            return "本地目录含真实视频/未知文件（%s），整目录跳过不删"%f.name
    if ordinary==0:
        return "本地目录无已确认的普通115 STRM，整目录跳过不删：%s"%d
    # 清单核对（删除范围只认确认清单，不认重扫结果）
    if manifest is None:
        try:
            manifest = _snapshot_dir(d)
        except Exception as e:
            return "本地目录清单冻结失败（%s），整目录保留不清理，下轮重试：%s"%(e,d)
    diff = _verify_manifest(manifest)
    if diff:
        return ("确认后本地目录有变化（%s），整目录保留不清理，"
                "下轮重新确认重试：%s" % (diff, d))
    if share_manifest:
        for sm in share_manifest:
            sdiff = _verify_manifest(sm, only_ext="strm")
            if sdiff:
                return ("确认后分享产物有变化（%s），本地整目录保留"
                        "不清理，下轮重新确认重试：%s" % (sdiff, d))
    counts={}
    for f in files:
        k="mediainfo.json" if _is_mediainfo(f.name) else (f.suffix.lower().lstrip(".") or "无扩展")
        counts[k]=counts.get(k,0)+1
    desc="、".join("%s %d个"%(k,v) for k,v in sorted(counts.items()))
    if dry:
        return "[演练] 将删本地普通strm目录 %s（%s）"%(d,desc)
    # 只删清单内文件、只收清单内子目录；期间新写入的文件不碰，
    # 目录未空则保留复核且不写 cleaned_local（说明不以「已删」开头）。
    for item in manifest["files"]:
        target = d / item["rel"]
        if d.resolve() not in target.resolve().parents:
            return "清单路径越界（%s），整目录保留不清理：%s"%(item["rel"],d)
        target.unlink()
    for rel in sorted(manifest["dirs"], key=lambda r: -r.count(os.sep)):
        try: os.rmdir(d / rel)
        except OSError: pass
    try: os.rmdir(d)
    except OSError: pass
    if d.exists():
        return "本地普通strm文件已清理但目录未空，保留复核：%s"%d
    if changed is not None: changed.append((str(d),"Deleted"))
    return "已删本地普通strm目录 %s（%s）"%(d,desc)

def sweep_local_shells(roots, led, protected_names, protected_tags, dry, index=None, changed=None):
    """清网盘侧普通strm库里已放行/已清115片目只剩 mediainfo.json 的空壳目录。
    红线：只扫 roots（网盘侧普通strm库，分享目录不在根内且逐目录再断言），
    分享侧（分享影视库）只读不碰；仍在监控目录的片目（protected）不动；
    目录内只要有 strm/视频/字幕/其他文件/链接就不算空壳，整目录跳过；
    库根/库外路径不删。返回 (空壳数, 说明)。"""
    if not roots:
        return 0, "无本地普通strm库映射，跳过空壳清理"
    done_names=set(); done_tags=set()
    for src in (led.get("released",{}), led.get("cleaned_115",{})):
        for info in src.values():
            n=(info or {}).get("name") or ""
            if n: done_names.add(n)
            m=TMDB_ID_RE.search(n)
            if m: done_tags.add(m.group(1))
    if index is None:
        index=build_local_index(roots)
    def is_shell(d):
        if _is_share_path(d) or d.is_symlink() or not _within_library(d, roots):
            return None
        files=[]
        for dp,dn,fn in os.walk(d):
            for sub in dn:
                if sub in SHARE_DIR_NAMES or (Path(dp)/sub).is_symlink():
                    return None
            files += [Path(dp)/x for x in fn]
        if any(f.is_symlink() for f in files):
            return None
        if files and not all(_is_mediainfo(f.name) for f in files):
            return None
        return len(files)
    shells=[]
    seen=set()
    for base, dirs in index["name"].items():
        m=TMDB_ID_RE.search(base)
        tag=m.group(1) if m else None
        if base in protected_names or (tag and tag in protected_tags):
            continue
        if base not in done_names and not (tag and tag in done_tags):
            continue
        for d in dirs:
            if str(d) in seen:
                continue
            seen.add(str(d))
            n=is_shell(d)
            if n is not None:
                shells.append((d, n))
    if not shells:
        return 0, "网盘侧无已放行空壳（只剩mediainfo.json的目录0个），分享侧未碰"
    total_media=sum(n for _,n in shells)
    if dry:
        return len(shells), ("[演练] 将清网盘侧空壳目录%d个（mediainfo.json共%d个），"
                             "未完结留监控片目不动，分享侧未碰" % (len(shells), total_media))
    removed=0
    for d,_ in shells:
        if is_shell(d) is None:  # 删除前独立复查，期间有变化就不删
            continue
        for f in [p for p in d.rglob("*") if p.is_file() and not p.is_symlink()]:
            if _is_mediainfo(f.name):
                f.unlink()
        for dp,dn,fn in os.walk(d,topdown=False):
            try: os.rmdir(dp)
            except OSError: pass
        if not d.exists():
            removed+=1
            if changed is not None: changed.append((str(d),"Deleted"))
    return removed, ("已清网盘侧空壳目录%d个（mediainfo.json共%d个），"
                     "未完结留监控片目未动，分享侧未碰" % (removed, total_media))

def content_fingerprint(top_name, entries):
    """无视频项目内容指纹：路径/类型/fid/大小/修改时间任一变化都算内容变化。"""
    rows=[["top",top_name]]
    for e in entries:
        rows.append(["dir" if e.get("is_dir") else "file", e.get("path",""),
                     str(e.get("fid","")), str(e.get("size") or ""), str(e.get("mtime") or "")])
    rows.sort()
    return hashlib.sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest()

def no_video_decide(led, fid, name, fp, now_ts, delay_min):
    """防误删：指纹连续 delay_min 分钟不变、无新入库才可删。
    返回 (可删bool, 已稳定分钟, 是否刚变化)。指纹一变就重置计时。"""
    state=led.setdefault("no_video_state",{})
    cur=state.get(fid)
    if not cur or cur.get("fp")!=fp:
        state[fid]={"name":name,"fp":fp,"since":int(now_ts)}
        return False, 0.0, bool(cur)
    waited=(now_ts-cur.get("since",now_ts))/60
    return waited>=delay_min, waited, False


def _item_meta(it):
    """父目录列表里该项的指纹原料：修改时间+大小（不下钻也能算，缓存判定用）。"""
    return [str((it or {}).get(k) or "") for k in ("t","te","tu","tp","s")]

def unit_fingerprint(unit):
    rows=[unit.get("path",""),unit.get("name",""),unit.get("parent_id","")]+list(unit.get("meta") or [])
    return hashlib.sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest()

def _quick_fp_rows(rows):
    rows=sorted(rows)
    return hashlib.sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest()

def quick_fp_from_entries(entries):
    """记录相对路径及元数据，深层子目录也能与实时清单对比。"""
    return _quick_fp_rows([
        ["dir" if e.get("is_dir") else "file", e.get("path") or "",
         str(e.get("fid") or ""), str(e.get("size") or ""), str(e.get("mtime") or "")]
        for e in entries or []])


class _ProbeLimit(Exception):
    pass


class _ProbeBudget:
    """仅限缓存复核，实际请求按 115 分页计数。"""
    def __init__(self, deadline, pages=60):
        self.deadline = deadline
        self.pages = pages

    def take(self):
        remaining = self.deadline - time.time()
        if self.pages <= 0 or remaining < 1:
            raise _ProbeLimit()
        self.pages -= 1
        return min(10, remaining)


def quick_fp_live(ctx, unit, probe=None):
    if not unit.get("is_dir"):
        # 文件自身的大小、时间由分流前 unit_fingerprint 校验。
        return quick_fp_from_entries([dict(fid=unit["fid"], path=unit["name"])])
    queue = [(unit["fid"], "")]
    entries, seen = [], set()
    while queue:
        cid, prefix = queue.pop()
        if cid in seen:
            raise List115Error("目录层级重复")
        seen.add(cid)
        if probe is not None and getattr(ctx.list115, "__func__", None) is Ctx.list115:
            children = ctx.list115(cid, probe=probe)
        else:
            if probe is not None:
                probe.take()
            children = ctx.list115(cid)
        for it in children:
            path = prefix + (it.get("n") or "")
            fid = str(it.get("fid") or it.get("cid") or "")
            is_dir = not it.get("fid")
            mtime = it.get("t") or it.get("te") or it.get("tu") or it.get("tp")
            entries.append(dict(path=path, fid=fid, size=it.get("s"), mtime=mtime, is_dir=is_dir))
            if is_dir:
                queue.append((fid, path + "/"))
    return quick_fp_from_entries(entries)


def _probe_cached(ctx, pending, cache, candidates, budget):
    """先复核等待最久的片目。未完成的清单绝不用于放行、删除或更新指纹。"""
    skipped = deferred = 0
    pending.sort(key=lambda u: (cache[u["fid"]].get("probed_at", 0), u["fid"]))
    for i, unit in enumerate(pending):
        entry = cache[unit["fid"]]
        if budget.pages <= 0 or time.time() + 1 > budget.deadline:
            deferred += len(pending) - i
            break
        pages_before = budget.pages
        try:
            current = quick_fp_live(ctx, unit, budget)
        except _ProbeLimit:
            # 大目录耗尽一整轮预算后交给正常判定队列，避免永久堵住后续片目。
            if i == 0 and budget.pages < pages_before:
                entry.pop("quick_fp", None)
            deferred += len(pending) - i
            break
        except Exception:
            entry["probed_at"] = time.time()
            deferred += 1
            continue
        entry["probed_at"] = time.time()
        if current == entry.get("quick_fp"):
            skipped += 1
        else:
            entry.pop("quick_fp", None)
            candidates.append((entry.get("judged_at") or 0, unit))
    return skipped, deferred


def collect_units(ctx, staging, staging_name, single_item=False, target_id="", deadline=None):
    """从监控目录递归收集片目单元。返回 (units, stats)。
    - 默认禁止把监控根目录当片目整体移动/删除：根目录直属视频按文件逐个识别，
      散装电影各自放行；只有 single_item 明确开启才把根目录作单片目单元。
    - 文件夹名带 {tmdb-}：片目单元，不再下钻收集（片目内季子目录不算独立片目）。
    - 不带 tmdb：继续下钻（深度上限 MAX_DEPTH）；直属有视频且子目录无 tmdb 片目，
      或子目录全是季目录（Season 1/S01/第x季）时，该文件夹本身作片目单元
      （根目录除外：根目录下全是季目录且未开单片目时不判定，防整目录/单季误移）。
    - 子目录读取失败：该目录标记 unknown 单元，父级不当片目，停止其移动删除。
    - 中转目录出现在监控树内：抛 RelationError 拒绝本轮。
    - 空/纯附属叶子文件夹先记候选，收集完按片目层级决定是不是片目。
    分类/中间层永远不进 units。"""
    units=[]; empty_candidates=[]; stats={"intermediate":0,"ignored_direct_videos":0,"unknown":0}
    def make_unit(fid,name,path,parent_id,depth,is_dir,item,direct_subdirs,is_root=False,unknown=""):
        return {"fid":str(fid),"name":name,"path":path,"parent_id":str(parent_id or ""),
                "depth":depth,"is_dir":is_dir,"meta":_item_meta(item),
                "direct_subdirs":list(direct_subdirs or []),"is_root":is_root,
                "unknown":unknown}
    def add_file_units(direct_videos, cid, depth):
        for it in direct_videos:
            units.append(make_unit(it.get("fid"),it.get("n") or "",it.get("n") or "",
                                   cid,depth+1,False,it,[]))
    def scan(cid,name,path,depth,parent_id,item,is_root=False):
        """返回 "tmdb"/"unknown"/"none"：该子树是否含 tmdb 片目 / 是否有读取失败。"""
        if not is_root and target_id and str(cid)==str(target_id):
            raise RelationError("中转目录在监控目录内，拒绝本轮（请把中转改到监控目录外）。")
        if not is_root and deadline and time.time() > deadline:
            # 本轮时间预算已到：该子树本轮不扫，标记未知不移动不删除，下轮再扫
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,[],
                                   unknown="本轮时间预算已到，下轮再扫"))
            stats["unknown"]+=1
            return "unknown"
        if not is_root and TMDB_RE.search(name or ""):
            # G7 扫描规模：带 {tmdb-} 的片目收集阶段不下钻列目录，
            # 入选判定/放行复核时才 walk（每轮判定60/放行20封顶）；
            # 内部含 tmdb 子目录/中转目录由判定阶段 guard 按完整清单拦截。
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,[]))
            return "tmdb"
        try:
            children=ctx.list115(cid)
        except RelationError:
            raise
        except Exception as e:
            if is_root:
                raise
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,[],
                                   unknown=str(e)))
            stats["unknown"]+=1
            return "unknown"
        subdirs=[it for it in children if not it.get("fid")]
        files=[it for it in children if it.get("fid")]
        if target_id and any(str(it.get("cid") or "")==str(target_id) for it in subdirs):
            raise RelationError("中转目录在监控目录内，拒绝本轮（请把中转改到监控目录外）。")
        direct_videos=[it for it in files if (it.get("n") or "").rsplit(".",1)[-1].lower() in VIDEO_EXTS]
        subdir_names=[it.get("n") or "" for it in subdirs]
        if is_root and single_item:
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names,True))
            return "tmdb" if TMDB_RE.search(name or "") else "none"
        if depth>=MAX_DEPTH:
            if is_root:
                add_file_units(direct_videos,cid,depth)
            elif direct_videos:
                units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names))
            elif not subdirs:
                empty_candidates.append(make_unit(cid,name,path,parent_id,depth,True,item,[]))
            else:
                stats["intermediate"]+=1
            return "none"
        before=len(units); before_empty=len(empty_candidates)
        contains_tmdb=False; has_unknown=False
        for it in subdirs:
            sub_name=it.get("n") or ""
            sub_path=(path+"/"+sub_name) if path and not is_root else sub_name
            status=scan(str(it.get("cid") or ""),sub_name,sub_path,depth+1,cid,it)
            if status=="tmdb": contains_tmdb=True
            elif status=="unknown": has_unknown=True
        new_units=units[before:]
        if has_unknown:
            # 子树有目录读不出来：本层内容未知，不当片目整体移动/删除
            stats["intermediate"]+=1
            if is_root:
                add_file_units(direct_videos,cid,depth)
            else:
                stats["ignored_direct_videos"]+=len(direct_videos)
            return "unknown"
        if contains_tmdb:
            # 分类/中间层：不判定不动；直属视频只有监控目录直属才作文件单元
            stats["intermediate"]+=1
            if is_root:
                add_file_units(direct_videos,cid,depth)
            else:
                stats["ignored_direct_videos"]+=len(direct_videos)
            return "tmdb"
        # 子树无 tmdb 片目
        if new_units and all(SEASON_RE.match(u["name"] or "") for u in new_units):
            # 季目录的父文件夹才是片目（如 片名/Season 1），替换季单元；
            # 但父是监控根目录且未开单片目时不整体判定，季目录也不单独移
            del units[before:]; del empty_candidates[before_empty:]
            if is_root:
                stats["intermediate"]+=1
                add_file_units(direct_videos,cid,depth)
            else:
                units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names))
            return "none"
        if direct_videos and not new_units:
            del empty_candidates[before_empty:]
            if is_root:
                # 散装视频按文件分别识别，绝不整目录移动
                add_file_units(direct_videos,cid,depth)
            else:
                units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names))
            return "none"
        if not subdirs and not is_root:
            # 空/纯附属/未知文件叶子：候选片目，收集完按层级定夺
            empty_candidates.append(make_unit(cid,name,path,parent_id,depth,True,item,[]))
            return "none"
        stats["intermediate"]+=1
        if is_root:
            add_file_units(direct_videos,cid,depth)
        else:
            stats["ignored_direct_videos"]+=len(direct_videos)
        return "none"
    scan(staging,staging_name,staging_name,0,"",None,is_root=True)
    # 空叶子候选定夺：层级不浅于最浅片目层级才算片目，避免空分类层被当片目清理
    tmdb_units=[u for u in units if u["is_dir"] and not u.get("unknown")
                and TMDB_RE.search(u["name"] or "")]
    dir_units=[u for u in units if u["is_dir"] and not u.get("unknown")]
    if tmdb_units:
        threshold=min(u["depth"] for u in tmdb_units)
    elif dir_units:
        threshold=min(u["depth"] for u in dir_units)
    else:
        threshold=1
    for cand in empty_candidates:
        if cand["depth"]>=threshold:
            units.append(cand)
        else:
            stats["intermediate"]+=1
    # 去重（同一 fid 只保留一个单元，unknown 优先）并按路径排序，轮转判定顺序稳定
    by_fid={}
    for u in units:
        old=by_fid.get(u["fid"])
        if old is None or (u.get("unknown") and not old.get("unknown")):
            by_fid[u["fid"]]=u
    deduped=sorted(by_fid.values(), key=lambda u:u["path"])
    stats["empty_candidates"]=len(empty_candidates)
    return deduped, stats

def guard_reason(unit, entries, videos, staging_id="", target_id="", single_item=False):
    """移动/删除前硬护栏：返回拒绝原因，空串=通过。分类层/监控根目录永远过不了这关。"""
    if unit.get("unknown"):
        return "目录读取失败，本次未知，不移动不删除：%s" % unit["unknown"]
    if target_id and str(unit.get("fid"))==str(target_id):
        return "这是中转目录本身，护栏跳过"
    if unit.get("is_root") and not single_item:
        return "这是监控根目录，未开单片目选项禁止整体移动/删除"
    if staging_id and str(unit.get("fid"))==str(staging_id) and not single_item:
        return "这是监控根目录，未开单片目选项禁止整体移动/删除"
    if len(videos)>MAX_VIDEOS:
        return "视频%d个超单片目上限%d，疑似分类层，护栏跳过" % (len(videos),MAX_VIDEOS)
    if entries is not None:
        direct_subdirs=[e["name"] for e in entries if e.get("is_dir") and "/" not in (e.get("path") or "")]
        if target_id and any(e.get("is_dir") and str(e.get("fid"))==str(target_id) for e in entries):
            return "片目内含中转目录，护栏跳过"
    else:
        direct_subdirs=unit.get("direct_subdirs") or []
    tmdb_subs=[n for n in direct_subdirs if TMDB_RE.search(n or "")]
    if tmdb_subs:
        return "子目录含 {tmdb-} 片目（%s），疑似分类层，护栏跳过" % "、".join(tmdb_subs[:5])
    if unit.get("is_root") and single_item and entries is not None:
        # 单片目根目录也要确认内容属于同一作品：未知文件/多个tmdb编号不整体移动
        unknown_files=[e["name"] for e in entries if not e.get("is_dir")
                       and e["name"].rsplit(".",1)[-1].lower() not in VIDEO_EXTS
                       and e["name"].rsplit(".",1)[-1].lower() not in AUX_EXTS]
        if unknown_files:
            return "单片目目录含未知文件（%s），不整体移动" % unknown_files[0]
        tmdb_ids={TMDB_ID_RE.search(e["name"]).group(1) for e in entries
                  if TMDB_ID_RE.search(e["name"] or "")}
        if len(tmdb_ids)>1:
            return "单片目目录含多个tmdb编号（%s），疑似混合目录，不整体移动" % "、".join(sorted(tmdb_ids)[:5])
    return ""

def _find_descendant(ctx, root_id, sought_id, max_depth=6, max_dirs=500):
    """在 root 子树里找 sought 目录（监控/中转祖先关系检查）。
    返回 (是否找到, root 的直接子项)。读取失败抛异常，调用方停本轮。"""
    root_items=None; seen=set(); stack=[(str(root_id),0)]; visited=0
    while stack:
        cid,depth=stack.pop()
        if cid in seen:
            continue
        seen.add(cid); visited+=1
        if visited>max_dirs:
            raise List115Error("中转目录子目录过多，无法确认与监控目录的关系，停本轮")
        items=ctx.list115(cid)
        if cid==str(root_id):
            root_items=items
        for it in items:
            if it.get("fid"):
                continue
            sub=str(it.get("cid") or "")
            if sub==str(sought_id):
                return True, root_items
            if depth<max_depth and sub:
                stack.append((sub,depth+1))
    return False, root_items if root_items is not None else []

def _verify_parent(ctx, unit, staging_id, cache=None):
    """独立复查：片目仍在记录的父目录下且名称一致。读取失败抛异常。
    cache 为本轮父目录列表缓存（同父多片目只列一次，G7）。"""
    if unit.get("is_root"):
        return str(unit.get("fid"))==str(staging_id)
    parent=str(unit.get("parent_id") or "")
    if not parent:
        return False
    if cache is not None and parent in cache:
        items=cache[parent]
    else:
        items=ctx.list115(parent)
        if cache is not None:
            cache[parent]=items
    hits=[it for it in items
          if str(it.get("fid") or it.get("cid") or "")==str(unit.get("fid"))]
    return len(hits)==1 and (hits[0].get("n") or "")==unit.get("name")

# ---------- Emby 路径式增量刷新 ----------
STRM_BASES = ("/app/strm", "/vol1/1000/TgtoDrive/strm")
def emby_cfg(params):
    """Emby配置：插件设置优先，留空自动读本体已配的分享整理Emby刷新
    （ENV_115_SHARE_STRM_ORGANIZE_EMBY_HOST/API_KEY/PATH_MAPPING），都没有才不通知。"""
    url=(params.get("emby_url") or "").strip() or _env_value("ENV_115_SHARE_STRM_ORGANIZE_EMBY_HOST") or "http://127.0.0.1:8096"
    key=(params.get("emby_api_key") or "").strip() or _env_value("ENV_115_SHARE_STRM_ORGANIZE_EMBY_API_KEY")
    mapping=_env_value("ENV_115_SHARE_STRM_ORGANIZE_EMBY_PATH_MAPPING")
    host=(params.get("emby_host_prefix") or "").strip().rstrip("/")
    prefix=(params.get("emby_path_prefix") or "").strip().rstrip("/")
    if mapping and "=>" in mapping:
        mh,mp=[x.strip().rstrip("/") for x in mapping.split("=>",1)]
        host=host or mh; prefix=prefix or mp
    return {"url":url.rstrip("/"),"key":key,"host":host,"prefix":prefix or "/strm"}

def emby_convert(path, params):
    """宿主/TgtoDrive容器内strm路径 → Emby容器内路径。认不出返回空串。"""
    path=str(path); cfg=emby_cfg(params)
    bases=[cfg["host"]] if cfg["host"] else []
    for b in STRM_BASES:
        if b not in bases: bases.append(b)
    for b in bases:
        if b and (path==b or path.startswith(b+"/")):
            rel=path[len(b):].lstrip("/")
            return cfg["prefix"]+("/"+rel if rel else "")
    return ""

def share_roots(names=SHARE_DIR_NAMES):
    """分享侧根目录（只读定位新生成分享strm用，绝不删）。"""
    out=[]
    for base in STRM_BASES:
        bp=Path(base)
        if not bp.is_dir(): continue
        for name in names:
            d=bp/name
            if d.is_dir() and d not in out: out.append(d)
        # 分享目录也可能在 115网盘 子层
        for sub in bp.iterdir():
            if sub.is_dir():
                for name in names:
                    d=sub/name
                    if d.is_dir() and d not in out: out.append(d)
    return out

def find_share_dir(name):
    """在分享侧按{tmdb-}或同名定位片目目录（只读）。找不到返回空串。"""
    m=TMDB_ID_RE.search(name or "")
    tag="{tmdb-%s}"%m.group(1) if m else None
    for root in share_roots():
        for dp,dn,fn in os.walk(root):
            base=os.path.basename(dp)
            if (tag and tag in base) or (not tag and base==name):
                return dp
    return ""

def _stripped_name(name):
    return re.sub(r"\s+", " ", TMDB_ID_RE.sub("", name or "")).strip()

def _share_entry_new(tag, name):
    return {"eps": set(), "eps_unknown_season": set(), "strm": 0,
            "movie_strm": 0, "extra_strm": 0, "invalid": 0, "unreadable": 0,
            "conflict": 0, "unrecognized": 0, "files": [],
            "manifests": {}, "item_dirs": [],
            "tag": tag or "", "name": name or ""}

def share_library_state(wanted=None):
    """分享库现有 strm 状态（只读）：{roots, by_tag, by_name, by_stripped}。
    R1/R8：只数实际分享 STRM（内容含 play115share）；空目录、普通 strm、
    文件名编号与片目目录编号冲突、文件名季号与季目录冲突的都不计入；
    无编号 Season/Extras 目录向上定位片目目录，不以通用季目录为键；
    分享根目录直属 strm 无片目归属不计。扫描/读取出错抛异常，
    调用方区分「扫描失败」与「扫描成功确实缺集」；分享库尚不存在时
    roots 为空（状态不明，首个片目照常放行、旧账本拦截保留）。"""
    roots = share_roots()
    # wanted=(tags,names,stripped)：只读本轮涉及片目的 strm，其余片目
    # 只走目录不读文件（12万 strm 全读是整轮超时的主因）；None=全量。
    want_tags, want_names, want_stripped = wanted or (None, None, None)
    by_tag, by_name, by_stripped = {}, {}, {}
    registry = {}
    def entry_for(tag, item_name):
        key = ("tag", tag) if tag else ("name", item_name)
        entry = registry.get(key)
        if entry is None:
            entry = _share_entry_new(tag, item_name)
            registry[key] = entry
        if tag:
            by_tag[tag] = entry
        if item_name:
            prev = by_name.get(item_name)
            by_name[item_name] = entry if prev is None or prev is entry else None
            stripped = _stripped_name(item_name)
            if stripped:
                prev = by_stripped.get(stripped)
                # 同名去编号后对应多个不同片目：歧义，不作归属依据
                by_stripped[stripped] = entry if prev is None or prev is entry else None
        return entry
    for root in roots:
        def _onerror(e):
            raise e
        for dp, dn, fn in os.walk(root, onerror=_onerror):
            strms = [f for f in fn if f.lower().endswith(".strm")]
            if not strms:
                continue
            rel = os.path.relpath(dp, root)
            parts = [] if rel == "." else rel.split(os.sep)
            if not parts:
                continue  # 分享根直属 strm：无片目归属，不计
            # 向上定位片目：剥掉尾部季目录/预告花絮目录（R8）
            idx = len(parts) - 1
            while idx >= 0 and (SEASON_RE.match(parts[idx].strip())
                                or EXTRA_DIR_RE.match(parts[idx].strip())):
                idx -= 1
            if idx < 0:
                continue  # 只有 Season 1 这类通用目录在根下：无片目归属
            item_name = parts[idx]
            m = TMDB_ID_RE.search(item_name)
            tag = m.group(1) if m else ""
            if want_tags is not None and tag not in want_tags \
                    and item_name not in want_names \
                    and _stripped_name(item_name) not in want_stripped:
                continue  # 非本轮片目：不读 strm、不建清单
            entry = entry_for(tag, item_name)
            # A：分享产物清单懒冻结——只记片目目录，确认成功时才对该
            # 片目做清单快照（_entry_manifests），不再每轮哈希全库。
            item_dir = Path(root).joinpath(*parts[:idx + 1])
            if str(item_dir) not in entry["item_dirs"]:
                entry["item_dirs"].append(str(item_dir))
            for f in strms:
                kind = _video_kind({"name": f, "path": os.path.join(rel, f)})
                # 实际分享 STRM 才算产物；单个主文件读不到只记该片目不可读，
                # 不拖全库扫描失败（目录级读取失败仍抛异常区分，R8）；
                # 预告/花絮读不到不影响主片覆盖判定。
                try:
                    txt = (Path(dp) / f).read_text(encoding="utf-8", errors="strict")
                except Exception:
                    if kind != "extra":
                        entry["unreadable"] += 1
                    continue
                file_tags = set(TMDB_ID_RE.findall(f))
                # 与本地侧共用同一解析（A 纯数字集号/C 季号冲突/季内无法识别）
                pf = _parse_main_file(f, os.path.join(rel, f), kind)
                pkind, preason = pf["cat"], pf["reason"]
                if "play115share" not in txt or pkind == "invalid" \
                        or (file_tags and file_tags != {tag}):
                    if kind != "extra":
                        entry["invalid"] += 1
                        if pkind == "invalid" and "冲突" in preason:
                            entry["conflict"] += 1
                        elif pkind == "invalid":
                            entry["unrecognized"] += 1
                    continue
                entry["strm"] += 1
                pf["path"] = str(Path(dp) / f)
                _su = _parse_share_strm(txt)
                pf["share_code"] = (_su or {}).get("code", "")
                pf["receive_code"] = (_su or {}).get("receive", "")
                pf["url_prefix"] = (_su or {}).get("prefix", "")
                pf["share_sha"] = (_su or {}).get("sha", "")
                pf["share_size"] = (_su or {}).get("size", "")
                pf["share_filename"] = (_su or {}).get("filename", "")
                entry["files"].append(pf)
                if pkind == "extra":
                    entry["extra_strm"] += 1
                elif pkind == "ep":
                    entry["eps"] |= pf["eps"]
                elif pkind == "ep_unknown":
                    entry["eps_unknown_season"] |= pf["unknown"]
                else:
                    entry["movie_strm"] += 1
    return {"roots": roots, "by_tag": by_tag, "by_name": by_name,
            "by_stripped": by_stripped}

def _share_entry_for(name, info, state):
    """按归属找分享条目：tmdb 编号优先，其次同名，其次去编号同名
    （分享目录无编号、候选带编号时，如 片名/Season 1/）；编号冲突不用。"""
    info = info or {}
    m = TMDB_ID_RE.search(name or "")
    tmdb_id = str(info.get("tmdb_id") or (m.group(1) if m else ""))
    if tmdb_id:
        entry = state["by_tag"].get(tmdb_id)
        if entry is not None:
            return entry
    entry = state["by_name"].get(name or "")
    if entry is not None and (not tmdb_id or not entry.get("tag")
                               or entry.get("tag") == tmdb_id):
        return entry
    entry = state.get("by_stripped", {}).get(_stripped_name(name))
    if entry is not None and (not tmdb_id or not entry.get("tag")
                               or entry.get("tag") == tmdb_id):
        return entry
    return None

def local_strm_info(roots, name, index=None):
    """本地普通 strm 目录现状（R1 目标集号来源之一，旧账本无季集信息时
    以将被清理的本地集号为目标核对分享覆盖）。只读不删。"""
    out = {"exists": False, "eps": set(), "eps_unknown_season": set(),
           "movie_strm": 0, "extra_strm": 0, "strm": 0, "invalid": "",
           "files": []}
    if not roots:
        out["invalid"] = "无本地普通strm库映射，无法核对本地集号"
        return out
    hits = find_local_dirs(roots, name, index)
    if not hits:
        return out
    out["exists"] = True
    if len(hits) > 1:
        out["invalid"] = "本地普通strm匹配到%d个目录不确定，跳过不删" % len(hits)
        return out
    d = hits[0]
    # A：先冻结本地全文件清单（strm+字幕+附属，相对路径+身份/内容
    # 依据），只解析清单内 strm；确认成功后删除只认这份清单。
    try:
        out["manifest"] = _snapshot_dir(d)
    except Exception as e:
        out["invalid"] = "本地目录清单冻结失败（%s），整目录跳过不删：%s" % (e, d)
        return out
    out["dir"] = str(d)
    for item in out["manifest"]["files"]:
        rel = item["rel"]
        f = os.path.basename(rel)
        if not f.lower().endswith(".strm"):
            continue
        if True:
            p = d / rel
            if p.is_symlink():
                out["invalid"] = "本地目录含链接strm，整目录跳过不删：%s" % p
                return out
            try:
                txt = p.read_text(encoding="utf-8", errors="strict")
            except Exception:
                out["invalid"] = "本地strm不可读，整目录跳过不删：%s" % p
                return out
            if "play115share" in txt or "play115" not in txt:
                out["invalid"] = "本地strm无法确认是普通play115，整目录跳过不删：%s" % p
                return out
            kind = _video_kind({"name": f, "path": rel})
            # 与分享侧共用同一解析（A 纯数字集号/C 季号冲突/季内无法识别）：
            # 冲突或季内认不出集号的主文件整目录停清理，不退回电影计数。
            pf = _parse_main_file(f, rel, kind)
            pkind, preason = pf["cat"], pf["reason"]
            if pkind == "invalid":
                out["invalid"] = ("本地普通strm%s，整目录跳过不删：%s"
                                  % (preason, rel))
                return out
            out["strm"] += 1
            out["files"].append(pf)
            if pkind == "extra":
                out["extra_strm"] += 1
            elif pkind == "ep":
                out["eps"] |= pf["eps"]
            elif pkind == "ep_unknown":
                out["eps_unknown_season"] |= pf["unknown"]
            else:
                out["movie_strm"] += 1
    if out["strm"] == 0:
        out["invalid"] = "本地目录无已确认的普通115 STRM，整目录跳过不删：%s" % d
        return out
    diff = _verify_manifest(out["manifest"])
    if diff:
        out["invalid"] = ("本地目录确认期间有变化（%s），整目录保留"
                          "不清理，下轮重试：%s" % (diff, d))
    return out

def _fmt_eps(eps):
    return "、".join("S%02dE%02d" % (s, e) for s, e in sorted(eps)[:20])

def _prefix_compat(a, b):
    """作品名兼容：任一为空（通用名靠位置归属）或规范化后相等。
    甲电影与乙电影、长夜与远山不兼容，不能互相抵数（第三轮复查）。"""
    return not a or not b or a == b

def _per_file_uncovered(local, entry):
    """逐个本地主文件找可信对应分享产物，返回未覆盖说明或空串。
    集号文件：片名兼容的分享集号并集须覆盖其完整季集集合（合集
    逐集确认）；无季号集：片名兼容且唯一对应季或分享侧同为无季号；
    无集号主片：片名逐个对应（通用名按数量分配），不同片名不抵数。
    任一歧义返回具体路径和原因，调用方保留整目录。"""
    local_files = [f for f in (local or {}).get("files") or []
                   if f.get("cat") != "extra"]
    if not local_files:
        return ""
    share_files = [f for f in entry.get("files") or []
                   if f.get("cat") != "extra"]
    # C（第四轮复查）：同一通用产物不能同时替多部冲突作品抵数。
    # 按季集收集本地明确片名，每个片名须有独立分享文件对应
    # （同名文件或一份通用文件），通用文件数不够分配则拒清理。
    _ep_titles = {}
    for lf in local_files:
        if lf["cat"] == "ep" and lf["prefix"]:
            for ep in lf["eps"]:
                _ep_titles.setdefault(ep, set()).add(lf["prefix"])
    for ep, titles in sorted(_ep_titles.items()):
        if len(titles) < 2:
            continue
        generic = sum(1 for sf in share_files
                      if sf["cat"] == "ep" and not sf["prefix"]
                      and ep in sf["eps"])
        named = {sf["prefix"] for sf in share_files
                 if sf["cat"] == "ep" and sf["prefix"] and ep in sf["eps"]}
        need_generic = len([t for t in titles if t not in named])
        if need_generic > generic:
            return ("本地季集%s有%d部不同作品（%s），分享侧通用产物"
                    "只有%d份，同一通用产物不能替多部作品抵数，"
                    "整目录保留不清理"
                    % (_fmt_eps({ep}), len(titles),
                       "、".join(sorted(titles)), generic))
    # B（第五轮复查）：无季号集先归季再统一分配。同一集号多部不同
    # 作品时，每部须有独立分享产物（同名或一份通用），一份通用产物
    # （Season 1/01 或无季号 E01）不能替两部无季号作品同时抵数；
    # 单作品通用名、同一作品合集多集的正向路径不受影响。
    _unknown_titles = {}
    for lf in local_files:
        if lf["cat"] != "ep_unknown":
            continue
        for num in lf["unknown"]:
            seasons = {s for sf in share_files if sf["cat"] == "ep"
                       and _prefix_compat(lf["prefix"], sf["prefix"])
                       for s, e in sf["eps"] if e == num}
            share_unknown = any(
                sf["cat"] == "ep_unknown" and num in sf["unknown"]
                and _prefix_compat(lf["prefix"], sf["prefix"])
                for sf in share_files)
            if len(seasons) == 1:
                key = (next(iter(seasons)), num)
            elif share_unknown and not seasons:
                key = (None, num)
            else:
                continue  # 归季不唯一，逐文件检查会给出保留原因
            _unknown_titles.setdefault(key, set()).add(lf["prefix"])
    for (season, num), titles in sorted(
            _unknown_titles.items(), key=lambda kv: (kv[0][0] is None,
                                                     kv[0][0] or 0, kv[0][1])):
        named_titles = {t for t in titles if t}
        if len(named_titles) < 2:
            continue
        # 通用/同名产物池：归季后的季集产物与无季号产物都可分配
        generic = sum(1 for sf in share_files if not sf["prefix"] and (
            (season is not None and sf["cat"] == "ep"
             and (season, num) in sf["eps"])
            or (sf["cat"] == "ep_unknown" and num in sf["unknown"])))
        named = {sf["prefix"] for sf in share_files if sf["prefix"] and (
            (season is not None and sf["cat"] == "ep"
             and (season, num) in sf["eps"])
            or (sf["cat"] == "ep_unknown" and num in sf["unknown"]))}
        need_generic = len([t for t in named_titles if t not in named])
        if need_generic > generic:
            return ("本地无季号集号E%02d有%d部不同作品（%s），分享侧"
                    "通用产物只有%d份，同一通用产物不能替多部作品抵数，"
                    "整目录保留不清理"
                    % (num, len(named_titles),
                       "、".join(sorted(named_titles)), generic))
    share_movie_used = set()
    # 片名明确的电影先分配，通用名后分配防抢占
    ordered = sorted(local_files,
                     key=lambda f: 0 if f["cat"] == "movie" and f["prefix"] else 1)
    for lf in ordered:
        if lf["cat"] == "ep":
            covered = set()
            for sf in share_files:
                if sf["cat"] == "ep" and _prefix_compat(lf["prefix"], sf["prefix"]):
                    covered |= sf["eps"]
            missing = lf["eps"] - covered
            if missing:
                return ("本地主文件「%s」季集%s无片名兼容的分享STRM覆盖"
                        "（缺%s），整目录保留不清理"
                        % (lf["rel"], _fmt_eps(lf["eps"]), _fmt_eps(missing)))
        elif lf["cat"] == "ep_unknown":
            for num in sorted(lf["unknown"]):
                seasons = {s for sf in share_files
                           if sf["cat"] == "ep"
                           and _prefix_compat(lf["prefix"], sf["prefix"])
                           for s, e in sf["eps"] if e == num}
                share_unknown = any(
                    sf["cat"] == "ep_unknown" and num in sf["unknown"]
                    and _prefix_compat(lf["prefix"], sf["prefix"])
                    for sf in share_files)
                if len(seasons) != 1 and not share_unknown:
                    return ("本地主文件「%s」集号E%02d无季号，分享侧无片名"
                            "兼容的唯一对应，整目录保留不清理"
                            % (lf["rel"], num))
        elif lf["cat"] == "movie":
            hit = None
            for i, sf in enumerate(share_files):
                if i in share_movie_used or sf["cat"] != "movie":
                    continue
                if lf["prefix"] and sf["prefix"] != lf["prefix"]:
                    continue
                if not lf["prefix"] and sf["prefix"]:
                    # 通用名只对应通用名/同位置产物，明确片名的分享
                    # 电影不能替通用名本地文件抵数（防甲乙混放误清）
                    continue
                hit = i
                break
            if hit is None:
                return ("本地无集号主文件「%s」在分享侧无同片名对应产物"
                        "（不同片名不抵数），整目录保留不清理" % lf["rel"])
            share_movie_used.add(hit)
    return ""


def _entry_manifests(entry):
    """确认成功时才冻结该片目分享产物清单（懒清单，缓存于 entry）。"""
    if not entry.get("manifests"):
        for d in entry.get("item_dirs") or []:
            try:
                entry["manifests"][d] = _snapshot_dir(d, only_ext="strm")
            except Exception as e:
                entry["manifests"][d] = {"dir": d, "files": [], "dirs": [],
                                         "error": str(e)}
    return list((entry.get("manifests") or {}).values())

def share_confirm_detail(name, info, state, local=None):
    """R1 分享确认：验媒体类型、归属、实际分享 STRM、本次目标集号覆盖。
    目标集号=账本本次放行集号 ∪ 本地普通 strm 集号（旧账本无季集信息时
    只剩本地集号，单独覆盖）；空目录/旧季/缺集/类型不符/归属不符一律
    不确认，本地普通 strm 保留。复查 B：先核对所有主文件（目标集号、
    无季号集、无集号主文件、媒体类型）再统一返回成功，混放无法确认
    归属的主文件保留整目录。中断对账与正式清理共用本函数。
    返回 (是否确认, 说明)。"""
    info = info or {}
    if local and local.get("invalid"):
        return False, local["invalid"]
    entry = _share_entry_for(name, info, state)
    if entry is None:
        if not state.get("roots"):
            return False, "分享库尚不存在/未定位到分享目录，产物未确认"
        return False, "分享侧未找到同编号/同名片目（空目录或尚未生成），产物未确认"
    if entry["strm"] == 0:
        if entry.get("unreadable"):
            return False, "分享侧STRM不可读（%d个），产物未确认" % entry["unreadable"]
        if entry.get("conflict"):
            return False, ("分享侧%d个主STRM文件名季号与所在季目录冲突，"
                           "不计覆盖，产物未确认" % entry["conflict"])
        if entry.get("unrecognized"):
            return False, ("分享侧%d个季目录内主STRM无法识别集号，"
                           "不按电影计数，产物未确认" % entry["unrecognized"])
        return False, "分享侧目录无实际分享STRM（空目录或内容不是play115share），产物未确认"
    target_eps = set()
    for pair in info.get("eps") or []:
        try:
            s, e = int(pair[0]), int(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        if s >= 0 and e >= 1:
            target_eps.add((s, e))
    if local:
        target_eps |= _local_eps_for(info, local)
    unknown_eps = set() if _partial_seasons(info) else ((local or {}).get("eps_unknown_season") or set())
    for num in sorted(unknown_eps):
        seasons = {s for s, e in entry["eps"] if e == num}
        if len(seasons) != 1:
            return False, ("本地集号E%02d无季号，分享侧无法唯一对应"
                           "（对应季%s），产物未确认"
                           % (num, "、".join("S%02d" % s for s in sorted(seasons)) or "无"))
    media_type = info.get("type") or ""
    local_movie = 0 if _partial_seasons(info) else ((local or {}).get("movie_strm") or 0)
    # B：所有主文件先核对完才允许成功——目标集号、无季号集、无集号
    # 主文件、媒体类型任一未覆盖/冲突都保留整目录，不提前成功。
    if media_type == "电影" and (target_eps or unknown_eps):
        what = _fmt_eps(target_eps) or "、".join(
            "E%02d" % n for n in sorted(unknown_eps))
        return False, "账本记为电影但目标含集号（%s），类型冲突产物未确认" % what
    if target_eps:
        missing = target_eps - entry["eps"]
        if missing:
            return False, ("分享STRM未覆盖本次目标集号，缺%s"
                           "（分享侧已有%s%s），旧季/缺集/不可读不算本次完成"
                           % (_fmt_eps(missing),
                              _fmt_eps(entry["eps"]) or "无集号STRM",
                              "，另有%d个不可读" % entry["unreadable"]
                              if entry.get("unreadable") else ""))
    _local_for_confirm = local
    if _partial_seasons(info) and local:
        _seasons = _partial_seasons(info)
        _local_for_confirm = dict(local)
        _local_for_confirm["files"] = [
            f for f in local.get("files") or []
            if f.get("cat") == "ep"
            and f.get("eps") and {s for s, _ in f["eps"]} <= _seasons]
    uncovered = _per_file_uncovered(_local_for_confirm, entry)
    def _ok(desc):
        # A：确认清单随 local 返回，删除阶段只用清单并复核分享产物
        if local is not None:
            local["confirmed_manifest"] = local.get("manifest")
            local["confirmed_share_manifest"] = _entry_manifests(entry)
        return True, desc
    if uncovered:
        return False, uncovered
    if local_movie > entry["movie_strm"]:
        return False, ("本地还有%d个无集号主STRM，分享侧只有%d个，"
                       "无法确认归属覆盖，整目录保留不清理"
                       % (local_movie, entry["movie_strm"]))
    if target_eps:
        return _ok("分享STRM已覆盖本次目标集号（%s）" % _fmt_eps(target_eps))
    if unknown_eps:
        return _ok("分享STRM已覆盖本地无季号集号（%s）" % (
            "、".join("E%02d" % n for n in sorted(unknown_eps))))
    if media_type == "剧集":
        if not entry["eps"]:
            return False, "账本记为剧集但分享侧无集号STRM，类型不符产物未确认"
        local_count = (local or {}).get("strm") or 0
        if entry["strm"] < local_count:
            return False, ("分享STRM个数%d少于本地普通STRM个数%d，"
                           "覆盖不足不清理" % (entry["strm"], local_count))
        return _ok("分享侧已有剧集STRM（%s）" % _fmt_eps(entry["eps"]))
    # 电影，或旧账本无类型/季集信息且本地也无集号：须有无集号分享STRM，
    # 分享侧只有旧季集号STRM不算电影/本次产物。
    if entry["movie_strm"] == 0:
        return False, ("分享侧只有集号STRM（%s）、无电影STRM，"
                       "与本次无集号目标类型不符，产物未确认"
                       % (_fmt_eps(entry["eps"]) or "无"))
    return _ok("分享侧已有实际分享STRM（无集号%d个）" % entry["movie_strm"])

# ---------- 自有分享优先（v0.3.19） ----------
# 分享侧定位复用现有路径映射：STRM_BASES（/app/strm、宿主 strm）下固定
# 目录名 分享影视库/分享strm待整理/分享strm未识别（share_roots），不新增
# 配置；Emby 侧 /strm、本机 /app/strm 设置不用动。网盘侧本地普通 strm
# 仍按 local_strm_roots 映射找（本体源目录名/manual 组），两边附属对齐。
_SHARE_STRM_RE = re.compile(
    r"^(https?://[^/]+)/play115share/([^/]+)/([^/]+)/([^/]+)/([^/]+)/([^/]+)/(.+)$")

def _parse_share_strm(txt):
    """解析分享 strm URL：play115share/分享码/提取码/fid/sha1/大小/文件名。
    认不出返回 None。分享码只在本机账本/内存比对，不进记录文案。"""
    line = (txt or "").strip().splitlines()[0].strip() if (txt or "").strip() else ""
    m = _SHARE_STRM_RE.match(line)
    if not m:
        return None
    return {"prefix": m.group(1), "code": urllib.parse.unquote(m.group(2)),
            "receive": urllib.parse.unquote(m.group(3)),
            "fid": urllib.parse.unquote(m.group(4)),
            "sha": urllib.parse.unquote(m.group(5)),
            "size": urllib.parse.unquote(m.group(6)),
            "filename": urllib.parse.unquote(m.group(7))}

def _share_snapshot_state(name, info, state):
    """放行前快照 + 是否可信。返回 (快照列表, 可信标记)。

    可信 = 分享库已定位且扫描完整：无该片目时空快照也可信（生成后
    新出现的码才是自有）；分享库未定位、该片有不可读/无效/冲突
    strm、或主文件分享码认不出时快照不完整，不可信——生成后现存的
    码可能本就是第三方，绝不凭「不在快照里」认作自有。"""
    if not state or not state.get("roots"):
        return [], False
    entry = _share_entry_for(name, info, state)
    if not entry:
        return [], True
    ok = not (entry.get("unreadable") or entry.get("invalid")
              or entry.get("conflict") or entry.get("unrecognized"))
    out = []
    for f in entry.get("files") or []:
        if f.get("cat") == "extra":
            continue
        if not f.get("share_code"):
            ok = False
            continue
        out.append({"eps": sorted([list(e) for e in f.get("eps") or []]),
                    "movie": f.get("cat") == "movie",
                    "code": f.get("share_code"), "path": f.get("path", "")})
    return out, ok

def _share_snapshot(name, info, state):
    """放行前快照分享库该片目现有引用：[{eps:[[s,e]],movie,code,path}]。
    分享侧为空/无该片目返回 []（自有优先不管，正常生成）。"""
    return _share_snapshot_state(name, info, state)[0]

def _snapshot_trusted(info):
    """账本记录的放行前快照是否可信（P0：缺快照不误认自有）。
    新记录看 share_snapshot_ok 标记（合法空快照也为 True）；旧账本
    无标记时只有非空快照算拍过，缺失/空列表一律当没拍过——现存
    分享码归属不明，不记自有、不据此清理旧引用。"""
    if not isinstance(info, dict):
        return False
    if "share_snapshot_ok" in info:
        return info.get("share_snapshot_ok") is True
    return bool(info.get("share_before"))

def _share_snap_files(ctx, code, receive):
    """115 分享清单（只读）：递归列自有分享全部文件 fid/sha/大小/文件名，
    与本体生成分享 strm 的 URL 段逐项对齐。失败抛错，调用方保留旧引用。"""
    files, seen_dirs = [], set()
    def snap(cid, offset):
        url = ("https://webapi.115.com/share/snap?" + urllib.parse.urlencode(
            {"share_code": code, "receive_code": receive, "cid": cid,
             "offset": offset, "limit": 1000}))
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0", "Referer": "https://115.com/"})
        with urllib.request.urlopen(req, timeout=30) as r:
            resp = json.load(r)
        if not isinstance(resp, dict) or resp.get("state") not in (True, 1, "true", "1"):
            raise RuntimeError("分享清单读取失败")
        data = resp.get("data") or {}
        lst = data.get("list")
        if not isinstance(lst, list):
            raise RuntimeError("分享清单格式异常")
        return lst, int(data.get("count") or len(lst))
    def walk(cid, depth, prefix=""):
        if depth > 6 or str(cid) in seen_dirs or len(files) > 5000:
            return
        seen_dirs.add(str(cid))
        offset = 0
        while True:
            lst, count = snap(cid, offset)
            for it in lst:
                if it.get("fid"):
                    # 保留所在目录路径：同轮多部合并成一个自有分享时，
                    # 靠目录里的片名/tmdb 编号区分各剧，丢了就会串剧。
                    item = dict(it)
                    item["_dir"] = prefix
                    item["_path"] = (prefix + "/" if prefix else "") + (it.get("n") or "")
                    files.append(item)
                elif it.get("cid"):
                    name = (it.get("n") or "").strip()
                    walk(it["cid"], depth + 1,
                         (prefix + "/" + name) if prefix else name)
            offset += len(lst)
            if not lst or offset >= count:
                break
    walk(0, 0)
    return files

def _aux_of_stem(dir_path, stem):
    """同目录同名附属（字幕/mediainfo/nfo 等）：stem.ext、stem.语言.ext、
    stem-mediainfo.json。通用海报 poster.jpg 等非同名文件不带。"""
    out = []
    try:
        names = os.listdir(dir_path)
    except OSError:
        return out
    for n in names:
        if n == stem + ".strm":
            continue
        if n == stem + "-mediainfo.json" or _is_mediainfo(n) and n.startswith(stem):
            out.append(Path(dir_path) / n)
        elif n.startswith(stem + "."):
            ext = n.rsplit(".", 1)[-1].lower()
            if ext in SUB_EXTS or ext in LOCAL_CLEAN_EXTS or ext == "json":
                out.append(Path(dir_path) / n)
    return sorted(out)

def _local_aux_by_ep(local_dir):
    """网盘侧本地普通 strm 目录按集号索引附属：{(季,集): [(本地文件, 后缀)]}，
    后缀含字幕语言段/mediainfo，复制时改名与新 strm 同名对齐。电影用
    (0,0)。本地 strm 本身不复制（分享侧重建）。"""
    by_ep = {}
    if not local_dir or not Path(local_dir).is_dir():
        return by_ep
    for dp, dn, fn in os.walk(local_dir):
        for f in fn:
            if not f.lower().endswith(".strm"):
                continue
            pf = _parse_main_file(f, os.path.relpath(Path(dp) / f, local_dir))
            if pf["cat"] == "ep":
                keys = sorted(pf["eps"])
            elif pf["cat"] == "movie":
                keys = [(0, 0)]
            else:
                continue
            stem = f[:-5]
            for aux in _aux_of_stem(dp, stem):
                suffix = aux.name[len(stem):]  # .zh.srt / -mediainfo.json 等
                for k in keys:
                    by_ep.setdefault(k, []).append((aux, suffix))
    return by_ep


def cleanup_old_backups(ctx, days, dry=False):
    """删超期自有优先旧strm备份（backup-self-share/<时间-片名>），days<=0不清理。"""
    try:
        days = int(days)
    except Exception:
        days = 30
    if days <= 0:
        return 0
    root = ctx.data_dir / "backup-self-share"
    if root.is_symlink() or not root.is_dir():
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for child in list(root.iterdir()):
        try:
            if child.is_symlink() or not child.is_dir():
                continue
            if not re.match(r"^\d{14}-", child.name):
                continue  # 只删插件自建的时间戳备份目录，别的目录不动
            if child.stat().st_mtime < cutoff:
                if not dry:
                    shutil.rmtree(child)
                removed += 1
        except Exception:
            continue
    return removed

def _backup_files_outside(ctx, name, parent_name, victims):
    """旧 strm+附属备份到插件数据目录（分享库外）。同名同内容已有
    备份时复用不重复堆（等待期每轮调用也只备一份）。返回
    (备份目录, 本次新备数)。先备成功调用方才可删原文件。"""
    root_base = ctx.data_dir / "backup-self-share"
    if root_base.is_symlink():
        raise OSError("备份目录为符号链接，保留原文件")
    new_root = (root_base /
                (datetime.now(TZ).strftime("%Y%m%d%H%M%S") + "-" +
                 re.sub(r"[^\w\-]+", "_", name or "item")[:60]))
    copied, existing_root = 0, None
    for v in victims:
        v = Path(v)
        data = v.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        found = None
        if root_base.is_dir():
            # 文件名里的 [4K] 等标记是字面字符，不是 glob 字符集。
            for cand in root_base.glob("*/*/" + glob.escape(v.name)):
                try:
                    folder = cand.parent.parent
                    if (cand.name != v.name or cand.parent.name != parent_name
                            or not re.match(r"^\d{14}-", folder.name)
                            or folder.is_symlink() or cand.parent.is_symlink()):
                        continue
                    if cand.is_file() and not cand.is_symlink() \
                            and cand.stat().st_size == len(data) \
                            and hashlib.sha256(
                                cand.read_bytes()).hexdigest() == digest:
                        found = cand
                        break
                except OSError:
                    continue
        if found is not None:
            # 新一轮替换刚复用的备份必须从本次起保留完整周期。
            os.utime(found.parent.parent, None)
            existing_root = existing_root or found.parent.parent
            continue
        dest = new_root / parent_name / v.name
        if new_root.is_symlink() or dest.parent.is_symlink():
            raise OSError("备份子目录为符号链接，保留原文件")
        dest.parent.mkdir(parents=True, exist_ok=True)
        n = 1
        while dest.exists() or dest.is_symlink():
            dest = dest.with_name("%s.%d%s" % (v.stem, n, v.suffix))
            n += 1
        shutil.copy2(v, dest)
        if dest.is_symlink() or dest.read_bytes() != data:
            raise OSError("库外备份校验失败")
        copied += 1
    return (new_root if copied else (existing_root or new_root)), copied


def _backup_combined_waiting(ctx, name, files, target_eps, own_codes,
                             dry=False, release=None, save=None, changed=None):
    """备份合并集。只移出可信放行快照里确定的旧链接，先持久化待补集号。
    缺快照、旧码不匹配、跨目标集或仍未放行时只备份，保留原件待核对。
    """
    before = (release or {}).get("share_before") or []
    can_move = save is not None and _snapshot_trusted(release)
    combined = []
    for f in files or []:
        code = f.get("share_code") or ""
        if not code or code in (own_codes or set()) \
                or f.get("cat") != "ep":
            continue
        hit = (f.get("eps") or set()) & target_eps if target_eps \
            else (f.get("eps") or set())
        if len(hit) > 1:
            combined.append(f)
    if not combined:
        return ""
    if dry:
        return "合并集旧文件%d个将库外备份" % len(combined)
    details = []
    for f in combined:
        p = Path(f.get("path") or "")
        if not p.is_file() or p.is_symlink() or not _is_share_path(p):
            continue
        stem = p.name[:-5] if p.name.lower().endswith(".strm") else p.stem
        eps = f.get("eps") or set()
        code = f["share_code"]
        move = can_move and eps <= target_eps and any(
            b.get("code") == code
            and (not b.get("path") or Path(b["path"]) == p)
            and (not b.get("eps") or {tuple(ep) for ep in b["eps"]} == eps)
            for b in before if isinstance(b, dict))
        victims = [p] + [v for v in _aux_of_stem(p.parent, stem)
                         if v.is_file() and not v.is_symlink()]
        try:
            original = p.read_bytes()
            parsed = _parse_share_strm(original.decode("utf-8-sig"))
            if not parsed or parsed["code"] != code:
                details.append("合并集链接已变动，保留待复核")
                continue
            if _is_share_path(ctx.data_dir.resolve()):
                raise OSError("备份目录位于播放库内")
            root, copied = _backup_files_outside(
                ctx, name, p.parent.name, victims)
            if move:
                pending = {tuple(ep) for ep in release.get("pending_rebuild_eps", [])}
                release["pending_rebuild_eps"] = [list(ep) for ep in sorted(pending | eps)]
                save()
                # 备份或写账本期间本体可能刚替换了此文件。只移出已核对的
                # 原链接，绝不连带移除同目录其他版本可能共用的字幕。
                if p.is_symlink() or p.read_bytes() != original:
                    details.append("合并集链接已变动，保留待复核")
                    continue
                p.unlink()
                if changed is not None:
                    changed.append((str(p.parent), "Modified"))
        except Exception as e:
            details.append("合并集库外备份或移出失败（%s），保留待重试" % e)
            continue
        details.append(
            "合并集%s库外备份（备份%s），%s"
            % ("已" if copied else "已有", root,
               "旧链接已移出，待补自有分享" if move else "归属待核对，原件保留"))
    return "；".join(details)


_SNAP_CATEGORY_DIRS = {"剧集", "电影", "动漫", "综艺", "短剧", "电视剧",
                       "纪录片", "动画", "tv", "movie", "movies", "film",
                       "films", "影视媒体库", "分享影视库", "115网盘"}

def _release_year(label):
    # 避免把编号、纯数字片名、季集号后面的日期当成首播年。
    text = TMDB_ID_RE.sub("", label or "")
    text = re.split(r"(?i)\bS\d{1,2}E\d+|第\s*\d+\s*集", text)[0]
    years = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", text)
    if years and text.strip(" .()[]（）") != years[-1]:
        return years[-1]
    return ""


def _snap_belongs(it, own_tmdb, own_prefixes, own_year=""):
    """自有分享清单文件是否属于本片目：tmdb 编号匹配 / title 片名匹配 / False 明确别部 /
    None 认不出。同轮多部被本体合并成一个自有分享时，清单里混着
    多部剧同季同集文件，必须按目录片名/tmdb 编号过滤，认不出或
    明确别部的一律不拿来换本剧旧引用（防串剧）。"""
    fname = it.get("n") or ""
    if it.get("_dir") is not None:
        dirs = [d for d in re.split(r"[/\\]", it.get("_dir") or "") if d]
    else:
        segs = [d for d in re.split(r"[/\\]",
                it.get("_path") or it.get("path") or "") if d]
        dirs = segs[:-1] if segs else []
    tags = set()
    for seg in dirs + [fname]:
        tags.update(TMDB_ID_RE.findall(seg))
    if own_tmdb and tags and tags != {own_tmdb}:
        return False
    # 跳过季目录与分类层，取最靠近文件的片名层，避免同名上级目录干扰。
    title_dirs = [d for d in dirs if not SEASON_RE.match(d.strip())
                  and d.strip().lower() not in _SNAP_CATEGORY_DIRS
                  and not d.strip().endswith(("剧集", "电影"))]
    if own_year:
        for label in title_dirs[-1:] + [Path(fname).stem]:
            year = _release_year(label)
            if year and year != own_year:
                return False
    if own_tmdb and tags:
        return "tmdb"
    if title_dirs and own_prefixes:
        nearest = _prefix_of(title_dirs[-1])
        if nearest:
            return "title" if nearest in own_prefixes else False
    fp = _prefix_of(fname)
    if fp and own_prefixes:
        return "title" if fp in own_prefixes else False
    return None

def _snap_pick(cands, has_other):
    """同集候选 [(归属, 文件)] 选一：只用明确属于本剧的；认不出的
    仅在清单里没有任何别部文件、且该集只有一个候选时才用（单部
    分享通用名兼容）；其余返回 None，调用方留待重试不换。"""
    # 不让清单顺序决定播放文件。同一 fid 的重复记录只算一份。
    for score in ("tmdb", "title"):
        matched = {str(it.get("fid")): it for belongs, it in cands
                   if belongs == score}
        if matched:
            return next(iter(matched.values())) if len(matched) == 1 else None
    unknown = []
    seen = set()
    for belongs, it in cands:
        if belongs is None and str(it.get("fid")) not in seen:
            seen.add(str(it.get("fid")))
            unknown.append(it)
    if unknown and not has_other and len(unknown) == 1:
        return unknown[0]
    return None

def apply_self_share_priority(ctx, name, info, before, state, local, dry,
                              changed=None, own_out=None, release=None,
                              save=None, known_own=None):
    """自有优先：本体生成自有分享后，自有覆盖集数的旧引用（别人的分享）
    换成自有 strm，旧 strm+同名字幕/附属备份后删，新字幕/附属从网盘侧
    本地目录按集复制对齐重建；没覆盖的集数不动，分享侧原为空不管。
    返回 (是否已处理完, 说明)。生成未完成（认不出新分享码）返回未处理，
    下轮重试；演练只报告。"""
    before = before or []
    if not before:
        return True, ""
    entry = _share_entry_for(name, info, state) if state else None
    if not entry or not entry.get("files"):
        return False, "自有优先待分享产物生成"
    before_codes = {b.get("code") for b in before if b.get("code")}
    target_eps = set()
    for pair in (info or {}).get("eps") or []:
        try:
            target_eps.add((int(pair[0]), int(pair[1])))
        except (TypeError, ValueError, IndexError):
            continue
    if local:
        target_eps |= _local_eps_for(info, local)
    pending = {tuple(ep) for ep in (release or {}).get("pending_rebuild_eps", [])}
    target_eps |= pending
    is_movie = not target_eps
    cur = [f for f in entry["files"] if f.get("cat") != "extra"
           and f.get("share_code")]
    def _waiting_backup():
        return _backup_combined_waiting(
            ctx, name,
            [f for f in cur if f["share_code"] in before_codes],
            target_eps, known_own, dry=dry, release=release, save=save, changed=changed)
    # 自有分享码=放行前不存在、且覆盖目标集数（电影看无集号主文件）的新码
    new_files = [f for f in cur if f["share_code"] not in before_codes
                 and (f.get("cat") == "movie" if is_movie
                      else bool((f.get("eps") or set()) & target_eps))]
    if not new_files:
        detail = "自有优先待新分享生成"
        bk = _waiting_backup()
        return False, detail + ("；" + bk if bk else "")
    # 自有码按覆盖目标集数选（合集 1 个文件覆盖多集，不按文件数）；
    # 出现多个新码（双码冲突）无法确认哪个是本体生成的，一律不认、
    # 不换旧引用、不清本地，待核对（覆盖多寡不作归属依据）。
    coverage = {}
    for f in new_files:
        cov = coverage.setdefault(f["share_code"], set())
        if is_movie:
            cov.add((0, 0))
        else:
            cov |= (f.get("eps") or set()) & target_eps
    ranked = sorted(coverage.items(), key=lambda kv: len(kv[1]),
                    reverse=True)
    if len(ranked) > 1:
        detail = ("自有优先双码冲突待核对：放行后出现%d个新分享码，"
                  "无法确认自有，未认作自有、旧引用与本地普通strm保留"
                  % len(ranked))
        bk = _waiting_backup()
        return False, detail + ("；" + bk if bk else "")
    own_code, own_eps = ranked[0]
    if own_out is not None:
        own_out.append(own_code)  # 调用方记入自有码注册表（演练不记）
    template = next(f for f in new_files if f["share_code"] == own_code)
    # 旧引用：目标集数上仍指非自有分享的主文件
    olds = []
    for f in cur:
        if f["share_code"] == own_code:
            continue
        if is_movie:
            if f.get("cat") == "movie":
                olds.append((f, {(0, 0)}))
        else:
            hit = (f.get("eps") or set()) & target_eps
            if hit:
                olds.append((f, hit))
    need_eps = set()
    for _f, hit in olds:
        need_eps |= hit
    # 既无自有引用、又无旧引用可换的目标集（拆分中断/产物缺失的
    # 漏集）：下轮从自有分享清单补建，绝不报已全指自有蒙混过关。
    # 移出合并集后不再依赖旧文件。即使有一集已有自有 HDR 等版本，
    # 仍按原合并集的完整集号恢复清单中的每个标准文件。
    rebuild_eps = set() if is_movie else ((target_eps - own_eps) | pending) - need_eps
    if not olds and not rebuild_eps:
        if not is_movie and not target_eps <= own_eps:
            return False, ("自有优先待生成：自有分享未覆盖%s，"
                           "本地保留下轮重试" % _fmt_eps(target_eps - own_eps))
        return True, "自有优先：覆盖集数已全指自有分享"
    if dry:
        return True, ("[演练] 自有优先将换%s旧引用%d个为自有分享%s"
                      "（旧strm+字幕附属备份删、新附属网盘侧对齐复制）"
                      % (_fmt_eps(need_eps) if not is_movie else "电影",
                         len(olds),
                         "、补建漏集%s" % _fmt_eps(rebuild_eps)
                         if rebuild_eps else ""))
    # 自有分享文件清单：集号 -> 文件（fid/sha/大小/文件名）
    try:
        snap_files = _share_snap_files(ctx, own_code, template.get("receive_code", ""))
    except Exception as e:
        detail = "自有优先分享清单读取失败（%s），下轮重试" % e
        bk = _waiting_backup()
        return False, detail + ("；" + bk if bk else "")
    # 本片目身份：tmdb 编号 + 片名归一化集合（目录名/标题/新旧引用
    # 文件名）。合并分享里同集多文件按身份过滤，对不上不换、留重试。
    _m = TMDB_ID_RE.search(name or "")
    own_tmdb = str((info or {}).get("tmdb_id") or (_m.group(1) if _m else ""))
    own_year = _release_year(name) or str((info or {}).get("year") or "")
    own_prefixes = set()
    for _t in (name, (info or {}).get("title")):
        if _t:
            own_prefixes.add(_prefix_of(TMDB_ID_RE.sub("", str(_t))))
    for _f in new_files + [f for f, _h in olds]:
        if _f.get("path"):
            own_prefixes.add(_prefix_of(Path(_f["path"]).name))
            for _seg in Path(_f["path"]).parts:
                if TMDB_ID_RE.search(_seg):
                    own_prefixes.add(_prefix_of(TMDB_ID_RE.sub("", _seg)))
    own_prefixes.discard("")
    cand_by_ep, cand_movie, has_other = {}, [], False
    seasons = {s for s, _e in target_eps}
    for it in snap_files:
        fname = it.get("n") or ""
        if fname.rsplit(".", 1)[-1].lower() not in VIDEO_EXTS:
            continue
        belongs = _snap_belongs(it, own_tmdb, own_prefixes, own_year)
        if belongs is False:
            has_other = True
        # 带目录路径解析：季目录可补文件名缺失的季号
        pf = _parse_main_file(fname, it.get("_path") or it.get("path") or fname)
        if pf["cat"] == "ep":
            for ep in pf["eps"]:
                cand_by_ep.setdefault(ep, []).append((belongs, it))
        elif pf["cat"] == "ep_unknown" and len(seasons) == 1:
            s = next(iter(seasons))
            for n in pf["unknown"]:
                cand_by_ep.setdefault((s, n), []).append((belongs, it))
        elif pf["cat"] == "movie":
            cand_movie.append((belongs, it))
    snap_by_ep = {}
    for ep, cands in cand_by_ep.items():
        picked = _snap_pick(cands, has_other)
        if picked is not None:
            snap_by_ep[ep] = picked
    _picked_movie = _snap_pick(cand_movie, has_other)
    snap_movie = [_picked_movie] if _picked_movie is not None else []
    local_aux = _local_aux_by_ep((local or {}).get("dir"))
    backup_root = (ctx.data_dir / "backup-self-share" /
                   (datetime.now(TZ).strftime("%Y%m%d%H%M%S") + "-" +
                    re.sub(r"[^\w\-]+", "_", name or "item")[:60]))
    def _snap_url(it):
        fname = it.get("n") or ""
        return ("%s/play115share/%s/%s/%s/%s/%s/%s" % (
            template.get("url_prefix") or "http://127.0.0.1:12366",
            urllib.parse.quote(own_code, safe=""),
            urllib.parse.quote(template.get("receive_code", ""), safe=""),
            it.get("fid"), it.get("sha") or it.get("sha1") or "",
            it.get("s"), urllib.parse.quote(fname, safe="")),
            re.sub(r"\.[^.]+$", "", fname))
    def _copy_aux(parent, stem, ep):
        n = 0
        for aux, suffix in local_aux.get(ep, []):
            dest = parent / (stem + suffix)
            if not dest.exists() and aux.is_file():
                shutil.copy2(aux, dest)
                n += 1
        return n
    replaced, rebuilt, aux_copied, missing = [], [], 0, []
    for f, hit in olds:
        old_path = Path(f.get("path") or "")
        if not old_path.is_file() or old_path.is_symlink() \
                or not _is_share_path(old_path):
            missing.append(str(old_path))
            continue
        # 合集旧引用逐集拆（P1）：该文件覆盖的每一集都须能在自有
        # 清单找到对应文件才拆分。缺集时先转入库外备份和待补流程。
        built = {}  # stem -> [url, [eps]]
        miss_eps = []
        for ep in sorted(hit):
            it = snap_movie[0] if is_movie and snap_movie else snap_by_ep.get(ep)
            if not it:
                miss_eps.append(ep)
                continue
            url, stem = _snap_url(it)
            new_path = old_path.parent / (stem + ".strm")
            if new_path.exists() and new_path != old_path:
                try:
                    cur = _parse_share_strm(new_path.read_text(
                        encoding="utf-8", errors="strict"))
                except Exception:
                    cur = None
                if not cur or cur.get("code") != own_code:
                    miss_eps.append(ep)  # 同名文件非自有，不覆盖不冒认
                    continue
            built.setdefault(stem, [url, []])[1].append(ep)
        if miss_eps:
            missing.extend(_fmt_eps({ep}) if not is_movie else "电影"
                           for ep in miss_eps)
            continue
        # 先把新 strm 写到临时文件，写成再备份删旧、换名就位；
        # 写失败旧引用原样保留。
        tmps = []
        try:
            for stem, (url, _eps) in built.items():
                new_path = old_path.parent / (stem + ".strm")
                if new_path.exists() and new_path != old_path:
                    continue  # 已是自有引用（上已核码）
                tmp = old_path.parent / (".%s.strm.tmp-%d"
                                         % (stem, os.getpid()))
                tmp.write_text(url + "\n", encoding="utf-8")
                tmps.append((tmp, new_path))
        except Exception:
            for tmp, _np in tmps:
                tmp.unlink(missing_ok=True)
            raise
        # 备份旧 strm+同名字幕/附属，再删（复用附属识别，不另写一套）
        old_stem = old_path.name[:-5] if old_path.name.lower().endswith(".strm") \
            else old_path.stem
        victims = [old_path] + _aux_of_stem(old_path.parent, old_stem)
        # 库外备份（等待期已备同名同内容则复用，不重复堆）成功才删
        backup_root, _copied = _backup_files_outside(
            ctx, name, old_path.parent.name, victims)
        for v in victims:
            v.unlink()
        for tmp, new_path in tmps:
            os.replace(tmp, new_path)
        for stem, (_url, eps) in built.items():
            for ep in eps:
                replaced.append(ep)
                aux_copied += _copy_aux(old_path.parent, stem, ep)
        if changed is not None:
            changed.append((str(old_path.parent), "Modified"))
    # 漏集补建：目标集既无自有引用又无旧引用可换时，从自有清单
    # 在自有 strm 同目录补建；清单也没有就保留待重试，不报完成。
    if rebuild_eps:
        tdir = Path(template.get("path") or "").parent
        for ep in sorted(rebuild_eps):
            it = snap_by_ep.get(ep)
            if not it or not _is_share_path(tdir):
                missing.append(_fmt_eps({ep}))
                continue
            url, stem = _snap_url(it)
            new_path = tdir / (stem + ".strm")
            if new_path.exists():
                try:
                    cur = _parse_share_strm(new_path.read_text(
                        encoding="utf-8", errors="strict"))
                except Exception:
                    cur = None
                if not cur or cur.get("code") != own_code:
                    missing.append(_fmt_eps({ep}))
                    continue
            else:
                tmp = tdir / (".%s.strm.tmp-%d" % (stem, os.getpid()))
                try:
                    tmp.write_text(url + "\n", encoding="utf-8")
                    os.replace(tmp, new_path)
                except Exception:
                    tmp.unlink(missing_ok=True)
                    raise
            rebuilt.append(ep)
            aux_copied += _copy_aux(tdir, stem, ep)
            if changed is not None:
                changed.append((str(tdir), "Modified"))
    # 已是自有引用的集数缺附属时也从网盘侧补齐对齐（不覆盖已有）
    for f in new_files:
        if f["share_code"] != own_code or not f.get("path"):
            continue
        stem = Path(f["path"]).name[:-5]
        for ep in sorted(f.get("eps") or {(0, 0)}):
            aux_copied += _copy_aux(Path(f["path"]).parent, stem, ep)
    if missing and not replaced and not rebuilt:
        detail = ("自有优先未换成（缺%s），下轮重试"
                  % "、".join(missing[:5]))
        bk = _waiting_backup()
        return False, detail + ("；" + bk if bk else "")
    parts = []
    if replaced:
        parts.append("自有优先已换%s为自有分享（旧引用strm+字幕附属"
                     "备份删，备份%s）"
                     % (_fmt_eps(set(replaced)) if not is_movie else "电影",
                        backup_root))
    if rebuilt:
        parts.append("自有优先已补建漏集%s为自有分享"
                     % _fmt_eps(set(rebuilt)))
    if aux_copied:
        parts.append("新字幕附属网盘侧复制%d个" % aux_copied)
    detail = "；".join(parts) or "自有优先：覆盖集数已全指自有分享"
    if missing:
        detail += "；未换%s，下轮重试" % "、".join(missing[:5])
        bk = _waiting_backup()
        if bk:
            detail += "；" + bk
        return False, detail
    return True, detail


def _own_code_set(led):
    """已核实自有分享码集合：注册表 + 各放行记录记下的自有码。
    只认守门自己生成并确认过的码（放行前快照不存在、生成后新出现），
    不凭目录位置/文件多少/命名猜归属。"""
    out = set((led.get("own_share_codes") or {}).keys())
    for rec in (led.get("released") or {}).values():
        if isinstance(rec, dict):
            out |= {c for c in (rec.get("own_codes") or []) if c}
    return out

def _record_own_codes(led, name, info, codes):
    """把确认过的自有分享码记入注册表（只存本机账本，不进记录文案）。"""
    reg = led.setdefault("own_share_codes", {})
    m = TMDB_ID_RE.search(name or "")
    tmdb = str((info or {}).get("tmdb_id") or (m.group(1) if m else ""))
    for c in codes or []:
        if c and c not in reg:
            reg[c] = {"name": name or "", "tmdb_id": tmdb, "time": now_str()}

def _record_new_own_codes(led, name, rec, state, local=None):
    """确认生成后记自有码（P0）：只有放行前快照可信时，才把快照后
    新出现、且覆盖本次目标集数/电影的主文件分享码记为自有。
    快照缺失/不完整时现存码归属不明，一律不记——否则第三方码被
    误认自有，后续会挡自有生成、并据此清理其他旧引用。花絮/其他
    季的新码不记。返回记下的码列表。"""
    if not _snapshot_trusted(rec):
        return []
    entry = _share_entry_for(name, (rec or {}).get("info") or {}, state) \
        if state else None
    if not entry:
        return []
    before_codes = {b.get("code") for b in (rec.get("share_before") or [])
                    if isinstance(b, dict) and b.get("code")}
    target_eps = set()
    for pair in ((rec.get("info") or {}).get("eps") or []):
        try:
            target_eps.add((int(pair[0]), int(pair[1])))
        except (TypeError, ValueError, IndexError):
            continue
    if local:
        target_eps |= _local_eps_for((rec or {}).get("info") or {}, local)
    is_movie = not target_eps
    codes = set()
    for f in entry.get("files") or []:
        code = f.get("share_code")
        if not code or code in before_codes or f.get("cat") == "extra":
            continue
        if is_movie:
            if f.get("cat") == "movie":
                codes.add(code)
        elif (f.get("eps") or set()) & target_eps \
                or f.get("cat") == "ep_unknown":
            codes.add(code)
    # 双码冲突：多个新码、或已有核实自有码覆盖目标又冒出新码，
    # 无法确认哪个是本体生成的，一律不记待核对。
    if len(codes) > 1:
        return []
    own_codes = _own_code_set(led)
    for f in entry.get("files") or []:
        code = f.get("share_code")
        # 放行前已存在的自有码不冲突（补集生成新码替换旧自有引用）
        if not code or code not in own_codes or code in codes \
                or code in before_codes or f.get("cat") == "extra":
            continue
        if (is_movie and f.get("cat") == "movie") or (
                not is_movie
                and ((f.get("eps") or set()) & target_eps
                     or f.get("cat") == "ep_unknown")):
            return []
    if codes:
        _record_own_codes(led, name, rec.get("info") or {}, codes)
        rec["own_codes"] = sorted(set(rec.get("own_codes") or []) | codes)
    return sorted(codes)


def _attribution_review_reason(name, info, rec, state, led, local=None):
    """归属待核对判定（复核第1节）。返回待核对原因或空串。

    目标集/电影由可解析分享码覆盖、但归属未核实为自有时返回原因，
    调用方须：不清理普通 STRM、不写 confirmed/cleaned、不记自有、
    记录待核对并保留防重复。情形：①放行前快照缺失/不完整（旧账本
    无快照同理）现存码可能是第三方；②双码冲突（多个新码，或已有
    核实自有只覆盖一部分又冒出新码）；③可信快照下只有放行前旧码
    覆盖、自有尚未生成。
    不拦：已核实自有码全覆盖；可信快照+单一新码（确为本体生成，
    旧引用由自有优先替换）；无可解析码的旧式分享产物（R1 覆盖
    确认口径不变）；分享侧无该片目/无相关码（未确认另行处理）。"""
    rec = rec or {}
    info = info or {}
    entry = _share_entry_for(name, info, state) if state else None
    if not entry or not entry.get("files"):
        return ""
    target_eps = set()
    for pair in info.get("eps") or []:
        try:
            s, e = int(pair[0]), int(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        if s >= 0 and e >= 1:
            target_eps.add((s, e))
    if local:
        target_eps |= _local_eps_for(info, local)
    unknown_nums = set((local or {}).get("eps_unknown_season") or set())
    is_movie = (not target_eps and not unknown_nums
                and info.get("type") != "剧集")
    # 相关码 -> 覆盖（集号集合；电影记 (0,0)；无季号记 (None,集号)）
    coverage = {}
    for f in entry.get("files") or []:
        code = f.get("share_code") or ""
        if not code or f.get("cat") == "extra":
            continue
        cov = set()
        if f.get("cat") == "movie":
            if is_movie or not target_eps:
                cov.add((0, 0))
        elif f.get("cat") == "ep":
            eps = f.get("eps") or set()
            cov |= eps & target_eps if target_eps else set(eps)
            cov |= {(None, e) for s, e in eps if e in unknown_nums}
        elif f.get("cat") == "ep_unknown":
            nums = f.get("unknown") or set()
            cov |= {(None, n) for n in nums
                    if n in unknown_nums
                    or n in {e for _s, e in target_eps}
                    or not target_eps}
        if cov:
            coverage.setdefault(code, set()).update(cov)
    if not coverage:
        return ""
    own_codes = _own_code_set(led) | {
        c for c in (rec.get("own_codes") or []) if c}
    target_cov = set(target_eps) | {(None, n) for n in unknown_nums}
    if is_movie:
        target_cov = {(0, 0)}
    own_cov = set()
    for code in own_codes:
        own_cov |= coverage.get(code, set())
    if target_cov and target_cov <= own_cov:
        return ""  # 已核实自有全覆盖，归属已知
    if not _snapshot_trusted(rec):
        return ("放行前快照缺失/不完整，现存分享码归属未知待核对"
                "（未认作自有）")
    before_codes = {b.get("code") for b in (rec.get("share_before") or [])
                    if isinstance(b, dict) and b.get("code")}
    new_codes = {c for c in coverage
                 if c not in before_codes and c not in own_codes}
    own_present = bool(own_cov)
    # 快照后与新码同时冒出的核实自有码才冲突；快照前已有的自有
    # 引用被新生成替换是补集正常路径，不拦。
    own_new_present = any(c in coverage and c not in before_codes
                          for c in own_codes)
    if len(new_codes) > 1 or (new_codes and own_new_present):
        return ("双码冲突待核对：多个分享码覆盖目标且无法确认自有"
                "（未认作自有）")
    if len(new_codes) == 1:
        return ""  # 可信快照后单一新码确为本体生成
    # 无新码但已有核实自有覆盖一部分：生成已发生，等待自有优先
    # 拆分/补建完成（apply 未完成时调用方保留本地），不拦重试；
    # 已标记自有优先完成却仍未全覆盖则归属待核对。
    if own_present:
        if rec.get("self_share_done"):
            return "自有分享未集齐，旧引用归属待核对（未认作自有）"
        return ""
    # 无新码无自有：覆盖只靠放行前旧码，自有尚未生成
    if before_codes & set(coverage):
        return "自有分享尚未生成，旧引用归属待核对（未认作自有）"
    return "现存分享码归属未知待核对（未认作自有）"

# ---------- 画质洗版放行（v0.3.32） ----------
# 粒度：电影按个判，剧集按原子季判（整季比、整季放行替换，不拆集换）。
# SHA1 只判完全重复；画质按分辨率>动态范围>来源>体积阶梯比，
# 只在明显更好时放行生成新自有分享，同档小差异不洗防重复分享违规。
_Q_DYN_LABEL = {70:"DoVi P7",60:"DoVi P5",50:"DoVi P8",45:"DoVi",
                40:"HDR10+",35:"HDR Vivid",30:"HDR10",20:"HLG",10:"SDR"}
_Q_SRC_LABEL = {60:"REMUX",50:"BluRay",45:"BDRip",40:"WEB-DL",
                30:"WEBRip",20:"HDTV",10:"DVDRip"}

def _q_size(v):
    try:
        n = int(float(v))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None

def _parse_quality(name, size=None):
    """从文件名解析画质规格：分辨率/动态范围/来源，认不出为 None 不猜。
    动态范围未标注且分辨率<=1080p 按 SDR（旧命名惯例）；2160p 未标注
    动态范围不猜（HDR/SDR 都有），比较时记待复核。"""
    s = " " + re.sub(r"[^0-9a-z+]+", " ", (name or "").lower()) + " "
    res = None
    for pat, val in ((r"\b(4320p|8k)\b",4320),(r"\b(2160p|4k|uhd)\b",2160),
                     (r"\b1440p\b",1440),(r"\b(1080p|fhd)\b",1080),
                     (r"\b720p\b",720),(r"\b576p\b",576),
                     (r"\b480p\b",480),(r"\b360p\b",360)):
        if re.search(pat, s):
            res = val; break
    dyn = None
    m = re.search(r"\b(?:dovi|dolby vision|dv) p?(7|5|8)\b", s) or \
        re.search(r"\b(?:dovi|dolby vision) profile (7|5|8)\b", s)
    if m:
        dyn = {"7":70,"5":60,"8":50}[m.group(1)]
    elif re.search(r"\b(dovi|dolby vision|dv)\b", s):
        dyn = 45
    elif re.search(r"hdr10\+|hdr10plus", s):
        dyn = 40
    elif "hdr vivid" in s or "hdrvivid" in s:
        dyn = 35
    elif re.search(r"\bhdr10\b", s) or re.search(r"\bhdr\b", s):
        dyn = 30
    elif re.search(r"\bhlg\b", s):
        dyn = 20
    elif re.search(r"\bsdr\b", s):
        dyn = 10
    elif res is not None and res <= 1080:
        dyn = 10
    src = None
    for pat, val in ((r"\bremux\b",60),(r"\b(bluray|blu ray)\b",50),
                     (r"\b(bdrip|brrip)\b",45),
                     (r"\b(web dl|webdl)\b",40),(r"\bwebrip\b",30),
                     (r"\bhdtv\b",20),(r"\bdvdrip\b",10)):
        if re.search(pat, s):
            src = val; break
    parts = []
    if res: parts.append("%dp" % res)
    if dyn: parts.append(_Q_DYN_LABEL[dyn])
    if src: parts.append(_Q_SRC_LABEL[src])
    return {"res":res,"dyn":dyn,"src":src,"size":_q_size(size),
            "label":" ".join(parts) or "规格未知"}

def _quality_compare(new, old):
    """新旧规格比较：返回 (better/worse/equal/unknown, 说明)。
    明显更好才算 better：升分辨率，或同分辨率动态范围升档，或同规格
    来源升档（体积不明显更小），或同规格体积>=1.5倍（码率明显更高）。"""
    desc = "新%s vs 旧%s" % (new["label"], old["label"])
    if not new["res"] or not old["res"]:
        return "unknown", desc + "，分辨率认不出"
    if new["res"] != old["res"]:
        return ("better" if new["res"] > old["res"] else "worse"), desc
    if not new["dyn"] or not old["dyn"]:
        return "unknown", desc + "，动态范围认不出"
    if new["dyn"] != old["dyn"]:
        return ("better" if new["dyn"] > old["dyn"] else "worse"), desc
    ratio = None
    if new["size"] and old["size"]:
        ratio = new["size"] / old["size"]
    if new["src"] and old["src"] and new["src"] != old["src"]:
        if new["src"] > old["src"]:
            if ratio is not None and ratio < 0.7:
                return "unknown", desc + "，来源升档但体积明显更小"
            return "better", desc
        if ratio is not None and ratio > 1.43:
            return "unknown", desc + "，来源降档但体积明显更大"
        return "worse", desc
    if ratio is not None:
        if ratio >= 1.5 and (not new["src"] or not old["src"]):
            return "unknown", desc + "，来源未确认，不能只按体积升级"
        if ratio >= 1.5:
            return "better", desc + "，同规格体积%.1f倍" % ratio
        if ratio <= 0.67:
            return "worse", desc + "，同规格体积仅%.2f倍" % ratio
    return "equal", desc

def _q_best(items):
    """同集/电影多版本取规格最高一份（分辨率>动态>来源>体积）。"""
    return max(items, key=lambda x: (x["q"]["res"] or 0, x["q"]["dyn"] or 0,
                                     x["q"]["src"] or 0, x["q"]["size"] or 0))

def _wash_decision(name, info, entry, own_codes, videos, cand_eps, is_movie):
    """自有已集齐时的洗版判定。返回 (release/redundant/review, 说明)。
    电影按个判；剧集按原子季判：每季整季比，任一季有集更差/规格
    看不准/集号与旧版不一致，整部不放行记待复核，不拆集替换。"""
    conflict, main_videos, specials, _extras, _tags = _attribution(videos, name)
    if conflict:
        return "review", "画质洗版待复核：候选归属冲突（%s）" % conflict
    cand = []
    for v in main_videos + specials:
        pf = _parse_main_file(v.get("name") or "", v.get("path") or "")
        if pf["cat"] not in ("ep", "movie"):
            continue
        size = _q_size(v.get("size"))
        if pf["cat"] == "ep" and size and len(pf["eps"]) > 1:
            size = size // len(pf["eps"])  # 合集文件按集摊体积再比
        cand.append({"eps":pf["eps"],"cat":pf["cat"],"name":v.get("name") or "",
                     "sha":str(v.get("sha") or "").strip().lower(),
                     "q":_parse_quality(v.get("name") or "", size)})
    old = []
    for f in entry.get("files") or []:
        if f.get("share_code") not in own_codes or f.get("cat") == "extra":
            continue
        fname = f.get("share_filename") or Path(f.get("path") or "").name
        size = _q_size(f.get("share_size"))
        if f.get("cat") == "ep" and size and len(f.get("eps") or ()) > 1:
            size = size // len(f["eps"])
        old.append({"eps":f.get("eps") or set(),"cat":f.get("cat"),
                    "name":fname,
                    "sha":str(f.get("share_sha") or "").strip().lower(),
                    "q":_parse_quality(fname, size)})
    def pair_verdict(c, o):
        if c["sha"] and o["sha"] and c["sha"] == o["sha"]:
            if c["q"]["size"] and o["q"]["size"] and \
                    c["q"]["size"] != o["q"]["size"]:
                return "unknown", "SHA1相同但体积不一致"
            return "same", "与自有分享同一文件（SHA1相同）"
        # 同名不能证明文件相同。规格不足时不得据此清理监控目录。
        if (not c["sha"] or not o["sha"]) and (
                not c["q"]["size"] or not o["q"]["size"]):
            return "unknown", "缺少文件摘要和体积依据"
        return _quality_compare(c["q"], o["q"])
    if is_movie:
        cs = [c for c in cand if c["cat"] == "movie"]
        os_ = [o for o in old if o["cat"] == "movie"]
        if not cs or not os_:
            return "review", "画质洗版待复核：新旧电影文件对应不上"
        verdict, desc = pair_verdict(_q_best(cs), _q_best(os_))
        if verdict == "better":
            return "release", "画质洗版放行（电影）：%s" % desc
        if verdict == "unknown":
            return "review", "画质洗版待复核（电影）：%s" % desc
        return "redundant", "画质未升级（电影）：%s" % desc
    seasons = sorted({s for s, _e in cand_eps})
    season_descs, any_better, any_worse = [], False, False
    for season in seasons:
        eps = sorted(e for s, e in cand_eps if s == season)
        old_eps = {e for o in old for (s, e) in (o["eps"] or set())
                   if s == season}
        if old_eps != set(eps):
            return "review", ("画质洗版待复核：S%02d候选集号与旧版整季"
                              "不一致，不拆季替换" % season)
        verdicts = []
        for e in eps:
            cs = [c for c in cand if (season, e) in c["eps"]]
            os_ = [o for o in old if (season, e) in (o["eps"] or set())]
            if not cs or not os_:
                return "review", ("画质洗版待复核：S%02dE%02d新旧文件"
                                  "对应不上" % (season, e))
            verdicts.append((e,) + pair_verdict(_q_best(cs), _q_best(os_)))
        unknown = [v for v in verdicts if v[1] == "unknown"]
        if unknown:
            e, verdict, desc = unknown[0]
            return "review", ("画质洗版待复核：S%02d整季不放行，"
                              "E%02d规格看不准（%s），不拆集替换"
                              % (season, e, desc))
        if any(v[1] == "worse" for v in verdicts):
            any_worse = True
        better = [v for v in verdicts if v[1] == "better"]
        if better:
            any_better = True
            season_descs.append("S%02d整季%d集升级（%s）"
                                % (season, len(eps), better[0][2]))
        else:
            season_descs.append("S%02d整季%d集未升级（%s）"
                                % (season, len(eps), verdicts[0][2]))
    if any_better and any_worse:
        return "review", ("画质洗版待复核：整季有集升级也有集更差，"
                          "不拆集替换、不清理：" + "；".join(season_descs))
    if any_better:
        return "release", "画质洗版放行：" + "；".join(season_descs)
    return "redundant", "画质未升级：" + "；".join(season_descs)


def _partial_move_items(entries, release_seasons):
    """按季拆分要移入中转壳夹的直属项目：集齐季目录整夹移，
    直属文件按季集标记移（附属随同名主文件）。结构含糊（非季目录
    里混放行季视频）返回错误整部留监控，不猜。返回 (fid列表, 错误)。"""
    release_seasons = set(release_seasons or set())
    direct = [e for e in entries if "/" not in (e.get("path") or "")]
    videos = [e for e in entries if not e.get("is_dir")
              and e["name"].rsplit(".", 1)[-1].lower() in VIDEO_EXTS]
    move = []
    release_stems = set()
    for e in entries:
        path = e.get("path") or e["name"]
        if _season_conflict(path + ("/x" if e.get("is_dir") else ""), release_seasons):
            return [], "目录或文件季号冲突（%s），整部留监控待复核" % path
    for e in videos:
        sn = season_of_path(e.get("path") or "")
        ep = ep_of(e["name"])
        season = sn if sn is not None else (ep[0] if ep else None)
        if season in release_seasons:
            if "/" in (e.get("path") or "") and season_of_path(
                    e["path"].split("/", 1)[0] + "/x") not in release_seasons:
                return [], "非季目录混有放行季视频，结构含糊，整部留监控待复核"
            release_stems.add(e["name"].rsplit(".", 1)[0])
    for e in direct:
        if e.get("is_dir"):
            sn = season_of_path(e["name"] + "/x")
            if sn in release_seasons:
                move.append(str(e["fid"]))
            continue
        ep = ep_of(e["name"])
        stem = e["name"].rsplit(".", 1)[0]
        if ep and ep[0] in release_seasons:
            move.append(str(e["fid"]))
        elif stem in release_stems or any(
                e["name"].startswith(st + ".") for st in release_stems):
            move.append(str(e["fid"]))
    if not move:
        return [], "放行季无可移动的季目录/文件，整部留监控待复核"
    return move, ""

def _redundant_cleanup_guard(name, info, entries, videos, roots, index,
                             protected_names, protected_tags):
    """同档冗余清理护栏：候选全部视频必须恰为已被自有覆盖的集数/电影，
    无未知文件、无拆分季残留；本地普通 strm 只能含候选集数且规格不优于
    候选（本地可能是另一更好版本时不删），且 clean_local 演练能整删。
    返回 (可清理bool, 说明)。分享侧永不碰。"""
    cand_eps = {(int(a), int(b)) for a, b in (info.get("eps") or []) if a}
    if info.get("partial"):
        return False, "按季拆分片目还有未集齐季，整部保留不清理"
    all_eps = {(int(a), int(b)) for a, b in (info.get("all_eps") or []) if a}
    if cand_eps and all_eps and all_eps != cand_eps:
        return False, "候选含自有未覆盖集数，保留不清理"
    for f in entries:
        if f.get("is_dir"):
            continue
        ext = f["name"].rsplit(".", 1)[-1].lower() if "." in f["name"] else ""
        if ext not in VIDEO_EXTS and ext not in AUX_EXTS:
            return False, "含未知文件（%s），保留不清理" % f["name"]
    cand_q = {}
    if cand_eps:
        seen = set()
        for v in videos:
            pf = _parse_main_file(v.get("name") or "", v.get("path") or "")
            if pf["cat"] != "ep" or not pf["eps"] <= cand_eps:
                return False, "候选含自有未覆盖视频（%s），保留不清理" % v.get("name")
            if seen & pf["eps"]:
                return False, "同集多个版本未逐一确认，保留不清理"
            seen |= pf["eps"]
            q = _parse_quality(v.get("name") or "", _q_size(v.get("size")))
            for e in pf["eps"]:
                if e not in cand_q or _quality_compare(q, cand_q[e])[0] == "better":
                    cand_q[e] = q
        if seen != cand_eps:
            return False, "候选集数与判定不一致，保留不清理"
    else:
        if len(videos) != 1:
            return False, "多份电影文件未逐一确认，保留不清理"
        for v in videos:
            pf = _parse_main_file(v.get("name") or "", v.get("path") or "")
            if pf["cat"] != "movie":
                return False, "候选含非电影视频（%s），保留不清理" % v.get("name")
            q = _parse_quality(v.get("name") or "", _q_size(v.get("size")))
            if None not in cand_q or _quality_compare(q, cand_q[None])[0] == "better":
                cand_q[None] = q
    if roots:
        hits = find_local_dirs(roots, name, index)
        if len(hits) == 1 and not _is_share_path(hits[0]):
            for dp, _dn, fn in os.walk(hits[0]):
                for fn_ in fn:
                    if not fn_.lower().endswith(".strm"):
                        continue
                    ep = ep_of(fn_)
                    key = ep if cand_eps else None
                    if cand_eps and (not ep or ep not in cand_eps):
                        return False, "本地 strm 含候选外集数（%s），保留不清理" % fn_
                    if not cand_eps and ep:
                        return False, "本地 strm 含剧集文件（%s），保留不清理" % fn_
                    lq = _parse_quality(fn_)
                    verdict = _quality_compare(lq, cand_q.get(key) or lq)[0] \
                        if cand_q.get(key) else "unknown"
                    if verdict in ("better", "unknown"):
                        return False, ("本地 strm 规格优于候选或看不准（%s），"
                                       "保留不清理" % fn_)
    desc = clean_local(roots, name, True, index, None,
                       protected_names, protected_tags)
    if desc is not None and not desc.startswith("[演练] 将删"):
        return False, "本地普通 strm 不能整删（%s），保留不清理" % desc
    return True, desc or "无本地普通strm目录"


def complete_skip_reason(name, info, state, led, fid, self_priority=True,
                         quality_wash=True, videos=None):
    """已集齐不再生成判定（自有优先口径，v0.3.21）：
    - 自有分享（注册表核实码）已覆盖候选季集/电影：跳过，不重复生成。
    - 只有第三方/归属未知引用哪怕全集：不算集齐，照常放行生成自有
      分享（别人取消就播不成）；生成后自有优先换掉旧引用。
    - 历史账本只作归属线索、不作覆盖证明：曾全集但当前自有只剩
      一部分（另一集是第三方或已消失）时按当前自有实际覆盖判，
      照常放行补齐缺集；自有两集齐了才跳过不重复生成。旧账本
      无码且无任何自有码线索时，确认生成记录+分享库全集仍跳过
      防重复违规（归属无法核实不冒险重生成）。
    - 生成中（moved/submitted，24 小时内）仍拦防同轮重复。
    - 分享库扫描成功且确实缺集：旧记录不拦补集（R8）；扫描状态
      不明（分享库不存在）保留旧账本拦截；该片 strm 不可读保守跳过。
    - 关「自有分享优先」：旧口径，分享库全集（不分归属）就跳过。
    - 画质洗版放行（默认开）：自有已集齐时先比新旧规格，明显更好
      才放行生成新自有分享（电影按个、剧集按原子季整季比），同档/
      更差/看不准不重复生成；放行仍过下方生成中/账本防重复护栏。"""
    # 不沿用上轮判定的清理许可。
    if info is None:
        info = {}
    info.pop("redundant_cleanup", None)
    info.pop("quality_review", None)
    cand_eps = {(int(s), int(e)) for s, e in (info.get("eps") or []) if s}
    is_movie = not cand_eps and info.get("type") != "剧集"
    entry = _share_entry_for(name, info, state)
    total_complete = own_complete = False
    entry_codes = set()
    own_eps, own_movie = set(), 0
    if entry:
        own_codes = _own_code_set(led)
        for f in entry.get("files") or []:
            code = f.get("share_code") or ""
            if code:
                entry_codes.add(code)
            if code and code in own_codes and f.get("cat") != "extra":
                if f.get("cat") == "ep":
                    own_eps |= f.get("eps") or set()
                elif f.get("cat") == "movie":
                    own_movie += 1
        if cand_eps:
            total_complete = cand_eps <= entry["eps"]
            own_complete = cand_eps <= own_eps
        elif is_movie:
            total_complete = entry["movie_strm"] > 0
            own_complete = own_movie > 0
        seasons = sorted({s for s, _ in cand_eps})
        scope = ("、".join("S%02d" % s for s in seasons) if cand_eps else "电影")
        if own_complete:
            if quality_wash and self_priority and videos is not None:
                verdict, desc = _wash_decision(
                    name, info, entry, own_codes, videos, cand_eps, is_movie)
                if verdict == "release":
                    info["quality_wash"] = desc
                    # 不直接放行：落到下方生成中/账本防重复护栏再判
                elif verdict == "redundant":
                    # 同档/更差且无一集更好、无规格看不准：网盘侧这版
                    # 已被自有分享覆盖，标记冗余待清理（主流程护栏后删）。
                    info["redundant_cleanup"] = desc
                    return ("自有分享已集齐（%s），%s，不再生成新分享"
                            % (scope, desc))
                else:
                    info["quality_review"] = True
                    return ("自有分享已集齐（%s），%s，不再生成新分享"
                            % (scope, desc))
            else:
                return "自有分享已集齐（%s），不再生成新分享" % scope
        if not self_priority and total_complete:
            return "分享库已集齐（%s，共%d集 strm 已在库），不再生成新分享" % (
                scope, len(cand_eps) if cand_eps else 1)
        if entry.get("unreadable"):
            return ("分享库该片有%d个STRM不可读，判定不确定，"
                    "保守不生成新分享，修复后下一轮重试" % entry["unreadable"])
    scan_ok = bool(state.get("roots"))
    m = TMDB_ID_RE.search(name or "")
    tmdb_id = str(info.get("tmdb_id") or (m.group(1) if m else ""))
    # 本片目已知的自有码线索（注册表按编号/同名匹配）：有线索而当前
    # 自有覆盖不全（own_complete 上面已排除），历史全集不挡补集。
    known_own = set()
    for code, meta in (led.get("own_share_codes") or {}).items():
        if not code or not isinstance(meta, dict):
            continue
        if tmdb_id and str(meta.get("tmdb_id") or "") == tmdb_id:
            known_own.add(code)
        elif meta.get("name") == name or (
                meta.get("name")
                and _stripped_name(meta.get("name")) == _stripped_name(name)):
            known_own.add(code)
    own_present = bool(own_eps or own_movie)
    # 移动意图未决（中断对账待核对）：同片目候选不重复放行生成，
    # 意图解决（补记/清意图）后才按正常口径判定。
    for other_fid, rec in (led.get("pending_moves") or {}).items():
        if other_fid == fid or not isinstance(rec, dict):
            continue
        rm = TMDB_ID_RE.search(rec.get("name") or "")
        rec_tmdb = str((rec.get("info") or {}).get("tmdb_id")
                       or (rm.group(1) if rm else ""))
        if tmdb_id and rec_tmdb != tmdb_id:
            continue
        if not tmdb_id and rec.get("name") != name \
                and _stripped_name(rec.get("name")) != _stripped_name(name):
            continue
        rec_eps = {(int(s), int(e)) for s, e in
                   ((rec.get("info") or {}).get("eps") or []) if s}
        if cand_eps and rec_eps and not cand_eps <= rec_eps:
            continue
        return ("账本已有同片目移动意图待核对，保留防重复，"
                "不再生成新分享")
    for other_fid, rec in (led.get("released") or {}).items():
        if other_fid == fid or not isinstance(rec, dict):
            continue
        rm = TMDB_ID_RE.search(rec.get("name") or "")
        rec_tmdb = str((rec.get("info") or {}).get("tmdb_id")
                       or (rm.group(1) if rm else ""))
        if tmdb_id and rec_tmdb != tmdb_id:
            continue
        if not tmdb_id and rec.get("name") != name \
                and _stripped_name(rec.get("name")) != _stripped_name(name):
            continue
        rec_eps = {(int(s), int(e)) for s, e in
                   ((rec.get("info") or {}).get("eps") or []) if s}
        covers = (cand_eps <= rec_eps) if cand_eps else (not rec_eps)
        if not covers:
            continue
        stage = rec.get("stage")
        if stage in ("moved", "submitted"):
            if time.time() - int(rec.get("ts") or 0) <= 86400:
                return "账本已有同片目生成中记录（阶段 %s），不再生成新分享" % stage
            # 超24小时：分享已集齐且归属待核对（缺快照/双码/旧账本
            # 未知）仍保留防重复，不因超时重复生成；只有放行前旧码
            # 覆盖、自有确未生成时才放行重试补集（下方归属判定区分）。
            if total_complete and self_priority:
                reason = _attribution_review_reason(
                    name, info, rec, state, led)
                if reason and "尚未生成" not in reason:
                    return ("账本已有同片目归属待核对记录且分享库已集齐，"
                            "保留防重复，不再生成新分享（%s）" % reason)
                if not reason and (_snapshot_trusted(rec)
                                   or not entry_codes):
                    # 可信快照+单一新码全覆盖（或旧式无码产物全覆盖）：
                    # 本体已生成，只是清理/登记未推进，不重复生成。
                    return ("账本已有同片目生成记录且分享库已集齐，"
                            "保留防重复，不再生成新分享")
            continue
        if stage not in ("confirmed", "cleaned", None):
            continue
        # 未清理完的旧账本（无 cleaned_local）归属待核对且已集齐：
        # 保留防重复；已清理完的历史记录走下方补集口径（自有码
        # 消失/只剩一部分时照常补齐，不被未知旧引用挡住）。
        if total_complete and self_priority \
                and other_fid not in (led.get("cleaned_local") or {}):
            reason = _attribution_review_reason(
                name, info, rec, state, led)
            if reason and "尚未生成" not in reason:
                return ("账本已有同片目归属待核对记录且分享库已集齐，"
                        "保留防重复，不再生成新分享（%s）" % reason)
        rec_codes = {c for c in (rec.get("own_codes") or []) if c}
        if rec_codes:
            # 历史只作归属线索：自有码还在库但当前自有覆盖不全
            # （own_complete 上面已返回跳过），缺集照常补齐，
            # 不因账本曾全集整部跳过；自有齐了才不重复生成。
            if entry is not None or scan_ok:
                continue
            return "账本已有同片目自有生成记录，分享库状态不明，保守不重复生成"
        # 旧账本无码：有自有码线索/自有文件在库而覆盖不全时，
        # 第三方凑满的全集不算自有集齐，照常补齐；完全无自有
        # 线索时确认生成记录+全集才跳过防重复违规。
        if total_complete:
            if own_present or known_own:
                continue
            return "旧账本无自有分享码，归属待核对，暂不重复生成"
        if entry is None and not scan_ok:
            return "账本已有同片目放行记录（阶段 %s），不再生成新分享" % (stage or "旧账本")
    return ""

def cleanup_own_complete_dupes(ctx, name, info, state, led, dry,
                               cleanup_enabled=True, changed=None):
    """自有全集+第三方旧引用并存时清理旧引用（零移动零生成）：
    自有（注册表核实码）已覆盖候选季集/电影才动手；已核实第三方
    =分享码可解析、非自有码、且其全部集数已被自有覆盖的旧 strm，
    连同专属附属（同名字幕/mediainfo/nfo）备份到插件数据目录后
    移出。自有 strm、共用字幕/附属、真实视频源、通用海报永不碰；
    归属无法核实（码认不出/无季号/覆盖超出自有/不可读）只单列
    待复核不删。演练只报告，关清理不删。返回说明或空串。"""
    info = info or {}
    cand_eps = {(int(s), int(e)) for s, e in (info.get("eps") or []) if s}
    is_movie = not cand_eps and info.get("type") != "剧集"
    entry = _share_entry_for(name, info, state) if state else None
    if not entry:
        return ""
    own_codes = _own_code_set(led)
    own_eps, own_movie = set(), 0
    for f in entry.get("files") or []:
        if f.get("share_code") in own_codes and f.get("cat") != "extra":
            if f.get("cat") == "ep":
                own_eps |= f.get("eps") or set()
            elif f.get("cat") == "movie":
                own_movie += 1
    own_complete = (cand_eps <= own_eps) if cand_eps else (
        own_movie > 0 if is_movie else False)
    if not own_complete:
        return ""
    victims, review = [], []
    for f in entry.get("files") or []:
        if f.get("cat") == "extra":
            continue
        code = f.get("share_code") or ""
        fname = Path(f.get("path") or "").name or "?"
        if code and code in own_codes:
            continue  # 自有引用永不碰
        if not code:
            review.append("%s（分享码认不出）" % fname)
        elif f.get("cat") == "ep" and f.get("eps") \
                and f["eps"] <= own_eps:
            victims.append(f)
        elif f.get("cat") == "movie" and own_movie:
            victims.append(f)
        elif f.get("cat") == "ep_unknown":
            review.append("%s（无季号，覆盖无法核实）" % fname)
        else:
            review.append("%s（集数超出自有覆盖）" % fname)
    if entry.get("unreadable"):
        review.append("%d个STRM不可读" % entry["unreadable"])
    if not victims and not review:
        return ""
    # 专属附属：同名附属且不与任何保留 strm（自有/待复核/目录内
    # 其他 strm）共用才随旧引用移出；共用字幕保留。
    victim_paths = {str(Path(f.get("path") or "")) for f in victims}
    kept_stems = {}
    for f in entry.get("files") or []:
        p = Path(f.get("path") or "")
        if str(p) not in victim_paths and p.name.lower().endswith(".strm"):
            kept_stems.setdefault(str(p.parent), set()).add(p.name[:-5])
    aux_victims, shared_aux = [], 0
    for f in victims:
        p = Path(f.get("path") or "")
        stem = p.name[:-5] if p.name.lower().endswith(".strm") else p.stem
        try:
            siblings = os.listdir(p.parent)
        except OSError:
            siblings = []
        for sib in siblings:  # 目录内未入账的 strm 同样保护其附属
            if sib.lower().endswith(".strm") \
                    and str(p.parent / sib) not in victim_paths:
                kept_stems.setdefault(str(p.parent), set()).add(sib[:-5])
        for aux in _aux_of_stem(p.parent, stem):
            if aux.suffix.lower().lstrip(".") in VIDEO_EXTS \
                    or aux.name.lower().endswith(".strm"):
                continue  # 视频源/strm 本体不作附属删
            # 集级字幕（stem.srt/stem.语言.srt）可能被同目录保留
            # strm（stem.HDR）共用；stem.DV.zh.srt 这类更长茎名
            # 附属只属旧引用本身。
            rest = aux.name[len(stem) + 1:] if aux.name.startswith(
                stem + ".") else ""
            ep_level_sub = aux.suffix.lower().lstrip(".") in (
                SUB_EXTS | {"nfo", "jpg", "jpeg", "png", "webp"}) \
                and 1 <= len(rest.split(".")) <= 2
            shared = False
            for kept in kept_stems.get(str(p.parent), set()):
                if ((aux.name.startswith(kept + ".")
                        or aux.name == kept + "-mediainfo.json")
                        and len(kept) >= len(stem)) \
                        or (ep_level_sub and kept.startswith(stem + ".")):
                    shared = True
                    break
            if shared:
                shared_aux += 1
            elif aux not in aux_victims:
                aux_victims.append(aux)
    parts = []
    if victims:
        eps_txt = _fmt_eps(set().union(
            *[f.get("eps") or set() for f in victims])) if cand_eps else "电影"
        if dry:
            parts.append("[演练] 自有全集并存第三方旧引用%d个（%s）"
                         "将备份移出、专属附属%d个，零移动零生成"
                         % (len(victims), eps_txt, len(aux_victims)))
        elif not cleanup_enabled:
            parts.append("自有全集并存第三方旧引用%d个（%s），"
                         "清理已关保留不删" % (len(victims), eps_txt))
        else:
            backup_root = (ctx.data_dir / "backup-self-share" /
                           (datetime.now(TZ).strftime("%Y%m%d%H%M%S")
                            + "-" + re.sub(r"[^\w\-]+", "_",
                                           name or "item")[:60]))
            removed, removed_aux = 0, 0
            for f in victims:
                p = Path(f.get("path") or "")
                # 删除前复核：仍是分享侧普通文件、码仍非自有
                try:
                    cur = _parse_share_strm(
                        p.read_text(encoding="utf-8", errors="strict"))
                except Exception:
                    cur = None
                if not p.is_file() or p.is_symlink() \
                        or not _is_share_path(p) or not cur \
                        or cur.get("code") in own_codes \
                        or cur.get("code") != f.get("share_code"):
                    review.append("%s（删除前复核不符）" % p.name)
                    continue
                stem = p.name[:-5]
                mine = [p] + [a for a in aux_victims
                              if a.parent == p.parent
                              and (a.name.startswith(stem + ".")
                                   or a.name == stem + "-mediainfo.json")]
                try:
                    for v in mine:  # 先备份成功才移出
                        dest = backup_root / p.parent.name / v.name
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        n = 1
                        while dest.exists():
                            dest = dest.with_name(
                                "%s.%d%s" % (v.stem, n, v.suffix))
                            n += 1
                        shutil.copy2(v, dest)
                    for v in mine:
                        v.unlink()
                except Exception as e:
                    review.append("%s（备份移出失败：%s）" % (p.name, e))
                    continue
                removed += 1
                removed_aux += len(mine) - 1
                if changed is not None:
                    changed.append((str(p.parent), "Deleted"))
            if removed:
                parts.append("自有全集并存第三方旧引用已备份移出%d个"
                             "strm+专属附属%d个（备份%s），零移动零生成"
                             % (removed, removed_aux, backup_root))
    if shared_aux:
        parts.append("共用附属保留%d个" % shared_aux)
    if review:
        parts.append("归属无法核实待复核：%s" % "、".join(review[:8]))
    return "；".join(parts)

def share_run_result(r):
    """本体分享扫描触发回执校验。返回 (是否已接受, 说明)。
    success/state 明确为假、带 error、或响应不是对象一律不算已触发；
    只有 message 的旧式回执仍接受（本体契约未公开，不误杀）。"""
    if not isinstance(r, dict):
        return False, "本体回执不是对象（%r）" % (r,)
    if r.get("success") is False or r.get("state") is False:
        return False, str(r.get("message") or r.get("error") or "本体返回失败")
    if r.get("error"):
        return False, str(r.get("error"))
    return True, str(r.get("message") or "已接受")

def emby_post(params, path, body=None):
    cfg=emby_cfg(params); url=cfg["url"]; key=cfg["key"]
    req=urllib.request.Request(url+path, method="POST",
        data=json.dumps(body).encode() if body is not None else b"",
        headers={"Content-Type":"application/json","X-Emby-Token":key})
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()
        return r.status

def emby_flush(led, params, dry, lines):
    """批次结束时把账本累积的变化路径一次性通知Emby。返回说明或空串。
    没累积/没填密钥=零调用；失败保留累积，连续3轮失败降级全库刷新后清累积。"""
    pending=led.get("emby_pending") or []
    if not pending:
        return ""
    if not emby_cfg(params)["key"]:
        return "Emby 无密钥（插件与本体均未配），%d个变化路径只累积不通知" % len(pending)
    updates=[]; unresolved=[]
    for e in pending:
        path=e.get("path") or ""
        if e.get("share_name") and not path:
            path=find_share_dir(e["share_name"])
            if not path:
                e["tries"]=int(e.get("tries") or 0)+1
                if e["tries"]>=3:
                    roots=share_roots()
                    path=str(roots[0]) if roots else ""
                    e["type"]="Modified"
                if not path:
                    unresolved.append(e); continue
            e["path"]=path
        conv=emby_convert(path, params)
        if not conv:
            unresolved.append(e); continue
        updates.append({"Path":conv,"UpdateType":e.get("type") or "Modified"})
    # 去重
    seen=set(); uniq=[]
    for u in updates:
        k=(u["Path"],u["UpdateType"])
        if k not in seen: seen.add(k); uniq.append(u)
    if dry:
        return "[演练] 将通知 Emby 刷新%d个路径（未定位%d个），不发送" % (len(uniq),len(unresolved))
    if not uniq:
        led["emby_pending"]=unresolved
        return "Emby %d个路径未定位，保留下轮重试" % len(unresolved)
    try:
        emby_post(params,"/Library/Media/Updated",{"Updates":uniq})
    except Exception as ex:
        led["emby_fail_count"]=int(led.get("emby_fail_count") or 0)+1
        if led["emby_fail_count"]>=3:
            try:
                emby_post(params,"/Library/Refresh",None)
                led["emby_pending"]=[]; led["emby_fail_count"]=0
                return "Emby 通知连败3轮，已全库刷新一次并清累积（%d个路径）" % len(uniq)
            except Exception as ex2:
                led["emby_pending"]=pending
                return "Emby 刷新均失败（%s），保留下轮重试" % ex2
        led["emby_pending"]=pending
        return "Emby 通知失败（%s），保留%d个路径下轮重试（%d/3）" % (ex,len(pending),led["emby_fail_count"])
    led["emby_pending"]=unresolved
    led["emby_fail_count"]=0
    msg="已通知 Emby 刷新%d个变化路径" % len(uniq)
    if unresolved: msg+="；另%d个未定位保留下轮" % len(unresolved)
    return msg

def ui_table(records):
    rows = [[r.get("time",""),r.get("name",""),r.get("action",""),r.get("detail","")] for r in records[-30:][::-1]]
    return {"type":"table","label":"最近记录","headers":["时间","项目","动作","说明"],"rows":rows} if rows else {"type":"text","text":"暂无记录"}

def _reset_saved_action(context):
    """手动跑完立即检查/看记录后把保存的运行动作切回定时检查，
    防 v8.10.39 自动心跳（*/5）复用保存设置时每 5 分钟绕过
    检查间隔全量跑。只改 settings.json 的 action，其余设置不动；
    读不到/损坏不写回覆盖。"""
    try:
        doc = _page_load_doc(context, strict=True)
        params = dict(doc.get("params") or {})
        if params.get("action") == "scheduled":
            return
        params["action"] = "scheduled"
        doc["params"] = params
        path = _page_settings_path(context)
        tmp = path.with_suffix(".tmp.%s" % os.getpid())
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        pass


def run(params, context):
    ctx = Ctx(params, context)
    # 缺 action 按定时检查（心跳复用保存设置）；立即检查走侧栏
    # run_now 显式传 action=check 且不保存设置。
    action = (params or {}).get("action") or "scheduled"
    if action == "status":
        formal = load_ledger(ctx)
        formal.setdefault("judge_cache",{})
        queued_ok = sum(1 for c in formal["judge_cache"].values()
                        if c.get("result")=="ok"
                        and c.get("logic_version") in COMPATIBLE_JUDGMENTS
                        and time.time()-(c.get("judged_at") or 0) < OK_CACHE_TTL)
        msg = "记录%d条，已放行%d，排队放行%d，缓存%d，已清本地%d、115无视频%d，Emby待通知%d。上次：%s" % (
            len(formal["records"]), len(formal.get("released",{})), queued_ok, len(formal["judge_cache"]),
            len(formal.get("cleaned_local",{})), len(formal.get("cleaned_115",{})), len(formal.get("emby_pending") or []),
            datetime.fromtimestamp(formal["last_check"],TZ).strftime("%Y-%m-%d %H:%M:%S") if formal.get("last_check") else "从未")
        if formal.get("_corrupt"):
            msg = "账本损坏且无可用备份，守门已停自动移动/清理，请恢复 ledger.json.bak 或删除损坏账本后重跑。" + msg
        elif formal.get("_recovered_from_backup"):
            msg = "账本损坏，已从上一版备份恢复，下轮运行自动修复主账本。" + msg
        _reset_saved_action(context)
        return {"message":msg,"ui":[{"type":"heading","text":"完整性守门分享"},
                {"type":"alert","text":msg,"style":{"tone":"success"}},ui_table(formal["records"])]}
    lock = _LedgerLock(ctx)
    if not lock.acquire():
        # 重复执行保护：本体同插件任务不重叠 + 本地整轮互斥锁双保险，
        # 心跳/手动/旧定时计划撞车时后到一轮直接跳过，不重复放行。
        msg = "已有守门检查正在运行，本轮跳过（防两轮同时移动/删除）。"
        return {"message":msg,"ui":[{"type":"alert","text":msg,"style":{"tone":"warning"}}]}
    try:
        return _run_check(params, context, ctx)
    finally:
        lock.release()
        if action != "scheduled":
            _reset_saved_action(context)

def _run_check(params, context, ctx):
    round_start = time.time()
    round_deadline = round_start + ROUND_BUDGET_SECONDS
    pre_judge_deadline = round_start + PRE_JUDGE_BUDGET_SECONDS
    phase_marks = []  # (阶段, 耗时秒) 汇总里报，下次慢能直接定位
    _phase_t = [round_start]
    def mark_phase(name):
        now = time.time()
        phase_marks.append((name, now - _phase_t[0])); _phase_t[0] = now
    budget_hit = []  # 本轮是否因时间预算截断（剩余下轮继续）
    def over_budget():
        if time.time() > round_deadline:
            if not budget_hit: budget_hit.append(True)
            return True
        return False
    def over_pre_budget():
        # 判定前阶段预算：超了先判定放行，确认清理剩余下轮（防饿死）
        return time.time() > pre_judge_deadline
    action = (params or {}).get("action") or "scheduled"
    formal = load_ledger(ctx)
    formal.setdefault("judge_cache",{})
    if formal.get("_corrupt"):
        # G7：账本损坏且无可用备份，停自动移动/清理，不覆盖损坏文件
        msg = ("账本损坏且无可用备份（%s），停本轮不移动不删除；"
               "请恢复 ledger.json.bak，或删除损坏的 ledger.json 后重跑（已放行记录将丢失）。"
               % formal["_corrupt"])
        return {"message":msg,"ui":[{"type":"alert","text":msg,"style":{"tone":"warning"}}]}
    recovered = formal.pop("_recovered_from_backup", None)
    if not ctx.token:
        if action == "scheduled":
            return {"message":"未填 OpenAPI 令牌，心跳跳过。","ui":[{"type":"alert","text":"未填 OpenAPI 令牌，心跳跳过（到侧栏「守门分享」填令牌保存）。","style":{"tone":"warning"}}]}
        raise RuntimeError("请填 OpenAPI 令牌并保存。")
    if params.get("enabled") is False:
        return {"message":"插件已停用，本轮不检查。","ui":[{"type":"alert","text":"已停用，本轮不检查。","style":{"tone":"warning"}}]}
    dry = False  # v0.3.25 演练模式已去掉：旧保存值忽略，始终真实运行
    # G5 演练隔离：演练在账本副本上跑，放行结果/清理计时/最后检查时间不进正式账本，
    # 只把演练记录并回正式账本供查看。
    led = copy.deepcopy(formal) if dry else formal
    def save():
        if dry:
            formal["records"] = led.get("records",[])[-1000:]
            formal["dry_last_check"] = int(time.time())
            save_ledger(ctx, formal)
        else:
            save_ledger(ctx, led)
    if action == "scheduled" and not str(params.get("staging_folder_id") or "").strip():
        return {"message":"未填监控目录，心跳跳过。","ui":[{"type":"alert","text":"未填监控目录，心跳跳过（到侧栏「守门分享」填监控目录保存）。","style":{"tone":"warning"}}]}
    staging, staging_desc = resolve_staging(ctx, params.get("staging_folder_id"), led)
    # 监控目录名（片目路径与单片目监控判定用）：路径填法取最后一段，ID填法解析目录名
    raw_staging=(params.get("staging_folder_id") or "").strip().strip("/")
    if raw_staging and not raw_staging.isdigit():
        staging_name=[x.strip() for x in re.split(r"[/\\]",raw_staging) if x.strip()][-1]
    else:
        try:
            r=ctx.api("GET","/api/directory-selector/resolve?provider=115&folder_id=%s" % staging)
            staging_name=((r.get("item") or {}).get("name") or "").strip() or staging
        except Exception:
            staging_name=staging
    interval = int(params.get("interval_minutes") or 30)
    last_for_interval = formal.get("dry_last_check") if dry else formal.get("last_check")
    if action == "scheduled" and last_for_interval and time.time()-last_for_interval < interval*60:
        return {"message":"距上次检查不足%d分钟，跳过。" % interval,"ui":[{"type":"text","text":"距上次检查不足%d分钟，跳过。" % interval}]}
    target, target_src = target_folder(params)
    if not target:
        raise RuntimeError("找不到本体中转目录：请先在本体自建分享里选空目录当中转。")
    if str(staging) == str(target):
        raise RuntimeError("监控目录不能和本体中转目录相同。")
    single_item = False  # v0.3.25 单个片目开关已去掉：根目录永不整体移动
    cleanup = params.get("cleanup_enabled") is not False
    check_comp = params.get("check_completeness") is not False
    delay_min = int(params.get("cleanup_delay_minutes") or 10)
    led.pop("no_video_seen",None)  # 旧口径(连续观察)作废，改指纹无变化计时
    led["last_check"] = int(time.time())
    roots, roots_desc = local_strm_roots(ctx, params) if cleanup else ([], "")
    lines, moved = [staging_desc] + ([roots_desc] if cleanup else []), 0
    if cleanup:
        # 旧strm备份保留天数接入实际检查：0禁用、演练只报告、清理总开关管
        try:
            _bn = cleanup_old_backups(
                ctx, params.get("backup_retention_days", 30), dry=dry)
        except Exception as e:
            _bn = 0
            lines.append("旧strm备份清理失败：%s，下轮重试" % e)
        if _bn:
            _bd = ("%s旧strm备份%d份（超保留天数）"
                   % ("[演练] 将清理" if dry else "已清理", _bn))
            lines.append(_bd)
            led["records"].append({"time":now_str(),"name":"旧strm备份",
                "action":"演练清理备份" if dry else "清理备份","detail":_bd})
    if recovered:
        lines.append("账本损坏已从上一版备份恢复（%s），请核对最近记录" % recovered)
        led["records"].append({"time":now_str(),"name":"账本","action":"备份恢复",
                                "detail":"主账本损坏（%s），已从 ledger.json.bak 恢复" % recovered})
    changed=[]  # 本轮变化路径 (路径, Created/Deleted)，批次结束通知Emby
    def note_changed():
        if dry or not changed: return
        pend=led.setdefault("emby_pending",[])
        have={(e.get("path"),e.get("type")) for e in pend}
        for path,typ in changed:
            if (path,typ) not in have:
                pend.append({"path":path,"type":typ,"time":now_str()}); have.add((path,typ))
        changed.clear()
    _local_index=[None]
    def local_index():
        if _local_index[0] is None:
            _local_index[0]=build_local_index(roots) if roots else {"tag":{},"name":{}}
        return _local_index[0]
    _share_state=[None]; _share_state_err=[None]; _units_holder=[[]]
    def _wanted_share():
        tags, names, stripped = set(), set(), set()
        def add(name, info=None):
            if name:
                names.add(name); stripped.add(_stripped_name(name))
                m = TMDB_ID_RE.search(name)
                if m: tags.add(m.group(1))
            tid = str((info or {}).get("tmdb_id") or "")
            if tid: tags.add(tid)
        for u in _units_holder[0]:
            add(u.get("name"))
        for src in ("released", "pending_moves"):
            for info in (led.get(src) or {}).values():
                add((info or {}).get("name"), (info or {}).get("info"))
        return (tags, names, stripped)
    def cleanup_old_refs(name, info, state):
        # 旧分享引用由自有覆盖情况独立核实，不依赖普通目录是否可删。
        if params.get("self_share_priority") is False:
            return ""
        try:
            result = cleanup_own_complete_dupes(
                ctx, name, info, state, led, dry,
                cleanup_enabled=cleanup, changed=changed)
        except Exception as e:
            result = "第三方旧引用清理失败：%s，下轮重试" % e
        if result:
            _share_state[0] = _share_state_err[0] = None
            return "；" + result
        return ""

    def get_share_state():
        # 本轮只扫一次分享库（只读本轮涉及片目），清理确认与已集齐
        # 判定共用；扫描失败与确实缺集分开报（R8）。
        if _share_state[0] is None and _share_state_err[0] is None:
            try:
                try:
                    _share_state[0]=share_library_state(_wanted_share())
                except TypeError:
                    _share_state[0]=share_library_state()
            except Exception as e:
                _share_state_err[0]=e
        return _share_state[0], _share_state_err[0]
    _parent_cache={}  # 本轮父目录列表缓存（放行/删除复查复用）
    def stop_round(detail, name="守门检查"):
        lines.append(detail)
        led["records"].append({"time":now_str(),"name":name,"action":"停本轮","detail":detail})
        save()
        msg="守门检查停本轮："+"；".join(lines)
        return {"message":msg,"ui":[{"type":"alert","text":msg,"style":{"tone":"warning"}},ui_table(led["records"])]}
    # G2 祖先关系：监控在中转内 -> 拒绝；中转读取失败 -> 停本轮（G1）
    try:
        staging_in_target, target_items = _find_descendant(ctx, target, staging)
    except Exception as e:
        return stop_round("中转目录读取失败，本次未知，停本轮不移动不删除：%s" % e, "本体中转目录")
    if staging_in_target:
        return stop_round("监控目录在中转目录内，拒绝本轮（请把监控/中转改到互不包含的目录）。")
    # 先收集仍受监控的片目（中转在监控内在此拒绝；监控根读失败停本轮），
    # 再决定已放行/空壳的本地清理（G3：同名/同tmdb重新入库的不清）
    try:
        units, collect_stats = collect_units(ctx, staging, staging_name,
                                             single_item=single_item, target_id=target,
                                             deadline=min(round_deadline, round_start + 240))
    except RelationError as e:
        return stop_round(str(e))
    except Exception as e:
        return stop_round("监控目录读取失败，本次未知，停本轮不移动不删除：%s" % e)
    _units_holder[0] = units
    mark_phase("收集")
    # R2：中转有账本外项目（按云端ID核对归属，不凭同名认领）就告警，
    # 本轮零触发、零移动、零删除；但不阻塞整轮判定（判定结果进缓存，
    # 复核清掉账本外项目后下轮直接放行）。已知项目不因未知项目被触发扫描。
    transit_hold_moves = False
    target_ids=[str(it.get("fid") or it.get("cid") or "") for it in target_items]
    target_id_set=set(target_ids)
    known_target_ids={str(k) for k in led.get("released",{})}
    known_target_ids|={str(k) for k in led.get("pending_moves",{})}
    unknown_in_target=[it for it,tid in zip(target_items,target_ids)
                       if tid not in known_target_ids]
    if unknown_in_target:
        transit_hold_moves = True
        desc="、".join("%s（ID尾号%s）" % (it.get("n") or "?", str(it.get("fid") or it.get("cid") or "")[-4:])
                       for it in unknown_in_target[:5])
        detail=("中转目录有账本外项目%d个（%s），请复核来源；"
                "本轮零触发、零移动、零删除，判定照常%s"
                % (len(unknown_in_target),desc,"（演练同样停移动）" if dry else ""))
        lines.append(detail)
        led["records"].append({"time":now_str(),"name":"本体中转目录",
                                "action":"账本外告警","detail":detail})
    # G7 意图对账：上轮移动/删除后中断留下的意图，按云端实际状态补记或清除。
    # 归属按云端ID核对（R2），同名不同ID不认领；分享补记按 R1 确认口径。
    target_names_now={(it.get("n") or "") for it in target_items}
    unit_fids={u["fid"] for u in units}
    for fid,info in list(led.get("pending_moves",{}).items()):
        if fid in unit_fids:
            led["pending_moves"].pop(fid,None)  # 还在监控目录，移动未发生，正常判定
        elif str(fid) in target_id_set:
            led.setdefault("released",{})[fid]={
                "name":info.get("name"),"path":info.get("path"),
                "time":info.get("time") or now_str(),"stage":"moved",
                "info":info.get("info") or {},"share_before":info.get("share_before") or [],
                "detail":"移动后中断，中转目录对账补记"}
            if "share_snapshot_ok" in info:
                led["released"][fid]["share_snapshot_ok"]=info.get("share_snapshot_ok")
            if info.get("partial_seasons"):
                led["released"][fid]["unit_fid"]=info.get("unit_fid")
                led["released"][fid]["partial_seasons"]=info.get("partial_seasons")
                _rs=led.setdefault("released_seasons",{}).setdefault(
                    info.get("unit_fid") or fid,
                    {"name":info.get("name"),"seasons":[],"eps":[]})
                _rs["seasons"]=sorted(set(_rs.get("seasons") or [])
                                      | set(info.get("partial_seasons") or []))
            led["pending_moves"].pop(fid,None)
            lines.append("《%s》上轮移动后中断，已在中转目录对账补记，不重复移动" % info.get("name"))
            led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                    "action":"对账补记","detail":"移动意图与中转目录实际状态一致（按ID核对），补记已移入中转"})
        elif not target_items:
            state,state_err=get_share_state()
            if state_err is not None:
                lines.append("《%s》分享库读取失败（%s），移动结果未知，保留意图待复核"
                             % (info.get("name"),state_err))
                continue
            local=local_strm_info(roots,info.get("name",""),local_index()) if cleanup else None
            confirmed,confirm_desc=share_confirm_detail(
                info.get("name",""),info.get("info") or {},state,local)
            # 复核第1节：覆盖虽全但归属待核对（缺快照/双码/旧账本
            # 未知）不补记 confirmed、不清普通STRM，保留意图待核对
            # 并防重复生成；合并集旧文件先库外备份。
            review_reason=""
            if confirmed and params.get("self_share_priority") is not False:
                review_reason=_attribution_review_reason(
                    info.get("name",""),info.get("info") or {},info,
                    state,led,local)
            if confirmed and review_reason:
                _entry=_share_entry_for(
                    info.get("name",""),info.get("info") or {},state)
                _target={(int(s),int(e)) for s,e in
                         ((info.get("info") or {}).get("eps") or []) if s}
                if local:
                    _target|=_local_eps_for(info.get("info") or {}, local)
                _bk=_backup_combined_waiting(
                    ctx,info.get("name",""),
                    (_entry or {}).get("files") or [],_target,
                    _own_code_set(led),dry=dry)
                _detail=("归属待核对：%s，保留移动意图待核对，"
                         "普通strm不清理、不写confirmed/cleaned，"
                         "保留防重复%s"
                         % (review_reason,"；"+_bk if _bk else ""))
                lines.append("《%s》%s"%(info.get("name"),_detail))
                if not dry and time.time()-int(info.get("review_warned_at_ts") or 0) > 86400:
                    info["review_warned_at_ts"]=int(time.time())
                    led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                            "action":"归属待核对","detail":_detail})
            elif confirmed:
                led.setdefault("released",{})[fid]={
                    "name":info.get("name"),"path":info.get("path"),
                    "time":info.get("time") or now_str(),"stage":"confirmed",
                    "info":info.get("info") or {},"share_before":info.get("share_before") or [],
                    "detail":"移动后中断，分享产物已确认，对账补记"}
                if "share_snapshot_ok" in info:
                    led["released"][fid]["share_snapshot_ok"]=info.get("share_snapshot_ok")
                if info.get("partial_seasons"):
                    led["released"][fid]["unit_fid"]=info.get("unit_fid")
                    led["released"][fid]["partial_seasons"]=info.get("partial_seasons")
                    _rs=led.setdefault("released_seasons",{}).setdefault(
                        info.get("unit_fid") or fid,
                        {"name":info.get("name"),"seasons":[],"eps":[]})
                    _rs["seasons"]=sorted(set(_rs.get("seasons") or [])
                                          | set(info.get("partial_seasons") or []))
                led["pending_moves"].pop(fid,None)
                lines.append("《%s》上轮移动后中断，分享产物已确认，对账补记" % info.get("name"))
                led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                        "action":"对账补记","detail":"移动意图与分享产物实际状态一致（%s），补记已确认生成" % confirm_desc})
            else:
                lines.append("《%s》移动结果未知（%s），保留意图待复核，不重复移动"
                             % (info.get("name"),confirm_desc))
                # 与正式清理同口径记录无法确认原因（24 小时节流防刷屏）
                if not dry and time.time()-int(info.get("warned_at_ts") or 0) > 86400:
                    info["warned_at_ts"]=int(time.time())
                    led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                            "action":"分享未确认",
                                            "detail":"中断对账未确认：%s，保留移动意图待复核，不重复移动" % confirm_desc})
        else:
            lines.append("《%s》移动结果未知（监控/中转均未找到该ID），保留意图待复核，不重复移动" % info.get("name"))
    for fid,info in list(led.get("pending_deletes",{}).items()):
        if fid in unit_fids:
            led["pending_deletes"].pop(fid,None)  # 还在监控目录，删除未发生
        else:
            led.setdefault("cleaned_115",{})[fid]={
                "name":info.get("name"),"path":info.get("path"),
                "time":info.get("time") or now_str(),
                "detail":"删除后中断，监控目录已无此片目，对账补记"}
            led["pending_deletes"].pop(fid,None)
            lines.append("《%s》上轮删除后中断，已对账补记清理" % info.get("name"))
    units=[u for u in units if u["fid"] not in led.get("released",{})
           and u["fid"] not in led.get("cleaned_115",{})]
    protected_names={u["name"] for u in units}
    protected_tags=set()
    for u in units:
        m=TMDB_ID_RE.search(u["name"] or "")
        if m: protected_tags.add(m.group(1))
    # 中转还有已知项目：说明上轮扫描未完/失败。不阻塞整轮：判定、清理确认、
    # 放行照常（新放行的同轮触发扫描，触发失败下轮重试）；超900秒未触发
    # 才重新触发旧项目扫描（账本外项目时零触发，见上）。
    if target_items and not dry and not transit_hold_moves:
        if time.time() - led.get("last_trigger",0) > TRANSIT_RETRIGGER_SECONDS:
            try:
                r = ctx.api("POST","/api/115-self-share-strm/run",{})
                trig_ok, trig_msg = share_run_result(r)
            except Exception as e:
                trig_ok, trig_msg = False, "触发请求异常：%s" % e
            if trig_ok:
                led["last_trigger"] = int(time.time())
                for fid,info in led.get("released",{}).items():
                    if str(fid) in target_id_set and info.get("stage") in (None,"moved"):
                        info["stage"]="submitted"; info["submitted_at"]=now_str()
                lines.append("中转目录还有%d项，已重新触发本体扫描：%s；本轮继续判定放行，不等它"
                             % (len(target_items), trig_msg))
            else:
                lines.append("中转目录还有%d项，重新触发本体扫描失败（%s），下一轮重试触发；本轮继续判定放行，不等它"
                             % (len(target_items), trig_msg))
        else:
            lines.append("中转目录还有%d项，扫描中；本轮继续判定放行，不等它，下轮再看" % len(target_items))
        led["records"].append({"time":now_str(),"name":"本体中转目录","action":"等待","detail":lines[-1]})
    # 先按 R1 确认分享产物（类型/归属/实际分享STRM/本次目标集号覆盖），
    # 才联动清已放行片目的本地普通strm；中转未清空也照常确认（未生成的
    # 自然未确认保留）。账本外项目时零删除，跳过清理确认。
    # 空目录/旧季/缺集/读不到一律保留本地普通strm。
    if cleanup and not transit_hold_moves:
        pending_confirm=[]
        for fid,info in list(led.get("released",{}).items()):
            if over_pre_budget():
                pending_confirm.append("（判定前预算已到，剩余确认下轮继续，先判定放行）")
                break
            if fid in led.get("cleaned_local",{}): continue
            local_hits=find_local_dirs(roots, info.get("name",""), local_index()) if roots else [1]
            # 复核第1节：归属待核对（缺快照/双码冲突/旧账本未知/
            # 自有未生成）不清理普通STRM、不写confirmed/cleaned、
            # 不记自有，记录待核对并保留防重复；合并集第三方旧
            # 文件先库外备份。已核实自有全覆盖/单一新码不拦。
            if params.get("self_share_priority") is not False:
                _state,_state_err=get_share_state()
                if _state_err is None:
                    _local=(local_strm_info(roots,info.get("name",""),
                                            local_index())
                            if roots and local_hits else None)
                    _reason=_attribution_review_reason(
                        info.get("name",""),info.get("info") or {},
                        info,_state,led,_local)
                    if _reason:
                        _entry=_share_entry_for(
                            info.get("name",""),info.get("info") or {},
                            _state)
                        _target={(int(s),int(e)) for s,e in
                                 ((info.get("info") or {}).get("eps")
                                  or []) if s}
                        if _local:
                            _target|=_local_eps_for(info.get("info") or {}, _local)
                        _bk=_backup_combined_waiting(
                            ctx,info.get("name",""),
                            (_entry or {}).get("files") or [],_target,
                            _own_code_set(led),dry=dry,release=info,
                            save=save,changed=changed)
                        if _bk and not dry:
                            _share_state[0]=None; _share_state_err[0]=None
                        _detail=("归属待核对：%s，普通strm保留不清理、"
                                 "不写confirmed/cleaned，保留防重复%s"
                                 % (_reason,"；"+_bk if _bk else ""))
                        lines.append("《%s》%s"%(info.get("name"),_detail))
                        if not dry and time.time()-int(info.get("review_warned_at_ts") or 0) > 86400:
                            info["review_warned_at_ts"]=int(time.time())
                            led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),"action":"归属待核对","detail":_detail})
                        pending_confirm.append(info.get("name"))
                        continue
            if roots and not local_hits and not (_snapshot_trusted(info) and info.get("share_before") and not info.get("self_share_done")):
                # 无本地目录可保护：标记本地已清不每轮卡住（旧账本同理）；
                # 但生成中阶段不降级，仍按分享确认推进，防同轮重复生成被放行
                if not dry:
                    led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":"无本地普通strm目录"}
                state,state_err=get_share_state()
                if state_err is None:
                    confirmed,_desc=share_confirm_detail(
                        info.get("name",""),info.get("info") or {},state,None)
                    if confirmed:
                        if not dry:
                            _record_new_own_codes(
                                led, info.get("name",""), info, state, None)
                        info["stage"]="cleaned"
                continue
            state,state_err=get_share_state()
            local=None
            if state_err is None and params.get("self_share_priority") is not False \
                    and _snapshot_trusted(info) and info.get("share_before") \
                    and not info.get("self_share_done"):
                local=local_strm_info(roots,info.get("name",""),local_index()) if roots else None
                _own_out=[]
                try:
                    _done,_sdesc=apply_self_share_priority(
                        ctx,info.get("name",""),info.get("info") or {},
                        info.get("share_before"),state,local,dry,changed,
                        own_out=_own_out,release=info,save=save,
                        known_own=_own_code_set(led))
                except Exception as e:
                    _done,_sdesc=False,"自有优先失败：%s，旧引用保留下轮重试" % e
                if _own_out and not dry:
                    _record_own_codes(led, info.get("name",""),
                                      info.get("info") or {}, _own_out)
                    info["own_codes"]=sorted(
                        set(info.get("own_codes") or []) | set(_own_out))
                if _sdesc:
                    lines.append("《%s》%s"%(info.get("name"),_sdesc))
                    led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),"action":"演练自有优先" if dry else "自有优先","detail":_sdesc})
                if _done and not dry:
                    info["self_share_done"]=True
                    info.pop("pending_rebuild_eps",None)
                if _sdesc and not dry:
                    _share_state[0]=None; _share_state_err[0]=None
                    state,state_err=get_share_state()
                    local=None
                if not _done:
                    # 自有优先未完成（清单超时/生成未完/缺集）：本地普通
                    # strm+新字幕是重试材料，绝不按第三方覆盖提前清理，
                    # 不写 cleaned_local，下轮先核实自有再清。
                    pending_confirm.append(info.get("name"))
                    continue
            if state_err is not None:
                confirmed=False
                confirm_desc="分享库读取失败（%s），与确实缺集区分，普通strm保留下轮重试" % state_err
            else:
                if local is None:
                    local=local_strm_info(roots,info.get("name",""),local_index()) if roots else None
                confirmed,confirm_desc=share_confirm_detail(
                    info.get("name",""),info.get("info") or {},state,local)
            if not confirmed:
                pending_confirm.append(info.get("name"))
                if not dry and time.time()-int(info.get("warned_at_ts") or 0) > 86400:
                    info["warned_at_ts"]=int(time.time())
                    led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                            "action":"分享未确认",
                                            "detail":"中转已空但%s，普通strm保留待复核（阶段：%s）" % (confirm_desc,info.get("stage") or "旧账本")})
                continue
            if not dry and state_err is None:
                # P0：快照缺失/不完整时现存码归属不明，不记自有、
                # 不据此清理旧引用；可解析码覆盖已在上方归属待核对
                # 拦下不清理，此处只剩无可解析码的旧式产物。
                if _snapshot_trusted(info):
                    _record_new_own_codes(
                        led, info.get("name",""), info, state, local)
                elif not info.get("snap_note_done"):
                    info["snap_note_done"]=True
                    _note=("放行前快照缺失/不完整，现存分享码归属不明，"
                           "未认作自有、未据此清理旧引用")
                    lines.append("《%s》%s"%(info.get("name"),_note))
                    led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),"action":"自有归属未确认","detail":_note})
            if info.get("stage") in (None,"moved","submitted"):
                info["stage"]="confirmed"; info["confirmed_at"]=now_str()
            try:
                if local is not None and not local.get("confirmed_manifest"):
                    desc = ("确认清单缺失，本地整目录保留不清理，"
                            "下轮重新确认重试")
                else:
                    _only = _partial_seasons(info.get("info") or {})
                    desc = clean_local(
                        roots, info.get("name",""), dry, local_index(),
                        changed,
                        set() if _only else protected_names,
                        set() if _only else protected_tags,
                        manifest=(local or {}).get("confirmed_manifest"),
                        share_manifest=(local or {}).get(
                            "confirmed_share_manifest"),
                        only_seasons=_only or None)
            except Exception as e:
                desc = "本地清理失败：%s，下一轮重试"%e
            if desc is None:
                if not dry:
                    led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":"无本地普通strm目录"}
                    info["stage"]="cleaned"
                continue
            lines.append("《%s》%s"%(info.get("name"),desc))
            led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),"action":"演练清理本地" if dry else "清理本地","detail":desc})
            if not dry and desc.startswith("已删"):
                led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":desc}
                info["stage"]="cleaned"
        if pending_confirm:
            lines.append("%d个已放行片目分享产物未确认，普通strm保留待复核（如 %s）"
                         % (len(pending_confirm),"、".join(str(n) for n in pending_confirm[:3])))
        # 无视频已删片目的本地清理重试（删除后中断/上轮本地清理失败时补清）
        for fid,info in list(led.get("cleaned_115",{}).items()):
            if fid in led.get("cleaned_local",{}): continue
            try:
                desc = clean_local(roots, info.get("name",""), dry, local_index(), changed,
                                   protected_names, protected_tags)
            except Exception as e:
                desc = "本地清理失败：%s，下一轮重试"%e
            if desc is None:
                if not dry: led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":"无本地普通strm目录"}
                continue
            lines.append("《%s》%s"%(info.get("name"),desc))
            led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),"action":"演练清理本地" if dry else "清理本地","detail":desc})
            if not dry and desc.startswith("已删"):
                led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":desc}
    # 空壳清理：只清网盘侧已放行片目只剩mediainfo.json的目录，监控中片目受保护，分享侧不碰
    if cleanup and not transit_hold_moves and not over_pre_budget() \
            and time.time() - int(led.get("last_shell_sweep") or 0) >= SHELL_SWEEP_INTERVAL_SECONDS:
        if not dry:
            led["last_shell_sweep"] = int(time.time())
        try:
            shell_n, shell_desc = sweep_local_shells(roots, led, protected_names, protected_tags, dry, local_index(), changed)
        except Exception as e:
            shell_n, shell_desc = 0, "空壳清理失败：%s，下一轮重试" % e
        lines.append(shell_desc)
        led["records"].append({"time":now_str(),"name":"网盘侧空壳","action":"演练清理空壳" if dry else "清理空壳","detail":shell_desc})
        if not dry and shell_n:
            led["shells_cleaned_total"]=int(led.get("shells_cleaned_total") or 0)+shell_n
    _present={u["fid"] for u in units}
    led["no_video_state"]={k:v for k,v in led.get("no_video_state",{}).items() if k in _present}
    # 判定缓存清理：片目已消失且缓存超7天的删掉，防账本无限涨
    now_ts=time.time()
    led["judge_cache"]={k:v for k,v in led["judge_cache"].items()
                        if k in _present or now_ts-(v.get("judged_at") or 0) < 7*86400}
    def protected_excluding(fid):
        names={u["name"] for u in units if u["fid"]!=fid}
        tags=set()
        for u in units:
            if u["fid"]==fid: continue
            mm=TMDB_ID_RE.search(u["name"] or "")
            if mm: tags.add(mm.group(1))
        return names, tags
    target_names = { (it.get("n") or "") for it in target_items }
    # 按缓存分流：已判可放行未过期→放行队列（放行前仍复核）；留监控未过期→跳过；其余→待判定
    cache=led["judge_cache"]
    release_queue=[]   # (judged_at, unit, detail) 已判可放行，含本轮新判
    candidates=[]      # (judged_at, unit) 本轮待判定
    to_probe=[]
    stats={"judged":0,"stay":0,"novideo":0,"guard":0,"new_ok":0,"released":0,"dry_released":0,"unknown":0,"dup_complete":0,"review":0}
    def set_cache(u,result,detail,info=None,video_count=0,entries_fp=""):
        cache[u["fid"]]={"name":u["name"],"path":u["path"],"fp":u["fp"],"result":result,
                         "detail":detail,"info":info or {},"video_count":video_count,
                         "entries_fp":entries_fp,"quick_fp":u.get("_quick_fp") or "",
                         "judged_at":int(time.time()),"logic_version":LOGIC_VERSION,
                         "check_completeness":check_comp,"cleanup_enabled":cleanup,
                         "quality_wash":params.get("quality_wash") is not False}
    for u in units:
        u["fp"]=unit_fingerprint(u)
        if u.get("unknown"):
            # G1：读取失败标记未知，停止该片目移动删除，重置空目录观察
            stats["unknown"]+=1
            led.get("no_video_state",{}).pop(u["fid"],None)
            detail="目录读取失败，本次未知，不移动不删除，空目录观察已重置：%s" % u["unknown"]
            set_cache(u,"transient",detail)
            lines.append("《%s》%s"%(u["path"],detail))
            led["records"].append({"time":now_str(),"name":u["path"],"action":"读取未知","detail":detail})
            continue
        c=cache.get(u["fid"])
        if (not c or c.get("fp")!=u["fp"]
                or c.get("logic_version") not in COMPATIBLE_JUDGMENTS
                or c.get("check_completeness")!=check_comp
                or c.get("cleanup_enabled")!=cleanup
                or c.get("quality_wash")!=(params.get("quality_wash") is not False)):
            candidates.append((0,u)); continue
        result=c.get("result")
        if result=="ok" and now_ts-(c.get("judged_at") or 0) < OK_CACHE_TTL:
            release_queue.append((c.get("judged_at") or 0,u,c.get("detail") or ""))
        elif result in ("guard","stay") and now_ts-(c.get("judged_at") or 0) < (
                CACHE_TTL if result=="guard" else _stay_cache_ttl(c.get("info"))):
            if c.get("quick_fp"):
                to_probe.append(u)
            else:
                candidates.append((c.get("judged_at") or 0,u))
        else:
            # ok过期、novideo（清理计时逐轮跟）、transient（失败重试）、旧dup：重新判定
            candidates.append((c.get("judged_at") or 0,u))
    # 为本轮正式判定、放行和落盘预留至少 90 秒。
    budget = _ProbeBudget(min(round_deadline - 90, time.time() + 45))
    cache_skipped, deferred = _probe_cached(ctx, to_probe, cache, candidates, budget)
    if deferred:
        lines.append("缓存复核待续 %d 个，下轮继续，本轮不移动不删除" % deferred)
    candidates.sort(key=lambda x:(x[0],x[1]["path"]))
    judge_now=candidates[:JUDGE_PER_ROUND]
    judge_queued=len(candidates)-len(judge_now)
    def judge_videos(u, videos):
        if videos and not check_comp:
            # 关完整性只免集齐检查，R4 主视频归属护栏照常
            conflict,main_videos,specials,_extras,_tags=_attribution(videos,u["name"])
            if conflict:
                return False, conflict, {}
            _m=TMDB_ID_RE.search(u["name"] or "")
            _eps=sorted({e for e in video_eps(main_videos+specials) if e[0] is not None})
            return True, "《%s》未检查完整性，有主视频%d个直接放行" % (u["name"], len(main_videos)), {
                "title":u["name"],"tmdb_id":_m.group(1) if _m else "",
                "type":"剧集" if any(s for s,_ in _eps) else "电影",
                "eps":[[s,e] for s,e in _eps]}
        return judge(ctx, u["name"], videos, is_root=bool(u.get("is_root")),
                     path_hint=u.get("path") or "")
    def walk_unit(u):
        if u["is_dir"]:
            return ctx.walk(u["fid"])
        return [{"fid":u["fid"],"name":u["name"],"size":None,"path":u["name"],
                 "mtime":"","is_dir":False,"parent_id":u["parent_id"]}]
    # 判定阶段：每轮最多 JUDGE_PER_ROUND 个（上次判定最旧优先轮转），
    # 且受单轮时间预算封顶：到点剩余排队下轮，账本照常落盘不整轮被杀。
    for _judge_idx,(_,u) in enumerate(judge_now):
        if over_budget():
            judge_queued += len(judge_now) - _judge_idx
            lines.append("本轮时间预算已到，剩余%d个判定排队下轮" % (len(judge_now) - _judge_idx))
            break
        name,path,fid=u["name"],u["path"],u["fid"]
        stats["judged"]+=1
        try:
            entries=walk_unit(u)
        except Exception as e:
            stats["unknown"]+=1
            led.get("no_video_state",{}).pop(fid,None)
            detail="目录读取失败，本次未知，不移动不删除，空目录观察已重置：%s" % e
            set_cache(u,"transient",detail)
            lines.append("《%s》%s"%(path,detail))
            led["records"].append({"time":now_str(),"name":path,"action":"读取未知","detail":detail})
            continue
        files=[f for f in entries if not f.get("is_dir")]
        videos=[f for f in files if f["name"].rsplit(".",1)[-1].lower() in VIDEO_EXTS]
        entries_fp=content_fingerprint(name,entries)
        u["_quick_fp"]=quick_fp_from_entries(entries)
        guard=guard_reason(u,entries,videos,staging,target,single_item)
        if guard:
            stats["guard"]+=1
            set_cache(u,"guard",guard,video_count=len(videos),entries_fp=entries_fp)
            lines.append("《%s》%s"%(path,guard))
            led["records"].append({"time":now_str(),"name":path,"action":"护栏跳过","detail":guard})
            continue
        if cleanup and not videos:
            stats["novideo"]+=1
            unknown=[f for f in files if f["name"].rsplit(".",1)[-1].lower() not in AUX_EXTS]
            if unknown:
                detail="无视频但含未知文件（%s），不动"%unknown[0]["name"]
                set_cache(u,"novideo",detail,video_count=0,entries_fp=entries_fp)
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail}); continue
            fp=entries_fp
            can_del,waited,changed_fp=no_video_decide(led,fid,name,fp,time.time(),delay_min)
            what="空文件夹" if not files else "只有字幕/附属文件%d个"%len(files)
            if not can_del:
                detail="无视频（%s），%s已稳定%.0f/%d分钟，满%d分钟无变化再清理"%(
                    what,"刚有变化/新入库，重新计时；" if changed_fp else "",waited,delay_min,delay_min)
                set_cache(u,"novideo",detail,video_count=0,entries_fp=entries_fp)
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail}); continue
            if u["is_root"]:
                detail="无视频（%s），但这是监控目录本身，不删"%what
                set_cache(u,"novideo",detail,video_count=0,entries_fp=entries_fp)
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail}); continue
            if transit_hold_moves:
                detail="无视频（%s），中转账本外项目待复核，本轮不删除，下轮再试"%what
                set_cache(u,"novideo",detail,video_count=0,entries_fp=entries_fp)
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail}); continue
            if dry:
                detail="[演练] 无视频（%s），将删进115回收站并清本地普通 strm"%what
                set_cache(u,"novideo",detail,video_count=0,entries_fp=entries_fp)
                lines.append("《%s》%s"%(path,detail))
                led["records"].append({"time":now_str(),"name":path,"action":"演练清理115","detail":detail})
                try:
                    desc=clean_local(roots,name,True,local_index(),None,
                                     *protected_excluding(fid))
                    if desc: lines.append("《%s》%s"%(path,desc)); led["records"].append({"time":now_str(),"name":path,"action":"演练清理本地","detail":desc})
                except Exception as e: lines.append("本地清理演练失败：%s"%e)
                continue
            # G1 删除前独立复查：父目录ID/名称、完整内容指纹、无视频无未知文件
            try:
                parent_ok=_verify_parent(ctx,u,staging,_parent_cache)
                re_entries=walk_unit(u)
            except Exception as e:
                parent_ok=False; re_entries=None
                detail="删除前复查读取失败，本次未知，不删除，空目录观察已重置：%s" % e
            if re_entries is not None:
                re_files=[f for f in re_entries if not f.get("is_dir")]
                re_videos=[f for f in re_files if f["name"].rsplit(".",1)[-1].lower() in VIDEO_EXTS]
                re_unknown=[f for f in re_files if f["name"].rsplit(".",1)[-1].lower() not in AUX_EXTS]
                re_guard=guard_reason(u,re_entries,re_videos,staging,target,single_item)
                if not parent_ok:
                    detail="删除前复查父目录不符，不删除，空目录观察已重置"
                elif re_guard:
                    detail="删除前复查护栏拦截（%s），不删除，空目录观察已重置" % re_guard
                elif re_videos or re_unknown:
                    detail="删除前复查发现视频/未知文件，不删除，空目录观察已重置"
                elif content_fingerprint(name,re_entries)!=fp:
                    detail="删除前复查内容指纹已变，不删除，空目录观察已重置"
                else:
                    detail=""
            if detail:
                stats["unknown"]+=1
                led.get("no_video_state",{}).pop(fid,None)
                set_cache(u,"transient",detail,video_count=0)
                lines.append("《%s》%s"%(path,detail))
                led["records"].append({"time":now_str(),"name":path,"action":"读取未知","detail":detail})
                continue
            # G7：危险操作前先保存意图并落账，成功后立即记结果；
            # 请求异常结果未知时保留意图，下一轮按云端实际状态对账。
            led.setdefault("pending_deletes",{})[fid]={"name":name,"path":path,"time":now_str()}
            save()
            try:
                r=ctx.api115("POST","https://webapi.115.com/rb/delete",{"pid":u["parent_id"],"fid[]":fid})
            except Exception as e:
                detail="无视频片目删除结果未知：%s（%s），保留意图下一轮对账"%(path,e)
                set_cache(u,"transient",detail,video_count=0,entries_fp=entries_fp)
                lines.append(detail)
                led["records"].append({"time":now_str(),"name":path,"action":"清理未知","detail":detail}); continue
            if not r.get("state"):
                led["pending_deletes"].pop(fid,None)
                detail="无视频片目删除失败：%s（%s），下一轮重试"%(path,r.get("error") or r)
                set_cache(u,"transient",detail,video_count=0,entries_fp=entries_fp)
                lines.append(detail)
                led["records"].append({"time":now_str(),"name":path,"action":"清理失败","detail":detail}); continue
            detail="无视频（%s），已删进115回收站"%what
            lines.append("《%s》%s"%(path,detail))
            led["records"].append({"time":now_str(),"name":path,"action":"清理115","detail":detail})
            led.setdefault("cleaned_115",{})[fid]={"name":name,"path":path,"time":now_str(),"detail":detail}
            led["pending_deletes"].pop(fid,None)
            led.get("no_video_state",{}).pop(fid,None)
            cache.pop(fid,None)
            save()
            try:
                desc=clean_local(roots,name,False,local_index(),changed,
                                 *protected_excluding(fid))
                if desc is None:
                    led.setdefault("cleaned_local",{})[fid]={"name":name,"time":now_str(),"detail":"无本地普通strm目录"}
                elif desc:
                    lines.append("《%s》%s"%(path,desc)); led["records"].append({"time":now_str(),"name":path,"action":"清理本地","detail":desc})
                    if desc.startswith("已删"):
                        led.setdefault("cleaned_local",{})[fid]={"name":name,"time":now_str(),"detail":desc}
            except Exception as e:
                lines.append("《%s》本地清理失败：%s"%(path,e)); led["records"].append({"time":now_str(),"name":path,"action":"清理失败","detail":str(e)})
            continue
        if videos:
            led.get("no_video_state",{}).pop(fid,None)
        ok, detail, info = judge_videos(u, videos)
        if not ok:
            transient=any(k in detail for k in ("识别接口失败","识别上游失败","TMDB详情失败"))
            set_cache(u,"transient" if transient else "stay",detail,info,len(videos),entries_fp)
            stats["stay"]+=1
            led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail})
            continue
        set_cache(u,"ok",detail,info,len(videos),entries_fp)
        stats["new_ok"]+=1
        release_queue.append((cache[fid]["judged_at"],u,detail))
    mark_phase("判定前+判定")
    # 放行阶段：已判可放行排队，每轮最多 RELEASE_PER_ROUND 个（判定最早优先）。
    # G5 执行前逐个重新核对父目录、完整文件清单与季集，不沿用失效判定。
    release_queue.sort(key=lambda x:(x[0],x[1]["path"]))
    release_queued=[]; moved_fids=[]
    for _rel_idx,(judged_at,u,detail) in enumerate(release_queue):
        name,path,fid=u["name"],u["path"],u["fid"]
        if transit_hold_moves:
            release_queued.append(u); continue
        if over_budget():
            release_queued.extend(x[1] for x in release_queue[_rel_idx:])
            lines.append("本轮时间预算已到，剩余%d个放行排队下轮" % (len(release_queue) - _rel_idx))
            break
        if moved>=RELEASE_PER_ROUND:
            release_queued.append(u); continue
        try:
            parent_ok=_verify_parent(ctx,u,staging,_parent_cache)
            entries=walk_unit(u)
        except Exception as e:
            stats["unknown"]+=1
            led.get("no_video_state",{}).pop(fid,None)
            detail2="放行前复查读取失败，本次未知，不移动：%s" % e
            set_cache(u,"transient",detail2)
            lines.append("《%s》%s"%(path,detail2))
            led["records"].append({"time":now_str(),"name":path,"action":"读取未知","detail":detail2})
            continue
        if not parent_ok:
            stats["unknown"]+=1
            detail2="放行前复查父目录不符，不移动，下一轮重新判定"
            set_cache(u,"transient",detail2)
            lines.append("《%s》%s"%(path,detail2))
            led["records"].append({"time":now_str(),"name":path,"action":"读取未知","detail":detail2})
            continue
        files=[f for f in entries if not f.get("is_dir")]
        videos=[f for f in files if f["name"].rsplit(".",1)[-1].lower() in VIDEO_EXTS]
        entries_fp=content_fingerprint(name,entries)
        guard=guard_reason(u,entries,videos,staging,target,single_item)
        if guard:
            stats["guard"]+=1
            set_cache(u,"guard",guard,video_count=len(videos),entries_fp=entries_fp)
            lines.append("《%s》%s"%(path,guard))
            led["records"].append({"time":now_str(),"name":path,"action":"护栏跳过","detail":guard})
            continue
        if not videos:
            stats["stay"]+=1
            detail2="放行前复查已无视频，不移动，下一轮重新判定"
            set_cache(u,"transient",detail2,video_count=0,entries_fp=entries_fp)
            lines.append("《%s》%s"%(path,detail2))
            led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail2})
            continue
        ok, detail, info = judge_videos(u, videos)
        if not ok:
            transient=any(k in detail for k in ("识别接口失败","识别上游失败","TMDB详情失败"))
            set_cache(u,"transient" if transient else "stay",detail,info,len(videos),entries_fp)
            stats["stay"]+=1
            lines.append("《%s》放行前复查未通过：%s"%(path,detail))
            led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail})
            continue
        # 已集齐不再生成：自有分享已集齐才跳过；只有第三方全集照常
        # 生成自有（自有优先开时），分享库扫描失败保守跳过下一轮重试。
        # 分享库扫描失败判定不确定时保守跳过，下一轮重试。
        state, state_err = get_share_state()
        if state_err is not None:
            stats["unknown"]+=1
            detail2="分享库状态读取失败（%s），判定不确定，保守不生成新分享，下一轮重试" % state_err
            set_cache(u,"transient",detail2,info,len(videos),entries_fp)
            lines.append("《%s》%s"%(path,detail2))
            led["records"].append({"time":now_str(),"name":path,"action":"保守跳过","detail":detail2})
            continue
        skip_reason = complete_skip_reason(
            name, info, state, led, fid,
            self_priority=params.get("self_share_priority") is not False,
            quality_wash=params.get("quality_wash") is not False,
            videos=videos)
        if not skip_reason and info.get("quality_wash") \
                and info["quality_wash"] not in detail:
            detail = detail + "；" + info["quality_wash"]
        if skip_reason:
            detail2="《%s》%s，留监控目录不移动" % (info.get("title") or name, skip_reason)
            if "待核对" in skip_reason or "待复核" in skip_reason:
                # 不清监控目录。画质待复核时仍可独立核实并备份第三方旧引用。
                if info.get("quality_review"):
                    detail2 += cleanup_old_refs(name, info, state)
                stats["review"]+=1
                led.get("skipped_complete",{}).pop(fid,None)
                set_cache(u,"transient",detail2,info,len(videos),entries_fp)
                lines.append(detail2)
                led["records"].append({"time":now_str(),"name":path,
                                       "action":("待复核" if "待复核" in skip_reason
                                                 else "归属待核对"),
                                       "detail":detail2})
                continue
            stats["dup_complete"]+=1
            # 同档/更差冗余版清理：自有已覆盖且无一集更好、无规格看
            # 不准时，网盘侧这版只会造成双版本，护栏全过才删进115
            # 回收站并清本地普通 strm；更好版照常洗版（上方 release），
            # 后来最优版仍可洗。演练/关清理只报告保留。
            if info.get("redundant_cleanup") and not u.get("is_root"):
                if dry or not cleanup:
                    detail2 += "；同档冗余版%s保留" % (
                        "[演练] 将清理，" if dry else "清理已关，")
                else:
                    _ok_clean, _why = _redundant_cleanup_guard(
                        name, info, entries, videos, roots, local_index(),
                        *protected_excluding(fid))
                    if not _ok_clean:
                        detail2 += "；同档冗余版未清理：" + _why
                    else:
                        _local_desc = clean_local(
                            roots, name, False, local_index(), changed,
                            *protected_excluding(fid))
                        if _local_desc is not None and not _local_desc.startswith("已删"):
                            detail2 += "；同档冗余版未清理：本地清理未完成（%s）" % _local_desc
                        else:
                            led.setdefault("pending_deletes",{})[fid]={
                                "name":name,"path":path,"time":now_str()}
                            save()
                            try:
                                _dr=ctx.api115("POST","https://webapi.115.com/rb/delete",
                                               {"pid":u["parent_id"],"fid[]":fid})
                            except Exception as e:
                                _dr={"state":False,"error":"结果未知：%s" % e}
                            if _dr.get("state"):
                                led["pending_deletes"].pop(fid,None)
                                led.setdefault("cleaned_115",{})[fid]={
                                    "name":name,"path":path,"time":now_str(),
                                    "detail":"同档冗余版已删进115回收站"}
                                if _local_desc:
                                    led.setdefault("cleaned_local",{})[fid]={
                                        "name":name,"time":now_str(),
                                        "detail":_local_desc}
                                cache.pop(fid,None)
                                led.get("skipped_complete",{}).pop(fid,None)
                                detail2 += cleanup_old_refs(name, info, state)
                                detail2 += "；同档冗余版已清理（115回收站+本地普通strm）"
                                lines.append(detail2)
                                led["records"].append({"time":now_str(),"name":path,
                                                        "action":"同档冗余清理","detail":detail2})
                                save()
                                continue
                            detail2 += "；同档冗余版115删除失败（%s），下轮重试" % (
                                _dr.get("error") or _dr)
            # 自有全集跳过生成时，顺带清理并存的第三方旧引用
            # （备份移出，零移动零生成）；演练只报告、关清理不删。
            detail2 += cleanup_old_refs(name, info, state)
            set_cache(u,"stay",detail2,info,len(videos),entries_fp)
            led.setdefault("skipped_complete",{})[fid]={
                "name":name,"path":path,"time":now_str(),"detail":detail2}
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":path,
                                    "action":"保守跳过" if "保守" in skip_reason else "已集齐跳过",
                                    "detail":detail2})
            continue
        set_cache(u,"ok",detail,info,len(videos),entries_fp)
        if name in target_names:
            detail2="《%s》中转目录已有同名，留监控防冲突" % path
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail2})
            release_queued.append(u); continue
        if dry:
            moved+=1; stats["dry_released"]+=1
            lines.append("[演练] %s（%s），将移入中转目录"%(detail,path))
            led["records"].append({"time":now_str(),"name":path,"action":"演练放行","detail":detail})
            continue
        # G7：移动前保存意图并落账；请求异常结果未知保留意图下一轮对账
        _before,_snap_ok=_share_snapshot_state(name,info,state)
        _seasons=_partial_seasons(info)
        if _seasons:
            # 按季拆分：中转建同名壳夹，只移集齐季，未集齐季留监控。
            _done_seasons=set((led.get("released_seasons") or {}).get(fid,{}).get("seasons") or [])
            if _seasons <= _done_seasons and not info.get("quality_wash"):
                detail2="《%s》%s已按季放行过，防重复不生成" % (
                    name,"、".join("S%02d"%x for x in sorted(_seasons)))
                set_cache(u,"stay",detail2,info,len(videos),entries_fp)
                lines.append(detail2)
                led["records"].append({"time":now_str(),"name":path,"action":"已集齐跳过","detail":detail2})
                continue
            _items,_perr=_partial_move_items(entries,_seasons)
            if _perr:
                set_cache(u,"stay",_perr,info,len(videos),entries_fp)
                stats["stay"]+=1
                lines.append("《%s》%s"%(path,_perr))
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":_perr})
                continue
            try:
                _cr=ctx.api115("POST","https://webapi.115.com/files/add",
                               {"pid":target,"cname":name})
            except Exception as e:
                detail2="中转壳夹创建结果未知：%s，下一轮重试" % e
                lines.append(detail2)
                led["records"].append({"time":now_str(),"name":path,"action":"移动未知","detail":detail2})
                continue
            _wrapper=str(_cr.get("cid") or (_cr.get("data") or {}).get("cid") or "")
            if not _cr.get("state") or not _wrapper:
                detail2="中转壳夹创建失败：%s，下一轮重试" % (_cr.get("error") or _cr)
                lines.append(detail2)
                led["records"].append({"time":now_str(),"name":path,"action":"移动失败","detail":detail2})
                release_queued.append(u); continue
            led.setdefault("pending_moves",{})[_wrapper]={
                "name":name,"path":path,"time":now_str(),"info":info,
                "share_before":_before,"share_snapshot_ok":_snap_ok,
                "unit_fid":fid,"partial_seasons":sorted(_seasons)}
            save()
            try:
                r=ctx.api115("POST","https://webapi.115.com/files/move",
                             {"fid[]":_items,"pid":_wrapper})
            except Exception as e:
                detail2="按季移动结果未知：%s（%s），保留意图下一轮对账，不重复移动" % (path, e)
                lines.append(detail2)
                led["records"].append({"time":now_str(),"name":path,"action":"移动未知","detail":detail2})
                continue
            if not r.get("state"):
                # 移动明确失败：删空壳夹防中转账本外/空扫描，删不掉保留意图
                try:
                    _dr=ctx.api115("POST","https://webapi.115.com/rb/delete",
                                   {"pid":target,"fid[]":_wrapper})
                    if _dr.get("state"):
                        led["pending_moves"].pop(_wrapper,None)
                except Exception:
                    pass
                detail2="按季移动失败：%s（%s），下一轮重试" % (path, r.get("error") or r)
                lines.append(detail2)
                led["records"].append({"time":now_str(),"name":path,"action":"移动失败","detail":detail2})
                release_queued.append(u); continue
            moved+=1; stats["released"]+=1; moved_fids.append(_wrapper)
            led.setdefault("released",{})[_wrapper]={
                "name":name,"path":path,"time":now_str(),"detail":detail,
                "stage":"moved","info":info,"ts":int(time.time()),
                "share_before":_before,"share_snapshot_ok":_snap_ok,
                "unit_fid":fid,"partial_seasons":sorted(_seasons)}
            led["pending_moves"].pop(_wrapper,None)
            _rs=led.setdefault("released_seasons",{}).setdefault(
                fid,{"name":name,"tmdb_id":info.get("tmdb_id") or "",
                     "seasons":[],"eps":[]})
            _rs["seasons"]=sorted(set(_rs.get("seasons") or []) | _seasons)
            _rs["eps"]=sorted({tuple(x) for x in (_rs.get("eps") or [])}
                              | {tuple(x) for x in info.get("eps") or []})
            _rs["eps"]=[list(x) for x in _rs["eps"]]
            _rs["time"]=now_str()
            pend=led.setdefault("emby_pending",[])
            if not any(e.get("share_name")==name for e in pend):
                pend.append({"share_name":name,"type":"Created","time":now_str()})
            set_cache(u,"stay",detail+"（放行季已移中转，未集齐季留监控）",
                      info,len(videos),entries_fp)
            lines.append("%s（%s），放行季已移入中转壳夹，未集齐季留监控"%(detail,path))
            led["records"].append({"time":now_str(),"name":path,"action":"按季放行","detail":detail})
            save()
            continue
        led.setdefault("pending_moves",{})[fid]={"name":name,"path":path,"time":now_str(),"info":info,"share_before":_before,"share_snapshot_ok":_snap_ok}
        save()
        try:
            r=ctx.api115("POST","https://webapi.115.com/files/move",{"fid[]":fid,"pid":target})
        except Exception as e:
            detail2="移动结果未知：%s（%s），保留意图下一轮对账，不重复移动" % (path, e)
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":path,"action":"移动未知","detail":detail2})
            continue
        if not r.get("state"):
            led["pending_moves"].pop(fid,None)
            detail2="移动失败：%s（%s），下一轮重试" % (path, r.get("error") or r)
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":path,"action":"移动失败","detail":detail2})
            if fid in cache: cache[fid]["judged_at"]=int(time.time())
            release_queued.append(u); continue
        moved+=1; stats["released"]+=1; moved_fids.append(fid)
        led.setdefault("released",{})[fid]={"name":name,"path":path,"time":now_str(),
                                            "detail":detail,"stage":"moved",
                                            "info":info,"ts":int(time.time()),
                                            "share_before":_before,
                                            "share_snapshot_ok":_snap_ok}
        led["pending_moves"].pop(fid,None)
        pend=led.setdefault("emby_pending",[])
        if not any(e.get("share_name")==name for e in pend):
            pend.append({"share_name":name,"type":"Created","time":now_str()})
        cache.pop(fid,None)
        lines.append("%s（%s），已移入中转目录"%(detail,path))
        led["records"].append({"time":now_str(),"name":path,"action":"放行","detail":detail})
        save()  # 成功后立即记结果，中断不丢已移动记录
    if moved and not dry:
        # G6：触发回执校验，失败/超时不记已触发、不更新 last_trigger，下一轮重触发
        try:
            r=ctx.api("POST","/api/115-self-share-strm/run",{})
            trig_ok, trig_msg = share_run_result(r)
        except Exception as e:
            trig_ok, trig_msg = False, "触发请求异常：%s" % e
        if trig_ok:
            led["last_trigger"]=int(time.time())
            for fid in moved_fids:
                info=led["released"].get(fid)
                if info is not None:
                    info["stage"]="submitted"; info["submitted_at"]=now_str()
            lines.append("已触发本体分享扫描（%s）：%s" % (target_src, trig_msg))
        else:
            lines.append("触发本体分享扫描失败（%s），已移入中转的%d个片目保留待提交，下一轮重新触发"
                         % (trig_msg, moved))
            led["records"].append({"time":now_str(),"name":"本体转存目录","action":"触发失败",
                                    "detail":lines[-1]})
    note_changed()
    # 批次结束=中转已空且本轮无新放行 → 一次性通知Emby增量刷新；
    # 中转还有项目在扫描时不提前通知，等清空那轮再刷。
    if moved==0 and not target_items:
        try:
            emby_msg=emby_flush(led, params, dry, lines)
        except Exception as e:
            emby_msg="Emby 刷新异常：%s，保留下轮重试" % e
        if emby_msg:
            lines.append(emby_msg)
            led["records"].append({"time":now_str(),"name":"Emby刷新","action":"演练通知" if dry else "增量刷新","detail":emby_msg})
    elif led.get("emby_pending"):
        lines.append("Emby 已累积%d个变化路径，批次结束时刷新" % len(led["emby_pending"]))
    if budget_hit:
        lines.append("本轮已达%d秒时间预算，剩余工作下轮继续（账本已落盘）" % ROUND_BUDGET_SECONDS)
    summary=("本轮片目%d（中间层%d未判定），判定%d，缓存跳过%d，排队判定%d，"
             "留监控%d，无视频%d，护栏跳过%d，读取未知%d，已集齐跳过%d，%s%d，排队放行%d" % (
             len(units),collect_stats.get("intermediate",0),stats["judged"],cache_skipped,
             judge_queued,stats["stay"],stats["novideo"],stats["guard"],stats["unknown"],
             stats["dup_complete"],
             "演练放行" if dry else "放行",moved,len(release_queued)))
    if stats["review"]:
        summary+="，归属待核对%d" % stats["review"]
    if release_queued:
        summary+="（如 %s）" % "、".join(u["path"] for u in release_queued[:3])
    mark_phase("放行+收尾")
    summary += "；耗时" + "/".join("%s%.0fs" % (n, t) for n, t in phase_marks)
    lines.append(summary)
    led["records"].append({"time":now_str(),"name":"本轮汇总","action":"演练汇总" if dry else "汇总","detail":summary})
    save()
    msg="守门检查完成："+"；".join(lines)
    return {"message":msg,"ui":[{"type":"heading","text":"完整性守门分享"},
            {"type":"alert","text":msg,"style":{"tone":"success" if moved else "default"}},ui_table(led["records"])]}

def _page_status(params, context):
    ctx = Ctx(params, context)
    led = load_ledger(ctx)
    queued = sum(1 for c in (led.get("judge_cache") or {}).values()
                 if c.get("result") == "ok")
    last = (datetime.fromtimestamp(led["last_check"], TZ).strftime("%Y-%m-%d %H:%M:%S")
            if led.get("last_check") else "从未")
    staging = str(params.get("staging_folder_id") or "").strip()
    return ["守门%s · 令牌%s · 监控目录 %s · 间隔 %s 分钟" % (
                "已启用" if params.get("enabled") is not False else "已停用",
                "已保存" if str(params.get("token") or "").strip() else "未填",
                staging or "未填", params.get("interval_minutes") or 30),
            "记录 %d 条，已放行 %d，排队放行 %d，上次检查 %s"
            % (len(led.get("records") or []), len(led.get("released") or {}), queued, last)]


def _page_extra(action, payload, context):
    params = _page_params(context)
    if action == "records":
        led = load_ledger(Ctx(params, context))
        rows = [[r.get("time", ""), r.get("name", ""), r.get("action", ""),
                 r.get("detail", "")]
                for r in (led.get("records") or [])[-20:][::-1]]
        return {"message": "最近记录" if rows else "暂无记录", "records": rows,
                "status": _page_status_lines(params, context)}
    if action == "run_now":
        token = (params.get("token") or "").strip()
        if not token:
            raise ValueError("先在实用工具填 OpenAPI 令牌并保存。")
        req = urllib.request.Request(
            BASE + "/api/toolbox/plugins/ttd-share-gate/run",
            data=json.dumps({"params": {**params, "action": "check"},
                             "save_settings": False}).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + token}, method="POST")
        with urllib.request.urlopen(req, timeout=12) as r:
            r.read()
        return {"message": "已提交守门检查，稍后点「查看记录」看结果。"}
    return None


# ---------- 侧边栏设置页（与插件表单同一份 settings.json） ----------
# 令牌只在实用工具表单配，侧栏不重复映射、只报已保存/未填
_PAGE_FIELDS = [('staging_folder_id', 'text', '', None), ('interval_minutes', 'number', 30, (1, 10080)), ('enabled', 'boolean', True, None), ('check_completeness', 'boolean', True, None), ('cleanup_enabled', 'boolean', True, None), ('self_share_priority', 'boolean', True, None), ('quality_wash', 'boolean', True, None), ('backup_retention_days', 'number', 30, (0, 3650))]


def _page_settings_path(context):
    return Path((context or {}).get("data_dir") or ".").parent / "settings.json"


def _page_load_doc(context, strict=False):
    """读 settings.json：utf-8-sig 兼容 BOM；损坏时 strict 抛错禁止
    写回覆盖原文件，非 strict 返回空供只读展示。"""
    try:
        doc = json.loads(_page_settings_path(context)
                         .read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except Exception as e:
        if strict:
            raise ValueError("设置文件读取失败或已损坏（%s），已保留"
                             "原文件不覆盖。" % e)
        return {}
    if not isinstance(doc, dict):
        if strict:
            raise ValueError("设置文件格式损坏，已保留原文件不覆盖。")
        return {}
    return doc


def _page_params(context):
    params = dict((_page_load_doc(context).get("params") or {}))
    for k, v in ((context or {}).get("params") or {}).items():
        params.setdefault(k, v)
    return params


def _page_public(params):
    values = {}
    saved = {"token": bool(str(params.get("token") or "").strip())}
    for name, kind, default, _extra in _PAGE_FIELDS:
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
    doc = _page_load_doc(context, strict=True)
    new = dict(doc.get("params") or {})
    for k, v in ((context or {}).get("params") or {}).items():
        new.setdefault(k, v)
    # payload 里的 token/clear_token 一律忽略：令牌只在实用工具改，侧栏保存不碰它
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
