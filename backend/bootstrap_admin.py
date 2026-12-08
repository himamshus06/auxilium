"""One-time Firebase Admin claim bootstrap for AUXILIUM.

The administrator email allowlist is read only from the backend environment
variable ``AUXILIUM_ADMIN_EMAILS``. It must never be placed in frontend
configuration or Firestore. Run with ``--apply`` only after verifying the
Firebase project and credentials in the shell.

Examples (PowerShell):
  $env:AUXILIUM_ADMIN_EMAILS = "admin-one@example.com,admin-two@example.com"
  python -m backend.bootstrap_admin --dry-run
  python -m backend.bootstrap_admin --apply

To revoke a claim, remove the account from the environment allowlist and run
``python -m backend.bootstrap_admin --revoke <email> --apply``. The command
only accepts emails currently present in the backend allowlist.
"""

from __future__ import annotations

import argparse
import os


def allowlisted_emails() -> list[str]:
    raw = os.getenv("AUXILIUM_ADMIN_EMAILS", "")
    return sorted({item.strip().lower() for item in raw.split(",") if item.strip()})


def run(apply_changes: bool, revoke: str | None = None) -> int:
    emails = allowlisted_emails()
    if not emails:
        raise SystemExit("AUXILIUM_ADMIN_EMAILS is not configured in this backend process.")
    targets = [revoke.strip().lower()] if revoke else emails
    if revoke and targets[0] not in emails:
        raise SystemExit("Refusing to revoke an email that is not in the backend allowlist.")

    import firebase_admin
    from firebase_admin import auth

    try:
        firebase_admin.get_app()
    except ValueError:
        firebase_admin.initialize_app()

    changed = 0
    for email in targets:
        user = auth.get_user_by_email(email)
        claims = dict(user.custom_claims or {})
        claims["admin"] = False if revoke else True
        if not apply_changes:
            continue
        auth.set_custom_user_claims(user.uid, claims)
        changed += 1
    mode = "would update" if not apply_changes else "updated"
    print(f"Admin bootstrap {mode} {len(targets)} account(s); claims changed: {changed}.")
    if not apply_changes:
        print("Dry run only. Re-run with --apply to write Firebase custom claims.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Bootstrap or revoke AUXILIUM Firebase admin claims.")
    parser.add_argument("--apply", action="store_true", help="write custom claims; default is dry run")
    parser.add_argument("--dry-run", action="store_true", help="explicitly perform no writes")
    parser.add_argument("--revoke", help="revoke admin for one email from the backend allowlist")
    args = parser.parse_args()
    return run(args.apply and not args.dry_run, args.revoke)


if __name__ == "__main__":
    raise SystemExit(main())
