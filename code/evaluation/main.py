from collections import Counter
from decimal import Decimal

from agent import registry
from strategy import cents, comparisons, optimize, shared, terms


def validate(case, plan, excluded=(), diagnostic=False):
    """Replay from archived evidence, then independently check counts and pooled budgets."""
    errors = []
    r = case.request
    expected, left, metrics, _ = optimize(case, excluded)
    if plan.case_id != r.case_id:
        errors.append("wrong case")
    if [
        x.model_dump() for x in plan.allocations_json
    ] != expected or plan.unallocated_budget_usd != left:
        errors.append("allocation differs from constrained optimum")
    if plan.decision_metrics_json != metrics:
        errors.append("metrics differ from source replay")
    keys = {m.key: m for m in plan.decision_metrics_json}
    funds = plan.allocations_json
    if len({x.key for x in funds}) != len(funds):
        errors.append("duplicate allocation")
    if sum(Decimal(str(x.allocation_usd)) for x in funds) + Decimal(
        str(plan.unallocated_budget_usd)
    ) != Decimal(str(r.budget_usd)):
        errors.append("budget mismatch")
    sources = registry(case)
    cited = {x.source_id for x in plan.evidence_refs_json}
    if cited - set(sources):
        errors.append("unknown sources " + str(sorted(cited - set(sources))))
    for x in plan.creative_recommendations_json:
        if (
            x.source_id not in cited
            or (x.ad_variant_id and x.ad_variant_id not in case.catalog)
            or not x.reference
        ):
            errors.append("missing creative reference")
    if not diagnostic and any(
        "trafficking handoff" in x["reason"] for x in case.limits
    ):
        for ad, entry in case.catalog.items():
            if (
                entry["media_path"]
                and entry["ad_source"] == "campaign"
                and not case.observations.get(ad)
            ):
                errors.append("inspect served media for " + ad)
    if not diagnostic:
        for entry in plan.creative_recommendations_json:
            ad = entry.ad_variant_id
            if (
                ad in case.catalog
                and case.catalog[ad]["media_path"]
                and any(
                    word in entry.element.lower()
                    for word in ("video", "image", "frame", "shot", "still", "gallery")
                )
            ):
                if not case.observations.get(ad):
                    errors.append("inspect " + ad + " before making visual claims")
        for comparison in plan.comparisons_json:
            if comparison.status == "proposed" and len(comparison.arms) != 2:
                errors.append("expected two test arms")
    scopes = Counter()
    ads, shared_limit = shared(r)
    combined = 0
    projected = []
    for allocation in funds:
        ad, scope = allocation.key
        if allocation.key not in case.groups or allocation.key not in keys:
            errors.append("unsupported delivery")
            continue
        m = keys[allocation.key]
        if not set(m.delivery_ids + [ad, scope]) <= cited:
            errors.append("missing delivery citation")
        if (
            not case.scopes[scope]["eligible"]
            or case.catalog[ad]["ad_source"] != "campaign"
            or case.catalog[ad]["campaign_id"] != r.campaign_id
        ):
            errors.append("ineligible placement")
        amount = cents(allocation.allocation_usd)
        scopes[scope] += amount
        if ad in ads:
            combined += amount
        limit, unit = terms(case, m.key)
        if limit.get("max_spend_usd") is not None and amount > cents(
            limit["max_spend_usd"]
        ):
            errors.append("ad cap exceeded")
        if m.secondary.status == "projected":
            projected.append(m)
            continue
        rows = case.groups[m.key]
        outcomes = [
            o
            for row in rows
            for o in row["outcomes"]
            if o["event"] == r.success_event and o["stage"] == "outcome"
        ]
        reviews = [
            s
            for row in rows
            for s in row["reviews"]
            if s["metric"] == r.secondary_metric
        ]
        if any(x["report_id"] not in cited for x in outcomes + reviews):
            errors.append("missing numerical source")
        if (
            len(outcomes) != len(rows)
            or len(reviews) != len(rows)
            or any(o["count"] is None for o in outcomes)
            or any(s["numerator"] is None or not s["denominator"] for s in reviews)
        ):
            errors.append("incomplete evidence")
            continue
        count = sum(x["count"] for x in outcomes)
        spend = sum(Decimal(str(x["spend_usd"])) for x in rows)
        n = sum(x["numerator"] for x in reviews)
        d = sum(x["denominator"] for x in reviews)
        if not count or not spend:
            errors.append("no qualifying yield")
            continue
        if (
            limit.get("remaining_capacity") is not None
            and amount * count > 100 * spend * limit["remaining_capacity"]
        ):
            errors.append("fulfillment capacity")
        if (m.numerator, m.denominator, m.qualifying_outcomes) != (n, d, count):
            errors.append("underlying totals")
        rate = Decimal(100 * n) / d
        bound = Decimal(str(r.secondary_limit_pct))
        if (
            rate > bound if r.secondary_operator == "<=" else rate < bound
        ) or m.secondary.meets_limit is not True:
            errors.append("secondary violation")
        basis = spend
        if m.projected_outcomes is not None:
            basis = Decimal(amount) / 100
            count = int(count * basis / spend)
        primary = count
        if r.objective == "cost_per_outcome":
            primary = spend / count
        elif r.objective == "net_value":
            primary = Decimal(count * (unit or 0)) / 100 - basis
        if m.primary.value is None or abs(float(primary) - m.primary.value) > 1e-6:
            errors.append("primary arithmetic")
    if projected:
        if sum(x.numerator for x in projected) * 100 > r.secondary_limit_pct * sum(
            x.denominator for x in projected
        ):
            errors.append("portfolio approval")
    if combined > shared_limit:
        errors.append("shared ceiling exceeded")
    for scope, total in scopes.items():
        cap = case.scopes[scope]["max_spend_usd"]
        if cap is not None and total > cents(cap):
            errors.append("scope cap exceeded")
    if [x for x in plan.comparisons_json if x.status == "analyzed"] != comparisons(
        case
    ):
        errors.append("arm evidence mismatch")
    for x in plan.comparisons_json:
        if x.status == "proposed":
            if x.comparison_id or not x.decision_rule:
                errors.append("incomplete proposal")
            if x.estimated_cost_usd is not None and (
                x.available_for_test_usd != left
                or x.fits_budget != (x.estimated_cost_usd <= left)
            ):
                errors.append("test budget mismatch")
    return errors
