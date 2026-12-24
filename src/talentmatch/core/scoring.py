"""Every number and label the app shows. No network, no database, no language model."""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from talentmatch.core.embeddings import Embedder
from talentmatch.core.models import (
    CandidateProfile,
    ComponentScores,
    EducationLevel,
    Evidence,
    JobRubric,
    Label,
    MatchedSkill,
    MatchMethod,
    MatchResult,
    Skill,
    Weights,
    WorkPeriod,
)

# Raise this with every change that can alter a result. Stored matches are then scored again.
SCORING_VERSION = "5"


@dataclass(frozen=True)
class ScoringConfig:
    # Calibrated in tests/test_calibration.py. Lower values match more synonyms, but also claim
    # skills the candidate lacks, because each job skill takes the best of all their skills.
    match_threshold: float = 0.75
    phrase_min_words: int = 2
    must_have_weight: int = 2
    missing_must_have_factor: float = 0.75
    # A similar phrase is weaker proof than the name: half the credit, half the penalty.
    similar_credit: float = 0.5
    similar_must_have_factor: float = 0.875
    listed_credit: float = 0.5  # for a skill that is only listed; the must-have penalty stays off
    one_level_below: float = 0.5
    internship_share: float = 0.5  # of a month at work, unless the job counts internships in full
    apply_from: float = 75.0
    stretch_from: float = 50.0
    # A quote is a list if it has this many items and this share of its words is in short ones.
    list_min_items: int = 3
    list_item_max_words: int = 3
    list_min_share: float = 0.7


CONFIG = ScoringConfig()
LIST_SECTIONS = frozenset(["skills", "courses", "certifications"])
YEAR_MONTH = re.compile(r"(\d{4})(?:-(\d{1,2}))?")
SEPARATORS = re.compile(r"[\s\-\u2010-\u2015_/]+")
GENERIC_ENDINGS = frozenset(
    [
        "development",
        "programming",
        "database",
        "databases",
        "language",
        "framework",
        "library",
        "tools",
        "software",
        "certificate",
        "certification",
        "course",
    ]
)
VENDORS = frozenset(["adobe", "microsoft", "ms", "google", "amazon", "apache", "oracle"])


def score(
    profile: CandidateProfile,
    rubric: JobRubric,
    weights: Weights,
    embedder: Embedder,
    blind_mode: bool = False,
) -> MatchResult:
    """Score one resume against one job. `blind_mode` changes the inputs hash and no number."""
    wanted = rubric.must_have_skills + rubric.nice_to_have_skills
    proven = [skill for skill in profile.skills if not skill.learning]
    learning = [skill for skill in profile.skills if skill.learning]
    matches = _match(wanted, rubric.skill_aliases, proven, embedder)
    learning_matches = _match(wanted, rubric.skill_aliases, learning, embedder)
    missing_must = [skill for skill in rubric.must_have_skills if skill not in matches]
    missing_nice = [skill for skill in rubric.nice_to_have_skills if skill not in matches]

    components = ComponentScores(
        skills=_skills_component(rubric, matches),
        experience=_experience_component(
            years_of_experience(profile, rubric.internships_count), rubric.min_years_experience
        ),
        education=_education_component(profile.education_level, rubric.required_education_level),
    )
    multiplier = _must_have_multiplier(rubric, matches)
    weighted = (
        weights.skills * components.skills
        + weights.experience * components.experience
        + weights.education * components.education
    )
    total = round(100 * weighted * multiplier, 2)
    return MatchResult(
        score=total,
        label=label_for(total),
        components=components,
        must_have_multiplier=multiplier,
        matched_skills=list(matches.values()),
        missing_must_have=missing_must,
        missing_nice_to_have=missing_nice,
        learning_overlap=[s for s in wanted if s in learning_matches and s not in matches],
        job_lists_no_skills=not wanted,
        education_in_progress=profile.education_in_progress,
        inputs_hash=inputs_hash(profile, rubric, weights, blind_mode),
    )


def label_for(total: float) -> Label:
    if total >= CONFIG.apply_from:
        return "Apply"
    return "Stretch" if total >= CONFIG.stretch_from else "Skip"


def inputs_hash(
    profile: CandidateProfile, rubric: JobRubric, weights: Weights, blind_mode: bool = False
) -> str:
    """Identify everything a result and its verdict depend on, so unchanged pairs can be skipped."""
    inputs = [
        SCORING_VERSION,
        *(part.model_dump(mode="json") for part in (profile, rubric, weights)),
        # Only when it is on, or the matches of every other job would be written again.
        *(["blind"] if blind_mode else []),
    ]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def _match(
    wanted: Sequence[str],
    aliases: Mapping[str, Sequence[str]],
    skills: Sequence[Skill],
    embedder: Embedder,
) -> dict[str, MatchedSkill]:
    """Map each job skill to a candidate skill: by name, else by alias, else by a similar phrase."""
    owned = [(spelling, skill) for skill in skills for spelling in _spellings(skill.name)]
    by_name: dict[str, Skill] = {}
    for spelling, skill in owned:
        by_name.setdefault(normalise_name(spelling), skill)
    named = {name: _match_by_name([name, *aliases.get(name, [])], by_name) for name in wanted}
    # A skill the job itself names is not proof of another one: B2B sales does not show SaaS sales.
    taken = {match.matched_to for match in named.values() if match}
    phrases = [(s, skill) for s, skill in owned if _is_phrase(s) and skill.name not in taken]

    similar = _match_by_phrase([name for name in wanted if not named[name]], phrases, embedder)
    matches = {name: named[name] or similar.get(name) for name in wanted}
    return {name: match for name, match in matches.items() if match}


def _match_by_name(names: Sequence[str], by_name: Mapping[str, Skill]) -> MatchedSkill | None:
    """`names` holds the job skill first, then its aliases."""
    for name in names:
        for spelling in _spellings(name):
            skill = by_name.get(normalise_name(spelling))
            if skill:
                method = "exact" if name == names[0] else "alias"
                return _matched_skill(names[0], name, skill, method)
    return None


def _match_by_phrase(
    names: Sequence[str], phrases: Sequence[tuple[str, Skill]], embedder: Embedder
) -> dict[str, MatchedSkill]:
    """Compare meanings, for phrases only: the model finds "Java" and "Python" nearly the same.

    Aliases stay out of this. Each one more is a new chance of a loose match, such as "machine
    vision", an alias of computer vision, with "machine learning".

    The closest pair goes first, and each candidate skill is used once: "first aid" cannot stand
    for both wound care and life support.
    """
    wanted = [(spelling, name) for name in names for spelling in _spellings(name)]
    wanted = [(spelling, name) for spelling, name in wanted if _is_phrase(spelling)]
    if not wanted or not phrases:
        return {}
    similarities = (
        embedder.embed([s for s, _ in wanted]) @ embedder.embed([s for s, _ in phrases]).T
    )
    matches: dict[str, MatchedSkill] = {}
    used: set[str] = set()
    for position in np.argsort(-similarities, axis=None, kind="stable"):
        row, column = np.unravel_index(position, similarities.shape)
        similarity = float(similarities[row, column])
        if similarity < CONFIG.match_threshold:
            break
        name, skill = wanted[row][1], phrases[column][1]
        if name not in matches and skill.name not in used:
            matches[name] = _matched_skill(name, name, skill, "phrase", similarity)
            used.add(skill.name)
    return matches


def _matched_skill(
    wanted: str, via: str, skill: Skill, method: MatchMethod, similarity: float | None = None
) -> MatchedSkill:
    evidence = best_evidence(skill)
    return MatchedSkill(
        skill=wanted,
        matched_to=skill.name,
        method=method,
        alias=via if via != wanted else None,
        similarity=None if similarity is None else round(similarity, 3),
        quote=evidence.quote,
        section=evidence.section,
        demonstrated=is_demonstrated(skill),
    )


def normalise_name(name: str) -> str:
    """The form in which all names are compared: "Adobe Photoshop" and "photoshop" are equal.

    Ignores case, spacing, dashes, slashes and end punctuation. C, C++ and C# stay apart.
    """
    plain = " ".join(SEPARATORS.split(name.casefold())).strip(" .,;:")
    return " ".join(_core_words(plain))


def _core_words(name: str) -> list[str]:
    """Drop generic words at the end and a vendor at the start, but never the last word left."""
    words = name.casefold().split()
    while len(words) > 1 and words[-1] in GENERIC_ENDINGS:
        words.pop()
    return words[1:] if len(words) > 1 and words[0] in VENDORS else words


def _is_phrase(name: str) -> bool:
    """Count core words only, or "Java development" would be compared with "JavaScript tools"."""
    return len(_core_words(name)) >= CONFIG.phrase_min_words


def _spellings(name: str) -> list[str]:
    """Split "Retrieval-Augmented Generation (RAG)", so that "RAG" alone is recognised too."""
    parts = re.fullmatch(r"(.+?)\s*\((.+)\)", name)
    if parts and any(part.isupper() for part in parts.groups()):
        return [name, *parts.groups()]
    return [name]


def _skills_component(rubric: JobRubric, matches: Mapping[str, MatchedSkill]) -> float:
    def credit(name: str) -> float:
        if name not in matches:
            return 0.0
        similar = CONFIG.similar_credit if matches[name].similar_to else 1.0
        return similar * (1.0 if matches[name].demonstrated else CONFIG.listed_credit)

    must, nice = rubric.must_have_skills, rubric.nice_to_have_skills
    if not must + nice:
        return 1.0
    earned = CONFIG.must_have_weight * sum(map(credit, must)) + sum(map(credit, nice))
    return earned / (CONFIG.must_have_weight * len(must) + len(nice))


def _must_have_multiplier(rubric: JobRubric, matches: Mapping[str, MatchedSkill]) -> float:
    multiplier = 1.0
    for name in rubric.must_have_skills:
        if name not in matches:
            multiplier *= CONFIG.missing_must_have_factor
        elif matches[name].similar_to:
            multiplier *= CONFIG.similar_must_have_factor
    return multiplier


def years_of_experience(profile: CandidateProfile, internships_count: bool) -> float:
    """Add up the dated work, overlaps once. Without any dates, the resume's own claim counts."""
    last = profile.read_on.year * 12 + profile.read_on.month - 1
    months: dict[str, set[int]] = {"job": set(), "internship": set()}
    for period in profile.work_periods:
        months[period.kind].update(_months(period, last))
    jobs, internships = months["job"], months["internship"] - months["job"]
    if not jobs | internships:
        return profile.stated_years_experience
    share = 1.0 if internships_count else CONFIG.internship_share
    return (len(jobs) + share * len(internships)) / 12


def _months(period: WorkPeriod, last: int) -> range:
    """Number the months of a period, its last one included, up to the month `last`."""
    start = _month_number(period.start)
    end = last if period.end is None else _month_number(period.end)
    if start is None or end is None:
        return range(0)
    if period.end is not None and "-" not in period.end:
        # "2018 to 2020" is two years, not two years and a month. One year alone may be a month.
        end = max(end - 1, start)
    return range(start, min(end, last) + 1)


def _month_number(text: str) -> int | None:
    """Count months from year 0. A year on its own means its January."""
    parts = YEAR_MONTH.fullmatch(text.strip())
    month = int(parts[2] or 1) if parts else 0
    return int(parts[1]) * 12 + month - 1 if parts and 1 <= month <= 12 else None


def _experience_component(years: float, required: float) -> float:
    return min(years / required, 1.0) if required > 0 else 1.0


def _education_component(level: EducationLevel, required: EducationLevel) -> float:
    """A degree still being studied counts in full, because `level` is then that degree."""
    if level >= required:
        return 1.0
    return CONFIG.one_level_below if level == required - 1 else 0.0


def best_evidence(skill: Skill) -> Evidence:
    """Prefer proof of use: work experience, then projects, then other mentions, then lists."""

    def rank(evidence: Evidence) -> int:
        if _is_only_listed(evidence):
            return 3
        return {"experience": 0, "projects": 1}.get(evidence.section, 2)

    return min(skill.evidence, key=rank)


def is_demonstrated(skill: Skill) -> bool:
    """Tell a skill the resume shows in use from one it only lists."""
    return not all(map(_is_only_listed, skill.evidence))


def _is_only_listed(evidence: Evidence) -> bool:
    return evidence.section in LIST_SECTIONS or is_list_quote(evidence.quote)


def is_list_quote(quote: str) -> bool:
    """Spot "Python, SQL, Excel", whatever section the model says it comes from."""
    items = [len(item.split()) for item in re.split(r"[,;|·•]", quote.rpartition(":")[2])]
    items = [words for words in items if words]
    if len(items) < CONFIG.list_min_items:
        return False
    short = sum(words for words in items if words <= CONFIG.list_item_max_words)
    return short / sum(items) >= CONFIG.list_min_share
