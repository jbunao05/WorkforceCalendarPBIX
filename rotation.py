"""Shift rotation — weekday full roster vs weekend limited coverage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

from constraints import (
    Holiday,
    MemberLeave,
    WEEKDAY_LABELS,
    build_holiday_set,
    is_on_leave_on_date,
    normalize_active_weekdays,
)
from members import (
    Member,
    member_works_on_date,
    members_by_name_casefold,
    pick_available_member,
    weekday_roster,
    weekend_evening_pool,
    weekend_morning_pool,
)
from shifts import (
    ROSTER_LABELS,
    ROSTER_TEAM_KEYS,
    WEEKDAY_SLOT_TEMPLATES,
    WEEKDAY_TEAM_ORDER,
    WEEKEND_SLOT_GROUPS,
    WEEKEND_WEEKDAYS,
    is_weekend_day,
)


@dataclass(frozen=True)
class ShiftTeams:
    morning_asia: list[str]
    mid_emea: list[str]
    evening_nala: list[str]
    morning_dpt: list[str]
    evening_dpt: list[str]

    def roster_for(self, team_key: str) -> list[str]:
        return getattr(self, team_key)


@dataclass(frozen=True)
class ScheduleConstraints:
    leaves: tuple[MemberLeave, ...] = ()
    holidays: tuple[Holiday, ...] = ()
    active_weekdays: frozenset[int] = frozenset({5, 6})


@dataclass(frozen=True)
class Assignment:
    weekend_index: int
    work_date: date
    day_label: str
    time_slot: str
    setup_type: str
    shift_name: str
    start_time: str
    end_time: str
    employee: str
    status: str = ""


def monday_of_week(containing: date) -> date:
    return containing - timedelta(days=containing.weekday())


def saturday_on_or_after(d: date) -> date:
    days_until_sat = (5 - d.weekday()) % 7
    return d + timedelta(days=days_until_sat)


def day_label_for(work_date: date) -> str:
    return WEEKDAY_LABELS[work_date.weekday()]


def iter_scheduled_days(
    week_start: date,
    num_weeks: int,
    active_weekdays: frozenset[int],
) -> list[tuple[int, date, str, int, bool]]:
    """period_index, work_date, day_label, day_index_in_period, is_weekend_day."""
    days: list[tuple[int, date, str, int, bool]] = []
    for week in range(num_weeks):
        period_index = week + 1
        monday = week_start + timedelta(weeks=week)
        day_idx = 0
        for offset in range(7):
            work_date = monday + timedelta(days=offset)
            if work_date.weekday() not in active_weekdays:
                continue
            days.append(
                (
                    period_index,
                    work_date,
                    day_label_for(work_date),
                    day_idx,
                    is_weekend_day(work_date),
                )
            )
            day_idx += 1
    return days


def _parse_names(employees: Iterable[str], shift_label: str) -> list[str]:
    cleaned = [e.strip() for e in employees if e and e.strip()]
    if not cleaned:
        raise ValueError(f"{shift_label} team must have at least one member.")
    seen: set[str] = set()
    unique: list[str] = []
    for name in cleaned:
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return unique


def parse_shift_teams(
    morning_asia: Iterable[str],
    mid_emea: Iterable[str],
    evening_nala: Iterable[str],
    morning_dpt: Iterable[str],
    evening_dpt: Iterable[str],
) -> ShiftTeams:
    return ShiftTeams(
        morning_asia=_parse_names(morning_asia, ROSTER_LABELS["morning_asia"]),
        mid_emea=_parse_names(mid_emea, ROSTER_LABELS["mid_emea"]),
        evening_nala=_parse_names(evening_nala, ROSTER_LABELS["evening_nala"]),
        morning_dpt=_parse_names(morning_dpt, ROSTER_LABELS["morning_dpt"]),
        evening_dpt=_parse_names(evening_dpt, ROSTER_LABELS["evening_dpt"]),
    )


def parse_shift_teams_from_rosters(rosters: dict[str, list[str]]) -> ShiftTeams:
    return parse_shift_teams(
        rosters.get("morning_asia", []),
        rosters.get("mid_emea", []),
        rosters.get("evening_nala", []),
        rosters.get("morning_dpt", []),
        rosters.get("evening_dpt", []),
    )


def validate_schedule_inputs(
    teams: ShiftTeams,
    members: list[Member],
    active_weekdays: frozenset[int],
) -> tuple[list[str], list[str]]:
    has_weekday = any(d in active_weekdays for d in range(5))
    has_weekend = bool(active_weekdays & WEEKEND_WEEKDAYS)

    if has_weekday:
        for key in WEEKDAY_TEAM_ORDER:
            if not weekday_roster(members, key):
                raise ValueError(
                    f"{ROSTER_LABELS[key]} needs at least one member for weekday coverage."
                )

    morning_pool: list[str] = []
    evening_pool: list[str] = []
    if has_weekend:
        morning_pool = weekend_morning_pool(members)
        evening_pool = weekend_evening_pool(members)
        if not morning_pool:
            raise ValueError(
                "Weekend morning coverage requires at least one ASIA/EMEA L2 or L3 "
                "(excluding Jasmine)."
            )
        if not evening_pool:
            raise ValueError(
                "Weekend evening coverage requires at least one NALA L1, L2, or L3."
            )
        if not teams.morning_dpt:
            raise ValueError("Morning DPT (weekend) roster must have at least one member.")
        if not teams.evening_dpt:
            raise ValueError("Evening DPT roster must have at least one member.")

    return morning_pool, evening_pool


def _append_slot_rows(
    assignments: list[Assignment],
    *,
    weekend_index: int,
    work_date: date,
    day_label: str,
    employee: str,
    slots: tuple[tuple[str, str, str, str, str], ...],
    status: str = "",
) -> None:
    for slot_label, setup_type, shift_name, start, end in slots:
        assignments.append(
            Assignment(
                weekend_index=weekend_index,
                work_date=work_date,
                day_label=day_label,
                time_slot=slot_label,
                setup_type=setup_type,
                shift_name=shift_name,
                start_time=start,
                end_time=end,
                employee=employee,
                status=status,
            )
        )


def _append_holiday_day(
    assignments: list[Assignment],
    *,
    weekend_index: int,
    work_date: date,
    day_label: str,
    label: str,
) -> None:
    note = label or "Holiday"
    assignments.append(
        Assignment(
            weekend_index=weekend_index,
            work_date=work_date,
            day_label=day_label,
            time_slot="—",
            setup_type="—",
            shift_name="—",
            start_time="",
            end_time="",
            employee=note,
            status="Holiday",
        )
    )


def _assign_weekday(
    assignments: list[Assignment],
    *,
    weekend_index: int,
    work_date: date,
    day_label: str,
    members: list[Member],
    leaves: list[MemberLeave],
    members_by_name: dict[str, Member],
) -> None:
    """Weekdays: every member on each shift team; skip leave or non-work days."""
    for team_key in WEEKDAY_TEAM_ORDER:
        roster = weekday_roster(members, team_key)
        slots = WEEKDAY_SLOT_TEMPLATES[team_key]
        for employee in roster:
            if is_on_leave_on_date(employee, work_date, leaves):
                continue
            if not member_works_on_date(employee, work_date, members_by_name):
                continue
            _append_slot_rows(
                assignments,
                weekend_index=weekend_index,
                work_date=work_date,
                day_label=day_label,
                employee=employee,
                slots=slots,
            )


def _assign_weekend(
    assignments: list[Assignment],
    *,
    weekend_index: int,
    week_offset: int,
    weekend_day_index: int,
    work_date: date,
    day_label: str,
    teams: ShiftTeams,
    leaves: list[MemberLeave],
    morning_pool: list[str],
    evening_pool: list[str],
    members_by_name: dict[str, Member],
) -> None:
    """Limited weekend pools; paired On-Shift / On-call blocks share one person."""
    pick_index = week_offset * 2 + weekend_day_index
    pool_kw = {"members_by_name": members_by_name}

    morning_person = pick_available_member(
        morning_pool,
        pick_index,
        work_date,
        leaves,
        label="Weekend morning (ASIA/EMEA L2/L3)",
        **pool_kw,
    )
    evening_person = pick_available_member(
        evening_pool,
        pick_index,
        work_date,
        leaves,
        label="Weekend evening (NALA L1/L2/L3)",
        **pool_kw,
    )
    morning_dpt_person = pick_available_member(
        teams.morning_dpt,
        week_offset,
        work_date,
        leaves,
        label=ROSTER_LABELS["morning_dpt"],
        **pool_kw,
    )
    evening_dpt_person = pick_available_member(
        teams.evening_dpt,
        week_offset,
        work_date,
        leaves,
        label=ROSTER_LABELS["evening_dpt"],
        **pool_kw,
    )

    for group_key, slots in WEEKEND_SLOT_GROUPS:
        if group_key == "weekend_morning_pair":
            person = morning_person
        elif group_key == "weekend_evening_pair":
            person = evening_person
        elif group_key == "morning_dpt":
            person = morning_dpt_person
        else:
            person = evening_dpt_person
        _append_slot_rows(
            assignments,
            weekend_index=weekend_index,
            work_date=work_date,
            day_label=day_label,
            employee=person,
            slots=slots,
        )


def _weekend_day_index_in_period(
    period_index: int,
    work_date: date,
    scheduled: list[tuple[int, date, str, int, bool]],
) -> int:
    idx = 0
    for p, d, _, _, is_we in scheduled:
        if p != period_index or not is_we:
            continue
        if d == work_date:
            return idx
        idx += 1
    return 0


def generate_weekend_rotation(
    teams: ShiftTeams,
    members: list[Member],
    *,
    start_date: date | None = None,
    num_weekends: int = 12,
    anchor_saturday: date | None = None,
    constraints: ScheduleConstraints | None = None,
    active_weekdays: Iterable[int] | None = None,
) -> list[Assignment]:
    if num_weekends < 1:
        raise ValueError("Number of weeks must be at least 1.")
    if not members:
        raise ValueError("Member list is required for scheduling.")

    constraints = constraints or ScheduleConstraints()
    weekdays = normalize_active_weekdays(
        active_weekdays if active_weekdays is not None else constraints.active_weekdays
    )

    morning_pool, evening_pool = validate_schedule_inputs(teams, members, weekdays)
    leaves = list(constraints.leaves)

    blocked_dates = build_holiday_set(list(constraints.holidays), weekdays)
    holiday_labels: dict[date, str] = {}
    for holiday in constraints.holidays:
        for blocked in holiday.blocked_dates(weekdays):
            holiday_labels.setdefault(blocked, holiday.label or "Holiday")

    anchor = anchor_saturday or start_date or date.today()
    week_start = monday_of_week(anchor)
    scheduled = iter_scheduled_days(week_start, num_weekends, weekdays)

    if not scheduled:
        raise ValueError("No days match the selected weekdays in the date range.")

    members_by_name = members_by_name_casefold(members)
    assignments: list[Assignment] = []
    for period_index, work_date, day_label, day_index, is_weekend in scheduled:
        if work_date in blocked_dates:
            _append_holiday_day(
                assignments,
                weekend_index=period_index,
                work_date=work_date,
                day_label=day_label,
                label=holiday_labels.get(work_date, "Holiday"),
            )
            continue

        if is_weekend:
            we_idx = _weekend_day_index_in_period(period_index, work_date, scheduled)
            _assign_weekend(
                assignments,
                weekend_index=period_index,
                week_offset=period_index - 1,
                weekend_day_index=we_idx,
                work_date=work_date,
                day_label=day_label,
                teams=teams,
                leaves=leaves,
                morning_pool=morning_pool,
                evening_pool=evening_pool,
                members_by_name=members_by_name,
            )
        else:
            _assign_weekday(
                assignments,
                weekend_index=period_index,
                work_date=work_date,
                day_label=day_label,
                members=members,
                leaves=leaves,
                members_by_name=members_by_name,
            )

    return assignments


def rotation_summary(assignments: list[Assignment]) -> dict[str, dict[str, int]]:
    shift_columns: dict[str, int] = {}
    for _, slots in WEEKEND_SLOT_GROUPS:
        for _, _, shift_name, _, _ in slots:
            shift_columns[shift_name] = 0
    for key in WEEKDAY_TEAM_ORDER:
        for _, _, shift_name, _, _ in WEEKDAY_SLOT_TEMPLATES[key]:
            shift_columns[shift_name] = 0

    summary: dict[str, dict[str, int]] = {}
    weekends_by_employee: dict[str, set[int]] = {}

    for a in assignments:
        if a.status == "Holiday":
            continue
        if a.employee not in summary:
            summary[a.employee] = {**shift_columns, "Total slots": 0}
            weekends_by_employee[a.employee] = set()
        if a.shift_name in summary[a.employee]:
            summary[a.employee][a.shift_name] += 1
        summary[a.employee]["Total slots"] += 1
        weekends_by_employee[a.employee].add(a.weekend_index)

    for name, weeks in weekends_by_employee.items():
        summary[name]["Weeks"] = len(weeks)

    return summary
