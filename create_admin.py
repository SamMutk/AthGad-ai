import os
import sys

# Ensure the project root is importable
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from core.db_helper import get_db_engine  # noqa: E402
from sqlalchemy import text  # noqa: E402


DEFAULT_ADMIN_EMAIL = "mutukungina22@gmail.com"


def promote_to_admin(email: str) -> bool:
    """Enable admin access for the configured administrator account."""
    email = (email or "").strip().lower()
    configured_admin = (
        os.environ.get("ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL).strip().lower()
    )
    if not email or "@" not in email:
        print("[ERROR] Please provide a valid email address.")
        return False
    if email != configured_admin:
        print(f"[ERROR] Only the configured administrator ({configured_admin}) can be promoted.")
        return False

    engine = get_db_engine()
    try:
        with engine.begin() as conn:
            existing = conn.execute(
                text("SELECT user_code FROM users WHERE lower(email) = :email"),
                {"email": email},
            ).fetchone()

            if not existing:
                print(f"[ERROR] No AthGad AI account found for: {email}")
                print("   Tip: register the user first, then run this script again.")
                return False

            # This trusted operator command provisions both requirements used by
            # login: the database role and configured-admin email verification.
            conn.execute(
                text("""
                    UPDATE users
                    SET role = 'admin', admin_email_verified = TRUE
                    WHERE lower(email) = :email
                """),
                {"email": email},
            )
        print(f"[OK] {email} is enabled as the configured administrator.")
        print("   Sign out, then sign in again to open the Admin Workspace.")
        return True
    except Exception as e:
        print(f"[ERROR] Could not promote user: {e}")
        return False


if __name__ == "__main__":
    # Prefer an explicit CLI address; otherwise provision ADMIN_EMAIL (or the
    # project's documented default) from config/.env or the process environment.
    email = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL
    )
    success = promote_to_admin(email)
    sys.exit(0 if success else 1)
