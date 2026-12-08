import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from backend.community import (
    _firebase_modules,
    firebase_admin_config_status,
    firestore_to_json,
    load_firebase_admin_reports,
    load_trusted_community_reports,
)


class CommunityTrustTests(unittest.TestCase):
    def test_firestore_serializer_handles_nested_timestamps(self):
        value = {
            "createdAt": datetime(2026, 12, 8, 10, 20, tzinfo=timezone.utc),
            "nested": [date(2026, 12, 8), {"updatedAt": datetime(2026, 12, 8, 10, 20)}],
        }
        self.assertEqual(firestore_to_json(value), {
            "createdAt": "2026-12-08T10:20:00Z",
            "nested": ["2026-12-08", {"updatedAt": "2026-12-08T10:20:00Z"}],
        })

    def test_firestore_serializer_rejects_unsupported_values(self):
        with self.assertRaises(TypeError):
            firestore_to_json(object())

    def test_firebase_source_controls_status(self):
        def trusted_loader():
            return [
                {"id": "verified", "status": "verified", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
                {"id": "pending", "status": "pending", "type": "blocked", "severity": "high", "latitude": 12.9, "longitude": 74.81},
            ], True, None

        with tempfile.TemporaryDirectory() as directory:
            reports, source, warning = load_trusted_community_reports(Path(directory) / "missing.json", firebase_loader=trusted_loader)
        self.assertEqual(source, "firebase")
        self.assertIsNone(warning)
        self.assertEqual([report["id"] for report in reports], ["verified"])

    def test_local_fixture_is_explicit_fallback_and_validated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "community_reports.json"
            path.write_text(json.dumps({"reports": [
                {"id": "valid", "status": "published", "type": "construction", "severity": "medium", "latitude": 12.9, "longitude": 74.81},
                {"id": "forged", "status": "verified", "type": "blocked", "severity": "high", "latitude": 999, "longitude": 999},
                {"id": "duplicate", "status": "published", "type": "construction", "severity": "medium", "latitude": 12.9, "longitude": 74.81},
                {"id": "duplicate", "status": "published", "type": "construction", "severity": "medium", "latitude": 12.9, "longitude": 74.81},
            ]}), encoding="utf-8")
            reports, source, warning = load_trusted_community_reports(path, firebase_loader=lambda: ([], False, "no credentials"))
        self.assertEqual(source, "local_fixture")
        self.assertIsNone(warning)
        self.assertEqual({report["id"] for report in reports}, {"valid", "duplicate"})

    def test_missing_credentials_and_missing_fixture_are_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            reports, source, warning = load_trusted_community_reports(Path(directory) / "missing.json", firebase_loader=lambda: ([], False, "no credentials"))
        self.assertEqual(reports, [])
        self.assertEqual(source, "unavailable")
        self.assertTrue(warning)


class FirebaseAdminInitTests(unittest.TestCase):
    _ENV_KEYS = (
        "GOOGLE_APPLICATION_CREDENTIALS",
        "FIREBASE_ADMIN_PROJECT_ID",
        "GOOGLE_CLOUD_PROJECT",
        "GCLOUD_PROJECT",
        "FIREBASE_SERVICE_ACCOUNT_JSON",
        "FIREBASE_ADMIN_CLIENT_EMAIL",
        "FIREBASE_ADMIN_PRIVATE_KEY",
        "APPDATA",
        "CLOUDSDK_CONFIG",
    )

    def _clean_env(self, **overrides):
        cleaned = {key: "" for key in self._ENV_KEYS}
        cleaned.update(overrides)
        return mock.patch.dict(os.environ, cleaned, clear=False)

    def test_missing_credentials_reports_clear_error(self):
        with tempfile.TemporaryDirectory() as tmpdir, self._clean_env(CLOUDSDK_CONFIG=tmpdir):
            status = firebase_admin_config_status()
            reports, configured, error = load_firebase_admin_reports()
        self.assertFalse(status["credentials_configured"])
        self.assertEqual(reports, [])
        self.assertFalse(configured)
        self.assertIn("Firebase Admin credentials are not configured", error)

    def test_missing_credential_file_reports_clear_error(self):
        with self._clean_env(
            GOOGLE_APPLICATION_CREDENTIALS="/nonexistent/service-account.json",
            FIREBASE_ADMIN_PROJECT_ID="auxilium-d1311",
        ):
            reports, configured, error = load_firebase_admin_reports()
        self.assertEqual(reports, [])
        self.assertFalse(configured)
        self.assertIn("not found", error)

    def test_invalid_inline_json_reports_clear_error(self):
        with self._clean_env(FIREBASE_SERVICE_ACCOUNT_JSON="{not-json"):
            status = firebase_admin_config_status()
            reports, configured, error = load_firebase_admin_reports()
        self.assertFalse(status["inline_credentials_configured"])
        self.assertEqual(reports, [])
        self.assertFalse(configured)
        self.assertIn("not valid JSON", error)

    def test_split_env_vars_configure_inline_credentials(self):
        with self._clean_env(
            FIREBASE_ADMIN_PROJECT_ID="auxilium-d1311",
            FIREBASE_ADMIN_CLIENT_EMAIL="bot@auxilium-d1311.iam.gserviceaccount.com",
            FIREBASE_ADMIN_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\\nABC\\n-----END PRIVATE KEY-----\\n",
        ):
            status = firebase_admin_config_status()
        self.assertTrue(status["inline_credentials_configured"])
        self.assertTrue(status["credentials_configured"])
        self.assertIsNone(status["inline_credentials_error"])

    def test_project_mismatch_is_rejected(self):
        with self._clean_env(
            FIREBASE_ADMIN_PROJECT_ID="wrong-project",
            FIREBASE_SERVICE_ACCOUNT_JSON=json.dumps({
                "type": "service_account",
                "project_id": "wrong-project",
                "client_email": "bot@wrong-project.iam.gserviceaccount.com",
                "private_key": "-----BEGIN PRIVATE KEY-----\nABC\n-----END PRIVATE KEY-----\n",
            }),
        ):
            reports, configured, error = load_firebase_admin_reports()
        self.assertEqual(reports, [])
        self.assertFalse(configured)
        self.assertIn("does not match auxilium-d1311", error)

    def test_repeated_calls_reuse_existing_firebase_app(self):
        fake_app = object()
        with mock.patch("firebase_admin.get_app", return_value=fake_app) as get_app_mock, mock.patch(
            "firebase_admin.initialize_app"
        ) as init_app_mock:
            _, _, app1 = _firebase_modules()
            _, _, app2 = _firebase_modules()
        self.assertIs(app1, fake_app)
        self.assertIs(app2, fake_app)
        self.assertEqual(get_app_mock.call_count, 2)
        init_app_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
