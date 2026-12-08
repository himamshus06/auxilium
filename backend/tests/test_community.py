import json
import tempfile
import unittest
from pathlib import Path

from datetime import date, datetime, timezone

from backend.community import firestore_to_json, load_trusted_community_reports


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


if __name__ == "__main__":
    unittest.main()
