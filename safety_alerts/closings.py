"""School closings and delays, from the data feed behind the WLOS closings page.

https://wlos.com/weather/closings shows a list that it loads from a small JSON
file. That file is not a documented API, so its shape is checked on every read
and anything unexpected is reported as a source error rather than as "no
closings".
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from .util import SourceError, http_get, parse_time

PAGE_URL = "https://wlos.com/weather/closings"


@dataclass
class Closing:
    group: str  # e.g. "Public Schools"
    name: str
    status: str  # as WLOS words it, e.g. "CLOSINGS AT 10AM"
    watched: bool = False

    @property
    def key(self) -> str:
        return f"{self.group}|{self.name}".lower()

    @property
    def status_text(self) -> str:
        """WLOS statuses are in capitals; soften them for reading."""
        text = self.status.strip()
        if not text.isupper():
            return text
        text = text.capitalize()
        return re.sub(r"(\d\s?)(am|pm)\b", lambda m: m.group(1) + m.group(2).upper(), text)


def _as_list(value) -> list:
    if isinstance(value, list):
        return value
    return [value] if isinstance(value, dict) else []


def parse(data, cfg: dict) -> tuple[list[Closing], datetime | None, Counter]:
    """Return (school entries, when WLOS generated the feed, other groups skipped)."""
    if not isinstance(data, dict):
        raise SourceError("WLOS closings feed is not in the expected format")
    # The page accepts either of these two layouts.
    group_block = data.get("closingGroup")
    if isinstance(group_block, dict) and group_block.get("closingList"):
        rows = _as_list(group_block["closingList"])
    else:
        rows = _as_list(data.get("bladeQueryItem"))

    settings = cfg["closings"]
    wanted = [word.lower() for word in settings["groups_containing"]]
    watch = [name.lower() for name in settings.get("watch", [])]
    entries, skipped, unreadable = [], Counter(), 0
    for row in rows:
        if not isinstance(row, dict):
            unreadable += 1
            continue
        text = lambda key: str(row.get(key) or "").strip()
        name = text("institution_name") or text("name")
        group = text("category") or (text("name") if text("institution_name") else text("group"))
        status = text("statusName")
        if not name or not status:
            unreadable += 1
            continue
        if not any(word in group.lower() for word in wanted):
            skipped[group or "(no group)"] += 1
            continue
        entries.append(Closing(group, name, status, watched=name.lower() in watch))
    if rows and unreadable == len(rows):
        raise SourceError("WLOS closings feed entries are missing the expected fields")
    entries.sort(key=lambda c: (not c.watched, c.group.lower(), c.name.lower()))
    return entries, parse_time(data.get("generated")), skipped


def fetch(cfg: dict) -> tuple[list[Closing], datetime | None, Counter]:
    try:
        raw = http_get(cfg["closings"]["url"], cfg["nws"]["user_agent"], accept="application/json")
    except SourceError as exc:
        if "HTTP Error 404" in str(exc):
            # The WLOS page itself treats a missing file as "no closings at this time".
            return [], None, Counter()
        raise
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SourceError("WLOS closings feed returned invalid JSON") from exc
    return parse(data, cfg)
