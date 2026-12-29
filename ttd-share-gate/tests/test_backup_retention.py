import os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import plugin

class Ctx:
    def __init__(self, d): self.data_dir = Path(d)

class BackupRetention(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "backup-self-share"
        self.old = self.root / "20260101000000-old"; self.old.mkdir(parents=True)
        (self.old / "a.strm").write_text("x")
        self.new = self.root / "20261229000000-new"; self.new.mkdir(parents=True)
        (self.new / "b.strm").write_text("y")
        old_t = time.time() - 40 * 86400
        os.utime(self.old, (old_t, old_t))
        self.ctx = Ctx(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def test_expired_removed_fresh_kept(self):
        self.assertEqual(plugin.cleanup_old_backups(self.ctx, 30), 1)
        self.assertFalse(self.old.exists()); self.assertTrue(self.new.exists())
    def test_zero_disables(self):
        self.assertEqual(plugin.cleanup_old_backups(self.ctx, 0), 0)
        self.assertTrue(self.old.exists())
    def test_dry_only_reports(self):
        self.assertEqual(plugin.cleanup_old_backups(self.ctx, 30, dry=True), 1)
        self.assertTrue(self.old.exists())
    def test_field_wired(self):
        names = [f[0] for f in plugin._PAGE_FIELDS]
        self.assertIn("backup_retention_days", names)
        import json
        d = json.loads((Path(__file__).parent.parent / "plugin.json").read_text())
        inp = [i for i in d["inputs"] if i["name"] == "backup_retention_days"][0]
        self.assertEqual(inp["default"], 30)
        page = (Path(__file__).parent.parent / "page.js").read_text()
        self.assertIn("backup_retention_days", page)

if __name__ == "__main__":
    unittest.main()
