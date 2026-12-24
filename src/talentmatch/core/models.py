"""Data shapes shared by parsing, scoring, storage and the pages."""

import math
from datetime import date
from enum import IntEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Section = Literal[
    "skills",
    "projects",
    "experience",
    "education",
    "courses",
    "certifications",
    "summary",
    "other",
]


class Evidence(BaseModel):
    quote: str  # copied exactly from the resume
    section: Section


class Skill(BaseModel):
    name: str
    evidence: list[Evidence]
    learning: bool = False  # still being learned, so scoring must not count it as a match


class PersonalInfo(BaseModel):
    """Kept apart from the rest of the profile so that blind mode can drop it."""

    name: str | None
    email: str | None
    phone: str | None
    links: list[str]
    location: str | None
    colleges: list[str]


class EducationLevel(IntEnum):
    """Ordered, so code can compare levels."""

    NONE = 0
    HIGH_SCHOOL = 1
    DIPLOMA = 2
    BACHELOR = 3
    MASTER = 4
    PHD = 5


class WorkPeriod(BaseModel):
    """Dates as YYYY-MM, or YYYY if the resume gives no month."""

    kind: Literal["job", "internship"]
    start: str
    end: str | None  # None if it was still going on when the resume was read


class CandidateProfile(BaseModel):
    personal: PersonalInfo
    skills: list[Skill]
    # Scoring turns these into years, because jobs differ in how they count internships.
    work_periods: list[WorkPeriod]
    stated_years_experience: float  # what the resume claims in words; used if it has no dates
    read_on: date  # work that still goes on counts up to this day, so a score never drifts
    education_level: EducationLevel
    education_in_progress: bool = False  # education_level is then the degree being studied
    titles: list[str]
    summary: str  # 1-2 sentences


class JobRubric(BaseModel):
    title: str
    must_have_skills: list[str]
    nice_to_have_skills: list[str]
    min_years_experience: float
    internships_count: bool  # the job says internships count as experience
    required_education_level: EducationLevel
    location: str | None
    deal_breakers: list[str]  # shown to the recruiter, not scored
    # Skill to other names for it, or tools that prove it: "spreadsheets" to "Excel".
    skill_aliases: dict[str, list[str]] = Field(default_factory=dict)


class Weights(BaseModel):
    """How much each component counts. Always normalised to sum to 1.0."""

    # Frozen, so a later change cannot break the sum. Build a new Weights instead.
    model_config = ConfigDict(frozen=True)

    skills: float = Field(default=0.5, ge=0, allow_inf_nan=False)
    experience: float = Field(default=0.3, ge=0, allow_inf_nan=False)
    education: float = Field(default=0.2, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _normalise(self) -> Self:
        total = self.skills + self.experience + self.education
        if total <= 0:
            raise ValueError("at least one weight must be above zero")
        # Weights that already add up stay untouched, so saving and loading never shifts them.
        if not math.isclose(total, 1.0, abs_tol=1e-9):
            for name in ("skills", "experience", "education"):
                object.__setattr__(self, name, getattr(self, name) / total)
        return self


Label = Literal["Apply", "Stretch", "Skip"]
MatchMethod = Literal["exact", "alias", "phrase"]


class MatchedSkill(BaseModel):
    skill: str  # as the job names it
    matched_to: str  # as the candidate names it
    method: MatchMethod
    alias: str | None  # the alias that matched, if the job's own wording did not
    similarity: float | None  # only for phrase matches
    quote: str
    section: Section
    demonstrated: bool  # shown in use, not only listed

    @property
    def similar_to(self) -> str | None:
        """The candidate's skill if it only resembles the job's. Always shown as "similar to X"."""
        return self.matched_to if self.method == "phrase" else None


class ComponentScores(BaseModel):
    """Each from 0 to 1, before the weights."""

    skills: float
    experience: float
    education: float


class MatchResult(BaseModel):
    score: float  # 0-100
    label: Label
    components: ComponentScores
    must_have_multiplier: float
    matched_skills: list[MatchedSkill]
    missing_must_have: list[str]
    missing_nice_to_have: list[str]
    learning_overlap: list[str]  # job skills the candidate is only learning; still missing
    job_lists_no_skills: bool  # the skills component is then 1.0 for everyone
    education_in_progress: bool
    inputs_hash: str


CheckStatus = Literal["ok", "warn", "fail"]
ParseConfidence = Literal["high", "medium", "low"]


class HealthCheck(BaseModel):
    id: str  # stable, such as "hidden_text" or "two_columns"
    status: CheckStatus
    title: str  # short, for the checklist
    detail: str  # what was found, in plain words
    fix: str | None  # what the candidate can do; None when the status is ok
    samples: list[str]  # up to 3 short examples of the text involved


class HealthReport(BaseModel):
    version: str  # HEALTH_VERSION, so old reports can be made again
    checks: list[HealthCheck]
    hidden_text_removed: bool
    injection_suspected: bool
    parse_confidence: ParseConfidence
