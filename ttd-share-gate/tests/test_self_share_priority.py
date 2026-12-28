import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import plugin

def share_url(code, fid, name):
    return "http://h:12366/play115share/%s/rc12/%s/%s/1000/%s\n" % (
        code, fid, "a" * 40, name)

class SelfSharePriority(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.share_root = base / "115网盘" / "分享影视库"
        self.season = self.share_root / "剧集" / "小城良方 (2026) {tmdb-1}" / "Season 1"
        self.season.mkdir(parents=True)
        self.local = base / "影视媒体库" / "小城良方 (2026) {tmdb-1}" / "Season 1"
        self.local.mkdir(parents=True)
        # old eps E01-E02 other share, new E03 own share
        for e in (1, 2):
            stem = "Show.S01E%02d.2160p.DoVi" % e
            (self.season / (stem + ".strm")).write_text(
                share_url("OLDCODE", 100 + e, stem + ".mkv"))
            (self.season / (stem + ".zh.srt")).write_text("old sub")
            (self.season / (stem + "-mediainfo.json")).write_text("{}")
        stem3 = "Show.S01E03.2160p.HDR"
        (self.season / (stem3 + ".strm")).write_text(
            share_url("OWNCODE", 203, stem3 + ".mkv"))
        # local ordinary + aux for E01-E03
        for e in (1, 2, 3):
            stem = "Show.S01E%02d.2160p.HDR" % e
            (self.local / (stem + ".strm")).write_text("http://h/play115/x/1")
            (self.local / (stem + ".zh.srt")).write_text("new sub %d" % e)
            (self.local / (stem + "-mediainfo.json")).write_text('{"e":%d}' % e)
        self.orig_roots = plugin.share_roots
        plugin.share_roots = lambda names=plugin.SHARE_DIR_NAMES: [self.share_root]
        self.orig_snap = plugin._share_snap_files
        plugin._share_snap_files = lambda ctx, code, rc: [
            {"fid": 200 + e, "sha": "b" * 40, "s": 2000,
             "n": "Show.S01E%02d.2160p.HDR.mkv" % e} for e in (1, 2, 3)]
        class Ctx: pass
        self.ctx = Ctx(); self.ctx.data_dir = base / "data"; self.ctx.data_dir.mkdir()

    def tearDown(self):
        plugin.share_roots = self.orig_roots
        plugin._share_snap_files = self.orig_snap
        self.tmp.cleanup()

    def run_apply(self, dry=False):
        state = plugin.share_library_state()
        info = {"eps": [[1, 1], [1, 2], [1, 3]], "type": "剧集", "tmdb_id": "1"}
        before = [{"eps": [[1, 1]], "movie": False, "code": "OLDCODE", "path": ""},
                  {"eps": [[1, 2]], "movie": False, "code": "OLDCODE", "path": ""}]
        local = {"dir": str(self.local.parent), "eps": {(1, 1), (1, 2), (1, 3)}}
        return plugin.apply_self_share_priority(
            self.ctx, "小城良方 (2026) {tmdb-1}", info, before, state, local, dry)

    def test_replace_old_eps_with_own_and_aux(self):
        done, detail = self.run_apply()
        self.assertTrue(done, detail)
        names = sorted(p.name for p in self.season.iterdir())
        self.assertFalse(any("DoVi" in n for n in names), names)
        for e in (1, 2, 3):
            stem = "Show.S01E%02d.2160p.HDR" % e
            txt = (self.season / (stem + ".strm")).read_text()
            self.assertIn("/play115share/OWNCODE/", txt)
            self.assertEqual((self.season / (stem + ".zh.srt")).read_text(),
                             "new sub %d" % e)
            self.assertTrue((self.season / (stem + "-mediainfo.json")).exists())
        backups = list((self.ctx.data_dir / "backup-self-share").rglob("*"))
        self.assertTrue(any(p.suffix == ".strm" for p in backups))

    def test_dry_run_no_change(self):
        done, detail = self.run_apply(dry=True)
        self.assertTrue(done)
        self.assertIn("演练", detail)
        self.assertTrue(any("DoVi" in p.name for p in self.season.iterdir()))

    def test_empty_before_noop(self):
        state = plugin.share_library_state()
        done, detail = plugin.apply_self_share_priority(
            self.ctx, "小城良方 (2026) {tmdb-1}", {"eps": [[1, 1]]},
            [], state, None, False)
        self.assertTrue(done); self.assertEqual(detail, "")

    def test_parse_share_strm(self):
        u = plugin._parse_share_strm(share_url("ABC", 123, "a b.mkv"))
        self.assertEqual(u["code"], "ABC"); self.assertEqual(u["fid"], "123")

if __name__ == "__main__":
    unittest.main()
