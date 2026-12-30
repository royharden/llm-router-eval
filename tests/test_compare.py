import csv
import json
from pathlib import Path

import pytest

from llm_router_eval.compare import Budget, compare, dispatch, examples, features, fit, trace


@pytest.fixture
def models():
    return {"bag": fit(1), "position": fit(4)}


def test_paired():
    with Path("fixtures/heldout.csv").open() as stream:
        cases = list(csv.reader(stream))
    prompts = {row[2] for row in cases}
    assert len(prompts) == len(cases) == 24
    assert prompts.isdisjoint(text for text, _ in examples())
    for slots in (1, 4):
        training = {features(t, slots).tobytes() for t, _ in examples()}
        assert training.isdisjoint(features(t, slots).tobytes() for t in prompts)
    reports = compare(cases)
    for report in reports.values():
        assert [r["target"] for r in report["rows"]] == [c[1] for c in cases]
        assert report["all"]["macs"] <= report["cap"]
        assert not report["breach"]
        assert report["easy"]["n"] == report["hard"]["n"] == 12
    router = reports["router"]
    assert router["all"]["correct"] >= reports["position"]["all"]["correct"] - 1
    assert router["all"]["macs"] <= 0.75 * reports["position"]["all"]["macs"]
    assert router["all"]["failed"] == 0
    for r in router["rows"]:
        assert r["attempts"][0]["model"] == ("bag" if r["difficulty"] == "easy" else "position")
        assert r["cost_usd"] is None and r["latency_ns"] > 0


@pytest.mark.parametrize("invalid", [True, False])
def test_fault(models, monkeypatch, invalid):
    def broken(text):
        if invalid:
            return "success"
        raise TimeoutError(text)

    monkeypatch.setattr(models["bag"], "predict", broken)
    budget = Budget(260)
    row = dispatch("refund", "router", models, budget)
    assert [a["state"] for a in row["attempts"]] == ["failed", "ok"]
    assert row["prediction"] == "billing"
    assert row["macs"] == budget.spent == 260
    assert "refund" not in json.dumps(row)
    assert dispatch("refund", "bag", models, Budget(260))["prediction"] is None


def test_no_overrun(models):
    budget = Budget(52)
    row = dispatch("refund instead login", "router", models, budget)
    assert [a["state"] for a in row["attempts"]] == ["denied", "ok"]
    assert budget.spent == 52
    assert dispatch("track", "router", models, budget)["prediction"] is None
    assert budget.spent == 52
    for bad in (-1, True, 1.5):
        with pytest.raises(ValueError):
            Budget(bad)
    with pytest.raises(ValueError):
        dispatch("x", "remote", models, budget)


def test_trace(models):
    source = json.loads(Path("fixtures/native.json").read_text())
    source["steps"][0]["content"] += " marker_42"
    result = trace(source, models, Budget(260))
    assert "marker_42" not in json.dumps(result)
    assert [s["args"]["macs"] for s in result["steps"]] == [52, 208]
    with pytest.raises(ValueError):
        trace({"steps": []}, models, Budget(0))


def test_two_failures(models):
    row = dispatch("unknown", "router", models, Budget(260))
    assert row["prediction"] is None and len(row["attempts"]) == 2
    assert all(a["state"] == "failed" for a in row["attempts"])


def test_validation_before_spend(models):
    with Budget(260) as budget:
        for bad in (None, {}, {"steps": [{"type": "message", "content": "track"}, None]}):
            with pytest.raises(ValueError):
                trace(bad, models, budget)
            assert budget.spent == 0
    assert compare([])["bag"]["all"]["p95_ns"] is None
    assert compare([("easy", "billing", "refund")])["router"]["hard"]["n"] == 0


def test_iterator_keeps_all_baselines_paired():
    cases = [("easy", "billing", "refund"), ("hard", "shipping", "cancel instead track")]
    for cap in (None, 416):
        reports = compare(iter(cases), cap)
        assert [r["all"]["n"] for r in reports.values()] == [2, 2, 2]
