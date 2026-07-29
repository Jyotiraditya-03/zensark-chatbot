# ============================================================
# router/observability.py - One structured log line per agent turn
#
# Never logs: question text, generated answers, or tool result values
# (leave balances, profile fields, manager names) - only which tools were
# called (safe metadata, same as the old "intent"/"destination" strings
# were) and how long the turn took. See the Phase 4/5 ADD's logging rules,
# which this still follows even though the routing model underneath
# changed (Phase 10: real agent tool-calling replaced the rule-based
# classifier this file originally logged for).
# ============================================================

from typing import List, Optional

from rich.console import Console

console = Console()


def log_agent_turn(
    *,
    zuid: str,
    tools_called: List[str],
    iterations: int,
    total_ms: float,
    tool_call_retries: int = 0,
    status: str = "ok",
    error_type: Optional[str] = None,
) -> None:
    parts = [
        f"tools={','.join(tools_called) if tools_called else 'none'}",
        f"iterations={iterations}",
        f"total_ms={total_ms}",
        f"status={status}",
    ]
    if tool_call_retries:
        # Non-zero means Groq's model malformed its own tool-call tag at
        # least once and a retry recovered it (see chat_orchestrator.py's
        # _ainvoke_with_tool_call_retry) - worth surfacing distinctly from
        # a plain "ok" since it's a real (if self-healed) reliability blip.
        parts.append(f"tool_call_retries={tool_call_retries}")
    if error_type:
        parts.append(f"error_type={error_type}")
    parts.append(f"zuid={zuid}")

    color = "green" if status == "ok" else "yellow"
    console.print(f"[{color}][agent] " + " ".join(parts) + f"[/{color}]")
