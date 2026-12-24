from pathlib import Path
from typing import Any

import pymupdf
import pytest
from fakes import FakeLLM
from pydantic import BaseModel
from test_pipeline import hiding_pdf

from talentmatch import cli
from talentmatch.config import SettingsError
from talentmatch.core.embeddings import Embedder
from talentmatch.core.llm import LLMUnavailable, NotesReply
from talentmatch.core.parsing import JobReply, ResumeReply


class ReadingLLM(FakeLLM):
    """Gives a resume every known word it holds as a skill, and no verdicts."""

    def __init__(self, *, down: bool = False) -> None:
        super().__init__({})
        self.down = down

    def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        super_reply = self._answer(user, schema)
        self.calls.append(schema)
        if self.down:
            raise LLMUnavailable("down")
        return schema.model_validate(super_reply)

    def _answer(self, user: str, schema: type[BaseModel]) -> dict[str, Any]:
        known = [word for word in ("triage", "suturing") if word in user]
        if schema is NotesReply:
            return {"notes": []}
        if schema is JobReply:
            skills = [{"name": word, "is_tool": False, "aliases": []} for word in known]
            return {
                "title": "Ward nurse",
                "must_have_skills": skills,
                "nice_to_have_skills": [],
                "min_years_experience": 0,
                "internships_count": False,
                "required_education_level": "none",
                "location": None,
                "deal_breakers": [],
            }
        assert schema is ResumeReply
        personal = {"name": None, "email": None, "phone": None, "location": None}
        return {
            "personal": personal | {"links": [], "colleges": []},
            "skill_lists": [],
            "used_skills": [
                {"name": word, "evidence": [{"quote": word, "section": "experience"}]}
                for word in known
            ],
            "work_periods": [],
            "stated_years_experience": 0,
            "education_level": "none",
            "education_in_progress": False,
            "titles": [],
            "summary": "",
        }


def write_pdf(path: Path, text: str) -> None:
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        path.write_bytes(document.tobytes())


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "jd.txt").write_text("We need triage and suturing", encoding="utf-8")
    resumes = tmp_path / "resumes"
    resumes.mkdir()
    write_pdf(resumes / "a_weak.pdf", "Knows triage")
    write_pdf(resumes / "b_strong.pdf", "Knows triage and suturing")
    (resumes / "~$open.docx").write_bytes(b"lock file")
    (resumes / "notes.txt").write_text("not a resume", encoding="utf-8")
    return tmp_path


def run(folder: Path, llm: ReadingLLM) -> int:
    embedder = Embedder(lambda: pytest.fail("one-word skills need no model"))
    return cli.rank(folder / "jd.txt", folder / "resumes", llm, embedder, folder / "cache")


def test_rank_prints_the_best_first_with_gaps_verdicts_and_calls(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(folder, ReadingLLM()) == 0
    output = capsys.readouterr().out
    lines = [" ".join(line.split()) for line in output.splitlines()]
    assert "1 b_strong.pdf 100.00 Apply -" in lines
    assert "2 a_weak.pdf 56.25 Stretch suturing" in lines
    assert "Strong fit (100/100): has 2 of 2 must-haves." in lines
    assert "LLM calls: 4" in lines
    assert "notes.txt" not in output
    assert "~$" not in output


def test_rank_lists_what_the_health_checks_found(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / "resumes" / "c_hiding.pdf").write_bytes(hiding_pdf("Knows triage"))
    run(folder, ReadingLLM())
    output = capsys.readouterr().out
    _, _, found = output.partition("c_hiding.pdf: parse confidence")
    assert "Hidden text found" in found and "Text aimed at AI screeners" in found
    assert "hidden text was found and ignored" in output


def test_a_second_run_parses_nothing_again(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, ReadingLLM())
    first = capsys.readouterr().out
    llm = ReadingLLM()
    assert run(folder, llm) == 0
    assert llm.calls == [NotesReply]
    assert capsys.readouterr().out.replace("calls: 1", "calls: 4") == first
    assert len(list((folder / "cache").glob("*.json"))) == 2


def test_a_marker_from_notepad_is_not_part_of_the_job_text(folder: Path) -> None:
    run(folder, ReadingLLM())
    text = (folder / "jd.txt").read_text(encoding="utf-8")
    (folder / "jd.txt").write_text(text, encoding="utf-8-sig")
    llm = ReadingLLM()
    run(folder, llm)
    assert llm.calls == [NotesReply]


def test_a_damaged_cache_file_is_parsed_again(folder: Path) -> None:
    run(folder, ReadingLLM())
    next((folder / "cache").glob("*.json")).write_text("{", encoding="utf-8")
    llm = ReadingLLM()
    assert run(folder, llm) == 0
    assert llm.calls == [ResumeReply, NotesReply]


def test_unreadable_files_are_listed_and_the_rest_is_ranked(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_pdf(folder / "resumes" / "scan.pdf", "")
    assert run(folder, ReadingLLM()) == 1
    output = capsys.readouterr().out
    assert "NOT RANKED, 1 files" in output
    assert "scan.pdf: This PDF has no readable text" in output
    assert "b_strong.pdf" in output


def test_a_failed_parse_is_not_cached(folder: Path) -> None:
    assert run(folder, ReadingLLM(down=True)) == 1
    assert not (folder / "cache").exists()


@pytest.mark.parametrize("missing", ["jd.txt", "resumes"])
def test_missing_input_gives_a_message(
    folder: Path, missing: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / missing).rename(folder / "elsewhere")
    llm = ReadingLLM()
    assert run(folder, llm) == 1
    assert missing in capsys.readouterr().out
    assert llm.calls == []


def test_the_command_passes_its_arguments_on(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []
    monkeypatch.setattr(cli, "get_llm", lambda: "llm")
    monkeypatch.setattr(cli, "get_embedder", lambda: "embedder")
    monkeypatch.setattr(cli, "rank", lambda *arguments: seen.append(arguments) or 0)
    assert cli.main(["rank", "--jd", "a.txt", "--resumes", "b"]) == 0
    assert seen == [(Path("a.txt"), Path("b"), "llm", "embedder")]


def test_missing_settings_give_a_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing() -> None:
        raise SettingsError("Check these settings in .env: GROQ_API_KEY (missing)")

    monkeypatch.setattr(cli, "get_llm", missing)
    assert cli.main(["rank", "--jd", "a.txt", "--resumes", "b"]) == 1
    assert "GROQ_API_KEY (missing)" in capsys.readouterr().out
