import http.client
import json
from threading import Thread

from app.access import Actor
from app.http_api import create_server
from tests.support import CatalogCase

VIEW_TOKEN = "fixture-viewer-is-local-only-001"
EDIT_TOKEN = "fixture-editor-is-local-only-002"
PUBLISH_TOKEN = "fixture-publisher-is-local-only-003"
EDITION = "north-street-bulletin"


def receipt(store_id, receipt_id, answer, version=1):
    return {"edition": EDITION, "version": version, "store_id": store_id,
            "receipt_id": receipt_id, "answer": answer}


class PlacementHttpTests(CatalogCase):
    def setUp(self):
        super().setUp()
        tokens = {VIEW_TOKEN: Actor("http-viewer", "viewer"),
                  EDIT_TOKEN: Actor("http-editor", "editor"),
                  PUBLISH_TOKEN: Actor("http-publisher", "publisher")}
        self.server = create_server(("127.0.0.1", 0), self.catalog, tokens)
        self.thread = Thread(target=self.server.serve_forever,
                             kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, verb, path, token=None, body=None, key=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if key is not None:
            headers["Idempotency-Key"] = key
        client = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            client.request(verb, path, json.dumps(body) if body is not None else None, headers)
            response = client.getresponse()
            return response.status, json.loads(response.read())
        finally:
            client.close()

    def test_summary_requires_auth_and_post_requires_key(self):
        status, _ = self.request("GET", f"/v1/placement/summary?edition={EDITION}&version=1")
        self.assertEqual(status, 401)
        status, body = self.request(
            "POST", "/v1/placement/receipts", VIEW_TOKEN, receipt("S-1", "R-1", "accept"))
        self.assertEqual(status, 400)
        self.assertIn("Idempotency-Key", body["message"])

    def test_receipt_conflict_and_summary_end_to_end(self):
        status, first = self.request(
            "POST", "/v1/placement/receipts", VIEW_TOKEN, receipt("S-1", "R-1", "accept"), "k1")
        self.assertEqual(status, 200)
        self.assertTrue(first["recorded"])
        # 同回执号换答复 -> 409。
        status, _ = self.request(
            "POST", "/v1/placement/receipts", VIEW_TOKEN,
            receipt("S-1", "R-1", "decline"), "k2")
        self.assertEqual(status, 409)
        # 另一柜台谢绝 -> 分歧店。
        status, _ = self.request(
            "POST", "/v1/placement/receipts", VIEW_TOKEN,
            receipt("S-1", "R-2", "decline"), "k3")
        self.assertEqual(status, 200)
        self.request("POST", "/v1/placement/receipts", VIEW_TOKEN,
                     receipt("S-2", "R-3", "decline"), "k4")

        status, summary = self.request(
            "GET", f"/v1/placement/summary?edition={EDITION}&version=1", VIEW_TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(summary["stores_total"], 2)
        self.assertEqual(summary["copies_to_prepare"], 1)
        self.assertEqual(summary["follow_up_store_count"], 1)
        self.assertEqual(summary["conflicted_stores"], ["S-1"])

        status, detail = self.request(
            "GET", f"/v1/placement/stores?edition={EDITION}&version=1&store_id=S-1", VIEW_TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(detail["state"], "conflicted")

    def test_versions_are_isolated_over_http(self):
        self.request("POST", "/v1/placement/receipts", VIEW_TOKEN,
                     receipt("S-1", "OLD-1", "decline", version=1), "o1")
        self.request("POST", "/v1/placement/receipts", VIEW_TOKEN,
                     receipt("S-1", "NEW-1", "accept", version=2), "n1")
        _, old = self.request(
            "GET", f"/v1/placement/summary?edition={EDITION}&version=1", VIEW_TOKEN)
        _, new = self.request(
            "GET", f"/v1/placement/summary?edition={EDITION}&version=2", VIEW_TOKEN)
        self.assertEqual(old["trial_stores"], 0)
        self.assertEqual(new["trial_stores"], 1)
        self.assertEqual(new["follow_up_store_count"], 0)

    def test_invalid_query_param_rejected(self):
        status, _ = self.request(
            "GET", f"/v1/placement/summary?edition={EDITION}&version=0", VIEW_TOKEN)
        self.assertEqual(status, 400)
