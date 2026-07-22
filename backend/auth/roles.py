# ============================================================
# auth/roles.py - Backend-owned role resolution
#
# Per ADD §4: role membership is a backend-owned allowlist, never
# inferred from Zoho profile/department fields. Today that allowlist
# is a config env var; swapping it for a real admin console/table
# later doesn't change any caller of resolve_role().
# ============================================================

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
from config import ADMIN_EMAILS

ROLE_ADMIN = "admin"
ROLE_EMPLOYEE = "employee"


def resolve_role(email: str) -> str:
    return ROLE_ADMIN if email.strip().lower() in ADMIN_EMAILS else ROLE_EMPLOYEE
