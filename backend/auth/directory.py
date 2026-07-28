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
# ============================================================

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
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
        if not self.manager_name and not self.manager_email:
            return {"has_manager": False, "manager_name": None, "manager_email": None}
        return {"has_manager": True, "manager_name": self.manager_name, "manager_email": self.manager_email}


class EmployeeDirectory:
    def __init__(self) -> None:
        self._by_email: Dict[str, DirectoryEntry] = {}
        self._lock = Lock()
        self._last_synced_at: Optional[float] = None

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
            )

        with self._lock:
            self._by_email = entries
            self._last_synced_at = time.time()

        console.print(f"[green][directory] Synced {len(entries)} employee record(s) from Zoho.[/green]")
        return len(entries)

    def lookup(self, email: str) -> Optional[DirectoryEntry]:
        with self._lock:
            return self._by_email.get(email.strip().lower())

    def all_entries(self) -> Dict[str, DirectoryEntry]:
        with self._lock:
            return dict(self._by_email)

    def is_synced(self) -> bool:
        with self._lock:
            return self._last_synced_at is not None


# Singleton, mirroring token_vault / admin_connection.
employee_directory = EmployeeDirectory()
