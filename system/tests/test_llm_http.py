from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading

import pytest

from kg_pipeline.llm import plan_trial, execute, status, cancel, replay
from kg_pipeline.llm.transport import ChatClient


def test_loopback_http_retries_cancellation_failure_and_one_key_rerun(tmp_path, llm_config, trial_bundle):
    plan = plan_trial(trial_bundle, llm_config)
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(request)
            assert self.headers.get("Authorization") is None
            if len(received) <= 3:
                self.send_error(503, "simulated")
                return
            text = request["messages"][1]["content"]
            data = {"id": "p" + str(len(received)), "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                    "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
                        "items": [{"name": "term", "quote": text}]})}}]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = ChatClient(f"http://127.0.0.1:{server.server_port}/chat", None)
            def progress(summary):
                if summary["accepted"] == 1:
                    cancel(tmp_path, plan.job_id)

            stopped = execute(plan, tmp_path, client, progress=progress)
            assert stopped["status"] == "cancelled" and len(received) == 4
            assert stopped["failures"] == [plan.tasks[0].request_id]
            resumed = execute(plan, tmp_path, client)
            assert resumed["accepted"] == 5 and len(received) == 8
            final = execute(plan, tmp_path, client, request_id=stopped["failures"][0])
            assert final["status"] == "complete" and len(received) == 9
            assert len(replay(tmp_path, plan.job_id)) == 6
            assert status(tmp_path, plan.job_id)["uncertain_cny"] == "0.0072"
        finally:
            server.shutdown()
            thread.join()


def test_never_send_a_real_key_over_plain_http():
    with pytest.raises(ValueError):
        ChatClient("http://example.invalid/chat", None)
    with pytest.raises(ValueError):
        ChatClient("http://127.0.0.1/chat", "private")
    with pytest.raises(ValueError):
        ChatClient("https://example.invalid/chat", "")


def test_exhausted_provider_balance_stops_without_rate_limit_retries(tmp_path, llm_config, trial_bundle):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            received.append(1)
            self.send_response(429)
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"code": "1113", "message": "余额不足或无可用资源包,请充值。"}}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = ChatClient(f"http://127.0.0.1:{server.server_port}/chat", None)
            result = execute(plan_trial(trial_bundle, llm_config), tmp_path, client)
            assert result["reason"] == "insufficient_balance"
            assert result["accepted"] == 0 and result["attempts"] == len(received) == 1
            assert result["spent_cny"] == "0" and result["uncertain_cny"] == "0.0024"
        finally:
            server.shutdown()
            thread.join()
