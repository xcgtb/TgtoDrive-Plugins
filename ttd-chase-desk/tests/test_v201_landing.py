"""只用临时 STRM 和模拟 API。"""
import unittest
import json
import socket
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import test_v11021_antiloop as T

M = T.plugin
FULL = set(range(1, 37))
DETAIL = {'number_of_seasons': 1, 'number_of_episodes': 36, 'seasons': [{'season_number': 1, 'episode_count': 36}], 'status': 'Ended'}


def trial(*, ep=31, legacy=True, landed=False, during=False, future=False,
          age=7, manual=False, pause=False, repeat=False, offer=True):
    with tempfile.TemporaryDirectory() as tmp, patch.object(socket.socket, 'connect', side_effect=AssertionError('offline')):
        base = Path(tmp, 'strm')
        root = base / '115网盘' / '影视媒体库'
        season = root / '样例 {tmdb-1}' / 'Season 1'
        season.mkdir(parents=True)

        def add(e):
            (season / f'样例.S01E{e:02d}.strm').touch()
        for i in FULL:
            if i != ep or landed:
                add(i)
        d = Path(tmp, 'data')
        d.mkdir()
        ctx = {'data_dir': str(d)}
        now = int(time.time())
        host_at = now + (3600 if future else -3600)
        s = T.sub(next_check_at=datetime.fromtimestamp(host_at, timezone.utc).isoformat(), enabled=not pause)
        s['rules'][0]['strm_root'] = str(root)
        key = (17, '115', 1)
        M._save_progress(ctx, {key: 36})
        M._save_episodes(ctx, {key: {'eps': set(FULL), 'floor': 0, 'baseline': True, 'pending': {ep: now - int(age * 3600)}}})
        if legacy:
            M._save_stopped(ctx, {(17, None): {'ep': 36, 'at': now - 7 * 3600}, (17, 1): {'ep': 36, 'at': now - 7 * 3600}})
        Path(d, 'chase_state.json').write_text(json.dumps({'last_check': {'17': now - 7 * 3600}}))
        real_scan = M._inventory_eps

        def scan(subs, *args, **kwargs):
            result = real_scan(subs, *args, **kwargs)
            if subs:
                assert not kwargs.get('incomplete'), kwargs.get('incomplete')
                present = result[1, '115'][1]
                scans.append(len(present))
                if during and len(scans) == 1:
                    add(ep)
            return result
        with (patch.object(M, '_STRM_BASES', (base,)),
              patch.object(M, '_inventory_eps', side_effect=scan),
              patch.object(M, '_tmdb_detail', return_value=DETAIL)):
            results = []
            for step in range(1 + int(repeat)):
                scans = []
                rows = [T.re0(1, ep, price=2, episode_start=ep)] if offer else []
                with patch.object(time, 'time', return_value=now + step * 300):
                    _, tr, _, _ = T.Case().run_chase(rows, [], str(d), the_sub=s, params={'manual_force': manual})
                stop = M._stop_whole(s, M._load_stopped(ctx))
                has_ep = ep in M._load_episodes(ctx)[key]['eps']
                results.append((len(tr), stop, has_ep))
            return results


class TestLanding(unittest.TestCase):
    def test_legacy_gap_only_when_missing(self):
        assert trial(landed=True) == [(0, True, True)]
        assert trial() == [(1, False, True)]
        for manual in (True, False):
            assert trial(future=True, manual=manual)[0] == (1, False, True)

    def test_arrived_between_scans(self):
        # 初查缺集，终查已入库，即便候选可转也不再提交。
        for offer in (True, False):
            assert trial(during=True, offer=offer) == [(0, True, True)]

    def test_missing_final_after_grace(self):
        # 末集没落地，撤销误停，下一轮仍在等待期不能重转。
        assert trial(ep=36, legacy=False, repeat=True) == [
            (1, False, True), (0, False, True)]

    def test_grace_and_paused(self):
        assert trial(age=0.1, legacy=False) == [(0, False, True)]
        assert trial(pause=True)[0][:2] == (0, True)
