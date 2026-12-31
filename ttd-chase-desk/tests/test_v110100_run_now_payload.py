import pathlib, re
root = pathlib.Path(__file__).resolve().parents[1]
def test_run_now_payload_is_object():
    js = (root/'page.js').read_text()
    assert "call('run_now', {}," in js
    assert not re.search(r"call\('[a-z_]+',\s*null", js)
    assert "if (payload == null) payload = {};" in js
