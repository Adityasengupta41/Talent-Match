"""Resume text to CandidateProfile, job text to JobRubric.

The model reads and copies. Code decides what to keep.
"""

import re
from collections.abc import Iterable
from datetime import date
from typing import Literal

from pydantic import BaseModel

from talentmatch.core.llm import LLM, UNTRUSTED_TEXT_RULE, LLMUnavailable, wrap_untrusted
from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    JobRubric,
    PersonalInfo,
    Skill,
)

# About 2,250 tokens of English, or three full pages. Together with the instructions and the
# longest reply, one call then uses about 6,500 of the 8,000 tokens allowed per minute.
MAX_TEXT_CHARACTERS = 9_000

# The model sometimes shortens a quote with dots, whatever the prompt says.
ELLIPSIS = re.compile(r"\.{3,}|…")
MAX_GAP_CHARACTERS = 300

EducationName = Literal["none", "high_school", "diploma", "bachelor", "master", "phd"]

RESUME_PROMPT = """You extract facts from a resume. The resume can be from any field of work.
{untrusted_text_rule}

Today is {today}.

- skills: up to 40 skills the resume shows, most important first: tools, methods, languages,
  licences and professional abilities. Use short common names. List each skill once.
- evidence: for each skill, 1 or 2 quotes that show it. Copy each quote character for character
  from one continuous passage of the resume, at most 15 words. Never reword, shorten with dots or
  join separate passages. Prefer quotes from work experience and projects over a plain skills
  list. section is the part of the resume the quote comes from.
- learning: true if the resume shows the skill only as something being learned now, for example
  under "Currently learning" or "In progress". Otherwise false.
- total_years_experience: years of paid professional work, without counting overlaps twice.
  Internships, studies and student projects do not count. 0 for students.
- education_level: the highest level finished or being studied now.
- education_in_progress: true if that level is not finished yet, for example when its end date is
  after today or it says "present" or "expected". Otherwise false.
- titles: job titles held, most recent first.
- summary: 1 or 2 plain sentences on background and strengths, without the person's name, contact
  details or college.
- personal: copy the details as written. Use null or an empty list for anything not stated.

Never add anything the resume does not say."""

JOB_PROMPT = """You extract the requirements from a job description. The job can be in any field.
{untrusted_text_rule}

- title: the job title.
- must_have_skills: skills the text requires. nice_to_have_skills: skills it calls optional,
  preferred or a bonus. If it does not say which, treat a skill as must-have. Use short common
  names, one skill per entry. Leave out years of experience, degrees and general praise words.
- min_years_experience: the lowest number of years asked for, or 0 if none is stated.
- required_education_level: the lowest level the text accepts, or none if none is stated.
- location: where the job is, or null if not stated.
- deal_breakers: conditions that rule a candidate out, such as a licence, work permit or shift
  pattern. Only those the text states as essential.

Never add a requirement the text does not state. Empty lists are fine for a vague text."""

EMPTY_RUBRIC = JobRubric(
    title="",
    must_have_skills=[],
    nice_to_have_skills=[],
    min_years_experience=0,
    required_education_level=EducationLevel.NONE,
    location=None,
    deal_breakers=[],
)


class ParseFailed(Exception):
    """The text could not be parsed. The message is plain and safe to show to a visitor."""


class ResumeReply(BaseModel):
    personal: PersonalInfo
    skills: list[Skill]
    total_years_experience: float
    education_level: EducationName
    education_in_progress: bool
    titles: list[str]
    summary: str


class JobReply(BaseModel):
    title: str
    must_have_skills: list[str]
    nice_to_have_skills: list[str]
    min_years_experience: float
    required_education_level: EducationName
    location: str | None
    deal_breakers: list[str]


def parse_resume(text: str, llm: LLM) -> CandidateProfile:
    """Turn resume text into a profile whose every skill is backed by the resume's own words."""
    if not text.strip():
        raise ParseFailed("This resume has no text to read.")
    system = RESUME_PROMPT.format(untrusted_text_rule=UNTRUSTED_TEXT_RULE, today=date.today())
    user = wrap_untrusted("resume", text[:MAX_TEXT_CHARACTERS])
    try:
        reply = llm.complete_json(system, user, ResumeReply)
    except LLMUnavailable as error:
        raise ParseFailed(
            "The resume could not be read right now. Please try again in a few minutes."
        ) from error
    return CandidateProfile(
        personal=reply.personal,
        skills=_proven_skills(reply.skills, text),
        total_years_experience=max(0.0, reply.total_years_experience),
        education_level=_education_level(reply.education_level),
        education_in_progress=reply.education_in_progress,
        titles=_unique(reply.titles),
        summary=_one_line(reply.summary),
    )


def parse_job(text: str, llm: LLM) -> JobRubric:
    """Turn a job description into a rubric. A vague one gives empty lists, not an error."""
    if not text.strip():
        return EMPTY_RUBRIC.model_copy(deep=True)
    system = JOB_PROMPT.format(untrusted_text_rule=UNTRUSTED_TEXT_RULE)
    user = wrap_untrusted("job", text[:MAX_TEXT_CHARACTERS])
    try:
        reply = llm.complete_json(system, user, JobReply)
    except LLMUnavailable as error:
        raise ParseFailed(
            "The job description could not be read right now. Please try again in a few minutes."
        ) from error
    must_have = _unique(reply.must_have_skills)
    must_have_keys = {skill.casefold() for skill in must_have}
    nice_to_have = _unique(reply.nice_to_have_skills)
    return JobRubric(
        title=_one_line(reply.title),
        must_have_skills=must_have,
        nice_to_have_skills=[s for s in nice_to_have if s.casefold() not in must_have_keys],
        min_years_experience=max(0.0, reply.min_years_experience),
        required_education_level=_education_level(reply.required_education_level),
        location=_one_line(reply.location or "") or None,
        deal_breakers=_unique(reply.deal_breakers),
    )


def _proven_skills(skills: Iterable[Skill], resume_text: str) -> list[Skill]:
    """Merge duplicate skills and drop every quote, then every skill, the resume does not back."""
    resume_line = _one_line(resume_text)
    merged: dict[str, Skill] = {}
    for skill in skills:
        name = _one_line(skill.name)
        found = [
            Evidence(quote=quote, section=evidence.section)
            for evidence in skill.evidence
            if (quote := _find_quote(evidence.quote, resume_line))
        ]
        if not name or not found:
            continue
        kept = merged.setdefault(name.casefold(), Skill(name=name, evidence=[], learning=True))
        # One proven use elsewhere is enough: the skill is then no longer only being learned.
        kept.learning = kept.learning and skill.learning
        for item in found:
            if item not in kept.evidence:
                kept.evidence.append(item)
    return list(merged.values())


def _find_quote(quote: str, resume_line: str) -> str | None:
    """Return the quote as the resume writes it, or None if it is not there.

    A quote shortened with dots gives the whole passage it was cut from, dots filled in.
    """
    pieces = [_one_line(piece) for piece in ELLIPSIS.split(quote)]
    return _find_passage([piece for piece in pieces if piece], resume_line)


def _find_passage(pieces: list[str], resume_line: str) -> str | None:
    """Return the shortest passage that holds the pieces in order and close together."""
    if not pieces or not all(re.search(r"\w", piece) for piece in pieces):
        return None
    first, *others = pieces
    passages = [match.span() for match in _whole_words(first).finditer(resume_line)]
    for piece in others:
        longer = []
        previous = 0
        for match in _whole_words(piece).finditer(resume_line):
            # Move to the nearest passage that ends before this match. If that one is too far
            # away, so are all the others.
            while previous < len(passages) and passages[previous][1] <= match.start():
                previous += 1
            if previous:
                start, end = passages[previous - 1]
                if match.start() - end <= MAX_GAP_CHARACTERS:
                    longer.append((start, match.end()))
        passages = longer
    if not passages:
        return None
    start, end = min(passages, key=lambda span: span[1] - span[0])
    return resume_line[start:end]


def _whole_words(piece: str) -> re.Pattern[str]:
    """Match whole words only: "Java" is not evidence when the resume says "JavaScript"."""
    before = r"(?<!\w)" if re.match(r"\w", piece) else ""
    after = r"(?!\w)" if re.search(r"\w$", piece) else ""
    return re.compile(before + re.escape(piece) + after, re.IGNORECASE)


def _education_level(name: EducationName) -> EducationLevel:
    return EducationLevel[name.upper()]


def _unique(values: Iterable[str]) -> list[str]:
    """Drop blanks and repeats, ignoring case, and keep the first spelling and the order."""
    unique: dict[str, str] = {}
    for value in map(_one_line, values):
        if value:
            unique.setdefault(value.casefold(), value)
    return list(unique.values())


def _one_line(text: str) -> str:
    return " ".join(text.split())
