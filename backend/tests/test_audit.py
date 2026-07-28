import json

from hr import audit as audit_module


async def test_record_writes_actor_action_target_and_detail(monkeypatch):
    captured = {}

    async def fake_execute(query, *args):
        captured["query"] = query
        captured["args"] = args
        return "INSERT 0 1"

    monkeypatch.setattr(audit_module.db, "execute", fake_execute)

    await audit_module.record("admin@zensark.com", "approve_leave", target="r1", detail={"via": "chat"})

    assert "INSERT INTO audit_log" in captured["query"]
    assert captured["args"][0] == "admin@zensark.com"
    assert captured["args"][1] == "approve_leave"
    assert captured["args"][2] == "r1"
    assert json.loads(captured["args"][3]) == {"via": "chat"}


async def test_record_defaults_detail_to_empty_object(monkeypatch):
    captured = {}

    async def fake_execute(query, *args):
        captured["args"] = args

    monkeypatch.setattr(audit_module.db, "execute", fake_execute)

    await audit_module.record("admin@zensark.com", "delete_leave_policy", target="Sick Leave")

    assert json.loads(captured["args"][3]) == {}


async def test_list_recent_parses_rows_into_audit_entries(monkeypatch):
    async def fake_fetch(query, limit):
        assert limit == 100
        return [{
            "id": 1,
            "actor_email": "admin@zensark.com",
            "action": "approve_leave",
            "target": "r1",
            "detail": json.dumps({"via": "dashboard"}),
            "created_at": _FakeTimestamp(),
        }]

    monkeypatch.setattr(audit_module.db, "fetch", fake_fetch)

    entries = await audit_module.list_recent()

    assert len(entries) == 1
    assert entries[0].actor_email == "admin@zensark.com"
    assert entries[0].detail == {"via": "dashboard"}
    assert entries[0].created_at == "2026-07-28T00:00:00"


async def test_list_recent_handles_no_detail_gracefully(monkeypatch):
    async def fake_fetch(query, limit):
        return [{
            "id": 2, "actor_email": "admin@zensark.com", "action": "delete_leave_policy",
            "target": "Sick Leave", "detail": None, "created_at": _FakeTimestamp(),
        }]

    monkeypatch.setattr(audit_module.db, "fetch", fake_fetch)

    entries = await audit_module.list_recent()

    assert entries[0].detail == {}


class _FakeTimestamp:
    """Stands in for the datetime asyncpg would return for a TIMESTAMPTZ column."""

    def isoformat(self) -> str:
        return "2026-07-28T00:00:00"
