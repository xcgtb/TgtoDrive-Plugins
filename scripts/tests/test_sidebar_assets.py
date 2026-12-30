"""Validate the self-contained navigation icons from source to installation."""
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile


def test_sidebar_icons_and_order():
    root = Path(__file__).resolve().parents[2]
    index = json.loads((root / 'plugins.json').read_text(encoding='utf-8'))
    orders, ids = set(), set()
    for plugin in index['plugins']:
        base = root / plugin['id']
        manifest = json.loads((base / 'plugin.json').read_text(encoding='utf-8'))
        entries = manifest['sidebar']
        for entry in entries if isinstance(entries, list) else [entries]:
            order = entry['order']
            assert order not in orders
            orders.add(order)
            asset = entry['icon'].removeprefix('plugin://')
            assert asset in entry['assets']
            data = (base / asset).read_bytes()
            svg = ElementTree.fromstring(data)
            assert svg.get('viewBox') == '0 0 48 48'
            for node in svg.iter():
                if 'id' in node.attrib:
                    name = node.attrib['id']
                    assert name not in ids
                    ids.add(name)
                    assert ('url(#%s)' % name).encode() in data
            with ZipFile(root / 'releases' / plugin['download_url'].split('/')[-1]) as z:
                assert z.read(asset).splitlines() == data.splitlines()
