# ============================================================
# router/observability.py - One structured log line per routed request
#
# Never logs: question text, generated answers, MCP result values
# (leave balances, profile fields, manager names), or tokens - only the
# routing decision itself and how long each stage took. See the Phase 4/5
# ADD's logging rules.
# ============================================================

from typing import Optional

from rich.console import Console

console = Console()


def log_routing_decision(
    *,
    zuid: str,
    intent: str,
    destination: str,
    method: str,
    classify_ms: float,
    dispatch_ms: Optional[float] = None,
    status: str = "ok",
    error_type: Optional[str] = None,
) -> None:
    parts = [
        f"intent={intent}",
        f"destination={destination}",
        f"method={method}",
        f"classify_ms={classify_ms}",
    ]
    if dispatch_ms is not None:
        parts.append(f"dispatch_ms={dispatch_ms}")
    parts.append(f"status={status}")
    if error_type:
        parts.append(f"error_type={error_type}")
    parts.append(f"zuid={zuid}")

    color = "green" if status == "ok" else "yellow"
    console.print(f"[{color}][router] " + " ".join(parts) + f"[/{color}]")
