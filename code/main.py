import argparse
import asyncio
import csv
import hashlib
import io
import json
import os
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone

from agent import Advice, assemble, context, dump, generate, review
from dotenv import load_dotenv
from evaluation.main import validate
from evidence import CODE, DATA, ROOT, Archive, requests
from provider import Provider
from schemas import Plan
from strategy import optimize

load_dotenv(CODE / ".env")
HEADER = list(Plan.model_fields)
CACHE = ROOT / ".campaigniq"


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temp.write_text(text, encoding="utf8", newline="\n")
    temp.replace(path)


def serialize(plans):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=HEADER, lineterminator="\n")
    writer.writeheader()
    for plan in plans:
        row = plan.model_dump(mode="json")
        for key in HEADER:
            if key.endswith("_json"):
                if key == "comparisons_json":
                    for item in row[key]:
                        for k in list(item):
                            if item[k] is None and k != "comparison_id":
                                del item[k]
                row[key] = dump(row[key])
        writer.writerow(row)
    return buf.getvalue()


def readback(text, ids):
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames != HEADER or "\r" in text:
        raise ValueError("invalid header or line endings")
    result = []
    for row in reader:
        for key in HEADER:
            if key.endswith("_json"):
                row[key] = json.loads(row[key])
        result.append(Plan.model_validate(row))
    if [x.case_id for x in result] != ids or len(set(ids)) != len(ids):
        raise ValueError("case coverage or order mismatch")
    return result


def baseline(c):
    solution = optimize(c)
    rationale = f"Diagnostic only. Rank by {c.request.objective} per spend subject to {c.request.secondary_metric}. Balance USD {solution[1]}."
    return assemble(
        c,
        solution,
        Advice(rationale=rationale, creative=[], proposal=None, citations=[]),
    )


def diagnostic(archive, items, sample):
    plans = [baseline(archive.case(r)) for r in items]
    text = serialize(plans)
    checked = readback(text, [r.case_id for r in items])
    errors = {
        r.case_id: e
        for r, p in zip(items, checked)
        if (e := validate(archive.case(r), p, diagnostic=True))
    }
    print("Offline checks", len(checked), "failures", errors)
    if sample:
        with (DATA / "sample_output.csv").open(encoding="utf8") as f:
            worked = {r["case_id"]: r for r in csv.DictReader(f)}
        lines = [
            "# Offline sample comparison",
            "",
            "Allocation equality ignores order. Metrics compare primary and secondary values rounded to two decimals. Additional scopes are retained. Creative advice and proposed tests require a live run.",
            "",
            "|Case|Allocations and balance|Matched metric pairs / reference|Completed arms (plans / worked)|Citations in common / worked|",
            "|---|---|---|---|---|",
        ]
        matches = 0
        for p in checked:
            w = worked[p.case_id]

            def amounts(rows):
                return sorted(
                    (x["ad_variant_id"], x["scope"]["scope_id"], x["allocation_usd"])
                    for x in rows
                )

            match = amounts(p.model_dump()["allocations_json"]) == amounts(
                json.loads(w["allocations_json"])
            ) and p.unallocated_budget_usd == float(w["unallocated_budget_usd"])
            matches += match

            def pairs(rows):
                return {
                    (
                        x["ad_variant_id"],
                        x["scope"]["scope_id"],
                        *[
                            round(x[k]["value"], 2)
                            if x[k]["value"] is not None
                            else None
                            for k in ("primary", "secondary")
                        ],
                    )
                    for x in rows
                }

            target = pairs(json.loads(w["decision_metrics_json"]))
            same = len(target & pairs(p.model_dump()["decision_metrics_json"]))
            refs = {x["source_id"] for x in json.loads(w["evidence_refs_json"])}
            complete = sum(
                x["status"] == "analyzed" for x in json.loads(w["comparisons_json"])
            )
            lines.append(
                f"|{p.case_id}|{match}|{same}/{len(target)}|{len(p.comparisons_json)}/{complete}|{len(refs & {x.source_id for x in p.evidence_refs_json})}/{len(refs)}|"
            )
        print("Allocation matches", matches)
        if len(items) == len(worked):
            atomic(
                CODE / "evaluation/sample.md",
                "\n".join(lines)
                + f"\n\n{matches}/{len(items)} allocation matches. {len(errors)} deterministic failures.\n",
            )
            atomic(CACHE / "sample-diagnostic.csv", text)
    if errors:
        raise ValueError("diagnostic failures")


def reports(directory, traces, run, prices, source):
    counts = Counter(x["verdict"] for x in traces)
    lines = [
        "# CampaignIQ evaluation",
        f"Run {run} across {len(traces)} requests. "
        + ", ".join(f"{k} {counts[k]}" for k in ["pass", "warning", "fail"]),
        "",
        "Checks replay cutoff evidence and arms, recompute funded totals and guardrails, and verify allocation ceilings and source IDs. A separate model reviews creative claims, comparison design and rationale. Visual review relies on extracted observations.",
        "",
    ]
    usage = defaultdict(Counter)
    unknown = 0
    for t in traces:
        notes = t.get("errors", []) + t.get("warnings", [])
        lines.append(
            f"- {t['case_id']} **{t['verdict']}** {' / '.join(notes) or 'Budget, evidence, metrics and semantic checks passed.'} See traces/{t['case_id']}.json, {len(t['steps'])} steps, {len(t['attempts'])} attempts."
        )
        for call in t["calls"]:
            unknown += int(call.get("missing_usage", False))
            usage[call["model"]].update(
                {k: call[k] for k in ["input", "cached", "output", "cost"]}
            )
            usage[call["model"]]["calls"] += 1
    atomic(directory / "evaluation.md", "\n".join(lines) + "\n")
    total = sum(usage.values(), Counter())
    report = [
        "# OpenAI usage",
        f"Run {run}. USD per million tokens (input, cached input, output) {prices}. Source {source}.",
        "|Model|Calls|Input|Cached|Output|Tokens|USD|",
        "|---|---|---|---|---|---|---|",
    ]
    for model, u in [*usage.items(), ("Total", total)]:
        report.append(
            f"|{model}|{u['calls']}|{u['input']}|{u['cached']}|{u['output']}|{u['input'] + u['output']}|{u['cost']:.6f}|"
        )
    report.append(
        f"Per request {(total['input'] + total['output']) / len(traces):.1f} tokens and USD {total['cost'] / len(traces):.6f}. Unpriced calls with missing usage {unknown}. Failed requests {counts['fail']}."
    )
    atomic(directory / "usage_report.md", "\n".join(report) + "\n")
    print(report[-1])


async def run(args):
    archive = Archive()
    items = requests(args.sample)
    if args.case_id:
        items = [r for r in items if r.case_id == args.case_id]
    if not items:
        raise ValueError("unknown case for selected split")
    if args.offline:
        return diagnostic(archive, items, args.sample)
    full = not args.sample and not args.case_id
    folder = CACHE / ("sample" if args.sample else "scored") / (args.case_id or "all")
    out = ROOT / "output.csv" if full else folder / "output.csv"
    ids = [r.case_id for r in items]
    if args.evaluate_only:
        plans = readback(out.read_bytes().decode(), ids)
        for r, p in zip(items, plans):
            trace = json.loads(
                ((CODE / "traces" if full else folder) / f"{r.case_id}.json").read_text(
                    encoding="utf8"
                )
            )
            c = archive.case(r)
            c.observations = trace.get("media", {})
            if (
                trace["verdict"] == "fail"
                or Plan.model_validate(trace["plan"]) != p
                or validate(c, p, list(map(tuple, trace["excluded"])))
            ):
                raise ValueError("failed trace replay " + r.case_id)
        print("Verified", len(plans), "plans")
        return
    signature = hashlib.sha256()
    for path in sorted(
        [
            *CODE.glob("*.py"),
            *CODE.glob("evaluation/*.py"),
            *DATA.glob("*.sqlite"),
            *DATA.glob("*requests.csv"),
            *DATA.glob("campaign_briefs/*.md"),
        ]
    ):
        signature.update(path.read_bytes())
    for path in sorted((DATA / "media").rglob("*")):
        if path.is_file():
            signature.update(
                str(
                    (
                        path.relative_to(DATA),
                        path.stat().st_size,
                        path.stat().st_mtime_ns,
                    )
                ).encode()
            )
    for key in (
        "OPENAI_REASONING_MODEL",
        "OPENAI_VISION_MODEL",
        "OPENAI_EVALUATOR_MODEL",
        "MODEL_PRICES_JSON",
    ):
        signature.update(os.getenv(key, "").encode())
    fingerprint = signature.hexdigest()
    meta = folder / "run.json"
    run_id = datetime.now(timezone.utc).isoformat()
    old = {}
    if args.resume and meta.exists():
        saved = json.loads(meta.read_text())
        if saved["fingerprint"] != fingerprint:
            raise ValueError("inputs changed, start a new run")
        run_id = saved["run"]
        for path in folder.glob("case_*.json"):
            t = json.loads(path.read_text(encoding="utf8"))
            if t["run"] == run_id:
                old[t["case_id"]] = t
    provider = Provider([call for t in old.values() for call in t["calls"]])
    await provider.check()
    atomic(meta, dump(dict(run=run_id, fingerprint=fingerprint)))
    sem = asyncio.Semaphore(args.concurrency)

    async def one(r):
        previous = old.get(r.case_id)
        if previous and previous["verdict"] != "fail":
            return previous
        async with sem:
            c = archive.case(r)
            trace = previous or dict(
                run=run_id,
                case_id=r.case_id,
                context=context(c),
                calls=[],
                steps=[],
                attempts=[],
                records=c.deliveries,
            )
            trace.update(verdict="fail", errors=[], warnings=[])

            try:
                feedback = []
                for _ in range(1 + int(os.getenv("MAX_CORRECTION_ATTEMPTS", "2"))):
                    plan = await generate(c, provider, trace, feedback)
                    errors = validate(c, plan, list(map(tuple, trace["excluded"])))
                    if not errors:
                        audit = await review(c, provider, trace, plan)
                        errors = audit.errors
                        trace["warnings"] = audit.warnings
                    trace["attempts"].append(
                        dict(plan=plan, errors=errors, warnings=trace["warnings"])
                    )
                    trace.update(errors=errors, plan=plan)
                    if not errors:
                        trace["verdict"] = "warning" if trace["warnings"] else "pass"
                        break
                    feedback = dict(previous=plan, correct=errors)
            except Exception as exc:
                trace["errors"] = [
                    type(exc).__name__,
                    str(exc)[:160]
                    if type(exc) is RuntimeError
                    else "Check model configuration, response and input",
                ]
            atomic(folder / (r.case_id + ".json"), dump(trace))
            print(r.case_id, trace["verdict"], trace["errors"], flush=True)
            return trace

    # A complete first request exercises real tool calls and review before fan-out.
    first = await one(items[0])
    if first["verdict"] == "fail":
        reports(folder, [first], run_id, provider.prices, provider.source)
        raise RuntimeError("smoke failed, see " + str(folder))
    traces = [first, *await asyncio.gather(*(one(r) for r in items[1:]))]
    reports(folder, traces, run_id, provider.prices, provider.source)
    if any(t["verdict"] == "fail" for t in traces):
        raise RuntimeError("incomplete batch, use --resume")
    plans = [Plan.model_validate(t["plan"]) for t in traces]
    text = serialize(plans)
    if readback(text, ids) != plans:
        raise ValueError("round trip mismatch")
    if full:
        for t in traces:
            atomic(CODE / "traces" / (t["case_id"] + ".json"), dump(t))
        for name in ("evaluation.md", "usage_report.md"):
            atomic(
                CODE / "evaluation" / name, (folder / name).read_text(encoding="utf8")
            )
    atomic(out, text)
    readback(out.read_bytes().decode(), ids)
    print(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    split = parser.add_mutually_exclusive_group()
    split.add_argument("--sample", action="store_true")
    split.add_argument("--full", action="store_true")
    parser.add_argument("--case-id")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="diagnostics only, never produces scored output",
    )
    parser.add_argument("--evaluate-only", "--validate", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--concurrency", type=int, default=int(os.getenv("MAX_CONCURRENCY", "3"))
    )
    args = parser.parse_args()
    if args.concurrency < 1:
        parser.error("positive concurrency required")
    asyncio.run(run(args))
