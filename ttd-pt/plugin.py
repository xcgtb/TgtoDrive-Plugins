import base64, hashlib, html as _html, http.cookiejar, json, os, re, time
import urllib.error, urllib.parse, urllib.request
import ssl, tempfile
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

VERSION = "0.1.8"
DEFAULT_PT_BASE = "https://hhanclub.net"
CATEGORY = "pt"
FREE_TAG = "pt-free"
UPLOADED_TAG = "pt-uploaded"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ttd-pt/" + VERSION

# ---------- 通用 ----------

def _params(context):
    return (context or {}).get("params") or {}

def _pt_base(params):
    base = ((params.get("pt_base") or "").strip() or DEFAULT_PT_BASE).rstrip("/")
    url = urllib.parse.urlsplit(base)
    if url.scheme not in ("https", "http") or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("请填写 PT 站点地址，不要包含账号、密码或查询参数")
    return base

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
    m = re.search(r"(\d+(?:\.\d+)?)\s*([TGKM]i?B|T|G|M)(?![A-Za-z])", text or "", re.I)
    if not m:
        return "", 0
    num, unit = float(m.group(1)), m.group(2).upper()
    unit = {"T": "TB", "G": "GB", "M": "MB"}.get(unit, unit)
    mult = {"TB": 1024 ** 4, "GB": 1024 ** 3, "MB": 1024 ** 2, "KB": 1024}[unit.replace("I", "")]
    return "%g %s" % (num, unit.replace("I", "i")), int(num * mult)

def _fmt_speed(n):
    n = float(n or 0)
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if n < 1024 or unit == "GB/s":
            return "%.1f %s" % (n, unit)
        n /= 1024

# ---------- NexusPHP 解析 ----------

_FREE_BADGE = re.compile(
    r"(?:pro_)?(?:free(?:2up|leech)?|twoupfree|2x\s*free)|免费(?:种|下载)?|2x免费", re.I)
_FREE_UNTIL_RE = re.compile(
    r"(?:免费(?:至|到期|截止|结束)?|free\s+until)\s*[:：]?\s*"
    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)", re.I)
_FREE_LEFT_RE = re.compile(r"剩余\s*((?:\d+\s*(?:天|小时|时|分钟|分|秒)\s*)+)")
_SITE_TZ = timezone(timedelta(hours=8))


def is_free(item, now=None):
    """无时区的站内日期按北京时间解析。相对倒计时从本次查询起算。"""
    if not item or not item.get("free"):
        return False
    limit = item.get("free_until") or ""
    if not limit:
        return True
    now = time.time() if now is None else now
    if limit.startswith("剩余"):
        seconds = {"天": 86400, "小时": 3600, "时": 3600, "分钟": 60, "分": 60, "秒": 1}
        duration = sum(int(n) * seconds[u] for n, u in
                       re.findall(r"(\d+)\s*(天|小时|时|分钟|分|秒)", limit))
        return now < item.get("checked_at", now) + duration
    fmt = ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S")[limit.count(":")]
    try:
        end = datetime.strptime(limit.replace("/", "-"), fmt).replace(tzinfo=_SITE_TZ)
        return now < end.timestamp()
    except ValueError:
        return False


class _Listing(HTMLParser):
    """保留嵌套标题表外层的大小和做种列。只配对同一行同一 ID 的详情与下载。"""
    def __init__(self):
        super().__init__()
        self.rows = []
        self.stack = []
        self.anchor = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "tr":
            self.stack.append({"ids": set(), "titles": {}, "cells": [], "badges": []})
        if not self.stack:
            return
        row = self.stack[-1]
        if tag == "td":
            row["cells"].append([])
        if tag == "a":
            link = (attrs.get("href") or "").split("#", 1)[0]
            path, _, query = link.partition("?")
            kind = path.rsplit("/", 1)[-1].lower()
            tid = urllib.parse.parse_qs(query).get("id", [""])[0]
            if tid.isdecimal():
                if kind == "download.php":
                    row["ids"].add(tid)
                if kind == "details.php":
                    self.anchor = (tid, attrs.get("title") or "", [])
        if self.anchor is None and tag in ("img", "span", "font", "b", "strong", "i"):
            row["badges"].extend((attrs.get("class") or "").split())
            row["badges"].extend((attrs.get("alt") or "", attrs.get("title") or ""))

    def handle_data(self, data):
        if not self.stack or not data.strip():
            return
        row = self.stack[-1]
        if row["cells"]:
            row["cells"][-1].append(data.strip())
        if self.anchor is not None:
            self.anchor[2].append(data)
        elif re.match(r"^(?:免费|剩余|free|2x)", data.strip(), re.I):
            row["badges"].append(data.strip())

    def handle_endtag(self, tag):
        if not self.stack:
            return
        row = self.stack[-1]
        if tag == "a" and self.anchor:
            tid, title, text = self.anchor
            title = " ".join((title.strip() or "".join(text)).split())
            if title:
                row["titles"].setdefault(tid, title)
            self.anchor = None
        if tag != "tr":
            return
        self.anchor = None
        self.stack.pop()
        if self.stack:
            outer = self.stack[-1]
            outer["ids"].update(row["ids"])
            outer["titles"].update(row["titles"])
            outer["badges"].extend(row["badges"])
        if len(row["ids"]) == 1:
            tid = next(iter(row["ids"]))
            if tid in row["titles"]:
                self.rows.append((tid, row["titles"][tid], row["badges"],
                                  [" ".join(c) for c in row["cells"]]))


class _TorrentCards(HTMLParser):
    """HHClub 的卡片没有表格行。只在单张卡片内配对标题和下载 ID。"""
    def __init__(self):
        super().__init__()
        self.stack = []
        self.rows = []
        self.anchor = None
        self.skip = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = set((a.get("class") or "").lower().split())
        if tag in ("script", "style"):
            self.skip = True
        if tag == "div":
            self.stack.append({
                "classes": classes, "ids": set(), "titles": {}, "cells": [],
                "fields": {}, "badges": [], "text": [], "children": 0,
            })
        if not self.stack:
            return
        row = self.stack[-1]
        if tag == "a":
            path, _, query = (a.get("href") or "").split("#", 1)[0].partition("?")
            target = path.rsplit("/", 1)[-1].lower()
            uid = urllib.parse.parse_qs(query).get("id", [""])[0]
            if re.fullmatch(r"[1-9]\d*", uid):
                if target == "download.php":
                    row["ids"].add(uid)
                elif target == "details.php":
                    self.anchor = (uid, a.get("title") or "", [])
        if tag in ("span", "img", "div"):
            if classes.intersection({"promotion-tag-free", "promotion-tag-free2up"}):
                row["badges"].extend(("free", a.get("title") or ""))

    def handle_data(self, data):
        if not self.stack or self.skip or not data.strip():
            return
        if self.anchor:
            self.anchor[2].append(data)
        elif re.match(r"^(?:剩余|免费(?:至|到期)|free until)", data.strip(), re.I):
            self.stack[-1]["badges"].append(data.strip())
        for frame in reversed(self.stack):
            if any(c == "torrent-info-text" or c.startswith("torrent-info-text-")
                   for c in frame["classes"]):
                frame["text"].append(data.strip())
                break

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = False
        if not self.stack:
            return
        if tag == "a" and self.anchor:
            uid, tooltip, text = self.anchor
            label = " ".join("".join(text).split())
            if not label or label.endswith(("...", "…")):
                label = tooltip.strip() or label
            if label:
                self.stack[-1]["titles"].setdefault(uid, label)
            self.anchor = None
        if tag != "div":
            return
        row = self.stack.pop()
        classes, fields = row["classes"], row["fields"]
        value = " ".join(row["text"])
        if "torrent-info-text" in classes:
            row["cells"].append(value)
        for key in ("size", "seeders", "leechers"):
            if "torrent-info-text-" + key in classes:
                fields[key] = value
        card = "torrent-table-sub-info" in classes
        boundary = card or "w-full" in classes
        if boundary and not row["children"] and len(row["ids"]) == len(row["titles"]) == 1:
            uid = next(iter(row["ids"]))
            if uid in row["titles"] and (card or fields or row["cells"]):
                # 老版无字段名，列顺序为大小、发布时间、做种、下载、完成。
                cells = row["cells"] + [""] * 4
                values = [fields.get(k, cells[i]) for k, i in
                          (("size", 0), ("seeders", 2), ("leechers", 3))]
                # 副标题内的“免费至…”不能替代站点促销标记。
                badges = row["badges"] if "free" in row["badges"] else []
                self.rows.append((uid, row["titles"][uid], badges, values))
                row["children"] += 1
        if self.stack:
            parent = self.stack[-1]
            if row["children"] or card:
                parent["children"] += 1
            else:
                for key in ("ids", "fields"):
                    parent[key].update(row[key])
                for k, v in row["titles"].items():
                    parent["titles"].setdefault(k, v)
                for key in ("badges", "cells"):
                    parent[key].extend(row[key])


def parse_nexusphp(page_html, base):
    base = (base or DEFAULT_PT_BASE).rstrip("/")
    page = page_html or ""
    parsers = []
    if re.search(r"torrent-table-sub-info|torrent-info-text|torrent-title", page, re.I):
        parsers.append(_TorrentCards())
    if not parsers or re.search(r"<tr\b", page, re.I):
        parsers.append(_Listing())
    rows = []
    for parser in parsers:
        parser.feed(page)
        parser.close()
        rows.extend(parser.rows)
    items = {}
    for tid, title, badges, cells in rows:
        size, size_b, size_idx = "", 0, -1
        for i, c in enumerate(cells):
            s, b = _size_bytes(c)
            if s and re.fullmatch(r"[\d.]+\s*(?:[TGKM]i?B|T|G|M)", c.strip(), re.I):
                size, size_b, size_idx = s, b, i
                break
        if tid in items and (items[tid]["size"] or not size):
            continue
        nums = []
        if size_idx >= 0:
            for c in cells[size_idx + 1:]:
                m = re.fullmatch(r"(\d[\d,]*)", c.strip())
                nums.append(int(m.group(1).replace(",", "")) if m else None)
        seeders = (nums[0] or 0) if nums else 0
        leechers = (nums[1] or 0) if len(nums) > 1 else 0
        promotion = " ".join(badges)
        until = _FREE_UNTIL_RE.search(promotion)
        left = _FREE_LEFT_RE.search(promotion)
        free = bool(until) or any(_FREE_BADGE.fullmatch(b.strip()) for b in badges)
        free_until = (until.group(1) if until else
                      "剩余" + left.group(1).strip() if free and left else "")
        items[tid] = {
            "id": tid, "title": title[:500], "size": size, "size_bytes": size_b,
            "seeders": seeders, "leechers": leechers, "free": free,
            "free_until": free_until,
            "download_url": base + "/download.php?id=" + tid,
            "detail_url": base + "/details.php?id=" + tid,
        }
    return list(items.values())

def sort_items(items, free_first=True):
    def key(it):
        return (0 if (free_first and it.get("free")) else 1,
                -(it.get("seeders") or 0), -(it.get("size_bytes") or 0))
    return sorted(items, key=key)

def parse_userdetails(page_html):
    """读取账号统计，不把站点的总流量或每秒速率当作用户数据。"""
    text = _strip_tags(page_html)
    number = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    volume = rf"{number}\s*(?:[PETGMK]i?)?B(?![a-z]|/s)"
    fields = {
        "uploaded": (r"上[传傳](?:量|流量)?|Uploaded|Upload", volume),
        "downloaded": (r"下[载載](?:量|流量)?|Downloaded|Download", volume),
        "ratio": (r"分享率|共享率|(?:Share\s+)?Ratio", rf"{number}|∞|Inf(?:inity)?|无限|無限"),
        "bonus": (r"憨豆|魔力值?|(?:Seed\s*)?Bonus(?:\s+Points)?|积分|積分", number),
    }
    out = {}
    for key, (label, value) in fields.items():
        m = re.search(rf"(?:^|\s)(?:{label})\s*\]?\s*[:：]?\s*(?:\[[^\]]{{0,24}}\]\s*[:：]?\s*)?"
                      rf"({value})(?![\d.,])", text, re.I)
        if m:
            out[key] = m[1]
    return out


class _AccountHeader(HTMLParser):
    """只用当前用户区域的个人链接，忽略首页新闻、种子列表等其他用户。"""
    regions = {"info_block", "userinfo", "user_info", "user-info", "userbar", "user-info-block", "user-info-panel"}
    labels = {"color_uploaded": "上传量", "color_downloaded": "下载量", "color_ratio": "分享率"}

    def __init__(self, hh=False):
        super().__init__()
        self.hh = hh
        self.icon = ""
        self.icon_parts = []
        self.hh_links = set()
        self.candidate = ""
        self.in_content = False
        self.scope = []
        self.parts = []
        self.ids = set()
        self.logged_in = False
        self.login_form = False
        self.skip = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script"):
            self.skip = True
        if tag in ("table", "div", "section", "header", "nav", "ul", "td", "span"):
            region = (a.get("id") or "").lower()
            classes = (a.get("class") or "").lower().split()
            if self.scope or region in self.regions or self.regions.intersection(classes):
                self.scope.append(tag)
        if self.hh and not self.skip:
            if (a.get("id") or "").lower() == "maincontent":
                self.in_content = True
            if tag == "img":
                src = (a.get("src") or "").lower()
                self.icon = next((label for token, label in (
                    ("icon-user-upload", "上传量"), ("icon-user-download", "下载量"),
                    ("icon-ratio", "分享率"), ("icon-bean", "憨豆"))
                    if token in src), "")
            if tag == "b" and self.candidate:
                self.hh_links.add(self.candidate)
        if tag == "form" and "takelogin.php" in (a.get("action") or "").lower():
            self.login_form = True
        if (tag == "input" and (a.get("type") or "").lower() == "password"
                and (a.get("name") or "").lower() == "password"):
            self.login_form = True
        if tag == "a":
            path, _, query = (a.get("href") or "").partition("?")
            target = path.rsplit("/", 1)[-1].lower()
            if target == "logout.php":
                self.logged_in = True
            if target == "userdetails.php" and not path.startswith("//") and ":" not in path:
                uid = urllib.parse.parse_qs(query.split("#", 1)[0]).get("id", [""])[0]
                if re.fullmatch(r"[1-9][0-9]{0,18}", uid):
                    if self.scope:
                        self.ids.add(uid)
                    elif self.hh and not self.in_content:
                        self.candidate = uid
                        if "_name" in (a.get("class") or "").lower():
                            self.hh_links.add(uid)
        if self.scope and tag == "img" and (a.get("alt") or "").strip():
            self.parts.append(a["alt"].strip())
        if self.scope:
            for token in (a.get("class") or "").lower().split():
                label = self.labels.get(token)
                if label:
                    self.parts.append(label)

    def handle_data(self, data):
        if self.scope and not self.skip:
            self.parts.append(data)
        if self.icon and data.strip() and not self.skip:
            self.icon_parts.extend((self.icon, data.strip()))
            self.icon = ""

    def handle_endtag(self, tag):
        if tag == "a":
            self.candidate = ""
        if tag in ("div", "td", "li"):
            self.icon = ""
        if tag in ("style", "script"):
            self.skip = False
        if self.scope and self.scope[-1] == tag:
            self.scope.pop()


def _is_hh(params):
    return urllib.parse.urlsplit(_pt_base(params)).hostname in {
        "hhanclub.net", "www.hhanclub.net", "hhanclub.top", "www.hhanclub.top"
    }


def _account_summary(params, context, status):
    if not (status["cookie_saved"] or status["cookie_cached"]):
        return {"configured": False, "session": "missing",
                "message": "请在下方登录，或在设置中填写 PT Cookie"}
    expired = {"configured": True, "session": "expired",
               "message": ("站点要求登录，请在设置中更新手填 Cookie" if status["cookie_saved"]
                           else "站点要求重新登录，请在下方获取验证码")}
    try:
        raw, _ = _pt_get(params, "/index.php", timeout=8, context=context)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return expired
        return {"configured": True, "session": "unknown",
                "message": "站点返回 HTTP %d，暂时无法确认登录状态" % e.code}
    except OSError:
        return {"configured": True, "session": "unknown",
                "message": "暂时无法连接站点，请稍后刷新状态"}

    page = raw.decode("utf-8", "replace")
    header = _AccountHeader(_is_hh(params))
    header.feed(page)
    header.close()
    if header.login_form and not header.logged_in:
        return expired
    stats = parse_userdetails(_html.escape(" ".join(header.parts + header.icon_parts)))
    if not header.ids and header.logged_in and len(header.hh_links) == 1:
        header.ids = header.hh_links
    if not header.logged_in and not (stats and (header.ids or len(stats) >= 2)):
        return {"configured": True, "session": "unknown",
                "message": "未识别到账号栏，暂时无法确认登录状态"}
    # 首页统计齐全时不再发请求。只使用已确认账号栏中的唯一数字 ID 拼接本站路径。
    if len(stats) < 4 and len(header.ids) == 1:
        try:
            uid = next(iter(header.ids))
            raw, _ = _pt_get(params, "/userdetails.php?id=" + uid, timeout=5, context=context)
            detail = raw.decode("utf-8", "replace")
            if not _is_login_page(detail):
                stats = {**parse_userdetails(detail), **stats}
        except OSError:
            pass  # 详情请求失败不抹掉首页已确认的数据。
    if not stats:
        if len(header.ids) == 1:
            stats["message"] = "已识别个人入口，暂未读到统计数据"
        else:
            stats["message"] = "已登录，未定位到唯一的个人入口或账号统计栏"
    return {"configured": True, "session": "active", **stats}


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
        if not data.startswith(b"d"):
            return "", ""
        pos = 1
        while data[pos:pos + 1] != b"e":
            key, start = _bdecode(data, pos)
            value, pos = _bdecode(data, start)
            if key == b"info":
                name = value.get(b"name.utf-8") or value.get(b"name") or b""
                return name.decode("utf-8", "replace"), hashlib.sha1(data[start:pos]).hexdigest()
        return "", ""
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
    for pattern in (r"(?<!\d)((?:19|20)\d{2})(?!\d|[pi]\b)",
                    r"(?<![a-z])s(\d{1,2})(?!\d)", r"s\d{1,2}e(\d{1,4})(?!\d)"):
        a, b = (re.search(pattern, s, re.I) for s in (title, torrent_name))
        if a and b and int(a[1]) != int(b[1]):
            return False
    # 年份、分辨率、编码和集号本身不能作为片名证据。
    strip = r"\b(?:s\d{1,2}(?:e\d+)?|e\d+|(?:19|20)\d{2}|\d{3,4}[pi]|[48]k|web(?:[ .-]?dl)?|hdtv|blu[ .-]?ray|remux|hdr\d*|hevc|[hx]26[45]|aac|dts|atmos|dv|ddp\d*)\b"
    cleaned = re.sub(strip, " ", title.replace("_", " "), flags=re.I)
    chunks = re.findall(r"[\u4e00-\u9fff][\u4e00-\u9fff\d]*", cleaned)
    chunks = [c for c in chunks if c not in {"电影", "剧集", "电视剧", "动漫", "高清", "中字", "国语", "国粤双语", "简繁字幕"}]
    if chunks and re.search(re.escape(_norm(chunks[0])) + r"(?!\d)",
                            _norm(re.sub(strip, " ", torrent_name.replace("_", " "), flags=re.I))):
        return True
    tokens = re.findall(r"[a-z][a-z0-9]*", cleaned.lower())
    if chunks and not re.search(r"[a-z]{2}", " ".join(tokens)):
        return False
    words = set(re.findall(r"[a-z][a-z0-9]*", torrent_name.lower()))
    if tokens and tokens[0] == "the" and len(tokens) > 1:
        tokens.pop(0)
    if tokens and all(word in words for word in tokens[:3]):
        return True
    return not tokens and not chunks and _norm(title) == name_n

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
            # qB 5.x 登录成功返回 204 空响应，旧版返回 Ok.
            if out.strip().lower() not in (b"", b"ok.", b"ok"):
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

    def contains(self, infohash):
        rows = self.get_json("/api/v2/torrents/info?hashes=" + infohash)
        if not isinstance(rows, list):
            raise ValueError("qB 任务列表格式异常")
        return any(t.get("hash", "").lower() == infohash.lower() for t in rows)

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
    except (TypeError, ValueError):
        target = 0
    qb = qb or _qb(params)
    current = (qb.preferences() or {}).get("listen_port")
    fix = port_guard_decision(current, target)
    if fix is not None:
        qb.set_listen_port(fix)
        actual = (qb.preferences() or {}).get("listen_port")
        if str(actual) != str(fix):
            return {"current": actual, "target": target, "fixed": False,
                    "message": "端口尚未确认改回 %s，请检查 qB 设置" % fix}
        return {"current": current, "target": target, "fixed": True,
                "message": "做种端口 %s 偏离，已改回 %s" % (current, fix)}
    if not 0 < target <= 65535:
        message = "端口守卫已关闭" if not target else "端口守卫配置无效"
    elif str(current) != str(target):
        message = "无法确认 qB 监听端口"
    else:
        message = "做种端口 %s 正常" % current
    return {"current": current, "target": target, "fixed": False, "message": message}

# ---------- PT 请求 / 账号密码登录 ----------

def _pt_configured(params, context=None):
    return bool((params.get("pt_cookie") or "").strip()
                or ((params.get("pt_username") or "").strip()
                    and (params.get("pt_password") or ""))
                or _cached_cookie(params, context))

def _cached_cookie(params, context=None):
    state = _load_state(context)
    user = (params.get("pt_username") or "").strip()
    if (user and state.get("pt_cookie_user") == user
            and state.get("pt_cookie_base") == _pt_base(params)):
        return (state.get("pt_cookie_cache") or "").strip()
    return ""

def _pt_cookie(params, context=None):
    # 手填 Cookie 优先，其次账号密码登录后缓存的 Cookie
    return (params.get("pt_cookie") or "").strip() or _cached_cookie(params, context)

def _pt_get(params, path, timeout=20, context=None):
    cookie = _pt_cookie(params, context)
    headers = {"User-Agent": UA}
    req = urllib.request.Request(_pt_base(params) + path, headers=headers)
    if cookie:
        req.add_unredirected_header("Cookie", cookie)
    # 下载链接可能计入站点记录，只发送一次。只对临时网络故障重试。
    attempts = 1 if path.startswith("/download.php") else 3
    deadline = time.monotonic() + timeout
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=max(0.1, deadline - time.monotonic())) as r:
                return r.read(), r.headers.get_content_type()
        except OSError as e:
            if (isinstance(e, urllib.error.HTTPError) and e.code not in (502, 503, 504)
                    or isinstance(getattr(e, "reason", e), ssl.SSLCertVerificationError)
                    or attempt + 1 == attempts or deadline - time.monotonic() <= 1):
                raise
            time.sleep(0.6)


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
    supplied_hash = bool(imagehash)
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
    if supplied_hash:
        challenge = _load_state(context).get("captcha_session") or {}
        if (challenge.get("base") == base and challenge.get("user") == user
                and challenge.get("hash") == imagehash and challenge.get("cookie")):
            if time.time() >= challenge["expires"]:
                raise ValueError("验证码已过期，请重新获取")
            req.add_unredirected_header("Cookie", challenge["cookie"])
    with opener.open(req, timeout=20) as r:
        page = r.read().decode("utf-8", "replace")
    if not any(c.name == "c_secure_uid" and c.value for c in jar):
        if "imagestring" in page or "验证码" in page:
            raise ValueError("验证码不对或已过期，重新获取验证码再登录")
        raise ValueError("PT 登录失败，核对用户名/密码（开了两步验证的站请改用 Cookie）")
    try:
        req = urllib.request.Request(base + "/index.php", headers={"User-Agent": UA})
        with opener.open(req, timeout=15) as r:
            home = r.read().decode("utf-8", "replace")
        if _is_login_page(home):
            raise ValueError("PT 登录未生效（站点没认登录态），重新获取验证码再登录")
    except ValueError:
        raise
    except Exception:
        raise ValueError("站点未能确认登录状态，请稍后重新登录") from None
    req = urllib.request.Request(base + "/torrents.php")
    jar.add_cookie_header(req)
    cookie = req.get_header("Cookie") or ""
    if "c_secure_uid=" not in cookie:
        raise ValueError("站点未返回有效的登录状态，请重新登录")
    state = _load_state(context)
    state.pop("captcha_session", None)
    state["pt_cookie_cache"] = cookie
    state["pt_cookie_base"] = base
    state["pt_cookie_user"] = user
    state["pt_login_at"] = datetime.now().isoformat(timespec="seconds")
    _save_state(context, state)
    return cookie

def _pt_captcha(params, context=None):
    """取登录验证码图（base64 data URI）给侧边栏显示，不落盘。"""
    base = _pt_base(params)
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    req = urllib.request.Request(base + "/login.php", headers={"User-Agent": UA})
    with opener.open(req, timeout=20) as r:
        form = parse_login_form(r.read().decode("utf-8", "replace"))
    if not form["need_captcha"]:
        return {"need_captcha": False, "imagehash": "", "image": ""}
    url = (base + "/image.php?action=regimage&imagehash="
           + urllib.parse.quote(form["imagehash"]) + "&secret=")
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Referer": base + "/login.php"})
    with opener.open(req, timeout=20) as r:
        raw, ctype = r.read(), r.headers.get_content_type() or "image/png"
    if not ctype.startswith("image/") or not raw:
        raise ValueError("站点未返回验证码图片，请检查站点地址或改用 Cookie")
    # 部分站点将验证码绑定到登录页会话，仅在同站、同账号、同图登录时复用。
    target = urllib.request.Request(base + "/takelogin.php")
    jar.add_cookie_header(target)
    state = _load_state(context)
    state["captcha_session"] = {
        "base": base, "user": (params.get("pt_username") or "").strip(),
        "hash": form["imagehash"], "expires": time.time() + 300,
        "cookie": target.get_header("Cookie") or "",
    }
    _save_state(context, state)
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
    args = {"search": kw, "search_area": 0, "incldead": 1}
    if _is_hh(params):
        # 使用站内完整结果，是否只看有做种的资源由页面筛选决定。
        args.update(incldead=0, search_mode=0, spstate=0, notnewword=1, inclbookmarked=0, tag="")
    path = "/torrents.php?" + urllib.parse.urlencode(args, quote_via=urllib.parse.quote)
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
    if not items:
        links = re.findall(r"""href\s*=\s*["'][^"']*?(details|download)\.php\?[^"']*?\bid=\d+""", page.lower())
        if links or re.search(r"""(?i)class=["'][^"']*\btorrent-table-sub-info\b""", page):
            raise ValueError("站点有资源记录，未能配对种子信息（详情 %d，下载 %d），请核对站内结果" %
                             (links.count("details"), links.count("download")))
        if _is_hh(params) and not re.search(
                r"没有找到|没有符合|无匹配|没有种子|暂无种子|未找到|未搜索到|搜索无结果|"
                r"nothing found|no (?:matching )?(?:torrents|results)|torrents-table", page, re.I):
            raise ValueError("站点返回的页面未识别为搜索结果，请检查站内提示或稍后重试")
    now = time.time()
    for item in items:
        item["checked_at"] = now
        item["free"] = is_free(item, now)
    return sort_items(items, _truthy(params.get("free_first"), True))

def _remark(it):
    bits = ["PT"]
    limit = it.get("free_until") or ""
    bits.append(("免费" + ((" · " if limit.startswith("剩余") else "至 ") + limit
                          if limit else "")) if it.get("free") else "非免费")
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
    path = _state_path(context)
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    f = tempfile.NamedTemporaryFile(mode="w", dir=directory, encoding="utf-8", delete=False)
    try:
        with f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(f.name, path)
    finally:
        if os.path.exists(f.name):
            os.unlink(f.name)


def _tags(t):
    return {tag.strip() for tag in (t.get("tags") or "").split(",")}


def _task_counts(torrents):
    counts = {}
    for t in torrents:
        state = t.get("state") or ""
        if _seeding(t):
            label = "做种"
        elif state.startswith(("paused", "stopped")):
            label = "已暂停"
        elif state.startswith("queued"):
            label = "排队"
        elif state.startswith("checking"):
            label = "校验"
        elif state in ("downloading", "forcedDL", "metaDL", "forcedMetaDL", "stalledDL"):
            label = "下载任务"
        elif state in ("error", "missingFiles"):
            label = "异常"
        else:
            label = "其他"
        counts[label] = counts.get(label, 0) + 1
    return counts


def _seeding(t):
    return t.get("state") in ("uploading", "stalledUP", "forcedUP")


def _pending_completed(torrents, state):
    marked = {h.lower() for h in state.get("uploaded") or []}
    out = []
    for t in torrents or []:
        tags = _tags(t)
        key = (t.get("hash") or "").lower()
        if t.get("category") != CATEGORY and not tags.intersection({CATEGORY, FREE_TAG}):
            continue
        if key and key not in marked and UPLOADED_TAG not in tags and float(t.get("progress") or 0) >= 1:
            marked.add(key)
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
    try:
        _save_state(context, state)
    except OSError:
        return "PT资源：无法保存待秒传清单，请检查数据目录权限和剩余空间"
    return ("PT资源：%s；种子 %d 个，已完成待秒传 %d 个（待上传确认，"
            "不自动上传、不删本地）。" % (guard["message"], len(torrents), len(pending)))

def search_resources(query, params, context):
    """影视探索只读检索：PT 详情页按本体 page 契约返回。

    PT 种子不是网盘分享、也不是磁力/ED2K 离线链接，不能标
    provider=115/link_type=offline（本体校验会整批过滤）。
    登录失效、解析失败、网络异常直接抛错由本体按来源显示，
    与真无结果（空列表）分开；加入 qB 仍走侧边栏原逻辑。
    """
    kw = ((query or {}).get("title") or "").strip()
    if not kw:
        return {"items": []}
    if ((query or {}).get("provider") or "").strip():
        return {"items": []}  # 按网盘筛选时 PT 页面条目不冒充网盘资源
    if not _pt_configured(params, context):
        raise ValueError("PT 未登录：打开侧边栏「PT资源」登录后再看")
    found = pt_search(params, kw, context)
    out = []
    for it in found[:60]:
        title = (it.get("title") or "").strip()
        url = (it.get("detail_url") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        out.append({"title": title, "url": url, "link_type": "page",
                    "size": it.get("size") or "", "remark": _remark(it)})
    if found and not out:
        raise ValueError("PT 返回格式异常：种子缺少标题或详情页链接")
    return {"items": out}

def _status(params, context=None):
    return {
        "version": VERSION,
        "qb_configured": bool(_qb_base(params)),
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
        counts = _task_counts(torrents)
        out.update({
            "torrent_count": len(torrents),
            "task_counts": counts,
            "dl_speed": _fmt_speed(sum(t.get("dlspeed") or 0 for t in torrents)),
            "up_speed": _fmt_speed(sum(t.get("upspeed") or 0 for t in torrents)),
            "seeding_count": counts.get("做种", 0),
            "free_seed_count": sum(1 for t in torrents if _seeding(t) and FREE_TAG in _tags(t)),
            "listen_port": prefs.get("listen_port"),
            "port_ok": str(prefs.get("listen_port")) == str(target),
            "pending_upload": _pending_completed(torrents, _load_state(context)),
        })
    except Exception as e:
        out["qb_error"] = str(e)[:200]
    try:
        out["account"] = _account_summary(params, context, out["status"])
    except Exception:
        out["account"] = {"configured": True, "session": "unknown",
                          "message": "账号页格式暂未识别，请稍后刷新状态"}
    return out

def _add(params, payload, context):
    tid = str(payload.get("id") or "").strip()
    title = (payload.get("title") or "").strip()
    if not tid.isdigit() or not title:
        return {"error": "种子信息不完整，重新搜索再加入"}
    only_free = _truthy(params.get("only_free"), True)
    if payload.get("pt_base") and payload["pt_base"] != _pt_base(params):
        return {"error": "PT 站点已切换，请重新搜索"}
    hit = None
    if only_free or _truthy(payload.get("free"), False):
        # 使用原搜索词和本次实例的登录缓存，不从长标题截取第一段反查。
        kw = (payload.get("kw") or "").strip()[:120] or re.split(r"[\s\[\(]", title)[0] or title
        try:
            hit = next((it for it in pt_search(params, kw, context) if it["id"] == tid), None)
        except Exception as e:
            return {"error": "无法核实免费状态，未加入：%s" % str(e)[:140]}
        if hit is None:
            return {"error": "站内未核实到该种子，请重新搜索"}
        if not is_free(hit):
            return {"error": "该种子非免费或优惠到期，未加入，请重新搜索"}
        if _norm(hit["title"]) != _norm(title):
            return {"error": "站内种子标题已变化，请重新搜索确认"}
    try:
        qb = _qb(params)
        qb.login()
    except Exception as e:
        return {"error": "qB 未就绪，未下载种子：" + str(e)[:140]}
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
        if qb.contains(infohash):
            return {"ok": True, "already": True, "message": "qB 已有该种子，不重复加入"}
    except Exception:
        return {"error": "qB 任务查重失败，未提交，请检查 qB 连接"}
    free = is_free(hit)
    if hit and not free:
        return {"error": "免费时间已过，未加入"}
    fields = build_qb_add_fields(params, free=free)
    try:
        resp = qb.add_torrent_file(data, tid + ".torrent", fields)
    except Exception:
        resp = ""
    if (resp or "").strip().lower() not in ("ok", "ok."):
        if (resp or "").strip().lower() in ("fails", "fails."):
            return {"error": "qB 拒绝加入，请检查种子、分类和下载路径"}
        # 响应丢失或代理返回了网页，只读回查，不重发写请求。
        try:
            confirmed = qb.contains(infohash)
        except Exception:
            confirmed = False
        if not confirmed:
            return {"error": "未确认加入结果，请先在 qB 查看任务，避免重复提交", "uncertain": True}
    return {"ok": True, "hash": infohash,
            "message": "已加入 qB（分类 %s%s）：%s"
                       % (CATEGORY, "，免费种" if free else "", name[:100])}

def handle_page_action(action, payload, context):
    payload = payload or {}
    params = _params(context)
    if action == "status":
        return _status(params, context)
    if action in ("captcha", "login") and (params.get("pt_cookie") or "").strip():
        return {"error": "手填 Cookie 优先，如需账号登录请先在设置中清空 Cookie"}
    if action == "captcha":
        try:
            return _pt_captcha(params, context)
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
