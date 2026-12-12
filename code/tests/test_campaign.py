import asyncio
import csv
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import Experiment, generate, review
from evaluation.main import validate
from evidence import DATA, Archive, latest, requests
from main import baseline, readback, serialize
from strategy import (
    aggregate,
    cents,
    comparisons,
    feasibility,
    optimize,
    passes,
    shared,
)


@pytest.fixture(scope="module")
def archive():
    return Archive()


def test_cutoff_and_order():
    rows = [
        dict(event="qualifying", reported_on=f"2026-01-0{i}", count=i)
        for i in (2, 3, 1)
    ]
    for order in (rows, rows[::-1]):
        assert latest(order, ["event"], "2026-01-02") == [rows[0]]
    assert not latest(
        [dict(rows[0], effective_on="2026-02-01")], ["event"], "2026-01-03"
    )


def test_signed_definition(archive):
    c = archive.case(
        next(
            r
            for r in requests(False)
            if "signed seven-day reconciliation" in r.question
        )
    )
    assert all("Operational dashboard" not in str(d) for d in c.deliveries.values())
    assert any("Signed seven-day" in str(d) for d in c.deliveries.values())


def test_zero_and_pending(archive):
    c = archive.case(requests(True)[0])
    m = optimize(c)[2]
    pending = next(x for x in m if x.secondary.status == "pending")
    assert pending.secondary.value is pending.secondary.meets_limit is None
    rows = c.groups[pending.key]
    s = rows[0]["reviews"][0]
    s.update(numerator=0, settles_on=None)
    assert aggregate(c, pending.key, rows).secondary.value == 0
    s["denominator"] = 0
    assert aggregate(c, pending.key, rows).secondary.meets_limit is None
    rows[0]["reviews"] = []
    assert aggregate(c, pending.key, rows).secondary.status == "unavailable"


def test_budget_and_source_tampering(archive):
    c = archive.case(requests(True)[0])
    p = baseline(c)
    assert not validate(c, p)
    p.allocations_json[0].allocation_usd += 1
    p.evidence_refs_json[0].source_id = "invented"
    assert "budget mismatch" in validate(c, p)
    assert any("unknown sources" in x for x in validate(c, p))


def test_guardrails_and_clicks(archive):
    c = archive.case(requests(True)[0])
    before = optimize(c)[0]
    for row in c.deliveries.values():
        row["clicks"] = 1000000
    assert optimize(c)[0] == before
    for s in c.scopes.values():
        s["eligible"] = 0
    assert not optimize(c)[0]
    assert passes(c.request, 1, 10)
    c.request.secondary_operator = ">="
    assert passes(c.request, 1, 10) and not passes(c.request, 0, 10)
    assert cents("1.005") == 101


def test_shared_and_discrete(archive):
    items = requests(False)
    for r in items:
        ads, cap = shared(r)
        if ads:
            funds = optimize(archive.case(r))[0]
            assert (
                sum(
                    cents(x["allocation_usd"])
                    for x in funds
                    if x["ad_variant_id"] in ads
                )
                <= cap
            )
    menus = [
        optimize(archive.case(r))[1]
        for r in items
        if "fixed booking options" in r.question
    ]
    assert sorted(menus) == [0, 20]


def test_peer_isolation(archive):
    for r in requests(False):
        c = archive.case(r)
        for d in c.deliveries.values():
            s = c.scopes[d["scope_id"]]
            assert s["case_id"] == r.case_id or (
                s["case_id"] is None and d["delivery_id"] in r.question
            )
            assert d["delivery_date"] <= r.as_of.isoformat()
            assert all(
                x["reported_on"] <= r.as_of.isoformat()
                for x in d["reviews"] + d["outcomes"]
            )
        if any(x["ad_source"] == "peer" for x in c.catalog.values()):
            assert all(
                c.catalog[f["ad_variant_id"]]["ad_source"] == "campaign"
                for f in optimize(c)[0]
            )


def test_test_terms():
    t = Experiment(
        arms=["a", "b"],
        varied=["headline"],
        held_fixed=["offer"],
        decision_rule="lower cost",
        per_arm_usd=25,
        fee_usd=3,
        sample_per_arm=26,
        available_per_arm=30,
        daily_per_arm=20,
        delivery_days=None,
        lag_days=2,
        start="2026-06-01",
        deadline="2026-06-04",
    )
    f = feasibility(t, 52)
    assert f["estimated_cost_usd"] == 53 and not f["fits_budget"]
    assert f["result_date"] == date(2026, 6, 5) and not f["fits_deadline"]


def test_arms(archive):
    c = next(c for c in map(archive.case, requests(False)) if len(c.tests) > 2)
    finding = comparisons(c)[0].finding
    assert all(t["delivery_id"] in finding for t in c.tests)


def test_samples_and_csv(archive):
    items = requests(True)
    plans = [baseline(archive.case(r)) for r in items]
    text = serialize(plans)
    assert readback(text, [r.case_id for r in items]) == plans
    with pytest.raises(ValueError):
        readback(text, [])
    with (DATA / "sample_output.csv").open(encoding="utf8") as f:
        for p, w in zip(plans, csv.DictReader(f), strict=True):
            assert p.case_id == w["case_id"]
            assert p.unallocated_budget_usd == float(w["unallocated_budget_usd"])
            assert all(
                x.model_dump() in json.loads(w["allocations_json"])
                for x in p.allocations_json
            )


def test_structured_tool_loop(archive):
    class Fake:
        calls = iter(
            [
                ("performance", {}),
                ("solve", {"exclusions": []}),
                (
                    "finish",
                    dict(rationale="Fixture", creative=[], proposal=None, citations=[]),
                ),
            ]
        )

        async def call(self, trace, role, **kwargs):
            if role == "evaluator":
                return SimpleNamespace(output_text='{"errors":[],"warnings":[]}')
            name, args = next(self.calls)
            return SimpleNamespace(
                output=[
                    SimpleNamespace(
                        type="function_call",
                        name=name,
                        arguments=json.dumps(args),
                        call_id=name,
                    )
                ]
            )

    c = archive.case(requests(True)[0])
    trace = {"steps": []}
    p = asyncio.run(generate(c, Fake(), trace, []))
    assert not validate(c, p)
    assert not asyncio.run(review(c, Fake(), trace, p)).errors
    assert len(trace["steps"]) == 3


def test_retry_resume(tmp_path, monkeypatch):
    from argparse import Namespace

    import main
    from agent import Review

    class TestProvider:
        prices = {}
        source = "testing"

        def __init__(self, history):
            pass

        async def check(self):
            pass

    calls = []

    async def candidate(c, provider, trace, feedback):
        calls.append(feedback)
        trace["excluded"] = []
        return baseline(c)

    async def audit(*args):
        return Review(errors=["check wording"] if len(calls) == 1 else [], warnings=[])

    monkeypatch.setattr(main, "Provider", TestProvider)
    monkeypatch.setattr(main, "generate", candidate)
    monkeypatch.setattr(main, "review", audit)
    monkeypatch.setattr(main, "CACHE", tmp_path)
    args = Namespace(
        sample=True,
        case_id=requests(True)[0].case_id,
        offline=False,
        evaluate_only=False,
        resume=False,
        concurrency=1,
    )
    asyncio.run(main.run(args))
    assert len(calls) == 2 and calls[-1]["correct"] == ["check wording"]
    args.resume = True
    asyncio.run(main.run(args))
    assert len(calls) == 2
    args.evaluate_only = True
    asyncio.run(main.run(args))


def test_provider_sdk_roundtrip(monkeypatch):
    import httpx
    from provider import Provider

    for role in ("REASONING", "VISION", "EVALUATOR"):
        monkeypatch.setenv("OPENAI_" + role + "_MODEL", "fixture")
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    monkeypatch.setenv("MODEL_PRICES_JSON", '{"fixture":[1,0.5,2]}')
    monkeypatch.setenv("MAX_RUN_COST_USD", "1")
    monkeypatch.setenv("PRICE_SOURCE", "unit test")

    def respond(request):
        assert json.loads(request.content)["store"] is False
        return httpx.Response(
            200,
            json=dict(
                id="test",
                object="response",
                created_at=1,
                model="fixture",
                status="completed",
                output=[],
                usage=dict(
                    input_tokens=150,
                    input_tokens_details=dict(cached_tokens=100),
                    output_tokens=30,
                    output_tokens_details=dict(reasoning_tokens=0),
                    total_tokens=180,
                ),
            ),
        )

    async def run():
        provider = Provider([])
        await provider.client.close()
        from openai import AsyncOpenAI

        provider.client = AsyncOpenAI(
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
        )
        trace = {"calls": []}
        await provider.call(trace, "reasoning", input="fixture")
        assert provider.spent == pytest.approx(0.00016)
        provider.max_cost = provider.spent
        with pytest.raises(RuntimeError):
            await provider.call(trace, "reasoning", input="fixture")
        await provider.client.close()

    asyncio.run(run())
