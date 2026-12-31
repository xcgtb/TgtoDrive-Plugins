import importlib.util
import pathlib
import subprocess
import unittest
from unittest.mock import patch


def load(name):
    path = pathlib.Path(__file__).resolve().parents[1] / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


market = load("build_market_index")
validate = load("validate_plugins")


class MarketPublishTests(unittest.TestCase):
    entry = {"_tag": "sample-v1", "_zpath": "sample.zip", "name": "sample",
             "description": "sample", "size": 10, "sha256": "abc", "version": "1"}
    assets = {"sample.zip": {"size": 10, "state": "uploaded", "digest": "sha256:abc"}}

    def test_same_package_skips_upload(self):
        with patch.object(market, "_assets", return_value=self.assets), \
                patch.object(subprocess, "run") as run:
            market.publish_releases([self.entry])
            run.assert_not_called()

    def test_upload_is_confirmed(self):
        with patch.object(market, "_assets", side_effect=[None, self.assets]), \
                patch.object(subprocess, "run") as run:
            market.publish_releases([self.entry])
            self.assertEqual(run.call_args.args[0][2], "create")
            self.assertTrue(run.call_args.kwargs["check"])

    def test_missing_or_wrong_attachment_stops_publication(self):
        for assets in ({}, {"sample.zip": dict(self.assets["sample.zip"], digest="sha256:wrong")}):
            with patch.object(market, "_assets", return_value=assets), \
                    patch.object(subprocess, "run"), self.assertRaises(RuntimeError):
                market.publish_releases([self.entry])

    def test_query_network_error_does_not_create_release(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 1, "", "timed out")) as run, self.assertRaises(RuntimeError):
            market.publish_releases([self.entry])
        self.assertEqual(run.call_count, 1)

    def test_only_build_fields_can_differ(self):
        source = b'key="__HDHAVEN_CLIENT_ID__"\nrun()'
        packed = b'key="12345678-1234-1234-1234-123456789abc"\r\nrun()'
        self.assertFalse(validate.matches_source(
            "ttd-hdhaven", "plugin.py", source, source.replace(b"__HDHAVEN_CLIENT_ID__", b"other")))
        self.assertTrue(validate.HAVEN_SECRET.search(b"hda_" + b"x" * 20))
        self.assertTrue(validate.HAVEN_SECRET.search(b"x-hdhaven-app-key"))
        self.assertFalse(validate.HAVEN_SECRET.search(packed))
        self.assertTrue(validate.matches_source("ttd-hdhaven", "plugin.py", source, packed))
        self.assertFalse(validate.matches_source("ttd-hdhaven", "plugin.py", source, packed + b"x"))
        self.assertFalse(validate.matches_source("ttd-wheel", "plugin.py", source, packed))
