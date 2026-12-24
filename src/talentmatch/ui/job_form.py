"""The rules behind the job form. Does not import Streamlit."""

from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from talentmatch.core.models import JobRubric, Weights

SKILL, NEED, ALIASES = "Skill", "Need", "Also counts as"
COLUMNS = [SKILL, NEED, ALIASES]
MUST, NICE = "Must-have", "Nice-to-have"


class SkillLists(NamedTuple):
    must_have: list[str]
    nice_to_have: list[str]
    aliases: dict[str, list[str]]


def skill_rows(rubric: JobRubric) -> list[dict[str, str]]:
    """One table row per skill. Changing its "Need" moves it between the two lists."""
    needs = [(name, MUST) for name in rubric.must_have_skills]
    needs += [(name, NICE) for name in rubric.nice_to_have_skills]
    return [
        {SKILL: name, NEED: need, ALIASES: ", ".join(rubric.skill_aliases.get(name, []))}
        for name, need in needs
    ]


def skills_from_rows(rows: Iterable[Mapping[str, Any]]) -> SkillLists:
    """Read the edited table: no blanks and no repeats, ignoring case.

    A repeated skill keeps its first spelling, all its aliases, and counts as a must-have if any of
    its rows says so. A row without a "Need" is a must-have, as in a job description.
    """
    names: dict[str, str] = {}
    must: set[str] = set()
    aliases: dict[str, dict[str, str]] = {}
    for row in rows:
        name = _text(row.get(SKILL))
        if not name:
            continue
        key = name.casefold()
        names.setdefault(key, name)
        if row.get(NEED) != NICE:
            must.add(key)
        others = aliases.setdefault(key, {})
        for alias in map(_text, _text(row.get(ALIASES)).split(",")):
            if alias and alias.casefold() != key:
                others.setdefault(alias.casefold(), alias)
    return SkillLists(
        must_have=[name for key, name in names.items() if key in must],
        nice_to_have=[name for key, name in names.items() if key not in must],
        aliases={names[key]: list(others.values()) for key, others in aliases.items()},
    )


def slider_values(weights: Weights) -> dict[str, int]:
    return {name: round(100 * value) for name, value in weights.model_dump().items()}


def weights_from_sliders(sliders: Mapping[str, int], saved: Weights) -> Weights | None:
    """Normalise the sliders to 1.0, or return None if all of them are zero.

    Sliders hold whole percents. Untouched ones give back the saved weights exactly, or opening
    and saving a job would shift every score a little.
    """
    if dict(sliders) == slider_values(saved):
        return saved
    return Weights(**sliders) if any(sliders.values()) else None


def lines(text: str) -> list[str]:
    return [line for line in map(_text, text.splitlines()) if line]


def _text(value: Any) -> str:
    """An empty table cell is None or NaN."""
    return " ".join(value.split()) if isinstance(value, str) else ""
