import ast
from pathlib import Path

import pytest
from fakes import FakeSupabase
from supabase import AuthApiError

from talentmatch.config import PROJECT_ROOT
from talentmatch.db.admin import AdminRepo

ADMIN_MODULE = "talentmatch.db.admin"


def test_create_user_is_confirmed_and_has_metadata() -> None:
    fake = FakeSupabase()
    assert AdminRepo(fake).create_user("a@example.com", "pw-value", "recruiter", "Asha") is True
    body = {
        "email": "a@example.com",
        "password": "pw-value",
        "email_confirm": True,
        "user_metadata": {"role": "recruiter", "full_name": "Asha"},
    }
    assert fake.auth.calls == [("create_user", body)]
    assert fake.queries == []


def test_create_user_accepts_an_existing_email_but_no_other_error() -> None:
    fake = FakeSupabase()
    fake.auth.error = AuthApiError("exists", 422, "email_exists")
    assert AdminRepo(fake).create_user("a@example.com", "pw-value", "recruiter", "Asha") is False
    fake.auth.error = AuthApiError("no", 403, "not_admin")
    with pytest.raises(AuthApiError):
        AdminRepo(fake).create_user("a@example.com", "pw-value", "recruiter", "Asha")


def test_create_user_refuses_an_unknown_role() -> None:
    fake = FakeSupabase()
    with pytest.raises(ValueError, match="role must be"):
        AdminRepo(fake).create_user("a@example.com", "pw-value", "admin", "Asha")
    assert fake.auth.calls == []


def reaches_admin(source: str) -> bool:
    """True if the code imports the admin module, or names it in a string or attribute."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "", *(f"{node.module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, ast.Attribute):
            names = [ast.unparse(node)]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names = [node.value]
        else:
            continue
        if ADMIN_MODULE in names:
            return True
    return False


@pytest.mark.parametrize(
    "source",
    [
        "import talentmatch.db.admin",
        "import talentmatch.db.admin as a",
        "from talentmatch.db import admin",
        "from talentmatch.db import data, admin as a",
        "from talentmatch.db.admin import AdminRepo",
        "def f():\n    from talentmatch.db.admin import AdminRepo",
        "import importlib\nimportlib.import_module('talentmatch.db.admin')",
        "import talentmatch.db\ntalentmatch.db.admin.get_admin_repo()",
    ],
)
def test_scan_catches_every_way_to_import_admin(source: str) -> None:
    assert reaches_admin(source)


def test_scan_allows_the_data_module() -> None:
    assert not reaches_admin(
        "from talentmatch.db.data import Data\nfrom talentmatch.db import data"
    )


def pages_reaching_admin(folder: Path) -> list[Path]:
    return [p for p in folder.rglob("*.py") if reaches_admin(p.read_text(encoding="utf-8"))]


def test_scan_looks_in_subfolders(tmp_path: Path) -> None:
    page = tmp_path / "pages" / "bad.py"
    page.parent.mkdir()
    page.write_text("from talentmatch.db import admin", encoding="utf-8")
    assert pages_reaching_admin(tmp_path) == [page]


def test_no_page_imports_the_admin_module() -> None:
    assert pages_reaching_admin(PROJECT_ROOT / "app") == []
