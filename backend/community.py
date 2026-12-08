"""Trusted community-condition loading for backend routing.

Browser-submitted reports are never used as a moderation authority. Production
reports must come from Firebase Admin/Firestore; local development may use the
explicit JSON fixture.
"""

from __future__ import annotations

import json
import os
import re
import uuid
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .routing import load_community_reports, normalize_community_reports

try:
    from dotenv import load_dotenv
    _ROOT = Path(__file__).resolve().parents[1]
    load_dotenv(_ROOT / ".env")
    load_dotenv(_ROOT / "backend" / ".env")
except ModuleNotFoundError:
    # PowerShell/container environment variables remain supported when the
    # optional convenience dependency is not installed.
    pass

REPORT_TYPES = {"construction", "blocked", "surface_hazard", "missing_accessibility", "other"}
REPORT_SEVERITIES = {"low", "medium", "high"}
MANGALORE_BBOX = {"west": 74.78, "south": 12.80, "east": 75.05, "north": 13.00}
PHOTO_MAX_COUNT = 5
PHOTO_MAX_BYTES = 5 * 1024 * 1024
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
PHOTO_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
ORIGINAL_PHOTO_NAME = re.compile(r"^[A-Za-z0-9._ -]{1,120}$")
LOGGER = logging.getLogger("auxilium.community")


def _diagnostic(message, *args):
    if os.getenv("AUXILIUM_DIAGNOSTICS", "0") == "1":
        LOGGER.warning(message, *args)


class AuthenticationError(PermissionError):
    """The caller did not present a verifiable Firebase ID token."""


class AuthorizationError(PermissionError):
    """The caller is authenticated but lacks the required trusted claim."""


class ReportNotFoundError(LookupError):
    pass


class ReportAlreadyReviewedError(RuntimeError):
    pass


def _adc_credentials_path() -> Path:
    """Return the platform-appropriate gcloud ADC file path."""
    appdata = os.getenv("APPDATA", "").strip()
    if appdata:
        return Path(appdata) / "gcloud" / "application_default_credentials.json"
    config_dir = os.getenv("CLOUDSDK_CONFIG", "").strip()
    if config_dir:
        return Path(config_dir).expanduser() / "application_default_credentials.json"
    return Path.home() / ".config" / "gcloud" / "application_default_credentials.json"


def _configured_project_id() -> str | None:
    return (
        os.getenv("FIREBASE_ADMIN_PROJECT_ID")
        or os.getenv("GOOGLE_CLOUD_PROJECT")
        or os.getenv("GCLOUD_PROJECT")
        or None
    )


def _inline_service_account_info() -> tuple[dict | None, str | None]:
    """Parse inline service account credentials from env vars if provided.

    Supports FIREBASE_SERVICE_ACCOUNT_JSON (raw JSON) or the split
    FIREBASE_ADMIN_CLIENT_EMAIL + FIREBASE_ADMIN_PRIVATE_KEY pair for serverless
    deployments such as Vercel.
    """
    raw_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw_json:
        try:
            info = json.loads(raw_json)
        except json.JSONDecodeError:
            return None, "FIREBASE_SERVICE_ACCOUNT_JSON is not valid JSON."
        if not isinstance(info, dict) or not info.get("private_key") or not info.get("client_email"):
            return None, "FIREBASE_SERVICE_ACCOUNT_JSON is missing required service account fields."
        info = dict(info)
        info["private_key"] = str(info["private_key"]).replace("\\n", "\n")
        return info, None

    client_email = os.getenv("FIREBASE_ADMIN_CLIENT_EMAIL", "").strip()
    private_key = os.getenv("FIREBASE_ADMIN_PRIVATE_KEY", "").strip()
    if client_email or private_key:
        if not (client_email and private_key):
            return None, "Both FIREBASE_ADMIN_CLIENT_EMAIL and FIREBASE_ADMIN_PRIVATE_KEY must be set together."
        project_id = _configured_project_id()
        if not project_id:
            return None, "FIREBASE_ADMIN_PROJECT_ID must be set with FIREBASE_ADMIN_CLIENT_EMAIL and FIREBASE_ADMIN_PRIVATE_KEY."
        return {
            "type": "service_account",
            "project_id": project_id,
            "client_email": client_email,
            "private_key": private_key.replace("\\n", "\n"),
            "token_uri": "https://oauth2.googleapis.com/token",
        }, None

    return None, None


def firebase_admin_config_status():
    """Return non-secret information about whether Admin loading is configured."""
    adc_path = _adc_credentials_path()
    credential_value = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    credential_path = Path(credential_value).expanduser() if credential_value else None
    inline_info, inline_error = _inline_service_account_info()
    project_id = _configured_project_id() or (inline_info.get("project_id") if inline_info else None)
    file_exists = bool(credential_path and credential_path.is_file())
    inline_configured = bool(inline_info and not inline_error)
    return {
        "package_installed": __import__("importlib.util").util.find_spec("firebase_admin") is not None,
        "credentials_configured": file_exists or inline_configured or adc_path.is_file(),
        "credential_file_exists": file_exists,
        "inline_credentials_configured": inline_configured,
        "inline_credentials_error": inline_error,
        "project_configured": bool(project_id),
        "project_matches_expected": project_id in {None, "auxilium-d1311"},
    }


def load_firebase_admin_reports():
    """Return reports from server-side Firestore when Admin credentials exist.

    The optional dependency is intentionally imported lazily so local routing
    and tests work without Firebase credentials or network access.
    """
    config = firebase_admin_config_status()
    credentials_value = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    credentials_path = Path(credentials_value).expanduser() if credentials_value else None
    credentials_configured = config["credentials_configured"]
    project_id = _configured_project_id()
    if config["inline_credentials_error"]:
        return [], False, config["inline_credentials_error"]
    if credentials_value and not credentials_path.is_file():
        return [], False, "Firebase Admin credential file was not found at the configured backend path."
    if not config["project_matches_expected"]:
        return [], False, "Firebase Admin project configuration does not match auxilium-d1311."
    if not credentials_configured and not project_id:
        return [], False, "Firebase Admin credentials are not configured. Set GOOGLE_APPLICATION_CREDENTIALS and FIREBASE_ADMIN_PROJECT_ID, FIREBASE_SERVICE_ACCOUNT_JSON, or configure an explicit ADC project."
    try:
        _, firestore, _ = _firebase_modules()
        reports = []
        for document in firestore.client().collection("communityReports").stream():
            reports.append({"id": document.id, **document.to_dict()})
        return reports, True, None
    except ModuleNotFoundError:
        return [], False, "Firebase Admin SDK is not installed in the active Python environment."
    except ValueError as exc:
        return [], False, str(exc)
    except Exception:
        # Do not expose credential or connection details to route clients.
        return [], True, "Trusted Firebase community data is unavailable."


def _firebase_modules():
    import firebase_admin
    from firebase_admin import auth, credentials, firestore

    try:
        app = firebase_admin.get_app()
    except ValueError:
        project_id = _configured_project_id()
        storage_bucket = os.getenv("FIREBASE_STORAGE_BUCKET")
        inline_info, inline_error = _inline_service_account_info()
        if inline_error:
            raise ValueError(inline_error)
        credential_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        if inline_info is not None:
            credential = credentials.Certificate(inline_info)
        elif credential_path:
            if not Path(credential_path).expanduser().is_file():
                raise ValueError("Firebase Admin credential file was not found at the configured backend path.")
            credential = credentials.Certificate(str(Path(credential_path).expanduser()))
        else:
            credential = None
        credential_project = getattr(credential, "project_id", None)
        if credential_project and project_id and credential_project != project_id:
            raise ValueError("Firebase Admin credential project does not match the configured project.")
        effective_project = project_id or credential_project
        options = {key: value for key, value in {"projectId": effective_project, "storageBucket": storage_bucket}.items() if value}
        app = firebase_admin.initialize_app(credential=credential, options=options or None)
    return auth, firestore, app


def _storage_bucket():
    from firebase_admin import storage
    return storage.bucket()


def verify_firebase_token(id_token: str):
    """Verify a bearer token without trusting any client-supplied identity."""
    if not id_token:
        raise AuthenticationError("Authentication is required.")
    try:
        auth, _, _ = _firebase_modules()
        return auth.verify_id_token(id_token)
    except AuthenticationError:
        raise
    except Exception as error:
        raise AuthenticationError("Firebase authentication could not be verified.") from error


def verify_admin_token(id_token: str):
    """Require the server-verified Firebase ``admin: true`` custom claim."""
    decoded = verify_firebase_token(id_token)
    if decoded.get("admin") is not True:
        raise AuthorizationError("Administrator authorization is required.")
    return decoded


def create_firebase_report(id_token: str, report: dict):
    """Verify a Firebase user token and create a pending report server-side."""
    decoded = verify_firebase_token(id_token)
    _, firestore, _ = _firebase_modules()

    report_type = str(report.get("type") or "").strip().lower()
    severity = str(report.get("severity") or "").strip().lower()
    title = str(report.get("title") or "").strip()
    details = str(report.get("details") or "").strip()
    try:
        latitude = float(report.get("latitude"))
        longitude = float(report.get("longitude"))
    except (TypeError, ValueError) as error:
        raise ValueError("Report coordinates must be numeric.") from error
    if report_type not in REPORT_TYPES:
        raise ValueError("Report type is invalid.")
    if severity not in REPORT_SEVERITIES:
        raise ValueError("Report severity is invalid.")
    if not title or len(title) > 120 or not details or len(details) > 2000:
        raise ValueError("Report title and details are required and must be within the allowed length.")
    if not (MANGALORE_BBOX["south"] <= latitude <= MANGALORE_BBOX["north"] and MANGALORE_BBOX["west"] <= longitude <= MANGALORE_BBOX["east"]):
        raise ValueError("Report location must be inside the Mangalore study area.")

    report_id = str(report.get("reportId") or uuid.uuid4()).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", report_id):
        raise ValueError("Report ID is invalid.")
    raw_photos = report.get("photos") or []
    if not isinstance(raw_photos, list) or len(raw_photos) > PHOTO_MAX_COUNT:
        raise ValueError(f"A report can contain at most {PHOTO_MAX_COUNT} photos.")
    photos = []
    if raw_photos:
        try:
            bucket = _storage_bucket()
        except Exception as error:
            raise ValueError("Firebase Storage is not configured for photo evidence.") from error
        seen_paths = set()
        for item in raw_photos:
            if not isinstance(item, dict):
                raise ValueError("Photo metadata is invalid.")
            storage_path = str(item.get("storagePath") or "")
            original_name = str(item.get("originalName") or "").strip()
            content_type = str(item.get("contentType") or "").lower()
            try:
                size_bytes = int(item.get("sizeBytes"))
            except (TypeError, ValueError) as error:
                raise ValueError("Photo size is invalid.") from error
            expected_prefix = f"communityReports/{decoded['uid']}/{report_id}/"
            filename = storage_path[len(expected_prefix):] if storage_path.startswith(expected_prefix) else ""
            if not filename or not PHOTO_NAME.fullmatch(filename) or storage_path in seen_paths:
                raise ValueError("Photo storage path is invalid.")
            if content_type not in PHOTO_TYPES or not ORIGINAL_PHOTO_NAME.fullmatch(original_name) or not 1 <= size_bytes <= PHOTO_MAX_BYTES:
                raise ValueError("Photo metadata is invalid.")
            try:
                blob = bucket.blob(storage_path)
                blob.reload()
                actual_size = int(blob.size or 0)
                actual_type = str(blob.content_type or "").lower()
            except Exception as error:
                raise ValueError("Uploaded photo could not be verified.") from error
            if actual_size != size_bytes or actual_type not in PHOTO_TYPES or actual_type != content_type:
                raise ValueError("Uploaded photo metadata does not match the stored object.")
            seen_paths.add(storage_path)
            photos.append({
                "storagePath": storage_path,
                "originalName": original_name,
                "contentType": content_type,
                "sizeBytes": size_bytes,
                "uploadedAt": datetime.now(timezone.utc).isoformat(),
            })

    expires_at = report.get("expiresAt")
    if expires_at:
        try:
            expires_at = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError as error:
            raise ValueError("Report expiry must be a valid ISO timestamp.") from error
    document = firestore.client().collection("communityReports").document(report_id)
    payload = {
        "type": report_type,
        "title": title,
        "details": details,
        "severity": severity,
        "latitude": latitude,
        "longitude": longitude,
        "status": "pending",
        "createdBy": decoded["uid"],
        "createdAt": firestore.SERVER_TIMESTAMP,
        "expiresAt": expires_at,
        "photos": photos,
        "reviewedBy": None,
        "reviewedAt": None,
    }
    document.set(payload)
    return {"id": document.id, "type": report_type, "title": title, "details": details, "severity": severity, "latitude": latitude, "longitude": longitude, "status": "pending", "createdBy": decoded["uid"], "photos": photos}


def firestore_to_json(value):
    """Convert Firestore values into deliberately JSON-compatible values.

    This is the single response-boundary serializer for Firestore-backed API
    payloads.  Unsupported values raise instead of being silently stringified,
    so a schema regression cannot masquerade as a successful API response.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        else:
            value = value.astimezone(timezone.utc)
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): firestore_to_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [firestore_to_json(item) for item in value]
    # Firestore Timestamp-like values from older SDKs expose to_datetime().
    to_datetime = getattr(value, "to_datetime", None)
    if callable(to_datetime):
        return firestore_to_json(to_datetime())
    # DocumentReference values are safe to expose only as their document path.
    if value.__class__.__name__.endswith("Reference") and hasattr(value, "path"):
        return str(value.path)
    # A snapshot may appear in a nested value in test or adapter code.
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return firestore_to_json(to_dict())
    raise TypeError(f"Unsupported Firestore response value: {type(value).__name__}")


# Backward-compatible private name for existing callers/tests.
_json_safe = firestore_to_json


def _admin_report(document, bucket=None):
    data = document.to_dict() or {}
    photo_items = []
    raw_photos = data.get("photos") or []
    if not isinstance(raw_photos, list):
        raw_photos = []
        data["photoDataWarning"] = "Photo metadata is malformed and was omitted."
    for photo in raw_photos:
        item = dict(photo) if isinstance(photo, dict) else {"error": "Photo metadata is invalid."}
        if bucket and item.get("storagePath"):
            try:
                item["url"] = bucket.blob(item["storagePath"]).generate_signed_url(version="v4", expiration=timedelta(minutes=10), method="GET")
            except Exception:
                item["error"] = "Photo is currently unavailable."
        elif item.get("storagePath"):
            item["error"] = "Photo access is not configured."
        photo_items.append(item)
    data["photos"] = photo_items
    return {"id": document.id, **{key: _json_safe(value) for key, value in data.items()}}


def load_all_firebase_reports():
    """Load all reports for the protected administrator dashboard."""
    status = firebase_admin_config_status()
    if not status["package_installed"]:
        return [], False, "Firebase Admin SDK is not installed in the active Python environment."
    if not status["credentials_configured"] and not status["project_configured"]:
        return [], False, "Firebase Admin credentials are not configured."
    try:
        _, firestore, _ = _firebase_modules()
        bucket = None
        try:
            bucket = _storage_bucket()
        except Exception:
            pass
        reports = []
        malformed_count = 0
        for document in firestore.client().collection("communityReports").stream():
            try:
                reports.append(_admin_report(document, bucket))
            except Exception:
                malformed_count += 1
        warning = f"{malformed_count} report could not be fully loaded." if malformed_count else None
        return reports, True, warning
    except Exception:
        return [], False, "Trusted Firebase community data is unavailable."


def _admin_route_request(document):
    data = document.to_dict() or {}
    return {"id": document.id, **{key: firestore_to_json(value) for key, value in data.items()}}


def load_all_firebase_route_requests():
    """Load route requests for the protected administrator dashboard."""
    status = firebase_admin_config_status()
    if not status["package_installed"]:
        return [], False, "Firebase Admin SDK is not installed in the active Python environment."
    if not status["credentials_configured"] and not status["project_configured"]:
        return [], False, "Firebase Admin credentials are not configured."
    try:
        _, firestore, _ = _firebase_modules()
        requests = []
        malformed_count = 0
        for document in firestore.client().collection("routeRequests").stream():
            try:
                requests.append(_admin_route_request(document))
            except Exception:
                malformed_count += 1
        warning = f"{malformed_count} route request could not be fully loaded." if malformed_count else None
        _diagnostic(
            "routeRequests admin read: project=%s collection=routeRequests documents=%d pending=%d returned=%d warning=%s",
            os.getenv("FIREBASE_ADMIN_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCLOUD_PROJECT") or "adc-project",
            len(requests) + malformed_count,
            sum(1 for item in requests if str(item.get("status") or "").lower() == "pending"),
            len(requests),
            bool(warning),
        )
        return requests, True, warning
    except Exception as error:
        _diagnostic("routeRequests admin read failed: project=%s error_type=%s", os.getenv("FIREBASE_ADMIN_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCLOUD_PROJECT") or "adc-project", type(error).__name__)
        return [], False, "Trusted Firebase route-request data is unavailable."


def _moderate_firebase_document(
    id_token: str,
    collection_name: str,
    document_id: str,
    decision: str,
    approved_status: str,
    not_found_message: str,
    reviewed_message: str,
    rejection_reason: str = "",
    allow_missing_pending: bool = False,
):
    """Atomically approve or reject a pending Firestore document using a fresh transaction."""
    decoded = verify_admin_token(id_token)
    decision = str(decision or "").strip().lower()
    if decision not in {"approve", "reject"}:
        raise ValueError("Moderation decision must be approve or reject.")
    rejection_reason = str(rejection_reason or "").strip()
    if len(rejection_reason) > 500:
        raise ValueError("Rejection reason is too long.")
    if not document_id or len(document_id) > 200:
        raise ValueError("Document ID is invalid.")
    _, firestore, _ = _firebase_modules()
    client = firestore.client()
    reference = client.collection(collection_name).document(document_id)

    @firestore.transactional
    def apply_moderation(transaction):
        snapshot = reference.get(transaction=transaction)
        if not snapshot.exists:
            raise ReportNotFoundError(not_found_message)
        current = snapshot.to_dict() or {}
        current_status = str(current.get("status") or "").strip().lower()
        is_pending = current_status == "pending" or (allow_missing_pending and current_status == "")
        if not is_pending:
            raise ReportAlreadyReviewedError(reviewed_message)
        update = {
            "status": approved_status if decision == "approve" else "rejected",
            "reviewedBy": decoded["uid"],
            "reviewedAt": firestore.SERVER_TIMESTAMP,
            "updatedAt": firestore.SERVER_TIMESTAMP,
            "rejectionReason": rejection_reason if decision == "reject" else None,
        }
        transaction.update(reference, update)
        return current, update

    current, update = apply_moderation(client.transaction())
    # Read after the transaction so server timestamps are resolved by
    # Firestore before the response is serialized.  The fallback keeps the
    # local test adapter useful when it has no post-commit snapshot behavior.
    try:
        persisted = reference.get().to_dict() or {}
    except Exception:
        persisted = {}
    result = {"id": document_id, **current, **persisted, "status": update["status"], "reviewedBy": decoded["uid"]}
    if "reviewedAt" not in result:
        result["reviewedAt"] = None
    return result


def moderate_firebase_report(id_token: str, report_id: str, decision: str, rejection_reason: str = ""):
    """Atomically approve or reject a pending community report."""
    return _moderate_firebase_document(
        id_token,
        "communityReports",
        report_id,
        decision,
        "published",
        "Community report was not found.",
        "This community report has already been reviewed.",
        rejection_reason,
    )


def moderate_firebase_route_request(id_token: str, request_id: str, decision: str, rejection_reason: str = ""):
    """Atomically approve or discard a pending route request."""
    return _moderate_firebase_document(
        id_token,
        "routeRequests",
        request_id,
        decision,
        "approved",
        "Route request was not found.",
        "This route request has already been reviewed.",
        rejection_reason,
        allow_missing_pending=True,
    )


def load_trusted_community_reports(local_path: Path, now=None, firebase_loader=load_firebase_admin_reports):
    """Load trusted reports and return ``(reports, source, warning)``.

    ``local_fixture`` is for local development only. Request-body reports are
    deliberately not accepted here because clients can forge their status.
    """
    firebase_reports, firebase_configured, firebase_warning = firebase_loader()
    if firebase_configured:
        reports = normalize_community_reports(firebase_reports, now=now)
        return reports, "firebase" if not firebase_warning else "unavailable", firebase_warning

    if local_path.exists():
        reports = normalize_community_reports(load_community_reports(local_path), now=now)
        return reports, "local_fixture", None
    return [], "unavailable", firebase_warning or "Trusted community condition data is unavailable."

