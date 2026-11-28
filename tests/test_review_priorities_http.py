import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from clip_pipeline.library import LibraryStore
from clip_pipeline.library_server import create_server


class ReviewPrioritiesHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = LibraryStore(Path(self.temp.name) / "library.sqlite3")
        self.plan = {"id": 1, "title": "Initial insight review order", "entries": [
            {"rank": 1, "reel_id": 59, "version_id": 61, "rationale": "Trade interdependence"}
        ]}
        self.context = {"plan_id": 1, "reel_id": 59, "rank": 1, "next_reel_id": 90}
        self.priorities = SimpleNamespace(
            list_plans=Mock(return_value=[self.plan]),
            get_plan=Mock(side_effect=lambda identifier: self.plan if identifier == 1 else None),
            get_reel_plan_context=Mock(side_effect=lambda plan, reel: self.context
                                      if (plan, reel) == (1, 59) else None),
        )
        self.server = create_server(self.store, port=0, priorities=self.priorities)
        self.server.instagram._credentials = Mock(side_effect=AssertionError("Offline page read contacted credentials"))
        self.server.instagram.store.review_reel = Mock(side_effect=AssertionError("Reading a priority plan changed approval"))
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.port = self.server.server_port

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, *, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        options = {"Content-Type": "application/json"} if body is not None else {}
        options.update(headers or {})
        connection.request(method, path, body=json.dumps(body) if body is not None else None,
                           headers=options)
        response = connection.getresponse()
        status, response_headers, data = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return status, response_headers, data

    def test_plan_list_detail_and_navigation_are_offline_reads(self):
        status, headers, body = self.request("GET", "/api/review-priorities/plans?account_id=123")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(body)["plans"][0]["id"], 1)
        self.priorities.list_plans.assert_called_once_with(account_id="123")
        self.assertEqual(json.loads(self.request("GET", "/api/review-priorities/plans/1")[2]), self.plan)
        self.assertEqual(json.loads(self.request("GET", "/api/review-priorities/plans/1/reels/59")[2]), self.context)
        self.server.instagram._credentials.assert_not_called()
        self.server.instagram.store.review_reel.assert_not_called()

    def test_unknown_records_and_unsupported_mutations_do_not_create_plans(self):
        for path in ("/api/review-priorities/plans/999", "/api/review-priorities/plans/1/reels/999",
                     "/api/review-priorities/plans/not-a-number"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 404)
        self.assertEqual(self.request("POST", "/api/review-priorities/plans", body={})[0], 404)
        self.assertEqual(self.request("PATCH", "/api/review-priorities/plans/1", body={})[0], 404)
        self.server.instagram.store.review_reel.assert_not_called()

    def test_priority_routes_keep_the_existing_loopback_guard(self):
        self.assertEqual(self.request("GET", "/api/review-priorities/plans",
                                      headers={"Host": "foreign.example"})[0], 403)
        self.priorities.list_plans.assert_not_called()

    def test_only_fixed_frontend_module_is_served(self):
        status, headers, body = self.request("GET", "/review-priorities.js")
        self.assertEqual(status, 200)
        self.assertIn("text/javascript", headers["Content-Type"])
        self.assertIn(b"export", body)
        self.assertEqual(self.request("GET", "/review-priorities.js/../../private")[0], 404)


if __name__ == "__main__":
    unittest.main()
