import re
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from math import ceil

from schemas import Comparison, Decision


def cents(amount):
    return int(
        (Decimal(str(amount)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    )


def passes(r, n, d):
    if n is None or not d:
        return None
    bound = Decimal(str(r.secondary_limit_pct)) * d
    return n * 100 <= bound if r.secondary_operator == "<=" else n * 100 >= bound


def terms(case, key):
    r = case.request
    limit = next((x for x in case.limits if (x["ad_id"], x["scope_id"]) == key), {})
    value = r.outcome_value_usd
    signed = re.search(r"published and effective on ([\d-]+) are (.+)", r.question)
    if signed and signed[1] <= r.as_of.isoformat():
        prices = re.findall(
            r"\$([\d.]+) (?:per qualifying unit )?for (ad_\d+)", signed[2]
        )
        value = {a: float(v) for v, a in prices}.get(key[0], value)
    quote = re.search(r"Contribution is \$([\d.]+) per", limit.get("reason", ""))
    if quote:
        value = float(quote[1])
    return limit, None if value is None else cents(value) - cents(
        r.incentive_cost_usd or 0
    )


def aggregate(case, key, rows):
    r = case.request
    spend = sum(cents(x["spend_usd"]) for x in rows)
    outcomes = [
        o
        for x in rows
        for o in x["outcomes"]
        if o["stage"] == "outcome" and o["event"] == r.success_event
    ]
    reviews = [
        s for x in rows for s in x["reviews"] if s["metric"] == r.secondary_metric
    ]

    def status(records, field):
        if len(records) != len(rows):
            return "unavailable"
        if any(
            x[field] is None or (x["settles_on"] or "") > r.as_of.isoformat()
            for x in records
        ):
            return "pending"
        return "confirmed"

    ps = status(outcomes, "count")
    ss = status(reviews, "numerator")
    count = sum(o["count"] for o in outcomes) if ps == "confirmed" else None
    n = sum(s["numerator"] for s in reviews) if ss == "confirmed" else None
    d = (
        sum(s["denominator"] for s in reviews)
        if reviews and all(s["denominator"] is not None for s in reviews)
        else None
    )
    if ss == "confirmed" and (not d or any(not s["denominator"] for s in reviews)):
        ss = "unavailable"
    if ss == "confirmed" and (
        len({s["window_days"] for s in reviews}) > 1
        or any(
            s["window_days"] < 7 for s in reviews if "seven_day" in r.secondary_metric
        )
    ):
        ss = "partial_window"
    limit, unit = terms(case, key)
    forecast = None
    price = limit.get("max_spend_usd")
    if "whole" in r.question.lower() and price and spend and count is not None:
        forecast = cents(price) * count // spend
        ps = "projected"
    total = forecast if forecast is not None else count
    primary = None
    if r.objective == "cost_per_outcome":
        primary = spend / 100 / count if count else None
    elif r.objective == "max_confirmed_outcomes":
        primary = total
    elif unit is not None and total is not None:
        primary = (
            unit * total - (cents(price) if forecast is not None else spend)
        ) / 100
    if primary is None and ps != "pending":
        ps = "unavailable"
    return Decision(
        ad_variant_id=key[0],
        scope={"scope_id": key[1]},
        spend_usd=spend / 100,
        delivery_ids=[x["delivery_id"] for x in rows],
        qualifying_outcomes=count,
        projected_outcomes=forecast,
        numerator=n,
        denominator=d,
        primary=dict(
            name=r.objective,
            unit="count" if r.objective == "max_confirmed_outcomes" else "USD",
            status=ps,
            value=round(primary, 6) if primary is not None else None,
        ),
        secondary=dict(
            name=r.secondary_metric,
            unit="percent",
            status=ss,
            value=round(100 * n / d, 6) if n is not None and d else None,
            limit=r.secondary_limit_pct,
            operator=r.secondary_operator,
            meets_limit=passes(r, n, d) if ss == "confirmed" else None,
        ),
    )


def shared(r):
    ads = re.search(r"shared cap covers (ad_\d+) and (ad_\d+)", r.question)
    rates = re.findall(
        r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", r.question
    )
    active = [(day, cents(price)) for day, price in rates if day <= r.as_of.isoformat()]
    return (set(ads.groups()), max(active)[1]) if ads and active else (set(), 0)


def capacity(case, m):
    r = case.request
    ad, scope = m.key
    catalog = case.catalog.get(ad, {})
    if (
        catalog.get("ad_source") != "campaign"
        or catalog.get("campaign_id") != r.campaign_id
    ):
        return 0, "peer or different campaign"
    if not case.scopes[scope]["eligible"]:
        return 0, "ineligible scope"
    limit, _ = terms(case, m.key)
    cap = limit.get("max_spend_usd")
    cap = cents(r.budget_usd if cap is None else cap)
    remaining = limit.get("remaining_capacity")
    if remaining is not None and m.qualifying_outcomes:
        cap = min(cap, remaining * cents(m.spend_usd) // m.qualifying_outcomes)
    if not cap:
        return 0, "no capacity"
    if "zero live-mode" in r.question.lower():
        checks = [
            s
            for row in case.groups[m.key]
            for s in row["reviews"]
            if s["metric"] == "live_mode_misrouting_rate"
        ]
        if len(checks) != len(m.delivery_ids) or any(
            s["numerator"] != 0 or not s["denominator"] for s in checks
        ):
            return 0, "live routing clearance missing"
    minimum = re.search(r"at least (\d+) confirmed outcomes", r.question)
    if (
        not m.qualifying_outcomes
        or not m.spend_usd
        or (minimum and m.qualifying_outcomes < int(minimum[1]))
    ):
        return 0, "insufficient qualifying outcomes"
    if m.secondary.meets_limit is not True:
        return 0, "secondary " + (
            "failed" if m.secondary.meets_limit is False else m.secondary.status
        )
    if m.primary.value is None or m.primary.value <= 0:
        return 0, "no positive supported value"
    return cap, "eligible"


def scope_cap(case, scope):
    cap = case.scopes[scope]["max_spend_usd"]
    return cents(case.request.budget_usd if cap is None else cap)


def optimize(case, excluded=()):
    r = case.request
    metrics = [aggregate(case, key, rows) for key, rows in sorted(case.groups.items())]
    candidates = []
    reasons = {}
    for m in metrics:
        cap, reason = capacity(case, m)
        if m.key in excluded:
            cap, reason = 0, "placement review"
        reasons["/".join(m.key)] = reason
        if not cap:
            continue
        score = m.primary.value if r.objective == "net_value" else m.qualifying_outcomes
        score = score if m.projected_outcomes is not None else score / m.spend_usd
        candidates.append((score, m.key, cap, m.projected_outcomes is not None))
    balance = cents(r.budget_usd)
    covered, room = shared(r)
    scopes = {k: scope_cap(case, k) for k in case.scopes}
    allocations = []
    if "fixed booking options" in r.question:
        return fixed_menu(case, metrics, reasons, excluded)
    # The published divisible buys have nested caps. Fill by marginal yield.
    for score, key, cap, block in sorted(candidates, key=lambda x: (-x[0], x[1])):
        ad, scope = key
        amount = min(cap, balance, scopes[scope], room if ad in covered else balance)
        if not amount or (block and amount != cap):
            reasons["/".join(key)] = "budget or cap binds"
            continue
        allocations.append(
            dict(
                ad_variant_id=ad,
                scope=dict(scope_id=scope),
                allocation_usd=amount / 100,
            )
        )
        scopes[scope] -= amount
        balance -= amount
        if ad in covered:
            room -= amount
        if block:
            break
    return allocations, balance / 100, metrics, reasons


def fixed_menu(case, metrics, reasons, excluded):
    """Enumerate non-overlapping standalone reservations and the exclusive bundle."""
    r = case.request
    single = re.findall(
        r"spend \$(\d+) on (ad_\d+) in (.+?) for (\d+) qualifying orders from (\d+) installs with (\d+) expected",
        r.question,
    )
    bundle = re.findall(r"\$(\d+) on (\w+) (ad_\d+) for (\d+)", r.question)
    rates = re.findall(r"(\d+)(?: uninstalls?)? from (\d+) (\w+) installs", r.question)
    local = re.search(r"(\d+)% uninstall cap in every", r.question)

    def item(price, ad, city, count, den, num):
        scope = next(
            k for k, s in case.scopes.items() if s["region"] == city and s["eligible"]
        )
        return (ad, scope), int(price), int(count), int(den), int(num)

    standalone = [item(*args) for args in single]
    combined = [
        item(p, a, c, q, d, n)
        for p, c, a, q in bundle
        for n, d, city in rates
        if c == city
    ]
    if len(standalone) != 2 or len(combined) != 2:
        raise ValueError("unrecognized signed menu")
    best, chosen = 0, []
    for options in ([standalone[0]], [standalone[1]], standalone, combined):
        if sum(x[1] for x in options) > r.budget_usd or not passes(
            r, sum(x[4] for x in options), sum(x[3] for x in options)
        ):
            continue
        valid = True
        for key, p, q, d, n in options:
            limit, _ = terms(case, key)
            if (
                key in excluded
                or key not in case.groups
                or case.catalog[key[0]]["ad_source"] != "campaign"
                or p > limit.get("max_spend_usd", r.budget_usd)
                or cents(p) > scope_cap(case, key[1])
                or (local and 100 * n > int(local[1]) * d)
            ):
                valid = False
        if valid and sum(x[2] for x in options) > best:
            best, chosen = sum(x[2] for x in options), options
    funds = []
    for key, p, q, d, n in chosen:
        funds.append(
            dict(ad_variant_id=key[0], scope=dict(scope_id=key[1]), allocation_usd=p)
        )
        m = next(m for m in metrics if m.key == key)
        m.primary.status = m.secondary.status = "projected"
        m.primary.value = m.projected_outcomes = q
        m.secondary.value = round(100 * n / d, 6)
        m.numerator, m.denominator = n, d
        m.secondary.meets_limit = passes(r, n, d)
    reasons["projected portfolio"] = dict(
        outcomes=best,
        numerator=sum(x[4] for x in chosen),
        denominator=sum(x[3] for x in chosen),
    )
    return funds, r.budget_usd - sum(x[1] for x in chosen), metrics, reasons


def comparisons(case):
    groups = defaultdict(lambda: defaultdict(list))
    for t in case.tests:
        groups[t["comparison_id"]][t["arm_id"]].append(
            case.deliveries[t["delivery_id"]]
        )
    results = []
    for identifier, arms in groups.items():
        if len(arms) < 2:
            continue
        notes = []
        for arm, rows in arms.items():
            m = aggregate(case, (rows[0]["ad_id"], rows[0]["scope_id"]), rows)
            notes.append(
                f"{arm} {', '.join(m.delivery_ids)}: USD {m.spend_usd}, {m.qualifying_outcomes} qualifying, "
                f"{m.primary.name} {m.primary.value} ({m.primary.status}), {m.secondary.name} "
                f"{m.numerator}/{m.denominator} = {m.secondary.value}% ({m.secondary.status}, meets={m.secondary.meets_limit})"
            )
        design = [x for x in case.tests if x["comparison_id"] == identifier]
        results.append(
            Comparison(
                status="analyzed",
                comparison_id=identifier,
                arms=list(arms),
                varied=list(dict.fromkeys(x["changed_element"] for x in design)),
                held_fixed=list(dict.fromkeys(x["held_fixed"] for x in design)),
                finding=". ".join(notes).replace("None", "unknown"),
            )
        )
    return results


def feasibility(test, balance):
    result = {}
    if test.per_arm_usd is not None:
        cost = 2 * cents(test.per_arm_usd) + cents(test.fee_usd)
        result.update(
            estimated_cost_usd=cost / 100,
            available_for_test_usd=balance,
            fits_budget=cost <= cents(balance),
        )
    days = test.delivery_days
    if test.sample_per_arm:
        result["sample_per_arm"] = test.sample_per_arm
        if test.available_per_arm is not None:
            result["fits_sample"] = test.available_per_arm >= test.sample_per_arm
        if test.daily_per_arm:
            days = max(days or 0, ceil(test.sample_per_arm / test.daily_per_arm))
    if test.start and days is not None and test.lag_days is not None:
        end = test.start + timedelta(days=days + test.lag_days)
        result["result_date"] = end
        if test.deadline:
            result["fits_deadline"] = end <= test.deadline
    return result
