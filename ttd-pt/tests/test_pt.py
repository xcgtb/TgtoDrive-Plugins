import importlib.util
import pathlib
import unittest

P = pathlib.Path(__file__).resolve().parent.parent / "plugin.py"
spec = importlib.util.spec_from_file_location("ttd_pt", P)
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)

FIXTURE = """
<table>
<tr><td class="rowhead">类型</td><td>标题</td><td>大小</td><td>做种</td><td>下载</td></tr>
<tr><td>电影</td>
<td><a href="details.php?id=101" title="流浪地球2 2023 2160p WEB-DL">流浪地球2</a>
<img class="pro_free" alt="Free" title="免费至 2027-01-05 12:00:00">
<a href="download.php?id=101">下载</a></td>
<td>18.5 GB</td><td>120</td><td>3</td><td>完成 900</td></tr>
<tr><td>剧集</td>
<td><a href="details.php?id=102" title="Some Show S01E01 1080p HDTV">Some Show</a>
<a href="download.php?id=102">下载</a></td>
<td>2.1 GB</td><td>45</td><td>1</td><td>完成 300</td></tr>
<tr><td>电影</td>
<td><a href="details.php?id=103" title="另一部电影 2024 1080p">另一部</a>
<font class="free">免费</font> 剩余 2天3小时
<a href="download.php?id=103">下载</a></td>
<td>5.0 GB</td><td>8</td><td>0</td><td>完成 50</td></tr>
</table>
"""


def make_torrent(name):
    nb = name.encode()
    info = b"d6:lengthi123e4:name" + str(len(nb)).encode() + b":" + nb + b"12:piece lengthi16384ee"
    return b"d8:announce13:http://x/anno4:info" + info + b"e"


class TestParse(unittest.TestCase):
    def test_fixture(self):
        items = pt.parse_nexusphp(FIXTURE, "https://hhanclub.net")
        self.assertEqual([i["id"] for i in items], ["101", "102", "103"])
        a, b, c = items
        self.assertIn("流浪地球2", a["title"])
        self.assertEqual(a["size"], "18.5 GB")
        self.assertEqual(a["seeders"], 120)
        self.assertEqual(a["leechers"], 3)
        self.assertTrue(a["free"])
        self.assertEqual(a["free_until"], "2027-01-05 12:00:00")
        self.assertEqual(a["download_url"],
                         "https://hhanclub.net/download.php?id=101")
        self.assertFalse(b["free"])
        self.assertEqual(b["seeders"], 45)
        self.assertTrue(c["free"])
        self.assertIn("剩余", c["free_until"])

    def test_free_first_sort(self):
        items = pt.sort_items(pt.parse_nexusphp(FIXTURE, "https://x"), True)
        self.assertEqual([i["id"] for i in items], ["101", "103", "102"])
        items = pt.sort_items(pt.parse_nexusphp(FIXTURE, "https://x"), False)
        self.assertEqual(items[0]["id"], "101")

    def test_userdetails(self):
        html = ("<td>上传量: 1.25 TB</td><td>下载量: 300.5 GB</td>"
                "<td>分享率: 4.260</td><td>憨豆: 11,320</td>")
        acct = pt.parse_userdetails(html)
        self.assertEqual(acct["uploaded"], "1.25 TB")
        self.assertEqual(acct["ratio"], "4.260")
        self.assertEqual(acct["bonus"], "11,320")
        self.assertEqual(pt.parse_userdetails("<p>登录</p>"), {})


class TestTorrentName(unittest.TestCase):
    def test_info_and_match(self):
        data = make_torrent("流浪地球2.2023.2160p.WEB-DL")
        name, h = pt.torrent_info(data)
        self.assertEqual(name, "流浪地球2.2023.2160p.WEB-DL")
        self.assertEqual(len(h), 40)
        self.assertTrue(pt.torrent_name_matches(name, "流浪地球2 2023 2160p WEB-DL"))
        self.assertFalse(pt.torrent_name_matches(name, "完全不同的电影 2024"))
        self.assertTrue(pt.torrent_name_matches(
            "Some.Show.S01E01.1080p.HDTV", "Some Show S01E01 1080p HDTV"))
        self.assertFalse(pt.torrent_name_matches(
            "Other.Thing.S01E01", "Some Show S01E01 1080p HDTV"))

    def test_garbage(self):
        self.assertEqual(pt.torrent_info(b"<html>login</html>"), ("", ""))


class TestGuardAndAdd(unittest.TestCase):
    def test_port_guard(self):
        self.assertIsNone(pt.port_guard_decision(51413, 51413))
        self.assertEqual(pt.port_guard_decision(6881, 51413), 51413)
        self.assertIsNone(pt.port_guard_decision(6881, 0))
        self.assertIsNone(pt.port_guard_decision(None, 51413))
        self.assertIsNone(pt.port_guard_decision(6881, 99999))

    def test_add_fields(self):
        f = pt.build_qb_add_fields({"local_download_dir": "/downloads/pt"}, free=True)
        self.assertEqual(f["category"], "pt")
        self.assertEqual(f["tags"], "pt-free")
        self.assertEqual(f["savepath"], "/downloads/pt")
        f2 = pt.build_qb_add_fields({}, free=False)
        self.assertNotIn("savepath", f2)

    def test_only_free_rejects_nonfree(self):
        orig = pt.pt_search
        pt.pt_search = lambda params, kw, context=None: [
            {"id": "102", "title": "Some Show", "free": False}]
        try:
            r = pt._add({"only_free": True},
                        {"id": "102", "title": "Some Show S01E01", "free": True}, {})
            self.assertIn("非免费", r["error"])
            r = pt._add({"only_free": True},
                        {"id": "999", "title": "Some Show", "free": True}, {})
            self.assertIn("未核实", r["error"])
        finally:
            pt.pt_search = orig

    def test_pending(self):
        torrents = [
            {"hash": "a", "name": "done", "progress": 1.0, "tags": "pt-free"},
            {"hash": "b", "name": "half", "progress": 0.5, "tags": ""},
            {"hash": "c", "name": "up", "progress": 1.0, "tags": "pt-uploaded"},
        ]
        pend = pt._pending_completed(torrents, {"uploaded": []})
        self.assertEqual([p["hash"] for p in pend], ["a"])
        self.assertEqual(pend[0]["status"], "待上传确认")


    def test_login_form_and_fields(self):
        page = ('<form method="post" action="takelogin.php">'
                '<input name="username"><input name="password">'
                '<input name="imagestring">'
                '<input type="hidden" name="imagehash" value="abc123" /></form>')
        form = pt.parse_login_form(page)
        self.assertTrue(form["need_captcha"])
        self.assertEqual(form["imagehash"], "abc123")
        f = pt.build_login_fields({"pt_username": " u ", "pt_password": "p"},
                                  "xy", "abc123")
        self.assertEqual(f["username"], "u")
        self.assertEqual(f["imagestring"], "xy")
        self.assertEqual(f["imagehash"], "abc123")
        self.assertFalse(pt.parse_login_form("<form>")["need_captcha"])

    def test_cookie_priority_and_configured(self):
        self.assertTrue(pt._pt_configured({"pt_username": "u", "pt_password": "p"}))
        self.assertFalse(pt._pt_configured({"pt_username": "u"}))
        self.assertEqual(pt._pt_cookie({"pt_cookie": " manual "}), "manual")


if __name__ == "__main__":
    unittest.main()
