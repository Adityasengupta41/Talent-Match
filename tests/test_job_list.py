from samples import make_profile, make_rubric

from talentmatch.core.models import Weights
from talentmatch.core.pipeline import outdated_matches
from talentmatch.core.scoring import inputs_hash
from talentmatch.db.data import MyMatch, OpenJob
from talentmatch.ui.job_list import RankedJob, filter_jobs, most_common_gap, rank_jobs


def job(id_: str, title: str = "Analyst") -> OpenJob:
    return OpenJob(id_, title, "", "", make_rubric([id_]), Weights(), blind_mode=False)


def match(job_id: str, score: float, label: str = "Skip", missing: tuple[str, ...] = ()) -> MyMatch:
    return MyMatch(job_id, score, label, [], list(missing), [], "", None)


def ids(ranked: list[RankedJob]) -> list[str]:
    return [item.job.id for item in ranked]


def test_best_score_first_then_title_and_unscored_jobs_are_left_out() -> None:
    jobs = [job("low"), job("tie-b", "b"), job("tie-a", "A"), job("top"), job("unscored")]
    matches = [match("low", 9), match("tie-b", 50), match("tie-a", 50), match("top", 100)]
    ranked = rank_jobs(jobs, matches, {"low"})
    assert ids(ranked) == ["top", "tie-a", "tie-b", "low"]
    assert [item.applied for item in ranked] == [False, False, False, True]


def test_filters_combine_and_keep_the_order() -> None:
    jobs = [job("1", "Staff Nurse"), job("2", "Data Analyst"), job("3", "Nurse Lead")]
    matches = [match("1", 90, "Apply"), match("2", 80, "Apply"), match("3", 60, "Stretch")]
    ranked = rank_jobs(jobs, matches, {"2", "3"})
    assert ids(filter_jobs(ranked)) == ["1", "2", "3"]
    assert ids(filter_jobs(ranked, ["Apply"])) == ["1", "2"]
    assert ids(filter_jobs(ranked, ["Apply", "Stretch"], applied_only=True)) == ["2", "3"]
    assert ids(filter_jobs(ranked, search=" NURSE ")) == ["1", "3"]
    assert ids(filter_jobs(ranked, ["Apply"], True, "nurse")) == []


def test_most_common_gap_ignores_case() -> None:
    jobs = [job("1"), job("2")]
    matches = [match("1", 1, missing=("Excel", "SQL")), match("2", 1, missing=("sql",))]
    assert most_common_gap(rank_jobs(jobs, matches, set())) == "SQL"
    assert most_common_gap(rank_jobs(jobs, [match("1", 1)], set())) is None


def test_only_jobs_without_a_current_match_are_outdated() -> None:
    profile = make_profile("SQL")
    jobs = [job("current"), job("changed"), job("new")]
    hashes = {j.id: inputs_hash(profile, j.rubric, j.weights) for j in jobs}
    stored = {"current": hashes["current"], "changed": "older hash", "closed": "any"}
    assert outdated_matches(profile, jobs, stored) == {
        "changed": hashes["changed"],
        "new": hashes["new"],
    }
