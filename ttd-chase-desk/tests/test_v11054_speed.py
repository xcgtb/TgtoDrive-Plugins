import pathlib
s=(pathlib.Path(__file__).parent.parent/'plugin.py').read_text()
assert 'search_started + 30' in s
assert '900 if manual' not in s
assert "手动检查不复用栖影缓存" in s
print('speed ok')
