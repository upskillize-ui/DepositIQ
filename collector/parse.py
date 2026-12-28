"""Turn a bank's rate page into rows. Standard library only.

A page is used only if it has an ordinary HTML table with a tenure column and at least one rate column.
Anything that cannot be read for certain is skipped, never guessed.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

_UNIT = r"(years?|yrs?|months?|mths?|days?)"
_DURATION = re.compile(rf"(?:\d+\s*{_UNIT}\s*(?:and\s+)?)+", re.I)
_PART = re.compile(rf"(\d+)\s*{_UNIT}", re.I)
_RATE = re.compile(r"(?<![\d.])(\d{1,2}\.\d{1,2})\s*%?")
_TENURE_HEAD = re.compile(r"tenure|tenor|period|maturity|duration", re.I)
MAX_DAYS = 3650


def _days(text: str) -> int:
    total = 0
    for number, unit in _PART.findall(text):
        n, u = int(number), unit.lower()
        total += n * 365 if u.startswith("y") else round(n * 365 / 12) if u.startswith("m") else n
    return total


def tenure_to_days(text: str) -> tuple[int, int] | None:
    """'2 years 1 day to 3 years' -> (731, 1095). Returns None when the wording is not clear."""
    t = " ".join(text.replace("\u2013", "-").replace("\u2014", "-").split()).lower()
    t = t.replace("<", " less than ").replace(">", " above ")
    found = list(_DURATION.finditer(t))
    if not found or len(found) > 2:
        return None
    first = found[0]
    lo = _days(first.group())
    before = t[:first.start()]
    if re.search(r"above|more than|over\s*$", before) and len(found) == 2:
        lo += 1
    if len(found) == 1:
        if re.search(r"above|and more|onwards", t):
            return (lo + (1 if re.search(r"^\s*(above|more than)", t) else 0), MAX_DAYS)
        return (lo, lo)
    second = found[1]
    hi = _days(second.group())
    between = t[first.end():second.start()]
    if re.search(r"less than|below|under", between):
        hi -= 1
    if lo <= 0 or hi < lo or hi > MAX_DAYS:
        return None
    return (lo, hi)


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self._row, self._cell, self._depth = [], None, None, 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
            if self._depth == 1:
                self.tables.append([])
        elif tag == "tr" and self._depth == 1:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "table":
            self._depth = max(0, self._depth - 1)
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._depth == 1:
            if self._row:
                self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def tables(html: str) -> list[list[list[str]]]:
    parser = _Tables()
    parser.feed(html)
    return [t for t in parser.tables if t]


def rate_rows(html: str, base_category: str = "General") -> list[dict]:
    """Rows of {category, min_days, max_days, rate, wording} from the first table that reads as a rate table."""
    for table in tables(html):
        head_at = next((i for i, row in enumerate(table[:3]) if any(_TENURE_HEAD.search(c) for c in row)), None)
        if head_at is None:
            continue
        head = table[head_at]
        tenure_col = next(i for i, c in enumerate(head) if _TENURE_HEAD.search(c))
        senior_col = next((i for i, c in enumerate(head) if "senior" in c.lower() and "super" not in c.lower()), None)
        base_col = next((i for i, c in enumerate(head) if i not in (tenure_col, senior_col) and "senior" not in c.lower()
                         and re.search(r"general|regular|public|rate|interest|p\.?a", c, re.I)), None)
        out = []
        for row in table[head_at + 1:]:
            if len(row) <= tenure_col:
                continue
            span = tenure_to_days(row[tenure_col])
            if span is None:
                continue
            for col, category in ((base_col, base_category), (senior_col, "Senior")):
                if col is None or col >= len(row):
                    continue
                hit = _RATE.search(row[col])
                if hit and 1.0 <= float(hit.group(1)) <= 12.0:
                    out.append({"category": category, "min_days": span[0], "max_days": span[1],
                                "rate": float(hit.group(1)), "wording": row[tenure_col][:200]})
        if len(out) >= 3:              # a real rate table has several rows; fewer is likely a stray table
            return out
    return []
