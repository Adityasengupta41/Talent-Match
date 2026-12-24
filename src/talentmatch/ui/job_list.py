"""Order, filters and summary of a candidate's job list. Does not import Streamlit."""

from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from talentmatch.core.models import Label
from talentmatch.db.data import MyMatch, OpenJob


@dataclass(frozen=True)
class RankedJob:
    job: OpenJob
    match: MyMatch
    applied: bool


def rank_jobs(
    jobs: Iterable[OpenJob], matches: Iterable[MyMatch], applied: Collection[str]
) -> list[RankedJob]:
    """Best score first. A job without a match is left out until it is scored."""
    by_job = {match.job_id: match for match in matches}
    ranked = [RankedJob(j, by_job[j.id], j.id in applied) for j in jobs if j.id in by_job]
    return sorted(ranked, key=lambda r: (-r.match.score, r.job.title.casefold(), r.job.id))


def filter_jobs(
    ranked: Iterable[RankedJob],
    labels: Collection[Label] = (),
    applied_only: bool = False,
    search: str = "",
) -> list[RankedJob]:
    """Keep the order. No label chosen means every label."""
    wanted = search.strip().casefold()
    return [
        item
        for item in ranked
        if (not labels or item.match.label in labels)
        and (item.applied or not applied_only)
        and wanted in item.job.title.casefold()
    ]


def most_common_gap(ranked: Sequence[RankedJob]) -> str | None:
    """Return the must-have that most jobs miss in this CV, ignoring case."""
    spellings: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for item in ranked:
        for name in item.match.missing_must_have:
            spellings.setdefault(name.casefold(), name)
            counts[name.casefold()] += 1
    return spellings[counts.most_common(1)[0][0]] if counts else None
