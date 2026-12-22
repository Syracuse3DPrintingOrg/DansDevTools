"""What each tag of a stack gets: the same thing, a number that counts up, or a row of a CSV file."""

from __future__ import annotations

import csv
import io
import re
import uuid

from . import ndef

HOLE = re.compile(r"\{([^{}]{1,60})\}")
MOST_ROWS, MOST_COLUMNS, MOST_BYTES = 2000, 40, 1_000_000


class RowsError(ValueError):
    """A sentence for the screen."""


def parse(data: bytes) -> dict:
    """{"columns", "rows"} of a CSV file with a line of names on top."""
    if len(data) > MOST_BYTES:
        raise RowsError("That file is too big for a list of tags. 1 MB is the most.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    if "\0" in text:
        raise RowsError("That is not a CSV file. Save the sheet as CSV first.")
    first = text.split("\n", 1)[0]
    mark = max(",;\t", key=first.count)
    try:
        table = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=mark) if any(c.strip() for c in r)]
    except csv.Error:
        raise RowsError("That file could not be read as CSV. Save the sheet as CSV again.") from None
    if len(table) < 2:
        raise RowsError("There are no rows in that file. The first line holds the names of the columns, and each line after it is one tag.")
    if len(table) - 1 > MOST_ROWS:
        raise RowsError(f"That file has {len(table) - 1} rows. {MOST_ROWS} is the most for one stack.")
    columns, seen = [], set()
    for i, name in enumerate(table[0][:MOST_COLUMNS]):
        name = re.sub(r"[{}\s]+", " ", name).strip()[:40] or f"Column {i + 1}"
        while name.lower() in seen:
            name += " 2"
        seen.add(name.lower())
        columns.append(name)
    return {"columns": columns, "rows": [[c.strip()[:900] for c in r[:MOST_COLUMNS]] + [""] * (len(columns) - len(r)) for r in table[1:]]}


class Plan:
    """The content of tag number i, from 0. how: same, count or rows."""

    def __init__(self, kind: str, values: dict, how: str = "same", start: int = 1, step: int = 1, digits: int = 1,
                 table: dict | None = None, names: str = "") -> None:
        self.kind, self.values, self.how, self.start, self.step, self.digits, self.table, self.names = kind, values, how, start, step, digits, table, names
        if how not in ("same", "count", "rows"):
            raise RowsError("Choose what goes on each tag.")
        if how == "rows" and not table:
            raise RowsError("Choose the CSV file first.")
        holes = {h.strip().lower() for v in values.values() if isinstance(v, str) for h in HOLE.findall(v)} if how != "same" else set()
        if how == "count" and not holes & {"n", "id"}:
            raise RowsError("Put {n} where the number goes, as in https://example.com/bin/{n}.")
        if how == "rows":
            columns = {c.lower() for c in table["columns"]}
            if not holes & columns:
                raise RowsError("Put a column's name in braces where its value goes, as in {" + table["columns"][0] + "}.")
            wrong = holes - columns - {"n", "id"}
            if wrong:
                raise RowsError("There is no column called " + sorted(wrong)[0] + " in that file.")

    @property
    def total(self) -> int | None:
        return len(self.table["rows"]) if self.how == "rows" else None

    def _fill(self, text: str, i: int) -> str:
        row = {c.lower(): v for c, v in zip(self.table["columns"], self.table["rows"][i])} if self.how == "rows" else {}
        number = str(self.start + i * self.step).zfill(self.digits)

        def one(m: re.Match) -> str:
            key = m[1].strip().lower()
            if key in row:
                return row[key]
            return number if key == "n" else str(uuid.uuid4()) if key == "id" else m[0]
        return HOLE.sub(one, text)

    def item(self, i: int) -> dict:
        """{"n", "message", "what", "name"}, or RowsError with what is wrong with this one."""
        if self.how == "same":
            values = self.values
        else:
            values = {k: self._fill(v, i) if isinstance(v, str) else v for k, v in self.values.items()}
        try:
            message = ndef.compose(self.kind, values)
        except ndef.NdefError as err:
            raise RowsError(f"Tag {i + 1}: {err}" if self.how != "same" else str(err)) from None
        name = self._fill(self.names, i)[:60] if self.how != "same" else self.names[:60]
        return {"n": i + 1, "message": message, "what": ndef.headline([ndef.words(r) for r in ndef.decode(message)]), "name": name}

    def check(self) -> dict:
        """The first few, and the longest: what is wrong shows before the first tag is touched."""
        if self.how == "count" and (self.step == 0 or self.start < 0):
            raise RowsError("Count from 0 or more, and by at least 1.")
        n = self.total or (1 if self.how == "same" else 200)
        items = [self.item(i) for i in range(n)]
        return {"first": [{"n": x["n"], "what": x["what"], "name": x["name"], "bytes": len(x["message"])} for x in items[:3]],
                "bytes": max(len(x["message"]) for x in items), "total": self.total}
