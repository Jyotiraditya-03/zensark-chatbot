# ============================================================
# hr/notifications.py - Computed-on-read notification feed
#
# No push, no background scheduler (see the approved plan's scoping
# decision #3 - no APScheduler/Celery exists anywhere in this codebase,
# and standing one up just for this isn't worth the complexity). Every
# notification is recomputed fresh on each GET /hr/notifications call from
# data this app already has cached or a call away:
#   - leave request status changes (diffed against a small in-memory
#     "last seen status" cache, keyed by (zuid, record_id))
#   - upcoming holidays (next 14 days)
#   - upcoming birthdays/work-anniversaries (next 7 days), scanning the
#     already-synced employee directory - no extra Zoho call
#   - (admin only) how many leave requests are awaiting approval
#
# "Acknowledging" a notification adds its id to a per-user seen-set, and the
# leave-status "last seen" cache is now backed by Postgres (db.py, Phase 8)
# so a restart doesn't re-fire every in-flight status change as "new" -
# reads stay against the in-memory cache (hydrated at startup); writes go
# through db.execute() same as every other Phase 8 migration.
# ============================================================

import hashlib
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).parent.parent))
import db
from auth.directory import employee_directory

from mcp_server import zoho_people_client as zp

_ack_lock = Lock()
_acked_ids: Dict[str, set] = {}                    # zuid -> set of acked notification ids
_last_seen_status: Dict[str, Dict[str, str]] = {}  # zuid -> {record_id: status}


async def hydrate() -> None:
    """Loads acked-notification ids and last-seen leave-request statuses
    from Postgres - called once from api.py's lifespan startup."""
    ack_rows = await db.fetch("SELECT zuid, notification_id FROM notification_acks")
    state_rows = await db.fetch("SELECT zuid, record_id, status FROM notification_state")
    with _ack_lock:
        for row in ack_rows:
            _acked_ids.setdefault(row["zuid"], set()).add(row["notification_id"])
        for row in state_rows:
            _last_seen_status.setdefault(row["zuid"], {})[row["record_id"]] = row["status"]


@dataclass
class Notification:
    id: str
    category: str   # "leave_status" | "holiday" | "birthday" | "anniversary" | "pending_approvals"
    message: str
    severity: str = "info"  # "info" | "success" | "warning"


def _notif_id(zuid: str, category: str, key: str) -> str:
    return hashlib.sha256(f"{zuid}:{category}:{key}".encode()).hexdigest()[:16]


def _is_acked(zuid: str, notif_id: str) -> bool:
    with _ack_lock:
        return notif_id in _acked_ids.get(zuid, set())


async def ack(zuid: str, notif_id: str) -> None:
    with _ack_lock:
        _acked_ids.setdefault(zuid, set()).add(notif_id)
    await db.execute(
        "INSERT INTO notification_acks (zuid, notification_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
        zuid, notif_id,
    )


def _try_parse_date(value: Optional[str]):
    if not value:
        return None
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _next_occurrence(original: date, today: date) -> date:
    """Next anniversary of `original`'s month/day on/after `today`."""
    try:
        candidate = original.replace(year=today.year)
    except ValueError:
        candidate = original.replace(year=today.year, day=28)  # Feb 29 safety
    if candidate < today:
        try:
            candidate = candidate.replace(year=today.year + 1)
        except ValueError:
            candidate = candidate.replace(year=today.year + 1, day=28)
    return candidate


async def _leave_status_notifications(zuid: str, access_token: str, erecno: str) -> List[Notification]:
    try:
        requests = await zp.get_own_leave_requests(access_token, erecno)
    except zp.ZohoPeopleError:
        return []

    with _ack_lock:
        seen = _last_seen_status.setdefault(zuid, {})

    notifications: List[Notification] = []
    changed: List[tuple] = []  # (record_id, status) pairs that actually need persisting
    for r in requests:
        record_id = str(r.get("record_id") or "")
        status = str(r.get("status") or "")
        if not record_id or not status:
            continue
        prior = seen.get(record_id)
        if prior is not None and prior != status:
            notif_id = _notif_id(zuid, "leave_status", f"{record_id}:{status}")
            if not _is_acked(zuid, notif_id):
                notifications.append(Notification(
                    id=notif_id,
                    category="leave_status",
                    message=(
                        f"Your {r.get('leave_type') or 'leave'} request "
                        f"({r.get('from_date')} to {r.get('to_date')}) is now {status}."
                    ),
                    severity="success" if status.lower() == "approved" else "warning",
                ))
        if prior != status:
            seen[record_id] = status
            changed.append((record_id, status))

    for record_id, status in changed:
        await db.execute(
            "INSERT INTO notification_state (zuid, record_id, status) VALUES ($1, $2, $3) "
            "ON CONFLICT (zuid, record_id) DO UPDATE SET status = EXCLUDED.status",
            zuid, record_id, status,
        )
    return notifications


def _upcoming_holiday_notifications(zuid: str, holidays: List[Dict[str, Any]]) -> List[Notification]:
    today = date.today()
    horizon = today + timedelta(days=14)
    notifications: List[Notification] = []
    for h in holidays:
        # "Date"/"Name" are the confirmed real v2 holidays API's field names
        # (see zoho_people_client.get_holidays) - the other variants are
        # kept as defensive fallbacks from before that was confirmed.
        raw_date = h.get("Date") or h.get("date") or h.get("Holidaydate") or h.get("HolidayDate")
        parsed = _try_parse_date(raw_date)
        if parsed is None or not (today <= parsed <= horizon):
            continue
        name = h.get("Name") or h.get("name") or h.get("Holidayname") or h.get("HolidayName") or "Holiday"
        notif_id = _notif_id(zuid, "holiday", f"{name}:{parsed.isoformat()}")
        if _is_acked(zuid, notif_id):
            continue
        days_until = (parsed - today).days
        when = "today" if days_until == 0 else f"in {days_until} day(s)"
        notifications.append(Notification(
            id=notif_id, category="holiday",
            message=f"{name} is {when} ({parsed.isoformat()}).",
        ))
    return notifications


def _upcoming_people_dates(zuid: str) -> List[Notification]:
    """Birthdays and work anniversaries in the next 7 days, from the
    already-synced employee directory - no extra Zoho call needed."""
    today = date.today()
    notifications: List[Notification] = []
    for entry in employee_directory.all_entries().values():
        name = f"{entry.first_name or ''} {entry.last_name or ''}".strip() or entry.email
        for label, raw_date, category in (
            ("birthday", entry.date_of_birth, "birthday"),
            ("work anniversary", entry.date_of_joining, "anniversary"),
        ):
            parsed = _try_parse_date(raw_date)
            if parsed is None:
                continue
            next_occurrence = _next_occurrence(parsed, today)
            days_until = (next_occurrence - today).days
            if days_until > 7:
                continue
            notif_id = _notif_id(zuid, category, f"{entry.email}:{next_occurrence.isoformat()}")
            if _is_acked(zuid, notif_id):
                continue
            when = "today" if days_until == 0 else f"in {days_until} day(s)"
            notifications.append(Notification(
                id=notif_id, category=category,
                message=f"{name}'s {label} is {when}.",
            ))
    return notifications


async def get_notifications(
    zuid: str,
    access_token: str,
    erecno: str,
    holidays: List[Dict[str, Any]],
    is_admin: bool = False,
    pending_count: int = 0,
) -> List[Notification]:
    """Assembles the full feed. `holidays`/`pending_count` are passed in
    (fetched once by the caller) rather than re-fetched here, since the
    router already needs them for their own endpoints."""
    notifications: List[Notification] = []
    notifications.extend(await _leave_status_notifications(zuid, access_token, erecno))
    notifications.extend(_upcoming_holiday_notifications(zuid, holidays))
    notifications.extend(_upcoming_people_dates(zuid))

    if is_admin and pending_count > 0:
        notif_id = _notif_id(zuid, "pending_approvals", date.today().isoformat())
        if not _is_acked(zuid, notif_id):
            notifications.append(Notification(
                id=notif_id, category="pending_approvals",
                message=f"You have {pending_count} leave request(s) awaiting approval.",
                severity="warning",
            ))

    return notifications
