"""剧集按季集齐后生成分享 STRM。"""
__version__ = "0.3.12"
LOGIC_VERSION = "0.3.12-complete-skip"  # 判定逻辑版本：变化时旧判定缓存失效重判
import copy, fcntl, hashlib, json, os, re, time, urllib.request, urllib.parse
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
MAX_VIDEOS = 1000        # 单片目视频数超过此值疑似分类层/合集，护栏跳过
CACHE_TTL = 24*3600      # 指纹未变且留监控的判定缓存有效期（秒）
OK_CACHE_TTL = 24*3600   # 已判可放行缓存有效期（秒），过期重新判定；未过期放行前也复核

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
    def api115(self, method, url, data=None):
        req = urllib.request.Request(url, method=method,
            data=urllib.parse.urlencode(data, doseq=True).encode() if data else None,
            headers={"Cookie":self.get_cookie(),"User-Agent":"Mozilla/5.0","Referer":"https://115.com/"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    def list115(self, cid):
        """列目录并验证可信：成功标志、列表类型、每项 ID、分页完整性。
        任一不满足抛 List115Error（未知），绝不当空目录。"""
        out, offset, seen = [], 0, set()
        for _page in range(10000):
            r = self.api115("GET", "https://webapi.115.com/files?aid=1&cid=%s&offset=%d&limit=1000&show_dir=1&format=json" % (cid, offset))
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
                files.append({"fid":fid,"name":name,"size":it.get("s"),"path":prefix+name,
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
    """从相对路径的目录段认季号（Season 2/S02/第2季/Specials），认不出返回 None。"""
    parts = [p for p in (path or "").split("/") if p][:-1]
    for part in reversed(parts):
        p = part.strip()
        m = re.match(r"(?i)season\s*(\d{1,2})$", p) or re.match(r"(?i)s(\d{1,2})$", p) \
            or re.match(r"第\s*(\d{1,2})\s*季$", p)
        if m: return int(m.group(1))
        if re.match(r"(?i)specials?$", p): return 0
    return None

def video_eps(videos):
    """视频清单 -> [(季号或None, 集号)]，文件名无季号时用所在季目录补。"""
    out = []
    for v in videos:
        ep = ep_of(v.get("name") or "")
        if not ep:
            continue
        season, num = ep
        if season is None:
            season = season_of_path(v.get("path") or "")
        out.append((season, num))
    return out

def _work_prefix(name):
    """集号标记前的作品名归一化（判混合目录用），认不出返回空串。"""
    base = re.sub(r"\.[^.]+$", "", name or "")
    cut = re.split(r"[Ss]\d{1,2}[Ee]\d{1,3}|第\s*\d+\s*集|\b[Ee][Pp]?\d{1,3}\b", base)[0]
    cut = re.sub(r"(?i)\b(cd|part|disc|disk)\s*\d+\b", "", cut)
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", cut.lower())

def _empty_ledger():
    return {"records":[],"released":{},"last_check":0,"last_trigger":0,
            "no_video_state":{},"cleaned_local":{},"cleaned_115":{},
            "judge_cache":{},"pending_moves":{},"pending_deletes":{},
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

def judge(ctx, top_name, videos, is_root=False):
    """返回 (放行bool, 说明, 识别信息)。仅明确电影直接放行；
    剧集按季核对期望集号集合，季号不明/元数据不足/混合目录留监控待复核。"""
    if not videos:
        return False, "没有视频文件，等待", {}
    sample = videos[0]["name"]
    eps = video_eps(videos)
    has_season_eps = any(s is not None and s > 0 for s, _ in eps)
    # 混合目录护栏：多个视频集号前作品名不一致，疑似多部作品混放，不整体放行
    # （文件夹带 tmdb 编号时以编号为准，单片目根目录除外仍查）
    m = TMDB_ID_RE.search(top_name or "")
    if len(videos) > 1 and (not m or is_root):
        prefixes = {_work_prefix(v["name"]) for v in videos}
        prefixes.discard("")
        if len(prefixes) > 1:
            return False, "目录内视频作品名不一致（%s），疑似混合目录，留监控待复核" % (
                "、".join(sorted(prefixes)[:5])), {}
    # 文件夹名带 tmdb 编号优先：按编号查详情判电影/剧集，不依赖文件名识别
    # （文件名带间隔号等特殊字符时本体识别会失败，如《熊出没·重返地球》）
    if m:
        tmdb_id = m.group(1)
        folder_title = TMDB_ID_RE.sub("", top_name).strip()
        found, errors = {}, []
        kinds = ("tv",) if has_season_eps else ("tv", "movie")
        for k in kinds:
            try:
                data = ctx.api("GET","/api/media/details/tmdb/%s/%s" % (k, tmdb_id)).get("data") or {}
            except Exception as e:
                errors.append(e); continue
            if data.get("title") or data.get("name"):
                found[k] = data
        if has_season_eps:
            if "tv" in found:
                d = found["tv"]
                return _judge_tv(d.get("title") or d.get("name") or folder_title, tmdb_id, d, eps)
            if errors:
                return False, "TMDB详情失败，下一轮重试：%s" % errors[0], {"title":folder_title}
            return False, "文件夹tmdb编号查不到剧集详情，留监控待复核", {"title":folder_title}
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
    seasons = {}
    for sd in d.get("seasons") or []:
        try: seasons[int(sd.get("season_number"))] = int(sd.get("episode_count") or 0)
        except (TypeError,ValueError): pass
    out = {"seasons":seasons, "next_episode_to_air":d.get("next_episode_to_air"),
           "last_episode_to_air":d.get("last_episode_to_air"),
           "status":d.get("status") or "", "number_of_episodes":d.get("number_of_episodes"),
           "number_of_seasons":d.get("number_of_seasons")}
    _TMDB_CACHE[tmdb_id] = out
    return out

def _judge_tv(title, tmdb_id, d, eps):
    """剧集按季核对：已入库每一季集号集合必须恰为 1..该季总集数，
    缺号/越界/季号不明/无每季集数元数据一律留监控。单季完整可放行，不要求整部完结。"""
    status = str(d.get("status") or "")
    total = int(d.get("number_of_episodes") or 0)
    seasons = {}
    for sd in d.get("seasons") or []:
        try: seasons[int(sd.get("season_number"))] = int(sd.get("episode_count") or 0)
        except (TypeError,ValueError): pass
    nxt = d.get("next_episode_to_air")
    if not seasons:
        # 本体详情接口不给季数据：直连TMDB拿季数据（Key读本体user.env，不写进插件包）
        td = tmdb_tv_seasons(tmdb_id)
        if td:
            seasons = td["seasons"]; nxt = td.get("next_episode_to_air")
            if not status: status = td.get("status") or ""
            if not total: total = int(td.get("number_of_episodes") or 0)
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
    for s in present:
        want = seasons.get(s) or 0
        if not want:
            return False, "《%s》S%02d在TMDB无该季集数，留监控待复核" % (info["title"],s), info
        have_set = by_season[s]
        missing = sorted(set(range(1,want+1)) - have_set)
        extra = sorted(e for e in have_set if e < 1 or e > want)
        if missing:
            return False, "《%s》S%02d未集齐：缺%s（已有%d/%d集），留监控目录" % (
                info["title"],s,",".join(str(x) for x in missing[:20]),len(have_set),want), info
        if extra:
            return False, "《%s》S%02d集号越界：%s超出该季%d集，留监控待复核" % (
                info["title"],s,",".join(str(x) for x in extra[:20]),want), info
    nxt = nxt or {}
    try: nxt_season = int(nxt.get("season_number")) if nxt else None
    except (TypeError,ValueError): nxt_season = None
    if nxt_season is not None and nxt_season in present:
        return False, "《%s》S%02d还在播（下一集E%s），季未完结留监控目录" % (
            info["title"],nxt_season,nxt.get("episode_number") or "?"), info
    return True, "《%s》已入库季集齐（%s，共%d集），按季放行" % (
        info["title"],
        "、".join("S%02d %d/%d集" % (s,len(by_season[s]),seasons[s]) for s in present),
        sum(len(by_season[s]) for s in present)), info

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
            dn[:]=[d for d in dn if d not in SHARE_DIR_NAMES]
            base=os.path.basename(dp)
            if base in SHARE_DIR_NAMES: continue
            index["name"].setdefault(base,[]).append(Path(dp))
            m=TMDB_RE.search(base)
            if m: index["tag"].setdefault(m.group(0),[]).append(Path(dp))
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

def clean_local(roots, name, dry, index=None, changed=None,
                protected_names=None, protected_tags=None):
    """删已放行/已清理项目对应的本地普通strm+字幕+附属。返回说明或None(无本地目录)。
    白名单制：至少一个已确认属于该片目的普通115 STRM；真实视频/未知/不可读/
    分享STRM/链接/多目录歧义/库外路径/库根一律整目录跳过。演练与正式同一判定。"""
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
    counts={}
    for f in files:
        k="mediainfo.json" if _is_mediainfo(f.name) else (f.suffix.lower().lstrip(".") or "无扩展")
        counts[k]=counts.get(k,0)+1
    desc="、".join("%s %d个"%(k,v) for k,v in sorted(counts.items()))
    if dry:
        return "[演练] 将删本地普通strm目录 %s（%s）"%(d,desc)
    for f in files: f.unlink()
    for dp,dn,fn in os.walk(d,topdown=False):
        try: os.rmdir(dp)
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

def collect_units(ctx, staging, staging_name, single_item=False, target_id=""):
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

def share_index():
    """分享侧目录名/{tmdb-}索引（只读，一轮建一次供多片目确认复用）。"""
    names=set(); tags=set()
    for root in share_roots():
        for dp,dn,fn in os.walk(root):
            base=os.path.basename(dp)
            names.add(base)
            m=TMDB_ID_RE.search(base)
            if m: tags.add(m.group(1))
    return {"names":names,"tags":tags}

def share_confirmed(name, index):
    """分享产物已生成：分享侧存在同 {tmdb-}（优先）或同名片目目录。
    洗版重复生成不判重：已有任一份分享即算确认。"""
    m=TMDB_ID_RE.search(name or "")
    if m:
        return m.group(1) in index["tags"]
    return (name or "") in index["names"]

def share_library_state():
    """分享库现有 strm 状态（只读）：{roots, by_tag, by_name}，
    每项 {eps:{(季,集)}, strm:个数}。扫描出错抛异常（调用方保守跳过）。
    分享库尚不存在时 roots 为空：无已有 strm 可重复，首个片目照常放行。"""
    roots = share_roots()
    by_tag, by_name = {}, {}
    def entry(store, key):
        return store.setdefault(key, {"eps": set(), "strm": 0})
    for root in roots:
        tag_of = {}  # 目录路径 -> 所属 tmdb 编号（自身或祖先目录名带 {tmdb-}）
        def _onerror(e):
            raise e
        for dp, dn, fn in os.walk(root, onerror=_onerror):
            base = os.path.basename(dp)
            m = TMDB_ID_RE.search(base)
            tag = m.group(1) if m else tag_of.get(os.path.dirname(dp))
            if tag:
                tag_of[dp] = tag
            strms = [f for f in fn if f.lower().endswith(".strm")]
            if not strms:
                continue
            targets = []
            if tag:
                targets.append(entry(by_tag, tag))
            # 同名兜底：片目目录名（带 tmdb 的目录本身或无编号目录）
            if m or not tag:
                targets.append(entry(by_name, base))
            for f in strms:
                ep = ep_of(f)
                season = None
                if ep:
                    season = ep[0] if ep[0] is not None else season_of_path(
                        os.path.join(os.path.relpath(dp, root), f))
                for t in targets:
                    t["strm"] += 1
                    if ep and season:
                        t["eps"].add((season, ep[1]))
    return {"roots": roots, "by_tag": by_tag, "by_name": by_name}

def complete_skip_reason(name, info, state, led, fid):
    """已完结/库里已集齐判定（v0.3.12 用户定版）：候选季集已被分享库
    现有 strm 全部覆盖（或电影已在分享库）时返回跳过原因，不再移动、
    不再生成新分享，防重复分享被判违规。未集齐（分享库缺集/缺季）
    返回空串照常放行补集。账本已确认/生成中的同片目同样拦截，
    防同轮两份拷贝重复生成；旧账本无集数信息时只拦电影类，
    剧集以分享库实际 strm 为准，不误拦新季。"""
    info = info or {}
    m = TMDB_ID_RE.search(name or "")
    tmdb_id = str(info.get("tmdb_id") or (m.group(1) if m else ""))
    cand_eps = {(int(s), int(e)) for s, e in (info.get("eps") or []) if s}
    entry = None
    if tmdb_id:
        entry = state["by_tag"].get(tmdb_id)
    if entry is None:
        entry = state["by_name"].get(name or "")
    if entry:
        if cand_eps and cand_eps <= entry["eps"]:
            seasons = sorted({s for s, _ in cand_eps})
            return "分享库已集齐（%s，共%d集 strm 已在库），不再生成新分享" % (
                "、".join("S%02d" % s for s in seasons), len(cand_eps))
        if not cand_eps and entry["strm"] > 0:
            return "分享库已有该片 strm，不再生成新分享"
    # 账本兜底：分享库扫描未命中（如目录改名）时看已放行记录
    for other_fid, rec in (led.get("released") or {}).items():
        if other_fid == fid or not isinstance(rec, dict):
            continue
        rm = TMDB_ID_RE.search(rec.get("name") or "")
        rec_tmdb = str((rec.get("info") or {}).get("tmdb_id")
                       or (rm.group(1) if rm else ""))
        if tmdb_id and rec_tmdb != tmdb_id:
            continue
        if not tmdb_id and rec.get("name") != name:
            continue
        stage = rec.get("stage")
        if stage in ("moved", "submitted"):
            # 生成中：24 小时内拦截防重复；超时未确认视为失败，允许候选补救放行
            if time.time() - int(rec.get("ts") or 0) > 86400:
                continue
        elif stage not in ("confirmed", "cleaned", None):
            continue
        rec_eps = {(int(s), int(e)) for s, e in
                   ((rec.get("info") or {}).get("eps") or []) if s}
        if cand_eps and rec_eps and cand_eps <= rec_eps:
            return "账本已有同片目集齐放行记录（阶段 %s），不再生成新分享" % (stage or "旧账本")
        if not cand_eps and not rec_eps:
            return "账本已有同片目放行记录（阶段 %s），不再生成新分享" % (stage or "旧账本")
    return ""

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

def run(params, context):
    ctx = Ctx(params, context)
    action = (params or {}).get("action") or "check"
    if action == "status":
        formal = load_ledger(ctx)
        formal.setdefault("judge_cache",{})
        queued_ok = sum(1 for c in formal["judge_cache"].values()
                        if c.get("result")=="ok"
                        and c.get("logic_version")==LOGIC_VERSION
                        and time.time()-(c.get("judged_at") or 0) < OK_CACHE_TTL)
        msg = "记录%d条，已放行%d，排队放行%d，缓存%d，已清本地%d、115无视频%d，Emby待通知%d。上次：%s" % (
            len(formal["records"]), len(formal.get("released",{})), queued_ok, len(formal["judge_cache"]),
            len(formal.get("cleaned_local",{})), len(formal.get("cleaned_115",{})), len(formal.get("emby_pending") or []),
            datetime.fromtimestamp(formal["last_check"],TZ).strftime("%Y-%m-%d %H:%M:%S") if formal.get("last_check") else "从未")
        if formal.get("_corrupt"):
            msg = "账本损坏且无可用备份，守门已停自动移动/清理，请恢复 ledger.json.bak 或删除损坏账本后重跑。" + msg
        elif formal.get("_recovered_from_backup"):
            msg = "账本损坏，已从上一版备份恢复，下轮运行自动修复主账本。" + msg
        return {"message":msg,"ui":[{"type":"heading","text":"完整性守门分享"},
                {"type":"alert","text":msg,"style":{"tone":"success"}},ui_table(formal["records"])]}
    lock = _LedgerLock(ctx)
    if not lock.acquire():
        msg = "已有守门检查正在运行，本轮跳过（防两轮同时移动/删除）。"
        return {"message":msg,"ui":[{"type":"alert","text":msg,"style":{"tone":"warning"}}]}
    try:
        return _run_check(params, context, ctx)
    finally:
        lock.release()

def _run_check(params, context, ctx):
    action = (params or {}).get("action") or "check"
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
        raise RuntimeError("请填 OpenAPI 令牌并保存。")
    if params.get("enabled") is False:
        return {"message":"插件已停用，本轮不检查。","ui":[{"type":"alert","text":"已停用，本轮不检查。","style":{"tone":"warning"}}]}
    dry = bool(params.get("dry_run"))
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
    single_item = bool(params.get("single_item_mode"))
    cleanup = params.get("cleanup_enabled") is not False
    check_comp = params.get("check_completeness") is not False
    delay_min = int(params.get("cleanup_delay_minutes") or 10)
    led.pop("no_video_seen",None)  # 旧口径(连续观察)作废，改指纹无变化计时
    led["last_check"] = int(time.time())
    roots, roots_desc = local_strm_roots(ctx, params) if cleanup else ([], "")
    lines, moved = [staging_desc] + ([roots_desc] if cleanup else []), 0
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
    _share_index=[None]
    def get_share_index():
        if _share_index[0] is None:
            _share_index[0]=share_index()
        return _share_index[0]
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
                                             single_item=single_item, target_id=target)
    except RelationError as e:
        return stop_round(str(e))
    except Exception as e:
        return stop_round("监控目录读取失败，本次未知，停本轮不移动不删除：%s" % e)
    # G7 意图对账：上轮移动/删除后中断留下的意图，按云端实际状态补记或清除
    target_names_now={(it.get("n") or "") for it in target_items}
    unit_fids={u["fid"] for u in units}
    for fid,info in list(led.get("pending_moves",{}).items()):
        if fid in unit_fids:
            led["pending_moves"].pop(fid,None)  # 还在监控目录，移动未发生，正常判定
        elif info.get("name") in target_names_now:
            led.setdefault("released",{})[fid]={
                "name":info.get("name"),"path":info.get("path"),
                "time":info.get("time") or now_str(),"stage":"moved",
                "detail":"移动后中断，中转目录对账补记"}
            led["pending_moves"].pop(fid,None)
            lines.append("《%s》上轮移动后中断，已在中转目录对账补记，不重复移动" % info.get("name"))
            led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                    "action":"对账补记","detail":"移动意图与中转目录实际状态一致，补记已移入中转"})
        elif not target_items and share_confirmed(info.get("name",""), get_share_index()):
            led.setdefault("released",{})[fid]={
                "name":info.get("name"),"path":info.get("path"),
                "time":info.get("time") or now_str(),"stage":"confirmed",
                "detail":"移动后中断，分享产物已生成，对账补记"}
            led["pending_moves"].pop(fid,None)
            lines.append("《%s》上轮移动后中断，分享产物已确认，对账补记" % info.get("name"))
            led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                    "action":"对账补记","detail":"移动意图与分享产物实际状态一致，补记已确认生成"})
        else:
            lines.append("《%s》移动结果未知（监控/中转/分享侧均未找到），保留意图待复核，不重复移动" % info.get("name"))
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
    # 本体目录还有未清理项目：说明上轮扫描未完/失败，先等，不叠加移动
    if target_items and not dry:
        known_names={info.get("name") for info in led.get("released",{}).values()}
        known_names|={info.get("name") for info in led.get("pending_moves",{}).values()}
        unknown_in_target=[n for n in target_names_now if n not in known_names]
        if unknown_in_target:
            lines.append("中转目录有账本外项目%d个（%s），请复核来源，本轮不移动新片目"
                         % (len(unknown_in_target),"、".join(sorted(unknown_in_target)[:5])))
            led["records"].append({"time":now_str(),"name":"本体转存目录","action":"账本外告警",
                                    "detail":lines[-1]})
        if time.time() - led.get("last_trigger",0) > 900:
            try:
                r = ctx.api("POST","/api/115-self-share-strm/run",{})
                trig_ok, trig_msg = share_run_result(r)
            except Exception as e:
                trig_ok, trig_msg = False, "触发请求异常：%s" % e
            if trig_ok:
                led["last_trigger"] = int(time.time())
                for info in led.get("released",{}).values():
                    if info.get("name") in target_names_now and info.get("stage") in (None,"moved"):
                        info["stage"]="submitted"; info["submitted_at"]=now_str()
                lines.append("中转目录还有%d项，已重新触发本体扫描：%s" % (len(target_items), trig_msg))
            else:
                lines.append("中转目录还有%d项，重新触发本体扫描失败（%s），下一轮重试，本轮不移动"
                             % (len(target_items), trig_msg))
        else:
            lines.append("中转目录还有%d项，扫描中，本轮不移动。" % len(target_items))
        led["records"].append({"time":now_str(),"name":"本体转存目录","action":"等待","detail":lines[-1]})
        save()
        return {"message":"；".join(lines),"ui":[{"type":"alert","text":"；".join(lines),"style":{"tone":"warning"}},ui_table(led["records"])]}
    # 本体转存目录已空：先确认分享产物已生成，才联动清已放行片目的本地普通strm。
    # G6：中转为空不等于分享成功；分享缺失时保留普通strm并提示复核。
    if cleanup:
        pending_confirm=[]
        for fid,info in list(led.get("released",{}).items()):
            if fid in led.get("cleaned_local",{}): continue
            if not share_confirmed(info.get("name",""), get_share_index()):
                local_hits=find_local_dirs(roots, info.get("name",""), local_index()) if roots else [1]
                if not local_hits:
                    if not dry:
                        led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":"无本地普通strm目录"}
                    continue
                pending_confirm.append(info.get("name"))
                if not dry and time.time()-int(info.get("warned_at_ts") or 0) > 86400:
                    info["warned_at_ts"]=int(time.time())
                    led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),
                                            "action":"分享未确认",
                                            "detail":"中转已空但分享侧未找到产物，普通strm保留待复核（阶段：%s）" % (info.get("stage") or "旧账本")})
                continue
            if info.get("stage") in (None,"moved","submitted"):
                info["stage"]="confirmed"; info["confirmed_at"]=now_str()
            try:
                desc = clean_local(roots, info.get("name",""), dry, local_index(), changed,
                                   protected_names, protected_tags)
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
    if cleanup:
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
    cache_skipped=0
    stats={"judged":0,"stay":0,"novideo":0,"guard":0,"new_ok":0,"released":0,"dry_released":0,"unknown":0,"dup_complete":0}
    _share_state=[None]; _share_state_err=[None]
    def get_share_state():
        if _share_state[0] is None and _share_state_err[0] is None:
            try:
                _share_state[0]=share_library_state()
            except Exception as e:
                _share_state_err[0]=e
        return _share_state[0], _share_state_err[0]
    def set_cache(u,result,detail,info=None,video_count=0,entries_fp=""):
        cache[u["fid"]]={"name":u["name"],"path":u["path"],"fp":u["fp"],"result":result,
                         "detail":detail,"info":info or {},"video_count":video_count,
                         "entries_fp":entries_fp,
                         "judged_at":int(time.time()),"logic_version":LOGIC_VERSION,
                         "check_completeness":check_comp,"cleanup_enabled":cleanup}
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
                or c.get("logic_version")!=LOGIC_VERSION
                or c.get("check_completeness")!=check_comp
                or c.get("cleanup_enabled")!=cleanup):
            candidates.append((0,u)); continue
        result=c.get("result")
        if result=="ok" and now_ts-(c.get("judged_at") or 0) < OK_CACHE_TTL:
            release_queue.append((c.get("judged_at") or 0,u,c.get("detail") or ""))
        elif result in ("stay","guard") and now_ts-(c.get("judged_at") or 0) < CACHE_TTL:
            cache_skipped+=1
        else:
            # ok过期、novideo（清理计时逐轮跟）、transient（失败重试）、旧dup：重新判定
            candidates.append((c.get("judged_at") or 0,u))
    candidates.sort(key=lambda x:(x[0],x[1]["path"]))
    judge_now=candidates[:JUDGE_PER_ROUND]
    judge_queued=len(candidates)-len(judge_now)
    def judge_videos(u, videos):
        if videos and not check_comp:
            _m=TMDB_ID_RE.search(u["name"] or "")
            _eps=sorted({e for e in video_eps(videos) if e[0]})
            return True, "《%s》未检查完整性，有视频%d个直接放行" % (u["name"], len(videos)), {
                "title":u["name"],"tmdb_id":_m.group(1) if _m else "",
                "type":"剧集" if _eps else "电影","eps":[[s,e] for s,e in _eps]}
        return judge(ctx, u["name"], videos, is_root=bool(u.get("is_root")))
    def walk_unit(u):
        if u["is_dir"]:
            return ctx.walk(u["fid"])
        return [{"fid":u["fid"],"name":u["name"],"size":None,"path":u["name"],
                 "mtime":"","is_dir":False,"parent_id":u["parent_id"]}]
    # 判定阶段：每轮最多 JUDGE_PER_ROUND 个（上次判定最旧优先轮转）
    for _,u in judge_now:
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
    # 放行阶段：已判可放行排队，每轮最多 RELEASE_PER_ROUND 个（判定最早优先）。
    # G5 执行前逐个重新核对父目录、完整文件清单与季集，不沿用失效判定。
    release_queue.sort(key=lambda x:(x[0],x[1]["path"]))
    release_queued=[]; moved_fids=[]
    for judged_at,u,detail in release_queue:
        name,path,fid=u["name"],u["path"],u["fid"]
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
        # v0.3.12 已集齐不再生成：分享库已有完整 strm 的跳过移动/新分享；
        # 分享库扫描失败判定不确定时保守跳过，下一轮重试。
        state, state_err = get_share_state()
        if state_err is not None:
            stats["unknown"]+=1
            detail2="分享库状态读取失败（%s），判定不确定，保守不生成新分享，下一轮重试" % state_err
            set_cache(u,"transient",detail2,info,len(videos),entries_fp)
            lines.append("《%s》%s"%(path,detail2))
            led["records"].append({"time":now_str(),"name":path,"action":"保守跳过","detail":detail2})
            continue
        skip_reason = complete_skip_reason(name, info, state, led, fid)
        if skip_reason:
            stats["dup_complete"]+=1
            detail2="《%s》%s，留监控目录不移动" % (info.get("title") or name, skip_reason)
            set_cache(u,"stay",detail2,info,len(videos),entries_fp)
            led.setdefault("skipped_complete",{})[fid]={
                "name":name,"path":path,"time":now_str(),"detail":detail2}
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":path,"action":"已集齐跳过","detail":detail2})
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
        led.setdefault("pending_moves",{})[fid]={"name":name,"path":path,"time":now_str()}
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
                                            "info":info,"ts":int(time.time())}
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
    # 批次结束=中转已空（本轮能走到这里）且本轮无新放行 → 一次性通知Emby增量刷新
    if moved==0:
        try:
            emby_msg=emby_flush(led, params, dry, lines)
        except Exception as e:
            emby_msg="Emby 刷新异常：%s，保留下轮重试" % e
        if emby_msg:
            lines.append(emby_msg)
            led["records"].append({"time":now_str(),"name":"Emby刷新","action":"演练通知" if dry else "增量刷新","detail":emby_msg})
    elif led.get("emby_pending"):
        lines.append("Emby 已累积%d个变化路径，批次结束时刷新" % len(led["emby_pending"]))
    summary=("本轮片目%d（中间层%d未判定），判定%d，缓存跳过%d，排队判定%d，"
             "留监控%d，无视频%d，护栏跳过%d，读取未知%d，已集齐跳过%d，%s%d，排队放行%d" % (
             len(units),collect_stats.get("intermediate",0),stats["judged"],cache_skipped,
             judge_queued,stats["stay"],stats["novideo"],stats["guard"],stats["unknown"],
             stats["dup_complete"],
             "演练放行" if dry else "放行",moved,len(release_queued)))
    if release_queued:
        summary+="（如 %s）" % "、".join(u["path"] for u in release_queued[:3])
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
    return ["守门%s · %s" % ("已启用" if params.get("enabled") is not False else "已停用",
                              "演练模式" if params.get("dry_run") else "真实运行"),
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
            raise ValueError("先填 OpenAPI 令牌并保存。")
        req = urllib.request.Request(
            BASE + "/api/toolbox/plugins/ttd-share-gate/run",
            data=json.dumps({"params": {**params, "action": "check"},
                             "save_settings": False}).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + token}, method="POST")
        with urllib.request.urlopen(req, timeout=12) as r:
            r.read()
        return {"message": "已提交守门检查%s，稍后点「查看记录」看结果。"
                % ("（演练模式，只判断不移动）" if params.get("dry_run") else "")}
    return None


# ---------- 侧边栏设置页（与插件表单同一份 settings.json） ----------
_PAGE_FIELDS = [('action', 'select', 'check', ['check', 'scheduled', 'status']), ('token', 'secret', '', None), ('staging_folder_id', 'text', '', None), ('target_folder_id', 'text', '', None), ('interval_minutes', 'number', 30, (1, 10080)), ('enabled', 'boolean', True, None), ('check_completeness', 'boolean', True, None), ('cleanup_enabled', 'boolean', True, None), ('cleanup_delay_minutes', 'number', 10, (0, 10080)), ('local_strm_root', 'text', '', None), ('dry_run', 'boolean', False, None), ('single_item_mode', 'boolean', False, None), ('emby_url', 'text', '', None), ('emby_api_key', 'secret', '', None), ('emby_path_prefix', 'text', '', None), ('emby_host_prefix', 'text', '', None)]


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
