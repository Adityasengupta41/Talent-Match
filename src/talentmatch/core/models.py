"""Data shapes shared by parsing, scoring, storage and the pages."""

import math
from enum import IntEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Section = Literal["skills", "projects", "experience", "education", "summary", "other"]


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


class CandidateProfile(BaseModel):
    personal: PersonalInfo
    skills: list[Skill]
    total_years_experience: float  # 0 for students
    education_level: EducationLevel
    education_in_progress: bool = False  # education_level is then the degree being studied
    titles: list[str]
    summary: str  # 1-2 sentences


class JobRubric(BaseModel):
    title: str
    must_have_skills: list[str]
    nice_to_have_skills: list[str]
    min_years_experience: float
    required_education_level: EducationLevel
    location: str | None
    deal_breakers: list[str]  # shown to the recruiter, not scored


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
