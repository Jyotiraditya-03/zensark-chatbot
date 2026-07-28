# ============================================================
# hr/leave_policy.py - Admin-configured leave accrual/entitlement policy
#
# Phase 8: backed by Postgres (db.py) instead of a local JSON file - the
# JSON-file approach from Phase 7 didn't survive Render's ephemeral disk
# across a redeploy, defeating the entire point of persisting it. Reads
# stay synchronous, served from the in-memory cache (hydrated from the DB
# once at startup); upsert()/delete() are async and write through.
#
# This is what answers "how many sick leaves do I get" (annual_entitlement -
# Zoho's own balance report only returns current balance/booked, not the
# entitlement) and "how long until my next EL" (computed from
# accrual_frequency/accrual_anchor_day here, joined against Zoho's live
# balance by leave-type name in mcp_server/tools.py).
# ============================================================

import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

sys.path.append(str(Path(__file__).parent.parent))
import db

_ACCRUALS_PER_YEAR = {"monthly": 12, "quarterly": 4, "yearly": 1}
_ANCHOR_MONTHS = {
    "monthly": list(range(1, 13)),
    "quarterly": [1, 4, 7, 10],
    "yearly": [1],
}


class LeavePolicyError(Exception):
    pass


@dataclass
class LeavePolicyEntry:
    leave_type: str            # matched against Zoho's leave-type name (case-insensitive)
    annual_entitlement: float  # e.g. 15.0
    accrual_frequency: str = "monthly"   # "monthly" | "quarterly" | "yearly"
    accrual_anchor_day: int = 1          # 1-28, kept safe for February


class LeavePolicyStore:
    """In-memory cache backed by Postgres - hydrated once at startup, saved on every write."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._entries: Dict[str, LeavePolicyEntry] = {}

    async def hydrate(self) -> None:
        """Loads every configured policy from Postgres - called once from
        api.py's lifespan startup."""
        rows = await db.fetch(
            "SELECT leave_type, annual_entitlement, accrual_frequency, accrual_anchor_day FROM leave_policy"
        )
        with self._lock:
            for row in rows:
                self._entries[row["leave_type"].strip().lower()] = LeavePolicyEntry(
                    leave_type=row["leave_type"],
                    annual_entitlement=row["annual_entitlement"],
                    accrual_frequency=row["accrual_frequency"],
                    accrual_anchor_day=row["accrual_anchor_day"],
                )

    def get_all(self) -> Dict[str, LeavePolicyEntry]:
        with self._lock:
            return dict(self._entries)

    def get(self, leave_type: str) -> Optional[LeavePolicyEntry]:
        with self._lock:
            return self._entries.get(leave_type.strip().lower())

    async def upsert(self, entry: LeavePolicyEntry) -> None:
        _validate(entry)
        with self._lock:
            self._entries[entry.leave_type.strip().lower()] = entry
        await db.execute(
            """
            INSERT INTO leave_policy (leave_type, annual_entitlement, accrual_frequency, accrual_anchor_day)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (leave_type) DO UPDATE SET
                annual_entitlement = EXCLUDED.annual_entitlement,
                accrual_frequency = EXCLUDED.accrual_frequency,
                accrual_anchor_day = EXCLUDED.accrual_anchor_day
            """,
            entry.leave_type,
            entry.annual_entitlement,
            entry.accrual_frequency,
            entry.accrual_anchor_day,
        )

    async def delete(self, leave_type: str) -> None:
        with self._lock:
            self._entries.pop(leave_type.strip().lower(), None)
        await db.execute("DELETE FROM leave_policy WHERE leave_type = $1", leave_type)


def _validate(entry: LeavePolicyEntry) -> None:
    if entry.accrual_frequency not in _ACCRUALS_PER_YEAR:
        raise LeavePolicyError(
            f"Unknown accrual_frequency '{entry.accrual_frequency}' - must be one of {sorted(_ACCRUALS_PER_YEAR)}."
        )
    if not (1 <= entry.accrual_anchor_day <= 28):
        raise LeavePolicyError("accrual_anchor_day must be between 1 and 28 (kept safe for February).")
    if entry.annual_entitlement < 0:
        raise LeavePolicyError("annual_entitlement cannot be negative.")


def compute_next_accrual(entry: LeavePolicyEntry, today: Optional[date] = None) -> dict:
    """
    Next accrual date/amount for a policy entry, anchored to
    accrual_anchor_day within each accrual-frequency's anchor months.
    Looks at this year and next so it always finds a future date
    regardless of where `today` falls in the cycle.
    """
    today = today or date.today()
    accruals_per_year = _ACCRUALS_PER_YEAR[entry.accrual_frequency]
    accrual_amount = round(entry.annual_entitlement / accruals_per_year, 2)
    anchor_months = _ANCHOR_MONTHS[entry.accrual_frequency]

    candidates = [
        date(today.year + year_offset, month, entry.accrual_anchor_day)
        for year_offset in (0, 1)
        for month in anchor_months
    ]
    next_date = min(d for d in candidates if d >= today)

    return {
        "next_accrual_date": next_date.isoformat(),
        "days_until": (next_date - today).days,
        "accrual_amount": accrual_amount,
    }


# Singleton, mirroring the rest of the codebase's store pattern
# (token_vault, admin_connection, employee_directory).
leave_policy_store = LeavePolicyStore()
