"""Shift team definitions — single source of truth."""

from __future__ import annotations

import re

# Internal keys (stored in members.json, leave records)
ROSTER_TEAM_KEYS: tuple[str, ...] = (
    "morning_asia",
    "mid_emea",
    "evening_nala",
    "morning_dpt",
    "evening_dpt",
)

ROSTER_LABELS: dict[str, str] = {
    "morning_asia": "Morning Shift (ASIA)",
    "mid_emea": "Mid Shift (EMEA)",
    "evening_nala": "Evening Shift (NALA)",
    "morning_dpt": "Morning DPT (weekend)",
    "evening_dpt": "Evening DPT",
}

TEAM_KEYS: tuple[str, ...] = ("all",) + ROSTER_TEAM_KEYS

TEAM_LABELS: dict[str, str] = {
    "all": "All shifts",
    **ROSTER_LABELS,
}

LEGACY_TEAM_KEYS: dict[str, str] = {
    "morning": "morning_asia",
    "midshift": "mid_emea",
    "mid_shift": "mid_emea",
    "evening": "evening_nala",
}

LEGACY_SHIFT_NAMES: dict[str, str] = {
    "Morning DPT": "morning_dpt",
}

SHIFT_NAME_TO_TEAM: dict[str, str] = {
    **{label: key for key, label in ROSTER_LABELS.items()},
    **LEGACY_SHIFT_NAMES,
    "Morning Shift (ASIA/EMEA)": "morning_asia",
}

# Python weekday(): Mon=0 … Sat=5, Sun=6
WEEKEND_WEEKDAYS: frozenset[int] = frozenset({5, 6})

WEEKDAY_TEAM_ORDER: tuple[str, ...] = ("morning_asia", "mid_emea", "evening_nala")

# (slot_label, setup_type, shift_display_name, start, end)
WEEKDAY_SLOT_TEMPLATES: dict[str, tuple[tuple[str, str, str, str, str], ...]] = {
    "morning_asia": (
        ("7:00 AM - 5:00 PM", "On-Shift", "Morning Shift (ASIA)", "07:00", "17:00"),
    ),
    "mid_emea": (
        ("2:00 PM - 12:00 MN", "On-Shift", "Mid Shift (EMEA)", "14:00", "00:00"),
    ),
    "evening_nala": (
        ("10:00 PM - 7:00 AM", "On-Shift", "Evening Shift (NALA)", "22:00", "07:00"),
    ),
}

WEEKEND_SLOT_GROUPS: tuple[tuple[str, tuple[tuple[str, str, str, str, str], ...]], ...] = (
    (
        "weekend_morning_pair",
        (
            ("6:00 AM - 12:00 PM", "On-Shift", "Morning Shift (ASIA/EMEA)", "06:00", "12:00"),
            ("12:00 PM - 6:00 PM", "On-call", "Morning Shift (ASIA/EMEA)", "12:00", "18:00"),
        ),
    ),
    (
        "morning_dpt",
        (("7:00 AM - 4:00 PM", "On-Shift", "Morning DPT (weekend)", "07:00", "16:00"),),
    ),
    (
        "weekend_evening_pair",
        (
            ("6:00 PM - 12:00 AM", "On-Call", "Evening Shift (NALA)", "18:00", "00:00"),
            ("12:00 AM - 6:00 AM", "On-Shift", "Evening Shift (NALA)", "00:00", "06:00"),
        ),
    ),
    (
        "evening_dpt",
        (("10:00 PM - 7:00 AM", "On-Shift", "Evening DPT", "22:00", "07:00"),),
    ),
)

# Backward-compatible alias
SLOT_TEMPLATES = WEEKDAY_SLOT_TEMPLATES

ROSTER_HOURS_HINT: dict[str, str] = {
    "morning_asia": "Weekday: 7:00 AM–5:00 PM",
    "mid_emea": "Weekday: 2:00 PM–12:00 MN",
    "evening_nala": "Weekday: 10:00 PM–7:00 AM",
    "morning_dpt": "Weekend: 7:00 AM–4:00 PM",
    "evening_dpt": "Weekend: 10:00 PM–7:00 AM",
}

WEEKDAY_RULES_HINT = """
**Weekdays (Mon–Fri):** **No rotation** — every member on Morning ASIA, Mid EMEA, and Evening NALA is scheduled.
Anyone on **leave** or **rest day** that day is omitted. Weekend rules do not apply.
"""

WEEKEND_RULES_HINT = """
**Weekend (Sat/Sun)** — **rotation applies**; limited coverage:
- 6:00 AM–12:00 PM On-Shift + 12:00 PM–6:00 PM On-call: one **ASIA or EMEA L2/L3** (not Jasmine)
- Morning DPT: 7:00 AM–4:00 PM
- 6:00 PM–12:00 AM On-Call + 12:00 AM–6:00 AM On-Shift: one **NALA L1/L2/L3**
- Evening DPT: 10:00 PM–7:00 AM
"""

LEVEL_RE = re.compile(r"\bL([123])\b", re.IGNORECASE)
WEEKEND_MORNING_EXCLUDED_NAMES = frozenset({"jasmine"})


def migrate_team_key(team: str) -> str:
    if team in ROSTER_TEAM_KEYS:
        return team
    return LEGACY_TEAM_KEYS.get(team, team)


def migrate_team_list(teams: list[str]) -> list[str]:
    migrated: list[str] = []
    seen: set[str] = set()
    for team in teams:
        key = migrate_team_key(team)
        if key in ROSTER_TEAM_KEYS and key not in seen:
            seen.add(key)
            migrated.append(key)
    return migrated


def is_weekend_day(work_date) -> bool:
    return work_date.weekday() in WEEKEND_WEEKDAYS
