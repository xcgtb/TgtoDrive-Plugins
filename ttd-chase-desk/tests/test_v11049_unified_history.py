import json,pathlib
root=pathlib.Path(__file__).parents[1]
def test_version():
 j=json.loads((root/'plugin.json').read_text()); assert j['version']=='1.10.66'
 assert (root/'README.md').read_text().startswith('# 追更订阅 v1.10.66')
def test_one_unified_table_no_sections():
 js=(root/'page.js').read_text()
 assert "histTable(['来源', '内容', '积分', '结果'], rows)" in js
 assert '追更+本体' not in js and '<b>本体检查</b>' not in js and '<b>栖影解锁</b>' not in js
 assert "histTable(['时间', '概览']" in js
 assert 'for (const b of it.mergedBody || []) addBody(b);' in js
 assert 'for (const e of it.mergedLedger || []) addLedger(e);' in js
