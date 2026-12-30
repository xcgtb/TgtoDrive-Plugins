import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

PAGE = (Path(__file__).resolve().parents[1] / 'page.js').read_text(
    encoding='utf-8')
SUB = {'id': 26, 'title': '广州风云', 'tmdb_id': 1, 'media_type': 'tv',
       'rules': [{'target_provider': '115'}]}
EPS = {(26, '115', 1): {'eps': set(range(1, 37))}}


def detail(age_air='2026-12-20', status='Returning Series', **kw):
    d = {'status': status, 'number_of_seasons': 1,
         'number_of_episodes': 36,
         'seasons': [{'season_number': 1, 'episode_count': 36}],
         'last_episode': {'air_date': age_air, 'season': 1,
                          'episode': 36}}
    d.update(kw)
    return d


class TrueFinish(unittest.TestCase):
    def test_returning_full_stops(self):
        stops = M._tmdb_stops(SUB, EPS, detail(), today='2026-12-31')
        self.assertIn((None, 36), stops)
        self.assertIn((1, 36), stops)

    def test_just_aired_pending_not_stop(self):
        d = detail('2026-12-31')
        self.assertEqual(M._tmdb_stops(SUB, EPS, d, today='2026-12-31'), [])
        self.assertTrue(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31'))

    def test_next_episode_blocks(self):
        d = detail(next_episode={'air_date': '2027-01-05',
                                 'season': 1, 'episode': 37})
        self.assertEqual(M._tmdb_stops(SUB, EPS, d, today='2026-12-31'), [])
        self.assertFalse(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31'))

    def test_gap_not_stop(self):
        eps = {(26, '115', 1): {'eps': set(range(1, 36))}}
        self.assertEqual(
            M._tmdb_stops(SUB, eps, detail(), today='2026-12-31'), [])

    def test_reactivate_when_total_grows(self):
        stopped = {(26, None): {'ep': 36}, (26, 1): {'ep': 36}}
        d = detail(number_of_episodes=40,
                   seasons=[{'season_number': 1, 'episode_count': 40}])
        self.assertTrue(M._reactivate_stopped(SUB, stopped, d))
        self.assertEqual(stopped, {})

    def test_no_reactivate_same_total(self):
        stopped = {(26, None): {'ep': 36}}
        self.assertFalse(M._reactivate_stopped(SUB, stopped, detail()))
        self.assertIn((26, None), stopped)


class GuardAndSettle(unittest.TestCase):
    def test_guard_omits_zeroed_rules_and_prefs(self):
        sub = {'enabled': True, 'preferences': {'max_points': 0},
               'rules': [{'target_provider': '115', 'max_points': 0,
                          'preferences': {'max_points': 0}}]}
        self.assertEqual(M._guard_patch_body(sub), {'enabled': False})

    def test_guard_writes_only_needed(self):
        sub = {'enabled': True, 'preferences': {'max_points': 0},
               'rules': [{'target_provider': '115', 'max_points': 5,
                          'preferences': {'max_points': 0}}]}
        body = M._guard_patch_body(sub)
        self.assertNotIn('preferences', body)
        self.assertEqual(body['rules'][0]['max_points'], 0)
        sub2 = {'enabled': True, 'preferences': {'max_points': 5},
                'rules': [{'target_provider': '115', 'max_points': 0,
                           'preferences': {'max_points': 0}}]}
        body2 = M._guard_patch_body(sub2)
        self.assertEqual(body2['preferences']['max_points'], 0)
        self.assertNotIn('rules', body2)

    def test_wait_settle(self):
        cand = {'id': 1, 'subscription_id': 26, 'status': 'transferred',
                'transferred_at': '2026-12-31T02:11:00+08:00'}
        start = M._parse_at('2026-12-31T02:10:00+08:00')
        clock = [start]
        cands, settled, pending = M._wait_body_settle(
            lambda path: {'data': [cand]}, [26], start,
            wait_seconds=30, poll_interval=1,
            sleep=lambda x: clock.__setitem__(0, clock[0] + x),
            now_fn=lambda: clock[0])
        self.assertEqual(settled, {26})
        self.assertEqual(pending, set())
        self.assertEqual(cands, [cand])

    def test_wait_pending(self):
        clock = [1000.0]
        _c, settled, pending = M._wait_body_settle(
            lambda path: {'data': []}, [26], 900,
            wait_seconds=3, poll_interval=1,
            sleep=lambda x: clock.__setitem__(0, clock[0] + x),
            now_fn=lambda: clock[0])
        self.assertEqual(settled, set())
        self.assertEqual(pending, {26})


class HavenRecord(unittest.TestCase):
    def test_body_done_not_haven(self):
        stats = M._run_stats(
            '追更完成：\n栖影·《广州风云》→115 网盘：本体本轮已转存，'
            '不重复解锁转存')
        self.assertEqual(stats['rows'][0]['source'], '本体')
        self.assertEqual(stats['rows'][0]['result'], '本体已转')
        self.assertNotIn('栖影', stats['sources'])
        self.assertEqual(stats['points_spent'], 0)
        self.assertIn('本体已转', stats['summary'])


class PageSaveAndBadInput(unittest.TestCase):
    def test_save_race_guards(self):
        self.assertIn('submittedSnap', PAGE)
        self.assertIn('if (saving) return;', PAGE)
        self.assertIn('el.disabled=true', PAGE)
        self.assertIn('savedSnap=submittedSnap', PAGE)
        self.assertIn('pending_finish', PAGE)

    def test_bad_input_intercepted(self):
        self.assertIn('validity.badInput', PAGE)

    def test_backend_cap_validation(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': str(Path(td) / 'data')}
            for bad in ('-', '1e', '1e3', '+5', '-1', '5.5'):
                with self.assertRaises(ValueError, msg=bad):
                    M._save_settings({}, {'enabled': False,
                                          're0_max_points': bad}, ctx)
            for good, want in (('', None), ('  ', None), (0, 0),
                               ('0', 0), ('5', 5), (5, 5)):
                r = M._save_settings({}, {'enabled': False,
                                          're0_max_points': good}, ctx)
                self.assertEqual(r['settings']['re0_max_points'], want)


class JuyingCost(unittest.TestCase):
    def test_pool_key_cost_orders(self):
        info = {'season': 1, 'start': 36, 'end': 36}
        qual = {'res': 2160, 'tag': 1}
        self.assertLess(M._pool_key(1, info, 0, qual),
                        M._pool_key(1, info, 8, qual))

    def test_quote_vs_charged_wording(self):
        self.assertIn('报价 8 分', M._ledger_points(
            {'points': 8, 'charge_confirmed': False}))
        self.assertIn('实扣 0 分', M._ledger_points(
            {'points': 8, 'points_charged': 0,
             'charge_confirmed': True}))

    def test_source_uses_jcost(self):
        src = (Path(__file__).resolve().parents[1] / 'plugin.py'
               ).read_text(encoding='utf-8')
        self.assertIn("'pts': _jcost", src)
        self.assertIn('_pool_key(_season, info, _jcost', src)


class MixedQuality(unittest.TestCase):
    CUR = {'preferences': {'resolutions': ['2160p', '1080p']},
           'rules': [
               {'target_provider': '115', 'enabled': True,
                'preferences': {}},
               {'target_provider': 'guangya', 'enabled': True,
                'preferences': {'resolutions': ['1080p', '2160p']}}]}

    def test_display_mixed(self):
        mixed, res, values = M._quality_display(self.CUR)
        self.assertTrue(mixed)
        self.assertEqual(res, [])
        self.assertEqual(values['115'], 'keep')
        self.assertEqual(values['guangya'], '1080p')
        self.assertEqual(values['订阅'], '2160p')
        self.assertIn('quality_mixed', PAGE)
        self.assertIn('dataset.touched', PAGE)

    def test_explicit_keep_clears_all(self):
        out = M._sub_payload(
            {'disks': ['115', 'guangya'], 'points': 10, 'interval': 360,
             'quality': 'keep', 'changed': ['quality']}, self.CUR)
        self.assertNotIn('resolutions', out['preferences'])
        for rule in out['rules']:
            self.assertNotIn('resolutions', rule['preferences'])

    def test_other_field_retains_each(self):
        out = M._sub_payload(
            {'disks': ['115', 'guangya'], 'points': 10, 'interval': 720,
             'quality': 'mixed', 'changed': ['interval']}, self.CUR)
        self.assertEqual(out['preferences']['resolutions'],
                         ['2160p', '1080p'])
        self.assertNotIn('resolutions', out['rules'][0]['preferences'])
        self.assertEqual(out['rules'][1]['preferences']['resolutions'],
                         ['1080p', '2160p'])


class CandidateSourceCap(unittest.TestCase):
    def test_kind_mapping(self):
        self.assertEqual(M._candidate_source_kind(
            {'source': 'plugin:ttd-hdhaven:hdhaven'}), 'hdhaven')
        self.assertEqual(M._candidate_source_kind(
            {'source': 'plugin:ttd-juying:juying'}), 'juying')
        self.assertEqual(M._candidate_source_kind(
            {'source': 're0'}), 're0')

    def test_cap_per_source(self):
        sub = {'preferences': {'max_points': 10}}
        rule = {'target_provider': '115', 'max_points': 10,
                'preferences': {'max_points': 10}}
        params = {'hdhaven_global_max_points': 10,
                  're0_max_points': 10, 'hdhaven_max_points': 0,
                  'juying_max_points': 3}
        self.assertEqual(
            M._candidate_cap(params, 'hdhaven', sub, rule), 0)
        self.assertEqual(
            M._candidate_cap(params, 'juying', sub, rule), 3)
        self.assertEqual(
            M._candidate_cap(params, 're0', sub, rule), 10)


if __name__ == '__main__':
    unittest.main()
