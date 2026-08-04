# ============================================================
# auth/directory.py - Cached employee directory (Phase 6)
#
# Internal-login sessions have no per-employee Zoho token, so there's
# nothing to run search_own_form_record() against per request. Instead,
# the full roster is pulled once (via the admin connection) and cached
# here - profile/reporting-manager lookups for internal-login users become
# a local dict read instead of a live Zoho call; only leave balance (which
# changes day to day) still hits Zoho live, using the cached erecno.
#
# Re-synced periodically (see api.py's lifespan) rather than only once at
# startup, so new hires / departures show up without a redeploy.
#
# Phase 8: also written through to Postgres (db.py) on every sync, and
# hydrated from there at startup - this is the lowest-stakes of the Phase 8
# migrations (a pure cache, fully re-derivable from Zoho on the next sync,
# not a security-sensitive credential), done mainly so a fresh restart
# shows the last-known directory immediately instead of an empty one for
# the minute or two until the next sync completes.
# ============================================================

import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
import db
from mcp_server.zoho_people_client import manager_fields, profile_fields, get_all_employee_records

from .admin_connection import admin_connection

console = Console()


@dataclass
class DirectoryEntry:
    erecno: str
    email: str
    employee_id: Optional[str]
    first_name: Optional[str]
    last_name: Optional[str]
    department: Optional[str]
    designation: Optional[str]
    employment_status: Optional[str]
    date_of_joining: Optional[str]
    location: Optional[str]
    manager_name: Optional[str]
    manager_email: Optional[str]
    date_of_birth: Optional[str] = None

    def profile(self) -> Dict[str, Optional[str]]:
        return {
            "employee_id": self.employee_id,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "email": self.email,
            "department": self.department,
            "designation": self.designation,
            "employment_status": self.employment_status,
            "date_of_joining": self.date_of_joining,
            "location": self.location,
        }

    def reporting_manager(self) -> Dict[str, object]:
        """Manager identity only, never a contact email - self.manager_email
        stays on this dataclass (every manager-scoping check elsewhere reads
        it directly), it's just not part of what this specific "who's my
        manager" answer hands back."""
        if not self.manager_name and not self.manager_email:
            return {"has_manager": False, "manager_name": None}
        return {"has_manager": True, "manager_name": self.manager_name}


class EmployeeDirectory:
    def __init__(self) -> None:
        self._by_email: Dict[str, DirectoryEntry] = {}
        self._lock = Lock()
        self._last_synced_at: Optional[float] = None

    async def hydrate(self) -> None:
        """Loads the last-synced directory from Postgres - called once from
        api.py's lifespan startup, before the first live sync completes."""
        rows = await db.fetch("SELECT email, json_blob, synced_at FROM employee_directory_cache")
        if not rows:
            return
        entries: Dict[str, DirectoryEntry] = {}
        for row in rows:
            entries[row["email"]] = DirectoryEntry(**json.loads(row["json_blob"]))
        with self._lock:
            self._by_email = entries
            self._last_synced_at = max((row["synced_at"] for row in rows), default=None)

    async def sync(self) -> int:
        """Pull the full roster from Zoho via the admin connection. Returns count synced."""
        access_token = await admin_connection.get_valid_access_token()
        records = await get_all_employee_records(access_token)

        entries: Dict[str, DirectoryEntry] = {}
        for record in records:
            profile = profile_fields(record)
            manager = manager_fields(record)
            email = (profile.get("email") or "").strip().lower()
            if not email:
                continue
            entries[email] = DirectoryEntry(
                erecno=record["_erecno"],
                email=email,
                employee_id=profile.get("employee_id"),
                first_name=profile.get("first_name"),
                last_name=profile.get("last_name"),
                department=profile.get("department"),
                designation=profile.get("designation"),
                employment_status=profile.get("employment_status"),
                date_of_joining=profile.get("date_of_joining"),
                location=profile.get("location"),
                manager_name=manager.get("manager_name"),
                manager_email=manager.get("manager_email"),
                date_of_birth=profile.get("date_of_birth"),
            )

        synced_at = time.time()
        with self._lock:
            self._by_email = entries
            self._last_synced_at = synced_at

        # Whole-cache overwrite, not incremental - simplest correct option
        # for a cache table this size (see module docstring on why this
        # migration is lower-stakes than token_vault/accounts). Not wrapped
        # in a transaction: a crash mid-write just leaves a slightly stale
        # cache until the next scheduled sync corrects it, never a
        # security-sensitive loss.
        await db.execute("DELETE FROM employee_directory_cache")
        for email, entry in entries.items():
            await db.execute(
                "INSERT INTO employee_directory_cache (email, json_blob, synced_at) VALUES ($1, $2, $3)",
                email,
                json.dumps(asdict(entry)),
                synced_at,
            )

        console.print(f"[green][directory] Synced {len(entries)} employee record(s) from Zoho.[/green]")
        return len(entries)

    def lookup(self, email: str) -> Optional[DirectoryEntry]:
        with self._lock:
            return self._by_email.get(email.strip().lower())

    def all_entries(self) -> Dict[str, DirectoryEntry]:
        with self._lock:
            return dict(self._by_email)

    def direct_reports(self, manager_email: str) -> list:
        """Every synced employee whose manager_email (Zoho's Reporting_To.MailID,
        see manager_fields() above) matches this email - the live, org-chart-
        derived alternative to the static ADMIN_EMAILS allowlist (auth/roles.py)
        for "who may act on this person's leave requests"."""
        manager_email = manager_email.strip().lower()
        with self._lock:
            return [e for e in self._by_email.values() if (e.manager_email or "").strip().lower() == manager_email]

    def is_manager(self, email: str) -> bool:
        return len(self.direct_reports(email)) > 0

    def is_synced(self) -> bool:
        with self._lock:
            return self._last_synced_at is not None


# Singleton, mirroring token_vault / admin_connection.
employee_directory = EmployeeDirectory()
