"""Text that may arrive as something else.

pbixray hands back pandas frames, and an empty cell in one is NaN (a float), not "". A measure with no
expression, a query with no body or a missing description then reaches code that expects a string and
fails with "'float' object has no attribute 'strip'". Everything that takes such a value goes through
`as_text` first; catalogues scanned before this fix can hold NaN in their stored attributes too.
"""
from __future__ import annotations

import re
from typing import Any

_MONTHS = {m: i + 1 for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_SQL_DATETIME = re.compile(r"^([A-Za-z]{3})\s+(\d{1,2})\s+(\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2})(?:[:.]\d+)?)?\s*([AP]M)$")
_MIDNIGHT = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ]00:00:00(?:\.0+)?$")


def date_text(text: str) -> str:
    """A date the way every page and check reads it: 2026-11-01, with the time after it unless it is midnight.

    SQL Server turns a datetime into "Nov  1 2026 12:00AM" when nothing says how, and profiles made before 2.34
    kept that text, which no date check could read. Anything that isn't a date comes back unchanged."""
    m = _SQL_DATETIME.match(text.strip())
    if m and m[1].lower() in _MONTHS:
        hour = int(m[4]) % 12 + (12 if m[7].upper() == "PM" else 0)
        text = f"{m[3]}-{_MONTHS[m[1].lower()]:02d}-{int(m[2]):02d} {hour:02d}:{m[5]}:{m[6] or '00'}"
    midnight = _MIDNIGHT.match(text)
    return midnight[1] if midnight else text


def as_text(value: Any) -> str:
    """The value as a string: None, NaN and other non-strings become "" or their text."""
    if value is None:
        return ""
    if isinstance(value, float):
        return "" if value != value else str(value)
    if isinstance(value, str):
        return value
    try:
        import pandas as pd
        if pd.isna(value):  # pandas NA / NaT
            return ""
    except (TypeError, ValueError, ImportError):
        pass
    return str(value)
