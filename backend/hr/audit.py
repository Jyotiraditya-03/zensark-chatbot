# ============================================================
# hr/audit.py - Admin action audit trail (Phase 8)
#
# Records who did what to which leave request/policy, and when - a real
# accountability trail for HR/admin decisions, whether taken from the
# dashboard's buttons (hr/router.py) or via chat's admin approve/reject
# action (router/intent_classifier.py's ADMIN_APPROVE_LEAVE/
# ADMIN_REJECT_LEAVE intents, mcp_server/tools.py's handlers). Deliberately
# wired only into actions that change state (approve/reject/policy edits) -
# not every read endpoint.
# ============================================================

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).parent.parent))
import db


@dataclass
class AuditEntry:
    id: int
    actor_email: str
    action: str
    target: Optional[str]
    detail: Dict[str, Any]
    created_at: str


async def record(
    actor_email: str,
    action: str,
    target: Optional[str] = None,
    detail: Optional[Dict[str, Any]] = None,
) -> None:
    await db.execute(
        "INSERT INTO audit_log (actor_email, action, target, detail) VALUES ($1, $2, $3, $4)",
        actor_email,
        action,
        target,
        json.dumps(detail or {}),
    )


async def list_recent(limit: int = 100) -> List[AuditEntry]:
    rows = await db.fetch(
        "SELECT id, actor_email, action, target, detail, created_at FROM audit_log "
        "ORDER BY created_at DESC LIMIT $1",
        limit,
    )
    return [
        AuditEntry(
            id=row["id"],
            actor_email=row["actor_email"],
            action=row["action"],
            target=row["target"],
            detail=json.loads(row["detail"]) if row["detail"] else {},
            created_at=row["created_at"].isoformat(),
        )
        for row in rows
    ]
