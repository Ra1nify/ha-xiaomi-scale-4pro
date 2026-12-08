"""Unit tests for persistent weigh-in history, trend engine, and logcat."""

import importlib.util
import pathlib
import sys
import types

PKG_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "xiaomi_scale_4pro"
)
if "xiaomi_scale_4pro" not in sys.modules:
    pkg = types.ModuleType("xiaomi_scale_4pro")
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules["xiaomi_scale_4pro"] = pkg


def _load(name: str):
    full = f"xiaomi_scale_4pro.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PKG_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


hist = _load("history")
MemberHistoryManager = hist.MemberHistoryManager
WeighInSnapshot = hist.WeighInSnapshot


def test_trends_and_dedup_merge():
    mgr = MemberHistoryManager()
    day = 86400
    t0 = 1796000000

    tr1, new1 = mgr.record("m1", WeighInSnapshot(t0, 86.0, body_fat=25.5, impedance_low=460.0))
    assert new1 is True
    assert tr1.weight_change is None
    assert tr1.weight_7d_avg == 86.0

    # Within 15s dedup window: should merge richer GATT precision instead of duplicating
    tr1b, new1b = mgr.record("m1", WeighInSnapshot(t0 + 5, 86.05, body_fat=25.4, impedance_low=459.0))
    assert new1b is False
    assert tr1b.total_records == 1

    # 3 days later
    tr2, new2 = mgr.record("m1", WeighInSnapshot(t0 + 3 * day, 85.55, body_fat=24.9, impedance_low=456.8))
    assert new2 is True
    assert tr2.weight_change == -0.5
    assert tr2.body_fat_change == -0.5
    assert tr2.weight_7d_avg == 85.8
    assert tr2.weight_30d_change == -0.5


def test_logcat_persistence_and_manual_reassignment():
    mgr = MemberHistoryManager()
    e1 = mgr.append_logcat(
        timestamp=1796650000,
        weight=63.2,
        assigned_to="guest",
        assigned_name="Guest",
        method="guest_threshold_exceeded",
        ambiguous=True,
        impedance_low=575.0,
    )
    assert e1.log_id == 1
    assert mgr.get_log_entry().log_id == 1

    updated = mgr.update_log_assignment(e1.log_id, "alice", "Alice", body_fat=23.4)
    assert updated is not None
    assert updated.assigned_to == "alice"
    assert updated.assigned_name == "Alice"
    assert updated.method == "manual_assign"
    assert updated.ambiguous is False

    # Round-trip serialization
    restored = MemberHistoryManager(
        initial_data=mgr.to_dict(), initial_logcat=mgr.logcat_to_list()
    )
    assert len(restored.logcat) == 1
    assert restored.logcat[0].assigned_name == "Alice"
    assert restored.logcat[0].body_fat == 23.4


def test_query_history_and_merge_overwrite():
    mgr = MemberHistoryManager()
    t0 = 1796000000
    snaps = [
        WeighInSnapshot(t0, 80.0, body_fat=22.0),
        WeighInSnapshot(t0 + 100, 79.5, body_fat=21.8),
        WeighInSnapshot(t0 + 200, 79.0, body_fat=21.5),
    ]
    trends, added = mgr.merge_snapshots("m1", snaps, overwrite=False)
    assert added == 3
    assert trends.total_records == 3

    latest = mgr.query_history("m1", index=0)
    assert len(latest) == 1
    assert latest[0]["weight"] == 79.0

    ranged = mgr.query_history("m1", start_time=t0 + 50, end_time=t0 + 150)
    assert len(ranged) == 1
    assert ranged[0]["weight"] == 79.5

    # Overwrite replaces with new list
    trends2, added2 = mgr.merge_snapshots(
        "m1", [WeighInSnapshot(t0 + 500, 78.2)], overwrite=True
    )
    assert added2 == 1
    assert trends2.total_records == 1
    assert mgr.query_history("m1")[0]["weight"] == 78.2
