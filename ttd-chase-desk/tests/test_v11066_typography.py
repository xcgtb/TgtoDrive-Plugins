import json, pathlib, unittest
root = pathlib.Path(__file__).parents[1]
class T(unittest.TestCase):
 def test_add_button_primary_not_white(self):
  css = (root/'page.css').read_text()
  tail = css.split('v1.10.66 字体层级')[1]
  self.assertIn('#cd-add{background:color-mix(in srgb,var(--cd-primary)', tail)
  self.assertIn('color:#fff', tail)
  self.assertNotIn('.cd-btn.hero-solid{background:#fff', css)
 def test_typography_hierarchy(self):
  css = (root/'page.css').read_text()
  tail = css.split('v1.10.66 字体层级')[1]
  self.assertIn('.cd button,.cd input,.cd select{font-family:inherit}', tail)
  self.assertIn('.cd-hero h1{font-size:24px;font-weight:700', tail)
  self.assertIn('.cd-tabs button{font-size:15px;font-weight:500', tail)
  self.assertIn('.cd-filters button{font-size:13.5px;font-weight:500', tail)
  self.assertIn('.cd-search input{font-size:14.5px', tail)
  self.assertIn('.cd-search input{font-size:16px', tail)  # 手机防缩放
 def test_fullscreen_grid_kept_widened(self):
  css = (root/'page.css').read_text()
  tail = css.split('v1.10.66 字体层级')[1]
  self.assertIn('minmax(188px,1fr)', tail)
  self.assertIn('.cd-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}', tail)
  self.assertIn('min-height:100dvh', css)  # 全屏不回小框
 def test_version_and_manual_save_kept(self):
  j = json.loads((root/'plugin.json').read_text())
  self.assertEqual(j['version'], '1.10.66')
  self.assertTrue((root/'README.md').read_text().startswith('# 追更订阅 v1.10.66'))
  js = (root/'page.js').read_text()
  self.assertIn('cd-save-bar', js)
  self.assertNotIn('requestSubmit', js)  # 手动保存防误触不回退
if __name__ == '__main__':
 unittest.main()
