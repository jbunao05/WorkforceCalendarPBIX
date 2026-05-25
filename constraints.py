"""Member leave and holiday constraints (persisted)."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

from shifts import SHIFT_NAME_TO_TEAM, TEAM_KEYS, TEAM_LABELS, migrate_team_key

CONSTRAINTS_FILE = Path(__file__).resolve().parent / "data" / "constraints.json"

# Python weekday(): Monday=0 … Sunday=6
WEEKDAY_ORDER = tuple(range(7))
WEEKDAY_LABELS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
WEEKDAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DEFAULT_ACTIVE_WEEKDAYS: tuple[int, ...] = (5, 6)

SHIFT_TO_TEAM = SHIFT_NAME_TO_TEAM


@dataclass
class MemberLeave:
    id: str
    member_name: str
    team: str
    start_date: str
    end_date: str
    note: str = ""

    def contains(self, work_date: date) -> bool:
        start = date.fromisoformat(self.start_date)
        end = date.fromisoformat(self.end_date)
        return start <= work_date <= end


@dataclass
class Holiday:
    id: str
    holiday_date: str
    scope: str
    label: str = ""

    def blocked_dates(self, active_weekdays: frozenset[int] | None = None) -> set[date]:
        d = date.fromisoformat(self.holiday_date)
        if self.scope == "week":
            active = active_weekdays or frozenset(DEFAULT_ACTIVE_WEEKDAYS)
            week_monday = d - timedelta(days=d.weekday())
            return {
                week_monday + timedelta(days=i)
                for i in range(7)
                if i in active
            }
        if self.scope == "weekend":
            sat = _saturday_of_weekend(d)
            return {sat, sat + timedelta(days=1)}
        return {d}


def _saturday_of_weekend(d: date) -> date:
    """Saturday on or before *d* (same weekend if *d* is Sun)."""
    return d - timedelta(days=(d.weekday() - 5) % 7)


def _ensure_data_dir() -> None:
    CONSTRAINTS_FILE.parent.mkdir(parents=True, exist_ok=True)


def load_constraints() -> tuple[list[MemberLeave], list[Holiday], list[int]]:
    _ensure_data_dir()
    if not CONSTRAINTS_FILE.exists():
        return [], [], list(DEFAULT_ACTIVE_WEEKDAYS)
    try:
        raw = json.loads(CONSTRAINTS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return [], [], list(DEFAULT_ACTIVE_WEEKDAYS)
    leaves = []
    for item in raw.get("leaves", []):
        row = dict(item)
        row["team"] = migrate_team_key(row.get("team", "all"))
        leaves.append(MemberLeave(**row))
    holidays = [Holiday(**item) for item in raw.get("holidays", [])]
    weekdays = raw.get("active_weekdays", list(DEFAULT_ACTIVE_WEEKDAYS))
    return leaves, holidays, [int(d) for d in weekdays]


def save_constraints(
    leaves: list[MemberLeave],
    holidays: list[Holiday],
    active_weekdays: list[int] | None = None,
) -> None:
    _ensure_data_dir()
    payload = {
        "leaves": [asdict(item) for item in leaves],
        "holidays": [asdict(item) for item in holidays],
        "active_weekdays": active_weekdays or list(DEFAULT_ACTIVE_WEEKDAYS),
    }
    CONSTRAINTS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def new_leave(
    member_name: str,
    team: str,
    start_date: date,
    end_date: date,
    note: str = "",
) -> MemberLeave:
    team = migrate_team_key(team)
    if team not in TEAM_KEYS:
        raise ValueError(f"Invalid team: {team}")
    if end_date < start_date:
        raise ValueError("End date must be on or after start date.")
    return MemberLeave(
        id=str(uuid.uuid4()),
        member_name=member_name.strip(),
        team=team,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        note=note.strip(),
    )


def new_holiday(holiday_date: date, scope: str, label: str = "") -> Holiday:
    if scope not in ("day", "weekend", "week"):
        raise ValueError("Scope must be 'day', 'weekend', or 'week'.")
    return Holiday(
        id=str(uuid.uuid4()),
        holiday_date=holiday_date.isoformat(),
        scope=scope,
        label=label.strip(),
    )


def build_holiday_set(
    holidays: list[Holiday],
    active_weekdays: frozenset[int] | None = None,
) -> set[date]:
    blocked: set[date] = set()
    for holiday in holidays:
        blocked |= holiday.blocked_dates(active_weekdays)
    return blocked


def normalize_active_weekdays(weekdays: Iterable[int]) -> frozenset[int]:
    chosen = frozenset(int(d) for d in weekdays if 0 <= int(d) <= 6)
    if not chosen:
        raise ValueError("Select at least one weekday.")
    return chosen


def is_on_leave_on_date(
    member_name: str,
    work_date: date,
    leaves: list[MemberLeave],
) -> bool:
    """True if member has any leave (any team) covering this date — off duty all shifts."""
    name_key = member_name.casefold()
    for leave in leaves:
        if leave.member_name.casefold() != name_key:
            continue
        if leave.contains(work_date):
            return True
    return False


def is_member_on_leave(
    member_name: str,
    work_date: date,
    shift_team_key: str,
    leaves: list[MemberLeave],
) -> bool:
    """Leave check scoped to a shift team (used for reporting). Scheduling uses is_on_leave_on_date."""
    name_key = member_name.casefold()
    for leave in leaves:
        if leave.member_name.casefold() != name_key:
            continue
        if leave.team != "all" and leave.team != shift_team_key:
            continue
        if leave.contains(work_date):
            return True
    return False
