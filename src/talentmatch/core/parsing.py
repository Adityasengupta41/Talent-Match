"""Resume text to CandidateProfile, job text to JobRubric.

The model reads and copies. Code decides what to keep.
"""

import logging
import re
from collections.abc import Iterable, Iterator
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
    Section,
    Skill,
    WorkPeriod,
)
from talentmatch.core.scoring import normalise_name

logger = logging.getLogger(__name__)

# About 2,250 tokens of English, or three full pages. Together with the instructions and the
# longest reply, one call then uses about 6,800 of the 8,000 tokens allowed per minute.
MAX_TEXT_CHARACTERS = 9_000

# The model sometimes shortens a quote with dots, whatever the prompt says.
ELLIPSIS = re.compile(r"\.{3,}|…")
MAX_GAP_CHARACTERS = 300
MAX_ALIASES = 6
# The model sometimes lists a degree as a skill, whatever the prompt says.
DEGREE = re.compile(
    r"\b(?:bachelor|master)(?:['’]?s)?\s+(?:degree|of|in)\b"
    r"|\b[bm]\.?\s?(?:sc|tech|com|pharm|phil)\b"
    r"|\b[bm](?:\.\s?|\s)ed\b"  # needs the dot or space: "bed" and "med" are nursing words
    r"|\b(?:ph\.?\s?d|mba|mbbs|bba|bca|mca)\b",
    re.IGNORECASE,
)
INTERN = re.compile(r"\bintern(?:ship)?\b", re.IGNORECASE)

EducationName = Literal["none", "high_school", "diploma", "bachelor", "master", "phd"]

RESUME_PROMPT = """You extract facts from a resume. The resume can be from any field of work.
{untrusted_text_rule}

Today is {today}.

- skill_lists: one entry for each list of skills or tools and for each list of topics that a
  course, bootcamp or training covered. Check every section of the resume, in order. A list counts
  even if it has no heading of its own.
  line: the whole list, with its heading if it has one, copied character for character, once.
  entries: every comma-separated item in it, in the resume's own wording. Skip no item, never merge
  items, and never replace them with a group name. At most 60 entries over all lists.
  A certificate, licence or registration on a line of its own is also a list: line is that line,
  and its one entry is the name as written, without the year.
  A project line that only names what was done is a list too. "Farm study: soil sampling and crop
  rotation on 40 plots with QGIS" has the entries soil sampling, crop rotation and QGIS.
- used_skills: up to 20 skills that the work experience or project text shows in use: tools,
  methods, languages, licences and professional abilities. Go through the projects sentence
  by sentence, then the jobs. First give the skills that no list has: every method, technique and
  activity the text names, not only its tools. Then give skills from the lists, under the same name
  as there.
  Call each skill what a skills list would call it, in 1 to 4 words, and never describe a task. Keep
  it specific: "gas chromatography", not "chemistry".
  One skill per entry: where "and" joins two, give both.
  Give only what the person did. "Reminded clients to file taxes" gives no skill at all.
  evidence: 1 or 2 quotes for each skill. Copy each quote character for character from one
  continuous passage, at most 15 words. Never reword, shorten with dots or join passages.
- Interests and goals are not skills.
- section: the part of the resume the line or quote comes from.
  skills: a list of skills or tools. projects: something the candidate built or did as a project.
  experience: paid work, internships or volunteering. education: a school, college or degree.
  courses: a course, bootcamp or training, including the list of topics it covered.
  certifications: a certificate or licence. summary: the opening profile. other: anything else.
- learning: true if the resume shows the list or skill only as something being learned now, for
  example under "Currently learning" or "In progress". Otherwise false.
- work_periods: the dates of every paid job and every internship, one entry each. Leave out studies,
  volunteering, student projects and work without dates.
  title: the job title as written. kind: internship for an internship, paid or not, otherwise job.
  start and end: YYYY-MM, or YYYY if the resume gives no month. end is null if it still goes on.
- stated_years_experience: the years of work experience the resume itself claims in words, or 0 if
  it claims none. Never add up dates.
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
  preferred or a bonus. If it does not say which, treat a skill as must-have. Leave out
  years of experience, degrees and general praise words.
  One skill per entry. Split skills joined by "and", a comma or a slash if a person can have one
  without the other: "scheduling and budgeting" is two entries. But details after a colon or in
  brackets belong to the skill before them: "Accounting: ledgers, invoicing" is one entry,
  Accounting, and the details are its first aliases.
  name: the skill in the job's own wording, kept short.
  is_tool: true for a named product, platform, programming language or framework, such as Tableau,
  Excel, Docker, Linux or C++. false for an ability, method or field, such as spreadsheets,
  payroll or negotiation.
  aliases: 4 to 6 other names a resume could use for it, fewer only if no more exist. For an
  ability or field, first name the specific tools or methods that prove it, the best known first:
  Premiere Pro, Final Cut Pro and DaVinci Resolve for video editing, QuickBooks, Tally and Xero
  for accounting software, Excel and Google Sheets for spreadsheets. Then give exact synonyms and
  abbreviations. Whoever has the alias must have the skill. Never give a broader field, a merely
  related skill, or a broad word such as programming, software or management.
- min_years_experience: the lowest number of years asked for, or 0 if none is stated.
- internships_count: true only if the text says that internships count as experience.
- required_education_level: the lowest level the text accepts, or none if none is stated.
- location: where the job is, or null if not stated.
- deal_breakers: conditions that rule a candidate out, such as a licence, work permit or shift
  pattern. Only those the text states as essential.

Aliases aside, never add anything the text does not state. Empty lists are fine for a vague text."""

EMPTY_RUBRIC = JobRubric(
    title="",
    must_have_skills=[],
    nice_to_have_skills=[],
    min_years_experience=0,
    internships_count=False,
    required_education_level=EducationLevel.NONE,
    location=None,
    deal_breakers=[],
)


class ParseFailed(Exception):
    """The text could not be parsed. The message is plain and safe to show to a visitor."""


class SkillList(BaseModel):
    line: str
    section: Section
    learning: bool
    entries: list[str]  # not "items": the model confuses that with the schema's own keyword


class WorkEntry(BaseModel):
    title: str
    kind: Literal["job", "internship"]
    start: str
    end: str | None


class ResumeReply(BaseModel):
    personal: PersonalInfo
    skill_lists: list[SkillList]  # each line once: a copy per item would overrun the reply limit
    used_skills: list[Skill]
    work_periods: list[WorkEntry]
    stated_years_experience: float
    education_level: EducationName
    education_in_progress: bool
    titles: list[str]
    summary: str


class JobSkill(BaseModel):
    name: str
    is_tool: bool
    aliases: list[str]


class JobReply(BaseModel):
    title: str
    must_have_skills: list[JobSkill]
    nice_to_have_skills: list[JobSkill]
    min_years_experience: float
    internships_count: bool
    required_education_level: EducationName
    location: str | None
    deal_breakers: list[str]


def parse_resume(text: str, llm: LLM) -> CandidateProfile:
    """Turn resume text into a profile whose every skill is backed by the resume's own words."""
    if not text.strip():
        raise ParseFailed("This resume has no text to read.")
    today = date.today()
    system = RESUME_PROMPT.format(untrusted_text_rule=UNTRUSTED_TEXT_RULE, today=today)
    user = wrap_untrusted("resume", text[:MAX_TEXT_CHARACTERS])
    try:
        reply = llm.complete_json(system, user, ResumeReply)
    except LLMUnavailable as error:
        raise ParseFailed(
            "The resume could not be read right now. Please try again in a few minutes."
        ) from error
    resume_line = _one_line(text)
    skills = [*_listed_skills(reply.skill_lists, resume_line), *reply.used_skills]
    return CandidateProfile(
        personal=reply.personal,
        skills=_proven_skills(skills, resume_line),
        work_periods=[_work_period(entry) for entry in reply.work_periods],
        stated_years_experience=max(0.0, reply.stated_years_experience),
        read_on=today,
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
    required = _unique(skill.name for skill in reply.must_have_skills)
    must_have = [name for name in required if not DEGREE.search(name)]
    must_have_keys = {name.casefold() for name in must_have}
    nice_to_have = [
        name
        for name in _unique(skill.name for skill in reply.nice_to_have_skills)
        if name.casefold() not in must_have_keys and not DEGREE.search(name)
    ]
    # No CV lists its degree as a skill, so the recruiter checks the subject by hand instead.
    degrees = [name for name in required if DEGREE.search(name)]
    replies = [*reply.must_have_skills, *reply.nice_to_have_skills]
    return JobRubric(
        title=_one_line(reply.title),
        must_have_skills=must_have,
        nice_to_have_skills=nice_to_have,
        min_years_experience=max(0.0, reply.min_years_experience),
        internships_count=reply.internships_count,
        required_education_level=_education_level(reply.required_education_level),
        location=_one_line(reply.location or "") or None,
        deal_breakers=_unique([*degrees, *reply.deal_breakers]),
        skill_aliases={name: _aliases(name, replies) for name in must_have + nice_to_have},
    )


def _aliases(name: str, skills: Iterable[JobSkill]) -> list[str]:
    """Collect the aliases of every entry with this name, without the name itself or broad ones."""
    key = name.casefold()
    entries = [skill for skill in skills if _one_line(skill.name).casefold() == key]
    aliases = _unique(alias for skill in entries for alias in skill.aliases)
    others = [alias for alias in aliases if alias.casefold() != key]
    is_tool = any(skill.is_tool for skill in entries)
    dropped = [alias for alias in others if is_tool and _may_be_broader(alias, name)]
    if dropped:
        logger.info("Dropped aliases of %r that may be broader: %s", name, dropped)
    return [alias for alias in others if alias not in dropped][:MAX_ALIASES]


def _may_be_broader(alias: str, name: str) -> bool:
    """Doubt a phrase offered for a one-word tool: "data visualization" does not prove Tableau.

    A phrase that holds the tool's name, or that the name abbreviates, is fine: "Tableau Desktop",
    or "Amazon Web Services" for AWS.
    """
    words = alias.casefold().split()
    if len(name.split()) > 1 or len(words) == 1:
        return False
    initials = "".join(re.findall(r"\b\w", alias.casefold()))
    return name.casefold() not in words and name.casefold() != initials


def _listed_skills(lists: Iterable[SkillList], resume_line: str) -> Iterator[Skill]:
    """Turn each item of a list into its own skill, with the shared line as its quote."""
    for skill_list in lists:
        line = _find_quote(skill_list.line, resume_line) or ""
        for item in skill_list.entries:
            # An item the line does not hold must prove itself. That way a miscopied line does not
            # lose its items, and a real line does not vouch for an invented one.
            quote = line if _find_quote(item, line) else item
            evidence = Evidence(quote=quote, section=skill_list.section)
            yield Skill(name=item, evidence=[evidence], learning=skill_list.learning)


def _proven_skills(skills: Iterable[Skill], resume_line: str) -> list[Skill]:
    """Merge duplicate skills and drop every quote, then every skill, the resume does not back.

    Names are compared as scoring does, so "First aid" and "First Aid certificate" are one skill.
    """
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
        kept = merged.setdefault(normalise_name(name), Skill(name=name, evidence=[], learning=True))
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


def _work_period(entry: WorkEntry) -> WorkPeriod:
    """The model calls a paid "Nursing Intern" a job, so the title has the last word."""
    kind = "internship" if INTERN.search(entry.title) else entry.kind
    return WorkPeriod(kind=kind, start=entry.start, end=entry.end)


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
