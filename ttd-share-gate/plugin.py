"""剧集按季集齐后生成分享 STRM。"""
__version__ = "0.3.9"
LOGIC_VERSION = "0.3.9-dedup"  # 判定逻辑版本：变化时旧判定缓存失效重判
import hashlib, json, os, re, time, urllib.request, urllib.parse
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
        out, offset = [], 0
        while True:
            r = self.api115("GET", "https://webapi.115.com/files?aid=1&cid=%s&offset=%d&limit=1000&show_dir=1&format=json" % (cid, offset))
            if not r.get("state", True) and r.get("error"):
                raise RuntimeError("115列目录失败："+str(r.get("error")))
            data = r.get("data") or []
            out += data
            if len(data) < 1000: break
            offset += len(data)
        return out
    def walk(self, cid, prefix=""):
        files = []
        for it in self.list115(cid):
            name = it.get("n") or ""
            is_dir = not it.get("fid")  # 文件夹只有cid，文件有fid
            fid = str(it.get("fid") or it.get("cid") or "")
            mtime = it.get("t") or it.get("te") or it.get("tu") or it.get("tp") or ""
            if is_dir:
                files.append({"fid":fid,"name":name,"size":it.get("s"),"path":prefix+name,
                              "mtime":mtime,"is_dir":True})
                files += self.walk(fid, prefix+name+"/")
            else:
                files.append({"fid":fid,"name":name,"size":it.get("s"),"path":prefix+name,
                              "mtime":mtime,"is_dir":False})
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
    m = re.search(r"[Ss](\d{1,2})[Ee](\d{1,3})", name)
    if m: return int(m.group(1)), int(m.group(2))
    m = re.search(r"第\s*(\d{1,3})\s*集", name)
    if m: return 1, int(m.group(1))
    m = re.search(r"\b[Ee][Pp]?(\d{1,3})\b", name)
    if m: return 1, int(m.group(1))
    return None

def load_ledger(ctx):
    f = ctx.data_dir/"ledger.json"
    try: return json.loads(f.read_text(encoding="utf-8"))
    except Exception: return {"records":[],"released":{},"last_check":0,"last_trigger":0,"no_video_state":{},"cleaned_local":{},"cleaned_115":{},"judge_cache":{}}
def save_ledger(ctx, led):
    led["records"] = led.get("records",[])[-1000:]
    (ctx.data_dir/"ledger.json").write_text(json.dumps(led,ensure_ascii=False,indent=1),encoding="utf-8")

def judge(ctx, top_name, videos):
    """返回 (放行bool, 说明, 识别信息)"""
    if not videos:
        return False, "没有视频文件，等待", {}
    sample = videos[0]["name"]
    eps = [ep_of(v["name"]) for v in videos]
    eps = [e for e in eps if e and e[0] > 0]
    # 文件夹名带 tmdb 编号优先：按编号查详情判电影/剧集，不依赖文件名识别
    # （文件名带间隔号等特殊字符时本体识别会失败，如《熊出没·重返地球》）
    m = TMDB_ID_RE.search(top_name or "")
    if m:
        tmdb_id = m.group(1)
        folder_title = TMDB_ID_RE.sub("", top_name).strip()
        # 有集数标记先查剧集，没有先查电影，避免同编号电影/剧集撞号误判
        kinds = ("tv","movie") if eps else ("movie","tv")
        d = None; kind = ""
        for k in kinds:
            try:
                data = ctx.api("GET","/api/media/details/tmdb/%s/%s" % (k, tmdb_id)).get("data") or {}
            except Exception:
                continue
            if data.get("title") or data.get("name"):
                d, kind = data, k; break
        if d is not None:
            title = d.get("title") or d.get("name") or folder_title
            if kind == "movie":
                return True, "电影《%s》直接放行（文件夹tmdb编号）" % title, {"title":title,"tmdb_id":tmdb_id,"type":"电影","eps":[]}
            return _judge_tv(title, tmdb_id, d, eps)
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
    if mtype == "MOVIE" or not eps:
        return True, "电影《%s》直接放行" % title, {"title":title,"tmdb_id":tmdb_id,"type":"电影","eps":[]}
    # 剧集
    try:
        d = ctx.api("GET","/api/media/details/tmdb/tv/%s" % tmdb_id).get("data") or {}
    except Exception as e:
        return False, "TMDB详情失败，下一轮重试：%s" % e, {"title":title}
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
    status = str(d.get("status") or "")
    total = int(d.get("number_of_episodes") or 0)
    have = sorted(set(eps))
    info = {"title":d.get("title") or title,"tmdb_id":tmdb_id,"type":"剧集",
            "status":status,"total":total,"have":len(have),
            "eps":[[s,e] for s,e in have]}
    # 缺集：每季从1连续
    by_season = {}
    for s,e in have: by_season.setdefault(s,[]).append(e)
    gaps = []
    for s,es in sorted(by_season.items()):
        miss = [x for x in range(1,max(es)+1) if x not in es]
        if miss: gaps.append("S%02d缺%s" % (s,",".join(str(x) for x in miss[:20])))
    present = sorted(s for s in by_season if s >= 1)
    if status.lower() in ENDED and total and len(have) >= total and not gaps:
        return True, "《%s》已完结且集齐（%d/%d集），放行" % (info["title"],len(have),total), info
    # 按季判定（v0.3.5）：已入库的每一季都季完结集齐就放行，不要求整部完结/存全所有季。
    # 季完结 = 该季集号连续1..N、N达到TMDB该季总集数，且下一集不在已入库季（在下一季或暂无下一集）。
    # 多季混合有一季缺集整部不放行：放行单位是整个片目目录移入中转，不拆季移动，护栏优先。
    seasons = {}
    for sd in d.get("seasons") or []:
        try: seasons[int(sd.get("season_number"))] = int(sd.get("episode_count") or 0)
        except (TypeError,ValueError): pass
    nxt = d.get("next_episode_to_air")
    if not seasons:
        # 本体详情接口不给季数据（2026-12-25实测只有总集数/总季数，季集接口409未启用）：
        # 直连TMDB拿季数据（Key读本体user.env已配的ENV_TMDB_API_KEY，不写进插件包）
        td = tmdb_tv_seasons(tmdb_id)
        if td:
            seasons = td["seasons"]; nxt = td.get("next_episode_to_air")
            if not status: status = td.get("status") or ""
            if not total: total = int(td.get("number_of_episodes") or 0)
    if not present:
        return False, "《%s》无季集标记，留监控目录" % info["title"], info
    if not seasons:
        # TMDB直连也拿不到（没配Key/网络失败）：退回v0.3.4总集数判定，不猜季集数
        n_seasons = int(d.get("number_of_seasons") or 0)
        if total and len(have) >= total and n_seasons and len(present) >= n_seasons and not gaps:
            return True, "《%s》整部未完结（%s）但集齐总集数（%d/%d集、%d季），季完结放行" % (
                info["title"],status or "未知",len(have),total,n_seasons), info
        return False, "《%s》未完结（%s），已有%d/%s集（无季数据，退总集数判定），留监控" % (
            info["title"],status or "未知",len(have),total or "?"), info
    if gaps:
        return False, "《%s》有缺号：%s，留监控目录" % (info["title"],"；".join(gaps)), info
    for s in present:
        want = seasons.get(s) or 0
        if not want:
            return False, "《%s》S%02d在TMDB无该季集数，留监控目录" % (info["title"],s), info
        if len(by_season[s]) < want or max(by_season[s]) < want:
            return False, "《%s》S%02d未集齐：已有%d/%d集，留监控目录" % (
                info["title"],s,len(by_season[s]),want), info
    nxt = nxt or {}
    try: nxt_season = int(nxt.get("season_number")) if nxt else None
    except (TypeError,ValueError): nxt_season = None
    if nxt_season is not None and nxt_season in present:
        return False, "《%s》S%02d还在播（下一集E%s），季未完结留监控目录" % (
            info["title"],nxt_season,nxt.get("episode_number") or "?"), info
    return True, "《%s》未完结（%s）但已入库季集齐（%s，共%d集），按季放行" % (
        info["title"],status or "未知",
        "、".join("S%02d %d/%d集" % (s,len(by_season[s]),seasons[s]) for s in present),len(have)), info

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

def clean_local(roots, name, dry, index=None, changed=None):
    """删已放行/已清理项目对应的本地普通strm+字幕+附属。返回说明或None(无本地目录)。
    核对：目录内每个.strm内容必须是普通play115，出现play115share整目录跳过。"""
    if not roots:
        return "无本地普通strm库映射，跳过不删"
    hits=find_local_dirs(roots,name,index)
    if not hits: return None
    if len(hits)>1:
        return "本地普通strm匹配到%d个目录不确定，跳过不删：%s"%(len(hits),"；".join(str(h) for h in hits))
    d=hits[0]
    if _is_share_path(d):
        return "本地目录在分享侧，整目录跳过不删：%s"%d
    files=[p for p in d.rglob("*") if p.is_file()]
    for f in files:
        if f.suffix.lower()==".strm":
            try: txt=f.read_text(encoding="utf-8",errors="ignore")
            except Exception: txt=""
            if "play115share" in txt:
                return "本地目录含分享strm，整目录跳过不删：%s"%d
            if "play115" not in txt:
                return "本地strm内容无法确认是普通play115，跳过不删：%s"%f
    counts={}
    for f in files:
        k="mediainfo.json" if _is_mediainfo(f.name) else (f.suffix.lower().lstrip(".") or "无扩展")
        counts[k]=counts.get(k,0)+1
    desc="、".join("%s %d个"%(k,v) for k,v in sorted(counts.items())) or "空目录"
    if dry:
        return "[演练] 将删本地普通strm目录 %s（%s）"%(d,desc)
    for f in files: f.unlink()
    for dp,dn,fn in os.walk(d,topdown=False):
        try: os.rmdir(dp)
        except OSError: pass
    if changed is not None: changed.append((str(d),"Deleted"))
    return "已删本地普通strm目录 %s（%s）"%(d,desc)

def sweep_local_shells(roots, led, protected_names, protected_tags, dry, index=None, changed=None):
    """清网盘侧普通strm库里已放行/已清115片目只剩 mediainfo.json 的空壳目录。
    红线：只扫 roots（网盘侧普通strm库，分享目录不在根内且逐目录再断言），
    分享侧（分享影视库）只读不碰；仍在监控目录的片目（protected）不动；
    目录内只要有 strm/视频/字幕/其他文件就不算空壳，整目录跳过。
    返回 (空壳数, 说明)。"""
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
            if str(d) in seen or _is_share_path(d):
                continue
            seen.add(str(d))
            files=[p for p in d.rglob("*") if p.is_file()]
            if files and not all(_is_mediainfo(f.name) for f in files):
                continue
            shells.append((d, len(files)))
    if not shells:
        return 0, "网盘侧无已放行空壳（只剩mediainfo.json的目录0个），分享侧未碰"
    total_media=sum(n for _,n in shells)
    if dry:
        return len(shells), ("[演练] 将清网盘侧空壳目录%d个（mediainfo.json共%d个），"
                             "未完结留监控片目不动，分享侧未碰" % (len(shells), total_media))
    removed=0
    for d,_ in shells:
        if _is_share_path(d):
            continue
        for f in [p for p in d.rglob("*") if p.is_file()]:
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

def collect_units(ctx, staging, staging_name):
    """从监控目录递归收集片目单元。返回 (units, stats)。
    - 文件夹名带 {tmdb-}：片目单元，不再下钻收集（片目内季子目录不算独立片目）。
    - 不带 tmdb：继续下钻（深度上限 MAX_DEPTH）；直属有视频且子目录无 tmdb 片目，
      或子目录全是季目录（Season 1/S01/第x季）时，该文件夹本身作片目单元。
    - 监控目录直属视频文件作文件单元；中间层直属视频忽略（不判定不动）。
    - 空/纯附属叶子文件夹先记候选，收集完按片目层级决定是不是片目：
      候选层级不浅于最浅片目层级才算片目（全库监控时空分类层不算，分类监控时空片目算）。
    分类/中间层永远不进 units。"""
    units=[]; empty_candidates=[]; stats={"intermediate":0,"ignored_direct_videos":0}
    def make_unit(fid,name,path,parent_id,depth,is_dir,item,direct_subdirs,is_root=False):
        return {"fid":str(fid),"name":name,"path":path,"parent_id":str(parent_id or ""),
                "depth":depth,"is_dir":is_dir,"meta":_item_meta(item),
                "direct_subdirs":list(direct_subdirs or []),"is_root":is_root}
    def scan(cid,name,path,depth,parent_id,item,is_root=False):
        """返回该子树是否含 {tmdb-} 文件夹。"""
        children=ctx.list115(cid)
        subdirs=[it for it in children if not it.get("fid")]
        files=[it for it in children if it.get("fid")]
        direct_videos=[it for it in files if (it.get("n") or "").rsplit(".",1)[-1].lower() in VIDEO_EXTS]
        subdir_names=[it.get("n") or "" for it in subdirs]
        if TMDB_RE.search(name or ""):
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names,is_root))
            return True
        if depth>=MAX_DEPTH:
            if direct_videos:
                units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names,is_root))
            elif not subdirs and not is_root:
                empty_candidates.append(make_unit(cid,name,path,parent_id,depth,True,item,[],False))
            else:
                stats["intermediate"]+=1
            return False
        before=len(units); before_empty=len(empty_candidates)
        contains_tmdb=False
        for it in subdirs:
            sub_name=it.get("n") or ""
            sub_path=(path+"/"+sub_name) if path and not is_root else sub_name
            if scan(str(it.get("cid") or ""),sub_name,sub_path,depth+1,cid,it):
                contains_tmdb=True
        new_units=units[before:]
        if contains_tmdb:
            # 分类/中间层：不判定不动；直属视频只有监控目录直属才作文件单元
            stats["intermediate"]+=1
            if is_root:
                for it in direct_videos:
                    units.append(make_unit(it.get("fid"),it.get("n") or "",it.get("n") or "",
                                           cid,depth+1,False,it,[]))
            else:
                stats["ignored_direct_videos"]+=len(direct_videos)
            return True
        # 子树无 tmdb 片目
        if new_units and all(SEASON_RE.match(u["name"] or "") for u in new_units):
            # 季目录的父文件夹才是片目（如 片名/Season 1），替换季单元
            del units[before:]; del empty_candidates[before_empty:]
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names,is_root))
            return False
        if direct_videos and not new_units:
            del empty_candidates[before_empty:]
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names,is_root))
            return False
        if not subdirs and not is_root:
            # 空/纯附属/未知文件叶子：候选片目，收集完按层级定夺
            empty_candidates.append(make_unit(cid,name,path,parent_id,depth,True,item,[],False))
            return False
        if is_root and direct_videos and not new_units:
            units.append(make_unit(cid,name,path,parent_id,depth,True,item,subdir_names,True))
            return False
        stats["intermediate"]+=1
        if is_root:
            for it in direct_videos:
                units.append(make_unit(it.get("fid"),it.get("n") or "",it.get("n") or "",
                                       cid,depth+1,False,it,[]))
        else:
            stats["ignored_direct_videos"]+=len(direct_videos)
        return False
    scan(staging,staging_name,staging_name,0,"",None,is_root=True)
    # 空叶子候选定夺：层级不浅于最浅片目层级才算片目，避免空分类层被当片目清理
    tmdb_units=[u for u in units if u["is_dir"] and TMDB_RE.search(u["name"] or "")]
    dir_units=[u for u in units if u["is_dir"]]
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
    # 去重（同一 fid 只保留一个单元）并按路径排序，轮转判定顺序稳定
    seen=set(); deduped=[]
    for u in units:
        if u["fid"] in seen: continue
        seen.add(u["fid"]); deduped.append(u)
    deduped.sort(key=lambda u:u["path"])
    stats["empty_candidates"]=len(empty_candidates)
    return deduped, stats

def guard_reason(unit, entries, videos):
    """移动/删除前硬护栏：返回拒绝原因，空串=通过。分类层永远过不了这关。"""
    if len(videos)>MAX_VIDEOS:
        return "视频%d个超单片目上限%d，疑似分类层，护栏跳过" % (len(videos),MAX_VIDEOS)
    if entries is not None:
        direct_subdirs=[e["name"] for e in entries if e.get("is_dir") and "/" not in (e.get("path") or "")]
    else:
        direct_subdirs=unit.get("direct_subdirs") or []
    tmdb_subs=[n for n in direct_subdirs if TMDB_RE.search(n or "")]
    if tmdb_subs:
        return "子目录含 {tmdb-} 片目（%s），疑似分类层，护栏跳过" % "、".join(tmdb_subs[:5])
    return ""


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

def share_library_index():
    """只读索引分享影视库：{tmdb_id: {eps:set((季,集)), strm:个数, dirs:[路径]}}。
    同 tmdb 多个目录（多版本）集号取并集。分享侧只读，永不写删。"""
    index={}
    for root in share_roots({"分享影视库"}):
        for dp,dn,fn in os.walk(root):
            m=TMDB_ID_RE.search(os.path.basename(dp))
            if not m:
                continue
            entry=index.setdefault(m.group(1),{"eps":set(),"strm":0,"dirs":[]})
            entry["dirs"].append(dp)
            for f in Path(dp).rglob("*.strm"):
                entry["strm"]+=1
                ep=ep_of(f.name)
                if ep and ep[0]>0:
                    entry["eps"].add(ep)
            dn[:]=[]  # 片目目录内不再下钻找片目
    return index

def dedup_decide(info, index):
    """放行前判重（v0.3.9）：分享影视库已有同 tmdb 且集数全覆盖→跳过不生成新分享；
    缺集→照常放行补集；无 tmdb/库里没有/集号不明→照常放行（不误拦补集）。
    返回 (跳过bool, 说明)。"""
    tmdb_id=str((info or {}).get("tmdb_id") or "")
    if not tmdb_id or index is None:
        return False, ""
    ex=index.get(tmdb_id)
    if not ex or not ex.get("strm"):
        return False, ""
    title=(info or {}).get("title") or tmdb_id
    if (info or {}).get("type")=="电影":
        return True, "《%s》分享影视库已有同 tmdb（%d个strm），已有同名跳过，不生成新分享" % (title,ex["strm"])
    eps={tuple(x) for x in (info or {}).get("eps") or []}
    if not eps:
        return False, ""
    missing=sorted(eps-ex["eps"])
    if not missing:
        return True, "《%s》分享影视库已有全部%d集，已有同名跳过，不生成新分享" % (title,len(eps))
    return False, "分享影视库已有%d集、缺%s，照常放行补集" % (
        len(ex["eps"]),"、".join("S%02dE%02d"%x for x in missing[:10]))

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
    led = load_ledger(ctx)
    led.setdefault("judge_cache",{})
    action = (params or {}).get("action") or "check"
    if action == "status":
        queued_ok = sum(1 for c in led["judge_cache"].values() if c.get("result")=="ok")
        msg = "记录%d条，已放行%d，排队放行%d，缓存%d，已清本地%d、115无视频%d，Emby待通知%d。上次：%s" % (
            len(led["records"]), len(led.get("released",{})), queued_ok, len(led["judge_cache"]),
            len(led.get("cleaned_local",{})), len(led.get("cleaned_115",{})), len(led.get("emby_pending") or []),
            datetime.fromtimestamp(led["last_check"],TZ).strftime("%Y-%m-%d %H:%M:%S") if led.get("last_check") else "从未")
        return {"message":msg,"ui":[{"type":"heading","text":"完整性守门分享"},
                {"type":"alert","text":msg,"style":{"tone":"success"}},ui_table(led["records"])]}
    if not ctx.token:
        raise RuntimeError("请填 OpenAPI 令牌并保存。")
    if params.get("enabled") is False:
        return {"message":"插件已停用，本轮不检查。","ui":[{"type":"alert","text":"已停用，本轮不检查。","style":{"tone":"warning"}}]}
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
    if action == "scheduled" and led.get("last_check") and time.time()-led["last_check"] < interval*60:
        return {"message":"距上次检查不足%d分钟，跳过。" % interval,"ui":[{"type":"text","text":"距上次检查不足%d分钟，跳过。" % interval}]}
    target, target_src = target_folder(params)
    if not target:
        raise RuntimeError("找不到本体中转目录：请先在本体自建分享里选空目录当中转。")
    if staging == target:
        raise RuntimeError("监控目录不能和本体中转目录相同。")
    dry = bool(params.get("dry_run"))
    cleanup = params.get("cleanup_enabled") is not False
    check_comp = params.get("check_completeness") is not False
    delay_min = int(params.get("cleanup_delay_minutes") or 10)
    led.pop("no_video_seen",None)  # 旧口径(连续观察)作废，改指纹无变化计时
    led["last_check"] = int(time.time())
    roots, roots_desc = local_strm_roots(ctx, params) if cleanup else ([], "")
    lines, moved = [staging_desc] + ([roots_desc] if cleanup else []), 0
    changed=[]  # 本轮变化路径 (路径, Created/Deleted)，批次结束通知Emby
    def note_changed():
        if dry or not changed: return
        pend=led.setdefault("emby_pending",[])
        have={(e.get("path"),e.get("type")) for e in pend}
        for path,typ in changed:
            if (path,typ) not in have:
                pend.append({"path":path,"type":typ,"time":now_str()}); have.add((path,typ))
        changed.clear()
    # 本地普通strm索引只建一次，本轮联动清理复用
    _share_index=[False]
    def share_index():
        if _share_index[0] is False:
            try:
                _share_index[0]=share_library_index()
            except Exception as e:
                _share_index[0]=None
                lines.append("分享影视库索引失败，本轮不判重：%s" % e)
        return _share_index[0]
    def note_released_to_index(info):
        """本轮已放行（演练含模拟）的集号并入索引，同轮第二份拷贝判重跳过。"""
        idx=share_index()
        tmdb_id=str((info or {}).get("tmdb_id") or "")
        if idx is None or not tmdb_id:
            return
        entry=idx.setdefault(tmdb_id,{"eps":set(),"strm":0,"dirs":[]})
        eps={tuple(x) for x in (info or {}).get("eps") or []}
        entry["eps"]|=eps
        entry["strm"]+=max(1,len(eps))
    _local_index=[None]
    def local_index():
        if _local_index[0] is None:
            _local_index[0]=build_local_index(roots) if roots else {"tag":{},"name":{}}
        return _local_index[0]
    # 本体目录还有未清理项目：说明上轮扫描未完/失败，先等，不叠加移动
    target_items = ctx.list115(target)
    if target_items and not dry:
        if time.time() - led.get("last_trigger",0) > 900:
            r = ctx.api("POST","/api/115-self-share-strm/run",{})
            led["last_trigger"] = int(time.time())
            lines.append("中转目录还有%d项，已重新触发本体扫描：%s" % (len(target_items), r.get("message","")))
        else:
            lines.append("中转目录还有%d项，扫描中，本轮不移动。" % len(target_items))
        led["records"].append({"time":now_str(),"name":"本体转存目录","action":"等待","detail":lines[-1]})
        save_ledger(ctx,led)
        return {"message":"；".join(lines),"ui":[{"type":"alert","text":"；".join(lines),"style":{"tone":"warning"}},ui_table(led["records"])]}
    # 本体转存目录已空=上轮分享扫描完成，此时联动清已放行片目的本地普通strm
    if cleanup:
        for fid,info in list(led.get("released",{}).items()):
            if fid in led.get("cleaned_local",{}): continue
            try:
                desc = clean_local(roots, info.get("name",""), dry, local_index(), changed)
            except Exception as e:
                desc = "本地清理失败：%s，下一轮重试"%e
            if desc is None:
                if not dry: led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":"无本地普通strm目录"}
                continue
            lines.append("《%s》%s"%(info.get("name"),desc))
            led["records"].append({"time":now_str(),"name":info.get("path") or info.get("name"),"action":"演练清理本地" if dry else "清理本地","detail":desc})
            if not dry and ("已删" in desc):
                led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":desc}
    # 收集片目单元（分类/中间层不进 units，永远不判定不动）
    units, collect_stats = collect_units(ctx, staging, staging_name)
    units=[u for u in units if u["fid"] not in led.get("released",{})
           and u["fid"] not in led.get("cleaned_115",{})]
    # 空壳清理：只清网盘侧已放行片目只剩mediainfo.json的目录，监控中片目受保护，分享侧不碰
    if cleanup:
        protected_names={u["name"] for u in units}
        protected_tags=set()
        for u in units:
            m=TMDB_ID_RE.search(u["name"] or "")
            if m: protected_tags.add(m.group(1))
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
    target_names = { (it.get("n") or "") for it in target_items }
    # 按缓存分流：已判可放行→放行队列；留监控未过期→跳过；其余→待判定
    cache=led["judge_cache"]
    release_queue=[]   # (judged_at, unit, detail) 已判可放行，含本轮新判
    candidates=[]      # (judged_at, unit) 本轮待判定
    cache_skipped=0
    for u in units:
        u["fp"]=unit_fingerprint(u)
        c=cache.get(u["fid"])
        if (not c or c.get("fp")!=u["fp"]
                or c.get("logic_version")!=LOGIC_VERSION
                or c.get("check_completeness")!=check_comp
                or c.get("cleanup_enabled")!=cleanup):
            candidates.append((0,u)); continue
        result=c.get("result")
        if result=="ok":
            release_queue.append((c.get("judged_at") or 0,u,c.get("detail") or ""))
        elif result in ("stay","guard","dup") and now_ts-(c.get("judged_at") or 0) < CACHE_TTL:
            cache_skipped+=1
        else:
            # novideo（清理计时要逐轮跟）、transient（接口失败重试）、缓存过期：重新判定
            candidates.append((c.get("judged_at") or 0,u))
    candidates.sort(key=lambda x:(x[0],x[1]["path"]))
    judge_now=candidates[:JUDGE_PER_ROUND]
    judge_queued=len(candidates)-len(judge_now)
    stats={"judged":0,"stay":0,"novideo":0,"guard":0,"new_ok":0,"released":0,"dry_released":0,"dup":0}
    def set_cache(u,result,detail,info=None,video_count=0):
        cache[u["fid"]]={"name":u["name"],"path":u["path"],"fp":u["fp"],"result":result,
                         "detail":detail,"info":info or {},"video_count":video_count,
                         "judged_at":int(time.time()),"logic_version":LOGIC_VERSION,
                         "check_completeness":check_comp,"cleanup_enabled":cleanup}
    # 判定阶段：每轮最多 JUDGE_PER_ROUND 个（上次判定最旧优先轮转）
    for _,u in judge_now:
        name,path,fid=u["name"],u["path"],u["fid"]
        stats["judged"]+=1
        if u["is_dir"]:
            entries=ctx.walk(fid)
        else:
            entries=[{"fid":fid,"name":name,"size":None,"path":name,"mtime":"","is_dir":False}]
        files=[f for f in entries if not f.get("is_dir")]
        videos=[f for f in files if f["name"].rsplit(".",1)[-1].lower() in VIDEO_EXTS]
        guard=guard_reason(u,entries,videos)
        if guard:
            stats["guard"]+=1
            set_cache(u,"guard",guard,video_count=len(videos))
            lines.append("《%s》%s"%(path,guard))
            led["records"].append({"time":now_str(),"name":path,"action":"护栏跳过","detail":guard})
            continue
        if cleanup and not videos:
            stats["novideo"]+=1
            unknown=[f for f in files if f["name"].rsplit(".",1)[-1].lower() not in AUX_EXTS]
            if unknown:
                detail="无视频但含未知文件（%s），不动"%unknown[0]["name"]
                set_cache(u,"novideo",detail,video_count=0)
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail}); continue
            fp=content_fingerprint(name,entries)
            can_del,waited,changed=no_video_decide(led,fid,name,fp,time.time(),delay_min)
            what="空文件夹" if not files else "只有字幕/附属文件%d个"%len(files)
            if not can_del:
                detail="无视频（%s），%s已稳定%.0f/%d分钟，满%d分钟无变化再清理"%(
                    what,"刚有变化/新入库，重新计时；" if changed else "",waited,delay_min,delay_min)
                set_cache(u,"novideo",detail,video_count=0)
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail}); continue
            if u["is_root"]:
                detail="无视频（%s），但这是监控目录本身，不删"%what
                set_cache(u,"novideo",detail,video_count=0)
                led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail}); continue
            if dry:
                detail="[演练] 无视频（%s），将删进115回收站并清本地普通 strm"%what
                set_cache(u,"novideo",detail,video_count=0)
                lines.append("《%s》%s"%(path,detail))
                led["records"].append({"time":now_str(),"name":path,"action":"演练清理115","detail":detail})
                try:
                    desc=clean_local(roots,name,True,local_index())
                    if desc: lines.append("《%s》%s"%(path,desc)); led["records"].append({"time":now_str(),"name":path,"action":"演练清理本地","detail":desc})
                except Exception as e: lines.append("本地清理演练失败：%s"%e)
                continue
            r=ctx.api115("POST","https://webapi.115.com/rb/delete",{"pid":u["parent_id"],"fid[]":fid})
            if not r.get("state"):
                detail="无视频片目删除失败：%s（%s），下一轮重试"%(path,r.get("error") or r)
                set_cache(u,"transient",detail,video_count=0)
                lines.append(detail)
                led["records"].append({"time":now_str(),"name":path,"action":"清理失败","detail":detail}); continue
            detail="无视频（%s），已删进115回收站"%what
            lines.append("《%s》%s"%(path,detail))
            led["records"].append({"time":now_str(),"name":path,"action":"清理115","detail":detail})
            led.setdefault("cleaned_115",{})[fid]={"name":name,"path":path,"time":now_str(),"detail":detail}
            led.get("no_video_state",{}).pop(fid,None)
            cache.pop(fid,None)
            try:
                desc=clean_local(roots,name,False,local_index(),changed)
                if desc:
                    lines.append("《%s》%s"%(path,desc)); led["records"].append({"time":now_str(),"name":path,"action":"清理本地","detail":desc})
            except Exception as e:
                lines.append("《%s》本地清理失败：%s"%(path,e)); led["records"].append({"time":now_str(),"name":path,"action":"清理失败","detail":str(e)})
            continue
        if videos:
            led.get("no_video_state",{}).pop(fid,None)
        if videos and not check_comp:
            _m=TMDB_ID_RE.search(name or "")
            _eps=sorted({ep_of(v["name"]) for v in videos if ep_of(v["name"]) and ep_of(v["name"])[0]>0})
            ok, detail, info = True, "《%s》未检查完整性，有视频%d个直接放行" % (name, len(videos)), {
                "title":name,"tmdb_id":_m.group(1) if _m else "",
                "type":"剧集" if _eps else "电影","eps":[[s,e] for s,e in _eps]}
        else:
            ok, detail, info = judge(ctx, name, videos)
        if not ok:
            transient=any(k in detail for k in ("识别接口失败","识别上游失败","TMDB详情失败"))
            set_cache(u,"transient" if transient else "stay",detail,info,len(videos))
            stats["stay"]+=1
            led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail})
            continue
        dup, dup_detail = dedup_decide(info, share_index())
        if dup:
            set_cache(u,"dup",dup_detail,info,len(videos))
            stats["dup"]+=1
            lines.append("《%s》%s"%(path,dup_detail))
            led["records"].append({"time":now_str(),"name":path,"action":"已有同名跳过","detail":dup_detail})
            continue
        if dup_detail:
            detail=detail+"；"+dup_detail
        set_cache(u,"ok",detail,info,len(videos))
        stats["new_ok"]+=1
        release_queue.append((cache[fid]["judged_at"],u,detail))
    # 放行阶段：已判可放行排队，每轮最多 RELEASE_PER_ROUND 个（判定最早优先）
    release_queue.sort(key=lambda x:(x[0],x[1]["path"]))
    release_queued=[]
    for judged_at,u,detail in release_queue:
        name,path,fid=u["name"],u["path"],u["fid"]
        if moved>=RELEASE_PER_ROUND:
            release_queued.append(u); continue
        # 缓存放行也要过护栏（用收集到的直接子目录+缓存视频数，不重新 walk）
        cached_videos=(cache.get(fid) or {}).get("video_count") or 0
        guard=guard_reason(u,None,[None]*cached_videos)
        if guard:
            stats["guard"]+=1
            set_cache(u,"guard",guard,video_count=cached_videos)
            lines.append("《%s》%s"%(path,guard))
            led["records"].append({"time":now_str(),"name":path,"action":"护栏跳过","detail":guard})
            continue
        _info=(cache.get(fid) or {}).get("info") or {}
        dup, dup_detail = dedup_decide(_info, share_index())
        if dup:
            stats["dup"]+=1
            set_cache(u,"dup",dup_detail,_info,cached_videos)
            lines.append("《%s》%s"%(path,dup_detail))
            led["records"].append({"time":now_str(),"name":path,"action":"已有同名跳过","detail":dup_detail})
            continue
        if name in target_names:
            detail2="《%s》中转目录已有同名，留监控防冲突" % path
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":path,"action":"留监控目录","detail":detail2})
            release_queued.append(u); continue
        if dry:
            moved+=1; stats["dry_released"]+=1
            note_released_to_index(_info)
            lines.append("[演练] %s（%s），将移入中转目录"%(detail,path))
            led["records"].append({"time":now_str(),"name":path,"action":"演练放行","detail":detail})
            continue
        r=ctx.api115("POST","https://webapi.115.com/files/move",{"fid[]":fid,"pid":target})
        if not r.get("state"):
            detail2="移动失败：%s（%s），下一轮重试" % (path, r.get("error") or r)
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":path,"action":"移动失败","detail":detail2})
            if fid in cache: cache[fid]["judged_at"]=int(time.time())
            release_queued.append(u); continue
        moved+=1; stats["released"]+=1
        note_released_to_index(_info)
        led.setdefault("released",{})[fid]={"name":name,"path":path,"time":now_str(),"detail":detail}
        pend=led.setdefault("emby_pending",[])
        if not any(e.get("share_name")==name for e in pend):
            pend.append({"share_name":name,"type":"Created","time":now_str()})
        cache.pop(fid,None)
        lines.append("%s（%s），已移入中转目录"%(detail,path))
        led["records"].append({"time":now_str(),"name":path,"action":"放行","detail":detail})
    if moved and not dry:
        r=ctx.api("POST","/api/115-self-share-strm/run",{})
        led["last_trigger"]=int(time.time())
        lines.append("已触发本体分享扫描（%s）：%s" % (target_src, r.get("message","")))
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
             "留监控%d，无视频%d，护栏跳过%d，已有同名跳过%d，%s%d，排队放行%d" % (
             len(units),collect_stats.get("intermediate",0),stats["judged"],cache_skipped,
             judge_queued,stats["stay"],stats["novideo"],stats["guard"],stats["dup"],
             "演练放行" if dry else "放行",moved,len(release_queued)))
    if release_queued:
        summary+="（如 %s）" % "、".join(u["path"] for u in release_queued[:3])
    lines.append(summary)
    led["records"].append({"time":now_str(),"name":"本轮汇总","action":"演练汇总" if dry else "汇总","detail":summary})
    save_ledger(ctx,led)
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
_PAGE_FIELDS = [('action', 'select', 'check', ['check', 'scheduled', 'status']), ('token', 'secret', '', None), ('staging_folder_id', 'text', '', None), ('target_folder_id', 'text', '', None), ('interval_minutes', 'number', 30, (1, 10080)), ('enabled', 'boolean', True, None), ('check_completeness', 'boolean', True, None), ('cleanup_enabled', 'boolean', True, None), ('cleanup_delay_minutes', 'number', 10, (0, 10080)), ('local_strm_root', 'text', '', None), ('dry_run', 'boolean', False, None), ('emby_url', 'text', '', None), ('emby_api_key', 'secret', '', None), ('emby_path_prefix', 'text', '', None), ('emby_host_prefix', 'text', '', None)]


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
