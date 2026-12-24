"""HTML for the cards on both dashboards.

Every text comes from a CV, a job or a model, so each one is escaped here before it is shown.
"""

from collections.abc import Iterable, Sequence
from html import escape

from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    HealthCheck,
    HealthReport,
    MatchedSkill,
    ParseConfidence,
)
from talentmatch.core.scoring import is_demonstrated, years_of_experience
from talentmatch.db.data import Candidate, MyJob
from talentmatch.ui.job_list import RankedJob
from talentmatch.ui.results import display_name, review_reasons, source_name, stuffing_problems

EDUCATION_NAMES = {
    EducationLevel.NONE: "Not stated",
    EducationLevel.HIGH_SCHOOL: "High school",
    EducationLevel.DIPLOMA: "Diploma",
    EducationLevel.BACHELOR: "Bachelor's degree",
    EducationLevel.MASTER: "Master's degree",
    EducationLevel.PHD: "PhD",
}
BLIND_JOB = (
    "Blind screening: the recruiter sees your skills first, your name only if you're shortlisted."
)
REVIEW_MANUALLY = "Review manually: our parser may have misread this CV"


def chip(label: str, kind: str = "plain") -> str:
    return f'<span class="chip chip-{kind}">{escape(label)}</span>'


def evidence_chip(label: str, evidence: Iterable[Evidence], kind: str = "plain") -> str:
    """A chip that opens on click to show the words in the CV that prove it."""
    quotes = "".join(
        f'<div class="quote">“{escape(item.quote)}”<span>{item.section.capitalize()}</span></div>'
        for item in evidence
    )
    return f'<details class="chip chip-{kind}"><summary>{escape(label)}</summary>{quotes}</details>'


def chip_row(title: str, chips: Sequence[str], empty: str = "") -> str:
    """A titled row of chips. Without chips it shows `empty`, or nothing at all."""
    if not chips and not empty:
        return ""
    body = "".join(chips) or f'<span class="muted">{escape(empty)}</span>'
    return f'<div class="chip-title">{escape(title)}</div><div class="chips">{body}</div>'


def profile_card(profile: CandidateProfile) -> str:
    years = years_of_experience(profile, internships_count=True)
    education = EDUCATION_NAMES[profile.education_level]
    if profile.education_in_progress:
        education += " (in progress)"
    facts = [
        ("Experience, internships included", f"{years:.1f} years"),
        ("Education", education),
        ("Titles", ", ".join(profile.titles) or "None found"),
    ]
    rows = "".join(
        f"<div><span>{name}</span><strong>{escape(value)}</strong></div>" for name, value in facts
    )
    known = [evidence_chip(s.name, s.evidence) for s in profile.skills if not s.learning]
    learning = [evidence_chip(s.name, s.evidence, "nice") for s in profile.skills if s.learning]
    return (
        f'<div class="card"><h3>{escape(profile.personal.name or "Your profile")}</h3>'
        f'<div class="facts">{rows}</div>'
        f"{chip_row('Skills (click one to see the proof)', known, 'No skills found')}"
        f"{chip_row('Still learning', learning)}</div>"
    )


def health_card(report: HealthReport, profile: CandidateProfile) -> str:
    """Tell a candidate what software may misread in their CV, and how to repair it."""
    problems = [check for check in report.checks if check.status != "ok"]
    items = "".join(map(_health_problem, problems)) or "<p>No problems found.</p>"
    listed = [
        evidence_chip(skill.name, skill.evidence, "nice")
        for skill in profile.skills
        if not skill.learning and not is_demonstrated(skill)
    ]
    return (
        f'<div class="card"><h3>Resume health</h3>{confidence_badge(report.parse_confidence)}'
        f"{items}"
        f"{chip_row('Listed, not demonstrated: show it in a project or job', listed)}</div>"
    )


def _health_problem(check: HealthCheck) -> str:
    mark = "✖" if check.status == "fail" else "⚠"
    unused = ""
    if check.id == "hidden_text":
        unused = "<p>Your profile and your scores do not use this text:</p>"
    fix = f"<p><strong>Fix:</strong> {escape(check.fix)}</p>" if check.fix else ""
    return (
        f'<div class="check check-{check.status}"><strong>{mark} {escape(check.title)}</strong>'
        f"<p>{escape(check.detail)}</p>{unused}{_samples(check)}{fix}</div>"
    )


def _samples(check: HealthCheck) -> str:
    return "".join(f'<div class="quote">“{escape(sample)}”</div>' for sample in check.samples)


def confidence_badge(confidence: ParseConfidence) -> str:
    return f'<span class="badge-{confidence}">Parse confidence: {confidence}</span>'


def review_flags(report: HealthReport | None) -> str:
    """Show a recruiter what was found in a CV file: badges, the text itself, and a warning."""
    if report is None:
        return ""
    badges, samples = [confidence_badge(report.parse_confidence)], ""
    badges += [f'<span class="badge-warn">⚠ {reason}</span>' for reason in review_reasons(report)]
    for check in report.checks:
        if check.id in ("hidden_text", "prompt_injection") and check.samples:
            samples += f"<p>{escape(check.title)}</p>{_samples(check)}"
    if samples:
        samples = f'<details class="chip"><summary>Show the text</summary>{samples}</details>'
    warning = ""
    if report.parse_confidence == "low":
        warning = f'<div class="note">{REVIEW_MANUALLY}</div>'
    for check in stuffing_problems(report):
        warning += f'<div class="note">{escape(f"{check.title}: {check.detail}")}</div>'
    return f'<div class="chips">{"".join(badges)}{samples}</div>{warning}'


def job_card(item: RankedJob) -> str:
    job, match = item.job, item.match
    place = " · ".join(part for part in (job.company, job.location) if part)
    tip = f'<div class="note">{escape(match.tip)}</div>' if match.tip else ""
    blind = f'<span class="tag">{BLIND_JOB}</span>' if job.blind_mode else ""
    return (
        f"{card_head(job.title, place, match.score, match.label)}{blind}"
        f"{matched_row(match.matched_skills)}"
        f"{missing_rows(match.missing_must_have, match.missing_nice_to_have)}{tip}"
    )


def card_head(title: str, subtitle: str, score: float, label: str, tag: str = "") -> str:
    """The score is rounded down: 74.99 is a Stretch, and "75" would look like an Apply."""
    tag_html = f' <span class="tag">{escape(tag)}</span>' if tag else ""
    return (
        f'<div class="card-head"><div><h3>{escape(title)}</h3>'
        f'<span class="muted">{escape(subtitle)}</span>{tag_html}</div>'
        f'<div class="card-score"><strong>{int(score)}</strong><small>/100</small><br>'
        f'<span class="badge-{label.lower()}">{label}</span></div></div>'
    )


def matched_row(matches: Iterable[MatchedSkill], mark_listed: bool = False) -> str:
    chips = []
    for match in matches:
        label = match.skill + (f" · similar to {match.similar_to}" if match.similar_to else "")
        if mark_listed and not match.demonstrated:
            label += " · listed only"
        evidence = Evidence(quote=match.quote, section=match.section)
        chips.append(evidence_chip(label, [evidence], "good"))
    return chip_row("Matched skills (click one to see the proof)", chips, "None yet")


def missing_rows(must_have: Iterable[str], nice_to_have: Iterable[str]) -> str:
    must = [chip(name, "must") for name in must_have]
    nice = [chip(name, "nice") for name in nice_to_have]
    return chip_row("Missing must-haves", must) + chip_row("Missing nice-to-haves", nice)


def my_job_card(job: MyJob) -> str:
    place = " · ".join(part for part in (job.company, job.location) if part)
    state = "open" if job.is_open else "closed"
    people = f"{job.candidates} candidate{'' if job.candidates == 1 else 's'}"
    return (
        f'<div class="card-head"><div><h3>{escape(job.title)}</h3>'
        f'<span class="muted">{escape(place)}</span></div>'
        f'<div class="card-score"><span class="badge-{state}">{state.capitalize()}</span><br>'
        f"<small>{people} · {job.created_at:%d %b %Y}</small></div></div>"
    )


def candidate_card(candidate: Candidate, place: int) -> str:
    head = card_head(
        f"{place}. {display_name(candidate, place)}",
        "",
        candidate.score,
        candidate.label,
        source_name(candidate),
    )
    bars = "".join(
        f"<div><span>{name.capitalize()}</span>"
        f'<i><b style="width:{value:.0%}"></b></i><em>{value:.0%}</em></div>'
        for name, value in candidate.components.model_dump().items()
    )
    penalty = ""
    if candidate.must_have_multiplier < 1:
        cut = f"{1 - candidate.must_have_multiplier:.0%}"
        penalty = f'<div class="muted">Must-have gaps lower the score by {cut}.</div>'
    verdict = f'<div class="note">{escape(candidate.verdict)}</div>' if candidate.verdict else ""
    return (
        f'{head}{review_flags(candidate.health)}{verdict}<div class="bars">{bars}</div>{penalty}'
        f"{missing_rows(candidate.missing_must_have, candidate.missing_nice_to_have)}"
        f"{matched_row(candidate.matched_skills, mark_listed=True)}"
    )
