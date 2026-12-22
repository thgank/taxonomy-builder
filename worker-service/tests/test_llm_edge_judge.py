from types import SimpleNamespace

import pytest

from app.pipeline.llm_client import LlmEdgeJudgment
from app.pipeline.taxonomy_build import llm_edge_judge
from app.pipeline.taxonomy_build.llm_edge_judge import review_edges

TEXT = "Wild cats hunt at night. A cat purrs."


def _ctx(terms="cat dog wolf car", **settings):
    defaults = {
        "llm_edge_judge_enabled": True,
        "llm_max_candidates_per_job": 24,
        "llm_reject_confidence": 0.75,
        "llm_prompt_evidence_top_k": 2,
    }
    return SimpleNamespace(
        session=None,
        job_id="job-1",
        settings=SimpleNamespace(**{**defaults, **settings}),
        mentions={term: [("c1", 5, 9), ("c1", 27, 30)] for term in terms.split()},
        lang_groups={"en": [SimpleNamespace(id="c1", text=TEXT)]},
    )


def _pair(parent, child, score=0.8, method="lexicon", **evidence):
    return {"hypernym": parent, "hyponym": child, "score": score, "evidence": {"method": method, **evidence}}


def _tree():
    return [
        _pair("entity", "animal", 0.9, "category"),
        _pair("animal", "carnivore", 0.9),
        _pair("carnivore", "cat", 0.8, definition="an animal that purrs"),
        _pair("carnivore", "dog", 0.7),
        _pair("entity", "car", 0.6),
    ]


@pytest.fixture
def judge(monkeypatch):
    """Answers by child: (decision, confidence), "accept" for all others, None for no answer."""
    state = SimpleNamespace(answers={}, prompts=[], events=[])

    def reply(payload, http_client=None):
        prompt = payload["messages"][-1]["content"]
        state.prompts.append(prompt)
        child = prompt.split("Child: ")[1].split("\n")[0]
        answer = state.answers.get(child, ("accept", 0.9))
        return answer and LlmEdgeJudgment(*answer, relation="is_a", correct_parent=None, correct_child=None, reason="so", raw={})

    monkeypatch.setattr(llm_edge_judge, "judge_edge", reply)
    monkeypatch.setattr(llm_edge_judge, "add_job_event", lambda _s, _j, level, message: state.events.append((level, message)))
    return state


def _edges(pairs):
    return [(pair["hypernym"], pair["hyponym"]) for pair in pairs]


def test_nothing_is_asked_unless_switched_on(judge):
    assert _edges(review_edges(_ctx(llm_edge_judge_enabled=False), _tree())) == _edges(_tree())
    assert judge.prompts == []


def test_least_certain_edges_are_asked_first(judge):
    review_edges(_ctx(llm_max_candidates_per_job=2), _tree())

    assert [prompt.split("Child: ")[1].split("\n")[0] for prompt in judge.prompts] == ["car", "dog"]
    assert judge.events == [("INFO", "LLM edge judge progress: 2/2 candidates, 2 verdicts, 0 rejected")]


def test_prompt_shows_the_meaning_and_the_sentences(judge):
    review_edges(_ctx(), [_pair("carnivore", "cat", definition="an animal that purrs", snippet="Carnivores such as cats.")])

    (prompt,) = judge.prompts
    assert "Parent: carnivore\nChild: cat\nMeaning of the child: an animal that purrs" in prompt
    assert f"1. Carnivores such as cats.\n2. {TEXT}\n" in prompt


def test_rejected_edges_move_their_child_up(judge):
    judge.answers = {"cat": ("reject", 0.9), "dog": ("reverse", 0.8), "car": ("reject", 0.5)}

    pairs = review_edges(_ctx(), _tree())

    # "carnivore" has no members any more, a doubt about "car" is only noted
    assert _edges(pairs) == [("entity", "animal"), ("animal", "cat"), ("animal", "dog"), ("entity", "car")]
    verdicts = {pair["hyponym"]: pair["evidence"].get("llm") for pair in pairs}
    assert verdicts["cat"]["rejected_parent"] == "carnivore"
    assert verdicts["car"]["decision"] == "reject" and "rejected_parent" not in verdicts["car"]


def test_child_of_two_rejected_edges_in_a_row_skips_both_classes(judge):
    judge.answers = {"carnivore": ("reject", 0.9), "cat": ("reject", 0.9)}

    pairs = _edges(review_edges(_ctx(), _tree()))

    assert pairs == [("entity", "carnivore"), ("entity", "cat"), ("carnivore", "dog"), ("entity", "car")]


@pytest.mark.parametrize(
    ("rejected", "left"),
    [(["tree", "shrub"], [("plant", "willow")]), (["tree"], [("shrub", "willow")]), (["shrub"], [("tree", "willow")])],
)
def test_child_with_two_classes_only_moves_when_both_are_rejected(monkeypatch, judge, rejected, left):
    """What the text patterns find is a graph, and no edge may be stored twice."""
    pairs = [_pair("plant", "tree"), _pair("plant", "shrub"), _pair("tree", "willow"), _pair("shrub", "willow")]
    answer = llm_edge_judge.judge_edge

    def by_parent(payload, http_client=None):
        prompt = payload["messages"][-1]["content"]
        judge.answers = {"willow": ("reject", 0.9)} if any(f"Parent: {parent}\n" in prompt for parent in rejected) else {}
        return answer(payload)

    monkeypatch.setattr(llm_edge_judge, "judge_edge", by_parent)

    assert _edges(review_edges(_ctx("tree shrub willow"), pairs)) == [("plant", "tree"), ("plant", "shrub"), *left]


def test_rejected_edge_under_a_root_is_dropped(judge):
    judge.answers = {"car": ("reject", 1.0), "cat": ("reject", 1.0)}

    assert _edges(review_edges(_ctx(), [_pair("entity", "car"), {**_pair("animal", "cat"), "evidence": [{"method": "hearst"}]}])) == []


def test_missing_verdicts_change_nothing_and_are_reported(judge):
    judge.answers = {"cat": None, "dog": None, "car": None, "carnivore": None}

    assert _edges(review_edges(_ctx(), _tree())) == _edges(_tree())
    assert judge.events == [("WARN", "LLM edge judge progress: 4/4 candidates, 0 verdicts, 0 rejected")]
