import pathlib
s=(pathlib.Path(__file__).parent.parent/'plugin.py').read_text()
assert '_spawn_detached' in s and 'start_new_session=True' in s
assert '_has_recent_running' in s
assert 'search_started + 30' in s
assert '900 if manual else 1800' in s
print('detached ok')
