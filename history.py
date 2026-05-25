"""Persist and load generated rotation history."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from constraints import Holiday, MemberLeave
from rotation import Assignment

HISTORY_FILE = Path(__file__).resolve().parent / "data" / "history.json"
MAX_ENTRIES = 100


@dataclass
class HistoryEntry:
    id: str
    generated_at: str
    anchor_saturday: str
    num_weekends: int
    rosters: dict[str, list[str]]
    assignments: list[dict[str, Any]]
    leaves: list[dict[str, Any]] | None = None
    holidays: list[dict[str, Any]] | None = None
    active_weekdays: list[int] | None = None

    @property
    def label(self) -> str:
        anchor = date.fromisoformat(self.anchor_saturday)
        ts = datetime.fromisoformat(self.generated_at)
        days = ""
        if self.active_weekdays:
            from constraints import WEEKDAY_SHORT

            days = " · " + ",".join(WEEKDAY_SHORT[d] for d in sorted(self.active_weekdays))
        return (
            f"{ts.strftime('%d %b %Y %H:%M')} · "
            f"from {anchor.strftime('%d %b %Y')} · {self.num_weekends} week(s){days}"
        )


def _ensure_data_dir() -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)


def load_history() -> list[HistoryEntry]:
    _ensure_data_dir()
    if not HISTORY_FILE.exists():
        return []
    try:
        raw = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(raw, list):
        return []
    return [HistoryEntry(**item) for item in raw]


def save_history(entries: list[HistoryEntry]) -> None:
    _ensure_data_dir()
    trimmed = entries[:MAX_ENTRIES]
    payload = [asdict(entry) for entry in trimmed]
    HISTORY_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def assignment_to_dict(a: Assignment) -> dict[str, Any]:
    return {
        "weekend_index": a.weekend_index,
        "work_date": a.work_date.isoformat(),
        "day_label": a.day_label,
        "time_slot": a.time_slot,
        "setup_type": a.setup_type,
        "shift_name": a.shift_name,
        "start_time": a.start_time,
        "end_time": a.end_time,
        "employee": a.employee,
        "status": a.status,
    }


def dict_to_assignment(data: dict[str, Any]) -> Assignment:
    return Assignment(
        weekend_index=int(data["weekend_index"]),
        work_date=date.fromisoformat(data["work_date"]),
        day_label=data["day_label"],
        time_slot=data["time_slot"],
        setup_type=data["setup_type"],
        shift_name=data["shift_name"],
        start_time=data["start_time"],
        end_time=data["end_time"],
        employee=data["employee"],
        status=data.get("status", ""),
    )


def _serialize_leaves(leaves: list[MemberLeave]) -> list[dict[str, Any]]:
    return [asdict(item) for item in leaves]


def _serialize_holidays(holidays: list[Holiday]) -> list[dict[str, Any]]:
    return [asdict(item) for item in holidays]


def append_history(
    *,
    anchor_saturday: date,
    num_weekends: int,
    rosters: dict[str, list[str]],
    assignments: list[Assignment],
    leaves: list[MemberLeave] | None = None,
    holidays: list[Holiday] | None = None,
    active_weekdays: list[int] | None = None,
) -> HistoryEntry:
    entry = HistoryEntry(
        id=str(uuid.uuid4()),
        generated_at=datetime.now().isoformat(timespec="seconds"),
        anchor_saturday=anchor_saturday.isoformat(),
        num_weekends=num_weekends,
        rosters=rosters,
        assignments=[assignment_to_dict(a) for a in assignments],
        leaves=_serialize_leaves(leaves or []),
        holidays=_serialize_holidays(holidays or []),
        active_weekdays=sorted(active_weekdays) if active_weekdays else None,
    )
    entries = load_history()
    entries.insert(0, entry)
    save_history(entries)
    return entry


def delete_history_entry(entry_id: str) -> bool:
    entries = load_history()
    updated = [e for e in entries if e.id != entry_id]
    if len(updated) == len(entries):
        return False
    save_history(updated)
    return True


def clear_history() -> None:
    save_history([])
