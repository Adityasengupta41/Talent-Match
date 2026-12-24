"""Stand-ins for Supabase and the LLM. They record calls and never touch the network."""

import copy
import itertools
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel
from supabase import PostgrestAPIError, StorageException


class FakeQuery:
    def __init__(self, client: "FakeSupabase", table: str) -> None:
        self._client = client
        self._call: dict[str, Any] = {"table": table, "action": "select", "filters": {}}

    def select(self, columns: str) -> "FakeQuery":
        return self

    def update(self, values: dict[str, Any]) -> "FakeQuery":
        self._call |= {"action": "update", "values": values}
        return self

    def eq(self, column: str, value: Any) -> "FakeQuery":
        self._call["filters"][column] = value
        return self

    def limit(self, size: int) -> "FakeQuery":
        return self

    def execute(self) -> SimpleNamespace:
        self._client.queries.append(self._call)
        if self._client.query_error is not None:
            raise self._client.query_error
        return SimpleNamespace(data=self._client.rows)


class FakeAuth:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.error: Exception | None = None
        self.session: SimpleNamespace | None = None
        self.gives_session = True
        self.admin = SimpleNamespace(create_user=lambda body: self._record("create_user", body))

    def _record(self, name: str, body: Any) -> None:
        self.calls.append((name, body))
        if self.error is not None:
            raise self.error

    def _log_in(self, email: str) -> SimpleNamespace:
        if self.gives_session:
            user = SimpleNamespace(id=f"id-of-{email}", email=email)
            self.session = SimpleNamespace(user=user)
        return SimpleNamespace(session=self.session)

    def sign_up(self, body: dict[str, Any]) -> SimpleNamespace:
        self._record("sign_up", body)
        return self._log_in(body["email"])

    def sign_in_with_password(self, body: dict[str, Any]) -> SimpleNamespace:
        self._record("sign_in", body)
        return self._log_in(body["email"])

    def sign_out(self, options: dict[str, str]) -> None:
        self._record("sign_out", options)

    def get_session(self) -> SimpleNamespace | None:
        self._record("get_session", None)
        return self.session


class FakeSupabase:
    current: "FakeSupabase"  # the one that app tests hand to newly built clients

    def __init__(self, role: str = "candidate", full_name: str = "Asha Rao") -> None:
        self.auth = FakeAuth()
        self.queries: list[dict[str, Any]] = []
        self.query_error: Exception | None = None
        self.rows: list[dict[str, Any]] = [{"role": role, "full_name": full_name}]
        self.memory = MemorySupabase()  # every table except profiles, and the files
        self.storage = self.memory.storage

    def table(self, name: str) -> "FakeQuery | MemoryQuery":
        return FakeQuery(self, name) if name == "profiles" else MemoryQuery(self.memory, name)


class MemoryQuery:
    """One query against MemorySupabase. Applies its filters to the stored rows."""

    def __init__(self, client: "MemorySupabase", table: str) -> None:
        self._client = client
        self._table = table
        self._rows = client.tables[table]
        self._tests: list[Callable[[dict[str, Any]], bool]] = []
        self._negate = False
        self._limit: int | None = None
        self._write: Callable[[], list[dict[str, Any]]] | None = None
        self._columns = "*"
        self._order: tuple[str, bool] | None = None

    def select(self, columns: str) -> "MemoryQuery":
        self._columns = columns
        return self

    def eq(self, column: str, value: Any) -> "MemoryQuery":
        self._tests.append(lambda row: row.get(column) == value)
        return self

    def in_(self, column: str, values: list[Any]) -> "MemoryQuery":
        self._tests.append(lambda row: row.get(column) in values)
        return self

    @property
    def not_(self) -> "MemoryQuery":
        self._negate = True
        return self

    def is_(self, column: str, value: None) -> "MemoryQuery":
        wanted, self._negate = not self._negate, False
        self._tests.append(lambda row: (row.get(column) is None) is wanted)
        return self

    def limit(self, size: int) -> "MemoryQuery":
        self._limit = size
        return self

    def order(self, column: str, *, desc: bool = False) -> "MemoryQuery":
        self._order = (column, desc)
        return self

    def insert(self, row: dict[str, Any]) -> "MemoryQuery":
        def write() -> list[dict[str, Any]]:
            self._client.check_unique(self._table, row)
            new = self._client.defaults(self._table) | row
            self._rows.append(new)
            return [new]

        self._write = write
        self._client.writes.append((self._table, [row]))
        return self

    def delete(self) -> "MemoryQuery":
        def write() -> list[dict[str, Any]]:
            gone = self._found()
            self._rows[:] = [row for row in self._rows if row not in gone]
            if self._table == "resumes":
                ids = [row["id"] for row in gone]
                matches = self._client.tables["matches"]
                matches[:] = [match for match in matches if match["resume_id"] not in ids]
            return gone

        self._write = write
        return self

    def update(self, values: dict[str, Any]) -> "MemoryQuery":
        def write() -> list[dict[str, Any]]:
            found = self._found()
            if "revealed_at" in values:
                self._client.guard_reveal(found)
            for row in found:
                row.update(values)
            return found

        self._write = write
        self._client.writes.append((self._table, [values]))
        return self

    def upsert(self, rows: list[dict[str, Any]], on_conflict: str) -> "MemoryQuery":
        def write() -> list[dict[str, Any]]:
            keys = on_conflict.split(",")
            columns = {column for row in rows for column in row}
            for new in rows:
                old = next((r for r in self._rows if all(r[k] == new[k] for k in keys)), None)
                if old is None:
                    old = self._client.defaults("matches")
                    self._rows.append(old)
                # As in PostgREST: a key that only some rows have becomes null in the others.
                old.update({column: new.get(column) for column in columns})
                old["updated_at"] = self._client.now.isoformat()  # a trigger, in the real database
            return rows

        self._write = write
        self._client.writes.append((self._table, rows))
        return self

    def execute(self) -> SimpleNamespace:
        if self._client.error is not None:
            raise self._client.error
        if self._write:
            return SimpleNamespace(data=copy.deepcopy(self._write()))
        rows = self._found()
        if self._order:
            column, desc = self._order
            rows.sort(key=lambda row: row[column], reverse=desc)
        return SimpleNamespace(data=[self._pick(row) for row in rows[: self._limit]])

    def _found(self) -> list[dict[str, Any]]:
        return [row for row in self._rows if all(test(row) for test in self._tests)]

    def _pick(self, row: dict[str, Any], columns: str | None = None) -> dict[str, Any]:
        """Return the selected columns, `alias:column->>key` and `other_table(...)` included."""
        picked = {}
        for column in re.findall(r"[^,\s(]+(?:\([^)]*\))?", columns or self._columns):
            if "(" in column:
                table, _, inner = column.rstrip(")").partition("(")
                picked[table] = self._embedded(row, table, inner)
                continue
            alias, _, source = column.rpartition(":")
            name, *keys = re.split("->>?", source)
            value = row[name]
            for key in keys:
                value = (value or {}).get(key)
            picked[alias or name] = copy.deepcopy(value)
        return picked

    def _embedded(self, row: dict[str, Any], table: str, inner: str) -> Any:
        related = self._client.tables[table]
        if inner == "count":
            return [{"count": sum(1 for r in related if r["job_id"] == row["id"])}]
        parent = next(r for r in related if r["id"] == row[f"{table.rstrip('s')}_id"])
        return self._pick(parent, inner)


class MemorySupabase:
    """Tables and files in memory. `writes` records what every update and upsert sent."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            name: [] for name in ("resumes", "jobs", "applications", "matches")
        }
        self.files: dict[str, bytes] = {}
        self.writes: list[tuple[str, list[dict[str, Any]]]] = []
        self.downloads: list[str] = []
        self.signed: list[tuple[str, int]] = []
        self.error: Exception | None = None
        self.user_id = "id-of-asha@example.com"  # who `auth.uid()` is in the real database
        self.now = datetime(2026, 12, 24, tzinfo=UTC)
        self.storage = SimpleNamespace(from_=lambda bucket: self)
        self._numbers = itertools.count(1)

    def table(self, name: str) -> MemoryQuery:
        return MemoryQuery(self, name)

    def defaults(self, table: str) -> dict[str, Any]:
        """The values the database fills in for a new row. Each row is one second newer."""
        number = next(self._numbers)
        created = (self.now + timedelta(seconds=number)).isoformat()
        row: dict[str, Any] = {"id": f"{table}-{number}", "created_at": created}
        if table == "resumes":
            row |= {"raw_text": None, "parsed": None, "embedding": None, "health": None}
        elif table == "jobs":
            row |= {"is_open": True, "blind_mode": False, "recruiter_id": self.user_id}
        elif table == "matches":
            row |= {"status": "new", "revealed_at": None}
        return row

    def guard_reveal(self, matches: list[dict[str, Any]]) -> None:
        """The trigger `matches_guard_reveal`."""
        for row in matches:
            if row["status"] != "shortlisted" or row["revealed_at"] is not None:
                raise PostgrestAPIError({"code": "P0001", "message": "raw detail"})

    def check_unique(self, table: str, row: dict[str, Any]) -> None:
        keys = ("candidate_id", "job_id")
        if table == "applications" and any(
            all(old[key] == row[key] for key in keys) for old in self.tables[table]
        ):
            raise PostgrestAPIError({"code": "23505", "message": "duplicate key"})

    def upload(self, path: str, data: bytes, options: dict[str, str]) -> None:
        if self.error is not None:
            raise self.error
        self.files[path] = data

    def remove(self, paths: list[str]) -> None:
        for path in paths:
            self.files.pop(path, None)

    def create_signed_url(self, path: str, seconds: int) -> dict[str, str]:
        self.signed.append((path, seconds))
        return {"signedURL": f"https://example.supabase.co/{path}?token=t"}

    def download(self, path: str) -> bytes:
        self.downloads.append(path)
        if path not in self.files:
            raise StorageException("not found")
        return self.files[path]


class FakeLLM:
    """Gives a fixed reply, or raises a fixed error, and records what it was asked."""

    def __init__(self, reply: dict[str, Any] | Exception) -> None:
        self.calls: list[SimpleNamespace] = []
        self._reply = reply

    @property
    def requests_sent(self) -> int:
        return len(self.calls)

    def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        self.calls.append(SimpleNamespace(system=system, user=user, schema=schema))
        if isinstance(self._reply, Exception):
            raise self._reply
        return schema.model_validate(self._reply)
