import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "batch_run.py"


class MockStoryAutogenHandler(BaseHTTPRequestHandler):
    submitted = []
    active_ids = set()
    fail_job_ids = set()

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/pipelines":
            body = [
                {"id": "p-cs", "name": "Sex", "language": "Czech", "type": "story", "is_active": True, "step_accounts": {"ai": "a1", "wp": "w1"}},
                {"id": "p-ro1", "name": "Romania", "language": "Romanian", "type": "story", "is_active": True, "step_accounts": {"ai": "a1", "wp": "w2"}},
                {"id": "p-ro2", "name": "Romania 2", "language": "Romanian", "type": "story", "is_active": True, "step_accounts": {"ai": "a1", "wp": "w3"}},
            ]
            self._send_json(200, body)
            return
        if self.path.startswith("/jobs?status_group=active"):
            items = [{"id": jid} for jid in sorted(MockStoryAutogenHandler.active_ids)]
            self._send_json(200, {"items": items, "total": len(items), "page": 1, "page_size": 100, "total_pages": 1})
            return
        if self.path.startswith("/jobs/"):
            job_id = self.path.split("/")[-1]
            if job_id in MockStoryAutogenHandler.fail_job_ids:
                self._send_json(200, {
                    "id": job_id,
                    "status": "failed",
                    "outputs": {"failed_step": "publish_facebook", "wp_url": "https://example.com/partial-1", "wp_post_id": "555"},
                    "logs": [{"step_name": "publish_facebook", "detail": "FB token expired"}],
                })
                return
            self._send_json(200, {
                "id": job_id,
                "status": "success",
                "outputs": {
                    "wp_url": f"https://example.com/{job_id}",
                    "wp_post_id": "999",
                    "wp_status": "publish",
                    "warnings": ["Published without featured image"],
                },
            })
            return
        self._send_json(404, {"detail": "not found"})

    def do_POST(self):
        if self.path == "/article-workflows/run":
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            MockStoryAutogenHandler.submitted.append(payload)
            job_id = f"job-{len(MockStoryAutogenHandler.submitted)}"
            self._send_json(200, {"job_id": job_id, "draft_id": "d1", "status": "queued"})
            return
        self._send_json(404, {"detail": "not found"})

    def _send_json(self, code, data):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TestBatchRun(unittest.TestCase):
    def setUp(self):
        MockStoryAutogenHandler.submitted = []
        MockStoryAutogenHandler.active_ids = set()
        MockStoryAutogenHandler.fail_job_ids = set()

    def test_run_index_uses_flat_outputs_and_rejects_ambiguous_ro(self):
        server = HTTPServer(("127.0.0.1", 0), MockStoryAutogenHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                index_file = Path(tmp) / "index.json"
                index_file.write_text(json.dumps([
                    {
                        "id": "001",
                        "link": "https://src.example/1",
                        "status": "partial",
                        "pipelines": ["Romania", "cs"],
                        "published": {
                            "ro": {"pipeline": "Romania", "language": "Romanian", "post_id": 1, "url": "https://ro.example/1", "status": "publish", "warnings": []}
                        },
                    }
                ]), encoding="utf-8")

                # Ambiguous 'ro' should fail fast before submitting
                ambig = subprocess.run(
                    [sys.executable, str(SCRIPT), "--api-url", f"http://127.0.0.1:{port}", "run-index", str(index_file), "--pipelines", "ro"],
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(ambig.returncode, 2)
                self.assertIn("Ambiguous", ambig.stderr)

                # Explicit pipeline name 'Romania' + 'cs' works cleanly
                proc = subprocess.run(
                    [sys.executable, str(SCRIPT), "--api-url", f"http://127.0.0.1:{port}", "run-index", str(index_file), "--pipelines", "Romania,cs", "--wait", "--poll-interval", "0.05"],
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                summary = json.loads(proc.stdout)
                self.assertEqual(summary["skipped"], 1)
                self.assertEqual(summary["submitted"], 1)
                self.assertEqual(summary["succeeded"], 1)

                updated = json.loads(index_file.read_text(encoding="utf-8"))
                self.assertEqual(updated[0]["status"], "done")
                self.assertEqual(updated[0]["published"]["cs"]["url"], "https://example.com/job-1")
                self.assertEqual(updated[0]["published"]["cs"]["post_id"], 999)
                self.assertEqual(updated[0]["published"]["cs"]["warnings"], ["Published without featured image"])
        finally:
            server.shutdown()
            server.server_close()

    def test_subset_pipeline_keeps_status_partial_when_item_pipelines_empty(self):
        server = HTTPServer(("127.0.0.1", 0), MockStoryAutogenHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                index_file = Path(tmp) / "index.json"
                index_file.write_text(json.dumps([
                    {"id": "001", "link": "https://src.example/1", "status": "pending", "pipelines": [], "published": {}}
                ]), encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, str(SCRIPT), "--api-url", f"http://127.0.0.1:{port}", "run-index", str(index_file), "--pipelines", "cs", "--wait", "--poll-interval", "0.05"],
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                updated = json.loads(index_file.read_text(encoding="utf-8"))
                self.assertEqual(updated[0]["status"], "partial")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
