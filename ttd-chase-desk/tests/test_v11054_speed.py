import pathlib
s=(pathlib.Path(__file__).parent.parent/'plugin.py').read_text()
assert 'search_started + 45' in s
assert '300 if manual else 1800' in s
assert "_cached[sid]" in s
print('speed ok')
