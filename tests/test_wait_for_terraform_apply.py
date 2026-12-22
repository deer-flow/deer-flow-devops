import io
import json
import socket
import ssl
import unittest
from email.message import Message
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from scripts import wait_for_terraform_apply as waiter


SHA = "a" * 40
WORKSPACE = "ws-example"


def response(data):
    return io.BytesIO(json.dumps({"data": data}).encode())


def run(status, config="cv-target", plan_only=False):
    return {
        "id": "run-example",
        "attributes": {"status": status, "plan-only": plan_only},
        "relationships": {"configuration-version": {"data": {"id": config}}},
    }


def ingress(sha=SHA):
    return response({"attributes": {"commit-sha": sha}})


def http_error(code, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return HTTPError("https://app.terraform.io/api/v2/test", code, "test", headers, io.BytesIO())


class WaitForApplyTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.sleeps = []
        clock = patch.object(waiter.time, "monotonic", side_effect=lambda: self.now)
        sleep = patch.object(waiter.time, "sleep", side_effect=self.sleep)
        open_request = patch.object(waiter, "urlopen")
        for patcher in (clock, sleep, open_request):
            self.addCleanup(patcher.stop)
        clock.start()
        sleep.start()
        self.open = open_request.start()

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def wait(self, timeout=100):
        waiter.wait_for_apply(WORKSPACE, SHA, "test-token", timeout=timeout)

    def test_recovers_from_read_timeout_and_ingress_503(self):
        self.open.side_effect = [
            TimeoutError("read timed out"),
            response([run("applied")]),
            http_error(503),
            ingress(),
        ]
        self.wait()
        urls = [call.args[0].full_url for call in self.open.call_args_list]
        self.assertEqual(urls[0], urls[1])
        self.assertEqual(urls[2], urls[3])
        self.assertIn("/runs?", urls[0])
        self.assertIn("/ingress-attributes", urls[2])

    def test_transient_wrapped_network_error(self):
        self.open.side_effect = [
            URLError(socket.gaierror(socket.EAI_AGAIN, "try again")),
            response([run("applied")]),
            ingress(),
        ]
        self.wait()
        self.assertEqual(self.open.call_count, 3)

    def test_rate_limit_respects_retry_after(self):
        self.open.side_effect = [
            http_error(429, "7"),
            response([run("applied")]),
            ingress(),
        ]
        self.wait()
        self.assertEqual(self.sleeps, [7])

    def test_request_and_sleep_are_capped_by_remaining_budget(self):
        self.open.side_effect = TimeoutError("read timed out")
        with self.assertRaisesRegex(SystemExit, "Timed out waiting for Terraform Apply"):
            self.wait(timeout=5)
        self.assertEqual(self.now, 5)
        self.assertEqual(
            [call.kwargs["timeout"] for call in self.open.call_args_list], [5, 3]
        )

    def test_normal_poll_sleep_respects_deadline(self):
        self.open.side_effect = [response([])]
        with self.assertRaisesRegex(SystemExit, "Timed out waiting"):
            self.wait(timeout=3)
        self.assertEqual(self.sleeps, [3])

    def test_late_applied_response_is_not_accepted(self):
        def request(*args, **kwargs):
            if self.open.call_count == 1:
                return response([run("applied")])
            self.now += 6
            return ingress()

        self.open.side_effect = request
        with self.assertRaisesRegex(SystemExit, "Timed out waiting"):
            self.wait(timeout=5)

    def test_exponential_backoff_is_capped(self):
        self.open.side_effect = [
            ConnectionResetError("connection reset") for _ in range(6)
        ] + [response([run("applied")]), ingress()]
        self.wait(timeout=150)
        self.assertEqual(self.sleeps, [2, 4, 8, 16, 30, 30])

    def test_retry_after_cannot_extend_the_deadline(self):
        self.open.side_effect = [http_error(429, "60")]
        with self.assertRaisesRegex(SystemExit, "Timed out waiting"):
            self.wait(timeout=3)
        self.assertEqual(self.sleeps, [3])
        self.assertEqual(self.open.call_count, 1)

    def test_permanent_network_errors_are_not_retried(self):
        for reason in (socket.gaierror(socket.EAI_NONAME, "not found"),
                       ssl.SSLCertVerificationError("invalid certificate")):
            with self.subTest(reason=reason):
                self.open.reset_mock()
                self.open.side_effect = URLError(reason)
                with self.assertRaises(URLError):
                    self.wait()
                self.assertEqual(self.open.call_count, 1)
        self.assertEqual(self.sleeps, [])

    def test_permanent_http_errors_are_not_retried(self):
        for code in (401, 403, 404, 501):
            with self.subTest(code=code):
                self.open.reset_mock()
                self.open.side_effect = http_error(code)
                with self.assertRaises(HTTPError) as error:
                    self.wait()
                self.assertEqual(error.exception.code, code)
                error.exception.close()
                self.assertEqual(self.open.call_count, 1)
        self.assertEqual(self.sleeps, [])

    def test_invalid_response_is_not_retried(self):
        self.open.return_value = io.BytesIO(b"not JSON")
        with self.assertRaises(json.JSONDecodeError):
            self.wait()
        self.assertEqual(self.open.call_count, 1)

    def test_exact_commit_gate_skips_other_commit_and_plan_only_run(self):
        self.open.side_effect = [
            response([run("applied", plan_only=True), run("applied", "cv-wrong"), run("planning")]),
            ingress("b" * 40),
            ingress(),
            response([run("applied")]),
            ingress(),
        ]
        self.wait()
        self.assertEqual(self.sleeps, [15])
        self.assertEqual(self.open.call_count, 5)

    def test_terminal_run_failure_stops_immediately(self):
        self.open.side_effect = [response([run("errored")]), ingress()]
        with self.assertRaisesRegex(SystemExit, "did not apply: errored"):
            self.wait()
        self.assertEqual(self.open.call_count, 2)
        self.assertEqual(self.sleeps, [])


if __name__ == "__main__":
    unittest.main()
