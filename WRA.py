"""Streamlit UI for automatic weekend shift rotation."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from constraints import (
    DEFAULT_ACTIVE_WEEKDAYS,
    Holiday,
    MemberLeave,
    TEAM_KEYS,
    TEAM_LABELS,
    WEEKDAY_ORDER,
    WEEKDAY_SHORT,
    load_constraints,
    new_holiday,
    new_leave,
    normalize_active_weekdays,
    save_constraints,
)
from shifts import (
    ROSTER_HOURS_HINT,
    ROSTER_LABELS,
    ROSTER_TEAM_KEYS,
    WEEKDAY_RULES_HINT,
    WEEKEND_RULES_HINT,
)
from history import (
    append_history,
    clear_history,
    delete_history_entry,
    dict_to_assignment,
    load_history,
)
from members import (
    Member,
    WORK_DAYS_WEDNESDAY_TO_SUNDAY,
    add_member,
    normalize_work_weekdays,
    all_member_names,
    delete_member,
    load_members,
    rosters_from_members,
    update_member,
    weekday_roster,
    weekend_evening_pool,
    weekend_morning_pool,
)
from powerbi_export import (
    assignments_to_powerbi_df,
    build_powerbi_project_zip,
    powerbi_csv_bytes,
)
from rotation import (
    ScheduleConstraints,
    generate_weekend_rotation,
    monday_of_week,
    parse_shift_teams_from_rosters,
    rotation_summary,
)

st.set_page_config(page_title="Weekend Shift Rotation", layout="wide")

st.title("Workforce shift rotation")
st.caption(
    "Manage members · assign shift teams · plan rotations with leaves and holidays."
)

def _sync_weekday_checkbox_keys(weekdays: list[int]) -> None:
    """Keep checkbox widget state aligned with the active weekday list."""
    chosen = set(weekdays)
    for idx in range(7):
        st.session_state[f"weekday_{idx}"] = idx in chosen


def _init_weekday_checkboxes() -> None:
    if "active_weekdays" not in st.session_state:
        st.session_state["active_weekdays"] = list(DEFAULT_ACTIVE_WEEKDAYS)
    active = set(st.session_state["active_weekdays"])
    for idx in range(7):
        if f"weekday_{idx}" not in st.session_state:
            st.session_state[f"weekday_{idx}"] = idx in active


def _get_rosters() -> dict[str, list[str]]:
    return rosters_from_members(st.session_state["members"])


def _init_state() -> None:
    if "members" not in st.session_state:
        st.session_state["members"] = load_members()
    if "history_entries" not in st.session_state:
        st.session_state["history_entries"] = load_history()
    if "leaves" not in st.session_state or "holidays" not in st.session_state:
        leaves, holidays, weekdays = load_constraints()
        st.session_state["leaves"] = leaves
        st.session_state["holidays"] = holidays
        st.session_state["active_weekdays"] = weekdays
        _sync_weekday_checkbox_keys(weekdays)
    else:
        _init_weekday_checkboxes()
    if "selected_member_id" not in st.session_state and st.session_state["members"]:
        st.session_state["selected_member_id"] = st.session_state["members"][0].id


def _persist_constraints() -> None:
    save_constraints(
        st.session_state["leaves"],
        st.session_state["holidays"],
        st.session_state.get("active_weekdays"),
    )


def _weekday_calendar_preview(
    week_start: date,
    num_weeks: int,
    active_weekdays: frozenset[int],
) -> pd.DataFrame:
    """Grid: rows = weeks, columns = Mon–Sun, cell = date + on/off."""
    rows: list[dict[str, str]] = []
    for week in range(num_weeks):
        monday = week_start + timedelta(weeks=week)
        row: dict[str, str] = {"Week": str(week + 1)}
        for offset in range(7):
            work_date = monday + timedelta(days=offset)
            short = WEEKDAY_SHORT[offset]
            if offset in active_weekdays:
                row[short] = f"✓ {work_date.strftime('%d %b')}"
            else:
                row[short] = "—"
        rows.append(row)
    return pd.DataFrame(rows)


def _apply_weekday_preset(weekdays: list[int]) -> None:
    st.session_state["active_weekdays"] = weekdays
    _sync_weekday_checkbox_keys(weekdays)
    _persist_constraints()


def _render_weekday_selector() -> frozenset[int]:
    _init_weekday_checkboxes()

    st.markdown("**Active weekdays**")
    presets = st.columns(4)
    if presets[0].button("Weekends", use_container_width=True, key="preset_weekends"):
        _apply_weekday_preset([5, 6])
        st.rerun()
    if presets[1].button("Weekdays", use_container_width=True, key="preset_weekdays"):
        _apply_weekday_preset([0, 1, 2, 3, 4])
        st.rerun()
    if presets[2].button("Full week", use_container_width=True, key="preset_full_week"):
        _apply_weekday_preset(list(range(7)))
        st.rerun()
    if presets[3].button("Default", use_container_width=True, key="preset_default"):
        _apply_weekday_preset(list(DEFAULT_ACTIVE_WEEKDAYS))
        st.rerun()

    checks = st.columns(7)
    for idx, col in enumerate(checks):
        with col:
            st.checkbox(WEEKDAY_SHORT[idx], key=f"weekday_{idx}")

    selected = [idx for idx in range(7) if st.session_state[f"weekday_{idx}"]]

    if not selected:
        st.warning("Select at least one weekday.")
        return frozenset(DEFAULT_ACTIVE_WEEKDAYS)

    if selected != st.session_state.get("active_weekdays"):
        st.session_state["active_weekdays"] = selected
        _persist_constraints()

    return normalize_active_weekdays(selected)


def _assignments_to_df(assignments) -> pd.DataFrame:
    rows = []
    for a in assignments:
        row = {
            "Week #": a.weekend_index,
            "Date": a.work_date.strftime("%b %d, %Y"),
            "Day": a.day_label,
            "Time Slot": a.time_slot,
            "Setup Type": a.setup_type,
            "Shift Name": a.shift_name,
            "Assigned Person": a.employee,
        }
        if a.status:
            row["Status"] = a.status
        rows.append(row)
    return pd.DataFrame(rows)


def _render_schedule_tabs(assignments, anchor_str: str, *, key_prefix: str = "") -> None:
    df = _assignments_to_df(assignments)
    tab_calendar, tab_summary, tab_export = st.tabs(["Schedule", "Balance summary", "Export"])

    with tab_calendar:
        week_filter = st.selectbox(
            "Filter by week",
            options=["All"] + sorted(df["Week #"].unique().tolist()),
            key=f"{key_prefix}week_filter",
        )
        view = df if week_filter == "All" else df[df["Week #"] == week_filter]
        st.dataframe(view, use_container_width=True, hide_index=True)

    with tab_summary:
        summary = rotation_summary(assignments)
        if summary:
            summary_df = pd.DataFrame.from_dict(summary, orient="index").reset_index(names="Employee")
            st.dataframe(summary_df, use_container_width=True, hide_index=True)
        else:
            st.caption("No shift assignments (all days may be holidays).")

    with tab_export:
        st.markdown("**Power BI**")
        st.caption(
            "Download the CSV for data refresh, then open the Power BI project "
            "(or save as `.pbix` after you add visuals)."
        )
        exp_col1, exp_col2 = st.columns(2)
        with exp_col1:
            st.download_button(
                "Download CSV (Power BI)",
                data=powerbi_csv_bytes(assignments),
                file_name=f"weekend_rotation_{anchor_str}.csv",
                mime="text/csv",
                use_container_width=True,
                key=f"{key_prefix}download_csv_pbi",
            )
        with exp_col2:
            try:
                pbi_zip = build_powerbi_project_zip()
            except FileNotFoundError as exc:
                st.error(str(exc))
                pbi_zip = None
            if pbi_zip:
                st.download_button(
                    "Download Power BI project (ZIP)",
                    data=pbi_zip,
                    file_name="ShiftRotation-PowerBI.zip",
                    mime="application/zip",
                    use_container_width=True,
                    key=f"{key_prefix}download_pbi_zip",
                )
        with st.expander("Open in Power BI Desktop"):
            st.markdown(
                """
1. Save the CSV (e.g. `Documents\\ShiftRotation\\weekend_rotation.csv`).
2. Unzip **ShiftRotation-PowerBI.zip** and open **`ShiftRotation.pbip`**.
3. Set parameter **`ScheduleCsvPath`** to your CSV path → **Refresh**.
4. On **Calendar**: Matrix — Rows `Work Date`, Columns `Shift Name`, Values `Assigned Person`.
5. On **Overall details**: Cards/tables using measures from `measures.dax` in the zip.
6. **File → Save As** → `ShiftRotation.pbix`.

See `powerbi/README.md` in the project folder for full steps.
                """
            )
        st.divider()
        st.markdown("**Spreadsheet view**")
        view_df = assignments_to_powerbi_df(assignments)
        if not view_df.empty:
            display_df = view_df.copy()
            display_df["Work Date"] = display_df["Work Date"].dt.strftime("%b %d, %Y")
            st.download_button(
                "Download CSV (display dates)",
                data=display_df.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"weekend_rotation_{anchor_str}_display.csv",
                mime="text/csv",
                use_container_width=True,
                key=f"{key_prefix}download_csv",
            )
        else:
            st.caption("No rows to export.")


_init_state()
members: list[Member] = st.session_state["members"]
rosters = _get_rosters()

page_members, page_roster, page_constraints, page_generate, page_history = st.tabs(
    ["Members", "Rosters", "Leaves & Holidays", "Generate", "History"]
)

with page_members:
    st.subheader("Member management")
    st.caption("Add, update, or remove people and assign them to shift teams.")

    col_table, col_form = st.columns([1.2, 1])

    with col_table:
        if members:
            table_rows = [
                {
                    "Name": m.name,
                    "Shift teams": m.teams_display(),
                    "Work days": m.schedule_display(),
                    "Note": m.note or "—",
                }
                for m in members
            ]
            st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)
            st.caption(f"**{len(members)}** member(s) registered")
        else:
            st.info("No members yet. Add your first member using the form.")

    with col_form:
        st.markdown("**Add or edit member**")

        mode = st.radio(
            "Action",
            options=["Add new", "Update existing"],
            horizontal=True,
            key="member_action_mode",
        )

        editing = mode == "Update existing" and bool(members)
        selected_member: Member | None = None

        if editing:
            selected_id = st.selectbox(
                "Select member",
                options=[m.id for m in members],
                format_func=lambda mid: next(m.name for m in members if m.id == mid),
                key="edit_member_select",
            )
            selected_member = next(m for m in members if m.id == selected_id)
            default_name = selected_member.name
            default_teams = selected_member.teams
            default_note = selected_member.note
            default_custom_week = bool(selected_member.work_weekdays)
            default_work_days = (
                list(selected_member.work_weekdays)
                if selected_member.work_weekdays
                else list(WORK_DAYS_WEDNESDAY_TO_SUNDAY)
            )
        else:
            default_name = ""
            default_teams = []
            default_note = ""
            default_custom_week = False
            default_work_days = list(WORK_DAYS_WEDNESDAY_TO_SUNDAY)

        with st.form("member_form", clear_on_submit=mode == "Add new"):
            member_name = st.text_input("Full name", value=default_name)
            member_teams = st.multiselect(
                "Shift teams",
                options=list(ROSTER_TEAM_KEYS),
                default=default_teams,
                format_func=lambda k: ROSTER_LABELS[k],
            )
            member_note = st.text_input("Note (optional)", value=default_note)
            custom_work_week = st.checkbox(
                "Custom work week (not Mon–Sun)",
                value=default_custom_week,
                help="Example: Wed–Sun with Mon–Tue rest days.",
            )
            member_work_days = st.multiselect(
                "Work days",
                options=list(WEEKDAY_ORDER),
                default=default_work_days,
                format_func=lambda d: WEEKDAY_SHORT[d],
                disabled=not custom_work_week,
            )

            submitted = st.form_submit_button(
                "Add member" if not editing else "Save changes",
                type="primary",
                use_container_width=True,
            )

        if submitted:
            try:
                work_weekdays = (
                    normalize_work_weekdays(member_work_days)
                    if custom_work_week
                    else None
                )
                if editing and selected_member:
                    update_member(
                        members,
                        selected_member.id,
                        name=member_name,
                        teams=member_teams,
                        note=member_note,
                        work_weekdays=work_weekdays,
                    )
                    st.success(f"Updated {member_name}.")
                else:
                    add_member(
                        members,
                        name=member_name,
                        teams=member_teams,
                        note=member_note,
                        work_weekdays=work_weekdays,
                    )
                    st.success(f"Added {member_name}.")
                st.session_state["members"] = load_members()
                rosters = _get_rosters()
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

        if editing and selected_member:
            st.divider()
            st.warning(f"Delete **{selected_member.name}** permanently?")
            if st.button("Remove member", type="secondary", use_container_width=True):
                try:
                    removed = delete_member(members, selected_member.id)
                    st.session_state["members"] = load_members()
                    st.session_state["leaves"] = [
                        lv
                        for lv in st.session_state["leaves"]
                        if lv.member_name.casefold() != removed.casefold()
                    ]
                    _persist_constraints()
                    st.success(f"Removed {removed}.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

with page_roster:
    st.subheader("Rosters by shift")
    st.caption("Lists are built automatically from **Members** assignments.")
    st.info(WEEKDAY_RULES_HINT)

    if not members:
        st.warning("Add members on the **Members** tab first.")
    else:
        cols = st.columns(len(ROSTER_TEAM_KEYS))
        for col, team_key in zip(cols, ROSTER_TEAM_KEYS):
            hours = ROSTER_HOURS_HINT[team_key]
            with col:
                st.markdown(f"**{ROSTER_LABELS[team_key]}**")
                st.caption(hours)
                names = weekday_roster(members, team_key)
                if names:
                    for n in names:
                        st.markdown(f"- {n}")
                else:
                    st.caption("_No members assigned_")

        st.divider()
        st.markdown("**Weekend limited pools** (from member level & teams)")
        st.caption(WEEKEND_RULES_HINT)
        wk_col1, wk_col2 = st.columns(2)
        with wk_col1:
            st.markdown("*6 AM–12 PM / 12 PM–6 PM (ASIA/EMEA L2/L3, not Jasmine)*")
            for n in weekend_morning_pool(members):
                st.markdown(f"- {n}")
        with wk_col2:
            st.markdown("*6 PM–12 AM / 12 AM–6 AM (NALA L1/L2/L3)*")
            for n in weekend_evening_pool(members):
                st.markdown(f"- {n}")

with page_constraints:
    st.subheader("Member leave")
    st.caption(
        "On leave or rest day: omitted from schedules; weekend rotation skips them."
    )

    leaves: list[MemberLeave] = st.session_state["leaves"]
    holidays: list[Holiday] = st.session_state["holidays"]

    all_names = all_member_names(members)

    with st.form("add_leave", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            leave_name = st.selectbox(
                "Member",
                options=[""] + all_names if all_names else [""],
                index=0,
                placeholder="Select or type below",
            )
            leave_name_custom = st.text_input("Or type name")
        with c2:
            leave_team = st.selectbox(
                "Shift team",
                options=list(TEAM_KEYS),
                format_func=lambda k: TEAM_LABELS[k],
            )
        with c3:
            leave_start = st.date_input("Leave start", value=date.today())
        with c4:
            leave_end = st.date_input("Leave end", value=date.today())
        leave_note = st.text_input("Note (optional)")
        if st.form_submit_button("Add leave", type="primary"):
            name = (leave_name_custom or leave_name).strip()
            try:
                if not name:
                    raise ValueError("Member name is required.")
                st.session_state["leaves"].append(
                    new_leave(name, leave_team, leave_start, leave_end, leave_note)
                )
                _persist_constraints()
                st.success(f"Leave added for {name}.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    if leaves:
        leave_rows = [
            {
                "Member": lv.member_name,
                "Team": TEAM_LABELS.get(lv.team, lv.team),
                "From": lv.start_date,
                "To": lv.end_date,
                "Note": lv.note or "—",
            }
            for lv in leaves
        ]
        st.dataframe(pd.DataFrame(leave_rows), use_container_width=True, hide_index=True)
        to_remove = st.selectbox(
            "Remove leave",
            options=[lv.id for lv in leaves],
            format_func=lambda lid: next(
                f"{lv.member_name} ({lv.start_date} – {lv.end_date})" for lv in leaves if lv.id == lid
            ),
            key="remove_leave_select",
        )
        if st.button("Delete selected leave"):
            st.session_state["leaves"] = [lv for lv in leaves if lv.id != to_remove]
            _persist_constraints()
            st.rerun()
    else:
        st.info("No leave records yet.")

    st.divider()
    st.subheader("Holidays")
    st.caption("No shift assignments on blocked days (shown as Holiday in the schedule).")

    with st.form("add_holiday", clear_on_submit=True):
        h1, h2, h3 = st.columns(3)
        with h1:
            holiday_date = st.date_input("Date", value=date.today())
        with h2:
            holiday_scope = st.selectbox(
                "Scope",
                options=["day", "weekend", "week"],
                format_func=lambda s: {
                    "day": "Single day",
                    "weekend": "Saturday + Sunday",
                    "week": "Full week (active weekdays)",
                }[s],
            )
        with h3:
            holiday_label = st.text_input("Label (optional)", placeholder="e.g. New Year")
        if st.form_submit_button("Add holiday", type="primary"):
            try:
                st.session_state["holidays"].append(
                    new_holiday(holiday_date, holiday_scope, holiday_label)
                )
                _persist_constraints()
                st.success("Holiday added.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    if holidays:
        holiday_rows = [
            {
                "Date": h.holiday_date,
                "Scope": {
                    "day": "Single day",
                    "weekend": "Sat + Sun",
                    "week": "Active weekdays in week",
                }.get(h.scope, h.scope),
                "Label": h.label or "Holiday",
                "Blocks": ", ".join(
                    d.strftime("%a %d %b") for d in sorted(h.blocked_dates())
                ),
            }
            for h in holidays
        ]
        st.dataframe(pd.DataFrame(holiday_rows), use_container_width=True, hide_index=True)
        to_remove_h = st.selectbox(
            "Remove holiday",
            options=[h.id for h in holidays],
            format_func=lambda hid: next(
                f"{h.holiday_date} ({h.label or 'Holiday'})" for h in holidays if h.id == hid
            ),
            key="remove_holiday_select",
        )
        if st.button("Delete selected holiday"):
            st.session_state["holidays"] = [h for h in holidays if h.id != to_remove_h]
            _persist_constraints()
            st.rerun()
    else:
        st.info("No holidays configured.")

with page_generate:
    with st.sidebar:
        st.header("Schedule settings")
        start = st.date_input("Schedule start date", value=date.today())
        num_weekends = st.number_input("Weeks to generate", min_value=1, max_value=52, value=12)
        week_start = monday_of_week(start)
        active_weekdays = _render_weekday_selector()
        st.info(f"Week 1 begins **{week_start.strftime('%A, %d %b %Y')}**")

        st.markdown("**Roster size**")
        rosters = _get_rosters()
        for key in ROSTER_TEAM_KEYS:
            st.write(f"{ROSTER_LABELS[key]}: {len(rosters[key])} members")

        st.divider()
        st.write(f"**{len(st.session_state['leaves'])}** leave(s)")
        st.write(f"**{len(st.session_state['holidays'])}** holiday(s)")
        st.write(f"**{len(st.session_state['history_entries'])}** in history")

    st.subheader("Calendar preview")
    st.caption("✓ = shift day scheduled · — = day skipped")
    preview_weeks = min(int(num_weekends), 8)
    st.dataframe(
        _weekday_calendar_preview(week_start, preview_weeks, active_weekdays),
        use_container_width=True,
        hide_index=True,
    )
    if num_weekends > 8:
        st.caption(f"Showing first 8 of {num_weekends} weeks.")

    col_gen, col_clear = st.columns([1, 1])
    with col_gen:
        generate = st.button("Generate rotation", type="primary", use_container_width=True)
    with col_clear:
        if st.button("Clear current schedule", use_container_width=True):
            st.session_state.pop("assignments", None)
            st.session_state.pop("anchor", None)
            st.rerun()

    if generate:
        try:
            rosters = _get_rosters()
            if not any(rosters.values()):
                raise ValueError("Add members and assign shift teams on the Members tab.")
            teams = parse_shift_teams_from_rosters(rosters)
            constraints = ScheduleConstraints(
                leaves=tuple(st.session_state["leaves"]),
                holidays=tuple(st.session_state["holidays"]),
                active_weekdays=active_weekdays,
            )
            assignments = generate_weekend_rotation(
                teams,
                members,
                start_date=start,
                num_weekends=int(num_weekends),
                constraints=constraints,
                active_weekdays=active_weekdays,
            )
            st.session_state["assignments"] = assignments
            st.session_state["anchor"] = week_start.isoformat()

            append_history(
                anchor_saturday=week_start,
                num_weekends=int(num_weekends),
                rosters=rosters,
                assignments=assignments,
                leaves=st.session_state["leaves"],
                holidays=st.session_state["holidays"],
                active_weekdays=sorted(active_weekdays),
            )
            st.session_state["history_entries"] = load_history()
            st.success("Rotation generated and saved to history.")
        except ValueError as exc:
            st.error(str(exc))

    assignments = st.session_state.get("assignments")
    anchor_str = st.session_state.get("anchor", week_start.isoformat())

    if not assignments:
        st.markdown(
            """
            ### How it works
            1. Add members on the **Members** tab (use **L2** / **L3** in notes for weekend pools).
            2. **Weekdays:** all members per shift team; **leave** or **rest days** omit someone that day.
            3. **Weekends:** rotation — limited pools (ASIA/EMEA L2/L3, not Jasmine, NALA L1/L2/L3, DPT).
            4. Add **Leaves & Holidays**, then generate.
            """
        )
    else:
        _render_schedule_tabs(assignments, anchor_str, key_prefix="current_")

with page_history:
    entries = st.session_state["history_entries"]

    if not entries:
        st.info("No saved rotations yet. Generate a schedule to add one.")
    else:
        col_refresh, col_clear_all = st.columns([1, 1])
        with col_refresh:
            if st.button("Refresh history", use_container_width=True):
                st.session_state["history_entries"] = load_history()
                st.rerun()
        with col_clear_all:
            if st.button("Clear all history", use_container_width=True):
                clear_history()
                st.session_state["history_entries"] = []
                st.rerun()

        labels = {e.id: e.label for e in entries}
        selected_id = st.selectbox(
            "Past rotation",
            options=list(labels.keys()),
            format_func=lambda eid: labels[eid],
            key="history_select",
        )

        selected = next(e for e in entries if e.id == selected_id)

        col_load, col_delete = st.columns(2)
        with col_load:
            if st.button("Load into current view", type="primary", use_container_width=True):
                st.session_state["assignments"] = [
                    dict_to_assignment(row) for row in selected.assignments
                ]
                st.session_state["anchor"] = selected.anchor_saturday
                st.success("Loaded. See the **Generate** tab.")
        with col_delete:
            if st.button("Delete this entry", use_container_width=True):
                delete_history_entry(selected_id)
                st.session_state["history_entries"] = load_history()
                st.rerun()

        if selected.leaves:
            st.caption(f"Saved with **{len(selected.leaves)}** leave record(s).")
        if selected.holidays:
            st.caption(f"Saved with **{len(selected.holidays)}** holiday(s).")

        with st.expander("Rosters used", expanded=False):
            for team_name, members in selected.rosters.items():
                st.markdown(f"**{team_name.replace('_', ' ').title()}**")
                st.write(", ".join(members) if members else "—")

        hist_assignments = [dict_to_assignment(row) for row in selected.assignments]
        _render_schedule_tabs(
            hist_assignments,
            selected.anchor_saturday,
            key_prefix=f"hist_{selected_id}_",
        )
