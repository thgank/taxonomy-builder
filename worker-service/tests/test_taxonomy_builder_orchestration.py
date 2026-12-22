from types import SimpleNamespace

import pytest

from app.pipeline import taxonomy_builder

MESSAGE = {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"}
THRESHOLDS = {"min_edge_density": 0.2, "min_largest_component_ratio": 0.4, "max_hubness": 50, "max_lexical_noise_rate": 0.05}


def _pair(parent, child):
    return {"hypernym": parent, "hyponym": child, "score": 0.8, "evidence": {"method": "lexicon"}}


@pytest.fixture
def build(monkeypatch):
    """Runs the stage on ready pairs and returns what it did."""

    def run(pairs, terms="cat dog", message=MESSAGE, cancelled=False, **settings):
        done = SimpleNamespace(events=[], statuses=[], stored=None, finished=[])
        ctx = SimpleNamespace(
            concepts=[SimpleNamespace(canonical=term) for term in terms.split()],
            settings=SimpleNamespace(quality_thresholds=THRESHOLDS, **{"enforce_quality_gate": False, **settings}),
        )

        def store(_ctx, pairs):
            done.stored = pairs
            return len(pairs)

        fakes = {
            "load_build_context": lambda *args: ctx,
            "build_pairs": lambda _ctx: pairs,
            "review_edges": lambda _ctx, pairs: pairs,
            "is_job_cancelled": lambda *args: cancelled,
            "persist_taxonomy_edges": store,
            "finalize_success": lambda _ctx, stored, **kwargs: done.finished.append((stored, kwargs["mark_taxonomy_ready"])),
            "finalize_empty": lambda _ctx, message, **kwargs: done.finished.append((message, kwargs["mark_taxonomy_ready"])),
            "add_job_event": lambda _session, _job, level, message: done.events.append((level, message)),
            "update_job_status": lambda _session, _job, status, **kwargs: done.statuses.append((status, kwargs.get("error_message"))),
            "update_taxonomy_status": lambda _session, _version, status: done.statuses.append(status),
        }
        for name, fake in fakes.items():
            monkeypatch.setattr(taxonomy_builder, name, fake)
        taxonomy_builder.handle_build(None, message)
        return done

    return run


def test_edges_are_stored(build):
    pairs = [_pair("animal", "cat"), _pair("animal", "dog")]

    done = build(pairs)

    assert done.stored == pairs
    assert done.finished == [(2, True)]
    assert ("INFO", "After post-processing: 2 edges") in done.events
    # the class "animal" is a node as well, so nothing here is larger than the whole graph
    assert ("INFO", "Quality gate metrics: edge_density=0.667, largest_component_ratio=1.000, hubness=1.000, lexical_noise_rate=0.000") in done.events


def test_whole_pipeline_is_ready_only_after_the_evaluation(build):
    assert build([_pair("animal", "cat")], message={**MESSAGE, "jobType": "FULL_PIPELINE"}).finished == [(1, False)]


@pytest.mark.parametrize(
    ("terms", "message"), [("", "No concepts found — skipping build"), ("cat dog", "No taxonomy relations found")]
)
def test_nothing_to_store(build, terms, message):
    done = build([], terms)

    assert done.finished == [(message, True)]
    assert done.stored is None


def test_cancelled_job_stores_nothing(build):
    done = build([_pair("animal", "cat")], cancelled=True)

    assert done.stored is None and done.finished == []


def test_quality_gate_warns_and_fails_the_job_only_if_enforced(build):
    pairs, terms = [_pair("animal", "cat")], "cat dog car truck bus"

    warned, failed = build(pairs, terms), build(pairs, terms, enforce_quality_gate=True)

    violation = "edge_density 0.167 < 0.200; largest_component_ratio 0.333 < 0.400"
    assert ("WARN", f"Quality gate violations: {violation}") in warned.events
    assert warned.finished == [(1, True)]
    assert failed.stored is None and failed.finished == []
    assert failed.statuses[-2:] == ["FAILED", ("FAILED", f"Quality gate failed: {violation}")]
