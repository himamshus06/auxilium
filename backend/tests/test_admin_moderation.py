import os
import unittest
from unittest.mock import patch

from backend.bootstrap_admin import allowlisted_emails
from backend.community import (
    AuthenticationError,
    AuthorizationError,
    load_trusted_community_reports,
    verify_admin_token,
    create_firebase_report,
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


class AdminTrustTests(unittest.TestCase):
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
                "status": "published", "createdBy": "forged-user",
            })
        self.assertEqual(report["status"], "pending")
        self.assertEqual(report["createdBy"], "trusted-user")
        self.assertEqual(firestore.collection_instance.document_instance.saved["status"], "pending")

    def test_invalid_location_is_rejected(self):
        firestore = FakeFirestore()
        with patch("backend.community._firebase_modules", return_value=(FakeAuth({"uid": "trusted-user"}), firestore, None)):
            with self.assertRaises(ValueError):
                create_firebase_report("user-token", {
                    "type": "construction", "title": "Outside", "details": "Not in study area",
                    "severity": "low", "latitude": 91, "longitude": 74.81,
                })


if __name__ == "__main__":
    unittest.main()
