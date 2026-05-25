"""Central member registry — add, update, remove, assign to shift teams."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

from constraints import MemberLeave, WEEKDAY_SHORT, is_on_leave_on_date
from shifts import LEVEL_RE, ROSTER_LABELS, ROSTER_TEAM_KEYS, WEEKEND_MORNING_EXCLUDED_NAMES, migrate_team_list

MEMBERS_FILE = Path(__file__).resolve().parent / "data" / "members.json"

# Python weekday(): Mon=0 … Sun=6
WORK_DAYS_WEDNESDAY_TO_SUNDAY: tuple[int, ...] = (2, 3, 4, 5, 6)
WEEKEND_EVENING_LEVELS: tuple[str, ...] = ("L1", "L2", "L3")


@dataclass
class Member:
    id: str
    name: str
    teams: list[str]
    note: str = ""
    work_weekdays: list[int] | None = None

    def teams_display(self) -> str:
        return ", ".join(ROSTER_LABELS.get(t, t) for t in self.teams) if self.teams else "—"

    def schedule_display(self) -> str:
        if not self.work_weekdays:
            return "Mon–Sun"
        days = ", ".join(WEEKDAY_SHORT[d] for d in sorted(self.work_weekdays))
        return days

    def works_on(self, work_date: date) -> bool:
        if not self.work_weekdays:
            return True
        return work_date.weekday() in self.work_weekdays

    @property
    def level(self) -> str | None:
        return parse_level(self.note)

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name else ""


def parse_level(note: str) -> str | None:
    match = LEVEL_RE.search(note or "")
    return f"L{match.group(1)}" if match else None


def is_excluded_from_weekend_morning(member: Member) -> bool:
    return member.first_name.casefold() in WEEKEND_MORNING_EXCLUDED_NAMES


def weekend_morning_pool(members: list[Member]) -> list[str]:
    """ASIA or EMEA roster, L2/L3 only, excluding Jasmine."""
    pool: list[str] = []
    seen: set[str] = set()
    for member in members:
        if is_excluded_from_weekend_morning(member):
            continue
        if member.level not in ("L2", "L3"):
            continue
        on_asia_emea = "morning_asia" in member.teams or "mid_emea" in member.teams
        if not on_asia_emea:
            continue
        key = member.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        pool.append(member.name)
    return sorted(pool, key=str.casefold)


def weekend_evening_pool(members: list[Member]) -> list[str]:
    """NALA roster, L1/L2/L3 only."""
    pool: list[str] = []
    seen: set[str] = set()
    for member in members:
        if member.level not in WEEKEND_EVENING_LEVELS:
            continue
        if "evening_nala" not in member.teams:
            continue
        key = member.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        pool.append(member.name)
    return sorted(pool, key=str.casefold)


def member_teams_by_name(members: list[Member]) -> dict[str, list[str]]:
    return {m.name: list(m.teams) for m in members}


def members_by_name_casefold(members: list[Member]) -> dict[str, Member]:
    return {m.name.casefold(): m for m in members}


def normalize_work_weekdays(days: Iterable[int] | None) -> list[int] | None:
    if days is None:
        return None
    unique = sorted({int(d) for d in days if 0 <= int(d) <= 6})
    if not unique:
        raise ValueError("Select at least one work day.")
    if len(unique) == 7:
        return None
    return unique


def member_works_on_date(
    name: str,
    work_date: date,
    members_by_name: dict[str, Member],
) -> bool:
    member = members_by_name.get(name.casefold())
    if member is None:
        return True
    return member.works_on(work_date)


def weekday_roster(members: list[Member], team_key: str) -> list[str]:
    """All members on this shift team (weekdays assign everyone not on leave)."""
    names = [m.name for m in members if team_key in m.teams]
    seen: set[str] = set()
    unique: list[str] = []
    for name in names:
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return sorted(unique, key=str.casefold)


def pick_available_member(
    pool: list[str],
    index: int,
    work_date: date,
    leaves: list[MemberLeave],
    *,
    label: str,
    members_by_name: dict[str, Member] | None = None,
) -> str:
    if not pool:
        raise ValueError(f"No members in pool for {label}.")
    for offset in range(len(pool)):
        name = pool[(index + offset) % len(pool)]
        if is_on_leave_on_date(name, work_date, leaves):
            continue
        if members_by_name and not member_works_on_date(name, work_date, members_by_name):
            continue
        return name
    raise ValueError(
        f"No available member for {label} on {work_date.strftime('%d %b %Y')} "
        f"(on leave or rest day). Adjust leave dates, work week, or roster."
    )


def _ensure_data_dir() -> None:
    MEMBERS_FILE.parent.mkdir(parents=True, exist_ok=True)


def _normalize_member_raw(item: dict) -> dict:
    item = dict(item)
    item["teams"] = migrate_team_list(item.get("teams", []))
    raw_days = item.get("work_weekdays")
    if raw_days is not None:
        item["work_weekdays"] = normalize_work_weekdays(raw_days)
    return item


def load_members() -> list[Member]:
    _ensure_data_dir()
    if not MEMBERS_FILE.exists():
        return _default_seed_members()
    try:
        raw = json.loads(MEMBERS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(raw, list):
        return []
    members = [Member(**_normalize_member_raw(item)) for item in raw]
    _maybe_save_migrated(members, raw)
    return members


def _maybe_save_migrated(members: list[Member], raw: list) -> None:
    needs_save = False
    for item, member in zip(raw, members):
        old_teams = item.get("teams", [])
        if migrate_team_list(old_teams) != old_teams:
            needs_save = True
            break
    if needs_save:
        save_members(members)


def save_members(members: list[Member]) -> None:
    _ensure_data_dir()
    sorted_members = sorted(members, key=lambda m: m.name.casefold())
    payload = [asdict(m) for m in sorted_members]
    MEMBERS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _default_seed_members() -> list[Member]:
    seed = [
        ("name 1", ["morning_asia"], "L2"),
        ("name 2", ["morning_asia"], "L3"),
        ("name 3", ["mid_emea"], "L2"),
        ("name 1", ["evening_nala"], "L2"),
        ("name 2", ["evening_nala"], "L3"),
        ("name 3", ["morning_dpt"], "L1"),
        ("name 1", ["evening_dpt"], "L1"),
    ]
    by_name: dict[str, tuple[set[str], str]] = {}
    for name, teams, note in seed:
        key = name.casefold()
        if key not in by_name:
            by_name[key] = (set(), note)
        by_name[key][0].update(teams)
    members = [
        Member(id=str(uuid.uuid4()), name=name, teams=sorted(teams), note=note)
        for name, (teams, note) in sorted((n, t) for n, t in by_name.items())
    ]
    save_members(members)
    return members


def validate_teams(teams: list[str]) -> list[str]:
    unique = []
    seen: set[str] = set()
    for team in teams:
        if team not in ROSTER_TEAM_KEYS:
            raise ValueError(f"Invalid team: {team}")
        if team in seen:
            continue
        seen.add(team)
        unique.append(team)
    if not unique:
        raise ValueError("Assign at least one shift team.")
    return unique


def validate_name(name: str, members: list[Member], *, exclude_id: str | None = None) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Member name is required.")
    key = cleaned.casefold()
    for member in members:
        if member.id == exclude_id:
            continue
        if member.name.casefold() == key:
            raise ValueError(f"A member named '{cleaned}' already exists.")
    return cleaned


def add_member(
    members: list[Member],
    *,
    name: str,
    teams: list[str],
    note: str = "",
    work_weekdays: Iterable[int] | None = None,
) -> Member:
    cleaned = validate_name(name, members)
    validated_teams = validate_teams(teams)
    member = Member(
        id=str(uuid.uuid4()),
        name=cleaned,
        teams=validated_teams,
        note=note.strip(),
        work_weekdays=normalize_work_weekdays(work_weekdays),
    )
    members.append(member)
    save_members(members)
    return member


def update_member(
    members: list[Member],
    member_id: str,
    *,
    name: str,
    teams: list[str],
    note: str = "",
    work_weekdays: Iterable[int] | None = None,
) -> Member:
    idx = next((i for i, m in enumerate(members) if m.id == member_id), None)
    if idx is None:
        raise ValueError("Member not found.")
    cleaned = validate_name(name, members, exclude_id=member_id)
    validated_teams = validate_teams(teams)
    updated = Member(
        id=member_id,
        name=cleaned,
        teams=validated_teams,
        note=note.strip(),
        work_weekdays=normalize_work_weekdays(work_weekdays),
    )
    members[idx] = updated
    save_members(members)
    return updated


def delete_member(members: list[Member], member_id: str) -> str:
    target = next((m for m in members if m.id == member_id), None)
    if target is None:
        raise ValueError("Member not found.")
    members[:] = [m for m in members if m.id != member_id]
    save_members(members)
    return target.name


def rosters_from_members(members: list[Member]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {key: [] for key in ROSTER_TEAM_KEYS}
    for team in ROSTER_TEAM_KEYS:
        names = [m.name for m in members if team in m.teams]
        seen: set[str] = set()
        unique: list[str] = []
        for name in names:
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            unique.append(name)
        result[team] = unique
    return result


def all_member_names(members: list[Member]) -> list[str]:
    return sorted({m.name for m in members}, key=str.casefold)
