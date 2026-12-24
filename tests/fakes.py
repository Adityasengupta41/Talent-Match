"""Stand-ins for Supabase and the LLM. They record calls and never touch the network."""

import copy
from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel
from supabase import StorageException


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

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)


class MemoryQuery:
    """One query against MemorySupabase. Applies its filters to the stored rows."""

    def __init__(self, client: "MemorySupabase", table: str) -> None:
        self._client = client
        self._table = table
        self._rows = client.tables[table]
        self._tests: list[Callable[[dict[str, Any]], bool]] = []
        self._negate = False
        self._limit: int | None = None
        self._write: Callable[[], None] | None = None
        self._columns = "*"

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

    def update(self, values: dict[str, Any]) -> "MemoryQuery":
        def write() -> None:
            for row in self._found():
                row.update(values)

        self._write = write
        self._client.writes.append((self._table, [values]))
        return self

    def upsert(self, rows: list[dict[str, Any]], on_conflict: str) -> "MemoryQuery":
        def write() -> None:
            keys = on_conflict.split(",")
            columns = {column for row in rows for column in row}
            for new in rows:
                old = next((r for r in self._rows if all(r[k] == new[k] for k in keys)), None)
                if old is None:
                    old = {"status": "new", "revealed_at": None}
                    self._rows.append(old)
                # As in PostgREST: a key that only some rows have becomes null in the others.
                old.update({column: new.get(column) for column in columns})
                old["updated_at"] = self._client.now.isoformat()  # a trigger, in the real database

        self._write = write
        self._client.writes.append((self._table, rows))
        return self

    def execute(self) -> SimpleNamespace:
        if self._client.error is not None:
            raise self._client.error
        if self._write:
            self._write()
            return SimpleNamespace(data=[])
        return SimpleNamespace(data=[self._pick(row) for row in self._found()[: self._limit]])

    def _found(self) -> list[dict[str, Any]]:
        return [row for row in self._rows if all(test(row) for test in self._tests)]

    def _pick(self, row: dict[str, Any]) -> dict[str, Any]:
        """Return the selected columns, `alias:column->>key` included."""
        picked = {}
        for column in self._columns.split(", "):
            alias, _, source = column.rpartition(":")
            name, _, key = source.partition("->>")
            value = (row[name] or {}).get(key) if key else row[name]
            picked[alias or name] = copy.deepcopy(value)
        return picked


class MemorySupabase:
    """Tables and files in memory. `writes` records what every update and upsert sent."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            name: [] for name in ("resumes", "jobs", "applications", "matches")
        }
        self.files: dict[str, bytes] = {}
        self.writes: list[tuple[str, list[dict[str, Any]]]] = []
        self.downloads: list[str] = []
        self.error: Exception | None = None
        self.now = datetime(2026, 12, 24, tzinfo=UTC)
        self.storage = SimpleNamespace(from_=lambda bucket: self)

    def table(self, name: str) -> MemoryQuery:
        return MemoryQuery(self, name)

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
