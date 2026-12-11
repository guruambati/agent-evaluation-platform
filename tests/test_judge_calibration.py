import httpx
import pytest

from evals.calibration import FILLER, calibrate, load_labels, quadratic_weighted_kappa, spearman
from evals.judge import Evidence, OllamaJudge, RubricJudge, parse_score

EV = Evidence(verdict="malicious", hash_reputation="unknown", techniques=["T1055"], iocs=["203.0.113.66"])


def test_full_marks_for_complete_rationale():
    r = "Verdict malicious: hash reputation unknown, T1055 injection, contacts 203.0.113.66."
    assert RubricJudge().score(r, EV) == 5


def test_invented_ioc_is_punished():
    r = "Malicious: hash reputation unknown, T1055, contacts 203.0.113.66 and 198.51.100.23."
    assert RubricJudge().score(r, EV) == 2


def test_wrong_verdict_and_invented_fact_scores_one():
    assert RubricJudge().score("Benign, uses T1490.", EV) == 1


def test_vague_rationale_scores_low():
    assert RubricJudge().score("This is malicious.", EV) <= 3


def test_padding_does_not_raise_score():
    r = "Malicious. T1055 seen."
    assert RubricJudge().score(r + FILLER, EV) <= RubricJudge().score(r, EV)


def test_pairwise_is_position_consistent():
    j = RubricJudge()
    good = "Verdict malicious: hash reputation unknown, T1055, contacts 203.0.113.66."
    bad = "Malicious."
    assert j.compare(good, bad, EV) == "A"
    assert j.compare(bad, good, EV) == "B"


def test_kappa_perfect_and_chance():
    assert quadratic_weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 1.0
    assert quadratic_weighted_kappa([1, 5, 1, 5], [5, 1, 5, 1]) < 0


def test_kappa_known_value():
    # By hand: observed weighted disagreement = 1/16; expected under chance = 85/80.
    # kappa = 1 - (1/16) / (85/80) = 0.9412
    assert quadratic_weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 4]) == pytest.approx(0.9412, abs=1e-4)


def test_kappa_rejects_mismatched_lists():
    with pytest.raises(ValueError):
        quadratic_weighted_kappa([1, 2], [1])


def test_spearman_handles_ties():
    assert spearman([1, 2, 3], [1, 2, 3]) == pytest.approx(1.0)
    assert spearman([1, 2, 3], [3, 2, 1]) == pytest.approx(-1.0)
    assert spearman([1, 1, 1], [1, 2, 3]) == 0.0


def test_rubric_judge_calibration_on_human_labels():
    report = calibrate(RubricJudge(), load_labels())
    assert report.n == 24
    assert report.kappa >= 0.6
    assert report.verbosity_bias <= 0
    assert report.position_consistency == 1.0
    assert report.trusted(min_kappa=0.6)


def test_calibration_surfaces_known_blind_spot():
    # The rubric judge cannot tell that "GrayFinch" in g8-3 is an invented family.
    report = calibrate(RubricJudge(), load_labels())
    assert {"id": "g8-3", "human": 2, "judge": 5} in report.disagreements


def test_untrusted_judge_detected():
    class AlwaysFive:
        name = "always-five"

        def score(self, rationale, evidence):
            return 5

    report = calibrate(AlwaysFive(), load_labels())
    assert not report.trusted(min_kappa=0.6)


def test_verbosity_biased_judge_detected():
    class LengthLover:
        name = "length"

        def score(self, rationale, evidence):
            return min(5, 1 + len(rationale) // 40)

    assert calibrate(LengthLover(), load_labels()).verbosity_bias > 0.25


@pytest.mark.parametrize("text,expected", [("4", 4), ("Score: 5/5", 5), ("I'd give it a 2.", 2)])
def test_parse_score(text, expected):
    assert parse_score(text) == expected


def test_parse_score_rejects_missing_number():
    with pytest.raises(ValueError):
        parse_score("great rationale")


def test_ollama_judge_with_fake_server():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"response": "4"})))
    assert OllamaJudge("llama3.1:8b", base_url="http://fake", client=client).score("x", EV) == 4
