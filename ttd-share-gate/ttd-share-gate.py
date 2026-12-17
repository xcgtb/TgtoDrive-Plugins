"""完整性守门分享：115监控目录（填路径名或ID）→判完整→移入本体转存目录→触发本体自建分享扫描。
检查完整性开（默认）：电影直接放行，剧集 TMDB 已完结且集数齐才放行，未完结/缺集/未识别留监控目录。
检查完整性关：有视频的项目直接放行，不查 TMDB 完结/缺集；清理逻辑照常。
清理：监控目录里无视频的空文件夹/纯附属项目，内容指纹连续10分钟无变化、无新入库才删除进115回收站（防误删）；
已放行项目对应的飞牛本地普通strm+字幕+附属文件联动删除，分享strm绝不删。
不取消分享；放行删源由本体扫描完成。"""

PLUGIN_MANIFEST = {'author': 'β',
 'description': '两个目录别搞混：本体自建分享侧选任意空目录当中转（不是真目录、勿放文件、关定时扫描，插件自动读自动清空）；插件侧监控目录才是真目录（往里放电影/剧集），填ID或路径。路径格式：从115根目录开始逐层用/分隔，如 '
                '影视媒体库/剧集/日韩剧集，不要带开头/、不要带115网盘前缀、目录名与115里完全一致。检查完整性开（默认）：电影直接放行、剧集等TMDB完结且集数齐才放行；关掉则有视频直接放行。放行自动移入本体中转空目录生成免转存分享strm（本体删源进回收站）；未完结/缺集留在监控目录。清理：无视频空文件夹/纯附属10分钟无变化删进115回收站，已放行联动删本地普通strm+字幕+附属（分享strm不删）。',
 'id': 'ttd-share-gate',
 'inputs': [{'default': 'check',
             'label': '运行动作',
             'name': 'action',
             'options': [{'label': '手动守门检查（立即）', 'value': 'check'},
                         {'label': '定时守门检查（按间隔）', 'value': 'scheduled'},
                         {'label': '查看守门记录', 'value': 'status'}],
             'type': 'select'},
            {'help': '系统工具-实用工具-OpenAPI创建，保存在本机settings.json',
             'label': 'OpenAPI令牌（必填）',
             'name': 'token',
             'type': 'password'},
            {'help': '往这个115文件夹放电影/剧集。可填ID或路径。路径格式：从115根目录开始逐层用/分隔，如 '
                     '影视媒体库/剧集/日韩剧集；不要带开头/、不要带115网盘前缀、目录名与115里完全一致。同名歧义/找不到报错列候选，不猜',
             'label': '监控目录（真目录，只填这一个）',
             'name': 'staging_folder_id',
             'type': 'text'},
            {'help': '不用填：本体自建分享侧选任意空目录当中转（不是真目录、勿放文件、关定时扫描），插件自动读取、自动移入、自动清空',
             'label': '本体中转目录（自动读取，勿填）',
             'name': 'target_folder_id',
             'type': 'text'},
            {'default': 30,
             'help': '定时守门检查时，两轮至少间隔这么久；手动检查不受限',
             'label': '检查间隔（分钟）',
             'name': 'interval_minutes',
             'type': 'number'},
            {'default': True, 'label': '启用守门', 'name': 'enabled', 'type': 'boolean'},
            {'default': True,
             'help': '开：电影直接过、剧集TMDB完结+集齐才放行。关：有视频直接放行，不查完结/缺集（清理照常）',
             'label': '检查完整性',
             'name': 'check_completeness',
             'type': 'boolean'},
            {'default': True,
             'help': '无视频空文件夹/纯附属删进115回收站；已放行联动删本地普通strm+字幕+附属，分享strm不删',
             'label': '启用清理',
             'name': 'cleanup_enabled',
             'type': 'boolean'},
            {'default': 10,
             'help': '无视频项目内容指纹连续这么久无变化、无新入库才删；有变化重新计时，防刚转存还没下完误删',
             'label': '无视频无变化清理（分钟）',
             'name': 'cleanup_delay_minutes',
             'type': 'number'},
            {'help': '留空自动按本体映射找：ENV_115_STRM_FOLDER_ID源目录名→strm/115网盘/<源目录名>，加manual组的strm_dir+folder_name，不写死目录名；分享影视库/待整理/未识别永不删。映射不对时才手动填覆盖',
             'label': '本地普通strm库路径（可空）',
             'name': 'local_strm_root',
             'type': 'text'},
            {'default': False, 'label': '演练模式（只判断不移动不删除）', 'name': 'dry_run', 'type': 'boolean'}],
 'name': '完整性守门分享',
 'schema_version': 1,
 'timeout': 600,
 'ui': {'components': [{'style': {'tone': 'warning'},
                        'text': '两个目录别搞混：①本体自建分享侧选任意空目录当中转（不是真目录、勿放文件、关定时扫描）；②插件侧监控目录才是真目录，往里放电影/剧集，填ID或路径。路径格式：从115根目录开始逐层用/分隔，如 '
                                '影视媒体库/剧集/日韩剧集，不要带开头/、不要带115网盘前缀、目录名与115里完全一致。另填令牌，定时选「定时守门检查」。检查完整性开（默认）：电影直接放行，剧集TMDB完结+集齐才放行；关掉有视频直接放行。分享不要取消，取消strm播不了。',
                        'type': 'alert'}],
        'layout': 'stack'},
 'version': '0.2.6'}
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
        raise RuntimeError("请填监控目录：路径名（如 影视媒体库/剧集/日韩剧集）或纯数字ID，并保存设置。")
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
                raise RuntimeError("监控目录路径找不到「%s」（在「%s」下），该层有：%s。请改路径名，不要填错层级。" % (
                    part, "/".join(parts[:i]) or "根目录", names))
            if len(hits)>1:
                cands="；".join("%s（ID尾号%s）" % (h.get("name"), str(h.get("id"))[-4:]) for h in hits)
                raise RuntimeError("监控目录路径「%s」在「%s」下有%d个同名目录，不猜：%s。请改填纯数字ID。" % (
                    part, "/".join(parts[:i]) or "根目录", len(hits), cands))
            parent=str(hits[0].get("id") or "")
            if not parent:
                raise RuntimeError("监控目录「%s」解析无ID，下一轮重试。" % part)
    except RuntimeError:
        raise
    except Exception as e:
        if cache.get(path):
            return cache[path], "监控目录「%s」解析接口失败，用缓存ID尾号%s（%s）" % (path, cache[path][-4:], e)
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
    except Exception: return {"records":[],"released":{},"last_check":0,"last_trigger":0,"no_video_state":{},"cleaned_local":{},"cleaned_115":{}}
def save_ledger(ctx, led):
    led["records"] = led.get("records",[])[-300:]
    (ctx.data_dir/"ledger.json").write_text(json.dumps(led,ensure_ascii=False,indent=1),encoding="utf-8")

def judge(ctx, top_name, videos):
    """返回 (放行bool, 说明, 识别信息)"""
    if not videos:
        return False, "没有视频文件，等待", {}
    sample = videos[0]["name"]
    # 文件夹名带 tmdb 标签优先
    rec = None
    m = re.search(r"\{tmdb-(\d+)\}", top_name)
    try:
        rec = ctx.api("POST","/api/ai-media-parser/recognize",
                      {"filename":sample,"parent_name":top_name})
    except Exception as e:
        return False, "识别接口失败，下一轮重试：%s" % e, {}
    if not rec.get("recognized"):
        if rec.get("upstream_failure"):
            return False, "识别上游失败，下一轮重试", {}
        return False, "未识别，留监控目录（改成标准命名后自动再判）", {}
    tmdb_id, mtype = str(rec.get("tmdb_id") or ""), (rec.get("media_type") or "").upper()
    title = rec.get("standard_title") or top_name
    eps = [ep_of(v["name"]) for v in videos]
    eps = [e for e in eps if e and e[0] > 0]
    if mtype == "MOVIE" or not eps:
        return True, "电影《%s》直接放行" % title, {"title":title,"tmdb_id":tmdb_id,"type":"电影"}
    # 剧集
    try:
        d = ctx.api("GET","/api/media/details/tmdb/tv/%s" % tmdb_id).get("data") or {}
    except Exception as e:
        return False, "TMDB详情失败，下一轮重试：%s" % e, {"title":title}
    status = str(d.get("status") or "")
    total = int(d.get("number_of_episodes") or 0)
    have = sorted(set(eps))
    info = {"title":d.get("title") or title,"tmdb_id":tmdb_id,"type":"剧集",
            "status":status,"total":total,"have":len(have)}
    if status.lower() not in ENDED:
        return False, "《%s》TMDB未完结（%s），已有%d集，留监控目录" % (info["title"],status or "未知",len(have)), info
    if not total:
        return False, "《%s》TMDB无总集数，留监控目录" % info["title"], info
    # 缺集：每季从1连续，且总数齐
    by_season = {}
    for s,e in have: by_season.setdefault(s,[]).append(e)
    gaps = []
    for s,es in sorted(by_season.items()):
        miss = [x for x in range(1,max(es)+1) if x not in es]
        if miss: gaps.append("S%02d缺%s" % (s,",".join(str(x) for x in miss[:20])))
    if len(have) < total:
        return False, "《%s》已完结但缺集：已有%d/%d集%s，留监控目录" % (
            info["title"],len(have),total,("；"+ "；".join(gaps)) if gaps else ""), info
    if gaps:
        return False, "《%s》集数够但有缺号：%s，留监控目录" % (info["title"],"；".join(gaps)), info
    return True, "《%s》已完结且集齐（%d/%d集），放行" % (info["title"],len(have),total), info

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

def local_strm_roots(ctx, params):
    """本地普通strm库是映射性目录，不写死名字。返回 (roots, 来源说明)。
    顺序：①设置手动填覆盖；②本体 ENV_115_STRM_FOLDER_ID 源目录逐个解析目录名，
    普通strm镜像生成在 /app/strm/115网盘/<源目录名>（别人叫什么名就跟什么名）；
    ③manual-strm-groups 的 strm_dir+folder_name。
    分享影视库/分享strm待整理/未识别一律排除，永不作为搜索根。"""
    v=(params.get("local_strm_root") or "").strip()
    if v:
        if _is_share_path(v):
            return [], "设置填的本地普通strm库路径指向分享目录（%s），拒绝作为删除搜索根" % v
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
        return [], "找不到本地普通strm库映射（本体ENV_115_STRM_FOLDER_ID/manual组均无），跳过本地清理不删，可在设置手动填路径"
    return roots, "本地普通strm库映射："+"；".join(srcs)

def find_local_dirs(roots, name):
    """在映射出的普通strm库里按 {tmdb-id}（优先）或同名找项目目录。
    分享影视库/分享strm待整理/未识别不在搜索根内，绝不会匹配到。"""
    m=re.search(r"\{tmdb-(\d+)\}", name)
    tag="{tmdb-%s}"%m.group(1) if m else None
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

def clean_local(roots, name, dry):
    """删已放行/已清理项目对应的本地普通strm+字幕+附属。返回说明或None(无本地目录)。
    核对：目录内每个.strm内容必须是普通play115，出现play115share整目录跳过。"""
    if not roots:
        return "无本地普通strm库映射，跳过不删"
    hits=find_local_dirs(roots,name)
    if not hits: return None
    if len(hits)>1:
        return "本地普通strm匹配到%d个目录不确定，跳过不删：%s"%(len(hits),"；".join(str(h) for h in hits))
    d=hits[0]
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
    for f in files: counts[f.suffix.lower().lstrip(".") or "无扩展"]=counts.get(f.suffix.lower().lstrip(".") or "无扩展",0)+1
    desc="、".join("%s %d个"%(k,v) for k,v in sorted(counts.items())) or "空目录"
    if dry:
        return "[演练] 将删本地普通strm目录 %s（%s）"%(d,desc)
    for f in files: f.unlink()
    for dp,dn,fn in os.walk(d,topdown=False):
        try: os.rmdir(dp)
        except OSError: pass
    return "已删本地普通strm目录 %s（%s）"%(d,desc)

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


def ui_table(records):
    rows = [[r.get("time",""),r.get("name",""),r.get("action",""),r.get("detail","")] for r in records[-30:][::-1]]
    return {"type":"table","label":"最近记录","headers":["时间","项目","动作","说明"],"rows":rows} if rows else {"type":"text","text":"暂无记录"}

def run(params, context):
    ctx = Ctx(params, context)
    led = load_ledger(ctx)
    action = (params or {}).get("action") or "check"
    if action == "status":
        msg = "守门记录共%d条，已放行%d项，已清本地%d项，已清115无视频%d项。上次检查：%s" % (
            len(led["records"]), len(led.get("released",{})), len(led.get("cleaned_local",{})), len(led.get("cleaned_115",{})),
            datetime.fromtimestamp(led["last_check"],TZ).strftime("%Y-%m-%d %H:%M:%S") if led.get("last_check") else "从未")
        return {"message":msg,"ui":[{"type":"heading","text":"完整性守门分享"},{"type":"alert","text":msg,"style":{"tone":"success"}},ui_table(led["records"])]}
    if not ctx.token:
        raise RuntimeError("请填 OpenAPI 令牌（系统工具-实用工具-OpenAPI创建）并保存设置。")
    if params.get("enabled") is False:
        return {"message":"插件已停用（启用开关关），本轮不检查。","ui":[{"type":"alert","text":"已停用，本轮不检查。","style":{"tone":"warning"}}]}
    staging, staging_desc = resolve_staging(ctx, params.get("staging_folder_id"), led)
    interval = int(params.get("interval_minutes") or 30)
    if action == "scheduled" and led.get("last_check") and time.time()-led["last_check"] < interval*60:
        return {"message":"距上次检查不足%d分钟，跳过。" % interval,"ui":[{"type":"text","text":"距上次检查不足%d分钟，跳过。" % interval}]}
    target, target_src = target_folder(params)
    if not target:
        raise RuntimeError("找不到本体转存目录：请先在本体自建分享设置里选转存目录，或在插件设置填本体转存目录ID。")
    if staging == target:
        raise RuntimeError("监控目录不能和本体中转目录相同。")
    dry = bool(params.get("dry_run"))
    cleanup = params.get("cleanup_enabled") is not False
    delay_min = int(params.get("cleanup_delay_minutes") or 10)
    led.pop("no_video_seen",None)  # 旧口径(连续观察)作废，改指纹无变化计时
    led["last_check"] = int(time.time())
    roots, roots_desc = local_strm_roots(ctx, params) if cleanup else ([], "")
    lines, moved = [staging_desc] + ([roots_desc] if cleanup else []), 0
    # 本体目录还有未清理项目：说明上轮扫描未完/失败，先等，不叠加移动
    target_items = ctx.list115(target)
    if target_items and not dry:
        if time.time() - led.get("last_trigger",0) > 900:
            r = ctx.api("POST","/api/115-self-share-strm/run",{})
            led["last_trigger"] = int(time.time())
            lines.append("本体转存目录还有%d项未清理，已重新触发本体扫描：%s" % (len(target_items), r.get("message","")))
        else:
            lines.append("本体转存目录还有%d项，扫描进行中，本轮不移动新项目。" % len(target_items))
        led["records"].append({"time":now_str(),"name":"本体转存目录","action":"等待","detail":lines[-1]})
        save_ledger(ctx,led)
        return {"message":"；".join(lines),"ui":[{"type":"alert","text":"；".join(lines),"style":{"tone":"warning"}},ui_table(led["records"])]}
    # 本体转存目录已空=上轮分享扫描完成，此时联动清已放行项目的本地普通strm
    if cleanup:
        for fid,info in list(led.get("released",{}).items()):
            if fid in led.get("cleaned_local",{}): continue
            try:
                desc = clean_local(roots, info.get("name",""), dry)
            except Exception as e:
                desc = "本地清理失败：%s，下一轮重试"%e
            if desc is None:
                if not dry: led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":"无本地普通strm目录"}
                continue
            lines.append("《%s》%s"%(info.get("name"),desc))
            led["records"].append({"time":now_str(),"name":info.get("name"),"action":"演练清理本地" if dry else "清理本地","detail":desc})
            if not dry and ("已删" in desc):
                led.setdefault("cleaned_local",{})[fid]={"name":info.get("name"),"time":now_str(),"detail":desc}
    tops = ctx.list115(staging)
    # 指纹状态只保留本轮仍在待检的项目，消失后重现重新计时
    _present={str(it.get("fid") or it.get("cid") or "") for it in tops}
    led["no_video_state"]={k:v for k,v in led.get("no_video_state",{}).items() if k in _present}
    if not tops:
        lines.append("监控目录为空。")
    target_names = { (it.get("n") or "") for it in target_items }
    for it in tops:
        name = it.get("n") or ""
        is_dir = not it.get("fid")
        fid = str(it.get("fid") or it.get("cid") or "")
        if fid in led.get("released",{}):
            continue
        if is_dir:
            entries = ctx.walk(fid)
        else:
            entries = [{"fid":fid,"name":name,"size":it.get("s"),"path":name,
                        "mtime":it.get("t") or it.get("te") or it.get("tu") or "","is_dir":False}]
        files = [f for f in entries if not f.get("is_dir")]
        videos = [f for f in files if f["name"].rsplit(".",1)[-1].lower() in VIDEO_EXTS]
        if cleanup and not videos:
            unknown=[f for f in files if f["name"].rsplit(".",1)[-1].lower() not in AUX_EXTS]
            if unknown:
                detail="没有视频文件，但含未知类型文件（%s），不动"%unknown[0]["name"]
                lines.append(detail); led["records"].append({"time":now_str(),"name":name,"action":"留监控目录","detail":detail}); continue
            fp=content_fingerprint(name,entries)
            can_del,waited,changed=no_video_decide(led,fid,name,fp,time.time(),delay_min)
            what="空文件夹" if not files else "只有字幕/附属文件%d个"%len(files)
            if not can_del:
                detail="没有视频文件（%s），%s内容已稳定%.0f/%d分钟，满%d分钟无变化无新入库再清理"%(
                    what,"刚有变化/新入库，重新计时；" if changed else "",waited,delay_min,delay_min)
                lines.append(detail); led["records"].append({"time":now_str(),"name":name,"action":"留监控目录","detail":detail}); continue
            if dry:
                detail="[演练] 没有视频文件（%s），将删除进115回收站并联动清本地普通strm"%what
                lines.append(detail); led["records"].append({"time":now_str(),"name":name,"action":"演练清理115","detail":detail})
                try:
                    desc=clean_local(roots,name,True)
                    if desc: lines.append("《%s》%s"%(name,desc)); led["records"].append({"time":now_str(),"name":name,"action":"演练清理本地","detail":desc})
                except Exception as e: lines.append("本地清理演练失败：%s"%e)
                continue
            r=ctx.api115("POST","https://webapi.115.com/rb/delete",{"pid":staging,"fid[]":fid})
            if not r.get("state"):
                detail="无视频项目删除失败：%s（%s），下一轮重试"%(name,r.get("error") or r)
                lines.append(detail); led["records"].append({"time":now_str(),"name":name,"action":"清理失败","detail":detail}); continue
            detail="没有视频文件（%s），已删除进115回收站"%what
            lines.append(detail); led["records"].append({"time":now_str(),"name":name,"action":"清理115","detail":detail})
            led.setdefault("cleaned_115",{})[fid]={"name":name,"time":now_str(),"detail":detail}
            led.get("no_video_state",{}).pop(fid,None)
            try:
                desc=clean_local(roots,name,False)
                if desc:
                    lines.append("《%s》%s"%(name,desc)); led["records"].append({"time":now_str(),"name":name,"action":"清理本地","detail":desc})
            except Exception as e:
                lines.append("《%s》本地清理失败：%s"%(name,e)); led["records"].append({"time":now_str(),"name":name,"action":"清理失败","detail":str(e)})
            continue
        if videos:
            led.get("no_video_state",{}).pop(fid,None)
        if videos and params.get("check_completeness") is False:
            ok, detail, info = True, "《%s》未检查完整性，有视频%d个直接放行" % (name, len(videos)), {}
        else:
            ok, detail, info = judge(ctx, name, videos)
        if not ok:
            lines.append(detail)
            led["records"].append({"time":now_str(),"name":name,"action":"留监控目录","detail":detail})
            continue
        if name in target_names:
            detail2 = "《%s》本体转存目录已有同名项目，留监控目录防冲突" % name
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":name,"action":"留监控目录","detail":detail2})
            continue
        if dry:
            lines.append("[演练] "+detail+"，将移入本体转存目录")
            led["records"].append({"time":now_str(),"name":name,"action":"演练放行","detail":detail})
            continue
        r = ctx.api115("POST","https://webapi.115.com/files/move",{"fid[]":fid,"pid":target})
        if not r.get("state"):
            detail2 = "移动失败：%s（%s），下一轮重试" % (name, r.get("error") or r)
            lines.append(detail2)
            led["records"].append({"time":now_str(),"name":name,"action":"移动失败","detail":detail2})
            continue
        moved += 1
        led.setdefault("released",{})[fid] = {"name":name,"time":now_str(),"detail":detail}
        lines.append(detail+"，已移入本体转存目录")
        led["records"].append({"time":now_str(),"name":name,"action":"放行","detail":detail})
    if moved and not dry:
        r = ctx.api("POST","/api/115-self-share-strm/run",{})
        led["last_trigger"] = int(time.time())
        lines.append("已触发本体自建分享扫描（%s）：%s" % (target_src, r.get("message","")))
    save_ledger(ctx,led)
    msg = "守门检查完成：" + ("；".join(lines) if lines else "无新项目")
    return {"message":msg,"ui":[{"type":"heading","text":"完整性守门分享"},
            {"type":"alert","text":msg,"style":{"tone":"success" if moved else "default"}},ui_table(led["records"])]}
