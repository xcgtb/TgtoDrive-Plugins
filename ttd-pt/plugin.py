import base64, hashlib, html as _html, http.cookiejar, json, os, re, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime

VERSION = "0.1.3"
DEFAULT_PT_BASE = "https://hhanclub.net"
CATEGORY = "pt"
FREE_TAG = "pt-free"
UPLOADED_TAG = "pt-uploaded"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ttd-pt/" + VERSION

# ---------- 通用 ----------

def _params(context):
    return (context or {}).get("params") or {}

def _pt_base(params):
    return ((params.get("pt_base") or "").strip() or DEFAULT_PT_BASE).rstrip("/")

def _qb_base(params):
    return (params.get("qb_url") or "").strip().rstrip("/")

def _truthy(v, default=True):
    if v is None:
        return default
    if isinstance(v, str):
        return v.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(v)

def _strip_tags(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", _html.unescape(s)).strip()

def _size_bytes(text):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(TB|GB|MB|KB|T|G|M)(?![A-Za-z])", text or "", re.I)
    if not m:
        return "", 0
    num, unit = float(m.group(1)), m.group(2).upper()
    unit = {"T": "TB", "G": "GB", "M": "MB"}.get(unit, unit)
    mult = {"TB": 1024 ** 4, "GB": 1024 ** 3, "MB": 1024 ** 2, "KB": 1024}[unit]
    return "%g %s" % (num, unit), int(num * mult)

def _fmt_speed(n):
    n = float(n or 0)
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if n < 1024 or unit == "GB/s":
            return "%.1f %s" % (n, unit)
        n /= 1024

# ---------- NexusPHP 解析 ----------

_FREE_RE = re.compile(
    r"pro_free|class=[\"'][^\"']*\bfree\b|alt=[\"']Free|>\s*免费\s*<|"
    r"免费(?:种|下载)|Free\s*leech|2X\s*Free", re.I)
_FREE_UNTIL_RE = re.compile(
    r"(?:免费(?:至|到期|截止|结束)?|Free\s+until|free\s+until)\s*[:：]?\s*"
    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)")
_FREE_LEFT_RE = re.compile(r"剩余\s*([0-9]+\s*(?:天|时|小时|分)[0-9天时分秒\s]*)")

def is_free(item):
    return bool((item or {}).get("free"))

def parse_nexusphp(page_html, base):
    """解析 NexusPHP torrents.php 列表：标题/大小/做种/下载/免费/到期/id。"""
    base = (base or DEFAULT_PT_BASE).rstrip("/")
    items, seen = [], set()
    rows = re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", page_html or "")
    if not rows:
        rows = [page_html or ""]
    for row in rows:
        dm = re.search(r"download\.php\?id=(\d+)", row)
        if not dm:
            continue
        tid = dm.group(1)
        if tid in seen:
            continue
        title = ""
        tm = re.search(r"(?is)<a[^>]+href=[\"'][^\"']*details\.php\?id=%s[^\"']*[\"'][^>]*"
                       r"(?:title=[\"']([^\"']+)[\"'])?[^>]*>(.*?)</a>" % tid, row)
        if tm:
            title = _strip_tags(tm.group(1) or tm.group(2))
        if not title:
            tm2 = re.search(r"(?is)title=[\"']([^\"']{4,})[\"']", row)
            title = _strip_tags(tm2.group(1)) if tm2 else ""
        if not title:
            continue
        seen.add(tid)
        cells = [_strip_tags(c) for c in re.findall(r"(?is)<td[^>]*>(.*?)</td>", row)]
        size, size_b, size_idx = "", 0, -1
        for i, c in enumerate(cells):
            s, b = _size_bytes(c)
            if s and re.fullmatch(r"[\d.]+\s*(?:TB|GB|MB|KB|T|G|M)", c.strip(), re.I):
                size, size_b, size_idx = s, b, i
                break
        if not size:
            size, size_b = _size_bytes(_strip_tags(row))
        nums = []
        if size_idx >= 0:
            for c in cells[size_idx + 1:]:
                m = re.fullmatch(r"(\d[\d,]*)", c.strip())
                nums.append(int(m.group(1).replace(",", "")) if m else None)
        seeders = next((n for n in nums if n is not None), 0)
        rest = [n for n in nums[nums.index(seeders) + 1:] if n is not None] \
            if seeders in nums else []
        leechers = rest[0] if rest else 0
        free = bool(_FREE_RE.search(row))
        free_until = ""
        if free:
            um = _FREE_UNTIL_RE.search(_html.unescape(row)) or \
                _FREE_UNTIL_RE.search(_strip_tags(row))
            if um:
                free_until = um.group(1).strip()
            else:
                lm = _FREE_LEFT_RE.search(_strip_tags(row))
                if lm:
                    free_until = "剩余" + lm.group(1).strip()
        items.append({
            "id": tid, "title": title[:500], "size": size, "size_bytes": size_b,
            "seeders": seeders, "leechers": leechers, "free": free,
            "free_until": free_until,
            "download_url": base + "/download.php?id=" + tid,
            "detail_url": base + "/details.php?id=" + tid,
        })
    return items

def sort_items(items, free_first=True):
    def key(it):
        return (0 if (free_first and it.get("free")) else 1,
                -(it.get("seeders") or 0), -(it.get("size_bytes") or 0))
    return sorted(items, key=key)

def parse_userdetails(page_html):
    """解析 userdetails.php 的上传/下载/分享率/憨豆（魔力），解析不到返回 {}。"""
    text = _strip_tags(page_html)
    out = {}
    for field, pats in (
        ("uploaded", [r"上传量\s*[:：]?\s*([\d.]+\s*(?:TB|GB|MB))",
                      r"Uploaded\s*[:：]?\s*([\d.]+\s*(?:TB|GB|MB))"]),
        ("downloaded", [r"下载量\s*[:：]?\s*([\d.]+\s*(?:TB|GB|MB))",
                        r"Downloaded\s*[:：]?\s*([\d.]+\s*(?:TB|GB|MB))"]),
        ("ratio", [r"分享率\s*[:：]?\s*([\d.]+|∞|Inf)",
                   r"Ratio\s*[:：]?\s*([\d.]+|∞|Inf)"]),
        ("bonus", [r"(?:憨豆|魔力值?|Bonus)\s*[:：]?\s*([\d,]+\.?\d*)"]),
    ):
        for pat in pats:
            m = re.search(pat, text, re.I)
            if m:
                out[field] = m.group(1).strip()
                break
    return out

# ---------- 种子文件校验（防 ID 错位） ----------

def _bdecode(data, i=0):
    c = data[i:i + 1]
    if c == b"i":
        j = data.index(b"e", i)
        return int(data[i + 1:j]), j + 1
    if c == b"l":
        out, i = [], i + 1
        while data[i:i + 1] != b"e":
            v, i = _bdecode(data, i)
            out.append(v)
        return out, i + 1
    if c == b"d":
        out, i = {}, i + 1
        while data[i:i + 1] != b"e":
            k, i = _bdecode(data, i)
            v, i = _bdecode(data, i)
            out[k] = v
        return out, i + 1
    j = data.index(b":", i)
    n = int(data[i:j])
    return data[j + 1:j + 1 + n], j + 1 + n

def torrent_info(data):
    """返回 (种子名, infohash)；解析不了返回 ('', '')。"""
    try:
        meta, _ = _bdecode(data)
        info = meta.get(b"info") or {}
        name = info.get(b"name.utf-8") or info.get(b"name") or b""
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        idx = data.find(b"4:info")
        _, end = _bdecode(data, idx + 6)
        return name, hashlib.sha1(data[idx + 6:end]).hexdigest()
    except Exception:
        return "", ""

def _norm(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (s or "").lower())

def torrent_name_matches(torrent_name, expected_title):
    """种子名须含目标标题关键词：中文整段或英文主词命中，防 ID 错位误加。"""
    name_n = _norm(torrent_name)
    if not name_n or not (expected_title or "").strip():
        return False
    title = expected_title.strip()
    cjk = re.findall(r"[\u4e00-\u9fff]{2,}", title)
    for chunk in cjk:
        if chunk in torrent_name or _norm(chunk) in name_n:
            return True
    tokens = [t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}|\d{4}", title)
              if t.lower() not in ("the", "and", "1080p", "2160p", "720p",
                                   "bluray", "web", "dl", "hdtv", "remux")]
    if not tokens:
        return bool(cjk) and False
    hit = sum(1 for t in tokens if t in name_n)
    return hit >= max(1, (len(tokens) + 1) // 2)

# ---------- qBittorrent WebUI API ----------

def port_guard_decision(current, target):
    """偏离才改回：返回要设置的新端口，相等/守卫关/无效返回 None。"""
    try:
        target = int(target or 0)
        current = int(current)
    except Exception:
        return None
    if target <= 0 or target > 65535 or current == target:
        return None
    return target

def build_qb_add_fields(params, free=False):
    fields = {"category": CATEGORY, "tags": FREE_TAG if free else "pt",
              "paused": "false", "skip_checking": "false"}
    save = (params.get("local_download_dir") or "").strip()
    if save:
        fields["savepath"] = save
    return fields

class QB:
    def __init__(self, params):
        self.base = _qb_base(params)
        self.params = params
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar))
        self._logged = False

    def _req(self, path, data=None, headers=None, timeout=6):
        req = urllib.request.Request(
            self.base + path, data=data,
            headers={"User-Agent": UA, "Referer": self.base + "/",
                     **(headers or {})})
        with self.opener.open(req, timeout=timeout) as r:
            return r.read()

    def login(self):
        if self._logged:
            return
        user = (self.params.get("qb_username") or "").strip()
        if user:
            body = urllib.parse.urlencode(
                {"username": user,
                 "password": self.params.get("qb_password") or ""}).encode()
            out = self._req("/api/v2/auth/login", data=body, headers={
                "Content-Type": "application/x-www-form-urlencoded"})
            # qB 5.x 登录成功返回 204 空响应，旧版返回 Ok.；只有 Fails. 才算失败
            if b"Fails" in out:
                raise ValueError("qB 登录失败，核对用户名/密码")
        self._logged = True

    def get_json(self, path):
        self.login()
        return json.loads(self._req(path).decode("utf-8", "replace"))

    def get_text(self, path):
        self.login()
        return self._req(path).decode("utf-8", "replace").strip()

    def version(self):
        return self.get_text("/api/v2/app/version")

    def preferences(self):
        return self.get_json("/api/v2/app/preferences")

    def torrents(self):
        return self.get_json("/api/v2/torrents/info")

    def set_listen_port(self, port):
        self.login()
        body = urllib.parse.urlencode(
            {"json": json.dumps({"listen_port": int(port)})}).encode()
        self._req("/api/v2/app/setPreferences", data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded"})

    def add_torrent_file(self, data, filename, fields):
        self.login()
        boundary = "----ttdpt" + hashlib.md5(data[:1024]).hexdigest()
        parts = []
        for k, v in fields.items():
            parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\""
                          "\r\n\r\n%s\r\n" % (boundary, k, v)).encode())
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"torrents\"; "
                      "filename=\"%s\"\r\nContent-Type: application/x-bittorrent"
                      "\r\n\r\n" % (boundary, filename)).encode() + data + b"\r\n")
        parts.append(("--%s--\r\n" % boundary).encode())
        out = self._req("/api/v2/torrents/add", data=b"".join(parts), headers={
            "Content-Type": "multipart/form-data; boundary=" + boundary},
            timeout=30)
        return out.decode("utf-8", "replace").strip()

def _qb(params):
    if not _qb_base(params):
        raise ValueError("未填 qB 地址：到实用工具「PT资源」填 qB 地址保存后再试")
    return QB(params)

def guard_port(params, qb=None):
    """端口守卫：只在偏离时改回并记录，绝不删种。返回说明 dict。"""
    target = params.get("listen_port_guard", 51413)
    try:
        target = int(target)
    except Exception:
        target = 51413
    qb = qb or _qb(params)
    current = (qb.preferences() or {}).get("listen_port")
    fix = port_guard_decision(current, target)
    if fix is not None:
        qb.set_listen_port(fix)
        return {"current": current, "target": target, "fixed": True,
                "message": "做种端口 %s 偏离，已改回 %s" % (current, fix)}
    return {"current": current, "target": target, "fixed": False,
            "message": "做种端口 %s 正常" % current if target > 0
                       else "端口守卫已关闭"}

# ---------- PT 请求 / 账号密码登录 ----------

def _pt_configured(params, context=None):
    return bool((params.get("pt_cookie") or "").strip()
                or ((params.get("pt_username") or "").strip()
                    and (params.get("pt_password") or ""))
                or _cached_cookie(params, context))

def _cached_cookie(params, context=None):
    state = _load_state(context)
    if state.get("pt_cookie_base") == _pt_base(params):
        return (state.get("pt_cookie_cache") or "").strip()
    return ""

def _pt_cookie(params, context=None):
    # 手填 Cookie 优先，其次账号密码登录后缓存的 Cookie
    return (params.get("pt_cookie") or "").strip() or _cached_cookie(params, context)

def _pt_get(params, path, timeout=20, context=None):
    cookie = _pt_cookie(params, context)
    headers = {"User-Agent": UA}
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(_pt_base(params) + path, headers=headers)
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), r.headers.get_content_type()
        except Exception as e:
            last = e
            if attempt < 2:
                time.sleep(0.6)
    raise last

def parse_login_form(page_html):
    """解析 NexusPHP login.php：是否要图形验证码 + imagehash。"""
    page = page_html or ""
    m = re.search(r'name=["\']imagehash["\'][^>]*value=["\']([^"\']*)', page) or \
        re.search(r'value=["\']([^"\']*)["\'][^>]*name=["\']imagehash', page)
    return {"need_captcha": "imagestring" in page,
            "imagehash": m.group(1) if m else ""}

def build_login_fields(params, imagestring="", imagehash=""):
    return {"username": (params.get("pt_username") or "").strip(),
            "password": params.get("pt_password") or "",
            "secret": "", "two_step_code": "",
            "imagestring": (imagestring or "").strip(),
            "imagehash": imagehash or "",
            "securelogin": "no", "ssl": "no"}

def _pt_login(params, context=None, imagestring="", imagehash=""):
    """账号密码 POST takelogin.php 拿 Cookie 并缓存。站点要验证码时
    必须带 imagestring/imagehash（侧边栏输一次），否则抛错提示去输。"""
    user = (params.get("pt_username") or "").strip()
    if not user or not (params.get("pt_password") or ""):
        raise ValueError("未填 PT 用户名/密码：到实用工具「PT资源」填好保存")
    base = _pt_base(params)
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    if not imagehash:
        req = urllib.request.Request(base + "/login.php",
                                     headers={"User-Agent": UA})
        with opener.open(req, timeout=20) as r:
            form = parse_login_form(r.read().decode("utf-8", "replace"))
        if form["need_captcha"] and not (imagestring or "").strip():
            raise ValueError("站点要图形验证码：打开侧边栏「PT资源」点获取验证码，"
                             "输一次即可，之后 Cookie 自动缓存")
        imagehash = form["imagehash"]
    body = urllib.parse.urlencode(
        build_login_fields(params, imagestring, imagehash)).encode()
    req = urllib.request.Request(base + "/takelogin.php", data=body, headers={
        "User-Agent": UA, "Referer": base + "/login.php",
        "Content-Type": "application/x-www-form-urlencoded"})
    with opener.open(req, timeout=20) as r:
        page = r.read().decode("utf-8", "replace")
    cookie = "; ".join("%s=%s" % (c.name, c.value) for c in jar)
    if "c_secure_uid" not in cookie:
        if "imagestring" in page or "验证码" in page:
            raise ValueError("验证码不对或已过期，重新获取验证码再登录")
        raise ValueError("PT 登录失败，核对用户名/密码（开了两步验证的站请改用 Cookie）")
    try:
        req = urllib.request.Request(base + "/index.php",
                                     headers={"User-Agent": UA, "Cookie": cookie})
        with urllib.request.urlopen(req, timeout=15) as r:
            home = r.read().decode("utf-8", "replace")
        if _is_login_page(home):
            raise ValueError("PT 登录未生效（站点没认登录态），重新获取验证码再登录")
    except ValueError:
        raise
    except Exception:
        pass  # 网络抖动时不误判，搜索时还会再验
    state = _load_state(context)
    state["pt_cookie_cache"] = cookie
    state["pt_cookie_base"] = base
    state["pt_login_at"] = datetime.now().isoformat(timespec="seconds")
    _save_state(context, state)
    try:
        os.chmod(_state_path(context), 0o600)
    except Exception:
        pass
    return cookie

def _pt_captcha(params):
    """取登录验证码图（base64 data URI）给侧边栏显示，不落盘。"""
    base = _pt_base(params)
    req = urllib.request.Request(base + "/login.php", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        form = parse_login_form(r.read().decode("utf-8", "replace"))
    if not form["need_captcha"]:
        return {"need_captcha": False, "imagehash": "", "image": ""}
    url = (base + "/image.php?action=regimage&imagehash="
           + urllib.parse.quote(form["imagehash"]) + "&secret=")
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Referer": base + "/login.php"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw, ctype = r.read(), r.headers.get_content_type() or "image/png"
    return {"need_captcha": True, "imagehash": form["imagehash"],
            "image": "data:%s;base64,%s" % (ctype, base64.b64encode(raw).decode())}

def _is_login_page(page):
    return "takelogin.php" in page or ("login.php" in page
                                        and "download.php?id=" not in page
                                        and "logout.php" not in page)

def pt_search(params, kw, context=None):
    if not _pt_configured(params, context):
        raise ValueError("未登录 PT：到实用工具「PT资源」填 PT 用户名/密码，"
                         "再到侧边栏输验证码登录（或直接填 Cookie）")
    q = urllib.parse.quote(kw)
    path = "/torrents.php?search=%s&search_area=0&incldead=1" % q
    raw, _ = _pt_get(params, path, context=context)
    page = raw.decode("utf-8", "replace")
    if _is_login_page(page):
        if (params.get("pt_cookie") or "").strip():
            raise ValueError("PT Cookie 已失效，重新复制 Cookie，或改用账号密码登录")
        _pt_login(params, context)  # 无验证码时自动重登，有验证码抛错提示侧边栏输
        raw, _ = _pt_get(params, path, context=context)
        page = raw.decode("utf-8", "replace")
        if _is_login_page(page):
            raise ValueError("PT 登录态失效，打开侧边栏「PT资源」重新登录")
    items = parse_nexusphp(page, _pt_base(params))
    return sort_items(items, _truthy(params.get("free_first"), True))

def _remark(it):
    bits = ["PT"]
    bits.append("免费" + (("至 " + it["free_until"]) if it.get("free_until") else "")
                if it.get("free") else "非免费")
    if it.get("seeders") is not None:
        bits.append("做种 %s" % it["seeders"])
    return " · ".join(bits)

# ---------- 状态文件（待秒传清单） ----------

def _state_path(context):
    base = (context or {}).get("data_dir") or \
        os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "pt_state.json")

def _load_state(context):
    try:
        with open(_state_path(context), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _save_state(context, state):
    try:
        with open(_state_path(context), "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception:
        pass

def _pending_completed(torrents, state):
    marked = set(state.get("uploaded") or [])
    out = []
    for t in torrents or []:
        if float(t.get("progress") or 0) >= 1.0 and \
                (t.get("hash") or "") not in marked and \
                UPLOADED_TAG not in (t.get("tags") or ""):
            out.append({"hash": t.get("hash") or "", "name": t.get("name") or "",
                        "size": t.get("size") or 0,
                        "save_path": t.get("save_path") or "",
                        "category": t.get("category") or "",
                        "status": "待上传确认"})
    return out

# ---------- 本体入口 ----------

def run(params, context):
    """心跳：端口守卫 + 完成检测写待秒传清单。不删本地、不自动上传。"""
    params = params or _params(context)
    if not _qb_base(params):
        return "PT资源：未填 qB 地址，心跳跳过。打开侧边栏「PT资源」看面板。"
    try:
        qb = _qb(params)
        guard = guard_port(params, qb)
        torrents = qb.torrents()
    except Exception as e:
        return "PT资源心跳失败：%s" % str(e)[:160]
    state = _load_state(context)
    pending = _pending_completed(torrents, state)
    state["pending_upload"] = pending
    state["last_check"] = datetime.now().isoformat(timespec="seconds")
    state["port_guard"] = guard
    if params.get("target_115_dir"):
        state["target_115_dir"] = params["target_115_dir"]
    _save_state(context, state)
    return ("PT资源：%s；种子 %d 个，已完成待秒传 %d 个（待上传确认，"
            "不自动上传、不删本地）。" % (guard["message"], len(torrents), len(pending)))

def search_resources(query, params, context):
    kw = ((query or {}).get("title") or "").strip()
    if not kw or not _pt_configured(params, context):
        return {"items": []}
    try:
        found = pt_search(params, kw, context)
    except Exception:
        return {"items": []}
    out = []
    for it in found[:60]:
        out.append({
            "title": it["title"], "url": it["detail_url"],
            "size": it["size"], "seeders": it["seeders"], "free": it["free"],
            "free_until": it["free_until"], "remark": _remark(it),
            "provider": "115", "target_provider": "115",
            "link_type": "offline", "resource_type": "pt", "pan_type": "pt",
            "pt_id": it["id"], "download_url": it["download_url"],
        })
    return {"items": out}

def _status(params, context=None):
    return {
        "version": VERSION,
        "qb_configured": bool(_qb_base(params)),
        "qb_url": _qb_base(params),
        "qb_password_saved": bool((params.get("qb_password") or "").strip()),
        "pt_base": _pt_base(params),
        "cookie_saved": bool((params.get("pt_cookie") or "").strip()),
        "pt_login_saved": bool((params.get("pt_username") or "").strip()
                               and (params.get("pt_password") or "")),
        "cookie_cached": bool(_cached_cookie(params, context)),
        "rss_saved": bool((params.get("pt_rss") or "").strip()),
        "only_free": _truthy(params.get("only_free"), True),
        "free_first": _truthy(params.get("free_first"), True),
        "listen_port_guard": params.get("listen_port_guard", 51413),
        "target_115_dir": params.get("target_115_dir") or "",
    }

def _panel(params, context):
    out = {"status": _status(params, context)}
    try:
        qb = _qb(params)
        out["qb_version"] = qb.version()
        torrents = qb.torrents()
        prefs = qb.preferences() or {}
        target = params.get("listen_port_guard", 51413)
        out.update({
            "torrent_count": len(torrents),
            "dl_speed": _fmt_speed(sum(t.get("dlspeed") or 0 for t in torrents)),
            "up_speed": _fmt_speed(sum(t.get("upspeed") or 0 for t in torrents)),
            "seeding_count": sum(1 for t in torrents if (t.get("state") or "")
                                 in ("uploading", "stalledUP", "forcedUP", "queuedUP")),
            "free_seed_count": sum(1 for t in torrents
                                   if FREE_TAG in (t.get("tags") or "")
                                   and float(t.get("progress") or 0) >= 1.0),
            "listen_port": prefs.get("listen_port"),
            "port_ok": port_guard_decision(prefs.get("listen_port"), target) is None,
            "pending_upload": _pending_completed(torrents, _load_state(context)),
        })
    except Exception as e:
        out["qb_error"] = str(e)[:200]
    if not _pt_configured(params, context):
        out["account"] = {"configured": False,
                          "message": "未登录：填 PT 用户名/密码后侧边栏输验证码登录"}
    else:
        try:
            raw, _ = _pt_get(params, "/userdetails.php", timeout=8, context=context)
            acct = parse_userdetails(raw.decode("utf-8", "replace"))
            out["account"] = ({"configured": True, **acct} if acct else
                              {"configured": True,
                               "message": "账号数据解析不到，登录可能失效，侧边栏重新登录"})
        except Exception as e:
            out["account"] = {"configured": True,
                              "message": "账号数据读取失败：%s" % str(e)[:120]}
    return out

def _add(params, payload, context):
    tid = str(payload.get("id") or "").strip()
    title = (payload.get("title") or "").strip()
    if not tid.isdigit() or not title:
        return {"error": "种子信息不完整，重新搜索再加入"}
    only_free = _truthy(params.get("only_free"), True)
    free = bool(payload.get("free"))
    if only_free:
        # 不信前端传的免费标记：回站内核实该 id 当前是否免费
        try:
            kw = re.split(r"[\s\[\(]", title)[0] or title
            found = {it["id"]: it for it in pt_search(params, kw)}
        except Exception as e:
            return {"error": "无法核实免费状态，未加入：%s" % str(e)[:140]}
        hit = found.get(tid)
        if hit is None:
            return {"error": "站内未核实到该种子（可能已下架/免费结束），未加入"}
        free = bool(hit.get("free"))
        if not free:
            return {"error": "只下免费已开启：该种子非免费，未加入"}
    try:
        data, _ = _pt_get(params, "/download.php?id=" + tid, timeout=30, context=context)
    except Exception as e:
        return {"error": "下载 .torrent 失败：%s" % str(e)[:140]}
    name, infohash = torrent_info(data)
    if not name or not infohash:
        return {"error": "种子文件解析不了（可能登录失效返回了网页），未加入"}
    if not torrent_name_matches(name, title):
        return {"error": "种子名与目标不符（防 ID 错位），未加入：%s" % name[:120]}
    try:
        qb = _qb(params)
        for t in qb.torrents():
            if (t.get("hash") or "").lower() == infohash.lower():
                return {"ok": True, "already": True,
                        "message": "qB 里已有该种子，不重复加：%s" % name[:100]}
        fields = build_qb_add_fields(params, free=free)
        resp = qb.add_torrent_file(data, tid + ".torrent", fields)
    except Exception as e:
        return {"error": "加入 qB 失败：%s" % str(e)[:160]}
    if resp and "Ok" not in resp and "Fails" in resp:
        return {"error": "qB 返回：%s" % resp[:120]}
    return {"ok": True, "hash": infohash,
            "message": "已加入 qB（分类 %s%s）：%s"
                       % (CATEGORY, "，免费种" if free else "", name[:100])}

def handle_page_action(action, payload, context):
    payload = payload or {}
    params = _params(context)
    if action == "status":
        return _status(params, context)
    if action == "captcha":
        try:
            return _pt_captcha(params)
        except Exception as e:
            return {"error": "取验证码失败：%s" % str(e)[:140]}
    if action == "login":
        try:
            _pt_login(params, context,
                      imagestring=payload.get("imagestring") or "",
                      imagehash=payload.get("imagehash") or "")
        except Exception as e:
            return {"error": str(e)[:200]}
        return {"ok": True, "message": "PT 登录成功，Cookie 已缓存",
                **_status(params, context)}
    if action == "panel":
        return _panel(params, context)
    if action == "search":
        kw = (payload.get("kw") or "").strip()[:120]
        if not kw:
            return {"items": [], "error": "先输入关键词"}
        try:
            items = pt_search(params, kw, context)
        except Exception as e:
            return {"items": [], "error": str(e)[:200]}
        for it in items:
            it["remark"] = _remark(it)
        return {"items": items[:60], "kw": kw, **_status(params, context)}
    if action == "add":
        return _add(params, payload, context)
    raise ValueError("未知页面动作：" + str(action))
