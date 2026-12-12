import csv
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from schemas import Request

CODE = Path(__file__).resolve().parent
ROOT = CODE.parent
DATA = ROOT / "dataset"
TABLES = {
    "ads": "ad_id campaign_id ad_copy cta media_path ad_source brand",
    "case_scopes": "scope_id case_id country region audience platform channel device os language age_band eligible max_spend_usd",
    "delivery_report": "delivery_id scope_id delivery_date impressions clicks interactions video_starts spend_usd ad_id",
    "ad_limits": "limit_id scope_id ad_id max_spend_usd remaining_capacity effective_on reported_on reason",
    "outcome_reports": "report_id delivery_id event stage count reported_on settles_on measurement_definition",
    "secondary_reports": "report_id delivery_id metric numerator denominator window_days reported_on settles_on",
    "ab_tests": "comparison_id arm_id delivery_id assignment_method changed_element held_fixed reported_on",
    "video_segment_metrics": "segment_report_id delivery_id segment_start_ms segment_end_ms playbacks_at_start playbacks_at_end cta_clicks reported_on",
}


def requests(sample):
    path = DATA / (
        "sample_marketing_requests.csv" if sample else "marketing_requests.csv"
    )
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [
            Request(**{k: v or None for k, v in row.items()})
            for row in csv.DictReader(f)
        ]


def latest(rows, keys, cutoff):
    results = {}
    for row in rows:
        if row["reported_on"] > cutoff or (row.get("effective_on") or "") > cutoff:
            continue
        key = tuple(row[k] for k in keys)

        def order(item):
            return (
                item.get("effective_on") or "",
                item["reported_on"],
                str(sorted(item.items())),
            )

        if key not in results or order(row) > order(results[key]):
            results[key] = row
    return list(results.values())


@dataclass
class Case:
    request: Request
    brief: str
    scopes: dict
    catalog: dict
    deliveries: dict
    limits: list
    tests: list
    segments: list
    groups: dict = field(default_factory=dict)
    observations: dict = field(default_factory=dict)


class Archive:
    """Index immutable kickoff tables once. Only expose cutoff-filtered subsets to tools."""

    def __init__(self):
        self.index = {}
        for name, columns in TABLES.items():
            path = DATA / (name + ".sqlite")
            connection = sqlite3.connect(
                (
                    "file://" + path.as_posix()
                    if path.as_posix().startswith("//")
                    else path.as_uri()
                )
                + "?mode=ro&immutable=1",
                uri=True,
            )
            try:
                fields = {
                    r[1]
                    for r in connection.execute(
                        "SELECT * FROM pragma_table_info(?)", (name,)
                    )
                }
                if not fields.issuperset(columns.split()):
                    raise ValueError(f"{name} missing {set(columns.split()) - fields}")
                connection.row_factory = sqlite3.Row
                key = {
                    "case_scopes": "case_id",
                    "ads": "ad_id",
                    "delivery_report": "scope_id",
                    "ad_limits": "scope_id",
                }.get(name, "delivery_id")
                index = defaultdict(list)
                for row in connection.execute(f'SELECT * FROM "{name}"'):
                    index[row[key]].append(dict(row))
                self.index[name] = dict(index)
            finally:
                connection.close()
        self.briefs = {}
        for path in (DATA / "campaign_briefs").glob("*.md"):
            text = path.read_text(encoding="utf8")
            self.briefs[re.search(r"campaign_\d+", text)[0]] = text

    def case(self, request):
        cutoff = request.as_of.isoformat()

        def records(table, ids):
            return [row.copy() for key in ids for row in self.index[table].get(key, [])]

        scopes = {s["scope_id"]: s for s in records("case_scopes", [request.case_id])}
        # Peer scopes have no case owner. Permit only a specifically named reference.
        named = set(re.findall(r"delivery_\d+", request.question))
        if named or "peer" in request.question.lower():
            for s in self.index["case_scopes"].get(None, []):
                for d in records("delivery_report", [s["scope_id"]]):
                    if d["delivery_id"] in named and d["delivery_date"] <= cutoff:
                        scopes[s["scope_id"]] = s.copy()
        deliveries = {}
        for row in records("delivery_report", scopes):
            if row["delivery_date"] > cutoff:
                continue
            key = row["delivery_id"]
            if scopes[row["scope_id"]]["case_id"] is None and key not in named:
                continue
            reports = [
                r
                for r in records("outcome_reports", [key])
                if not (r["measurement_definition"] or "")
                .lower()
                .startswith(("operational dashboard", "dashboard placeholder"))
            ]
            outcomes = latest(reports, ["stage", "event"], cutoff)
            reviews = latest(
                records("secondary_reports", [key]), ["metric", "window_days"], cutoff
            )
            deliveries[key] = dict(row, outcomes=outcomes, reviews=reviews)
        catalog = {
            ad["ad_id"]: ad
            for ad in records("ads", {d["ad_id"] for d in deliveries.values()})
        }
        limits = latest(records("ad_limits", scopes), ["ad_id", "scope_id"], cutoff)
        tests = latest(
            records("ab_tests", deliveries),
            ["comparison_id", "arm_id", "delivery_id"],
            cutoff,
        )
        segments = latest(
            records("video_segment_metrics", deliveries),
            ["delivery_id", "segment_start_ms", "segment_end_ms"],
            cutoff,
        )
        case = Case(
            request,
            self.briefs[request.campaign_id],
            scopes,
            catalog,
            deliveries,
            limits,
            tests,
            segments,
        )
        for d in deliveries.values():
            case.groups.setdefault((d["ad_id"], d["scope_id"]), []).append(d)
        return case
