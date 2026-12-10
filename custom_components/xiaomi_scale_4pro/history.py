"""Persistent rolling weigh-in history, trend engine, and global weigh-in logcat."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Any

MAX_RECORDS_PER_MEMBER = 200
MAX_LOGCAT_ENTRIES = 100
DEDUP_WINDOW_SECONDS = 15
# A single weigh-in reaches the logcat once per BLE path (passive / GATT /
# offline replay).  Those copies share the scale timestamp and report the same
# weight with 0.1-0.01 kg resolution, so they collapse on a tight window; people
# who step on one after another differ in both timestamp and weight.
SAME_WEIGH_IN_SECONDS = 3
SAME_WEIGH_IN_WEIGHT_KG = 0.5
# Assigned-to buckets shared by several people: never fold two of them together.
SHARED_LOGCAT_TARGETS = frozenset({"guest", "small_object"})
SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class WeighInSnapshot:
    """Compact persisted weigh-in record for trend and biometric baseline tracking."""

    timestamp: int
    weight: float
    body_fat: float | None = None
    muscle_mass: float | None = None
    impedance_low: float | None = None
    impedance_high: float | None = None
    heart_rate: int | None = None


@dataclass(frozen=True)
class WeighInLogEntry:
    """One global logcat entry recording every weigh-in and its assignment."""

    log_id: int
    timestamp: int
    time_iso: str
    weight: float
    assigned_to: str  # member_id | "guest" | "small_object"
    assigned_name: str
    method: str
    ambiguous: bool = False
    source: str = "local"
    body_fat: float | None = None
    muscle_mass: float | None = None
    heart_rate: int | None = None
    impedance_low: float | None = None
    impedance_high: float | None = None
    profile_id: int | None = None


@dataclass(frozen=True)
class TrendMetrics:
    """Derived comparison, direction, and rolling trend metrics for one member."""

    weight_change: float | None = None
    body_fat_change: float | None = None
    weight_7d_avg: float | None = None
    weight_30d_change: float | None = None
    hr_7d_avg: float | None = None
    trend_direction: str = "stable"  # "up" | "down" | "stable"
    total_records: int = 0


def _fmt_ts(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


class MemberHistoryManager:
    """In-memory + serializable history store and global weigh-in logcat."""

    def __init__(
        self,
        initial_data: dict[str, list[dict[str, Any]]] | None = None,
        initial_logcat: list[dict[str, Any]] | None = None,
    ) -> None:
        self._records: dict[str, list[WeighInSnapshot]] = {}
        self._logcat: list[WeighInLogEntry] = []
        self._next_log_id: int = 1

        if initial_data:
            for member_id, items in initial_data.items():
                snaps: list[WeighInSnapshot] = []
                for item in items:
                    try:
                        snaps.append(
                            WeighInSnapshot(
                                timestamp=int(item["timestamp"]),
                                weight=float(item["weight"]),
                                body_fat=item.get("body_fat"),
                                muscle_mass=item.get("muscle_mass"),
                                impedance_low=item.get("impedance_low"),
                                impedance_high=item.get("impedance_high"),
                                heart_rate=item.get("heart_rate"),
                            )
                        )
                    except (KeyError, TypeError, ValueError):
                        continue
                snaps.sort(key=lambda s: s.timestamp)
                self._records[member_id] = snaps[-MAX_RECORDS_PER_MEMBER:]

        if initial_logcat:
            for item in initial_logcat:
                try:
                    entry = WeighInLogEntry(
                        log_id=int(item["log_id"]),
                        timestamp=int(item["timestamp"]),
                        time_iso=str(item.get("time_iso") or _fmt_ts(int(item["timestamp"]))),
                        weight=float(item["weight"]),
                        assigned_to=str(item["assigned_to"]),
                        assigned_name=str(item["assigned_name"]),
                        method=str(item.get("method", "unknown")),
                        ambiguous=bool(item.get("ambiguous", False)),
                        source=str(item.get("source", "local")),
                        body_fat=item.get("body_fat"),
                        muscle_mass=item.get("muscle_mass"),
                        heart_rate=item.get("heart_rate"),
                        impedance_low=item.get("impedance_low"),
                        impedance_high=item.get("impedance_high"),
                        profile_id=item.get("profile_id"),
                    )
                    self._logcat.append(entry)
                    self._next_log_id = max(self._next_log_id, entry.log_id + 1)
                except (KeyError, TypeError, ValueError):
                    continue
            self._logcat = self._logcat[-MAX_LOGCAT_ENTRIES:]

    def to_dict(self) -> dict[str, list[dict[str, Any]]]:
        """Serialize all member histories for HA Store persistence."""
        return {
            member_id: [asdict(s) for s in snaps]
            for member_id, snaps in self._records.items()
        }

    def logcat_to_list(self) -> list[dict[str, Any]]:
        """Serialize global weigh-in logcat entries."""
        return [asdict(e) for e in self._logcat]

    @property
    def logcat(self) -> list[WeighInLogEntry]:
        """Return logcat entries (oldest to newest)."""
        return list(self._logcat)

    @staticmethod
    def _is_same_weigh_in(
        existing: WeighInLogEntry, timestamp: int, weight: float, assigned_to: str
    ) -> bool:
        """Return True when a new logcat write belongs to an existing weigh-in.

        The 15 s window only exists to fold the duplicate copies produced by the
        passive / GATT / offline paths; it must never fold two different people
        into a single logcat entry.  ``guest`` and ``small_object`` are shared
        buckets, so two of them 8 s apart are two different people.
        """
        delta = abs(existing.timestamp - timestamp)
        if delta == 0:
            return True
        if (
            delta <= SAME_WEIGH_IN_SECONDS
            and abs(existing.weight - weight) <= SAME_WEIGH_IN_WEIGHT_KG
        ):
            return True
        return (
            delta <= DEDUP_WINDOW_SECONDS
            and assigned_to not in SHARED_LOGCAT_TARGETS
            and existing.assigned_to == assigned_to
        )

    def append_logcat(
        self,
        timestamp: int,
        weight: float,
        assigned_to: str,
        assigned_name: str,
        method: str,
        ambiguous: bool = False,
        source: str = "local",
        body_fat: float | None = None,
        muscle_mass: float | None = None,
        heart_rate: int | None = None,
        impedance_low: float | None = None,
        impedance_high: float | None = None,
        profile_id: int | None = None,
    ) -> WeighInLogEntry:
        """Append or merge a weigh-in into the global logcat.

        Duplicate reports of one weigh-in are merged; a different person who
        steps on shortly afterwards keeps its own entry.
        """
        for idx in range(len(self._logcat) - 1, -1, -1):
            existing = self._logcat[idx]
            if self._is_same_weigh_in(existing, timestamp, weight, assigned_to):
                merged = replace(
                    existing,
                    timestamp=max(existing.timestamp, timestamp),
                    time_iso=_fmt_ts(max(existing.timestamp, timestamp)),
                    weight=weight,
                    assigned_to=assigned_to,
                    assigned_name=assigned_name,
                    method=method,
                    ambiguous=ambiguous,
                    source=source if source == "scale" else existing.source,
                    body_fat=body_fat if body_fat is not None else existing.body_fat,
                    muscle_mass=muscle_mass
                    if muscle_mass is not None
                    else existing.muscle_mass,
                    heart_rate=heart_rate
                    if heart_rate is not None
                    else existing.heart_rate,
                    impedance_low=impedance_low
                    if impedance_low is not None
                    else existing.impedance_low,
                    impedance_high=impedance_high
                    if impedance_high is not None
                    else existing.impedance_high,
                    profile_id=profile_id
                    if profile_id is not None
                    else existing.profile_id,
                )
                self._logcat[idx] = merged
                return merged

        entry = WeighInLogEntry(
            log_id=self._next_log_id,
            timestamp=timestamp,
            time_iso=_fmt_ts(timestamp),
            weight=weight,
            assigned_to=assigned_to,
            assigned_name=assigned_name,
            method=method,
            ambiguous=ambiguous,
            source=source,
            body_fat=body_fat,
            muscle_mass=muscle_mass,
            heart_rate=heart_rate,
            impedance_low=impedance_low,
            impedance_high=impedance_high,
            profile_id=profile_id,
        )
        self._next_log_id += 1
        self._logcat.append(entry)
        if len(self._logcat) > MAX_LOGCAT_ENTRIES:
            del self._logcat[:-MAX_LOGCAT_ENTRIES]
        return entry

    def get_log_entry(self, log_id: int | None = None) -> WeighInLogEntry | None:
        """Fetch a logcat entry by log_id, or the most recent entry if log_id is None."""
        if not self._logcat:
            return None
        if log_id is None:
            return self._logcat[-1]
        for entry in self._logcat:
            if entry.log_id == log_id:
                return entry
        return None

    def remove_snapshot(self, member_id: str, timestamp: int) -> bool:
        """Remove a snapshot near timestamp from a member's history."""
        snaps = self._records.get(member_id)
        if not snaps:
            return False
        before = len(snaps)
        self._records[member_id] = [
            s for s in snaps if abs(s.timestamp - timestamp) > DEDUP_WINDOW_SECONDS
        ]
        return len(self._records[member_id]) < before

    def update_log_assignment(
        self,
        log_id: int,
        new_assigned_to: str,
        new_assigned_name: str,
        body_fat: float | None = None,
        muscle_mass: float | None = None,
    ) -> WeighInLogEntry | None:
        """Update the assignment metadata of an existing logcat entry."""
        for idx, entry in enumerate(self._logcat):
            if entry.log_id == log_id:
                updated = replace(
                    entry,
                    assigned_to=new_assigned_to,
                    assigned_name=new_assigned_name,
                    method="manual_assign",
                    ambiguous=False,
                    body_fat=body_fat if body_fat is not None else entry.body_fat,
                    muscle_mass=muscle_mass
                    if muscle_mass is not None
                    else entry.muscle_mass,
                )
                self._logcat[idx] = updated
                return updated
        return None

    def record(
        self, member_id: str, snapshot: WeighInSnapshot
    ) -> tuple[TrendMetrics, bool]:
        """Insert or update a weigh-in snapshot and return (trends, is_new_record)."""
        snaps = self._records.setdefault(member_id, [])

        for idx, existing in enumerate(snaps):
            if abs(existing.timestamp - snapshot.timestamp) <= DEDUP_WINDOW_SECONDS:
                merged = WeighInSnapshot(
                    timestamp=max(existing.timestamp, snapshot.timestamp),
                    weight=snapshot.weight,
                    body_fat=snapshot.body_fat
                    if snapshot.body_fat is not None
                    else existing.body_fat,
                    muscle_mass=snapshot.muscle_mass
                    if snapshot.muscle_mass is not None
                    else existing.muscle_mass,
                    impedance_low=snapshot.impedance_low
                    if snapshot.impedance_low is not None
                    else existing.impedance_low,
                    impedance_high=snapshot.impedance_high
                    if snapshot.impedance_high is not None
                    else existing.impedance_high,
                    heart_rate=snapshot.heart_rate
                    if snapshot.heart_rate is not None
                    else existing.heart_rate,
                )
                snaps[idx] = merged
                return self.get_trends(member_id), False

        snaps.append(snapshot)
        snaps.sort(key=lambda s: s.timestamp)
        if len(snaps) > MAX_RECORDS_PER_MEMBER:
            del snaps[:-MAX_RECORDS_PER_MEMBER]
        return self.get_trends(member_id), True

    def get_trends(self, member_id: str) -> TrendMetrics:
        """Compute delta vs previous weigh-in, 7-day average, and 30-day net change."""
        snaps = self._records.get(member_id, [])
        if not snaps:
            return TrendMetrics(total_records=0)

        latest = snaps[-1]
        weight_change: float | None = None
        body_fat_change: float | None = None

        if len(snaps) >= 2:
            prev = snaps[-2]
            weight_change = round(latest.weight - prev.weight, 2)
            if latest.body_fat is not None:
                for earlier in reversed(snaps[:-1]):
                    if earlier.body_fat is not None:
                        body_fat_change = round(latest.body_fat - earlier.body_fat, 1)
                        break

        cutoff_7d = latest.timestamp - 7 * SECONDS_PER_DAY
        recent_7d = [s.weight for s in snaps if s.timestamp >= cutoff_7d]
        weight_7d_avg = (
            round(sum(recent_7d) / len(recent_7d), 2) if recent_7d else None
        )
        recent_hr_7d = [
            s.heart_rate
            for s in snaps
            if s.timestamp >= cutoff_7d and s.heart_rate is not None
        ]
        hr_7d_avg = (
            round(sum(recent_hr_7d) / len(recent_hr_7d), 1) if recent_hr_7d else None
        )

        cutoff_30d = latest.timestamp - 30 * SECONDS_PER_DAY
        recent_30d = [s for s in snaps if s.timestamp >= cutoff_30d]
        weight_30d_change: float | None = None
        if len(recent_30d) >= 2:
            weight_30d_change = round(latest.weight - recent_30d[0].weight, 2)

        direction = "stable"
        if weight_change is not None:
            if weight_change >= 0.1:
                direction = "up"
            elif weight_change <= -0.1:
                direction = "down"

        return TrendMetrics(
            weight_change=weight_change,
            body_fat_change=body_fat_change,
            weight_7d_avg=weight_7d_avg,
            weight_30d_change=weight_30d_change,
            hr_7d_avg=hr_7d_avg,
            trend_direction=direction,
            total_records=len(snaps),
        )

    def get_dynamic_baselines(self) -> dict[str, tuple[float | None, float | None]]:
        """Return latest (weight, impedance_low) per member for L2 biometric matching."""
        baselines: dict[str, tuple[float | None, float | None]] = {}
        for member_id, snaps in self._records.items():
            if not snaps:
                continue
            latest_w = snaps[-1].weight
            latest_imp = next(
                (s.impedance_low for s in reversed(snaps) if s.impedance_low is not None),
                None,
            )
            baselines[member_id] = (latest_w, latest_imp)
        return baselines

    def get_snapshots(self, member_id: str) -> list[WeighInSnapshot]:
        """Return chronological snapshots for one member."""
        return list(self._records.get(member_id, []))

    def query_history(
        self,
        member_id: str,
        start_time: int | None = None,
        end_time: int | None = None,
        index: int | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Query structured historical records (newest-first unless index is given)."""
        snaps = self._records.get(member_id, [])
        if start_time is not None:
            snaps = [s for s in snaps if s.timestamp >= start_time]
        if end_time is not None:
            snaps = [s for s in snaps if s.timestamp <= end_time]
        newest_first = list(reversed(snaps))
        if index is not None:
            if 0 <= index < len(newest_first):
                newest_first = [newest_first[index]]
            else:
                return []
        else:
            newest_first = newest_first[: max(1, min(limit, MAX_RECORDS_PER_MEMBER))]

        return [
            {
                "timestamp": s.timestamp,
                "time_iso": _fmt_ts(s.timestamp),
                "weight": s.weight,
                "body_fat": s.body_fat,
                "muscle_mass": s.muscle_mass,
                "heart_rate": s.heart_rate,
                "impedance_low": s.impedance_low,
                "impedance_high": s.impedance_high,
            }
            for s in newest_first
        ]

    def merge_snapshots(
        self,
        member_id: str,
        snapshots: list[WeighInSnapshot],
        overwrite: bool = False,
    ) -> tuple[TrendMetrics, int]:
        """Merge or overwrite member history snapshots; return (trends, added_count)."""
        if overwrite:
            self._records[member_id] = []
        added = 0
        for snap in snapshots:
            _, is_new = self.record(member_id, snap)
            if is_new:
                added += 1
        return self.get_trends(member_id), added
