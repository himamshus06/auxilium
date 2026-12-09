import json
import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

from backend import server


class AdminLifecycleEndpointTests(unittest.TestCase):
    def setUp(self):
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, headers=None, body=None):
        connection = HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        payload = response.read()
        connection.close()
        return response.status, json.loads(payload or b"{}")

    def test_resolve_dispatches_empty_body_to_lifecycle_service(self):
        with patch.object(server.Handler, "_bearer_token", return_value="admin-token"), \
                patch("backend.server.resolve_firebase_report", return_value={"id": "r1", "status": "resolved"}) as resolve:
            status, payload = self.request(
                "POST",
                "/api/admin/community-reports/r1/resolve",
                {"Authorization": "Bearer admin-token"},
            )

        self.assertEqual(status, 200)
        self.assertEqual(payload["report"]["status"], "resolved")
        resolve.assert_called_once_with("admin-token", "r1")

    def test_delete_dispatches_to_lifecycle_service(self):
        with patch.object(server.Handler, "_bearer_token", return_value="admin-token"), \
                patch("backend.server.delete_firebase_report", return_value={"id": "r1", "status": "deleted"}) as delete:
            status, payload = self.request(
                "DELETE",
                "/api/admin/community-reports/r1",
                {"Authorization": "Bearer admin-token"},
            )

        self.assertEqual(status, 200)
        self.assertEqual(payload["report"]["status"], "deleted")
        delete.assert_called_once_with("admin-token", "r1")

    def test_both_operations_require_authentication(self):
        resolve_status, _ = self.request("POST", "/api/admin/community-reports/r1/resolve")
        delete_status, _ = self.request("DELETE", "/api/admin/community-reports/r1")
        self.assertEqual(resolve_status, 401)
        self.assertEqual(delete_status, 401)


if __name__ == "__main__":
    unittest.main()
