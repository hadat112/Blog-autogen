import argparse
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "batch_run.py"
spec = importlib.util.spec_from_file_location("batch_run", SCRIPT)
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.index = Path(tmp) / "index.json"
        self.state = self.index.with_name(".story-autogen-batch.state.json")
        self.pipelines = [
            {"id": pid, "name": name, "language": lang, "step_accounts": {"wp": "w", "ai": "a"}}
            for pid, name, lang in [
                ("p-cs", "Czech", "cs"), ("cs-alt", "Czech alternate", "cs"), ("p-pl", "Polish", "pl")
            ]
        ]
        self.args = argparse.Namespace(
            index_path=str(self.index), state_path=str(self.state), api_url="http://fake",
            pipelines="", ids="", dry_run=False, mode="v1", wait=True, timeout=2, poll_interval=0,
        )
        self.requests = self.enterContext(patch.object(batch, "_request_json"))
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def story(self, pipelines, published=None):
        self.index.write_text(json.dumps([{
            "id": "001", "link": "https://example.test/story", "pipelines": pipelines,
            "published": published or {},
        }]))

    def test_filter_does_not_add_a_destination(self):
        self.story(["p-pl"])
        self.args.pipelines = "p-cs"
        self.args.dry_run = True
        self.requests.return_value = self.pipelines
        self.assertEqual(batch.cmd_run_index(self.args), 0)
        self.assertEqual(json.loads(self.out.getvalue())["jobs"], [])
        self.requests.assert_called_once()

    def test_identifies_same_language_targets_and_preserves_legacy_receipt(self):
        self.story(["p-cs", "cs-alt"], {"cs": {"pipeline": "Czech", "post_id": 123}})
        self.requests.side_effect = [
            self.pipelines, {"job_id": "new"}, {"items": []},
            {"status": "success", "outputs": {"wp_post_id": 567, "wp_status": "draft"}},
        ]
        self.assertEqual(batch.cmd_run_index(self.args), 0)
        published = json.loads(self.index.read_text())[0]["published"]
        self.assertEqual(published["cs"]["post_id"], 123)
        self.assertEqual(published["pipeline:cs-alt"]["post_id"], 567)
        self.assertEqual(published["pipeline:cs-alt"]["status"], "draft")

    def test_ambiguous_language_requires_a_pipeline_id(self):
        self.story(["p-cs"])
        self.args.pipelines = "cs"
        self.requests.return_value = self.pipelines
        with self.assertRaisesRegex(batch.ApiError, "Ambiguous"):
            batch.cmd_run_index(self.args)
        self.requests.assert_called_once()

    def test_unspecified_destinations_use_active_pages(self):
        root = self.index.parent
        (root / "pages.json").write_text(json.dumps([
            {"country_code": "PL"}, {"country_code": "CZ", "active": False},
        ]))
        targets = batch._page_targets(self.pipelines, None, data_root=root)
        self.assertEqual([(code, pipeline["id"]) for code, pipeline in targets], [("pl", "p-pl")])
        self.assertEqual(batch._page_targets(self.pipelines, {"p-cs"}, data_root=root), [])

    def test_filtered_default_run_leaves_status_partial(self):
        self.story([])
        self.args.pipelines = "p-pl"
        self.requests.side_effect = [
            self.pipelines, {"job_id": "one"}, {"items": []},
            {"status": "success", "outputs": {"wp_post_id": 44, "wp_status": "publish"}},
        ]
        with patch.object(batch, "XT_ROOT", SCRIPT.parents[4]):
            self.assertEqual(batch.cmd_run_index(self.args), 0)
        self.assertEqual(json.loads(self.index.read_text())[0]["status"], "partial")

    def test_restarting_run_polls_prior_job_instead_of_submitting(self):
        self.story(["p-pl"])
        self.args.wait = False
        self.requests.side_effect = [self.pipelines, {"job_id": "old"}]
        self.assertEqual(batch.cmd_run_index(self.args), 0)
        self.args.wait = True
        self.requests.reset_mock()
        self.requests.side_effect = [
            self.pipelines, {"items": []},
            {"status": "success", "outputs": {"wp_post_id": 44, "wp_status": "publish"}},
        ]
        self.assertEqual(batch.cmd_run_index(self.args), 0)
        self.assertTrue(all(call.args[1] == "GET" for call in self.requests.call_args_list))
        self.assertEqual(json.loads(self.index.read_text())[0]["published"]["pl"]["post_id"], 44)

    def test_interrupted_post_is_blocked_on_rerun(self):
        self.story(["p-pl"])
        self.requests.side_effect = [self.pipelines, KeyboardInterrupt]
        with self.assertRaises(KeyboardInterrupt):
            batch.cmd_run_index(self.args)
        self.requests.reset_mock()
        self.requests.side_effect = None
        self.requests.return_value = self.pipelines
        self.assertNotEqual(batch.cmd_run_index(self.args), 0)
        self.requests.assert_called_once()

    def test_success_without_receipt_is_blocked_on_rerun(self):
        self.story(["p-pl"])
        self.requests.side_effect = [
            self.pipelines, {"job_id": "seen"}, {"items": []},
            {"status": "success", "outputs": {"uncertain_deliveries": ["wordpress"]}},
        ]
        self.assertNotEqual(batch.cmd_run_index(self.args), 0)
        self.requests.reset_mock()
        self.requests.side_effect = None
        self.requests.return_value = self.pipelines
        self.assertNotEqual(batch.cmd_run_index(self.args), 0)
        self.requests.assert_called_once()

    def test_reconcile_saves_verified_receipt_and_clears_block(self):
        self.story(["p-pl"])
        self.requests.side_effect = [self.pipelines, batch.ApiError("timeout")]
        self.assertEqual(batch.cmd_run_index(self.args), 1)
        receipt = self.index.with_name("receipt.json")
        receipt.write_text(json.dumps({"post_id": 55, "status": "publish"}))
        args = argparse.Namespace(
            state_path=str(self.state), story_id="001", pipeline_id="p-pl",
            receipt=str(receipt), confirmed_absent=False,
        )
        self.assertEqual(batch.cmd_reconcile(args), 0)
        self.assertEqual(json.loads(self.state.read_text())["uncertain_jobs"], [])
        self.assertEqual(json.loads(self.index.read_text())[0]["published"]["pl"]["post_id"], 55)


if __name__ == "__main__":
    unittest.main()
