import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from relaybench.server import server
from relaybench.store import Store
from tests import test_service


class ApiErrorTests(test_service.ApiTests):
    test_round_trip = test_rejected_requests_do_not_create_runs = test_interruption_api = None

    def raw(self, method, path, body=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.http.server_port, timeout=4)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_bad_bodies(self):
        kind = {"Content-Type": "application/json"}
        for body, status in ((b"{", 400), (b"\xff", 400), (b"[" * 4000, 400), (b"null", 400),
                             (b" " * 4097, 413), (b"", 400)):
            with self.subTest(body=body[:8]):
                self.assertEqual(self.raw("POST", "/api/runs", body, kind)[0], status)
        self.assertEqual(self.raw("POST", "/api/runs", b"{}", {"Content-Type": "text/plain"})[0], 415)
        for length in ("-1", "x"):
            self.assertIn(self.raw("POST", "/api/runs", None, {**kind, "Content-Length": length})[0], (400, 413))

    def test_bad_values(self):
        good = dict(seed=1, policy="reconcile", fault="none")
        for change in (dict(seed=1.5), dict(seed="1"), dict(seed=10 ** 9), dict(policy=[]), dict(policy="x"),
                       dict(policy="claude"), dict(policy="external"), dict(fault={}), dict(fault="x"),
                       dict(extra=1)):
            with self.subTest(change=change):
                self.assertEqual(self.request("POST", "/api/runs", {**good, **change})[0], 400)
        self.assertEqual(self.request("GET", "/api/runs")[1], [])

    def test_unknown_paths_and_run_ids(self):
        missing = "/api/runs/" + "0" * 32
        for method, path in (("GET", "/nope"), ("GET", "/../engine.py"), ("GET", missing),
                             ("GET", missing + "/replay"), ("GET", "/api/runs/xyz")):
            self.assertEqual(self.request(method, path)[0], 404, path)
        for suffix in ("", "/replay", "/compare-fault", "/interruptions"):
            self.assertEqual(self.request("POST", missing + suffix, {})[0], 404, suffix)

    def test_foreign_host_is_refused_for_reads_and_writes(self):
        # A rebound DNS name reaches loopback with its own Host header.
        for method, path in (("GET", "/api/runs"), ("GET", "/api/config"), ("GET", "/"), ("POST", "/api/runs")):
            with self.subTest(method=method, path=path):
                status = self.raw(method, path, None, {"Host": "evil.example", "Content-Type": "application/json"})[0]
                self.assertEqual(status, 403)

    def test_corrupted_stored_trace_is_an_error_response(self):
        run = self.request("POST", "/api/runs", dict(seed=1, policy="reconcile", fault="none"))[1]
        with patch("relaybench.store.Store.read", return_value={"version": 1}):
            path = "/api/runs/" + run["id"]
            self.assertFalse(self.request("POST", path + "/replay", {})[1]["verified"])
            self.assertEqual(self.request("POST", path + "/interruptions", {})[0], 400)

    def test_model_failure_is_502_and_saves_nothing(self):
        self.restart(model="m")
        with patch("relaybench.server.local_policy", return_value=lambda *_: (_ for _ in ()).throw(RuntimeError("down"))):
            status, body = self.request("POST", "/api/runs", dict(seed=1, policy="ollama", fault="none"))
        self.assertEqual((status, body), (502, {"error": "down"}))
        self.assertEqual(self.request("GET", "/api/runs")[1], [])

    def restart(self, model):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "db")
        self.http.shutdown()
        self.http.server_close()
        self.http = server(0, store, model)
        worker = threading.Thread(target=self.http.serve_forever)
        worker.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.http.shutdown)
