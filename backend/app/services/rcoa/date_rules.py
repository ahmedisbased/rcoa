"""Shared RCOA date-window validation."""

from __future__ import annotations

from calendar import monthrange
from datetime import date

from fastapi import HTTPException, status


def _shift_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, month_zero_based = divmod(month_index, 12)
    month = month_zero_based + 1
    day = min(value.day, monthrange(year, month)[1])
    return date(year, month, day)


def _parse_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{label} must be in YYYY-MM-DD format.",
        ) from error


def reporting_window(today: date | None = None) -> tuple[date, date]:
    """Return the previous month's first day through today, inclusive."""
    today = today or date.today()
    current_month_start = date(today.year, today.month, 1)
    previous_month_start = _shift_months(current_month_start, -1)
    return previous_month_start, today


def view_window(today: date | None = None) -> tuple[date, date]:
    """Return the first day of the month three months before today through today."""
    today = today or date.today()
    current_month_start = date(today.year, today.month, 1)
    return _shift_months(current_month_start, -3), today


def validate_reporting_date(value: str) -> str:
    selected = _parse_date(value, "Reporting date")
    start, end = reporting_window()
    if not start <= selected <= end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Reporting date must be between {start.isoformat()} and "
                f"{end.isoformat()}."
            ),
        )
    return selected.isoformat()


def validate_view_date(value: str) -> str:
    selected = _parse_date(value, "View date")
    start, end = view_window()
    if not start <= selected <= end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"View date must be between {start.isoformat()} and "
                f"{end.isoformat()}."
            ),
        )
    return selected.isoformat()
