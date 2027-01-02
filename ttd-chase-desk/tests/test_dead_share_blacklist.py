"""死链修复回归：502 显示本体原话、分享已取消拉黑跳过、
临时失败不拉黑、顺位下一条候选能选。"""
import importlib.util
import io
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_dead',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def sub():
    return {'id': 17, 'title': '嫁金钗', 'enabled': True,
            'target_provider': '115', 'tmdb_id': 1, 'media_type': 'tv',
            'interval_minutes': 360,
            'preferences': {'max_points': 10},
            'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                       'max_points': 10,
                       'preferences': {'max_points': 10}}]}


def pansou_row(url, title):
    return {'title': title, 'provider': '115', 'share_url': url,
            'season': 1, 'episode_end': 20, 'unlock_points': 0}


class Helpers(unittest.TestCase):
    def http_error(self, body):
        return urllib.error.HTTPError(
            'http://127.0.0.1/api/media/resources/transfer',
            502, 'Bad Gateway', {}, io.BytesIO(body))

    def test_http_error_text_reads_body_message(self):
        exc = self.http_error(json.dumps(
            {'message': '分享已取消'}).encode())
        self.assertEqual('分享已取消', plugin._http_error_text(exc))
        exc = self.http_error(json.dumps(
            {'data': {'error': '分享不存在'}}).encode())
        self.assertEqual('分享不存在', plugin._http_error_text(exc))
        exc = self.http_error(b'not json')
        self.assertEqual('not json', plugin._http_error_text(exc))

    def test_dead_markers_vs_temporary(self):
        for text in ('分享已取消', '分享已失效', '链接不存在'):
            self.assertTrue(plugin._is_dead_share_error(text), text)
        for text in ('查询超时', '队列已满', '本体接口返回 502',
                     '网络连接失败', '限流，请稍后重试'):
            self.assertFalse(plugin._is_dead_share_error(text), text)

    def test_key_normalizes_and_expiry(self):
        a = plugin._dead_link_key(
            'https://115.COM/s/abc/?password=1234')
        b = plugin._dead_link_key('https://115.com/s/abc')
        self.assertEqual(a, b)
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            dead = {}
            plugin._mark_dead_link(ctx, dead,
                                   'https://115.com/s/abc', '分享已取消')
            loaded = plugin._load_dead_links(ctx)
            self.assertTrue(plugin._dead_link_blocked(
                loaded, 'https://115.com/s/abc?pwd=9999'))
            # 31 天前的旧条目自动过期放行
            old = {plugin._dead_link_key('https://115.com/s/old'):
                   {'at': int(time.time()) - 31 * 86400,
                    'reason': '分享已取消'}}
            Path(td, 'chase_dead_links.json').write_text(
                json.dumps(old), encoding='utf-8')
            self.assertEqual({}, plugin._load_dead_links(ctx))
            # 损坏文件当空，不挡追更
            Path(td, 'chase_dead_links.json').write_text(
                '{broken', encoding='utf-8')
            self.assertEqual({}, plugin._load_dead_links(ctx))


class ChaseDeadLink(unittest.TestCase):
    def run_chase(self, rows, td, transfer_error=None):
        transfers = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': []}).encode())
            if url.endswith('/resources/search'):
                got = rows if 'pansou' in str(body.get('sources')) else []
                return FakeResp(json.dumps(
                    {'data': {'items': got, 'errors': []}}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(body)
                if transfer_error and 'dead' in str(
                        body.get('share_url')):
                    raise urllib.error.HTTPError(
                        url, 502, 'Bad Gateway', {},
                        io.BytesIO(json.dumps(
                            {'message': transfer_error}).encode()))
                return FakeResp(json.dumps(
                    {'message': '已转存'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps({'data': [sub()]}).encode())
            return FakeResp(json.dumps({'success': True}).encode())

        p = {'token': 't', 'hdhaven_enabled': False}
        with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
            msg = plugin.chase_fix(p, {'data_dir': td})
        return msg, transfers

    def test_502_shows_original_and_next_candidate_wins(self):
        rows = [pansou_row('https://115.com/s/dead1',
                           '嫁金钗 S01E20 2160p'),
                pansou_row('https://115.com/s/good1',
                           '嫁金钗 S01E20 1080p')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(
                rows, td, transfer_error='分享已取消')
            # 记录显示原话，不再是 HTTP Error 502
            self.assertIn('分享已取消', msg)
            self.assertNotIn('HTTP Error 502', msg)
            # 首选死链失败后顺位试下一条并成功
            self.assertEqual(2, len(transfers), msg)
            self.assertIn('good1', transfers[1]['share_url'])
            # 死链已落盘拉黑
            dead = plugin._load_dead_links({'data_dir': td})
            self.assertTrue(plugin._dead_link_blocked(
                dead, 'https://115.com/s/dead1'))

    def test_dead_link_skipped_next_round(self):
        rows = [pansou_row('https://115.com/s/dead1',
                           '嫁金钗 S01E20 2160p'),
                pansou_row('https://115.com/s/good1',
                           '嫁金钗 S01E20 1080p')]
        with tempfile.TemporaryDirectory() as td:
            plugin._mark_dead_link(
                {'data_dir': td}, {}, 'https://115.com/s/dead1',
                '分享已取消')
            msg, transfers = self.run_chase(
                rows, td, transfer_error='分享已取消')
            self.assertEqual(1, len(transfers), msg)
            self.assertIn('good1', transfers[0]['share_url'])
            self.assertNotIn('dead1', str(transfers))

    def test_temporary_failure_not_blacklisted(self):
        rows = [pansou_row('https://115.com/s/dead1',
                           '嫁金钗 S01E20 2160p')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(
                rows, td, transfer_error='队列已满，请稍后重试')
            self.assertIn('队列已满', msg)
            self.assertEqual(1, len(transfers), msg)
            self.assertEqual(
                {}, plugin._load_dead_links({'data_dir': td}))


if __name__ == '__main__':
    unittest.main()
