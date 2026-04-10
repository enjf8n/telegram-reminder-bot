"""Utility helpers for JSON reminders storage and validation."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

LOGGER = logging.getLogger(__name__)
REMINDERS_PATH = Path(__file__).resolve().parent / "reminders.json"


def load_data() -> Dict[str, Any]:
    """Load reminders from `reminders.json` (returns {} if missing/broken)."""
    if not REMINDERS_PATH.exists():
        return {}

    try:
        with REMINDERS_PATH.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        LOGGER.exception("Failed to parse reminders.json (invalid JSON).")
        return {}
    except Exception:
        LOGGER.exception("Unexpected error while loading reminders.json.")
        return {}


def save_data(data: Dict[str, Any]) -> None:
    """Save a dictionary to `reminders.json` using utf-8 encoding.

    The JSON is written with `indent=2` and `ensure_ascii=False` to preserve
    readable Unicode in-place.
    """
    try:
        with REMINDERS_PATH.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    except Exception as exc:  # pragma: no cover - file system errors
        LOGGER.exception("Failed to save reminders to %s: %s", REMINDERS_PATH, exc)


def validate_date(text: str) -> bool:
    """Validate a date in DD.MM.YYYY format.

    Returns True when `text` matches the format and represents a real calendar
    date (e.g. 31.02.2023 -> False). Uses datetime.strptime for validation.
    """
    try:
        datetime.strptime(text, "%d.%m.%Y")
        return True
    except ValueError:
        return False


def validate_time(text: str) -> bool:
    """Validate a time string in HH:MM 24-hour format.

    Returns True for valid times between 00:00 and 23:59. Uses datetime.strptime
    to validate minute/hour ranges.
    """
    try:
        datetime.strptime(text, "%H:%M")
        return True
    except ValueError:
        return False


def validate_birthday_date(text: str) -> bool:
    """Validate birthday date in DD.MM.YYYY."""
    try:
        datetime.strptime(text, "%d.%m.%Y")
        return True
    except ValueError:
        return False


def normalize_birthday_date_to_day_month(text: str) -> str:
    """Convert DD.MM.YYYY -> DD.MM. Assumes validate_birthday_date == True."""
    dt = datetime.strptime(text, "%d.%m.%Y")
    return dt.strftime("%d.%m")


def parse_birthday_input(text: str) -> Optional[Tuple[str, str]]:
    """Parse 'Имя, ДД.ММ.ГГГГ' -> (name, 'DD.MM').

    Returns None on invalid format.
    """
    if not text:
        return None
    if "," not in text:
        return None
    name_part, date_part = text.split(",", 1)
    name = name_part.strip()
    date_raw = date_part.strip()
    if not name:
        return None
    if not validate_birthday_date(date_raw):
        return None
    return name, normalize_birthday_date_to_day_month(date_raw)


def parse_task_datetime(date_text: str, time_text: str) -> Optional[datetime]:
    """Parse DD.MM.YYYY + HH:MM -> datetime, or None."""
    if not validate_date(date_text) or not validate_time(time_text):
        return None
    try:
        return datetime.strptime(f"{date_text} {time_text}", "%d.%m.%Y %H:%M")
    except ValueError:
        return None


def find_due_reminders(now: datetime) -> List[Tuple[str, int, Dict[str, Any]]]:
    """Return list of (chat_id, index, reminder) that are due at `now`.

    - birthday: date == today (DD.MM) and sent == False
    - task: now >= scheduled datetime and sent == False
    """
    out: List[Tuple[str, int, Dict[str, Any]]] = []
    data = load_data()
    today_dm = now.strftime("%d.%m")

    for chat_id, lst in data.items():
        if not isinstance(lst, list):
            continue
        for idx, rem in enumerate(lst):
            if not isinstance(rem, dict):
                continue
            if rem.get("sent") is True:
                continue

            rtype = rem.get("type")
            if rtype == "birthday":
                if rem.get("date") == today_dm:
                    out.append((str(chat_id), idx, rem))
                continue

            if rtype == "task":
                d = rem.get("date")
                t = rem.get("time")
                if not d or not t:
                    continue
                scheduled = parse_task_datetime(str(d), str(t))
                if not scheduled:
                    continue
                if now >= scheduled:
                    out.append((str(chat_id), idx, rem))
                continue

    return out


def mark_sent(chat_id: str, idx: int) -> None:
    """Mark reminder as sent and persist."""
    data = load_data()
    lst = data.get(str(chat_id))
    if not isinstance(lst, list):
        return
    if 0 <= idx < len(lst) and isinstance(lst[idx], dict):
        lst[idx]["sent"] = True
        data[str(chat_id)] = lst
        save_data(data)


__all__ = [
    "load_data",
    "save_data",
    "validate_date",
    "validate_time",
    "validate_birthday_date",
    "normalize_birthday_date_to_day_month",
    "parse_birthday_input",
    "parse_task_datetime",
    "find_due_reminders",
    "mark_sent",
]
