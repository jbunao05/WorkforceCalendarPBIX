"""Power BI–ready schedule export and starter project packaging."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd

from rotation import Assignment, rotation_summary

POWERBI_DIR = Path(__file__).resolve().parent / "powerbi"
PROJECT_NAME = "ShiftRotation"


def assignments_to_powerbi_df(assignments: list[Assignment]) -> pd.DataFrame:
    """Tabular export with typed-friendly columns for Power BI."""
    rows: list[dict] = []
    for a in assignments:
        is_holiday = a.status == "Holiday"
        rows.append(
            {
                "Week #": a.weekend_index,
                "Work Date": a.work_date.isoformat(),
                "Day": a.day_label,
                "Day Sort": a.work_date.weekday(),
                "Time Slot": a.time_slot,
                "Setup Type": a.setup_type,
                "Shift Name": a.shift_name,
                "Start Time": a.start_time,
                "End Time": a.end_time,
                "Assigned Person": a.employee,
                "Status": a.status or "",
                "Is Holiday": is_holiday,
                "Is Weekend": a.work_date.weekday() >= 5,
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["Work Date"] = pd.to_datetime(df["Work Date"])
    return df


def summary_to_powerbi_df(assignments: list[Assignment]) -> pd.DataFrame:
    """Per-employee shift counts for Power BI summary visuals."""
    summary = rotation_summary(assignments)
    if not summary:
        return pd.DataFrame()
    return pd.DataFrame.from_dict(summary, orient="index").reset_index(names="Employee")


def powerbi_csv_bytes(assignments: list[Assignment]) -> bytes:
    schedule = assignments_to_powerbi_df(assignments)
    return schedule.to_csv(index=False).encode("utf-8-sig")


def build_powerbi_project_zip() -> bytes:
    """Zip the PBIP folder for download from Streamlit."""
    if not POWERBI_DIR.is_dir():
        raise FileNotFoundError(f"Power BI project folder not found: {POWERBI_DIR}")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(POWERBI_DIR.rglob("*")):
            if path.is_file():
                arcname = path.relative_to(POWERBI_DIR.parent).as_posix()
                zf.write(path, arcname)
    buffer.seek(0)
    return buffer.getvalue()


def default_csv_parameter_hint(anchor_str: str) -> str:
    return f"weekend_rotation_{anchor_str}.csv"
