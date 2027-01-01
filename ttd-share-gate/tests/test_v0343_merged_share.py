"""v0.3.43 合并分享串剧修复：同轮多部被本体合并成一个自有分享时，
清单按目录片名/tmdb 过滤，同集对不上本剧不换、留待重试。"""
import io, json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import plugin


def share_url(code, fid, name):
    return "http://h:12366/play115share/%s/rc12/%s/%s/1000/%s\n" % (
        code, fid, "a" * 40, name)


class MergedShare(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.share_root = base / "115网盘" / "分享影视库"
        self.orig_roots = plugin.share_roots
        plugin.share_roots = lambda names=plugin.SHARE_DIR_NAMES: [self.share_root]
        self.orig_snap = plugin._share_snap_files
        class Ctx: pass
        self.ctx = Ctx(); self.ctx.data_dir = base / "data"; self.ctx.data_dir.mkdir()
        self.base = base

    def tearDown(self):
        plugin.share_roots = self.orig_roots
        plugin._share_snap_files = self.orig_snap
        self.tmp.cleanup()

    def _show(self, dirname, stem_fmt, eps, own_ep):
        season = self.share_root / "剧集" / dirname / "Season 1"
        season.mkdir(parents=True)
        for e in eps:
            stem = stem_fmt % e
            code = "MERGED" if e == own_ep else "OLDCODE"
            (season / (stem + ".strm")).write_text(
                share_url(code, 900 + e, stem + ".mkv"))
        local = self.base / "影视媒体库" / dirname / "Season 1"
        local.mkdir(parents=True)
        return season, local.parent

    def _apply(self, dirname, tmdb, eps, local_dir):
        state = plugin.share_library_state()
        info = {"eps": [[1, e] for e in eps], "type": "剧集", "tmdb_id": tmdb}
        before = [{"eps": [[1, e]], "movie": False, "code": "OLDCODE", "path": ""}
                  for e in eps]
        local = {"dir": str(local_dir), "eps": {(1, e) for e in eps}}
        return plugin.apply_self_share_priority(
            self.ctx, dirname, info, before, state, local, False)

    def test_merged_two_shows_no_cross(self):
        # 甲乙两剧同轮放行、本体合并一个自有分享，清单里乙排前面
        season_a, local_a = self._show(
            "Alpha (2026) {tmdb-11}", "Alpha.S01E%02d.2160p", (1, 2, 3), 3)
        season_b, local_b = self._show(
            "Beta (2026) {tmdb-22}", "Beta.S01E%02d.2160p", (1, 2, 3), 3)
        snap = []
        for e in (1, 2, 3):  # 乙先到，旧逻辑 setdefault 会串到甲
            snap.append({"fid": 200 + e, "sha": "b" * 40, "s": 2000,
                         "n": "Beta.S01E%02d.2160p.mkv" % e,
                         "_dir": "Beta (2026) {tmdb-22}/Season 1",
                         "_path": "Beta (2026) {tmdb-22}/Season 1/Beta.S01E%02d.2160p.mkv" % e})
        for e in (1, 2, 3):
            snap.append({"fid": 100 + e, "sha": "c" * 40, "s": 2000,
                         "n": "Alpha.S01E%02d.2160p.mkv" % e,
                         "_dir": "Alpha (2026) {tmdb-11}/Season 1",
                         "_path": "Alpha (2026) {tmdb-11}/Season 1/Alpha.S01E%02d.2160p.mkv" % e})
        plugin._share_snap_files = lambda ctx, code, rc: list(snap)
        done, detail = self._apply("Alpha (2026) {tmdb-11}", "11", (1, 2, 3), local_a)
        self.assertTrue(done, detail)
        for e in (1, 2):
            txt = (season_a / ("Alpha.S01E%02d.2160p.strm" % e)).read_text()
            self.assertIn("/MERGED/rc12/%d/" % (100 + e), txt)  # 甲自己的 fid
            self.assertNotIn("Beta", txt)
        done, detail = self._apply("Beta (2026) {tmdb-22}", "22", (1, 2, 3), local_b)
        self.assertTrue(done, detail)
        for e in (1, 2):
            txt = (season_b / ("Beta.S01E%02d.2160p.strm" % e)).read_text()
            self.assertIn("/MERGED/rc12/%d/" % (200 + e), txt)

    def _remake(self, choices, expected):
        show = "Alpha (2026) {tmdb-11}"
        season, local = self._show(show, "Alpha.S01E%02d.2160p", (1, 2), 2)
        fname = "Alpha.S01E01.2160p.mkv"
        plugin._share_snap_files = lambda *args: [
            {"fid": fid, "n": fname, "sha": "c" * 40, "s": 2000,
             "_dir": d + "/Season 1", "_path": d + "/Season 1/" + fname}
            for fid, d in choices]
        done, detail = self._apply(show, "11", (1, 2), local)
        self.assertEqual(done, bool(expected), detail)
        body = (season / "Alpha.S01E01.2160p.strm").read_text()
        self.assertIn("/MERGED/rc12/%d/" % expected if expected else "OLDCODE", body)

    def test_remake_year_and_explicit_id_first(self):
        self._remake([(301, "Alpha (2010)"), (305, "Alpha"),
                      (302, "Alpha (2026) {tmdb-11}")], 302)

    def test_remake_reverse(self):
        self._remake([(302, "Alpha (2026) {tmdb-11}"), (301, "Alpha (2010)")], 302)

    def test_wrong_year_only(self):
        self._remake([(301, "Alpha (2010)")], None)

    def test_ambiguous_same_title_keeps_original(self):
        self._remake([(301, "Alpha"), (302, "Alpha")], None)

    def test_generic_duplicate_ep_not_replaced(self):
        # 清单同集两个通用名文件、无目录无片名可对：不换、旧引用保留待重试
        season, local = self._show(
            "Alpha (2026) {tmdb-11}", "Alpha.S01E%02d.2160p", (1, 2), 2)
        plugin._share_snap_files = lambda ctx, code, rc: [
            {"fid": 301, "sha": "b" * 40, "s": 2000, "n": "S01E01.mkv"},
            {"fid": 302, "sha": "c" * 40, "s": 2000, "n": "S01E01.mkv"},
            {"fid": 303, "sha": "d" * 40, "s": 2000, "n": "S01E02.mkv"}]
        done, detail = self._apply("Alpha (2026) {tmdb-11}", "11", (1, 2), local)
        self.assertFalse(done, detail)
        txt = (season / "Alpha.S01E01.2160p.strm").read_text()
        self.assertIn("OLDCODE", txt)

    def test_other_show_only_not_replaced(self):
        # 清单里只有别部同集文件：不串换，留待重试
        season, local = self._show(
            "Alpha (2026) {tmdb-11}", "Alpha.S01E%02d.2160p", (1, 2), 2)
        plugin._share_snap_files = lambda ctx, code, rc: [
            {"fid": 201, "sha": "b" * 40, "s": 2000,
             "n": "Beta.S01E01.2160p.mkv",
             "_dir": "Beta (2026) {tmdb-22}/Season 1",
             "_path": "Beta (2026) {tmdb-22}/Season 1/Beta.S01E01.2160p.mkv"}]
        done, detail = self._apply("Alpha (2026) {tmdb-11}", "11", (1, 2), local)
        self.assertFalse(done, detail)
        self.assertIn("OLDCODE",
                      (season / "Alpha.S01E01.2160p.strm").read_text())

    def test_snap_files_keep_dir_path(self):
        pages = {
            "0": [{"cid": "10", "n": "Alpha (2026) {tmdb-11}"},
                  {"cid": "20", "n": "Beta (2026) {tmdb-22}"}],
            "10": [{"cid": "11", "n": "Season 1"}],
            "11": [{"fid": "101", "n": "Alpha.S01E01.mkv", "sha": "a" * 40, "s": 1}],
            "20": [{"fid": "201", "n": "Beta.S01E01.mkv", "sha": "b" * 40, "s": 1}],
        }

        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def fake_urlopen(req, timeout=30):
            from urllib.parse import urlparse, parse_qs
            cid = parse_qs(urlparse(req.full_url).query)["cid"][0]
            lst = pages[cid]
            body = json.dumps({"state": True,
                               "data": {"list": lst, "count": len(lst)}})
            return Resp(body.encode())

        with patch.object(plugin.urllib.request, "urlopen", fake_urlopen):
            files = plugin._share_snap_files(self.ctx, "CODE", "rc")
        by_fid = {f["fid"]: f for f in files}
        self.assertEqual(by_fid["101"]["_dir"], "Alpha (2026) {tmdb-11}/Season 1")
        self.assertEqual(by_fid["201"]["_dir"], "Beta (2026) {tmdb-22}")
        self.assertTrue(by_fid["101"]["_path"].endswith("Alpha.S01E01.mkv"))


if __name__ == "__main__":
    unittest.main()
