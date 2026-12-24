"""Stand-ins for Supabase and the LLM. They record calls and never touch the network."""

from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel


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


class FakeLLM:
    """Gives a fixed reply, or raises a fixed error, and records what it was asked."""

    def __init__(self, reply: dict[str, Any] | Exception) -> None:
        self.calls: list[SimpleNamespace] = []
        self._reply = reply

    def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        self.calls.append(SimpleNamespace(system=system, user=user, schema=schema))
        if isinstance(self._reply, Exception):
            raise self._reply
        return schema.model_validate(self._reply)
