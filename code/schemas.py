from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Request(Record):
    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: date
    budget_usd: float = Field(ge=0)
    objective: Literal["max_confirmed_outcomes", "cost_per_outcome", "net_value"]
    success_event: str
    outcome_value_usd: float | None
    incentive_cost_usd: float | None
    secondary_metric: str
    secondary_operator: Literal["<=", ">="]
    secondary_limit_pct: float


class Scope(Record):
    scope_id: str


class Placement(Record):
    ad_variant_id: str
    scope: Scope

    @property
    def key(self):
        return self.ad_variant_id, self.scope.scope_id


class Allocation(Placement):
    allocation_usd: float = Field(gt=0)


class Metric(Record):
    name: str
    value: float | None
    unit: Literal["count", "percent", "USD"]
    status: Literal[
        "pending", "confirmed", "partial_window", "unavailable", "projected"
    ]


class Limit(Metric):
    operator: Literal["<=", ">="]
    limit: float
    meets_limit: bool | None


class Decision(Placement):
    primary: Metric
    secondary: Limit
    spend_usd: float
    qualifying_outcomes: int | None
    numerator: int | None
    denominator: int | None
    delivery_ids: list[str]
    projected_outcomes: int | None = None


class Creative(Record):
    ad_variant_id: str | None
    element: str
    proposed_change: str
    reference: str
    source_id: str


class Comparison(Record):
    status: Literal["analyzed", "proposed"]
    comparison_id: str | None
    arms: list[str] = Field(min_length=2)
    varied: list[str] = Field(min_length=1)
    held_fixed: list[str] = Field(min_length=1)
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: float | None = None
    available_for_test_usd: float | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None
    result_date: date | None = None
    sample_per_arm: int | None = None
    fits_sample: bool | None = None


class Citation(Record):
    source_id: str
    detail: str


class Plan(Record):
    case_id: str
    allocations_json: list[Allocation]
    unallocated_budget_usd: float = Field(ge=0)
    decision_metrics_json: list[Decision]
    creative_recommendations_json: list[Creative]
    comparisons_json: list[Comparison]
    evidence_refs_json: list[Citation] = Field(min_length=1)
    rationale: str = Field(min_length=1)
