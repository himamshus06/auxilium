import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from backend.bootstrap_admin import allowlisted_emails
from backend.community import (
    AuthenticationError,
    AuthorizationError,
    load_trusted_community_reports,
    verify_admin_token,
    create_firebase_report,
    _admin_report,
    firestore_to_json,
    load_all_firebase_route_requests,
)


class FakeAuth:
    def __init__(self, claims):
        self.claims = claims

    def verify_id_token(self, token):
        if token == "bad":
            raise ValueError("invalid")
        return self.claims


class FakeDocument:
    id = "report-1"

    def __init__(self):
        self.saved = None

    def set(self, payload):
        self.saved = payload


class TimestampReportDocument:
    id = "report-with-timestamp"

    def to_dict(self):
        return {
            "status": "pending",
            "createdAt": datetime(2026, 12, 8, 10, 20, tzinfo=timezone.utc),
            "photos": [{"uploadedAt": datetime(2026, 12, 8, 10, 21, tzinfo=timezone.utc)}],
        }


class RouteRequestDocument:
    id = "route-request-1"

    def to_dict(self):
        return {
            "status": "pending",
            "createdBy": "user-1",
            "profile": "wheelchair",
            "details": "The mapped connection is missing.",
            "start": {"latitude": 12.9, "longitude": 74.81},
            "destination": {"latitude": 12.91, "longitude": 74.82},
        }


class RouteRequestCollection:
    def stream(self):
        return [RouteRequestDocument()]


class RouteRequestFirestore:
    def client(self):
        return self

    def collection(self, name):
        self.collection_name = name
        return RouteRequestCollection()


class FailingDocument(FakeDocument):
    def set(self, payload):
        raise RuntimeError("synthetic Firestore write failure")


class FakeCollection:
    def __init__(self):
        self.document_instance = FakeDocument()

    def document(self, report_id=None):
        if report_id:
            self.document_instance.id = report_id
        return self.document_instance


class FakeFirestore:
    SERVER_TIMESTAMP = object()

    def __init__(self):
        self.collection_instance = FakeCollection()

    def client(self):
        return self

    def collection(self, name):
        self.collection_name = name
        return self.collection_instance


class FakeModerationSnapshot:
    exists = True

    def to_dict(self):
        return {"status": "pending", "title": "Road work"}


class FakeModerationReference:
    def get(self, transaction=None):
        self.transaction = transaction
        return FakeModerationSnapshot()


class FakeModerationClient:
    def __init__(self):
        self.reference = FakeModerationReference()

    def collection(self, name):
        return self

    def document(self, report_id):
        self.report_id = report_id
        return self.reference

    def transaction(self):
        return self

    def update(self, reference, update):
        self.update_payload = update

    def delete(self, reference):
        self.deleted_reference = reference


class FakeTransactionalFirestore:
    SERVER_TIMESTAMP = "server-time"

    def __init__(self):
        self.client_instance = FakeModerationClient()

    def client(self):
        return self.client_instance

    def transactional(self, function):
        return function


class AdminTrustTests(unittest.TestCase):
    def test_admin_route_request_loader_returns_persisted_request(self):
        firestore = RouteRequestFirestore()
        with patch("backend.community.firebase_admin_config_status", return_value={"package_installed": True, "credentials_configured": True, "project_configured": True}), patch("backend.community._firebase_modules", return_value=(None, firestore, None)):
            requests, available, warning = load_all_firebase_route_requests()
        self.assertTrue(available)
        self.assertIsNone(warning)
        self.assertEqual(requests[0]["id"], "route-request-1")
        self.assertEqual(requests[0]["profile"], "wheelchair")
        self.assertEqual(requests[0]["start"]["latitude"], 12.9)

    def test_admin_report_serializes_nested_firestore_timestamps(self):
        report = _admin_report(TimestampReportDocument())
        self.assertEqual(report["createdAt"], "2026-12-08T10:20:00Z")
        self.assertEqual(report["photos"][0]["uploadedAt"], "2026-12-08T10:21:00Z")

    def test_missing_token_is_401_class(self):
        with self.assertRaises(AuthenticationError):
            verify_admin_token("")

    def test_authenticated_non_admin_is_403_class(self):
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "u", "admin": False}), None, None)):
            with self.assertRaises(AuthorizationError):
                verify_admin_token("user-token")

    def test_admin_claim_is_required_and_client_email_is_ignored(self):
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "admin-uid", "admin": True, "email": "not-an-allowlist-authority@example.com"}), None, None)):
            self.assertEqual(verify_admin_token("admin-token")["uid"], "admin-uid")

    def test_pending_and_rejected_never_enter_trusted_feed(self):
        reports = [
            {"id": "pending", "status": "pending", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
            {"id": "rejected", "status": "rejected", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
            {"id": "published", "status": "published", "type": "construction", "severity": "medium", "latitude": 12.9, "longitude": 74.81},
        ]
        trusted, source, warning = load_trusted_community_reports(None, firebase_loader=lambda: (reports, True, None))
        self.assertEqual(source, "firebase")
        self.assertIsNone(warning)
        self.assertEqual([item["id"] for item in trusted], ["published"])

    def test_allowlist_is_backend_environment_only(self):
        with patch.dict(os.environ, {"AUXILIUM_ADMIN_EMAILS": " First@Example.com,second@example.com,first@example.com "}, clear=False):
            self.assertEqual(allowlisted_emails(), ["first@example.com", "second@example.com"])

    def test_submission_forces_pending_and_verified_uid(self):
        firestore = FakeFirestore()
        auth = FakeAuth({"uid": "trusted-user"})
        with patch("backend.community._firebase_modules", return_value=(auth, firestore, None)):
            report = create_firebase_report("user-token", {
                "type": "construction", "title": "Road work", "details": "Temporary barrier",
                "severity": "medium", "latitude": 12.9, "longitude": 74.81,
                "status": "published", "createdBy": "forged-user", "expiresAt": "2030-01-01T00:00:00Z",
            })
        self.assertEqual(report["status"], "pending")
        self.assertEqual(report["createdBy"], "trusted-user")
        self.assertEqual(firestore.collection_instance.document_instance.saved["status"], "pending")
        self.assertNotIn("expiresAt", firestore.collection_instance.document_instance.saved)

    def test_invalid_location_is_rejected(self):
        firestore = FakeFirestore()
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "trusted-user"}), firestore, None)):
            with self.assertRaises(ValueError):
                create_firebase_report("user-token", {
                    "type": "construction", "title": "Outside", "details": "Not in study area",
                    "severity": "low", "latitude": 91, "longitude": 74.81,
                })

    def test_failed_firestore_write_does_not_return_a_report(self):
        firestore = FakeFirestore()
        firestore.collection_instance.document_instance = FailingDocument()
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "trusted-user"}), firestore, None)):
            with self.assertRaises(RuntimeError):
                create_firebase_report("user-token", {
                    "type": "construction", "title": "Road work", "details": "Temporary barrier",
                    "severity": "medium", "latitude": 12.9, "longitude": 74.81,
                })

    def test_moderation_uses_fresh_transaction_wrapper(self):
        from backend.community import moderate_firebase_report
        firestore = FakeTransactionalFirestore()
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "admin-uid", "admin": True}), firestore, None)):
            result = moderate_firebase_report("admin-token", "report-123456", "approve")
        self.assertEqual(result["status"], "approved")
        self.assertEqual(firestore.client_instance.update_payload["reviewedBy"], "admin-uid")
        self.assertEqual(firestore_to_json(result)["reviewedAt"], None)

    def test_resolve_requires_admin_and_records_resolution(self):
        from backend.community import resolve_firebase_report
        firestore = FakeTransactionalFirestore()
        firestore.client_instance.reference.get = lambda transaction=None: type("Snapshot", (), {"exists": True, "to_dict": lambda self: {"status": "approved", "title": "Road work"}})()
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "admin-uid", "admin": True}), firestore, None)):
            result = resolve_firebase_report("admin-token", "report-123456")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(firestore.client_instance.update_payload["resolvedBy"], "admin-uid")

    def test_delete_requires_admin_and_uses_transaction(self):
        from backend.community import delete_firebase_report
        firestore = FakeTransactionalFirestore()
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "admin-uid", "admin": True}), firestore, None)):
            result = delete_firebase_report("admin-token", "report-123456")
        self.assertEqual(result, {"id": "report-123456", "status": "deleted", "deletedBy": "admin-uid"})
        self.assertIs(firestore.client_instance.deleted_reference, firestore.client_instance.reference)

    def test_route_request_moderation_allows_and_discards(self):
        from backend.community import ReportAlreadyReviewedError, moderate_firebase_route_request

        firestore = FakeTransactionalFirestore()
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "admin-uid", "admin": True}), firestore, None)):
            approved = moderate_firebase_route_request("admin-token", "route-req-1", "approve")
        self.assertEqual(approved["status"], "approved")

        from types import SimpleNamespace
        firestore_discard = FakeTransactionalFirestore()
        doc_discard = firestore_discard.client_instance.collection("routeRequests").document("route-req-2")
        doc_discard.get = lambda transaction=None: SimpleNamespace(exists=True, to_dict=lambda: {"status": ""})
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "admin-uid", "admin": True}), firestore_discard, None)):
            discarded = moderate_firebase_route_request("admin-token", "route-req-2", "reject", "Duplicate request")
        self.assertEqual(discarded["status"], "rejected")
        self.assertEqual(firestore_discard.client_instance.update_payload["rejectionReason"], "Duplicate request")

        firestore_reviewed = FakeTransactionalFirestore()
        doc_reviewed = firestore_reviewed.client_instance.collection("routeRequests").document("route-req-3")
        doc_reviewed.get = lambda transaction=None: SimpleNamespace(exists=True, to_dict=lambda: {"status": "rejected"})
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "admin-uid", "admin": True}), firestore_reviewed, None)):
            with self.assertRaises(ReportAlreadyReviewedError):
                moderate_firebase_route_request("admin-token", "route-req-3", "approve")


if __name__ == "__main__":
    unittest.main()
