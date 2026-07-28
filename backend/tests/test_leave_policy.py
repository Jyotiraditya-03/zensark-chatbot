from datetime import date

import pytest

from hr import leave_policy as leave_policy_module
from hr.leave_policy import (
    LeavePolicyEntry,
    LeavePolicyError,
    LeavePolicyStore,
    compute_next_accrual,
)


def _entry(**overrides) -> LeavePolicyEntry:
    defaults = dict(leave_type="Earned Leave", annual_entitlement=12.0, accrual_frequency="monthly", accrual_anchor_day=1)
    defaults.update(overrides)
    return LeavePolicyEntry(**defaults)


def _mock_db(monkeypatch, fetch_rows=None):
    """upsert()/delete() now write through to Postgres (Phase 8) - faked
    here, same convention as every other Phase 8-migrated store's tests."""
    async def fake_execute(query, *args):
        return "OK"

    async def fake_fetch(query):
        return fetch_rows or []

    monkeypatch.setattr(leave_policy_module.db, "execute", fake_execute)
    monkeypatch.setattr(leave_policy_module.db, "fetch", fake_fetch)


def test_monthly_accrual_lands_on_anchor_day_next_month_when_today_is_past_it():
    entry = _entry(accrual_anchor_day=1)
    result = compute_next_accrual(entry, today=date(2026, 7, 15))
    assert result["next_accrual_date"] == "2026-08-01"
    assert result["days_until"] == 17
    assert result["accrual_amount"] == 1.0  # 12 / 12 accruals per year


def test_monthly_accrual_is_today_when_today_is_the_anchor_day():
    entry = _entry(accrual_anchor_day=15)
    result = compute_next_accrual(entry, today=date(2026, 7, 15))
    assert result["next_accrual_date"] == "2026-07-15"
    assert result["days_until"] == 0


def test_quarterly_accrual_only_lands_on_quarter_months():
    entry = _entry(annual_entitlement=12.0, accrual_frequency="quarterly", accrual_anchor_day=1)
    result = compute_next_accrual(entry, today=date(2026, 7, 15))
    # Next quarter month after July is October, not August.
    assert result["next_accrual_date"] == "2026-10-01"
    assert result["accrual_amount"] == 3.0  # 12 / 4 accruals per year


def test_yearly_accrual_lands_in_january_next_year_if_already_passed():
    entry = _entry(annual_entitlement=15.0, accrual_frequency="yearly", accrual_anchor_day=1)
    result = compute_next_accrual(entry, today=date(2026, 7, 15))
    assert result["next_accrual_date"] == "2027-01-01"
    assert result["accrual_amount"] == 15.0


async def test_upsert_updates_the_in_memory_cache_immediately(monkeypatch):
    _mock_db(monkeypatch)
    store = LeavePolicyStore()

    await store.upsert(_entry(leave_type="Sick Leave", annual_entitlement=6.0))

    entries = store.get_all()
    assert "sick leave" in entries
    assert entries["sick leave"].annual_entitlement == 6.0


async def test_upsert_writes_through_to_the_database(monkeypatch):
    captured = {}

    async def fake_execute(query, *args):
        captured["query"] = query
        captured["args"] = args

    monkeypatch.setattr(leave_policy_module.db, "execute", fake_execute)
    store = LeavePolicyStore()

    await store.upsert(_entry(leave_type="Sick Leave", annual_entitlement=6.0))

    assert "INSERT INTO leave_policy" in captured["query"]
    assert captured["args"][0] == "Sick Leave"
    assert captured["args"][1] == 6.0


async def test_hydrate_loads_entries_from_the_database(monkeypatch):
    _mock_db(monkeypatch, fetch_rows=[
        {"leave_type": "Earned Leave", "annual_entitlement": 12.0, "accrual_frequency": "monthly", "accrual_anchor_day": 1},
    ])
    store = LeavePolicyStore()

    await store.hydrate()

    entries = store.get_all()
    assert "earned leave" in entries
    assert entries["earned leave"].annual_entitlement == 12.0


async def test_store_upsert_is_case_insensitive_by_leave_type(monkeypatch):
    _mock_db(monkeypatch)
    store = LeavePolicyStore()

    await store.upsert(_entry(leave_type="Earned Leave"))
    await store.upsert(_entry(leave_type="EARNED LEAVE", annual_entitlement=18.0))

    entries = store.get_all()
    assert len(entries) == 1
    assert entries["earned leave"].annual_entitlement == 18.0
    assert store.get("earned Leave").annual_entitlement == 18.0


async def test_store_delete_removes_entry(monkeypatch):
    _mock_db(monkeypatch)
    store = LeavePolicyStore()
    await store.upsert(_entry(leave_type="Casual Leave"))
    assert store.get("Casual Leave") is not None

    await store.delete("Casual Leave")
    assert store.get("Casual Leave") is None


async def test_upsert_rejects_invalid_accrual_frequency(monkeypatch):
    _mock_db(monkeypatch)
    store = LeavePolicyStore()
    with pytest.raises(LeavePolicyError):
        await store.upsert(_entry(accrual_frequency="fortnightly"))


async def test_upsert_rejects_out_of_range_anchor_day(monkeypatch):
    _mock_db(monkeypatch)
    store = LeavePolicyStore()
    with pytest.raises(LeavePolicyError):
        await store.upsert(_entry(accrual_anchor_day=30))


async def test_invalid_upsert_never_reaches_the_database(monkeypatch):
    calls = {"count": 0}

    async def fake_execute(query, *args):
        calls["count"] += 1

    monkeypatch.setattr(leave_policy_module.db, "execute", fake_execute)
    store = LeavePolicyStore()
    with pytest.raises(LeavePolicyError):
        await store.upsert(_entry(accrual_anchor_day=30))
    assert calls["count"] == 0
